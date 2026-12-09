from django.core.management.base import BaseCommand, CommandError

from core.posts.models import Post


class Command(BaseCommand):
    help = "Check whether older article views would expose private originals after a code rollback."

    def handle(self, *args, **options):
        private = Post.objects.filter(status=False).exclude(original_editorial__legacy_detail=True).count()
        if private:
            raise CommandError(
                f"{private} private original articles require shielding before rollback. See the localization guide."
            )
        self.stdout.write("No private originals rely on the current publication visibility rules.")
