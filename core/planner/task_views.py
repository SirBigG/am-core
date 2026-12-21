from datetime import timedelta

from django.core.paginator import Paginator
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _

from .access import WORK_ROLES, farm_view
from .geometry import occupancy_after
from .growing_views import apply_fact_form, event_list
from .maps import farm_today
from .models import Placement, Planting, TaskSeries, WorkTask
from .recurrence import materialize_series, restart_after_skip
from .task_forms import CalendarFilter, TaskForm, TaskSeriesForm
from .tasks import OPEN_STATES
from .views import page


def work_list(query):
    return query.select_related("planting", "zone", "assignee", "series")


@farm_view(methods=("GET", "HEAD"))
def task_list(request, farm, role):
    today = farm_today(farm)
    query = work_list(farm.work_tasks.all())
    state = request.GET.get("state")
    if state == "all":
        pass
    elif state in WorkTask.Status.values:
        query = query.filter(status=state)
    else:
        query = query.filter(status__in=OPEN_STATES)
    if request.GET.get("mine") == "1":
        query = query.filter(assignee=request.user)
    return page(
        request,
        "tasks",
        _("Справи"),
        farm=farm,
        role=role,
        state=state,
        today=today,
        tasks=Paginator(query, 30).get_page(request.GET.get("page")),
    )


@farm_view(methods=("GET", "HEAD"))
def task_detail(request, farm, role, task_id):
    task = get_object_or_404(work_list(farm.work_tasks.all()), pk=task_id)
    return page(
        request,
        "task",
        task.title,
        farm=farm,
        role=role,
        task=task,
        task_open=task.status in OPEN_STATES,
        events=event_list(farm.growing_events.filter(task_completion__task=task)),
    )


@farm_view(read_roles=WORK_ROLES)
def task_edit(request, farm, role, task_id=None):
    task = get_object_or_404(farm.work_tasks, pk=task_id, status__in=OPEN_STATES) if task_id else WorkTask(farm=farm)
    back_url = reverse("planner:task", args=[farm.pk, task.pk]) if task.pk else reverse("planner:tasks", args=[farm.pk])
    default_planting = request.GET.get("planting", "")
    default_planting = default_planting if default_planting.isdecimal() else None
    form = TaskForm(
        request.POST if request.method == "POST" else None,
        farm=farm,
        instance=task,
        initial={"planting": default_planting},
    )
    if request.method == "POST" and form.is_valid():
        if task.pk:
            task.needs_assignment = task.needs_assignment and not task.assignee_id
            task.schedule_override = task.schedule_override or bool(task.series_id)
            task.plan_override = task.plan_override or bool(task.plan_id)
        else:
            task.request_id = form.cleaned_data["request_id"]
            replay = farm.work_tasks.filter(request_id=task.request_id).first()
            if replay:
                return redirect("planner:task", farm_id=farm.pk, task_id=replay.pk)
        form.save()
        return redirect("planner:task", farm_id=farm.pk, task_id=task.pk)
    return page(
        request,
        "form",
        _("Редагувати справу") if task_id else _("Нова справа"),
        farm=farm,
        role=role,
        form=form,
        back_url=back_url,
    )


@farm_view(read_roles=WORK_ROLES)
def task_cancel(request, farm, role, task_id):
    task = get_object_or_404(farm.work_tasks, pk=task_id, status__in=OPEN_STATES)
    back_url = reverse("planner:task", args=[farm.pk, task.pk])
    if request.method == "POST":
        task.status = WorkTask.Status.CANCELLED
        task.revision += 1
        task.schedule_override = bool(task.series_id)
        task.plan_override = bool(task.plan_id)
        task.save(update_fields=["status", "revision", "schedule_override", "plan_override"])
        if task.series_id and task.series.mode == TaskSeries.Mode.AFTER_FACT:
            task.series.paused = True
            task.series.revision += 1
            task.series.save(update_fields=["paused", "revision"])
        return redirect(back_url)
    return page(
        request,
        "confirm",
        _("Скасувати справу"),
        farm=farm,
        role=role,
        subject=task,
        back_url=back_url,
        consequence=_("Уже збережені факти залишаться в історії."),
    )


@farm_view(read_roles=WORK_ROLES)
def task_fact(request, farm, role, task_id):
    task = get_object_or_404(work_list(farm.work_tasks.all()), pk=task_id)
    return apply_fact_form(request, farm, role, task.planting, task=task)


@farm_view(methods=("GET", "HEAD"))
def calendar(request, farm, role):
    today = farm_today(farm)
    date_form = CalendarFilter(request.GET)
    selected = date_form.cleaned_data["on"] if date_form.is_valid() and date_form.cleaned_data["on"] else today
    if selected.year < 2 or selected.year > 9998:
        selected = today
    start = selected - timedelta(days=selected.weekday())
    end = start + timedelta(days=7)
    days = {
        start + timedelta(days=offset): {"tasks": [], "facts": [], "plantings": [], "forecasts": []}
        for offset in range(7)
    }
    for task in work_list(farm.work_tasks.filter(due_on__gte=start, due_on__lt=end).exclude(status="cancelled")):
        days[task.due_on]["tasks"].append(task)
    mode = request.GET.get("mode")
    if mode != "board":
        for event in event_list(farm.growing_events.filter(happened_on__gte=start, happened_on__lt=end)):
            days[event.happened_on]["facts"].append(event)
        for planting in farm.plantings.filter(planned_on__gte=start, planned_on__lt=end).exclude(status="cancelled"):
            days[planting.planned_on]["plantings"].append(planting)
        forecasts = (
            Placement.objects.filter(
                occupancy_after(today),
                Q(ends_on__isnull=True) | Q(estimated_end__lte=F("ends_on")),
                planting__farm=farm,
                planting__status__in=(Planting.Status.PLANNED, Planting.Status.ACTIVE),
                estimated_end__gte=start,
                estimated_end__lt=end,
            )
            .order_by("planting__title", "planting_id", "estimated_end")
            .values_list("planting_id", "planting__title", "estimated_end")
            .distinct()
        )
        for pk, title, estimate in forecasts:
            days[estimate]["forecasts"].append((pk, title))
    return page(
        request,
        "calendar",
        _("Тижнева дошка") if mode == "board" else _("Календар"),
        farm=farm,
        role=role,
        date_form=date_form,
        days=days.items(),
        mode=mode,
        previous=start - timedelta(days=7),
        following=end,
    )


def overview_context(farm):
    today = farm_today(farm)
    available = farm.work_tasks.filter(status__in=OPEN_STATES)
    return {
        "today": today,
        "due_tasks": work_list(available.filter(Q(due_on__lte=today + timedelta(days=7)) | Q(due_on__isnull=True)))[:8],
        "overdue_count": available.filter(due_on__lt=today).count(),
        "active_plantings": farm.plantings.filter(status=Planting.Status.ACTIVE).count(),
        "plot_count": farm.plots.filter(archived=False).count(),
        "events": event_list(farm.growing_events.all())[:5],
    }


@farm_view(methods=("GET", "HEAD"))
def series_list(request, farm, role):
    return page(
        request,
        "series",
        _("Повторювані справи"),
        farm=farm,
        role=role,
        series_list=farm.task_series.all(),
    )


@farm_view(read_roles=WORK_ROLES)
def series_edit(request, farm, role, series_id=None):
    series = (
        get_object_or_404(farm.task_series, pk=series_id)
        if series_id
        else TaskSeries(farm=farm, timezone=farm.timezone)
    )
    today = farm_today(farm)
    form = TaskSeriesForm(
        request.POST if request.method == "POST" else None,
        farm=farm,
        today=today,
        instance=series,
        initial={"starts_on": today, "ends_on": today + timedelta(days=30)},
    )
    back_url = reverse("planner:series", args=[farm.pk])
    if request.method == "POST" and form.is_valid():
        if not series_id:
            series.request_id = form.cleaned_data["request_id"]
            if farm.task_series.filter(request_id=series.request_id).exists():
                return redirect(back_url)
        if series_id and series.mode != TaskSeries.Mode.AFTER_FACT:
            series.rule_from = today
        form.save()
        if form.restarting and not series.paused:
            restart_after_skip(series, form.cleaned_data["restart_on"])
        else:
            materialize_series(series, edit_future=bool(series_id))
        return redirect(back_url)
    return page(
        request,
        "form",
        _("Редагувати серію") if series_id else _("Нова серія"),
        farm=farm,
        role=role,
        form=form,
        back_url=back_url,
    )
