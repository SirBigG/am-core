from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.management import call_command, get_commands
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from lxml import html

from core.companies.admin import LinkAdmin
from core.companies.forms import CompanyForm, LinkForm
from core.companies.models import Company, CompanyType, Link, Product, ProductMatchRule, assess_product_post
from core.utils.tests.factories import CategoryFactory, LocationFactory, PostFactory, UserFactory


class ParserConfigurationFormTests(SimpleTestCase):
    def test_encoding_form_validation(self):
        for value in ("utf-8", "windows-1251", ""):
            form = LinkForm(data={"parser_encoding": value})
            form.is_valid()
            self.assertNotIn("parser_encoding", form.errors)
        form = LinkForm(data={"parser_encoding": "invalid-encoding"})
        form.is_valid()
        self.assertIn("parser_encoding", form.errors)


class CompanyPublicViewTests(TestCase):
    def setUp(self):
        self.location = LocationFactory()
        self.company = Company.objects.create(
            name="Agro Shop",
            type=CompanyType.SHOP,
            description="Seeds and tools",
            active=True,
            website="https://shop.example.com",
            location=self.location,
        )

    def test_company_list_renders_active_shops(self):
        Company.objects.create(
            name="Inactive Shop",
            type=CompanyType.SHOP,
            description="Hidden",
            active=False,
            website="https://hidden.example.com",
            location=self.location,
        )
        Company.objects.create(
            name="Service Company",
            type=CompanyType.SERVICE,
            description="Service",
            active=True,
            website="https://service.example.com",
            location=self.location,
        )

        response = self.client.get(reverse("companies:list"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "companies/list.html")
        self.assertEqual(list(response.context["companies"]), [self.company])

    def test_company_list_uses_design_system_cards_and_uncropped_logo(self):
        self.company.logo = "companies/company-logo.png"
        self.company.save(update_fields=["logo"])

        response = self.client.get(reverse("companies:list"))

        page = html.fromstring(response.content)
        card = page.xpath(f'//article[@aria-labelledby="company-title-{self.company.pk}"]')[0]
        self.assertTrue({"ag-card", "ag-content-card", "ag-content-card--company"}.issubset(card.classes))
        media = card.xpath('.//div[contains(@class, "ag-media--contain")]')[0]
        self.assertIn("ag-media--square", media.classes)
        self.assertEqual(media.xpath("./img[@data-ag-image]/@alt"), [""])
        self.assertEqual(media.xpath('./span[@class="ag-media__fallback"]/@aria-hidden'), ["true"])
        self.assertEqual(card.xpath(".//a/@href"), [self.company.get_absolute_url()] * 2)
        self.assertIn(str(self.location.region), card.text_content())

    def test_company_card_without_logo_keeps_design_system_placeholder(self):
        self.company.name = "Довга" * 35
        self.company.save(update_fields=["name"])

        response = self.client.get(reverse("companies:list"))

        page = html.fromstring(response.content)
        card = page.xpath(f'//article[@aria-labelledby="company-title-{self.company.pk}"]')[0]
        self.assertFalse(card.xpath(".//img"))
        self.assertEqual(card.xpath('.//span[@class="ag-media__fallback"]/text()'), ["Без логотипа"])
        self.assertEqual(card.xpath("normalize-space(.//h3)"), self.company.name)
        self.assertContains(response, 'class="ag-select"', count=2)

    def test_company_detail_uses_uncropped_logo_style(self):
        self.company.logo = "companies/company-logo.png"
        self.company.save(update_fields=["logo"])

        response = self.client.get(self.company.get_absolute_url())

        self.assertContains(response, "company-logo-frame")
        self.assertContains(response, "company-logo-frame__image")

    def test_company_detail_renders_products(self):
        product = Product.objects.create(
            company=self.company,
            name="Corn seed",
            description="Hybrid seed",
            price="100.00",
            price_updated_at=timezone.now(),
        )

        response = self.client.get(self.company.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "companies/detail.html")
        self.assertEqual(response.context["company"], self.company)
        self.assertIn(product, response.context["products"])
        self.assertContains(response, "site-detail-panel")
        self.assertContains(response, "site-product-card")
        self.assertContains(response, "100,00")

    def test_company_detail_marks_stale_price_without_hiding_product(self):
        Product.objects.create(
            company=self.company,
            name="Old apple",
            description="Stored apple",
            price="100.00",
            price_updated_at=timezone.now() - timedelta(days=31),
        )

        response = self.client.get(self.company.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Old apple")
        self.assertContains(response, "Ціна потребує оновлення.")

    def test_products_for_post_hides_stale_price(self):
        post = PostFactory()
        Product.objects.create(
            company=self.company,
            post=post,
            name="Fresh apple",
            price="20.00",
            price_updated_at=timezone.now(),
        )
        Product.objects.create(
            company=self.company,
            post=post,
            name="Stale apple",
            price="30.00",
            price_updated_at=timezone.now() - timedelta(days=31),
        )

        rendered = Template("{% load companies_extras %}{% products_for_post post.id %}").render(
            Context({"post": post})
        )

        self.assertIn("Fresh apple", rendered)
        self.assertIn("20,00", rendered)
        self.assertIn("Stale apple", rendered)
        self.assertNotIn("30,00", rendered)

    def test_product_save_refreshes_price_updated_at_when_price_changes(self):
        old_timestamp = timezone.now() - timedelta(days=31)
        product = Product.objects.create(
            company=self.company,
            name="Admin apple",
            price="10.00",
            price_updated_at=old_timestamp,
        )
        product.price = "12.00"

        product.save(update_fields={"price"})

        product.refresh_from_db()
        self.assertEqual(product.price, 12)
        self.assertGreater(product.price_updated_at, old_timestamp)

    def test_product_save_requires_review_for_partial_name(self):
        category = CategoryFactory(slug="apple-varieties", value="Сорти яблунь")
        post = PostFactory(
            rubric=category,
            title="Голден Делішес",
            text="Опис сорту яблуні Голден Делішес.",
        )

        product = Product.objects.create(
            company=self.company,
            category=category,
            name="Саджанець яблуні Голден Делішес дворічний",
            price="120.00",
        )

        self.assertEqual(product.post, post)
        self.assertEqual(product.match_status, Product.MatchStatus.REVIEW)
        self.assertIn(post.title, product.match_reason)

    def test_product_save_does_not_link_post_from_other_category(self):
        post = PostFactory(
            title="Голден Делішес",
            text="Опис сорту яблуні Голден Делішес.",
        )
        other_category = CategoryFactory(slug="pear-varieties", value="Сорти груш")

        product = Product.objects.create(
            company=self.company,
            category=other_category,
            name="Саджанець яблуні Голден Делішес дворічний",
            price="120.00",
        )

        self.assertNotEqual(product.post, post)
        self.assertIsNone(product.post)

    def test_product_update_or_create_persists_auto_linked_post(self):
        category = CategoryFactory(slug="apple-seedlings", value="Саджанці яблуні")
        post = PostFactory(
            rubric=category,
            title="Ред Чіф",
            text="Опис сорту яблуні Ред Чіф.",
        )

        product, _created = Product.objects.update_or_create(
            company=self.company,
            source_product_key="red-chief",
            defaults={
                "category": category,
                "name": "Ред Чіф",
                "price": "150.00",
            },
        )

        product.refresh_from_db()
        self.assertEqual(product.post, post)

    def test_link_product_posts_command_backfills_existing_unlinked_products(self):
        category = CategoryFactory(slug="apple-backfill", value="Сорти яблунь")
        product = Product.objects.create(
            company=self.company,
            category=category,
            name="Фуджі",
            price="130.00",
        )
        post = PostFactory(
            rubric=category,
            title="Фуджі",
            text="Опис сорту яблуні Фуджі.",
        )
        output = StringIO()

        call_command("link_product_posts", stdout=output)

        product.refresh_from_db()
        self.assertEqual(product.post, post)
        self.assertIn("Linked 1 of", output.getvalue())

    def test_company_detail_returns_404_for_unknown_company(self):
        response = self.client.get("/companies/missing-999.html")

        self.assertEqual(response.status_code, 404)


class ParserSourceCadenceTests(TestCase):
    def setUp(self):
        self.category = CategoryFactory()
        self.location = LocationFactory()
        self.company = Company.objects.create(
            name="Cadence Shop",
            type=CompanyType.SHOP,
            description="Seeds and tools",
            active=True,
            website="https://cadence-shop.example.com",
            location=self.location,
        )

    def test_link_defaults_to_one_day_parser_crawl_interval(self):
        source = Link.objects.create(
            url="https://cadence-shop.example.com/products",
            company=self.company,
            category=self.category,
        )

        self.assertEqual(source.crawl_interval_minutes, 1440)
        self.assertEqual(source.effective_crawl_interval_minutes(), 1440)

    def test_effective_crawl_interval_uses_global_minimum(self):
        source = Link.objects.create(
            url="https://cadence-shop.example.com/products",
            company=self.company,
            category=self.category,
            crawl_interval_minutes=30,
        )

        self.assertEqual(source.effective_crawl_interval_minutes(), 1440)


class CompanyAdminParserSafetyTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = UserFactory(is_staff=True, is_superuser=True)
        self.category = CategoryFactory()
        self.location = LocationFactory()
        self.company = Company.objects.create(
            name="Admin Shop",
            type=CompanyType.SHOP,
            description="Seeds and tools",
            active=True,
            website="https://admin-shop.example.com",
            location=self.location,
        )
        self.source = Link.objects.create(
            url="https://admin-shop.example.com/products",
            company=self.company,
            category=self.category,
        )

    def test_legacy_parser_entry_points_are_absent(self):
        request = self.factory.get("/admin/companies/link/")
        request.user = self.user
        model_admin = LinkAdmin(Link, admin.site)

        actions = model_admin.get_actions(request)

        self.assertNotIn("parse_link", actions)
        self.assertNotIn("run_local_parser_worker", get_commands())
        with self.assertRaises(NoReverseMatch):
            reverse("admin_parse_form", args=[self.company.pk])

    def test_link_form_exposes_parser_map_as_minimal_structured_fields(self):
        self.source.parser_map = {
            "name": "//article/h2/text()",
            "price": "//article/span/text()",
            "min_price": "//article/span[1]/text()",
            "max_price": "//article/span[last()]/text()",
            "link": "//article/a/@href",
            "max_pages": 3,
            "next_page": "//a[@rel='next']/@href",
        }

        form = LinkForm(instance=self.source)

        self.assertNotIn("parser_map", form.fields)
        self.assertEqual(form.fields["parser_name_xpath"].initial, "//article/h2/text()")
        self.assertEqual(form.fields["parser_price_xpath"].initial, "//article/span/text()")
        self.assertEqual(form.fields["parser_min_price_xpath"].initial, "//article/span[1]/text()")
        self.assertEqual(form.fields["parser_max_price_xpath"].initial, "//article/span[last()]/text()")
        self.assertEqual(form.fields["parser_link_xpath"].initial, "//article/a/@href")
        self.assertFalse(form.fields["parser_snapshot_complete"].initial)
        self.assertEqual(form.fields["parser_next_page_xpath"].initial, "//a[@rel='next']/@href")
        self.assertEqual(form.fields["parser_max_pages"].initial, 3)
        self.assertEqual(form.fields["parser_name_xpath"].widget.attrs["rows"], 3)

    def test_link_form_saves_structured_parser_map_and_preserves_extra_keys(self):
        self.source.parser_map = {"link": "//article/a/@href"}
        data = {
            "url": self.source.url,
            "company": self.company.pk,
            "category": self.category.pk,
            "source_type": Link.SOURCE_TYPE_STATIC,
            "experiment_label": self.source.experiment_label,
            "parser_config_version": self.source.parser_config_version,
            "priority": self.source.priority,
            "crawl_interval_minutes": self.source.crawl_interval_minutes,
            "last_product_count": self.source.last_product_count,
            "active": "on",
            "parser_name_xpath": "//article/h2/text()",
            "parser_price_xpath": "//article/span/text()",
            "parser_min_price_xpath": "//article/span[1]/text()",
            "parser_max_price_xpath": "//article/span[last()]/text()",
            "parser_link_xpath": "//article/a/@href",
            "parser_snapshot_complete": "on",
            "parser_next_page_xpath": "//a[@rel='next']/@href",
            "parser_max_pages": "3",
            "parser_encoding": "UTF-8",
        }

        form = LinkForm(data=data, instance=self.source)

        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(
            saved.parser_map,
            {
                "link": "//article/a/@href",
                "name": "//article/h2/text()",
                "price": "//article/span/text()",
                "min_price": "//article/span[1]/text()",
                "max_price": "//article/span[last()]/text()",
                "snapshot_complete": True,
                "next_page": "//a[@rel='next']/@href",
                "max_pages": 3,
                "encoding": "utf-8",
            },
        )

    def test_company_form_uses_structured_parser_map_fields(self):
        self.company.parser_map = {"name": "//h1/text()", "price": "//strong/text()"}
        data = {
            "name": self.company.name,
            "type": self.company.type,
            "description": self.company.description,
            "active": "on",
            "website": self.company.website,
            "location": self.location.pk,
            "latitude": "50.450100",
            "longitude": "30.523400",
            "parser_name_xpath": "//article/h2/text()",
            "parser_price_xpath": "//article/span/text()",
        }

        form = CompanyForm(data=data, instance=self.company)

        self.assertNotIn("parser_map", form.fields)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.latitude, Decimal("50.450100"))
        self.assertEqual(saved.longitude, Decimal("30.523400"))
        self.assertEqual(
            saved.parser_map,
            {
                "name": "//article/h2/text()",
                "price": "//article/span/text()",
            },
        )

    def test_company_form_validates_coordinate_ranges(self):
        data = {
            "name": self.company.name,
            "type": self.company.type,
            "description": self.company.description,
            "active": "on",
            "website": self.company.website,
            "location": self.location.pk,
            "latitude": "91",
            "longitude": "181",
            "parser_name_xpath": "",
            "parser_price_xpath": "",
        }

        form = CompanyForm(data=data, instance=self.company)

        self.assertFalse(form.is_valid())
        self.assertIn("latitude", form.errors)
        self.assertIn("longitude", form.errors)

    def test_parser_map_form_requires_name_and_price_together(self):
        data = {
            "url": self.source.url,
            "company": self.company.pk,
            "category": self.category.pk,
            "source_type": Link.SOURCE_TYPE_STATIC,
            "priority": self.source.priority,
            "crawl_interval_minutes": self.source.crawl_interval_minutes,
            "last_product_count": self.source.last_product_count,
            "active": "on",
            "parser_name_xpath": "//article/h2/text()",
            "parser_price_xpath": "",
        }

        form = LinkForm(data=data, instance=self.source)

        self.assertFalse(form.is_valid())
        self.assertIn("Provide both product name and price XPath selectors.", form.errors["__all__"])


class ProductMatchReviewTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(
            name="Match shop", website="https://example.com", location=LocationFactory()
        )
        self.category = CategoryFactory()

    def product(self, name, **kwargs):
        return Product.objects.create(company=self.company, category=self.category, name=name, **kwargs)

    def test_substring_and_fulltext_do_not_create_wrong_link(self):
        PostFactory(rubric=self.category, title="Мир", text="Яблуня Симиренко", status=True)
        p = self.product("Яблуня Симиренко")
        self.assertIsNone(p.post)
        self.assertNotIn("Частковий", p.match_reason)

    def test_ambiguous_exact_titles_require_review(self):
        for _ in range(2):
            PostFactory(rubric=self.category, title="Гала", status=True)
        p = self.product("Гала")
        self.assertIsNone(p.post)
        self.assertIn("Декілька", p.match_reason)

    def test_full_name_match_and_changed_identity(self):
        post = PostFactory(rubric=self.category, title="Гала", status=True)
        p = self.product("  ГАЛА  ")
        self.assertEqual(p.post, post)
        self.assertEqual(p.match_status, Product.MatchStatus.AUTO)
        p.name = "Невідомий сорт"
        p.save(update_fields=["name"])
        p.refresh_from_db()
        self.assertIsNone(p.post)
        self.assertEqual(p.match_status, Product.MatchStatus.REVIEW)

    def test_bundle_and_sport_only_offer_suggestions(self):
        PostFactory(rubric=self.category, title="Гала", status=True)
        PostFactory(rubric=self.category, title="Флоріна", status=True)
        for name in ("Комплект Гала + Флоріна",):
            p = self.product(name)
            self.assertIsNone(p.post)
            self.assertEqual(p.match_status, Product.MatchStatus.REVIEW)

    def test_confirmed_absence_survives_ingestion_and_backfill(self):
        p = self.product("Гала", match_status=Product.MatchStatus.CONFIRMED)
        PostFactory(rubric=self.category, title="Гала", status=True)
        Product.objects.update_or_create(pk=p.pk, defaults={"name": "Гала", "price": "123.00"})
        call_command("link_product_posts", stdout=StringIO())
        p.refresh_from_db()
        self.assertIsNone(p.post)
        self.assertEqual(p.match_status, Product.MatchStatus.CONFIRMED)

    def test_manual_clear_and_manual_choice_survive_next_import(self):
        post = PostFactory(rubric=self.category, title="Гала", status=True)
        p = self.product("Гала")
        p.post = None
        p.save(update_fields=["post"])
        p.refresh_from_db()
        self.assertEqual(p.match_status, Product.MatchStatus.CONFIRMED)
        p.save()
        self.assertIsNone(p.post)
        p.post = post
        p.save(update_fields=["post"])
        Product.objects.update_or_create(pk=p.pk, defaults={"name": "Гала нова назва", "price": "150.00"})
        p.refresh_from_db()
        self.assertEqual(p.post, post)
        self.assertEqual(p.match_status, Product.MatchStatus.CONFIRMED)

    def test_admin_filters_and_confirmation_action(self):
        from core.companies.admin import ProductAdmin

        model_admin = ProductAdmin(Product, admin.site)
        self.assertIn("category", model_admin.list_filter)
        self.assertNotIn("source_link", model_admin.list_filter)
        p = self.product("Невідомий сорт")
        with patch.object(model_admin, "log_change"), patch.object(model_admin, "message_user"):
            model_admin.confirm_matches(RequestFactory().post("/"), Product.objects.filter(pk=p.pk))
        p.refresh_from_db()
        self.assertEqual(p.match_status, Product.MatchStatus.CONFIRMED)
        self.assertIsNone(p.post)

    def test_seller_title_missing_prefix_uses_distinctive_token(self):
        PostFactory(rubric=self.category, title="Мир", status=True)
        post = PostFactory(rubric=self.category, title="Ренет Симиренко", status=True)
        p = self.product("Яблуня Симиренко дворічна контейнер 5 л")
        self.assertEqual(p.post, post)
        self.assertEqual(p.match_status, Product.MatchStatus.REVIEW)

    def test_specific_cultivar_and_explicit_latin_alias(self):
        PostFactory(rubric=self.category, title="Гала", status=True)
        post = PostFactory(rubric=self.category, title="Гала Маст (Gala Mast)", status=True)
        self.assertEqual(self.product("Саджанець яблуні Гала Маст 2 роки").post, post)
        self.assertEqual(self.product("Apple Gala Mast container 5 l").post, post)

    def test_shared_generic_word_does_not_select_wrong_red_variety(self):
        PostFactory(rubric=self.category, title="Ред Топаз", status=True)
        PostFactory(rubric=self.category, title="Рояль Ред Делішес", status=True)
        self.assertIsNone(self.product("Яблуня Ред Чіф пізній сорт").post)


class ProductMatchDictionaryTests(TestCase):
    def setUp(self):
        ProductMatchRule.objects.all().delete()
        self.category = CategoryFactory()
        self.product = Product(category=self.category, name="Особливий товар")
        self.post = PostFactory(rubric=self.category, title="Особливий сорт", status=True)

    def test_admin_rule_changes_take_effect_without_restart(self):
        model_admin = admin.site._registry[ProductMatchRule]
        request = RequestFactory().get("/")
        request.user = UserFactory(is_staff=True, is_superuser=True)
        form_class = model_admin.get_form(request)
        self.assertEqual(assess_product_post(self.product)[0], self.post)
        form = form_class(data={"word": "  ОСОБЛИВИЙ  ", "purpose": "ignore", "active": True})
        self.assertTrue(form.is_valid(), form.errors)
        rule = form.save()
        self.assertEqual(rule.word, "особливий")
        self.assertIsNone(assess_product_post(self.product)[0])
        rule.active = False
        rule.save(update_fields=["active"])
        self.assertEqual(assess_product_post(self.product)[0], self.post)
        rule.active = True
        rule.word = "інше"
        rule.save()
        self.assertEqual(assess_product_post(self.product)[0], self.post)
        rule.delete()
        self.assertEqual(assess_product_post(self.product)[0], self.post)

    def test_dictionary_validation_and_normalized_uniqueness(self):
        ProductMatchRule.objects.create(word="Унікальне")
        for values in (
            {"word": "УНІКАЛЬНЕ"},
            {"word": "два слова"},
            {"word": "---"},
            {"word": "слово", "prefix": True},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                ProductMatchRule(**values).full_clean()

    def test_bundle_rules_support_exact_and_prefix_and_deactivation(self):
        self.product.name = "Пакування Особливий сорт"
        self.assertEqual(assess_product_post(self.product)[0], self.post)
        rule = ProductMatchRule.objects.create(word="пакув", purpose=ProductMatchRule.Purpose.BUNDLE)
        self.assertEqual(assess_product_post(self.product)[0], self.post)
        rule.prefix = True
        rule.save()
        self.assertIsNone(assess_product_post(self.product)[0])
        rule.active = False
        rule.save()
        self.assertEqual(assess_product_post(self.product)[0], self.post)

    def test_empty_dictionary_has_no_hidden_bundle_words(self):
        self.product.name = "Комплект Особливий сорт"
        self.assertEqual(assess_product_post(self.product)[0], self.post)
        self.product.name = "Особливий сорт + інший"
        self.assertIsNone(assess_product_post(self.product)[0])


class ProductMatchingAdminControlsTests(TestCase):
    def setUp(self):
        from core.companies.admin import ProductAdmin
        from core.companies.models import ProductMatchAlias

        self.alias_model = ProductMatchAlias
        self.category = CategoryFactory()
        self.other_category = CategoryFactory()
        self.post = PostFactory(rubric=self.category, title="Ренет Симиренко", status=True)
        self.company = Company.objects.create(name="Test", website="https://example.com", location=LocationFactory())
        self.product = Product.objects.create(
            name="Apple Semerenko container", category=self.category, company=self.company, price="125.00"
        )
        self.user = UserFactory(is_staff=True, is_superuser=True)
        self.model_admin = ProductAdmin(Product, admin.site)

    def action(self, data=None):
        request = RequestFactory().post("/", data or {})
        request.user = self.user
        with patch.object(self.model_admin, "message_user"):
            return self.model_admin.reassess_matches(request, Product.objects.filter(pk=self.product.pk))

    def test_alias_whole_phrase_activation_and_category(self):
        alias = self.alias_model.objects.create(name="  SEMERENKO ", post=self.post)
        self.assertEqual(alias.name, "semerenko")
        self.assertEqual(assess_product_post(self.product)[0], self.post)
        self.product.name = "Apple xSemerenko"
        self.assertIsNone(assess_product_post(self.product)[0])
        self.product.name = "Apple Semerenko container"
        self.product.category = self.other_category
        self.assertIsNone(assess_product_post(self.product)[0])
        self.product.category = self.category
        alias.active = False
        alias.save()
        self.assertIsNone(assess_product_post(self.product)[0])
        alias.active = True
        alias.save()
        self.post.status = False
        self.post.save()
        self.assertIsNone(assess_product_post(self.product)[0])

    def test_alias_ambiguity_and_normalized_duplicates(self):
        self.alias_model.objects.create(name="Semerenko", post=self.post)
        with self.assertRaises(ValidationError):
            self.alias_model(name="SEMERENKO", post=self.post).full_clean()
        other = PostFactory(rubric=self.category, title="Інший сорт", status=True)
        self.alias_model.objects.create(name="Semerenko", post=other)
        self.assertIsNone(assess_product_post(self.product)[0])

    def test_scoped_rules_and_global_uniqueness(self):
        ProductMatchRule.objects.all().delete()
        self.product.name = "Ренет товар"
        self.assertEqual(assess_product_post(self.product)[0], self.post)
        ProductMatchRule.objects.create(word="ренет", category=self.other_category)
        self.assertEqual(assess_product_post(self.product)[0], self.post)
        ProductMatchRule.objects.create(word="ренет", category=self.category)
        self.assertIsNone(assess_product_post(self.product)[0])
        with self.assertRaises(ValidationError):
            ProductMatchRule(word="РЕНЕТ", category=self.category).full_clean()
        ProductMatchRule.objects.create(word="ренет")
        with self.assertRaises(ValidationError):
            ProductMatchRule(word="РЕНЕТ").full_clean()

    def test_preview_and_apply_audited_without_price_or_confirmation_changes(self):
        from django.contrib.admin.models import LogEntry

        self.alias_model.objects.create(name="Semerenko", post=self.post)
        price_time = self.product.price_updated_at
        response = self.action()
        self.product.refresh_from_db()
        self.assertIsNone(self.product.post_id)
        self.assertEqual(response.context_data["rows"][0]["post_id"], self.post.pk)
        # Render the real admin template as well as checking its projection.
        self.assertIn("Застосувати зміни", response.render().content.decode())
        self.assertIsNone(self.action({"apply_matching": "1", "preview_token": response.context_data["preview_token"]}))
        self.product.refresh_from_db()
        self.assertEqual(self.product.post_id, self.post.pk)
        self.assertEqual(self.product.match_status, Product.MatchStatus.REVIEW)
        self.assertEqual(self.product.price_updated_at, price_time)
        self.assertEqual(self.product.price, Decimal("125.00"))
        self.assertEqual(LogEntry.objects.filter(user=self.user, object_id=str(self.product.pk)).count(), 1)

    def test_changed_rules_and_forged_preview_do_not_apply(self):
        alias = self.alias_model.objects.create(name="Semerenko", post=self.post)
        token = self.action().context_data["preview_token"]
        alias.active = False
        alias.save()
        self.assertIsNotNone(self.action({"apply_matching": "1", "preview_token": token}))
        self.assertIsNotNone(self.action({"apply_matching": "1", "preview_token": "forged"}))
        self.product.refresh_from_db()
        self.assertIsNone(self.product.post_id)

    def test_new_manual_confirmation_protects_against_stale_preview(self):
        self.alias_model.objects.create(name="Semerenko", post=self.post)
        token = self.action().context_data["preview_token"]
        Product.objects.filter(pk=self.product.pk).update(match_status=Product.MatchStatus.CONFIRMED)
        response = self.action({"apply_matching": "1", "preview_token": token})
        self.assertTrue(response.context_data["rows"][0]["protected"])
        self.product.refresh_from_db()
        self.assertIsNone(self.product.post_id)
        self.assertEqual(self.product.match_status, Product.MatchStatus.CONFIRMED)

    def test_change_permission_required(self):
        from django.core.exceptions import PermissionDenied

        self.user.is_superuser = False
        self.user.save()
        with self.assertRaises(PermissionDenied):
            self.action()

    def test_admin_action_roundtrip(self):
        self.alias_model.objects.create(name="Semerenko", post=self.post)
        self.client.force_login(self.user)
        url = reverse("admin:companies_product_changelist")
        data = {"action": "reassess_matches", "_selected_action": str(self.product.pk)}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        data.update(apply_matching="1", preview_token=response.context_data["preview_token"])
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        self.product.refresh_from_db()
        self.assertEqual(self.product.post_id, self.post.pk)

    def test_preview_is_bound_to_user_and_expires(self):
        self.alias_model.objects.create(name="Semerenko", post=self.post)
        token = self.action().context_data["preview_token"]
        self.user = UserFactory(is_staff=True, is_superuser=True)
        self.assertIsNotNone(self.action({"apply_matching": "1", "preview_token": token}))
        with patch("django.core.signing.time.time", return_value=1000):
            expired = self.action().context_data["preview_token"]
        self.assertIsNotNone(self.action({"apply_matching": "1", "preview_token": expired}))
        self.product.refresh_from_db()
        self.assertIsNone(self.product.post_id)

    def test_reassessment_can_clear_old_wrong_link(self):
        Product.objects.filter(pk=self.product.pk).update(post=self.post, match_status=Product.MatchStatus.REVIEW)
        token = self.action().context_data["preview_token"]
        self.action({"apply_matching": "1", "preview_token": token})
        self.product.refresh_from_db()
        self.assertIsNone(self.product.post_id)
        self.assertEqual(self.product.match_status, Product.MatchStatus.REVIEW)
