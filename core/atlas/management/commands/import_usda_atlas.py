from datetime import date

from django.core.management.base import BaseCommand, CommandError

from core.atlas.usda import import_usda_candidate


class Command(BaseCommand):
    help = "Import an isolated, validated USDA PSD atlas candidate without publishing it."

    def add_arguments(self, parser):
        parser.add_argument("archive")
        parser.add_argument("--identifier", required=True)
        parser.add_argument("--source-date", required=True, type=date.fromisoformat)
        parser.add_argument("--sha256", required=True)

    def handle(self, *args, **options):
        try:
            release, created = import_usda_candidate(
                options["archive"], options["identifier"], options["source_date"], options["sha256"]
            )
        except (ValueError, OSError) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(
            self.style.SUCCESS(f"Candidate {release.identifier}: {'created' if created else 'already prepared'}")
        )
        self.stdout.write(str(release.quality_report))
