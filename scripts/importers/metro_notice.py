"""Importer for a Metro news/notice page that lists hearings and listening sessions.

Parses text like:

    San Fernando Valley Listening Session
    Sunday, Jan. 10, 10 a.m. – 1 p.m.
    ONEGeneration Encino Farmers Market, 17400 Victory Boulevard, Van Nuys, Calif. 91406

and a comment deadline like "... will run through Jan. 19, 2027."

Tune the patterns against a SAVED copy of the real page (tests/fixtures/) before
trusting it. The fixture included in this repo is a synthetic sample that copies
the layout of Metro's notice, not the page itself.
"""
from __future__ import annotations

import re
from datetime import datetime

from bs4 import BeautifulSoup

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

DATE_LINE = re.compile(
    r"^(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day,\s+"
    r"(?P<mon>[A-Za-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2})(?:,\s*(?P<year>\d{4}))?,\s+"
    r"(?P<t1>\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?)\s*[–-]\s*(?P<t2>\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?)",
    re.I,
)
DEADLINE = re.compile(
    r"comment period[^.]*?through\s+(?P<mon>[A-Za-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2}),\s*(?P<year>\d{4})",
    re.I,
)
SESSION_TITLE = re.compile(r"(Listening Session|Public Hearing|Community Meeting)\s*$", re.I)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _time(t: str) -> tuple[int, int]:
    t = t.lower().replace(".", "").replace(" ", "")
    ampm = t[-2:]
    hm = t[:-2]
    h, m = (hm.split(":") + ["0"])[:2]
    h, m = int(h), int(m)
    if ampm == "pm" and h != 12:
        h += 12
    if ampm == "am" and h == 12:
        h = 0
    return h, m


def _lines(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text("\n")
    return [ln.strip(" -•\t") for ln in text.splitlines() if ln.strip(" -•\t")]


def parse(html: str, source_url: str, project_id: str) -> dict:
    lines = _lines(html)
    full = " ".join(lines)

    deadline = None
    m = DEADLINE.search(full)
    if m:
        y, mo, d = int(m["year"]), MONTHS[m["mon"][:3].lower()], int(m["day"])
        deadline = {
            "id": f"{project_id}-comment-deadline",
            "kind": "comment_deadline",
            "title": "Public comment period closes",
            "start": f"{y:04d}-{mo:02d}-{d:02d}T23:59:00-08:00",
            "status": "scheduled",
            "source_url": source_url,
        }

    events = []
    for i, line in enumerate(lines):
        dm = DATE_LINE.match(line)
        if not dm:
            continue
        title = next((lines[j] for j in range(i - 1, max(i - 3, -1), -1)
                      if SESSION_TITLE.search(lines[j])), None)
        if not title:
            continue
        mo, d = MONTHS[dm["mon"][:3].lower()], int(dm["day"])
        if dm["year"]:
            y = int(dm["year"])
        elif deadline:  # infer year from the deadline: sessions fall before it
            dy, dmo = int(deadline["start"][:4]), int(deadline["start"][5:7])
            y = dy if mo <= dmo else dy - 1
        else:
            y = datetime.now().year
        h1, m1 = _time(dm["t1"])
        h2, m2 = _time(dm["t2"])
        venue_line = lines[i + 1] if i + 1 < len(lines) else ""
        if re.match(r"(web link|zoom|online|virtual)", venue_line, re.I) or "virtual" in title.lower():
            venue, address = "Online", ""  # join link is on the official notice
        else:
            venue, _, address = venue_line.partition(",")
        events.append({
            "id": f"{project_id}-{_slug(title)}",
            "kind": "hearing" if "hearing" in title.lower() else "listening_session",
            "title": title,
            "start": f"{y:04d}-{mo:02d}-{d:02d}T{h1:02d}:{m1:02d}:00-08:00",
            "end": f"{y:04d}-{mo:02d}-{d:02d}T{h2:02d}:{m2:02d}:00-08:00",
            "venue": venue.strip(),
            "address": address.strip().replace("Calif.", "CA"),
            "status": "scheduled",
            "source_url": source_url,
        })

    if deadline:
        events.append(deadline)
    return {"events": events}
