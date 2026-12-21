import math
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from .access import GEOMETRY_ROLES, OWNER, farm_view
from .creation import creation_replay
from .geometry import area, bounds, occupancy_after
from .map_forms import MapArchiveForm, MapDateForm, PlotForm, ZoneForm
from .models import Plot, WorkTask, Zone
from .views import page


def farm_today(farm):
    return timezone.localdate(timezone=ZoneInfo(farm.timezone))


def plot_map_url(plot, *, on=None, zone_id=None):
    query = {}
    if on:
        query["on"] = on
    if zone_id:
        query["zone"] = zone_id
    return reverse(
        "planner:map", args=[plot.farm_id, plot.pk], query=query, fragment="selected-zone" if zone_id else None
    )


def remembered_map(request, farm_id):
    return request.session.get("planner_map_contexts", {}).get(str(farm_id), {})


def map_parameters(request, plot):
    remembered = remembered_map(request, plot.farm_id)
    if not plot.archived and remembered.get("plot") == plot.pk and not {"on", "zone", "event"} & request.GET.keys():
        return remembered
    return request.GET


def remember_map(request, plot, on, zone_id):
    context = {"plot": plot.pk, "on": on.isoformat(), "zone": zone_id}
    if request.method == "GET" and not plot.archived and remembered_map(request, plot.farm_id) != context:
        contexts = request.session.get("planner_map_contexts", {}).copy()
        contexts[str(plot.farm_id)] = context
        request.session["planner_map_contexts"] = contexts


def map_date_form(parameters, farm):
    return MapDateForm(parameters if "on" in parameters else None, initial={"on": farm_today(farm)})


def find_selected_zone(zones, parameters):
    selected_id = str(parameters.get("zone") or "")
    return next((zone for zone in zones if str(zone.pk) == selected_id), None)


def scene_zones(zones, highlighted=None, featured_zones=()):
    return [
        {
            **zone.geometry,
            "id": zone.pk,
            "kind": "zone",
            "label": zone.name,
            "selected": highlighted == zone or zone.pk in featured_zones,
        }
        for zone in sorted(zones, key=lambda zone: zone.parent_id is not None)
    ]


def scene_placements(placements):
    return [
        {
            **item.geometry,
            "kind": "actual" if item.part_id else "plan",
            "label": item.planting.title,
            "layout": item.layout,
            "spacing": [float(item.spacing_x or 0), float(item.spacing_y or 0)],
        }
        for item in placements
    ]


def zone_dimensions(zone):
    geometry = zone.geometry
    x1, y1, x2, y2 = bounds(geometry)
    width, height = x2 - x1, y2 - y1
    shapes = {"rectangle": _("Прямокутник"), "circle": _("Коло"), "polygon": _("Довільний контур")}
    if geometry["shape"] == "circle":
        surface = math.pi * (width / 2) ** 2
    elif geometry["shape"] == "rectangle":
        surface = width * height
    else:
        surface = area(geometry["points"])
    return {"shape": shapes[geometry["shape"]], "width": width, "height": height, "area": surface}


@farm_view(methods=("GET", "HEAD"))
def plots(request, farm, role):
    remembered = remembered_map(request, farm.pk)
    plots = farm.plots.all()
    if request.GET.get("all") != "1" and remembered.get("plot"):
        active = plots.filter(pk=remembered["plot"], archived=False).first()
        if active:
            zone_id = remembered.get("zone")
            if zone_id and not active.zones.filter(pk=zone_id, archived=False).exists():
                zone_id = None
            return redirect(plot_map_url(active, on=remembered.get("on"), zone_id=zone_id))
    return page(request, "plots", _("Ділянки"), farm=farm, role=role, plots=plots)


@farm_view(methods=("GET", "HEAD"))
def plot_map(request, farm, role, plot_id):
    plot = get_object_or_404(farm.plots, pk=plot_id)
    parameters = map_parameters(request, plot)
    date_form = map_date_form(parameters, farm)
    selected_on = (date_form.cleaned_data["on"] if date_form.is_valid() else None) or date_form.initial["on"]
    plot_zones = plot.zones.select_related("parent")
    visible_zones = list(plot_zones if role == OWNER else plot_zones.filter(archived=False))
    zones = [zone for zone in visible_zones if not zone.archived]
    archived_zones = [zone for zone in visible_zones if zone.archived]
    placements = list(
        plot.placements.filter(starts_on__lte=selected_on)
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gt=selected_on))
        .exclude(planting__status="cancelled")
        .select_related("planting", "zone")
    )
    highlighted = find_selected_zone(zones, parameters)
    related_events = (
        farm.growing_events.filter(zones__plot=plot, happened_on=selected_on).order_by("-created_at").distinct()[:20]
    )
    event_id = request.GET.get("event", "")
    focused_event = (
        get_object_or_404(farm.growing_events.filter(zones__plot=plot).distinct(), pk=event_id)
        if event_id.isascii() and event_id.isdecimal() and len(event_id) < 11
        else None
    )
    featured_zones = set(focused_event.zones.filter(plot=plot).values_list("pk", flat=True) if focused_event else [])
    if not date_form.errors:
        remember_map(request, plot, selected_on, highlighted.pk if highlighted else None)
    scene = {
        "width": float(plot.width),
        "height": float(plot.height),
        "zones": scene_zones(zones, highlighted, featured_zones),
        "placements": scene_placements(placements),
    }
    selected_details = None
    if highlighted:
        selected_details = {
            "dimensions": zone_dimensions(highlighted),
            "placements": [item for item in placements if item.zone_id == highlighted.pk],
            "tasks": farm.work_tasks.filter(
                zone=highlighted, status__in=[WorkTask.Status.OPEN, WorkTask.Status.PARTIAL]
            ).order_by("due_on", "pk")[:20],
            "events": farm.growing_events.filter(zones=highlighted, happened_on__lte=selected_on).order_by(
                "-happened_on", "-created_at"
            )[:5],
        }
    return page(
        request,
        "map",
        plot.name,
        farm=farm,
        role=role,
        plot=plot,
        zones=zones,
        scene=scene,
        date_form=date_form,
        selected_on=selected_on,
        selected_zone=highlighted,
        selected_details=selected_details,
        placements=placements,
        archived_zones=archived_zones,
        related_events=related_events,
        focused_event=focused_event,
    )


@farm_view(write_roles=GEOMETRY_ROLES, read_roles=GEOMETRY_ROLES)
def plot_edit(request, farm, role, plot_id=None):
    plot = get_object_or_404(farm.plots, pk=plot_id, archived=False) if plot_id else Plot(farm=farm)
    form = PlotForm(request.POST if request.method == "POST" else None, instance=plot)
    if not plot_id:
        replay = creation_replay(form, farm.plots, user=request.user, farm=farm, operation="plot")
        if replay:
            return redirect("planner:map", farm_id=farm.pk, plot_id=replay.pk)
    if request.method == "POST" and form.is_valid():
        if not plot_id:
            plot.request_id = form.cleaned_data["submission"]
        form.save()
        return redirect("planner:map", farm_id=farm.pk, plot_id=plot.pk)
    return page(
        request,
        "form",
        _("Редагувати ділянку") if plot_id else _("Нова ділянка"),
        farm=farm,
        role=role,
        form=form,
        back_url=plot_map_url(plot) if plot_id else reverse("planner:plots", args=[farm.pk], query={"all": "1"}),
    )


@farm_view(write_roles=GEOMETRY_ROLES, read_roles=GEOMETRY_ROLES)
def zone_edit(request, farm, role, plot_id, zone_id=None):
    plot = get_object_or_404(farm.plots, pk=plot_id, archived=False)
    zone = get_object_or_404(plot.zones, pk=zone_id, archived=False) if zone_id else Zone(plot=plot)
    form = ZoneForm(request.POST if request.method == "POST" else None, instance=zone, plot=plot)
    zones = list(plot.zones.filter(archived=False))
    parameters = map_parameters(request, plot)
    date_form = map_date_form(parameters, farm)
    selected_on = date_form.cleaned_data["on"] if date_form.is_valid() else None
    selected_zone = find_selected_zone(zones, parameters)
    back_url = plot_map_url(plot, on=selected_on, zone_id=selected_zone.pk if selected_zone else None)
    if not zone_id:
        replay = creation_replay(form, plot.zones, user=request.user, farm=farm, operation="zone", plot=plot)
        if replay:
            return redirect(plot_map_url(plot, on=selected_on, zone_id=replay.pk))
    if request.method == "POST" and form.is_valid():
        if not zone_id:
            zone.request_id = form.cleaned_data["submission"]
        form.save()
        return redirect(plot_map_url(plot, on=selected_on, zone_id=zone.pk))
    return page(
        request,
        "zone_form",
        _("Редагувати зону") if zone_id else _("Нова зона"),
        farm=farm,
        role=role,
        form=form,
        back_url=back_url,
        plot=plot,
        revision_conflict=form.has_error("revision", "conflict"),
        scene={
            "width": float(plot.width),
            "height": float(plot.height),
            "zones": scene_zones(other for other in zones if other.pk != zone.pk),
            "placements": [],
        },
    )


@farm_view(write_roles=(OWNER,), read_roles=(OWNER,))
def archive_map_object(request, farm, role, plot_id, zone_id=None):
    plot = get_object_or_404(farm.plots, pk=plot_id)
    subject = get_object_or_404(plot.zones, pk=zone_id) if zone_id else plot
    active_children = subject.children if zone_id else plot.zones
    action = "restore" if subject.archived else "archive"
    form = MapArchiveForm(
        request.POST if request.method == "POST" else None,
        initial={"action": action, "revision": subject.revision},
    )
    back_url = reverse("planner:map", args=[farm.pk, plot.pk])
    if request.method == "POST" and form.is_valid():
        action = form.cleaned_data["action"]
        archived = action == "archive"
        if subject.archived == archived:
            return redirect(back_url)
        if form.cleaned_data["revision"] != subject.revision:
            form.add_error(None, _("Ділянку або зону змінено. Відкрийте актуальну версію."))
        elif archived and (
            active_children.filter(archived=False).exists()
            or subject.placements.filter(
                occupancy_after(farm_today(farm)),
            )
            .exclude(planting__status="cancelled")
            .exists()
        ):
            form.add_error(None, _("Спершу перенесіть активні розміщення та архівуйте вкладені зони."))
        elif zone_id and not archived and (plot.archived or subject.parent and subject.parent.archived):
            form.add_error(None, _("Спершу відновіть ділянку або батьківську зону."))
        elif zone_id and not archived and not restore_zone_fits(subject, plot):
            form.add_error(None, _("Контур більше не вміщується в поточні межі."))
        if not form.errors:
            subject.archived = archived
            subject.revision += 1
            subject.save(update_fields=["archived", "revision"])
            return redirect(back_url)
    label = _("Архівувати") if action == "archive" else _("Відновити")
    return page(
        request,
        "confirm",
        label,
        farm=farm,
        role=role,
        subject=subject,
        back_url=back_url,
        form=form,
        consequence=_("Історія залишається доступною."),
    )


def restore_zone_fits(zone, plot):
    from .geometry import contains, rectangle

    return contains(zone.parent.geometry if zone.parent_id else rectangle(plot.width, plot.height), zone.geometry)
