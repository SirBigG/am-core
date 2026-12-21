from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from .access import GEOMETRY_ROLES, OWNER, WORK_ROLES, farm_role, farm_view, farms_for, private_view
from .forms import FarmCreateForm, FarmForm, InvitationForm, MembershipForm
from .models import Farm, FarmRole, Invitation, Membership
from .tasks import revoke_open_assignments


def navigation(request, farm, role):
    if not farm:
        return []

    sections = [
        ("overview", _("Огляд"), ("overview",)),
        (
            "plots",
            _("Ділянка"),
            ("plots", "map", "plot-create", "plot-edit", "plot-archive", "zone-create", "zone-edit", "zone-archive"),
        ),
        (
            "stocks",
            _("Запаси"),
            (
                "stocks",
                "store",
                "store-create",
                "stock-connection",
                "stock-grant",
                "stock-revoke",
                "packet-create",
                "packet",
                "packet-movement",
                "packet-archive",
            ),
        ),
        (
            "plantings",
            _("Посадки"),
            (
                "plantings",
                "planting",
                "planting-create",
                "planting-edit",
                "planting-cancel",
                "planting-fact",
                "growing-plan",
                "placement-new",
                "placement-edit",
                "placement-remove",
                "actual-place",
                "actual-place-remove",
            ),
        ),
        ("history", _("Історія"), ("history", "event", "fact", "fact-correct")),
        (
            "tasks",
            _("Справи"),
            (
                "tasks",
                "task",
                "task-create",
                "task-edit",
                "task-cancel",
                "task-fact",
                "series",
                "series-create",
                "series-edit",
            ),
        ),
        ("calendar", _("Календар"), ("calendar",)),
    ]
    if role == OWNER:
        sections.append(
            (
                "settings",
                _("Налаштування"),
                ("settings", "invite", "revoke-invite", "member-role", "revoke-member", "export"),
            )
        )
    else:
        sections.append(("leave", _("Вийти з господарства"), ("leave",)))

    route = getattr(request.resolver_match, "url_name", None)
    if route == "fact" and request.GET.get("plot"):
        route = "map"
    return [
        {"url": reverse(f"planner:{name}", args=[farm.pk]), "label": label, "active": route in routes}
        for name, label, routes in sections
    ]


def page(request, template_name, title, *, farm=None, role=None, **context):
    sections = navigation(request, farm, role)
    return render(
        request,
        f"planner/{template_name}.html",
        {
            "page_title": title,
            "farm": farm,
            "farms": farms_for(request.user),
            "can_manage_team": role == OWNER,
            "can_map": role in GEOMETRY_ROLES,
            "can_work": role in WORK_ROLES,
            "role": role,
            "planner_sections": sections,
            "planner_section_label": next((section["label"] for section in sections if section["active"]), title),
            **context,
        },
        status=422 if request.method == "POST" and "form" in context and context["form"].errors else 200,
    )


@private_view(methods=("GET", "HEAD"))
def index(request):
    selected_farm = farms_for(request.user).filter(pk=request.session.get("planner_farm")).first()
    if selected_farm and request.GET.get("switch") != "1":
        return redirect("planner:overview", farm_id=selected_farm.pk)
    return page(request, "index", _("Планер"))


@private_view
def farm_create(request):
    form = FarmCreateForm(
        request.POST if request.method == "POST" else None, initial={"timezone": settings.PLANNER_TIME_ZONE}
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        farm, _created = Farm.objects.get_or_create(
            owner=request.user,
            request_id=data["submission"],
            defaults={"name": data["name"], "timezone": data["timezone"]},
        )
        return redirect("planner:overview", farm_id=farm.pk)
    return page(request, "form", _("Створити господарство"), form=form, back_url=reverse("planner:index"))


@farm_view(methods=("GET", "HEAD"))
def overview(request, farm, role):
    if request.session.get("planner_farm") != farm.pk:
        request.session["planner_farm"] = farm.pk
    from .task_views import overview_context

    return page(request, "overview", _("Огляд"), farm=farm, role=role, **overview_context(farm))


@farm_view(write_roles=(OWNER,), read_roles=(OWNER,))
def farm_settings(request, farm, role):
    form = FarmForm(request.POST if request.method == "POST" else None, instance=farm)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Налаштування збережено."))
        return redirect("planner:settings", farm_id=farm.pk)
    return page(
        request,
        "settings",
        _("Команда й налаштування"),
        farm=farm,
        role=role,
        form=form,
        members=farm.memberships.select_related("user").order_by("user__email", "pk"),
        invitations=farm.invitations.filter(
            revoked_at__isnull=True, accepted_at__isnull=True, expires_at__gt=timezone.now()
        ).order_by("expires_at"),
    )


@farm_view(write_roles=(OWNER,), read_roles=(OWNER,))
def invite(request, farm, role):
    form = InvitationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].casefold()
        if farm.owner.email and email == farm.owner.email.casefold():
            form.add_error("email", _("Ця адреса належить власнику господарства."))
        elif farm.memberships.filter(user__email__iexact=email).exists():
            form.add_error("email", _("Цей обліковий запис уже має доступ."))
        else:
            now = timezone.now()
            farm.invitations.filter(email=email, accepted_at__isnull=True, revoked_at__isnull=True).update(
                revoked_at=now
            )
            invitation = form.save(commit=False)
            invitation.farm = farm
            invitation.email = email
            invitation.expires_at = now + timedelta(days=7)
            invitation.save()
            return redirect("planner:settings", farm_id=farm.pk)
    return page(request, "form", _("Запросити учасника"), farm=farm, role=role, form=form)


@private_view
def accept_invitation(request, token):
    if request.method == "POST":
        with transaction.atomic():
            return accept_invitation_response(request, token, accept=True)
    return accept_invitation_response(request, token, accept=False)


def accept_invitation_response(request, token, *, accept):
    invitation = get_object_or_404(Invitation, token=token)
    farms = Farm.objects.select_for_update() if accept else Farm.objects.all()
    farm = get_object_or_404(farms, pk=invitation.farm_id)
    if accept:
        invitation.refresh_from_db()
    email = request.user.email
    if not email or invitation.email != email.casefold() or invitation.revoked_at or not farm.owner_id:
        raise Http404
    if invitation.accepted_at:
        if invitation.accepted_by_id == request.user.pk and farm_role(farm, request.user):
            return redirect("planner:overview", farm_id=farm.pk)
        raise Http404
    if invitation.expires_at <= timezone.now():
        raise Http404
    if accept:
        Membership.objects.get_or_create(farm=farm, user=request.user, defaults={"role": invitation.role})
        invitation.accepted_by = request.user
        invitation.accepted_at = timezone.now()
        invitation.save(update_fields=["accepted_by", "accepted_at"])
        return redirect("planner:overview", farm_id=farm.pk)
    return page(request, "invitation", _("Запрошення до господарства"), invitation=invitation)


@farm_view(write_roles=(OWNER,), methods=("POST",))
def revoke_invitation(request, farm, role, invitation_id):
    invitation = get_object_or_404(farm.invitations, pk=invitation_id, accepted_at__isnull=True)
    invitation.revoked_at = timezone.now()
    invitation.save(update_fields=["revoked_at"])
    return redirect("planner:settings", farm_id=farm.pk)


@farm_view(write_roles=(OWNER,), read_roles=(OWNER,))
def member_role(request, farm, role, member_id):
    membership = get_object_or_404(farm.memberships.select_related("user"), pk=member_id)
    form = MembershipForm(request.POST if request.method == "POST" else None, instance=membership)
    if request.method == "POST" and form.is_valid():
        form.save()
        if membership.role == FarmRole.VIEWER:
            revoke_open_assignments(farm, membership.user_id)
        return redirect("planner:settings", farm_id=farm.pk)
    return page(request, "form", _("Змінити роль"), farm=farm, role=role, form=form, subject=membership.user)


@farm_view(write_roles=(OWNER,), read_roles=(OWNER,))
def revoke_member(request, farm, role, member_id):
    membership = get_object_or_404(farm.memberships.select_related("user"), pk=member_id)
    if request.method == "POST":
        revoke_open_assignments(farm, membership.user_id)
        membership.delete()
        return redirect("planner:settings", farm_id=farm.pk)
    return page(request, "confirm", _("Відкликати доступ"), farm=farm, role=role, subject=membership.user)


@farm_view(write_roles=FarmRole.values)
def leave(request, farm, role):
    membership = get_object_or_404(farm.memberships, user=request.user)
    if request.method == "POST":
        revoke_open_assignments(farm, membership.user_id)
        membership.delete()
        return redirect("planner:index")
    return page(request, "confirm", _("Вийти з господарства"), farm=farm, role=role, subject=farm)
