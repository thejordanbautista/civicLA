"""LA City Planning public hearings and commission meetings.

City Planning's "Commission, Hearings, and Board Meetings" page loads three JSON lists:
  /dcpapi2/meetings/api/all/hearings/<year>     Zoning Administrator, Hearing Officer and commission hearings,
                                                 one row per case: date, type, case number, address, council district,
                                                 hearing-notice PDF, agenda PDF
  /dcpapi2/meetings/api/all/commissions/<year>  City Planning Commission, Area Planning Commissions, Cultural
                                                 Heritage Commission … meetings with agenda PDFs (no case numbers)
  /dcpapi2/meetings/api/all/boards/<year>       HPOZ and design review boards (not used yet)

For each case with a hearing coming up (or in the last two weeks) we keep the city's own fields, read the
hearing notice PDF for the time, the proposed project and the requested actions, and find the property on
the County Assessor's parcel map. Commission agendas are read for the case numbers on them.

Writes data/catalog/lacity-hearings.json.
"""
from __future__ import annotations

import io
import json
import re
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import lacity_eir

BASE = "https://planning.lacity.gov/dcpapi2/meetings"
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"
CASE = re.compile(r"\b(?:CPC|APC[A-Z]*|ZA|DIR|AA|TT|VTT|ENV|CHC|HPOZ|ADM|PAR|DRB)-\d{4}-\d{1,6}(?:-[A-Z0-9]+)*\b")

# What each case-number suffix asks for, in plain words. The first match in PRIORITY names the case.
SUFFIX = {
    "GPA": "general plan change", "ZC": "zone change", "HD": "height limit change", "DB": "extra housing (density bonus)",
    "TOC": "extra housing near transit", "VTT": "subdivision (tract map)", "TT": "subdivision (tract map)",
    "PMLA": "lot split (parcel map)", "CUB": "alcohol sales permit", "CUX": "entertainment permit", "CU": "conditional use permit",
    "CU1": "conditional use permit", "CU2": "conditional use permit", "CU3": "conditional use permit", "ZV": "zoning variance",
    "CDP": "coastal development permit", "SPR": "site plan review", "SPE": "specific plan exception",
    "SPPE": "specific plan exception", "SPP": "specific plan permit", "SPPC": "specific plan compliance",
    "SPPA": "specific plan adjustment", "ADJ": "zoning adjustment", "ZAA": "zoning adjustment", "ZAD": "zoning determination",
    "ZAI": "zoning interpretation", "DRB": "design review", "CDO": "design review", "MEL": "affordable housing review (Mello Act)",
    "HCA": "housing replacement review", "RV": "review of an existing permit", "MSP": "Mulholland Scenic Parkway review",
    "WTF": "wireless facility permit", "ELD": "eldercare facility permit", "F": "fence height exception", "YV": "yard variance",
    "PA": "change to an earlier approval", "PA1": "change to an earlier approval", "PA2": "change to an earlier approval",
    "EIR": "environmental impact report", "MND": "environmental review", "ND": "environmental review", "CE": "environmental exemption",
    "HCM": "historic landmark", "CCMP": "historic preservation review",
}
PRIORITY = ["GPA", "ZC", "HD", "DB", "TOC", "VTT", "TT", "PMLA", "CUB", "CUX", "CU", "CU1", "CU2", "CU3", "ZV", "CDP",
            "SPE", "SPPE", "SPR", "RV", "HCM", "WTF", "ELD", "SPP", "SPPC", "SPPA", "MSP", "ADJ", "ZAA", "YV", "F",
            "ZAD", "ZAI", "DRB", "CDO", "PA", "PA1", "PA2", "MEL", "HCA"]
BODY = {
    "Zoning Administrator (ZA)": "Zoning Administrator", "Zoning Administration": "Zoning Administrator",
    "Hearing Officer (DIR)": "Hearing Officer", "Hearing Officer (APC/CPC)": "Hearing Officer",
    "City Planning Commission (CPC)": "City Planning Commission", "City Planning Commission": "City Planning Commission",
    "Area Planning Commission": "Area Planning Commission", "Cultural Heritage Commission": "Cultural Heritage Commission",
}


def get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,application/pdf,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def entries(kind: str, year: int) -> list[dict]:
    try:
        d = json.loads(get(f"{BASE}/api/all/{kind}/{year}"))
    except Exception as exc:                # noqa: BLE001
        print(f"lacity-hearings: {kind}/{year} failed: {exc}")
        return []
    return d.get("Entries") if isinstance(d, dict) else d or []


def asks(case: str) -> list[str]:
    parts = case.split("-")[3:]
    seen, out = set(), []
    for p in sorted(parts, key=lambda s: PRIORITY.index(s) if s in PRIORITY else 99):
        w = SUFFIX.get(p)
        if w and w not in seen:
            seen.add(w)
            out.append(w)
    return out


def pdf_text(url: str, pages: int = 4) -> str:
    from pypdf import PdfReader
    pdf = PdfReader(io.BytesIO(get(url, timeout=90)))
    return re.sub(r"\s+", " ", " ".join((pg.extract_text() or "") for pg in pdf.pages[:pages]))


NOTICE_V = 3          # bump to re-read every notice


def parse_notice(text: str) -> dict:
    """What a hearing notice adds: time, the proposed project, the requested actions, the plan area.
    The notices repeat a header in several languages, so each field is searched for, not read in order."""
    out = {}
    # the time that follows the hearing date (not office hours elsewhere on the page)
    m = re.search(r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}"
                  r"\W{0,12}(?:[A-Za-z]+\W+){0,6}?(\d{1,2}(?::\d{2})?\s*(?:a\.?\s?m\.?|p\.?\s?m\.?))", text, re.I)
    if m:
        out["time"] = m.group(1)
    # The notices draw their labels ("Proposed Project", "Requested Actions") in a font whose text layer is
    # scrambled, so labels can't be searched for. The values are plain text: read them by shape instead.
    m = re.search(r"\d{1,2}:\d{2}\s*[ap]\.?\s?m\.?\s+([A-Z][^\n]{10,300}?\.)\s+\d{2,5}\s+[A-Z0-9]", text)
    if m and not re.search(r"https?:|\(\s?\d{3}\)", m.group(1)):
        out["short"] = m.group(1).strip()
    segs = [x.strip() for x in re.split(r"[^\x20-\x7e]+|\s{3,}", text) if len(x.strip()) > 80]
    best = ""
    for seg in segs:
        if re.search(r"will consider|[Pp]ursuant to|Accommodations|receiving this notice|interested parties|reasonable accommodation", seg):
            continue
        body = seg
        for z in re.finditer(r"\b9\d{4}\b\)?,?\s+", seg):     # drop the address the description is prefixed with
            rest = seg[z.end():]
            if re.match(r"[A-Z][a-z]+(?:\s+\S+){8}", rest):
                body = rest
        # the hearing's own date and time often lead into the description: start after them
        dt = list(re.finditer(r"\b\d{4}\s+\d{1,2}(?::\d{2})?\s*[ap]\.?\s?m\.?\s+", body))
        if dt:
            body = body[dt[-1].end():]
        if re.search(r"https?:|zoom\.us", body) or re.match(r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b", body):
            continue
        words = re.findall(r"[A-Za-z]+", body)
        lower = sum(1 for w in words if w.islower())
        if len(words) >= 15 and lower / len(words) > 0.5 and body.count(". ") + body.endswith(".") >= 1 and len(body) > len(best):
            best = body
    if best:
        out["project"] = best.rstrip(" .") + "."
    m = re.search(r"will consider:?\s*(.{20,2000}?)(?=\s{2,}|\s(?:[A-Z]{2,5}-\d{4}-|N/A\b)|$)", text, re.S)
    if m:
        out["requested"] = re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"(?:Community Plan|Plan Area)\s*:?\s*([A-Z][A-Za-z .'/-]{3,60}?)(?=\s+(?:Staff|Council|Zone|Land Use|Applicant|Hearing|$))", text)
    if m:
        out["plan_area"] = m.group(1).strip()
    if re.search(r"\bZoom\b|virtual|teleconference|webinar", text, re.I):
        out["online"] = True
        z = re.search(r"https?://\S*zoom\.us/\S+", text)
        if z:
            out["online_link"] = z.group(0).rstrip(".,)")
    return out


def clean_address(a: str) -> str:
    a = re.sub(r"\s+", " ", (a or "").replace("\r", " ").replace("\n", " ")).strip(" ;,")
    return re.sub(r",?\s*Los Angeles,? CA\s*\d*$", "", a)


def mdY(s: str) -> str | None:
    try:
        return datetime.strptime(s.strip(), "%m/%d/%Y").date().isoformat()
    except (ValueError, AttributeError):
        return None


def locate(addr: str, hint: str) -> dict:
    """Parcels for the address (City of LA Assessor records), else a Census geocode."""
    out = {}
    try:
        found = lacity_eir.parcels_for(lacity_eir.parse_addresses(addr), None, hint)
        if found:
            out["parcel"] = {"type": "MultiPolygon", "coordinates": [
                c for f in found for c in (f["geometry"]["coordinates"] if f["geometry"]["type"] == "MultiPolygon" else [f["geometry"]["coordinates"]])]}
            xs = [x for poly in out["parcel"]["coordinates"] for x, _ in poly[0]]
            ys = [y for poly in out["parcel"]["coordinates"] for _, y in poly[0]]
            out["point"] = [round(sum(xs) / len(xs), 6), round(sum(ys) / len(ys), 6)]
            out["located_by"] = "parcel"
    except Exception as exc:                # noqa: BLE001
        print(f"lacity-hearings: parcels for {addr[:40]} failed: {exc}")
    if not out:
        first = re.split(r"[;(]| and ", addr)[0].strip()
        try:
            pt = lacity_eir.geocode(f"{first}, Los Angeles, CA") if first else None
        except Exception:                   # noqa: BLE001
            pt = None
        if pt:
            out = {"point": list(pt), "located_by": "address"}
    return out


def run(path: Path, budget_s: int = 8 * 60) -> list[dict]:
    t0 = time.time()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    today = date.today()
    keep_from = (today - timedelta(days=14)).isoformat()
    old = json.loads(path.read_text()) if path.exists() else {}
    old_cases, old_meet = old.get("cases", {}), old.get("meetings", {})
    years = sorted({today.year, (today + timedelta(days=60)).year})

    rows = [r for y in years for r in entries("hearings", y)]
    agendas = {}                            # (date, body) → agenda link, from the agenda rows that carry no case
    for r in rows:
        d = mdY(r.get("Date"))
        if d and not r.get("CaseNumber") and r.get("AgendaLink"):
            agendas[(d, BODY.get(r.get("Type"), r.get("Type")))] = r["AgendaLink"]

    cases = {}
    for r in rows:
        d, case = mdY(r.get("Date")), (r.get("CaseNumber") or "").strip()
        if not d or not case or d < keep_from:
            continue
        body = BODY.get(r.get("Type"), r.get("Type") or "Hearing")
        hid = f"{case}@{d}"
        prev = old_cases.get(hid) or {}
        rec = {
            "id": hid, "case": case, "date": d, "body": body, "type": r.get("Type"),
            "address": clean_address(r.get("Address")), "council_district": (r.get("CD") or "").strip() or None,
            "note": (r.get("Note") or "").strip() or None, "time_listed": (r.get("Time") or "").strip() or None,
            "notice_url": r.get("HearingLink") or None, "agenda_url": r.get("AgendaLink") or agendas.get((d, body)),
            "extra_docs_url": r.get("AddDocsLink") or None, "asks": asks(case),
            "cancelled": bool(re.search(r"cancel", (r.get("Note") or "") + (r.get("Address") or ""), re.I)),
            "first_seen": prev.get("first_seen", now),
        }
        # the notice and the parcel lookup are slow: reuse yesterday's unless the notice changed
        if prev.get("notice_url") == rec["notice_url"] and (prev.get("notice") or {}).get("v") == NOTICE_V:
            rec["notice"] = prev["notice"]
        elif rec["notice_url"] and time.time() - t0 < budget_s:
            try:
                rec["notice"] = {**parse_notice(pdf_text(rec["notice_url"])), "v": NOTICE_V}
            except Exception as exc:        # noqa: BLE001
                rec["notice"] = {}
                rec["notice_error"] = str(exc)[:160]
        if prev.get("address") == rec["address"] and prev.get("located_by"):
            for k in ("parcel", "point", "located_by"):
                if k in prev:
                    rec[k] = prev[k]
        elif rec["address"] and time.time() - t0 < budget_s:
            rec.update(locate(rec["address"], " ".join([rec["address"], (rec.get("notice") or {}).get("plan_area", "")])))
        cases[hid] = rec

    # commission meetings: date, body, agenda; the case numbers on the agenda link meetings to projects
    meetings = {}
    for r in [r for y in years for r in entries("commissions", y)]:
        d = mdY(r.get("Date"))
        if not d or d < keep_from:
            continue
        body = r.get("Type") or "Commission"
        region = (r.get("APC") or "").strip()
        name = f"{region} {body}".strip() if body == "Area Planning Commission" and region and region != "Citywide" else body
        mid = f"{name}@{d}"
        prev = old_meet.get(mid) or {}
        rec = {"id": mid, "date": d, "body": name, "agenda_url": r.get("AgendaLink") or None,
               "note": (r.get("Note") or "").strip() or None, "time_listed": (r.get("Time") or "").strip() or None,
               "cancelled": bool(re.search(r"cancel", (r.get("Note") or "") + (r.get("Address") or ""), re.I)),
               "first_seen": prev.get("first_seen", now)}
        if prev.get("agenda_url") == rec["agenda_url"] and "agenda" in prev:
            rec["agenda"] = prev["agenda"]
        elif rec["agenda_url"] and not rec["cancelled"] and time.time() - t0 < budget_s:
            try:
                text = pdf_text(rec["agenda_url"], pages=30)
                m = re.search(r"\b(\d{1,2}:\d{2}\s*[ap]\.?\s?m\.?)", text, re.I)
                place = re.search(r"((?:Van Nuys City Hall|City Hall|Marvin Braude|West Los Angeles Municipal|Metro|Board Room|Council Chamber)[^.]{0,120}?\d{5})", text)
                rec["agenda"] = {"cases": sorted(set(CASE.findall(text))), "time": m.group(1) if m else None,
                                 "place": place.group(1).strip() if place else None,
                                 "online": bool(re.search(r"\bZoom\b|teleconference|virtual", text, re.I))}
            except Exception as exc:        # noqa: BLE001
                rec["agenda"] = {}
                rec["agenda_error"] = str(exc)[:160]
        meetings[mid] = rec

    path.write_text(json.dumps({"source": f"{BASE}/api/all/{{hearings,commissions}}/<year>", "checked": now,
                                "cases": cases, "meetings": meetings}, indent=1, ensure_ascii=False) + "\n")
    up = [c for c in cases.values() if c["date"] >= today.isoformat()]
    print(f"lacity-hearings: {len(cases)} case hearings ({len(up)} upcoming), "
          f"{sum(1 for c in cases.values() if (c.get('notice') or {}).get('time'))} with a time from the notice, "
          f"{sum(1 for c in cases.values() if (c.get('notice') or {}).get('project'))} with a project description, "
          f"{sum(1 for c in cases.values() if c.get('located_by'))} located; "
          f"{len(meetings)} commission meetings, {sum(1 for m in meetings.values() if (m.get('agenda') or {}).get('cases'))} with cases read")
    return list(cases.values()) + list(meetings.values())
