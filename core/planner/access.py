from functools import wraps

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import Farm, FarmRole, Membership

OWNER = "owner"
GEOMETRY_ROLES = (OWNER, FarmRole.MANAGER)
WORK_ROLES = (*GEOMETRY_ROLES, FarmRole.MEMBER)


def farms_for(user):
    return Farm.objects.filter(Q(owner=user) | Q(memberships__user=user)).distinct()


def farm_role(farm, user):
    if farm.owner_id == user.pk:
        return OWNER
    return Membership.objects.filter(farm=farm, user=user).values_list("role", flat=True).first()


def private_view(view=None, *, methods=("GET", "HEAD", "POST")):
    def decorate(handler):
        return never_cache(login_required(require_http_methods(methods)(handler)))

    return decorate(view) if view is not None else decorate


def farm_view(*, write_roles=WORK_ROLES, read_roles=None, methods=("GET", "HEAD", "POST")):
    def decorate(handler):
        @private_view(methods=methods)
        @wraps(handler)
        def wrapped(request, farm_id, *args, **kwargs):
            if request.method == "POST":
                with transaction.atomic():
                    # Access changes take the same lock as domain writes.
                    return dispatch(request, Farm.objects.select_for_update(), farm_id, *args, **kwargs)
            return dispatch(request, Farm.objects.all(), farm_id, *args, **kwargs)

        def dispatch(request, farms, farm_id, *args, **kwargs):
            farm = get_object_or_404(farms, pk=farm_id)
            role = farm_role(farm, request.user)
            allowed = write_roles if request.method == "POST" else read_roles
            if role is None or (allowed is not None and role not in allowed):
                raise Http404
            return handler(request, farm, role, *args, **kwargs)

        return wrapped

    return decorate
