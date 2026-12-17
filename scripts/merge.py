"""Merge freshly scraped events into a permanent project record without losing history.

Rules (from the planning conversation):
- One permanent project record; events and facts change underneath it.
- When something moves, keep the old value in `history` with the date and source.
- Never delete because a source broke: keep the last good data.
- Anything ambiguous goes to the "needs review" queue instead of being published.
"""
from __future__ import annotations

from datetime import datetime, timezone

TRACKED = ("start", "end", "venue", "address", "status")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _match(existing: list[dict], new: dict) -> dict | None:
    """Match by exact id first, then by exact title + kind (never fuzzy)."""
    for e in existing:
        if e["id"] == new["id"]:
            return e
    for e in existing:
        if e.get("title") == new.get("title") and e.get("kind") == new.get("kind"):
            return e
    return None


def merge_events(record: dict, scraped: list[dict], source_url: str) -> list[str]:
    """Mutates record in place. Returns a list of human-readable changes."""
    changes: list[str] = []
    events = record.setdefault("events", [])
    seen: set[str] = set()

    for new in scraped:
        old = _match(events, new)
        if old is None:
            new = {**new, "history": [], "needs_review": True}
            events.append(new)
            seen.add(new["id"])
            changes.append(f"NEW event (needs review): {new['title']} @ {new.get('start')}")
            record["needs_review"] = True
            continue
        seen.add(old["id"])
        diffs = {k: (old.get(k), new.get(k)) for k in TRACKED
                 if new.get(k) is not None and new.get(k) != old.get(k)}
        if diffs:
            old.setdefault("history", []).append({
                "changed_at": _now(),
                "source": source_url,
                "previous": {k: v[0] for k, v in diffs.items()},
            })
            for k, (_, v) in diffs.items():
                old[k] = v
            if "start" in diffs:
                old["status"] = "rescheduled"
            changes.append(f"CHANGED {old['title']}: " +
                           ", ".join(f"{k}: {a} -> {b}" for k, (a, b) in diffs.items()))

    # Events from this source that vanished: flag, do not delete.
    for e in events:
        if e.get("source_url") == source_url and e["id"] not in seen and e.get("status") != "not_found_in_source":
            e["status_before_missing"] = e.get("status")
            e["status"] = "not_found_in_source"
            e["needs_review"] = True
            record["needs_review"] = True
            changes.append(f"MISSING from source (needs review): {e['title']}")

    if changes:
        record.setdefault("timeline", []).extend(
            {"date": _now()[:10], "change": c, "source": source_url} for c in changes)
    record["last_checked"] = _now()
    return changes
