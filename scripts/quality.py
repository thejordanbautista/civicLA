"""Data quality report for the built site data (site/data/projects.json).

Runs after build.py in the daily job. Writes data/quality.json and prints a short summary.
Exits non-zero only for problems that would embarrass the public site (empty names, duplicate
names, broken links between projects and map shapes), so a bad import can't go live silently.

    python scripts/quality.py            # report
    python scripts/quality.py --strict   # also fail on warnings
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site" / "data"

# Words and fragments that mean a name or summary came through raw from an agency database.
RAW_NAME = [
    (r"\bwork work\b", "repeated word"), (r"\bbtwn?\b", "abbreviation 'btw'"), (r"(?i)\bet\.? al\b", "'et al'"),
    (r"\b(?:PW|EM)\d{3,}", "internal project code"), (r"\(\s*[A-Z]{2,4}\s*\)", "internal code in parentheses"),
    (r"\bto 0\b|\bto [\d.]+$", "limit is a bare number"), (r"\s{2,}", "double space"), (r"^\W|\W-$", "stray punctuation"),
    (r"_", "underscore"), (r"\bNo\.\s*\d", "bridge or file number"), (r"^[A-Z][\w .()-]+? - [A-Z]", "'Place - Location' format"),
]
RAW_SUMMARY = [
    (r"under development in Los Angeles County on Route 0", "Caltrans placeholder text"),
    (r"^[A-Z0-9 ,:&'-]{25,}", "starts in all caps"), (r"Financial Contribution Only", "unexplained acronym (FCO)"),
    (r"\bNo\.\s*53-", "bridge number"), (r"Skip to|Expand Map|Contact Us", "web page chrome"),
]
MAX_PLACES = 25


def check(projects: list[dict], features: list[dict]) -> dict:
    errors, warnings = [], []

    def add(kind, p, msg):
        (errors if kind == "error" else warnings).append({"id": p["id"], "name": p.get("name"), "agency": p.get("agency"), "problem": msg})

    names = collections.Counter((p.get("name") or "").strip().lower() for p in projects)
    ids = collections.Counter(p["id"] for p in projects)
    drawn = {f["properties"]["project_id"] for f in features}
    for p in projects:
        name, summary = (p.get("name") or "").strip(), (p.get("summary") or "").strip()
        if not name:
            add("error", p, "no name")
        elif names[name.lower()] > 1:
            add("error", p, "same name as another project")
        if ids[p["id"]] > 1:
            add("error", p, "duplicate id")
        if p.get("mapped") and p["id"] not in drawn:
            add("error", p, "marked as mapped but has no shape on the map")
        if not p.get("mapped") and not p.get("scope"):
            add("error", p, "not mapped and no explanation (scope) shown")
        if not summary:
            add("warning", p, "no summary")
        elif len(summary) < 50:
            add("warning", p, f"very short summary ({len(summary)} characters)")
        for pat, why in RAW_NAME:
            if re.search(pat, name):
                add("warning", p, f"name: {why}")
        for pat, why in RAW_SUMMARY:
            if re.search(pat, summary):
                add("warning", p, f"summary: {why}")
        if p.get("mapped") and not p.get("places"):
            add("warning", p, "on the map but matched to no place")
        if len(p.get("places") or []) > MAX_PLACES:
            add("warning", p, f"listed for {len(p['places'])} places (over {MAX_PLACES})")
        if p.get("geometry_quality") == "approximate":
            add("warning", p, "shape is approximate")
        if not p.get("official_url"):
            add("warning", p, "no official link")
    by_agency = collections.Counter(p.get("agency") for p in projects)
    mapped = sum(1 for p in projects if p.get("mapped"))
    return {
        "projects": len(projects), "mapped": mapped, "by_agency": dict(by_agency.most_common()),
        "errors": errors, "warnings": warnings,
        "warning_counts": dict(collections.Counter(w["problem"].split(" (")[0] for w in warnings).most_common()),
    }


def main() -> int:
    projects = json.loads((SITE / "projects.json").read_text())
    projects = projects if isinstance(projects, list) else projects.get("projects", [])
    features = json.loads((SITE / "map.geojson").read_text())["features"]
    rep = check(projects, features)
    # the pages' own data shapes: a wrong shape here blanks a whole page
    pl = json.loads((SITE / "places.json").read_text())
    if not (isinstance(pl.get("groups"), list) and all(isinstance(g.get("places"), list) for g in pl["groups"])):
        rep["errors"].append({"id": "places.json", "name": "", "agency": "", "problem": "places.json groups are not a list of groups"})
    ev = json.loads((SITE / "events.json").read_text())
    if not isinstance(ev if isinstance(ev, list) else ev.get("events"), list):
        rep["errors"].append({"id": "events.json", "name": "", "agency": "", "problem": "events.json is not a list"})
    mt = json.loads((SITE / "meetings.json").read_text()) if (SITE / "meetings.json").exists() else []
    if not isinstance(mt, list):
        rep["errors"].append({"id": "meetings.json", "name": "", "agency": "", "problem": "meetings.json is not a list"})
    ids = {p["id"] for p in projects}
    evs = ev if isinstance(ev, list) else ev.get("events", [])
    for e in evs:
        if e.get("project_id") not in ids:
            rep["errors"].append({"id": e.get("id", ""), "name": "", "agency": "", "problem": "date points to a project that isn't on the site"})
        elif not str(e.get("start", ""))[:4].isdigit():
            rep["errors"].append({"id": e.get("id", ""), "name": "", "agency": "", "problem": "date has no start"})
    print(f"calendar: {len(evs)} project dates ({sum(1 for e in evs if e.get('time_tbd'))} without a posted time), "
          f"{len(mt)} agency meetings, {sum(1 for m in mt if m.get('projects'))} with a tracked project on the agenda")
    (ROOT / "data" / "quality.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False) + "\n")
    print(f"quality: {rep['projects']} projects, {rep['mapped']} on the map, "
          f"{len(rep['errors'])} errors, {len(rep['warnings'])} warnings")
    for k, v in rep["warning_counts"].items():
        print(f"  {v:4d}  {k}")
    for e in rep["errors"][:30]:
        print(f"  ERROR {e['id']}: {e['problem']} ({e['name']})")
    strict = "--strict" in sys.argv
    return 1 if rep["errors"] or (strict and rep["warnings"]) else 0


if __name__ == "__main__":
    sys.exit(main())
