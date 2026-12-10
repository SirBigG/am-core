from django.conf import settings
from django.db.models import F, OuterRef, Subquery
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


def cache_category_display(categories, locale, translations):
    by_category = {row.category_id: row for row in translations if row.locale == locale}
    for category in categories:
        if not hasattr(category, "_display_translations"):
            category._display_translations = {}
        category._display_translations[locale] = by_category.get(category.pk)


def prefetch_category_display(categories):
    locale = get_language()
    if locale and locale != settings.LANGUAGE_CODE:
        missing = [category for category in categories if locale not in getattr(category, "_display_translations", {})]
        rows = CategoryTranslation.objects.filter(category_id__in=[category.pk for category in missing], locale=locale)
        cache_category_display(missing, locale, rows)
