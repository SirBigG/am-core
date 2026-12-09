from django.core.management.base import BaseCommand, CommandError

from core.posts.localized_models import OriginalArticle


class Command(BaseCommand):
    help = "Check whether older article views would expose private originals after a code rollback."

    def handle(self, *args, **options):
        private = OriginalArticle.objects.filter(legacy_detail=False, post__status=False).count()
        if private:
            raise CommandError(
                f"{private} private original articles require shielding before rollback. See the localization guide."
            )
        self.stdout.write("No private originals rely on the current publication visibility rules.")
