from datetime import datetime, time, timedelta
from datetime import timezone as utc
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.planner.digest import assigned_due, deliver, ready_local_day
from core.planner.maps import farm_today
from core.planner.models import (
    DigestDelivery,
    DigestPreference,
    Farm,
    FarmRole,
    GrowingEvent,
    Membership,
    Planting,
    Plot,
    TaskSeries,
    Zone,
)
from core.planner.recurrence import materialize_series


class FarmWorkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.owner = users.objects.create_user("farmer@example.test")
        cls.member = users.objects.create_user("operator@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Мала ферма")
        cls.member_link = Membership.objects.create(farm=cls.farm, user=cls.member, role=FarmRole.MEMBER)
        cls.plot = Plot.objects.create(farm=cls.farm, name="Поле", width=20, height=20)
        cls.zones = [
            Zone.objects.create(
                plot=cls.plot, name=f"Зона {number}", geometry={"shape": "rectangle", "points": [[0, 0], [1, 1]]}
            )
            for number in range(1, 21)
        ]
        other = Farm.objects.create(owner=users.objects.create_user("other@example.test"), name="Інша ферма")
        other_plot = Plot.objects.create(farm=other, name="Закрита ділянка", width=10, height=10)
        cls.foreign_zone = Zone.objects.create(plot=other_plot, name="Закрита зона", geometry=cls.zones[0].geometry)

    def setUp(self):
        self.client.force_login(self.member)
        self.today = farm_today(self.farm)

    def fact_data(self, **kwargs):
        return {"happened_on": self.today.isoformat(), "request_id": uuid4(), **kwargs}

    def test_partial_transplant_and_revocation(self):
        planting = self.farm.plantings.create(title="Розсада", crop_name="Огірок", status=Planting.Status.ACTIVE)
        original = planting.parts.create(name="Розсадник", quantity=60)
        task = self.farm.work_tasks.create(
            title="Пересадити розсаду",
            planting=planting,
            quantity=40,
            kind="transplant",
            due_on=self.today,
            assignee=self.member,
        )
        url = reverse("planner:task-fact", args=[self.farm.pk, task.pk])
        first = self.fact_data(task_revision=task.revision, part=original.pk, zone=self.zones[0].pk, quantity=20)
        self.assertEqual(self.client.post(url, first).status_code, 302)
        self.assertEqual(self.client.post(url, first).status_code, 302)
        task.refresh_from_db()
        self.assertEqual((task.status, task.remaining_quantity), ("partial", 20))
        self.assertEqual(task.completions.count(), 1)
        self.assertEqual(
            self.client.post(
                url,
                self.fact_data(task_revision=task.revision, part=original.pk, zone=self.zones[1].pk, quantity=20),
            ).status_code,
            302,
        )
        self.assertCountEqual(planting.parts.values_list("quantity", flat=True), [20, 20, 20])
        self.assertEqual(planting.parts.filter(origin=original).count(), 2)
        task.refresh_from_db()
        self.assertEqual(task.status, "done")
        self.assertContains(
            self.client.get(reverse("planner:calendar", args=[self.farm.pk]) + "?mode=board"), task.title
        )
        self.assertContains(self.client.get(reverse("planner:task", args=[self.farm.pk, task.pk])), task.title)
        pending = self.farm.work_tasks.create(title="Огляд", due_on=self.today, assignee=self.member)
        self.client.force_login(self.owner)
        revoke = reverse("planner:revoke-member", args=[self.farm.pk, self.member_link.pk])
        self.assertEqual(self.client.post(revoke).status_code, 302)
        pending.refresh_from_db()
        self.assertTrue(pending.needs_assignment)
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(url, first).status_code, 404)
        self.assertEqual(task.completions.count(), 2)

    def test_one_group_fact_and_protected_photo(self):
        url = reverse("planner:fact", args=[self.farm.pk])
        zone_ids = [zone.pk for zone in self.zones]
        denied = self.fact_data(kind="water", zones=[*zone_ids, self.foreign_zone.pk])
        self.assertEqual(self.client.post(url, denied).status_code, 422)
        self.assertEqual(self.farm.growing_events.count(), 0)
        data = self.fact_data(kind="water", zones=zone_ids)
        image = BytesIO()
        Image.new("RGB", (4, 4), "green").save(image, format="PNG")
        attach = SimpleUploadedFile("test.png", image.getvalue(), content_type="image/png")
        self.assertEqual(self.client.post(url, {**data, "photo": attach}).status_code, 302)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        event = self.farm.growing_events.get()
        self.assertEqual(event.zones.count(), 20)
        media_url = reverse("planner:event-photo", args=[self.farm.pk, event.pk])
        self.assertEqual(self.client.get(media_url)["Content-Type"], "image/jpeg")
        self.assertIn("no-store", self.client.get(media_url)["Cache-Control"])
        self.assertEqual(self.client.get(reverse("planner:history", args=[self.farm.pk])).status_code, 200)
        self.member_link.delete()
        self.assertEqual(self.client.get(media_url).status_code, 404)

    def test_after_fact_generates_once_after_full_completion(self):
        series = self.farm.task_series.create(
            title="Повторний полив",
            kind="water",
            mode=TaskSeries.Mode.AFTER_FACT,
            interval=3,
            quantity=10,
            starts_on=self.today,
            ends_on=self.today + timedelta(days=40),
            timezone=self.farm.timezone,
        )
        self.assertEqual(materialize_series(series), 1)
        self.assertEqual(materialize_series(series), 0)
        task = series.occurrences.get()
        url = reverse("planner:task-fact", args=[self.farm.pk, task.pk])
        self.assertEqual(
            self.client.post(url, self.fact_data(task_revision=task.revision, quantity=4)).status_code, 302
        )
        self.assertEqual(series.occurrences.count(), 1)
        task.refresh_from_db()
        final = self.fact_data(task_revision=task.revision, quantity=6)
        self.assertEqual(self.client.post(url, final).status_code, 302)
        self.assertEqual(self.client.post(url, final).status_code, 302)
        self.assertEqual(materialize_series(series), 0)
        next_task = series.occurrences.exclude(pk=task.pk).get()
        self.assertEqual(next_task.due_on, self.today + timedelta(days=3))
        self.assertEqual(task.completions.count(), 2)

    def test_personal_digest_consent_privacy_and_ambiguous_transport(self):
        now = timezone.now()
        task = self.farm.work_tasks.create(
            title="Приватна робота",
            due_on=self.today,
            assignee=self.member,
            kind="note",
        )
        default = DigestPreference.objects.create(
            user=self.member,
            delivery_time=time(0),
            timezone=self.farm.timezone,
            email=self.member.email,
        )
        self.assertEqual(list(assigned_due(self.member, now)), [task])
        self.assertIsNone(deliver(default.pk, now))
        self.assertEqual(len(mail.outbox), 0)
        default.enabled = True
        default.confirmed_at = now
        default.save()
        self.assertEqual(deliver(default.pk, now), DigestDelivery.State.SENT)
        self.assertEqual(deliver(default.pk, now), DigestDelivery.State.SENT)
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn(task.title, mail.outbox[0].body)
        self.assertNotIn(self.farm.name, mail.outbox[0].body)
        next_day = now + timedelta(days=1)
        with patch("core.planner.digest.send_mail", side_effect=TimeoutError) as send:
            self.assertEqual(deliver(default.pk, next_day), DigestDelivery.State.UNKNOWN)
            self.assertEqual(deliver(default.pk, next_day), DigestDelivery.State.UNKNOWN)
            send.assert_called_once()
        self.member_link.delete()
        self.assertFalse(assigned_due(self.member, now).exists())
        self.assertIsNone(deliver(default.pk, now + timedelta(days=2)))
        self.assertEqual(GrowingEvent.objects.count(), 0)

    def test_digest_local_day_across_clock_changes(self):
        preference = DigestPreference(timezone="Europe/Madrid", delivery_time=time(2, 30))
        before = datetime(2026, 3, 29, 0, 59, tzinfo=utc.utc)
        self.assertIsNone(ready_local_day(preference, before))
        self.assertEqual(ready_local_day(preference, before + timedelta(minutes=1)).isoformat(), "2026-03-29")
        repeated = datetime(2026, 10, 25, 0, 45, tzinfo=utc.utc)
        self.assertEqual(
            ready_local_day(preference, repeated), ready_local_day(preference, repeated + timedelta(hours=1))
        )
