from unittest.mock import patch

from django.conf import settings
from django.contrib import admin
from django.contrib.flatpages.models import FlatPage
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.translation import override
from rest_framework.authtoken.models import Token

from core.posts.localized_content import change_translation, import_translation
from core.posts.localized_models import LocalizedRevision
from core.utils.tests.factories import CategoryFactory, PostFactory, UserFactory, save_reviewed_fixture


@override_settings(SITE_ID=1, HOST="https://testserver", USE_IMGPROXY=False, SECURE_SSL_REDIRECT=False)
class LocalizationReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.editor = UserFactory(is_superuser=True, is_staff=True)
        parent = CategoryFactory(parent=CategoryFactory())
        cls.post = PostFactory(rubric=CategoryFactory(parent=parent), publisher=cls.editor)
        cls.post.get_absolute_url()

    def publish(self, *, locale, **source):
        revision, _ = import_translation(
            actor=self.editor, locale=locale, fields={"title": f"Title {locale}", "body": "<p>Text</p>"}, **source
        )
        for action in ("submit", "approve", "publish"):
            change_translation(actor=self.editor, revision_id=revision.pk, action=action, confirm_language=True)
        return revision

    def test_outdated_translation_stays_public_and_is_reported_to_editors(self):
        live = self.publish(locale="en", post_id=self.post.pk)
        url = reverse("content-post-translations", args=[self.post.pk])
        token = Token.objects.create(user=self.editor)
        headers = {"authorization": f"Token {token.key}"}

        def get_live():
            revisions = self.client.get(url, headers=headers).json()["revisions"]
            return next(item for item in revisions if item["id"] == live.pk)

        self.assertTrue(get_live()["source_is_current"])
        self.post.text = "Edited Ukrainian source"
        save_reviewed_fixture(self.post)
        self.assertFalse(get_live()["source_is_current"])
        self.assertTrue(get_live()["published"])
        self.assertContains(self.client.get("/en" + self.post.absolute_url), "Title en")
        revision_admin = admin.site.get_model_admin(LocalizedRevision)
        with override("uk"):
            self.assertEqual(revision_admin.source_status(live), "Потребує звірки")
        replacement = self.publish(locale="en", post_id=self.post.pk)
        with override("uk"):
            self.assertEqual(revision_admin.source_status(replacement), "Актуальне")

    def test_flatpage_seo_contains_only_public_versions_on_this_site(self):
        page = FlatPage.objects.create(url="/editorial-terms/", title="Правила", content="Українська версія")
        page.sites.add(settings.SITE_ID)
        private = FlatPage.objects.create(url="/editorial-private/", title="Private", registration_required=True)
        private.sites.add(settings.SITE_ID)
        self.publish(locale="en", flatpage_id=page.pk)
        spanish = self.publish(locale="es", flatpage_id=page.pk)
        self.publish(locale="en", flatpage_id=private.pk)
        expected = {
            "uk": "/page/editorial-terms/",
            "en": "/en/page/editorial-terms/",
            "es": "/es/page/editorial-terms/",
        }
        sitemap = self.client.get("/sitemap-main.xml")
        for locale, path in expected.items():
            response = self.client.get(path)
            self.assertContains(response, f'<link rel="canonical" href="https://testserver{path}">')
            for code, alternate in expected.items():
                self.assertContains(response, f'hreflang="{code}" href="https://testserver{alternate}"')
            self.assertContains(sitemap, f"<loc>https://testserver{path}</loc>")
        self.assertNotContains(sitemap, "editorial-private")
        self.client.force_login(self.editor)
        self.assertEqual(self.client.get("/en/page/editorial-private/").headers["X-Robots-Tag"], "noindex, nofollow")
        change_translation(actor=self.editor, revision_id=spanish.pk, action="unpublish")
        self.assertNotContains(self.client.get(expected["en"]), 'hreflang="es"')
        self.assertNotContains(self.client.get("/sitemap-main.xml"), expected["es"])

    def test_ui_only_locale_urls_canonicalize_to_the_default_language(self):
        with patch("core.posts.views.get_rotating_ids", return_value=[]):
            home = self.client.get("/es/")
        self.assertEqual(home.headers["Content-Language"], "es")
        self.assertContains(home, '<link rel="canonical" href="https://testserver/">')
        response = self.client.get("/en/adverts/")
        self.assertContains(response, '<link rel="canonical" href="https://testserver/adverts/">')
        landing = self.client.get("/es/plant-diary")
        self.assertContains(landing, '<link rel="canonical" href="https://testserver/es/plant-diary">')
