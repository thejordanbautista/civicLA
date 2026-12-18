"""Ledger: one line of memory per item, per source, so nobody re-reads what hasn't changed.

Runs after scripts/catalog.py. For every source in data/sources/fields.json that has a catalog file,
it fingerprints each item's tracked fields (a short hash per field) and compares them with
yesterday's fingerprints.

Writes:
  data/catalog/ledger.json        every item: first_seen, last_seen, last_changed, per-field hashes,
                                  which fields changed last time, missing_since; plus per-source health
  data/catalog/changes.json       ONLY today's new / changed / missing items (small: read this first)
  data/catalog/changes-log.jsonl  running history of changes (last 20,000 lines)

A person, an agent or a page fetch is only needed for what appears in changes.json.
"""
from __future__ import annotations

import glob
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CAT = DATA / "catalog"
URL_KEYS = ("link", "url", "stage_url", "website", "details_url", "agenda_url")
LOG_LINES = 20000


def fp(value) -> str:
    """Short, stable hash of any JSON value."""
    return hashlib.sha1(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:12]


def items_of(catalog: dict, collection: str, id_field: str | None) -> dict[str, dict]:
    coll = catalog.get(collection)
    if isinstance(coll, dict):
        return {str(k): (v if isinstance(v, dict) else {"value": v}) for k, v in coll.items()}
    if isinstance(coll, list):
        out = {}
        for i, it in enumerate(coll):
            key = str(it.get(id_field)) if id_field and isinstance(it, dict) and it.get(id_field) is not None else str(i)
            out[key] = it
        return out
    return {}


def catalog_files(src: dict) -> list[tuple[str, Path]]:
    """(ledger source id, file). A templated path like legistar-{client}.json expands to every client file."""
    pattern = src.get("catalog")
    if not pattern:
        return []
    if "{" in pattern:
        glob_pat = str(ROOT / pattern.split("{")[0]) + "*" + pattern.split("}")[1]
        files = sorted(glob.glob(glob_pat))
        prefix = Path(pattern.split("{")[0]).name
        return [(f"{src['id']}:{Path(f).stem[len(prefix):]}", Path(f)) for f in files]
    p = ROOT / pattern
    return [(src["id"], p)] if p.exists() else []


def run(now: str | None = None) -> dict:
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    fields = json.loads((DATA / "sources" / "fields.json").read_text())
    ledger_path = CAT / "ledger.json"
    old = json.loads(ledger_path.read_text()) if ledger_path.exists() else {"sources": {}}
    status = {}
    if (CAT / "status.json").exists():
        status = json.loads((CAT / "status.json").read_text()).get("sources", {})

    new_ledger = {"generated": now, "sources": {}}
    changes = []
    for src in fields["sources"]:
        tracked = src.get("tracked") or []
        for sid, path in catalog_files(src):
            try:
                catalog = json.loads(path.read_text())
            except Exception as exc:  # noqa: BLE001
                new_ledger["sources"][sid] = {**old["sources"].get(sid, {}), "error": f"unreadable catalog: {exc}"}
                continue
            prev_src = old["sources"].get(sid, {})
            prev_items = prev_src.get("items", {})
            items = items_of(catalog, src.get("collection", "projects"), src.get("id_field"))
            out_items = {}
            baseline = not prev_src.get("items")   # first time this source is ledgered: record quietly
            for iid, it in items.items():
                hashes = {f: fp(it.get(f)) for f in tracked} if tracked else {"_all": fp(it)}
                url = next((it.get(k) for k in URL_KEYS if isinstance(it.get(k), str) and it.get(k).startswith("http")), None)
                prev = prev_items.get(iid)
                if not prev:
                    entry = {"first_seen": now, "last_seen": now, "last_changed": now, "fp": hashes,
                             "changed": ["baseline" if baseline else "new"]}
                    if not baseline:
                            changes.append({"source": sid, "id": iid, "kind": "new", "fields": [], "url": url,
                                        "title": it.get("name") or it.get("title")})
                else:
                    diff = [f for f, h in hashes.items() if prev.get("fp", {}).get(f) != h]
                    entry = {**prev, "last_seen": now, "fp": hashes}
                    entry.pop("missing_since", None)
                    if diff:
                        entry["last_changed"] = now
                        entry["changed"] = diff
                        changes.append({"source": sid, "id": iid, "kind": "changed", "fields": diff, "url": url,
                                        "title": it.get("name") or it.get("title")})
                    elif prev.get("missing_since"):
                        changes.append({"source": sid, "id": iid, "kind": "back", "fields": [], "url": url,
                                        "title": it.get("name") or it.get("title")})
                if url:
                    entry["url"] = url
                out_items[iid] = entry
            for iid, prev in prev_items.items():
                if iid not in items:
                    entry = dict(prev)
                    if not prev.get("missing_since"):
                        entry["missing_since"] = now
                        changes.append({"source": sid, "id": iid, "kind": "missing", "fields": [], "url": prev.get("url")})
                    out_items[iid] = entry
            st = status.get(src["id"]) or status.get(sid.replace(":", "-"))
            ok = st is None or str(st).startswith("ok")
            new_ledger["sources"][sid] = {
                "catalog": str(path.relative_to(ROOT)),
                "catalog_checked": catalog.get("checked"),
                "items": out_items,
                "count": len(items),
                "job_status": st,
                "last_ok": now if ok else prev_src.get("last_ok"),
                "failures_in_a_row": 0 if ok else prev_src.get("failures_in_a_row", 0) + 1,
            }
    # sources whose catalog vanished keep their memory
    for sid, prev in old["sources"].items():
        new_ledger["sources"].setdefault(sid, {**prev, "error": "catalog file missing this run"})

    ledger_path.write_text(json.dumps(new_ledger, separators=(",", ":"), ensure_ascii=False) + "\n")
    summary = {"generated": now,
               "counts": {k: sum(1 for c in changes if c["kind"] == k) for k in ("new", "changed", "missing", "back")},
               "sources_failing": {sid: s.get("job_status") for sid, s in new_ledger["sources"].items()
                                   if s.get("failures_in_a_row") or s.get("error")},
               "changes": changes}
    (CAT / "changes.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n")
    log = CAT / "changes-log.jsonl"
    lines = log.read_text().splitlines() if log.exists() else []
    lines += [json.dumps({"at": now, **c}, ensure_ascii=False) for c in changes]
    log.write_text("\n".join(lines[-LOG_LINES:]) + ("\n" if lines else ""))
    print(f"ledger: {sum(s.get('count', 0) for s in new_ledger['sources'].values())} items in "
          f"{len(new_ledger['sources'])} sources; {summary['counts']}")
    return summary


if __name__ == "__main__":
    run()
    sys.exit(0)
