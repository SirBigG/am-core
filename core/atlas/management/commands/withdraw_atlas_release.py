from django.core.management.base import BaseCommand, CommandError

from core.atlas.publication import withdraw_release


class Command(BaseCommand):
    help = "Withdraw the defective active atlas release and disable its reactivation."

    def add_arguments(self, parser):
        parser.add_argument("--reason", required=True)
        parser.add_argument("--operator", required=True)
        parser.add_argument("--approval-reference", default="")

    def handle(self, *args, **options):
        try:
            changed = withdraw_release(
                options["reason"], operator=options["operator"], approval_reference=options["approval_reference"]
            )
        except ValueError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(self.style.SUCCESS("Atlas withdrawn." if changed else "Atlas already unavailable."))
