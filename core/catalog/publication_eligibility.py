"""Fresh, explicitly scoped eligibility for relation publication
participants."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import Case, Q, Value, When
from django.utils import timezone

from core.classifier.models import Category
from core.classifier.publication_checks import SiteCategoryConfiguration, SiteContentPolicy
from core.posts.localized_models import LocalizedRevision
from core.posts.models import Post
from core.posts.publication_checks import PostPublicationApproval, SitePostPublication, material_digest
from core.utils.localization import content_language_choices, original_post_path

from .models import CatalogEntity, CatalogEntityState
from .relations import EntityPresentationSelection


def lock_publication_graph():
    """Serialize the small editorial graph before taking its anchor locks."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Publication graph lock requires an atomic transaction.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended('catalog-publication-graph-v1', 0))")


class PublicationUnavailable(ValidationError):
    def __init__(self):
        super().__init__("An approved publication is unavailable for this site and content language.")


def _canonical(path):
    return (
        isinstance(path, str)
        and path.startswith("/")
        and not path.startswith("//")
        and "?" not in path
        and "#" not in path
        and "\\" not in path
    )


def is_link_locale_enabled(locale):
    return (
        isinstance(locale, str)
        and locale != "und"
        and locale in dict(settings.LANGUAGES)
        and locale in dict(content_language_choices())
    )


def translated_post_path(original_path, locale):
    return f"/{locale}{original_post_path(original_path)}"


def _policy(site_id, locale, lock):
    qs = SiteContentPolicy.objects
    if lock:
        qs = qs.select_for_update()
    policy = qs.filter(site_id=site_id, active=True).first()
    if (
        not policy
        or not isinstance(locale, str)
        or not locale
        or not isinstance(policy.content_locales, list)
        or locale not in policy.content_locales
    ):
        raise PublicationUnavailable
    return policy


def _category(category_id, site_id, locale, lock):
    query = Category.objects
    if lock:
        list(query.select_for_update().order_by("pk").values_list("pk", flat=True))
    category = query.filter(pk=category_id).first()
    if category is None:
        raise PublicationUnavailable
    ancestors = list(
        query.order_by("pk").filter(
            tree_id=category.tree_id,
            lft__lte=category.lft,
            rght__gte=category.rght,
        )
    )
    if not ancestors or any(not item.is_active for item in ancestors):
        raise PublicationUnavailable
    configs = SiteCategoryConfiguration.objects.filter(
        site_id=site_id, content_locale=locale, category_id__in=[item.pk for item in ancestors]
    ).order_by("pk")
    if lock:
        configs = configs.select_for_update()
    configs = {row.category_id: row for row in configs}
    # The invisible root has no page, but all category nodes require a scoped
    # configuration; this avoids treating an absent membership as global access.
    for ancestor in ancestors:
        config = configs.get(ancestor.pk)
        if not config or not config.visible or not _canonical(config.canonical_path):
            raise PublicationUnavailable
    return configs[category.pk].canonical_path


def _post(post_id, site_id, locale, policy, lock, now):
    posts = Post.objects
    if lock:
        posts = posts.select_for_update()
    post = posts.filter(pk=post_id, status=True, publish_date__lte=now).first()
    if not post:
        raise PublicationUnavailable
    publications = SitePostPublication.objects.filter(post=post, site_id=site_id)
    locale_filter = Q(content_locale=locale)
    if locale == "und" and policy.allow_legacy_und:
        locale_filter |= Q(retains_legacy_catalog_scope=True)
    publications = publications.filter(locale_filter).order_by(
        Case(When(content_locale=locale, then=Value(0)), default=Value(1)), "pk"
    )
    if lock:
        publications = publications.select_for_update()
    publication = publications.first()
    if (
        not publication
        or not publication.enabled
        or publication.publish_at > now
        or publication.category_id != post.rubric_id
    ):
        raise PublicationUnavailable
    approvals = PostPublicationApproval.objects
    if lock:
        approvals = approvals.select_for_update()
    approval = approvals.filter(
        pk=publication.approval_id, post=post, content_locale=publication.content_locale, reviewed_at__lte=now
    ).first()
    if not approval or not approval.provenance or not _canonical(publication.canonical_path):
        raise PublicationUnavailable
    if publication.translation_id:
        revision = LocalizedRevision.objects.filter(pk=publication.translation_id, status="approved").first()
        if (
            not is_link_locale_enabled(locale)
            or not revision
            or not approval.language_verified
            or approval.provenance.get("translation_revision") != revision.pk
            or approval.provenance.get("import_digest") != revision.import_digest
            or publication.canonical_path != translated_post_path(post.absolute_url, locale)
        ):
            raise PublicationUnavailable
    elif approval.content_digest != material_digest(post) or publication.canonical_path != post.absolute_url:
        raise PublicationUnavailable
    elif locale == "und":
        legacy = approval.legacy_published and not approval.language_verified and approval.legacy_site_id == site_id
        confirmed = publication.retains_legacy_catalog_scope and approval.language_verified
        if not policy.allow_legacy_und or not (legacy or confirmed):
            raise PublicationUnavailable
    elif not approval.language_verified:
        raise PublicationUnavailable
    _category(post.rubric_id, site_id, locale, lock)
    return post.entity_id, publication.canonical_path


def eligible_participant_urls(*, site_id, content_locale, entity_ids, lock=False):
    """Resolve every participant or fail the operation without a partial
    result."""
    if lock and not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Locked eligibility requires an atomic transaction.")
    if lock:
        lock_publication_graph()
    policy = _policy(site_id, content_locale, lock)
    ids = set(entity_ids)
    query = EntityPresentationSelection.objects.filter(
        site_id=site_id, content_locale=content_locale, entity_id__in=ids, approved=True
    ).order_by("entity_id")
    initial = {row.entity_id: row for row in query}
    if set(initial) != ids:
        raise PublicationUnavailable
    if lock:
        # Match the existing selection writer: anchors precede selections.
        # Re-read the selections after locking anchors and reject a changed
        # binding instead of acquiring more anchor locks in reverse order.
        post_ids = {selection.post_id for selection in initial.values() if selection.post_id}
        list(Post.objects.select_for_update().filter(pk__in=post_ids).order_by("pk").values_list("pk", flat=True))
        list(Category.objects.select_for_update().order_by("pk").values_list("pk", flat=True))
        selections = {row.entity_id: row for row in query.select_for_update()}
        if set(selections) != ids or any(
            (row.post_id, row.category_id) != (initial[key].post_id, initial[key].category_id)
            for key, row in selections.items()
        ):
            raise PublicationUnavailable
    else:
        selections = initial
    entities = CatalogEntity.objects.filter(pk__in=ids, state=CatalogEntityState.ACTIVE).order_by("pk")
    if lock:
        entities = entities.select_for_update()
    entities = {row.pk: row for row in entities}
    if set(entities) != ids:
        raise PublicationUnavailable
    urls = {}
    for entity_id in sorted(ids):
        selection = selections[entity_id]
        if selection.post_id:
            mapped_entity, url = _post(selection.post_id, site_id, content_locale, policy, lock, timezone.now())
            if mapped_entity != entity_id:
                raise PublicationUnavailable
        elif selection.category_id and entities[entity_id].kind == "crop":
            category = Category.objects.filter(pk=selection.category_id, entity_id=entity_id).first()
            if not category:
                raise PublicationUnavailable
            url = _category(category.pk, site_id, content_locale, lock)
        else:
            raise PublicationUnavailable
        urls[entity_id] = url
    return urls
