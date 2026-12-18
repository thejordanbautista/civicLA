"""LA Metro's own project linework, from Metro's ArcGIS Online layer
"Metro Transit, Highway, and Active Transportation Projects" (owner: LA Metro).

Each feature names a project and links its metro.net page, so lines are matched to projects by that
page's address. The layer is a planning map: some lines are drawn on the real alignment (hundreds of
vertices), others are a few straight strokes across town. Each line is stored with its length and its
longest straight stroke so the build can tell the two apart.

Writes data/catalog/metro-gis.json: {"projects": {"<metro.net slug>": {"features": [...]}}}
"""
from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

LAYER = ("https://services8.arcgis.com/TNoJFjk1LsD45Juj/arcgis/rest/services/"
         "Metro_Transit_and_Highway_Projects/FeatureServer/0")
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"


def get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read())


def km(a, b) -> float:
    return math.hypot((a[0] - b[0]) * 111.32 * math.cos(math.radians(a[1])), (a[1] - b[1]) * 110.54)


def slug_of(url: str) -> str | None:
    m = re.search(r"metro\.net/projects/([^/?#]+)", url or "")
    return m.group(1).lower() if m else None


def run(path: Path) -> list[dict]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    info = get(f"{LAYER}?f=json")
    q = urllib.parse.urlencode({"where": "1=1", "outFields": "Name,Mode,Mode2,URL", "returnGeometry": "true",
                                "outSR": 4326, "f": "json"})
    feats = get(f"{LAYER}/query?{q}").get("features") or []
    out: dict[str, dict] = {}
    for f in feats:
        a, g = f.get("attributes") or {}, f.get("geometry") or {}
        slug = slug_of(a.get("URL") or "")
        paths = [[[round(x, 6), round(y, 6)] for x, y, *_ in p] for p in g.get("paths") or [] if len(p) >= 2]
        if not slug or not paths:
            continue
        length = sum(km(p[i - 1], p[i]) for p in paths for i in range(1, len(p)))
        longest = max((km(p[i - 1], p[i]) for p in paths for i in range(1, len(p))), default=0)
        out.setdefault(slug, {"features": []})["features"].append({
            "name": a.get("Name"), "mode": a.get("Mode"), "paths": paths,
            "length_km": round(length, 3), "longest_stroke_km": round(longest, 3)})
    edited = (info.get("editingInfo") or {}).get("lastEditDate")
    path.write_text(json.dumps({"source": LAYER, "checked": now,
                                "layer_edited": datetime.fromtimestamp(edited / 1000, timezone.utc).date().isoformat() if edited else None,
                                "projects": out}, separators=(",", ":"), ensure_ascii=False) + "\n")
    print(f"metro-gis: {len(feats)} features, {len(out)} projects matched to metro.net pages")
    return []
