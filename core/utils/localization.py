"""Django language configuration and the public language selector."""

from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.http import HttpResponseBadRequest, HttpResponseRedirect, QueryDict
from django.urls import Resolver404, resolve, reverse, translate_url
from django.utils import translation
from django.utils.cache import add_never_cache_headers, patch_vary_headers
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

FOOTER_FLATPAGES = (
    ("about", _("Про нас")),
    ("privacy_policy", _("Політика конфіденційності")),
    ("cookies_policy", _("Політика cookies")),
    ("terms", _("Умови користування")),
    ("publication_rules", _("Правила публікацій")),
    ("adverts_rules", _("Правила оголошень")),
)


def normalize_locale(value):
    return value.strip().lower().replace("_", "-")


def content_language_choices():
    allowed = settings.CONTENT_LANGUAGES
    return tuple((code, label) for code, label in settings.LANGUAGES if allowed is None or code in allowed)


def original_post_path(stored_path):
    parts = stored_path.split("/")
    # Historical writes from translated Admin routes could save a language
    # prefix. An ordinary post path has exactly three non-empty segments.
    if len(parts) == 5 and not parts[0] and parts[-1].endswith(".html"):
        try:
            translation.get_language_info(parts[1])
        except KeyError:
            pass
        else:
            return "/" + "/".join(parts[2:])
    return stored_path


def language_switcher(request):
    from django.contrib.sites.shortcuts import get_current_site

    from core.posts.localized_views import flatpage_path, flatpage_translations

    locale = translation.get_language()
    paths = {f"/{slug}/" for slug, _label in FOOTER_FLATPAGES}
    if locale != settings.LANGUAGE_CODE:
        paths = set(
            flatpage_translations(get_current_site(request).pk)
            .filter(locale=locale, flatpage__url__in=paths, flatpage__registration_required=False)
            .values_list("flatpage__url", flat=True)
        )
    cookie_policy_locale = locale if "/cookies_policy/" in paths else settings.LANGUAGE_CODE
    return {
        "site_languages": settings.LANGUAGES,
        "site_language": locale,
        "site_original_language": settings.LANGUAGE_CODE,
        "site_flatpage_links": [
            {"label": label, "url": flatpage_path(f"/{slug}/", locale)}
            for slug, label in FOOTER_FLATPAGES
            if f"/{slug}/" in paths
        ],
        "cookie_policy_locale": cookie_policy_locale,
        "cookie_policy_url": flatpage_path("/cookies_policy/", cookie_policy_locale),
    }


def localized_home_redirect(request):
    """Only the unprefixed home is a neutral point for language negotiation."""
    if translation.get_language_from_path(request.path_info):
        return None
    if settings.ENABLE_HOME_LANGUAGE_NEGOTIATION:
        locale = translation.get_language_from_request(request)
    else:
        # The switcher writes a supported language code to this cookie.
        locale = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
        if locale not in dict(settings.LANGUAGES):
            return None
    if locale == settings.LANGUAGE_CODE:
        return None
    response = HttpResponseRedirect(translate_url(request.get_full_path(), locale))
    patch_vary_headers(response, ("Cookie", "Accept-Language"))
    add_never_cache_headers(response)
    return response


@require_POST
def switch_language(request):
    locale = normalize_locale(request.POST.get("language", ""))
    if locale not in dict(settings.LANGUAGES):
        return HttpResponseBadRequest("Unsupported interface language.")

    path = request.POST.get("next", "")
    with translation.override(locale):
        target = reverse("index")
    if (
        path.startswith("/")
        and not path.startswith("//")
        and url_has_allowed_host_and_scheme(path, allowed_hosts=set(), require_https=request.is_secure())
    ):
        parts = urlsplit(path)
        query = QueryDict(parts.query, mutable=True)
        query.pop("translation-unavailable", None)
        path = parts._replace(query=query.urlencode()).geturl()
        original_locale = translation.get_language_from_path(parts.path) or settings.LANGUAGE_CODE
        with translation.override(original_locale):
            try:
                match = resolve(unquote(parts.path))
            except Resolver404:
                match = None
            if match and _has_localized_destination(request, match, locale):
                target = translate_url(path, locale)

    response = HttpResponseRedirect(target)
    response.set_cookie(
        settings.LANGUAGE_COOKIE_NAME,
        locale,
        max_age=settings.LANGUAGE_COOKIE_AGE,
        path=settings.LANGUAGE_COOKIE_PATH,
        domain=settings.LANGUAGE_COOKIE_DOMAIN,
        secure=settings.LANGUAGE_COOKIE_SECURE,
        httponly=settings.LANGUAGE_COOKIE_HTTPONLY,
        samesite=settings.LANGUAGE_COOKIE_SAMESITE,
    )
    add_never_cache_headers(response)
    return response


def _has_localized_destination(request, match, locale):
    from django.contrib.sites.shortcuts import get_current_site

    from core.posts.localized_content import eligible_translation_publications
    from core.posts.localized_views import flatpage_translations

    if locale == settings.LANGUAGE_CODE:
        return True
    if match.url_name == "post-detail":
        return eligible_translation_publications().filter(post_id=match.kwargs["pk"], content_locale=locale).exists()
    if match.url_name == "gallery":
        return (
            eligible_translation_publications().filter(post_id=match.kwargs["post_id"], content_locale=locale).exists()
        )
    if match.url_name == "django.contrib.flatpages.views.flatpage":
        path = "/" + match.kwargs["url"].lstrip("/")
        return flatpage_translations(get_current_site(request).pk).filter(flatpage__url=path, locale=locale).exists()
    return True
