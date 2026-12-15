from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import Client, TransactionTestCase
from django.urls import reverse

from core.planner.maps import farm_today
from core.planner.models import Farm, StockConnection, StockPacket, StockStore


class SharedStockConcurrencyTests(TransactionTestCase):
    def test_two_farms_cannot_spend_the_same_material(self):
        owner = get_user_model().objects.create_user("stock-owner@example.test")
        store = StockStore.objects.create(owner=owner, name="Сховище")
        packet = StockPacket.objects.create(store=store, name="Пачка", unit="g", remaining=5)
        clients = []
        for number in (1, 2):
            farm = Farm.objects.create(owner=owner, name=f"Господарство {number}")
            StockConnection.objects.create(farm=farm, store=store)
            planting = farm.plantings.create(title="Морква", crop_name="Морква")
            client = Client()
            client.force_login(owner)
            clients.append((client, farm, planting))

        racing = Barrier(2)

        def sow(client, farm, planting):
            try:
                racing.wait(timeout=10)
                return client.post(
                    reverse("planner:planting-fact", args=[farm.pk, planting.pk]),
                    {
                        "kind": "sow",
                        "happened_on": farm_today(farm).isoformat(),
                        "request_id": uuid4(),
                        "stock-TOTAL_FORMS": 5,
                        "stock-INITIAL_FORMS": 0,
                        "stock-0-packet": packet.pk,
                        "stock-0-amount": 3,
                    },
                ).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [pool.submit(sow, *args) for args in clients]
            self.assertCountEqual([result.result(timeout=15) for result in outcomes], [302, 422])
        packet.refresh_from_db()
        self.assertEqual(packet.remaining, 2)
        self.assertEqual(packet.movements.count(), 1)
        self.assertEqual(sum(farm.growing_events.count() for _, farm, _ in clients), 1)
