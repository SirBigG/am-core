"""USDA PSD candidate importer for the audited primary-crop subset."""

import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from decimal import Decimal, DecimalException, InvalidOperation, localcontext
from pathlib import Path
from zipfile import ZipFile

from django.db import transaction

from .geometry import CURRENT_GEOMETRY_SHA256, CURRENT_GEOMETRY_VERSION, load_geometry_asset
from .models import AtlasCrop, AtlasObservation, AtlasPublication, AtlasRelease, AtlasTerritory, Metric, PeriodKind

SOURCE_URL = "https://apps.fas.usda.gov/PSDOnline/app/index.html"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
METHODOLOGY = {
    "en": (
        "USDA PSD local marketing years differ by country and crop. Wheat trade is expressed in grain "
        "equivalent. Data may be estimated or revised by USDA; the file has no row quality flag. "
        "AgroMega adaptations: selection of 15 crops and 20 marketing years, conversion from thousands "
        "of hectares and metric tonnes to hectares and metric tonnes, exclusion of aggregate and "
        "unmapped territories, and calculation of rankings, scales and visualizations. EU aggregate "
        "data are not assigned to member countries."
    ),
    "uk": (
        "Маркетингові роки USDA PSD відрізняються за країнами й культурами. Торгівля пшеницею — "
        "у зерновому еквіваленті. USDA може оцінювати й переглядати дані; окремого прапорця якості "
        "у файлі немає. Адаптації AgroMega: вибірка 15 культур і 20 маркетингових років, перерахунок "
        "тисяч гектарів і метричних тонн у гектари та метричні тонни, виключення агрегованих "
        "і незбіглих територій, розрахунок рейтингів, шкал і візуалізацій. Агрегати ЄС не розподілено "
        "між країнами."
    ),
    "es": (
        "Los años comerciales de USDA PSD varían según el país y el cultivo. El comercio de trigo "
        "se expresa en equivalente de grano. USDA puede estimar o revisar los datos; no hay indicador "
        "de calidad por fila. Adaptaciones de AgroMega: selección de 15 cultivos y 20 años comerciales, "
        "conversión de miles de hectáreas y toneladas métricas a hectáreas y toneladas métricas, "
        "exclusión de territorios agregados y sin correspondencia, y cálculo de clasificaciones, "
        "escalas y visualizaciones. Los agregados de la Unión Europea no se asignan a los Estados miembros."
    ),
}
FIRST_YEAR = 2005
LAST_YEAR = 2024
METRICS = {"004": Metric.AREA, "028": Metric.PRODUCTION, "057": Metric.IMPORT, "088": Metric.EXPORT}
SOURCE_HEADER = [
    "Commodity_Code",
    "Commodity_Description",
    "Country_Code",
    "Country_Name",
    "Market_Year",
    "Calendar_Year",
    "Month",
    "Attribute_ID",
    "Attribute_Description",
    "Unit_ID",
    "Unit_Description",
    "Value",
]
# Direct positions. The suffixes distinguish the narrower fruit commodities.
CROPS = {
    "0410000": ("wheat", "cereals", "Пшениця", "Wheat", "Trigo"),
    "0430000": ("barley", "cereals", "Ячмінь", "Barley", "Cebada"),
    "0440000": ("maize", "cereals", "Кукурудза", "Corn", "Maíz"),
    "0451000": ("rye", "cereals", "Жито", "Rye", "Centeno"),
    "0452000": ("oats", "cereals", "Овес", "Oats", "Avena"),
    "0459100": ("millet", "cereals", "Просо", "Millet", "Mijo"),
    "0459200": ("sorghum", "cereals", "Сорго", "Sorghum", "Sorgo"),
    "2221000": ("peanut", "oilseeds", "Арахіс", "Peanuts", "Cacahuete"),
    "2222000": ("soybean", "oilseeds", "Соя", "Soybeans", "Soja"),
    "2224000": ("sunflower_seed", "oilseeds", "Насіння соняшника", "Sunflower seed", "Semilla de girasol"),
    "2226000": ("rapeseed", "oilseeds", "Ріпак", "Rapeseed", "Colza"),
    "0574000": ("fresh_apples", "fruits", "Яблука свіжі", "Fresh apples", "Manzanas frescas"),
    "0575100": ("fresh_table_grapes", "fruits", "Виноград столовий свіжий", "Fresh table grapes", "Uva de mesa fresca"),
    "0579220": ("fresh_pears", "fruits", "Груші свіжі", "Fresh pears", "Peras frescas"),
    "0579305": ("fresh_cherries", "fruits", "Вишні й черешні свіжі", "Fresh cherries", "Cerezas frescas"),
}
SOURCE_CROP_NAMES = {
    "0410000": "Wheat",
    "0430000": "Barley",
    "0440000": "Corn",
    "0451000": "Rye",
    "0452000": "Oats",
    "0459100": "Millet",
    "0459200": "Sorghum",
    "2221000": "Oilseed, Peanut",
    "2222000": "Oilseed, Soybean",
    "2224000": "Oilseed, Sunflowerseed",
    "2226000": "Oilseed, Rapeseed",
    "0574000": "Apples, Fresh",
    "0575100": "Grapes, Fresh Table",
    "0579220": "Pears, Fresh",
    "0579305": "Cherries (Sweet&Sour), Fresh",
}
SOURCE_ATTRIBUTE_NAMES = {
    "004": "Area Harvested",
    "028": "Production",
    "057": "Imports",
    "088": "Exports",
}
SOURCE_AREA_UNITS = {"04": "(1000 HA)"}
SOURCE_WEIGHT_UNITS = {"08": "(1000 MT)", "21": "(MT)"}
# Codes observed in the audited December 2026 source outside the approved subset.
# Additional codes remain excluded and are reported separately for review.
REVIEWED_EXCLUDED_CROPS = frozenset("""
    0011000 0013000 0111000 0113000 0114200 0115000 0223000 0224200
    0224400 0230000 0240000 0422110 0459900 0571120 0571220 0572120
    0572220 0577400 0577901 0577907 0579309 0585100 0612000 0711100
    0813100 0813101 0813200 0813300 0813500 0813600 0813700 0813800
    0814200 2222001 2223000 2231000 2232000 2631000 4232000 4232001
    4233000 4234000 4235000 4236000 4239100 4242000 4243000 4244000
    """.split())
REVIEWED_EXCLUDED_ATTRIBUTES = frozenset("""
    005 006 007 020 022 023 025 029 030 031 032 043 047 049 053
    054 056 058 064 074 075 081 082 084 086 089 090 099 107 113
    114 117 118 121 122 125 126 130 131 132 135 139 140 141 142
    147 149 150 151 154 158 161 169 172 174 176 178 181 182 183
    184 192 194 195 220
    """.split())
EXCLUDED_SOURCE_AREAS = {
    "E2",
    "E3",
    "E4",
    "ZZ",
    "CZ",
    "YO",
    "UR",
    "GC",
    "GE",
    "YU",
    "SR",
    "YE",
    "YS",
    "BE",
    "NA",
    "GN",
    "Y2",
    "FT",
    # Separate statistical territories without a matching distinct polygon in the reviewed worldview.
    "GP",
    "MB",
    "RE",
    "GZ",
    "KV",
}
# Explicit mismatches between the PSD country code and Natural Earth's FIPS_10.
SOURCE_GEOMETRY_OVERRIDES = {
    "DM": "BEN",
    "GU": "GIN",
    "IS": "ISR",
    "NO": "NOR",
    "OD": "SDS",
    "PN": "PAN",
    "RB": "SRB",
    "RH": "ZWE",
    "S8": "BEL",
    "TC": "ARE",
    "VO": "VIR",
}
SOURCE_NAME_ALIASES = {
    "BF": "Bahamas, The",
    "BM": "Burma",
    "CF": "Congo (Brazzaville)",
    "CG": "Congo (Kinshasa)",
    "EZ": "Czech Republic",
    "GA": "Gambia, The",
    "HK": "Hong Kong",
    "IV": "Cote d'Ivoire",
    "KN": "Korea, North",
    "KS": "Korea, South",
    "MC": "Macau",
    "NH": "Vanuatu/New Hebrides",
    "SC": "St. Kitts and Nevis",
    "ST": "St. Lucia",
    "TP": "Sao Tome and Principe",
    "TZ": "Tanzania",
    "US": "United States",
    "DM": "Benin",
    "GU": "Guinea",
    "IS": "Israel",
    "NO": "Norway",
    "OD": "South Sudan",
    "PN": "Panama",
    "RB": "Serbia",
    "RH": "Zimbabwe",
    "S8": "Belgium (without Luxembourg)",
    "TC": "United Arab Emirates",
    "VO": "Virgin Islands of the U.S.",
}
# Historical boundary changes affect the applicability of the modern geometry.
AREA_FIRST_YEAR = {"SU": 2011, "OD": 2011, "RB": 2006, "MJ": 2006}


def _mapping(geometry):
    by_fips = defaultdict(list)
    by_id = {feature["id"]: feature for feature in geometry["features"]}
    for feature in geometry["features"]:
        if feature["fips"] and feature["fips"] != "-99":
            by_fips[feature["fips"]].append(feature["id"])
    result = {code: ids[0] for code, ids in by_fips.items() if len(ids) == 1 and code not in EXCLUDED_SOURCE_AREAS}
    for code, geometry_id in SOURCE_GEOMETRY_OVERRIDES.items():
        # Prefer reviewed PSD code if NE uses a different code for the same country.
        result = {old: mapped for old, mapped in result.items() if mapped != geometry_id}
        result[code] = geometry_id
    if not all(geometry_id in by_id for geometry_id in result.values()):
        raise ValueError("An approved country geometry is missing.")
    return result, by_id


def _convert(raw, metric, unit):
    factors = (
        {"(1000 HA)": Decimal(1000)} if metric == Metric.AREA else {"(1000 MT)": Decimal(1000), "(MT)": Decimal(1)}
    )
    if unit not in factors:
        raise ValueError(f"Unsupported {metric} unit: {unit}")
    if not raw:
        return None
    try:
        original = Decimal(raw)
    except InvalidOperation as error:
        raise ValueError(f"Invalid source value: {raw}") from error
    if not original.is_finite() or original < 0:
        raise ValueError(f"Invalid source value: {raw}")
    with localcontext() as context:
        context.prec = max(40, len(original.as_tuple().digits) + 4)
        try:
            normalized = original * factors[unit]
            if normalized.adjusted() >= 21 or normalized != normalized.quantize(Decimal("0.000000001")):
                raise ValueError(f"Normalized value exceeds stored precision: {raw}")
        except DecimalException as error:
            raise ValueError(f"Invalid normalized source value: {raw}") from error
    return normalized


def _manifest(geometry):
    return {
        "geometry_version": geometry["version"],
        "methodology": METHODOLOGY,
        "source_url": SOURCE_URL,
        "license_url": LICENSE_URL,
        "geometry_archive": geometry["archive_sha256"],
        "crops": CROPS,
        "source_crop_names": SOURCE_CROP_NAMES,
        "source_attribute_names": SOURCE_ATTRIBUTE_NAMES,
        "source_area_units": SOURCE_AREA_UNITS,
        "source_weight_units": SOURCE_WEIGHT_UNITS,
        "reviewed_excluded_crops": sorted(REVIEWED_EXCLUDED_CROPS),
        "reviewed_excluded_attributes": sorted(REVIEWED_EXCLUDED_ATTRIBUTES),
        "excluded_areas": sorted(EXCLUDED_SOURCE_AREAS),
        "geometry_overrides": SOURCE_GEOMETRY_OVERRIDES,
        "name_aliases": SOURCE_NAME_ALIASES,
        "area_first_year": AREA_FIRST_YEAR,
        "metrics": METRICS,
        "first_year": FIRST_YEAR,
        "last_year": LAST_YEAR,
        "period_kind": PeriodKind.MARKETING,
        "ranking": "partial_with_expected_denominator",
        "scale": "five_logarithmic_classes",
        "coverage": "every_supported_crop_metric_year_has_known_value_and_ukraine_base_year_wheat",
        "territory_denominator": "recognized_geometry_areas_provisional",
    }


def _excluded_codes(counts, reviewed):
    return {
        "reviewed_out_of_scope": {code: count for code, count in sorted(counts.items()) if code in reviewed},
        "unreviewed_out_of_scope": {code: count for code, count in sorted(counts.items()) if code not in reviewed},
    }


def _observations_for_comparison(release):
    observations = {}
    for (
        territory,
        crop,
        metric,
        year,
        value,
        original_value,
        original_unit,
        original_flag,
        metadata,
    ) in release.observations.values_list(
        "territory",
        "crop",
        "metric",
        "year",
        "value",
        "original_value",
        "original_unit",
        "original_flag",
        "source_metadata",
    ).iterator(
        chunk_size=2000
    ):
        # Older candidates did not retain the attribute description. The code
        # was already mapped to this audited metric, so adding its label to the
        # provenance schema alone is not a revision of the source observation.
        metadata.setdefault("attribute_description", SOURCE_ATTRIBUTE_NAMES.get(metadata.get("attribute_id")))
        observations[(territory, crop, metric, year)] = (
            value,
            original_value,
            original_unit,
            original_flag,
            metadata,
        )
    return observations


def _compatible_previous_release(release, active_id):
    candidates = (
        AtlasRelease.objects.filter(
            verified=True,
            source_url=release.source_url,
            period_kind=release.period_kind,
            first_year=release.first_year,
            last_year=release.last_year,
            base_year=release.base_year,
            geometry_version=release.geometry_version,
            geometry_asset_sha256=release.geometry_asset_sha256,
        )
        .exclude(pk=release.pk)
        .order_by("-imported_at", "-pk")
    )
    current_crops = {
        code: (source_code, group, metric_years)
        for code, source_code, group, metric_years in release.crops.values_list(
            "code", "source_code", "group", "metric_years"
        )
    }
    current_expected = set(release.territories.filter(expected=True).values_list("geometry_id", flat=True))
    current_mapping = dict(release.territories.exclude(source_code="").values_list("source_code", "geometry_id"))
    # Prefer the actually published baseline. If unavailable, use the most recent
    # verified candidate with the same statistical and geographic interpretation.
    for candidate in sorted(candidates, key=lambda item: item.pk != active_id):
        candidate_crops = {
            code: (source_code, group, metric_years)
            for code, source_code, group, metric_years in candidate.crops.values_list(
                "code", "source_code", "group", "metric_years"
            )
        }
        candidate_expected = set(candidate.territories.filter(expected=True).values_list("geometry_id", flat=True))
        candidate_mapping = dict(
            candidate.territories.exclude(source_code="").values_list("source_code", "geometry_id")
        )
        if candidate_crops != current_crops or candidate_expected != current_expected:
            continue
        if any(
            current_mapping[code] != candidate_mapping[code]
            for code in current_mapping.keys() & candidate_mapping.keys()
        ):
            continue
        current_inverse = {territory: code for code, territory in current_mapping.items()}
        candidate_inverse = {territory: code for code, territory in candidate_mapping.items()}
        if any(
            current_inverse[territory] != candidate_inverse[territory]
            for territory in current_inverse.keys() & candidate_inverse.keys()
        ):
            continue
        return candidate
    return None


def _comparison_report(release):
    active = AtlasPublication.objects.filter(id=1).values_list("release_id", "release__identifier").first()
    active_id, active_identifier = active if active else (None, None)
    baseline = _compatible_previous_release(release, active_id)
    if baseline is None:
        return {
            "status": "no_compatible_baseline",
            "active_release_at_import": active_identifier,
            "baseline_release": None,
            "added": None,
            "removed": None,
            "revised": None,
            "provenance_changed": None,
        }
    previous = _observations_for_comparison(baseline)
    current = _observations_for_comparison(release)
    changes = defaultdict(Counter)
    totals = Counter()
    for key in previous.keys() | current.keys():
        _, _, metric, year = key
        old = previous.get(key)
        new = current.get(key)
        slice_key = f"{year}:{metric}"
        if old is not None and old[0] is not None:
            changes[slice_key]["previous_known_values"] += 1
        if new is not None and new[0] is not None:
            changes[slice_key]["current_known_values"] += 1
        if old is None:
            event = "added"
        elif new is None:
            event = "removed"
        elif old[0] != new[0]:
            event = "revised"
        elif old[1:] != new[1:]:
            event = "provenance_changed"
        else:
            continue
        totals[event] += 1
        changes[slice_key][event] += 1
    return {
        "status": "compared",
        "active_release_at_import": active_identifier,
        "baseline_release": baseline.identifier,
        "added": totals["added"],
        "removed": totals["removed"],
        "revised": totals["revised"],
        "provenance_changed": totals["provenance_changed"],
        "slice_changes": {
            key: {
                **count,
                "known_value_change": count["current_known_values"] - count["previous_known_values"],
            }
            for key, count in sorted(changes.items())
        },
    }


@transaction.atomic
def import_usda_candidate(archive_path, identifier, source_date, expected_sha256):
    """Prepare and validate one candidate; never switch the public release."""
    geometry_bytes = load_geometry_asset(CURRENT_GEOMETRY_SHA256, CURRENT_GEOMETRY_VERSION)
    geometry = json.loads(geometry_bytes)
    source_to_geometry, features = _mapping(geometry)
    manifest = _manifest(geometry)
    manifest["geometry_asset_sha256"] = hashlib.sha256(geometry_bytes).hexdigest()
    manifest_sha256 = hashlib.sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    with Path(archive_path).open("rb") as file:
        archive_sha256 = hashlib.file_digest(file, "sha256").hexdigest()
    if archive_sha256 != expected_sha256:
        raise ValueError("Archive SHA-256 does not match the reviewed release.")
    release, created = AtlasRelease.objects.get_or_create(
        identifier=identifier,
        defaults={
            "source_name": "USDA Foreign Agricultural Service — Production, Supply and Distribution (PSD)",
            "source_url": SOURCE_URL,
            "license_name": "CC BY 4.0",
            "license_url": LICENSE_URL,
            "source_date": source_date,
            "archive_sha256": archive_sha256,
            "manifest_sha256": manifest_sha256,
            "period_kind": PeriodKind.MARKETING,
            "first_year": FIRST_YEAR,
            "last_year": LAST_YEAR,
            "base_year": LAST_YEAR,
            "geometry_version": CURRENT_GEOMETRY_VERSION,
            "geometry_asset_sha256": CURRENT_GEOMETRY_SHA256,
            "methodology": METHODOLOGY,
        },
    )
    if not created:
        if (
            release.archive_sha256 != archive_sha256
            or release.manifest_sha256 != manifest_sha256
            or release.source_date != source_date
        ):
            raise ValueError("Release identifier already belongs to different input bytes or rules.")
        return release, False
    AtlasCrop.objects.bulk_create(
        [
            AtlasCrop(
                release=release,
                source_code=source_code,
                code=code,
                group=group,
                names={"uk": uk, "en": en, "es": es},
                metric_years={
                    metric: [FIRST_YEAR, LAST_YEAR]
                    for metric in Metric.values
                    if group != "fruits" or metric != Metric.AREA
                },
            )
            for source_code, (code, group, uk, en, es) in CROPS.items()
        ]
    )
    stats = Counter()
    slice_counts = defaultdict(Counter)
    slice_territories = defaultdict(set)
    expected_slice_counts = defaultdict(Counter)
    expected_territory_ids = {
        feature["id"]
        for feature in geometry["features"]
        if feature["m49"].isdigit() or feature["id"] in {"NOR", "TWN", "RUS", "UKR"}
    }
    expected_crop_slices = {
        (code, metric, year)
        for code, group, *_ in CROPS.values()
        for metric in Metric.values
        if group != "fruits" or metric != Metric.AREA
        for year in range(FIRST_YEAR, LAST_YEAR + 1)
    }
    source_areas = {}
    excluded_crops = Counter()
    excluded_attributes = Counter()
    excluded_territories = Counter()
    accepted_source_codes = set()
    observed_keys = set()
    known_keys = set()
    known_crop_slices = set()
    batch = []
    with ZipFile(archive_path) as archive:
        if archive.namelist() != ["psd_alldata.csv"]:
            raise ValueError("Unexpected USDA archive structure.")
        with io.TextIOWrapper(archive.open("psd_alldata.csv"), encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream)
            if next(reader) != SOURCE_HEADER:
                raise ValueError("Unexpected USDA PSD CSV header.")
            for row in reader:
                stats["source_rows"] += 1
                (
                    source_crop,
                    crop_name,
                    source_area,
                    area_name,
                    raw_year,
                    revision_year,
                    month,
                    attribute,
                    attribute_name,
                    unit_id,
                    unit,
                    raw_value,
                ) = row
                # Count the excluded codes separately, including overlaps. A
                # newly observed code outside V1 is never mapped by its name.
                if source_crop not in CROPS:
                    excluded_crops[source_crop] += 1
                if attribute not in METRICS:
                    excluded_attributes[attribute] += 1
                if source_crop not in CROPS or attribute not in METRICS:
                    stats["excluded_commodity_or_attribute_rows"] += 1
                    continue
                if not FIRST_YEAR <= int(raw_year) <= LAST_YEAR:
                    stats["excluded_year_rows"] += 1
                    continue
                if CROPS[source_crop][1] == "fruits" and attribute == "004":
                    raise ValueError("Unexpected harvested area for the approved fruit candidate.")
                if crop_name != SOURCE_CROP_NAMES[source_crop]:
                    raise ValueError(f"Unexpected USDA commodity description for {source_crop}: {crop_name}")
                if attribute_name != SOURCE_ATTRIBUTE_NAMES[attribute]:
                    raise ValueError(f"Unexpected USDA attribute description for {attribute}: {attribute_name}")
                units = SOURCE_AREA_UNITS if attribute == "004" else SOURCE_WEIGHT_UNITS
                if units.get(unit_id) != unit:
                    raise ValueError(f"Unexpected USDA unit ID/description for {attribute}: {unit_id} / {unit}")
                year = int(raw_year)
                territory = source_to_geometry.get(source_area)
                if territory is None or year < AREA_FIRST_YEAR.get(source_area, FIRST_YEAR):
                    source_areas[source_area] = area_name
                    excluded_territories[source_area] += 1
                    stats["excluded_territory_rows"] += 1
                    continue
                feature = features[territory]
                expected_name = SOURCE_NAME_ALIASES.get(source_area, feature["name"])
                if area_name.casefold() != expected_name.casefold():
                    raise ValueError(f"Unexpected country mapping name for {source_area}: {area_name}")
                accepted_source_codes.add(source_area)
                crop = CROPS[source_crop][0]
                metric = METRICS[attribute]
                key = (territory, crop, metric, year)
                if key in observed_keys:
                    raise ValueError(f"Duplicate USDA observation: {key}")
                observed_keys.add(key)
                normalized = _convert(raw_value, metric, unit)
                state = "blank" if normalized is None else ("zero" if not normalized else "positive")
                stats[state] += 1
                slice_key = f"{year}:{metric}"
                slice_counts[slice_key][state] += 1
                if territory in expected_territory_ids:
                    expected_slice_counts[slice_key][state] += 1
                if normalized is not None:
                    slice_territories[slice_key].add(territory)
                    known_keys.add(key)
                    known_crop_slices.add((crop, metric, year))
                batch.append(
                    AtlasObservation(
                        release=release,
                        territory=territory,
                        crop=crop,
                        metric=metric,
                        year=year,
                        value=normalized,
                        original_value=raw_value,
                        original_unit=unit,
                        original_flag="",
                        source_metadata={
                            "commodity_code": source_crop,
                            "commodity_name": crop_name,
                            "country_code": source_area,
                            "country_name": area_name,
                            "attribute_id": attribute,
                            "attribute_description": attribute_name,
                            "unit_id": unit_id,
                            "revision_year": revision_year,
                            "revision_month": month,
                        },
                    )
                )
                if len(batch) == 2000:
                    AtlasObservation.objects.bulk_create(batch)
                    batch.clear()
    AtlasObservation.objects.bulk_create(batch)
    with Path(archive_path).open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != archive_sha256:
            raise ValueError("USDA archive changed during import.")
    if not all(("UKR", "wheat", metric, LAST_YEAR) in known_keys for metric in Metric.values):
        raise ValueError("Candidate is missing a known value for the required Ukraine wheat pilot.")
    missing_crop_slices = expected_crop_slices - known_crop_slices
    if missing_crop_slices:
        first_missing = sorted(missing_crop_slices)[0]
        raise ValueError(
            f"Missing known values for {len(missing_crop_slices)} required crop/metric/year slices; "
            f"first: {first_missing}"
        )
    reverse = {geometry_id: code for code, geometry_id in source_to_geometry.items() if code in accepted_source_codes}
    AtlasTerritory.objects.bulk_create(
        [
            AtlasTerritory(
                release=release,
                geometry_id=feature["id"],
                names=feature["names"],
                source_code=reverse.get(feature["id"], ""),
                # Count recognized country/area geometries independently of whether USDA has a row.
                expected=feature["id"] in expected_territory_ids,
            )
            for feature in geometry["features"]
        ]
    )
    expected_crops_by_metric = Counter(
        metric
        for _, group, *_ in CROPS.values()
        for metric in Metric.values
        if group != "fruits" or metric != Metric.AREA
    )
    coverage = {}
    for key, count in sorted(slice_counts.items()):
        _, metric = key.split(":")
        expected = len(expected_territory_ids) * expected_crops_by_metric[metric]
        expected_counts = expected_slice_counts[key]
        known = expected_counts["positive"] + expected_counts["zero"]
        blank = expected_counts["blank"]
        absent = expected - known - blank
        coverage[key] = {
            **count,
            "territories_with_value": len(slice_territories[key] & expected_territory_ids),
            "expected_territories": len(expected_territory_ids),
            "expected_cells": expected,
            "known_cells": known,
            "blank_cells": blank,
            "absent_cells": absent,
            "missing_cells": blank + absent,
            "observations_outside_denominator": sum(count.values()) - known - blank,
        }
    release.quality_report = {
        **stats,
        "normalized_rows": len(observed_keys),
        "excluded_source_areas_or_years": source_areas,
        "excluded_territory_rows_by_code": dict(sorted(excluded_territories.items())),
        "excluded_commodity_codes": _excluded_codes(excluded_crops, REVIEWED_EXCLUDED_CROPS),
        "excluded_attribute_codes": _excluded_codes(excluded_attributes, REVIEWED_EXCLUDED_ATTRIBUTES),
        "mapped_source_areas": len(accepted_source_codes),
        "required_crop_metric_year_slices": len(expected_crop_slices),
        "known_crop_metric_year_slices": len(known_crop_slices & expected_crop_slices),
        "territory_denominator": {
            "status": "provisional",
            "basis": "recognized geometry areas, independent of the source observations",
            "expected_territories": len(expected_territory_ids),
            "geometry_territories": len(features),
            "coverage_threshold": None,
        },
        "slice_coverage": coverage,
        "previous_release_comparison": _comparison_report(release),
    }
    release.verified = True
    release.save(update_fields=("quality_report", "verified"))
    return release, True
