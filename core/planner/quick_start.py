from uuid import UUID, uuid4

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from core.posts.crop_hub import crop_scope_for_post, public_categories
from core.posts.models import Post

from .access import WORK_ROLES, farm_role, private_view
from .growing_forms import PlantingForm, crops
from .models import CatalogIntentConversion, Farm, FarmRole, Planting, PlantingPart
from .views import page

INTENT_KEY = "planner_catalog_intent"
INTENT_TTL = 60 * 60


def planting_farms(user):
    from django.db.models import Q

    return Farm.objects.filter(
        Q(owner=user) | Q(memberships__user=user, memberships__role__in=(FarmRole.MEMBER, FarmRole.MANAGER))
    ).distinct()


def crop_for_intent(crop_id, post_id):
    available = public_categories()
    crop = get_object_or_404(
        available,
        pk=crop_id,
    )
    if not (crops().filter(pk=crop.pk).exists() or available.filter(pk=crop.pk, crop_hub__is_active=True).exists()):
        raise Http404
    post = None
    if post_id:
        post = get_object_or_404(
            Post.objects.filter(status=True, rubric__in=available),
            pk=post_id,
        )
        scope = crop_scope_for_post(post)
        if scope is None or scope[0].pk != crop.pk:
            raise Http404
    return crop, post


@never_cache
@require_safe
def catalog_start(request, crop_id, post_id=None):
    crop, post = crop_for_intent(crop_id, post_id)
    now = int(timezone.now().timestamp())
    existing = request.session.get(INTENT_KEY) or {}
    identity = [crop.pk, post.pk if post else None, crop.value, post.title if post else ""]
    if existing.get("identity") != identity or existing.get("expires", 0) <= now:
        request.session[INTENT_KEY] = {"identity": identity, "expires": now + INTENT_TTL, "nonce": str(uuid4())}
    return redirect("planner:catalog-confirm")


class QuickStartForm(PlantingForm):
    farm = forms.ModelChoiceField(label=_("Господарство"), queryset=Farm.objects.none(), required=False)

    def __init__(self, *args, farm_choices, crop, variety, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["farm"].queryset = farm_choices
        has_farms = farm_choices.exists()
        if has_farms:
            self.fields["farm"].required = True
        else:
            self.fields.pop("farm")
        self.fields["crop"].queryset = type(crop).objects.filter(pk=crop.pk)
        for field in ("crop", "crop_name", "variety_name"):
            self.fields[field].disabled = True
        self.fields["crop"].initial = crop
        self.fields["crop_name"].initial = crop.value[:120]
        self.fields["variety_name"].initial = variety[:120]
        self.order_fields(["farm", "title", "existing", "crop", "crop_name", "variety_name"])


@private_view
def catalog_confirm(request):
    intent = request.session.get(INTENT_KEY) or {}
    if intent.get("expires", 0) <= int(timezone.now().timestamp()):
        return page(request, "intent_expired", _("Поверніться до каталогу"))
    crop_id, post_id, old_crop, old_title = intent["identity"]
    try:
        crop, post = crop_for_intent(crop_id, post_id)
    except Http404:
        return page(request, "intent_expired", _("Ця культура або сорт більше недоступні"))
    if crop.value != old_crop or (post and post.title != old_title):
        return page(request, "intent_expired", _("Назва в каталозі змінилася"))
    nonce = UUID(intent["nonce"])
    if request.method == "POST":
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            return catalog_form(request, crop, post, nonce)
    return catalog_form(request, crop, post, nonce)


def catalog_form(request, crop, post, nonce):
    choices = planting_farms(request.user)
    converted = (
        CatalogIntentConversion.objects.filter(user=request.user, nonce=nonce).select_related("planting__farm").first()
    )
    if converted:
        if farm_role(converted.planting.farm, request.user) is None:
            return page(request, "intent_expired", _("Доступ до господарства змінився"))
        return redirect("planner:planting", farm_id=converted.planting.farm_id, planting_id=converted.planting_id)
    title = post.title if post else crop.value
    form = QuickStartForm(
        request.POST if request.method == "POST" else None,
        initial={"title": title[:160], "request_id": nonce},
        farm_choices=choices,
        crop=crop,
        variety=post.title if post else "",
    )
    if request.method == "POST" and form.is_valid():
        submitted = form.cleaned_data
        if submitted["request_id"] != nonce:
            form.add_error(None, _("Ця форма більше не відповідає відкритому наміру."))
        elif submitted.get("farm"):
            farm = get_object_or_404(Farm.objects.select_for_update(), pk=submitted["farm"].pk)
            if farm_role(farm, request.user) not in WORK_ROLES:
                form.add_error("farm", _("Доступ до господарства змінився."))
        else:
            farm = Farm.objects.create(owner=request.user, name=_("Мій город"), timezone=settings.PLANNER_TIME_ZONE)
        if not form.errors:
            planting = form.save(commit=False)
            planting.farm = farm
            planting.catalog_variety = post
            planting.request_id = nonce
            if submitted["existing"]:
                planting.status = Planting.Status.ACTIVE
            planting.save()
            if submitted["existing"]:
                planting.parts.create(
                    name=_("Перша частина"),
                    quantity=submitted["actual_quantity"],
                    approximate=submitted["approximate"] and submitted["actual_quantity"] is not None,
                    stage=submitted["stage"] or PlantingPart.Stage.UNKNOWN,
                )
            CatalogIntentConversion.objects.create(nonce=nonce, user=request.user, planting=planting)
            return redirect("planner:planting", farm_id=farm.pk, planting_id=planting.pk)
    return page(
        request,
        "quick_start",
        _("Посадка з каталогу"),
        form=form,
        back_url=post.get_absolute_url() if post else crop.get_absolute_url(),
        creates_farm=not choices.exists(),
    )
