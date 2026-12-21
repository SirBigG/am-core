from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from lxml import html

from core.planner.models import Farm, FarmRole, Membership, Planting, Plot, WorkTask


class PlannerNavigationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.owner = users.objects.create_user("navigation-owner@example.test")
        cls.viewer = users.objects.create_user("navigation-viewer@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Господарство для перевірки меню")
        Membership.objects.create(farm=cls.farm, user=cls.viewer, role=FarmRole.VIEWER)
        cls.plot = Plot.objects.create(farm=cls.farm, name="Грядка", width=20, height=20)
        cls.planting = Planting.objects.create(farm=cls.farm, title="Морква", crop_name="Морква")
        cls.task = WorkTask.objects.create(farm=cls.farm, planting=cls.planting, title="Справи на ділянці")

    def document(self, route, *args):
        response = self.client.get(reverse(f"planner:{route}", args=args))
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content)

    def test_mobile_and_desktop_sections_share_routes_and_active_label(self):
        self.client.force_login(self.owner)
        farm_id = self.farm.pk
        destinations = ("overview", "plots", "stocks", "plantings", "history", "tasks", "calendar", "settings")
        urls = [reverse(f"planner:{section}", args=[farm_id]) for section in destinations]
        for route, args, current in [
            *((section, [farm_id], section) for section in destinations),
            ("map", [farm_id, self.plot.pk], "plots"),
            ("planting", [farm_id, self.planting.pk], "plantings"),
            ("task", [farm_id, self.task.pk], "tasks"),
        ]:
            with self.subTest(route=route):
                document = self.document(route, *args)
                desktop = document.xpath('//nav[contains(@class,"planner-navigation")]')[0]
                menu = document.xpath("//details[@data-planner-mobile-menu]")[0]
                self.assertNotIn("open", menu.attrib)
                self.assertIn("data-ag-account", menu.attrib)
                self.assertEqual(desktop.xpath(".//a/@href"), urls)
                self.assertEqual(menu.xpath(".//nav/a/@href")[: len(urls)], urls)
                active_url = reverse(f"planner:{current}", args=[farm_id])
                self.assertEqual(desktop.xpath('.//a[@aria-current="page"]/@href'), [active_url])
                self.assertEqual(menu.xpath('.//a[@aria-current="page"]/@href'), [active_url])
                self.assertEqual(
                    menu.xpath("normalize-space(./summary/span[1])"),
                    desktop.xpath('normalize-space(.//a[@aria-current="page"])'),
                )
                self.assertEqual(
                    menu.xpath(".//nav/a/@href")[len(urls) :],
                    [
                        reverse("planner:index"),
                        reverse("planner:index") + "?switch=1",
                        reverse("planner:work-center"),
                        reverse("pro_auth:dashboard"),
                    ],
                )

    def test_mobile_menu_respects_viewer_permissions_and_pages_without_farm(self):
        self.client.force_login(self.viewer)
        document = self.document("overview", self.farm.pk)
        menu = document.xpath("//details[@data-planner-mobile-menu]")[0]
        hrefs = menu.xpath(".//nav/a/@href")
        self.assertNotIn(reverse("planner:settings", args=[self.farm.pk]), hrefs)
        self.assertIn(reverse("planner:leave", args=[self.farm.pk]), hrefs)
        self.assertFalse(document.xpath('//a[contains(@href,"plantings/new/")]'))

        document = self.document("work-center")
        menu = document.xpath("//details[@data-planner-mobile-menu]")[0]
        self.assertEqual(menu.xpath("normalize-space(./summary/span[1])"), document.xpath("normalize-space(//main/h1)"))
        self.assertEqual(
            menu.xpath(".//nav/a/@href"),
            [reverse("planner:index"), reverse("planner:work-center"), reverse("pro_auth:dashboard")],
        )
