from decimal import Decimal
from unittest import TestCase

from core.atlas.calculations import logarithmic_breaks, positive_class, rank_crops


class RankingTests(TestCase):
    def test_partial_leaders_use_expected_denominator_and_preserve_ties(self):
        result = rank_crops(
            ["wheat", "barley", "corn", "oats", "rye"],
            {
                "wheat": Decimal("8.01"),
                "barley": Decimal("8.01"),
                "corn": Decimal("8.00"),
                "oats": Decimal("0"),
                "other": Decimal("100000"),
            },
        )
        self.assertEqual((result.known, result.expected, result.state), (4, 5, "partial"))
        self.assertEqual([(p.crop, p.rank) for p in result.leaders], [("barley", 1), ("wheat", 1)])
        self.assertEqual([p.rank for p in result.positions], [1, 1, 3])

    def test_fifth_place_includes_ties(self):
        values = {str(i): Decimal(i) for i in [1, 2, 3, 4, 5, 6]}
        values["additional"] = Decimal(2)
        result = rank_crops(values, values)
        self.assertEqual([p.rank for p in result.positions], [1, 2, 3, 4, 5, 5])
        self.assertTrue(result.complete)

    def test_zero_and_missing_are_distinct(self):
        self.assertEqual(rank_crops(["a"], {"a": Decimal(0)}).state, "zero")
        self.assertEqual(rank_crops(["a"], {}).state, "missing")
        self.assertEqual(rank_crops(["a", "b"], {"a": Decimal(0)}).state, "partial")
        self.assertEqual(rank_crops([], {}).state, "not_applicable")

    def test_negative_or_non_finite_rejected(self):
        for value in (Decimal("-1"), Decimal("NaN"), Decimal("Infinity")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                rank_crops(["a"], {"a": value})


class ScaleTests(TestCase):
    def test_fixed_positive_classes_and_non_numeric_states(self):
        values = [None, Decimal(0), Decimal(1), Decimal(100000)]
        bounds = logarithmic_breaks(values)
        self.assertEqual(len(bounds), 5)
        self.assertEqual(bounds[-1], Decimal(100000))
        self.assertEqual(positive_class(Decimal(1), bounds), 1)
        self.assertEqual(positive_class(Decimal(100000), bounds), 5)
        self.assertIsNone(positive_class(Decimal(0), bounds))
        self.assertIsNone(positive_class(None, bounds))

    def test_same_positive_and_no_positives(self):
        self.assertEqual(logarithmic_breaks([Decimal(7), Decimal(7)]), (Decimal(7),))
        self.assertEqual(logarithmic_breaks([None, Decimal(0)]), ())
