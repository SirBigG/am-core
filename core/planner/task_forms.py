from uuid import uuid4

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from .forms import PlannerForm
from .growing_forms import CARE_KINDS, CHANGE_KINDS
from .map_forms import DateInput, RevisionForm
from .models import FarmRole, GrowingEvent, Planting, StockUnit, TaskSeries, WorkTask, Zone
from .tasks import recorded_harvest_units


def assignable_users(farm):
    members = farm.memberships.exclude(role=FarmRole.VIEWER).values("user_id")
    return get_user_model().objects.filter(Q(pk=farm.owner_id) | Q(pk__in=members), is_active=True).order_by("email")


def validate_harvest_target(form, data):
    if data.get("kind") != GrowingEvent.Kind.HARVEST:
        data["quantity_unit"] = ""
    elif data.get("quantity") is not None:
        unit = data.get("quantity_unit")
        if not unit:
            form.add_error("quantity_unit", _("Оберіть одиницю планового обсягу врожаю."))
        elif unit == StockUnit.PIECES and data["quantity"] % 1:
            form.add_error("quantity", _("Кількість у штуках має бути цілою."))


class TaskForm(RevisionForm):
    request_id = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)

    class Meta:
        model = WorkTask
        fields = [
            "title",
            "kind",
            "planting",
            "zone",
            "assignee",
            "due_on",
            "quantity",
            "quantity_unit",
            "note",
            "revision",
        ]
        widgets = {"due_on": DateInput, "note": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, farm, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["planting"].queryset = farm.plantings.exclude(status=Planting.Status.CANCELLED)
        self.fields["zone"].queryset = Zone.objects.filter(plot__farm=farm, archived=False, plot__archived=False)
        self.fields["assignee"].queryset = assignable_users(farm)
        self.fields["kind"].choices = [choice for choice in GrowingEvent.Kind.choices if choice[0] != "correct"]
        if self.instance.pk:
            self.fields.pop("request_id")
            if self.instance.completions.exists():
                for field in ("planting", "kind", "zone"):
                    self.fields[field].disabled = True
                self.fields["zone"].queryset = Zone.objects.filter(pk=self.instance.zone_id)
                if self.instance.kind == GrowingEvent.Kind.HARVEST and not self.instance.quantity_unit:
                    units = recorded_harvest_units(self.instance)
                    if len(units) == 1:
                        self.initial["quantity_unit"] = next(iter(units))

    def clean(self):
        data = super().clean()
        kind, qty = data.get("kind"), data.get("quantity")
        if kind and not data.get("planting") and kind not in CARE_KINDS:
            self.add_error("planting", _("Для цієї дії потрібна посадка."))
        if qty is not None:
            if qty <= self.instance.completed_quantity:
                self.add_error("quantity", _("Загальний обсяг має перевищувати виконаний."))
            elif kind in CHANGE_KINDS and qty % 1:
                self.add_error("quantity", _("Для цієї дії вкажіть ціле число рослин."))
        validate_harvest_target(self, data)
        if kind == GrowingEvent.Kind.HARVEST and qty is not None and self.instance.completed_quantity:
            unit = data.get("quantity_unit")
            if unit and recorded_harvest_units(self.instance) != {unit}:
                self.add_error("quantity_unit", _("Одиниця має збігатися з одиницею вже записаного врожаю."))
        return data


class CalendarFilter(PlannerForm):
    on = forms.DateField(label=_("Дата"), widget=DateInput, required=False)


REPEAT_KINDS = (*CARE_KINDS, GrowingEvent.Kind.FEED, GrowingEvent.Kind.HARVEST)


class TaskSeriesForm(RevisionForm):
    restart_on = forms.DateField(label=_("Новий перший строк після пропуску"), required=False, widget=DateInput)
    request_id = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    weekdays = forms.TypedMultipleChoiceField(
        label=_("Дні тижня"),
        choices=list(enumerate([_("Пн"), _("Вт"), _("Ср"), _("Чт"), _("Пт"), _("Сб"), _("Нд")])),
        coerce=int,
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = TaskSeries
        fields = [
            "title",
            "kind",
            "planting",
            "zone",
            "assignee",
            "quantity",
            "quantity_unit",
            "note",
            "starts_on",
            "ends_on",
            "mode",
            "interval",
            "weekdays",
            "paused",
            "revision",
        ]
        widgets = {"starts_on": DateInput, "ends_on": DateInput, "note": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, farm, today, **kwargs):
        super().__init__(*args, **kwargs)
        self.today = today
        self.fields["planting"].queryset = farm.plantings.filter(status__in=["planned", "active"])
        self.fields["zone"].queryset = Zone.objects.filter(plot__farm=farm, archived=False, plot__archived=False)
        self.fields["assignee"].queryset = assignable_users(farm)
        self.fields["kind"].choices = [choice for choice in GrowingEvent.Kind.choices if choice[0] in REPEAT_KINDS]
        self.fields["interval"].min_value = 1
        self.fields["interval"].max_value = 366
        self.restarting = bool(
            self.instance.pk
            and self.instance.mode == TaskSeries.Mode.AFTER_FACT
            and self.instance.paused
            and not self.instance.occurrences.filter(status__in=["open", "partial"]).exists()
            and self.instance.occurrences.filter(schedule_override=True, status=WorkTask.Status.CANCELLED).exists()
        )
        if not self.restarting:
            self.fields.pop("restart_on")
        if self.instance.pk:
            self.fields.pop("request_id")
            if self.instance.occurrences.exists():
                self.fields["mode"].disabled = True
                self.fields["starts_on"].disabled = True

    def clean(self):
        data = super().clean()
        start, end, mode = data.get("starts_on"), data.get("ends_on"), data.get("mode")
        if start and not self.instance.pk and (start < self.today or (start - self.today).days > 365):
            self.add_error("starts_on", _("Перший строк має бути в наступних 365 днях."))
        if start and end and not 0 <= (end - start).days <= 365:
            self.add_error("ends_on", _("Межа серії — не пізніше ніж через 365 днів після першого строку."))
        if mode == TaskSeries.Mode.WEEKLY and not data.get("weekdays"):
            self.add_error("weekdays", _("Оберіть щонайменше один день тижня."))
        if self.restarting and not data.get("paused"):
            restart = data.get("restart_on")
            if not restart or not (end and self.today <= restart <= end):
                self.add_error("restart_on", _("Оберіть новий строк у межах дії серії."))
        if data.get("interval") is not None and not 1 <= data["interval"] <= 366:
            self.add_error("interval", _("Вкажіть крок від 1 до 366 днів."))
        if data.get("quantity") is not None and data["quantity"] <= 0:
            self.add_error("quantity", _("Обсяг має бути додатним."))
        validate_harvest_target(self, data)
        return data
