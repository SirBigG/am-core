from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from lxml import html

from core.planner.maps import farm_today
from core.planner.models import Farm, FarmRole, Membership, Plot, Zone


class PlannerMapOverlayTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("map-overlay-owner@example.test")
        cls.viewer = users.create_user("map-overlay-viewer@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Город")
        Membership.objects.create(farm=cls.farm, user=cls.viewer, role=FarmRole.VIEWER)
        cls.plot = Plot.objects.create(farm=cls.farm, name="Ділянка", width=12, height=12)
        cls.zone = Zone.objects.create(
            plot=cls.plot, name="Грядка", geometry={"shape": "rectangle", "points": [[0, 0], [9, 9]]}
        )

    def setUp(self):
        self.client.force_login(self.owner)
        self.day = farm_today(self.farm) - timedelta(days=2)
        self.url = reverse("planner:map", args=[self.farm.pk, self.plot.pk])

    def test_selected_zone_has_closed_settings_overlay_and_keyboard_browser(self):
        response = self.client.get(self.url, {"on": self.day.isoformat(), "zone": self.zone.pk})
        document = html.fromstring(response.content)
        settings = document.xpath('//details[@id="selected-zone"][@data-map-overlay]')[0]
        browser = document.xpath("//details[@data-map-browser][@data-map-overlay]")[0]
        self.assertNotIn("open", settings.attrib)
        self.assertNotIn("open", browser.attrib)
        self.assertEqual(settings.get("name"), browser.get("name"))
        self.assertEqual(settings.xpath("string(summary[@data-zone-open])").strip(), "Налаштування грядки")
        self.assertTrue(settings.xpath('section[@data-zone-panel-body][contains(@class, "planner-map-panel")]'))
        self.assertTrue(settings.xpath(".//button[@data-zone-close]"))
        self.assertTrue(browser.xpath('summary[contains(@class, "ag-btn")]'))
        link = browser.xpath(f'.//a[@data-planner-zone="{self.zone.pk}"]')[0]
        self.assertEqual(link.get("aria-current"), "true")
        self.assertEqual(link.get("href"), f"?on={self.day.isoformat()}&zone={self.zone.pk}#selected-zone")
        workspace = document.xpath('//*[contains(@class, "planner-map-workspace")]')[0]
        self.assertTrue(workspace.xpath('./div[contains(@class, "planner-map-stage")]//canvas'))
        self.assertFalse(workspace.xpath('./div[contains(@class, "planner-map-stage")]//*[@data-map-overlay]'))

    def test_settings_panel_preserves_permissions_and_context(self):
        selected = {"on": self.day.isoformat(), "zone": self.zone.pk}
        edit_url = reverse("planner:zone-edit", args=[self.farm.pk, self.plot.pk, self.zone.pk])
        archive_url = reverse("planner:zone-archive", args=[self.farm.pk, self.plot.pk, self.zone.pk])
        history_url = reverse("planner:history", args=[self.farm.pk])
        fact_url = reverse("planner:fact", args=[self.farm.pk])
        for user, can_edit in ((self.owner, True), (self.viewer, False)):
            with self.subTest(user=user.email):
                self.client.force_login(user)
                response = self.client.get(self.url, selected)
                document = html.fromstring(response.content)
                panel = document.xpath("//*[@data-zone-panel-body]")[0]
                links = panel.xpath(".//a/@href")
                self.assertIn(f"{history_url}?zone={self.zone.pk}", links)
                for link in (
                    f"{edit_url}?on={self.day.isoformat()}&zone={self.zone.pk}",
                    archive_url,
                    f"{fact_url}?plot={self.plot.pk}&zone={self.zone.pk}&on={self.day.isoformat()}",
                ):
                    self.assertEqual(link in links, can_edit)
                self.assertNotIn("open", panel.getparent().attrib)
