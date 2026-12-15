import json
from io import BytesIO
from time import perf_counter
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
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
    StockMovement,
    StockPacket,
    StockStore,
    WorkTask,
    Zone,
)


class PlannerReadbackTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.owner = user_model.objects.create_user("planner-benchmark@example.test")
        cls.member = user_model.objects.create_user("planner-reader@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Тестове господарство")
        Membership.objects.create(farm=cls.farm, user=cls.member, role=FarmRole.MEMBER)
        cls.plot = Plot.objects.create(farm=cls.farm, name="Ділянка", width=40, height=40)
        shape = {"shape": "rectangle", "points": [[0, 0], [1, 1]]}
        today = farm_today(cls.farm)
        Zone.objects.bulk_create([Zone(plot=cls.plot, name=f"Зона {number}", geometry=shape) for number in range(40)])
        plantings = Planting.objects.bulk_create(
            [
                Planting(farm=cls.farm, title=f"Посадка {number}", crop_name="Морква", status="active")
                for number in range(120)
            ]
        )
        Placement.objects.bulk_create(
            [
                Placement(
                    planting=item,
                    plot=cls.plot,
                    geometry=shape,
                    layout="free",
                    starts_on=today,
                )
                for item in plantings
            ]
        )
        WorkTask.objects.bulk_create(
            [
                WorkTask(farm=cls.farm, title=f"Перевірити {item.title}", planting=item, kind="inspect", due_on=today)
                for item in plantings[:60]
            ]
        )
        GrowingEvent.objects.bulk_create(
            [
                GrowingEvent(farm=cls.farm, actor=cls.owner, planting=item, kind="note", happened_on=today)
                for item in plantings
            ]
        )

    def test_map_and_overview_queries_stay_bounded(self):
        self.client.force_login(self.owner)
        urls = [
            (reverse("planner:overview", args=[self.farm.pk]), 14),
            (reverse("planner:map", args=[self.farm.pk, self.plot.pk]), 10),
        ]
        for url, maximum in urls:
            with self.subTest(url=url), CaptureQueriesContext(connection) as queries:
                start = perf_counter()
                response = self.client.get(url)
                elapsed = (perf_counter() - start) * 1000
                self.assertEqual(response.status_code, 200)
                print(f"Planner local readback {url}: {len(queries)} SQL queries in {elapsed:.1f} ms")
                self.assertLessEqual(
                    len(queries),
                    maximum,
                    [record["sql"].split(" FROM ", 1)[-1].split(" ", 1)[0] for record in queries.captured_queries],
                )

    def test_owner_export_keeps_other_farm_movements_out(self):
        store = StockStore.objects.create(owner=self.owner, name="Спільне сховище")
        other = Farm.objects.create(owner=self.owner, name="Окреме господарство")
        StockConnection.objects.bulk_create(
            [
                StockConnection(store=store, farm=self.farm),
                StockConnection(store=store, farm=other),
            ]
        )
        packet = StockPacket.objects.create(store=store, name="Пачка", unit="g", remaining=1)
        StockMovement.objects.create(packet=packet, farm=other, kind="adjust", amount=1, reason="Приватний облік")
        url = reverse("planner:export", args=[self.farm.pk])
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.force_login(self.owner)
        response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        with ZipFile(BytesIO(b"".join(response.streaming_content))) as result:
            data = json.loads(result.read("farm.json"))
        self.assertEqual(data["packets"][0]["id"], packet.pk)
        self.assertEqual(data["stock_movements"], [])
        self.assertEqual(len(data["events"]), 120)
