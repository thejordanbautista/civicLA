"""LA County Public Works: every project the department publishes on its projects map.

Source: the map service behind https://pw.lacounty.gov/gis/projectsmap/ (PIW project database),
layers for project points, lines and polygons. Only records marked for the public
(SHOW_ON_INTERNET = 1) are read. Geometry is the department's own drawn project extent.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://dpw.gis.lacounty.gov/dpw/rest/services/Regional_Projects/PW_Project_Locations/MapServer"
LAYERS = {3: "points", 4: "lines", 5: "polygons"}
FIELDS = ("PROJECT_ID,PROJECT_NAME,PROJECT_STATUS,PROJECT_SCOPE,PROJECT_SCOPE_DESC,PROJECT_LIMIT,PROJECT_TYPE,"
          "PUBLIC_PROJECT_TYPE,PROJECT_STARTDATE,PROJECT_ENDDATE,CONSTRUCTION_BEGIN_PUBLIC,CON_BEGIN_PUBLIC_DISP,"
          "WEBSITE,CITY_COMMUNITY,SUP_DISTS,RECORD_MANAGER,PROJ_BUDGET_TPCE,PROJECT_BUDGET")
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"
PUBLIC_MAP = "https://pw.lacounty.gov/gis/projectsmap/"


def get(url: str, timeout: int = 90) -> dict:
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as exc:          # noqa: BLE001
            last = exc
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"{url[:120]}: {last}")


def rnd(c):
    return [rnd(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], 6), round(c[1], 6)]


def fetch_layer(layer: int) -> list[dict]:
    feats, offset = [], 0
    while True:
        q = urllib.parse.urlencode({"where": "SHOW_ON_INTERNET='1'", "outFields": FIELDS, "returnGeometry": "true",
                                    "outSR": 4326, "f": "geojson", "resultOffset": offset, "resultRecordCount": 500})
        page = get(f"{BASE}/{layer}/query?{q}")
        got = page.get("features") or []
        feats += got
        if len(got) < 500:
            return feats
        offset += len(got)


def _date(s):
    """'08/22/2028' → '2028-08-22'."""
    try:
        return datetime.strptime((s or "").strip(), "%m/%d/%Y").date().isoformat()
    except ValueError:
        return None


def run(path: Path) -> list[dict]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    old = json.loads(path.read_text())["projects"] if path.exists() else {}
    out: dict[str, dict] = {}
    for layer, kind in LAYERS.items():
        for f in fetch_layer(layer):
            p = f.get("properties") or {}
            pid = (p.get("PROJECT_ID") or "").strip()
            g = f.get("geometry")
            if not pid:
                continue
            rec = out.setdefault(pid, {
                "id": pid, "name": (p.get("PROJECT_NAME") or pid).strip(),
                "status": p.get("PROJECT_STATUS"), "scope": (p.get("PROJECT_SCOPE") or "").strip(),
                "description": (p.get("PROJECT_SCOPE_DESC") or "").strip(),
                "limits": (p.get("PROJECT_LIMIT") or "").strip(),
                "type": p.get("PROJECT_TYPE"), "public_type": p.get("PUBLIC_PROJECT_TYPE"),
                "start": _date(p.get("PROJECT_STARTDATE")), "end": _date(p.get("PROJECT_ENDDATE")),
                "construction_begins": p.get("CON_BEGIN_PUBLIC_DISP"),
                "website": (p.get("WEBSITE") or "").strip() or None,
                "communities": sorted({c.strip() for c in (p.get("CITY_COMMUNITY") or "").split(",") if c.strip()}),
                "division": p.get("RECORD_MANAGER"),
                "geometry": {"points": [], "lines": [], "polygons": []},
                "first_seen": (old.get(pid) or {}).get("first_seen", now),
            })
            if g and g.get("coordinates"):
                rec["geometry"][kind].append({"type": g["type"], "coordinates": rnd(g["coordinates"])})
    changes = []
    for pid, rec in out.items():
        prev = old.get(pid)
        if not prev:
            changes.append({"change": "new", "id": pid, "title": rec["name"], "link": rec.get("website") or PUBLIC_MAP})
        elif prev.get("status") != rec["status"]:
            changes.append({"change": f"status {prev.get('status')} → {rec['status']}", "id": pid, "title": rec["name"],
                            "link": rec.get("website") or PUBLIC_MAP})
    for pid, prev in old.items():
        if pid not in out:
            out[pid] = {**prev, "status_on_site": "removed_from_map"}
    path.write_text(json.dumps({"source": PUBLIC_MAP, "service": BASE, "checked": now, "projects": out},
                               separators=(",", ":"), ensure_ascii=False) + "\n")
    print(f"lacounty-pw: {len(out)} projects, {len(changes)} new/changed")
    return changes
