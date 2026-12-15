from datetime import timedelta
from uuid import uuid4

from django import forms
from django.core import signing
from django.db.models import F, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext as _

from core.classifier.models import Country, Region

from .access import WORK_ROLES, farm_view
from .forms import PlannerForm
from .map_forms import DateInput
from .maps import farm_today
from .models import GrowingPlan, GrowingTemplate, Planting, WorkTask, Zone
from .views import page

PREVIEW_SALT = "agromega.planner.growing-plan"


def available_templates(planting):
    return GrowingTemplate.objects.filter(
        crop=planting.crop_id,
        state=GrowingTemplate.State.PUBLISHED,
        reviewed_by__isnull=False,
        published_at__isnull=False,
    ).filter(Q(variety__isnull=True) | Q(variety_id=planting.catalog_variety_id))


class PlanContextForm(PlannerForm):
    template = forms.ModelChoiceField(label=_("Версія шаблону"), queryset=GrowingTemplate.objects.none())
    anchor = forms.DateField(label=_("Опорна дата"), widget=DateInput)
    basis = forms.ChoiceField(
        label=_("Основа дати"),
        choices=[
            ("plan", _("Запланований початок")),
            ("fact", _("Відомий фактичний початок")),
            ("current", _("Поточний відомий етап")),
        ],
    )
    zone = forms.ModelChoiceField(label=_("Умови зони"), queryset=Zone.objects.none(), required=False)
    country = forms.ModelChoiceField(label=_("Країна"), queryset=Country.objects.all(), required=False)
    region = forms.ModelChoiceField(label=_("Регіон"), queryset=Region.objects.order_by("value"), required=False)
    environment = forms.ChoiceField(
        label=_("Режим"), choices=[("", "---------"), *Zone.Environment.choices], required=False
    )
    method = forms.ChoiceField(label=_("Метод вирощування"), choices=GrowingTemplate.Method.choices)

    def __init__(self, *args, farm, planting, today, **kwargs):
        super().__init__(*args, **kwargs)
        self.planting = planting
        self.today = today
        self.fields["template"].queryset = available_templates(planting)
        self.fields["zone"].queryset = Zone.objects.filter(
            plot__farm=farm, plot__archived=False, archived=False
        ).select_related(
            "country",
            "region",
            "plot__country",
            "plot__region",
        )

    def clean(self):
        data = super().clean()
        template = data.get("template")
        zone = data.get("zone")
        country, region, environment = (data.get(key) for key in ("country", "region", "environment"))
        if zone:
            environment = zone.environment or environment
            country = zone.country or zone.plot.country or country
            region = zone.region or (zone.plot.region if not zone.country else None) or region
        if region and (not country or region.country_id != country.pk):
            self.add_error("region", _("Регіон має належати вибраній країні."))
        if template and (
            template.method != data.get("method")
            or template.environment != environment
            or template.country_id
            and template.country_id != (country.pk if country else None)
            or template.region_id
            and template.region_id != (region.pk if region else None)
        ):
            self.add_error("template", _("Версія не підтримує обраний метод, місце або регіон."))
        anchor = data.get("anchor")
        if anchor and (abs((anchor - self.today).days) > 730 or data.get("basis") == "fact" and anchor > self.today):
            self.add_error("anchor", _("Перевірте дату й те, чи вона планова або фактична."))
        if (
            self.planting.status == Planting.Status.ACTIVE
            and data.get("basis") == "fact"
            and not self.planting.events.filter(kind__in=["sow", "plant"], happened_on=anchor).exists()
        ):
            self.add_error("basis", _("Для наявної рослини без запису початку виберіть поточний відомий етап."))
        data["site_context"] = {
            "zone": zone.pk if zone else None,
            "country": country.pk if country else None,
            "region": region.pk if region else None,
            "environment": environment,
            "method": data.get("method"),
        }
        return data


class PlanStepForm(PlannerForm):
    use = forms.BooleanField(label=_("Додати або зберегти справу"), required=False)
    due = forms.DateField(label=_("Обрана дата"), required=False, widget=DateInput)
    replace_manual = forms.BooleanField(label=_("Перенести також вручну змінену справу"), required=False)

    def __init__(self, *args, step, anchor, today, old_task=None, **kwargs):
        self.earliest = anchor + timedelta(days=step["earliest"])
        self.latest = anchor + timedelta(days=step["latest"])
        self.old_task = old_task
        self.step = step
        self.today = today
        if old_task:
            initial = {"use": old_task.status != WorkTask.Status.CANCELLED, "due": old_task.due_on}
        else:
            fixed_date = self.earliest if self.earliest == self.latest and self.earliest >= today else None
            initial = {"use": self.latest >= today, "due": fixed_date}
        super().__init__(*args, initial=initial, **kwargs)
        if not old_task or not can_revise(old_task, today):
            self.fields.pop("replace_manual")
        elif not old_task.plan_override:
            self.fields.pop("replace_manual")
        if old_task and not can_revise(old_task, today):
            self.fields["use"].disabled = True
            self.fields["due"].disabled = True

    def clean(self):
        data = super().clean()
        if self.old_task and not can_revise(self.old_task, self.today):
            return data
        due = data.get("due")
        changed_due = not self.old_task or self.old_task.due_on != due
        if data.get("use") and not self.old_task and self.latest < self.today:
            self.add_error("use", _("Вікно цієї справи вже завершилося."))
        if data.get("use") and changed_due and due and not (max(self.earliest, self.today) <= due <= self.latest):
            self.add_error("due", _("Оберіть майбутню дату в межах показаного вікна або залиште справу без строку."))
        return data


def can_revise(task, today):
    return task.status == WorkTask.Status.OPEN and not task.series_id and (task.due_on is None or task.due_on >= today)


def current_plan(planting):
    return planting.growing_plans.select_related("template").order_by("-pk").first()


def existing_tasks(planting):
    return {
        task.template_step_key: task
        for task in planting.work_tasks.filter(plan__isnull=False)
        .filter(~Q(status=WorkTask.Status.CANCELLED) | Q(plan_override=True))
        .order_by("pk")
    }


def plan_stamp(planting, tasks, plan):
    return {
        "plan": plan.pk if plan else None,
        "crop": planting.crop_id,
        "variety": planting.catalog_variety_id,
        "tasks": [[task.pk, task.revision] for task in tasks.values()],
    }


@farm_view(read_roles=WORK_ROLES)
def growing_plan(request, farm, role, planting_id):
    planting = get_object_or_404(farm.plantings, pk=planting_id, status__in=["planned", "active"])
    today = farm_today(farm)
    prior = current_plan(planting)
    tasks = existing_tasks(planting)
    stamp = plan_stamp(planting, tasks, prior)
    if request.method == "POST" and request.POST.get("action") == "confirm":
        return confirm_plan(request, farm, role, planting, today, tasks, stamp)
    form = PlanContextForm(
        request.POST if request.method == "POST" else None,
        farm=farm,
        planting=planting,
        today=today,
        initial={
            "anchor": prior.anchor if prior else planting.planned_on or today,
            "basis": prior.basis if prior else "current" if planting.status == "active" else "plan",
            "template": prior.template_id if prior else None,
            **(prior.context if prior else {}),
        },
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        preview = {
            "farm": farm.pk,
            "planting": planting.pk,
            "user": request.user.pk,
            "template": data["template"].pk,
            "anchor": data["anchor"].isoformat(),
            "basis": data["basis"],
            "context": data["site_context"],
            "request": str(uuid4()),
            "stamp": stamp,
        }
        return render_preview(request, farm, role, planting, today, data["template"], preview, tasks)
    return page(
        request,
        "plan_context",
        _("План за шаблоном"),
        farm=farm,
        role=role,
        planting=planting,
        form=form,
        prior=prior,
        has_templates=form.fields["template"].queryset.exists(),
    )


def render_preview(request, farm, role, planting, today, template, preview, tasks, *, submitted=False):
    from datetime import date

    anchor = date.fromisoformat(preview["anchor"])
    steps = [
        PlanStepForm(
            request.POST if submitted else None,
            step=step,
            anchor=anchor,
            today=today,
            old_task=tasks.get(step["key"]),
            prefix=step["key"],
        )
        for step in template.steps
    ]
    error = ""
    if submitted:
        if all([row.is_valid() for row in steps]):
            chosen = [
                row
                for row in steps
                if row.cleaned_data["use"] and (not row.old_task or can_revise(row.old_task, today))
            ]
            if chosen or any(row.old_task for row in steps):
                apply_plan(request, planting, template, preview, anchor, steps, tasks, today)
                return redirect("planner:planting", farm_id=farm.pk, planting_id=planting.pk)
            error = _("Виберіть щонайменше одну майбутню справу.")
        else:
            error = _("Перевірте вибір і дати справ.")
    return page(
        request,
        "plan_preview",
        _("Перегляд плану"),
        farm=farm,
        role=role,
        planting=planting,
        template=template,
        steps=steps,
        preview_token=signing.dumps(preview, salt=PREVIEW_SALT),
        error=error,
        dropped=[task for key, task in tasks.items() if key not in {step["key"] for step in template.steps}],
    )


def confirm_plan(request, farm, role, planting, today, tasks, stamp):
    try:
        preview = signing.loads(request.POST.get("preview", ""), max_age=2 * 60 * 60, salt=PREVIEW_SALT)
    except signing.BadSignature as error:
        raise Http404 from error
    if (preview["user"], preview["farm"], preview["planting"]) != (request.user.pk, farm.pk, planting.pk):
        raise Http404
    if GrowingPlan.objects.filter(planting=planting, request_id=preview["request"], actor=request.user).exists():
        return redirect("planner:planting", farm_id=farm.pk, planting_id=planting.pk)
    template = GrowingTemplate.objects.select_for_update().filter(pk=preview["template"]).first()
    form = PlanContextForm(
        {
            **preview["context"],
            "template": preview["template"],
            "anchor": preview["anchor"],
            "basis": preview["basis"],
        },
        farm=farm,
        planting=planting,
        today=today,
    )
    if (
        template is None
        or not form.is_valid()
        or form.cleaned_data["site_context"] != preview["context"]
        or preview["stamp"] != stamp
    ):
        form.add_error(
            None, _("План, умови або шаблон змінилися. Перегляньте актуальні дані й створіть новий перегляд.")
        )
        return page(
            request,
            "plan_context",
            _("План за шаблоном"),
            farm=farm,
            role=role,
            planting=planting,
            form=form,
            prior=current_plan(planting),
            has_templates=form.fields["template"].queryset.exists(),
        )
    return render_preview(request, farm, role, planting, today, template, preview, tasks, submitted=True)


def apply_plan(request, planting, template, preview, anchor, steps, tasks, today):
    selected = {row.step["key"]: row.cleaned_data for row in steps if row.cleaned_data["use"]}
    plan = planting.growing_plans.create(
        template=template,
        actor=request.user,
        anchor=anchor,
        basis=preview["basis"],
        context=preview["context"],
        request_id=preview["request"],
        steps={key: values["due"].isoformat() if values.get("due") else None for key, values in selected.items()},
    )
    for key, task in tasks.items():
        if key not in selected and not task.plan_override and can_revise(task, today):
            WorkTask.objects.filter(pk=task.pk).update(status=WorkTask.Status.CANCELLED, revision=F("revision") + 1)
    for row in steps:
        key = row.step["key"]
        values = selected.get(key)
        if values is None:
            continue
        old = row.old_task
        if old:
            if can_revise(old, today) and (not old.plan_override or values.get("replace_manual")):
                old.due_on = values.get("due")
                old.title = row.step["title"]
                old.kind = row.step["kind"]
                old.revision += 1
                old.save(update_fields=["due_on", "title", "kind", "revision"])
        else:
            planting.work_tasks.create(
                farm=planting.farm,
                title=row.step["title"],
                kind=row.step["kind"],
                due_on=values.get("due"),
                zone_id=preview["context"]["zone"],
                plan=plan,
                template_step_key=key,
            )
