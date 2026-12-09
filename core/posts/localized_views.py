from copy import copy
from urllib.parse import unquote

from django.conf import settings
from django.contrib.flatpages.models import FlatPage
from django.contrib.flatpages.views import flatpage, render_flatpage
from django.contrib.sites.shortcuts import get_current_site
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import translation
from django.utils.cache import add_never_cache_headers
from django.utils.html import escape

from core.utils.localization import content_language_choices

from .localized_content import eligible_translation_publications
from .localized_models import LocalizedText


def flatpage_path(url, locale):
    with translation.override(locale):
        return reverse("django.contrib.flatpages.views.flatpage", args=[url.lstrip("/")])


def flatpage_translations(site_id):
    return LocalizedText.objects.filter(
        flatpage_site_id=site_id,
        flatpage__sites=site_id,
        locale__in=dict(content_language_choices()),
        flatpage_enabled=True,
        flatpage_live_revision__status="approved",
    ).exclude(locale__in=(settings.LANGUAGE_CODE, "und"))


def flatpage_sitemap_paths(site_id):
    originals = FlatPage.objects.filter(sites=site_id, registration_required=False).values_list("url", flat=True)
    for url in originals:
        if url.strip("/"):
            yield flatpage_path(url, settings.LANGUAGE_CODE)
    translations = flatpage_translations(site_id).filter(flatpage__registration_required=False)
    for url, locale in translations.values_list("flatpage__url", "locale"):
        if url.strip("/"):
            yield flatpage_path(url, locale)


def flatpage_with_translation(request, url):
    base_locale = settings.LANGUAGE_CODE
    locale = request.LANGUAGE_CODE
    path = "/" + url.lstrip("/")
    site = get_current_site(request)
    site_translations = flatpage_translations(site.pk)
    try:
        page = get_object_or_404(FlatPage, url=path, sites=site.pk)
    except Http404:
        if locale != base_locale and not (
            settings.APPEND_SLASH
            and not path.endswith("/")
            and site_translations.filter(flatpage__url=f"{path}/", locale=locale).exists()
        ):
            raise
        return flatpage(request, url)
    translations = {
        item.locale: item.flatpage_live_revision
        for item in site_translations.filter(flatpage=page).select_related("flatpage_live_revision")
    }
    revision = translations.get(locale)
    if locale != base_locale and revision is None:
        raise Http404
    if page.registration_required and not request.user.is_authenticated:
        return render_flatpage(request, page)
    if revision is not None:
        page.title = escape(revision.title)
        page.content = revision.body
        page.translation_metadata = {
            "title": revision.meta_title or revision.title,
            "description": revision.meta_description,
        }
    page.content_locale = locale
    page.canonical_path = flatpage_path(page.url, locale)
    if translations and not page.registration_required:
        page.language_alternates = [(code, flatpage_path(page.url, code)) for code in (base_locale, *translations)]
    response = render_flatpage(request, page)
    if page.registration_required:
        response["X-Robots-Tag"] = "noindex, nofollow"
    add_never_cache_headers(response)
    return response


def post_language_publications(post):
    return eligible_translation_publications().filter(post=post).select_related("translation", "approval")


def posts_in_locale(queryset):
    locale = translation.get_language()
    if locale == settings.LANGUAGE_CODE:
        return queryset
    publications = eligible_translation_publications().filter(content_locale=locale)
    return queryset.filter(pk__in=publications.values("post_id"))


def card_publications(post_ids):
    locale = translation.get_language()
    if not post_ids or not locale or locale == settings.LANGUAGE_CODE:
        return {}
    publications = (
        eligible_translation_publications()
        .filter(content_locale=locale, post_id__in=post_ids)
        .select_related("translation")
    )
    return {item.post_id: item for item in publications}


def localized_post_cards(posts):
    if translation.get_language() == settings.LANGUAGE_CODE:
        return posts
    posts = list(posts)
    if not posts:
        return posts
    by_post = card_publications([post.pk for post in posts])
    cards = []
    for post in posts:
        publication = by_post.get(post.pk)
        if publication is None:
            continue
        post = copy(post)
        post.title = publication.translation.title
        post.text = publication.translation.body
        post.display_url = publication.canonical_path
        cards.append(post)
    return cards


def localized_guide_posts(placements):
    return localized_post_cards([placement.post for placement in placements])


def same_canonical_path(request_path, encoded_path):
    # Django's request.path already decoded the request once. Compare to
    # the single decoded representation of the URL generated by reverse().
    return request_path == unquote(encoded_path)
