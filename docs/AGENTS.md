# Adding a project: the agent workflow (build-time only, never on the site)

Run this when a **new project** is added or its **route changes**. Routine meeting
updates are handled by the daily scripts, not agents.

| Agent | Owns | Output | Done when |
|---|---|---|---|
| Research | phase, summary, who decides, events, deadlines | `data/projects/<id>.json` | every fact has a `source_url`; deadline checked against the official notice |
| Mapping | route / area geometry | a recipe in `data/shapes/<agency>.json` (see docs/SHAPES.md); the builder writes `data/geo/<id>.geojson` | shape passes the length check in `data/shapes/report.json`; official GIS used instead where it exists |
| Places | `affected_places` with a reason each | same project JSON | each place has a reason ("route crosses", "agency lists as served"); venue-only places excluded |
| Imagery | one reusable image | `site/img/<id>.webp` + credit + alt text | license allows reuse, or the card stays text-only |
| Front end | popup copy | renders from the record | popup says what's proposed, why it's here, what you can do next |
| Lead (PM) | final review | PR approval | preview checked on desktop + mobile: line, pins, image, and dates agree |

Each agent edits only its own output. The lead merges.

Suggested first Codex task: "Using docs/AGENTS.md, add Metro's East San Fernando
Valley light rail as a second project, with research + mapping agents, and open a PR."
