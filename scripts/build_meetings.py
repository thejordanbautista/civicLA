"""Meetings and hearings for build.py: City Planning hearings, Planning commissions, City Council and its
committees, Legistar agencies (Metro, LA County Planning, Long Beach, Culver City).

Two outputs:
  * project-linked dates, appended to events.json (a hearing on a case, a council item on a project), and
    project cards for hearing cases that aren't on the site yet (one card per case: what is asked, where);
  * every meeting of a tracked body, written to meetings.json for the calendar, with the agenda items that
    link to projects.

Everything here is read from data/catalog/*.json written by the importers; nothing is fetched.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

LA = ZoneInfo("America/Los_Angeles")
CASE_KEY = re.compile(r"\b([A-Z]{2,5})-(\d{4})-(\d{1,6})")
STREET_ABBR = {"Boulevard": "Blvd", "Avenue": "Ave", "Street": "St", "Road": "Rd", "Drive": "Dr", "Place": "Pl",
               "Lane": "Ln", "Court": "Ct", "Parkway": "Pkwy", "Highway": "Hwy", "Terrace": "Ter", "Way": "Way"}
METRO_HQ = {"address": "One Gateway Plaza, Los Angeles, CA 90012", "coords": [-118.23463, 34.05616]}


def case_keys(text: str) -> set[str]:
    return {f"{a}-{y}-{n}" for a, y, n in CASE_KEY.findall(text or "")}


def addr_key(a: str) -> str | None:
    """'1100 E. 5th Street' and '1100 East 5th St' → '1100 5TH'."""
    m = re.match(r"\s*(\d{1,5})[\d\s\-–,/½]*?\s+(?:[NSEW]\.?\s+|North\s+|South\s+|East\s+|West\s+)?([A-Za-z0-9]+)", a or "")
    return f"{m.group(1)} {m.group(2).upper()}" if m else None


def short_address(a: str) -> str:
    a = re.split(r";|\(", a or "")[0].strip(" ,")
    # "8511, 8521 and 8527 Glenoaks Blvd" → "8511 Glenoaks Blvd"; "301 - 319 E Washington" → "301–319 E Washington"
    a = re.sub(r"^(\d+)(?:\s*(?:,|and|&)\s*\d+(?:\s*1/2|½)?)+\s*(?:,|and|&)?\s+", r"\1 ", a)
    a = re.sub(r"^(\d+)\s*[-–]\s*(\d+)\b", r"\1–\2", a)
    a = re.sub(r"^(\d+(?:–\d+)?\s+[^,]+?),.*$", r"\1", a)
    a = re.sub(r"\b([NSEW])\.", r"\1", a)
    a = re.sub(r",?\s*(Los Angeles|LA),?\s*(CA|California)?\s*\d{0,5}$", "", a, flags=re.I).strip(" ,")
    a = re.sub(r"\b(North|South|East|West)\s+(?=\S)", lambda m: m.group(1)[0] + " ", a)
    a = re.sub(r"\b(" + "|".join(STREET_ABBR) + r")\b\.?", lambda m: STREET_ABBR[m.group(1)], a)
    a = re.sub(r"\s*,\s*Units?\b.*$", "", a)
    return re.sub(r"\s+", " ", a)[:60]


def local_iso(d: str, t: str | None) -> tuple[str, bool]:
    """('2027-01-06', '9:30 a.m.') → ('2027-01-06T09:30:00-08:00', False); no time → noon, flagged."""
    hh = mm = None
    m = re.match(r"\s*(\d{1,2})(?::(\d{2}))?\s*([ap])", (t or "").lower().replace(".", ""))
    if m:
        hh, mm = int(m.group(1)) % 12 + (12 if m.group(3) == "p" else 0), int(m.group(2) or 0)
    y, mo, da = map(int, d.split("-"))
    dt = datetime(y, mo, da, hh if hh is not None else 12, mm or 0, tzinfo=LA)
    return dt.isoformat(), hh is None


def first_sentences(text: str, n: int = 2, limit: int = 420) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    parts = re.split(r"(?<=[a-z0-9\)])\.\s+(?=[A-Z])", text)
    out = ". ".join(parts[:n]).strip()
    out = out if out.endswith(".") else out + "."
    return out if len(out) <= limit else out[:limit].rsplit(" ", 1)[0] + "…"


class Linker:
    """Finds the project a case number, an address or a project name refers to."""

    def __init__(self, projects):
        self.by_case, self.by_addr, self.byid = {}, {}, {p["id"]: p for p in projects}
        for p in projects:
            self.add(p)
        metro = [p for p in projects if p["agency"].startswith("LA Metro")]
        generic = {"project", "projects", "program", "study", "the", "and", "of", "to", "line", "metro", "transit", "corridor",
                   "improvements", "improvement", "plan", "bus", "lanes", "lane", "priority", "rail", "light", "a", "la", "los",
                   "angeles", "extension", "phase", "section", "station", "stations"}
        self.names = []
        for p in metro:
            words = re.findall(r"[a-z0-9]+", p["name"].lower())
            core = " ".join(w for w in words if w not in generic)
            keys = {re.sub(r"\s+project$", "", " ".join(words))}
            if len(core.split()) >= 2:
                keys.add(core)
            for k in keys:
                if len(k) >= 8:
                    self.names.append((f" {k} ", p["id"]))

    def add(self, p):
        for k in case_keys(p.get("case") or ""):
            self.by_case.setdefault(k, p["id"])
        k = addr_key(p.get("address") or "")
        if k:
            self.by_addr.setdefault(k, p["id"])

    def by_text(self, text: str) -> set[str]:
        t = " " + re.sub(r"[^a-z0-9]+", " ", (text or "").lower()) + " "
        return {pid for k, pid in self.names if k in t}

    def find(self, cases=(), addresses=(), text="") -> set[str]:
        hit = {self.by_case[k] for c in cases for k in case_keys(c) if k in self.by_case}
        if not hit:
            hit = {self.by_addr[k] for a in addresses if (k := addr_key(a)) in self.by_addr}
        return hit or self.by_text(text)


def add_meetings(B, projects, events, features, places) -> list[dict]:
    """B is the build module (for its geometry and card helpers). Returns the meetings list for meetings.json."""
    cat = B.DATA / "catalog"
    load = lambda n: json.loads((cat / n).read_text()) if (cat / n).exists() else {}
    today = date.today().isoformat()
    keep_from = (date.today() - timedelta(days=14)).isoformat()
    link = Linker(projects)
    meetings: list[dict] = []
    added_events: set[str] = set()

    def add_event(pid, e, coords=None):
        p = link.byid.get(pid)
        if not p or e["id"] in added_events:
            return
        added_events.add(e["id"])
        ev = {"status": "cancelled" if e.pop("cancelled", False) else "scheduled", "history": [], "end": None, **e,
              "project_id": pid, "project_name": p["name"], "was_rescheduled": False}
        if coords:
            ev["venue_coords"] = coords
            if ev["start"][:10] >= today and ev["status"] != "cancelled":
                features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": coords},
                                 "properties": {"layer": "venue", "project_id": pid, "event_id": ev["id"],
                                                "title": ev["title"], "start": ev["start"], "venue": ev.get("venue", "")}})
        events.append(ev)
        p["events_count"] = p.get("events_count", 0) + 1

    def new_case_card(case, address, asks, summary, source_url, decided_by, district=None, located=None, plan_area=None,
                      first_seen=None, agency="LA City Planning", source_label="City Planning hearing notice"):
        key = "-".join(case.split("-")[:3])
        pid = "lahear-" + B._slug(key)
        if pid in link.byid:
            return pid
        what = (asks[0] if asks else "planning case")
        name = f"{what[0].upper()}{what[1:]} at {short_address(address)}" if address else f"{what[0].upper()}{what[1:]} ({key})"
        steps = [{"name": "Application filed", "status": "done"}, {"name": "Public hearing", "status": "current"},
                 {"name": f"Decision ({decided_by})", "status": "upcoming"}, {"name": "Appeal period", "status": "upcoming"}]
        card = {"id": pid, "name": name, "agency": agency, "decided_by": decided_by, "topics": ["development"],
                "phase": "Planning", "mode": None, "completion": None, "lead_agencies": [agency], "steps": steps,
                "summary": summary, "summary_source": f"From the {source_label}", "official_url": source_url,
                "sources": [{"label": source_label, "url": source_url, "used_for": "case, address, request, hearing date"}],
                "timeline": [{"date": (first_seen or today)[:10], "change": "Added to coplanla when its hearing was scheduled",
                              "source": source_url}],
                "last_checked": None, "case": case, "address": address, "district": f"CD {district}" if district else None,
                "plan_area": plan_area, "corridors": B.metadata.extract(address or ""), "requests": asks}
        fc = None
        if located and located.get("parcel"):
            fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": B.tight_cluster(located["parcel"]),
                                                             "properties": {"role": "site", "quality": "mapped", "label": short_address(address)}}]}
            card["shape_note"] = "Outline: the LA County Assessor parcels at the address on the hearing notice."
        elif located and located.get("point"):
            x, y = located["point"]
            fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [B.geo_circle(x, y, 50)]},
                                                             "properties": {"role": "site", "quality": "approximate", "label": short_address(address)}}]}
            card["shape_note"] = "Location: the street address on the hearing notice (exact lot not found)."
        if fc:
            placelist, pts, _ = B.match_places(places, fc, [])
            card.update({"mapped": True, "places": placelist, "limits": f"Site: {address}",
                         "geometry_quality": fc["features"][0]["properties"]["quality"],
                         "samples": [[round(x, 5), round(y, 5)] for x, y in pts[:40]]})
            features.extend(B.map_features(pid, name, "Planning", fc))
        else:
            card.update({"mapped": False, "places": [], "samples": [], "scope": "Not on the map yet"})
        projects.append(card)
        link.byid[pid] = card
        link.add(card)
        return pid

    # ---------------------------------------------------------------- City Planning hearings (one row per case)
    h = load("lacity-hearings.json")
    for rec in sorted((h.get("cases") or {}).values(), key=lambda r: r["date"]):
        if rec["date"] < keep_from:
            continue
        n = rec.get("notice") or {}
        hit = link.find([rec["case"]], [rec.get("address") or ""])
        url = rec.get("notice_url") or rec.get("agenda_url") or "https://planning.lacity.gov/about/commissions-boards-hearings"
        if hit:
            pid = next(iter(hit))
        else:
            asks = rec.get("asks") or []
            proj = (n.get("project") and first_sentences(n["project"], 2, 480)) or n.get("short")
            summary = proj or (f"A request for {B_join(asks)} at {short_address(rec.get('address') or '')}."
                                           if asks else f"A planning case at {short_address(rec.get('address') or '')}.")
            if proj and len(asks) > 1:
                summary += f" Requested: {B_join(asks)}."
            pid = new_case_card(rec["case"], rec.get("address") or "", asks, summary, url, rec["body"],
                                rec.get("council_district"), rec, n.get("plan_area"), rec.get("first_seen"))
        start, tbd = local_iso(rec["date"], n.get("time") or rec.get("time_listed"))
        online = n.get("online") or "virtual" in (rec.get("note") or "").lower()
        add_event(pid, {"id": f"{pid}-hearing-{rec['date']}", "kind": "hearing", "title": f"{rec['body']} public hearing",
                        "start": start, "time_tbd": tbd, "venue": "Online (Zoom)" if online else "See the hearing notice",
                        "online_link": n.get("online_link"), "source_url": url, "agenda_url": rec.get("agenda_url"),
                        "cancelled": rec.get("cancelled", False), "case": rec["case"]})

    # ---------------------------------------------------------------- Planning commissions
    for rec in (h.get("meetings") or {}).values():
        if rec["date"] < keep_from:
            continue
        a = rec.get("agenda") or {}
        start, tbd = local_iso(rec["date"], a.get("time") or rec.get("time_listed"))
        matched = []
        for c in a.get("cases") or []:
            for pid in link.find([c]):
                matched.append(pid)
                add_event(pid, {"id": f"{pid}-{B._slug(rec['body'])}-{rec['date']}", "kind": "hearing",
                                "title": f"{rec['body']} hearing", "start": start, "time_tbd": tbd,
                                "venue": a.get("place") or ("Online and in person" if a.get("online") else "See the agenda"),
                                "source_url": rec.get("agenda_url"), "cancelled": rec.get("cancelled", False), "case": c,
                                "meeting_id": "lacp-" + B._slug(rec["id"])})
        meetings.append({"id": "lacp-" + B._slug(rec["id"]), "agency": "LA City Planning", "body": rec["body"], "start": start,
                         "time_tbd": tbd, "venue": a.get("place"), "online": a.get("online", False),
                         "agenda_url": rec.get("agenda_url"), "cancelled": rec.get("cancelled", False),
                         "items": len(a.get("cases") or []), "projects": sorted(set(matched))})

    # ---------------------------------------------------------------- City Council and committees
    cc = load("lacity-council.json")
    for rec in (cc.get("meetings") or {}).values():
        if rec["date"] < keep_from:
            continue
        st = datetime.fromisoformat(rec.get("start") or rec["date"] + "T10:00:00")
        start = (st if st.tzinfo else st.replace(tzinfo=LA)).isoformat()
        coords = rec.get("coords")
        matched = []
        land_use = re.search(r"Planning and Land Use|City Council", rec["body"])
        for it in rec.get("items") or []:
            hit = link.find(it.get("cases") or [], it.get("addresses") or [], it.get("text") or "")
            if not hit and land_use and any(c for c in it.get("cases") or [] if not c.startswith("ENV")) and it.get("addresses"):
                c = next(c for c in it["cases"] if not c.startswith("ENV"))
                hit = {new_case_card(c, it["addresses"][0], _asks(c), first_sentences(item_prose(it["text"])), it.get("file_url") or rec.get("agenda_url"),
                                     "City Council", (re.findall(r"\d+", it.get("district") or "") or [None])[0], it.get("located"), None,
                                     rec.get("first_seen"), source_label="City Council agenda")}
            for pid in hit:
                matched.append(pid)
                add_event(pid, {"id": f"{pid}-council-{rec['id']}-{it['number']}", "kind": "public_meeting",
                                "title": f"{rec['body'].replace(' Meeting', '')}: agenda item {it['number']}",
                                "start": start, "venue": rec.get("venue") or "City Hall", "address": rec.get("address", ""),
                                "source_url": rec.get("agenda_url"), "comment_url": rec.get("comment_url"),
                                "council_file": it.get("council_file"), "cancelled": rec.get("cancelled", False), "meeting_id": f"lacc-{rec['id']}",
                                "item_text": first_sentences(item_prose(it.get("text") or ""), 1, 260)}, coords)
        meetings.append({"id": f"lacc-{rec['id']}", "agency": "LA City Council", "body": rec["body"], "start": start,
                         "venue": rec.get("venue"), "address": rec.get("address"), "coords": coords,
                         "agenda_url": rec.get("agenda_url"), "comment_url": rec.get("comment_url"),
                         "cancelled": rec.get("cancelled", False), "items": len(rec.get("items") or []),
                         "topics": [first_sentences(item_prose(i.get("text") or ""), 1, 160) for i in (rec.get("items") or [])[:6]],
                         "projects": sorted(set(matched))})

    # ---------------------------------------------------------------- Legistar agencies
    lg = load("legistar-site.json")
    for key, rec in (lg.get("meetings") or {}).items():
        if rec["date"] < keep_from:
            continue
        start, tbd = local_iso(rec["date"], rec.get("time"))
        rec["body"] = body_name(rec["body"])
        loc = rec.get("location") or ""
        coords = rec.get("coords") or (METRO_HQ["coords"] if "Gateway Plaza" in loc else None)
        venue = re.split(r"Watch online|Listen by phone|Hybrid", loc)[0].strip(" ,")
        matched = []
        for it in rec.get("items") or []:
            hit = link.by_text(it.get("title") or "") if rec["agency"] == "LA Metro" else link.find(
                case_keys(it.get("title") or ""), re.findall(r"\b\d{2,5} [A-Z][A-Za-z ]+? (?:Street|Avenue|Boulevard|Road|Drive)", it.get("title") or ""))
            for pid in hit:
                matched.append(pid)
                add_event(pid, {"id": f"{pid}-lg-{B._slug(key)}-{B._slug(it.get('number') or it['file'])}", "kind": "public_meeting",
                                "title": f"{rec['agency'].replace('LA ', '')} {rec['body']}: agenda item {it.get('number') or it['file']}",
                                "start": start, "time_tbd": tbd, "venue": venue or "See the agenda",
                                "source_url": it.get("url") or rec.get("detail_url"), "agenda_url": rec.get("agenda_url"),
                                "cancelled": rec.get("cancelled", False), "item_text": first_sentences(it.get("title") or "", 1, 260),
                                "meeting_id": "lg-" + B._slug(key)}, coords)
        meetings.append({"id": "lg-" + B._slug(key), "agency": rec["agency"], "body": rec["body"], "start": start, "time_tbd": tbd,
                         "venue": venue, "coords": coords, "agenda_url": rec.get("agenda_url"), "detail_url": rec.get("detail_url"),
                         "ical_url": rec.get("ical_url"), "cancelled": rec.get("cancelled", False),
                         "items": len(rec.get("items") or []),
                         "topics": [first_sentences(i.get("title") or "", 1, 160) for i in (rec.get("items") or [])
                                    if not re.match(r"(?i)(approve|receive and file|minutes|consent|roll call|public comment|ceo report|chair)", i.get("title") or "")][:6],
                         "projects": sorted(set(matched))})

    meetings.sort(key=lambda m: m["start"])
    return [m for m in meetings if m["start"][:10] >= keep_from]


def item_prose(t: str) -> str:
    """Drop the leading case numbers, council file and address list from a council agenda item."""
    t = re.sub(r"^(?:\s*(?:[A-Z]{2,5}-\d{4}-\d+(?:-[A-Z0-9]+)*|CF\s*\d{2}-\d{4}(?:-S\d+)?|\d{2}-\d{4}(?:-S\d+)?|CD\s*\d+)[,;.]?)+", "", t or "")
    t = re.sub(r"^\s*\d{1,5}[^.]{0,80}?\b(?:Street|Avenue|Boulevard|Road|Drive|Place|Way|St|Ave|Blvd)\b[^.]*\.\s*", "", t)
    return t.strip(" .,;") or (t or "")


def body_name(b: str) -> str:
    b = re.sub(r"\s*-\s*Regular Board Meeting$", "", b or "")
    b = re.sub(r"^Board of Directors$", "Board of Directors", b)
    return re.sub(r"\s{2,}", " ", b).strip()


def B_join(xs):
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def _asks(case):
    try:
        from importers.lacity_hearings import asks
    except ImportError:
        return []
    return asks(case)
