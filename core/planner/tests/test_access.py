from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.planner.models import Farm, FarmRole, Invitation, Membership


class FarmAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.owner = user_model.objects.create_user("owner@example.test")
        cls.member = user_model.objects.create_user("member@example.test")
        cls.outsider = user_model.objects.create_user("outsider@example.test")
        cls.farm = Farm.objects.create(owner=cls.owner, name="Полісся")
        cls.other = Farm.objects.create(owner=cls.outsider, name="Окреме господарство")

    def test_create_and_switch_farms(self):
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(reverse("planner:index")), self.other.name)
        create_url = reverse("planner:create")
        submission = self.client.get(create_url).context["form"]["submission"].value()
        response = self.client.post(create_url, {"submission": submission, "name": "Дім", "timezone": "Europe/Madrid"})
        created = Farm.objects.get(owner=self.owner, name="Дім")
        self.assertRedirects(response, reverse("planner:overview", args=[created.pk]))
        self.client.get(reverse("planner:overview", args=[self.farm.pk]))
        self.assertRedirects(
            self.client.get(reverse("planner:index")), reverse("planner:overview", args=[self.farm.pk])
        )
        self.assertContains(self.client.get(reverse("planner:index") + "?switch=1"), created.name)
        self.assertEqual(self.client.get(reverse("planner:overview", args=[self.other.pk])).status_code, 404)

    def test_addressed_invitation_replay_and_revocation(self):
        self.client.force_login(self.owner)
        invite = reverse("planner:invite", args=[self.farm.pk])
        self.assertEqual(
            self.client.post(invite, {"email": self.member.email, "role": FarmRole.MEMBER}).status_code, 302
        )
        invitation = Invitation.objects.get(farm=self.farm)
        accept = reverse("planner:accept", args=[invitation.token])
        overview = reverse("planner:overview", args=[self.farm.pk])
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(accept).status_code, 404)
        self.assertEqual(self.client.post(accept).status_code, 404)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(overview).status_code, 404)
        self.assertContains(self.client.get(accept), self.farm.name)
        self.assertRedirects(self.client.post(accept), overview)
        self.assertRedirects(self.client.post(accept), overview)
        membership = Membership.objects.get(farm=self.farm, user=self.member)
        self.assertIn("no-store", self.client.get(overview)["Cache-Control"])
        self.assertEqual(
            self.client.post(invite, {"email": self.outsider.email, "role": FarmRole.MANAGER}).status_code, 404
        )
        self.client.force_login(self.owner)
        response = self.client.post(reverse("planner:revoke-member", args=[self.farm.pk, membership.pk]))
        self.assertRedirects(response, reverse("planner:settings", args=[self.farm.pk]))
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(overview).status_code, 404)
        self.assertEqual(self.client.post(accept).status_code, 404)

    def test_invalid_timezone_and_owner_cannot_leave(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("planner:settings", args=[self.farm.pk]),
            {"name": "Зміна", "timezone": "../../invalid"},
        )
        self.assertEqual(response.status_code, 422)
        self.farm.refresh_from_db()
        self.assertEqual(self.farm.name, "Полісся")
        self.assertEqual(self.client.post(reverse("planner:leave", args=[self.farm.pk])).status_code, 404)
