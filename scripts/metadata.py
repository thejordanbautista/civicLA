"""Pull searchable metadata out of a project's official text: freeways, transit lines, streets.

Deterministic patterns only (no AI). A person can always add or correct fields by hand in
data/projects/<id>.json under "corridors"; hand-set values are kept and merged.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORR = json.loads((ROOT / "data" / "corridors.json").read_text())

SUFFIX = {"boulevard": "Blvd", "blvd": "Blvd", "avenue": "Ave", "ave": "Ave", "av": "Ave", "street": "St", "st": "St",
          "road": "Rd", "rd": "Rd", "drive": "Dr", "dr": "Dr", "way": "Way", "highway": "Hwy", "hwy": "Hwy",
          "parkway": "Pkwy", "pkwy": "Pkwy", "place": "Pl", "lane": "Ln", "canyon road": "Canyon Rd"}
STREET = re.compile(
    r"\b((?:[A-Z][a-zA-Z'\.]+|[0-9]{1,3}(?:st|nd|rd|th))(?:\s+(?:[A-Z][a-zA-Z'\.]+|de|del|la|los|las))*)\s+"
    r"(Boulevard|Blvd|Avenue|Ave|Av|Street|St|Road|Rd|Drive|Dr|Way|Highway|Hwy|Parkway|Pkwy|Place|Lane)\b\.?")
# Words that look like a street name's start but aren't (e.g. "Metro Way" in prose).
NOT_STREET = {"the", "this", "that", "metro", "a", "an", "our", "each", "every", "main street program"}
ROUTE = re.compile(r"\b(?:I|US|SR|CA|Interstate|State Route|Route|Highway)[\s\-]?(\d{1,3})\b", re.I)
BARE = re.compile(r"\b(\d{1,3})\s+(?:Freeway|Fwy)\b", re.I)


def _freeway_key(num: str):
    for key in CORR["freeways"]:
        if key.split("-")[1] == num:
            return key
    return None


def extract(text: str) -> dict:
    text = text or ""
    low = text.lower()
    freeways, transit, streets = set(), set(), set()

    for m in list(ROUTE.finditer(text)) + list(BARE.finditer(text)):
        k = _freeway_key(m.group(1))
        if k:
            freeways.add(k)
    for key, f in CORR["freeways"].items():
        if any(len(a) > 4 and re.search(r"\b" + re.escape(a) + r"\b", low) for a in f["also"] if not a[0].isdigit()):
            freeways.add(key)

    for key, t in CORR["transit"].items():
        if any(re.search(r"(?<![a-z])" + re.escape(a) + r"(?![a-z])", low) for a in t["also"]):
            transit.add(key)

    for m in STREET.finditer(text):
        name = m.group(1).strip()
        if name.lower() in NOT_STREET or len(name) < 3:
            continue
        streets.add(f"{name} {SUFFIX[m.group(2).lower().rstrip('.')]}")

    return {"freeways": sorted(freeways), "transit": sorted(transit), "streets": sorted(streets)}


def merge(*parts: dict) -> dict:
    out = {"freeways": set(), "transit": set(), "streets": set()}
    for p in parts:
        for k in out:
            out[k].update((p or {}).get(k, []))
    return {k: sorted(v) for k, v in out.items()}
