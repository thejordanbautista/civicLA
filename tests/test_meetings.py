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


def test_board_of_supervisors_agenda_items():
    import json
    from importers.lacounty_bos import parse_agenda
    a = parse_agenda(json.loads((Path(__file__).parent / "fixtures" / "bos-agenda-rows.json").read_text()))
    assert a["time"] == "9:30 a.m."
    items = {i["number"]: i for i in a["items"]}
    assert items["24"]["pw_ids"] == ["RDC0016684"] and items["24"]["department"] == "Public Works"
    assert items["42"]["section"] == "Public Hearing" and "PRJ2025-006185" in items["42"]["county_planning"]
    assert items["9"]["title"].startswith("Recommendation to Terminate") and items["9"]["file"] == "26-7189"


def test_caltrans_release_sessions():
    from importers.caltrans_d7 import meetings_in, deadline_in
    t = "The session will be held:\n Saturday, October 31, from 10 a.m. to 2 p.m.\n Wilmington Branch Library, 1300 N. Avalon Boulevard Wilmington, CA 90744"
    s = meetings_in(t, "2026-10-22")
    assert s[0]["date"] == "2026-10-31" and s[0]["start_time"] == "10 am" and s[0]["place"].startswith("Wilmington Branch Library")
    assert meetings_in("virtual meetings at 6 p.m. Wednesday, April 16 on Zoom", "2025-04-01")[0]["online"]
    assert meetings_in("Thursday, Jan. 14, 6-8 p.m. at the library", "2026-12-20")[0]["date"] == "2027-01-14"
    assert deadline_in("The public has until June 9 to provide comment.", "2025-05-12") == "2025-06-09"


def test_neighborhood_council_titles():
    from importers.lacity_calendar import council_of, committee_of
    t = "CANCELLED Historic Cultural North NC Board Meeting"
    assert council_of(t) == "Historic Cultural North" and committee_of(t, "Historic Cultural North") == "Board"
    assert council_of("Greater Wilshire Neighborhood Council Land Use Committee Agenda") == "Greater Wilshire"


def test_county_planning_case_from_agenda_item():
    from importers.legistar_site import county_case
    t = ("(Continued from 12/01/26)\nProject No. 96158-(2)\nPlanner: Susan Zermeno\nApplicant: Kim Marsh\n"
         "14927 S. Atlantic Ave, East Rancho Dominguez\nMetro Planning Area\n\na. Conditional Use Permit No. 200800158\n"
         "To authorize the continued operation of an existing adult day care center.\n\nb. Parking Permit No. RPPL2020002669\nTo provide 10 parking spaces.")
    c = county_case(t)
    assert c["project"] == "96158-(2)" and c["address"].startswith("14927 S. Atlantic") and c["planning_area"] == "Metro"
    assert [p["number"] for p in c["permits"]] == ["200800158", "RPPL2020002669"] and c["continued"]
    assert bm.county_key("PRJ2025-006185-(1-5)") == "PRJ2025-006185"


def test_metro_board_event_page():
    from importers.metro_board import parse_event
    ev = parse_event((Path(__file__).parent / "fixtures" / "metro-board-event.html").read_text(), "https://boardagendas.metro.net/event/x/")
    assert ev["date"] == "2026-12-03" and ev["time"] == "10:00 AM" and "Gateway Plaza" in ev["location"]
    assert ev["items"][0]["file"] == "2026-0726" and ev["items"][0]["title"].startswith("CONSIDER")
