from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlsplit
from xml.etree import ElementTree

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission
from django.contrib.sites.models import Site
from django.core.cache import cache
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import override
from lxml import html
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from core.catalog.access_models import RelationSiteGrant
from core.classifier.category_seo import CategorySEO
from core.classifier.models import Category, CategoryHub, CategoryPresentationMode, CategorySEOConfiguration
from core.classifier.publication_checks import SiteCategoryConfiguration, SiteContentPolicy
from core.posts.localized_content import change_translation, eligible_translation_publications, import_translation
from core.posts.models import CategoryAttributeFieldType, GuideSection, GuideSectionArticle, PostAttributeValue
from core.posts.publication_checks import SitePostPublication
from core.posts.views import PostList
from core.utils.localization import content_language_choices
from core.utils.tests.factories import (
    CategoryAttributeChoiceFactory,
    CategoryAttributeFieldFactory,
    CategoryFactory,
    PostFactory,
    StaffUserFactory,
)


@override_settings(SITE_ID=1, HOST="https://testserver", SECURE_SSL_REDIRECT=False, USE_IMGPROXY=False)
class CategorySEOTests(APITestCase):
    root_path = "/categories/plants/"
    parent_path = "/carrots/"
    catalog_path = "/carrots/varieties/"
    locales = ("uk", "en", "es")

    @classmethod
    def setUpTestData(cls):
        SiteContentPolicy.objects.filter(site_id=1).delete()
        cls.root = CategoryFactory(slug="plants")
        cls.parent = CategoryFactory(parent=cls.root, slug="carrots")
        cls.catalog = CategoryFactory(parent=cls.parent, slug="varieties")
        cls.editor = StaffUserFactory(is_superuser=True)

    def setUp(self):
        self.enterContext(override("uk"))

    def url(self, path, locale="uk"):
        return "https://testserver" + ("" if locale == "uk" else f"/{locale}") + path

    def translate(self, category, locale, *, text="<p>A translated category introduction.</p>"):
        return category.translations.create(locale=locale, value="Translated category", text=text)

    def enable(self, category, locale="en"):
        return CategorySEOConfiguration.objects.create(site_id=1, category=category, locale=locale, index_enabled=True)

    def metadata(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        page = html.fromstring(response.content)
        canonical = page.xpath('//head/link[@rel="canonical"]/@href')
        robots = page.xpath('//head/meta[@name="robots"]/@content')
        self.assertEqual(len(canonical), 1, path)
        self.assertEqual(len(robots), 1, path)
        alternates = {
            node.get("hreflang"): node.get("href") for node in page.xpath('//head/link[@rel="alternate"][@hreflang]')
        }
        return canonical[0], robots[0], alternates

    def sitemap(self):
        response = self.client.get("/sitemap-main.xml")
        self.assertEqual(response.status_code, 200)
        root = ElementTree.fromstring(response.content)
        urls = [node.text for node in root.findall(".//{*}loc")]
        self.assertEqual(len(urls), len(set(urls)))
        self.assertFalse(root.findall(".//{http://www.w3.org/1999/xhtml}link"))
        return set(urls)

    def publish(self, post, locale, *, actions=("submit", "approve", "publish")):
        post.get_absolute_url()
        revision, _ = import_translation(
            actor=self.editor,
            post_id=post.pk,
            locale=locale,
            fields={"title": "Translated article", "body": "<p>Body</p>"},
        )
        for action in actions:
            change_translation(
                actor=self.editor, revision_id=revision.pk, action=action, confirm_language=action == "approve"
            )
        return revision

    def test_saving_translation_and_default_configuration_do_not_approve_indexing(self):
        self.translate(self.catalog, "en")
        config = CategorySEOConfiguration.objects.create(site_id=1, category=self.catalog, locale="en")
        self.assertFalse(config.index_enabled)
        canonical, robots, alternatives = self.metadata("/en" + self.catalog_path)
        self.assertEqual((canonical, robots, alternatives), (self.url(self.catalog_path, "en"), "noindex,follow", {}))
        sitemap = self.sitemap()
        self.assertNotIn(canonical, sitemap)
        for path in (self.root_path, self.parent_path, self.catalog_path):
            self.assertEqual(self.metadata(path), (self.url(path), "index,follow", {}))
            self.assertIn(self.url(path), sitemap)
        self.assertFalse(CategorySEOConfiguration.objects.filter(locale="uk").exists())

    def test_all_landing_routes_emit_reciprocal_self_referencing_alternatives_and_sitemap(self):
        self.catalog.presentation_mode = CategoryPresentationMode.GUIDE_HUB
        self.catalog.save(update_fields=["presentation_mode"])
        CategoryHub.objects.create(category=self.parent, is_active=True)
        for category in (self.root, self.parent, self.catalog):
            for locale in ("en", "es"):
                self.translate(category, locale)
                self.enable(category, locale)
        sitemap = self.sitemap()
        for path in (self.root_path, self.parent_path, self.catalog_path):
            alternatives = {locale: self.url(path, locale) for locale in self.locales}
            for locale, url in alternatives.items():
                with self.subTest(path=path, locale=locale):
                    self.assertEqual(self.metadata(urlsplit(url).path), (url, "index,follow", alternatives))
                    self.assertIn(url, sitemap)
        self.assertTemplateUsed(self.client.get(self.parent_path), "posts/crop_hub.html")
        self.assertTemplateUsed(self.client.get("/es" + self.parent_path), "posts/parent_index.html")
        self.assertTemplateUsed(self.client.get("/en" + self.catalog_path), "posts/guide_hub.html")

    def test_warm_pages_reflect_revocation_translation_deletion_and_blank_fields(self):
        cache.clear()
        self.addCleanup(cache.clear)
        for locale in ("en", "es"):
            self.translate(self.catalog, locale)
            self.enable(self.catalog, locale)
        path = self.catalog_path
        self.assertIn("es", self.metadata(path)[2])
        self.assertIn(self.url(path, "es"), self.sitemap())
        self.authenticate(self.editor)
        api = f"/api/content/categories/{self.catalog.pk}/seo/es/"
        response = self.client.patch(api, {"index_enabled": False}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["rejection_reasons"], ("index_disabled",))
        self.assertEqual(response.data["alternates"], [])
        self.assertEqual(self.metadata("/es" + path), (self.url(path, "es"), "noindex,follow", {}))
        self.assertNotIn("es", self.metadata("/en" + path)[2])
        self.assertNotIn(self.url(path, "es"), self.sitemap())
        self.catalog.translations.filter(locale="en").update(value="", text="<p>&nbsp; …</p>")
        self.assertEqual(self.metadata("/en" + path), (self.url(path), "noindex,follow", {}))
        self.assertNotIn(self.url(path, "en"), self.sitemap())
        self.catalog.translations.filter(locale="es").delete()
        self.assertEqual(self.metadata("/es" + path), (self.url(path), "noindex,follow", {}))
        self.catalog.translations.filter(locale="en").update(
            value="Carrot varieties", text="<style>h1 {color: red}</style><p hidden>Hidden words</p>"
        )
        self.assertEqual(self.metadata("/en" + path), (self.url(path), "noindex,follow", {}))
        self.assertTrue(LogEntry.objects.filter(user=self.editor, change_message__contains="index_enabled").exists())

    def test_one_segment_route_only_accepts_parent_categories_in_every_enabled_locale(self):
        for locale, _ in content_language_choices():
            if locale != "uk":
                for category in (self.root, self.parent, self.catalog):
                    self.translate(category, locale)
                    self.enable(category, locale)
            for path in ("/plants/", "/varieties/"):
                with self.subTest(locale=locale, alias=path):
                    path = urlsplit(self.url(path, locale)).path
                    self.assertEqual(self.client.get(path).status_code, 404)
                    self.assertEqual(self.client.head(path).status_code, 404)
            for path in (self.root_path, self.parent_path, self.catalog_path):
                with self.subTest(locale=locale, landing=path):
                    expected = self.url(path, locale)
                    self.assertEqual(self.metadata(urlsplit(expected).path)[:2], (expected, "index,follow"))

    def test_inactive_categories_ancestors_and_disabled_language_are_excluded(self):
        self.translate(self.catalog, "en")
        self.enable(self.catalog)
        url = self.url(self.catalog_path, "en")
        for category in (self.catalog, self.parent, self.root):
            Category.objects.filter(pk=category.pk).update(is_active=False)
            self.assertEqual(self.metadata("/en" + self.catalog_path)[1:], ("noindex,follow", {}))
            self.assertNotIn(url, self.sitemap())
            self.assertNotIn(self.url(self.catalog_path), self.sitemap())
            Category.objects.filter(pk=category.pk).update(is_active=True)
        with override_settings(CONTENT_LANGUAGES=("uk", "es")):
            self.assertEqual(self.metadata("/en" + self.catalog_path)[1:], ("noindex,follow", {}))
            self.assertNotIn(url, self.sitemap())

    def test_recreating_eligible_translation_reuses_existing_seo_opt_in(self):
        self.authenticate(self.editor)
        path = self.catalog_path
        url = self.url(path, "en")
        localized_path = urlsplit(url).path
        api = f"/api/content/categories/{self.catalog.pk}/"
        self.translate(self.catalog, "en")
        config = self.enable(self.catalog)
        self.assertIn(url, self.sitemap())

        self.assertEqual(self.client.patch(api, {"translations": {"en": None}}, format="json").status_code, 200)
        config.refresh_from_db()
        self.assertTrue(config.index_enabled)
        self.assertEqual(self.metadata(localized_path), (self.url(path), "noindex,follow", {}))
        self.assertNotIn("en", self.metadata(path)[2])
        self.assertNotIn(url, self.sitemap())

        response = self.client.patch(
            api,
            {"translations": {"en": {"value": "Recreated category", "text": "<p>Translated introduction.</p>"}}},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        alternates = {"uk": self.url(path), "en": url}
        self.assertEqual(self.metadata(localized_path), (url, "index,follow", alternates))
        self.assertEqual(self.metadata(path)[2], alternates)
        self.assertIn(url, self.sitemap())

    def test_site_policy_and_hidden_ancestor_do_not_require_new_uk_records(self):
        self.translate(self.catalog, "en")
        self.enable(self.catalog)
        policy = SiteContentPolicy.objects.create(site_id=1, active=True, content_locales=["uk"])
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1:], ("noindex,follow", {}))
        self.assertIn(self.url(self.catalog_path), self.sitemap())
        policy.content_locales = ["uk", "en"]
        policy.save()
        self.assertIn(self.url(self.catalog_path, "en"), self.sitemap())
        SiteCategoryConfiguration.objects.create(
            site_id=1, category=self.root, content_locale="en", visible=False, canonical_path="/en/categories/plants/"
        )
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1:], ("noindex,follow", {}))
        self.assertNotIn(self.url(self.catalog_path, "en"), self.sitemap())

    def test_unavailable_route_and_listing_duplicates_are_excluded(self):
        reserved = CategoryFactory(parent=self.root, slug="search")
        self.translate(reserved, "en")
        self.enable(reserved)
        self.assertNotIn(self.url("/search/", "en"), self.sitemap())
        self.assertIn(
            "route_unavailable", CategorySEO([reserved.pk], site_id=1).variant(reserved.pk, "en").rejection_reasons
        )
        self.translate(self.catalog, "en")
        self.enable(self.catalog)
        path = self.catalog_path
        self.assertEqual(self.metadata("/en" + path + "?country=ukraine"), (self.url(path, "en"), "noindex,follow", {}))
        self.assertEqual(self.metadata("/en" + path + "list/"), (self.url(path, "en"), "noindex,follow", {}))
        self.assertNotIn(self.url(path + "list/", "en"), self.sitemap())

    @patch.object(PostList, "paginate_by", 2)
    def test_paginated_category_list_canonicals_resolve_for_each_level_and_locale(self):
        lists = (
            (self.parent, "/plants/carrots/list/"),
            (self.catalog, "/carrots/varieties/list/"),
        )
        canonicals = set()
        for category, list_path in lists:
            for locale in ("en", "es"):
                self.translate(category, locale)
                self.enable(category, locale)
            for post in PostFactory.create_batch(3, rubric=category):
                for locale in ("en", "es"):
                    self.publish(post, locale)

            for locale in self.locales:
                with self.subTest(category=category.slug, locale=locale):
                    url = self.url(list_path + "?page=2", locale)
                    canonical, robots, alternates = self.metadata(url)
                    self.assertEqual(robots, "index,follow")
                    self.assertEqual(alternates, {})
                    response = self.client.get(canonical)
                    self.assertEqual(response.status_code, 200, canonical)
                    self.assertEqual(response.context["page_obj"].number, 2)
                    self.assertEqual(canonical, url)
                    canonicals.add(canonical)
        self.assertTrue(canonicals.isdisjoint(self.sitemap()))
        self.parent.seo_configurations.filter(locale="en").update(index_enabled=False)
        url = self.url("/plants/carrots/list/?page=2", "en")
        self.assertEqual(self.metadata(url), (url, "noindex,follow", {}))

    def test_actual_parent_catalog_and_guide_publications_define_content(self):
        for category in (self.root, self.parent, self.catalog):
            self.translate(category, "en", text="")
            self.enable(category)
        post = PostFactory(rubric=self.catalog)
        draft = self.publish(post, "en", actions=())
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1], "noindex,follow")
        change_translation(actor=self.editor, revision_id=draft.pk, action="submit")
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1], "noindex,follow")
        change_translation(actor=self.editor, revision_id=draft.pk, action="approve", confirm_language=True)
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1], "noindex,follow")
        change_translation(actor=self.editor, revision_id=draft.pk, action="publish")
        for path in (self.parent_path, self.catalog_path):
            self.assertEqual(self.metadata("/en" + path)[1], "index,follow")
        self.assertEqual(self.metadata("/en" + self.root_path)[1], "noindex,follow")
        self.catalog.presentation_mode = CategoryPresentationMode.GUIDE_HUB
        self.catalog.save(update_fields=["presentation_mode"])
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1], "noindex,follow")
        self.assertNotIn(self.url(self.catalog_path, "en"), self.sitemap())
        section = GuideSection.objects.create(category=self.catalog, title="Reviewed guide")
        GuideSectionArticle.objects.create(section=section, post=post)
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1], "index,follow")
        section.is_active = False
        section.save()
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1], "noindex,follow")
        section.is_active = True
        section.save()
        publication = SitePostPublication.objects.get(translation=draft)
        now = publication.publish_at
        publication.publish_at = timezone.now() + timedelta(days=1)
        publication.save()
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1], "noindex,follow")
        publication.publish_at = now
        publication.enabled = False
        publication.save()
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1], "noindex,follow")
        publication.enabled = True
        publication.save()
        SiteCategoryConfiguration.objects.create(
            site_id=1, category=self.parent, content_locale="en", visible=False, canonical_path="/en/carrots/"
        )
        state = CategorySEO([self.catalog.pk], site_id=1).variant(self.catalog.pk, "en")
        self.assertIn("missing_translated_content", state.rejection_reasons)

    def test_translated_guide_placement_can_reference_another_category(self):
        source = CategoryFactory(parent=self.parent)
        post = PostFactory(rubric=source)
        self.publish(post, "en")
        self.catalog.presentation_mode = CategoryPresentationMode.GUIDE_HUB
        self.catalog.save(update_fields=["presentation_mode"])
        self.translate(self.catalog, "en", text="")
        self.enable(self.catalog)
        section = GuideSection.objects.create(category=self.catalog, title="Public guide")
        GuideSectionArticle.objects.create(section=section, post=post)
        self.assertIn(self.url(self.catalog_path, "en"), self.sitemap())
        self.assertEqual(self.metadata("/en" + self.catalog_path)[1], "index,follow")

    def test_slug_change_redirect_keeps_locale_and_moves_sitemap_entry(self):
        self.translate(self.catalog, "en")
        self.enable(self.catalog)
        self.authenticate(self.editor)
        response = self.client.patch(
            f"/api/content/categories/{self.catalog.pk}/", {"slug": "cultivars"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        moved = "/carrots/cultivars/"
        self.assertRedirects(
            self.client.get("/en" + self.catalog_path), "/en" + moved, status_code=301, fetch_redirect_response=False
        )
        self.assertEqual(self.metadata("/en" + moved)[0], self.url(moved, "en"))
        self.assertNotIn(self.url(self.catalog_path, "en"), self.sitemap())
        self.assertIn(self.url(moved, "en"), self.sitemap())

    def test_article_seo_and_eligibility_are_independent_of_category_seo_approval(self):
        post = PostFactory(rubric=self.catalog)
        post.get_absolute_url()
        for locale in ("en", "es"):
            self.publish(post, locale)
        before = {
            locale: self.metadata(("" if locale == "uk" else f"/{locale}") + post.get_absolute_url())
            for locale in self.locales
        }
        before_publications = set(
            eligible_translation_publications().filter(post=post).values_list("pk", "canonical_path")
        )
        before_settings = SiteCategoryConfiguration.objects.count(), SiteContentPolicy.objects.count()
        self.translate(self.catalog, "en")
        config = self.enable(self.catalog)
        self.assertIn(self.url(self.catalog_path, "en"), self.sitemap())
        config.index_enabled = False
        config.save()
        sitemap = self.sitemap()
        for locale, (canonical, robots, alternatives) in before.items():
            path = ("" if locale == "uk" else f"/{locale}") + post.get_absolute_url()
            self.assertEqual(self.metadata(path), (canonical, robots, alternatives))
            self.assertIn(canonical, sitemap)
        self.assertEqual(
            before_publications,
            set(eligible_translation_publications().filter(post=post).values_list("pk", "canonical_path")),
        )
        self.assertEqual(
            before_settings, (SiteCategoryConfiguration.objects.count(), SiteContentPolicy.objects.count())
        )

    def authenticate(self, actor):
        token, _ = Token.objects.get_or_create(user=actor)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def test_admin_and_api_require_category_and_current_site_edit_permissions(self):
        other = Site.objects.create(domain="other.test", name="Other")
        actor = StaffUserFactory()
        actor.user_permissions.add(
            Permission.objects.get(content_type__app_label="classifier", codename="change_category")
        )
        RelationSiteGrant.objects.create(actor=actor, site=other, can_edit=True)
        self.client.force_login(actor)
        admin_url = reverse("admin:classifier_categoryseoconfiguration_add")
        self.assertEqual(self.client.get(admin_url).status_code, 403)
        path = f"/api/content/categories/{self.catalog.pk}/seo/en/"
        self.authenticate(actor)
        self.assertEqual(self.client.patch(path, {"index_enabled": True}, format="json").status_code, 403)
        grant = RelationSiteGrant.objects.create(actor=actor, site_id=1, can_review=True)
        self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.patch(path, {"index_enabled": True}, format="json").status_code, 403)
        grant.can_edit = True
        grant.save()
        response = self.client.post(
            admin_url, {"site": other.pk, "category": self.catalog.pk, "locale": "en", "index_enabled": "on"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            self.client.patch(path, {"site_id": other.pk, "index_enabled": True}, format="json").status_code, 400
        )
        response = self.client.post(admin_url, {"category": self.catalog.pk, "locale": "en", "index_enabled": "on"})
        self.assertEqual(response.status_code, 302)
        obj = CategorySEOConfiguration.objects.get(site_id=1, category=self.catalog, locale="en")
        self.assertEqual(obj.updated_by, actor)
        self.assertFalse(CategorySEOConfiguration.objects.filter(site=other).exists())
        self.assertContains(
            self.client.get(reverse("admin:classifier_categoryseoconfiguration_change", args=[obj.pk])),
            "missing_translated_content",
        )
        self.translate(self.catalog, "en")
        self.assertIn(self.url(self.catalog_path, "en"), self.sitemap())
        with override_settings(SITE_ID=other.pk):
            self.assertNotIn(self.url(self.catalog_path, "en"), self.sitemap())
            self.assertFalse(self.client.get(path).data["index_enabled"])

    def test_sitemap_query_count_does_not_scale_with_categories_and_approval_rows(self):
        self.translate(self.catalog, "en")
        self.enable(self.catalog)
        self.sitemap()
        with CaptureQueriesContext(connection) as initial:
            self.sitemap()
        for _ in range(12):
            category = CategoryFactory(parent=self.parent)
            self.translate(category, "en")
            self.enable(category)
        with self.assertNumQueries(len(initial)):
            self.sitemap()
        path = "/en" + self.catalog_path
        self.metadata(path)
        with CaptureQueriesContext(connection) as query_count:
            self.metadata(path)
        self.assertLessEqual(len(query_count), 30)

    def assert_page_query_budget(self, path, *, cold, warm):
        cache.clear()
        Site.objects.clear_cache()
        with CaptureQueriesContext(connection) as initial:
            self.assertEqual(self.client.get(path).status_code, 200)
        with CaptureQueriesContext(connection) as repeat:
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertLessEqual(len(initial), cold, path)
        self.assertLessEqual(len(repeat), warm, path)

    def test_public_page_query_budgets_with_approved_translations_and_facets(self):
        guide = CategoryFactory(parent=self.parent, slug="guide", presentation_mode=CategoryPresentationMode.GUIDE_HUB)
        crop = CategoryFactory(parent=self.root, slug="crop")
        CategoryHub.objects.create(category=crop, is_active=True)
        for category in (self.root, self.parent, self.catalog, guide):
            for locale in ("en", "es"):
                self.translate(category, locale)
                self.enable(category, locale)
        post = PostFactory(rubric=self.catalog)
        for locale in ("en", "es"):
            self.publish(post, locale)
        for index in range(8):
            section = GuideSection.objects.create(category=guide, title=f"Section {index}")
            GuideSectionArticle.objects.create(section=section, post=post)
            field = CategoryAttributeFieldFactory(
                category=self.catalog,
                key=f"facet_{index}",
                is_filterable=True,
                field_type=CategoryAttributeFieldType.SELECT,
            )
            choice = CategoryAttributeChoiceFactory(field=field)
            PostAttributeValue.objects.create(post=post, category=self.catalog, field=field, choice=choice)
        self.addCleanup(cache.clear)
        self.addCleanup(Site.objects.clear_cache)
        for locale in self.locales:
            prefix = "" if locale == "uk" else f"/{locale}"
            for path, cold, warm in (
                (self.root_path, 10, 9),
                (self.parent_path, 18, 16),
                (self.catalog_path, 21, 19),
                ("/carrots/guide/", 20, 18),
            ):
                with self.subTest(path=path, locale=locale):
                    self.assert_page_query_budget(prefix + path, cold=cold, warm=warm)
        self.assert_page_query_budget("/crop/", cold=29, warm=25)
        self.assert_page_query_budget("/sitemap-main.xml", cold=15, warm=13)

    def test_category_queries_stay_bounded_when_publications_and_children_grow(self):
        self.translate(self.catalog, "en", text="")
        self.enable(self.catalog)
        first = PostFactory(rubric=self.catalog)
        self.publish(first, "en")
        paths = ("/en" + self.catalog_path, "/en" + self.parent_path, "/en" + self.root_path, "/sitemap-main.xml")
        self.addCleanup(cache.clear)

        def query_counts():
            result = []
            for path in paths:
                self.assertEqual(self.client.get(path).status_code, 200)
                with CaptureQueriesContext(connection) as requests:
                    self.assertEqual(self.client.get(path).status_code, 200)
                result.append(len(requests))
            return result

        initial = query_counts()
        for index in range(12):
            post = PostFactory(rubric=self.catalog, title=f"Additional post {index}")
            self.publish(post, "en")
            child = CategoryFactory(parent=self.parent)
            self.translate(child, "en")
            self.enable(child)
        self.assertEqual(query_counts(), initial)

    def test_warm_localized_catalog_uses_fresh_titles_visibility_and_publication_state(self):
        self.translate(self.catalog, "en", text="")
        self.translate(self.catalog, "es", text="")
        self.enable(self.catalog, "en")
        self.enable(self.catalog, "es")
        post = PostFactory(rubric=self.catalog)
        english = self.publish(post, "en")
        self.publish(post, "es")
        self.addCleanup(cache.clear)
        en_path = "/en" + self.catalog_path
        es_path = "/es" + self.catalog_path

        for path in (en_path, es_path):
            response = self.client.get(path)
            self.assertContains(response, "Translated article")
            self.assertContains(response, "Translated category")
        self.catalog.translations.filter(locale="en").update(value="Edited catalog title")
        self.assertContains(self.client.get(en_path), "Edited catalog title")
        self.assertNotContains(self.client.get(es_path), "Edited catalog title")
        hidden = SiteCategoryConfiguration.objects.create(
            site_id=1, category=self.parent, content_locale="en", visible=False, canonical_path="/en/carrots/"
        )
        self.assertNotContains(self.client.get(en_path), "Translated article")
        self.assertContains(self.client.get(es_path), "Translated article")
        hidden.delete()
        self.assertContains(self.client.get(en_path), "Translated article")

        other = Site.objects.create(domain="catalog-other.test", name="Catalog other")
        with override_settings(SITE_ID=other.pk):
            self.assertNotContains(self.client.get(en_path), "Translated article")
            self.assertNotIn(self.url(self.catalog_path, "en"), self.sitemap())
        change_translation(actor=self.editor, revision_id=english.pk, action="unpublish")
        self.assertNotContains(self.client.get(en_path), "Translated article")
        self.assertNotIn(self.url(self.catalog_path, "en"), self.sitemap())
        self.catalog.translations.filter(locale="en").delete()
        self.assertNotContains(self.client.get(en_path), "Edited catalog title")
        self.assertContains(self.client.get(es_path), "Translated article")

    def test_catalog_facets_keep_boolean_counts_and_one_sided_range_extrema(self):
        posts = [PostFactory(rubric=self.catalog) for _ in range(3)]
        specs = {
            "upper_only": (CategoryAttributeFieldType.RANGE, "value_number_max", (100, 150, 125)),
            "lower_only": (CategoryAttributeFieldType.RANGE, "value_number_min", (60, 90, 75)),
            "available": (CategoryAttributeFieldType.BOOLEAN, "value_boolean", (True, False, True)),
        }
        for key, (kind, storage, values) in specs.items():
            field = CategoryAttributeFieldFactory(
                category=self.catalog, key=key, field_type=kind, is_filterable=True, decimal_places=0
            )
            PostAttributeValue.objects.bulk_create(
                [
                    PostAttributeValue(post=post, category=self.catalog, field=field, **{storage: value})
                    for post, value in zip(posts, values, strict=True)
                ]
            )
        response = self.client.get(self.catalog_path)
        self.assertEqual(response.status_code, 200)
        facets = {facet["key"]: facet for facet in response.context["attribute_filters"]}
        self.assertEqual((facets["upper_only"]["available_min"], facets["upper_only"]["available_max"]), ("100", "150"))
        self.assertEqual((facets["lower_only"]["available_min"], facets["lower_only"]["available_max"]), ("60", "90"))
        self.assertEqual(
            [(option["value"], option["count"]) for option in facets["available"]["options"]], [("0", 1), ("1", 2)]
        )
