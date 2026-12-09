from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.authtoken.models import Token

from core.classifier.models import Category
from core.posts.localized_models import LocalizedRevision, OriginalArticle
from core.posts.models import Post
from core.posts.publication_checks import PostPublicationApproval, SitePostPublication, material_digest
from core.utils.tests.factories import PostFactory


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
        stranger = get_user_model().objects.create(email="stranger@example.test", is_active=True)
        token = Token.objects.create(user=stranger)
        listing = self.client.get(
            reverse("content-post-list-create"), headers={"authorization": f"Token {token.key}"}
        ).json()
        self.assertNotIn(post.pk, {record["id"] for record in listing["results"]})
        results = self.client.get(reverse("post-autocomplete"), {"q": "New article"}).json()["results"]
        self.assertNotIn(str(post.pk), {result["id"] for result in results})
        with self.assertRaises(CommandError):
            call_command("check_original_editorial_rollback")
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
        legacy_url = reverse("content-post-detail", args=[post.pk])
        for endpoint in (legacy_url, f"/api/user/posts/{post.pk}/"):
            self.client.force_login(self.author)
            response = self.client.patch(
                endpoint, {"status": False}, content_type="application/json", **self.headers(editor=False)
            )
            self.client.logout()
            self.assertEqual(response.status_code, 403, response.content)
        self.assertContains(self.client.get(path), "Draft content")
        self.assertTrue(SitePostPublication.objects.get(post=post).enabled)
        response = self.client.patch(legacy_url, {"status": False}, content_type="application/json", **self.headers())
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(response.json()["published"])
        self.assertFalse(SitePostPublication.objects.get(post=post).enabled)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.act(revision_id, "publish").status_code, 200)
        self.assertTrue(SitePostPublication.objects.get(post=post).enabled)
        self.assertEqual(self.act(revision_id, "unpublish").status_code, 200)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.act(revision_id, "publish").status_code, 200)
        self.assertContains(self.client.get(path), "Draft content")

    def test_publishing_after_taxonomy_movement_reuses_the_original_publication(self):
        post = PostFactory(title="Original", text="Before", publisher=self.author, rubric=self.rubric)
        old_url = post.get_absolute_url()
        endpoint = reverse("content-post-detail", args=[post.pk])

        def publish_changed(data):
            result = self.client.patch(endpoint, data, content_type="application/json", **self.headers(editor=False))
            revision_id = result.json()["editorial_revision_id"]
            self.assertEqual(self.act(revision_id, "submit").status_code, 200)
            self.assertEqual(
                self.act(revision_id, "approve", confirm_language=True, content_language="uk").status_code, 200
            )
            self.assertEqual(self.act(revision_id, "publish").status_code, 200)
            return revision_id

        publish_changed(
            {
                "text": '<h2 id="diagram">Diagram</h2><p><img src="/media/diagram.jpg" alt="Diagram"></p><a href="#diagram">View</a>'
            }
        )
        self.assertContains(self.client.get(old_url), 'src="/media/diagram.jpg"')
        self.assertContains(self.client.get(old_url), 'href="#diagram"')
        old_publication = SitePostPublication.objects.get(post=post)
        destination = Category.objects.create(value="Orchard", slug="editorial-orchard", parent=self.rubric.parent)
        last_id = publish_changed({"rubric": destination.pk, "review_original": True})
        post.refresh_from_db()
        self.assertNotEqual(post.absolute_url, old_url)
        self.assertRedirects(self.client.get(old_url), post.absolute_url, status_code=301)
        current = SitePostPublication.objects.get(post=post)
        self.assertEqual(
            (current.pk, current.canonical_path, current.category_id),
            (old_publication.pk, post.absolute_url, destination.pk),
        )

        foreign = Site.objects.create(domain="foreign-original.example.test", name="Foreign")
        SitePostPublication.objects.create(
            site=foreign,
            post=post,
            approval=current.approval,
            category=destination,
            canonical_path=post.absolute_url,
            content_locale="uk",
            publish_at=current.publish_at,
            enabled=True,
        )
        self.assertEqual(self.act(last_id, "unpublish").status_code, 403)
        withdrawal = self.client.patch(
            endpoint, {"status": False}, content_type="application/json", **self.headers(editor=False)
        )
        self.assertEqual(withdrawal.status_code, 403)
        post.refresh_from_db()
        self.assertTrue(post.status)

    def test_owner_can_delete_a_first_draft_but_cannot_delete_public_articles(self):
        post = PostFactory(title="Legacy original", text="Text", publisher=self.author, rubric=self.rubric)
        path = post.get_absolute_url()
        response = self.client.post(
            reverse("content-post-list-create"),
            {"title": "Disposable draft", "text": "Draft content", "rubric": self.rubric.pk},
            **self.headers(editor=False),
        )
        self.assertEqual(response.status_code, 201)
        draft_id = response.json()["id"]
        self.client.force_login(self.author)
        self.assertEqual(self.client.delete(f"/api/user/posts/{post.pk}/").status_code, 403)
        self.assertContains(self.client.get(path), "Legacy original")
        self.assertEqual(self.client.delete(f"/api/user/posts/{draft_id}/").status_code, 204)
        self.assertFalse(Post.objects.filter(pk=draft_id).exists())

    def test_each_published_revision_has_its_own_immutable_review_evidence(self):
        post = PostFactory(title="Original", text="Same text", publisher=self.author, rubric=self.rubric)
        endpoint = reverse("content-post-detail", args=[post.pk])
        for mixed_language in (False, True):
            proposed = self.client.patch(
                endpoint, {"review_original": True}, content_type="application/json", **self.headers(editor=False)
            )
            revision_id = proposed.json()["editorial_revision_id"]
            self.assertEqual(self.act(revision_id, "submit").status_code, 200)
            approved = self.act(
                revision_id, "approve", confirm_language=True, content_language="uk", mixed_language=mixed_language
            )
            self.assertEqual(approved.status_code, 200)
            self.assertEqual(self.act(revision_id, "publish").status_code, 200)
            publication = SitePostPublication.objects.get(post=post)
            self.assertEqual(publication.approval.original_revision_id, revision_id)
            self.assertIs(publication.approval.provenance["mixed_language"], mixed_language)
        evidence = PostPublicationApproval.objects.filter(post=post).order_by("pk")
        self.assertEqual(evidence.count(), 2)
        self.assertEqual(evidence.first().content_digest, evidence.last().content_digest)
        self.assertEqual(self.act(revision_id, "publish").status_code, 200)
        self.assertEqual(evidence.count(), 2)

        with (
            self.assertRaisesMessage(IntegrityError, "Original approval must match its exact reviewed revision"),
            transaction.atomic(),
        ):
            PostPublicationApproval.objects.create(
                post=post,
                original_revision_id=revision_id,
                content_locale="es",
                content_digest=material_digest(post),
                reviewed_by=self.release_editor,
                reviewed_at=publication.approval.reviewed_at,
                language_verified=True,
                provenance={},
            )

    def test_database_requires_review_before_direct_original_can_become_public(self):
        fields = {"title": "Direct import", "text": "Private text", "publisher": self.author, "rubric": self.rubric}
        with (
            self.assertRaisesMessage(IntegrityError, "Create original articles as private drafts"),
            transaction.atomic(),
        ):
            Post.objects.create(status=True, **fields)
        post = Post.objects.create(**fields)
        path = post.get_absolute_url()
        self.assertFalse(post.status)
        self.assertFalse(OriginalArticle.objects.filter(post=post).exists())
        self.assertEqual(self.client.get(path).status_code, 404)
        with self.assertRaises(CommandError):
            call_command("check_original_editorial_rollback")
        with self.assertRaisesMessage(IntegrityError, "Publish an approved original revision"), transaction.atomic():
            Post.objects.filter(pk=post.pk).update(status=True)
        response = self.client.patch(
            reverse("content-post-detail", args=[post.pk]),
            {"review_original": True},
            content_type="application/json",
            **self.headers(editor=False),
        )
        revision_id = response.json()["editorial_revision_id"]
        self.assertEqual(self.client.get(path).status_code, 404)
        for action in ("submit", "approve", "publish"):
            self.assertEqual(
                self.act(revision_id, action, confirm_language=True, content_language="uk").status_code, 200
            )
        self.assertContains(self.client.get(path), "Private text")
