"""Upcoming meetings from any agency that uses Granicus Legistar (public Web API).

Metro's Board uses it (client name "metro"). Many cities and districts do too; add a
client name to CLIENTS in scripts/catalog.py once its calendar is confirmed.

API docs: https://webapi.legistar.com/Help
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

UA = "coplanla-bot/0.1 (+https://github.com/thejordanbautista/civicLA)"


def upcoming(client: str, days: int = 90) -> list[dict]:
    start = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    end = (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d")
    flt = f"EventDate ge datetime'{start}' and EventDate lt datetime'{end}'"
    url = f"https://webapi.legistar.com/v1/{client}/events?" + urllib.parse.urlencode(
        {"$filter": flt, "$orderby": "EventDate asc"})
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        rows = json.load(r)
    out = []
    for e in rows:
        out.append({
            "id": f"{client}-{e.get('EventId')}",
            "body": e.get("EventBodyName"),
            "date": (e.get("EventDate") or "")[:10],
            "time": e.get("EventTime"),
            "location": e.get("EventLocation"),
            "agenda_status": e.get("EventAgendaStatusName"),
            "agenda_url": e.get("EventAgendaFile"),
            "details_url": e.get("EventInSiteURL"),
            "comment": e.get("EventComment"),
        })
    return out
