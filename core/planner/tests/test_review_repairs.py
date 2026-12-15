from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.classifier.models import Category
from core.planner.digest import assigned_due
from core.planner.maps import farm_today
from core.planner.models import Farm, GrowingTemplate, Planting, Plot, StockConnection, StockStore, TaskSeries, WorkTask


class PlannerReviewRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("planner-regression@example.test")
        cls.farm = Farm.objects.create(owner=cls.user, name="Review farm")

    def setUp(self):
        self.client.force_login(self.user)
        self.today = farm_today(self.farm)

    def form_payload(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return {field.name: field.value() for field in response.context["form"].hidden_fields()}

    def stock_form(self, packet, amount):
        return {
            "stock-TOTAL_FORMS": 5,
            "stock-INITIAL_FORMS": 0,
            "stock-0-packet": packet.pk,
            "stock-0-amount": amount,
        }

    def test_sowing_task_records_multiple_batches_for_one_planting(self):
        stock = StockStore.objects.create(owner=self.user, name="Store")
        StockConnection.objects.create(farm=self.farm, store=stock)
        packet = stock.packets.create(name="Seeds", remaining=5, unit="g")
        planting = self.farm.plantings.create(title="Sowing", crop_name="Carrots")
        task = self.farm.work_tasks.create(title="Sow 60", kind="sow", planting=planting, quantity=60)
        url = reverse("planner:task-fact", args=[self.farm.pk, task.pk])
        first = {
            **self.form_payload(url),
            **self.stock_form(packet, 1),
            "happened_on": self.today,
            "quantity": 20,
        }
        self.assertEqual(self.client.post(url, first).status_code, 302)
        task.refresh_from_db()
        planting.refresh_from_db()
        self.assertEqual((task.status, planting.status), ("partial", "active"))
        self.assertEqual(self.client.post(url, first).status_code, 302)
        second = {
            **self.form_payload(url),
            **self.stock_form(packet, 2),
            "happened_on": self.today,
            "quantity": 40,
        }
        self.assertEqual(self.client.post(url, second).status_code, 302)
        self.assertEqual(self.client.post(url, second).status_code, 302)
        task.refresh_from_db()
        packet.refresh_from_db()
        self.assertEqual(task.status, "done")
        self.assertEqual(packet.remaining, 2)
        self.assertEqual(packet.movements.count(), 2)
        self.assertCountEqual(planting.parts.values_list("quantity", flat=True), [20, 40])

    def test_stale_execution_form_cannot_change_the_kind_or_close_the_task(self):
        task = self.farm.work_tasks.create(title="Garden care", kind="water")
        url = reverse("planner:task-fact", args=[self.farm.pk, task.pk])
        old = {**self.form_payload(url), "happened_on": self.today, "note": "I watered it"}
        edit_url = reverse("planner:task-edit", args=[self.farm.pk, task.pk])
        edit = {"title": task.title, "kind": "inspect", **self.form_payload(edit_url)}
        self.assertEqual(self.client.post(edit_url, edit).status_code, 302)
        response = self.client.post(url, old)
        self.assertEqual(response.status_code, 422)
        self.assertIn("task_revision", response.context["form"].errors)
        task.refresh_from_db()
        self.assertEqual(task.status, "open")
        self.assertFalse(task.completions.exists())
        self.assertFalse(self.farm.growing_events.exists())
        current = {**self.form_payload(url), "happened_on": self.today, "note": "I inspected it"}
        self.assertEqual(self.client.post(url, current).status_code, 302)
        self.assertEqual(self.client.post(url, current).status_code, 302)
        self.assertEqual(task.completions.get().event.kind, "inspect")

    def test_harvest_task_cannot_add_mass_in_incompatible_units(self):
        planting = self.farm.plantings.create(title="Harvest", crop_name="Carrots", status=Planting.Status.ACTIVE)
        planting.parts.create(name="Carrots", quantity=10)
        task = self.farm.work_tasks.create(
            title="Harvest 2 kg",
            kind="harvest",
            planting=planting,
            quantity=2,
            quantity_unit="kg",
        )
        url = reverse("planner:task-fact", args=[self.farm.pk, task.pk])
        first = {**self.form_payload(url), "happened_on": self.today, "quantity": 1, "unit": "kg"}
        self.assertEqual(self.client.post(url, first).status_code, 302)
        next_fact = {**self.form_payload(url), "happened_on": self.today, "quantity": 1, "unit": "g"}
        self.assertEqual(self.client.post(url, next_fact).status_code, 422)
        task.refresh_from_db()
        self.assertEqual((task.status, task.completed_quantity), ("partial", 1))
        self.assertEqual(planting.events.count(), 1)
        self.assertEqual(self.client.post(url, {**next_fact, "unit": "kg"}).status_code, 302)
        task.refresh_from_db()
        self.assertEqual((task.status, task.completed_quantity, task.quantity_unit), ("done", 2, "kg"))

    def test_cancelling_a_planting_retires_its_tasks_series_and_reminders(self):
        planting = self.farm.plantings.create(title="Cancelled plan", crop_name="Carrots")
        series = self.farm.task_series.create(
            planting=planting,
            title="Scheduled work",
            mode=TaskSeries.Mode.INTERVAL,
            starts_on=self.today,
            ends_on=self.today + timedelta(days=10),
            timezone=self.farm.timezone,
        )
        task = self.farm.work_tasks.create(
            title="Sow cancelled plan",
            kind="sow",
            planting=planting,
            assignee=self.user,
            due_on=self.today,
        )
        recurring = self.farm.work_tasks.create(
            title=series.title,
            kind="note",
            planting=planting,
            series=series,
            occurrence_on=self.today,
            due_on=self.today,
            assignee=self.user,
            status=WorkTask.Status.PARTIAL,
        )
        elsewhere = self.farm.work_tasks.create(title="Other work", assignee=self.user, due_on=self.today)
        recent_fact = self.farm.growing_events.create(
            planting=planting, kind="note", happened_on=self.today, actor=self.user
        )
        recurring.completions.create(event=recent_fact, full=False)
        response = self.client.post(reverse("planner:planting-cancel", args=[self.farm.pk, planting.pk]))
        self.assertEqual(response.status_code, 302)
        task.refresh_from_db()
        recurring.refresh_from_db()
        series.refresh_from_db()
        self.assertEqual((task.status, recurring.status, series.paused), ("cancelled", "cancelled", True))
        self.assertEqual(recurring.completions.get().event_id, recent_fact.pk)
        self.assertNotContains(self.client.get(reverse("planner:tasks", args=[self.farm.pk])), task.title)
        self.assertEqual(list(assigned_due(self.user)), [elsewhere])

    def test_reopening_same_plan_preserves_chosen_date_in_a_window(self):
        crop = Category.objects.create(slug="planner-review-carrots", value="Carrots")
        planting = self.farm.plantings.create(title="Carrots plan", crop_name="Carrots", crop=crop)
        template = GrowingTemplate.objects.create(
            family="planner-review",
            version=1,
            title="Reviewed plan",
            crop=crop,
            method="direct",
            environment="open",
            source_url="https://example.test/growing",
            assumption="Representative synthetic template",
            state="published",
            reviewed_by=self.user,
            published_at=timezone.now(),
            steps=[{"key": "inspect", "kind": "inspect", "title": "Inspect crop", "earliest": 3, "latest": 5}],
        )
        url = reverse("planner:growing-plan", args=[self.farm.pk, planting.pk])
        select = {
            "action": "preview",
            "template": template.pk,
            "anchor": self.today,
            "basis": "plan",
            "method": "direct",
            "environment": "open",
        }
        due = self.today + timedelta(days=4)
        one = self.client.post(url, select).context["preview_token"]
        self.assertEqual(
            self.client.post(
                url,
                {
                    "action": "confirm",
                    "preview": one,
                    "inspect-use": "on",
                    "inspect-due": due,
                },
            ).status_code,
            302,
        )
        preview = self.client.post(url, select)
        self.assertEqual(preview.context["steps"][0]["due"].value(), due)
        self.assertEqual(
            self.client.post(
                url,
                {
                    "action": "confirm",
                    "preview": preview.context["preview_token"],
                    "inspect-use": "on",
                    "inspect-due": due,
                },
            ).status_code,
            302,
        )
        self.assertEqual(planting.work_tasks.get().due_on, due)

    def test_create_farm_retries_return_only_the_original_farm(self):
        url = reverse("planner:create")
        data = {**self.form_payload(url), "name": "Home", "timezone": "Europe/Kyiv"}
        first = self.client.post(url, data)
        retry = self.client.post(url, data)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(retry.url, first.url)
        self.assertEqual(Farm.objects.filter(owner=self.user, name="Home").count(), 1)
        new_form = {**data, **self.form_payload(url)}
        self.assertEqual(self.client.post(url, new_form).status_code, 302)
        self.assertEqual(Farm.objects.filter(owner=self.user, name="Home").count(), 2)

    def test_factual_placement_requires_acknowledgement_when_the_bed_is_occupied(self):
        plot = self.farm.plots.create(name="Plot", width=10, height=10)
        zone = plot.zones.create(name="Bed", geometry={"shape": "rectangle", "points": [[0, 0], [3, 3]]})

        def sow(planting, **extra):
            return self.client.post(
                reverse("planner:planting-fact", args=[self.farm.pk, planting.pk]),
                {
                    "kind": "sow",
                    "happened_on": self.today,
                    "request_id": uuid4(),
                    "zone": zone.pk,
                    "stock-TOTAL_FORMS": 5,
                    "stock-INITIAL_FORMS": 0,
                    **extra,
                },
            )

        first = self.farm.plantings.create(title="First sowing", crop_name="Carrots")
        second = self.farm.plantings.create(title="Second sowing", crop_name="Onions")
        self.assertEqual(sow(first).status_code, 302)
        denied = sow(second)
        self.assertEqual(denied.status_code, 422)
        self.assertIn("allow_overlap", denied.context["form"].errors)
        self.assertFalse(second.events.exists())
        self.assertFalse(second.parts.exists())
        self.assertEqual(sow(second, allow_overlap="on").status_code, 302)
        self.assertEqual(zone.placements.filter(part__isnull=False).count(), 2)

    def test_archive_replay_keeps_desired_state_and_rejects_stale_opposite_command(self):
        plot = Plot.objects.create(farm=self.farm, name="Empty plot", width=10, height=10)
        url = reverse("planner:plot-archive", args=[self.farm.pk, plot.pk])
        archive = self.form_payload(url)
        self.assertEqual(self.client.post(url, archive).status_code, 302)
        self.assertEqual(self.client.post(url, archive).status_code, 302)
        plot.refresh_from_db()
        self.assertTrue(plot.archived)
        self.assertEqual(plot.revision, 1)
        restore = self.form_payload(url)
        self.assertEqual(self.client.post(url, restore).status_code, 302)
        self.assertEqual(self.client.post(url, restore).status_code, 302)
        self.assertEqual(self.client.post(url, archive).status_code, 422)
        plot.refresh_from_db()
        self.assertFalse(plot.archived)
        self.assertEqual(plot.revision, 2)

    def test_collinear_polygon_edges_can_enclose_a_shared_area_without_strict_crossings(self):
        plot = self.farm.plots.create(name="Plot", width=10, height=10)
        left = plot.zones.create(
            name="Left polygon",
            geometry={"shape": "polygon", "points": [[0, 0], [4, 0], [4, 4], [0, 4]]},
        )
        overlapping = plot.zones.create(
            name="Overlapping polygon",
            geometry={"shape": "polygon", "points": [[2, 0], [2, 4], [6, 4], [6, 0]]},
        )
        adjacent = plot.zones.create(
            name="Adjacent polygon",
            geometry={"shape": "polygon", "points": [[4, 0], [8, 0], [8, 4], [4, 4]]},
        )

        def sow(name, zone):
            planting = self.farm.plantings.create(title=name, crop_name=name)
            return self.client.post(
                reverse("planner:planting-fact", args=[self.farm.pk, planting.pk]),
                {
                    "kind": "sow",
                    "happened_on": self.today,
                    "request_id": uuid4(),
                    "zone": zone.pk,
                    "stock-TOTAL_FORMS": 5,
                    "stock-INITIAL_FORMS": 0,
                },
            )

        self.assertEqual(sow("Carrots", left).status_code, 302)
        collision = sow("Onions", overlapping)
        self.assertEqual(collision.status_code, 422)
        self.assertIn("allow_overlap", collision.context["form"].errors)
        self.assertEqual(sow("Peas", adjacent).status_code, 302)

    def test_finishing_a_planting_can_pause_its_series_and_cancel_future_work(self):
        planting = self.farm.plantings.create(title="End of season", crop_name="Carrots", status=Planting.Status.ACTIVE)
        planting.parts.create(name="End of season")
        tomorrow = self.today + timedelta(days=1)
        series = self.farm.task_series.create(
            planting=planting,
            title="Scheduled work",
            mode=TaskSeries.Mode.INTERVAL,
            starts_on=self.today,
            ends_on=self.today + timedelta(days=10),
            timezone=self.farm.timezone,
        )
        task = self.farm.work_tasks.create(
            title="Future work",
            kind="note",
            planting=planting,
            series=series,
            due_on=tomorrow,
        )
        partial = self.farm.work_tasks.create(
            title="Partially complete work",
            kind="note",
            planting=planting,
            due_on=tomorrow,
            status=WorkTask.Status.PARTIAL,
            assignee=self.user,
        )
        note = self.farm.growing_events.create(planting=planting, actor=self.user, kind="note", happened_on=self.today)
        partial.completions.create(event=note, full=False)
        url = reverse("planner:planting-fact", args=[self.farm.pk, planting.pk]) + "?kind=finish"
        response = self.client.post(
            url,
            {
                **self.form_payload(url),
                "happened_on": self.today,
                "note": "End of season",
                "stop_work": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        planting.refresh_from_db()
        series.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual((planting.status, series.paused, task.status), ("completed", True, "cancelled"))
        partial.refresh_from_db()
        self.assertEqual(partial.status, WorkTask.Status.CANCELLED)
        self.assertEqual(partial.completions.get().event_id, note.pk)
        self.assertFalse(assigned_due(self.user).filter(pk=partial.pk).exists())

    def test_harvest_correction_cannot_invalidate_counted_task_progress(self):
        planting = self.farm.plantings.create(title="Harvest", crop_name="Carrots", status=Planting.Status.ACTIVE)
        planting.parts.create(name="Carrots", quantity=10)
        task = self.farm.work_tasks.create(
            title="Harvest 2 kg",
            kind="harvest",
            planting=planting,
            quantity=2,
            quantity_unit="kg",
        )
        url = reverse("planner:task-fact", args=[self.farm.pk, task.pk])
        first = {**self.form_payload(url), "happened_on": self.today, "quantity": 1, "unit": "kg"}
        self.assertEqual(self.client.post(url, first).status_code, 302)
        event = task.completions.get().event
        correction_url = reverse("planner:fact-correct", args=[self.farm.pk, event.pk])
        values = {
            **self.form_payload(correction_url),
            "happened_on": self.today,
            "note": "The original weighing was wrong.",
            "change_quantity": "on",
            "quantity": 1,
            "unit": "g",
        }
        denied = self.client.post(correction_url, values)
        self.assertEqual(denied.status_code, 422)
        self.assertIn("change_quantity", denied.context["form"].errors)
        self.assertFalse(event.corrections.exists())
        self.assertEqual(self.client.post(correction_url, {**values, "change_quantity": ""}).status_code, 302)
        self.assertFalse(event.corrections.get().changes_quantity)
        task.refresh_from_db()
        self.assertEqual((task.status, task.completed_quantity), ("partial", 1))
