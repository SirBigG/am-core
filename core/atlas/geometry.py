"""Load immutable, content-addressed geometry bundled with the application."""

import gzip
import hashlib
import json
import re
import zlib
from functools import lru_cache
from pathlib import Path

CURRENT_GEOMETRY_SHA256 = "d0877128139444000b0c1e93d06b29da21b1727cf14804b941fc01a9146c78ab"
CURRENT_GEOMETRY_VERSION = "natural-earth-5.1.1-ukraine-pov-10m-v1"
GEOMETRY_DIRECTORY = Path(__file__).parent / "geometry_assets"


@lru_cache(maxsize=4)
def load_geometry_asset(digest: str, version: str) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("The atlas release has no valid geometry asset digest.")
    path = GEOMETRY_DIRECTORY / f"world-{digest}.json.gz"
    try:
        data = gzip.decompress(path.read_bytes())
    except (OSError, EOFError, zlib.error) as error:
        raise ValueError("The atlas release geometry asset is unavailable.") from error
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("The atlas release geometry asset digest does not match.")
    document = json.loads(data)
    if not isinstance(document, dict) or document.get("version") != version:
        raise ValueError("The atlas release geometry asset version does not match.")
    features = document.get("features")
    if not isinstance(features, list) or not all(
        isinstance(feature, dict)
        and isinstance(feature.get("id"), str)
        and feature["id"]
        and isinstance(feature.get("path"), str)
        and feature["path"]
        for feature in features
    ):
        raise ValueError("The atlas release geometry has invalid features.")
    ids = [feature["id"] for feature in features]
    if len(set(ids)) != len(ids) or not {"UKR", "RUS"} <= set(ids):
        raise ValueError("The atlas release geometry has an invalid territory registry.")
    return data
