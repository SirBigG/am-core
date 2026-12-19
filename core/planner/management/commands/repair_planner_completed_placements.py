import json

from django.core.management.base import BaseCommand
from django.db import transaction

from core.planner.growing import close_planned_placements, latest_finish_date
from core.planner.models import Farm, Planting


class Command(BaseCommand):
    help = "Expire stale planned placements of completed plantings; defaults to a read-only preview."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Persist the reported interval repairs.")
        parser.add_argument("--farm", type=int, help="Restrict the repair to one farm ID.")

    def handle(self, *args, **options):
        farms = Farm.objects.filter(plantings__status=Planting.Status.COMPLETED).distinct()
        if options["farm"] is not None:
            farms = farms.filter(pk=options["farm"])
        report = {"dry_run": not options["apply"], "plantings": 0, "placements": 0, "skipped": []}
        for farm_id in farms.values_list("pk", flat=True).iterator():
            with transaction.atomic():
                # Serialize with fact recording and placement edits through farm_view.
                farm = Farm.objects.select_for_update().get(pk=farm_id)
                for planting in farm.plantings.filter(status=Planting.Status.COMPLETED):
                    day = latest_finish_date(planting)
                    if day is None or planting.parts.filter(ended_on__isnull=True).exists():
                        report["skipped"].append(planting.pk)
                        continue
                    count = close_planned_placements(planting, day, dry_run=report["dry_run"])
                    if count:
                        report["plantings"] += 1
                        report["placements"] += count
        self.stdout.write(json.dumps(report, sort_keys=True))
