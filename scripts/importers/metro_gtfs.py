"""Route shapes from LA Metro's published GTFS schedule data (the same files trip planners use).

A bus or rail line's GTFS "shape" is the exact path its vehicles drive, so it is the most accurate
line for projects on an existing Metro line (G Line busway improvements, for example).

Writes data/catalog/metro-gtfs.json: {"routes": {"<route_id>": {"name": ..., "paths": [[[lng, lat], ...]]}}}
Only the routes listed in ROUTES are kept, to keep the file small.
"""
from __future__ import annotations

import csv
import io
import json
import urllib.request
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

FEEDS = {
    "bus": "https://gitlab.com/LACMTA/gtfs_bus/-/raw/master/gtfs_bus.zip",
    "rail": "https://gitlab.com/LACMTA/gtfs_rail/-/raw/master/gtfs_rail.zip",
}
# route_id → why we keep it
ROUTES = {"901": "G Line (busway)", "910": "J Line", "801": "A Line", "802": "B Line", "803": "C Line",
          "804": "E Line", "805": "D Line", "807": "K Line"}
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA)"


def _rows(z: zipfile.ZipFile, name: str):
    with z.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, "utf-8-sig"))


def run(path: Path) -> list[dict]:
    if path.exists() and json.loads(path.read_text()).get("checked", "") > (
            datetime.now(timezone.utc).replace(microsecond=0) - __import__("datetime").timedelta(days=7)).isoformat():
        print("metro-gtfs: checked within the last week; kept")
        return []
    out: dict[str, dict] = {}
    for kind, url in FEEDS.items():
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=180) as r:
            z = zipfile.ZipFile(io.BytesIO(r.read()))
        names = {row["route_id"]: (row.get("route_short_name") or row.get("route_long_name") or "")
                 for row in _rows(z, "routes.txt")}
        want = {rid for rid in names if rid.split("-")[0] in ROUTES}
        shapes_for = defaultdict(set)
        for row in _rows(z, "trips.txt"):
            if row["route_id"] in want and row.get("shape_id"):
                shapes_for[row["route_id"]].add(row["shape_id"])
        need = {s for v in shapes_for.values() for s in v}
        pts = defaultdict(list)
        for row in _rows(z, "shapes.txt"):
            if row["shape_id"] in need:
                pts[row["shape_id"]].append((int(row["shape_pt_sequence"]), round(float(row["shape_pt_lon"]), 6),
                                             round(float(row["shape_pt_lat"]), 6)))
        for rid, sids in shapes_for.items():
            # the longest shape covers the whole line; one direction is enough to draw it
            lines = sorted(([[x, y] for _, x, y in sorted(pts[s])] for s in sids if pts[s]), key=len, reverse=True)[:1]
            out[rid.split("-")[0]] = {"name": names.get(rid) or ROUTES[rid.split("-")[0]], "feed": kind, "paths": lines}
    path.write_text(json.dumps({"source": FEEDS, "checked": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "routes": out}, separators=(",", ":")) + "\n")
    print(f"metro-gtfs: {len(out)} routes with shapes ({', '.join(sorted(out))})")
    return []
