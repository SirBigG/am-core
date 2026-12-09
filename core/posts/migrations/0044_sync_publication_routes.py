from django.db import migrations

INSTALL = """
CREATE FUNCTION posts_unprefixed_article_path(candidate text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE WHEN candidate ~ '^/[^/]+/[^/]+/[^/]+/[^/]+[.]html$'
        THEN substring(candidate FROM '^/[^/]+(/.*)$') ELSE candidate END
$$;

UPDATE posts_sitepostpublication publication
SET canonical_path = '/' || publication.content_locale || posts_unprefixed_article_path(post.absolute_url),
    category_id = post.rubric_id
FROM post
WHERE publication.post_id = post.id AND publication.translation_id IS NOT NULL AND post.absolute_url <> ''
  AND (publication.canonical_path, publication.category_id) IS DISTINCT FROM
      ('/' || publication.content_locale || posts_unprefixed_article_path(post.absolute_url), post.rubric_id);

CREATE FUNCTION posts_sync_publication_routes() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    new_path text := posts_unprefixed_article_path(NEW.absolute_url);
BEGIN
    IF new_path <> '' THEN
        UPDATE posts_sitepostpublication publication
        SET category_id = NEW.rubric_id,
            canonical_path = CASE WHEN publication.translation_id IS NOT NULL
                THEN '/' || publication.content_locale || new_path ELSE new_path END
        WHERE publication.post_id = NEW.id
          AND (publication.translation_id IS NOT NULL
               OR publication.canonical_path = posts_unprefixed_article_path(OLD.absolute_url));
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER posts_sync_publication_routes AFTER UPDATE OF absolute_url, rubric_id ON post
FOR EACH ROW WHEN ((OLD.absolute_url, OLD.rubric_id) IS DISTINCT FROM (NEW.absolute_url, NEW.rubric_id))
EXECUTE FUNCTION posts_sync_publication_routes();
"""

REMOVE = """
DROP TRIGGER posts_sync_publication_routes ON post;
DROP FUNCTION posts_sync_publication_routes();
DROP FUNCTION posts_unprefixed_article_path(text);
"""


class Migration(migrations.Migration):
    dependencies = [("posts", "0043_original_revision_approval")]
    operations = [migrations.RunSQL(INSTALL, REMOVE)]
