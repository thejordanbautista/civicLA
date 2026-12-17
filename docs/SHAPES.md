# Project shapes

Project lines on the map follow real roads and tracks from OpenStreetMap, cut at the limits the agency states ("I-405 between the I-10 and the US-101"). Nothing is hand-drawn.

## How it works

1. **Recipe** (`data/shapes/<agency>.json`): for each project, what to follow (`match`: a freeway `ref`, a street `name`, `railway` types) and where it starts and ends (`from` / `to`: where a named street crosses it, a station, a county line, or a fixed point). Optional: `band_m` (corridor width each side), `expect_mi` + `tolerance` (the length the agency states), `quality: "approximate"` for a line drawn along a street above a tunnel.
2. **Data**: once a week the `Build project shapes` workflow downloads the Southern California extract from Geofabrik, trims it with osmium to LA County roads, rail and stations, and caches it. The public Overpass API is only a fallback.
3. **Routing**: the builder finds the shortest connected path along the matching ways between the two anchors, trims it exactly at the anchors, and bridges small breaks in the mapped network if needed.
4. **Checks**: a shape is published only if its length matches the agency's stated length (default ±15%) and it isn't a wild detour. Failures stay listed as "Not on the map yet" with the reason in `data/shapes/report.json`.
5. **Build**: `scripts/build.py` publishes shapes that passed, lists places the line or site touches, and shows the limits and "© OpenStreetMap contributors" on the project page.

## Scope labels for projects with no line

Countywide · Route not decided yet · Several locations · Not on the map yet — set as `scope` in the recipe.

## Fixing a failed shape

Read `data/shapes/report.json` or the workflow log (`try N … reaches … closest X m from the end at (lng, lat)`), adjust the recipe (an anchor's `near` hint or `radius`, `pad_m` for routes that leave the box between the two ends, `max_gap_m` for networks mapped with breaks), and run the workflow with `only` set to that project id.
