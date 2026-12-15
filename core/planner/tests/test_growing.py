from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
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

    def test_home_workflow_plan_fact_stock_and_capacity_remain_distinct(self):
        response = self.client.post(
            reverse("planner:zone-create", args=[self.farm.pk, self.plot.pk]),
            {"name": "Грядка", "shape": "polygon", "coordinates": "0; 0\n8; 0\n8; 2\n2; 2\n2; 4\n0; 4"},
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
