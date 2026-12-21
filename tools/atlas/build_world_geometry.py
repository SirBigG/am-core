"""Build the atlas's pinned Natural Earth Ukraine POV display geometry.

Usage: uv run --with pyshp==3.2.0 python
tools/atlas/build_world_geometry.py ARCHIVE OUTPUT The original Natural
Earth archive is public-domain vector data. The hash is pinned to the
archive reviewed for CORE-54; changing releases requires review.
"""

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import shapefile

ARCHIVE_SHA256 = "6fcdaed26c8d551018fbd3b97185df863a4f15f489e602fceae1dee90d6a5ae8"
WIDTH = 1000
HEIGHT = 500


def project(longitude, latitude, precision=1):
    return round((longitude + 180) * WIDTH / 360, precision), round((90 - latitude) * HEIGHT / 180, precision)


def svg_path(shape, precision=1):
    """Retain polygon rings including holes, removing quantized duplicate
    points."""
    commands = []
    for first, last in zip(shape.parts, [*shape.parts[1:], len(shape.points)]):
        points = []
        for longitude, latitude in shape.points[first:last]:
            point = project(longitude, latitude, precision)
            if not points or point != points[-1]:
                points.append(point)
        if points and points[0] == points[-1]:
            points.pop()
        if len(set(points)) < 3:
            continue
        coordinates = " ".join(
            f"{x:.{precision}f}".rstrip("0").rstrip(".") + "," + f"{y:.{precision}f}".rstrip("0").rstrip(".")
            for x, y in points
        )
        commands.append(f"M{coordinates}Z")
    if not commands and precision < 4:
        return svg_path(shape, precision + 1)
    return "".join(commands)


def build(archive_path):
    with archive_path.open("rb") as file:
        checksum = hashlib.file_digest(file, "sha256").hexdigest()
    if checksum != ARCHIVE_SHA256:
        raise ValueError(f"Unreviewed geometry archive: {checksum}")
    countries = []
    with ZipFile(archive_path) as archive:
        layers = {
            extension: io.BytesIO(archive.read(next(n for n in archive.namelist() if n.endswith(f".{extension}"))))
            for extension in ("shp", "shx", "dbf")
        }
        reader = shapefile.Reader(**layers, encoding="utf-8")
        for item in reader.iterShapeRecords():
            record = item.record
            label = project(record["LABEL_X"], record["LABEL_Y"])
            countries.append(
                {
                    "id": record["ADM0_A3"],
                    "name": record["ADMIN"],
                    "names": {"uk": record["NAME_UK"], "en": record["NAME_EN"], "es": record["NAME_ES"]},
                    "iso3": record["ISO_A3"],
                    "m49": record["UN_A3"],
                    "fips": record["FIPS_10"],
                    "label": label,
                    "path": svg_path(item.shape),
                }
            )
    ids = {country["id"] for country in countries}
    if len(countries) != len(ids) or not {"RUS", "UKR"} <= ids:
        raise ValueError("Invalid country identity registry.")
    return {
        "version": "natural-earth-5.1.1-ukraine-pov-10m-v1",
        "source": "https://www.naturalearthdata.com/downloads/10m-cultural-vectors/",
        "archive_sha256": checksum,
        "projection": "equirectangular",
        "viewBox": [0, 0, WIDTH, HEIGHT],
        "features": countries,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = build(args.archive)
    raw = (json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    args.output.write_bytes(gzip.compress(raw, mtime=0) if args.output.suffix == ".gz" else raw)


if __name__ == "__main__":
    main()
