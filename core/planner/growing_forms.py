from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps

from core.classifier.models import Category

from .forms import PlannerForm, PlannerModelForm
from .map_forms import DateInput
from .models import GrowingEvent, Planting, PlantingPart, StockPacket, StockUnit, Zone
from .stock import event_usage_balances, stores_for, usable_packets

FACT_KIND = GrowingEvent.Kind
CARE_KINDS = (FACT_KIND.WATER, FACT_KIND.INSPECT, FACT_KIND.NOTE)
START_KINDS = (FACT_KIND.PLANT, FACT_KIND.SOW)
CHANGE_KINDS = (*START_KINDS, FACT_KIND.EMERGE, FACT_KIND.TRANSPLANT, FACT_KIND.LOSS, FACT_KIND.FINISH)


def crops():
    return (
        Category.objects.filter(is_active=True)
        .filter(Q(entity__kind="crop", entity__state="active") | Q(parent__is_diary_species_parent=True))
        .order_by("value")
    )


class PlantingForm(PlannerModelForm):
    request_id = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    existing = forms.BooleanField(label=_("Вже росте"), required=False)
    stage = forms.ChoiceField(label=_("Відомий етап"), choices=PlantingPart.Stage.choices, required=False)
    actual_quantity = forms.IntegerField(label=_("Поточна кількість"), min_value=1, max_value=2**31 - 1, required=False)
    approximate = forms.BooleanField(label=_("Поточна кількість приблизна"), required=False)

    class Meta:
        model = Planting
        fields = ["title", "crop", "crop_name", "variety_name", "season", "planned_on", "planned_quantity"]
        widgets = {"planned_on": DateInput}
        labels = {"crop": _("Культура в каталозі"), "crop_name": _("Власна назва культури")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["crop"].queryset = crops()
        self.fields["crop_name"].required = False
        if self.instance.pk:
            for field in ("existing", "stage", "actual_quantity", "approximate", "request_id"):
                self.fields.pop(field)
            if self.instance.status != Planting.Status.PLANNED:
                for field in ("crop", "crop_name", "variety_name"):
                    self.fields[field].disabled = True
                    if field == "crop":
                        self.fields[field].queryset = Category.objects.filter(pk=self.instance.crop_id)

    def clean_crop_name(self):
        crop = self.cleaned_data.get("crop")
        value = self.cleaned_data["crop_name"]
        if crop:
            return value or crop.value[:120]
        if not value:
            raise ValidationError(_("Виберіть культуру або введіть власну назву."))
        return value


class FactForm(PlannerForm):
    task_revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    allow_overlap = forms.BooleanField(label=_("Підтверджую змішане розміщення"), required=False)
    request_id = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    kind = forms.ChoiceField(label=_("Що відбулося"), choices=FACT_KIND.choices)
    happened_on = forms.DateField(label=_("Дата події"), widget=DateInput)
    part = forms.ModelChoiceField(label=_("Частина посадки"), queryset=PlantingPart.objects.none(), required=False)
    zone = forms.ModelChoiceField(label=_("Місце або зона призначення"), queryset=Zone.objects.none(), required=False)
    zones = forms.ModelMultipleChoiceField(
        label=_("Кілька зон для догляду"),
        queryset=Zone.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text=_("Для поливу, огляду або нотатки можна вибрати до 20 зон."),
    )
    quantity = forms.DecimalField(
        label=_("Фактична кількість"),
        min_value=0,
        max_digits=12,
        decimal_places=3,
        required=False,
        help_text=_("Порожнє значення означає, що кількість невідома або не застосовується."),
    )
    unit = forms.ChoiceField(label=_("Одиниця"), choices=[("", "---------"), *StockUnit.choices], required=False)
    approximate = forms.BooleanField(label=_("Приблизна кількість"), required=False)
    whole_part = forms.BooleanField(label=_("Пересаджено всю вибрану частину"), required=False)
    note = forms.CharField(
        label=_("Нотатка або причина"), max_length=4000, widget=forms.Textarea(attrs={"rows": 3}), required=False
    )
    change_quantity = forms.BooleanField(label=_("Уточнити кількість або позначити її невідомою"), required=False)
    stop_work = forms.BooleanField(
        label=_("Скасувати майбутні невиконані справи після завершення циклу"), required=False
    )
    void_start = forms.BooleanField(label=_("Анулювати помилковий посів або висадку"), required=False)
    partial_task = forms.BooleanField(label=_("Залишити справу частково виконаною"), required=False)
    photo = forms.ImageField(
        label=_("Фото"),
        required=False,
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    def __init__(
        self,
        *args,
        farm,
        planting,
        today,
        kind=None,
        correction=None,
        task=None,
        user=None,
        continue_start=False,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.today = today
        self.planting = planting
        self.correction = correction
        self.task = task
        if task is None:
            self.fields.pop("task_revision")
        else:
            self.initial["task_revision"] = task.revision
            if task.kind == FACT_KIND.HARVEST and task.quantity_unit and task.quantity is not None:
                self.fields["unit"].initial = task.quantity_unit
        if not planting or correction or kind not in (None, *START_KINDS, FACT_KIND.TRANSPLANT):
            self.fields.pop("allow_overlap")
        if not planting or correction or kind not in (None, FACT_KIND.TRANSPLANT):
            self.fields.pop("whole_part")
        self.stock_fields = []
        if kind != FACT_KIND.FINISH:
            self.fields.pop("stop_work")
        if not correction or correction.kind not in (FACT_KIND.HARVEST, FACT_KIND.EMERGE, *START_KINDS):
            self.fields.pop("change_quantity")
        if not correction or correction.kind not in START_KINDS:
            self.fields.pop("void_start")
        if task is None or task.quantity is not None:
            self.fields.pop("partial_task")
        zones = Zone.objects.filter(plot__farm=farm, archived=False, plot__archived=False).select_related("plot")
        self.fields["zone"].queryset = zones
        self.fields["zones"].queryset = zones
        if task and task.zone_id:
            self.fields["zone"].disabled = True
            self.fields.pop("zones")
        if planting:
            self.fields["part"].queryset = planting.parts.all().order_by("pk")
            kinds = [item for item in FACT_KIND.choices if item[0] != FACT_KIND.CORRECT]
            if planting.status != Planting.Status.PLANNED and not continue_start:
                kinds = [item for item in kinds if item[0] not in START_KINDS]
            self.fields["kind"].choices = kinds
        else:
            self.fields.pop("part")
            self.fields["kind"].choices = [item for item in FACT_KIND.choices if item[0] in CARE_KINDS]
        if correction:
            self.fields["kind"].choices = [(FACT_KIND.CORRECT, FACT_KIND.CORRECT.label)]
            for field in ("part", "zone", "zones", "whole_part"):
                self.fields.pop(field, None)
            kind = FACT_KIND.CORRECT
            store_ids = set(stores_for(user, "manage").filter(farms=farm).values_list("pk", flat=True))
            for packet_id, (packet, amount) in event_usage_balances(correction).items():
                if packet.store_id in store_ids:
                    name = f"stock_amount_{packet_id}"
                    self.fields[name] = forms.DecimalField(
                        label=_("Уточнена витрата: %(packet)s") % {"packet": packet},
                        min_value=0,
                        max_digits=12,
                        decimal_places=3,
                        required=False,
                        initial=amount,
                        widget=forms.NumberInput(attrs={"class": "ag-input"}),
                    )
                    self.stock_fields.append((packet_id, name))
        if kind is not None:
            self.fields["kind"].initial = kind
            self.fields["kind"].disabled = True
        elif self.fields["kind"].choices:
            self.fields["kind"].initial = self.fields["kind"].choices[0][0]

        # A selectable action uses the same fields as the corresponding fixed-action
        # form. Render the relevant controls initially, then follow changes on the
        # client; clean() independently enforces the action on the server.
        if kind is None:
            for name, kinds in (
                ("whole_part", (FACT_KIND.TRANSPLANT,)),
                ("allow_overlap", (*START_KINDS, FACT_KIND.TRANSPLANT)),
            ):
                if name in self.fields:
                    field = self.fields[name]
                    field.fact_kinds = " ".join(kinds)
                    field.fact_hidden = self["kind"].value() not in kinds

    def clean_task_revision(self):
        revision = self.cleaned_data["task_revision"]
        if revision != self.task.revision:
            raise ValidationError(_("Справу змінено. Відкрийте актуальну форму виконання."))
        return revision

    def clean_photo(self):
        upload = self.cleaned_data["photo"]
        if not upload:
            return None
        if upload.size > 6 * 1024 * 1024:
            raise ValidationError(_("Фото має бути не більше 6 МБ."))
        try:
            upload.seek(0)
            with Image.open(upload) as photo:
                if photo.format not in {"JPEG", "PNG", "WEBP"} or photo.width * photo.height > 16_000_000:
                    raise ValidationError(_("Виберіть JPEG, PNG або WebP до 16 мегапікселів."))
                photo = ImageOps.exif_transpose(photo).convert("RGB")
                photo.thumbnail((1600, 1600))
                output = BytesIO()
                photo.save(output, "JPEG", quality=85, optimize=True)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise ValidationError(_("Не вдалося прочитати фото.")) from error
        return output.getvalue()

    def clean(self):
        data = super().clean()
        kind, happened = data.get("kind"), data.get("happened_on")
        if kind != FACT_KIND.TRANSPLANT:
            data.pop("whole_part", None)
        if kind not in (*START_KINDS, FACT_KIND.TRANSPLANT):
            data.pop("allow_overlap", None)
        if happened and happened > self.today:
            self.add_error("happened_on", _("Фактична дата не може бути в майбутньому."))
        if kind in (FACT_KIND.FINISH, FACT_KIND.CORRECT) and not data.get("note"):
            self.add_error("note", _("Вкажіть причину."))
        qty = data.get("quantity")
        if kind in CHANGE_KINDS and qty is not None:
            if qty % 1:
                self.add_error("quantity", _("Кількість рослин має бути цілою."))
            elif qty > 2**31 - 1:
                self.add_error("quantity", _("Кількість рослин завелика."))
            elif not qty and kind in (FACT_KIND.PLANT, FACT_KIND.TRANSPLANT, FACT_KIND.LOSS):
                self.add_error("quantity", _("Вкажіть додатну кількість."))
        if kind == FACT_KIND.HARVEST and qty is not None and not data.get("unit"):
            self.add_error("unit", _("Оберіть одиницю врожаю."))
        if data.get("unit") == StockUnit.PIECES and qty is not None and qty % 1:
            self.add_error("quantity", _("Кількість у штуках має бути цілою."))
        if kind == FACT_KIND.TRANSPLANT and not data.get("zone"):
            self.add_error("zone", _("Оберіть зону призначення."))
        if self.correction:
            data["stock_quantities"] = {
                packet_id: data[name]
                for packet_id, name in self.stock_fields
                if data.get(name) is not None and name in self.changed_data
            }
        zones = data.get("zones")
        if zones and (kind not in CARE_KINDS or data.get("zone") or zones.count() > 20 or qty is not None):
            self.add_error(
                "zones",
                _("Для поливу, огляду чи нотатки виберіть до 20 зон без обсягу. Для одного місця можна вказати обсяг."),
            )
        return data


class UsageForm(PlannerForm):
    packet = forms.ModelChoiceField(label=_("Пачка"), queryset=StockPacket.objects.none())
    amount = forms.DecimalField(
        label=_("Витрата в одиницях пачки"), min_value=Decimal(".001"), max_digits=12, decimal_places=3
    )
    approximate = forms.BooleanField(label=_("Приблизно"), required=False)

    def __init__(self, *args, user, farm, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["packet"].queryset = usable_packets(user, farm)


class UsageFormSet(forms.BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        ids = [row["packet"].pk for row in self.cleaned_data if row]
        if len(set(ids)) != len(ids):
            raise ValidationError(_("Вкажіть кожну пачку лише один раз."))


UsageForms = forms.formset_factory(
    UsageForm, formset=UsageFormSet, extra=5, max_num=5, validate_max=True, absolute_max=5
)
