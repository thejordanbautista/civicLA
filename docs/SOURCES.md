# Sources: how coplanla finds every project

Status key: ✅ working in the daily job · 🔎 confirmed it exists, importer not built · ❔ to check

## How it works (same for every agency)

```
1. Catalog   find everything an agency lists        → data/catalog/<agency>.json   (daily, automatic)
2. Review    new/changed items land in a queue      → data/catalog/review.json
3. Record    a reviewed project gets: official link, phase, who decides,
             a map shape, and the places it's listed for  → data/projects/<id>.json
4. Publish   build + deploy                          → the site (daily, automatic)
```
Nothing reaches the site without step 3. Meetings and deadlines then update on their own.

## Field map and ledger (read these before fetching anything)

- `data/sources/fields.json`: every source, its endpoints and layers, which of its fields map to ours,
  the cheapest change signal, whether GitHub Actions or only a browser can reach it, and known gaps.
- `data/catalog/ledger.json`: every catalog item with first/last seen, last changed, and a short hash per
  tracked field (written daily by `scripts/ledger.py`, after the catalog step).
- `data/catalog/changes.json`: only today's new / changed / missing items. This is the daily to-do list:
  nothing outside it needs a page fetch or a review.
- `data/catalog/changes-log.jsonl`: running history of those changes.

## Wide nets first (one importer covers many agencies)

| Source | Covers | Mechanic | Status |
|---|---|---|---|
| **CEQAnet** (State Clearinghouse) | Environmental reviews for nearly every agency below: notices, EIRs, comment periods, lead agency, location | **Blocked for automated use (Dec 2026):** the site moved to ceqanet.lci.ca.gov behind a bot check. Not scraped. Next step: ask the State Clearinghouse (state.clearinghouse@lci.ca.gov) for a data feed or bulk export for a public, non-commercial directory. | ⛔ |
| **CPUC proceedings** | Utility projects (SCE, SoCalGas) that need state approval | Docket search + CEQA documents for utility projects | ❔ |
| **Federal notices** | Federal reviews (NEPA), Army Corps permits | Federal Register API; USACE LA District public notices | ❔ |
| **Legistar Web API** | Meetings + agenda items for agencies that use Legistar | `webapi.legistar.com/v1/<client>/events` | ✅ code · Metro needs an access key (403) |

## Agencies (your list)

| Agency | Main source for projects | Meetings / decisions | Status |
|---|---|---|---|
| LA Metro | metro.net projects feed (`/wp-json/wp/v2/projects`): 61 projects with phase | Board via Legistar (key needed) or boardagendas.metro.net | ✅ catalog |
| Caltrans District 7 | District project pages + CEQAnet (Caltrans as lead) | Public hearings on project pages | ❔ |
| LADWP | CEQAnet (LADWP files many notices) + project pages | Board of Water and Power Commissioners agendas | 🔎 |
| Southern California Edison | CPUC proceedings + SCE project pages | CPUC decisions | ❔ |
| Port of Los Angeles | Port environmental documents page + CEQAnet | Harbor Commission agendas | ❔ |
| Port of Long Beach | Port environmental documents page + CEQAnet | Harbor Commission agendas | ❔ |
| LA World Airports (LAX, Van Nuys) | CEQAnet (LAWA is lead agency) + project pages | Board of Airport Commissioners | 🔎 |
| SoCalGas | CPUC proceedings | CPUC decisions | ❔ |
| Metropolitan Water District | CEQAnet + project pages | Board agendas | ❔ |
| LA County Public Works | County open data (ArcGIS) + project pages | Board of Supervisors | ❔ |
| SCAG | Regional plans (not single projects): list plan updates + comment periods | Regional Council agendas | ❔ |
| Metrolink (SCRRA) | Project pages + CEQAnet | Board agendas | ❔ |
| LA County Sanitation Districts | Project pages + CEQAnet | Board agendas | ❔ |
| LA Sanitation & Environment | Project pages + CEQAnet | City Council / Board of Public Works | ❔ |
| City of LA Bureau of Engineering | Project pages + CEQAnet | Board of Public Works | ❔ |
| LA City Planning | **EIR list: live** (`scripts/importers/lacity_eir.py`): every case on planning.lacity.gov/development-services/eir, with community plan area, address, Assessor parcel outlines, comment deadlines, scoping meetings; plan updates drawn as their Community Plan Areas. Still to add: hearing calendar, non-EIR cases | Planning Commissions, City Council | ✅ |
| LA County Regional Planning | Hearing calendar + case lookup + CEQAnet | Regional Planning Commission | ❔ |
| LA County Recovers (fire rebuild) | County rebuild data (permits/dashboards) | Board of Supervisors | ❔ |
| California High-Speed Rail (SoCal sections) | Project section pages + environmental documents | Authority Board | ❔ |
| South Coast AQMD | Permit public notices + rule-making hearings | Governing Board | ❔ |
| LA Building & Safety | Permit open data (LA City Socrata). Large projects only, or it floods the site | n/a (permits) | ❔ |
| LADOT | Project pages | City Council / Transportation Committee | ❔ |
| Safe, Clean Water Program (stormwater) | Program project lists | Watershed Area Steering Committees | ❔ |
| Long Beach Public Works | Project pages | City Council (check for Legistar) | ❔ |
| Hollywood Burbank Airport | Airport Authority project pages + CEQAnet | Airport Authority Commission | ❔ |
| Vernon Public Utilities | City project pages | Vernon City Council | ❔ |
| Foothill Gold Line Construction Authority | Project pages | Authority board | ❔ |
| ACE / San Gabriel Valley COG | Project pages | Governing Board | ❔ |
| Water Replenishment District | Project pages + CEQAnet | Board agendas | ❔ |
| Clean Power Alliance | Energy contracts and programs | Board agendas | ❔ |
| Burbank, Glendale, Pasadena utilities | City utility project pages | City councils / utility boards | ❔ |
| Anaheim, Riverside utilities | Outside LA County. Later, if the site expands beyond LA County | — | later |

## Private projects (data centers, colocation, energy parks)

Tracked **only through public records**: the city's agendas and decisions, CEQA documents,
AQMD permits (e.g., backup generators), utility filings, and ballot measures. Same fields
and wording as every other project (see WORDING.md). No company announcements or marketing
as a source.

| Item from your list | Public-record route |
|---|---|
| Goodman Energy Park data center (Vernon) | Vernon City Council agendas, CEQA documents, AQMD permits |
| Monterey Park data center measure | Monterey Park City Council agendas, measure text, election results |
| Colocation operators (CoreSite, Equinix, Digital Realty, Prime) | Their sites appear only when a public agency acts on one: permits, CEQA, AQMD, utility filings |

## Suggested order
1. **CEQAnet importer** (LA County). One importer, most agencies, comment deadlines included.
2. **Metro**: turn the 61-project catalog into records (shapes + places), starting with Planning/Design/Construction.
3. **Legistar**: get Metro's access key; check which other agencies use Legistar.
4. Agencies with project pages, one at a time, measured by corrections per week.
5. Agenda-only agencies (PDF agendas) last: most work per project.
