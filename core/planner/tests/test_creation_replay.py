from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse

from core.planner.models import Farm, FarmRole, Membership, Plot, StockConnection, StockStore


def creation_cases(farm, plot):
    return (
        (reverse("planner:plot-create", args=[farm.pk]), {"name": "Новий", "width": 12, "height": 12}, farm.plots),
        (reverse("planner:store-create", args=[farm.pk]), {"name": "Новий"}, farm.stock_stores),
        (
            reverse("planner:zone-create", args=[farm.pk, plot.pk]),
            {"name": "Новий", "shape": "rectangle", "coordinates": "0; 0\n2; 2"},
            plot.zones,
        ),
    )


def token(client, url):
    return client.get(url).context["form"]["submission"].value()


class CreationReplayTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("creation-owner@example.test")
        cls.manager = get_user_model().objects.create_user("creation-manager@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Город")
        cls.other_farm = Farm.objects.create(owner=cls.owner, name="Другий город")
        cls.plot = Plot.objects.create(farm=cls.farm, name="Ділянка", width=12, height=12)
        cls.other_plot = Plot.objects.create(farm=cls.farm, name="Інша ділянка", width=12, height=12)
        cls.membership = Membership.objects.create(farm=cls.farm, user=cls.manager, role=FarmRole.MANAGER)

    def setUp(self):
        self.client.force_login(self.owner)

    def test_sequential_replays_return_same_object_and_new_form_allows_same_name(self):
        for url, data, objects in creation_cases(self.farm, self.plot):
            with self.subTest(url=url):
                previous = objects.count()
                initial = token(self.client, url)
                first = self.client.post(url, {**data, "submission": initial})
                second = self.client.post(url, {**data, "submission": initial})
                self.assertEqual(first.status_code, 302)
                self.assertEqual(second.status_code, 302)
                self.assertEqual(first.url, second.url)
                self.assertEqual(objects.count(), previous + 1)
                fresh = token(self.client, url)
                self.assertNotEqual(initial, fresh)
                self.assertEqual(self.client.post(url, {**data, "submission": fresh}).status_code, 302)
                self.assertEqual(objects.count(), previous + 2)
        self.assertEqual(StockConnection.objects.filter(farm=self.farm).count(), 2)
        self.assertEqual(StockStore.objects.filter(owner=self.owner).count(), 2)
        self.assertIsNone(self.plot.request_id)

    def test_invalid_form_reuses_intent_and_missing_intent_can_be_recovered(self):
        for url, data, objects in creation_cases(self.farm, self.plot):
            with self.subTest(url=url):
                previous = objects.count()
                submission = token(self.client, url)
                invalid = self.client.post(url, {**data, "name": "", "submission": submission})
                self.assertEqual(invalid.status_code, 422)
                self.assertEqual(invalid.context["form"]["submission"].value(), submission)
                self.assertContains(invalid, 'class="ag-btn ag-btn--primary" type="submit"', status_code=422)
                self.assertEqual(objects.count(), previous)
                self.assertEqual(self.client.post(url, {**data, "submission": submission}).status_code, 302)
                missing = self.client.post(url, data)
                self.assertEqual(missing.status_code, 422)
                self.assertTrue(missing.context["form"].has_error("submission"))
                replacement = missing.context["form"]["submission"].value()
                self.assertTrue(replacement)
                self.assertEqual(missing.context["form"]["name"].value(), data["name"])
                self.assertEqual(objects.count(), previous + 1)
                self.assertEqual(self.client.post(url, {**data, "submission": replacement}).status_code, 302)
                self.assertEqual(objects.count(), previous + 2)

    def test_tokens_are_bound_to_operation_user_farm_and_plot(self):
        plot_url, data, _ = creation_cases(self.farm, self.plot)[0]
        submission = token(self.client, plot_url)
        self.assertEqual(self.client.post(plot_url, {**data, "submission": submission}).status_code, 302)
        other_farm_url = reverse("planner:plot-create", args=[self.other_farm.pk])
        self.assertEqual(self.client.post(other_farm_url, {**data, "submission": submission}).status_code, 422)
        store_url = reverse("planner:store-create", args=[self.farm.pk])
        self.assertEqual(self.client.post(store_url, {"name": "Новий", "submission": submission}).status_code, 422)
        zone_url, zone_data, _ = creation_cases(self.farm, self.plot)[2]
        zone_submission = token(self.client, zone_url)
        self.assertEqual(self.client.post(zone_url, {**zone_data, "submission": zone_submission}).status_code, 302)
        other_plot_url = reverse("planner:zone-create", args=[self.farm.pk, self.other_plot.pk])
        self.assertEqual(
            self.client.post(other_plot_url, {**zone_data, "submission": zone_submission}).status_code, 422
        )
        self.client.force_login(self.manager)
        self.assertEqual(self.client.post(plot_url, {**data, "submission": submission}).status_code, 422)
        self.assertEqual(self.client.post(zone_url, {**zone_data, "submission": zone_submission}).status_code, 422)
        manager_submission = token(self.client, plot_url)
        self.membership.delete()
        self.assertEqual(self.client.post(plot_url, {**data, "submission": manager_submission}).status_code, 404)
        self.assertEqual(self.farm.plots.count(), 3)
        self.assertFalse(self.other_farm.plots.exists())
        self.assertFalse(self.other_plot.zones.exists())
        self.assertFalse(self.farm.stock_stores.exists())
        self.assertEqual(self.plot.zones.count(), 1)

    def test_stock_replay_cannot_restore_an_intentionally_removed_connection(self):
        url, data, _ = creation_cases(self.farm, self.plot)[1]
        submission = token(self.client, url)
        self.assertEqual(self.client.post(url, {**data, "submission": submission}).status_code, 302)
        StockConnection.objects.get(farm=self.farm).delete()
        self.assertEqual(self.client.post(url, {**data, "submission": submission}).status_code, 404)
        self.assertEqual(StockStore.objects.filter(owner=self.owner).count(), 1)
        self.assertFalse(self.farm.stock_stores.exists())

    def test_creation_still_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        url, data, _ = creation_cases(self.farm, self.plot)[0]
        submission = token(client, url)
        self.assertEqual(client.post(url, {**data, "submission": submission}).status_code, 403)
        self.assertEqual(self.farm.plots.count(), 2)


class ConcurrentCreationReplayTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_parallel_replays_return_same_object_and_single_stock_connection(self):
        owner = get_user_model().objects.create_user("concurrent-creation@example.test")
        farm = Farm.objects.create(owner=owner, name="Город")
        plot = Plot.objects.create(farm=farm, name="Ділянка", width=12, height=12)
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(owner)

        for url, data, objects in creation_cases(farm, plot):
            with self.subTest(url=url):
                previous = objects.count()
                submission = token(clients[0], url)
                barrier = Barrier(2, timeout=10)

                def submit(client):
                    try:
                        barrier.wait()
                        response = client.post(url, {**data, "submission": submission})
                        return response.status_code, response.url
                    finally:
                        connections.close_all()

                with ThreadPoolExecutor(max_workers=2) as executor:
                    responses = list(executor.map(submit, clients, timeout=20))
                self.assertEqual(responses[0][0], 302)
                self.assertEqual(responses[0], responses[1])
                self.assertEqual(objects.count(), previous + 1)
        self.assertEqual(StockConnection.objects.filter(farm=farm).count(), 1)
        self.assertEqual(StockStore.objects.filter(owner=owner).count(), 1)
