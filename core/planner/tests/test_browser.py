import os
from datetime import timedelta
from shutil import which
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service
from selenium.webdriver.support.ui import WebDriverWait

from core.planner.maps import farm_today
from core.planner.models import Farm, Plot, Zone


@skipUnless(
    os.environ.get("PLANNER_BROWSER_TEST") == "1" and which("geckodriver"),
    "Set PLANNER_BROWSER_TEST=1 with Firefox and geckodriver available.",
)
class PlannerBrowserCheck(StaticLiveServerTestCase):
    def test_mobile_map_care_keyboard_error_and_saved_context(self):
        user = get_user_model().objects.create_user("browser-garden@example.test")
        farm = Farm.objects.create(owner=user, name="Мобільний город")
        plot = Plot.objects.create(farm=farm, name="Ділянка", width=8, height=6)
        zone = Zone.objects.create(
            plot=plot,
            name="Грядка з морквою",
            geometry={"shape": "polygon", "points": [[0, 0], [8, 0], [8, 2], [3, 2], [3, 6], [0, 6]]},
        )
        self.client.force_login(user)
        options = Options()
        options.add_argument("-headless")
        options.page_load_strategy = "eager"
        driver = webdriver.Firefox(options=options, service=Service(which("geckodriver")))
        self.addCleanup(driver.quit)
        driver.set_page_load_timeout(12)
        driver.set_window_size(420, 810)
        driver.get(self.live_server_url + "/static/posts/planner.css")
        cookie = self.client.cookies[settings.SESSION_COOKIE_NAME]
        driver.add_cookie({"name": cookie.key, "value": cookie.value})
        href = self.live_server_url + reverse("planner:map", args=[farm.pk, plot.pk])
        driver.get(href)
        wait = WebDriverWait(driver, 10)
        wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "canvas").is_displayed())
        assert driver.execute_script(
            "return document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )
        assert driver.execute_script("return document.documentElement.clientWidth") < 500
        driver.find_element(By.CSS_SELECTOR, "[data-map-change='in']").click()
        link = driver.find_element(By.CSS_SELECTOR, f"[data-planner-zone='{zone.pk}']")
        link.send_keys(Keys.ENTER)
        wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "#selected-zone a.btn-success")).click()
        note = wait.until(lambda web: web.find_element(By.ID, "id_note"))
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
        driver.find_element(By.CSS_SELECTOR, "button[type='submit']").click()
        wait.until(lambda web: "#selected-zone" in web.current_url)
        assert f"zone={zone.pk}" in driver.current_url
        assert farm.growing_events.get().note == "Перевірка з телефону"
        driver.set_window_size(1320, 900)
        driver.get(href)
        wait.until(lambda web: web.find_element(By.CSS_SELECTOR, "canvas").rect["width"] > 500)
        print(
            "Planner Firefox: mobile keyboard selection, error recovery, retained map context, desktop canvas passed."
        )
