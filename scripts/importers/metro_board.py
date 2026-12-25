"""LA Metro Board and committee meetings, from Metro's own board site.

  https://boardagendas.metro.net/events/?show=future     upcoming meetings
  https://boardagendas.metro.net/event/<slug>/            one meeting: schema.org Event data, and once the agenda
                                                          is posted, a table of items (number, board report file
                                                          number, text, link to the board report)

Metro's Legistar Web API needs a token, and its Legistar pages turn away automated requests; this site is
Metro's public mirror of the same agendas. build.py links items to Metro projects by name.

Writes data/catalog/metro-board.json in the same shape as legistar-site.json.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = "https://boardagendas.metro.net"
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"
LA = ZoneInfo("America/Los_Angeles")


def get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


CANCELLED: set[str] = set()


def event_links(page: str) -> list[str]:
    """Links to each upcoming meeting; the list marks cancelled meetings next to the link."""
    seen, out = set(), []
    for m in re.finditer(r'href="(/event/[^"#?]+/)"[^>]*>([\s\S]{0,1500}?)</a>', page):
        href = m.group(1)
        if re.search(r"label-stale\">\s*Cancel|<del>", m.group(2)) or re.search(r"\bCancel", plain(m.group(2)), re.I):
            CANCELLED.add(BASE + href)
        if href not in seen:
            seen.add(href)
            out.append(BASE + href)
    return out


def plain(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def parse_event(page: str, url: str) -> dict | None:
    m = re.search(r'"@type":\s*"Event"[\s\S]*?"name":\s*"([^"]+)"[\s\S]*?"startDate":\s*"([^"]+)"', page)
    if not m:
        return None
    start = datetime.fromisoformat(m.group(2)).astimezone(LA)
    loc = re.search(r'"@type":\s*"Place"[\s\S]*?"name":\s*"([^"]+)"', page)
    title = re.search(r"<h1[^>]*>([\s\S]*?)</h1>", page)
    body = plain(title.group(1)) if title else m.group(1)
    items = []
    for row in re.findall(r"<tr>([\s\S]*?)</tr>", page):
        rep = re.search(r"href='(/board-report/[^']+/)'|href=\"(/board-report/[^\"]+/)\"", row)
        cells = re.findall(r"<td[^>]*>([\s\S]*?)</td>", row)
        if not rep or len(cells) < 2:
            continue
        num = plain(cells[0]).strip(" .")
        text = re.sub(r"<span class='label[^>]*>[\s\S]*?</span>", "", cells[1])
        text = plain(text)
        fm = re.match(r"(\d{4}-\d{4})\s+(.*)", text)
        items.append({"number": num, "file": fm.group(1) if fm else "", "title": (fm.group(2) if fm else text)[:1500],
                      "url": BASE + (rep.group(1) or rep.group(2))})
    return {"id": url.rstrip("/").rsplit("/", 1)[-1], "body": body, "date": start.date().isoformat(),
            "time": start.strftime("%-I:%M %p"), "location": re.sub(r"\s+", " ", html.unescape(loc.group(1))).strip() if loc else "",
            "cancelled": url in CANCELLED or bool(re.search(r"\bCancel", body + " " + (title.group(0) if title else ""), re.I)),
            "detail_url": url, "agenda_url": url if items else None, "items": items,
            "site": "boardagendas.metro.net", "agency": "LA Metro"}


def run(path: Path, budget_s: int = 150) -> list[dict]:
    t0 = time.time()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    prev = (json.loads(path.read_text()) if path.exists() else {}).get("meetings", {})
    out, notes = {}, []
    try:
        links = event_links(get(BASE + "/events/?show=future"))
    except Exception as exc:                                   # noqa: BLE001
        notes.append(f"events page failed: {exc}")
        links = []
    for url in links:
        if time.time() - t0 > budget_s:
            break
        try:
            ev = parse_event(get(url), url)
        except Exception as exc:                               # noqa: BLE001
            notes.append(f"{url} failed: {exc}")
            continue
        if not ev or ev["date"] < (date.today() - timedelta(days=1)).isoformat():
            continue
        key = f"boardagendas.metro.net:{ev['id']}"
        ev["first_seen"] = prev.get(key, {}).get("first_seen", now)
        out[key] = ev
    if not out and prev:                                       # keep what we had if the site was down
        out = {k: v for k, v in prev.items() if v["date"] >= date.today().isoformat()}
    path.write_text(json.dumps({"source": BASE + "/events/", "checked": now, "notes": notes, "meetings": out}, indent=1, ensure_ascii=False))
    print(f"metro-board: {len(out)} upcoming meetings, {sum(1 for m in out.values() if m['items'])} with agendas, "
          f"{sum(len(m['items']) for m in out.values())} items" + (f"; {'; '.join(notes[:3])}" if notes else ""))
    return list(out.values())
