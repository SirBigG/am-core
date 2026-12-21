from django.conf import settings
from django.core.cache import cache
from django.utils.translation import get_language

from core.classifier.localized_display import category_display_names
from core.classifier.models import Category

ROOT_CATEGORY_LINKS_CACHE_KEY = "public_root_category_links_v2"
ROOT_CATEGORY_LINKS_CACHE_TTL = 3600


def feature_flags(request):
    return {
        "enable_adverts": settings.ENABLE_ADVERTS,
        "enable_internal_adverts": settings.ENABLE_INTERNAL_ADVERTS,
        "enable_analytics": settings.ENABLE_ANALYTICS,
        "enable_atlas_navigation": settings.ENABLE_ATLAS_NAVIGATION,
    }


def public_navigation(request):
    language = get_language()
    localized = language and language != settings.LANGUAGE_CODE
    links = None if localized else cache.get(ROOT_CATEGORY_LINKS_CACHE_KEY)
    if links is None:
        categories = list(
            category_display_names(Category.objects.filter(is_active=True, level__lte=1))
            .order_by("display_value", "pk")
            .values("pk", "parent_id", "level", "display_value", "slug", "absolute_url")
        )
        children = {}
        for category in categories:
            if category["level"] == 1:
                children.setdefault(category["parent_id"], []).append(
                    {"title": category["display_value"], "url": category["absolute_url"] or f"/{category['slug']}/"}
                )
        links = [
            {
                "title": category["display_value"],
                "url": f"/categories/{category['slug']}/",
                "children": children.get(category["pk"], []),
            }
            for category in categories
            if category["level"] == 0
        ]
        if not localized:
            cache.set(ROOT_CATEGORY_LINKS_CACHE_KEY, links, ROOT_CATEGORY_LINKS_CACHE_TTL)
    if localized:
        prefix = f"/{language}"
        links = [
            {
                **item,
                "url": prefix + item["url"],
                "children": [{**child, "url": prefix + child["url"]} for child in item["children"]],
            }
            for item in links
        ]
    return {"root_category_links": links}
