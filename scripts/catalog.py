"""Daily catalog run: find everything each agency lists, so nothing is missed.

The catalog (data/catalog/) is the full inventory of what agencies publish. The site only
shows projects that also have a reviewed record in data/projects/. Every new or changed
catalog item goes to data/catalog/review.json for a person (or a build agent) to look at.

Each source is independent: one failing never stops the others.
"""
from __future__ import annotations

import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from importers import caltrans_d7, caltrans_shopp, lacity_calendar, lacity_council, lacity_eir, lacity_hearings, lacounty_bos, lacounty_pw, legistar_site, metro_board, metro_directory, nc_boundaries, metro_events, metro_gis, metro_gtfs, metrolink_score  # noqa: E402

CAT = ROOT / "data" / "catalog"



def main() -> int:
    CAT.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    review_path = CAT / "review.json"
    review = json.loads(review_path.read_text()) if review_path.exists() else []
    status = {}

    try:
        changes = metro_directory.run(CAT / "metro.json")
        review += [{"source": "metro-projects", "found": now, **c} for c in changes]
        status["metro-projects"] = f"ok, {len(changes)} new/changed"
    except Exception as exc:
        traceback.print_exc()
        status["metro-projects"] = f"failed: {exc}"

    for key, fn in (("lacounty-pw", lambda: lacounty_pw.run(CAT / "lacounty-pw.json")),
                    ("caltrans-shopp", lambda: caltrans_shopp.run(CAT / "caltrans-shopp.json", ROOT / ".cache" / "postmiles")),
                    ("metrolink-score", lambda: metrolink_score.run(CAT / "metrolink-score.json")),
                    ("metro-gis", lambda: metro_gis.run(CAT / "metro-gis.json")),
                    ("metro-gtfs", lambda: metro_gtfs.run(CAT / "metro-gtfs.json")),
                    ("metro-events", lambda: metro_events.run(CAT / "metro-events.json"))):
        try:
            changes = fn()
            review += [{"source": key, "found": now, **c} for c in changes]
            status[key] = f"ok, {len(changes)} new/changed"
        except Exception as exc:
            traceback.print_exc()
            status[key] = f"failed: {exc}"

    try:
        changes = lacity_eir.run(CAT / "lacity-eir.json")
        review += [{"source": "lacity-eir", "found": now, **c} for c in changes]
        status["lacity-eir"] = f"ok, {len(changes)} new/changed"
    except Exception as exc:
        traceback.print_exc()
        status["lacity-eir"] = f"failed: {exc}"

    # Meetings and hearings: City Planning, City Council and committees, Legistar agencies.
    # (The Legistar Web API answers 403 for Metro, so legistar_site reads the public calendar pages instead.)
    for key, mod in (("lacity-hearings", lacity_hearings), ("lacity-council", lacity_council), ("legistar-site", legistar_site),
                     ("lacounty-bos", lacounty_bos), ("caltrans-d7", caltrans_d7), ("lacity-calendar", lacity_calendar), ("metro-board", metro_board), ("nc-boundaries", nc_boundaries)):
        try:
            rows = mod.run(CAT / f"{key}.json")
            status[key] = f"ok, {len(rows)} kept"
        except Exception as exc:
            traceback.print_exc()
            status[key] = f"failed: {exc}"

    review_path.write_text(json.dumps(review[-2000:], indent=1, ensure_ascii=False) + "\n")
    (CAT / "status.json").write_text(json.dumps({"checked": now, "sources": status}, indent=1) + "\n")
    for k, v in status.items():
        print(f"{k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
