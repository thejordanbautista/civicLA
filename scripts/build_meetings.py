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
PERMIT_WORDS = {"conditional use permit": "conditional use permit", "oak tree permit": "oak tree removal permit",
                "parking permit": "parking permit", "tentative tract map": "subdivision (tract map)", "vesting tentative tract map": "subdivision (tract map)",
                "tentative parcel map": "lot split (parcel map)", "zone change": "zone change", "general plan amendment": "general plan change",
                "coastal development permit": "coastal development permit", "minor coastal development permit": "coastal development permit",
                "variance": "variance", "housing permit": "housing permit", "site plan review": "site plan review",
                "plan amendment": "plan change", "environmental assessment": "environmental review", "nonconforming review": "nonconforming use review"}
HALL_VENUE = "Board Hearing Room 381B, Kenneth Hahn Hall of Administration"
HALL_ADDRESS = "500 W Temple St, Los Angeles, CA 90012"
HALL_COORDS = [-118.24533, 34.05694]
BOS_COMMENT = "https://publiccomment.bos.lacounty.gov/"
METRO_HQ = {"address": "One Gateway Plaza, Los Angeles, CA 90012", "coords": [-118.23463, 34.05616]}


def county_key(n: str) -> str:
    """'PRJ2025-006185-(1-5)' → 'PRJ2025-006185'; 'R2004-00923-(5)' → 'R2004-00923'; RPPL numbers as they are."""
    return re.sub(r"-?\(.*$", "", (n or "").strip().upper())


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
        for k in p.get("county_ids") or []:
            self.by_case.setdefault(county_key(k), p["id"])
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

    def county_card(c, it, rec):
        key = county_key(c["project"])
        pid = "lacohear-" + B._slug(key)
        if pid in link.byid:
            return pid
        kinds = [PERMIT_WORDS.get(x["type"].lower(), x["type"].lower()) for x in c.get("permits") or []]
        what = kinds[0] if kinds else "planning case"
        where = short_address(c["address"]) if c.get("address") else (c.get("planning_area") or "unincorporated LA County")
        name = f"{what[0].upper()}{what[1:]} at {where}" if c.get("address") else f"{what[0].upper()}{what[1:]}, {where}"
        asks = [re.sub(r"^To ", "", a).rstrip(".") for a in c.get("asks") or []]
        summary = ("Asks the County to " + ", and to ".join(a[0].lower() + a[1:] for a in asks[:2]) + "." if asks
                   else f"A {what} case before LA County Planning.")
        if len(summary) > 480:
            summary = summary[:480].rsplit(" ", 1)[0] + "…"
        url = rec.get("detail_url") or "https://planning.lacounty.gov/public-hearings-and-meetings/"
        steps = [{"name": "Application filed", "status": "done"}, {"name": f"Public hearing ({rec['body']})", "status": "current"},
                 {"name": "Decision", "status": "upcoming"}, {"name": "Appeal period", "status": "upcoming"}]
        card = {"id": pid, "name": name, "agency": "LA County Planning", "decided_by": rec["body"], "topics": ["development"],
                "phase": "Planning", "mode": None, "completion": None, "lead_agencies": ["LA County Planning"], "steps": steps,
                "summary": summary, "summary_source": "From the LA County Planning hearing agenda", "official_url": url,
                "sources": [{"label": "LA County Planning hearing agenda (Legistar)", "url": url, "used_for": "project number, address, permits, hearing date"}],
                "timeline": [{"date": today, "change": "Added to coplanla when its hearing was scheduled", "source": url}],
                "last_checked": None, "case": c["project"], "county_ids": [c["project"]] + [x["number"] for x in c.get("permits") or []],
                "address": c.get("address"), "plan_area": c.get("planning_area"), "requests": kinds,
                "corridors": B.metadata.extract(c.get("address") or ""), "scope": None}
        loc = c.get("located") or {}
        fc = None
        if loc.get("parcel"):
            fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": B.tight_cluster(loc["parcel"]),
                                                             "properties": {"role": "site", "quality": "mapped", "label": where}}]}
            card["shape_note"] = "Outline: the LA County Assessor parcels at the address on the hearing agenda."
        elif loc.get("point"):
            x, y = loc["point"]
            fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [B.geo_circle(x, y, 60)]},
                                                             "properties": {"role": "site", "quality": "approximate", "label": where}}]}
            card["shape_note"] = "Location: the street address on the hearing agenda (exact lot not shown)."
        if fc:
            placelist, pts, _ = B.match_places(places, fc, [])
            card.update({"mapped": True, "places": placelist, "limits": f"Site: {c.get('address')}", "geometry_quality": fc["features"][0]["properties"]["quality"],
                         "samples": [[round(x, 5), round(y, 5)] for x, y in pts[:40]]})
            features.extend(B.map_features(pid, name, "Planning", fc))
        else:
            card.update({"mapped": False, "places": [], "samples": [], "scope": c.get("planning_area") or "Not on the map yet"})
        projects.append(card)
        link.byid[pid] = card
        link.add(card)
        return pid

    # ---------------------------------------------------------------- Legistar agencies
    lg = dict((load("legistar-site.json").get("meetings") or {}))
    mb = load("metro-board.json").get("meetings") or {}
    if mb:      # Metro's own board site replaces its Legistar pages
        lg = {k: v for k, v in lg.items() if not k.startswith("metro.legistar.com")} | mb
    for key, rec in lg.items():
        if rec["date"] < keep_from:
            continue
        start, tbd = local_iso(rec["date"], rec.get("time"))
        rec["body"] = body_name(rec["body"])
        loc = rec.get("location") or ""
        coords = rec.get("coords") or (METRO_HQ["coords"] if "Gateway Plaza" in loc else None)
        venue = re.split(r"Watch online|Listen by phone|Hybrid", loc)[0].strip(" ,")
        if "Gateway Plaza" in loc:
            venue, coords = "Metro Board Room, 3rd floor", METRO_HQ["coords"]
            rec.setdefault("address", METRO_HQ["address"])
        matched = []
        online_link = (re.search(r"https?://\S+", loc) or [None])[0]
        if rec["agency"] == "LA County Planning":
            inp = re.search(r"In-Person:\s*(.+?)(?:\s+Virtual|\s+Online|$)", loc)
            venue = inp.group(1).strip(" ,") if inp else venue
        for it in rec.get("items") or []:
            if it.get("case"):
                cpid = county_card(it["case"], it, rec)
                matched.append(cpid)
                add_event(cpid, {"id": f"{cpid}-lg-{B._slug(key)}", "kind": "hearing", "title": f"{rec['body']} public hearing",
                                 "start": start, "time_tbd": tbd, "venue": venue or "See the agenda", "online_link": online_link,
                                 "source_url": rec.get("detail_url"), "agenda_url": rec.get("agenda_url"),
                                 "cancelled": rec.get("cancelled", False), "meeting_id": "lg-" + B._slug(key),
                                 "item_text": f"Agenda item {it.get('number')}" + (" (continued from an earlier hearing)" if it["case"].get("continued") else "")})
                continue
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
                         "venue": venue, "coords": coords, "address": rec.get("address"),
                         "agenda_url": rec.get("agenda_url"), "detail_url": rec.get("detail_url"),
                         "ical_url": rec.get("ical_url"), "cancelled": rec.get("cancelled", False),
                         "items": len(rec.get("items") or []),
                         "topics": [first_sentences(i.get("title") or "", 1, 160) for i in (rec.get("items") or [])
                                    if not re.match(r"(?i)(approve|receive and file|minutes|consent|roll call|public comment|ceo report|chair)", i.get("title") or "")][:6],
                         "projects": sorted(set(matched))})


    # ---------------------------------------------------------------- LA County Board of Supervisors
    bos = load("lacounty-bos.json")
    for rec in (bos.get("meetings") or {}).values():
        if rec["date"] < keep_from:
            continue
        start, tbd = local_iso(rec["date"], rec.get("time_listed"))
        matched = []
        mid = "bos-" + rec["date"]
        for it in rec.get("items") or []:
            hit = ({"lacpw-" + i.lower() for i in it.get("pw_ids") or [] if "lacpw-" + i.lower() in link.byid}
                   or {link.by_case[county_key(n)] for n in it.get("county_planning") or [] if county_key(n) in link.by_case}
                   or link.by_text(it.get("title") or ""))
            for pid in hit:
                matched.append(pid)
                add_event(pid, {"id": f"{pid}-bos-{rec['date']}-{it['number']}", "kind": "hearing" if "Hearing" in (it.get("section") or "") else "public_meeting",
                                "title": f"Board of Supervisors: agenda item {it['number']}", "start": start, "time_tbd": tbd,
                                "venue": HALL_VENUE, "address": HALL_ADDRESS, "source_url": rec.get("agenda_url"),
                                "agenda_url": rec.get("agenda_url"), "comment_url": BOS_COMMENT, "item_text": first_sentences(it.get("title") or "", 1, 260),
                                "cancelled": rec.get("cancelled", False), "meeting_id": mid}, HALL_COORDS)
        order = sorted(rec.get("items") or [], key=lambda i: (0 if "Hearing" in (i.get("section") or "") else 1 if (i.get("department") or "") in
                       ("Public Works", "Regional Planning", "Transportation") else 2, int(i["number"])))
        meetings.append({"id": mid, "agency": "LA County Board of Supervisors",
                         "body": "Public hearing meeting" if rec.get("kind") == "public_hearing" else "Board meeting",
                         "start": start, "time_tbd": tbd, "venue": HALL_VENUE, "address": HALL_ADDRESS, "coords": HALL_COORDS,
                         "agenda_url": rec.get("agenda_url"), "detail_url": None if rec.get("agenda_url") else "https://bos.lacounty.gov/board-meeting-agendas/",
                         "comment_url": BOS_COMMENT, "cancelled": rec.get("cancelled", False), "items": len(rec.get("items") or []),
                         "note": None if rec.get("agenda_url") else "Agenda posts about a week before.",
                         "topics": [first_sentences(i.get("title") or "", 1, 160) for i in order[:6]], "projects": sorted(set(matched))})

    # ---------------------------------------------------------------- Caltrans District 7 (news releases)
    d7 = load("caltrans-d7.json")
    caltrans = [p for p in projects if p["agency"].startswith("Caltrans")]
    pages = list((d7.get("project_pages") or {}).values())
    claims: dict[str, list] = {}
    for pg in pages:
        pid = caltrans_match(pg, caltrans)
        if pid:
            claims.setdefault(pid, []).append(pg)
    for pid, pgs in claims.items():   # link Caltrans cards to their District 7 project page; two pages claiming one card is too unsure
        if len(pgs) != 1 or pid not in link.byid:
            continue
        pg = pgs[0]
        if True:
            card = link.byid[pid]
            if not any(src.get("url") == pg["url"] for src in card.get("sources") or []):
                card.setdefault("sources", []).append({"label": "Caltrans District 7 project page", "url": pg["url"],
                                                       "used_for": "project updates, public meetings"})
            card["project_page"] = pg["url"]
    for rel in list((d7.get("releases") or {}).values()) + [pg for pg in pages if pg.get("sessions")]:
        pid = caltrans_match(rel, caltrans)
        name = re.sub(r"^Caltrans\s+(?:to\s+)?(?:Hosts?|Hosting|Invites?[^,]*?to|Seeks?|Will Host|Announces?)\s+", "", rel["title"], flags=re.I)
        for k, sx in enumerate(rel.get("sessions") or []):
            if sx["date"] < keep_from:
                continue
            start, tbd = local_iso(sx["date"], sx.get("start_time"))
            end = local_iso(sx["date"], sx["end_time"])[0] if sx.get("end_time") else None
            venue = sx.get("place") or ("Online" if sx.get("online") else "See the announcement")
            mid = f"d7-{B._slug(rel['id'])[:60]}-{k}"
            if pid:
                add_event(pid, {"id": f"{pid}-d7-{sx['date']}-{k}", "kind": "hearing" if re.search(r"hearing", rel["title"], re.I) else "public_meeting",
                                "title": name[:120], "start": start, "end": end, "time_tbd": tbd, "venue": venue,
                                "online_link": sx.get("online_link"), "source_url": rel["url"], "meeting_id": mid})
            meetings.append({"id": mid, "agency": "Caltrans District 7", "body": name[:140], "start": start, "time_tbd": tbd, "end": end,
                             "venue": venue, "online": sx.get("online", False), "agenda_url": None, "detail_url": rel["url"],
                             "cancelled": False, "items": 0, "topics": [rel["summary"][:240]] if rel.get("summary") else [],
                             "projects": [pid] if pid else [], "routes": rel.get("routes", [])})
        if rel.get("comment_deadline") and rel["comment_deadline"] >= keep_from:
            start = f"{rel['comment_deadline']}T23:59:00-08:00"
            mid = f"d7-{B._slug(rel['id'])[:60]}-due"
            if pid:
                add_event(pid, {"id": f"{pid}-d7-due-{rel['comment_deadline']}", "kind": "comment_deadline", "title": "Comments due",
                                "start": start, "source_url": rel["url"], "meeting_id": mid})
            meetings.append({"id": mid, "agency": "Caltrans District 7", "label": "Comments due", "body": name[:140], "start": start,
                             "deadline": True, "detail_url": rel["url"], "cancelled": False, "items": 0, "topics": [],
                             "projects": [pid] if pid else [], "routes": rel.get("routes", [])})

    # ---------------------------------------------------------------- Neighborhood councils and City boards (City calendar)
    names = sorted({pl["properties"]["name"] for pl in places if pl.get("properties", {}).get("name")}, key=len, reverse=True)
    nc_places = council_places(load("nc-boundaries.json").get("features") or [], places, B.geo)
    cal = load("lacity-calendar.json")
    for key, rec in (cal.get("meetings") or {}).items():
        st = (rec.get("start") or "")[:19]
        if not st or st[:10] < keep_from:
            continue
        start = datetime.fromisoformat(st).replace(tzinfo=LA).isoformat()
        refs = rec.get("refs") or {}
        mid = "cal-" + B._slug(str(key))
        matched = []
        if refs.get("cases") or refs.get("addresses"):
            hit = link.find(refs.get("cases") or [], refs.get("addresses") or [])
            for pid in hit:
                matched.append(pid)
                who = f"{rec['council']} Neighborhood Council" if rec.get("council") else rec["body"]
                add_event(pid, {"id": f"{pid}-{mid}", "kind": "public_meeting", "title": f"{who}: {rec['body']}" if rec.get("council") else who,
                                "start": start, "venue": refs.get("venue") or ("Online" if refs.get("online") else "See the agenda"),
                                "source_url": rec.get("agenda_url"), "agenda_url": rec.get("agenda_url"),
                                "item_text": "On this meeting's agenda.", "cancelled": rec.get("cancelled", False), "meeting_id": mid})
        nc = rec["kind"] == "nc"
        covered = nc_places.get(nc_key(rec.get("council") or "")) or []
        place = covered[0] if covered else next((n for n in names if rec.get("council") and (rec["council"].lower() == n.lower() or rec["council"].lower().startswith(n.lower() + " "))), None)
        meetings.append({"id": mid, "agency": "Neighborhood councils" if nc else "LA City boards",
                         "body": (f"{rec['council']} NC · {rec['body']}" if rec.get("council") else rec["title"]) if nc else rec["body"],
                         "council": rec.get("council"), "place": place, "places": covered or ([place] if place else []), "start": start, "venue": refs.get("venue"),
                         "online": refs.get("online", False), "agenda_url": rec.get("agenda_url"), "cancelled": rec.get("cancelled", False),
                         "items": len(refs.get("cases") or []), "topics": [], "projects": sorted(set(matched)), "nc": nc})

    meetings.sort(key=lambda m: m["start"])
    return [m for m in meetings if m["start"][:10] >= keep_from]


GENERIC = {"caltrans", "project", "projects", "public", "meeting", "meetings", "host", "hosts", "draft", "environmental", "document",
           "community", "open", "house", "houses", "the", "and", "for", "on", "to", "of", "in", "a", "at", "with", "improvements",
           "improvement", "state", "route", "interstate", "highway", "freeway", "los", "angeles", "county", "virtual", "seeks",
           "input", "comment", "hearing", "workshop", "session", "information", "near", "repairs", "upgrades", "pacific", "coast",
           "boulevard", "avenue", "street", "blvd", "ave", "winter", "emergency", "rail"}
WORK = {"pavement", "bridge", "drainage", "sign", "repair", "upgrade", "safety", "seismic", "widening", "lane", "lanes", "slope", "fencing"}


SYN = {"rehabilitation": "pavement", "rehab": "pavement", "repaving": "pavement", "repave": "pavement", "paving": "pavement",
       "resurfacing": "pavement", "overcrossing": "bridge", "overhead": "bridge", "undercrossing": "bridge", "viaduct": "bridge",
       "signs": "sign", "signage": "sign", "storm": "drainage", "culvert": "drainage", "culverts": "drainage"}


def _toks(text: str) -> set[str]:
    return {SYN.get(w, w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in GENERIC and len(w) > 2 and not w.isdigit()}


def caltrans_match(rel: dict, caltrans: list[dict]) -> str | None:
    """A Caltrans project the release is about: same route, and at least two distinctive name words in common."""
    words = _toks(rel["title"])                                  # the title only: page bodies mention many places
    from importers.caltrans_d7 import routes_in
    routes = set(routes_in(rel["title"])) or set(rel.get("routes") or [])
    best, score = None, 0
    for p in caltrans:
        fw = set((p.get("corridors") or {}).get("freeways") or []) | set(re.findall(r"\b(?:I|SR|US)-\d+", p["name"]))
        if routes and not routes & fw:
            continue
        pw = _toks(p["name"] + " " + (p.get("limits") or "") + " " + " ".join(x.get("place", "") for x in p.get("places") or []))
        shared = words & pw
        sc = len(shared) if shared - WORK else 0      # at least one place or name word, not only the kind of work
        if sc > score:
            best, score = p["id"], sc
    return best if score >= 2 and routes else None


def nc_key(name: str) -> str:
    """'Downtown LA' and 'Downtown Los Angeles Neighborhood Council' → 'downtown los angeles'."""
    n = re.sub(r"\b(neighborhood (development )?council|community council|nc|ndc)\b", "", (name or "").lower())
    n = re.sub(r"\bla\b", "los angeles", n)
    n = re.sub(r"\barea\s*$", "", n.strip())
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def council_places(ncs: list[dict], places: list[dict], geo) -> dict[str, list[str]]:
    """For each council (by nc_key), the places it covers: a place counts when at least a third of a 6x6 grid of
    its own interior points falls inside the council's boundary. Largest share first."""
    grids = []
    for pl in places:
        b = pl["properties"]["bbox"]
        pts = [[b[0] + (b[2] - b[0]) * (i + .5) / 6, b[1] + (b[3] - b[1]) * (j + .5) / 6] for i in range(6) for j in range(6)]
        pts = [pt for pt in pts if geo.contains(pl["geometry"], pt, b)]
        if pts:
            grids.append((pl["properties"]["name"], b, pts))
    out = {}
    for nc in ncs:
        g = nc["geometry"]
        nb = geo.bbox(g)
        hits = []
        for name, b, pts in grids:
            if b[2] < nb[0] or b[0] > nb[2] or b[3] < nb[1] or b[1] > nb[3]:
                continue
            share = sum(1 for pt in pts if geo.contains(g, pt, nb)) / len(pts)
            if share > 0:
                hits.append((share, name))
        hits = [h for h in sorted(hits, reverse=True) if h[1] != "Los Angeles"]
        # places mostly inside the council; for a council inside larger places (Central Hollywood), each it covers a tenth of
        main = [n for sh, n in hits if sh >= 1 / 3] or [n for sh, n in hits if sh >= 0.1] or [n for _, n in hits[:1]]
        out[nc_key(nc["properties"]["name"])] = main
    return out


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
