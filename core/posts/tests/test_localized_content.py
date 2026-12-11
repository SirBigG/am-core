from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.flatpages.models import FlatPage
from django.contrib.sites.models import Site
from django.db import IntegrityError, transaction
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.translation import gettext, override
from rest_framework.authtoken.models import Token

from core.adverts.models import Advert
from core.classifier.models import Category
from core.classifier.publication_checks import SiteCategoryConfiguration
from core.events.models import EventType
from core.posts.localized_content import TranslationConflict, change_translation, import_translation
from core.posts.localized_models import LocalizedRevision
from core.posts.models import Post
from core.posts.publication_checks import SitePostPublication
from core.search.indexing import sync_index
from core.search.query import search_documents
from core.utils.tests.factories import PostFactory, save_reviewed_fixture


@override_settings(SITE_ID=1, HOST="https://testserver", USE_IMGPROXY=False, SECURE_SSL_REDIRECT=False)
class LocalizedContentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model()
        cls.editor = user.objects.create(email="editor@example.test", is_active=True, is_staff=True, is_superuser=True)
        cls.visitor = user.objects.create(email="visitor@example.test", is_active=True, is_staff=True)
        root = Category.objects.create(value="Корінь", slug="root")
        parent = Category.objects.create(value="Культури", slug="crops", parent=root)
        rubric = Category.objects.create(value="Сад", slug="garden", parent=parent)
        cls.post = PostFactory(
            title="Оригінал", slug="original", text="Український текст", publisher=cls.editor, rubric=rubric
        )
        cls.original_url = cls.post.get_absolute_url()
        cls.page = FlatPage.objects.create(
            url="/localization-fixture/", title="Правила cookies", content="Українські правила"
        )
        cls.page.sites.add(Site.objects.get(pk=1))

    def proposal(self, locale="en", *, title="Translated orchard", flatpage=False):
        source = {"flatpage_id": self.page.pk} if flatpage else {"post_id": self.post.pk}
        return import_translation(
            actor=self.editor,
            locale=locale,
            fields={
                "title": title,
                "body": "<p>Orchard article.</p>",
                "meta_description": "Description of the article",
            },
            **source,
        )

    def publish(self, revision):
        for action in ("submit", "approve", "publish"):
            change_translation(actor=self.editor, revision_id=revision.pk, action=action, confirm_language=True)

    @override_settings(ENABLE_HOME_LANGUAGE_NEGOTIATION=True)
    def test_interface_switcher_uses_django_language_selection(self):
        self.assertRedirects(
            self.client.get("/", headers={"accept-language": "es-ES"}), "/es/", fetch_redirect_response=False
        )
        with patch("core.posts.views.get_rotating_ids", return_value=[]):
            response = self.client.get("/es/")
        self.assertContains(response, 'lang="es"')
        self.assertContains(response, "Leer artículos")
        self.assertEqual(response.headers["Content-Language"], "es")
        with override("en"):
            self.assertEqual(gettext("post text"), "текст публікації")
        response = self.client.post(reverse("switch-language"), {"language": "en", "next": "/es/search/?q=orchard"})
        self.assertRedirects(response, "/en/search/?q=orchard", fetch_redirect_response=False)
        self.assertEqual(response.cookies[settings.LANGUAGE_COOKIE_NAME].value, "en")
        self.assertRedirects(
            self.client.get("/", headers={"accept-language": "es"}), "/en/", fetch_redirect_response=False
        )
        response = self.client.post(reverse("switch-language"), {"language": "es", "next": "//example.test/"})
        self.assertRedirects(response, "/es/", fetch_redirect_response=False)

    @override_settings(ENABLE_HOME_LANGUAGE_NEGOTIATION=False)
    def test_initial_homepage_ignores_browser_language_without_a_valid_preference(self):
        for preference in (None, "invalid"):
            if preference is not None:
                self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = preference
            for language in ("uk", "en-US", "es-ES"):
                with self.subTest(preference=preference, language=language):
                    response = self.client.get("/", headers={"accept-language": language, "user-agent": "Googlebot"})
                    self.assertContains(response, 'lang="uk"')
                    self.assertEqual(response.headers["Content-Language"], "uk")
                    self.assertIn("Cookie", response.headers["Vary"])
                    self.assertIn("Accept-Language", response.headers["Vary"])

    @override_settings(ENABLE_HOME_LANGUAGE_NEGOTIATION=False)
    def test_initial_homepage_honors_manual_selection_and_explicit_locale_urls(self):
        endpoint = reverse("switch-language")
        for language, path in (("en", "/en/"), ("es", "/es/"), ("uk", "/")):
            with self.subTest(language=language):
                response = self.client.post(endpoint, {"language": language, "next": "/?ref=test"})
                self.assertRedirects(response, path + "?ref=test", fetch_redirect_response=False)
                self.assertEqual(response.cookies[settings.LANGUAGE_COOKIE_NAME].value, language)
                response = self.client.get("/?ref=test", headers={"accept-language": "en;q=0.8,es"})
                if language == "uk":
                    self.assertContains(response, 'lang="uk"')
                else:
                    self.assertRedirects(response, path + "?ref=test", fetch_redirect_response=False)
                    self.assertIn("private", response.headers["Cache-Control"])
                    self.assertIn("no-store", response.headers["Cache-Control"])
                for explicit in ("en", "es"):
                    response = self.client.get(f"/{explicit}/")
                    self.assertEqual(response.headers["Content-Language"], explicit)
                    self.assertContains(response, '<link rel="canonical" href="https://testserver/">')

        self.client.post(endpoint, {"language": "es", "next": "/"})
        self.assertContains(self.client.get(self.original_url), "Український текст")
        self.proposal("es")
        self.assertEqual(self.client.get("/es" + self.original_url).status_code, 404)

    def test_switcher_targets_published_translations_or_the_selected_home(self):
        english, _ = self.proposal("en")
        self.publish(english)
        en_url = "/en" + self.original_url
        endpoint = reverse("switch-language")
        self.assertRedirects(
            self.client.post(endpoint, {"language": "en", "next": self.original_url + "?ref=test"}),
            en_url + "?ref=test",
            fetch_redirect_response=False,
        )
        self.assertRedirects(
            self.client.post(endpoint, {"language": "es", "next": en_url}), "/es/", fetch_redirect_response=False
        )
        self.assertRedirects(
            self.client.post(endpoint, {"language": "uk", "next": en_url}),
            self.original_url,
            fetch_redirect_response=False,
        )
        page_url = "/page/localization-fixture/"
        self.assertRedirects(
            self.client.post(endpoint, {"language": "es", "next": page_url}), "/es/", fetch_redirect_response=False
        )
        spanish_page, _ = self.proposal("es", flatpage=True)
        self.publish(spanish_page)
        self.assertRedirects(
            self.client.post(endpoint, {"language": "es", "next": page_url}),
            "/es" + page_url,
            fetch_redirect_response=False,
        )

    @override_settings(LANGUAGES=(("uk", "Українська"), ("de", "Deutsch")))
    def test_fourth_language_is_configured_without_schema_changes(self):
        proposal, created = self.proposal("de")
        self.assertTrue(created)
        self.assertEqual(proposal.text.locale, "de")
        response = self.client.post(reverse("switch-language"), {"language": "de", "next": "/search/"})
        self.assertRedirects(response, "/de/search/", fetch_redirect_response=False)
        self.assertEqual(self.client.post(reverse("switch-language"), {"language": "es"}).status_code, 400)

    def test_interface_locale_does_not_change_stable_slugs(self):
        for language in ("en", "es"):
            with self.subTest(language=language), override(language):
                self.assertEqual(Advert(title="Зерно пшениці").make_slug(), "zerno-pshenytsi")
        with override("es"):
            event_type = EventType.objects.create(title="Ярмарок")
        self.assertEqual(event_type.slug, "jarmarok")

    def test_translated_error_template_renders_without_request(self):
        with override("es"):
            response = render_to_string("500.html")
        self.assertIn('lang="es"', response)
        self.assertIn("Se ha producido un error", response)
        self.assertIn("noindex,nofollow", response)

    def test_original_draft_live_and_withdrawn_url_behavior(self):
        english, created = self.proposal()
        spanish, _ = self.proposal("es", title="Huerto traducido")
        self.assertTrue(created)
        repeated, created = self.proposal()
        self.assertEqual(repeated.pk, english.pk)
        self.assertFalse(created)
        self.publish(english)
        en_url = "/en" + self.original_url
        es_url = "/es" + self.original_url
        response = self.client.get(en_url)
        self.assertContains(response, "Translated orchard")
        self.assertContains(response, "Description of the article")
        self.assertContains(response, f"https://testserver{en_url}")
        self.assertContains(response, 'lang="en"')
        self.assertEqual(self.client.get(es_url).status_code, 404)
        self.assertContains(self.client.get(self.original_url), "Український текст")
        self.assertContains(self.client.get("/sitemap-main.xml"), en_url)
        self.assertNotContains(self.client.get("/sitemap-main.xml"), es_url)
        self.publish(spanish)
        self.assertContains(self.client.get(es_url), 'hreflang="en"')
        self.assertContains(self.client.get(en_url), 'hreflang="es"')
        change_translation(actor=self.editor, revision_id=english.pk, action="unpublish")
        self.assertEqual(self.client.get(en_url).status_code, 404)
        self.assertNotContains(self.client.get("/sitemap-main.xml"), en_url)
        change_translation(actor=self.editor, revision_id=english.pk, action="publish")
        self.assertContains(self.client.get(en_url), "Translated orchard")

    def test_move_updates_original_and_both_translation_routes(self):
        token = Token.objects.create(user=self.editor)
        endpoint = reverse("content-post-detail", args=[self.post.pk])
        headers = {"authorization": f"Token {token.key}"}
        draft = self.client.patch(endpoint, {"review_original": True}, content_type="application/json", headers=headers)
        action_url = reverse("content-translation-action", args=[draft.json()["editorial_revision_id"]])
        for action in ("submit", "approve", "publish"):
            data = {"action": action, "confirm_language": True, "content_language": "uk"}
            self.assertEqual(self.client.post(action_url, data, headers=headers).status_code, 200)
        en, _ = self.proposal("en", title="Orchard in English")
        es, _ = self.proposal("es", title="Huerto en español")
        self.publish(en)
        self.publish(es)
        self.assertEqual(SitePostPublication.objects.filter(post=self.post).count(), 3)
        sync_index(rebuild=True)
        destination = Category.objects.create(value="Orchard", slug="orchard", parent=self.post.rubric.parent)
        self.assertEqual(
            self.client.patch(
                endpoint, {"rubric": destination.pk}, content_type="application/json", headers=headers
            ).status_code,
            200,
        )
        self.post.refresh_from_db()
        new_path = self.post.absolute_url
        self.assertNotEqual(new_path, self.original_url)
        expected = {"uk": new_path, "en": "/en" + new_path, "es": "/es" + new_path}
        rows = SitePostPublication.objects.filter(post=self.post)
        self.assertEqual(dict(rows.values_list("content_locale", "canonical_path")), expected)
        self.assertEqual(set(rows.values_list("category_id", flat=True)), {destination.pk})
        for locale, path in expected.items():
            prefix = "" if locale == "uk" else f"/{locale}"
            self.assertRedirects(self.client.get(prefix + self.original_url), path, status_code=301)
            self.assertContains(self.client.get(path), f'<link rel="canonical" href="https://testserver{path}">')
            self.assertContains(self.client.get("/sitemap-main.xml"), path)
        self.assertFalse(search_documents("Оригінал", locale="uk").filter(source_id=self.post.pk).exists())
        self.assertFalse(search_documents("orchard", locale="en").filter(revision_id=en.pk).exists())
        sync_index()
        self.assertEqual(search_documents("Оригінал", locale="uk").get(source_id=self.post.pk).canonical_url, new_path)
        self.assertEqual(search_documents("orchard", locale="en").get(revision_id=en.pk).canonical_url, expected["en"])

        self.post.rubric = destination.parent.get_children().exclude(pk=destination.pk).get()
        self.post.save(update_fields=["rubric"])
        self.post.refresh_from_db()
        self.assertEqual(self.post.absolute_url, self.original_url)
        self.assertEqual(rows.get(content_locale="es").canonical_path, "/es" + self.original_url)

    def test_stale_source_and_immutable_published_revision(self):
        live, _ = self.proposal()
        self.publish(live)
        draft, _ = self.proposal(title="New proposal")
        change_translation(actor=self.editor, revision_id=draft.pk, action="submit")
        self.post.text = "Оновлений оригінал"
        save_reviewed_fixture(self.post)
        with self.assertRaises(TranslationConflict):
            change_translation(actor=self.editor, revision_id=draft.pk, action="approve", confirm_language=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LocalizedRevision.objects.filter(pk=live.pk).update(title="Bypass")
        self.assertContains(self.client.get("/en" + self.original_url), "Translated orchard")

    def test_flatpage_translations_preserve_original_site_memberships(self):
        draft, _ = self.proposal("es", title="Política de cookies", flatpage=True)
        url = "/es/page/localization-fixture/"
        self.assertEqual(self.client.get(url).status_code, 404)
        self.publish(draft)
        self.assertContains(self.client.get(url), "Política de cookies")
        self.assertRedirects(self.client.get(url.rstrip("/")), url, status_code=301)
        self.assertContains(self.client.get("/page/localization-fixture/"), "Українські правила")
        self.assertEqual(list(self.page.sites.values_list("pk", flat=True)), [1])

    def test_flatpage_uses_a_site_specific_translation_and_escaped_metadata(self):
        draft, _ = import_translation(
            actor=self.editor,
            locale="es",
            flatpage_id=self.page.pk,
            fields={"title": 'Política "privada"', "body": '<p>Texto con "comillas".</p>'},
        )
        self.publish(draft)
        url = "/es/page/localization-fixture/"
        self.assertContains(self.client.get(url), 'content="Texto con &quot;comillas&quot;."')
        other = Site.objects.create(domain="second.example", name="Second")
        self.page.sites.add(other)
        with self.settings(SITE_ID=other.pk):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_legacy_saved_ui_prefix_does_not_redirect_to_itself(self):
        Post.objects.filter(pk=self.post.pk).update(absolute_url="/en" + self.original_url)
        self.assertEqual(self.client.get("/en" + self.original_url).status_code, 404)
        self.assertContains(self.client.get(self.original_url), "Український текст")
        revision, _ = self.proposal("es")
        self.publish(revision)
        self.assertContains(self.client.get("/es" + self.original_url), "Translated orchard")

    def test_localized_home_article_card_and_seo_exclude_inactive_taxonomy(self):
        draft, _ = self.proposal("es", title="Frutales traducidos")
        self.publish(draft)
        with patch("core.posts.views.get_rotating_ids", return_value=[]):
            response = self.client.get("/es/")
        self.assertContains(response, "/es" + self.original_url)
        self.assertContains(response, "Frutales traducidos")
        Category.objects.filter(pk=self.post.rubric_id).update(is_active=False)
        self.assertNotContains(self.client.get("/sitemap-main.xml"), "/es" + self.original_url)

    def test_article_discovery_shows_only_the_current_languages_published_material(self):
        english, _ = self.proposal("en", title="Orchard in English")
        self.publish(english)
        ukrainian = PostFactory(
            title="Ukrainian-only orchard",
            slug="orchard-uk",
            text="Orchard",
            rubric=self.post.rubric,
            publisher=self.editor,
        )
        ukrainian.get_absolute_url()
        for path in ("/", "/crops/", "/crops/garden/", "/crops/garden/list/"):
            with self.subTest(path=path):
                en = self.client.get("/en" + path)
                self.assertContains(en, "Orchard in English")
                self.assertContains(en, "/en" + self.original_url)
                self.assertNotContains(en, ukrainian.title)
                es = self.client.get("/es" + path)
                self.assertNotContains(es, "Orchard in English")
                self.assertNotContains(es, ukrainian.title)
        sync_index(rebuild=True)
        self.assertTrue(search_documents("orchard", locale="uk").filter(source_id=ukrainian.pk).exists())
        self.assertEqual(
            list(search_documents("orchard", locale="en").values_list("source_id", flat=True)), [self.post.pk]
        )
        self.assertFalse(search_documents("orchard", locale="es").exists())
        with self.settings(UNIFIED_SEARCH_ENABLED=False):
            response = self.client.get("/en/search/", {"q": "Orchard"})
            self.assertContains(response, "Orchard in English")
            self.assertNotContains(response, ukrainian.title)

    def test_footer_publishes_simple_page_links_in_the_current_language(self):
        cookie_policy = FlatPage.objects.get(url="/cookies_policy/", sites=settings.SITE_ID)
        with patch("core.posts.views.get_rotating_ids", return_value=[]):
            self.assertNotContains(self.client.get("/es/"), 'href="/es/page/cookies_policy/"')
            draft, _ = import_translation(
                actor=self.editor,
                locale="es",
                flatpage_id=cookie_policy.pk,
                fields={"title": "Política de cookies", "body": "<p>Texto.</p>"},
            )
            self.publish(draft)
            self.assertContains(self.client.get("/es/"), 'href="/es/page/cookies_policy/"')

    def test_api_and_admin_share_permissions_and_revision_lifecycle(self):
        endpoint = reverse("content-post-translations", args=[self.post.pk])
        payload = {"locale": "en", "title": "API title", "body": "<p>API text</p>", "source_digest": "0" * 64}
        self.assertEqual(self.client.post(endpoint, payload).status_code, 401)
        token = Token.objects.create(user=self.visitor)
        self.assertEqual(
            self.client.post(endpoint, payload, headers={"authorization": f"Token {token.key}"}).status_code, 403
        )
        token = Token.objects.create(user=self.editor)
        headers = {"HTTP_AUTHORIZATION": f"Token {token.key}"}
        stale = self.client.post(endpoint, payload, **headers)
        self.assertEqual(stale.status_code, 409)
        payload["source_digest"] = self.client.get(endpoint, **headers).json()["source_digest"]
        result = self.client.post(endpoint, payload, **headers)
        self.assertEqual(result.status_code, 201)
        pk = result.json()["id"]
        self.assertEqual(self.client.post(endpoint, payload, **headers).json()["id"], pk)
        self.client.force_login(self.editor)
        admin_url = reverse("admin:posts_localizedrevision_change", args=[pk])
        self.assertContains(self.client.get(admin_url), "API title")
        preview = reverse("admin:posts_localizedrevision_preview", args=[pk])
        response = self.client.get(preview)
        self.assertContains(response, "API text")
        self.assertIn("noindex", response["X-Robots-Tag"])
        self.assertIn("no-store", response["Cache-Control"])
        for action in ("submit", "approve", "publish"):
            self.assertEqual(
                self.client.post(admin_url, {"translation_action": action, "confirm_language": "1"}).status_code, 302
            )
        self.assertContains(self.client.get("/en" + self.original_url), "API title")

    def test_admin_import_uses_the_source_loaded_by_the_editor(self):
        self.client.force_login(self.editor)
        url = reverse("admin:posts_localizedrevision_add")
        payload = {"post": self.post.pk, "locale": "en", "title": "Draft orchard", "body": "<p>New text.</p>"}
        self.assertEqual(self.client.post(url, payload).status_code, 200)
        loaded = self.client.post(url, payload | {"operation": "load_source"})
        self.assertContains(loaded, "Український текст")
        payload["source_digest"] = loaded.context["form"]["source_digest"].value()
        self.post.text = "Змінений текст"
        save_reviewed_fixture(self.post)
        rejected = self.client.post(url, payload)
        self.assertEqual(rejected.status_code, 200)
        self.assertTrue(rejected.context["form"].non_field_errors())
        self.assertFalse(LocalizedRevision.objects.filter(text__post=self.post, text__locale="en").exists())

        reloaded = self.client.post(url, payload | {"operation": "load_source"})
        self.assertContains(reloaded, "Змінений текст")
        self.assertEqual(reloaded.context["form"]["body"].value(), payload["body"])
        payload["source_digest"] = reloaded.context["form"]["source_digest"].value()
        result = self.client.post(url, payload)
        self.assertEqual(result.status_code, 302)
        revision = LocalizedRevision.objects.get(text__post=self.post, text__locale="en")
        self.assertEqual(revision.source_digest, payload["source_digest"])

        archived_site = Site.objects.create(domain="archive.example.test")
        self.page.sites.set([archived_site])
        self.assertEqual(self.client.post(url, {"operation": "load_source", "flatpage": self.page.pk}).status_code, 403)

    def test_search_drops_stale_projected_revision_immediately(self):
        live, _ = self.proposal(title="Orchard banana sunshine")
        self.publish(live)
        sync_index(rebuild=True)
        self.assertEqual(search_documents("banana", locale="en").get().source_id, self.post.pk)
        self.assertFalse(search_documents("banana", locale="es").exists())
        replacement, _ = self.proposal(title="Orchard grape shading")
        self.publish(replacement)
        self.assertFalse(search_documents("banana", locale="en").exists())
        sync_index()
        self.assertEqual(search_documents("grape", locale="en").get().revision_id, replacement.pk)

    def test_explicit_category_visibility_applies_to_localized_publication_everywhere(self):
        english, _ = self.proposal(title="English orchard article")
        spanish, _ = self.proposal("es", title="Manzanos cultivados")
        for revision in (english, spanish):
            self.publish(revision)
        es_url = "/es" + self.original_url
        en_url = "/en" + self.original_url
        self.assertContains(self.client.get(en_url), 'hreflang="es"')
        sync_index(rebuild=True)
        self.assertTrue(search_documents("manzanos", locale="es").exists())
        hidden = SiteCategoryConfiguration.objects.create(
            site_id=settings.SITE_ID,
            category=self.post.rubric.parent,
            content_locale="es",
            visible=False,
            canonical_path="/es/crops/",
        )
        self.assertEqual(self.client.get(es_url).status_code, 404)
        self.assertNotContains(self.client.get(en_url), 'hreflang="es"')
        self.assertContains(self.client.get(self.original_url), "Український текст")
        self.assertNotContains(self.client.get("/sitemap-main.xml"), es_url)
        self.assertFalse(search_documents("manzanos", locale="es").exists())
        sync_index(rebuild=True)
        hidden.visible = True
        hidden.save(update_fields=["visible"])
        self.assertContains(self.client.get(en_url), 'hreflang="es"')
        self.assertContains(self.client.get(es_url), "Manzanos cultivados")
        self.assertTrue(search_documents("manzanos", locale="es").exists())
