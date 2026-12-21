from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.planner.maps import farm_today
from core.planner.models import Farm, FarmRole, GrowingEvent, Membership, Plot, Zone


class PlannerMapContextTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("map-owner@example.test")
        cls.viewer = users.create_user("map-viewer@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Город")
        cls.other_farm = Farm.objects.create(owner=cls.owner, name="Друге господарство")
        cls.membership = Membership.objects.create(farm=cls.farm, user=cls.viewer, role=FarmRole.VIEWER)
        cls.plot = Plot.objects.create(farm=cls.farm, name="Ділянка А", width=12, height=12)
        cls.other_plot = Plot.objects.create(farm=cls.farm, name="Ділянка Б", width=12, height=12)
        cls.foreign_plot = Plot.objects.create(farm=cls.other_farm, name="Чужа ділянка", width=12, height=12)
        geometry = {"shape": "rectangle", "points": [[0, 0], [9, 9]]}
        cls.zone = Zone.objects.create(plot=cls.plot, name="Грядка", geometry=geometry)
        cls.foreign_zone = Zone.objects.create(plot=cls.foreign_plot, name="Чужа грядка", geometry=geometry)

    def setUp(self):
        self.client.force_login(self.owner)
        self.date = farm_today(self.farm) - timedelta(days=3)
        self.query = {"on": self.date.isoformat(), "zone": self.zone.pk}
        self.map_url = reverse("planner:map", args=[self.farm.pk, self.plot.pk])
        self.selected_url = reverse(
            "planner:map", args=[self.farm.pk, self.plot.pk], query=self.query, fragment="selected-zone"
        )
        self.plots_url = reverse("planner:plots", args=[self.farm.pk])

    def test_return_from_tasks_with_context_and_open_explicit_plot_list(self):
        self.client.get(self.selected_url)
        self.client.get(reverse("planner:tasks", args=[self.farm.pk]))
        self.assertRedirects(self.client.get(self.plots_url), self.selected_url)
        result = self.client.get(self.map_url)
        self.assertEqual(result.context["selected_zone"], self.zone)
        self.assertEqual(result.context["selected_on"], self.date)
        self.assertContains(result, f'href="{self.plots_url}?all=1"')
        self.assertContains(self.client.get(f"{self.plots_url}?all=1"), self.other_plot.name)
        self.assertEqual(self.client.get(reverse("planner:plots", args=[self.other_farm.pk])).status_code, 200)

    def test_explicit_map_parameters_override_session_and_head_does_not_change_map(self):
        self.client.get(self.selected_url)
        self.client.head(reverse("planner:map", args=[self.farm.pk, self.other_plot.pk]))
        self.assertRedirects(self.client.get(self.plots_url), self.selected_url, fetch_redirect_response=False)
        newer = self.date + timedelta(days=1)
        event = GrowingEvent.objects.create(farm=self.farm, actor=self.owner, kind="water", happened_on=newer)
        event.zones.add(self.zone)
        result = self.client.get(self.map_url, {"on": newer.isoformat(), "event": event.pk})
        self.assertEqual(result.context["selected_on"], newer)
        self.assertEqual(result.context["focused_event"], event)
        self.assertIsNone(result.context["selected_zone"])
        self.assertTrue(result.context["scene"]["zones"][0]["selected"])
        self.assertIsNone(self.client.get(self.map_url, {"zone": self.foreign_zone.pk}).context["selected_zone"])

    def test_archived_and_revoked_contexts_do_not_restore_obsolete_targets(self):
        self.client.force_login(self.viewer)
        self.client.get(self.selected_url)
        self.zone.archived = True
        self.zone.save(update_fields=["archived"])
        self.assertRedirects(self.client.get(self.plots_url), f"{self.map_url}?on={self.date.isoformat()}")
        self.plot.archived = True
        self.plot.save(update_fields=["archived"])
        self.assertContains(self.client.get(self.plots_url), self.other_plot.name)
        self.membership.delete()
        self.assertEqual(self.client.get(self.selected_url).status_code, 404)
        self.assertEqual(self.client.get(self.plots_url).status_code, 404)

    def test_create_and_update_zones_retain_context_and_valid_centimetre_geometry(self):
        self.client.get(self.selected_url)
        create = reverse("planner:zone-create", args=[self.farm.pk, self.plot.pk], query=self.query)
        self.assertEqual(self.client.get(create).context["back_url"], self.selected_url)
        outlines = {
            "rectangle": "1.01; 1.01\n2.02; 2.02",
            "circle": "3.01; 3.01\n4.02; 3.01",
            "polygon": "1; 1\n5; 1\n5; 2\n2; 2\n2; 5\n1; 5",
        }
        for shape, coordinates in outlines.items():
            with self.subTest(shape=shape):
                result = self.client.post(
                    create,
                    {
                        "name": shape,
                        "shape": shape,
                        "coordinates": coordinates,
                        "submission": self.client.get(create).context["form"]["submission"].value(),
                    },
                )
                self.assertEqual(result.status_code, 302)
                created = self.plot.zones.get(name=shape)
                self.assertEqual(created.geometry["shape"], shape)
                query = {"on": self.date.isoformat(), "zone": created.pk}
                url = reverse("planner:map", args=[self.farm.pk, self.plot.pk], query=query, fragment="selected-zone")
                self.assertRedirects(result, url)
                edit = reverse("planner:zone-edit", args=[self.farm.pk, self.plot.pk, created.pk], query=query)
                editor = self.client.get(edit)
                self.assertEqual(editor.context["back_url"], url)
                backdrop_ids = {item["id"] for item in editor.context["scene"]["zones"]}
                self.assertIn(self.zone.pk, backdrop_ids)
                self.assertNotIn(created.pk, backdrop_ids)
                moved = coordinates.replace("1.01", "1.02").replace("3.01", "3.02").replace("5;", "6;")
                change = {"name": shape, "shape": shape, "coordinates": moved, "revision": created.revision}
                self.assertRedirects(self.client.post(edit, change), url)
                created.refresh_from_db()
                self.assertEqual(created.geometry["shape"], shape)
                saved = created.geometry
                stale_response = self.client.post(edit, change)
                self.assertEqual(stale_response.status_code, 422)
                self.assertTrue(stale_response.context["revision_conflict"])
                created.refresh_from_db()
                self.assertEqual(created.geometry, saved)

    def test_zone_parent_and_geometry_validation_respect_farm_boundaries(self):
        create = reverse("planner:zone-create", args=[self.farm.pk, self.plot.pk], query=self.query)
        data = {
            "name": "Тест",
            "shape": "polygon",
            "coordinates": "1; 1\n5; 5\n1; 5\n5; 1",
            "submission": self.client.get(create).context["form"]["submission"].value(),
        }
        self.assertTrue(self.client.post(create, data).context["form"].has_error("coordinates"))
        data.update(shape="circle", coordinates="8; 8\n10; 8", parent=self.zone.pk)
        self.assertTrue(self.client.post(create, data).context["form"].has_error("coordinates"))
        data.update(coordinates="3; 3\n4; 3", parent=self.foreign_zone.pk)
        self.assertTrue(self.client.post(create, data).context["form"].has_error("parent"))
        data["parent"] = self.zone.pk
        self.assertEqual(self.client.post(create, data).status_code, 302)
        self.assertEqual(self.plot.zones.get(name="Тест").parent, self.zone)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.post(create, data).status_code, 404)

    def test_map_care_retains_viewing_context_without_changing_fact_date(self):
        fact_url = reverse("planner:fact", args=[self.farm.pk])
        query = {"plot": self.plot.pk, **self.query}
        opened = self.client.get(fact_url, query)
        self.assertEqual(opened.context["back_url"], self.selected_url)
        today = farm_today(self.farm)
        data = {
            "kind": "water",
            "happened_on": today.isoformat(),
            "zone": self.zone.pk,
            "request_id": opened.context["form"]["request_id"].value(),
        }
        fact_post_url = reverse("planner:fact", args=[self.farm.pk], query=query)
        self.assertRedirects(self.client.post(fact_post_url, data), self.selected_url)
        self.assertEqual(self.farm.growing_events.get().happened_on, today)
        group = self.client.get(
            fact_url, {"plot": self.plot.pk, "on": self.date, "map_zone": self.zone.pk, "kind": "water"}
        )
        self.assertEqual(group.context["back_url"], self.selected_url)
        self.assertIsNone(group.context["form"].initial["zone"])

    def test_shared_fact_dialog_preserves_errors_replay_and_map_return(self):
        fact_url = reverse("planner:fact", args=[self.farm.pk], query={"plot": self.plot.pk, **self.query})
        headers = {"HTTP_X_PLANNER_FACT_DIALOG": "1"}
        opened = self.client.get(fact_url, **headers)
        self.assertTemplateUsed(opened, "planner/fact_content.html")
        self.assertNotContains(opened, "planner-content")
        self.assertContains(opened, "data-planner-fact-content")
        self.assertEqual(opened.context["back_url"], self.selected_url)
        today = farm_today(self.farm)
        data = {
            "kind": "water",
            "happened_on": today + timedelta(days=1),
            "zone": self.zone.pk,
            "request_id": opened.context["form"]["request_id"].value(),
            "note": "Нотатка під час перевірки",
        }
        invalid = self.client.post(fact_url, data, **headers)
        self.assertEqual(invalid.status_code, 422)
        self.assertContains(invalid, data["note"], status_code=422)
        self.assertFalse(self.farm.growing_events.exists())
        data["happened_on"] = today
        for _attempt in range(2):
            self.assertEqual(self.client.post(fact_url, data, **headers).json(), {"redirect": self.selected_url})
        self.assertEqual(self.farm.growing_events.count(), 1)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(fact_url, **headers).status_code, 404)

    def test_planting_and_task_use_the_same_fact_fragment(self):
        planting = self.farm.plantings.create(title="Морква", crop_name="Морква", status="active")
        planting.parts.create(name="Перша")
        task = self.farm.work_tasks.create(title="Огляд", kind="inspect", planting=planting, zone=self.zone)
        headers = {"HTTP_X_PLANNER_FACT_DIALOG": "1"}
        for url in (
            reverse("planner:planting-fact", args=[self.farm.pk, planting.pk], query={"kind": "inspect"}),
            reverse("planner:task-fact", args=[self.farm.pk, task.pk]),
        ):
            result = self.client.get(url, **headers)
            self.assertEqual(result.status_code, 200)
            self.assertTemplateUsed(result, "planner/fact_content.html")
            self.assertContains(result, 'name="request_id"')
