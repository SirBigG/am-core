from django.core.exceptions import ValidationError
from django.db.models import F, Max, Q, Value
from django.db.models.functions import Greatest
from django.utils.translation import gettext as _

from .geometry import occupancy_after, placement_conflicts
from .growing_forms import CARE_KINDS, CHANGE_KINDS, START_KINDS
from .models import EventPhoto, GrowingEvent, Placement, Planting, PlantingPart, StockUnit, WorkTask
from .stock import apply_event_usage, correct_event_usage
from .tasks import OPEN_STATES

KIND = GrowingEvent.Kind
STATUS = Planting.Status
STAGE = PlantingPart.Stage


def close_placement(part, day):
    current = part.placements.filter(ends_on__isnull=True).first()
    if current:
        if current.starts_on > day:
            raise ValidationError(_("Дата події передує поточному розміщенню."))
        current.ends_on = day
        current.revision += 1
        current.save(update_fields=["ends_on", "revision"])


def close_planned_placements(planting, day, *, dry_run=False):
    """Retain plans through the release date and expire any later plans."""
    placements = planting.placements.filter(part__isnull=True).filter(occupancy_after(day))
    if dry_run:
        return placements.count()
    return placements.update(ends_on=Greatest(F("starts_on"), Value(day)), revision=F("revision") + 1)


def latest_finish_date(planting):
    return planting.events.filter(kind=KIND.FINISH).aggregate(last=Max("happened_on"))["last"]


def place_part(part, zone, day, *, allow_overlap):
    planned = (
        part.planting.placements.filter(part__isnull=True, starts_on__lte=day, plot__archived=False)
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gt=day))
        .filter(Q(zone__isnull=True) | Q(zone__archived=False))
        .select_related("plot", "zone")
    )
    if zone:
        planned = planned.filter(zone=zone)
    layout = planned.order_by("-starts_on", "-pk").first()
    if layout:
        plot, zone, outline = layout.plot, layout.zone, layout.geometry
    elif zone:
        plot, outline = zone.plot, zone.geometry
    else:
        return None

    if not allow_overlap and placement_conflicts(plot, part.planting, outline, day):
        raise ValidationError({"allow_overlap": _("Місце вже зайняте. Підтвердьте змішане розміщення.")})
    Placement.objects.create(
        planting=part.planting,
        part=part,
        plot=plot,
        zone=zone,
        starts_on=day,
        geometry=outline,
        layout=layout.layout if layout else Placement.Layout.FREE,
        capacity=layout.capacity if layout else None,
        spacing_x=layout.spacing_x if layout else None,
        spacing_y=layout.spacing_y if layout else None,
        estimated_end=layout.estimated_end if layout else None,
    )
    return zone


def active_part(planting, chosen, kind):
    if chosen:
        if chosen.ended_on and kind in CHANGE_KINDS:
            raise ValidationError(_("Цю частину вже завершено."))
        return chosen
    parts = list(planting.parts.filter(ended_on__isnull=True).order_by("pk")[:2])
    if len(parts) == 1:
        return parts[0]
    if kind in (*CHANGE_KINDS, KIND.HARVEST) and kind not in (*START_KINDS, KIND.FINISH):
        raise ValidationError(_("Виберіть частину посадки."))
    return None


def check_chronology(part, day):
    later_kinds = (*CHANGE_KINDS, KIND.HARVEST)
    if GrowingEvent.objects.filter(
        Q(part=part) | Q(resulting_part=part),
        kind__in=later_kinds,
        happened_on__gt=day,
    ).exists():
        raise ValidationError(_("Дата передує пізнішій пов’язаній події. Спершу перевірте її історію."))


def transplant(planting, part, data, day):
    quantity = data["quantity"]
    quantity = int(quantity) if quantity is not None else None
    if quantity is not None and part.quantity is not None and quantity > part.quantity:
        raise ValidationError(_("У частині немає такої кількості рослин."))
    if data["whole_part"] and quantity is not None and part.quantity is not None and quantity != part.quantity:
        raise ValidationError(
            _("Кількість не відповідає всій частині. Зніміть позначку для часткового пересаджування.")
        )
    if data["whole_part"] or (quantity is not None and quantity == part.quantity):
        close_placement(part, day)
        part.quantity = quantity if quantity is not None else part.quantity
        part.approximate = part.approximate or data["approximate"]
        part.stage = STAGE.GROWING
        part.save(update_fields=["quantity", "approximate", "stage"])
        place_part(part, data["zone"], day, allow_overlap=data.get("allow_overlap", False))
        return part
    remainder = part.quantity - quantity if part.quantity is not None and quantity is not None else None
    division = planting.parts.create(
        origin=part,
        quantity=quantity,
        stage=STAGE.GROWING,
        approximate=data["approximate"] or part.approximate,
        name=data["zone"].name,
    )
    part.quantity = remainder
    part.approximate = part.approximate or data["approximate"]
    part.save(update_fields=["quantity", "approximate"])
    place_part(division, data["zone"], day, allow_overlap=data.get("allow_overlap", False))
    return division


def add_fact(farm, actor, planting, data, usage_rows, correction=None, *, continue_start=False):
    """Write a fact, its projections and optional stock usage in one
    transaction."""
    if farm.growing_events.filter(request_id=data["request_id"]).exists():
        raise ValidationError(_("Цей запит уже використано."))

    kind, day = data["kind"], data["happened_on"]
    part = result = None
    zone = data.get("zone")
    event_qty = data["quantity"]
    event_unit = data["unit"]
    void_start = bool(correction and data.get("void_start"))
    changes_quantity = bool(correction and data.get("change_quantity"))
    if planting and kind != KIND.CORRECT:
        if planting.status == STATUS.CANCELLED:
            raise ValidationError(_("Цей план скасовано."))
        if kind in START_KINDS:
            starting = planting.status == STATUS.PLANNED
            if not starting and not (continue_start and planting.status == STATUS.ACTIVE):
                raise ValidationError(_("Цей цикл уже розпочато."))
            if not starting and planting.events.filter(kind=kind, happened_on__gt=day).exists():
                raise ValidationError(_("Дата передує вже записаній частині цієї дії."))
            result = planting.parts.create(
                name=_("Перша частина") if starting else _("Наступна частина"),
                quantity=int(event_qty) if event_qty is not None else None,
                approximate=data["approximate"],
                stage=STAGE.SOWN if kind == KIND.SOW else STAGE.GROWING,
            )
            zone = place_part(result, zone, day, allow_overlap=data.get("allow_overlap", False))
            if starting:
                planting.status = STATUS.ACTIVE
                planting.save(update_fields=["status"])
        else:
            if planting.status == STATUS.PLANNED:
                if kind not in CARE_KINDS:
                    raise ValidationError(_("Спершу зафіксуйте посів або висадку."))
            else:
                part = active_part(planting, data.get("part"), kind)
                if part and kind in CHANGE_KINDS:
                    check_chronology(part, day)
                if part and kind == KIND.TRANSPLANT:
                    result = transplant(planting, part, data, day)
                    if event_qty is None:
                        event_qty = result.quantity
                if part and kind == KIND.EMERGE:
                    part.quantity = int(event_qty) if event_qty is not None else part.quantity
                    part.approximate = data["approximate"] if event_qty is not None else part.approximate
                    part.stage = STAGE.SEEDLING
                    part.save(update_fields=["quantity", "stage", "approximate"])
                if part and kind == KIND.LOSS:
                    if event_qty is not None and part.quantity is not None:
                        if event_qty > part.quantity:
                            raise ValidationError(_("Втрата перевищує відому кількість рослин."))
                        part.quantity -= int(event_qty)
                    else:
                        part.quantity = None
                    part.approximate = part.approximate or data["approximate"]
                    part.save(update_fields=["quantity", "approximate"])
                if part and kind == KIND.HARVEST and not part.ended_on and planting.status == STATUS.ACTIVE:
                    part.stage = STAGE.HARVEST
                    part.save(update_fields=["stage"])
                if kind == KIND.FINISH:
                    parts = [part] if part else list(planting.parts.filter(ended_on__isnull=True))
                    if not parts:
                        raise ValidationError(_("Посадку вже завершено."))
                    for affected in parts:
                        check_chronology(affected, day)
                        close_placement(affected, day)
                        affected.ended_on = day
                        affected.save(update_fields=["ended_on"])
                    if not planting.parts.filter(ended_on__isnull=True).exists():
                        # The final recorded part may finish earlier than a previously
                        # recorded one. Release the entire cycle on its latest finish.
                        close_planned_placements(planting, max(day, latest_finish_date(planting) or day))
                        planting.status = STATUS.COMPLETED
                        planting.save(update_fields=["status"])
                        if data.get("stop_work"):
                            planting.taskseries_set.update(paused=True, revision=F("revision") + 1)
                            planting.work_tasks.filter(
                                Q(due_on__gt=day) | Q(due_on__isnull=True),
                                status__in=OPEN_STATES,
                            ).update(status=WorkTask.Status.CANCELLED, revision=F("revision") + 1)
        if kind in CHANGE_KINDS:
            event_unit = StockUnit.PIECES if event_qty is not None else ""

    if correction:
        if correction.corrections.filter(voids_original=True).exists():
            raise ValidationError(_("Початковий запис уже анульовано."))
        part = correction.part or correction.resulting_part
        if void_start or changes_quantity and correction.kind in (*START_KINDS, KIND.EMERGE):
            if (
                not part
                or part.ended_on
                or GrowingEvent.objects.filter(
                    Q(part=part) | Q(resulting_part=part),
                )
                .exclude(pk=correction.pk)
                .exclude(kind=KIND.CORRECT)
                .filter(
                    Q(happened_on__gt=correction.happened_on)
                    | Q(happened_on=correction.happened_on, created_at__gt=correction.created_at),
                )
                .exists()
                or part.divisions.exists()
                or hasattr(correction, "task_completion")
            ):
                raise ValidationError(_("Спершу перевірте залежні справи й події. Ця зміна змінює початковий облік."))
            if void_start:
                if correction.kind not in START_KINDS or planting.parts.filter(ended_on__isnull=True).count() != 1:
                    raise ValidationError(_("Неможливо анулювати подію після зміни складу посадки."))
                close_placement(part, max(day, correction.happened_on))
                part.ended_on = max(day, correction.happened_on)
                part.save(update_fields=["ended_on"])
                planting.status = STATUS.PLANNED
                planting.save(update_fields=["status"])
                event_qty, event_unit = None, ""
            else:
                if event_qty is not None and (event_qty % 1 or event_qty > 2**31 - 1):
                    raise ValidationError(_("Кількість рослин має бути цілим числом у допустимому діапазоні."))
                part.quantity = int(event_qty) if event_qty is not None else None
                part.approximate = data["approximate"] and event_qty is not None
                part.save(update_fields=["quantity", "approximate"])
                event_unit = StockUnit.PIECES if event_qty is not None else ""
        elif changes_quantity and correction.kind == KIND.HARVEST:
            if event_qty is not None and not event_unit:
                raise ValidationError(_("Оберіть одиницю врожаю."))
            completion = getattr(correction, "task_completion", None)
            if (
                completion
                and completion.amount is not None
                and (event_qty != completion.amount or event_unit != correction.unit)
            ):
                raise ValidationError(
                    {
                        "change_quantity": _(
                            "Ця кількість зарахована до виконання справи. Збережіть пояснення без зміни обсягу."
                        ),
                    }
                )
        else:
            event_qty, event_unit = None, ""

    event = farm.growing_events.create(
        actor=actor,
        planting=planting,
        kind=kind,
        happened_on=day,
        note=data["note"],
        part=part,
        resulting_part=result,
        quantity=event_qty,
        unit=event_unit,
        approximate=data["approximate"],
        correction_of=correction,
        request_id=data["request_id"],
        voids_original=void_start,
        changes_quantity=changes_quantity,
    )
    zones = data.get("zones")
    if correction:
        zones = correction.zones.all()
    if zones:
        event.zones.set(zones)
    elif zone:
        event.zones.add(zone)
    elif part:
        location = (
            part.placements.filter(starts_on__lte=day)
            .filter(Q(ends_on__isnull=True) | Q(ends_on__gt=day))
            .exclude(zone__isnull=True)
            .order_by("-starts_on")
            .first()
        )
        if location:
            event.zones.add(location.zone)
    if correction:
        correct_event_usage(event, actor, data.get("stock_quantities", {}), void=void_start)
    if data.get("photo"):
        EventPhoto.objects.create(event=event, jpeg=data["photo"])
    if usage_rows:
        if kind not in START_KINDS:
            raise ValidationError(_("Витрати насіння та матеріалу прив’язуються до посіву або висадки."))
        apply_event_usage(event, actor, usage_rows)
    return event
