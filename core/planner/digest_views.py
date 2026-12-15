from datetime import time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .access import private_view
from .digest import CONFIRM_SALT, UNSUBSCRIBE_SALT, assigned_due, send_confirmation
from .forms import PlannerModelForm
from .models import DigestPreference
from .views import page


class LocalTimeInput(forms.TimeInput):
    input_type = "time"


class DigestForm(PlannerModelForm):
    class Meta:
        model = DigestPreference
        fields = ["enabled", "timezone", "delivery_time"]
        widgets = {"delivery_time": LocalTimeInput(format="%H:%M")}
        help_texts = {"timezone": _("Наприклад, Europe/Kyiv або Europe/Madrid.")}

    def clean_timezone(self):
        value = self.cleaned_data["timezone"]
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise forms.ValidationError(_("Вкажіть дійсний часовий пояс IANA.")) from error
        return value


@private_view(methods=("GET", "HEAD"))
def work_center(request):
    entries = assigned_due(request.user).select_related("farm", "planting")
    return page(
        request,
        "work_center",
        _("Мої справи"),
        tasks=Paginator(entries, 30).get_page(request.GET.get("page")),
    )


@private_view
def digest_settings(request):
    user = request.user
    pref = DigestPreference.objects.filter(user=user).first() or DigestPreference(
        user=user,
        timezone=settings.PLANNER_TIME_ZONE,
        delivery_time=time(8),
    )
    form = DigestForm(request.POST if request.method == "POST" else None, instance=pref)
    if request.method == "POST" and form.is_valid():
        values = form.cleaned_data
        address = user.email or ""
        if values["enabled"] and not address:
            form.add_error("enabled", _("Додайте email у профілі."))
        else:
            with transaction.atomic():
                saved, _created = DigestPreference.objects.select_for_update().get_or_create(
                    user=user,
                    defaults={"delivery_time": values["delivery_time"]},
                )
                email_changed = saved.email.casefold() != address.casefold()
                if email_changed or not values["enabled"]:
                    saved.confirmation_nonce = uuid4()
                    saved.confirmed_at = None
                saved.email = address
                saved.enabled = values["enabled"]
                saved.timezone = values["timezone"]
                saved.delivery_time = values["delivery_time"]
                now = timezone.now()
                send_link = bool(
                    saved.enabled
                    and not saved.confirmed_at
                    and settings.PLANNER_DIGEST_ENABLED
                    and (
                        saved.confirmation_requested_at is None
                        or now - saved.confirmation_requested_at >= timedelta(minutes=5)
                    )
                )
                if send_link:
                    saved.confirmation_requested_at = now
                saved.save()
            if send_link:
                try:
                    sent = send_confirmation(saved)
                except Exception:
                    sent = 0
                if not sent:
                    messages.warning(
                        request, _("Лист підтвердження не надіслано. Спробуйте зберегти налаштування пізніше.")
                    )
            return redirect("planner:digest-settings")
    return page(
        request,
        "digest_settings",
        _("Email-дайджест"),
        form=form,
        preference=pref,
        channel_available=settings.PLANNER_DIGEST_ENABLED,
    )


@private_view
def digest_confirm(request, token):
    try:
        public_id, nonce = signing.loads(token, salt=CONFIRM_SALT, max_age=24 * 60 * 60)
    except signing.BadSignature as error:
        raise Http404 from error
    query = DigestPreference.objects.filter(
        user=request.user, public_id=public_id, confirmation_nonce=nonce, enabled=True
    )
    if request.method == "POST":
        with transaction.atomic():
            pref = get_object_or_404(query.select_for_update())
            if not pref.email or pref.email.casefold() != (request.user.email or "").casefold():
                raise Http404
            pref.confirmed_at = timezone.now()
            pref.save(update_fields=["confirmed_at"])
        return redirect("planner:digest-settings")
    get_object_or_404(query)
    return page(request, "digest_confirm", _("Підтвердити email-дайджест"))


@never_cache
@require_http_methods(("GET", "HEAD", "POST"))
def digest_unsubscribe(request, token):
    try:
        public_id = signing.loads(token, salt=UNSUBSCRIBE_SALT)
    except signing.BadSignature as error:
        raise Http404 from error
    prefs = DigestPreference.objects.filter(public_id=public_id)
    get_object_or_404(prefs)
    if request.method == "POST":
        prefs.update(enabled=False, confirmed_at=None, confirmation_nonce=uuid4())
    return render(request, "planner/unsubscribe.html", {"complete": request.method == "POST"})
