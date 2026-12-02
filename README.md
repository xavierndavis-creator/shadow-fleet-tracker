# Shadow Fleet Tracker

An open-source intelligence project that follows the roughly 2,000 tankers on
official sanctions lists worldwide, with the fleet that moves Iranian oil as the
featured case, maps where they are heard, and keeps a public record of vessels
flagged before they were sanctioned.

## What is here

| Path | What it is |
|---|---|
| `index.html` | The public page: live map, watchlist, breakdowns, method |
| `data/vessels.json` | The watchlist: 30 designated tankers and 2 delisted, transcribed from Treasury and State Department releases |
| `data/sources.json` | The government documents the watchlist comes from |
| `data/positions.json` | Positions heard so far, written by the listener |
| `scripts/listen.py` | Listens to the aisstream.io AIS feed for watchlist vessels |
| `.github/workflows/listen.yml` | Runs the listener in back-to-back runs of nearly six hours and publishes after each run |

## How the map works

Ships broadcast their identity and position over AIS. The listener connects to
[aisstream.io](https://aisstream.io), a free feed, in back-to-back runs of nearly
six hours. It recognises a watchlist vessel by the IMO number in its broadcast,
because the IMO number stays the same when a ship is renamed or reflagged. Once
it learns which radio identity (MMSI) a vessel is using, it also follows that
vessel's position reports.

## Reading it honestly

- **Silence is not proof.** The free feed relies on shore stations, so a ship in
  open ocean is not heard even with its transponder on. A vessel "not heard" may
  be dark, or may simply be out of range.
- **Positions can be faked.** Shadow fleet vessels are known to broadcast false
  positions and false identities. A plotted point is a claim the ship made.
- **Sampling.** GitHub's scheduler sometimes leaves gaps between runs, so short gaps in a
  track can be the listener's, not the ship's. The homepage reports the real share of
  the last 7 days spent listening.
- **Allegations.** Every watchlist entry reflects a U.S. government designation,
  not an independent finding. Flags and owners are as stated on the designation
  date.

## Setup

1. Create a free API key at aisstream.io.
2. Add it to this repository as an Actions secret named `AISSTREAM_API_KEY`.
3. The listener then runs on its own. To run it at once, open the Actions tab,
   choose "Listen for watchlist vessels", and press "Run workflow".

The key is read from the secret at run time and is never stored in the repository.

## Test

```
python tests/test_listen.py
```

## Discovery layer

`discovery.html` lists vessels that are not yet sanctioned, and keeps a dated
scoreboard of which ones later were.

| Path | What it is |
|---|---|
| `scripts/discover.py` | Downloads the OpenSanctions maritime export and sorts vessels into formally sanctioned, watchlist only, or neither |
| `.github/workflows/discover.yml` | Runs it every Monday and commits the results |
| `data/candidates.csv` | Hand-flagged candidates, added only after research and review |
| `data/discovery_config.json` | Which datasets count as official sanctions lists and which as watchlists |
| `data/candidate_history.json` | First date each candidate was seen unsanctioned, and when it was later sanctioned |
| `data/identities.json` | Flags and radio identities seen for watchlist ships, with dates and sources |

Hand-flagged candidates are written as checkable facts with a source, for
example "shares ISM manager X with sanctioned vessel Y". No person's name goes
in this repository. Sanctions data from OpenSanctions is licensed CC BY-NC 4.0.

## Ship-to-ship transfer detector

`scripts/encounters.py` runs inside the listener. It keeps the latest broadcast
position of every ship in coverage and records an encounter whenever a
sanctioned or watchlist ship and another ship report positions within 400 m of
each other less than 10 minutes apart. An encounter becomes a lead only when it
is seen repeatedly over at least 20 minutes, more than 8 km from a major port
(`data/ports.json`, Natural Earth, public domain), and the other ship is a
tanker or gas carrier. Results go to `data/encounters.json` and the discovery
page. AIS proximity has innocent explanations, so every lead needs checking
against satellite imagery and ownership records before anyone calls it a
transfer.

## Coverage

The listener merges three free AIS feeds during each run:

- **aisstream.io**: volunteer shore stations worldwide (API key in the `AISSTREAM_API_KEY` secret).
- **Finland, Fintraffic Digitraffic**: Baltic Sea and Gulf of Finland, polled every five minutes. Source: Fintraffic / digitraffic.fi, license CC 4.0 BY.
- **Norway, Kystverket open AIS**: raw NMEA over TCP from Norwegian shore stations, Svalbard, Equinor offshore stations and Norwegian satellites. Norwegian Licence for Open Government Data (NLOD).

Each run log records `finland_messages`, `norway_messages` and `regional_errors`. The Norway raw feed timed out from GitHub's runners in testing (30 Nov 2026), so it is off by default; set `FEED_NORWAY=1` to try it. Norway's BarentsWatch API is the alternative but needs a free account and API client. Set `FEED_FINLAND=0` to switch Finland off.

None of these reach the Gulf of Oman or the Malaysian transfer areas. For those, `scripts/dark.py` (workflow `dark.yml`, Mondays) pulls Global Fishing Watch satellite radar detections that matched no AIS broadcast, for four boxes off Oman, Hormuz and eastern Johor, into `data/dark_detections.json`. It needs a free non-commercial token saved as the `GFW_API_TOKEN` repository secret and does nothing until one exists. Detections lag about five days and cannot identify a ship by themselves.

## Iran-linked fleet

`scripts/ofac.py` runs in the weekly discovery job. It downloads the U.S. Treasury SDN list (SDN.CSV and ALT.CSV from OFAC's Sanctions List Service, public domain) and keeps vessel entries whose programs mention IRAN, IRGC or IFSR. Ships listed only under counterterrorism (SDGT) programs are left out. Each ship's IMO number is checked against its check digit, and a registered owner is kept only when it is clearly a company. Output: `data/iran_fleet.json`.

The listener marks these ships as Iran-linked, so they get their own colour on the map, the transfer detector tags their encounters, and the homepage lists the ones heard with a check for names Treasury does not list. The radar pull also covers Kharg Island, Iran's main crude loading terminal.

## Schedule and private working state

Each listener run lasts about 5 hours 40 minutes and starts the next run when it finishes, so listening is close to continuous even though GitHub skips many scheduled triggers. An hourly schedule is kept as a backup: a trigger that arrives during a run waits in the concurrency queue. Its working state, meaning positions between commits and every close approach the transfer detector is still weighing, is kept in GitHub's Actions cache under `.state/`, which is never committed. Positions are published to git after every run. `data/encounters.json` publishes only qualified leads; rejected approaches are counted by reason but the ships are not named, since most are ordinary vessels near ports.

### Candidates waiting for a specific list

`data/candidates.csv` has an optional `awaiting` column naming one sanctions dataset, such as `us_ofac_sdn`. A candidate with it stays open until it appears on that list, even if other governments have already sanctioned it, and the scoreboard counts the days from `date_flagged` to that listing. Without it, any official list counts.

### Company leads

`data/company_leads.csv` lists owners and managers flagged by hand as likely U.S. designations, with their permanent company IMO number (from Equasis) and the date flagged. `scripts/company_leads.py` runs in the weekly discovery job, downloads Treasury's SDN list and looks for each company by that number and by name. A listing after the flag date is recorded in `data/company_leads.json` with the lead time; a company already listed on the first check is marked as such and not counted.


## Licences

- **Code** (scripts, workflows, pages): MIT licence, see [LICENSE](LICENSE).
- **Data in `data/`** keeps the licence of its source, and the MIT licence does not apply to it:
  - Sanctions data derived from [OpenSanctions](https://www.opensanctions.org/), CC BY-NC 4.0 (non-commercial use only, with attribution).
  - Positions from [Fintraffic / digitraffic.fi](https://www.digitraffic.fi/), CC 4.0 BY; positions from aisstream.io under its terms of service.
  - Radar detections from [Global Fishing Watch](https://globalfishingwatch.org/), non-commercial use with attribution.
  - U.S. Treasury SDN data is a U.S. government work in the public domain.
  - Hand-researched flags and evidence (`candidates.csv`, `company_leads.csv`) are the author's own work, published under CC BY 4.0. Registry details in them come from public registry pages read one at a time by hand.
- **Bundled libraries and fonts in `vendor/`**: Leaflet (BSD-2-Clause), MapLibre GL JS and maplibre-gl-leaflet (BSD-3-Clause), IBM Plex and Oswald (SIL Open Font License 1.1). Their licence files are in the same folders.
