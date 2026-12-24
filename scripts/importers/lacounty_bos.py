"""LA County Board of Supervisors meetings.

Two official sources:
  * the Board's agenda page, https://bos.lacounty.gov/board-meeting-agendas/ , which links each meeting's
    HTML agenda (posted about a week ahead) — read for the time, the room and every numbered item;
  * the Board's yearly meeting calendar PDF, read once into data/sources/bos-calendar.json (which days are
    regular meetings, public-hearing meetings or cancelled). Meetings further out than the posted agendas
    come from there, marked "agenda not posted yet". If the agenda page links a different calendar file,
    the run says so, so the snapshot gets re-read.

Items keep their County file number (26-7296), their section (PUBLIC WORKS, SET MATTERS…) and the Public
Works project IDs they name (RDC0016684), which link them to Public Works projects in build.py.

Writes data/catalog/lacounty-bos.json.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

PAGE = "https://bos.lacounty.gov/board-meeting-agendas/"
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"
ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "data" / "sources" / "bos-calendar.json"
HALL = {"venue": "Board Hearing Room 381B, Kenneth Hahn Hall of Administration", "address": "500 W Temple St, Los Angeles, CA 90012"}
PW_ID = re.compile(r"\b[A-Z]{3,4}\d{6,7}\b")
PARSER_V = 2
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


def get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def agenda_links(page_html: str) -> list[dict]:
    """[{date, url, supplemental}] for the English HTML agendas linked on the agenda page."""
    out, seen = [], set()
    for href in re.findall(r'href="([^"]+\.html)"', page_html):
        href = html.unescape(href)
        name = urllib.parse.unquote(href.rsplit("/", 1)[-1])
        m = re.match(r"(\d{2})(\d{2})(\d{2})_(Supplemental )?Agenda", name)
        if not m or "lang=" in href or href in seen:
            continue
        seen.add(href)
        mm, dd, yy = m.group(1), m.group(2), m.group(3)
        out.append({"date": f"20{yy}-{mm}-{dd}", "url": href, "supplemental": bool(m.group(4))})
    return out


def calendar_file(page_html: str) -> str | None:
    m = re.search(r'href="([^"]*BoardMeetingCalendar[^"]*\.pdf)"', page_html)
    return urllib.parse.unquote(m.group(1).rsplit("/", 1)[-1]) if m else None


def rows_of(agenda_html: str) -> list[str]:
    """The agenda HTML is a PDF turned into rows of <div class="agenda-row">: one text line each."""
    # a row can hold several cells (the item number, then its title), so split at row starts
    rows = [re.sub(r'^[^>]*>', "", r, count=1) for r in agenda_html.split('<div class="agenda-row')[1:]]
    if not rows:     # fall back to plain lines if the markup changes
        rows = re.split(r"<br\s*/?>|</p>|</div>", agenda_html)
    clean = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", r))).strip() for r in rows]
    return [c for c in clean if c]


SECTION = re.compile(r"^([A-Z][A-Z ,&'’\-/]{3,60}?)\s{0,8}(\d{1,3}\s*-\s*\d{1,3}|\d{1,3})$")
BODY_START = re.compile(r"^(Recommendation|Hearing (?:to|on Project)|Verbal|Attachments|Advance Planning|Case Nos?\.|Report|Request|Adopt|Approve|"
                        r"Authorize|Documents on file|Supervisor )")
ITEM_START = re.compile(r"^(\d{1,3})\.\s*(\S.*)$")
FILE_NO = re.compile(r"\((\d{2}-\d{3,5})\)")


def parse_agenda(rows: list[str]) -> dict:
    head = " ".join(rows[:12])
    out = {"time": None, "items": [], "cancelled": bool(re.search(r"\bCANCEL", head))}
    m = re.search(rf"(?:{MONTHS.upper()})\s+\d{{1,2}},\s+\d{{4}},\s+(\d{{1,2}}:\d{{2}}\s*[AP]\.M\.)", head)
    if m:
        out["time"] = m.group(1).lower()
    if re.search(r"PUBLIC HEARING", head):
        out["kind"] = "public_hearing"
    section, dept, cur = None, None, None
    for k, r in enumerate(rows):
        s = SECTION.match(r)
        if s and not ITEM_START.match(r):
            section, dept = s.group(1).strip().title(), None
            continue
        rm = re.match(r"^[IVX]{1,5}\.\s*([A-Za-z][A-Za-z ,&'’\-/]+?)(?:\s+\d{1,3}(?:\s*-\s*\d{1,3})?)?$", r)   # "III. Public Hearing 42 - 43"
        if rm:
            section, dept = rm.group(1).strip().title(), None
            continue
        nxt = rows[k + 1] if k + 1 < len(rows) else ""
        if (ITEM_START.match(nxt) and not ITEM_START.match(r) and len(r.split()) <= 6 and not r.endswith((".", ")", ":"))
                and r[:1].isupper() and not BODY_START.match(r) and not re.match(r"(Public Comment|Attachments|Department Statement)", r)):
            dept = r
            if cur:
                out["items"].append(cur)
                cur = None
            continue
        m = ITEM_START.match(r)
        if m and (cur is None or int(m.group(1)) == cur["n"] + 1 or int(m.group(1)) <= 3 or FILE_NO.search(cur["text"])):
            if cur:
                out["items"].append(cur)
            cur = {"n": int(m.group(1)), "text": m.group(2), "title": m.group(2), "section": section, "department": dept, "open": True}
        elif cur is not None:
            if cur["open"] and len(cur["title"]) < 200 and not BODY_START.match(r):
                cur["title"] += " " + r
            else:
                cur["open"] = False
            cur["text"] += " " + r
    if cur:
        out["items"].append(cur)
    items = []
    for it in out["items"]:
        text = re.sub(r"\s+", " ", it["text"]).strip()
        f = FILE_NO.search(text)
        text = text[:f.end()] if f else text[:1200]
        title = FILE_NO.sub("", re.sub(r"\s+", " ", it["title"])).strip(" .")
        items.append({"number": str(it["n"]), "section": it["section"], "department": it.get("department"), "file": f.group(1) if f else None, "title": title,
                      "county_planning": sorted(set(re.findall(r"\b(?:PRJ\d{4}-\d{6}|RPPL\d{10})\b", text))),
                      "text": FILE_NO.sub("", text).strip(" ."), "pw_ids": sorted(set(PW_ID.findall(text))),
                      "supervisorial_districts": sorted(set(re.findall(r"\((\d)\)", text)))})
    out["items"] = items
    return out


def run(path: Path, budget_s: int = 240) -> list[dict]:
    t0 = time.time()
    prev = json.loads(path.read_text()).get("meetings", {}) if path.exists() else {}
    today = date.today()
    keep_from = (today - timedelta(days=14)).isoformat()
    snap = json.loads(SNAPSHOT.read_text()) if SNAPSHOT.exists() else {"dates": []}
    out: dict[str, dict] = {}
    notes = []

    for d in snap["dates"]:
        if d["date"] < keep_from or d["date"] > (today + timedelta(days=200)).isoformat():
            continue
        out[d["date"]] = {"id": d["date"], "date": d["date"], "body": "Board of Supervisors",
                          "kind": d["kind"], "time_listed": snap.get("time"), **HALL,
                          "cancelled": d["kind"] == "cancelled", "agenda_url": None, "items": [],
                          "source_url": snap.get("url"), "from": "yearly calendar"}

    try:
        page = get(PAGE).decode("utf-8", "replace")
    except Exception as exc:                                   # noqa: BLE001
        notes.append(f"agenda page failed: {exc}")
        page = ""
    cal = calendar_file(page) if page else None
    if cal and snap.get("file") and cal != snap["file"]:
        notes.append(f"the Board's calendar file changed to {cal}: re-read it into data/sources/bos-calendar.json")

    for link in sorted(agenda_links(page), key=lambda x: (x["date"], x["supplemental"])):
        if link["date"] < keep_from or time.time() - t0 > budget_s:
            continue
        rec = out.setdefault(link["date"], {"id": link["date"], "date": link["date"], "body": "Board of Supervisors",
                                            "kind": "regular", **HALL, "cancelled": False, "items": []})
        old = prev.get(link["date"], {})
        try:
            if old.get("agenda_url" if not link["supplemental"] else "supplemental_url") == link["url"] and old.get("items") and old.get("v") == PARSER_V:
                parsed = {"items": [i for i in old["items"] if bool(i.get("supplemental")) == link["supplemental"]],
                          "time": old.get("time_listed"), "cancelled": old.get("cancelled", False)}
            else:
                parsed = parse_agenda(rows_of(get(link["url"]).decode("utf-8", "replace")))
        except Exception as exc:                               # noqa: BLE001
            notes.append(f"{link['date']} agenda failed: {exc}")
            continue
        for i in parsed["items"]:
            i["supplemental"] = link["supplemental"]
        if link["supplemental"]:
            rec["supplemental_url"] = link["url"]
            rec["items"] = [i for i in rec["items"] if not i.get("supplemental")] + parsed["items"]
        else:
            rec.update({"v": PARSER_V, "agenda_url": link["url"], "source_url": link["url"], "from": "posted agenda",
                        "time_listed": parsed.get("time") or rec.get("time_listed"),
                        "cancelled": parsed.get("cancelled", False) or rec.get("cancelled", False)})
            if parsed.get("kind"):
                rec["kind"] = parsed["kind"]
            rec["items"] = parsed["items"] + [i for i in rec["items"] if i.get("supplemental")]

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for k, rec in out.items():
        rec["first_seen"] = prev.get(k, {}).get("first_seen", now)
    path.write_text(json.dumps({"source": PAGE, "checked": now, "notes": notes, "meetings": out}, indent=1, ensure_ascii=False))
    up = [m for m in out.values() if m["date"] >= today.isoformat() and not m["cancelled"]]
    print(f"lacounty-bos: {len(up)} upcoming meetings, {sum(1 for m in out.values() if m.get('agenda_url'))} agendas read, "
          f"{sum(len(m['items']) for m in out.values())} items, "
          f"{sum(1 for m in out.values() for i in m['items'] if i['pw_ids'])} naming a Public Works project"
          + (f"; {'; '.join(notes)}" if notes else ""))
    return list(out.values())
