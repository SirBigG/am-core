from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from django.utils.translation import override
from lxml import html
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from core.classifier.models import Category
from core.search.indexing import sync_index
from core.search.models import ResourceType
from core.search.query import search_documents
from core.utils.tests.factories import CategoryFactory, MetaDataFactory, PostFactory, StaffUserFactory


@override_settings(SITE_ID=1, HOST="https://testserver", SECURE_SSL_REDIRECT=False, USE_IMGPROXY=False)
class CategoryTranslationTests(APITestCase):
    def setUp(self):
        self.enterContext(override("uk"))

    @classmethod
    def setUpTestData(cls):
        cls.root = CategoryFactory(
            value="Рослинництво",
            slug="plants",
            meta=MetaDataFactory(
                title="Рослинництво SEO",
                description="Український опис розділу",
                h1="Український заголовок розділу",
                text="<p>Український вступ розділу</p>",
            ),
        )
        cls.crop = CategoryFactory(
            parent=cls.root,
            value="Морква",
            slug="carrots",
            meta=MetaDataFactory(title="Морква SEO", description="Український опис", h1="Морква H1", text="Вступ"),
        )
        cls.catalog = CategoryFactory(parent=cls.crop, value="Сорти", slug="varieties")
        cls.editor = StaffUserFactory()
        cls.editor.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="classifier", codename__in=("add_category", "change_category", "view_category")
            )
        )

    def authenticate(self, user):
        token = Token.objects.create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def test_api_edits_only_submitted_languages_and_keeps_category_identity(self):
        self.authenticate(self.editor)
        endpoint = reverse("content-category-detail", args=[self.crop.pk])
        post = PostFactory(rubric=self.catalog)
        before = post.get_absolute_url()
        response = self.client.patch(
            endpoint,
            {"translations": {"en": {"value": "Carrots", "title": "Carrots SEO"}, "es": {"value": "Zanahorias"}}},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["value"], "Морква")
        self.assertEqual(response.data["url"], "/carrots/")
        self.assertEqual(response.data["translations"]["es"]["value"], "Zanahorias")
        response = self.client.patch(
            endpoint, {"translations": {"en": {"h1": "Carrot varieties"}, "es": None}}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["translations"]["en"]["value"], "Carrots")
        self.assertEqual(response.data["translations"]["en"]["h1"], "Carrot varieties")
        self.assertNotIn("es", response.data["translations"])
        self.assertEqual(self.client.get(endpoint).data["translations"], response.data["translations"])
        post.refresh_from_db()
        self.assertEqual(post.absolute_url, before)

    def test_new_category_and_translation_use_the_existing_permissions(self):
        self.authenticate(self.editor)
        response = self.client.post(
            reverse("content-category-list"),
            {
                "value": "Капуста",
                "slug": "cabbage",
                "parent": self.crop.parent_id,
                "translations": {"en": {"value": "Cabbage"}},
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        category = Category.objects.get(pk=response.data["id"])
        self.assertEqual(category.translations.get(locale="en").value, "Cabbage")
        endpoint = reverse("content-category-detail", args=[category.pk])
        for locale in ("uk", "fr"):
            result = self.client.patch(endpoint, {"translations": {locale: {"value": "Example"}}}, format="json")
            self.assertEqual(result.status_code, 400, result.data)
        self.authenticate(StaffUserFactory())
        response = self.client.patch(endpoint, {"translations": {"en": {"value": "Changed"}}}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_admin_saves_a_translation_from_the_category_form(self):
        self.client.force_login(self.editor)
        url = reverse("admin:classifier_category_change", args=[self.crop.pk])
        form = self.client.get(url)
        self.assertContains(form, 'name="translations-__prefix__-locale"')
        data = {
            "value": self.crop.value,
            "slug": self.crop.slug,
            "parent": self.crop.parent_id,
            "presentation_mode": self.crop.presentation_mode,
            "is_active": "on",
            "meta": self.crop.meta_id,
            "_save": "Save",
        }
        for inline in form.context["inline_admin_formsets"]:
            prefix = inline.formset.prefix
            data.update({f"{prefix}-TOTAL_FORMS": 0, f"{prefix}-INITIAL_FORMS": 0})
        data.update(
            {"translations-TOTAL_FORMS": 1, "translations-0-locale": "es", "translations-0-value": "Zanahorias"}
        )
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(self.crop.translations.get(locale="es").value, "Zanahorias")
        self.crop.refresh_from_db()
        self.assertEqual(self.crop.value, "Морква")

    def test_view_only_editor_can_read_but_cannot_edit_translations(self):
        reader = StaffUserFactory()
        reader.user_permissions.add(
            Permission.objects.get(content_type__app_label="classifier", codename="view_category")
        )
        row = self.crop.translations.create(locale="en", value="Carrots")
        self.client.force_login(reader)
        admin_url = reverse("admin:classifier_category_change", args=[self.crop.pk])
        self.assertContains(self.client.get(admin_url), "Carrots")
        self.assertEqual(self.client.post(admin_url, {"translations-0-value": "Changed"}).status_code, 403)
        self.authenticate(reader)
        api_url = reverse("content-category-detail", args=[self.crop.pk])
        self.assertEqual(self.client.get(api_url).data["translations"]["en"]["value"], "Carrots")
        denied = self.client.patch(api_url, {"translations": {"en": None}}, format="json")
        self.assertEqual(denied.status_code, 403)
        row.refresh_from_db()
        self.assertEqual(row.value, "Carrots")

    def test_public_display_translates_taxonomy_fields_with_ukrainian_fallback(self):
        self.crop.translations.create(locale="en", value="Carrots", title="Carrots SEO", h1="Growing carrots")
        self.catalog.translations.create(locale="en", value="Varieties")
        for page in ("/en/categories/", "/en/carrots/"):
            response = self.client.get(page)
            self.assertContains(response, "Carrots")
            self.assertContains(response, "Varieties")
        english = self.client.get("/en/carrots/")
        self.assertContains(english, "Carrots SEO")
        self.assertContains(english, "Growing carrots")
        self.assertContains(english, "Український опис")
        self.assertContains(english, "Вступ")
        self.assertContains(self.client.get("/es/carrots/"), "Морква H1")
        self.assertNotContains(self.client.get("/carrots/"), "Growing carrots")
        self.crop.translations.filter(locale="en").update(value="Garden carrots")
        self.assertContains(self.client.get("/en/categories/"), "Garden carrots")

    def test_root_category_renders_translated_seo_heading_and_introduction(self):
        self.root.translations.create(
            locale="en",
            value="Crop production",
            title="Crop production SEO",
            description="English root category description",
            h1="Browse crop production",
            text="<p>English root category introduction</p>",
        )
        response = self.client.get("/en/categories/plants/")
        self.assertEqual(response.status_code, 200)
        page = html.fromstring(response.content)
        self.assertEqual(page.xpath("normalize-space(//title)"), "Crop production SEO")
        self.assertEqual(page.xpath("//meta[@name='description']/@content"), ["English root category description"])
        self.assertEqual(page.xpath("//meta[@property='og:title']/@content"), ["Crop production SEO"])
        self.assertEqual(
            page.xpath("//meta[@property='og:description']/@content"), ["English root category description"]
        )
        self.assertIn("Browse crop production", page.xpath("normalize-space(//main//h1)"))
        self.assertContains(response, "<p>English root category introduction</p>")

    def test_root_category_explicit_blanks_fall_back_after_pages_have_been_viewed(self):
        self.root.translations.create(locale="en", value="Crop production", h1="Previous translated heading")
        url = "/en/categories/plants/"
        self.client.get("/categories/")
        self.assertContains(self.client.get(url), "Crop production")
        self.authenticate(self.editor)
        with override("uk"):
            endpoint = reverse("content-category-detail", args=[self.root.pk])
        response = self.client.patch(
            endpoint,
            {"translations": {"en": {"value": "Growing crops", "title": "", "description": "", "h1": "", "text": ""}}},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        result = self.client.get(url)
        page = html.fromstring(result.content)
        self.assertEqual(page.xpath("normalize-space(//title)"), "Рослинництво SEO")
        self.assertEqual(page.xpath("//meta[@name='description']/@content"), ["Український опис розділу"])
        self.assertIn("Український заголовок розділу", page.xpath("normalize-space(//main//h1)"))
        self.assertContains(result, "Український вступ розділу")
        self.assertContains(result, "Growing crops")
        self.assertNotContains(result, "Previous translated heading")

    def test_root_category_without_metadata_uses_the_display_name(self):
        root = CategoryFactory(value="Техніка", slug="machinery")
        root.translations.create(locale="en", value="Machinery")
        english = self.client.get("/en/categories/machinery/")
        self.assertContains(english, "Machinery")
        self.assertNotContains(english, "None")
        self.assertContains(self.client.get("/es/categories/machinery/"), "Техніка")

    @override_settings(UNIFIED_SEARCH_ENABLED=True)
    def test_search_reads_category_translation_in_the_current_language(self):
        sync_index(rebuild=True)
        translation = self.crop.translations.create(locale="es", value="Zanahorias")
        spanish = self.client.get("/es/search/", {"q": "zanahorias", "type": "category"})
        self.assertContains(spanish, 'href="/es/carrots/"')
        self.assertContains(spanish, "Zanahorias")
        english = self.client.get("/en/search/", {"q": "zanahorias", "type": "category"})
        self.assertNotIn(self.crop.pk, [result.source_id for result in english.context["object_list"]])
        translation.value = "Verduras frescas"
        translation.save(update_fields=["value"])
        self.assertContains(self.client.get("/es/search/", {"q": "verduras frescas"}), "Verduras frescas")
        stale = self.client.get("/es/search/", {"q": "zanahorias", "type": "category"})
        self.assertNotIn(self.crop.pk, [result.source_id for result in stale.context["object_list"]])

    def test_search_ranks_exact_and_partial_localized_titles(self):
        other = CategoryFactory(
            parent=self.root, value="Інша категорія", meta=MetaDataFactory(description="Find garden carrots here.")
        )
        sync_index(rebuild=True)
        self.crop.translations.create(locale="en", value="Garden carrots")
        exact = list(search_documents("Garden carrots", locale="en").filter(resource_type=ResourceType.CATEGORY))
        self.assertEqual(
            [(result.source_id, result.relevance_tier) for result in exact[:2]], [(self.crop.pk, 3), (other.pk, 1)]
        )
        partial = search_documents("gar", locale="en").get(resource_type=ResourceType.CATEGORY, source_id=self.crop.pk)
        self.assertEqual(partial.relevance_tier, 2)

    def test_search_normalizes_localized_title_and_query_consistently(self):
        sync_index(rebuild=True)
        self.crop.translations.create(locale="en", value="  Ｓtraße　d’Oro–Ｆ１  ")
        for query in ("strasse d'oro-f1", " STRASSE\tD’Oro–F1 "):
            with self.subTest(query=query):
                matched = search_documents(query, locale="en").filter(
                    resource_type=ResourceType.CATEGORY, source_id=self.crop.pk
                )
                self.assertTrue(matched.exists())

    @override_settings(UNIFIED_SEARCH_ENABLED=True)
    def test_search_uses_localized_summary_and_live_ukrainian_fallback(self):
        sync_index(rebuild=True)
        row = self.crop.translations.create(
            locale="es", value="Zanahorias", description="Descripción de las zanahorias"
        )
        search_url = "/es/search/"
        params = {"q": "zanahorias", "type": "category"}
        translated = self.client.get(search_url, params)
        self.assertContains(
            translated, '<p class="search-result__summary">Descripción de las zanahorias</p>', html=True
        )
        self.assertNotContains(translated, '<p class="search-result__summary">Український опис</p>', html=True)
        row.description = ""
        row.save(update_fields=["description"])
        self.crop.meta.description = "Оновлений український опис"
        self.crop.meta.save(update_fields=["description"])
        fallback = self.client.get(search_url, params)
        self.assertContains(fallback, '<p class="search-result__summary">Оновлений український опис</p>', html=True)
        self.assertNotContains(fallback, "Descripción de las zanahorias")
