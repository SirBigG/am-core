from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db.models import F
from django.utils import timezone

from .models import TaskSeries, WorkTask

OPEN_STATES = (WorkTask.Status.OPEN, WorkTask.Status.PARTIAL)


def series_today(series):
    return timezone.localdate(timezone=ZoneInfo(series.timezone))


def occurrence_defaults(series, scheduled):
    return {
        "farm": series.farm,
        "title": series.title,
        "kind": series.kind,
        "planting_id": series.planting_id,
        "zone_id": series.zone_id,
        "assignee_id": series.assignee_id,
        "note": series.note,
        "quantity": series.quantity,
        "quantity_unit": series.quantity_unit,
        "due_on": scheduled,
    }


def materialize_series(series, *, today=None, edit_future=False):
    """Call under the owning farm lock."""
    today = today or series_today(series)
    horizon = min(series.ends_on, today + timedelta(days=30))
    if series.paused or (series.planting_id and series.planting.status in ("completed", "cancelled")):
        suppress_future(series, today)
        return 0
    if series.mode == TaskSeries.Mode.AFTER_FACT:
        return materialize_after_fact(series)
    cursor = max(series.starts_on, series.rule_from or series.starts_on)
    expected = []
    while cursor <= horizon:
        matches = (
            (cursor - series.starts_on).days % series.interval == 0
            if series.mode == TaskSeries.Mode.INTERVAL
            else cursor.weekday() in series.weekdays
        )
        if matches:
            expected.append(cursor)
        cursor += timedelta(days=1)
    if edit_future:
        suppress_future(series, today, keep=expected)
    existing = {task.occurrence_on: task for task in series.occurrences.filter(occurrence_on__in=expected)}
    created = []
    for scheduled in expected:
        task = existing.get(scheduled)
        if task is None:
            created.append(WorkTask(series=series, occurrence_on=scheduled, **occurrence_defaults(series, scheduled)))
        elif not task.schedule_override and (
            task.series_suppressed or (edit_future and task.status == WorkTask.Status.OPEN)
        ):
            for field, value in occurrence_defaults(series, scheduled).items():
                setattr(task, field, value)
            task.series_suppressed = False
            task.status = WorkTask.Status.OPEN
            task.revision += 1
            task.save(
                update_fields=[
                    "title",
                    "kind",
                    "planting",
                    "zone",
                    "assignee",
                    "note",
                    "quantity",
                    "quantity_unit",
                    "due_on",
                    "series_suppressed",
                    "status",
                    "revision",
                ]
            )
    WorkTask.objects.bulk_create(created)
    return len(created)


def suppress_future(series, today, *, keep=()):
    series.occurrences.filter(
        occurrence_on__gte=today,
        status=WorkTask.Status.OPEN,
        schedule_override=False,
    ).exclude(occurrence_on__in=keep).update(
        series_suppressed=True,
        status=WorkTask.Status.CANCELLED,
        revision=F("revision") + 1,
    )


def materialize_after_fact(series):
    if series.paused or series.occurrences.filter(status__in=OPEN_STATES).exists():
        return 0
    recent = series.occurrences.filter(series_suppressed=False).order_by("-occurrence_on").first()
    if recent is None:
        scheduled = series.starts_on
    elif recent.status == WorkTask.Status.DONE:
        completion = recent.completions.filter(full=True).select_related("event").first()
        if completion is None:
            return 0
        scheduled = completion.event.happened_on + timedelta(days=series.interval)
    else:
        return 0
    # Finishing early may put the next date on the same nominal day. Use an
    # independent occurrence identity while preserving the explicit due date.
    occurrence = max(scheduled, recent.occurrence_on + timedelta(days=1)) if recent else scheduled
    if scheduled <= series.ends_on:
        defaults = occurrence_defaults(series, scheduled)
        task, created = series.occurrences.get_or_create(occurrence_on=occurrence, defaults=defaults)
        if not created and task.series_suppressed:
            task.status = WorkTask.Status.OPEN
            task.series_suppressed = False
            task.revision += 1
            task.save(update_fields=["status", "series_suppressed", "revision"])
        return int(created)
    return 0


def restart_after_skip(series, due):
    identity = series.occurrences.order_by("-occurrence_on").values_list("occurrence_on", flat=True).first()
    occurrence = max(due, identity + timedelta(days=1)) if identity else due
    return series.occurrences.create(occurrence_on=occurrence, **occurrence_defaults(series, due))
