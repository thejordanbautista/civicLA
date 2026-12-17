"""The proof-of-life test from the plan: change a meeting time, re-run,
old time is preserved, new time is shown, project link is unchanged."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
PID = "metro-i405-sepulveda-expresslanes"


def run(data: Path, fixture: Path) -> None:
    subprocess.run([sys.executable, str(ROOT / "scripts/update.py"),
                    "--data", str(data), "--fixture", str(fixture)], check=True)


def setup(tmp_path: Path) -> tuple[Path, Path]:
    data = tmp_path / "data"
    shutil.copytree(ROOT / "data", data)
    # Use a frozen copy of the project, not the live data the daily job keeps changing.
    shutil.copy(FIX / "seed_project.json", data / "projects" / f"{PID}.json")
    fx = tmp_path / "fx"
    fx.mkdir()
    shutil.copy(FIX / "metro-i405-deir-notice.html", fx)
    return data, fx


def load(data: Path) -> dict:
    return json.loads((data / "projects" / f"{PID}.json").read_text())


def test_parser_reads_sessions_and_deadline():
    sys.path.insert(0, str(ROOT / "scripts"))
    from importers import metro_notice
    out = metro_notice.parse((FIX / "metro-i405-deir-notice.html").read_text(), "u", PID)
    by_title = {e["title"]: e for e in out["events"]}
    sfv = by_title["San Fernando Valley Listening Session"]
    assert sfv["start"] == "2027-01-10T10:00:00-08:00"
    assert sfv["end"] == "2027-01-10T13:00:00-08:00"
    assert by_title["Public comment period closes"]["start"].startswith("2027-01-19")


def test_no_change_means_no_history(tmp_path):
    data, fx = setup(tmp_path)
    run(data, fx)
    rec = load(data)
    assert all(not e["history"] for e in rec["events"])
    assert rec["needs_review"] is False


def test_reschedule_preserves_old_time(tmp_path):
    data, fx = setup(tmp_path)
    page = fx / "metro-i405-deir-notice.html"
    page.write_text(page.read_text().replace("Sunday, Jan. 10, 10 a.m.", "Sunday, Jan. 10, 11 a.m."))
    run(data, fx)
    rec = load(data)
    sfv = next(e for e in rec["events"] if e["title"] == "San Fernando Valley Listening Session")
    assert sfv["start"] == "2027-01-10T11:00:00-08:00"
    assert sfv["status"] == "rescheduled"
    assert sfv["history"][-1]["previous"]["start"] == "2027-01-10T10:00:00-08:00"
    assert rec["official_url"] == "https://www.metro.net/projects/i-405-expresslanes-project/"


def test_broken_source_keeps_last_good(tmp_path):
    data, fx = setup(tmp_path)
    before = load(data)
    (fx / "metro-i405-deir-notice.html").write_text("<html>redesigned page</html>")
    run(data, fx)
    assert load(data)["events"] == before["events"]
    assert json.loads((data / "review_queue.json").read_text())[0]["error"]


def test_removed_event_is_flagged_not_deleted(tmp_path):
    data, fx = setup(tmp_path)
    page = fx / "metro-i405-deir-notice.html"
    html = page.read_text()
    start = html.index("<li>Santa Clarita")
    end = html.index("<li>San Fernando")
    page.write_text(html[:start] + html[end:])
    run(data, fx)
    scv = next(e for e in load(data)["events"] if e["title"].startswith("Santa Clarita"))
    assert scv["status"] == "not_found_in_source" and scv["needs_review"]
