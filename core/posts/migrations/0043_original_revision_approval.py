import hashlib
import json

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import F

INSTALL_GUARD = """
CREATE FUNCTION posts_approval_matches_original_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.original_revision_id IS NOT NULL AND (
        NOT NEW.language_verified OR NEW.legacy_published OR NOT EXISTS (
            SELECT 1 FROM posts_localizedrevision r JOIN posts_localizedtext t ON t.id = r.text_id
            WHERE r.id = NEW.original_revision_id AND t.post_id = NEW.post_id AND t.locale = 'und'
              AND r.status = 'approved' AND r.reviewed_locale = NEW.content_locale
              AND r.reviewed_by_id = NEW.reviewed_by_id AND r.reviewed_at = NEW.reviewed_at
        )
    ) THEN
        RAISE EXCEPTION 'Original approval must match its exact reviewed revision' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER posts_approval_original_revision BEFORE INSERT ON posts_postpublicationapproval
FOR EACH ROW EXECUTE FUNCTION posts_approval_matches_original_revision();
"""

REMOVE_GUARD = """
DROP TRIGGER posts_approval_original_revision ON posts_postpublicationapproval;
DROP FUNCTION posts_approval_matches_original_revision();
"""


def bind_current_approvals(apps, schema_editor):
    site_id = getattr(settings, "SITE_ID", None)
    if site_id is None:
        return
    database = schema_editor.connection.alias
    approvals = apps.get_model("posts", "PostPublicationApproval").objects.using(database)
    publications = apps.get_model("posts", "SitePostPublication").objects.using(database)
    originals = publications.filter(
        site_id=site_id,
        translation__isnull=True,
        approval__language_verified=True,
        post__original_editorial__current_revision__status="approved",
        content_locale=F("post__original_editorial__current_revision__reviewed_locale"),
    ).select_related("post__original_editorial__current_revision", "approval")
    for publication in originals.iterator(chunk_size=200):
        post = publication.post
        fields = {name: getattr(post, name) for name in ("title", "text", "sources", "source", "author")}
        fields["publisher"] = post.publisher_id
        digest = hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if publication.approval.content_digest != digest:
            continue
        revision = post.original_editorial.current_revision
        approval, _ = approvals.get_or_create(
            original_revision_id=revision.pk,
            defaults={
                "post_id": post.pk,
                "content_locale": publication.content_locale,
                "content_digest": digest,
                "reviewed_by_id": revision.reviewed_by_id,
                "reviewed_at": revision.reviewed_at,
                "language_verified": True,
                "provenance": {"original_revision": revision.pk, "mixed_language": revision.mixed_language},
            },
        )
        publications.filter(pk=publication.pk).update(approval_id=approval.pk)


def protect_review_history(apps, schema_editor):
    database = schema_editor.connection.alias
    approvals = apps.get_model("posts", "PostPublicationApproval").objects.using(database)
    if approvals.filter(original_revision__isnull=False).exists():
        raise RuntimeError("Keep revision-bound approvals when rolling back. See the localization rollback guide.")


class Migration(migrations.Migration):
    dependencies = [("posts", "0042_retain_legacy_catalog_scope")]

    operations = [
        migrations.AddField(
            model_name="postpublicationapproval",
            name="original_revision",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="posts.localizedrevision",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="postpublicationapproval",
            name="posts_approval_content_locale_unique",
        ),
        migrations.AddConstraint(
            model_name="postpublicationapproval",
            constraint=models.UniqueConstraint(
                fields=("post", "content_digest", "content_locale"),
                condition=models.Q(original_revision__isnull=True),
                name="posts_approval_content_locale_unique",
            ),
        ),
        migrations.RunSQL(INSTALL_GUARD, REMOVE_GUARD),
        migrations.RunPython(bind_current_approvals, protect_review_history),
    ]
