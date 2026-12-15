import json

from django.core.management.base import BaseCommand
from django.db.models import Count, F, Q

from core.diary.models import DIARY_ITEM_ACTION_CHOICES, Diary, DiaryItem, Plant
from core.planner.models import LegacyPlantLink


class Command(BaseCommand):
    help = "Inventory the legacy diary data and its Planner links without changing either application."

    def add_arguments(self, parser):
        parser.add_argument(
            "--check-photos", action="store_true", help="Check listed attachments in configured storage."
        )

    def handle(self, *args, **options):
        photos = DiaryItem.objects.exclude(image="").exclude(image__isnull=True)
        actions = dict(DiaryItem.objects.values_list("action_type").annotate(total=Count("pk")).order_by())
        allowed = {key for key, _label in DIARY_ITEM_ACTION_CHOICES} | {""}
        links = LegacyPlantLink.objects.all()
        report = {
            "diaries": Diary.objects.count(),
            "public_diaries": Diary.objects.filter(public=True).count(),
            "archived_diaries": Diary.objects.filter(is_archived=True).count(),
            "unowned_diaries": Diary.objects.filter(user__isnull=True).count(),
            "plants": Plant.objects.count(),
            "unowned_plants": Plant.objects.filter(user__isnull=True).count(),
            "cross_owner_diaries": Diary.plants.through.objects.filter(
                ~Q(plant__user_id=F("diary__user_id")) | Q(plant__user_id__isnull=True) | Q(diary__user_id__isnull=True)
            )
            .values("diary_id")
            .distinct()
            .count(),
            "entries": DiaryItem.objects.count(),
            "entry_actions": actions,
            "unknown_actions": sorted(set(actions) - allowed),
            "attachments": photos.count(),
            "missing_attachments": None,
            "links": links.count(),
            "links_without_source": links.filter(source__isnull=True).count(),
        }
        if options["check_photos"]:
            report["missing_attachments"] = sum(
                not item.image.storage.exists(item.image.name) for item in photos.only("image").iterator(chunk_size=200)
            )
        self.stdout.write(json.dumps(report, ensure_ascii=False, sort_keys=True))
