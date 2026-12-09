"""Version the canonical article while keeping Post as the public read
model."""

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from core.utils.localization import content_language_choices, normalize_locale

from .crop_hub import public_categories
from .localized_content import TranslationConflict, _digest, clean_rich_text, require_access
from .localized_models import LocalizedRevision, LocalizedText, OriginalArticle
from .models import Post
from .publication_checks import PostPublicationApproval, SitePostPublication, material_digest

ORIGINAL_STREAM = "und"
MATERIAL_FIELDS = ("title", "text", "sources", "author", "source", "meta_title", "meta_description")
DETAIL_VISIBILITY = Q(original_editorial__isnull=True) | Q(status=True) | Q(original_editorial__legacy_detail=True)


def _revision_payload(values):
    return {
        "title": values["title"],
        "body": values["text"],
        "sources": values["sources"] or "",
        "meta_title": values["meta_title"] or "",
        "meta_description": values["meta_description"] or "",
        "original_fields": {key: values[key] for key in ("author", "source")},
    }


def _snapshot(post):
    return {key: getattr(post, key) for key in MATERIAL_FIELDS}


def _revision_values(revision):
    return {
        "title": revision.title,
        "text": revision.body,
        "sources": revision.sources or None,
        "meta_title": revision.meta_title or None,
        "meta_description": revision.meta_description or None,
        **revision.original_fields,
    }


def _original_digest(post):
    return _digest(_snapshot(post))


def _text(post):
    return LocalizedText.objects.get_or_create(post=post, locale=ORIGINAL_STREAM)[0]


def _ensure_original(post, *, new=False):
    state, created = OriginalArticle.objects.get_or_create(
        post=post, defaults={"awaiting_first_publication": new, "legacy_detail": not new}
    )
    if created and not new:
        fields = _snapshot(post)
        state.current_revision = LocalizedRevision.objects.create(
            text=_text(post),
            status=LocalizedRevision.Status.LEGACY,
            source_digest=_original_digest(post),
            import_digest=_digest(fields),
            **_revision_payload(fields),
        )
        state.save(update_fields=["current_revision"])
    return state


def stage_original(*, post, actor, fields, new=False, activate=False):
    """Called by the authorized writer inside its transaction with the Post
    locked."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Staging an original requires an atomic write.")
    state = _ensure_original(post, new=new)
    edits = {key: value for key, value in fields.items() if key in MATERIAL_FIELDS}
    if not edits and not (new or activate):
        return None
    current = _snapshot(post)
    source = _original_digest(post)
    base = state.current_revision_id
    text = _text(post)
    draft = edits and (
        text.revisions.filter(
            status=LocalizedRevision.Status.DRAFT, created_by=actor, base_revision_id=base, source_digest=source
        )
        .order_by("-id")
        .first()
    )
    desired = (_revision_values(draft) if draft else current) | edits
    for key in ("text", "sources"):
        if new or (key in edits and desired[key] != current[key]):
            desired[key] = clean_rich_text(desired[key] or "", original=True) or (None if key == "sources" else "")
    if not draft and desired == current and not (new or activate):
        return None
    if not desired["title"].strip() or not desired["text"].strip():
        raise ValidationError(_("A title and body are required."))
    revision, _created = LocalizedRevision.objects.get_or_create(
        text=text,
        import_digest=_digest([desired, source, base, actor.pk]),
        defaults={**_revision_payload(desired), "base_revision_id": base, "source_digest": source, "created_by": actor},
    )
    return revision


def save_original_fields(post, actor, values):
    """Keep the stored original in the form/serializer instance before the
    legacy save."""
    requested_status = values.pop("status", post.status)
    review_requested = values.pop("review_original", False)
    revision = stage_original(
        post=post, actor=actor, fields=values, activate=review_requested or (requested_status and not post.status)
    )
    for key in MATERIAL_FIELDS:
        values.pop(key, None)
    if not requested_status and post.status:
        require_access(actor, post, publishing=True)
        _withdraw_original(post)
    return revision


def _require_local_publication(post):
    site_id = getattr(settings, "SITE_ID", None)
    if SitePostPublication.objects.filter(post=post, enabled=True).exclude(site_id=site_id).exists():
        raise PermissionDenied(_("Reconcile this original’s publications on the other sites first."))


def _withdraw_original(post):
    _require_local_publication(post)
    post.status = False
    post.save(update_fields=["status"])
    OriginalArticle.objects.filter(post=post).update(legacy_detail=False)
    SitePostPublication.objects.filter(site_id=settings.SITE_ID, post=post, translation__isnull=True).update(
        enabled=False
    )


def _publish_original(post, state, revision):
    site_id = getattr(settings, "SITE_ID", None)
    if not site_id:
        raise TranslationConflict(_("Configure the current publication site first."))
    if not post.rubric.parent_id or not public_categories().filter(pk=post.rubric_id).exists():
        raise TranslationConflict(_("Choose an article category that has a public route."))
    _require_local_publication(post)
    originals = SitePostPublication.objects.filter(post=post, translation__isnull=True)
    canonical_path = post.get_absolute_url()
    site_originals = list(originals.filter(site_id=site_id).select_related("approval").order_by("pk"))
    current = next((item for item in site_originals if item.canonical_path == canonical_path), None)
    if current is None and site_originals:
        if len(site_originals) != 1:
            raise TranslationConflict(_("Reconcile the existing original publication addresses first."))
        current = site_originals[0]
    conflict = SitePostPublication.objects.filter(site_id=site_id, post=post, content_locale=revision.reviewed_locale)
    if current:
        conflict = conflict.exclude(pk=current.pk)
    if conflict.exists():
        raise TranslationConflict(_("This language already has a separate publication for the article."))
    occupied_path = SitePostPublication.objects.filter(site_id=site_id, canonical_path=canonical_path)
    if occupied_path.exclude(pk=current.pk if current else None).exists():
        raise TranslationConflict(_("The canonical address belongs to a different publication."))

    fields = _revision_values(revision)
    first_publication = state.awaiting_first_publication
    state.current_revision = revision
    state.awaiting_first_publication = False
    state.legacy_detail = False
    state.save(update_fields=["current_revision", "awaiting_first_publication", "legacy_detail"])
    for key, value in fields.items():
        setattr(post, key, value)
    post.status = True
    post.update_date = timezone.now()
    if first_publication:
        post.publish_date = post.update_date
    post.save(update_fields=[*fields, "status", "update_date", "publish_date"])
    reviewed_material_digest = material_digest(post)
    approval, _created = PostPublicationApproval.objects.get_or_create(
        original_revision=revision,
        defaults={
            "post": post,
            "content_locale": revision.reviewed_locale,
            "content_digest": reviewed_material_digest,
            "reviewed_by": revision.reviewed_by,
            "reviewed_at": revision.reviewed_at,
            "language_verified": True,
            "provenance": {"original_revision": revision.pk, "mixed_language": revision.mixed_language},
        },
    )
    if approval.content_digest != reviewed_material_digest:
        raise TranslationConflict(_("The original article changed. Prepare another revision."))
    publication_fields = {
        "canonical_path": canonical_path,
        "approval": approval,
        "category_id": post.rubric_id,
        "content_locale": revision.reviewed_locale,
        "enabled": True,
        "publish_at": timezone.now(),
    }
    if current:
        if (
            current.content_locale == ORIGINAL_STREAM
            and current.approval.legacy_published
            and current.approval.legacy_site_id == site_id
            and not current.approval.language_verified
        ):
            publication_fields["retains_legacy_catalog_scope"] = True
        for field, value in publication_fields.items():
            setattr(current, field, value)
        current.save(update_fields=publication_fields)
    else:
        SitePostPublication.objects.create(site_id=site_id, post=post, **publication_fields)


@transaction.atomic
def change_original(*, actor, revision_id, action, confirm_language=False, content_language="", mixed_language=False):
    revision = LocalizedRevision.objects.select_related("text").get(pk=revision_id, text__locale=ORIGINAL_STREAM)
    post = Post.objects.select_for_update().get(pk=revision.text.post_id)
    revision = LocalizedRevision.objects.select_for_update().get(pk=revision_id)
    if action != "submit" or not actor.is_active or revision.created_by_id != actor.pk:
        require_access(
            actor,
            post,
            publishing=action in {"publish", "unpublish"},
            review=action in {"approve", "reject"},
            reading=action == "submit",
        )
    state = OriginalArticle.objects.get(post=post)
    status = LocalizedRevision.Status
    if action == "unpublish" and state.current_revision_id == revision.pk and not state.awaiting_first_publication:
        _withdraw_original(post)
        return revision
    if action == "publish" and state.current_revision_id == revision.pk and revision.status == status.APPROVED:
        if not post.status:
            _publish_original(post, state, revision)
        return revision
    if action != "reject" and (
        revision.base_revision_id != state.current_revision_id or revision.source_digest != _original_digest(post)
    ):
        raise TranslationConflict(_("The original article changed. Prepare another revision."))
    if action == "submit" and revision.status in (status.DRAFT, status.REVIEW):
        revision.status = status.REVIEW
    elif action in {"approve", "reject"} and revision.status == status.REVIEW:
        if action == "approve":
            locale = normalize_locale(content_language)
            if not confirm_language or locale == ORIGINAL_STREAM or locale not in dict(content_language_choices()):
                raise ValidationError(_("Review the full revision and confirm its content language."))
            revision.reviewed_locale = locale
            revision.mixed_language = mixed_language
        revision.status = status.APPROVED if action == "approve" else status.REJECTED
        revision.reviewed_by = actor
        revision.reviewed_at = timezone.now()
    elif action == "publish" and revision.status == status.APPROVED:
        _publish_original(post, state, revision)
        return revision
    else:
        raise TranslationConflict(_("The action is unavailable for this revision status."))
    revision.save(update_fields=["status", "reviewed_by", "reviewed_at", "reviewed_locale", "mixed_language"])
    return revision
