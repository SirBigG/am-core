import json
import re
from types import SimpleNamespace
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse


class NewsResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload or {}

    def json(self):
        return self.payload


@override_settings(API_HOST="https://api.example.com")
class NewsListViewTests(TestCase):
    def setUp(self):
        cache.clear()

    @patch("core.news.client.requests.get")
    def test_renders_news_list_from_api(self, mocked_get):
        mocked_get.return_value = NewsResponse(
            payload={
                "items": [
                    {
                        "data": {
                            "title": "Market update",
                            "image": "https://cdn.example.com/news.webp",
                            "link": "https://example.com/news",
                        },
                        "created": "2026-05-12",
                    }
                ],
                "previous": None,
                "next": "https://api.example.com/news?page=2",
            }
        )

        response = self.client.get(reverse("news:news-list"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "news/list.html")
        self.assertEqual(len(response.context["object_list"]), 1)
        self.assertTrue(response.context["page_obj"]["has_next"])
        mocked_get.assert_called_once_with("https://api.example.com/news", timeout=(1.5, 3.0))

    @patch("core.news.client.requests.get")
    def test_renders_empty_list_when_api_fails(self, mocked_get):
        mocked_get.return_value = NewsResponse(status_code=500)

        response = self.client.get(reverse("news:news-list"), {"page": 2})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["object_list"], [])

    @patch("core.news.client.requests.get")
    def test_reuses_cached_successful_response(self, mocked_get):
        mocked_get.return_value = NewsResponse(payload={"items": [], "previous": None, "next": None})

        self.client.get(reverse("news:news-list"))
        self.client.get(reverse("news:news-list"))

        mocked_get.assert_called_once()

    @patch("core.news.client.requests.get", side_effect=requests.Timeout)
    def test_renders_empty_list_when_api_times_out(self, mocked_get):
        response = self.client.get(reverse("news:news-list"), {"page": 2})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["object_list"], [])
        mocked_get.assert_called_once()

    @patch("core.news.client.requests.get")
    def test_real_and_out_of_range_pages(self, mocked_get):
        def upstream(url, **kwargs):
            response_page = url.rsplit("page=", 1)[-1]
            if response_page in {"1", "3"}:
                return NewsResponse(
                    payload={
                        "items": [
                            {
                                "data": {"title": f"News on page {response_page}", "link": "https://example.com/news"},
                                "created": "2026-05-12",
                            }
                        ],
                        "previous": "https://api.example.com/news?page=2" if response_page == "3" else None,
                        "next": "https://api.example.com/news?page=2" if response_page == "1" else None,
                    }
                )
            if response_page == "5":
                return NewsResponse(status_code=404)
            return NewsResponse(payload={"items": [], "previous": None, "next": None})

        mocked_get.side_effect = upstream
        url = reverse("news:news-list")
        for number in (1, 3):
            with self.subTest(page=number):
                self.assertContains(self.client.get(url, {"page": number}), f"News on page {number}")
        for number in (4, 5, 999999):
            with self.subTest(page=number):
                response = self.client.get(url, {"page": number})
                self.assertEqual(response.status_code, 404)
                self.assertNotIn("Location", response.headers)

    @patch("core.news.client.requests.get")
    def test_invalid_page_numbers_are_rejected_locally(self, mocked_get):
        url = reverse("news:news-list")
        for invalid in ("0", "-1", "two", "2&category=10"):
            with self.subTest(page=invalid):
                self.assertEqual(self.client.get(url, {"page": invalid}).status_code, 404)
        mocked_get.assert_not_called()


@override_settings(API_HOST="https://api.example.com", HOST="https://example.com")
class NewsDetailViewTests(TestCase):
    def setUp(self):
        cache.clear()

    @patch("core.news.client.requests.get")
    def test_renders_news_detail_from_api(self, mocked_get):
        mocked_get.return_value = NewsResponse(
            payload={
                "title": "Market update",
                "description": "<p>News body</p>",
                "image": "",
                "created": "2026-05-12",
            }
        )

        response = self.client.get(reverse("news:news-detail", kwargs={"slug": "market-update", "pk": 12}))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "news/detail.html")
        self.assertEqual(response.context["object"]["title"], "Market update")
        self.assertEqual(response.context["object"]["url"], "https://example.com/news/market-update-12.html")
        self.assertContains(
            response,
            '<meta content="https://example.com/static/posts/og-default.png" property="og:image">',
            html=True,
        )
        payloads = re.findall(rb'<script type="application/ld\+json">(.*?)</script>', response.content, flags=re.DOTALL)
        structured_data = [json.loads(payload) for payload in payloads]
        news_article = next(data for data in structured_data if data.get("@type") == "NewsArticle")
        self.assertEqual(news_article["headline"], "Market update")
        self.assertEqual(news_article["datePublished"], "2026-05-12")
        mocked_get.assert_called_once_with("https://api.example.com/news/12", timeout=(1.5, 3.0))

    @patch("core.news.client.requests.get")
    def test_returns_404_when_api_returns_not_found(self, mocked_get):
        mocked_get.return_value = SimpleNamespace(status_code=404)

        response = self.client.get(reverse("news:news-detail", kwargs={"slug": "missing", "pk": 404}))

        self.assertEqual(response.status_code, 404)
