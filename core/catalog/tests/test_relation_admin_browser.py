"""Real browser smoke test for the relation publication workflow."""

from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.conf import settings
from django.db import connection
from django.urls import reverse

from core.catalog.relations import RelationRecord, RelationRelease
from core.utils.tests.browser import ExternalBrowserTestCase

from . import test_relation_admin


class RelationAdminBrowserTests(ExternalBrowserTestCase):
    editor = staticmethod(test_relation_admin.RelationAdminTests.editor)
    publication_fixture = test_relation_admin.RelationAdminTests.publication_fixture
    publication_rights = test_relation_admin.RelationAdminTests.publication_rights

    def setUp(self):
        import_module("core.catalog.migrations.0005_relation_definitions").bootstrap(
            apps, SimpleNamespace(connection=connection)
        )
        test_relation_admin.RelationAdminTests.setUp(self)
        self.publication_fixture()
        self.publication_rights(review=True, publish=True)

    def test_browser_create_edit_publish_archive_reverse(self):
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support import expected_conditions as ec
        from selenium.webdriver.support.ui import Select, WebDriverWait

        driver = self.start_browser(page_load_strategy="normal")
        wait = WebDriverWait(driver, 15)
        driver.get(self.live_server_url + reverse("admin:login"))
        cookie = self.client.cookies[settings.SESSION_COOKIE_NAME]
        driver.add_cookie({"name": cookie.key, "value": cookie.value, "path": "/"})
        driver.get(self.live_server_url + self.add_url)

        def choose(role, text):
            field = driver.find_element(By.ID, f"id_role_{role}")
            widget = wait.until(lambda browser: field.find_element(By.XPATH, "following-sibling::span"))
            widget.click()
            search = wait.until(
                ec.visibility_of_element_located((By.CSS_SELECTOR, ".select2-container--open .select2-search__field"))
            )
            search.send_keys(text)
            option = wait.until(
                ec.element_to_be_clickable(
                    (By.XPATH, f"//li[contains(@class, 'select2-results__option') and contains(., '{text}')]")
                )
            )
            option.click()

        choose("crop", "Fixture crop")
        choose("cultivar", "Fixture cultivar")
        driver.find_element(By.ID, "id_schema").find_element(By.XPATH, "ancestor::form").find_element(
            By.TAG_NAME, "button"
        ).click()
        action_field = wait.until(ec.presence_of_element_located((By.ID, "action_action")))
        record = RelationRecord.objects.get()
        payload = driver.find_element(By.ID, "id_payload")
        payload.clear()
        payload.send_keys('{"browser": true}')
        driver.find_element(By.ID, "id_schema").find_element(By.XPATH, "ancestor::form").find_element(
            By.TAG_NAME, "button"
        ).click()
        wait.until(ec.staleness_of(action_field))
        wait.until(ec.presence_of_element_located((By.ID, "action_action")))
        self.assertEqual(record.revisions.count(), 2)
        for action in ("submit", "approve", "publish", "archive"):
            field = wait.until(ec.presence_of_element_located((By.ID, "action_action")))
            Select(field).select_by_value(action)
            if action in {"approve", "publish"}:
                Select(driver.find_element(By.ID, "action_content_locale")).select_by_value("uk")
            field.find_element(By.XPATH, "ancestor::form").find_element(By.TAG_NAME, "button").click()
            wait.until(ec.staleness_of(field))
            if action == "archive":
                wait.until(ec.invisibility_of_element_located((By.ID, "action_action")))
            else:
                wait.until(ec.presence_of_element_located((By.ID, "action_action")))
            self.assertNotIn("errorlist", driver.page_source)
        record.refresh_from_db()
        self.assertTrue(record.archived)
        self.assertFalse(RelationRelease.objects.get(record=record).enabled)
        driver.get(self.live_server_url + reverse("admin:catalog_relation_participant", args=[self.crop_entity.pk]))
        wait.until(ec.presence_of_element_located((By.LINK_TEXT, f"cultivar_of · {record.pk}")))
