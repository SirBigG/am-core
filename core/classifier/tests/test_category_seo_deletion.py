from django.contrib.auth.models import Permission
from django.contrib.sites.models import Site
from django.test import TestCase, override_settings
from django.urls import reverse

from core.classifier.models import Category, CategoryHub, CategorySEOConfiguration
from core.classifier.publication_checks import SiteCategoryConfiguration
from core.utils.tests.factories import CategoryFactory, StaffUserFactory


@override_settings(SITE_ID=1)
class CategorySEODeletionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor = StaffUserFactory()
        cls.actor.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="classifier", codename__in=("view_category", "delete_category")
            )
        )
        cls.superuser = StaffUserFactory(is_superuser=True)
        cls.other_site = Site.objects.create(domain="other.test", name="Other")

    def delete_category(self, category):
        return self.client.post(reverse("admin:classifier_category_delete", args=[category.pk]), {"post": "yes"})

    def delete_tree(self, root):
        return self.client.post(
            reverse("admin:classifier_category_changelist"),
            {"action": "delete_selected", "_selected_action": [root.pk], "post": "yes"},
        )

    def configure(self, category, site_id=1):
        return CategorySEOConfiguration.objects.create(site_id=site_id, category=category, locale="en")

    def test_staff_can_delete_a_category_before_and_after_seo_configuration(self):
        self.client.force_login(self.actor)
        self.assertEqual(self.delete_category(CategoryFactory()).status_code, 302)
        category = CategoryFactory()
        config = self.configure(category)
        self.assertEqual(self.delete_category(category).status_code, 302)
        self.assertFalse(Category.objects.filter(pk=category.pk).exists())
        self.assertFalse(CategorySEOConfiguration.objects.filter(pk=config.pk).exists())

    def test_staff_can_delete_a_subtree_with_current_site_seo_records(self):
        self.client.force_login(self.actor)
        root = CategoryFactory()
        child = CategoryFactory(parent=root)
        leaf = CategoryFactory(parent=child)
        configs = [self.configure(category).pk for category in (root, child, leaf)]
        unrelated = self.configure(CategoryFactory())
        self.assertEqual(self.delete_tree(root).status_code, 302)
        self.assertFalse(Category.objects.filter(pk__in=[root.pk, child.pk, leaf.pk]).exists())
        self.assertFalse(CategorySEOConfiguration.objects.filter(pk__in=configs).exists())
        self.assertTrue(CategorySEOConfiguration.objects.filter(pk=unrelated.pk).exists())

    def test_superuser_can_delete_a_global_category_but_cannot_directly_delete_its_seo(self):
        self.client.force_login(self.superuser)
        category = CategoryFactory()
        config = self.configure(category)
        other = self.configure(category, self.other_site.pk)
        response = self.client.post(
            reverse("admin:classifier_categoryseoconfiguration_delete", args=[config.pk]), {"post": "yes"}
        )
        self.assertEqual(response.status_code, 403)
        self.client.post(
            reverse("admin:classifier_categoryseoconfiguration_changelist"),
            {"action": "delete_selected", "_selected_action": [config.pk], "post": "yes"},
        )
        self.assertTrue(CategorySEOConfiguration.objects.filter(pk=config.pk).exists())
        self.assertEqual(self.delete_category(category).status_code, 302)
        self.assertFalse(CategorySEOConfiguration.objects.filter(pk__in=[config.pk, other.pk]).exists())

    def test_staff_without_category_delete_and_staff_on_another_site_are_denied(self):
        root = CategoryFactory()
        child = CategoryFactory(parent=root)
        local = self.configure(root)
        remote = self.configure(child, self.other_site.pk)
        self.client.force_login(StaffUserFactory())
        self.assertEqual(self.delete_category(root).status_code, 403)
        self.client.force_login(self.actor)
        self.assertEqual(self.delete_category(child).status_code, 403)
        self.assertEqual(self.delete_tree(root).status_code, 403)
        self.assertEqual(CategorySEOConfiguration.objects.filter(pk__in=[local.pk, remote.pk]).count(), 2)

    def test_related_model_permissions_and_protected_objects_still_block_deletion(self):
        self.client.force_login(self.actor)
        category = CategoryFactory()
        self.configure(category)
        CategoryHub.objects.create(category=category)
        self.assertEqual(self.delete_category(category).status_code, 403)
        self.client.force_login(self.superuser)
        SiteCategoryConfiguration.objects.create(
            category=category, site_id=1, content_locale="en", canonical_path="/en/protected/"
        )
        response = self.delete_category(category)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["protected"])
        self.assertTrue(Category.objects.filter(pk=category.pk).exists())
