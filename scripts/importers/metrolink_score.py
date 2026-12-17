"""Metrolink (SCRRA): the SCORE capital program project list, and each project's page.

Source: https://metrolinktrains.com/about/agency/program-delivery-engineering/programs-projects/score/
The page lists every SCORE project with a number, the lead (Metrolink or a member agency, marked *)
and a link when one exists. Metrolink's own project pages are read for a description.
Map shapes come from recipes in data/shapes/metrolink.json (OpenStreetMap rail between stated limits).
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://metrolinktrains.com"
LIST_URL = BASE + "/about/agency/program-delivery-engineering/programs-projects/score/"
UA = "Mozilla/5.0 (compatible; coplanla/1.0; +https://github.com/thejordanbautista/civicLA)"


def get(url: str, timeout: int = 60) -> str:
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as exc:          # noqa: BLE001
            last = exc
            time.sleep(4 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def text_of(fragment: str) -> str:
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", fragment)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>", "\n", s)
    return re.sub(r"[ \t\xa0]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")


def parse_list(page: str) -> list[dict]:
    """The map legend: numbered entries; linked ones are <a href>N Name</a>, the rest plain text ending '+'."""
    i = page.find("Score Project Map")
    body = page[i:] if i >= 0 else page
    j = body.find("</main>")
    body = body[:j] if j > 0 else body
    links = {}
    for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', body, re.S):
        mm = re.match(r"(\d{1,2})\s+(.+)", text_of(m.group(2)))
        if mm:
            href = html.unescape(m.group(1))
            links[int(mm.group(1))] = BASE + href if href.startswith("/") else href
    # Names from the text: a number line, then the name (possibly over two lines) up to the next number.
    lines = [ln.strip() for ln in text_of(body).split("\n") if ln.strip()]
    items, k = {}, 0
    while k < len(lines):
        mm = re.match(r"^(\d{1,2})(?:\s+(.+))?$", lines[k])
        if mm and 1 <= int(mm.group(1)) <= 60:
            num, parts = int(mm.group(1)), [mm.group(2)] if mm.group(2) else []
            k += 1
            while k < len(lines) and not re.match(r"^\d{1,2}(\s|$)", lines[k]) and len(parts) < 3:
                parts.append(lines[k]); k += 1
                if parts[-1].endswith(("+", "*")) or num in links:
                    break
            name = re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()
            name = re.sub(r"\s*\+\s*$", "", name)
            if name and not name.startswith("("):
                items[num] = name
            continue
        k += 1
    out = []
    for num in sorted(items):
        name = items[num]
        led = "member agency" if name.endswith("*") else "Metrolink"
        out.append({"number": num, "name": name.rstrip("* ").strip(), "link": links.get(num), "lead": led})
    return out


def page_summary(url: str) -> str:
    page = get(url)
    m = re.search(r"(?is)<main\b.*?</main>", page)
    t = text_of(m.group(0) if m else page)
    paras = [p.strip() for p in t.split("\n") if len(p.strip()) > 80]
    return " ".join(paras[:2])[:1200]


def run(path: Path) -> list[dict]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    old = json.loads(path.read_text())["projects"] if path.exists() else {}
    items = parse_list(get(LIST_URL))
    out, changes = {}, []
    for it in items:
        pid = f"metrolink-{slug(it['name'])}"
        prev = old.get(pid, {})
        rec = {**prev, **it, "id": pid, "program": "SCORE", "first_seen": prev.get("first_seen", now)}
        if it["link"] and it["link"].startswith(BASE) and not it["link"].endswith(".pdf") and (
                not prev.get("summary") or prev.get("link") != it["link"]):
            try:
                rec["summary"] = page_summary(it["link"])
                time.sleep(0.8)
            except Exception as exc:          # noqa: BLE001
                rec["error"] = str(exc)[:200]
        out[pid] = rec
        if not prev:
            changes.append({"change": "new", "id": pid, "title": it["name"], "link": it["link"] or LIST_URL})
    for pid, prev in old.items():
        if pid not in out:
            out[pid] = {**prev, "status": "removed_from_site"}
    path.write_text(json.dumps({"source": LIST_URL, "checked": now, "projects": out}, indent=1, ensure_ascii=False) + "\n")
    print(f"metrolink-score: {len(items)} projects listed, {len(changes)} new")
    return changes
