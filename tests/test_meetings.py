import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_meetings as bm  # noqa: E402


def test_case_and_address_keys():
    assert bm.case_keys("CPC-2016-3726-GPA and ENV-2016-3727-EIR") == {"CPC-2016-3726", "ENV-2016-3727"}
    assert bm.addr_key("1100 E. 5th Street, Los Angeles") == bm.addr_key("1100 East 5th St") == "1100 5TH"


def test_local_time_and_unknown_time():
    assert bm.local_iso("2027-01-06", "10:30 a.m.") == ("2027-01-06T10:30:00-08:00", False)
    assert bm.local_iso("2027-07-06", "6 pm") == ("2027-07-06T18:00:00-07:00", False)
    assert bm.local_iso("2027-01-06", None)[1] is True


def test_linker_matches_case_then_address_then_metro_name():
    projects = [{"id": "a", "name": "1100 E. 5th Street Project", "agency": "LA City Planning", "case": "ENV-2016-3727-EIR", "address": "1100 E. 5th Street"},
                {"id": "b", "name": "Broadway Bus Priority Lanes", "agency": "LA Metro"}]
    L = bm.Linker(projects)
    assert L.find(["ENV-2016-3727-EIR"]) == {"a"}
    assert L.find([], ["1100 East 5th St"]) == {"a"}
    assert L.find([], [], "award a contract for the Broadway Bus Priority Lanes") == {"b"}
    assert L.find(["ZA-2026-1-CU"], ["9 Main St"], "Minutes") == set()


def test_item_prose_and_short_address():
    assert bm.item_prose("CPC-2025-5555-ZC-HD. 4500 W Hollywood Boulevard. Zone change to permit 120 apartments.") == "Zone change to permit 120 apartments"
    assert bm.short_address("5901 West Sunset Boulevard, Los Angeles, CA 90028") == "5901 W Sunset Blvd"


def test_notice_values_are_read_by_shape():
    from importers.lacity_hearings import parse_notice
    text = (Path(__file__).parent / "fixtures" / "lacity-notice-sample.txt").read_text()
    for t in (text, " ".join(text.split(" "))):
        n = parse_notice(t)
        assert n["time"] == "9:30 a.m."
        assert n["project"].startswith("The sale of full line of alcohol")
        assert "zoom" not in n["project"]
        assert n["requested"].startswith("1. An Exemption")
        assert n["online_link"].endswith("88336324836")
