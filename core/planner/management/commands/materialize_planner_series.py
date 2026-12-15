from django.core.management.base import BaseCommand
from django.db import transaction

from core.planner.models import Farm
from core.planner.recurrence import materialize_series


class Command(BaseCommand):
    help = "Materialize Planner series for the next 30 local calendar days."

    def handle(self, *args, **options):
        created = 0
        farms = Farm.objects.filter(task_series__paused=False).distinct().values_list("pk", flat=True)
        for farm_id in farms.iterator(chunk_size=100):
            with transaction.atomic():
                farm = Farm.objects.select_for_update().filter(pk=farm_id).first()
                if farm:
                    for series in farm.task_series.filter(paused=False).select_related("planting"):
                        created += materialize_series(series)
        self.stdout.write(f"Created {created} task occurrence(s).")
