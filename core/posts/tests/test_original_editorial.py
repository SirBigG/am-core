from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.authtoken.models import Token

from core.classifier.models import Category
from core.posts.localized_models import LocalizedRevision, OriginalArticle
from core.posts.models import Post
from core.posts.publication_checks import SitePostPublication


@override_settings(SITE_ID=1, HOST="https://testserver", USE_IMGPROXY=False, SECURE_SSL_REDIRECT=False)
class OriginalEditorialTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Site.objects.get_or_create(pk=1, defaults={"domain": "testserver", "name": "Test"})
        User = get_user_model()
        cls.release_editor = User.objects.create(
            email="release@example.test", is_active=True, is_staff=True, is_superuser=True
        )
        cls.author = User.objects.create(email="author@example.test", is_active=True, is_staff=True)
        cls.editor_token = Token.objects.create(user=cls.release_editor).key
        cls.author_token = Token.objects.create(user=cls.author).key
        root = Category.objects.create(value="Root", slug="editorial-root")
        parent = Category.objects.create(value="Crops", slug="editorial-crops", parent=root)
        cls.rubric = Category.objects.create(value="Garden", slug="editorial-garden", parent=parent)

    def headers(self, *, editor=True):
        return {"HTTP_AUTHORIZATION": f"Token {self.editor_token if editor else self.author_token}"}

    def act(self, revision_id, action, **data):
        return self.client.post(
            reverse("content-translation-action", args=[revision_id]), {"action": action, **data}, **self.headers()
        )

    def test_existing_rows_keep_read_model_and_snapshot_until_review(self):
        post = Post.objects.create(
            title="Original", text="<p>Text before cutover</p>", publisher=self.author, rubric=self.rubric
        )
        path = post.get_absolute_url()
        migration = import_module("core.posts.migrations.0041_original_editorial_workflow")
        schema = SimpleNamespace(connection=connection)
        migration.backfill_originals(apps, schema)
        migration.backfill_originals(apps, schema)
        current = OriginalArticle.objects.get(post=post).current_revision
        self.assertEqual(current.status, LocalizedRevision.Status.LEGACY)
        self.assertIsNone(current.created_by_id)
        self.assertEqual(current.body, post.text)
        self.assertEqual(LocalizedRevision.objects.filter(text__post=post).count(), 1)
        url = reverse("content-post-detail", args=[post.pk])
        pending = self.client.patch(
            url, {"title": "Reviewed article"}, content_type="application/json", **self.headers(editor=False)
        )
        self.assertEqual(pending.status_code, 200)
        revision = pending.json()["editorial_revision_id"]
        concurrent = self.client.patch(
            url, {"title": "Competing edit"}, content_type="application/json", **self.headers(editor=False)
        )
        self.assertEqual(concurrent.status_code, 200)
        stale_id = concurrent.json()["editorial_revision_id"]
        self.assertEqual(self.act(stale_id, "submit").status_code, 200)
        self.assertContains(self.client.get(path), "Original")
        self.assertEqual(self.act(revision, "publish").status_code, 409)
        self.assertEqual(self.act(revision, "submit").status_code, 200)
        self.assertEqual(self.act(revision, "approve", confirm_language=True).status_code, 400)
        approval = self.act(revision, "approve", confirm_language=True, content_language="uk", mixed_language=True)
        self.assertEqual(approval.status_code, 200, approval.content)
        self.assertEqual(self.act(revision, "publish").status_code, 200)
        self.assertEqual(self.act(stale_id, "approve", confirm_language=True, content_language="uk").status_code, 409)
        self.assertContains(self.client.get(path), "Reviewed article")
        publication = SitePostPublication.objects.get(post=post)
        self.assertEqual(publication.canonical_path, path)
        self.assertEqual(publication.approval.reviewed_by_id, self.release_editor.pk)
        self.assertTrue(publication.approval.provenance["mixed_language"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            Post.objects.filter(pk=post.pk).update(title="Direct override")

    def test_first_publication_gate_and_role_preserve_api_shape(self):
        response = self.client.post(
            reverse("content-post-list-create"),
            {"title": "New article", "text": "<p>Draft content</p>", "rubric": self.rubric.pk, "status": True},
            **self.headers(editor=False),
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertFalse(body["published"])
        self.assertEqual(body["url"], "")
        post = Post.objects.get(pk=body["id"])
        path = post.get_absolute_url()
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get(reverse("gallery", args=[post.pk])).status_code, 404)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Post.objects.filter(pk=post.pk).update(status=True)
        revision_id = body["editorial_revision_id"]
        unauthorized = self.client.post(
            reverse("content-translation-action", args=[revision_id]),
            {"action": "publish"},
            **self.headers(editor=False),
        )
        self.assertEqual(unauthorized.status_code, 403)
        self.assertEqual(self.act(revision_id, "submit").status_code, 200)
        self.assertEqual(
            self.act(revision_id, "approve", confirm_language=True, content_language="uk").status_code, 200
        )
        self.assertEqual(self.act(revision_id, "publish").status_code, 200)
        self.assertContains(self.client.get(path), "Draft content")
        self.assertEqual(self.act(revision_id, "unpublish").status_code, 200)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.act(revision_id, "publish").status_code, 200)
        self.assertContains(self.client.get(path), "Draft content")
