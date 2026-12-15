from django.core.exceptions import ValidationError
from django.db.models import F
from django.utils.translation import gettext as _

from .models import GrowingEvent, StockUnit, TaskCompletion, TaskSeries, WorkTask
from .recurrence import materialize_after_fact

OPEN_STATES = (WorkTask.Status.OPEN, WorkTask.Status.PARTIAL)


def recorded_harvest_units(task):
    return set(
        task.completions.filter(amount__isnull=False).order_by().values_list("event__unit", flat=True).distinct()
    )


def complete_task(task, event, data):
    if task.status not in OPEN_STATES:
        raise ValidationError(_("Справу вже виконано або скасовано."))
    partial = data.get("partial_task")
    remaining = task.remaining_quantity
    amount = event.quantity if remaining is not None else None
    if remaining is not None:
        if amount is None:
            raise ValidationError(_("Вкажіть обсяг виконання цієї справи."))
        if task.kind == GrowingEvent.Kind.HARVEST:
            if not task.quantity_unit:
                units = recorded_harvest_units(task)
                if task.completed_quantity and (len(units) != 1 or not units <= set(StockUnit.values)):
                    raise ValidationError(
                        _("Попередні факти зберегли різні або невідомі одиниці. Уточніть обсяг справи.")
                    )
                task.quantity_unit = next(iter(units)) if units else event.unit
            if event.unit != task.quantity_unit or event.unit not in StockUnit.values:
                raise ValidationError(
                    _("Запишіть урожай в одиниці справи (%(unit)s).") % {"unit": task.get_quantity_unit_display()}
                )
        if amount <= 0 or amount > remaining:
            raise ValidationError(_("Обсяг виконання має бути додатним і не перевищувати залишок справи."))
        partial = amount < remaining
    TaskCompletion.objects.create(task=task, event=event, full=not partial, amount=amount)
    if amount is not None:
        task.completed_quantity += amount
    task.status = WorkTask.Status.PARTIAL if partial else WorkTask.Status.DONE
    task.revision += 1
    task.save(update_fields=["completed_quantity", "quantity_unit", "status", "revision"])
    if not partial and task.series_id and task.series.mode == TaskSeries.Mode.AFTER_FACT:
        materialize_after_fact(task.series)


def cancel_planting_work(planting):
    planting.work_tasks.filter(status__in=OPEN_STATES).update(
        status=WorkTask.Status.CANCELLED,
        revision=F("revision") + 1,
    )
    planting.taskseries_set.filter(paused=False).update(paused=True, revision=F("revision") + 1)


def revoke_open_assignments(farm, user_id):
    WorkTask.objects.filter(farm=farm, assignee_id=user_id, status__in=OPEN_STATES).update(
        assignee=None,
        needs_assignment=True,
        revision=F("revision") + 1,
    )
    farm.task_series.filter(assignee_id=user_id).update(assignee=None, revision=F("revision") + 1)
