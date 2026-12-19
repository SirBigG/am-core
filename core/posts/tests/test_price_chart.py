from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from core.posts.price_chart import price_chart, price_label


class PriceChartTests(SimpleTestCase):
    def group(self, days=(0, 1, 5), currency="UAH"):
        start = date(2026, 11, 1)
        return {
            "min": Decimal("25.5"),
            "max": Decimal("100.5"),
            "currency_code": currency,
            "start": start,
            "end": start + timedelta(days=29),
            "offer_count": 2,
            "history": [
                {
                    "day": start + timedelta(days=offset),
                    "min": Decimal("25.5"),
                    "max": Decimal("100.5"),
                    "offer_count": 2,
                }
                for offset in days
            ],
        }

    def test_formats_values_without_float_rounding(self):
        self.assertEqual(price_label(Decimal("1250.50")), "1\u00a0250,50")

    def test_gaps_break_lines_and_axis_contains_extrema(self):
        data = price_chart(self.group())
        self.assertEqual([s["connected"] for s in data["segments"]], [True, False])
        self.assertEqual(data["ticks"][0]["label"], "102,00")
        self.assertTrue(all(20 <= row["y_high"] <= row["y_low"] <= 190 for row in data["rows"]))

    def test_empty_and_single_day_do_not_invent_trend(self):
        for days in ((), (0,)):
            data = price_chart(self.group(days))
            self.assertFalse(data["enough"])
            self.assertEqual(len(data["rows"]), len(days))

    def test_currency_and_data_are_preserved(self):
        group = self.group(currency="USD")
        original = deepcopy(group)
        self.assertEqual(price_chart(group)["unit"], "USD")
        self.assertEqual(group, original)
        self.assertEqual(price_chart(self.group())["unit"], "грн")

    def test_equal_prices_and_single_day_window_do_not_divide_by_zero(self):
        group = self.group((0,))
        group["end"] = group["start"]
        group["history"][0]["max"] = group["history"][0]["min"]
        row = price_chart(group)["rows"][0]
        self.assertEqual(row["y_low"], row["y_high"])

    def test_chart_renders_named_svg_table_and_machine_coordinates(self):
        output = render_to_string(
            "posts/includes/ui/price_chart.html", {"chart": price_chart(self.group()), "chart_id": "test-uah"}
        )
        self.assertIn('aria-labelledby="test-uah-title test-uah-desc"', output)
        self.assertIn('scope="col"', output)
        self.assertIn('role="region"', output)
        self.assertRegex(output, r'cx="[0-9]+[.][0-9]+"')
        self.assertNotIn('cx="100,', output)
