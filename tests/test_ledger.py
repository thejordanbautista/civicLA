"""Ledger: first run is a quiet baseline; then only real field changes, new and missing items are reported."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ledger  # noqa: E402


def setup(tmp_path, monkeypatch, projects):
    (tmp_path / "data" / "sources").mkdir(parents=True)
    (tmp_path / "data" / "catalog").mkdir(parents=True)
    (tmp_path / "data" / "sources" / "fields.json").write_text(json.dumps({"sources": [
        {"id": "demo", "catalog": "data/catalog/demo.json", "collection": "projects", "id_field": "id",
         "tracked": ["status", "end"]}]}))
    write(tmp_path, projects)
    monkeypatch.setattr(ledger, "ROOT", tmp_path)
    monkeypatch.setattr(ledger, "DATA", tmp_path / "data")
    monkeypatch.setattr(ledger, "CAT", tmp_path / "data" / "catalog")


def write(tmp_path, projects):
    (tmp_path / "data" / "catalog" / "demo.json").write_text(json.dumps({"checked": "x", "projects": projects}))


def test_baseline_then_changes(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, {"A": {"id": "A", "status": "Design", "end": "2027-01-01", "link": "https://x/a"},
                                  "B": {"id": "B", "status": "Design", "end": None}})
    assert ledger.run("t1")["changes"] == []                       # baseline: nothing reported
    write(tmp_path, {"A": {"id": "A", "status": "Construction", "end": "2027-01-01", "link": "https://x/a", "noise": 1},
                     "C": {"id": "C", "status": "Design"}})
    out = ledger.run("t2")
    by = {(c["id"], c["kind"]): c for c in out["changes"]}
    assert by[("A", "changed")]["fields"] == ["status"]             # untracked "noise" is ignored
    assert by[("A", "changed")]["url"] == "https://x/a"
    assert ("C", "new") in by and ("B", "missing") in by
    assert ledger.run("t3")["changes"] == []                        # no change, nothing reported (B stays missing)
