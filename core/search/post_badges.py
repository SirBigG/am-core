import re

from django.conf import settings
from django.db.models import F, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.utils.translation import gettext, gettext_noop

from core.classifier.localized_display import translated_category_name
from core.classifier.models import CategoryHubSection
from core.posts.crop_hub import active_hubs
from core.posts.models import Post

from .models import ResourceType
from .sources import normalize, plain

Role = CategoryHubSection.Role
ROLE_LABELS = {
    Role.VARIETIES: gettext_noop("Сорт"),
    Role.GROWING: gettext_noop("Вирощування та догляд"),
    Role.DISEASES: gettext_noop("Хвороби"),
    Role.PESTS: gettext_noop("Шкідники"),
}
LEGACY_RUBRIC_ROLES = {
    "сорти": Role.VARIETIES,
    "сорт": Role.VARIETIES,
    "вирощування": Role.GROWING,
    "догляд": Role.GROWING,
    "хвороби": Role.DISEASES,
    "шкідники": Role.PESTS,
}


def _legacy_rubric_role(rubric_name):
    words = re.findall(r"\w+", normalize(rubric_name))
    if not words or words[0] not in LEGACY_RUBRIC_ROLES:
        return None
    roles = {LEGACY_RUBRIC_ROLES[word] for word in words if word in LEGACY_RUBRIC_ROLES}
    if len(roles) == 1:
        return roles.pop()
    return None


def hydrate_post_badges(documents, *, locale):
    posts = {doc.source_id: doc for doc in documents if doc.resource_type == ResourceType.POST}
    if not posts:
        return

    section_role = (
        CategoryHubSection.objects.filter(
            is_active=True,
            hub__in=active_hubs(locale=locale),
            category__tree_id=OuterRef("rubric__tree_id"),
            category__lft__lte=OuterRef("rubric__lft"),
            category__rght__gte=OuterRef("rubric__rght"),
        )
        .order_by("-category__level", "hub_id", "pk")
        .values("role")[:1]
    )
    rubric_name = F("rubric__value")
    display_name = rubric_name
    if locale != settings.LANGUAGE_CODE:
        display_name = Coalesce(translated_category_name(OuterRef("rubric_id"), locale), rubric_name)
    labels = Post.objects.filter(pk__in=posts).values_list("pk", rubric_name, display_name, Subquery(section_role))
    for post_id, value, localized_value, role in labels:
        source_name = plain(value)
        if role is None:
            role = _legacy_rubric_role(source_name)
        label = ROLE_LABELS.get(role)
        posts[post_id].post_badge = gettext(label) if label else plain(localized_value) or source_name
