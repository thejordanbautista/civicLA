"""Meeting calendars from Granicus Legistar sites, read the way a visitor sees them (no API key).

Legistar's Web API needs a token for some agencies (Metro answers 403), but every Legistar site has a public
Calendar.aspx. It shows "This Month" by default; posting the page's own form with "Next Month" shows the
next month. Each meeting row links its agenda, an iCalendar file, and MeetingDetail.aspx, whose table lists
the agenda items (file number, type, title). The items are what link a meeting to a project.

Writes data/catalog/legistar-site.json: {"meetings": {"<site>:<id>": {...}}}
"""
from __future__ import annotations

import html
import http.cookiejar
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

# site host → agency name shown on coplanla
SITES = {"metro.legistar.com": "LA Metro", "lacdrp.legistar.com": "LA County Planning",
         "culver-city.legistar.com": "City of Culver City"}
SKIP_BODY = re.compile(r"^Test\b|\(SAP\)|Closed Session", re.I)
UA = "Mozilla/5.0 (compatible; coplanla/1.0; +https://github.com/thejordanbautista/civicLA)"


class Site:
    def __init__(self, host: str):
        self.host = host
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.op.addheaders = [("User-Agent", UA)]

    def get(self, path: str, data: dict | None = None) -> str:
        url = path if path.startswith("http") else f"https://{self.host}/{path.lstrip('/')}"
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        with self.op.open(url, body, timeout=60) as r:
            return r.read().decode("utf-8", "replace")


def _hidden(page: str) -> dict:
    out = {}
    for tag in re.findall(r"<input\b[^>]*>", page):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', tag))
        if attrs.get("type", "").lower() == "hidden" and attrs.get("name"):
            out[html.unescape(attrs["name"])] = html.unescape(attrs.get("value", ""))
    return out


def _cells(row: str) -> list[tuple[str, list[str]]]:
    out = []
    for td in re.findall(r"<td[^>]*>([\s\S]*?)</td>", row):
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", td))).strip()
        out.append((text, [html.unescape(h) for h in re.findall(r'href="([^"]+)"', td)]))
    return out


def _rows(page: str) -> list[str]:
    return re.findall(r'<tr[^>]+class="rg(?:Alt)?Row[^"]*"[^>]*>([\s\S]*?)</tr>', page)


def calendar(site: Site, which: str) -> list[dict]:
    page = site.get("Calendar.aspx")
    if which != "This Month":
        form = _hidden(page)
        form.update({"__EVENTTARGET": "ctl00$ContentPlaceHolder1$lstYears", "__EVENTARGUMENT": "",
                     "ctl00$ContentPlaceHolder1$lstYears": which, "ctl00$ContentPlaceHolder1$lstBodies": "All Meeting Bodies",
                     "ctl00_ContentPlaceHolder1_lstYears_ClientState": json.dumps(
                         {"logEntries": [], "value": which, "text": which, "enabled": True, "checkedIndices": [],
                          "checkedItemsTextOverflows": False})})
        page = site.get("Calendar.aspx", form)
    out = []
    for row in _rows(page):
        c = _cells(row)
        if len(c) < 6:
            continue
        links = [h for _, hs in c for h in hs]
        detail = next((h for h in links if "MeetingDetail.aspx" in h), None)
        m = re.search(r"ID=(\d+)", detail or "")
        try:
            d = datetime.strptime(c[1][0], "%m/%d/%Y").date().isoformat()
        except ValueError:
            continue
        out.append({"id": m.group(1) if m else f"{c[0][0]}@{d}", "body": c[0][0], "date": d, "time": c[3][0],
                    "location": c[4][0], "detail_url": urllib.parse.urljoin(f"https://{site.host}/", detail) if detail else None,
                    "agenda_url": next((urllib.parse.urljoin(f"https://{site.host}/", h) for h in links if "M=A&" in h), None),
                    "ical_url": next((urllib.parse.urljoin(f"https://{site.host}/", h) for h in links if "M=IC" in h), None),
                    "cancelled": bool(re.search(r"cancel", c[3][0] + " " + c[4][0], re.I))})
    return out


def items(site: Site, detail_url: str) -> list[dict]:
    out = []
    for row in _rows(site.get(detail_url)):
        c = _cells(row)
        if len(c) < 4 or not re.match(r"^\d{2,4}-\d{3,5}", c[0][0]):
            continue
        title = max((t for t, _ in c[2:6]), key=len)
        out.append({"file": c[0][0], "number": c[1][0].rstrip("."), "type": c[2][0] if len(c) > 2 else None,
                    "title": title[:1200],
                    "url": next((urllib.parse.urljoin(f"https://{site.host}/", h) for _, hs in c for h in hs if "LegislationDetail" in h), None)})
    return out


def run(path: Path, budget_s: int = 4 * 60) -> list[dict]:
    t0 = time.time()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    today = date.today().isoformat()
    old = (json.loads(path.read_text()) if path.exists() else {}).get("meetings", {})
    out, status = {}, {}
    for host, agency in SITES.items():
        try:
            site = Site(host)
            rows = calendar(site, "This Month") + calendar(site, "Next Month")
        except Exception as exc:            # noqa: BLE001
            status[host] = f"failed: {exc}"
            for k, v in old.items():        # keep what we had for that site
                if k.startswith(host + ":") and v["date"] >= today:
                    out[k] = v
            continue
        n = 0
        for r in rows:
            if SKIP_BODY.search(r["body"]) or r["date"] < today:
                continue
            key = f"{host}:{r['id']}"
            prev = old.get(key) or {}
            rec = {**r, "site": host, "agency": agency, "first_seen": prev.get("first_seen", now)}
            if r["detail_url"] and not r["cancelled"] and time.time() - t0 < budget_s:
                try:
                    rec["items"] = items(site, r["detail_url"])
                except Exception as exc:    # noqa: BLE001
                    rec["items"] = prev.get("items", [])
                    rec["error"] = str(exc)[:160]
            else:
                rec["items"] = prev.get("items", [])
            out[key] = rec
            n += 1
        status[host] = f"ok, {n} upcoming meetings"
    path.write_text(json.dumps({"source": "Legistar Calendar.aspx", "checked": now, "status": status, "meetings": out},
                               indent=1, ensure_ascii=False) + "\n")
    print("legistar-site: " + "; ".join(f"{h} {s}" for h, s in status.items())
          + f"; {sum(len(m.get('items') or []) for m in out.values())} agenda items")
    return list(out.values())
