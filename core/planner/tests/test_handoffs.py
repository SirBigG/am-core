from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.classifier.models import Category
from core.diary.models import Diary, DiaryItem, Plant
from core.planner.maps import farm_today
from core.planner.models import Farm, FarmRole, GrowingTemplate, LegacyPlantLink, Membership


class PlannerHandoffTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.owner = users.objects.create_user("history-owner@example.test")
        cls.member = users.objects.create_user("history-member@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Приватні грядки")
        cls.parent = Category.objects.create(slug="garden-plants", value="Культури", is_diary_species_parent=True)
        cls.crop = Category.objects.create(slug="gardening-carrot", value="Морква", parent=cls.parent)

    def test_quick_start_survives_login_and_replay_without_sowing(self):
        # A fresh user has no farm. Login retains the guest session used for the intent.
        user = self.member
        user.set_password("test-local-password")
        user.save(update_fields=["password"])
        self.assertRedirects(
            self.client.get(reverse("planner:catalog-crop", args=[self.crop.pk])),
            reverse("planner:catalog-confirm"),
            fetch_redirect_response=False,
        )
        self.assertEqual(self.client.get(reverse("planner:catalog-confirm")).status_code, 302)
        login = self.client.post(
            reverse("pro_auth:login"),
            {
                "action": "login",
                "username": user.email,
                "password": "test-local-password",
                "next": reverse("planner:catalog-confirm"),
            },
        )
        self.assertRedirects(login, reverse("planner:catalog-confirm"), fetch_redirect_response=False)
        response = self.client.get(reverse("planner:catalog-confirm"))
        self.assertContains(response, self.crop.value)
        nonce = self.client.session["planner_catalog_intent"]["nonce"]
        data = {"request_id": nonce, "title": self.crop.value, "existing": "on"}
        self.assertEqual(self.client.post(reverse("planner:catalog-confirm"), data).status_code, 302)
        self.assertEqual(self.client.post(reverse("planner:catalog-confirm"), data).status_code, 302)
        farm = Farm.objects.get(owner=user)
        planting = farm.plantings.get()
        self.assertEqual(planting.status, "active")
        self.assertIsNone(planting.parts.get().quantity)
        self.assertEqual(farm.growing_events.count(), 0)

    def test_legacy_links_preserve_private_history_and_old_urls(self):
        plant = Plant.objects.create(user=self.owner, title="Стара морква", category=self.crop)
        diary = Diary.objects.create(user=self.owner, title="Щоденник", public=True)
        diary.plants.add(plant)
        entry = DiaryItem.objects.create(diary=diary, action_type="watering", description="Старий приватний опис")
        entry.plants.add(plant)
        before = StringIO()
        call_command("audit_planner_diaries", stdout=before)
        url = reverse("planner:legacy-plant", args=[plant.pk])
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(url), entry.description)
        self.assertEqual(self.client.post(url, {"farm": self.farm.pk}).status_code, 302)
        self.assertEqual(self.client.post(url, {"farm": self.farm.pk}).status_code, 302)
        linked = LegacyPlantLink.objects.get(source=plant)
        self.assertEqual(linked.planting.events.count(), 0)
        self.assertEqual(self.farm.plantings.count(), 1)
        self.assertEqual(self.client.get(diary.get_profile_absolute_url()).status_code, 200)
        after = StringIO()
        call_command("audit_planner_diaries", stdout=after)
        self.assertIn('"links": 0', before.getvalue())
        self.assertIn('"links": 1', after.getvalue())
        self.assertIn('"entries": 1', after.getvalue())
        Membership.objects.create(farm=self.farm, user=self.member, role=FarmRole.MEMBER)
        self.client.force_login(self.member)
        self.assertNotContains(
            self.client.get(reverse("planner:planting", args=[self.farm.pk, linked.planting_id])),
            entry.description,
        )
        self.assertEqual(self.client.get(url).status_code, 404)
        expected_public_url = reverse("diaries:detail", args=[diary.pk])
        self.client.logout()
        self.assertContains(self.client.get(expected_public_url), diary.title)

    def test_versioned_plan_preview_confirmation_and_withdrawal(self):
        self.client.force_login(self.owner)
        planting = self.farm.plantings.create(title="Морква", crop_name="Морква", crop=self.crop)
        today = farm_today(self.farm)
        template = GrowingTemplate.objects.create(
            title="Демо догляду",
            family="carrot-demo",
            version=1,
            crop=self.crop,
            method="direct",
            environment="open",
            source_url="https://example.test/growing",
            assumption="Тестова редакційна версія",
            state="published",
            reviewed_by=self.owner,
            published_at=timezone.now(),
            steps=[{"key": "inspect", "kind": "inspect", "title": "Оглянути", "earliest": 3, "latest": 5}],
        )
        url = reverse("planner:growing-plan", args=[self.farm.pk, planting.pk])
        selector = {
            "template": template.pk,
            "anchor": today.isoformat(),
            "basis": "plan",
            "method": "direct",
            "environment": "open",
            "action": "preview",
        }
        preview = self.client.post(url, selector)
        self.assertContains(preview, template.title)
        self.assertEqual(self.farm.work_tasks.count(), 0)
        confirmation = {
            "action": "confirm",
            "preview": preview.context["preview_token"],
            "inspect-use": "on",
            "inspect-due": (today + timedelta(days=4)).isoformat(),
        }
        self.assertEqual(self.client.post(url, confirmation).status_code, 302)
        self.assertEqual(self.client.post(url, confirmation).status_code, 302)
        self.assertEqual(planting.growing_plans.count(), 1)
        self.assertEqual(planting.work_tasks.count(), 1)
        self.assertEqual(self.farm.growing_events.count(), 0)
        preview = self.client.post(url, selector)
        template.state = "withdrawn"
        template.save(update_fields=["state"])
        response = self.client.post(url, {**confirmation, "preview": preview.context["preview_token"]})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(planting.work_tasks.count(), 1)
