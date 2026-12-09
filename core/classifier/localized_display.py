from django.conf import settings
from django.db.models import F, OuterRef, Subquery, prefetch_related_objects
from django.db.models.functions import Coalesce
from django.utils.translation import get_language

from .models import CategoryTranslation


def translated_category_name(category_id, locale):
    translated = CategoryTranslation.objects.filter(category_id=category_id, locale=locale).exclude(value="")
    return Subquery(translated.values("value")[:1])


def category_display_names(queryset):
    locale = get_language()
    if not locale or locale == settings.LANGUAGE_CODE:
        return queryset.annotate(display_value=F("value"))
    return queryset.annotate(display_value=Coalesce(translated_category_name(OuterRef("pk"), locale), F("value")))


def prefetch_category_display(categories):
    locale = get_language()
    if locale and locale != settings.LANGUAGE_CODE:
        prefetch_related_objects(categories, "translations")
