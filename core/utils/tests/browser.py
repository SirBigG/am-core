import os
from unittest import skipUnless

from django.contrib.staticfiles.testing import StaticLiveServerTestCase


@skipUnless(os.getenv("CORE_BROWSER_WEBDRIVER_URL"), "Requires an external Chrome WebDriver")
class ExternalBrowserTestCase(StaticLiveServerTestCase):
    host = os.getenv("CORE_BROWSER_LIVE_HOST", "127.0.0.1")

    def start_browser(self, *, timeout=20, page_load_strategy="eager"):
        from selenium import webdriver

        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")
        options.page_load_strategy = page_load_strategy
        driver = webdriver.Remote(
            command_executor=os.environ["CORE_BROWSER_WEBDRIVER_URL"],
            options=options,
        )
        self.addCleanup(driver.quit)
        driver.set_page_load_timeout(timeout)
        return driver
