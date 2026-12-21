import json
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from core.planner.maps import farm_today
from core.planner.models import (
    Farm,
    FarmRole,
    GrowingEvent,
    Membership,
    Placement,
    Planting,
    Plot,
    StockConnection,
    StockGrant,
    StockPacket,
    StockStore,
    Zone,
)


class GrowingWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.owner = user_model.objects.create_user("gardener@example.test")
        cls.member = user_model.objects.create_user("shared-gardener@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Город")
        cls.neighbor = Farm.objects.create(owner=cls.member, name="Сад")
        cls.plot = Plot.objects.create(farm=cls.farm, name="Ділянка", width=10, height=10)
        cls.store = StockStore.objects.create(owner=cls.owner, name="Насіннєвий запас")
        cls.packet = StockPacket.objects.create(store=cls.store, name="Пачка моркви", unit="g", remaining=5)
        for farm in (cls.farm, cls.neighbor):
            StockConnection.objects.create(farm=farm, store=cls.store)
        StockGrant.objects.create(store=cls.store, user=cls.member, role=StockGrant.Role.VIEW)

    def setUp(self):
        self.client.force_login(self.owner)

    def fact(self, planting, kind, **overrides):
        data = {"request_id": uuid4(), "kind": kind, "happened_on": farm_today(self.farm).isoformat(), **overrides}
        if planting.status == "planned":
            data.update({"stock-TOTAL_FORMS": 5, "stock-INITIAL_FORMS": 0})
        return self.client.post(reverse("planner:planting-fact", args=[self.farm.pk, planting.pk]), data), data

    def test_completed_cycle_releases_map_and_allows_archive(self):
        today = farm_today(self.farm)
        start = today - timedelta(days=7)
        future = today + timedelta(days=5)
        geometry = {"shape": "rectangle", "points": [[0, 0], [4, 4]]}
        zone = Zone.objects.create(plot=self.plot, name="Грядка", geometry=geometry)
        planting = self.farm.plantings.create(title="Морква", crop_name="Морква")
        url = reverse("planner:placement-new", args=[self.farm.pk, planting.pk])
        self.assertEqual(
            self.client.post(
                url,
                {
                    "plot": self.plot.pk,
                    "zone": zone.pk,
                    "shape": "rectangle",
                    "coordinates": "0; 0\n4; 4",
                    "layout": "free",
                    "starts_on": start,
                },
            ).status_code,
            302,
        )
        plan = planting.placements.get()
        later = planting.placements.create(
            plot=self.plot,
            zone=zone,
            geometry=geometry,
            layout="free",
            starts_on=future,
        )
        self.assertEqual(self.fact(planting, "sow", happened_on=start, zone=zone.pk, quantity=10)[0].status_code, 302)
        planting.refresh_from_db()
        actual = planting.placements.get(part__isnull=False)
        revisions = {item.pk: item.revision for item in (plan, actual, later)}
        response, data = self.fact(planting, "finish", note="Завершення сезону")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.client.post(reverse("planner:planting-fact", args=[self.farm.pk, planting.pk]), data).status_code, 302
        )
        self.assertEqual(planting.events.filter(kind="finish").count(), 1)
        planting.refresh_from_db()
        for item, expected in ((plan, today), (actual, today), (later, future)):
            item.refresh_from_db()
            self.assertEqual((item.ends_on, item.revision), (expected, revisions[item.pk] + 1))
        self.assertEqual(planting.status, "completed")
        map_url = reverse("planner:map", args=[self.farm.pk, self.plot.pk])
        self.assertCountEqual(self.client.get(map_url, {"on": start}).context["placements"], [plan, actual])
        for day in (today, today + timedelta(days=1), today + timedelta(days=10)):
            self.assertEqual(self.client.get(map_url, {"on": day}).context["placements"], [])
        archive_url = reverse("planner:zone-archive", args=[self.farm.pk, self.plot.pk, zone.pk])
        archive = {"action": "archive", "revision": zone.revision}
        other = self.farm.plantings.create(title="Інша", crop_name="Квасоля", status="active")
        other_part = other.parts.create(name="Інша")
        other_location = other.placements.create(
            part=other_part,
            plot=self.plot,
            zone=zone,
            geometry=geometry,
            layout="free",
            starts_on=today,
        )
        self.assertEqual(self.client.post(archive_url, archive).status_code, 422)
        self.assertEqual(self.fact(other, "finish", note="Завершено")[0].status_code, 302)
        other_location.refresh_from_db()
        self.assertEqual(other_location.ends_on, today)
        self.assertEqual(self.client.post(archive_url, archive).status_code, 302)
        zone.refresh_from_db()
        self.assertTrue(zone.archived)
        self.assertEqual(planting.placements.count(), 3)

    def test_partial_finish_and_backdated_final_part_preserve_correct_release_date(self):
        today = farm_today(self.farm)
        start = today - timedelta(days=10)
        earlier = today - timedelta(days=2)
        planting = self.farm.plantings.create(title="Квасоля", crop_name="Квасоля", status="active")
        geometry = {"shape": "rectangle", "points": [[0, 0], [4, 4]]}
        plan = planting.placements.create(plot=self.plot, geometry=geometry, layout="free", starts_on=start)
        parts = [planting.parts.create(name=name) for name in ("1", "2")]
        for part in parts:
            planting.placements.create(part=part, plot=self.plot, geometry=geometry, layout="free", starts_on=start)
        self.assertEqual(self.fact(planting, "finish", part=parts[0].pk, note="Першу завершено")[0].status_code, 302)
        plan.refresh_from_db()
        planting.refresh_from_db()
        self.assertIsNone(plan.ends_on)
        self.assertIsNone(parts[1].placements.get().ends_on)
        self.assertEqual(planting.status, "active")
        self.assertEqual(
            self.fact(planting, "finish", part=parts[1].pk, happened_on=earlier, note="Другу завершено")[0].status_code,
            302,
        )
        plan.refresh_from_db()
        planting.refresh_from_db()
        self.assertEqual(planting.status, "completed")
        self.assertEqual(plan.ends_on, today)
        self.assertEqual(parts[0].placements.get().ends_on, today)
        self.assertEqual(parts[1].placements.get().ends_on, earlier)

    def test_repair_completed_placements_is_previewable_and_idempotent(self):
        day = farm_today(self.farm) - timedelta(days=2)
        start = day - timedelta(days=5)
        planting = self.farm.plantings.create(title="Завершена", crop_name="Огірок", status="completed")
        part = planting.parts.create(name="Частина", ended_on=day)
        planting.events.create(farm=self.farm, actor=self.owner, kind="finish", happened_on=day, part=part)
        geometry = {"shape": "rectangle", "points": [[0, 0], [3, 3]]}

        def place(**kwargs):
            return planting.placements.create(plot=self.plot, geometry=geometry, layout="free", **kwargs)

        stale = place(starts_on=start)
        future = place(starts_on=day + timedelta(days=4))
        ended = place(starts_on=start, ends_on=day - timedelta(days=1))
        actual = place(part=part, starts_on=start, ends_on=day)
        active = self.farm.plantings.create(title="Активна", crop_name="Огірок", status="active")
        active_plan = active.placements.create(plot=self.plot, geometry=geometry, layout="free", starts_on=start)

        def report(*args):
            output = StringIO()
            call_command("repair_planner_completed_placements", *args, stdout=output)
            return json.loads(output.getvalue())

        self.assertEqual(report(), {"dry_run": True, "plantings": 1, "placements": 2, "skipped": []})
        stale.refresh_from_db()
        self.assertIsNone(stale.ends_on)
        self.assertEqual(report("--apply"), {"dry_run": False, "plantings": 1, "placements": 2, "skipped": []})
        for item, expected, revision in (
            (stale, day, 1),
            (future, future.starts_on, 1),
            (ended, ended.ends_on, 0),
            (actual, day, 0),
            (active_plan, None, 0),
        ):
            item.refresh_from_db()
            self.assertEqual((item.ends_on, item.revision), (expected, revision))
        self.assertEqual(report("--apply")["placements"], 0)
        self.assertEqual(planting.placements.count(), 4)
        self.assertEqual(planting.events.count(), 1)

    def test_home_workflow_plan_fact_stock_and_capacity_remain_distinct(self):
        url = reverse("planner:zone-create", args=[self.farm.pk, self.plot.pk])
        response = self.client.post(
            url,
            {
                "name": "Грядка",
                "shape": "polygon",
                "coordinates": "0; 0\n8; 0\n8; 2\n2; 2\n2; 4\n0; 4",
                "submission": self.client.get(url).context["form"]["submission"].value(),
            },
        )
        self.assertEqual(response.status_code, 302)
        zone = Zone.objects.get(plot=self.plot)
        response = self.client.post(
            reverse("planner:planting-create", args=[self.farm.pk]),
            {"title": "Перший посів", "crop_name": "Морква", "request_id": uuid4()},
        )
        self.assertEqual(response.status_code, 302)
        planting = Planting.objects.get(farm=self.farm)
        placement_url = reverse("planner:placement-new", args=[self.farm.pk, planting.pk])
        response = self.client.post(
            placement_url,
            {
                "plot": self.plot.pk,
                "zone": zone.pk,
                "shape": "polygon",
                "coordinates": "0; 0\n8; 0\n8; 2\n2; 2\n2; 4\n0; 4",
                "layout": "rows",
                "spacing_x": "0.5",
                "spacing_y": "1",
                "starts_on": farm_today(self.farm).isoformat(),
            },
        )
        self.assertEqual(response.status_code, 302)
        placement = Placement.objects.get(planting=planting)
        self.assertEqual(placement.capacity, 40)
        self.assertEqual(GrowingEvent.objects.count(), 0)
        self.packet.refresh_from_db()
        self.assertEqual(self.packet.remaining, 5)
        response, data = self.fact(planting, "sow", **{"stock-0-packet": self.packet.pk, "stock-0-amount": 2})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.client.post(reverse("planner:planting-fact", args=[self.farm.pk, planting.pk]), data).status_code, 302
        )
        planting.refresh_from_db()
        self.assertEqual(self.fact(planting, "emerge", quantity=32)[0].status_code, 302)
        self.assertEqual(self.fact(planting, "water")[0].status_code, 302)
        self.assertEqual(self.fact(planting, "harvest", quantity="1.25", unit="kg")[0].status_code, 302)
        self.assertEqual(planting.parts.get().quantity, 32)
        self.assertEqual(planting.placements.get(part__isnull=False).capacity, 40)
        self.assertEqual(self.packet.movements.count(), 1)
        self.packet.refresh_from_db()
        self.assertEqual(self.packet.remaining, Decimal(3))
        self.assertContains(
            self.client.get(reverse("planner:planting", args=[self.farm.pk, planting.pk])), planting.title
        )
        self.assertContains(self.client.get(reverse("planner:map", args=[self.farm.pk, self.plot.pk])), zone.name)
        self.client.force_login(self.member)
        packet_url = reverse("planner:packet", args=[self.neighbor.pk, self.store.pk, self.packet.pk])
        response = self.client.get(packet_url)
        self.assertContains(response, self.packet.name)
        self.assertNotContains(response, planting.title)
        self.assertFalse(response.context["movements"].exists())
        self.assertEqual(
            self.client.get(reverse("planner:packet", args=[self.farm.pk, self.store.pk, self.packet.pk])).status_code,
            404,
        )

    def test_placement_preview_validates_the_same_capacity_without_writes(self):
        zone = Zone.objects.create(
            plot=self.plot,
            name="Г-подібна",
            geometry={"shape": "polygon", "points": [[0, 0], [8, 0], [8, 2], [2, 2], [2, 4], [0, 4]]},
        )
        planting = self.farm.plantings.create(title="Морква", crop_name="Морква", planned_quantity=32)
        url = reverse("planner:placement-new", args=[self.farm.pk, planting.pk])
        opened = self.client.get(url)
        self.assertTemplateUsed(opened, "planner/placement_form.html")
        self.assertContains(opened, "data-placement-editor")
        self.assertEqual(opened.context["scene"]["zones"][0]["id"], zone.pk)
        data = {
            "plot": self.plot.pk,
            "zone": zone.pk,
            "shape": "polygon",
            "coordinates": "0; 0\n8; 0\n8; 2\n2; 2\n2; 4\n0; 4",
            "layout": "rows",
            "spacing_x": ".5",
            "spacing_y": "1",
            "starts_on": farm_today(self.farm),
        }
        preview = self.client.post(url, {**data, "preview": "placement"}).json()
        self.assertEqual(preview["errors"], {})
        self.assertEqual(preview["capacity"], 40)
        self.assertFalse(planting.placements.exists())
        invalid = self.client.post(
            url, {**data, "shape": "rectangle", "coordinates": "0; 0\n8; 4", "preview": "placement"}
        ).json()
        self.assertIn("coordinates", invalid["errors"])
        self.assertFalse(planting.placements.exists())
        foreign = Plot.objects.create(farm=self.neighbor, name="Чужа", width=20, height=20)
        bad = self.client.post(url, {**data, "plot": foreign.pk, "preview": "placement"}).json()
        self.assertIn("plot", bad["errors"])
        self.assertIsNone(bad["scene"])
        invalid_form = self.client.post(url, {**data, "plot": foreign.pk})
        self.assertContains(invalid_form, "data-planner-map", status_code=422)
        self.assertContains(invalid_form, "data-placement-scene-status", status_code=422)
        invalid_spacing = self.client.post(url, {**data, "spacing_x": "-1", "preview": "placement"}).json()
        self.assertIn("spacing_x", invalid_spacing["errors"])
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(planting.placements.get().capacity, 40)
        self.assertEqual(planting.planned_quantity, 32)
        self.assertFalse(planting.events.exists())
        point = self.client.post(
            url,
            {**data, "zone": "", "layout": "single", "shape": "point", "coordinates": "9; 9", "preview": "placement"},
        ).json()
        self.assertEqual((point["capacity"], point["errors"]), (1, {}))

    def test_actual_placement_preview_keeps_previous_occupancy_until_save(self):
        today = farm_today(self.farm)
        planting = self.farm.plantings.create(title="Морква", crop_name="Морква", status="active")
        part = planting.parts.create(name="Частина", quantity=32)
        previous = planting.placements.create(
            part=part,
            plot=self.plot,
            geometry={"shape": "point", "points": [[1, 1]]},
            layout="single",
            starts_on=today - timedelta(days=1),
            capacity=1,
        )
        url = reverse("planner:actual-place", args=[self.farm.pk, planting.pk, part.pk])
        data = {
            "plot": self.plot.pk,
            "shape": "circle",
            "coordinates": "5; 5\n7; 5",
            "layout": "area",
            "spacing_x": "1",
            "spacing_y": "1",
            "starts_on": today,
        }
        backdated = {**data, "starts_on": today - timedelta(days=2)}
        rejected = self.client.post(url, {**backdated, "preview": "placement"}).json()
        self.assertIn("starts_on", rejected["errors"])
        self.assertEqual(self.client.post(url, backdated).status_code, 422)
        preview = self.client.post(url, {**data, "preview": "placement"}).json()
        self.assertEqual(preview["errors"], {})
        self.assertEqual(preview["capacity"], 12)
        previous.refresh_from_db()
        self.assertIsNone(previous.ends_on)
        self.assertEqual(planting.placements.count(), 1)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        previous.refresh_from_db()
        self.assertEqual(previous.ends_on, today)
        self.assertEqual(part.placements.get(ends_on__isnull=True).capacity, 12)
        part.refresh_from_db()
        self.assertEqual(part.quantity, 32)
        self.assertFalse(planting.events.exists())

    def test_completed_future_plan_does_not_block_shrinking_zone_or_plot(self):
        today = farm_today(self.farm)
        zone = Zone.objects.create(
            plot=self.plot,
            name="Грядка",
            geometry={"shape": "rectangle", "points": [[0, 0], [10, 10]]},
        )
        planting = self.farm.plantings.create(title="Завершення", crop_name="Морква", status="active")
        planting.parts.create(name="Частина")
        plan = planting.placements.create(
            plot=self.plot,
            zone=zone,
            geometry={"shape": "rectangle", "points": [[7, 7], [9, 9]]},
            layout="free",
            starts_on=today + timedelta(days=10),
        )
        self.assertEqual(self.fact(planting, "finish", note="Завершено")[0].status_code, 302)
        plan.refresh_from_db()
        self.assertEqual(plan.ends_on, plan.starts_on)
        zone_url = reverse("planner:zone-edit", args=[self.farm.pk, self.plot.pk, zone.pk])
        self.assertEqual(
            self.client.post(
                zone_url,
                {
                    "name": zone.name,
                    "shape": "rectangle",
                    "coordinates": "0; 0\n5; 5",
                    "revision": zone.revision,
                },
            ).status_code,
            302,
        )
        plot_url = reverse("planner:plot-edit", args=[self.farm.pk, self.plot.pk])
        self.assertEqual(
            self.client.post(
                plot_url,
                {
                    "name": self.plot.name,
                    "width": 6,
                    "height": 6,
                    "revision": self.plot.revision,
                },
            ).status_code,
            302,
        )
        self.assertTrue(planting.placements.filter(pk=plan.pk).exists())

    def test_conflict_and_revoked_team_member_cannot_save_old_form(self):
        zone = Zone.objects.create(
            plot=self.plot,
            name="Коло",
            geometry={"shape": "circle", "points": [[4, 4], [6, 4]]},
        )
        url = reverse("planner:zone-edit", args=[self.farm.pk, self.plot.pk, zone.pk])
        change = {"name": "Зміна", "shape": "circle", "coordinates": "4; 4\n6; 4", "revision": 0}
        self.assertEqual(self.client.post(url, change).status_code, 302)
        self.assertEqual(self.client.post(url, {**change, "name": "Стара форма"}).status_code, 422)
        membership = Membership.objects.create(farm=self.farm, user=self.member, role=FarmRole.MANAGER)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(url).status_code, 200)
        membership.delete()
        self.assertEqual(self.client.post(url, {**change, "revision": 1}).status_code, 404)
        zone.refresh_from_db()
        self.assertEqual(zone.name, "Зміна")

    def test_stock_correction_preserves_later_movement_and_has_one_receipt(self):
        planting = self.farm.plantings.create(title="Морква", crop_name="Морква")
        response, _data = self.fact(planting, "sow", **{"stock-0-packet": self.packet.pk, "stock-0-amount": 2})
        self.assertEqual(response.status_code, 302)
        event = planting.events.get()
        usage = reverse("planner:packet-movement", args=[self.farm.pk, self.store.pk, self.packet.pk])
        self.assertEqual(
            self.client.post(
                usage,
                {
                    "request_id": uuid4(),
                    "kind": "loss",
                    "amount": ".5",
                    "reason": "Пошкодження пачки",
                },
            ).status_code,
            302,
        )
        correction = reverse("planner:fact-correct", args=[self.farm.pk, event.pk])
        data = {
            "request_id": uuid4(),
            "happened_on": farm_today(self.farm).isoformat(),
            "note": "Уточнено вагу використаного насіння",
            f"stock_amount_{self.packet.pk}": "1.5",
        }
        self.assertEqual(self.client.post(correction, data).status_code, 302)
        self.assertEqual(self.client.post(correction, data).status_code, 302)
        self.packet.refresh_from_db()
        self.assertEqual(self.packet.remaining, Decimal(3))
        self.assertEqual(event.corrections.count(), 1)
        self.assertEqual(self.packet.movements.count(), 3)
