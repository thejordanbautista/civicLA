"""Caltrans District 7 public meetings, from its news releases.

District 7 announces open houses, public hearings, scoping meetings and comment periods in news releases:
  https://dot.ca.gov/caltrans-near-me/district-7/district-7-news        (newest first, 10 a page)
Each release that announces a meeting is read for its dates, times, place (or "virtual"), comment deadline
and the highways it names. Closures and other releases are skipped. build.py links a meeting to a Caltrans
project when the route and enough words of the project's name match; otherwise it is an agency meeting.

Writes data/catalog/caltrans-d7.json.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BASE = "https://dot.ca.gov"
LIST = BASE + "/caltrans-near-me/district-7/district-7-news"
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
MON = rf"(?:{MONTHS}|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.?"
DAY = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
MEETING = re.compile(r"\b(public meeting|open house|public hearing|scoping|workshop|information(?:al)? session|drop-in|"
                     r"town hall|community meeting|listening session|webinar|virtual meeting|comment period|public comment)\b", re.I)
SKIP = re.compile(r"\b(closures?|detours?|lane reductions?|snowflake|speed limits?|awards?|grants?|hiring|job fair)\b", re.I)
TIME = r"(?:\d{1,2}(?::\d{2})?\s*(?:a\.?\s?m\.?|p\.?\s?m\.?)|noon)"


def get(url: str, timeout: int = 60) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def listing(page_html: str) -> list[dict]:
    out = []
    for art in re.findall(r'<article class="news-item"[\s\S]*?</article>', page_html):
        a = re.search(r'<a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>', art)
        d = re.search(r'datetime="(\d{4}-\d{2}-\d{2})', art)
        if a and d:
            out.append({"url": html.unescape(a.group(1)) if a.group(1).startswith("http") else BASE + html.unescape(a.group(1)),
                        "title": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", a.group(2)))).strip(),
                        "published": d.group(1)})
    return out


def text_of(page_html: str) -> str:
    m = re.search(r"<main[\s\S]*?</main>", page_html) or re.search(r"<body[\s\S]*?</body>", page_html)
    raw = m.group(0) if m else page_html
    raw = re.sub(r"<(script|style|nav|footer)[\s\S]*?</\1>", " ", raw)
    raw = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</h\d>|</tr>", "\n", raw, flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", raw)).replace("\u00a0", " ")
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def _year(month: str, day: int, published: str) -> int:
    pub = date.fromisoformat(published)
    m = [x[:3].lower() for x in MONTHS.split("|")].index(month[:3].lower()) + 1
    y = pub.year if m >= pub.month - 1 else pub.year + 1          # a January meeting announced in December
    return y


def _iso(month: str, day: str, year: str | None, published: str) -> str:
    m = [x[:3].lower() for x in MONTHS.split("|")].index(month[:3].lower()) + 1
    y = int(year) if year else _year(month, int(day), published)
    return f"{y}-{m:02d}-{int(day):02d}"


def _clock(t: str) -> str:
    if t.strip().lower() == "noon":
        return "12 pm"
    return re.sub(r"\s+", "", t.lower()).replace(".", "").replace("am", " am").replace("pm", " pm")


def meetings_in(text: str, published: str) -> list[dict]:
    """Every dated session in a release: date, start/end time, place line, online or not."""
    out = []
    date_re = rf"(?:{DAY},?\s+)?({MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(20\d\d))?"
    loose = r"\d{1,2}(?::\d{2})?(?:\s*[ap]\.?\s?m\.?)?"
    after = re.compile(date_re + rf"[,\s]*(?:from|at|,|–|-)?\s*({loose})\s*(?:(?:to|until|–|-)\s*({TIME}))?", re.I)
    before = re.compile(rf"(?:at\s+)?({TIME})(?:\s*(?:to|until|–|-)\s*({TIME}))?\s*(?:on\s+)?,?\s*" + date_re, re.I)
    found = []
    for m in after.finditer(text):
        st, en = m.group(4), m.group(5)
        if not re.search(r"[ap]\.?\s?m", st, re.I):
            if not en:
                continue
            st = st + " " + re.search(r"[ap]", en.lower()).group(0) + "m"
        found.append((m.start(), m.end(), m.group(1), m.group(2), m.group(3), st, en))
    for m in before.finditer(text):
        found.append((m.start(), m.end(), m.group(3), m.group(4), m.group(5), m.group(1), m.group(2)))
    for s0, e0, mon, day, year, st, en in sorted(found):
        start = _iso(mon, day, year, published)
        tail = text[e0: e0 + 400]
        head = text[max(0, s0 - 250): s0]
        place = None
        pl = re.search(r"(?:^|\n\s*|\bat\s+(?:the\s+)?)([A-Z][^\n]{3,140}?\b(?:CA|California)\s+9\d{4})", tail)
        if pl:
            place = re.sub(r"^\s*(?:at|in)\s+", "", pl.group(1)).strip(" .,:-")
        online = bool(re.search(r"\b(virtual|zoom|webex|teams|online|webinar)\b", head + tail[:200], re.I)) and not place
        link = re.search(r"https?://\S*(?:zoom\.us|webex\.com|teams\.microsoft)\S*", tail)
        out.append({"date": start, "start_time": _clock(st), "end_time": _clock(en) if en else None,
                    "place": place, "online": online, "online_link": link.group(0).rstrip(".,)") if link else None})
    seen, uniq = set(), []
    for x in out:
        k = (x["date"], x["start_time"])
        if k not in seen:
            seen.add(k)
            uniq.append(x)
    return uniq


def deadline_in(text: str, published: str) -> str | None:
    m = re.search(rf"(?:comments?|feedback|input)[^.\n]{{0,120}}?(?:until|by|through|no later than|deadline(?: is| of)?)\s+"
                  rf"(?:{DAY},?\s+)?({MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(20\d\d))?", text, re.I)
    if not m:
        m = re.search(rf"(?:until|by|through)\s+(?:{DAY},?\s+)?({MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(20\d\d))?\s+to\s+"
                      rf"(?:provide|submit|send|share)\s+(?:a\s+|their\s+|your\s+)?(?:comments?|feedback|input)", text, re.I)
    return _iso(m.group(1), m.group(2), m.group(3), published) if m else None


def routes_in(text: str) -> list[str]:
    r = set()
    for kind, n in re.findall(r"\b(I|Interstate|SR|State Route|US|U\.S\.(?:\s+Highway)?|Highway|Route)[\s-]*(\d{1,3})\b", text):
        r.add(("I-" if kind.startswith("I") else "SR-" if kind in ("SR", "State Route", "Route", "Highway") else "US-") + n)
    if re.search(r"Pacific Coast Highway|\bPCH\b", text):
        r.add("SR-1")
    if re.search(r"Vincent Thomas Bridge", text):
        r.add("SR-47")
    if re.search(r"Arroyo Seco Parkway|Pasadena Freeway", text):
        r.add("SR-110")
    return sorted(r)


PROJECTS = BASE + "/caltrans-near-me/district-7/district-7-projects"


def project_pages(index_html: str) -> list[dict]:
    out, seen = [], set()
    for href, label in re.findall(r'<a[^>]+href="((?:https://dot\.ca\.gov)?(?:/DOT)?/caltrans-near-me/district-7/district-7-projects/[^"#?]+)"[^>]*>([\s\S]*?)</a>', index_html):
        url = href if href.startswith("http") else BASE + href
        url = url.replace("/DOT/", "/")
        if url.rstrip("/") == PROJECTS or url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "title": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", label))).strip()})
    return out


def page_sessions(text: str, today: str) -> list[dict]:
    """Upcoming sessions on a project page: dates near meeting words, in the future."""
    out = []
    for m in MEETING.finditer(text):
        window = text[max(0, m.start() - 400): m.end() + 600]
        for sx in meetings_in(window, today):
            if today <= sx["date"] <= (date.fromisoformat(today) + timedelta(days=150)).isoformat() and sx not in out:
                out.append(sx)
    return out


def run(path: Path, pages: int = 4, budget_s: int = 180) -> list[dict]:
    t0 = time.time()
    prev = json.loads(path.read_text()).get("releases", {}) if path.exists() else {}
    since = (date.today() - timedelta(days=120)).isoformat()
    releases: dict[str, dict] = {}
    notes = []
    for page in range(pages):
        try:
            items = listing(get(LIST + (f"?page={page}" if page else "")))
        except Exception as exc:                               # noqa: BLE001
            notes.append(f"list page {page} failed: {exc}")
            break
        if not items:
            break
        for it in items:
            if it["published"] < since or SKIP.search(it["title"]) and not MEETING.search(it["title"]):
                continue
            key = it["url"].rsplit("/", 1)[-1]
            old = prev.get(key)
            if old and old.get("published") == it["published"]:
                releases[key] = old
                continue
            if time.time() - t0 > budget_s:
                break
            try:
                text = text_of(get(it["url"]))
            except Exception as exc:                           # noqa: BLE001
                notes.append(f"{key} failed: {exc}")
                continue
            if not MEETING.search(it["title"] + " " + text[:3000]):
                continue
            sessions = meetings_in(text, it["published"])
            deadline = deadline_in(text, it["published"])
            if not sessions and not deadline:
                continue
            body = re.split(r"\n\s*###", text)[0]
            lede = next((p.strip() for p in body.split("\n") if len(p.strip()) > 120 and "Caltrans" in p), "")
            releases[key] = {"id": key, "title": it["title"], "url": it["url"], "published": it["published"],
                             "sessions": sessions, "comment_deadline": deadline, "routes": routes_in(it["title"] + " " + body),
                             "summary": re.sub(r"^[A-Z .,'’-]{3,40}\s[–-]\s", "", lede)[:600],
                             "project_url": next(iter(re.findall(r"https?://(?:engage\.dot\.ca\.gov|dot\.ca\.gov/caltrans-near-me/district-7/district-7-projects)[^\s\"<)]+", body)), None)}
        if items and items[-1]["published"] < since:
            break
    # Project pages: some meetings are announced only there. Every page is kept (title, link, routes), so
    # build.py can also link Caltrans projects to their District 7 page.
    projects: dict[str, dict] = {}
    today_s = date.today().isoformat()
    try:
        for pg in project_pages(get(PROJECTS)):
            if time.time() - t0 > budget_s + 120:
                break
            try:
                text = text_of(get(pg["url"]))
            except Exception as exc:                           # noqa: BLE001
                notes.append(f"{pg['url'].rsplit('/', 1)[-1]} failed: {exc}")
                continue
            body = text[:20000]
            lede = next((p.strip() for p in body.split("\n") if len(p.strip()) > 140), "")
            projects[pg["url"].rsplit("/", 1)[-1]] = {"id": pg["url"].rsplit("/", 1)[-1], "title": pg["title"], "url": pg["url"],
                                                       "routes": routes_in(pg["title"] + " " + body[:3000]), "summary": lede[:600],
                                                       "sessions": page_sessions(body, today_s), "comment_deadline": None}
    except Exception as exc:                                   # noqa: BLE001
        notes.append(f"project index failed: {exc}")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    path.write_text(json.dumps({"source": LIST, "checked": now, "notes": notes, "releases": releases, "project_pages": projects},
                               indent=1, ensure_ascii=False))
    today = date.today().isoformat()
    up = [s for r in releases.values() for s in r["sessions"] if s["date"] >= today]
    print(f"caltrans-d7: {len(releases)} meeting releases in the last 120 days, {len(up)} upcoming sessions, "
          f"{sum(1 for r in releases.values() if r['comment_deadline'] and r['comment_deadline'] >= today)} open comment periods; "
          f"{len(projects)} project pages, {sum(len(p['sessions']) for p in projects.values())} upcoming sessions on them"
          + (f"; {'; '.join(notes)}" if notes else ""))
    return list(releases.values())
