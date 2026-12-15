from collections import Counter

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.planner.digest import deliver
from core.planner.models import DigestPreference


class Command(BaseCommand):
    help = "Deliver opted-in Planner work summaries. Requires an enabled, configured email transport."

    def handle(self, *args, **options):
        if not settings.PLANNER_DIGEST_ENABLED:
            self.stdout.write("Planner digest transport is disabled.")
            return
        now = timezone.now()
        candidates = DigestPreference.objects.filter(enabled=True, confirmed_at__isnull=False).values_list(
            "pk", flat=True
        )
        outcomes = Counter(deliver(key, now) for key in candidates.iterator(chunk_size=100))
        self.stdout.write(
            f"Sent: {outcomes['sent']}; requiring reconciliation: {outcomes['reserved'] + outcomes['unknown']}."
        )
