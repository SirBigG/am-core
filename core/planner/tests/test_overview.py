from datetime import timedelta
from io import BytesIO

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from lxml import html
from PIL import Image

from core.planner.maps import farm_today
from core.planner.models import EventPhoto, Farm, FarmRole, GrowingEvent, Membership, Planting, Plot, WorkTask, Zone


class OverviewDesignTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.owner = users.objects.create_user("overview-owner@example.test")
        cls.actor = users.objects.create_user("overview-actor@example.test")
        cls.viewer = users.objects.create_user("overview-viewer@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Господарство")
        cls.empty = Farm.objects.create(owner=cls.owner, name="Порожнє господарство")
        Membership.objects.create(farm=cls.farm, user=cls.actor, role=FarmRole.MEMBER)
        Membership.objects.create(farm=cls.farm, user=cls.viewer, role=FarmRole.VIEWER)
        cls.today = farm_today(cls.farm)
        cls.plot = Plot.objects.create(farm=cls.farm, name="Ділянка", width=20, height=20)
        cls.zone = Zone.objects.create(
            plot=cls.plot, name="Довга" * 20, geometry={"shape": "rectangle", "points": [[0, 0], [1, 1]]}
        )
        cls.planting = Planting.objects.create(
            farm=cls.farm, title="Довга" * 30, crop_name="Гарбуз", status=Planting.Status.ACTIVE
        )
        cls.task = WorkTask.objects.create(
            farm=cls.farm, title="Завдання" * 20, due_on=cls.today - timedelta(days=1), planting=cls.planting
        )
        cls.event = GrowingEvent.objects.create(
            farm=cls.farm,
            planting=cls.planting,
            actor=cls.actor,
            kind=GrowingEvent.Kind.WATER,
            happened_on=cls.today,
            note="Довга нотатка " + "ДовгийТекст" * 60,
        )
        cls.event.zones.add(cls.zone)
        photo = BytesIO()
        Image.new("RGB", (8, 8), "green").save(photo, format="JPEG")
        EventPhoto.objects.create(event=cls.event, jpeg=photo.getvalue())

    def setUp(self):
        self.client.force_login(self.owner)

    def test_overview_metric_cards_and_empty_states(self):
        for farm, count in [(self.farm, 1), (self.empty, 0)]:
            with self.subTest(farm=farm.name):
                response = self.client.get(reverse("planner:overview", args=[farm.pk]))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'class="ag-card ag-data planner-overview__metric"', count=3)
                self.assertContains(response, 'class="ag-data__label"', count=3)
                self.assertContains(response, f'<strong class="ag-data__value">{count}</strong>', count=3, html=True)
                self.assertContains(response, reverse("planner:tasks", args=[farm.pk]))
                self.assertContains(response, reverse("planner:plantings", args=[farm.pk]) + "?state=active")
                self.assertContains(response, reverse("planner:plots", args=[farm.pk]) + "?all=1")
                self.assertNotContains(response, 'class="list-group')
                self.assertContains(response, 'class="ag-empty"', count=0 if count else 2)

    def test_event_template_links_and_permission_on_all_consumers(self):
        farm_id = self.farm.pk
        photo_url = reverse("planner:event-photo", args=[farm_id, self.event.pk])
        correction_url = reverse("planner:fact-correct", args=[farm_id, self.event.pk])
        event_url = reverse("planner:event", args=[farm_id, self.event.pk])
        planting_url = reverse("planner:planting", args=[farm_id, self.planting.pk])
        map_url = reverse("planner:map", args=[farm_id, self.plot.pk])
        urls = [reverse("planner:overview", args=[farm_id]), reverse("planner:history", args=[farm_id]), planting_url]
        for user, can_correct in [(self.owner, True), (self.actor, True), (self.viewer, False)]:
            self.client.force_login(user)
            for url in urls:
                with self.subTest(user=user.email, url=url):
                    response = self.client.get(url)
                    document = html.fromstring(response.content)
                    self.assertContains(response, f'id="event-{self.event.pk}"')
                    self.assertContains(response, event_url)
                    self.assertContains(response, planting_url)
                    self.assertContains(response, f"{map_url}?on={self.today.isoformat()}&amp;event={self.event.pk}")
                    photo_links = document.xpath('//a[@href=$url and @class="ag-btn ag-btn--text"]', url=photo_url)
                    self.assertEqual(len(photo_links), 1)
                    self.assertContains(response, self.event.note)
                    if can_correct:
                        correction_links = document.xpath(
                            '//a[@href=$url and @class="ag-btn ag-btn--text"]', url=correction_url
                        )
                        self.assertEqual(len(correction_links), 1)
                    else:
                        self.assertNotContains(response, correction_url)
            self.assertEqual(self.client.get(photo_url)["Content-Type"], "image/jpeg")

    def test_shared_task_link_has_system_style(self):
        for name in ("overview", "tasks", "calendar"):
            response = self.client.get(reverse(f"planner:{name}", args=[self.farm.pk]) + f"?on={self.task.due_on}")
            task_url = reverse("planner:task", args=[self.farm.pk, self.task.pk])
            document = html.fromstring(response.content)
            self.assertTrue(
                document.xpath('//a[@href=$url and @class="ag-btn ag-btn--text planner-summary-link"]', url=task_url)
            )
