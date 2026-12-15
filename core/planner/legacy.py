from django import forms
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext as _

from core.diary.models import Diary, DiaryItem, Plant

from .access import WORK_ROLES, farm_role, private_view
from .forms import PlannerForm
from .models import Farm, LegacyPlantLink, Planting
from .quick_start import planting_farms
from .views import page


class AttachLegacyForm(PlannerForm):
    farm = forms.ModelChoiceField(label=_("Господарство для нового догляду"), queryset=Farm.objects.none())

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["farm"].queryset = planting_farms(user)


def diary_history(plant, owner):
    return (
        DiaryItem.objects.filter(
            diary__user=owner,
            plants=plant,
        )
        .select_related("diary", "diary__user")
        .order_by("-date", "-created", "-pk")
    )


@private_view(methods=("GET", "HEAD"))
def legacy_index(request):
    diaries = Diary.objects.filter(user=request.user).order_by("-updated", "-pk")
    return page(
        request,
        "legacy_index",
        _("Історія щоденників"),
        diaries=Paginator(diaries, 30).get_page(request.GET.get("page")),
    )


@private_view
def own_legacy_plant(request, plant_id):
    plant = get_object_or_404(Plant.objects.select_related("category"), pk=plant_id, user=request.user)
    form = AttachLegacyForm(request.POST if request.method == "POST" else None, user=request.user)
    link = LegacyPlantLink.objects.filter(source=plant, owner=request.user).select_related("planting__farm").first()
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            farm = get_object_or_404(Farm.objects.select_for_update(), pk=form.cleaned_data["farm"].pk)
            if farm_role(farm, request.user) not in WORK_ROLES:
                raise Http404
            get_object_or_404(Plant.objects.select_for_update(), pk=plant.pk, user=request.user)
            existing = LegacyPlantLink.objects.filter(source=plant).select_related("planting__farm").first()
            if existing:
                if existing.owner_id != request.user.pk or not farm_role(existing.planting.farm, request.user):
                    raise Http404
                return redirect("planner:planting", farm_id=existing.planting.farm_id, planting_id=existing.planting_id)
            active = plant.status == "active"
            planting = farm.plantings.create(
                title=plant.display_name[:160],
                crop=plant.category,
                crop_name=(plant.category.value if plant.category else plant.title or _("Рослина"))[:120],
                variety_name=plant.variety[:120],
                status=Planting.Status.ACTIVE if active else Planting.Status.COMPLETED,
            )
            planting.parts.create(name=_("Історична рослина"), ended_on=plant.completed_at)
            LegacyPlantLink.objects.create(source=plant, planting=planting, owner=request.user)
            return redirect("planner:planting", farm_id=farm.pk, planting_id=planting.pk)
    history = diary_history(plant, request.user)
    if link and not farm_role(link.planting.farm, request.user):
        link = None
    return page(
        request,
        "legacy_plant",
        plant.display_name,
        plant=plant,
        form=form,
        link=link,
        all_diaries=plant.diaries.filter(user=request.user).order_by("-updated"),
        entries=Paginator(history, 25).get_page(request.GET.get("page")),
        can_attach=not LegacyPlantLink.objects.filter(source=plant).exists() and form.fields["farm"].queryset.exists(),
    )


@private_view(methods=("GET", "HEAD"))
def legacy_photo(request, plant_id, item_id):
    plant = get_object_or_404(Plant, pk=plant_id, user=request.user)
    item = get_object_or_404(diary_history(plant, request.user), pk=item_id)
    if not item.image:
        raise Http404
    try:
        handle = item.image.open("rb")
    except FileNotFoundError as error:
        raise Http404 from error
    response = FileResponse(
        handle, as_attachment=True, filename=f"diary-photo-{item.pk}.jpg", content_type="application/octet-stream"
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


def legacy_source(planting, user):
    return (
        LegacyPlantLink.objects.filter(planting=planting, owner=user, source__user=user)
        .values_list(
            "source_id",
            flat=True,
        )
        .first()
    )
