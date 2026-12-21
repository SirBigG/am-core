from django.core.management.base import BaseCommand, CommandError

from core.atlas.models import AtlasRelease
from core.atlas.publication import activate_release


class Command(BaseCommand):
    help = "Activate a verified atlas release (or restore a previously verified release)."

    def add_arguments(self, parser):
        parser.add_argument("identifier")
        parser.add_argument("--reason", required=True)
        parser.add_argument("--operator", required=True)
        parser.add_argument("--approval-reference", required=True)

    def handle(self, *args, **options):
        try:
            publication = activate_release(
                options["identifier"],
                options["reason"],
                operator=options["operator"],
                approval_reference=options["approval_reference"],
            )
        except (AtlasRelease.DoesNotExist, ValueError) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(self.style.SUCCESS(f"Active atlas release: {publication.release.identifier}"))
