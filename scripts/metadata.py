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
SUFFIX_RE = re.compile(r"(?<=\s)(Boulevard|Blvd|Avenue|Ave|Av|Street|St|Road|Rd|Drive|Dr|Way|Highway|Hwy|Parkway|Pkwy|Place|Lane)\b\.?(?![\w-])")
# Reading backward from "Blvd"/"Ave"/..., a street name stops at one of these words, at a
# word ending in a period (end of a sentence or menu item), or after three words.
STOP = {w.lower() for w in """The A An Along Of And At On In To For Via From Near With Between Line Lines Lanes Lane
  Improvements Improvement Extension Project Projects Program Priority Bus Rail Station Stations Corridor Current
  Active Work Notices Complete Completed Contact FAQs FAQ Documents Events Overview Update Updates Construction
  Weekend Extended Freeway TBMs Metro Learn More Read See News Phase Study Plan Safety Closures Closure Detour
  Northbound Southbound Eastbound Westbound Last Mile Notice Meeting Meetings Home Map""".split()}
NAME_WORD = re.compile(r"^(?:[A-Z][a-zA-Z']+|Mc[A-Z][a-z]+|[0-9]{1,3}(?:st|nd|rd|th)|de|del|la|los|las)$")


def _street_name(before: str) -> str:
    words = before.split()
    name = []
    for w in reversed(words):
        if w.endswith((".", ",", ":", ";", ")")) or w.lower() in STOP or not NAME_WORD.match(w) or len(name) == 3:
            break
        name.insert(0, w)
    while name and name[0] in ("de", "del", "la", "los", "las"):
        name.pop(0)
    return " ".join(name)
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

    for m in SUFFIX_RE.finditer(text):
        name = _street_name(text[max(0, m.start() - 60):m.start()])
        if name:
            streets.add(f"{name} {SUFFIX[m.group(1).lower().rstrip('.')]}")

    # "East 5th St" and "5th St" are the same street here: keep the plain name
    dirs = re.compile(r"^(?:North|South|East|West|N|S|E|W)\.? ", re.I)
    streets = {dirs.sub("", x) for x in streets}
    return {"freeways": sorted(freeways), "transit": sorted(transit), "streets": sorted(streets)}


def merge(*parts: dict) -> dict:
    out = {"freeways": set(), "transit": set(), "streets": set()}
    for p in parts:
        for k in out:
            out[k].update((p or {}).get(k, []))
    return {k: sorted(v) for k, v in out.items()}
