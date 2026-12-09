from importlib import import_module

from django.db import migrations, models

LEGACY_WORKFLOW = "core.posts.migrations.0041_original_editorial_workflow"

INSTALL = """
DROP TRIGGER posts_original_publication_guard ON post;
CREATE OR REPLACE FUNCTION posts_original_publication_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status THEN
            RAISE EXCEPTION 'Create original articles as private drafts' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    END IF;
    IF (NEW.status AND NOT OLD.status) OR (
        (NEW.title, NEW.text, NEW.sources, NEW.author, NEW.source, NEW.meta_title, NEW.meta_description)
          IS DISTINCT FROM
        (OLD.title, OLD.text, OLD.sources, OLD.author, OLD.source, OLD.meta_title, OLD.meta_description)
        AND (OLD.status OR EXISTS (SELECT 1 FROM posts_originalarticle s WHERE s.post_id=OLD.id))
    ) THEN
        IF NOT EXISTS (
            SELECT 1 FROM posts_originalarticle s
            JOIN posts_localizedrevision r ON r.id=s.current_revision_id
            JOIN posts_localizedtext t ON t.id=r.text_id
            WHERE s.post_id=OLD.id AND NOT s.awaiting_first_publication
              AND t.post_id=OLD.id AND t.locale='und' AND r.status='approved' AND r.reviewed_locale <> ''
              AND r.title=NEW.title AND r.body=NEW.text AND r.sources=COALESCE(NEW.sources, '')
              AND r.meta_title=COALESCE(NEW.meta_title, '') AND r.meta_description=COALESCE(NEW.meta_description, '')
              AND (r.original_fields->>'author', r.original_fields->>'source') IS NOT DISTINCT FROM (NEW.author, NEW.source)
        ) THEN
            RAISE EXCEPTION 'Publish an approved original revision before changing live material' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER posts_original_publication_guard BEFORE INSERT OR UPDATE ON post
FOR EACH ROW EXECUTE FUNCTION posts_original_publication_guard();
"""


def install_guards(apps, schema_editor):
    schema_editor.execute(INSTALL)
    import_module(LEGACY_WORKFLOW).backfill_originals(apps, schema_editor, active_only=True)


def restore_update_guard(apps, schema_editor):
    posts = apps.get_model("posts", "Post").objects.using(schema_editor.connection.alias)
    if posts.filter(status=False, original_editorial__isnull=True).exists():
        raise RuntimeError("Keep the private visibility rule before restoring this version of the application.")
    original_sql = import_module(LEGACY_WORKFLOW).INSTALL_ORIGINAL_GUARDS
    _head, original_guard = original_sql.split("CREATE FUNCTION posts_original_publication_guard()")
    schema_editor.execute("DROP TRIGGER posts_original_publication_guard ON post;")
    schema_editor.execute("CREATE OR REPLACE FUNCTION posts_original_publication_guard()" + original_guard)


class Migration(migrations.Migration):
    dependencies = [("posts", "0044_sync_publication_routes")]
    operations = [
        migrations.AlterField(
            model_name="post", name="status", field=models.BooleanField(default=False, verbose_name="post status")
        ),
        migrations.RunPython(install_guards, restore_update_guard),
    ]
