from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings

from core.classifier.models import Category, CategorySEOConfiguration, CategoryTranslation
from core.posts.localized_content import change_translation, eligible_translation_publications, import_translation
from core.posts.models import Post
from core.utils.tests.factories import CategoryFactory, PostFactory, StaffUserFactory


@override_settings(SITE_ID=1)
class CategorySEOMigrationTests(TransactionTestCase):
    previous = ("classifier", "0023_categorytranslation")
    current = ("classifier", "0024_categoryseoconfiguration")

    def test_existing_category_translations_and_article_publications_are_preserved(self):
        MigrationExecutor(connection).migrate([self.previous])
        self.addCleanup(lambda: MigrationExecutor(connection).migrate([self.current]))
        root = CategoryFactory()
        parent = CategoryFactory(parent=root)
        category = CategoryFactory(parent=parent)
        category.translations.create(locale="en", value="Existing translation", text="<p>Existing introduction</p>")
        post = PostFactory(rubric=category)
        post.get_absolute_url()
        editor = StaffUserFactory(is_superuser=True)
        translated, _ = import_translation(
            actor=editor, post_id=post.pk, locale="en", fields={"title": "Article", "body": "<p>Body</p>"}
        )
        for action in ("submit", "approve", "publish"):
            change_translation(
                actor=editor, revision_id=translated.pk, action=action, confirm_language=action == "approve"
            )

        def snapshot():
            return (
                list(
                    Category.objects.order_by("pk").values_list(
                        "pk", "slug", "parent_id", "tree_id", "lft", "rght", "level", "absolute_url"
                    )
                ),
                list(
                    CategoryTranslation.objects.order_by("pk").values_list(
                        "pk", "category_id", "locale", "value", "text"
                    )
                ),
                list(Post.objects.order_by("pk").values_list("pk", "status", "rubric_id", "absolute_url")),
                list(
                    eligible_translation_publications()
                    .order_by("pk")
                    .values_list("pk", "canonical_path", "translation_id")
                ),
            )

        before = snapshot()
        self.assertEqual(len(before[-1]), 1)
        MigrationExecutor(connection).migrate([self.current])
        self.assertEqual(snapshot(), before)
        self.assertFalse(CategorySEOConfiguration.objects.exists())
