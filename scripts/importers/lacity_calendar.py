"""Neighborhood council meetings and City board/commission meetings, from the City of LA's public calendar API.

  https://api.lacity.org/city_calendar?_format=json&display_id=rest_export&start=<date>&eventtype=<type>&items_per_page=300

This is the feed behind lacity.gov's meeting calendars. Each event is one posted agenda from the City's Early
Notification System (ENS): title, start time, and the agenda PDF on ens.lacity.org. Two event types are read:
  * "ENS - Neighborhood Council"  — every neighborhood council board and committee meeting (about 99 councils);
  * "ENS - Meeting - Board"       — City boards and commissions; only the ones that decide projects people
                                    track here are kept (Public Works, Transportation, Recreation and Parks,
                                    Harbor, Water and Power, Airports). City Planning comes from its own feed.
Agenda PDFs of land-use, planning and board meetings are read (cached by URL, within a time budget) for City
Planning case numbers and street addresses, which link the meeting to projects in build.py.

Writes data/catalog/lacity-calendar.json.
"""
from __future__ import annotations

import html
import io
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .lacity_hearings import CASE
from .lacity_eir import ADDR

API = "https://api.lacity.org/city_calendar"
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"
TYPES = {"nc": "ENS - Neighborhood Council", "board": "ENS - Meeting - Board"}
BOARDS = re.compile(r"Board of Public Works|Transportation Commission|Board of Transportation|Recreation and Parks|"
                    r"Harbor Commission|Board of Harbor|Water and Power Commissioners|Board of Airport", re.I)
SKIP_BOARDS = re.compile(r"Planning|Area Commission|Cultural Heritage", re.I)
READ_AGENDA = re.compile(r"Land Use|Planning|PLUM|LUC\b|Zoning|Board Meeting|General Board|Transportation|Public Works|Harbor", re.I)


def get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,application/pdf,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def events(kind: str, start: str) -> list[dict]:
    out, page = [], 0
    while page < 10:
        q = urllib.parse.urlencode({"_format": "json", "display_id": "rest_export", "start": start,
                                    "eventtype": TYPES[kind], "items_per_page": 300, "page": page})
        rows = json.loads(get(f"{API}?{q}"))
        out += rows
        if len(rows) < 300:
            break
        page += 1
    return out


def clean_title(t: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(t or "")).strip()


def council_of(title: str) -> str | None:
    """'CANCELLED Eagle Rock NC Executive Committee Meeting' → 'Eagle Rock'."""
    t = re.sub(r"^(?:CANCEL+ED|CANCELED|POSTPONED|RESCHEDULED|SPECIAL|AMENDED|REVISED)[:\s-]+", "", title, flags=re.I)
    m = re.match(r"(.+?)\s+(?:NC|Neighborhood (?:Development )?Council|Community Council|NDC|CC)\b", t)
    return m.group(1).strip() if m else None


def committee_of(title: str, council: str | None) -> str:
    t = re.sub(r"^(?:CANCEL+ED|CANCELED|POSTPONED|SPECIAL|AMENDED|REVISED)[:\s-]+", "", title, flags=re.I)
    if council:
        t = re.sub(rf"^{re.escape(council)}\s+(?:NC|Neighborhood (?:Development )?Council|Community Council|NDC|CC)\s*", "", t)
    t = re.sub(r"\s*(Meeting|Agenda)\s*$", "", t).strip(" -–")
    return t or "Board"


def agenda_refs(url: str) -> dict:
    from pypdf import PdfReader
    pdf = PdfReader(io.BytesIO(get(url, timeout=60)))
    text = re.sub(r"\s+", " ", " ".join((p.extract_text() or "") for p in pdf.pages[:12]))
    cases = sorted(set(CASE.findall(text)))
    addrs = []
    for m in re.finditer(ADDR, text):
        a = m.group(0).strip(" ,.")
        if a not in addrs and len(addrs) < 25:
            addrs.append(a)
    venue = None
    v = re.search(r"\b(\d{2,5}\s+[NSEW]?\.?\s*[A-Z][A-Za-z0-9 .'-]{2,40}?\s(?:St|Street|Ave|Avenue|Blvd|Boulevard|Dr|Drive|Rd|Road|Way|Pl|Place)\b\.?"
                  r"[^.]{0,40}?(?:Los Angeles|CA|California)[ ,]*\d{5})", text[:2500])
    if v:
        venue = v.group(1).strip()
    return {"cases": cases, "addresses": addrs, "online": bool(re.search(r"zoom\.us|Zoom|webinar|teleconference", text[:4000])),
            "venue": venue, "chars": len(text)}


def run(path: Path, budget_s: int = 360) -> list[dict]:
    t0 = time.time()
    prev = json.loads(path.read_text()).get("meetings", {}) if path.exists() else {}
    start = (date.today() - timedelta(days=7)).isoformat()
    out: dict[str, dict] = {}
    notes, read = [], 0
    for kind in ("nc", "board"):
        try:
            rows = events(kind, start)
        except Exception as exc:                               # noqa: BLE001
            notes.append(f"{kind} feed failed: {exc}")
            continue
        for e in rows:
            title = clean_title(e.get("rawtitle") or e.get("title"))
            if kind == "board" and (not BOARDS.search(title) or SKIP_BOARDS.search(title)):
                continue
            if re.search(r"Candidate Filing|Election Day|Voting (?:Center|Location)|Polling", title, re.I):
                continue
            key = e.get("externalid") or e.get("id")
            council = council_of(title) if kind == "nc" else None
            rec = {"id": key, "kind": kind, "title": title, "start": e.get("start") or e.get("event-full-date-field-start"),
                   "agenda_url": e.get("informationurl") or None, "calendar_url": e.get("url"),
                   "cancelled": bool(re.search(r"\bCANCEL", title, re.I)), "council": council,
                   "body": committee_of(title, council) if kind == "nc" else re.sub(r"\s*[-–].*$", "", title)}
            old = prev.get(key, {})
            if old.get("agenda_url") == rec["agenda_url"] and "refs" in old and "error" not in old["refs"]:
                rec["refs"] = old["refs"]
            elif rec["agenda_url"] and not rec["cancelled"] and READ_AGENDA.search(title) and time.time() - t0 < budget_s:
                try:
                    rec["refs"] = agenda_refs(rec["agenda_url"])
                    read += 1
                except Exception as exc:                       # noqa: BLE001
                    rec["refs"] = {"error": str(exc)[:120]}
            rec["first_seen"] = old.get("first_seen") or datetime.now(timezone.utc).isoformat(timespec="seconds")
            out[key] = rec
    path.write_text(json.dumps({"source": API, "checked": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "notes": notes, "meetings": out}, indent=1, ensure_ascii=False))
    ncs = [m for m in out.values() if m["kind"] == "nc"]
    print(f"lacity-calendar: {len(ncs)} neighborhood council meetings ({len({m['council'] for m in ncs if m['council']})} councils), "
          f"{len(out) - len(ncs)} City board meetings; {read} agendas read this run, "
          f"{sum(1 for m in out.values() if (m.get('refs') or {}).get('cases'))} with planning case numbers"
          + (f"; {'; '.join(notes)}" if notes else ""))
    return list(out.values())
