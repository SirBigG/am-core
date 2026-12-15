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
            if not widget.is_hidden and not isinstance(widget, (forms.CheckboxSelectMultiple, forms.RadioSelect)):
                widget.attrs.setdefault(
                    "class", "form-check-input" if isinstance(widget, forms.CheckboxInput) else "form-control"
                )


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
