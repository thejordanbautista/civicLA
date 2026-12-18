"""LA Metro's public events (community meetings, listening sessions, webinars).

metro.net lists its events through a WordPress Eventbrite widget whose JSON feed is public:
  https://www.metro.net/wp-json/widget-for-eventbrite-api/v1/eb_events
Each event's Eventbrite page carries schema.org JSON-LD with the venue's name, street address and
coordinates, which become the meeting pins on the map. Where a page gives an address but no
coordinates, the Census geocoder places it. Online events get no pin.

Writes data/catalog/metro-events.json. Matching events to projects happens in build.py.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

FEED = "https://www.metro.net/wp-json/widget-for-eventbrite-api/v1/eb_events"
CENSUS = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
UA = "Mozilla/5.0 (compatible; coplanla/1.0; +https://github.com/thejordanbautista/civicLA)"


def get(url: str, timeout: int = 40) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def json_ld(page: str) -> list[dict]:
    out = []
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            d = json.loads(html.unescape(m.group(1).strip()))
        except ValueError:
            continue
        out += d if isinstance(d, list) else [d]
    return out


def geocode(addr: str):
    q = urllib.parse.urlencode({"address": addr, "benchmark": "Public_AR_Current", "format": "json"})
    try:
        hits = json.loads(get(f"{CENSUS}?{q}")).get("result", {}).get("addressMatches", [])
    except Exception:                       # noqa: BLE001
        return None
    return [round(hits[0]["coordinates"]["x"], 6), round(hits[0]["coordinates"]["y"], 6)] if hits else None


def details(url: str) -> dict:
    """Venue, address, coordinates and description from the Eventbrite page's JSON-LD."""
    page = get(url).decode("utf-8", "replace")
    for d in json_ld(page):
        if "Event" not in str(d.get("@type", "")):
            continue
        loc = d.get("location") or {}
        loc = loc[0] if isinstance(loc, list) else loc
        online = "Online" in str(d.get("eventAttendanceMode", "")) or loc.get("@type") == "VirtualLocation"
        a = loc.get("address") or {}
        address = ", ".join(x for x in [a.get("streetAddress"), a.get("addressLocality"), a.get("addressRegion"),
                                        a.get("postalCode")] if x) if isinstance(a, dict) else str(a)
        geo = loc.get("geo") or {}
        coords = None
        try:
            coords = [round(float(geo["longitude"]), 6), round(float(geo["latitude"]), 6)]
        except (KeyError, TypeError, ValueError):
            coords = geocode(address) if address and not online else None
        return {"online": online, "venue": "Online" if online else (loc.get("name") or "").strip(),
                "address": "" if online else address, "coords": None if online else coords,
                "description": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", d.get("description") or ""))).strip()[:1500],
                "start": d.get("startDate"), "end": d.get("endDate")}
    return {}


def run(path: Path) -> list[dict]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    old = json.loads(path.read_text())["events"] if path.exists() else {}
    feed = json.loads(get(FEED))
    out = {}
    for e in feed:
        eid = str(e.get("eb_id") or e.get("_id"))
        url = (e.get("eb_url") or e.get("url") or "").replace("\\/", "/")
        rec = {"id": eid, "title": html.unescape(e.get("title") or "").strip(), "url": url,
               "excerpt": html.unescape(e.get("excerpt") or "").strip(),
               "start": e.get("start"), "end": e.get("end"), "first_seen": (old.get(eid) or {}).get("first_seen", now)}
        prev = old.get(eid) or {}
        if prev.get("details") and prev.get("start") == rec["start"]:
            rec["details"] = prev["details"]
        else:
            try:
                rec["details"] = details(url)
            except Exception as exc:        # noqa: BLE001
                rec["details"] = {}
                rec["error"] = str(exc)[:200]
            time.sleep(0.5)
        out[eid] = rec
    path.write_text(json.dumps({"source": FEED, "checked": now, "events": out}, indent=1, ensure_ascii=False) + "\n")
    pinned = sum(1 for r in out.values() if (r.get("details") or {}).get("coords"))
    print(f"metro-events: {len(out)} events, {pinned} with a mapped venue, "
          f"{sum(1 for r in out.values() if r.get('error'))} pages unreadable")
    return []
