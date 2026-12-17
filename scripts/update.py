"""Daily job: fetch each approved source, parse, merge into project records.

Usage:
    python scripts/update.py                 # live fetch
    python scripts/update.py --fixture DIR   # read saved pages instead (offline / tests)

If a fetch or parse fails, the project's last good data is kept and the failure
is written to data/review_queue.json.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from importers import metro_notice  # noqa: E402
from merge import merge_events  # noqa: E402

IMPORTERS = {"metro_notice": metro_notice.parse}
UA = "coplanla-bot/0.1 (+https://github.com/thejordanbautista/civicLA; open-source civic calendar)"


def fetch(url: str, fixture_dir: Path | None, source_id: str) -> str:
    if fixture_dir:
        return (fixture_dir / f"{source_id}.html").read_text(encoding="utf-8")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", type=Path)
    ap.add_argument("--data", type=Path, default=ROOT / "data")
    args = ap.parse_args()

    registry = json.loads((args.data / "sources/registry.json").read_text())
    queue: list[dict] = []

    for src in registry["sources"]:
        parse = IMPORTERS.get(src["importer"])
        if not src.get("approved") or not parse or not src.get("project_id"):
            continue  # directory/project-page importers: TODO (see docs/ROADMAP.md)
        path = args.data / "projects" / f"{src['project_id']}.json"
        record = json.loads(path.read_text())
        try:
            html = fetch(src["url"], args.fixture, src["id"])
            scraped = parse(html, src["url"], src["project_id"])["events"]
            if not scraped:
                raise ValueError("parser returned no events; page layout may have changed")
        except Exception as exc:  # keep last good data
            queue.append({"source": src["id"], "error": str(exc)})
            print(f"[keep-last-good] {src['id']}: {exc}")
            continue
        changes = merge_events(record, scraped, src["url"])
        for c in changes:
            print(f"[{src['project_id']}] {c}")
            if "needs review" in c:
                queue.append({"source": src["id"], "change": c})
        path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")

    (args.data / "review_queue.json").write_text(json.dumps(queue, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
