"""Turn project records + county boundaries into the static files the site reads.

Outputs (site/data/):
  projects.json    project cards, the places each is listed for, and sample points (for radius search)
  events.json      calendar (published events only, sorted)
  map.geojson      project geometry + separate meeting-location points
  places.geojson   every place in LA County: outline, display name, kind
  places.json      the All places page: groups of places with project counts
  aliases.json     other names people type (Sawtelle -> West Los Angeles, ...)

A place is listed for a project when either:
  - an official document names it (data/projects/*.json -> affected_places), or
  - the project's mapped area crosses or sits inside the place's county boundary.
Meeting locations never count.
"""
from __future__ import annotations

import collections
import json
import math
from datetime import datetime, timedelta, timezone
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import geo  # noqa: E402
import metadata  # noqa: E402

DATA, OUT = ROOT / "data", ROOT / "site" / "data"
MAP_REASON = "The project area crosses or is inside this place's boundary (LA County boundary data)."


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def load_places() -> list[dict]:
    path = DATA / "geo" / "places.geojson"
    if not path.exists():
        return []
    feats = json.loads(path.read_text())["features"]
    # Unique, readable display names.
    cities = {f["properties"]["name"] for f in feats if f["properties"]["kind"] == "city"}
    hood_counts = Counter(f["properties"]["name"] for f in feats if f["properties"]["kind"] == "neighborhood")
    split = {f["properties"]["parent"] for f in feats if f["properties"]["kind"] == "neighborhood"}
    taken = cities | set(hood_counts)
    out = []
    for f in feats:
        p = f["properties"]
        name, kind, parent = p["name"], p["kind"], p.get("parent")
        if kind == "unincorporated" and name in taken:
            display = f"Unincorporated {name}"
        elif kind == "neighborhood" and (hood_counts[name] > 1 or name in cities):
            display = f"{name} ({parent})"
        else:
            display = name
        out.append({"type": "Feature", "geometry": f["geometry"], "properties": {
            "id": slug(display), "name": display, "kind": kind, "parent": parent,
            "split": kind == "city" and name in split,
            "bbox": [round(v, 5) for v in geo.bbox(f["geometry"])],
        }})
    return out


HEADER_BLOCK = re.compile(r"\bProject Type\b.*?(?=(?:\b(?:View Map )?Expand Map\b|\bContact\b)(?!.*\b(?:Expand Map|Contact)\b))(?:(?:View Map )?Expand Map|Contact)\s*", re.S)
NAV_WORDS = re.compile(r"^(?:(?:News|Events|Documents|FAQs|Contact|View Map|Expand Map|Resources|Updates)\s+)+")


# Stock lines Metro repeats across pages; they say nothing about the project itself.
BOILER = re.compile(r"^(Metro has a plan to make it easier to get around|Bus service is the backbone|About the |"
                    r"Gridlock steals valuable time|Yet efforts to ease traffic)", re.I)


def _sentences(t: str) -> list[str]:
    return [x for x in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"(])", t) if x and not BOILER.match(x)]


def clean_summary(title: str, text: str, page: str = "") -> str:
    """Metro's excerpts start with the page header (tagline, Project Type, Current Phase, tab names).
    Prefer the first factual sentences of the body (completed from the page text when the excerpt is cut off);
    fall back to the tagline. Never end mid-word."""
    t = re.sub(r"\s+", " ", text).strip()
    if t.lower().startswith(title.lower()):
        t = t[len(title):].strip(" :-–")
    tagline, body = t, ""
    if "Project Type" in t:
        tagline, rest = t.split("Project Type", 1)
        m = re.search(r"(?:Expand Map|Contact)\s+(.*)$", rest)
        body = NAV_WORDS.sub("", m.group(1)) if m else ""
    else:
        tagline, body = "", t
    tagline = tagline.strip()
    cut = body.endswith(("[…]", "[...]", "…"))
    body = re.sub(r"\s*\[(?:…|\.\.\.)\]$|…$", "", body).strip()
    if cut and page:
        flat = re.sub(r"\s+", " ", page)
        i = flat.find(body[:60])
        if i >= 0:
            body = flat[i:i + 1200]
            cut = False
    first = (_sentences(body) or [""])[0]
    if not first or (tagline and re.search(r"\bthis plan\b", first, re.I)):
        body = ""
    pick = body if len(body) >= 40 and not cut else (tagline or body)
    out = ""
    for snt in _sentences(pick):
        if out and len(out) + len(snt) > 280:
            break
        out += (" " if out else "") + snt
        if len(out) > 140:
            break
    if not out.endswith((".", "!", "?")):
        # a complete short text without a full stop just needs one; only a long one is cut
        out = (out.rstrip(",;: -") + ".") if len(out) <= 240 and not cut else out[:240].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    out = out.strip()
    if out in ("", "…") and tagline:
        return clean_summary(title, tagline)
    if out in ("", "…") and page and page[:200] != text[:200]:
        return clean_summary(title, page[:2000], "")
    if out and out[0].islower():
        out = title.strip() + " " + out
    return out


ROLE_TO_LAYER = {"project": "project", "study_corridor": "project", "band": "band", "site": "site", "area": "area", "stop": "stop"}


def shape_info():
    """Shapes built by scripts/shapes.py: report (which passed checks) and recipes (limits, scope)."""
    rep = DATA / "shapes" / "report.json"
    report = json.loads(rep.read_text())["projects"] if rep.exists() else {}
    recipes = {}
    for f in sorted((DATA / "shapes").glob("*.json")):
        if f.name != "report.json":
            recipes.update(json.loads(f.read_text()).get("projects", {}))
    return report, recipes


def place_at(places, pt):
    """The most specific place (smallest outline) that holds a point: a neighborhood before its city."""
    best = None
    for pl in places:
        b = pl["properties"]["bbox"]
        if geo.contains(pl["geometry"], pt, b):
            area = (b[2] - b[0]) * (b[3] - b[1])
            if best is None or area < best[0]:
                best = (area, pl["properties"]["name"])
    return best[1] if best else None


def _inner(geom):
    """Points that say where a project is without grazing its neighbors: a line's own points, and for a
    site its outline pulled 25% toward its middle plus the middle (an outline drawn along a street or
    city line would otherwise 'touch' the place across it)."""
    if geom["type"] not in ("Polygon", "MultiPolygon"):
        return geo.samples(geom)
    out = []
    for poly in geo.polygons(geom):
        ring = poly[0]
        cx, cy = sum(x for x, _ in ring) / len(ring), sum(y for _, y in ring) / len(ring)
        out.append([cx, cy])
        out += [[cx + (x - cx) * 0.75, cy + (y - cy) * 0.75] for x, y in geo.densify(ring, 100)]
    return out


def match_places(places, geom_fc, official):
    """Official places first; then any place the project's line, band or site crosses or sits in."""
    pts = [pt for f in geom_fc["features"] for pt in geo.samples(f["geometry"])]
    test = [pt for f in geom_fc["features"] if f["properties"].get("role") != "area" for pt in _inner(f["geometry"])]
    listed = {a["place"]: {"place": a["place"], "reason": a["reason"], "basis": "official"} for a in official or []}
    for pl in places:
        pr = pl["properties"]
        if pr["name"] not in listed and any(geo.contains(pl["geometry"], pt, pr["bbox"]) for pt in test):
            listed[pr["name"]] = {"place": pr["name"], "reason": MAP_REASON, "basis": "map"}
    for f in geom_fc["features"]:
        if f["geometry"]["type"] in ("Polygon", "MultiPolygon") and f["properties"].get("role") == "area":
            fb = geo.bbox(f["geometry"])
            for pl in places:
                pr = pl["properties"]; b = pr["bbox"]
                c = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]
                if pr["name"] not in listed and geo.contains(f["geometry"], c, fb) and geo.contains(pl["geometry"], c, b):
                    listed[pr["name"]] = {"place": pr["name"], "reason": MAP_REASON, "basis": "map"}
    # The county's "Unincorporated Florence-Firestone" and the neighborhood "Florence-Firestone" are one place to a reader.
    for nm in [n for n in listed if n.startswith("Unincorporated ") and n[len("Unincorporated "):] in listed]:
        del listed[nm]
    # A neighborhood is more useful than its whole city: drop "Los Angeles" when Exposition Park is listed.
    parents = {pl["properties"].get("parent") for pl in places if pl["properties"]["name"] in listed}
    for par in parents:
        if par and par in listed and listed[par]["basis"] == "map":
            del listed[par]
    line_pts = [pt for f in geom_fc["features"] if f["properties"].get("role", "project") in ("project", "study_corridor", "site")
                for pt in geo.samples(f["geometry"])]
    return list(listed.values()), pts, line_pts


def metro_points(url, geom_fc=None):
    """Stations or work locations Metro (or LADOT) publishes for a project, as 'stop' map features.
    With the project's drawn shape, only points within 300 m of it are kept (a station on a later phase
    of the same corridor isn't this project's)."""
    if METRO_GIS is None:
        metro_official(url)
    m = re.search(r"metro\.net/projects/([^/?#]+)", url or "")
    rec = METRO_GIS.get(m.group(1).lower()) if m else None
    pts = (rec or {}).get("points", [])
    if geom_fc and pts:
        near = [q for f in geom_fc["features"] for q in geo.samples(f["geometry"])]
        dist = lambda a, b: math.hypot((a[0] - b[0]) * 92500, (a[1] - b[1]) * 111000)
        pts = [p for p in pts if near and min(dist(p["coords"], q) for q in near) <= 300]
    return [{"type": "Feature", "geometry": {"type": "Point", "coordinates": p["coords"]},
             "properties": {"role": "stop", "label": p["what"]}} for p in pts]


def map_features(pid, name, phase, geom_fc):
    out = []
    for f in geom_fc["features"]:
        role = f["properties"].get("role", "project")
        out.append({"type": "Feature", "geometry": f["geometry"],
                    "properties": {"layer": ROLE_TO_LAYER.get(role, "project"), "project_id": pid, "name": name, "phase": phase,
                                   "quality": f["properties"].get("quality", "approximate"), "label": f["properties"].get("label", "")}})
    return out


# A crisp line on the map only where the agency itself publishes the linework. Anything we drew ourselves
# (from a project description, a planning sketch, or streets snapped to a sketch) is shown as a soft area instead.
OFFICIAL_LINE = ("Line: Caltrans' official highway linework", "Line: Caltrans' own postmile points",
                 "Line: LA Metro's own project map layer", "Line: the G Line's own route",
                 "Outline: the project extent drawn by LA County Public Works")
AREA_NOTE = ("Shown as an area: the agency hasn't published official linework for this project, so the band marks "
             "where it runs rather than an exact route.")


def map_category(p: dict) -> str:
    """The colour family on the map: transit, highways, streets and roads, water, development."""
    t = set(p.get("topics") or [])
    if t & {"development", "planning"}:
        return "development"
    if "water" in t:
        return "water"
    mode = p.get("mode") or ""
    if mode in ("Freeway", "Highway"):
        return "highway"
    if mode in ("Rail", "Bus", "Mixed-mode") or re.search(r"\b(Line|Rail|Transit|Metrolink|Station|Track|Siding|BRT|Busway)\b", p["name"]):
        return "transit"
    return "street"


def _named_route(recipe: dict) -> tuple[str, str] | None:
    """(road label, style) when a shape recipe follows one named freeway, street or existing track."""
    feats = recipe.get("features") or []
    if len(feats) != 1:
        return None
    m = feats[0].get("match") or {}
    if m.get("ref"):
        ref = m["ref"]
        lab = re.sub(r"^I (\d+)$", r"I-\1", ref)
        lab = re.sub(r"^(CA|US) (\d+)$", lambda x: ("SR-" if x[1] == "CA" else "US-") + x[2], lab)
        return lab, "road"
    if m.get("name") and set(m.get("highway") or []) <= {"trunk", "primary", "secondary", "tertiary", "unclassified", "residential"}:
        name = m["name"].rstrip("$")
        for a, b in (("Avenue", "Ave"), ("Boulevard", "Blvd"), ("Street", "St")):
            name = re.sub(rf"\b{a}$", b, name)
        return name, "road"
    if m.get("railway") == ["rail"] and m.get("no_service"):
        return "the existing tracks", "rail"
    return None


def _recipes() -> dict:
    out = {}
    for f in ("metro.json", "metrolink.json"):
        path = ROOT / "data" / "shapes" / f
        if path.exists():
            out.update(json.loads(path.read_text()).get("projects", {}))
    return out


def finalize_map(features: list, projects: list) -> None:
    byid = {p["id"]: p for p in projects}
    recipes = _recipes()
    for f in features:
        pr = f["properties"]
        p = byid.get(pr.get("project_id"))
        if not p:
            continue
        pr["cat"] = cat = map_category(p)
        if pr.get("layer") == "project":
            named = _named_route(recipes.get(p["id"], {}))
            if (p.get("shape_note") or "").startswith(OFFICIAL_LINE):
                pr["style"] = "rail" if cat == "transit" and p.get("mode") != "Bus" else "road"
            elif named:
                # follows one named freeway, street or track exactly: show it as that road, highlighted and tappable
                pr["road"], pr["style"] = named
                p["named_route"] = named[0]
            else:
                pr["layer"] = "route_area"            # drawn as a soft band, never as a precise line
                p["route_shown_as_area"] = True
        elif pr.get("layer") == "site" and pr.get("quality") == "approximate":
            pr["layer"] = "area"
    for p in projects:
        if p.get("route_shown_as_area"):
            p["shape_note"] = AREA_NOTE + (" Based on: " + p["shape_note"].removeprefix("Line: ") if p.get("shape_note") else "")
            p["geometry_quality"] = "approximate"
        elif p.get("named_route"):
            p["shape_note"] = (f"Highlights {p['named_route']} between the limits the agency names. The agency hasn't published "
                               "its own map line, so " + ("which track is affected" if p["named_route"] == "the existing tracks"
                                                         else "the exact lanes or side of the road") + " may differ.")
            p["geometry_quality"] = "mapped"
        p["map_cat"] = map_category(p)


SCOPE_LABEL = {"countywide": "Countywide", "route under study": "Route not decided yet",
               "several locations": "Several locations", "not mapped yet": "Not on the map yet"}


EIR_STEPS = [("Notice of Preparation", "Notice of preparation and scoping"), ("Draft EIR", "Draft environmental report"),
             ("Final EIR", "Final environmental report")]


def _slug(x: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", x.lower()).strip("-")


def _title(t: str) -> str:
    # "Boyle Heights Community Plan Update/Actualización del Plan…" → the English half
    a, _, b = t.partition("/")
    return a.strip() if b and re.search(r"[áéíóúñÁÉÍÓÚÑ]|\b(del|de la|Actualizaci)", b) else t.strip()


def tight_cluster(geom, near=None, max_m=700):
    """Drop stray parcels: a same-numbered address on a same-named street across town (W 5th vs E 5th).
    Parts more than max_m from the geocoded address (or from the parts' median) are left out."""
    if geom.get("type") != "MultiPolygon" or len(geom["coordinates"]) < 2:
        return geom
    cents = [(sum(x for x, _ in poly[0]) / len(poly[0]), sum(y for _, y in poly[0]) / len(poly[0])) for poly in geom["coordinates"]]
    dist = lambda a, b: math.hypot((a[0] - b[0]) * 92500, (a[1] - b[1]) * 111000)
    ref = near or cents[max(range(len(cents)), key=lambda i: sum(dist(cents[i], c) <= max_m for c in cents))]
    keep = [poly for poly, c in zip(geom["coordinates"], cents) if dist(c, ref) <= max_m]
    return {"type": "MultiPolygon", "coordinates": keep or geom["coordinates"]}


def _eir_fallback(rec):
    """When the notice's description can't be read: what it is and where, from the notice's own fields."""
    where = rec.get("address") or (rec.get("location") or "").split(";")[0][:120]
    stage = {"Notice of Preparation": "the start of its environmental review", "Draft EIR": "its draft environmental report",
             "Final EIR": "its final environmental report"}.get(rec.get("stage"), "environmental review")
    area = f" in the {rec['plan_areas']} community plan area" if rec.get("plan_areas") else ""
    return (f"A proposed project at {where}{area}. LA City Planning has published {stage}; "
            f"the official page has the full description.") if where else ""


def add_lacity_eirs(projects, events, features, places):
    """LA City Planning EIR cases: current ones (recent case, recent dates, or an open comment period)."""
    path = DATA / "catalog" / "lacity-eir.json"
    if not path.exists():
        return
    from importers.lacity_eir import case_year          # noqa: E402
    today = datetime.now(timezone.utc).date().isoformat()
    for rec in json.loads(path.read_text())["projects"].values():
        if rec.get("status") == "removed_from_site" or not rec.get("stage") or not rec.get("fetched"):
            continue
        yr = case_year(rec["case"]) or 0
        recent = yr >= 2021 or (rec.get("latest_date") or "") >= "2024-01-01" or (rec.get("comment_due") or "") >= today
        if not recent:
            continue
        pid = "lacity-" + _slug(rec["case"])
        name = _title(rec["title"])
        url = rec.get("stage_url") or "https://planning.lacity.gov/development-services/eir"
        stage_i = [lbl for lbl, _ in EIR_STEPS].index(rec["stage"])
        steps = [{"name": nm, "status": "done" if i < stage_i else "current" if i == stage_i else "upcoming",
                  **({"note": f"Comments due {datetime.fromisoformat(rec['comment_due']).strftime('%b %-d, %Y')}"}
                     if i == stage_i and (rec.get("comment_due") or "") >= today else {})}
                 for i, (_, nm) in enumerate(EIR_STEPS)]
        steps.append({"name": "Decision (City Planning Commission or City Council)", "status": "upcoming"})
        desc = rec.get("description") or ""
        summary = clean_summary(name, re.sub(r"\s*\((?:the )?(?:Project|Proposed Project)\)", "", desc)) if desc else ""
        fc = None
        if rec.get("parcel"):
            fc = {"type": "FeatureCollection", "features": [
                {"type": "Feature", "geometry": tight_cluster(rec["parcel"]), "properties": {"role": "site", "quality": "mapped",
                 "label": "Parcels at the addresses on the notice (LA County Assessor)"}}]}
        elif not rec.get("point"):
            cpas = cpa_matches(" ".join([rec["title"], rec.get("plan_areas") or "", (rec.get("location") or "")[:1500]]))
            if cpas:
                fc = {"type": "FeatureCollection", "features": [
                    {"type": "Feature", "geometry": c["geometry"],
                     "properties": {"role": "area", "quality": "mapped", "label": f"{c['properties']['name']} Community Plan Area"}}
                    for c in cpas]}
        if fc is None and rec.get("point"):
            fc = {"type": "FeatureCollection", "features": [
                {"type": "Feature", "geometry": {"type": "Point", "coordinates": rec["point"]},
                 "properties": {"role": "site", "quality": "approximate", "label": rec.get("address", "")}}]}
        card = {
            "id": pid, "name": name, "agency": "LA City Planning", "decided_by": None,
            "topics": [rec.get("topic", "development")], "phase": "Planning", "mode": None, "completion": None,
            "lead_agencies": ["Los Angeles City Planning"], "steps": steps,
            "summary": summary or _eir_fallback(rec), "summary_source": "From the City Planning notice" if summary else
                       "The notice has no description coplanla can read; see the official page for details",
            "official_url": url,
            "sources": [{"label": f"City Planning: {rec['stage']}", "url": url,
                         "used_for": "description, location, comment deadline"}],
            "timeline": [{"date": (rec.get("first_seen") or "")[:10], "change": f"Added to coplanla ({rec['stage']} posted)", "source": url}],
            "last_checked": rec.get("fetched"),
            "case": ", ".join(rec.get("cases") or [rec["case"]]),
            "plan_area": rec.get("plan_areas") or None,
            "address": rec.get("address"),
            "corridors": metadata.extract(" ".join([name, desc[:600]])),
        }
        if fc:
            placelist, pts, line_pts = match_places(places, fc, [])
            is_area = fc["features"][0]["properties"]["role"] == "area"
            card.update({"mapped": True, "places": placelist,
                         "geometry_quality": "mapped" if (rec.get("parcel") or is_area) else "approximate",
                         "limits": ("Area: " + ", ".join(f["properties"]["label"] for f in fc["features"])) if is_area
                                   else f"Site: {rec.get('location')}" if rec.get("location") else None,
                         "shape_note": "Outline: City Planning's Community Plan Area boundaries." if is_area else
                                       ("Outline: the LA County Assessor parcels at the addresses on the notice."
                                        if rec.get("parcel") and rec.get("parcel_match") != "nearest" else
                                        "Outline: the LA County Assessor parcel nearest the address on the notice."
                                        if rec.get("parcel") else "Location: the street address on the notice (exact lot not found)."),
                         "samples": [[round(x, 5), round(y, 5)] for x, y in pts[:40]]})
            for f in fc["features"]:
                if f["geometry"]["type"] == "Point":     # draw an unknown-shape site as a small circle
                    lng, lat = f["geometry"]["coordinates"]
                    f = {"type": "Feature", "properties": f["properties"],
                         "geometry": {"type": "Polygon", "coordinates": [geo_circle(lng, lat, 60)]}}
                features.extend(map_features(pid, name, "Planning", {"type": "FeatureCollection", "features": [f]}))
        else:
            card.update({"mapped": False, "places": [], "samples": [],
                         "scope": "Citywide" if re.search(r"citywide|housing element|zoning code|general plan", name + desc[:300], re.I)
                         else "Plan area" if rec.get("plan_areas") else "Not on the map yet"})
        projects.append(card)
        # Dates people can act on
        evs = []
        if rec.get("comment_due"):
            t = rec.get("comment_due_time") or "16:00"
            evs.append({"id": f"{pid}-comments-due", "kind": "comment_deadline", "title": f"Comments due: {name}",
                        "start": f"{rec['comment_due']}T{t}:00-08:00", "end": None, "venue": "By email or mail (see the notice)",
                        "status": "scheduled", "source_url": url, "history": []})
        for m in (rec.get("meetings") or []) + (rec.get("nop_meetings") or []):
            st = m.get("start") or "17:00"
            evs.append({"id": f"{pid}-{m['kind']}-{m['date']}", "kind": "hearing" if m["kind"] == "hearing" else "public_meeting",
                        "title": "Public hearing" if m["kind"] == "hearing" else "Scoping meeting",
                        "start": f"{m['date']}T{st}:00-08:00", "end": f"{m['date']}T{m['end']}:00-08:00" if m.get("end") else None,
                        "venue": "Online" if m.get("online") else (m.get("venue") or m.get("address") or "See the notice"),
                        "address": "" if m.get("online") else m.get("address", ""),
                        **({"venue_coords": list(m["coords"])} if m.get("coords") and not m.get("online") else {}),
                        "status": "scheduled", "source_url": url, "history": []})
        seen = set()
        for e in evs:
            if e["id"] in seen:
                continue
            seen.add(e["id"])
            events.append({**e, "project_id": pid, "project_name": name, "was_rescheduled": False})
            if e.get("venue_coords") and e["start"][:10] >= datetime.now(timezone.utc).date().isoformat():
                features.append({"type": "Feature",
                                 "properties": {"layer": "venue", "project_id": pid, "event_id": e["id"],
                                                "title": e["title"], "start": e["start"], "venue": e["venue"]},
                                 "geometry": {"type": "Point", "coordinates": e["venue_coords"]}})
        card["events_count"] = len(seen)


_CPAS = None
def cpa_matches(text: str) -> list[dict]:
    global _CPAS
    if _CPAS is None:
        p = DATA / "geo" / "la-cpa.geojson"
        _CPAS = json.loads(p.read_text())["features"] if p.exists() else []
    norm = lambda t: " " + re.sub(r"[^a-z0-9]+", " ", t.lower()).strip() + " "
    t = norm(text)
    return [c for c in _CPAS if norm(c["properties"]["name"]) in t]


def geo_circle(lng, lat, r_m, n=24):
    import math
    kx = 111_320 * math.cos(math.radians(lat)); ky = 110_540
    return [[lng + r_m * math.cos(2 * math.pi * i / n) / kx, lat + r_m * math.sin(2 * math.pi * i / n) / ky] for i in range(n + 1)]


def _month(iso):
    try:
        return datetime.fromisoformat(iso).strftime("%b %Y")
    except (TypeError, ValueError):
        return None


def _county_poly(places):
    """Bounding test for 'is this in LA County': inside any place polygon."""
    return lambda pt: any(geo.contains(pl["geometry"], pt, pl["properties"]["bbox"]) for pl in places)


PW_WORK = [
    (r"roundabout", "Roundabout"), (r"LED stop sign", "LED stop signs"),
    (r"multi-?way stop|all-?way stop|stop control|stop sign", "Stop signs"),
    (r"TSSP|synchroni[sz]", "Traffic signal timing"), (r"traffic signal|signal", "Traffic signal upgrades"),
    (r"speed hump|speed cushion|traffic calming|bulb-?out", "Traffic calming"),
    (r"bike|bicycle", "Bike lanes"), (r"curb ramp|\bADA\b", "Curb ramp upgrades"),
    (r"concrete repair|curb and gutter|\bC&G\b|driveway", "Sidewalk and curb repairs"),
    (r"sidewalk|pedestrian|crosswalk", "Sidewalk and crosswalk work"),
    (r"micro-?mill|resurfac|repav|pavement|slurry|overlay|asphalt|road rehab|reconstruct[\w .]{0,30}(?:streets|roads)", "Street repaving"),
    (r"water main|water line|8-inch|pipeline", "Water main replacement"), (r"pump (?:station|plant)", "Pump station upgrade"),
    (r"spreading ground|stormwater|infiltration|multi-benefit", "Stormwater capture"), (r"\bwells?\b", "Water wells"),
    (r"storm drain|catch basin|drainage|culvert", "Storm drain work"), (r"bridge", "Bridge work"),
    (r"guardrail", "Guardrail"), (r"street ?light|lighting", "Street lights"), (r"striping|signing|signage", "Signs and striping"),
    (r"trail", "Trail work"), (r"slope|landslide|slide", "Slope repair"),
]
PW_ABBR = [(r"\bBl\b\.?", "Blvd"), (r"\bAv\b\.?", "Ave"), (r"\bCyn\b", "Canyon"), (r"\bHwy\b", "Hwy"),
           (r"\bNO\b", "north of"), (r"\bSO\b", "south of"), (r"\bEO\b", "east of"), (r"\bWO\b", "west of"),
           (r"(?i),?\s*\bet\.? al\b\.?,?", " and nearby streets"), (r"\s*@\s*", " at "), (r"(?i)its easterly terminus", "the east end"),
           (r"(?i)its westerly terminus", "the west end"), (r"Florence Firestone", "Florence-Firestone"), (r"\s+", " ")]


PLACE_NAMES = set()


def _first_work(desc):
    """The kind of work the description names first ('micro-mill … and ADA curb ramps' is repaving)."""
    hits = [(m.start(), lbl) for pat, lbl in PW_WORK if (m := re.search(pat, desc or "", re.I))]
    return min(hits)[1] if hits else None


def _pw_name(name, desc, place_names):
    """'Acton - Crown Valley Rd and Antelope Woods Rd' → 'Stop signs at Crown Valley Rd and Antelope Woods Rd, Acton'."""
    n = re.sub(r"\s*\((?:[A-Z]{2,4})\)", "", name)                       # (ABO)(IND)
    n = re.sub(r"\s*\b(?:PW\d[\d-]*|[A-Z]{2}\d{4}|\d{2}[A-Z]-?\d{4})\b\)?[a-z]?", "", n)      # PW15843-016, EM2501, 53C-0970
    n = re.sub(r"\s*\(\s*\)", "", n)
    n = re.sub(r"\s+,", ",", n)
    n = re.sub(r"\s*\b(?:RD|SD)\d{3,}\b", "", n)
    n = re.sub(r"\s*\((?:\.\d+|[^)]*)$", "", n)          # '(.06)' or an unclosed '(' at the end
    n = re.sub(r"\s*\(\.\d+\)", "", n).replace("_", " ")
    n = re.sub(r"\s+Off-System\b", "", n)
    if n.isupper():
        n = re.sub(r"[A-Za-z]+", lambda w: w.group(0) if w.group(0) in ("MM", "SR", "US", "LA") else w.group(0).capitalize(), n)
    t = re.match(r"^(.+?)\s+TSSP\s*-\s*(.+?)\s+to\s+(.+)$", n)
    if t:
        out = f"Traffic signal timing on {t.group(1).replace('-', ', ')}, {t.group(2)} to {t.group(3)}"
        for a, b in PW_ABBR:
            out = re.sub(a, b, out)
        out = re.sub(r"\s+and BSP\b.*$", " (with bus signal priority)", out)
        return re.sub(r"\s+,", ",", out)
    for a, b in PW_ABBR:
        n = re.sub(a, b, n)
    n = n.strip(" -,")
    m = re.match(r"^(.+?)\s+-\s*(.+)$", n)
    if not m:
        return n
    left, right = m.group(1).strip(), m.group(2).strip()
    base = re.sub(r"\s*\(.*\)$", "", left)
    right = re.sub(r"\s+(?:btwn?|between)\s+(.+?)\s+and\s+(.+)$", r", \1 to \2", right)
    if base not in place_names and left not in place_names:
        return f"{left}: {right}" if re.search(r"TSSP|Program", left) is None else n
    work = _first_work(desc)
    if not work or re.search(r"(?i)[a-z]{3,}\s+(?:repair|replacement|upgrade|improvement|project|rehabilitation)", right, re.I):
        return f"{right}, {left}"
    loc = re.sub(r"(\w) at (\w)", r"\1 and \2", right) if not re.match(r"^\d", right) else right
    prep = "at" if re.search(r"\band\b|\bat\b|^\d", loc) and "," not in loc and "nearby streets" not in loc else "on"
    if loc.startswith(("Various", "various")):
        return f"{work}, {left}"
    return f"{work} {prep} {loc}, {left}"


def _pw_summary(rec, desc):
    """Public Works' own text; when it's only a few words ('Resurface'), say what and where in a full sentence."""
    text = clean_summary(rec["name"], desc) if desc else (rec.get("scope") or "")
    if len(text) >= 50:
        return text
    what = text.rstrip(". ") or next((lbl for pat, lbl in PW_WORK if re.search(pat, rec["name"], re.I)), "Public works project")
    where = re.sub(r"\s+", " ", rec.get("limits") or "").strip(" .")
    out = f"{what[0].upper()}{what[1:]}"
    if where and where.lower() not in out.lower():
        out += f" at {where}" if not re.match(r"(?i)(on|at|along|in|various)\b", where) else f", {where[0].lower()}{where[1:]}"
    when = " – ".join(x for x in [_month(rec.get("start")), _month(rec.get("end"))] if x)
    return out + "." + (f" Construction is scheduled for {when}." if when and rec.get("status") != "Construction" else "")


def add_lacounty_pw(projects, events, features, places):
    """LA County Public Works projects in design or construction, drawn from the department's own project extents."""
    path = DATA / "catalog" / "lacounty-pw.json"
    if not path.exists():
        return
    topic = {"Transportation": "transportation", "Road": "transportation", "Water Resources": "water"}
    global PLACE_NAMES
    PLACE_NAMES = {pl["properties"]["name"] for pl in places} | {"Florence Firestone", "Covina", "Industry", "Azusa"}
    pw_catalog = json.loads(path.read_text())
    for rec in pw_catalog["projects"].values():
        if rec.get("status_on_site") or rec.get("status") not in ("Design", "Construction", "Planning"):
            continue
        pid = "lacpw-" + _slug(rec["id"])
        g = rec.get("geometry") or {}
        feats = []
        for ln in g.get("lines", []):
            feats.append({"type": "Feature", "geometry": ln, "properties": {"role": "project", "quality": "mapped"}})
        for pg in g.get("polygons", []):
            feats.append({"type": "Feature", "geometry": pg, "properties": {"role": "site", "quality": "mapped"}})
        for pt in g.get("points", []):
            coords = pt["coordinates"] if pt["type"] == "MultiPoint" else [pt["coordinates"]]
            for c in coords[:30]:
                feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [geo_circle(c[0], c[1], 40)]},
                              "properties": {"role": "site", "quality": "mapped", "label": "Project location"}})
        fc = {"type": "FeatureCollection", "features": feats}
        phase = {"Design": "Design", "Construction": "Construction", "Planning": "Planning"}[rec["status"]]
        site = rec.get("website") or ""
        # only official pages: Public Works' records sometimes list a consultant's website
        if not re.search(r"^https?://([\w-]+\.)*(lacounty\.gov|ca\.gov|lacity\.org|lacity\.gov|metro\.net)(/|$)", site, re.I):
            site = ""
        rec = {**rec, "website": site or None}
        url = site or "https://pw.lacounty.gov/gis/projectsmap/"
        steps = [{"name": "Design", "status": "current" if phase in ("Planning", "Design") else "done"},
                 {"name": "Construction", "status": "current" if phase == "Construction" else "upcoming",
                  "when": " – ".join(x for x in [_month(rec.get("start")), _month(rec.get("end"))] if x)},
                 {"name": "Complete", "status": "upcoming"}]
        desc = re.sub(r"\s+", " ", rec.get("description") or rec.get("scope") or "")
        card = {
            "id": pid, "name": _pw_name(rec["name"], desc, PLACE_NAMES), "agency": "LA County Public Works", "decided_by": "LA County Board of Supervisors",
            "topics": [topic.get(rec.get("public_type"), "transportation")], "phase": phase,
            "mode": "Street" if rec.get("public_type") == "Road" else None,
            "completion": _month(rec.get("end")), "lead_agencies": ["LA County Public Works"], "steps": steps,
            "summary": _pw_summary(rec, desc),
            "summary_source": "From LA County Public Works' project record" if desc else None,
            "official_url": url,
            "sources": [{"label": "LA County Public Works projects map", "url": "https://pw.lacounty.gov/gis/projectsmap/",
                         "used_for": "name, status, description, dates, project extent"}]
                       + ([{"label": "Project page", "url": rec["website"], "used_for": "details"}] if rec.get("website") else []),
            "timeline": [{"date": (rec.get("first_seen") or "")[:10], "change": "Added to coplanla from Public Works' projects map", "source": url}],
            "last_checked": pw_catalog.get("checked"), "corridors": metadata.extract(" ".join([rec["name"], rec.get("limits") or "", desc[:400]])),
            "milestones": rec.get("milestones") or None,
            "outreach": rec.get("outreach") or None,
        }
        if feats:
            placelist, pts, line_pts = match_places(places, fc, [])
            card.update({"mapped": True, "places": placelist, "geometry_quality": "mapped",
                         "limits": f"Site: {rec['limits']}" if rec.get("limits") and not g.get("lines") else rec.get("limits") or None,
                         "shape_note": "Outline: the project extent drawn by LA County Public Works.",
                         "samples": [[round(x, 5), round(y, 5)] for x, y in (line_pts or pts)[::2][:200]]})
            if len(placelist) > 25 or (len(placelist) > 8 and re.search(r"\bvarious\b|throughout|all 5|unincorporated communities", rec.get("limits") or "", re.I)):
                # a countywide program drawn as every community at once: list it as a program, not as 100 places
                card.update({"mapped": False, "places": [], "samples": [], "scope": "Countywide", "mode": "Program",
                             "limits": rec.get("limits") or None})
            else:
                features.extend(map_features(pid, card["name"], phase, fc))
        else:
            card.update({"mapped": False, "places": [], "samples": [], "scope": "Not on the map yet"})
        projects.append(card)


CT_PHASE = {"In Construction": "Construction", "In Design": "Design", "In Planning": "Planning", "Conceptual": "Planning"}


CT_WORK = [  # (pattern in Caltrans' description, plain label); first match wins
    (r"roundabout", "roundabout"), (r"seismic", "bridge seismic retrofit"), (r"scour", "bridge scour protection"),
    (r"bridge rail", "bridge railing upgrades"), (r"\bbridge|overcrossing|undercrossing|viaduct", "bridge repairs"),
    (r"slope|slide|rockfall|embankment", "slope repair"), (r"sink ?hole", "sinkhole repair"),
    (r"storm damage|emergency|fire damage", "storm damage repair"),
    (r"dry wells?|bioretention|infiltration|stormwater|storm runoff|treatment BMP|biofiltration|bioswale", "stormwater capture"),
    (r"trash", "trash capture"), (r"pavement|repave|resurface|overlay", "pavement repair"),
    (r"culvert|drainage|sewer", "drainage repairs"), (r"roundabout", "roundabout"),
    (r"bike|bicycle|pedestrian|sidewalk|crosswalk", "walking and biking upgrades"),
    (r"curb ramp|Americans with Disabilities|\bADA\b", "accessibility upgrades"),
    (r"guardrail|median barrier|safety|collision|rumble", "safety upgrades"),
    (r"lighting|light", "lighting upgrades"), (r"sign", "sign upgrades"),
    (r"ramp meter|detection|traffic management|TMS|changeable message|camera", "traffic management systems"),
    (r"auxiliary lane|operational|delay|congestion|lane", "traffic flow improvements"),
    (r"plant|landscap|irrigation", "landscaping"), (r"relinquish", "handover to local control"),
    (r"weigh|scale", "truck weigh station"), (r"charging", "EV charging"), (r"solar", "solar panels"),
    (r"fence|gate", "fencing"), (r"census|count", "traffic counting station"), (r"facilit|maintenance station|building", "facility upgrades"),
]
INTERSTATES = {"5", "10", "15", "105", "110", "210", "405", "605", "710", "40", "8", "80", "215", "805", "880", "680", "580", "280", "380", "505", "780", "980"}


def _route_name(n):
    n = n.lstrip("0") or "0"
    return f"I-{n}" if n in INTERSTATES else "US-101" if n == "101" else f"SR-{n}"


def _ct_place(t):
    t = re.sub(r"\s+", " ", t).strip(" .,;")
    t = re.sub(r"\bRoute (\d+)", lambda m: _route_name(m.group(1)), t)
    t = re.sub(r"^(?:the\s+)?(?:(?:about|approximately)\s+)?[\d.]+\s+miles?\s+(?:\w+\s+)?(?:of\s+)?", "", t)
    t = re.sub(r"^(?:north|south|east|west|northeast|northwest|southeast|southwest)\s+of\s+", "", t, flags=re.I)
    t = re.sub(r"\s*\([^)]*\)", "", t)
    t = re.sub(r",?\s+No\.?\s*[\d-].*$", "", t)
    t = re.sub(r"\s+located$", "", t)
    t = re.sub(r"^the\s+", "", t)
    t = re.sub(r"(?<=\w )\b(Boulevard|Avenue|Street|Road|Drive|Highway|Parkway|Place)\b",
               lambda m: {"Boulevard": "Blvd", "Avenue": "Ave", "Street": "St", "Road": "Rd", "Drive": "Dr", "Highway": "Hwy", "Parkway": "Pkwy", "Place": "Pl"}[m.group(1)], t)
    t = re.sub(r"\b(North|South|East|West)\s+(?=\w)", lambda m: m.group(1)[0] + " ", t)
    t = re.sub(r"\bthe intersection with\s+", "", t)
    t = re.sub(r"\s+(?:UC|OC|POC|OH)$", "", t)
    ok = re.search(r"[A-Za-z]{2}", t) or re.fullmatch(r"(?:I|US|SR)-\d+", t)
    if re.match(r"^(?:north|south|east|west|beginning|end|various)\b", t, re.I):
        return ""
    return t if 2 < len(t) <= 38 and ok and not re.match(r"^[\d.]+(?: miles?)?$", t) else ""


def _ct_work(rec):
    d = re.sub(r"\s+", " ", rec.get("description") or "")
    m = next((m for m in re.finditer(r"(?<=[a-z0-9\)])\.\s+(?=[A-Z])", d)
              if not re.search(r"\b(?:Jr|Sr|St|No|Ave|Blvd|Mt|Dr)$", d[:m.start()])), None)
    parts = [d[:m.start()], d[m.end():]] if m else [d]
    work = parts[1] if len(parts) > 1 else ""
    work = re.sub(r"^Financial Contribution Only \(FCO\)[^.]*?\bto\s+", "", work)
    for text in (re.split(r",|\band\b", work)[0], work, rec.get("category") or "", " ".join(rec.get("activities") or [])):
        for pat, label in CT_WORK:
            if text and re.search(pat, text, re.I):
                return label, parts[0]
    return "highway work", parts[0]


def _ct_title(rec):
    """Plain, specific names: 'I-405 drainage repairs, S of Normandie Ave to I-10' / 'SR-138 roundabout at 90th St W'."""
    label, where = _ct_work(rec)
    route = rec["route_label"]
    if "under development" in (rec.get("description") or ""):
        return f"{route} {label}", True
    where = re.split(r";|\s+also\b", where)[0]
    ft = re.search(r"\bfrom\s+(.+?)\s+to\s+(.+)$", where)
    if ft:
        a, b = _ct_place(ft.group(1)), _ct_place(ft.group(2))
        if a and b and a != b:
            return f"{route} {label}, {a} to {b}", False
        of = re.search(r"\bof\s+(.+)$", ft.group(2))
        if not a and of and _ct_place(of.group(1)):
            return f"{route} {label} near {_ct_place(of.group(1))}", False
    at = re.search(r"\bat\s+(.+)$", where)
    if at:
        spot = _ct_place(re.split(r"\s+at\s+|\s+from\s+|,", at.group(1))[0])
        if spot:
            return f"{route} {label} at {spot}", False
    return f"{route} {label}", True   # True: needs a place name added after matching


def _pm(x):
    try:
        return float(re.sub(r"^[A-Z]+", "", str(x or "0")))
    except ValueError:
        return 0.0


def _ct_summary(rec):
    """Caltrans' own sentence, with acronyms spelled out and its 'In the cities of …' opener kept short."""
    d = re.sub(r"\s+", " ", rec.get("description") or "").strip()
    d = d.replace("Financial Contribution Only (FCO) to", "Caltrans will fund").replace("Americans with Disabilities Act (ADA)", "ADA")
    d = re.sub(r"Best Management Practices? \(BMPs?\)", "stormwater treatment", d)
    d = re.sub(r"\bRoute (\d+)", lambda m: _route_name(m.group(1)), d)
    d = re.sub(r",?\s*\(?(?:Bridge\s+)?No\.\s*[\dA-Za-z-]+\)?", "", d)
    d = re.sub(r"\s*\((?:Long Lead Project|PM [^)]*)\)", "", d)
    return re.sub(r"\s+([.,])", r"\1", d)


def add_caltrans(projects, events, features, places):
    """Caltrans SHOPP projects in Los Angeles County, each on the real highway between its postmiles."""
    path = DATA / "catalog" / "caltrans-shopp.json"
    if not path.exists():
        return
    ct_catalog = json.loads(path.read_text())
    for rec in ct_catalog["projects"].values():
        if rec.get("county") != "LA" or rec.get("status_in_book"):
            continue
        pid = "caltrans-" + _slug(rec["id"])
        phase = CT_PHASE.get(rec.get("status"), "Planning")
        name, needs_place = _ct_title(rec)
        early = "under development" in (rec.get("description") or "")
        label = _ct_work(rec)[0]
        acts = ", ".join((rec.get("activities") or [])[:6])
        line = rec.get("line")
        steps = [{"name": "Planning", "status": "current" if rec.get("status") in ("In Planning", "Conceptual") else "done"},
                 {"name": "Environmental review and design", "status": "current" if rec.get("status") == "In Design" else
                  "done" if phase == "Construction" else "upcoming"},
                 {"name": "Construction", "status": "current" if phase == "Construction" else "upcoming",
                  "when": f"Advertised {rec['advertise_year']}" if rec.get("advertise_year") else ""}]
        card = {
            "id": pid, "name": name, "agency": "Caltrans District 7", "decided_by": "California Transportation Commission (funding)",
            "topics": ["transportation"], "phase": phase, "mode": "Freeway" if rec["route_label"].startswith(("I-", "US-")) else "Highway",
            "completion": None, "lead_agencies": ["Caltrans District 7"], "steps": steps,
            "summary": (f"Caltrans has scheduled {label} on {rec['route_label']} here. It is early: the exact scope is still being worked out."
                        + (f" {m.group(0)}" if (m := re.search(r"Project will address [\d.]+ lane miles of pavement\.", rec.get("description") or "")) else "")
                        if early else _ct_summary(rec)),
            "summary_source": "From Caltrans' SHOPP Ten-Year Project Book",
            "official_url": "https://projectbook.dot.ca.gov/",
            "sources": [{"label": "Caltrans SHOPP Ten-Year Project Book", "url": "https://projectbook.dot.ca.gov/",
                         "used_for": "description, postmiles, status, work types"},
                        {"label": "Caltrans District 7 projects", "url": "https://dot.ca.gov/caltrans-near-me/district-7/district-7-projects",
                         "used_for": "project pages and public meetings"}],
            "timeline": [{"date": (rec.get("first_seen") or "")[:10], "change": "Added to coplanla from the SHOPP Project Book", "source": "https://projectbook.dot.ca.gov/"}],
            "last_checked": ct_catalog.get("checked"), "case": f"SHOPP ID {rec['id']}",
            "corridors": metadata.merge(metadata.extract(rec.get("description") or ""), {"freeways": [rec["route_label"]]}),
        }
        lrs = rec.get("lines_lrs") or []
        if lrs:
            fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "MultiLineString", "coordinates": lrs},
                                                              "properties": {"role": "project", "quality": "mapped"}}]}
            shape_note = ("Line: Caltrans' official highway linework (its Linear Referencing System), "
                          "cut at the project's begin and end postmiles.")
            line = [pt for ln in lrs for pt in ln]
        elif line and len(line) >= 2:
            fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": line},
                                                              "properties": {"role": "project", "quality": "mapped"}}]}
            shape_note = "Line: Caltrans' own postmile points along the highway between the project's limits."
        elif line or rec.get("point") or rec.get("point_lrs"):
            exact = rec.get("point_lrs")
            c = exact or (line or [rec["point"]])[0]
            spot = _pm(rec.get("end_pm")) - _pm(rec.get("begin_pm")) <= 0.15
            fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [geo_circle(c[0], c[1], 60 if exact else 150)]},
                                                              "properties": {"role": "site", "quality": "mapped" if spot else "approximate"}}]}
            shape_note = ("Location: this postmile's exact spot on Caltrans' official highway linework." if exact
                          else "Location: Caltrans' postmile marker for this spot on the highway." if spot
                          else "Location: one postmile point; the exact extent isn't mapped.")
        else:
            fc = None
        if fc:
            placelist, pts, line_pts = match_places(places, fc, [])
            if needs_place and placelist:
                ends = [place_at(places, p) for p in ((line[0], line[len(line) // 2], line[-1]) if line and len(line) >= 2 else ())]
                a, mid, b = (ends + [None, None, None])[:3]
                if a and b and a != b and len(placelist) > 3:
                    name = f"{name}, {a} to {b}"
                else:
                    name = f"{name} near {mid or a or placelist[0]['place']}"
                card["name"] = name
            card.update({"mapped": True, "places": placelist, "geometry_quality": fc["features"][0]["properties"]["quality"],
                         "limits": f"{rec['route_label']}, postmiles {rec.get('begin_pm')} to {rec.get('end_pm')} (Caltrans)",
                         "shape_note": shape_note,
                         "samples": [[round(x, 5), round(y, 5)] for x, y in (line_pts or pts)[::2][:200]]})
            features.extend(map_features(pid, name, phase, fc))
        else:
            card.update({"mapped": False, "places": [], "samples": [], "scope": "Not on the map yet"})
        projects.append(card)
    seen = collections.Counter(p["name"] for p in projects if p["agency"] == "Caltrans District 7")
    for p in projects:
        if p["agency"] == "Caltrans District 7" and seen[p["name"]] > 1 and p.get("limits"):
            pm = re.search(r"postmiles (\S+) to (\S+) ", p["limits"])
            if pm:
                p["name"] += f" (postmile {pm.group(1)})" if pm.group(1) == pm.group(2) else f" (postmiles {pm.group(1)}–{pm.group(2)})"


def add_metrolink(projects, events, features, places, shape_report, recipes):
    """Metrolink SCORE projects in LA County. Shapes from data/shapes/metrolink.json; duplicates of Metro-led ones skipped."""
    path = DATA / "catalog" / "metrolink-score.json"
    if not path.exists():
        return
    ml_catalog = json.loads(path.read_text())
    for rec in ml_catalog["projects"].values():
        pid = rec["id"]
        rc = recipes.get(pid) or {}
        if rec.get("status") == "removed_from_site" or "Los Angeles" not in (rc.get("county") or "") or rc.get("same_as"):
            continue
        url = rec.get("link") or "https://metrolinktrains.com/about/agency/program-delivery-engineering/programs-projects/score/"
        card = {
            "id": pid, "name": rec["name"], "agency": "Metrolink", "decided_by": "Metrolink (SCRRA) Board",
            "topics": ["transportation"], "phase": "Planning", "mode": "Rail", "completion": None,
            "lead_agencies": ["Metrolink" if rec.get("lead") == "Metrolink" else "Member agency, with Metrolink"],
            "steps": None, "summary": clean_summary(rec["name"], re.sub(r"^(?:[A-Z0-9&,.'()/+-]{2,}:?\s+)+", "", rec.get("summary") or "")) if rec.get("summary") else
            "Part of Metrolink's SCORE program of track, signal, station and crossing upgrades.",
            "summary_source": "From Metrolink's project page" if rec.get("summary") else "From Metrolink's SCORE project list",
            "official_url": url,
            "sources": [{"label": "Metrolink SCORE projects", "url": "https://metrolinktrains.com/about/agency/program-delivery-engineering/programs-projects/score/",
                         "used_for": "name, program, lead agency"}] + ([{"label": "Project page", "url": rec["link"], "used_for": "description"}] if rec.get("link") else []),
            "timeline": [{"date": (rec.get("first_seen") or "")[:10], "change": "Added to coplanla from Metrolink's SCORE list", "source": url}],
            "last_checked": ml_catalog.get("checked"), "corridors": metadata.extract(rec["name"] + " " + (rec.get("summary") or "")[:400]),
        }
        shape_file = DATA / "geo" / f"{pid}.geojson"
        if shape_file.exists() and (shape_report.get(pid) or {}).get("status") == "ok":
            gfc = json.loads(shape_file.read_text())
            placelist, pts, line_pts = match_places(places, gfc, [])
            card.update({"mapped": True, "places": placelist, "geometry_quality": "mapped", "limits": rc.get("limits"),
                         "samples": [[round(x, 5), round(y, 5)] for x, y in (line_pts or pts)[::2][:200]]})
            features.extend(map_features(pid, rec["name"], "Planning", gfc))
        else:
            card.update({"mapped": False, "places": [], "samples": [],
                         "scope": SCOPE_LABEL.get(rc.get("scope"), "Not on the map yet")})
        projects.append(card)


GENERIC = {"project", "projects", "program", "study", "the", "and", "of", "to", "line", "metro", "transit", "corridor",
           "improvements", "improvement", "plan", "bus", "lanes", "lane", "priority", "rail", "light", "a", "la", "los", "angeles"}


def add_metro_events(projects, events, features):
    """Metro's Eventbrite events, attached to the Metro project they name. Venues with coordinates become pins."""
    f = DATA / "catalog" / "metro-events.json"
    if not f.exists():
        return
    today = datetime.now(timezone.utc).date().isoformat()
    metro = [p for p in projects if p["agency"].startswith("LA Metro")]

    def keys(p):
        words = [w for w in re.findall(r"[a-z0-9]+", p["name"].lower())]
        core = " ".join(w for w in words if w not in GENERIC)
        out = {p["name"].lower().replace(" project", "")}
        if len(core.split()) >= 2 or (len(core) >= 6 and core.split()[0] not in {"north", "south", "east", "west"}):
            out.add(core)
        slug = re.search(r"/projects/([^/]+)", p.get("official_url") or "")
        if slug:
            out.add(slug.group(1).replace("-", " ").replace("_", " "))
        return [k for k in out if len(k) >= 6]

    index = [(k, p) for p in metro for k in keys(p)]
    for ev in json.loads(f.read_text())["events"].values():
        d = ev.get("details") or {}
        start = d.get("start") or ev.get("start") or ""
        if start[:10] < today:
            continue
        text = " ".join([ev["title"], ev.get("excerpt", ""), d.get("description", "")]).lower()
        text = re.sub(r"[^a-z0-9]+", " ", text)
        hits = {p["id"]: p for k, p in index if f" {re.sub(r'[^a-z0-9]+', ' ', k).strip()} " in f" {text} "}
        if len(hits) != 1:                  # none, or too vague to say which project
            continue
        p = next(iter(hits.values()))
        eid = f"{p['id']}-eb-{ev['id']}"
        st = start if re.search(r"[+-]\d\d:\d\d$|Z$", start) else start + "-08:00"
        e = {"id": eid, "kind": "public_meeting", "title": ev["title"], "start": st, "end": d.get("end") or ev.get("end"),
             "venue": d.get("venue") or ("Online" if d.get("online") else "See the event page"),
             "address": d.get("address") or "", "status": "scheduled", "source_url": ev["url"], "history": [],
             "project_id": p["id"], "project_name": p["name"], "was_rescheduled": False}
        if d.get("coords"):
            e["venue_coords"] = d["coords"]
            features.append({"type": "Feature",
                             "properties": {"layer": "venue", "project_id": p["id"], "event_id": eid,
                                            "title": ev["title"], "start": st, "venue": e["venue"]},
                             "geometry": {"type": "Point", "coordinates": d["coords"]}})
        events.append(e)


METRO_GIS = None


def metro_official(url):
    """Metro's own linework for a metro.net project page (data/catalog/metro-gis.json), as a
    FeatureCollection, and whether it is drawn on the alignment (no straight stroke over 1 km)."""
    global METRO_GIS
    if METRO_GIS is None:
        f = DATA / "catalog" / "metro-gis.json"
        METRO_GIS = json.loads(f.read_text())["projects"] if f.exists() else {}
    m = re.search(r"metro\.net/projects/([^/?#]+)", url or "")
    slug = m.group(1).lower() if m else None
    over = METRO_OVERRIDE.get(slug)
    if over and over[0] == "gtfs":
        g = DATA / "catalog" / "metro-gtfs.json"
        r = json.loads(g.read_text())["routes"].get(over[1]) if g.exists() else None
        if r and r["paths"]:
            return {"type": "FeatureCollection", "features": [{"type": "Feature",
                    "geometry": {"type": "MultiLineString", "coordinates": r["paths"]},
                    "properties": {"role": "project", "quality": "mapped"}}], "note": over[2]}, True
    if over and over[0] == "gis":
        parts = [METRO_GIS[s2] for s2 in over[1] if s2 in METRO_GIS]
        rec = {"features": [f for p in parts for f in p["features"]]} if parts else None
    else:
        rec = METRO_GIS.get(slug) if slug else None
    if not rec:
        return None, False
    lines, spots, good = [], [], True
    for ft in rec["features"]:
        if ft["length_km"] < 0.3:
            spots += [p[0] for p in ft["paths"]]
        else:
            lines += ft["paths"]
            good = good and ft["longest_stroke_km"] <= 1.0
    feats = []
    if lines:
        feats.append({"type": "Feature", "geometry": {"type": "MultiLineString", "coordinates": lines},
                      "properties": {"role": "project", "quality": "mapped" if good else "approximate"}})
    for x, y in spots:
        feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [geo_circle(x, y, 150)]},
                      "properties": {"role": "site", "quality": "approximate", "label": "Project location (Metro)"}})
    if not feats:
        return None, False
    if over and over[0] == "gis":
        # chosen by hand after checking the line against the official project map (a tunnel straight under
        # Wilshire is one long stroke and still exact)
        good = True
        for f in feats:
            f["properties"]["quality"] = "mapped" if f["properties"]["role"] == "project" else f["properties"]["quality"]
    return {"type": "FeatureCollection", "features": feats}, good and bool(lines)


# Where Metro's page and its map layer use different addresses, or a better official source exists.
METRO_OVERRIDE = {
    "westside": ("gis", ["purple-section1", "purple-section2", "purple-section3"]),
    "orangeline": ("gtfs", "901", "Line: the G Line's own route from LA Metro's GTFS schedule data (the path its buses drive)."),
}
METRO_NOTE_GOOD = "Line: LA Metro's own project map layer (Metro GIS), drawn on the alignment."
METRO_NOTE_ROUGH = "Line: LA Metro's planning map, which draws this project as a rough route; the final alignment may differ."


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    places = load_places()
    names = {pl["properties"]["name"] for pl in places}
    projects, events, features = [], [], []
    shape_report, recipes = shape_info()

    for path in sorted((DATA / "projects").glob("*.json")):
        p = json.loads(path.read_text())
        geom_fc = json.loads((ROOT / p["geometry_ref"]).read_text())
        off, off_good = metro_official(p.get("official_url"))
        shape_note = None
        if off and off_good:
            off["limits"] = geom_fc.get("limits")
            geom_fc, shape_note = off, off.get("note") or METRO_NOTE_GOOD
        placelist, pts, line_pts = match_places(places, geom_fc, p.get("affected_places"))
        listed = {x["place"]: x for x in placelist}
        quals = {f["properties"].get("quality", "approximate") for f in geom_fc["features"]}
        unknown = [n for n in listed if places and n not in names]
        if unknown:
            print(f"[warn] {p['id']}: places not in boundary file: {unknown}")

        card = {k: p.get(k) for k in (
            "id", "name", "agency", "decided_by", "topics", "phase", "summary", "mode", "completion",
            "lead_agencies", "steps", "official_url", "last_checked")}
        card["geometry_quality"] = "mapped" if quals == {"mapped"} else "approximate"
        card["limits"] = geom_fc.get("limits") or (recipes.get(p["id"]) or {}).get("limits")
        card["sources"] = [{"label": x["label"], "url": x["url"], "used_for": x.get("role", "")} for x in p.get("sources", [])]
        # Public history only: internal pipeline notes (new/changed/missing, review flags) stay in the repo.
        # Meeting changes are shown from each event's own history instead.
        card["timeline"] = sorted([t for t in p.get("timeline", [])
                                   if not re.match(r"(NEW|CHANGED|MISSING)\b", t["change"]) and "needs review" not in t["change"]],
                                  key=lambda t: t["date"], reverse=True)
        card["places"] = list(listed.values())
        card["corridors"] = metadata.merge(
            metadata.extract(" ".join([p["name"], p.get("summary", "")])), p.get("corridors"))
        card["samples"] = [[round(x, 5), round(y, 5)] for x, y in line_pts[::2]] or line_pts
        if shape_note:
            card["shape_note"] = shape_note
        projects.append(card)

        for e in p.get("events", []):
            if e.get("needs_review"):
                continue
            events.append({**e,
                           "project_id": p["id"], "project_name": p["name"],
                           "was_rescheduled": bool(e.get("history"))})
            if e.get("venue_coords"):
                features.append({"type": "Feature",
                    "properties": {"layer": "venue", "project_id": p["id"], "event_id": e["id"],
                                   "title": e["title"], "start": e["start"], "venue": e.get("venue", "")},
                    "geometry": {"type": "Point", "coordinates": e["venue_coords"]}})
        features.extend(map_features(p["id"], p["name"], p["phase"], geom_fc))
        stops = metro_points(p.get("official_url"), geom_fc)
        features.extend(map_features(p["id"], p["name"], p["phase"], {"features": stops}))
        if stops:
            card["stop_label"] = stops[0]["properties"]["label"]

    # Catalog projects not yet given a record: listed (real title, phase, link, agency text),
    # but with no map shape or places until someone adds them.
    tracked_links = {pr["official_url"].rstrip("/") for pr in projects if pr.get("official_url")}
    LIST_PHASES = {"Planning", "Design", "Construction"}
    for cat_file, agency in (("metro.json", "LA Metro"),):
        path = DATA / "catalog" / cat_file
        if not path.exists():
            continue
        for rec in json.loads(path.read_text())["projects"].values():
            if rec.get("status") in ("skipped", "removed_from_site") or rec.get("phase") not in LIST_PHASES:
                continue
            if rec["link"].rstrip("/") in tracked_links or re.search(r"\bcommittee\b", rec["title"], re.I):
                continue
            excerpt = clean_summary(rec["title"], rec.get("excerpt") or "", rec.get("text") or "")
            pid = f"metro-{rec['slug']}"
            shape_file = DATA / "geo" / f"{pid}.geojson"
            has_shape = shape_file.exists() and (shape_report.get(pid) or {}).get("status") == "ok"
            recipe = recipes.get(pid) or {}
            extra = {"mapped": False, "places": [], "samples": [],
                     "scope": SCOPE_LABEL.get(recipe.get("scope"), "Not on the map yet")}
            off, off_good = metro_official(rec["link"])
            snapped = has_shape and any(f["properties"].get("snapped") for f in json.loads(shape_file.read_text())["features"])
            if off and not snapped and (off_good or not has_shape):
                placelist, pts, line_pts = match_places(places, off, [])
                extra = {"mapped": True, "places": placelist,
                         "geometry_quality": "mapped" if off_good else "approximate",
                         "limits": recipe.get("limits"), "shape_note": off.get("note") or (METRO_NOTE_GOOD if off_good else METRO_NOTE_ROUGH),
                         "samples": [[round(x, 5), round(y, 5)] for x, y in line_pts[::2]] or line_pts}
                features.extend(map_features(pid, rec["title"], rec["phase"], off))
            elif has_shape:
                gfc = json.loads(shape_file.read_text())
                placelist, pts, line_pts = match_places(places, gfc, [])
                q = {f["properties"].get("quality", "mapped") for f in gfc["features"]}
                extra = {"mapped": True, "places": placelist, "geometry_quality": "mapped" if q == {"mapped"} else "approximate",
                         "limits": recipe.get("limits"),
                         "samples": [[round(x, 5), round(y, 5)] for x, y in line_pts[::2]] or line_pts}
                if snapped:
                    extra["shape_note"] = ("Line: LA Metro's own project map, snapped onto the streets it follows "
                                           "(street geometry © OpenStreetMap).")
                features.extend(map_features(pid, rec["title"], rec["phase"], gfc))
            stops = metro_points(rec["link"], off if (off and not snapped and (off_good or not has_shape)) else
                                 json.loads(shape_file.read_text()) if has_shape else None) if extra.get("mapped") else []
            if stops:
                features.extend(map_features(pid, rec["title"], rec["phase"], {"features": stops}))
                extra["stop_label"] = stops[0]["properties"]["label"]
            projects.append({
                "id": pid, "name": rec["title"], "agency": agency,
                "decided_by": None, "topics": ["transportation"], "phase": rec["phase"],
                "mode": {"Mixed-Mode": "Mixed-mode"}.get(rec.get("type"), rec.get("type")), "completion": rec.get("completion"),
                "lead_agencies": [agency],
                "sources": [{"label": f"{agency} project page", "url": rec["link"], "used_for": "name, phase, type, description"}],
                "timeline": [t for t in [
                    {"date": (rec.get("modified") or "")[:10], "change": f"{agency} last updated its project page", "source": rec["link"]},
                    {"date": (rec.get("first_seen") or "")[:10], "change": "Added to coplanla from Metro's project list", "source": rec["link"]},
                ] if t["date"]],
                "summary": excerpt, "summary_source": f"From {agency}'s project page",
                "official_url": rec["link"], **extra,
                "corridors": metadata.extract(" ".join([rec["title"], rec.get("excerpt", ""), rec.get("text", "")])),
                "last_checked": rec.get("modified"),
            })
    add_lacity_eirs(projects, events, features, places)
    add_lacounty_pw(projects, events, features, places)
    add_caltrans(projects, events, features, places)
    add_metrolink(projects, events, features, places, shape_report, recipes)
    add_metro_events(projects, events, features)
    import build_meetings
    meetings = build_meetings.add_meetings(sys.modules[__name__], projects, events, features, places)
    for pr in projects:
        pr.setdefault("mapped", True)
    projects.sort(key=lambda pr: (not pr["mapped"], pr["name"].lower()))

    # All places page
    counts = Counter(x["place"] for pr in projects for x in pr["places"])
    def group(gid, title, blurb, pred):
        items = sorted((pl["properties"] for pl in places if pred(pl["properties"])), key=lambda q: q["name"].lower())
        return {"id": gid, "title": title, "blurb": blurb,
                "places": [{"name": q["name"], "projects": counts.get(q["name"], 0)} for q in items]}
    groups = [
        group("cities", "Cities", "Every incorporated city in Los Angeles County",
              lambda q: q["kind"] == "city"),
        group("los-angeles", "Los Angeles neighborhoods", "Neighborhoods inside the City of Los Angeles",
              lambda q: q["kind"] == "neighborhood" and q["parent"] == "Los Angeles"),
        group("long-beach", "Long Beach neighborhoods", "Neighborhoods inside the City of Long Beach",
              lambda q: q["kind"] == "neighborhood" and q["parent"] == "Long Beach"),
        group("unincorporated", "Unincorporated communities", "Areas governed directly by LA County",
              lambda q: q["kind"] == "unincorporated"),
    ]

    today = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=-8))).date().isoformat()
    for e in events:                          # a date that has gone by is no longer "scheduled"
        if (e.get("end") or e["start"])[:10] < today and e.get("status") in ("scheduled", "rescheduled"):
            e["status_before_past"] = e["status"]
            e["status"] = "past"
    events.sort(key=lambda e: e["start"])
    dump = lambda name, obj: (OUT / name).write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
    for p in projects:                       # tidy every name the same way, whatever the source
        p["name"] = re.sub(r"\s+", " ", p["name"]).strip(" -,")
    by_name = collections.defaultdict(list)
    for p in projects:
        by_name[p["name"].lower()].append(p)
    for same in by_name.values():
        if len(same) > 1:                     # e.g. three separate bridges on one canyon road
            same.sort(key=lambda p: p["id"])
            for i, p in enumerate(same, 1):
                p["name"] += f" ({i} of {len(same)})"
    dump("meetings.json", meetings)
    # meta.json: when the data was built and which official sources it comes from (the About page and footers read it)
    try:
        srcs = json.loads((DATA / "sources" / "fields.json").read_text())["sources"]
    except Exception:
        srcs = []
    from datetime import datetime as _dt, timezone as _tz
    dump("meta.json", {"built_at": _dt.now(_tz.utc).isoformat(timespec="seconds"), "projects": len(projects),
                       "dates": len(events), "meetings": len(meetings),
                       "sources": sorted({a: u for a, u in sorted((re.sub(r"\s*\(.*\)$", "", s.get("agency") or ""), s.get("public_page") or "")
                                                                  for s in srcs if s.get("agency") and s.get("status") == "live")}.items())})
    finalize_map(features, projects)
    dump("projects.json", projects)
    dump("events.json", events)
    dump("map.geojson", {"type": "FeatureCollection", "features": features})
    dump("places.geojson", {"type": "FeatureCollection",
                            "attribution": "LA County Enterprise GIS, Countywide Statistical Areas",
                            "features": places})
    dump("places.json", {"groups": groups})
    names_now = {pl["properties"]["name"] for pl in places}
    dump("example_places.json", [n for n in json.loads((DATA / "example_places.json").read_text()) if n in names_now])
    dump("corridors.json", {k: v for k, v in json.loads((DATA / "corridors.json").read_text()).items() if k != "_doc"})
    dump("aliases.json", json.loads((DATA / "aliases.json").read_text())["aliases"])
    for pr in projects:
        if pr["mapped"]:
            print(f"{pr['id']}: listed for {[x['place'] for x in pr['places']]}")
    print(f"{sum(1 for pr in projects if not pr['mapped'])} projects listed without a map shape yet")
    print(f"built {len(projects)} projects, {len(events)} events, {len(places)} places")


if __name__ == "__main__":
    main()
