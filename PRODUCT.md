# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- General public: curious readers with no shipping or sanctions background who want to understand what the shadow fleet is and what the tracker has found.
- Hiring and fellowship reviewers: State Department, internship and fellowship readers who see the site as a portfolio piece by its author, an international relations student aiming for the U.S. Foreign Service (economic cone).

Both audiences need the findings to make sense without prior knowledge of AIS, Equasis or OFAC terms.

## Product Purpose

A public open-source intelligence tracker for sanctioned oil tankers worldwide, with Iran's fleet as the featured case. It listens to public ship-position feeds, records where sanctioned tankers are heard, flags possible ship-to-ship transfers, and keeps a dated list of ships and companies it judges likely to be designated. Success means a reader leaves understanding what was found and trusting how it was found.

## Positioning

Flags before sanctions: the tracker names ships and shell companies as likely designations before the U.S. Treasury lists them, and keeps a dated record (date flagged, date listed) so the lead time can be checked afterward. This is the claim the site should foreground.

## Operating Context

- Data runs automatically on GitHub Actions: an hourly listener (aisstream, Finland Digitraffic), a weekly Global Fishing Watch radar pull for dark ships, OFAC SDN imports for Iran's fleet, and a company-leads check against the SDN list.
- Manual research (Equasis registry pages, Copernicus satellite imagery) feeds the candidate and company-lead files by hand.
- Pages: `index.html` (map, global figures, Iran feature) and `discovery.html` (candidates, company leads, encounters).

## Capabilities and Constraints

- Static site on GitHub Pages; plain HTML, CSS and JavaScript, Leaflet map. No server.
- Only qualified encounters are published; unqualified approaches are counted, not shown.
- No individual people's names anywhere: ships and companies only.
- Third-party data carries its attribution (Fintraffic CC 4.0 BY, Global Fishing Watch, OpenStreetMap and map tile credits).
- Undecided: how much Equasis-derived detail stays public depends on Equasis's reply to a permission request.

## Brand Commitments

- Name: Shadow Fleet Tracker.
- Must read as serious and credible, fit for a resume and a Foreign Service application. No gimmicks.

## Evidence on Hand

- `data/candidates.csv`: hand-checked candidate vessels with evidence and scores.
- `data/company_leads.csv` and `data/company_leads.json`: company leads with date flagged and SDN match status.
- `data/iran_fleet.json`: Iran-linked vessels from the OFAC SDN list.
- `data/network_matches.json`: links between flagged companies and sanctioned vessels.
- Encounter, position and dark-ship outputs written by the workflows.
- No testimonials, press coverage or endorsements exist; do not invent any.

## Product Principles

1. Lead with the finding, then show the method that supports it.
2. Every claim on the page traces to a dated, named source.
3. Explain terms in plain language for readers new to the subject.
4. Restraint over drama: the evidence carries the weight, not the styling.
5. Companies and ships, never people.
