"""Django language configuration and the public language selector."""

from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.http import HttpResponseBadRequest, HttpResponseRedirect, QueryDict
from django.urls import Resolver404, resolve, reverse, translate_url
from django.utils import translation
from django.utils.cache import add_never_cache_headers, patch_vary_headers
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST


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
    unavailable = request.GET.get("translation-unavailable")
    fallback_notice = None
    if unavailable in dict(settings.LANGUAGES) and unavailable != settings.LANGUAGE_CODE:
        with translation.override(unavailable):
            fallback_notice = translation.gettext("Цей переклад ще недоступний. Показано оригінал.")
    return {
        "site_languages": settings.LANGUAGES,
        "site_language": translation.get_language(),
        "fallback_notice": fallback_notice,
        "fallback_notice_locale": unavailable,
    }


def localized_home_redirect(request):
    """Only the unprefixed home is a neutral point for language negotiation."""
    if translation.get_language_from_path(request.path_info):
        return None
    locale = translation.get_language_from_request(request)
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
            if match:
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
