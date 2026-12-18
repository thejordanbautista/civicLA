"""Caltrans, all 12 districts: the SHOPP Ten-Year Project Book (every planned state highway
repair and safety project), from the data behind Caltrans' Virtual Project Book dashboard.

Source: https://projectbook.dot.ca.gov/ (Tableau view, CSV export). One row per project activity;
rows are grouped by SHOPP ID.

Map lines: each project's route and begin/end postmiles are placed on Caltrans' own
State Highway Network postmile points (every 0.1 mile, SHN_Postmiles_Tenth), so the line
follows the real highway alignment between the stated limits. Lines are built for counties in
LINE_COUNTIES (the ones coplanla shows); the other districts stay in the catalog without lines.
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

CSV_URL = "https://tableau-public.dot.ca.gov/views/SHOPPProjectBook/ProjectBookDashboard.csv"
DASHBOARD = "https://projectbook.dot.ca.gov/"
POSTMILES = "https://gisdata.dot.ca.gov/arcgis/rest/services/CHhighway/SHN_Postmiles_Tenth/FeatureServer/0/query"
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"
COUNTY_CODE = {
    "Alameda": "ALA", "Alpine": "ALP", "Amador": "AMA", "Butte": "BUT", "Calaveras": "CAL", "Colusa": "COL",
    "Contra Costa": "CC", "Del Norte": "DN", "El Dorado": "ED", "Fresno": "FRE", "Glenn": "GLE", "Humboldt": "HUM",
    "Imperial": "IMP", "Inyo": "INY", "Kern": "KER", "Kings": "KIN", "Lake": "LAK", "Lassen": "LAS",
    "Los Angeles": "LA", "Madera": "MAD", "Marin": "MRN", "Mariposa": "MPA", "Mendocino": "MEN", "Merced": "MER",
    "Modoc": "MOD", "Mono": "MNO", "Monterey": "MON", "Napa": "NAP", "Nevada": "NEV", "Orange": "ORA",
    "Placer": "PLA", "Plumas": "PLU", "Riverside": "RIV", "Sacramento": "SAC", "San Benito": "SBT",
    "San Bernardino": "SBD", "San Diego": "SD", "San Francisco": "SF", "San Joaquin": "SJ",
    "San Luis Obispo": "SLO", "San Mateo": "SM", "Santa Barbara": "SB", "Santa Clara": "SCL", "Santa Cruz": "SCR",
    "Shasta": "SHA", "Sierra": "SIE", "Siskiyou": "SIS", "Solano": "SOL", "Sonoma": "SON", "Stanislaus": "STA",
    "Sutter": "SUT", "Tehama": "TEH", "Trinity": "TRI", "Tulare": "TUL", "Tuolumne": "TUO", "Ventura": "VEN",
    "Yolo": "YOL", "Yuba": "YUB",
}
LINE_COUNTIES = {"LA"}
INTERSTATES = {5, 8, 10, 15, 40, 80, 105, 110, 205, 210, 238, 280, 380, 405, 505, 580, 605, 680, 710, 780, 805, 880, 980}
US_ROUTES = {6, 50, 95, 97, 101, 199, 395}


def get(url: str, timeout: int = 120) -> bytes:
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as exc:          # noqa: BLE001
            last = exc
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"{url[:120]}: {last}")


def route_label(route: str) -> str:
    m = re.match(r"0*(\d+)([A-Z]?)", route or "")
    if not m:
        return f"Route {route}"
    n = int(m.group(1))
    return f"I-{n}" if n in INTERSTATES else f"US-{n}" if n in US_ROUTES else f"SR-{n}"


def pm_split(pm: str) -> tuple[str, float] | None:
    m = re.match(r"\s*([A-Z]?)\s*(\d+(?:\.\d+)?)", pm or "")
    return (m.group(1), float(m.group(2))) if m else None


def col(row: dict, *names: str) -> str:
    for n in names:
        for k, v in row.items():
            if k and k.strip().lower() == n.lower():
                return (v or "").strip()
    return ""


# ---------------------------------------------------------------- postmile lines
_pm_cache: dict[tuple[str, int], list[dict]] = {}


def postmiles(county: str, route: int, cache_dir: Path | None) -> list[dict]:
    key = (county, route)
    if key in _pm_cache:
        return _pm_cache[key]
    f = cache_dir / f"{county}-{route}.json" if cache_dir else None
    if f and f.exists() and time.time() - f.stat().st_mtime < 30 * 86400:
        pts = json.loads(f.read_text())
    else:
        pts, offset = [], 0
        while True:
            q = urllib.parse.urlencode({"where": f"County='{county}' AND Route={route}",
                                        "outFields": "PMPrefix,PM,AlignCode,RteSuffix", "outSR": 4326,
                                        "returnGeometry": "true", "f": "json", "resultOffset": offset,
                                        "resultRecordCount": 2000, "orderByFields": "PM"})
            page = json.loads(get(f"{POSTMILES}?{q}"))
            got = page.get("features") or []
            pts += [{"p": (g["attributes"].get("PMPrefix") or "").strip(), "pm": round(g["attributes"]["PM"], 3),
                     "a": g["attributes"].get("AlignCode") or "", "s": (g["attributes"].get("RteSuffix") or "").strip(),
                     "x": round(g["geometry"]["x"], 6), "y": round(g["geometry"]["y"], 6)} for g in got if g.get("geometry")]
            if len(got) < 2000:
                break
            offset += len(got)
            time.sleep(0.3)
        if f:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(pts))
    _pm_cache[key] = pts
    return pts


def pm_line(county: str, route_s: str, begin: str, end: str, cache_dir: Path | None) -> list[list[float]] | None:
    m = re.match(r"0*(\d+)", route_s or "")
    b, e = pm_split(begin), pm_split(end)
    if not (m and b and e) or county not in LINE_COUNTIES:
        return None
    route = int(m.group(1))
    pts = postmiles(county, route, cache_dir)
    lo, hi = sorted([b[1], e[1]])
    prefixes = {b[0], e[0]}
    # one alignment: Right where the highway is divided, else whatever is there
    best: dict[tuple[str, float], dict] = {}
    for p in pts:
        if lo - 1e-6 <= p["pm"] <= hi + 1e-6 and (p["p"] in prefixes or not p["p"]):
            k = (p["p"], p["pm"])
            if k not in best or (p["a"] == "Right" and best[k]["a"] != "Right"):
                best[k] = p
    seq = sorted(best.values(), key=lambda p: p["pm"])
    if len(seq) < 2:
        return [[seq[0]["x"], seq[0]["y"]]] if seq else None
    return [[p["x"], p["y"]] for p in seq]


# ---------------------------------------------------------------- official highway linework
# Caltrans' Linear Referencing System: the highway centerlines, each vertex carrying its postmile as M.
# Clipping these between a project's begin and end postmiles gives the exact stretch Caltrans means,
# on Caltrans' own geometry (not a dot every tenth of a mile).
LRS = "https://caltrans-gis.dot.ca.gov/arcgis/rest/services/CHhighway/SHN_Postmiles/FeatureServer/0/query"
_lrs_cache: dict[tuple[str, int], list[dict]] = {}


def lrs_segments(county: str, route: int, cache_dir: Path | None) -> list[dict]:
    key = (county, route)
    if key in _lrs_cache:
        return _lrs_cache[key]
    f = cache_dir / f"lrs-{county}-{route}.json" if cache_dir else None
    if f and f.exists() and time.time() - f.stat().st_mtime < 30 * 86400:
        segs = json.loads(f.read_text())
    else:
        q = urllib.parse.urlencode({"where": f"County='{county}' AND Route={route}",
                                    "outFields": "PMRouteID,PMPrefix,PMSuffix,bPM,ePM,AlignCode", "outSR": 4326,
                                    "returnGeometry": "true", "returnM": "true", "f": "json"})
        page = json.loads(get(f"{LRS}?{q}"))
        segs = [{"p": (g["attributes"].get("PMPrefix") or "").strip(), "a": g["attributes"].get("AlignCode") or "",
                 "s": (g["attributes"].get("PMSuffix") or "").strip(),
                 "paths": [[[round(x, 6), round(y, 6), round(m, 4)] for x, y, m in path] for path in g["geometry"]["paths"]]}
                for g in page.get("features") or [] if g.get("geometry")]
        if f:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(segs))
    _lrs_cache[key] = segs
    return segs


def _clip(path: list[list[float]], lo: float, hi: float) -> list[list[float]]:
    """The part of an M-measured path between lo and hi, with interpolated ends."""
    out = []
    for (x1, y1, m1), (x2, y2, m2) in zip(path, path[1:]):
        a, b = sorted([m1, m2])
        if b < lo or a > hi or m1 == m2:
            continue
        def at(m):
            t = (m - m1) / (m2 - m1)
            return [round(x1 + (x2 - x1) * t, 6), round(y1 + (y2 - y1) * t, 6)]
        s, e = max(lo, a), min(hi, b)
        p1, p2 = (at(s), at(e)) if m1 <= m2 else (at(e), at(s))
        if not out or out[-1] != p1:
            out.append(p1)
        out.append(p2)
    return out


def lrs_lines(county: str, route_s: str, begin: str, end: str, cache_dir: Path | None) -> list[list[list[float]]] | None:
    m = re.match(r"0*(\d+)", route_s or "")
    b, e = pm_split(begin), pm_split(end)
    if not (m and b and e) or county not in LINE_COUNTIES:
        return None
    lo, hi = sorted([b[1], e[1]])
    if hi - lo < 0.05:
        return None
    prefixes = {b[0], e[0]}
    segs = lrs_segments(county, int(m.group(1)), cache_dir)
    # one direction only: the Right alignment (on undivided highways Right and Left are the same line)
    lines, covered = [], []
    right = [sg for sg in segs if sg["a"] == "Right"]
    for sg in right:
        if sg["p"] not in prefixes:
            continue
        for path in sg["paths"]:
            c = _clip(path, lo, hi)
            if len(c) >= 2:
                lines.append(c)
                ms = [m for *_, m in path]
                covered.append((max(lo, min(ms)), min(hi, max(ms))))
    # A realigned stretch (prefix R, C …) can sit inside the limits with its own numbering: fill the
    # gaps it covers, but never draw a stretch twice.
    for sg in right:
        if sg["p"] in prefixes:
            continue
        for path in sg["paths"]:
            ms = [m for *_, m in path]
            a, b = max(lo, min(ms)), min(hi, max(ms))
            if b - a > 0.01 and not any(x < b - 0.01 and y > a + 0.01 for x, y in covered):
                c = _clip(path, a, b)
                if len(c) >= 2:
                    lines.append(c)
                    covered.append((a, b))
    return lines or None


def lrs_point(county: str, route_s: str, pm: str, cache_dir: Path | None) -> list[float] | None:
    """The exact spot of one postmile on Caltrans' linework (for bridges, culverts, pump stations …)."""
    m = re.match(r"0*(\d+)", route_s or "")
    p = pm_split(pm)
    if not (m and p) or county not in LINE_COUNTIES:
        return None
    for sg in lrs_segments(county, int(m.group(1)), cache_dir):
        if sg["a"] != "Right" or sg["p"] != p[0]:
            continue
        for path in sg["paths"]:
            for (x1, y1, m1), (x2, y2, m2) in zip(path, path[1:]):
                if min(m1, m2) <= p[1] <= max(m1, m2) and m1 != m2:
                    t = (p[1] - m1) / (m2 - m1)
                    return [round(x1 + (x2 - x1) * t, 6), round(y1 + (y2 - y1) * t, 6)]
    return None


# ---------------------------------------------------------------- import
def run(path: Path, cache_dir: Path | None = None) -> list[dict]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    old = json.loads(path.read_text())["projects"] if path.exists() else {}
    text = get(CSV_URL).decode("utf-8-sig", "replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    by_id: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        sid = col(r, "SHOPP ID")
        if sid:
            by_id[sid].append(r)
    out, changes = {}, []
    for sid, rs in by_id.items():
        r0 = rs[0]
        county_name = col(r0, "County")
        county = COUNTY_CODE.get(county_name, county_name)
        route = col(r0, "Route")
        activities = []
        for r in rs:
            a = col(r, "Activity")
            if a and a not in activities:
                activities.append(a)
        try:
            cost = round(float(col(r0, "Project Cost ($K)").replace(",", "")) * 1000)
        except ValueError:
            cost = None
        try:
            lat, lng = float(col(r0, "Avg. Latitude")), float(col(r0, "Longitude"))
        except ValueError:
            lat = lng = None
        rec = {
            "id": sid, "district": col(r0, "District"), "county": county, "county_name": county_name,
            "route": route, "route_label": route_label(route),
            "begin_pm": col(r0, "Begin Mile"), "end_pm": col(r0, "End Mile"),
            "description": col(r0, "Project Description"), "status": col(r0, "Project Status"),
            "planning_stage": col(r0, "Planning or Post-Planning?"), "advertise_year": col(r0, "Advertised Year"),
            "activities": activities, "category": col(r0, "Activities"), "cost": cost,
            "point": [round(lng, 6), round(lat, 6)] if lat and lng else None,
            "first_seen": (old.get(sid) or {}).get("first_seen", now),
        }
        prev = old.get(sid) or {}
        same_limits = prev and all(prev.get(k) == rec[k] for k in ("route", "begin_pm", "end_pm", "county"))
        if county in LINE_COUNTIES:
            rec["line"] = prev.get("line") if same_limits and prev.get("line") else pm_line(
                county, route, rec["begin_pm"], rec["end_pm"], cache_dir)
            if same_limits and prev.get("lines_lrs") is not None and prev.get("lrs_v") == 3:
                rec["lines_lrs"], rec["lrs_v"] = prev["lines_lrs"], 3
                if prev.get("point_lrs"):
                    rec["point_lrs"] = prev["point_lrs"]
            else:
                try:
                    rec["lines_lrs"] = lrs_lines(county, route, rec["begin_pm"], rec["end_pm"], cache_dir) or []
                    rec["lrs_v"] = 3
                    b, e = pm_split(rec["begin_pm"]), pm_split(rec["end_pm"])
                    if b and e and abs(e[1] - b[1]) <= 0.15:
                        rec["point_lrs"] = lrs_point(county, route, rec["begin_pm"], cache_dir)
                except Exception as exc:          # noqa: BLE001  (keep the postmile-dot line)
                    print(f"  caltrans-shopp: LRS {route} failed: {exc}")
        out[sid] = rec
        if not prev:
            changes.append({"change": "new", "id": sid, "title": f"{rec['route_label']} ({county_name})", "link": DASHBOARD})
        elif prev.get("status") != rec["status"]:
            changes.append({"change": f"status {prev.get('status')} → {rec['status']}", "id": sid,
                            "title": f"{rec['route_label']} ({county_name})", "link": DASHBOARD})
    for sid, prev in old.items():
        if sid not in out:
            out[sid] = {**prev, "status_in_book": "no longer listed"}
    path.write_text(json.dumps({"source": DASHBOARD, "data": CSV_URL, "checked": now, "projects": out},
                               separators=(",", ":"), ensure_ascii=False) + "\n")
    dists = defaultdict(int)
    for rec in out.values():
        dists[rec.get("district")] += 1
    print(f"caltrans-shopp: {len(out)} projects across districts {dict(sorted(dists.items()))}; "
          f"{sum(1 for r in out.values() if r.get('line'))} with highway lines, "
          f"{sum(1 for r in out.values() if r.get('lines_lrs'))} on Caltrans' LRS linework")
    return changes
