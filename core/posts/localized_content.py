"""Transactional editorial operations shared by Django Admin and Content
API."""

import hashlib
import json
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.flatpages.models import FlatPage
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone
from django.utils.translation import gettext as _
from lxml import html

from core.catalog.access_models import RelationSiteGrant
from core.classifier.publication_checks import SiteCategoryConfiguration
from core.utils.localization import content_language_choices, normalize_locale

from .crop_hub import public_posts
from .localized_models import LocalizedRevision, LocalizedText, OriginalArticle
from .models import Post
from .publication_checks import PostPublicationApproval, SitePostPublication, material_digest


class TranslationConflict(Exception):
    pass


TEXT_FIELDS = ("title", "body", "sources", "meta_title", "meta_description")
ALLOWED_TAGS = {
    "a",
    "b",
    "blockquote",
    "br",
    "caption",
    "code",
    "dd",
    "div",
    "dl",
    "dt",
    "em",
    "h2",
    "h3",
    "h4",
    "h5",
    "hr",
    "i",
    "li",
    "ol",
    "p",
    "pre",
    "s",
    "span",
    "strong",
    "sub",
    "sup",
    "table",
    "tbody",
    "td",
    "th",
    "thead",
    "tr",
    "ul",
}


ORIGINAL_MEDIA_TAGS = {"figure", "figcaption", "h1", "h6", "img", "mark", "small", "tfoot", "u"}


def _content_url(value, *, original=False, image=False):
    if not value or value.startswith("//") or any(char.isspace() or char == "\\" or ord(char) < 32 for char in value):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    if parts.scheme in {"https", "http"} or (parts.scheme == "mailto" and not image):
        return True
    return not parts.scheme and not parts.netloc and (original or value.startswith("/"))


def _preserve_original_attributes(element, attributes):
    for key in ("id", "class", "title", "alt"):
        if key in attributes:
            element.set(key, attributes[key])
    for key in ("width", "height", "colspan", "rowspan"):
        value = attributes.get(key, "")
        if value.isascii() and value.isdecimal() and len(value) <= 4:
            element.set(key, value)
    if element.tag == "img" and _content_url(attributes.get("src"), original=True, image=True):
        element.set("src", attributes["src"])


def clean_rich_text(value, *, original=False):
    if not value:
        return ""
    allowed = ALLOWED_TAGS | ORIGINAL_MEDIA_TAGS if original else ALLOWED_TAGS
    fragment = html.fragment_fromstring(value, create_parent="div")
    for element in list(fragment.iterdescendants()):
        tag = element.tag
        if not isinstance(tag, str) or tag in {"script", "style", "iframe", "object", "svg", "math"}:
            if isinstance(tag, str):
                element.drop_tree()
            else:
                element.getparent().remove(element)
        elif tag not in allowed:
            element.drop_tag()
        else:
            attributes = dict(element.attrib)
            element.attrib.clear()
            if tag == "a" and _content_url(attributes.get("href"), original=original):
                element.set("href", attributes["href"])
            if original:
                _preserve_original_attributes(element, attributes)
                if tag == "img" and not element.get("src"):
                    element.drop_tree()
    return html.tostring(fragment, encoding="unicode")[5:-6]


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def source_digest(source):
    if isinstance(source, Post):
        return _digest([material_digest(source), source.meta_title, source.meta_description, source.absolute_url])
    return _digest([source.title, source.content, source.url])


def _site_id():
    return getattr(settings, "SITE_ID", None)


def require_access(actor, source, *, publishing=False, review=False, reading=False):
    if not actor.is_active:
        raise PermissionDenied
    if isinstance(source, FlatPage) and not source.sites.filter(pk=_site_id()).exists():
        raise PermissionDenied
    if actor.is_superuser:
        return
    if (
        reading
        and actor.has_perm("posts.publish_localizedtext")
        and RelationSiteGrant.objects.filter(actor=actor, site_id=_site_id(), can_review=True).exists()
    ):
        return
    if publishing or review:
        if not actor.has_perm("posts.publish_localizedtext"):
            raise PermissionDenied
        grant = RelationSiteGrant.objects.filter(actor=actor, site_id=_site_id(), can_review=True)
        if publishing:
            grant = grant.filter(can_publish=True)
        if not grant.exists():
            raise PermissionDenied
    elif isinstance(source, Post):
        if actor.has_perm("posts.change_post") or (
            source.publisher_id == actor.pk and actor.has_perm("posts.change_own_post")
        ):
            return
        raise PermissionDenied
    elif not actor.has_perm("flatpages.change_flatpage"):
        raise PermissionDenied


def eligible_translation_publications(*, include_hidden_categories=False, site_id=None):
    publications = SitePostPublication.objects.filter(
        site_id=_site_id() if site_id is None else site_id,
        enabled=True,
        publish_at__lte=timezone.now(),
        post_id__in=public_posts().values("pk"),
        translation__status=LocalizedRevision.Status.APPROVED,
        approval__language_verified=True,
        approval__reviewed_at__lte=timezone.now(),
        content_locale__in=dict(content_language_choices()),
    ).exclude(content_locale="und")
    if include_hidden_categories:
        return publications
    hidden = SiteCategoryConfiguration.objects.filter(
        site_id=OuterRef("site_id"),
        content_locale=OuterRef("content_locale"),
        visible=False,
        category__tree_id=OuterRef("post__rubric__tree_id"),
        category__lft__lte=OuterRef("post__rubric__lft"),
        category__rght__gte=OuterRef("post__rubric__rght"),
    )
    return publications.filter(~Exists(hidden))


def _publication(text):
    return SitePostPublication.objects.filter(site_id=_site_id(), post_id=text.post_id, content_locale=text.locale)


def _current_revision_id(text, *, enabled_only=False):
    if text.flatpage_id:
        return text.flatpage_live_revision_id if text.flatpage_enabled or not enabled_only else None
    publications = _publication(text)
    if enabled_only:
        publications = publications.filter(enabled=True)
    return publications.values_list("translation_id", flat=True).first()


def is_published(revision):
    if revision.text.locale == "und" and revision.text.post_id:
        return OriginalArticle.objects.filter(current_revision=revision, post__status=True).exists()
    return _current_revision_id(revision.text, enabled_only=True) == revision.pk


def has_publication(revision):
    text = revision.text
    if text.locale == "und" and text.post_id:
        return is_published(revision)
    if text.locale not in dict(settings.LANGUAGES) or text.locale not in dict(content_language_choices()):
        return False
    if text.flatpage_id:
        return not text.flatpage.registration_required and is_published(revision)
    return eligible_translation_publications().filter(translation_id=revision.pk).exists()


def _locked_source(post_id, flatpage_id):
    if bool(post_id) == bool(flatpage_id):
        raise ValidationError(_("Choose one article or one flat page."))
    model, pk = (Post, post_id) if post_id else (FlatPage, flatpage_id)
    return model.objects.select_for_update().get(pk=pk)


@transaction.atomic
def import_translation(*, actor, locale, fields, post_id=None, flatpage_id=None, expected_source_digest=None):
    locale = normalize_locale(locale)
    if locale in (settings.LANGUAGE_CODE, "und") or locale not in dict(content_language_choices()) or len(locale) > 35:
        raise ValidationError(_("Choose an enabled translation language."))
    source = _locked_source(post_id, flatpage_id)
    require_access(actor, source)
    current_source_digest = source_digest(source)
    if expected_source_digest is not None and current_source_digest != expected_source_digest:
        raise TranslationConflict(_("The source changed. Review the current original before importing."))
    text, _created = LocalizedText.objects.get_or_create(
        post_id=post_id, flatpage_id=flatpage_id, flatpage_site_id=_site_id() if flatpage_id else None, locale=locale
    )
    base_revision_id = _current_revision_id(text)
    fields = {key: fields.get(key, "") for key in TEXT_FIELDS}
    for key in ("body", "sources"):
        fields[key] = clean_rich_text(fields[key])
    if not fields["title"].strip() or not fields["body"].strip():
        raise ValidationError(_("A title and body are required."))
    digest = _digest([fields, current_source_digest, base_revision_id])
    if base_revision_id:
        live = LocalizedRevision.objects.get(pk=base_revision_id)
        if live.source_digest == current_source_digest and all(
            getattr(live, key) == value for key, value in fields.items()
        ):
            return live, False
    return LocalizedRevision.objects.get_or_create(
        text=text,
        import_digest=digest,
        defaults={
            **fields,
            "base_revision_id": base_revision_id,
            "source_digest": current_source_digest,
            "created_by": actor,
        },
    )


def _assert_fresh(revision, source):
    if revision.source_digest != source_digest(source) or _current_revision_id(revision.text) not in (
        revision.base_revision_id,
        revision.pk,
    ):
        raise TranslationConflict(_("The source or published revision changed. Import the translation again."))


def _publish(source, revision):
    now = timezone.now()
    text = revision.text
    if text.flatpage_id:
        text.flatpage_live_revision = revision
        text.flatpage_enabled = True
        text.save(update_fields=["flatpage_live_revision", "flatpage_enabled"])
        return
    if not public_posts().filter(pk=source.pk).exists():
        raise TranslationConflict(_("Publish the original article first."))
    if _publication(text).filter(translation__isnull=True).exists():
        raise TranslationConflict(_("This language already identifies an original publication."))
    review_digest = _digest(
        [revision.import_digest, revision.pk, revision.reviewed_at.isoformat(), revision.reviewed_by_id]
    )
    approval, _created = PostPublicationApproval.objects.get_or_create(
        post=source,
        content_digest=review_digest,
        content_locale=text.locale,
        original_revision=None,
        defaults={
            "reviewed_by": revision.reviewed_by,
            "reviewed_at": revision.reviewed_at,
            "language_verified": True,
            "provenance": {
                "translation_revision": revision.pk,
                "source_digest": revision.source_digest,
                "import_digest": revision.import_digest,
            },
        },
    )
    SitePostPublication.objects.update_or_create(
        site_id=_site_id(),
        post=source,
        content_locale=text.locale,
        defaults={
            "approval": approval,
            "translation": revision,
            "category_id": source.rubric_id,
            "canonical_path": f"/{text.locale}{source.get_absolute_url()}",
            "enabled": True,
            "publish_at": now,
        },
    )


@transaction.atomic
def change_translation(
    *, actor, revision_id, action, confirm_language=False, content_language="", mixed_language=False
):
    anchor = LocalizedRevision.objects.select_related("text").get(pk=revision_id).text
    if anchor.locale == "und" and anchor.post_id:
        from .original_editorial import change_original

        return change_original(
            actor=actor,
            revision_id=revision_id,
            action=action,
            confirm_language=confirm_language,
            content_language=content_language,
            mixed_language=mixed_language,
        )
    if anchor.flatpage_id and anchor.flatpage_site_id != _site_id():
        raise PermissionDenied
    source = _locked_source(anchor.post_id, anchor.flatpage_id)
    revision = LocalizedRevision.objects.select_for_update().select_related("text").get(pk=revision_id)
    require_access(actor, source, publishing=action in {"publish", "unpublish"}, review=action in {"approve", "reject"})
    status = LocalizedRevision.Status
    live_id = _current_revision_id(revision.text, enabled_only=True)
    if action == "unpublish":
        if live_id != revision.pk:
            raise TranslationConflict(_("This revision is no longer published."))
        if anchor.flatpage_id:
            LocalizedText.objects.filter(pk=anchor.pk).update(flatpage_enabled=False)
        else:
            _publication(anchor).update(enabled=False)
        return revision
    if anchor.locale not in dict(content_language_choices()):
        raise TranslationConflict(_("This translation language is disabled."))
    if action == "publish" and live_id == revision.pk:
        return revision
    if action != "reject":
        _assert_fresh(revision, source)
    if action == "submit" and revision.status in (status.DRAFT, status.REVIEW):
        revision.status = status.REVIEW
    elif action in {"approve", "reject"} and revision.status == status.REVIEW:
        if action == "approve" and not confirm_language:
            raise ValidationError(_("Confirm the language after reviewing the entire revision."))
        revision.status = status.APPROVED if action == "approve" else status.REJECTED
        revision.reviewed_by = actor
        revision.reviewed_at = timezone.now()
    elif action == "publish" and revision.status == status.APPROVED:
        _publish(source, revision)
        return revision
    else:
        raise TranslationConflict(_("The action is unavailable for this revision status."))
    revision.save(update_fields=["status", "reviewed_by", "reviewed_at"])
    return revision
