from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from lxml import html

from core.classifier.models import Category
from core.posts.models import Post
from core.utils.tests.factories import CategoryFactory, LocationFactory, PostFactory

from .market import market_offers
from .market_views import MarketListView
from .models import Company, MarketPage, Product
from .views import CompanyListView


@override_settings(HOST="https://agromega.in.ua", PRODUCT_PRICE_FRESH_DAYS=30)
class MarketTests(TestCase):
    def setUp(self):
        self.category = CategoryFactory(
            value="Сорти яблунь", slug="apple-varieties", is_active=True, parent=CategoryFactory()
        )
        self.post = PostFactory(rubric=self.category, title="Гала", status=True)
        self.company = Company.objects.create(
            name="Shop", website="https://example.com", location=LocationFactory(), active=True
        )
        self.offer = Product.objects.create(
            name="Саджанець Гала",
            company=self.company,
            category=self.category,
            post=self.post,
            price=100,
            currency="UAH",
            link="https://example.com/gala",
        )

    @override_settings(SITE_ID=1)
    def test_market_and_companies_share_a_header_and_link_tabs(self):
        MarketPage.objects.create(heading="Спільна шапка")
        for prefix, labels in (
            ("", ["Товари", "Компанії"]),
            ("/en", ["Products", "Companies"]),
            ("/es", ["Productos", "Empresas"]),
        ):
            products_url = f"{prefix}/agromarket/"
            companies_url = f"{prefix}/companies/"
            tab_urls = [products_url, companies_url]
            for url in tab_urls:
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    page = html.fromstring(response.content)
                    self.assertEqual(
                        page.xpath('normalize-space(//header[@class="am-market__hero"]//h1)'), "Спільна шапка"
                    )
                    tabs = page.xpath('//nav[@class="site-segmented-control"]/a')
                    self.assertEqual([link.get("href") for link in tabs], tab_urls)
                    self.assertEqual([link.text_content().strip() for link in tabs], labels)
                    self.assertEqual([link.get("href") for link in tabs if link.get("aria-current") == "page"], [url])
                    self.assertEqual([link.get("href") for link in tabs if "is-active" in link.classes], [url])
                    if url == companies_url:
                        self.assertEqual(page.xpath('normalize-space(//h2[@id="market-companies-title"])'), labels[1])

    def test_market_category_companies_tab_preserves_category_filter(self):
        response = self.client.get(f"/agromarket/category/{self.category.slug}/")
        page = html.fromstring(response.content)
        companies_url = page.xpath('//nav[@class="site-segmented-control"]/a[2]/@href')[0]
        self.assertEqual(companies_url, f"/companies/?category={self.category.slug}")
        directory = self.client.get(companies_url)
        self.assertEqual(list(directory.context["companies"]), [self.company])

    def test_list_category_detail_and_separate_currency_aggregation(self):
        Product.objects.create(
            name="Гала контейнер",
            company=self.company,
            category=self.category,
            post=self.post,
            price=200,
            currency="UAH",
        )
        Product.objects.create(
            name="Гала USD", company=self.company, category=self.category, post=self.post, price=10, currency="USD"
        )
        response = self.client.get(reverse("market:list"))
        self.assertEqual(response.status_code, 200)
        variety = response.context["varieties"][0]
        self.assertEqual(variety.market_offer_count, 3)
        self.assertEqual(variety.market_seller_count, 1)
        self.assertEqual(
            [(p["min"], p["max"]) for p in variety.market_prices],
            [(Decimal(100), Decimal(200)), (Decimal(10), Decimal(10))],
        )
        self.assertContains(response, f'value="{self.category.slug}"')
        self.assertEqual(self.client.get(reverse("market:category", args=[self.category.slug])).status_code, 200)
        detail = self.client.get(reverse("market:variety", args=[self.post.pk]))
        self.assertContains(detail, "https://example.com/gala")
        self.assertContains(detail, self.post.get_absolute_url())

    def test_ineligible_offers_are_excluded_everywhere(self):
        original = {
            "active": True,
            "price": 100,
            "price_updated_at": timezone.now(),
            "post_id": self.post.pk,
            "category_id": self.category.pk,
        }
        other = CategoryFactory()
        for changes in (
            {"active": False},
            {"price_updated_at": timezone.now() - timedelta(days=31)},
            {"price": 0},
            {"post_id": None},
            {"category_id": other.pk},
        ):
            with self.subTest(changes=changes):
                Product.objects.filter(pk=self.offer.pk).update(**(original | changes))
                self.assertFalse(market_offers().exists())
                response = self.client.get(reverse("market:list"))
                self.assertEqual(response.context["paginator"].count, 0)
                self.assertContains(response, "noindex,follow")
                self.assertEqual(self.client.get(reverse("market:variety", args=[self.post.pk])).status_code, 404)
        Product.objects.filter(pk=self.offer.pk).update(**original)
        for model, pk, field in (
            (Company, self.company.pk, "active"),
            (Post, self.post.pk, "status"),
            (Category, self.category.pk, "is_active"),
        ):
            model.objects.filter(pk=pk).update(**{field: False})
            self.assertFalse(market_offers().exists())
            model.objects.filter(pk=pk).update(**{field: True})

    def test_seo_configuration_canonical_and_empty_category(self):
        MarketPage.objects.create(
            category=self.category,
            label="Яблуні",
            title="Купити саджанці яблуні",
            heading="Саджанці яблуні",
            description="Порівняння цін",
            text="Текст для покупців",
        )
        url = reverse("market:category", args=[self.category.slug])
        response = self.client.get(url)
        for text in (
            "Купити саджанці яблуні",
            "Саджанці яблуні",
            "Порівняння цін",
            "Текст для покупців",
            "https://agromega.in.ua" + url,
        ):
            self.assertContains(response, text)
        self.assertContains(self.client.get(url + "?page=1"), "noindex,follow")
        self.assertEqual(self.client.get(reverse("market:category", args=["missing"])).status_code, 404)
        empty = CategoryFactory(is_active=True)
        self.assertContains(self.client.get(reverse("market:category", args=[empty.slug])), "noindex,follow")

    def test_sitemap_only_contains_available_varieties(self):
        response = self.client.get(reverse("market:sitemap"))
        self.assertContains(response, reverse("market:variety", args=[self.post.pk]))
        Product.objects.filter(pk=self.offer.pk).update(active=False)
        self.assertNotContains(
            self.client.get(reverse("market:sitemap")), reverse("market:variety", args=[self.post.pk])
        )

    def test_legacy_company_routes_and_filters(self):
        response = self.client.get(
            reverse("companies:list"), {"category": self.category.slug, "region": self.company.location.region.slug}
        )
        self.assertContains(response, self.company.name)
        self.assertContains(response, reverse("market:list"))
        self.assertEqual(self.client.get(self.company.get_absolute_url()).status_code, 200)
        self.assertNotContains(self.client.get(reverse("companies:list"), {"category": "missing"}), self.company.name)

    def test_price_range_offer(self):
        Product.objects.filter(pk=self.offer.pk).update(price=None, min_price=100, max_price=250)
        response = self.client.get(reverse("market:list"))
        self.assertEqual(response.context["varieties"][0].market_prices[0]["max"], Decimal(250))

    def test_category_range_includes_varieties_hidden_by_search(self):
        other = PostFactory(rubric=self.category, title="Флоріна", status=True)
        Product.objects.create(name="Флоріна", company=self.company, category=self.category, post=other, price=220)
        url = reverse("market:category", args=[self.category.slug])
        response = self.client.get(url, {"q": "Гала", "sort": "price"})
        self.assertEqual([post.pk for post in response.context["varieties"]], [self.post.pk])
        group = response.context["market_ranges"][0]
        self.assertEqual((group["min"], group["max"], group["offer_count"]), (100, 220, 2))

    def test_picker_options_and_variety_redirect_use_catalog_identity(self):
        response = self.client.get(reverse("market:variety-options"), {"category": self.category.slug})
        self.assertEqual(response.json(), {"varieties": [{"id": self.post.pk, "title": self.post.title}]})
        params = {"category": self.category.slug, "variety": self.post.pk}
        response = self.client.get(reverse("market:list"), params)
        self.assertRedirects(response, reverse("market:variety", args=[self.post.pk]))
        params["category"] = CategoryFactory().slug
        self.assertEqual(self.client.get(reverse("market:list"), params).status_code, 404)

    def test_market_pagination_and_root_seo(self):
        other = PostFactory(rubric=self.category, title="Флоріна", status=True)
        Product.objects.create(name="Флоріна", company=self.company, category=self.category, post=other, price=120)
        MarketPage.objects.create(heading="Каталог пропозицій", title="Агромаркет AgroMega")
        with patch.object(MarketListView, "paginate_by", 1):
            response = self.client.get(reverse("market:list"))
            self.assertContains(response, "Каталог пропозицій")
            self.assertContains(response, "?page=2")
            second = self.client.get(reverse("market:list"), {"page": 2})
            self.assertEqual(second.status_code, 200)
            self.assertContains(second, '<meta name="robots" content="index,follow">', html=True)
            self.assertEqual(
                html.fromstring(second.content).xpath('//link[@rel="canonical"]/@href'),
                ["https://agromega.in.ua/agromarket/?page=2"],
            )
            self.assertEqual(second.context["varieties"][0].pk, other.pk)

    def test_market_root_seo_title_prefers_title_then_heading_then_default(self):
        page = MarketPage.objects.create(label="Окрема назва навігації")
        for heading, title, expected in (
            ("", "", "Агромаркет — ціни та порівняння | AgroMega"),
            ("Каталог пропозицій", "", "Каталог пропозицій — ціни та порівняння | AgroMega"),
            ("Каталог пропозицій", "Агромаркет AgroMega", "Агромаркет AgroMega"),
        ):
            with self.subTest(heading=heading, title=title):
                page.heading = heading
                page.title = title
                page.save(update_fields=["heading", "title"])
                response = self.client.get("/agromarket/")
                self.assertContains(response, f"<title>{expected}</title>", html=True)

    def test_region_filters_prices_counts_and_detail_offers(self):
        other_company = Company.objects.create(
            name="Other region shop", website="https://example.org", location=LocationFactory(), active=True
        )
        other = Product.objects.create(
            name="Other region offer", company=other_company, category=self.category, post=self.post, price=250
        )
        region = str(self.company.location.region_id)
        response = self.client.get(reverse("market:list"), {"region": region})
        variety = response.context["varieties"][0]
        self.assertEqual(variety.market_offer_count, 1)
        self.assertEqual(variety.market_prices[0]["max"], Decimal(100))
        self.assertContains(response, "noindex,follow")
        self.assertContains(response, "?region=" + region)
        self.assertNotContains(response, "site-list-card__image")
        detail = self.client.get(reverse("market:variety", args=[self.post.pk]), {"region": region})
        self.assertContains(detail, self.offer.name)
        self.assertNotContains(detail, other.name)
        self.assertEqual(self.client.get(reverse("market:list"), {"region": "missing-region"}).status_code, 404)

    def test_category_select_redirect_preserves_region_and_resets_page(self):
        region = str(self.company.location.region_id)
        response = self.client.get(
            reverse("market:list"), {"category": self.category.slug, "region": region, "page": 3}
        )
        self.assertRedirects(response, reverse("market:category", args=[self.category.slug]) + "?region=" + region)
        cleared = self.client.get(reverse("market:list"), {"category": "", "region": ""})
        self.assertRedirects(cleared, reverse("market:list"))

    def test_category_and_variety_links_round_trip_with_optional_region(self):
        category = reverse("market:category", args=[self.category.slug])
        variety = reverse("market:variety", args=[self.post.pk])
        region = str(self.company.location.region_id)
        for filter_data in ({}, {"region": region}):
            with self.subTest(filters=filter_data):
                suffix = f"?region={region}" if filter_data else ""
                selection = self.client.get(reverse("market:list"), {"category": self.category.slug, **filter_data})
                self.assertRedirects(selection, category + suffix)
                listing = self.client.get(selection.url)
                self.assertContains(listing, f'href="{variety}{suffix}"', count=2)
                self.assertNotContains(listing, f'href="{variety}?"')
                detail = self.client.get(variety + suffix)
                self.assertContains(detail, f'href="{category}{suffix}">← Усі сорти')
                self.assertNotContains(detail, f'href="{category}?"')
                self.assertEqual(detail.context["selected_region"], filter_data.get("region", ""))
                self.assertContains(self.client.get(category + suffix), self.post.title)

    @patch.object(MarketListView, "paginate_by", 1)
    def test_potato_market_category_canonicals_only_for_unfiltered_pages(self):
        potato = CategoryFactory(value="Сорти картоплі", slug="kartoplia-sorty", is_active=True)
        posts = [PostFactory(rubric=potato, title=f"Potato {number}", status=True) for number in range(3)]
        for post in posts:
            Product.objects.create(name=post.title, company=self.company, category=potato, post=post, price=200)
        category = "/agromarket/category/kartoplia-sorty/"
        for number, post in enumerate(posts, start=1):
            with self.subTest(page=number):
                target = category if number == 1 else f"{category}?page={number}"
                response = self.client.get(target)
                self.assertEqual([item.pk for item in response.context["varieties"]], [post.pk])
                self.assertEqual(
                    html.fromstring(response.content).xpath('//link[@rel="canonical"]/@href'),
                    ["https://agromega.in.ua" + target],
                )
                self.assertContains(response, '<meta name="robots" content="index,follow">', html=True)
        filtered = self.client.get(category, {"region": self.company.location.region_id, "page": 2})
        self.assertContains(filtered, f'<link rel="canonical" href="https://agromega.in.ua{category}">', html=True)
        self.assertContains(filtered, '<meta name="robots" content="noindex,follow">', html=True)
        self.assertEqual(self.client.get(category, {"page": 4}).status_code, 404)

    @patch.object(CompanyListView, "paginate_by", 1)
    def test_company_list_canonicals_for_first_second_and_last_page(self):
        companies = [
            Company.objects.create(name=f"Company {number}", active=True, location=self.company.location)
            for number in range(2)
        ] + [self.company]
        url = reverse("companies:list")
        for number, company in enumerate(companies, start=1):
            with self.subTest(page=number):
                target = url if number == 1 else f"{url}?page={number}"
                response = self.client.get(target)
                self.assertEqual(list(response.context["companies"]), [company])
                self.assertEqual(
                    html.fromstring(response.content).xpath('//link[@rel="canonical"]/@href'),
                    ["https://agromega.in.ua" + target],
                )

    def test_publication_link_uses_catalog_identity_and_escapes_title(self):
        from django.template.loader import render_to_string

        from .market import publication_market_context

        for title in ("Мікадо (Mikado)", "Гала", '<script>"Довга назва"</script>'):
            with self.subTest(title=title):
                self.post.title = title
                self.post.meta_title = "SEO heading must not supply the market name"
                with self.assertNumQueries(1):
                    context = publication_market_context(self.post)
                self.assertTrue(context["can_show"])
                self.assertTrue(context["replace_related_products"])
                self.assertEqual(context["entity_name"], title)
                self.assertEqual(context["market_url"], reverse("market:variety", args=[self.post.pk]))
                html = render_to_string("companies/publication_market_link.html", context)
                self.assertIn(context["market_url"], html)
                self.assertNotIn("<script>", html)
                self.assertNotIn(self.post.meta_title, html)
                self.assertNotIn("nofollow", html)
                self.assertNotIn("target=", html)

    def test_publication_link_rechecks_offer_changes_without_cache(self):
        from django.template.loader import render_to_string

        from .market import publication_market_context

        original = dict(
            active=True, price=100, price_updated_at=timezone.now(), post_id=self.post.pk, category_id=self.category.pk
        )
        other = PostFactory(rubric=self.category)
        for change in (
            {"active": False},
            {"price": 0},
            {"price_updated_at": timezone.now() - timedelta(days=31)},
            {"post_id": None},
            {"post_id": other.pk},
            {"category_id": CategoryFactory().pk},
        ):
            with self.subTest(change=change):
                Product.objects.filter(pk=self.offer.pk).update(**(original | change))
                context = publication_market_context(self.post, registry_variety_exists=True)
                self.assertFalse(context["can_show"])
                self.assertTrue(context["replace_related_products"])
                self.assertEqual(render_to_string("companies/publication_market_link.html", context).strip(), "")
        Product.objects.filter(pk=self.offer.pk).update(**original)
        self.assertTrue(publication_market_context(self.post)["can_show"])
        for model, pk, field in (
            (Company, self.company.pk, "active"),
            (Post, self.post.pk, "status"),
            (Category, self.category.pk, "is_active"),
        ):
            model.objects.filter(pk=pk).update(**{field: False})
            self.assertFalse(publication_market_context(self.post)["can_show"])
            model.objects.filter(pk=pk).update(**{field: True})

    def test_non_market_publication_keeps_legacy_related_products(self):
        from .market import publication_market_context

        Product.objects.filter(pk=self.offer.pk).update(category=CategoryFactory())
        context = publication_market_context(self.post)
        self.assertFalse(context["can_show"])
        self.assertFalse(context["replace_related_products"])

    def test_post_view_places_market_and_actions_once_before_comments(self):
        from django.template import Context, Template
        from django.test import RequestFactory

        from core.posts.views import PostDetail

        view = PostDetail()
        view.request = RequestFactory().get(self.post.get_absolute_url())
        view.object = self.post
        view.kwargs = {}
        context = view.get_context_data()
        html = Template(
            '{% include "companies/publication_market_link.html" with entity_name=publication_market.entity_name market_url=publication_market.market_url can_show=publication_market.can_show only %}{% include "posts/publication_actions.html" %}'
        ).render(Context(context))
        self.assertEqual(html.count("data-publication-actions"), 1)
        self.assertEqual(html.count("data-market-link"), 1)
        self.assertIn(reverse("api-post-useful"), html)
        self.assertNotIn("Пов'язані товари", html)
        self.assertLess(html.index("data-market-link"), html.index("data-publication-actions"))
        response = self.client.get(self.post.get_absolute_url())
        self.assertContains(response, "data-market-link", count=1)
        self.assertContains(response, "data-publication-actions", count=1)
        self.assertNotContains(response, "Пов'язані товари")
        page = response.content.decode()
        self.assertLess(page.index("data-publication-actions"), page.index(">Коментарі</h2>"))
