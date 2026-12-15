from django.test import TestCase, override_settings
from lxml import html

from core.classifier.models import CategoryHub, CategoryHubSection, CategoryTranslation
from core.posts.localized_content import change_translation, import_translation
from core.posts.models import Post
from core.search.indexing import sync_index
from core.search.models import ResourceType, SearchDocument
from core.search.post_badges import hydrate_post_badges
from core.search.sources import post_url
from core.utils.tests.factories import CategoryFactory, EventFactory, PostFactory, UserFactory


@override_settings(UNIFIED_SEARCH_ENABLED=True)
class PostBadgeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.editor = UserFactory(is_staff=True, is_superuser=True)
        root = CategoryFactory()
        parent = CategoryFactory(parent=root, value="Практичні поради")
        cls.hub = CategoryHub.objects.create(category=root, is_active=True)
        CategoryHubSection.objects.create(hub=cls.hub, category=parent, role=CategoryHubSection.Role.GROWING)
        catalog = CategoryFactory(parent=root)
        rubrics = [
            CategoryFactory(parent=catalog, value="Сорти яблунь"),
            CategoryFactory(parent=parent, value="Календар садівника"),
            CategoryFactory(parent=catalog, value="Хвороби яблуні"),
            CategoryFactory(parent=catalog, value="Шкідники саду"),
            CategoryFactory(parent=catalog, value="Хвороби, шкідники та захист"),
            CategoryFactory(parent=catalog, value=""),
        ]
        cls.rubrics = rubrics
        cls.posts = [
            PostFactory(rubric=rubric, publisher=cls.editor, title=f"Садівництво {index}")
            for index, rubric in enumerate(rubrics)
        ]
        for post in cls.posts:
            post.absolute_url = post_url(post)
            Post.objects.filter(pk=post.pk).update(absolute_url=post.absolute_url)
        cls.event = EventFactory(title="Садівництво виставка")
        sync_index(rebuild=True)

    def cards(self, response):
        self.assertEqual(response.status_code, 200)
        tree = html.fromstring(response.content)
        return {
            card.xpath(".//a/@href")[0]: card.xpath("string(./span[@class='search-result__type'])").strip()
            for card in tree.xpath("//article[@class='search-result']")
        }

    def publish_translation(self, post, locale, title):
        revision, _ = import_translation(
            actor=self.editor,
            post_id=post.pk,
            locale=locale,
            fields={"title": title, "body": "<p>Example.</p>"},
        )
        for action in ("submit", "approve", "publish"):
            change_translation(actor=self.editor, revision_id=revision.pk, action=action, confirm_language=True)

    def test_mixed_results_use_current_rubrics_even_with_legacy_index_data(self):
        SearchDocument.objects.filter(resource_type=ResourceType.POST).update(taxonomy="застаріла рубрика")
        params = {"q": "Садівництво"}
        response = self.client.get("/search/", params)
        labels = ["Сорт", "Вирощування та догляд", "Хвороби", "Шкідники", "Хвороби, шкідники та захист", "Матеріал"]
        expected = {post.absolute_url: label for post, label in zip(self.posts, labels, strict=True)}
        self.assertEqual(self.cards(response), expected | {self.event.get_absolute_url(): "Події"})
        self.assertIn("Матеріали", [item["label"] for item in response.context["filters"]])
        self.assertEqual(self.cards(self.client.get("/search/", params | {"type": "post"})), expected)

    @override_settings(SITE_ID=1)
    def test_translated_documents_use_localized_badges_and_rubric_names(self):
        for locale, labels in (
            ("en", ["Variety", "Growing and care", "Diseases", "Pests", "Orchard protection", "Article"]),
            ("es", ["Variedad", "Cultivo y cuidados", "Enfermedades", "Plagas", "Protección del huerto", "Artículo"]),
        ):
            with self.subTest(locale=locale):
                CategoryTranslation.objects.create(category=self.rubrics[4], locale=locale, value=labels[4])
                for index, post in enumerate(self.posts):
                    self.publish_translation(post, locale, f"Orchard {index}")
                sync_index()
                self.assertEqual(
                    SearchDocument.objects.filter(resource_type=ResourceType.POST, locale=locale, taxonomy="").count(),
                    len(self.posts),
                )
                response = self.client.get(f"/{locale}/search/", {"q": "Orchard", "type": "post"})
                expected = {
                    f"/{locale}{post.absolute_url}": label for post, label in zip(self.posts, labels, strict=True)
                }
                self.assertEqual(self.cards(response), expected)

        CategoryTranslation.objects.filter(category=self.rubrics[4], locale="es").delete()
        response = self.client.get("/es/search/", {"q": "Orchard", "type": "post"})
        self.assertEqual(self.cards(response)[f"/es{self.posts[4].absolute_url}"], self.rubrics[4].value)

    def test_explicit_roles_take_precedence_over_ancestors_and_legacy_names(self):
        CategoryHubSection.objects.create(
            hub=self.hub, category=self.rubrics[1], role=CategoryHubSection.Role.PROTECTION
        )
        CategoryHubSection.objects.create(
            hub=self.hub, category=self.rubrics[2], role=CategoryHubSection.Role.ADDITIONAL
        )
        response = self.client.get("/search/", {"q": "Садівництво", "type": "post"})
        badges = self.cards(response)
        self.assertEqual(badges[self.posts[1].absolute_url], self.rubrics[1].value)
        self.assertEqual(badges[self.posts[2].absolute_url], self.rubrics[2].value)

    @override_settings(SITE_ID=1)
    def test_hub_role_applies_only_to_the_configured_locale(self):
        self.hub.locale = "uk"
        self.hub.save(update_fields=["locale"])
        post = self.posts[1]
        CategoryTranslation.objects.create(category=self.rubrics[1], locale="en", value="Orchard calendar")
        self.publish_translation(post, "en", "Orchard")
        sync_index()

        ukrainian = self.client.get("/search/", {"q": "Садівництво", "type": "post"})
        self.assertEqual(self.cards(ukrainian)[post.absolute_url], "Вирощування та догляд")
        english = self.client.get("/en/search/", {"q": "Orchard", "type": "post"})
        self.assertEqual(self.cards(english), {f"/en{post.absolute_url}": "Orchard calendar"})

    def test_roles_at_the_same_depth_prefer_the_earlier_hub(self):
        other_hub = CategoryHub.objects.create(category=CategoryFactory(), is_active=True)
        CategoryHubSection.objects.create(
            hub=other_hub, category=self.rubrics[4], role=CategoryHubSection.Role.VARIETIES
        )
        CategoryHubSection.objects.create(hub=self.hub, category=self.rubrics[4], role=CategoryHubSection.Role.DISEASES)
        response = self.client.get("/search/", {"q": "Садівництво", "type": "post"})
        self.assertEqual(self.cards(response)[self.posts[4].absolute_url], "Хвороби")

    def test_badges_use_one_query_for_the_page(self):
        documents = list(SearchDocument.objects.filter(resource_type=ResourceType.POST))
        with self.assertNumQueries(1):
            hydrate_post_badges(documents, locale="uk")
        self.assertEqual(len(documents), len(self.posts))
        with self.assertNumQueries(0):
            self.assertIn("Сорт", [doc.post_badge for doc in documents])
