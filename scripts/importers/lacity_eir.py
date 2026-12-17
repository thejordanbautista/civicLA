"""LA City Planning: every Environmental Impact Report the Department lists.

Source: the JSON behind https://planning.lacity.gov/development-services/eir (one row per case,
with links to its Notice of Preparation, Draft EIR, Final EIR pages). Each project's latest page
gives the community plan area, address, description and the comment deadline.

Locations: the first street address is geocoded with the U.S. Census geocoder (free, no key),
then the LA County Assessor parcel at that point gives the site outline. Plans that cover a
whole area (Housing Element, community plans, ordinances) have no address and stay unmapped.

Pages are fetched only when a case is new, its documents change, or its comment period is open,
so a daily run makes a handful of requests.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

BASE = "https://planning.lacity.gov"
LIST_URL = BASE + "/rest/api/eir/0/0"
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"
CENSUS = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
PARCELS = ("https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0/query")
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
DATE = rf"(?:(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day,?\s+)?((?:{MONTHS})\s+\d{{1,2}},\s+\d{{4}})"
TIME = r"(\d{1,2}(?::\d{2})?\s*[AaPp]\.?\s*[Mm]\.?)"
STAGES = [("finalEIR", "Final EIR"), ("draftEIR", "Draft EIR"), ("noticeOfPreparation", "Notice of Preparation")]


def get(url: str, timeout: int = 20, tries: int = 2) -> bytes:
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            t = time.time()
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
            if time.time() - t > 8:
                print(f"    slow: {time.time() - t:.0f}s {url[:90]}", flush=True)
            return body
        except Exception as exc:          # noqa: BLE001
            last = exc
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def page_text(raw: bytes) -> str:
    s = raw.decode("utf-8", "replace")
    s = s.split("MyLA311")[0]                  # site footer
    s = re.sub(r"(?is)<(script|style|nav|header|footer)\b.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"[ \t\xa0]+", " ", s)


def to_iso(d: str) -> str | None:
    try:
        return datetime.strptime(re.sub(r"\s+", " ", d), "%B %d, %Y").date().isoformat()
    except ValueError:
        return None


def to_hm(t: str | None) -> str | None:
    if not t:
        return None
    m = re.match(r"(\d{1,2})(?::(\d{2}))?\s*([AaPp])", t)
    if not m:
        return None
    h, mi = int(m.group(1)) % 12, int(m.group(2) or 0)
    if m.group(3).lower() == "p":
        h += 12
    return f"{h:02d}:{mi:02d}"


def field(text: str, label: str, stop: str = r"(?:Case Number|Council District|Community Plan Areas?|Project Location|PROJECT DESCRIPTION|Project Description|ANTICIPATED|FILE REVIEW|PUBLIC SCOPING)") -> str:
    m = re.search(rf"{label}\s*:\s*([^\n]+?)\s*(?={stop}\s*:|\n|$)", text, re.I)
    return re.sub(r"\s+", " ", m.group(1)).strip(" .") if m else ""


def parse(text: str, title: str) -> dict:
    i = text.find(title)
    body = text[i:] if i >= 0 else text
    out = {
        "plan_areas": field(body, r"Community Plan Areas?"),
        "council_district": field(body, r"Council Districts?"),
        "location": field(body, r"Project Location"),
        "description": "",
        "comment_due": None, "comment_due_time": None,
        "meetings": [], "latest_date": None,
    }
    m = re.search(r"PROJECT DESCRIPTION\s*:\s*(.+?)(?=(?:ANTICIPATED|FILE REVIEW|PUBLIC SCOPING|ENVIRONMENTAL|DOCUMENT REVIEW)[A-Z ,]*:|$)", body, re.S | re.I)
    if m:
        out["description"] = re.sub(r"\s+", " ", m.group(1)).strip()[:1500]
    if re.fullmatch(r"(ENV|CPC|DIR|VTT|ZA)[-\w;, ]*", out["council_district"] or ""):
        out["council_district"] = ""          # the page sometimes repeats the case number here
    # Comment deadline: the date in the sentence about submitting comments.
    for sm in re.finditer(r"\bcomment", body, re.I):
        sent = body[sm.start(): sm.start() + 360]
        d = re.search(rf"(?:by|before|than|until|through)\s+{DATE}", sent)
        if d and to_iso(d.group(1)):
            out["comment_due"] = to_iso(d.group(1))
            t = re.search(rf"(?:no later than|by|before)\s+{TIME}", sent)
            out["comment_due_time"] = to_hm(t.group(1)) if t else None
            break
    # Scoping meetings / public hearings named on the notice.
    seen = set()
    for mm in re.finditer(r"((?:PUBLIC )?SCOPING MEETING|PUBLIC HEARING)", body, re.I):
        chunk = body[mm.start(): mm.start() + 900]
        d = re.search(DATE, chunk)
        if not d or not to_iso(d.group(1)):
            continue
        t = re.search(rf"{TIME}\s*(?:-|–|to)\s*{TIME}", chunk)
        online = bool(re.search(r"\b(virtual|zoom|online|webinar)\b", chunk, re.I))
        key = (to_iso(d.group(1)), t.group(1) if t else None)
        if key in seen:
            continue
        seen.add(key)
        out["meetings"].append({"kind": "scoping" if "SCOPING" in mm.group(1).upper() else "hearing",
                                "date": to_iso(d.group(1)),
                                "start": to_hm(t.group(1)) if t else None, "end": to_hm(t.group(2)) if t else None,
                                "online": online})
    dates = [to_iso(x) for x in re.findall(rf"(?:{MONTHS})\s+\d{{1,2}},\s+\d{{4}}", body)]
    dates = [x for x in dates if x and x <= f"{date.today().year + 3}-12-31"]
    out["latest_date"] = max(dates) if dates else None
    out["description"] = out["description"].split("MyLA311")[0].strip()
    return out


def case_year(case: str) -> int | None:
    m = re.match(r"[A-Z]+-(\d{4})-", case or "")
    return int(m.group(1)) if m else None


def first_address(loc: str) -> str | None:
    """'3822-3828 South Figueroa Street, 3801 S Flower Dr, ..., Los Angeles, California 90037' →
    '3822 South Figueroa Street, Los Angeles, CA 90037'."""
    if not loc:
        return None
    m = re.match(r"\s*(\d+)(?:\s*(?:-|–|and|&)\s*\d+)*\s*½?\s+([^,;]+?)(?:[,;]|\s+and\s|$)", loc)
    if not m:
        return None
    street = m.group(2).strip()
    z = re.findall(r"\b(9\d{4})\b", loc)
    city = "Los Angeles"
    return f"{m.group(1)} {street}, {city}, CA {z[-1] if z else ''}".strip()


def geocode(addr: str) -> tuple[float, float] | None:
    q = urllib.parse.urlencode({"address": addr, "benchmark": "Public_AR_Current", "format": "json"})
    res = json.loads(get(f"{CENSUS}?{q}"))
    hits = res.get("result", {}).get("addressMatches", [])
    if not hits:
        return None
    c = hits[0]["coordinates"]
    return round(c["x"], 6), round(c["y"], 6)


def parcel(lng: float, lat: float) -> dict | None:
    q = urllib.parse.urlencode({"geometry": f"{lng},{lat}", "geometryType": "esriGeometryPoint", "inSR": 4326,
                                "spatialRel": "esriSpatialRelIntersects", "outFields": "AIN,SitusFullAddress",
                                "returnGeometry": "true", "outSR": 4326, "f": "geojson"})
    try:
        res = json.loads(get(f"{PARCELS}?{q}"))
    except Exception:                       # noqa: BLE001
        return None
    feats = res.get("features") or []
    return feats[0] if feats else None


def topic_of(title: str, desc: str) -> str:
    if re.search(r"\b(plan|element|ordinance|code|program|update)\b", title, re.I) and not re.search(r"\b(dwelling|units|square feet)\b", desc[:400], re.I):
        return "planning"
    return "development"


def run(path: Path, max_fetch: int = 400, budget_s: float = 8 * 60) -> list[dict]:
    t0 = time.time()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    today = date.today().isoformat()
    cat = json.loads(path.read_text()) if path.exists() else {"projects": {}}
    old = cat.get("projects", {})
    rows = json.loads(get(LIST_URL)).get("data", [])
    out, changes, fetched = {}, [], 0
    for r in rows:
        case = (r.get("eirNumber") or "").split(";")[0].strip()
        if not case:
            continue
        docs = {k: (r.get(k) or "").strip() for k, _ in STAGES}
        docs["additionalDocs"] = (r.get("additionalDocs") or "").strip()
        stage_key, stage = next(((k, lbl) for k, lbl in STAGES if docs[k]), (None, None))
        prev = old.get(case, {})
        rec = {**prev, "case": case, "cases": [c.strip() for c in (r.get("eirNumber") or "").split(";") if c.strip()],
               "title": html.unescape(r.get("projectTitle") or case).strip(), "docs": docs,
               "stage": stage, "stage_url": docs.get(stage_key) if stage_key else None,
               "first_seen": prev.get("first_seen", now)}
        need = (not prev or prev.get("docs") != docs or not prev.get("fetched")
                or (prev.get("comment_due") or "") >= today)
        busy = time.time() - t0 > budget_s       # out of time: the next run picks up where this one stopped
        if need and rec["stage_url"] and fetched < max_fetch and not busy:
            try:
                rec.update(parse(page_text(get(rec["stage_url"])), rec["title"]))
                if stage_key != "noticeOfPreparation" and docs["noticeOfPreparation"] and not prev.get("nop_meetings"):
                    nop = parse(page_text(get(docs["noticeOfPreparation"])), rec["title"])
                    rec["nop_meetings"] = nop["meetings"]
                    rec["nop_comment_due"] = nop["comment_due"]
                    rec["description"] = rec.get("description") or nop["description"]
                    rec["location"] = rec.get("location") or nop["location"]
                    rec["plan_areas"] = rec.get("plan_areas") or nop["plan_areas"]
                rec["fetched"] = now
                fetched += 1
                time.sleep(0.6)
            except Exception as exc:        # noqa: BLE001
                rec["error"] = str(exc)[:200]
        rec["topic"] = topic_of(rec["title"], rec.get("description") or "")
        # Locate once per address.
        addr = first_address(rec.get("location") or "")
        if addr and (prev.get("address") != addr or "point" not in prev) and not busy:
            rec["address"] = addr
            try:
                pt = geocode(addr)
                time.sleep(0.4)
            except Exception:               # noqa: BLE001
                pt = None
            if pt:
                rec["point"] = list(pt)
                pc = parcel(*pt)
                rec["parcel"] = pc.get("geometry") if pc else None
                rec["parcel_ain"] = (pc or {}).get("properties", {}).get("AIN")
            else:
                rec.pop("point", None); rec.pop("parcel", None)
        if not prev:
            changes.append({"change": "new", "id": case, "title": rec["title"], "link": rec.get("stage_url")})
        elif prev.get("stage") != stage:
            changes.append({"change": f"stage {prev.get('stage')} → {stage}", "id": case, "title": rec["title"], "link": rec.get("stage_url")})
        out[case] = rec
        if len(out) % 25 == 0:                   # save progress as it goes
            path.write_text(json.dumps({"source": BASE + "/development-services/eir", "checked": now,
                                        "projects": {**old, **out}}, indent=1, ensure_ascii=False) + "\n")
            print(f"  lacity-eir: {len(out)}/{len(rows)} cases, {fetched} pages read, {time.time() - t0:.0f}s", flush=True)
    for case, prev in old.items():
        if case not in out:
            out[case] = {**prev, "status": "removed_from_site"}
    path.write_text(json.dumps({"source": BASE + "/development-services/eir", "checked": now, "projects": out},
                               indent=1, ensure_ascii=False) + "\n")
    print(f"lacity-eir: {len(rows)} listed, {fetched} pages read, {len(changes)} new/changed")
    return changes
