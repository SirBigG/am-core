"""Site-scoped SEO metadata and discovery for the public category routes."""

from collections import defaultdict
from dataclasses import dataclass
from html import unescape
from urllib.parse import unquote

from django.conf import settings
from django.contrib.sites.shortcuts import get_current_site
from django.db.models import F, Q
from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from django.utils.html import strip_tags
from django.utils.translation import override
from lxml import html

from core.posts.crop_hub import public_categories
from core.posts.guide_hub import public_guide_placements
from core.posts.localized_content import eligible_translation_publications
from core.utils.localization import content_language_choices

from .models import (
    Category,
    CategoryPresentationMode,
    CategorySEOConfiguration,
    CategoryTranslation,
    CategoryURLRedirect,
)
from .publication_checks import SiteCategoryConfiguration, SiteContentPolicy


@dataclass(frozen=True)
class CategorySEOVariant:
    locale: str
    canonical_url: str
    index_enabled: bool
    rejection_reasons: tuple[str, ...]

    @property
    def eligible(self):
        return not self.rejection_reasons


def _absolute(path):
    origin = settings.HOST.rstrip("/")
    if "://" not in origin:
        origin = f"https://{origin}"
    return origin + path if path else ""


def _category_paths(category, locale):
    if category.level == 0:
        name, kwargs = "categories-root", {"slug": category.slug}
    elif category.level == 1 and category.parent_id:
        name, kwargs = "parent-category-index", {"parent": category.slug}
    elif category.level == 2 and category.parent_id:
        name, kwargs = "posts-list-view", {"parent": category.parent.slug, "child": category.slug}
    else:
        return "", ""
    with override(locale):
        try:
            path = reverse(name, kwargs=kwargs)
            match = resolve(unquote(path))
        except NoReverseMatch, Resolver404:
            return "", ""
    if match.url_name != name or match.kwargs != kwargs:
        return "", ""
    return path, name


def _translated_text(value):
    return any(character.isalnum() for character in unescape(strip_tags(value)))


def _translated_introduction(value):
    fragment = html.fragment_fromstring(value, create_parent=True)
    for node in fragment.xpath(".//script | .//style | .//template | .//*[@hidden]"):
        node.drop_tree()
    return any(character.isalnum() for character in fragment.text_content())


def _ancestors(category):
    nodes = []
    while category is not None:
        nodes.append(category)
        category = category.parent
    return nodes


def _category_publications(categories, site_id, locales):
    """Mirror the unfiltered category landings, including curated
    placements."""
    if not locales:
        return set()
    parents = {item.pk for item in categories if item.level == 1}
    guides = {
        item.pk
        for item in categories
        if item.level == 2 and item.presentation_mode == CategoryPresentationMode.GUIDE_HUB
    }
    catalogs = {item.pk for item in categories if item.level == 2} - guides
    if not (parents or guides or catalogs):
        return set()
    placements = defaultdict(set)
    if guides:
        for post_id, category_id in (
            public_guide_placements()
            .filter(section__category_id__in=guides)
            .values_list("post_id", "section__category_id")
        ):
            placements[post_id].add(category_id)
    publications = eligible_translation_publications(site_id=site_id).filter(content_locale__in=locales)
    rows = publications.filter(
        Q(post__rubric_id__in=catalogs) | Q(post__rubric__parent_id__in=parents) | Q(post_id__in=placements)
    ).values_list("content_locale", "post_id", "post__rubric_id", "post__rubric__parent_id")
    visible = set()
    for locale, post_id, rubric_id, parent_id in rows:
        visible.update((category_id, locale) for category_id in placements[post_id])
        if rubric_id in catalogs:
            visible.add((rubric_id, locale))
        if parent_id in parents:
            visible.add((parent_id, locale))
    return visible


class CategorySEO:
    """Resolve the same variants for a rendered page, an editor, or the
    sitemap."""

    def __init__(self, category_ids, *, site_id, extra_locales=()):
        self.primary = settings.LANGUAGE_CODE
        self.enabled = dict(content_language_choices())
        self.locales = tuple(dict.fromkeys((self.primary, *self.enabled, *extra_locales)))
        self.categories = (
            Category.objects.filter(pk__in=category_ids, level__lte=2)
            .select_related("parent__parent", "crop_hub")
            .in_bulk()
        )
        self.site_id = site_id
        self.ancestors = {pk: _ancestors(category) for pk, category in self.categories.items()}
        self.original_routes = {pk: _category_paths(category, self.primary) for pk, category in self.categories.items()}
        ancestor_ids = {ancestor.pk for chain in self.ancestors.values() for ancestor in chain}
        self.policy = SiteContentPolicy.objects.filter(site_id=site_id).first()
        self.hidden = set(
            SiteCategoryConfiguration.objects.filter(
                site_id=site_id, category_id__in=ancestor_ids, content_locale__in=self.locales, visible=False
            ).values_list("category_id", "content_locale")
        )
        self.approved = set(
            CategorySEOConfiguration.objects.filter(
                site_id=site_id, category_id__in=self.categories, locale__in=self.locales, index_enabled=True
            ).values_list("category_id", "locale")
        )
        self.translations = {
            (pk, locale): (name, intro)
            for pk, locale, name, intro in CategoryTranslation.objects.filter(
                category_id__in=self.categories, locale__in=self.locales
            ).values_list("category_id", "locale", "value", "text")
        }
        self.redirects = set(
            CategoryURLRedirect.objects.filter(
                old_path__in=[unquote(path) for path, _ in self.original_routes.values()],
                category__in=public_categories(),
            )
            .exclude(old_path=F("category__absolute_url"))
            .values_list("old_path", flat=True)
        )
        publication_locales = (set(extra_locales) | {locale for _, locale in self.approved}) & (
            self.enabled.keys() - {self.primary}
        )
        publication_categories = self.categories
        if not (set(extra_locales) - {self.primary}):
            publication_categories = {pk: self.categories[pk] for pk, _ in self.approved}
        self.publications = _category_publications(publication_categories.values(), site_id, publication_locales)

    def variant(self, category_id, locale):
        category = self.categories.get(category_id)
        if category is None:
            return CategorySEOVariant(locale, "", False, ("route_unavailable",))
        chain = self.ancestors[category_id]
        original_path, original_route = self.original_routes[category_id]
        category_route = original_route in ("parent-category-index", "posts-list-view")
        redirects = category_route and unquote(original_path) in self.redirects
        if redirects:
            original_path = ""
        hub = getattr(category, "crop_hub", None)
        if (
            category_route
            and hub
            and hub.is_active
            and hub.site_id in (None, self.site_id)
            and hub.locale in ("", self.primary)
            and category.absolute_url
            and category.absolute_url != unquote(original_path)
        ):
            original_path = ""
        path = original_path if locale == self.primary else _category_paths(category, locale)[0]
        reasons = []
        if not category.is_active:
            reasons.append("category_inactive")
        if any(not ancestor.is_active for ancestor in chain[1:]):
            reasons.append("ancestor_inactive")
        if not path or redirects:
            reasons.append("route_unavailable")
        if locale == self.primary:
            return CategorySEOVariant(locale, _absolute(original_path), True, tuple(reasons))
        if locale not in self.enabled:
            reasons.append("language_disabled")
        if self.policy and (
            not self.policy.active
            or not isinstance(self.policy.content_locales, list)
            or locale not in self.policy.content_locales
        ):
            reasons.append("site_language_unavailable")
        if any((ancestor.pk, locale) in self.hidden for ancestor in chain):
            reasons.append("site_category_hidden")
        index_enabled = (category_id, locale) in self.approved
        if not index_enabled:
            reasons.append("index_disabled")
        name, intro = self.translations.get((category_id, locale), ("", ""))
        if not _translated_text(name):
            reasons.append("missing_translated_name")
        substantive = (bool(intro) and _translated_introduction(intro)) or (category_id, locale) in self.publications
        if not substantive:
            reasons.append("missing_translated_content")
        return CategorySEOVariant(
            locale, _absolute(path if substantive and path else original_path), index_enabled, tuple(reasons)
        )

    def alternatives(self, category_id):
        variants = [self.variant(category_id, locale) for locale in self.locales]
        return tuple((variant.locale, variant.canonical_url) for variant in variants if variant.eligible)


def category_page_seo(request, category, *, canonical_page=None):
    if category is None:
        return {"robots": "noindex,follow"}
    category_id = category.pk
    locale = request.LANGUAGE_CODE
    seo = CategorySEO([category_id], site_id=get_current_site(request).pk, extra_locales=(locale,))
    variant = seo.variant(category_id, locale)
    match = request.resolver_match
    list_mode = match.url_name == "posts-list-child"
    canonical = variant.canonical_url
    landing = unquote(_category_paths(category, locale)[0]) == request.path
    if locale == seo.primary:
        # Preserve the established Ukrainian list and pagination canonicals.
        if landing or list_mode:
            canonical = None
        indexable = variant.eligible and (landing or list_mode) and (not request.GET or bool(canonical_page))
    else:
        if list_mode and canonical_page:
            with override(locale):
                list_path = reverse(match.url_name, kwargs=match.kwargs)
            canonical = _absolute(f"{list_path}?page={canonical_page}")
        indexable = variant.eligible and ((landing and not request.GET) or (list_mode and bool(canonical_page)))
    alternates = seo.alternatives(category_id) if indexable and landing and not request.GET else ()
    return {
        "canonical": canonical,
        "robots": "index,follow" if indexable else "noindex,follow",
        "alternates": alternates if len(alternates) > 1 else (),
    }
