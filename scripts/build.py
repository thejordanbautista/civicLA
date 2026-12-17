"""Turn project records into the static files the site reads.

Outputs (site/data/):
  projects.json   search index + project cards
  events.json     calendar (all events, sorted)
  map.geojson     project geometry + separate meeting-venue points
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA, OUT = ROOT / "data", ROOT / "site" / "data"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    projects, events, features = [], [], []

    for path in sorted((DATA / "projects").glob("*.json")):
        p = json.loads(path.read_text())
        pub_events = [e for e in p.get("events", []) if not e.get("needs_review")]
        projects.append({k: p.get(k) for k in (
            "id", "name", "agency", "decided_by", "topics", "phase", "summary",
            "official_url", "affected_places", "geometry_quality", "last_checked")})
        for e in pub_events:
            events.append({**{k: v for k, v in e.items() if k != "history"},
                           "project_id": p["id"], "project_name": p["name"],
                           "was_rescheduled": bool(e.get("history"))})
            if e.get("venue_coords"):
                features.append({
                    "type": "Feature",
                    "properties": {"layer": "venue", "project_id": p["id"],
                                   "event_id": e["id"], "title": e["title"],
                                   "start": e["start"], "venue": e.get("venue", "")},
                    "geometry": {"type": "Point", "coordinates": e["venue_coords"]},
                })
        geo = json.loads((ROOT / p["geometry_ref"]).read_text())
        for f in geo["features"]:
            f["properties"] = {**f["properties"], "layer": "project",
                               "name": p["name"], "phase": p["phase"]}
            features.append(f)

    # All-places page: every place, with how many projects list it
    # (a city also counts projects listed for its neighborhoods).
    places = json.loads((DATA / "places.json").read_text())
    listed = {}
    for p in projects:
        for name in {a["place"] for a in p.get("affected_places") or []}:
            listed.setdefault(name, set()).add(p["id"])
    parents = {pl["name"]: pl.get("parent") for g in places["groups"] for pl in g["places"]}
    for child, parent in parents.items():
        if parent and child in listed:
            listed.setdefault(parent, set()).update(listed[child])
    for p in projects:
        p["affected_parents"] = sorted({parents[a["place"]] for a in p.get("affected_places") or []
                                        if parents.get(a["place"])})
    for g in places["groups"]:
        for pl in g["places"]:
            pl["projects"] = len(listed.get(pl["name"], ()))
    places.pop("_doc", None)
    (OUT / "places.json").write_text(json.dumps(places, ensure_ascii=False))

    events.sort(key=lambda e: e["start"])
    (OUT / "projects.json").write_text(json.dumps(projects, indent=1, ensure_ascii=False))
    (OUT / "events.json").write_text(json.dumps(events, indent=1, ensure_ascii=False))
    (OUT / "map.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "features": features}, ensure_ascii=False))
    print(f"built {len(projects)} projects, {len(events)} events, {len(features)} map features")


if __name__ == "__main__":
    main()
