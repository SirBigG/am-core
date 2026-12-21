from uuid import UUID, uuid4

from django import forms
from django.core import signing
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


class CreationSubmission(forms.CharField):
    """One server-issued creation intent, scoped to the current actor and
    target."""

    salt = "planner.creation-submission"
    invalid_message = _("Не вдалося підтвердити намір створення. Перевірте дані та збережіть знову.")

    def __init__(self, *, user, farm, operation, plot=None):
        self.scope = [str(user.pk), str(farm.pk), operation, str(plot.pk) if plot else None]
        super().__init__(
            widget=forms.HiddenInput(attrs={"data-creation-submission": ""}),
            initial=lambda: signing.dumps([self.scope, uuid4().hex], salt=self.salt),
            max_length=512,
            error_messages={"required": self.invalid_message},
        )

    def clean(self, value):
        token = super().clean(value)
        try:
            scope, request_id = signing.loads(token, salt=self.salt)
            if scope == self.scope:
                return UUID(hex=request_id)
        except signing.BadSignature, ValueError, TypeError, AttributeError:
            pass
        raise ValidationError(self.invalid_message, code="invalid")

    def bound_data(self, data, initial):
        try:
            self.clean(data)
        except ValidationError:
            # Recover a stale or damaged form without discarding its visible inputs.
            # The invalid POST still fails; the next explicit submit has a fresh intent.
            return initial
        return data


def creation_replay(form, queryset, *, user, farm, operation, plot=None):
    """Attach the intent field and recover a previous result under the farm
    write lock."""
    field = CreationSubmission(user=user, farm=farm, operation=operation, plot=plot)
    form.fields["submission"] = field
    if form.is_bound:
        try:
            request_id = field.clean(form.data.get(form.add_prefix("submission")))
        except ValidationError:
            # Normal form validation displays the error and prevents creation.
            return None
        return queryset.filter(request_id=request_id).first()
    return None
