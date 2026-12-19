from uuid import UUID, uuid4

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch, Q, Subquery
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _

from .access import GEOMETRY_ROLES, WORK_ROLES, farm_view
from .growing import add_fact, close_placement
from .growing_forms import CARE_KINDS, START_KINDS, FactForm, PlantingForm, UsageForms
from .legacy import legacy_source
from .map_forms import MapDateForm, PlacementForm
from .maps import farm_today, plot_map_url, scene_placements, scene_zones
from .models import EventPhoto, GrowingEvent, Placement, Planting, PlantingPart, StockMovement
from .tasks import OPEN_STATES, cancel_planting_work, complete_task
from .views import page


def event_list(query):
    return (
        query.annotate(
            has_stock_usage=Exists(StockMovement.objects.filter(event_id=OuterRef("pk"), kind=StockMovement.Kind.USE))
        )
        .select_related("actor", "planting", "part", "correction_of", "photo")
        .prefetch_related("zones")
        .only(
            "id",
            "farm",
            "kind",
            "happened_on",
            "quantity",
            "unit",
            "approximate",
            "note",
            "created_at",
            "actor__first_name",
            "actor__last_name",
            "actor__email",
            "planting__title",
            "part__name",
            "correction_of__kind",
            "correction_of__happened_on",
            "photo__id",
            "voids_original",
        )
    )


def harvest_summary(planting):
    totals = {}
    unknown = 0
    revisions = GrowingEvent.objects.filter(correction_of=OuterRef("pk"), changes_quantity=True).order_by("-created_at")
    items = planting.events.filter(kind=GrowingEvent.Kind.HARVEST).annotate(
        revision_id=Subquery(revisions.values("pk")[:1]),
        revised_quantity=Subquery(revisions.values("quantity")[:1]),
        revised_unit=Subquery(revisions.values("unit")[:1]),
        revised_approximate=Subquery(revisions.values("approximate")[:1]),
    )
    unit_labels = dict(GrowingEvent._meta.get_field("unit").choices)
    for item in items:
        quantity = item.revised_quantity if item.revision_id else item.quantity
        unit = item.revised_unit if item.revision_id else item.unit
        approximate = item.revised_approximate if item.revision_id else item.approximate
        if quantity is None or not unit:
            unknown += 1
        else:
            total = totals.setdefault(unit, {"unit": unit_labels[unit], "quantity": 0, "approximate": False})
            total["quantity"] += quantity
            total["approximate"] |= approximate
    return {"totals": totals.values(), "unknown": unknown}


@farm_view(methods=("GET", "HEAD"))
def plantings(request, farm, role):
    query = farm.plantings.all()
    state, season = request.GET.get("state"), request.GET.get("season")
    if state in Planting.Status.values:
        query = query.filter(status=state)
    if season:
        query = query.filter(season=season[:40])
    return page(
        request,
        "plantings",
        _("Посадки"),
        farm=farm,
        role=role,
        plantings=Paginator(query, 30).get_page(request.GET.get("page")),
        states=Planting.Status.choices,
        state=state,
        season=season,
    )


@farm_view(methods=("GET", "HEAD"))
def planting_detail(request, farm, role, planting_id):
    planting = get_object_or_404(farm.plantings, pk=planting_id)
    parts = planting.parts.prefetch_related(
        Prefetch("placements", queryset=Placement.objects.select_related("plot", "zone"))
    )
    locations = planting.placements.filter(part__isnull=True).select_related("plot", "zone")
    kinds = GrowingEvent.Kind
    if planting.status == Planting.Status.PLANNED:
        available = (kinds.SOW, kinds.PLANT, kinds.NOTE)
    elif planting.status == Planting.Status.ACTIVE:
        available = (
            kinds.EMERGE,
            kinds.TRANSPLANT,
            kinds.WATER,
            kinds.FEED,
            kinds.INSPECT,
            kinds.HARVEST,
            kinds.LOSS,
            kinds.NOTE,
            kinds.FINISH,
        )
    else:
        available = (kinds.HARVEST, kinds.INSPECT, kinds.NOTE) if planting.status == Planting.Status.COMPLETED else ()
    return page(
        request,
        "planting",
        planting.title,
        farm=farm,
        role=role,
        planting=planting,
        parts=parts,
        available=[(kind.value, kind.label) for kind in available],
        locations=locations,
        legacy_source_id=legacy_source(planting, request.user),
        events=event_list(planting.events.all())[:15],
        harvest=harvest_summary(planting),
    )


@farm_view(read_roles=WORK_ROLES)
def planting_edit(request, farm, role, planting_id=None):
    planting = get_object_or_404(farm.plantings, pk=planting_id) if planting_id else Planting(farm=farm)
    if planting.status in (Planting.Status.CANCELLED, Planting.Status.COMPLETED):
        raise Http404
    form = PlantingForm(
        request.POST if request.method == "POST" else None,
        instance=planting,
        initial={"existing": request.GET.get("existing") == "1"},
    )
    if request.method == "POST" and form.is_valid():
        if planting_id:
            form.save()
        else:
            data = form.cleaned_data
            replay = farm.plantings.filter(request_id=data["request_id"]).first()
            if replay:
                return redirect("planner:planting", farm_id=farm.pk, planting_id=replay.pk)
            planting = form.save(commit=False)
            planting.request_id = data["request_id"]
            planting.status = Planting.Status.ACTIVE if data["existing"] else Planting.Status.PLANNED
            planting.save()
            if data["existing"]:
                planting.parts.create(
                    name=_("Перша частина"),
                    quantity=data["actual_quantity"],
                    approximate=data["approximate"] and data["actual_quantity"] is not None,
                    stage=data["stage"] or PlantingPart.Stage.UNKNOWN,
                )
        return redirect("planner:planting", farm_id=farm.pk, planting_id=planting.pk)
    return page(
        request,
        "form",
        _("Редагувати посадку") if planting_id else _("Нова посадка"),
        farm=farm,
        role=role,
        form=form,
        back_url=reverse("planner:plantings", args=[farm.pk]),
    )


@farm_view(read_roles=WORK_ROLES)
def cancel_planting(request, farm, role, planting_id):
    planting = get_object_or_404(farm.plantings, pk=planting_id, status=Planting.Status.PLANNED)
    back_url = reverse("planner:planting", args=[farm.pk, planting.pk])
    if request.method == "POST":
        planting.status = Planting.Status.CANCELLED
        planting.save(update_fields=["status"])
        cancel_planting_work(planting)
        return redirect(back_url)
    return page(
        request,
        "confirm",
        _("Скасувати план"),
        farm=farm,
        role=role,
        subject=planting,
        back_url=back_url,
        consequence=_("Посадка лишиться в історії як скасована."),
    )


def validate_actual_placement_date(form, part, today):
    day = form.cleaned_data.get("starts_on")
    if day is not None:
        if day > today:
            form.add_error("starts_on", _("Фактичне місце не можна підтвердити майбутньою датою."))
        elif part.placements.filter(ends_on__isnull=True, starts_on__gt=day).exists():
            form.add_error("starts_on", _("Дата події передує поточному розміщенню."))
    return not form.errors


def placement_page(request, farm, role, planting, form, back_url, title, *, part=None):
    """Use the same form validation for the live preview and the final
    write."""
    if form.is_bound:
        form.is_valid()
        data = form.cleaned_data
        plot, zone = data.get("plot"), data.get("zone")
        if part and request.POST.get("preview") == "placement":
            validate_actual_placement_date(form, part, farm_today(farm))
    else:
        data = form.initial
        plots = form.fields["plot"].queryset
        plot = plots.filter(pk=data.get("plot")).first() if data.get("plot") else plots.first()
        if plot:
            form.initial["plot"] = plot.pk
        zone = form.fields["zone"].queryset.filter(pk=data.get("zone")).first() if data.get("zone") else None

    scene = None
    if plot:
        selected_on = data.get("starts_on") or farm_today(farm)
        placements = (
            plot.placements.filter(starts_on__lte=selected_on)
            .filter(Q(ends_on__isnull=True) | Q(ends_on__gt=selected_on))
            .exclude(planting__status=Planting.Status.CANCELLED)
            .exclude(pk=form.instance.pk)
            .select_related("planting")
        )
        scene = {
            "width": float(plot.width),
            "height": float(plot.height),
            "zones": scene_zones(plot.zones.filter(archived=False), zone),
            "placements": scene_placements(placements),
        }
    if request.method == "POST" and request.POST.get("preview") == "placement":
        return JsonResponse(
            {
                "scene": scene,
                "map_key": f"{request.user.pk}:{farm.pk}:{plot.pk}" if plot else None,
                "capacity": data.get("capacity"),
                "errors": form.errors.get_json_data(),
            }
        )
    return page(
        request,
        "placement_form",
        title,
        farm=farm,
        role=role,
        planting=planting,
        part=part,
        form=form,
        back_url=back_url,
        plot=plot,
        scene=scene,
    )


@farm_view(read_roles=WORK_ROLES)
def placement_edit(request, farm, role, planting_id, placement_id=None):
    planting = get_object_or_404(farm.plantings, pk=planting_id, status__in=["planned", "active"])
    placement = (
        get_object_or_404(planting.placements, pk=placement_id, part__isnull=True)
        if placement_id
        else Placement(planting=planting)
    )
    form = PlacementForm(
        request.POST if request.method == "POST" else None,
        instance=placement,
        farm=farm,
        planting=planting,
        initial={"starts_on": farm_today(farm)} if not placement_id else {},
    )
    back_url = reverse("planner:planting", args=[farm.pk, planting.pk])
    if request.method == "POST" and not request.POST.get("preview") and form.is_valid():
        nonce = form.cleaned_data["submission"]
        if placement_id or not nonce or not planting.placements.filter(request_id=nonce).exists():
            form.save()
        return redirect(back_url)
    return placement_page(request, farm, role, planting, form, back_url, _("План розміщення"))


@farm_view(read_roles=WORK_ROLES)
def placement_remove(request, farm, role, planting_id, placement_id):
    planting = get_object_or_404(farm.plantings, pk=planting_id)
    placement = get_object_or_404(planting.placements, pk=placement_id, part__isnull=True)
    back_url = reverse("planner:planting", args=[farm.pk, planting.pk])
    if request.method == "POST":
        placement.ends_on = max(placement.starts_on, min(placement.ends_on or farm_today(farm), farm_today(farm)))
        placement.revision += 1
        placement.save(update_fields=["ends_on", "revision"])
        return redirect(back_url)
    return page(
        request,
        "confirm",
        _("Прибрати план розміщення"),
        farm=farm,
        role=role,
        subject=planting,
        back_url=back_url,
        consequence=_("Посадка та фактична історія залишаться доступними."),
    )


@farm_view(read_roles=WORK_ROLES)
def actual_place(request, farm, role, planting_id, part_id):
    planting = get_object_or_404(farm.plantings, pk=planting_id, status=Planting.Status.ACTIVE)
    part = get_object_or_404(planting.parts, pk=part_id, ended_on__isnull=True)
    today = farm_today(farm)
    placement = Placement(planting=planting, part=part)
    form = PlacementForm(
        request.POST if request.method == "POST" else None,
        farm=farm,
        planting=planting,
        instance=placement,
        initial={"starts_on": today},
    )
    form.fields.pop("ends_on")
    back_url = reverse("planner:planting", args=[farm.pk, planting.pk])
    if request.method == "POST" and not request.POST.get("preview") and form.is_valid():
        nonce = form.cleaned_data["submission"]
        if nonce and planting.placements.filter(request_id=nonce, part=part).exists():
            return redirect(back_url)
        if validate_actual_placement_date(form, part, today):
            day = form.cleaned_data["starts_on"]
            try:
                close_placement(part, day)
            except ValidationError as error:
                form.add_error(None, error)
            else:
                form.save()
                return redirect(back_url)
    return placement_page(request, farm, role, planting, form, back_url, _("Підтвердити фактичне місце"), part=part)


@farm_view(read_roles=WORK_ROLES)
def actual_place_remove(request, farm, role, planting_id, part_id, placement_id):
    planting = get_object_or_404(farm.plantings, pk=planting_id, status=Planting.Status.ACTIVE)
    part = get_object_or_404(planting.parts, pk=part_id, ended_on__isnull=True)
    location = get_object_or_404(part.placements, pk=placement_id, ends_on__isnull=True)
    back_url = reverse("planner:planting", args=[farm.pk, planting.pk])
    if request.method == "POST":
        close_placement(part, max(farm_today(farm), location.starts_on))
        return redirect(back_url)
    return page(
        request,
        "confirm",
        _("Прибрати фактичне місце"),
        farm=farm,
        role=role,
        subject=part,
        back_url=back_url,
        consequence=_("Посадка продовжить вирощування без місця. Історія розміщення збережеться."),
    )


def apply_fact_form(request, farm, role, planting=None, correction=None, task=None):
    dialog_request = request.headers.get("X-Planner-Fact-Dialog") == "1"
    today = farm_today(farm)
    kind = request.GET.get("kind")
    if not planting and (kind not in CARE_KINDS or correction):
        kind = None
    if kind not in GrowingEvent.Kind.values:
        kind = None
    if task:
        kind = task.kind
    zone_id, plot_id = request.GET.get("zone"), request.GET.get("plot")
    zone = None
    back_url = (
        reverse("planner:planting", args=[farm.pk, planting.pk])
        if planting
        else reverse("planner:history", args=[farm.pk])
    )
    if plot_id and plot_id.isdecimal():
        plot = get_object_or_404(farm.plots, pk=plot_id)
        if zone_id and zone_id.isdecimal():
            zone = get_object_or_404(plot.zones, pk=zone_id, archived=False)
        return_zone_id = zone.pk if zone else None
        map_zone_id = request.GET.get("map_zone", "")
        if not return_zone_id and map_zone_id.isascii() and map_zone_id.isdecimal() and len(map_zone_id) < 11:
            return_zone_id = plot.zones.filter(pk=map_zone_id, archived=False).values_list("pk", flat=True).first()
        date_form = MapDateForm(request.GET)
        selected_on = date_form.cleaned_data["on"] if date_form.is_valid() else None
        back_url = plot_map_url(plot, on=selected_on, zone_id=return_zone_id)
    if task:
        back_url = reverse("planner:task", args=[farm.pk, task.pk])
        zone = task.zone
    initial = {"happened_on": today, "zone": zone, "request_id": uuid4()}
    if correction:
        initial.update(quantity=correction.quantity, unit=correction.unit, approximate=correction.approximate)
    post = request.POST if request.method == "POST" else None
    files = request.FILES if request.method == "POST" else None
    if post is not None:
        try:
            request_id = UUID(post.get("request_id", ""))
        except ValueError:
            pass
        else:
            replay = farm.growing_events.filter(
                request_id=request_id,
                actor=request.user,
                planting=planting,
                correction_of=correction,
            )
            if task:
                replay = replay.filter(task_completion__task=task)
            else:
                replay = replay.filter(task_completion__isnull=True)
            if replay.exists():
                return JsonResponse({"redirect": back_url}) if dialog_request else redirect(back_url)
    if task and task.status not in OPEN_STATES:
        raise Http404
    continue_start = bool(
        task
        and task.kind in START_KINDS
        and task.status == task.Status.PARTIAL
        and planting is not None
        and planting.status == Planting.Status.ACTIVE
        and task.completions.filter(event__planting=planting, event__kind=task.kind).exists()
    )
    form = FactForm(
        post,
        files,
        farm=farm,
        planting=planting,
        today=today,
        initial=initial,
        kind=kind,
        correction=correction,
        task=task,
        user=request.user,
        continue_start=continue_start,
    )
    usages = None
    if continue_start or (planting and not correction and planting.status == Planting.Status.PLANNED):
        usages = UsageForms(post, prefix="stock", form_kwargs={"user": request.user, "farm": farm})
    if request.method == "POST" and form.is_valid() and (usages is None or usages.is_valid()):
        try:
            with transaction.atomic():
                event = add_fact(
                    farm,
                    request.user,
                    planting,
                    form.cleaned_data,
                    [row for row in usages.cleaned_data if row] if usages is not None else [],
                    correction,
                    continue_start=continue_start,
                )
                if task:
                    complete_task(task, event, form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return JsonResponse({"redirect": back_url}) if dialog_request else redirect(back_url)
    title = _("Уточнити факт") if correction else _("Записати факт")
    response = page(
        request,
        "fact_content" if dialog_request else "fact",
        title,
        farm=farm,
        role=role,
        form=form,
        subject=planting,
        back_url=back_url,
        usages=usages,
        task=task,
    )
    if request.method == "POST" and usages is not None and not usages.is_valid():
        response.status_code = 422
    return response


@farm_view(read_roles=WORK_ROLES)
def fact(request, farm, role, planting_id=None):
    planting = get_object_or_404(farm.plantings, pk=planting_id) if planting_id is not None else None
    return apply_fact_form(request, farm, role, planting)


@farm_view(read_roles=WORK_ROLES)
def correct_fact(request, farm, role, event_id):
    event = get_object_or_404(farm.growing_events.select_related("planting").exclude(kind="correct"), pk=event_id)
    if role not in GEOMETRY_ROLES and event.actor_id != request.user.pk:
        raise Http404
    return apply_fact_form(request, farm, role, event.planting, correction=event)


@farm_view(methods=("GET", "HEAD"))
def history(request, farm, role):
    query = farm.growing_events.all()
    zone_id = request.GET.get("zone")
    if zone_id and zone_id.isdecimal():
        query = query.filter(zones=zone_id)
    return page(
        request,
        "history",
        _("Історія"),
        farm=farm,
        role=role,
        events=Paginator(event_list(query), 30).get_page(request.GET.get("page")),
    )


@farm_view(methods=("GET", "HEAD"))
def event_detail(request, farm, role, event_id):
    event = get_object_or_404(event_list(farm.growing_events.all()), pk=event_id)
    return page(request, "event", event.get_kind_display(), farm=farm, role=role, events=[event])


@farm_view(methods=("GET", "HEAD"))
def event_photo(request, farm, role, event_id):
    photo = get_object_or_404(EventPhoto, event__farm=farm, event_id=event_id)
    response = HttpResponse(bytes(photo.jpeg), content_type="image/jpeg")
    response["X-Content-Type-Options"] = "nosniff"
    return response
