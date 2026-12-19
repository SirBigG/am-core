from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Farm, Invitation, Membership


class PlannerFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if widget.is_hidden or isinstance(
                widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple, forms.RadioSelect)
            ):
                continue
            if isinstance(widget, forms.FileInput):
                component = "ag-file"
            elif isinstance(widget, forms.Select):
                component = "ag-select"
            elif isinstance(widget, forms.Textarea):
                component = "ag-input ag-textarea"
            else:
                component = "ag-input"
            widget.attrs["class"] = " ".join(filter(None, (widget.attrs.get("class"), component)))


class PlannerForm(PlannerFormMixin, forms.Form):
    pass


class PlannerModelForm(PlannerFormMixin, forms.ModelForm):
    pass


class FarmForm(PlannerModelForm):
    class Meta:
        model = Farm
        fields = ["name", "timezone"]
        help_texts = {"timezone": _("Наприклад, Europe/Kyiv або Europe/Madrid.")}

    def clean_timezone(self):
        value = self.cleaned_data["timezone"]
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise forms.ValidationError(_("Вкажіть дійсний часовий пояс IANA.")) from error
        return value


class FarmCreateForm(FarmForm):
    submission = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)


class InvitationForm(PlannerModelForm):
    class Meta:
        model = Invitation
        fields = ["email", "role"]


class MembershipForm(PlannerModelForm):
    class Meta:
        model = Membership
        fields = ["role"]
