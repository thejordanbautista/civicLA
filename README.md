# coplanla

A free, open-source public directory of public projects in Los Angeles County: what's planned,
which places it's listed for and why, and the next public meeting or comment deadline.

**Live site:** https://thejordanbautista.github.io/civicLA/

**Principles:** no accounts · no AI on the public site · every fact links to its official source ·
neutral wording ([docs/WORDING.md](docs/WORDING.md)) · static files only (no database, no recurring bill).

## Two pages

| Page | What's on it |
|---|---|
| Home | One search box, the map (project areas + meeting locations), and an Upcoming list |
| All places | A button for each of the 88 cities in LA County, plus LA neighborhoods and unincorporated areas |

Tapping a place opens Home filtered to it (`?place=Encino`). Every card has one link: the official source.

## Pilot: Metro I-405 Sepulveda Pass ExpressLanes
- Study area: `data/geo/…geojson` (traced by hand, drawn dashed = approximate)
- Meetings + comment deadline: imported daily from Metro's official notice
- The Santa Clarita meeting shows as a meeting location only; Santa Clarita is not listed for the project

## Search
One box understands places (88 cities, LA and Long Beach neighborhoods, unincorporated
communities), freeways ("405", "the 405", "San Diego Freeway"), transit lines ("E Line",
"Purple Line" → D Line, Metrolink lines), streets and intersections ("Vermont at Florence"),
and any mix ("Encino and 405"). Projects carry `corridors` metadata (freeways, transit, streets)
pulled from their official text by `scripts/metadata.py`, plus anything set by hand in the
project record. Names people use live in `data/corridors.json` and `data/aliases.json`.

## How it runs
```
scripts/update.py   check approved sources → parse → merge into records (keeps history)
scripts/build.py    records → site/data/{projects,events,places}.json + map.geojson
.github/workflows/daily.yml   runs daily + on every push, saves data changes, deploys to GitHub Pages
```
- Meeting moves → old value kept in `history`, marked rescheduled, project link unchanged
- Source breaks → last good data kept, error written to `data/review_queue.json`
- Meeting disappears → flagged, never silently deleted
- New meeting → held for review until approved

Setup: **[SETUP.md](SETUP.md)**. Timeline: [docs/ROADMAP.md](docs/ROADMAP.md). Adding projects: [docs/AGENTS.md](docs/AGENTS.md).

## What Claude can and can't do here

**Claude can (with GitHub connected to this repo):** write and fix code, add projects and
importers, draw and check map geometry, update copy against WORDING.md, run tests, read the
review queue, commit and push, open pull requests, and run a scheduled daily or weekly check
that reports what changed and what needs review.

**You keep:** creating accounts and signing in, anything involving passwords, tokens or
billing (the Mapbox token goes in a repo variable you set), repo Settings, approving the
public launch and any outreach sent in your name, and final say on new sources and
"needs review" items you want to look at yourself.

## Costs
GitHub Pages + Actions: free for public repos. Mapbox: see SETUP.md (5,000 map loads/month
without a card, 50,000 with one). Domain: optional, about $12/year.
