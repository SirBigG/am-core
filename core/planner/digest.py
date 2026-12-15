from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.core.mail import get_connection, send_mail
from django.db import transaction
from django.db.models import DateField, DateTimeField, Exists, F, Func, OuterRef, Q, Value
from django.db.models.functions import Cast
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import DigestDelivery, DigestPreference, Farm, FarmRole, Membership, WorkTask
from .tasks import OPEN_STATES

CONFIRM_SALT = "agromega.planner.digest.confirm"
UNSUBSCRIBE_SALT = "agromega.planner.digest.unsubscribe"


def assigned_due(user, now=None):
    if not user.is_active:
        return WorkTask.objects.none()
    now = now or timezone.now()
    membership = Membership.objects.filter(
        farm_id=OuterRef("farm_id"),
        user=user,
        role__in=(FarmRole.MEMBER, FarmRole.MANAGER),
    )
    farm_day = Cast(
        Func(F("farm__timezone"), Value(now), function="timezone", output_field=DateTimeField()),
        output_field=DateField(),
    )
    return WorkTask.objects.filter(assignee=user, status__in=OPEN_STATES, due_on__lte=farm_day).filter(
        Q(farm__owner=user) | Exists(membership)
    )


def absolute_url(name, **kwargs):
    return f"{settings.SITE_URL.rstrip('/')}{reverse(name, kwargs=kwargs)}"


def confirmation_key(pref):
    return signing.dumps([str(pref.public_id), str(pref.confirmation_nonce)], salt=CONFIRM_SALT)


def unsubscribe_key(pref):
    return signing.dumps(str(pref.public_id), salt=UNSUBSCRIBE_SALT)


def send_confirmation(pref):
    url = absolute_url("planner:digest-confirm", token=confirmation_key(pref))
    return send_mail(
        _("Підтвердження дайджесту AgroMega"),
        _("Підтвердьте отримання дайджесту у планері: %(url)s") % {"url": url},
        settings.DEFAULT_FROM_EMAIL,
        [pref.email],
        connection=get_connection(timeout=10),
    )


def subscribed(pref):
    return (
        pref.enabled
        and pref.confirmed_at
        and pref.user.is_active
        and pref.email
        and pref.email.casefold() == (pref.user.email or "").casefold()
    )


def ready_local_day(pref, now):
    local = now.astimezone(ZoneInfo(pref.timezone))
    return local.date() if local.time() >= pref.delivery_time else None


def deliver(pref_id, now):
    """Reserve durably before transport; a reserved or unknown delivery is
    never resent blindly."""
    with transaction.atomic():
        pref = DigestPreference.objects.select_for_update(of=("self",)).select_related("user").get(pk=pref_id)
        day = ready_local_day(pref, now) if subscribed(pref) else None
        if not day:
            return None
        if not assigned_due(pref.user, now).exists():
            return None
        delivery, created = DigestDelivery.objects.get_or_create(preference=pref, local_day=day)
        if not created:
            return delivery.state
    with transaction.atomic():
        pref = DigestPreference.objects.select_for_update(of=("self",)).select_related("user").get(pk=pref_id)
        delivery = get_delivery_for_update(delivery.pk)
        if not subscribed(pref) or ready_local_day(pref, now) != day:
            set_delivery_state(delivery, DigestDelivery.State.SKIPPED)
            return delivery.state
        # These locks serialize the final eligibility read with farm mutations and membership revocation.
        ids = list(assigned_due(pref.user, now).order_by().values_list("farm_id", flat=True).distinct())
        list(Farm.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
        count = assigned_due(pref.user, now).filter(farm_id__in=ids).count()
        if not count:
            set_delivery_state(delivery, DigestDelivery.State.SKIPPED)
            return delivery.state
        try:
            sent = send_mail(
                _("Справи в планері AgroMega"),
                _(
                    "Доступні справи сьогодні або прострочені: %(count)s.\n"
                    "Відкрити планер: %(center)s\nВідписатися: %(unsubscribe)s"
                )
                % {
                    "count": count,
                    "center": absolute_url("planner:work-center"),
                    "unsubscribe": absolute_url("planner:digest-unsubscribe", token=unsubscribe_key(pref)),
                },
                settings.DEFAULT_FROM_EMAIL,
                [pref.email],
                connection=get_connection(timeout=10),
            )
        except Exception:
            state = DigestDelivery.State.UNKNOWN
        else:
            state = DigestDelivery.State.SENT if sent == 1 else DigestDelivery.State.UNKNOWN
        set_delivery_state(delivery, state)
        return state


def get_delivery_for_update(delivery_id):
    return DigestDelivery.objects.select_for_update().get(pk=delivery_id)


def set_delivery_state(delivery, state):
    delivery.state = state
    delivery.resolved_at = timezone.now()
    delivery.save(update_fields=["state", "resolved_at"])
