from zoneinfo import ZoneInfo

from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from .access import GEOMETRY_ROLES, OWNER, farm_view
from .map_forms import MapArchiveForm, MapDateForm, PlotForm, ZoneForm
from .models import Plot, Zone
from .views import page


def farm_today(farm):
    return timezone.localdate(timezone=ZoneInfo(farm.timezone))


@farm_view(methods=("GET", "HEAD"))
def plots(request, farm, role):
    return page(request, "plots", _("Ділянки"), farm=farm, role=role, plots=farm.plots.all())


@farm_view(methods=("GET", "HEAD"))
def plot_map(request, farm, role, plot_id):
    plot = get_object_or_404(farm.plots, pk=plot_id)
    date_form = MapDateForm(request.GET)
    selected_on = (
        date_form.cleaned_data["on"] if date_form.is_valid() and date_form.cleaned_data["on"] else farm_today(farm)
    )
    zones = list(plot.zones.filter(archived=False).select_related("parent"))
    archived_zones = plot.zones.filter(archived=True) if role == OWNER else ()
    placements = list(
        plot.placements.filter(starts_on__lte=selected_on)
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gt=selected_on))
        .exclude(planting__status="cancelled")
        .select_related("planting", "zone")
    )
    highlighted = next((zone for zone in zones if str(zone.pk) == request.GET.get("zone")), None)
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
    scene = {
        "width": float(plot.width),
        "height": float(plot.height),
        "zones": [
            {
                **zone.geometry,
                "id": zone.pk,
                "kind": "zone",
                "label": zone.name,
                "selected": highlighted == zone or zone.pk in featured_zones,
            }
            for zone in sorted(zones, key=lambda zone: zone.parent_id is not None)
        ],
        "placements": [
            {
                **item.geometry,
                "kind": "actual" if item.part_id else "plan",
                "label": item.planting.title,
                "layout": item.layout,
                "spacing": [float(item.spacing_x or 0), float(item.spacing_y or 0)],
            }
            for item in placements
        ],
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
        placements=placements,
        archived_zones=archived_zones,
        related_events=related_events,
        focused_event=focused_event,
    )


@farm_view(write_roles=GEOMETRY_ROLES, read_roles=GEOMETRY_ROLES)
def plot_edit(request, farm, role, plot_id=None):
    plot = get_object_or_404(farm.plots, pk=plot_id, archived=False) if plot_id else Plot(farm=farm)
    form = PlotForm(request.POST if request.method == "POST" else None, instance=plot)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("planner:map", farm_id=farm.pk, plot_id=plot.pk)
    return page(
        request,
        "form",
        _("Редагувати ділянку") if plot_id else _("Нова ділянка"),
        farm=farm,
        role=role,
        form=form,
        back_url=reverse("planner:plots", args=[farm.pk]),
    )


@farm_view(write_roles=GEOMETRY_ROLES, read_roles=GEOMETRY_ROLES)
def zone_edit(request, farm, role, plot_id, zone_id=None):
    plot = get_object_or_404(farm.plots, pk=plot_id, archived=False)
    zone = get_object_or_404(plot.zones, pk=zone_id, archived=False) if zone_id else Zone(plot=plot)
    form = ZoneForm(request.POST if request.method == "POST" else None, instance=zone, plot=plot)
    back_url = reverse("planner:map", args=[farm.pk, plot.pk])
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect(f"{back_url}?zone={zone.pk}")
    return page(
        request,
        "zone_form",
        _("Редагувати зону") if zone_id else _("Нова зона"),
        farm=farm,
        role=role,
        form=form,
        back_url=back_url,
        plot=plot,
        scene={"width": float(plot.width), "height": float(plot.height), "zones": [], "placements": []},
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
                Q(ends_on__isnull=True) | (Q(ends_on__gt=farm_today(farm)) & Q(ends_on__gt=F("starts_on"))),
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
