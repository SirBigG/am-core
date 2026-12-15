import json
from tempfile import SpooledTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from django.core.serializers.json import DjangoJSONEncoder
from django.http import FileResponse
from django.utils.translation import gettext as _

from .access import OWNER, farm_view
from .models import EventPhoto, GrowingPlan, Placement, PlantingPart, StockMovement, StockPacket, TaskCompletion, Zone
from .stock import stores_for
from .views import page


def records(query, *fields):
    return list(query.order_by("pk").values(*fields))


@farm_view(write_roles=(OWNER,), read_roles=(OWNER,))
def export_farm(request, farm, role):
    if request.method != "POST":
        return page(
            request,
            "confirm",
            _("Експорт господарства"),
            farm=farm,
            role=role,
            subject=farm,
            consequence=_("Архів містить дані господарства та його фото. Зберігайте його в приватному місці."),
        )
    stock_stores = list(stores_for(request.user).filter(farms=farm).select_for_update().order_by("pk"))
    packets = StockPacket.objects.filter(store__in=stock_stores)
    events = (
        farm.growing_events.order_by("pk")
        .prefetch_related("zones")
        .only(
            "id",
            "kind",
            "happened_on",
            "created_at",
            "actor",
            "planting",
            "part",
            "resulting_part",
            "quantity",
            "unit",
            "approximate",
            "note",
            "correction_of",
            "voids_original",
            "changes_quantity",
        )
    )
    event_rows = [
        {
            "id": event.pk,
            "kind": event.kind,
            "date": event.happened_on,
            "recorded_at": event.created_at,
            "actor_id": event.actor_id,
            "planting_id": event.planting_id,
            "part_id": event.part_id,
            "resulting_part_id": event.resulting_part_id,
            "quantity": event.quantity,
            "unit": event.unit,
            "approximate": event.approximate,
            "note": event.note,
            "correction_of_id": event.correction_of_id,
            "voids_original": event.voids_original,
            "changes_quantity": event.changes_quantity,
            "zone_ids": [zone.pk for zone in event.zones.all()],
        }
        for event in events
    ]
    report = {
        "format": "agromega-planner-farm-v1",
        "farm": {"id": farm.pk, "name": farm.name, "timezone": farm.timezone, "owner_id": farm.owner_id},
        "members": records(farm.memberships, "user_id", "role"),
        "plots": records(farm.plots, "id", "name", "width", "height", "archived", "country_id", "region_id"),
        "zones": records(
            Zone.objects.filter(plot__farm=farm),
            "id",
            "plot_id",
            "parent_id",
            "name",
            "geometry",
            "archived",
            "environment",
            "country_id",
            "region_id",
        ),
        "plantings": records(
            farm.plantings,
            "id",
            "title",
            "crop_id",
            "catalog_variety_id",
            "crop_name",
            "variety_name",
            "status",
            "season",
            "planned_on",
            "planned_quantity",
        ),
        "parts": records(
            PlantingPart.objects.filter(planting__farm=farm),
            "id",
            "planting_id",
            "origin_id",
            "name",
            "quantity",
            "approximate",
            "stage",
            "ended_on",
        ),
        "placements": records(
            Placement.objects.filter(planting__farm=farm),
            "id",
            "planting_id",
            "part_id",
            "plot_id",
            "zone_id",
            "geometry",
            "layout",
            "spacing_x",
            "spacing_y",
            "capacity",
            "starts_on",
            "ends_on",
            "estimated_end",
        ),
        "series": records(
            farm.task_series,
            "id",
            "title",
            "kind",
            "planting_id",
            "zone_id",
            "assignee_id",
            "note",
            "quantity",
            "quantity_unit",
            "starts_on",
            "ends_on",
            "mode",
            "interval",
            "weekdays",
            "paused",
            "timezone",
        ),
        "tasks": records(
            farm.work_tasks,
            "id",
            "title",
            "kind",
            "planting_id",
            "zone_id",
            "assignee_id",
            "due_on",
            "quantity",
            "quantity_unit",
            "completed_quantity",
            "status",
            "note",
            "series_id",
            "occurrence_on",
            "plan_id",
            "template_step_key",
        ),
        "task_completions": records(
            TaskCompletion.objects.filter(task__farm=farm),
            "task_id",
            "event_id",
            "amount",
            "full",
        ),
        "growing_plans": records(
            GrowingPlan.objects.filter(planting__farm=farm),
            "id",
            "planting_id",
            "actor_id",
            "template__family",
            "template__version",
            "template__source_url",
            "template__assumption",
            "created_at",
            "anchor",
            "basis",
            "context",
            "steps",
        ),
        "events": event_rows,
        "stock_stores": [{"id": store.pk, "name": store.name} for store in stock_stores],
        "packets": records(
            packets,
            "id",
            "store_id",
            "name",
            "unit",
            "remaining",
            "approximate",
            "acquired_on",
            "expires_on",
            "source",
            "archived",
        ),
        "stock_movements": records(
            StockMovement.objects.filter(farm=farm, packet__in=packets),
            "id",
            "packet_id",
            "actor_id",
            "event_id",
            "kind",
            "amount",
            "created_at",
            "reason",
        ),
    }
    output = SpooledTemporaryFile(max_size=4 * 1024 * 1024)
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        by_id = {row["id"]: row for row in event_rows}
        for attachment in EventPhoto.objects.filter(event__farm=farm).iterator(chunk_size=10):
            name = f"photos/{attachment.event_id}.jpg"
            archive.writestr(name, bytes(attachment.jpeg))
            by_id[attachment.event_id]["photo"] = name
        archive.writestr("farm.json", json.dumps(report, cls=DjangoJSONEncoder, ensure_ascii=False))
    output.seek(0)
    return FileResponse(output, as_attachment=True, filename=f"agromega-farm-{farm.pk}.zip")
