import os
from datetime import timedelta
from http import HTTPStatus
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from lxml import html
from PIL import Image

from core.adverts.models import Advert, AdvertImage, get_advert_max_photos
from core.adverts.views import AdvertListView
from core.utils.tests.factories import CategoryFactory, LocationFactory, UserFactory
from core.utils.tests.utils import make_image


def make_named_image(name):
    image = make_image()
    image.name = name
    return image


def assert_safe_advert_image_name(test_case, image_name):
    basename = os.path.basename(image_name)

    test_case.assertRegex(basename, r"^advert-[0-9a-f]{32}\.jpg$")
    test_case.assertEqual(image_name, f"adverts/images/{basename}")


class TestAdvertFormView(TestCase):
    def test_not_authenticated_form(self):
        response = self.client.get("/adverts/create/")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertTemplateUsed(response, "adverts/form.html")
        self.assertContains(response, 'name="photos"', count=get_advert_max_photos())
        self.assertContains(response, "multiple")
        self.assertContains(response, 'class="visually-hidden advert-photo-input"')
        self.assertContains(response, 'class="advert-photo-slot-button"', count=get_advert_max_photos())
        self.assertContains(response, 'for="id_photos"')
        self.assertContains(response, 'class="advert-photo-slot-text">Додати', count=get_advert_max_photos())
        self.assertContains(response, "site-login-prompt")
        self.assertContains(response, "/login/?next=/adverts/create/")
        self.assertContains(response, '<meta name="robots" content="noindex,follow">', html=True)

    def test_authenticated(self):
        user = UserFactory()
        self.client.force_login(user)
        response = self.client.get("/adverts/create/")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertTemplateUsed(response, "adverts/form.html")
        self.assertNotContains(response, "Маєте акаунт?")

    def test_not_authenticated_post(self):
        response = self.client.post(
            "/adverts/create/", data={"title": "test", "description": "test", "price": 100, "contact": "test"}
        )
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, "/adverts/")
        # test that advert was created
        self.assertEqual(Advert.objects.count(), 1)
        self.assertEqual(AdvertImage.objects.count(), 0)

    def test_post_with_multiple_photos(self):
        response = self.client.post(
            "/adverts/create/",
            data={
                "title": "test",
                "description": "test",
                "price": 100,
                "photos": [make_named_image("first.jpg"), make_named_image("second.jpg")],
                "contact": "test",
            },
        )
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        advert = Advert.objects.get()
        self.assertEqual(advert.photos.count(), 2)

    def test_main_image_uses_safe_unique_name_after_upload(self):
        advert = Advert.objects.create(
            title="test",
            description="test",
            price=100,
            contact="test",
            image=make_named_image("Привіт bad name <script>.png"),
        )

        assert_safe_advert_image_name(self, advert.image.name)
        self.assertNotIn("Привіт", advert.image.name)
        with Image.open(advert.image.path) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertGreater(image.size[0], 0)

    def test_extra_photo_uses_safe_unique_name_after_upload(self):
        advert = Advert.objects.create(title="test", description="test", price=100, contact="test")
        photo = AdvertImage.objects.create(advert=advert, image=make_named_image("Привіт bad name <script>.png"))

        assert_safe_advert_image_name(self, photo.image.name)
        self.assertNotIn("Привіт", photo.image.name)
        with Image.open(photo.image.path) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertGreater(image.size[0], 0)

    @override_settings(ADVERT_IMAGE_WIDTH=1200)
    def test_large_photo_is_prepared_for_detail_gallery(self):
        advert = Advert.objects.create(
            title="large",
            description="test",
            price=100,
            contact="test",
            image=make_image({"width": 1600, "height": 1000}),
        )

        with Image.open(advert.image.path) as image:
            self.assertEqual(image.size, (1200, 750))

    def test_post_limits_photo_count(self):
        photos = [make_named_image(f"test-{index}.jpg") for index in range(get_advert_max_photos() + 1)]
        response = self.client.post(
            "/adverts/create/",
            data={"title": "test", "description": "test", "price": 100, "photos": photos, "contact": "test"},
        )
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertFormError(
            response.context["form"],
            "photos",
            f"Можна додати не більше {get_advert_max_photos()} фото. Зараз доступно: {get_advert_max_photos()}.",
        )
        self.assertEqual(Advert.objects.count(), 0)

    def test_authenticated_post(self):
        user = UserFactory()
        self.client.force_login(user)
        response = self.client.post(
            "/adverts/create/", data={"title": "test", "description": "test", "price": 100, "contact": "test"}
        )
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, "/adverts/")
        # test that advert was created
        self.assertEqual(Advert.objects.filter(user_id=user.pk).count(), 1)

    def test_list_uses_design_system_placeholder_without_photo(self):
        advert = Advert.objects.create(title="Довга" * 60, description="test", price=100, contact="test")
        response = self.client.get("/adverts/")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        document = html.fromstring(response.content)
        card = document.xpath(f'//article[@aria-labelledby="advert-title-{advert.pk}"]')[0]
        self.assertTrue({"ag-card", "ag-content-card"}.issubset(card.classes))
        self.assertEqual(card.xpath("normalize-space(.//h2)"), advert.title)
        self.assertEqual(card.xpath('.//span[@class="ag-media__fallback"]/text()'), ["Без фото"])
        self.assertFalse(card.xpath(".//img"))
        self.assertEqual(card.xpath(".//a/@href"), [advert.get_absolute_url()] * 2)
        self.assertTrue(card.xpath('.//p[@class="ag-content-card__price"]'))

    def test_homepage_handles_advert_without_photo(self):
        Advert.objects.create(title="test", description="test", price=100, contact="test")
        response = self.client.get("/")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "test")

    @override_settings(USE_IMGPROXY=False)
    def test_list_uses_original_advert_image_when_imgproxy_disabled(self):
        advert = Advert.objects.create(
            title="test",
            description="test",
            price=100,
            contact="test",
            image=make_named_image("test.jpg"),
        )

        response = self.client.get("/adverts/")

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, 'src="/media/adverts/images/')
        self.assertNotContains(response, "/imgproxy/")
        card = html.fromstring(response.content).xpath(f'//article[@aria-labelledby="advert-title-{advert.pk}"]')[0]
        self.assertEqual(card.xpath('.//div[@class="ag-media"]/img[@data-ag-image]/@alt'), [advert.title])
        self.assertEqual(card.xpath('.//span[@class="ag-media__fallback"]/@aria-hidden'), ["true"])
        self.assertEqual(card.xpath(".//a/@href"), [advert.get_absolute_url()] * 3)

    @override_settings(
        USE_IMGPROXY=True,
        IMGPROXY_KEY="0000000000000000000000000000000000000000000000000000000000000000",
        IMGPROXY_SALT="0000000000000000000000000000000000000000000000000000000000000000",
        IMGPROXY_BASE_URL="/imgproxy",
    )
    def test_list_uses_imgproxy_for_advert_image_when_enabled(self):
        Advert.objects.create(
            title="test",
            description="test",
            price=100,
            contact="test",
            image=make_named_image("test.jpg"),
        )

        response = self.client.get("/adverts/")

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, 'src="/imgproxy/')

    @override_settings(USE_IMGPROXY=False)
    def test_detail_renders_grouped_gallery_without_raw_image_navigation(self):
        advert = Advert.objects.create(
            title="test",
            description="<p>description</p>",
            price=100,
            contact="test",
            image=make_named_image("test.jpg"),
        )
        AdvertImage.objects.create(advert=advert, image=make_named_image("extra.jpg"))

        response = self.client.get(advert.get_absolute_url())

        self.assertEqual(response.status_code, HTTPStatus.OK)
        document = html.fromstring(response.content)
        (gallery_trigger,) = document.xpath(f'//a[@data-advert-gallery-main="{advert.id}"]')
        self.assertIn("js-smartPhoto", gallery_trigger.classes)
        self.assertNotEqual(gallery_trigger.get("tabindex"), "-1")
        self.assertEqual(
            gallery_trigger.xpath('./div[contains(@class, "ag-media")]/img[@data-ag-image]/@alt'), [advert.title]
        )
        self.assertEqual(gallery_trigger.xpath('.//span[@class="ag-media__fallback"]/@aria-hidden'), ["true"])
        self.assertContains(response, 'class="advert-detail__lightbox-items" aria-hidden="true" hidden')
        self.assertContains(response, f'data-group="advert-{advert.id}"', count=2)
        self.assertNotContains(response, "2 фото")
        self.assertNotContains(response, 'class="advert-detail__thumb js-smartPhoto"')
        self.assertNotContains(response, 'target="_blank" rel="noopener"')

    @override_settings(USE_IMGPROXY=False)
    def test_detail_uses_system_sections_and_missing_photo_fallback(self):
        advert = Advert.objects.create(
            title="Довга" * 20,
            description="<p>Опис пропозиції</p>",
            price=100,
            author="Автор оголошення",
            contact="Контакт продавця",
            location=LocationFactory(value="Місце пропозиції"),
        )
        response = self.client.get(advert.get_absolute_url())
        self.assertEqual(response.status_code, HTTPStatus.OK)
        document = html.fromstring(response.content)
        self.assertEqual(document.xpath('//h1[contains(@class,"ag-title")]/text()'), [advert.title])
        self.assertTrue(document.xpath('//p[contains(@class,"ag-content-card__price")]'))
        self.assertContains(response, "Статус оголошення: Активне")
        self.assertTrue(document.xpath('//p[contains(@class,"ag-notice")]'))
        (contacts,) = document.xpath('//section[@aria-labelledby="advert-contacts"]')
        self.assertIn("ag-section", contacts.classes)
        self.assertEqual(contacts.xpath('.//span[@class="ag-media__fallback"]/text()'), ["Без фото"])
        self.assertEqual(
            [value.strip() for value in contacts.xpath('.//dd[contains(@class,"ag-data__value")]/text()')],
            [advert.author, advert.contact, str(advert.location)],
        )
        self.assertFalse(contacts.xpath(".//a[@data-advert-gallery-main]"))
        self.assertTrue(document.xpath('//a[contains(@class,"ag-btn")][@target="Share-in-facebook"]'))
        self.assertContains(response, "Опис пропозиції")

    @override_settings(USE_IMGPROXY=False)
    def test_detail_broken_photo_url_keeps_accessible_gallery_trigger_and_fallback(self):
        advert = Advert.objects.create(title="Оголошення", description="test", contact="test")
        # A legacy image reference can outlive its storage object.
        Advert.objects.filter(pk=advert.pk).update(image="adverts/images/missing.jpg")
        response = self.client.get(advert.get_absolute_url())
        self.assertEqual(response.status_code, HTTPStatus.OK)
        document = html.fromstring(response.content)
        (trigger,) = document.xpath("//a[@data-advert-gallery-main]")
        self.assertEqual(trigger.get("data-group"), f"advert-{advert.pk}")
        self.assertEqual(trigger.xpath(".//img[@data-ag-image]/@alt"), [advert.title])
        self.assertEqual(trigger.xpath('.//span[@class="ag-media__fallback"]/text()'), ["Фото не завантажилося"])
        self.assertIn("missing.jpg", trigger.get("href"))

    def test_detail_increments_view_count(self):
        advert = Advert.objects.create(title="test", description="test", price=100, contact="test", views=3)

        response = self.client.get(advert.get_absolute_url())

        advert.refresh_from_db()
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(advert.views, 4)
        self.assertEqual(response.context["object"].views, 4)

    def test_photo_urls_keep_legacy_main_image_before_extra_photos(self):
        advert = Advert.objects.create(
            title="test",
            description="test",
            price=100,
            contact="test",
            image=make_named_image("legacy.jpg"),
        )
        extra = AdvertImage.objects.create(advert=advert, image=make_named_image("extra.jpg"))

        self.assertEqual(advert.primary_image_url, advert.image.url)
        self.assertEqual(advert.photo_urls, [advert.image.url, extra.image.url])


@override_settings(ADVERT_ACTIVE_DAYS=30, HOST="https://agromega.in.ua")
class PublicAdvertTests(TestCase):
    def create_advert(self, title, **kwargs):
        return Advert.objects.create(title=title, description="test", contact="test", **kwargs)

    def test_legacy_kury_redirect_applies_category_filter(self):
        poultry = CategoryFactory(slug="kury", is_active=True)
        advert = self.create_advert("Chicken advert", category=poultry)
        self.create_advert("Other advert", category=CategoryFactory())
        target = "/adverts/?category=kury"

        redirected = self.client.get("/adverts/kury/", follow=True)
        self.assertEqual(redirected.redirect_chain, [(target, 301)])
        for response in (redirected, self.client.get(target)):
            self.assertContains(response, advert.title)
            self.assertNotContains(response, "Other advert")
            self.assertEqual(response.context["selected_category"], poultry)

    def test_detail_and_active_listing_agree_at_expiry_and_manual_closure(self):
        now = timezone.now()
        advert = self.create_advert("Advert near expiry", updated=now - timedelta(days=30))
        closed = self.create_advert("Recently closed advert", updated=now)
        closed.deactivate()

        for timestamp, item, label, listed in (
            (now, advert, "Активне", True),
            (now + timedelta(microseconds=1), advert, "Строк дії минув", False),
            (now, closed, "Закрито", False),
        ):
            with self.subTest(status=label), patch("core.adverts.models.timezone.now", return_value=timestamp):
                response = self.client.get(item.get_absolute_url())
                self.assertContains(response, f"Статус оголошення: {label}")
                self.assertContains(response, "Оновлено:")
                self.assertEqual(Advert.active_objects.filter(pk=item.pk).exists(), listed)

    @patch.object(AdvertListView, "paginate_by", 1)
    def test_only_unfiltered_advert_pages_have_self_canonicals(self):
        category = CategoryFactory(slug="kury", is_active=True)
        adverts = [self.create_advert(f"Advert {number}", category=category) for number in range(3)]
        for number, advert in enumerate(reversed(adverts), start=1):
            with self.subTest(page=number):
                url = "/adverts/" if number == 1 else f"/adverts/?page={number}"
                response = self.client.get(url)
                self.assertEqual(list(response.context["object_list"]), [advert])
                self.assertEqual(
                    html.fromstring(response.content).xpath('//link[@rel="canonical"]/@href'),
                    ["https://agromega.in.ua" + url],
                )
        facet = self.client.get("/adverts/?category=kury&page=2")
        self.assertContains(facet, '<link rel="canonical" href="https://agromega.in.ua/adverts/">', html=True)
        self.assertContains(facet, '<meta name="robots" content="noindex,follow">', html=True)
        document = html.fromstring(facet.content)
        self.assertTrue(document.xpath('//details[contains(@class, "ag-disclosure")][@open]'))
        self.assertEqual(document.xpath('//select[@id="advert-category"]/@class'), ["ag-select"])
        self.assertEqual(document.xpath('//select[@id="advert-category"]/option[@selected]/@value'), [category.slug])
        self.assertEqual(
            document.xpath('//ul[@class="ag-pagination"]//a[@rel="prev"]/@href'), ["?category=kury&page=1"]
        )
        self.assertEqual(
            document.xpath('//ul[@class="ag-pagination"]//a[@rel="next"]/@href'), ["?category=kury&page=3"]
        )


@override_settings(
    HOST="https://agromega.in.ua",
    ADVERT_ACTIVE_DAYS=30,
    ADVERT_SITEMAP_RETENTION_DAYS=90,
)
class AdvertSitemapTests(TestCase):
    def create_advert(self, title, age_days, is_active=True):
        return Advert.objects.create(
            title=title,
            description="test",
            price=100,
            contact="test",
            updated=timezone.now() - timedelta(days=age_days),
            is_active=is_active,
        )

    def sitemap_locations(self):
        response = self.client.get("/sitemap-adverts.xml")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        return {url["loc"] for url in response.context["urls"]}

    def test_keeps_recently_expired_advert_during_retention_period(self):
        advert = self.create_advert("recently expired", age_days=60)

        self.assertIn(f"https://agromega.in.ua{advert.get_absolute_url()}", self.sitemap_locations())

    def test_excludes_advert_older_than_active_and_retention_periods(self):
        advert = self.create_advert("too old", age_days=121)

        self.assertNotIn(f"https://agromega.in.ua{advert.get_absolute_url()}", self.sitemap_locations())

    def test_excludes_manually_deactivated_advert_during_retention_period(self):
        advert = self.create_advert("deactivated", age_days=60, is_active=False)

        self.assertNotIn(f"https://agromega.in.ua{advert.get_absolute_url()}", self.sitemap_locations())

    @override_settings(HOST="https://agromega.in.ua/")
    def test_normalizes_trailing_slash_host(self):
        advert = self.create_advert("normalized URL", age_days=1)

        self.assertIn(f"https://agromega.in.ua{advert.get_absolute_url()}", self.sitemap_locations())


class ProfileAdvertTests(TestCase):
    def test_profile_list_uses_adverts_template(self):
        user = UserFactory()
        self.client.force_login(user)
        response = self.client.get("/profile/adverts")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertTemplateUsed(response, "adverts/profile/list.html")

    def test_profile_create_sets_logged_in_user(self):
        user = UserFactory()
        self.client.force_login(user)
        response = self.client.post(
            "/profile/adverts/create",
            data={
                "title": "test",
                "description": "test",
                "price": 100,
                "contact": "test",
            },
        )
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, "/profile/adverts")
        self.assertEqual(Advert.objects.filter(user=user).count(), 1)

    def test_profile_advert_update_date_requires_post(self):
        user = UserFactory()
        advert = Advert.objects.create(user=user, title="test", description="test", price=100, contact="test")
        self.client.force_login(user)

        response = self.client.get(f"/profile/adverts/{advert.pk}/update-date/")

        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED)

    def test_profile_advert_update_date_post_updates_advert(self):
        user = UserFactory()
        advert = Advert.objects.create(user=user, title="test", description="test", price=100, contact="test")
        original_updated = advert.updated
        self.client.force_login(user)

        response = self.client.post(f"/profile/adverts/{advert.pk}/update-date/")

        advert.refresh_from_db()
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, "/profile/adverts")
        self.assertGreater(advert.updated, original_updated)

    def test_profile_advert_delete_requires_post(self):
        user = UserFactory()
        advert = Advert.objects.create(user=user, title="test", description="test", price=100, contact="test")
        self.client.force_login(user)

        response = self.client.get(f"/profile/adverts/{advert.pk}/delete/")

        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED)
        self.assertTrue(Advert.objects.filter(pk=advert.pk).exists())

    def test_profile_advert_delete_post_removes_advert(self):
        user = UserFactory()
        advert = Advert.objects.create(user=user, title="test", description="test", price=100, contact="test")
        self.client.force_login(user)

        response = self.client.post(f"/profile/adverts/{advert.pk}/delete/")

        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, "/profile/adverts")
        self.assertFalse(Advert.objects.filter(pk=advert.pk).exists())

    def test_profile_advert_deactivate_requires_post(self):
        user = UserFactory()
        advert = Advert.objects.create(user=user, title="test", description="test", price=100, contact="test")
        self.client.force_login(user)

        response = self.client.get(f"/profile/adverts/{advert.pk}/deactivate/")

        advert.refresh_from_db()
        self.assertEqual(response.status_code, HTTPStatus.METHOD_NOT_ALLOWED)
        self.assertTrue(advert.is_active)

    def test_profile_advert_deactivate_post_deactivates_advert(self):
        user = UserFactory()
        advert = Advert.objects.create(user=user, title="test", description="test", price=100, contact="test")
        self.client.force_login(user)

        response = self.client.post(f"/profile/adverts/{advert.pk}/deactivate/")

        advert.refresh_from_db()
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, "/profile/adverts")
        self.assertFalse(advert.is_active)

    @override_settings(USE_IMGPROXY=False)
    def test_profile_update_uses_original_advert_image_when_imgproxy_disabled(self):
        user = UserFactory()
        advert = Advert.objects.create(
            user=user,
            title="test",
            description="test",
            price=100,
            contact="test",
            image=make_named_image("test.jpg"),
        )
        self.client.force_login(user)

        response = self.client.get(f"/profile/adverts/update/{advert.pk}")

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, 'src="/media/adverts/images/')
        self.assertContains(response, "advert-existing-photo")
        self.assertContains(response, "Вже додано 1 фото. Можна додати ще 4.")
        self.assertContains(response, 'name="photos"', count=get_advert_max_photos() - 1)
        self.assertNotContains(response, "/imgproxy/")
        self.assertNotContains(response, 'target="_blank" rel="noopener"')
