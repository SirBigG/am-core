from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.planner.maps import farm_today
from core.planner.models import Farm, GrowingEvent, Planting, Plot, StockPacket, StockStore, Zone


class CalendarForecastTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("calendar-review@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Город")
        cls.plot = Plot.objects.create(farm=cls.farm, name="Ділянка", width=10, height=10)
        cls.geometry = {"shape": "rectangle", "points": [[0, 0], [1, 1]]}
        cls.calendar_url = reverse("planner:calendar", args=[cls.farm.pk])

    def setUp(self):
        self.client.force_login(self.owner)
        self.today = farm_today(self.farm)

    def placement(self, planting, estimate, **overrides):
        return planting.placements.create(
            plot=self.plot,
            geometry=self.geometry,
            layout="free",
            starts_on=self.today - timedelta(days=7),
            estimated_end=estimate,
            **overrides,
        )

    def calendar_day(self, day):
        response = self.client.get(self.calendar_url, {"on": day})
        self.assertEqual(response.status_code, 200)
        return dict(response.context["days"])[day]

    def test_cancellation_removes_forecast_but_keeps_previously_recorded_care(self):
        planting = self.farm.plantings.create(title="Морква", crop_name="Морква")
        placement = self.placement(planting, self.today)
        response = self.client.post(
            reverse("planner:planting-fact", args=[self.farm.pk, planting.pk]),
            {
                "request_id": uuid4(),
                "kind": "water",
                "happened_on": self.today,
                "note": "Полив до скасування",
                "stock-TOTAL_FORMS": 5,
                "stock-INITIAL_FORMS": 0,
            },
        )
        self.assertEqual(response.status_code, 302)
        fact = planting.events.get()
        self.assertEqual(self.calendar_day(self.today)["forecasts"], [(planting.pk, planting.title)])

        response = self.client.post(reverse("planner:planting-cancel", args=[self.farm.pk, planting.pk]))
        self.assertEqual(response.status_code, 302)
        entries = self.calendar_day(self.today)
        self.assertEqual(entries["forecasts"], [])
        self.assertEqual(entries["facts"], [fact])
        self.assertContains(self.client.get(reverse("planner:history", args=[self.farm.pk])), fact.note)
        planting.refresh_from_db()
        self.assertEqual(planting.status, Planting.Status.CANCELLED)
        placement.refresh_from_db()
        self.assertEqual(placement.estimated_end, self.today)
        self.assertEqual(planting.events.count(), 1)

    def test_only_eligible_intervals_forecast_once_without_side_effects(self):
        estimate = self.today + timedelta(days=3)
        active = self.farm.plantings.create(title="Огірок", crop_name="Огірок", status=Planting.Status.ACTIVE)
        completed = self.farm.plantings.create(title="Редиска", crop_name="Редиска", status=Planting.Status.COMPLETED)
        planned = self.farm.plantings.create(title="Кріп", crop_name="Кріп")
        ended_part = active.parts.create(name="Завершена частина", ended_on=self.today)
        current_part = active.parts.create(name="Активна частина")
        self.placement(active, estimate, part=ended_part, ends_on=self.today)
        self.placement(active, estimate, part=current_part)
        self.placement(active, estimate)  # Planned and factual projections may share a date.
        self.placement(active, estimate + timedelta(days=1), ends_on=self.today)
        self.placement(completed, estimate)  # A historical stale estimate on a completed cycle.
        self.placement(planned, estimate, ends_on=estimate + timedelta(days=1))
        self.placement(planned, estimate + timedelta(days=1), ends_on=estimate)
        task = self.farm.work_tasks.create(title="Полити", planting=active, due_on=estimate)
        store = StockStore.objects.create(owner=self.owner, name="Запаси")
        store.farms.add(self.farm)
        packet = StockPacket.objects.create(store=store, name="Пачка", unit="pcs", remaining=10)

        self.assertCountEqual(
            self.calendar_day(estimate)["forecasts"], [(active.pk, active.title), (planned.pk, planned.title)]
        )
        self.assertEqual(self.calendar_day(estimate + timedelta(days=1))["forecasts"], [])
        self.assertEqual(self.farm.growing_events.count(), 0)
        task.refresh_from_db()
        self.assertEqual(task.status, "open")
        packet.refresh_from_db()
        self.assertEqual(packet.remaining, 10)
        self.assertEqual(packet.movements.count(), 0)


class FactActionFieldsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("fact-review@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Город")
        cls.plot = Plot.objects.create(farm=cls.farm, name="Ділянка", width=10, height=10)
        cls.zone = Zone.objects.create(
            plot=cls.plot, name="Грядка", geometry={"shape": "rectangle", "points": [[0, 0], [2, 2]]}
        )
        cls.planting = cls.farm.plantings.create(title="Огірок", crop_name="Огірок", status=Planting.Status.ACTIVE)
        cls.part = cls.planting.parts.create(name="Розсада", quantity=20)
        cls.planting_url = reverse("planner:planting-fact", args=[cls.farm.pk, cls.planting.pk])
        cls.care_url = reverse("planner:fact", args=[cls.farm.pk])

    def setUp(self):
        self.client.force_login(self.owner)
        self.today = farm_today(self.farm)

    def fact_data(self, kind, **overrides):
        return {"request_id": uuid4(), "happened_on": self.today, "kind": kind, **overrides}

    def test_fixed_care_forms_omit_transplant_fields_for_full_page_and_dialog(self):
        task = self.farm.work_tasks.create(title="Полити", planting=self.planting, kind="water")
        task_url = reverse("planner:task-fact", args=[self.farm.pk, task.pk])
        urls = (
            f"{self.care_url}?plot={self.plot.pk}&zone={self.zone.pk}",
            f"{self.planting_url}?kind=water",
            f"{self.planting_url}?kind=inspect",
            f"{self.planting_url}?kind=note",
            task_url,
        )
        for url in urls:
            for headers in ({}, {"X-Planner-Fact-Dialog": "1"}):
                with self.subTest(url=url, headers=headers):
                    response = self.client.get(url, headers=headers)
                    self.assertEqual(response.status_code, 200)
                    self.assertNotContains(response, 'name="whole_part"')
                    self.assertNotContains(response, 'name="allow_overlap"')
                    self.assertContains(response, 'name="note"')

    def test_selectable_action_rejects_transplant_inputs_from_care_and_preserves_errors(self):
        data = self.fact_data("water", part=self.part.pk, whole_part="on", allow_overlap="on", note="Збережена нотатка")
        response = self.client.post(self.planting_url, {**data, "happened_on": self.today + timedelta(days=1)})
        self.assertEqual(response.status_code, 422)
        form = response.context["form"]
        self.assertTrue(form.fields["whole_part"].fact_hidden)
        self.assertTrue(form.fields["allow_overlap"].fact_hidden)
        self.assertNotIn("whole_part", form.cleaned_data)
        self.assertNotIn("allow_overlap", form.cleaned_data)
        self.assertEqual(form["note"].value(), data["note"])
        self.assertEqual(self.client.post(self.planting_url, data).status_code, 302)
        event = self.planting.events.get()
        self.assertEqual(event.kind, GrowingEvent.Kind.WATER)
        self.assertEqual(event.note, data["note"])
        self.assertIsNone(event.resulting_part)
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, 20)
        self.assertEqual(self.part.placements.count(), 0)

    def test_full_and_partial_transplant_keep_existing_behavior(self):
        url = f"{self.planting_url}?kind=transplant"
        for headers in ({}, {"X-Planner-Fact-Dialog": "1"}):
            response = self.client.get(url, headers=headers)
            self.assertContains(response, 'name="whole_part"')
            self.assertContains(response, 'name="allow_overlap"')
        invalid = self.fact_data("transplant", part=self.part.pk, whole_part="on", note="Майбутня грядка")
        response = self.client.post(self.planting_url, invalid)
        self.assertEqual(response.status_code, 422)
        form = response.context["form"]
        self.assertFalse(form.fields["whole_part"].fact_hidden)
        self.assertTrue(form["whole_part"].value())
        self.assertEqual(form["note"].value(), invalid["note"])
        whole = self.fact_data("transplant", part=self.part.pk, zone=self.zone.pk, whole_part="on")
        self.assertEqual(self.client.post(url, whole).status_code, 302)
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, 20)
        self.assertEqual(self.part.placements.get(ends_on__isnull=True).zone, self.zone)
        self.assertEqual(self.planting.parts.count(), 1)

        partial = self.fact_data("transplant", part=self.part.pk, zone=self.zone.pk, quantity=5)
        self.assertEqual(self.client.post(url, partial).status_code, 302)
        self.part.refresh_from_db()
        self.assertEqual(self.part.quantity, 15)
        child = self.planting.parts.get(origin=self.part)
        self.assertEqual(child.quantity, 5)
        self.assertEqual(child.placements.get().zone, self.zone)
