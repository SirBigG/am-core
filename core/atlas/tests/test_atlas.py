import hashlib
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.templatetags.static import static
from django.test import TestCase, override_settings
from django.urls import reverse

from core.atlas.geometry import CURRENT_GEOMETRY_SHA256, CURRENT_GEOMETRY_VERSION, load_geometry_asset
from core.atlas.models import (
    AtlasCrop,
    AtlasObservation,
    AtlasPublicationEvent,
    AtlasRelease,
    AtlasTerritory,
    Metric,
    PeriodKind,
)
from core.atlas.publication import activate_release, withdraw_release
from core.atlas.usda import _convert


@override_settings(ENABLE_ATLAS_NAVIGATION=True, DEBUG=False)
class AtlasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.release = AtlasRelease.objects.create(
            identifier="verified-v1",
            source_name="Test source",
            source_url="https://example.com/data",
            license_name="CC BY",
            license_url="https://example.com/license",
            source_date=date(2026, 12, 21),
            archive_sha256="a" * 64,
            manifest_sha256="b" * 64,
            period_kind=PeriodKind.MARKETING,
            first_year=2005,
            last_year=2024,
            base_year=2024,
            geometry_version=CURRENT_GEOMETRY_VERSION,
            geometry_asset_sha256=CURRENT_GEOMETRY_SHA256,
            verified=True,
        )
        for crop in ["wheat", "barley", "corn"]:
            AtlasCrop.objects.create(
                release=cls.release,
                code=crop,
                source_code=crop,
                group="cereals",
                names={"uk": crop},
                metric_years={Metric.AREA: [2005, 2024]},
            )
        geometry = json.loads(load_geometry_asset(CURRENT_GEOMETRY_SHA256, CURRENT_GEOMETRY_VERSION))
        expected = {"UKR": "UP", "RUS": "RS", "USA": "US"}
        AtlasTerritory.objects.bulk_create(
            [
                AtlasTerritory(
                    release=cls.release,
                    geometry_id=feature["id"],
                    source_code=expected.get(feature["id"], ""),
                    names=feature["names"],
                    expected=feature["id"] in expected,
                )
                for feature in geometry["features"]
            ]
        )
        for country, crop, year, value in [
            ("UKR", "wheat", 2024, 100),
            ("UKR", "wheat", 2023, 50),
            ("UKR", "barley", 2023, 0),
            ("UKR", "barley", 2024, 0),
            ("RUS", "wheat", 2024, 1000),
            ("UKR", "wheat", 2005, 10),
        ]:
            AtlasObservation.objects.create(
                release=cls.release,
                territory=country,
                crop=crop,
                year=year,
                metric=Metric.AREA,
                value=value,
                original_value=str(value),
                original_unit="ha",
            )
        # Complete global crop/year coverage while preserving local gaps and known zeros.
        known = set(cls.release.observations.values_list("crop", "year"))
        AtlasObservation.objects.bulk_create(
            [
                AtlasObservation(
                    release=cls.release,
                    territory="RUS",
                    crop=crop,
                    year=year,
                    metric=Metric.AREA,
                    value=0,
                    original_value="0",
                    original_unit="ha",
                )
                for crop in ("wheat", "barley", "corn")
                for year in range(2005, 2025)
                if (crop, year) not in known
            ]
        )
        cls.release.quality_report = {
            "normalized_rows": cls.release.observations.count(),
            "previous_release_comparison": {"active_release_at_import": None},
        }
        cls.release.save(update_fields=["quality_report"])

    def activate(self, identifier, reason):
        return activate_release(identifier, reason, operator="review-test", approval_reference="CORE-54 test")

    def test_inactive_atlas_does_not_expose_candidates(self):
        self.assertEqual(self.client.get(reverse("atlas:configuration")).status_code, 503)
        self.assertContains(self.client.get(reverse("atlas:index")), "Атлас тимчасово недоступний")

    def test_atlas_uses_shared_site_layout_assets(self):
        self.activate(self.release.identifier, "Test")
        page = self.client.get(reverse("atlas:index"))
        self.assertContains(page, f'<link rel="stylesheet" href="{static("posts/main.css")}">', html=True)
        self.assertContains(page, f'<script defer src="{static("posts/j-index.js")}"></script>', html=True)
        html = page.content.decode()
        self.assertLess(html.index(static("posts/main.css")), html.index(static("posts/atlas.css")))
        self.assertLess(html.index(static("posts/j-index.js")), html.index(static("posts/j-atlas.js")))

    def test_public_map_and_country_share_release_and_partial_rank(self):
        self.activate(self.release.identifier, "Test")
        self.assertEqual(self.client.get(reverse("atlas:index")).status_code, 200)
        params = {"release": self.release.identifier, "metric": "area", "year": 2024}
        response = self.client.get(reverse("atlas:map-data"), params)
        self.assertEqual(response.status_code, 200)
        rows = {row["id"]: row for row in response.json()["territories"]}
        self.assertEqual((rows["UKR"]["known"], rows["UKR"]["expected"], rows["UKR"]["state"]), (2, 3, "partial"))
        self.assertEqual(rows["UKR"]["leaders"], ["wheat"])
        self.assertEqual(rows["RUS"]["leaders"], ["wheat"])
        self.assertTrue(rows["RUS"]["editorial"])
        self.assertFalse(rows["UKR"]["editorial"])
        self.assertEqual(rows["USA"]["state"], "missing")
        details = self.client.get(reverse("atlas:country-data", args=["UKR"]), params).json()
        self.assertEqual(details["release"], response.json()["release"])
        self.assertEqual(Decimal(details["positions"][0]["value"]), Decimal(100))
        self.assertEqual(len(details["history"]), 20)
        self.assertIsNone(details["history"][1]["value"])
        self.assertEqual(details["year_label"], "2024/25")
        self.assertEqual(Decimal(details["history_change"]["absolute"]), Decimal(50))
        self.assertEqual(Decimal(details["history_change"]["percent"]), Decimal(100))
        zero_baseline = self.client.get(
            reverse("atlas:country-data", args=["UKR"]), {**params, "history_crop": "barley"}
        ).json()
        self.assertEqual(zero_baseline["history_change"]["state"], "zero_baseline")
        self.assertIsNone(zero_baseline["history_change"]["percent"])
        crop = self.client.get(reverse("atlas:map-data"), {**params, "crop": "wheat"}).json()
        self.assertEqual(Decimal(crop["scale"][-1]), Decimal(1000))
        self.assertEqual(crop["coverage"], {"state": "available", "expected": 3, "known": 2, "complete": 2})

    def test_unsupported_crop_metric_has_no_geographic_denominator(self):
        AtlasCrop.objects.create(
            release=self.release,
            code="grapes",
            source_code="grapes",
            group="fruits",
            names={"uk": "Виноград"},
            metric_years={Metric.PRODUCTION: [2024, 2024]},
        )
        AtlasObservation.objects.create(
            release=self.release,
            territory="RUS",
            crop="grapes",
            year=2024,
            metric=Metric.PRODUCTION,
            value=1,
            original_value="1",
            original_unit="t",
        )
        self.release.quality_report["normalized_rows"] += 1
        self.release.save(update_fields=["quality_report"])
        self.activate(self.release.identifier, "initial")
        params = {"release": self.release.identifier, "metric": "area", "year": 2024}
        for selection in ({"group": "fruits"}, {"crop": "grapes"}):
            result = self.client.get(reverse("atlas:map-data"), {**params, **selection}).json()
            self.assertEqual(result["coverage"], {"state": "not_applicable", "expected": 0, "known": 0, "complete": 0})
            self.assertTrue(all(row["state"] == "not_applicable" for row in result["territories"]))

    def test_version_mismatch_and_atomic_activation(self):
        self.activate(self.release.identifier, "initial")
        self.activate(self.release.identifier, "repeat")
        self.assertEqual(AtlasPublicationEvent.objects.count(), 1)
        candidate = AtlasRelease.objects.get(pk=self.release.pk)
        candidate.pk = None
        candidate.identifier = "new-v2"
        candidate.verified = False
        candidate.save()
        with self.assertRaises(ValueError):
            self.activate(candidate.identifier, "unverified")
        candidate.verified = True
        candidate.save(update_fields=["verified"])
        with self.assertRaises(ValueError):
            self.activate(candidate.identifier, "empty candidate")
        for model in (AtlasCrop, AtlasTerritory, AtlasObservation):
            copies = list(model.objects.filter(release=self.release))
            for item in copies:
                item.pk = None
                item.release = candidate
            model.objects.bulk_create(copies)
        with self.assertRaisesMessage(ValueError, "active predecessor changed"):
            self.activate(candidate.identifier, "stale comparison")
        candidate.quality_report = {
            **candidate.quality_report,
            "previous_release_comparison": {"active_release_at_import": self.release.identifier},
        }
        candidate.save(update_fields=["quality_report"])
        self.activate(candidate.identifier, "replacement")
        self.assertEqual(
            self.client.get(reverse("atlas:map-data"), {"release": self.release.identifier}).status_code, 409
        )
        self.activate(self.release.identifier, "restore")
        self.assertEqual(
            self.client.get(reverse("atlas:map-data"), {"release": self.release.identifier}).status_code, 200
        )
        self.assertEqual(AtlasPublicationEvent.objects.count(), 3)

    def test_withdrawal_prevents_reactivating_a_defective_release(self):
        self.activate(self.release.identifier, "initial")
        self.assertTrue(withdraw_release("Defective candidate", operator="review-test"))
        self.assertEqual(self.client.get(reverse("atlas:configuration")).status_code, 503)
        self.assertFalse(withdraw_release("Already withdrawn", operator="review-test"))
        self.assertEqual(AtlasPublicationEvent.objects.count(), 2)
        with self.assertRaises(ValueError):
            self.activate(self.release.identifier, "Do not restore defective data")

    def test_release_bound_configuration_geometry_and_cache(self):
        self.activate(self.release.identifier, "begin")
        # No client may combine page A with a configuration or geometry from B.
        for endpoint in ("atlas:configuration", "atlas:geometry-data", "atlas:map-data"):
            stale = self.client.get(reverse(endpoint), {"release": "stale"})
            self.assertEqual(stale.status_code, 409)
            self.assertIn("no-store", stale.headers["Cache-Control"])
        config = self.client.get(reverse("atlas:configuration"), {"release": self.release.identifier})
        self.assertEqual(config.json()["geometry_asset_sha256"], CURRENT_GEOMETRY_SHA256)
        self.assertIn("no-store", config.headers["Cache-Control"])
        geometry = self.client.get(reverse("atlas:geometry-data"), {"release": self.release.identifier})
        self.assertEqual(hashlib.sha256(geometry.content).hexdigest(), CURRENT_GEOMETRY_SHA256)
        self.assertIn("no-store", geometry.headers["Cache-Control"])
        self.assertIn("no-store", self.client.get(reverse("atlas:index")).headers["Cache-Control"])
        event = AtlasPublicationEvent.objects.get()
        self.assertEqual((event.operator, event.approval_reference), ("review-test", "CORE-54 test"))

    @override_settings(ENABLE_ATLAS_NAVIGATION=False, DEBUG=False)
    def test_production_publication_gate_does_not_expose_staged_release(self):
        self.activate(self.release.identifier, "staged")
        for endpoint in ("atlas:configuration", "atlas:geometry-data", "atlas:map-data"):
            self.assertEqual(self.client.get(reverse(endpoint), {"release": self.release.identifier}).status_code, 503)
        self.assertContains(self.client.get(reverse("atlas:index")), "Атлас тимчасово недоступний")
        self.assertNotContains(self.client.get("/sitemap-main.xml"), "/atlas/</loc>")

    def test_public_sitemap_contains_only_active_real_atlas(self):
        self.assertNotContains(self.client.get("/sitemap-main.xml"), "/atlas/</loc>")
        self.activate(self.release.identifier, "public")
        self.assertContains(self.client.get("/sitemap-main.xml"), "/atlas/</loc>")
        withdraw_release("Defective candidate", operator="review-test")
        self.assertNotContains(self.client.get("/sitemap-main.xml"), "/atlas/</loc>")

    def test_geometry_incompatibility_does_not_replace_active_release(self):
        self.activate(self.release.identifier, "initial")
        AtlasRelease.objects.filter(pk=self.release.pk).update(geometry_asset_sha256="b" * 64)
        with self.assertRaises(ValueError):
            self.activate(self.release.identifier, "incompatible asset")
        self.assertEqual(
            self.client.get(reverse("atlas:geometry-data"), {"release": self.release.identifier}).status_code, 503
        )
        self.assertEqual(AtlasPublicationEvent.objects.count(), 1)

    def test_corrupted_compressed_geometry_returns_unavailable(self):
        self.activate(self.release.identifier, "initial")
        load_geometry_asset.cache_clear()
        self.addCleanup(load_geometry_asset.cache_clear)
        with TemporaryDirectory() as directory:
            asset = Path(directory) / f"world-{CURRENT_GEOMETRY_SHA256}.json.gz"
            asset.write_bytes(bytes.fromhex("1f8b080000000000000003070000000000000000"))
            with patch("core.atlas.geometry.GEOMETRY_DIRECTORY", Path(directory)):
                response = self.client.get(reverse("atlas:geometry-data"), {"release": self.release.identifier})
                self.assertEqual(response.status_code, 503)

    def test_normalization(self):
        self.assertEqual(_convert("1.2345", Metric.AREA, "(1000 HA)"), Decimal("1234.5"))
        self.assertEqual(_convert("0", Metric.IMPORT, "(1000 MT)"), Decimal(0))
        self.assertIsNone(_convert("", Metric.PRODUCTION, "(MT)"))
        with self.assertRaises(ValueError):
            _convert("1", Metric.PRODUCTION, "(1000 HA)")
