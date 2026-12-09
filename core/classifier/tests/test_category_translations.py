from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from django.utils.translation import override
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from core.classifier.models import Category
from core.search.indexing import sync_index
from core.utils.tests.factories import CategoryFactory, MetaDataFactory, PostFactory, StaffUserFactory


@override_settings(SITE_ID=1, HOST="https://testserver", SECURE_SSL_REDIRECT=False, USE_IMGPROXY=False)
class CategoryTranslationTests(APITestCase):
    def setUp(self):
        self.enterContext(override("uk"))

    @classmethod
    def setUpTestData(cls):
        root = CategoryFactory(value="Рослинництво", slug="plants")
        cls.crop = CategoryFactory(
            parent=root,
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

    @override_settings(UNIFIED_SEARCH_ENABLED=True)
    def test_search_reads_category_translation_in_the_current_language(self):
        self.crop.translations.create(locale="es", value="Zanahorias")
        sync_index(rebuild=True)
        spanish = self.client.get("/es/search/", {"q": "zanahorias", "type": "category"})
        self.assertContains(spanish, 'href="/es/carrots/"')
        self.assertContains(spanish, "Zanahorias")
        english = self.client.get("/en/search/", {"q": "zanahorias", "type": "category"})
        self.assertNotIn(self.crop.pk, [result.source_id for result in english.context["object_list"]])
