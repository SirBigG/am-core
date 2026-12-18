"""Keep the full design-system appendix in AGENTS.md aligned with its sources."""

import argparse
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs/engineering/design-system"
FILES = ["ADOPTION.md", "README.md", "interactions.md", "layout.md", "cards-and-images.md",
         "data-formatting.md", "writing.md", "charts.md", "quality.md", "migration.md",
         "handoff.md", "roadmap.md"]
START = "<!-- AGROMEGA-DESIGN-SYSTEM:START -->"
END = "<!-- AGROMEGA-DESIGN-SYSTEM:END -->"


def appendix():
    result = [START, "## Повний довідник дизайн-системи AgroMega", "",
              "Автоматично включено з тематичних документів. Не редагувати вручну. "
              "Для оновлення: `python3 tools/design-system/sync_agent_docs.py`. "
              "Статус інтеграції в ADOPTION.md має пріоритет над історичними звітами міграції.", ""]
    for name in FILES:
        path = DOCS / name
        content = path.read_text()
        def link(match):
            target = match[2]
            if target.startswith(("http:", "https:", "mailto:", "#", "/")):
                return match[0]
            base, sep, anchor = target.partition("#")
            absolute = (path.parent / base).resolve()
            return f"[{match[1]}]({absolute.relative_to(ROOT).as_posix()}{sep}{anchor})"
        content = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, content)
        content = re.sub(r"^(#{1,6}) ", lambda m: "#" * min(6, len(m[1]) + 2) + " ", content, flags=re.M)
        result.extend([f"<!-- Source: docs/engineering/design-system/{name} -->", content.rstrip(), ""])
    result.append(END)
    return "\n".join(result) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = ROOT / "AGENTS.md"
    current = path.read_text()
    if START in current:
        before, tail = current.split(START, 1)
        _, after = tail.split(END, 1)
        desired = before + appendix() + after.lstrip("\n")
    else:
        desired = current.rstrip() + "\n\n" + appendix()
    if args.check:
        if current != desired:
            raise SystemExit("AGENTS.md design appendix is stale; run sync_agent_docs.py")
        print("AGENTS.md design appendix matches all 12 source documents")
    else:
        path.write_text(desired)
        print("Updated AGENTS.md design appendix")


if __name__ == "__main__":
    main()
