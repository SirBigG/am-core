from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from . import geometry
from .forms import PlannerForm, PlannerModelForm
from .models import Placement, Plot, Zone


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, attrs=None):
        super().__init__(attrs=attrs, format="%Y-%m-%d")


class MapDateForm(PlannerForm):
    on = forms.DateField(label=_("Дата перегляду"), required=False, widget=DateInput)


class MapArchiveForm(PlannerForm):
    action = forms.ChoiceField(
        choices=(("archive", _("Архівувати")), ("restore", _("Відновити"))),
        widget=forms.HiddenInput,
    )
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


class RevisionForm(PlannerModelForm):
    revision = forms.IntegerField(required=False, widget=forms.HiddenInput)

    def clean_revision(self):
        revision = self.cleaned_data["revision"]
        if self.instance.pk and revision != self.instance.revision:
            raise ValidationError(
                _("Інший запис уже змінено. Відкрийте актуальну версію та повторіть редагування."),
                code="conflict",
            )
        return revision

    def save(self, commit=True):
        self.instance.revision += 1
        return super().save(commit=commit)


class PlotForm(RevisionForm):
    def clean(self):
        data = super().clean()
        country, region = data.get("country"), data.get("region")
        if region and (not country or region.country_id != country.pk):
            self.add_error("region", _("Виберіть регіон відповідної країни."))
        width, height = data.get("width"), data.get("height")
        if width is None or height is None:
            return data
        limit = geometry.MAX_DIMENSION
        if not (Decimal(".10") <= width <= limit and Decimal(".10") <= height <= limit):
            self.add_error(None, _("Розміри ділянки мають бути в межах 0,10–5000 м."))
        elif self.instance.pk:
            outline = geometry.rectangle(width, height)
            objects = self.instance.zones.filter(archived=False)
            today = timezone.localdate(timezone=ZoneInfo(self.instance.farm.timezone))
            placements = self.instance.placements.filter(Q(ends_on__isnull=True) | Q(ends_on__gt=today)).exclude(
                planting__status="cancelled"
            )
            if any(not geometry.contains(outline, item.geometry) for item in [*objects, *placements]):
                self.add_error(None, _("Нові межі залишають зону або розміщення за ділянкою."))
        return data

    class Meta:
        model = Plot
        fields = ["name", "width", "height", "country", "region", "revision"]


class GeometryForm(RevisionForm):
    shape = forms.ChoiceField(
        label=_("Форма"),
        choices=[("rectangle", _("Прямокутник")), ("circle", _("Коло")), ("polygon", _("Довільний контур"))],
    )
    coordinates = forms.CharField(
        label=_("Координати, м"),
        max_length=1600,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text=_(
            "Одна точка на рядок у форматі X; Y. Прямокутник: верхній лівий і нижній правий кути. "
            "Коло: центр і точка на краю. Довільна зона: щонайменше три вершини по контуру."
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            shape = self.instance.geometry
            self.initial["shape"] = shape["shape"]
            self.initial["coordinates"] = "\n".join(f"{x:g}; {y:g}" for x, y in shape["points"])

    def clean(self):
        data = super().clean()
        if data.get("shape") and data.get("coordinates"):
            try:
                data["geometry"] = geometry.parse_geometry(data["shape"], data["coordinates"])
            except ValidationError as error:
                self.add_error("coordinates", error)
        return data

    def save(self, commit=True):
        self.instance.geometry = self.cleaned_data["geometry"]
        return super().save(commit=commit)


class ZoneForm(GeometryForm):
    class Meta:
        model = Zone
        fields = ["name", "environment", "country", "region", "parent", "shape", "coordinates", "revision"]

    def __init__(self, *args, plot, **kwargs):
        super().__init__(*args, **kwargs)
        self.plot = plot
        # A two-level hierarchy keeps nesting and archival explicit.
        self.fields["parent"].label = _("Батьківська зона")
        self.fields["parent"].queryset = plot.zones.filter(archived=False, parent__isnull=True).exclude(
            pk=self.instance.pk
        )

    def clean(self):
        data = super().clean()
        country = data.get("country") or self.plot.country
        region = data.get("region")
        if region and (not country or region.country_id != country.pk):
            self.add_error("region", _("Виберіть регіон відповідної країни."))
        outline = data.get("geometry")
        if outline is None:
            return data
        parent = data.get("parent")
        container = parent.geometry if parent else geometry.rectangle(self.plot.width, self.plot.height)
        if not geometry.contains(container, outline):
            self.add_error("coordinates", _("Контур має залишатися в межах ділянки або батьківської зони."))
        if self.instance.pk:
            active_children = self.instance.children.filter(archived=False)
            if parent and active_children.exists():
                self.add_error("parent", _("Зона з вкладеними зонами має залишатися верхнього рівня."))
            today = timezone.localdate(timezone=ZoneInfo(self.plot.farm.timezone))
            placements = self.instance.placements.filter(Q(ends_on__isnull=True) | Q(ends_on__gt=today)).exclude(
                planting__status="cancelled"
            )
            objects = [*active_children, *placements]
            if any(not geometry.contains(outline, item.geometry) for item in objects):
                self.add_error("coordinates", _("Нова межа залишає вкладену зону або розміщення зовні."))
        return data


class PlacementForm(GeometryForm):
    submission = forms.UUIDField(required=False, widget=forms.HiddenInput, initial=uuid4)
    allow_overlap = forms.BooleanField(label=_("Підтверджую спільне розміщення"), required=False)

    class Meta:
        model = Placement
        fields = [
            "plot",
            "zone",
            "layout",
            "shape",
            "coordinates",
            "spacing_x",
            "spacing_y",
            "starts_on",
            "ends_on",
            "estimated_end",
            "allow_overlap",
            "revision",
        ]
        widgets = {"starts_on": DateInput, "ends_on": DateInput, "estimated_end": DateInput}

    def __init__(self, *args, farm, planting, **kwargs):
        super().__init__(*args, **kwargs)
        self.planting = planting
        self.fields["shape"].choices = [("point", _("Точка")), *self.fields["shape"].choices]
        self.fields["coordinates"].help_text = _(
            "Одна точка на рядок у форматі X; Y. Для одиночної точки потрібен один рядок. "
            "Прямокутник: два протилежні кути. Коло: центр і точка на краю. Контур: щонайменше три вершини."
        )
        self.fields["plot"].label = _("Ділянка")
        self.fields["plot"].queryset = farm.plots.filter(archived=False)
        self.fields["zone"].label = _("Зона")
        self.fields["zone"].queryset = Zone.objects.filter(plot__farm=farm, plot__archived=False, archived=False)

    def clean(self):
        data = super().clean()
        plot, zone, outline, start = (data.get(key) for key in ("plot", "zone", "geometry", "starts_on"))
        if not (plot and outline and start and data.get("layout")):
            return data
        if zone and zone.plot_id != plot.pk:
            self.add_error("zone", _("Зона належить іншій ділянці."))
            return data
        if outline["shape"] == "point" and data["layout"] != Placement.Layout.SINGLE:
            self.add_error("layout", _("Для точки виберіть одиночне розміщення."))
        if not geometry.contains(zone.geometry if zone else geometry.rectangle(plot.width, plot.height), outline):
            self.add_error("coordinates", _("Розміщення має залишатися в межах вибраного місця."))
        end, estimate = data.get("ends_on"), data.get("estimated_end")
        if (end and end <= start) or (estimate and estimate <= start):
            self.add_error("starts_on", _("Дата звільнення має бути пізніше за початок."))
        if not self.errors:
            try:
                data["capacity"] = geometry.grid_capacity(
                    outline,
                    data["layout"],
                    data.get("spacing_x"),
                    data.get("spacing_y"),
                )
            except ValidationError as error:
                self.add_error("spacing_x", error)
        if not data.get("allow_overlap") and geometry.placement_conflicts(plot, self.planting, outline, start, end):
            self.add_error("allow_overlap", _("Можливий перетин у часі та просторі. Підтвердьте змішане розміщення."))
        return data

    def save(self, commit=True):
        self.instance.capacity = self.cleaned_data["capacity"]
        if not self.instance.pk:
            self.instance.request_id = self.cleaned_data.get("submission")
        return super().save(commit=commit)
