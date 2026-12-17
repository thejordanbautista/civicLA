"""Every project on metro.net, from Metro's own WordPress feed (/wp-json/wp/v2/projects).

Cheap daily check: list id/slug/title/link/modified for all projects. Only projects that are
new or whose `modified` changed get their page content fetched, to read the header fields
Metro shows on each page: Project Type, Current Phase, Estimated Project Completion.

Output: data/catalog/metro.json  (the catalog: every Metro project, published or not)
Anything new or changed is returned so the caller can add it to the review queue.
Nothing here publishes to the site: a project goes live only after it has a record in
data/projects/ (with a map shape and reviewed places).
"""
from __future__ import annotations

import html
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://www.metro.net/wp-json/wp/v2/projects"
UA = "coplanla-bot/0.1 (+https://github.com/thejordanbautista/civicLA; open-source civic directory)"
FIELDS = "id,slug,link,title,modified,parent,project_type,project_type_new,excerpt"


def _get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r), r.headers


def list_all() -> list[dict]:
    out, page = [], 1
    while True:
        items, headers = _get(f"{API}?per_page=100&page={page}&_fields={FIELDS}&orderby=id&order=asc")
        out += items
        pages = int(headers.get("X-WP-TotalPages") or 1)
        if page >= pages or not items:
            return out
        page += 1


def _text(rendered: str) -> str:
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", rendered or "", flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", "\n", t)
    return re.sub(r"\n\s*\n+", "\n", html.unescape(t))


def header_fields(rendered: str) -> dict:
    """Read 'Project Type / Current Phase / Estimated Project Completion' from the page header."""
    lines = [ln.strip() for ln in _text(rendered).splitlines() if ln.strip()]
    want = {"project type": "type", "current phase": "phase", "estimated project completion": "completion"}
    out = {}
    for i, ln in enumerate(lines[:80]):
        key = want.get(ln.lower().rstrip(":"))
        if key and i + 1 < len(lines) and lines[i + 1].lower().rstrip(":") not in want:
            out[key] = lines[i + 1]
    return out


def details(ids: list[int]) -> dict[int, dict]:
    got = {}
    for k in range(0, len(ids), 20):
        chunk = ",".join(str(i) for i in ids[k:k + 20])
        items, _ = _get(f"{API}?include={chunk}&per_page=20&_fields=id,content")
        for it in items:
            rendered = (it.get("content") or {}).get("rendered", "")
            got[it["id"]] = {**header_fields(rendered),
                             # Plain text, used only to tag freeways/lines/streets for search. Never shown.
                             "text": re.sub(r"\s+", " ", _text(rendered)).strip()[:8000]}
    return got


def run(catalog_path: Path) -> list[dict]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    old = json.loads(catalog_path.read_text()) if catalog_path.exists() else {"projects": {}}
    cat = old.get("projects", {})
    listing = list_all()
    changed_ids = [it["id"] for it in listing
                   if str(it["id"]) not in cat or cat[str(it["id"])].get("modified") != it.get("modified")
                   or "phase" not in cat[str(it["id"])] or "text" not in cat[str(it["id"])]]
    info = details(changed_ids) if changed_ids else {}

    changes, seen = [], set()
    for it in listing:
        key = str(it["id"]); seen.add(key)
        prev = cat.get(key)
        rec = {
            "id": it["id"], "slug": it["slug"], "link": it["link"],
            "title": html.unescape((it.get("title") or {}).get("rendered", "")).strip(),
            "modified": it.get("modified"), "parent": it.get("parent") or None,
            "excerpt": re.sub(r"\s+", " ", _text((it.get("excerpt") or {}).get("rendered", ""))).strip()[:400],
            "first_seen": prev["first_seen"] if prev else now,
            **({k: prev.get(k) for k in ("type", "phase", "completion", "status", "text")} if prev else {}),
        }
        rec.update(info.get(it["id"], {}))
        rec["status"] = (prev or {}).get("status", "new")   # new -> tracked | skipped (set by a person)
        if not prev:
            changes.append({"kind": "new", "title": rec["title"], "link": rec["link"], "phase": rec.get("phase")})
        elif prev.get("modified") != rec["modified"]:
            diff = {k: [prev.get(k), rec.get(k)] for k in ("title", "phase", "type", "completion") if prev.get(k) != rec.get(k)}
            changes.append({"kind": "page updated", "title": rec["title"], "link": rec["link"], "diff": diff})
        cat[key] = rec
    for key, rec in cat.items():
        if key not in seen and rec.get("status") != "removed_from_site":
            rec["status_before_removal"] = rec.get("status"); rec["status"] = "removed_from_site"
            changes.append({"kind": "no longer listed", "title": rec["title"], "link": rec["link"]})

    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    catalog_path.write_text(json.dumps({
        "source": API, "checked": now, "count": len(listing),
        "projects": dict(sorted(cat.items(), key=lambda kv: kv[1]["title"].lower())),
    }, indent=1, ensure_ascii=False) + "\n")
    return changes
