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
import html as html_mod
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


ADDR = (r"\b\d{2,5}(?:\s*[-–]\s*\d+)?\s+(?:[NSEW]\.?\s+|North\s+|South\s+|East\s+|West\s+)?[A-Z0-9][\w.']*(?:\s+[A-Z][\w.']*){0,3}\s+"
        r"(?:Street|St|Avenue|Ave|Boulevard|Blvd|Drive|Dr|Road|Rd|Way|Place|Pl|Lane|Ln|Court|Ct|Parkway|Pkwy)\b\.?")


def _meeting_place(chunk: str) -> dict:
    """The meeting's street address and the place name just before it ('Hollywood High School, 1521 N Highland Ave')."""
    m = re.search(ADDR, chunk)
    if not m:
        return {}
    before = re.split(r"(?:Location|Place|Venue|at)\s*:?\s*|[\n;:]|\b(?:p\.m\.|a\.m\.|PM|AM)\b", chunk[max(0, m.start() - 90):m.start()])[-1]
    name = before.strip(" ,.-–")
    city = re.match(r"\s*,?\s*(Los Angeles|[A-Z][a-z]+(?: [A-Z][a-z]+)?),?\s*(?:CA|California)?\s*(\d{5})?", chunk[m.end():m.end() + 40])
    addr = m.group(0).strip() + (f", {city.group(1)}, CA" if city else ", Los Angeles, CA") + (f" {city.group(2)}" if city and city.group(2) else "")
    return {"venue": name if 3 <= len(name) <= 70 else "", "address": addr}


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
                                "online": online, **_meeting_place(chunk)})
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
    m = re.match(r"\s*(\d+)(?:\s*(?:-|–|and|&|,)\s*(?:and\s+)?\d+)*\s*½?\s+([^,;]+?)(?:[,;]|\s+and\s|$)", loc)
    if not m:
        return None
    street = m.group(2).strip()
    z = re.findall(r"\b(9\d{4})\b", loc)
    city = "Los Angeles"
    return f"{m.group(1)} {street}, {city}, CA {z[-1] if z else ''}".strip()


SUFFIX = r"(?:Street|St|Avenue|Ave|Av|Boulevard|Blvd|Bl|Drive|Dr|Road|Rd|Place|Pl|Way|Lane|Ln|Court|Ct|Terrace|Ter|Parkway|Pkwy|Circle|Cir|Highway|Hwy|Trail)\.?"
DIRS = r"(?:North|South|East|West|N|S|E|W)\.?"


def parse_addresses(loc: str) -> list[tuple[int, int, str]]:
    """'3822-3828 South Figueroa Street, 3801-3833 ½ South Flower Drive, and 468-470 West 39th Street' →
    [(3822, 3828, 'FIGUEROA'), (3801, 3833, 'FLOWER'), (468, 470, '39TH')]. Bare numbers before a street
    ('17502 and 17508 West Revello Drive') take that street."""
    loc = re.split(r",\s*(?:Los Angeles|California|CA)\b", loc or "", maxsplit=1)[0]
    parts = re.split(r",|;|\band\b|&", loc)
    out, pending = [], []
    for part in parts:
        part = part.strip().replace("½", "").replace("–", "-")
        m = re.match(rf"^(\d+)(?:\s*-\s*(\d+))?\s*(?:({DIRS})\s+)?(.*)$", part)
        if not m:
            continue
        lo, hi, rest = int(m.group(1)), int(m.group(2) or m.group(1)), m.group(4).strip()
        dr = (m.group(3) or "")[:1].upper()
        if hi < lo and len(m.group(2) or "") < len(m.group(1)):        # '3822-28' style
            hi = int(m.group(1)[: -len(m.group(2))] + m.group(2))
        if hi < lo or hi - lo > 400:
            hi = lo
        m2 = re.match(rf"(.+?)\s+{SUFFIX}(?=\W|$)", rest, flags=re.I)
        street = (m2.group(1) if m2 else rest).strip()
        if not street:
            pending.append((lo, hi))
            continue
        core = re.sub(r"[^A-Za-z0-9 ]", "", street).upper().strip()
        for a, b in pending + [(lo, hi)]:
            out.append((a, b, core, dr))
        pending = []
    return out[:8]


def _situs_dir(pr: dict) -> str:
    d = (pr.get("SitusDirection") or pr.get("SitusDir") or "").strip()
    if d:
        return d[:1].upper()
    full = pr.get("SitusFullAddress") or pr.get("SitusAddress") or ""
    m = re.match(r"^\s*\d+\S*\s+([NSEW])\s", full.upper())
    return m.group(1) if m else ""


def _cluster(feats: list[dict], max_m: float = 700) -> list[dict]:
    """The largest group of parcels that sit together; strays across town are dropped."""
    def c(f):
        g = f["geometry"]; ring = (g["coordinates"][0] if g["type"] == "Polygon" else g["coordinates"][0][0])
        return sum(x for x, _ in ring) / len(ring), sum(y for _, y in ring) / len(ring)
    cs = [c(f) for f in feats]
    near = lambda a, b: ((a[0] - b[0]) * 92500) ** 2 + ((a[1] - b[1]) * 111000) ** 2 <= max_m ** 2
    best = max(range(len(feats)), key=lambda i: sum(near(cs[i], cj) for cj in cs)) if feats else 0
    return [f for f, ci in zip(feats, cs) if near(cs[best], ci)]


# Communities of the City of LA whose street numbers repeat elsewhere in the city (W 1st St in San Pedro
# and downtown): when a notice names one and gives no ZIP, its ZIP codes narrow the search.
COMMUNITY_ZIPS = {"San Pedro": ("90731", "90732"), "Wilmington": ("90744",), "Harbor City": ("90710",),
                  "Venice": ("90291",), "Pacific Palisades": ("90272",), "Sunland": ("91040",), "Tujunga": ("91042",),
                  "Sylmar": ("91342",), "Chatsworth": ("91311",), "Watts": ("90002", "90059")}


def parcels_for(addresses: list[tuple], zipcode: str | None, hint: str = "") -> list[dict]:
    """Assessor parcels whose situs address falls in the stated ranges (City of LA only). Where the same
    number and street exist twice (E vs W 5th St; W 1st St downtown vs San Pedro), the notice's direction
    and any community it names (San Pedro, Van Nuys …) pick the right one."""
    feats = {}
    for lo, hi, core, *rest in addresses:
        dr = rest[0] if rest else ""
        lo_s, hi_s = str(lo), str(hi)
        where = (f"SitusStreet LIKE '{core.replace(chr(39), '')}%' AND TaxRateCity = 'LOS ANGELES' "
                 f"AND SitusHouseNo >= '{lo_s}' AND SitusHouseNo <= '{hi_s}'")
        zips = (zipcode,) if zipcode else next((z for c, z in COMMUNITY_ZIPS.items() if c.lower() in hint.lower()), ())
        if zips:
            where += " AND (" + " OR ".join(f"SitusZIP LIKE '{z}%'" for z in zips) + ")"
        q = urllib.parse.urlencode({"where": where, "outFields": "*",
                                    "returnGeometry": "true", "outSR": 4326, "f": "geojson"})
        try:
            res = json.loads(get(f"{PARCELS}?{q}"))
        except Exception:                   # noqa: BLE001
            continue
        for f in res.get("features") or []:
            pr = f.get("properties") or {}
            try:
                n = int(pr.get("SitusHouseNo") or -1)
            except ValueError:
                continue
            sd = _situs_dir(pr)
            if lo <= n <= hi and f.get("geometry") and not (dr and sd and sd != dr):
                feats[pr.get("AIN")] = f
    out = list(feats.values())
    cities = {(f["properties"].get("SitusCity") or "").upper().replace(" CA", "").strip() for f in out}
    named = {c for c in cities if c and c != "LOS ANGELES" and c in hint.upper()}
    if named:
        out = [f for f in out if (f["properties"].get("SitusCity") or "").upper().replace(" CA", "").strip() in named]
    return _cluster(out)


def nearest_parcel(pt, lo: int, core: str) -> dict | None:
    """Fallback when the situs address doesn't match: parcels on the same street within 80 m of the
    geocoded point, the one whose house number is closest."""
    q = urllib.parse.urlencode({"geometry": f"{pt[0]},{pt[1]}", "geometryType": "esriGeometryPoint", "inSR": 4326,
                                "distance": 80, "units": "esriSRUnit_Meter", "spatialRel": "esriSpatialRelIntersects",
                                "where": f"SitusStreet LIKE '{core.replace(chr(39), '')}%'",
                                "outFields": "AIN,SitusHouseNo,SitusStreet", "returnGeometry": "true", "outSR": 4326, "f": "geojson"})
    try:
        feats = json.loads(get(f"{PARCELS}?{q}")).get("features") or []
    except Exception:                       # noqa: BLE001
        return None
    best = None
    for f in feats:
        try:
            d = abs(int(f["properties"].get("SitusHouseNo") or 0) - lo)
        except ValueError:
            continue
        if d <= 40 and (best is None or d < best[0]):
            best = (d, f)
    return best[1] if best else None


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


def pdf_description(html: str) -> str:
    """Some notice pages carry no description, only the notice as a PDF (an NOP or Initial Study).
    Read the PDF's first pages and take its PROJECT DESCRIPTION section."""
    links = [html_mod.unescape(u) for u in re.findall(r"""href=["']([^"']*(?:odocument|\.pdf)[^"']*)["']""", html, re.I)]
    links = [u for u in dict.fromkeys(links) if not re.search(r"Health_Atlas|Appx|Appendix|Addendum", u, re.I)]
    links.sort(key=lambda u: (not re.search(r"NOP|Notice", u, re.I), not re.search(r"\.pdf", u, re.I)))
    for url in links[:2]:
        try:
            import io
            from pypdf import PdfReader
            req = urllib.request.Request(urllib.parse.urljoin(BASE, url), headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                pdf = PdfReader(io.BytesIO(r.read(25_000_000)))
            text = " ".join((pg.extract_text() or "") for pg in pdf.pages[:6])
        except Exception as e:              # noqa: BLE001
            print(f"  lacity-eir: pdf {url[:90]} failed: {e}", flush=True)
            continue
        m = re.search(r"PROJECT DESCRIPTION\s*[:.]?\s*", text, re.I)
        if m:
            rest = text[m.end():m.end() + 6000]
            stop = re.search(r"\b(?:ANTICIPATED|POTENTIAL(?:LY)? (?:SIGNIFICANT )?ENVIRONMENTAL|ENVIRONMENTAL (?:FACTORS|ISSUES|EFFECTS)|PUBLIC SCOPING|SCOPING MEETING|FILE REVIEW|"
                             r"REQUESTED (?:ENTITLEMENTS|ACTIONS|APPROVALS)|PROJECT LOCATION|EXISTING (?:CONDITIONS|SITE|SETTING)|Anticipated Significant|"
                             r"Potential Environmental|Environmental Factors|Requested Entitlements|Requested Actions|Scoping Meeting|Project Location)\b", rest)
            desc = re.sub(r"\s+", " ", rest[: stop.start() if stop else 1500]).strip()
            if len(desc) > 80:
                return desc[:1500]
        print(f"  lacity-eir: pdf {url[:90]}: no PROJECT DESCRIPTION in {len(text)} chars", flush=True)
    if not links:
        print(f"  lacity-eir: no document links on the page ({len(html)} chars)", flush=True)
    return ""


def _details(rec: dict, docs: dict, stage_key: str, need_nop: bool) -> dict:
    html = get(rec["stage_url"])
    d = parse(page_text(html), rec["title"])
    if not d["description"]:
        d["description"] = pdf_description(html.decode("utf-8", "replace") if isinstance(html, bytes) else html)
    if stage_key != "noticeOfPreparation" and docs.get("noticeOfPreparation") and need_nop:
        nop = parse(page_text(get(docs["noticeOfPreparation"])), rec["title"])
        d["nop_meetings"] = nop["meetings"]
        d["nop_comment_due"] = nop["comment_due"]
        for k in ("description", "location", "plan_areas"):
            d[k] = d.get(k) or nop[k]
    return d


def run(path: Path, budget_s: float = 9 * 60, workers: int = 4) -> list[dict]:
    """The site answers slowly (8-10 s a page), so pages are read a few at a time, newest cases first,
    within a time budget; each run continues where the last stopped."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    t0 = time.time()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    today = date.today().isoformat()
    cat = json.loads(path.read_text()) if path.exists() else {"projects": {}}
    old = cat.get("projects", {})
    rows = json.loads(get(LIST_URL, timeout=40)).get("data", [])
    out, changes, todo = {}, [], []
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
               "stage": stage, "stage_url": docs.get(stage_key) if stage_key else None, "stage_key": stage_key,
               "first_seen": prev.get("first_seen", now)}
        rec.pop("status", None)
        need = (not prev.get("fetched") or prev.get("docs") != docs or (prev.get("comment_due") or "") >= today
                or (prev.get("location") and (not prev.get("parcels_v2") or ((not prev.get("parcel") or prev.get("parcel_match") == "nearest") and not prev.get("parcels_v5"))))
                or (prev.get("location") and not prev.get("parcels_v6"))
                or (prev.get("location") and not prev.get("parcels_v8")
                    and any(c.lower() in (rec["title"] + " " + prev.get("location", "")).lower() for c in COMMUNITY_ZIPS))
                or (prev.get("fetched") and not prev.get("description") and not prev.get("desc_v4"))
                or (any(m.get("date", "") >= today for m in (prev.get("meetings") or []) + (prev.get("nop_meetings") or []))
                    and not prev.get("meet_v1")))
        if need and rec["stage_url"]:
            todo.append(case)
        if not prev:
            changes.append({"change": "new", "id": case, "title": rec["title"], "link": rec.get("stage_url")})
        elif prev.get("stage") != stage:
            changes.append({"change": f"stage {prev.get('stage')} → {stage}", "id": case, "title": rec["title"], "link": rec.get("stage_url")})
        out[case] = rec
    # newest cases first; cases older than 2015 only once everything else is done
    # cases still missing a description first, then newest cases
    todo.sort(key=lambda c: (bool(old.get(c, {}).get("description")), -(case_year(c) or 1990)))

    def save():
        path.write_text(json.dumps({"source": BASE + "/development-services/eir", "checked": now,
                                    "projects": {**old, **out}}, indent=1, ensure_ascii=False) + "\n")

    def work(case):
        rec = out[case]
        d = _details(rec, rec["docs"], rec["stage_key"], need_nop=not old.get(case, {}).get("nop_meetings"))
        rec["desc_v2"] = rec["desc_v3"] = rec["desc_v4"] = rec["meet_v1"] = True
        for mt in (d.get("meetings") or []) + (d.get("nop_meetings") or []):
            if mt.get("address") and not mt.get("online") and mt["date"] >= (date.today().isoformat()):
                mt["coords"] = geocode(mt["address"])
        # "The Project Site is located at 10230 Foo Street…": start at the first street address
        locs = d.get("location") or ""
        if locs and not re.match(r"\s*\d", locs):
            m = re.search(rf"\b\d{{2,5}}(?:\s*[-–]\s*\d+)?\s+(?:{DIRS}\s+)?[A-Z0-9][\w.']*(?:\s+[A-Z][\w.']*)*\s+{SUFFIX}", locs)
            if m:
                d["location"] = locs[m.start():]
                d["location_text"] = locs
        addr = first_address(d.get("location") or "")
        loc = {}
        if addr and (rec.get("address") != addr or not rec.get("parcels_v2") or ((not rec.get("parcel") or rec.get("parcel_match") == "nearest") and not rec.get("parcels_v5")) or not rec.get("parcels_v6")
                     or (not rec.get("parcels_v8") and any(c.lower() in (rec["title"] + " " + (d.get("location") or "")).lower() for c in COMMUNITY_ZIPS))):
            loc["address"] = addr
            zipm = re.findall(r"\b(9\d{4})\b", d.get("location") or "")
            found = parcels_for(parse_addresses(d.get("location") or ""), zipm[-1] if zipm else None,
                                " ".join([rec.get("title") or "", d.get("location") or "", (d.get("description") or "")[:800]]))
            if found:
                polys = []
                for f in found:
                    g = f["geometry"]
                    polys += [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
                xs = [c[0] for poly in polys for c in poly[0]]; ys = [c[1] for poly in polys for c in poly[0]]
                loc.update({"parcel": {"type": "MultiPolygon", "coordinates": polys},
                            "parcel_ains": [f["properties"].get("AIN") for f in found],
                            "point": [round(sum(xs) / len(xs), 6), round(sum(ys) / len(ys), 6)]})
                loc["parcel_match"] = "exact"
            else:
                hint = " ".join([rec.get("title") or "", d.get("location") or ""])
                comm = next((c for c in COMMUNITY_ZIPS if c.lower() in hint.lower()), None)
                pt = (geocode(re.sub(r"Los Angeles", comm, addr, count=1) if "Los Angeles" in addr else f"{addr}, {comm}, CA")
                      if comm else None) or geocode(addr)
                loc.update({"point": list(pt) if pt else None, "parcel": None})
                addrs = parse_addresses(d.get("location") or "")
                if pt and addrs:
                    f = nearest_parcel(pt, addrs[0][0], addrs[0][2])
                    if f:
                        g = f["geometry"]
                        loc.update({"parcel": g if g["type"] == "MultiPolygon" else {"type": "MultiPolygon", "coordinates": [g["coordinates"]]},
                                    "parcel_ains": [f["properties"].get("AIN")], "parcel_match": "nearest"})
            loc["parcels_v2"] = True
            loc["parcels_v5"] = True
            loc["parcels_v6"] = True
            loc["parcels_v7"] = True
            loc["parcels_v8"] = True
        return case, d, loc

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = iter(todo)
        futs = {}
        for _ in range(workers):
            c = next(pending, None)
            if c:
                futs[pool.submit(work, c)] = c
        while futs:
            for f in as_completed(list(futs)):
                case = futs.pop(f)
                try:
                    _, d, loc = f.result()
                    out[case].update(d); out[case].update(loc)
                    out[case]["fetched"] = now
                    out[case].pop("error", None)
                except Exception as exc:     # noqa: BLE001
                    out[case]["error"] = str(exc)[:200]
                out[case]["topic"] = topic_of(out[case]["title"], out[case].get("description") or "")
                done += 1
                if done % 20 == 0:
                    save()
                    print(f"  lacity-eir: {done}/{len(todo)} read, {time.time() - t0:.0f}s", flush=True)
                if time.time() - t0 < budget_s:
                    c = next(pending, None)
                    if c:
                        futs[pool.submit(work, c)] = c
                break
    for case, prev in old.items():
        if case not in out:
            out[case] = {**prev, "status": "removed_from_site"}
    save()
    print(f"lacity-eir: {len(rows)} listed, {done} of {len(todo)} to read done, {len(changes)} new/changed, {time.time() - t0:.0f}s")
    return changes
