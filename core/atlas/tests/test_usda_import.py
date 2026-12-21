import csv
import hashlib
import io
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import skipUnless
from zipfile import ZipFile

from django.db import connections
from django.test import TestCase, TransactionTestCase

from core.atlas.models import AtlasObservation, AtlasPublication, AtlasRelease, Metric
from core.atlas.usda import (
    CROPS,
    FIRST_YEAR,
    LAST_YEAR,
    SOURCE_ATTRIBUTE_NAMES,
    SOURCE_CROP_NAMES,
    SOURCE_HEADER,
    import_usda_candidate,
)


def _row(crop_code, attribute, year, value="1.0000", country="UP", country_name="Ukraine"):
    area = attribute == "004"
    return [
        crop_code,
        SOURCE_CROP_NAMES[crop_code],
        country,
        country_name,
        str(year),
        "2026",
        "12",
        attribute,
        SOURCE_ATTRIBUTE_NAMES[attribute],
        "04" if area else "08",
        "(1000 HA)" if area else "(1000 MT)",
        value,
    ]


def _complete_rows():
    return [
        _row(crop_code, attribute, year)
        for crop_code, crop in CROPS.items()
        for attribute in SOURCE_ATTRIBUTE_NAMES
        if crop[1] != "fruits" or attribute != "004"
        for year in range(FIRST_YEAR, LAST_YEAR + 1)
    ]


def _write_archive(directory, rows, name="source.zip"):
    path = Path(directory) / name
    with io.StringIO(newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(SOURCE_HEADER)
        writer.writerows(rows)
        with ZipFile(path, "w") as archive:
            archive.writestr("psd_alldata.csv", stream.getvalue())
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


class USDAImportQualityTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name

    def import_rows(self, rows, identifier):
        path, digest = _write_archive(self.directory, rows)
        return import_usda_candidate(path, identifier, date(2026, 12, 18), digest)

    def test_incomplete_or_blank_candidate_rolls_back(self):
        blank = _complete_rows()
        for row in blank:
            if row[0] == "0410000" and row[7] == "004" and row[4] == str(LAST_YEAR):
                row[-1] = ""
        with self.assertRaisesMessage(ValueError, "known value for the required Ukraine wheat pilot"):
            self.import_rows(blank, "blank")
        incomplete = _complete_rows()
        incomplete = [row for row in incomplete if row[0] != "0430000"]
        with self.assertRaisesMessage(ValueError, "required crop/metric/year slices"):
            self.import_rows(incomplete, "incomplete")
        self.assertFalse(AtlasRelease.objects.exists())
        self.assertFalse(AtlasObservation.objects.exists())

    def test_supported_source_labels_and_unit_identity_are_validated(self):
        for index, value, message in (
            (1, "Wheat flour", "commodity description"),
            (8, "Area planted", "attribute description"),
            (9, "21", "unit ID/description"),
            (10, "(MT)", "unit ID/description"),
        ):
            with self.subTest(field=index):
                rows = _complete_rows()
                rows[0][index] = value
                with self.assertRaisesMessage(ValueError, message):
                    self.import_rows(rows, f"invalid-{index}")
                self.assertFalse(AtlasRelease.objects.exists())

    def test_candidate_reports_out_of_scope_codes_and_expected_coverage(self):
        rows = _complete_rows()
        reviewed_crop = _row("0410000", "004", LAST_YEAR)
        reviewed_crop[:2] = ["0422110", "Rice, Milled"]
        unknown_crop = reviewed_crop.copy()
        unknown_crop[:2] = ["9999999", "Unreviewed commodity"]
        reviewed_attribute = _row("0410000", "004", LAST_YEAR)
        reviewed_attribute[7:9] = ["020", "Beginning Stocks"]
        unknown_attribute = reviewed_attribute.copy()
        unknown_attribute[7:9] = ["999", "Unreviewed attribute"]
        rows.extend([reviewed_crop, unknown_crop, reviewed_attribute, unknown_attribute])
        release, created = self.import_rows(rows, "covered")
        self.assertTrue(created)
        self.assertTrue(release.verified)
        report = release.quality_report
        self.assertEqual(report["required_crop_metric_year_slices"], 1120)
        self.assertEqual(report["known_crop_metric_year_slices"], 1120)
        self.assertEqual(report["excluded_commodity_or_attribute_rows"], 4)
        self.assertEqual(
            report["excluded_commodity_codes"],
            {"reviewed_out_of_scope": {"0422110": 1}, "unreviewed_out_of_scope": {"9999999": 1}},
        )
        self.assertEqual(
            report["excluded_attribute_codes"],
            {"reviewed_out_of_scope": {"020": 1}, "unreviewed_out_of_scope": {"999": 1}},
        )
        denominator = report["territory_denominator"]
        self.assertEqual(denominator["status"], "provisional")
        self.assertEqual(denominator["expected_territories"], release.territories.filter(expected=True).count())
        area = report["slice_coverage"][f"{LAST_YEAR}:area"]
        self.assertEqual(area["expected_cells"], denominator["expected_territories"] * 11)
        self.assertEqual(area["known_cells"], 11)
        self.assertEqual(area["absent_cells"], area["expected_cells"] - 11)
        self.assertEqual(area["missing_cells"], area["absent_cells"])
        self.assertEqual(report["previous_release_comparison"]["status"], "no_compatible_baseline")
        self.assertIsNone(report["previous_release_comparison"]["active_release_at_import"])

    def test_comparison_reports_revisions_removals_additions_and_provenance(self):
        rows = _complete_rows()
        rows.append(_row("0410000", "004", LAST_YEAR, "2", "BR", "Brazil"))
        first, _ = self.import_rows(rows, "first")
        AtlasPublication.objects.create(release=first)
        rows = _complete_rows()
        rows[0][-1] = "2"
        rows[1][6] = "11"
        rows.append(_row("0430000", "004", LAST_YEAR, "2", "BR", "Brazil"))
        second, _ = self.import_rows(rows, "second")
        comparison = second.quality_report["previous_release_comparison"]
        self.assertEqual(comparison["baseline_release"], first.identifier)
        self.assertEqual(comparison["active_release_at_import"], first.identifier)
        self.assertEqual(comparison["status"], "compared")
        self.assertEqual(comparison["added"], 1)
        self.assertEqual(comparison["removed"], 1)
        self.assertEqual(comparison["revised"], 1)
        self.assertEqual(comparison["provenance_changed"], 1)
        self.assertEqual(comparison["slice_changes"][f"{LAST_YEAR}:area"]["known_value_change"], 0)
        self.assertEqual(AtlasPublication.objects.get(pk=1).release_id, first.pk)

    def test_incompatible_active_release_is_still_captured(self):
        first, _ = self.import_rows(_complete_rows(), "different-source")
        first.source_url = "https://example.com/different-source"
        first.save(update_fields=("source_url",))
        AtlasPublication.objects.create(release=first)
        second, _ = self.import_rows(_complete_rows(), "next-source")
        comparison = second.quality_report["previous_release_comparison"]
        self.assertEqual(comparison["status"], "no_compatible_baseline")
        self.assertIsNone(comparison["baseline_release"])
        self.assertEqual(comparison["active_release_at_import"], first.identifier)


class USDAConcurrentImportTests(TransactionTestCase):
    def test_simultaneous_identical_imports_reuse_same_candidate(self):
        with TemporaryDirectory() as directory:
            path, digest = _write_archive(directory, _complete_rows())
            barrier = Barrier(2)

            def import_candidate():
                try:
                    barrier.wait(timeout=10)
                    release, created = import_usda_candidate(path, "concurrent", date(2026, 12, 18), digest)
                    return release.pk, created
                finally:
                    connections.close_all()

            with ThreadPoolExecutor(max_workers=2) as executor:
                first = executor.submit(import_candidate)
                second = executor.submit(import_candidate)
                first_id, first_created = first.result(timeout=60)
                second_id, second_created = second.result(timeout=60)
            self.assertEqual(first_id, second_id)
            self.assertEqual({first_created, second_created}, {True, False})
            self.assertEqual(AtlasRelease.objects.count(), 1)
            self.assertEqual(AtlasObservation.objects.count(), 1120)


@skipUnless(os.getenv("ATLAS_TEST_USDA_ARCHIVE"), "Requires the audited local USDA archive.")
class RealUSDAImportTests(TestCase):
    def test_import_verified_archive_and_repeat(self):
        path = Path(os.environ["ATLAS_TEST_USDA_ARCHIVE"])
        sha256 = "cf152aaf2f5892c34a18f6f8345f1c1713b80a4e7f6733272b7034ab79121705"
        release, created = import_usda_candidate(path, "usda-test-20261218", date(2026, 12, 18), sha256)
        self.assertTrue(created)
        self.assertTrue(release.verified)
        self.assertFalse(AtlasPublication.objects.exists())
        self.assertGreater(release.observations.count(), 50000)
        self.assertEqual(release.crops.count(), 15)
        self.assertEqual(release.quality_report["known_crop_metric_year_slices"], 1120)
        self.assertEqual(release.quality_report["territory_denominator"]["status"], "provisional")
        self.assertEqual(release.territories.get(source_code="UP").geometry_id, "UKR")
        self.assertEqual(release.territories.get(source_code="RS").geometry_id, "RUS")
        observation = AtlasObservation.objects.get(
            release=release, metric=Metric.AREA, year=2024, territory="BRA", crop="maize"
        )
        self.assertEqual(observation.original_value, "22300.0000")
        self.assertEqual(observation.value, Decimal("22300000"))
        repeated, created = import_usda_candidate(path, "usda-test-20261218", date(2026, 12, 18), sha256)
        self.assertFalse(created)
        self.assertEqual(release.pk, repeated.pk)
