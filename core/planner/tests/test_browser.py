from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse

from core.planner.maps import farm_today
from core.planner.models import Farm, Planting, Plot, Zone
from core.utils.tests.browser import ExternalBrowserTestCase


class PlannerBrowserCheck(ExternalBrowserTestCase):
    def authenticated_browser(self, user):
        self.client.force_login(user)
        driver = self.start_browser(timeout=12)
        driver.set_window_size(420, 810)
        driver.get(self.live_server_url + "/static/posts/planner.css")
        cookie = self.client.cookies[settings.SESSION_COOKIE_NAME]
        driver.add_cookie({"name": cookie.key, "value": cookie.value})
        return driver

    def open_zone_settings(self, driver, wait):
        from selenium.webdriver.common.by import By
        from selenium.webdriver.common.keys import Keys

        trigger = wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "[data-zone-open]"))
        assert not driver.find_element(By.CSS_SELECTOR, "[data-zone-panel-body]").is_displayed()
        trigger.send_keys(Keys.ENTER)
        wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "[data-zone-panel-body]").is_displayed())

    def navigate_section(self, driver, path):
        from selenium.webdriver.common.by import By

        links = driver.find_elements(By.CSS_SELECTOR, f"nav a[href='{path}']")
        if not any(link.is_displayed() for link in links):
            driver.find_element(By.CSS_SELECTOR, "[data-planner-mobile-menu] > summary").click()
            links = driver.find_elements(By.CSS_SELECTOR, f"nav a[href='{path}']")
        next(link for link in links if link.is_displayed()).click()

    def test_mobile_map_care_keyboard_error_and_saved_context(self):
        from selenium.webdriver.common.by import By
        from selenium.webdriver.common.keys import Keys
        from selenium.webdriver.support.ui import Select, WebDriverWait

        user = get_user_model().objects.create_user("browser-garden@example.test")
        farm = Farm.objects.create(owner=user, name="Мобільний город")
        plot = Plot.objects.create(farm=farm, name="Ділянка", width=8, height=6)
        zone = Zone.objects.create(
            plot=plot,
            name="Грядка з морквою",
            geometry={"shape": "polygon", "points": [[0, 0], [8, 0], [8, 2], [3, 2], [3, 6], [0, 6]]},
        )
        driver = self.authenticated_browser(user)
        href = self.live_server_url + reverse("planner:map", args=[farm.pk, plot.pk])
        driver.get(href)
        wait = WebDriverWait(driver, 10)
        wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "canvas").is_displayed())
        assert driver.execute_script(
            "return document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )
        assert driver.execute_script("return document.documentElement.clientWidth") < 500
        initial_scale, expanded_scale, restored_scale, captured_pointers = driver.execute_script("""
            const canvas = document.querySelector('[data-planner-map] canvas');
            const scale = document.querySelector('[data-map-scale]');
            const bounds = canvas.getBoundingClientRect();
            const {setPointerCapture} = canvas;
            const touch = (type, pointerId, offset) => canvas.dispatchEvent(new PointerEvent(type, {
                pointerId, pointerType: 'touch', isPrimary: pointerId === 1,
                clientX: bounds.left + bounds.width / 2 + offset,
                clientY: bounds.top + bounds.height / 2,
            }));
            const initial = scale.textContent;
            // Synthetic events do not register active pointers for browser capture.
            const captured = [];
            canvas.setPointerCapture = (pointerId) => captured.push(pointerId);
            try {
                touch('pointerdown', 2, -50);
                touch('pointerup', 2, -50);
                touch('pointerdown', 1, -25);
                touch('pointerdown', 2, 25);
                touch('pointermove', 2, 75);
                const expanded = scale.textContent;
                touch('pointermove', 2, 25);
                const restored = scale.textContent;
                touch('pointerup', 2, 25);
                touch('pointerup', 1, -25);
                return [initial, expanded, restored, captured];
            } finally {
                canvas.setPointerCapture = setPointerCapture;
            }
            """)
        assert expanded_scale != initial_scale
        assert restored_scale == initial_scale
        assert captured_pointers == [1, 2]
        assert driver.current_url == href
        wheel = driver.execute_script("""
            const canvas = document.querySelector('[data-planner-map] canvas');
            const scale = document.querySelector('[data-map-scale]');
            const bounds = canvas.getBoundingClientRect();
            const event = new WheelEvent('wheel', {deltaY: -120, cancelable: true,
                clientX: bounds.left + bounds.width / 2, clientY: bounds.top + bounds.height / 2});
            const initial = scale.textContent;
            canvas.dispatchEvent(event);
            const zoomed = scale.textContent;
            document.querySelector('[data-map-change="reset"]').click();
            return {initial, zoomed, reset: scale.textContent, prevented: event.defaultPrevented};
        """)
        assert wheel["initial"] != wheel["zoomed"]
        assert wheel["initial"] == wheel["reset"]
        assert wheel["prevented"]
        driver.find_element(By.CSS_SELECTOR, "[data-map-change='in']").click()
        driver.find_element(By.CSS_SELECTOR, "[data-map-browser] summary").send_keys(Keys.ENTER)
        link = driver.find_element(By.CSS_SELECTOR, f"[data-planner-zone='{zone.pk}']")
        link.send_keys(Keys.ENTER)
        self.open_zone_settings(driver, wait)
        wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "#selected-zone a.ag-btn--primary")).click()
        note = wait.until(lambda web: web.find_element(By.ID, "id_note"))
        for kind in ("water", "inspect", "note", "water"):
            Select(driver.find_element(By.ID, "id_kind")).select_by_value(kind)
            assert not driver.find_elements(By.ID, "id_whole_part")
            assert not driver.find_elements(By.ID, "id_allow_overlap")
        note.send_keys("Перевірка з телефону")
        submit = driver.find_element(By.CSS_SELECTOR, "button[type='submit']")
        assert submit.is_enabled()
        driver.set_window_size(420, 570)
        driver.execute_script("arguments[0].scrollIntoView({block:'center', behavior:'instant'})", submit)
        wait.until(
            lambda web: web.execute_script(
                "const r=arguments[0].getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight", submit
            )
        )
        future = (farm_today(farm) + timedelta(days=1)).isoformat()
        driver.execute_script("document.getElementById('id_happened_on').value = arguments[0]", future)
        submit.click()
        wait.until(lambda web: web.find_element(By.CSS_SELECTOR, ".errorlist").is_displayed())
        assert farm.growing_events.count() == 0
        assert driver.find_element(By.ID, "id_note").get_attribute("value") == "Перевірка з телефону"
        driver.execute_script(
            "document.getElementById('id_happened_on').value = arguments[0]", farm_today(farm).isoformat()
        )
        submit = driver.find_element(By.CSS_SELECTOR, "button[type='submit']")
        driver.execute_script("arguments[0].scrollIntoView({block:'center', behavior:'instant'})", submit)
        submit.click()
        wait.until(lambda web: "#selected-zone" in web.current_url)
        assert f"zone={zone.pk}" in driver.current_url
        assert farm.growing_events.get().note == "Перевірка з телефону"
        driver.set_window_size(1320, 900)
        driver.get(href)
        wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "canvas").rect["width"] > 500)
        driver.get(f"{href}?zone={zone.pk}#selected-zone")
        self.open_zone_settings(driver, wait)
        wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "#selected-zone a.ag-btn--primary")).click()
        wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "[data-planner-fact-dialog][open]").is_displayed())
        for kind in ("water", "inspect", "note"):
            Select(driver.find_element(By.ID, "id_kind")).select_by_value(kind)
            assert not driver.find_elements(By.ID, "id_whole_part")
            assert not driver.find_elements(By.ID, "id_allow_overlap")

    def test_selectable_planting_fact_fields_follow_kind(self):
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import Select, WebDriverWait

        user = get_user_model().objects.create_user("browser-fact-kind@example.test")
        farm = Farm.objects.create(owner=user, name="Город")
        planting = farm.plantings.create(title="Розсада", crop_name="Огірок", status=Planting.Status.ACTIVE)
        driver = self.authenticated_browser(user)
        driver.set_window_size(390, 810)
        driver.get(self.live_server_url + reverse("planner:planting-fact", args=[farm.pk, planting.pk]))
        wait = WebDriverWait(driver, 10)
        kind = Select(wait.until(lambda web: web.find_element(By.ID, "id_kind")))
        whole = driver.find_element(By.ID, "id_whole_part")
        overlap = driver.find_element(By.ID, "id_allow_overlap")
        for action in ("water", "transplant", "inspect", "transplant", "note"):
            kind.select_by_value(action)
            visible = action == "transplant"
            assert whole.is_displayed() == visible
            assert whole.is_enabled() == visible
            assert overlap.is_displayed() == visible
            assert overlap.is_enabled() == visible

    def test_zone_edit_keeps_selected_map_and_viewport_at_both_widths(self):
        from selenium.webdriver.common.action_chains import ActionChains
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait

        user = get_user_model().objects.create_user("browser-map@example.test")
        farm = Farm.objects.create(owner=user, name="Город")
        plot = Plot.objects.create(farm=farm, name="Ділянка", width=12, height=9)
        zone = Zone.objects.create(
            plot=plot,
            name="Кругла грядка",
            geometry={"shape": "circle", "points": [[5, 5], [6, 5]]},
        )
        driver = self.authenticated_browser(user)
        wait = WebDriverWait(driver, 10)
        map_path = reverse("planner:map", args=[farm.pk, plot.pk])
        edit_path = reverse("planner:zone-edit", args=[farm.pk, plot.pk, zone.pk])
        tasks_path = reverse("planner:tasks", args=[farm.pk])
        plots_path = reverse("planner:plots", args=[farm.pk])
        day = "2025-03-16"
        expected = {"on": [day], "zone": [str(zone.pk)]}
        for width, new_edge in ((420, 6.5), (1320, 7.0)):
            with self.subTest(width=width):
                driver.set_window_size(width, 810)
                driver.get(f"{self.live_server_url}{map_path}?on={day}&zone={zone.pk}#selected-zone")
                wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "canvas").is_displayed())
                driver.find_element(By.CSS_SELECTOR, "[data-map-change='in']").click()
                assert not driver.find_elements(By.CSS_SELECTOR, "[data-map-change='right']")
                viewport = """
                    const map = document.querySelector('[data-planner-map]');
                    return sessionStorage.getItem('agromega.planner.viewport.' + map.dataset.mapKey);
                """
                zoomed_view = driver.execute_script(viewport)
                canvas = driver.find_element(By.CSS_SELECTOR, "[data-planner-map] canvas")
                ActionChains(driver).move_to_element(canvas).click_and_hold().move_by_offset(
                    -35, -20
                ).release().perform()
                saved_view = driver.execute_script(viewport)
                assert saved_view != zoomed_view
                canvas_rect = canvas.rect
                self.open_zone_settings(driver, wait)
                assert canvas.rect == canvas_rect
                assert driver.execute_script(viewport) == saved_view
                driver.find_element(By.CSS_SELECTOR, f"#selected-zone a[href^='{edit_path}']").click()
                wait.until(lambda web: urlsplit(web.current_url).path == edit_path)
                assert driver.execute_script(viewport) == saved_view
                coordinates = driver.find_element(By.ID, "id_coordinates")
                coordinates.clear()
                coordinates.send_keys(f"5; 5\n{new_edge}; 5")
                submit = driver.find_element(By.CSS_SELECTOR, "form[data-planner-edit] button[type='submit']")
                driver.execute_script("arguments[0].scrollIntoView({block:'center', behavior:'instant'})", submit)
                submit.click()
                wait.until(lambda web: urlsplit(web.current_url).fragment == "selected-zone")
                assert parse_qs(urlsplit(driver.current_url).query) == expected
                assert driver.execute_script(viewport) == saved_view
                assert driver.execute_script("return window.innerWidth") == width
                wait.until(
                    lambda web: web.switch_to.active_element == web.find_element(By.CSS_SELECTOR, "[data-zone-open]")
                )
                self.open_zone_settings(driver, wait)
                driver.find_element(By.CSS_SELECTOR, "[data-zone-close]").click()
                assert driver.switch_to.active_element == driver.find_element(By.CSS_SELECTOR, "[data-zone-open]")
                assert not driver.find_element(By.CSS_SELECTOR, "[data-zone-panel-body]").is_displayed()
                self.open_zone_settings(driver, wait)
                assert driver.execute_script(viewport) == saved_view
                zone.refresh_from_db()
                assert zone.geometry["points"][1] == [new_edge, 5]
                driver.find_element(By.CSS_SELECTOR, "[data-zone-close]").click()
                self.navigate_section(driver, tasks_path)
                wait.until(lambda web: urlsplit(web.current_url).path == tasks_path)
                self.navigate_section(driver, plots_path)
                wait.until(lambda web: urlsplit(web.current_url).path == map_path)
                wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "[data-zone-open]").is_displayed())
                assert not driver.find_element(By.CSS_SELECTOR, "[data-zone-panel-body]").is_displayed()
                assert driver.execute_script(viewport) == saved_view
                assert driver.find_element(By.ID, "id_on").get_attribute("value") == day
