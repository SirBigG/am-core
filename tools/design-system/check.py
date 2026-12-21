#!/usr/bin/env python3
"""Design system source gate.

Runs without Django, npm or third-party packages.
"""

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
TOKENS = ROOT / "frontend/src/scss/_design-tokens.scss"
COLORS = re.compile(r"#[\da-fA-F]{3,8}\b|rgba?\([^)]*\)|hsla?\([^)]*\)")
LEGACY = [
    "frontend/src/scss/_market.scss",
    "frontend/src/scss/_potato-hero.scss",
    "frontend/src/scss/_potato-sections.scss",
    "core/pro_auth/templates/pro_auth/profile/profile.css",
    "core/pro_auth/templates/pro_auth/profile/diary.css",
]


def legacy_counts():
    return {name: dict(Counter(COLORS.findall((ROOT / name).read_text()))) for name in LEGACY}


def check():
    errors = []
    scss = ROOT / "frontend/src/scss"
    sources = [*scss.glob("*design*.scss"), *scss.glob("planner.scss"), *scss.glob("atlas.scss")]
    defined = set(re.findall(r"(--ag-[\w-]+)\s*:", TOKENS.read_text()))
    for path in sources:
        text = path.read_text()
        if path != TOKENS and COLORS.search(text):
            errors.append(f"{path.name}: literal color outside tokens")
        for name in re.findall(r"var\((--ag-[\w-]+)", text):
            if name not in defined:
                errors.append(f"{path.name}: undefined {name}")
    baseline = json.loads((HERE / "legacy-colors.json").read_text())
    for name, counts in legacy_counts().items():
        for color, count in counts.items():
            if count > baseline.get(name, {}).get(color, 0):
                errors.append(f"{name}: new legacy color occurrence {color}; use a token")
    for path in (ROOT / "docs/engineering/design-system").glob("*.md"):
        for target in re.findall(r"\]\(([^)]+)\)", path.read_text()):
            if not target.startswith(("http", "#", "/")) and not (path.parent / target.split("#")[0]).exists():
                errors.append(f"{path.name}: missing link {target}")
    controls = (ROOT / "frontend/src/scss/_potato-controls.scss").read_text()
    if "{" in controls:
        errors.append("Duplicate potato controls returned; extend shared component instead")
    if errors:
        raise SystemExit("\n".join(errors))
    print(
        "Design source checks passed: token colors, defined variables, legacy color budget, documentation links, control ownership."
    )


if __name__ == "__main__":
    check()
