"""LA City Council and its committees, from the City Clerk's PrimeGov portal (public JSON, no key).

  https://lacity.primegov.com/api/v2/PublicPortal/ListUpcomingMeetings
  https://lacity.primegov.com/api/v2/PublicPortal/ListArchivedMeetings?year=<year>
  https://lacity.primegov.com/Portal/Meeting?meetingTemplateId=<id>      the HTML agenda

Each agenda item carries a council file number, the council district, the item text and, for land-use items,
the City Planning case numbers (CPC-…, ENV-…). Those numbers and the addresses in the text link items to
projects in build.py. Only committees that take up projects people track here are kept.

Writes data/catalog/lacity-council.json.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .lacity_hearings import CASE
from .lacity_eir import ADDR

API = "https://lacity.primegov.com/api/v2/PublicPortal"
PORTAL = "https://lacity.primegov.com/Portal/Meeting?meetingTemplateId="
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"
KEEP = re.compile(r"^(City Council Meeting|Planning and Land Use Management|Transportation Committee|Public Works Committee|"
                  r"Housing and Homelessness|Housing Committee|Energy and Environment|Energy & Environment|"
                  r"Arts, Parks|Ad Hoc Committee on the 2028 Olympic|Economic Development)", re.I)
CITY_HALL = {"venue": "City Hall, John Ferraro Council Chamber (Room 340)", "address": "200 N Spring St, Los Angeles, CA 90012",
             "coords": [-118.24296, 34.05372]}


def get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,text/html"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def agenda_text(template_id: int) -> str:
    raw = get(PORTAL + str(template_id)).decode("utf-8", "replace")
    raw = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", raw)
    raw = re.sub(r"<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", raw, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    return re.sub(r"[ \t\u00a0]+", " ", text)


ITEM = re.compile(r"\(\s*(\d{1,3})\s*\)\s*\n?\s*(\d{2}-\d{4}(?:-S\d+)?)\s*\n?\s*((?:CDs?\s*[\d, and]+)|Council District[s]? [\d, and]+)?", re.I)


def items_of(text: str) -> list[dict]:
    out = []
    marks = list(ITEM.finditer(text))
    for i, m in enumerate(marks):
        body = text[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        body = re.split(r"Fiscal Impact Statement|Community Impact Statement|\bShare\s*\n\s*Post\b", body)[0]
        body = re.sub(r"\s+", " ", body).strip()
        if not body:
            continue
        out.append({
            "number": int(m.group(1)), "council_file": m.group(2),
            "district": re.sub(r"\s+", " ", m.group(3)).strip() if m.group(3) else None,
            "text": body[:1500], "cases": sorted(set(CASE.findall(body))),
            "addresses": sorted(set(a.strip() for a in re.findall(ADDR, body)))[:8],
            "file_url": f"https://cityclerk.lacity.org/lacityclerkconnect/index.cfm?fa=ccfi.viewrecord&cfnumber={m.group(2)}",
        })
    return out


def locate_items(items: list[dict], prev_items: list[dict], t0: float, budget_s: int) -> None:
    """Find the parcel for land-use items (a planning case and a street address), so they can go on the map."""
    from .lacity_hearings import locate
    before = {i.get("addresses", [""])[0]: i.get("located") for i in prev_items if i.get("located") and i.get("addresses")}
    for it in items:
        if not (it.get("addresses") and any(not c.startswith("ENV") for c in it.get("cases") or [])):
            continue
        a = it["addresses"][0]
        if before.get(a):
            it["located"] = before[a]
        elif time.time() - t0 < budget_s:
            try:
                it["located"] = locate(a, a) or None
            except Exception:                  # noqa: BLE001
                it["located"] = None


def run(path: Path, budget_s: int = 5 * 60) -> list[dict]:
    t0 = time.time()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    today = date.today()
    keep_from = (today - timedelta(days=14)).isoformat()
    old = (json.loads(path.read_text()) if path.exists() else {}).get("meetings", {})
    rows = json.loads(get(f"{API}/ListUpcomingMeetings"))
    for y in sorted({today.year, (today - timedelta(days=14)).year}):
        try:
            rows += json.loads(get(f"{API}/ListArchivedMeetings?year={y}"))
        except Exception as exc:            # noqa: BLE001
            print(f"lacity-council: archive {y} failed: {exc}")
    out = {}
    for m in rows:
        title = (m.get("title") or "").strip()
        d = (m.get("dateTime") or "")[:10]
        if not d or d < keep_from or " - SAP" in title or "SAP" == title[-3:]:
            continue
        cancelled = title.upper().startswith("CANCELLED") or any("Cancellation" in (doc.get("templateName") or "")
                                                                   for doc in m.get("documentList") or [])
        base = re.sub(r"^(CANCELLED|SPECIAL)\s*-\s*", "", title, flags=re.I).strip()
        if not KEEP.search(base):
            continue
        mid = str(m.get("id"))
        doc = next((x for x in m.get("documentList") or [] if x.get("templateName") == "HTML Agenda"), None)
        rec = {"id": mid, "body": base, "special": title.upper().startswith("SPECIAL"), "date": d,
               "start": m.get("dateTime"), "cancelled": cancelled, "location": (m.get("location") or "").strip() or None,
               "agenda_url": PORTAL + str(doc["templateId"]) if doc else None,
               "comment_url": "https://lacouncilcomment.com", "first_seen": (old.get(mid) or {}).get("first_seen", now)}
        prev = old.get(mid) or {}
        if prev.get("agenda_url") == rec["agenda_url"] and "items" in prev and d < today.isoformat():
            rec["items"] = prev["items"]    # a past agenda doesn't change
        elif doc and not cancelled and time.time() - t0 < budget_s:
            try:
                text = agenda_text(doc["templateId"])
                rec["items"] = items_of(text)
                locate_items(rec["items"], prev.get("items") or [], t0, budget_s)
                if "200 NORTH SPRING" in text.upper() or "COUNCIL CHAMBER" in text.upper():
                    rec.update(CITY_HALL)
                rec["online_comment"] = "LACouncilComment.com" in text
            except Exception as exc:        # noqa: BLE001
                rec["items"] = prev.get("items", [])
                rec["error"] = str(exc)[:160]
        else:
            rec["items"] = prev.get("items", [])
        out[mid] = rec
    path.write_text(json.dumps({"source": API, "checked": now, "meetings": out}, indent=1, ensure_ascii=False) + "\n")
    up = [m for m in out.values() if m["date"] >= today.isoformat()]
    print(f"lacity-council: {len(out)} meetings kept ({len(up)} upcoming), "
          f"{sum(len(m.get('items') or []) for m in out.values())} agenda items, "
          f"{sum(1 for m in out.values() for i in m.get('items') or [] if i['cases'])} with planning case numbers")
    return list(out.values())
