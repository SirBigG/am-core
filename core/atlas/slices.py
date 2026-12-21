"""Build map and country responses from the same immutable Atlas release."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Max, Min
from django.urls import translate_url
from django.utils.translation import get_language

from .calculations import logarithmic_breaks, positive_class, rank_crops
from .models import Metric


class InvalidSlice(ValueError):
    pass


def value_text(value):
    return format(value, "f") if value is not None else None


class AtlasSlice:
    def __init__(self, release, metric, year, group="all", crop=""):
        self.release = release
        try:
            self.metric = Metric(metric)
            self.year = int(year)
        except (ValueError, TypeError) as error:
            raise InvalidSlice("Unknown year or metric.") from error
        if not release.first_year <= self.year <= release.last_year:
            raise InvalidSlice("Year outside the release interval.")
        self.territories = list(release.territories.order_by("geometry_id"))
        all_crops = list(release.crops.select_related("category").order_by("code"))
        if group != "all" and group not in {item.group for item in all_crops}:
            raise InvalidSlice("Unknown crop group.")
        self.crops = {item.code: item for item in all_crops if group == "all" or item.group == group}
        if crop and crop not in self.crops:
            raise InvalidSlice("Unknown crop in the selected group.")
        self.crop = crop
        self.group = group
        self.expected = {code for code, item in self.crops.items() if item.supports(self.metric, self.year)}
        self.labels = {code: item.name for code, item in self.crops.items()}

    def _observations(self, territory=None):
        crops = [self.crop] if self.crop else self.expected
        observations = self.release.observations.filter(metric=self.metric, year=self.year, crop__in=crops)
        if territory is not None:
            observations = observations.filter(territory=territory)
        return observations

    def _ranking(self, observations):
        return rank_crops(self.expected, {row.crop: row.value for row in observations}, labels=self.labels)

    def _scale(self):
        if not self.crop:
            return ()
        extremes = self.release.observations.filter(metric=self.metric, crop=self.crop, value__gt=0).aggregate(
            low=Min("value"), high=Max("value")
        )
        return logarithmic_breaks([extremes["low"], extremes["high"]])

    def _territory_data(self, territory, observations, scale):
        baseline = {"id": territory.geometry_id, "name": territory.name, "editorial": territory.geometry_id == "RUS"}
        if self.crop:
            row = observations[0] if observations else None
            value = row.value if row else None
            applicable = self.crop in self.expected
            return {
                **baseline,
                "state": (
                    "not_applicable"
                    if not applicable
                    else ("missing" if value is None else ("zero" if not value else "positive"))
                ),
                "value": value_text(value),
                "class": positive_class(value, scale) if applicable and value is not None else None,
                "known": int(value is not None and applicable),
                "expected": int(applicable),
            }
        ranking = self._ranking(observations)
        return {
            **baseline,
            "state": ranking.state,
            "known": ranking.known,
            "expected": ranking.expected,
            "leaders": [position.crop for position in ranking.leaders],
            "value": value_text(ranking.leaders[0].value) if ranking.leaders else None,
        }

    def map_payload(self):
        observations = defaultdict(list)
        for row in self._observations().iterator():
            observations[row.territory].append(row)
        scale = self._scale()
        rows = [self._territory_data(item, observations[item.geometry_id], scale) for item in self.territories]
        applicable = self.crop in self.expected if self.crop else bool(self.expected)
        expected_ids = {item.geometry_id for item in self.territories if item.expected} if applicable else set()
        return {
            "release": self.release.identifier,
            "metric": self.metric,
            "unit": self.metric.unit,
            "year": self.year,
            "year_label": self.release.display_year(self.year),
            "crop": self.crop,
            "group": self.group,
            "territories": rows,
            "scale": [value_text(bound) for bound in scale],
            "coverage": {
                "state": "available" if applicable else "not_applicable",
                "expected": len(expected_ids),
                "known": sum(row["id"] in expected_ids and row["known"] > 0 for row in rows),
                "complete": sum(
                    row["id"] in expected_ids and row["expected"] > 0 and row["known"] == row["expected"]
                    for row in rows
                ),
            },
        }

    def _catalog_url(self, crop_code):
        category = self.crops[crop_code].category
        if not category or not category.is_active or not category.absolute_url:
            return ""
        if category.get_ancestors().filter(is_active=False).exists():
            return ""
        return translate_url(category.absolute_url, get_language())

    def country_payload(self, territory_id, history_crop=""):
        territory = next((item for item in self.territories if item.geometry_id == territory_id), None)
        if territory is None:
            raise InvalidSlice("Unknown territory.")
        observations = list(self._observations(territory_id))
        scale = self._scale()
        data = self._territory_data(territory, observations, scale)
        if self.crop:
            positions = [observations[0]] if observations else []
            ranks = {self.crop: 1}
        else:
            ranking = self._ranking(observations)
            ranks = {position.crop: position.rank for position in ranking.positions}
            rows_by_crop = {row.crop: row for row in observations}
            positions = [rows_by_crop[position.crop] for position in ranking.positions]
        if not history_crop:
            history_crop = self.crop or (positions[0].crop if positions else "")
        if history_crop and history_crop not in self.crops:
            raise InvalidSlice("Unknown history crop.")
        history = []
        history_change = None
        if history_crop:
            values = {
                row.year: row
                for row in self.release.observations.filter(
                    territory=territory_id, crop=history_crop, metric=self.metric
                )
            }
            previous = values.get(self.year - 1)
            current = values.get(self.year)
            if self.year > self.release.first_year:
                history_change = {
                    "from": self.release.display_year(self.year - 1),
                    "to": self.release.display_year(self.year),
                    "absolute": None,
                    "percent": None,
                    "state": "missing",
                }
                if previous and current and previous.value is not None and current.value is not None:
                    difference = current.value - previous.value
                    history_change["absolute"] = value_text(difference)
                    history_change["state"] = "zero_baseline" if previous.value == 0 else "known"
                    if previous.value > 0:
                        history_change["percent"] = value_text(difference / previous.value * Decimal(100))
            for year in range(self.release.first_year, self.release.last_year + 1):
                row = values.get(year)
                history.append(
                    {
                        "year": year,
                        "year_label": self.release.display_year(year),
                        "value": value_text(row.value) if row else None,
                        "flag": row.original_flag if row else "",
                        "original_value": row.original_value if row else "",
                        "original_unit": row.original_unit if row else "",
                        "metadata": row.source_metadata if row else {},
                    }
                )
        return {
            **data,
            "release": self.release.identifier,
            "metric": self.metric,
            "unit": self.metric.unit,
            "year": self.year,
            "year_label": self.release.display_year(self.year),
            "crop": self.crop,
            "group": self.group,
            "positions": [
                {
                    "crop": row.crop,
                    "name": self.labels[row.crop],
                    "value": value_text(row.value),
                    "rank": ranks[row.crop],
                    "flag": row.original_flag,
                    "original_unit": row.original_unit,
                    "original_value": row.original_value,
                    "metadata": row.source_metadata,
                    "catalog_url": self._catalog_url(row.crop),
                }
                for row in positions
            ],
            "history_crop": history_crop,
            "history": history,
            "history_change": history_change,
            "source": {
                "name": self.release.source_name,
                "url": self.release.source_url,
                "date": self.release.source_date.isoformat(),
                "license": self.release.license_name,
                "license_url": self.release.license_url,
                "synthetic": self.release.synthetic,
                "methodology": self.release.methodology,
            },
            "territory_note": territory.source_note,
        }
