# Provider terms review (G6)

This review separates four kinds of statement:
- **Verified:** read on the provider's official page during G6.
- **User-supplied:** stated by the account owner.
- **Interpretation:** our reading; not legal advice.
- **Open question:** needs the provider's answer.

Pages were read on 2026-12-15. Nothing here is a legal opinion.

## TomTom (routing and geocoding)

| | Statement |
|---|---|
| User-supplied | The account plan is **Freemium**. The API key's billing type is shown as **Evaluation** |
| Verified (pricing page) | Routing API: "Free 20K monthly". Geocoding API: "Free 20K monthly". Search API (previous generation): "Free 2.5K monthly" |
| Verified (Freemium FAQ) | Freemium gives a free monthly allowance per API with no credit card. When an API's allowance is used up, further requests to it are blocked until it renews. Upgrading is manual |
| Verified | The "Evaluation" billing type is described as "For contracted customers: billing based on an evaluation agreement". Evaluation (trial) projects cannot be upgraded to Pay-as-you-grow without contacting sales |
| Verified | "Never share your key publicly." RouteGuard keeps the key server-side only |
| Interpretation | It is unclear which allowance `/search/2/geocode` counts against: Geocoding (20K) or the previous-generation Search (2.5K). RouteGuard therefore budgets geocoding conservatively, at 80 per day |
| Open question | What an **Evaluation** billing type means on a Freemium account: its expiry, and whether it differs from the Freemium allowance |
| Open question | Whether a public, unauthenticated portfolio or assessment demo is permitted, and under what conditions |
| Open question | Whether TomTom routes may be shown on a non-TomTom basemap (OpenFreeMap), and the required attribution |
| Open question | Caching. RouteGuard stores no TomTom responses beyond the request |

The terms index page available to us contained no substantive terms text, so these questions remain open. **They block public deployment in G7 until the account owner confirms them** (dashboard, agreement or TomTom support). RouteGuard has not contacted TomTom.

## Open-Meteo (weather)

| | Statement |
|---|---|
| Verified | Free API limits: 600/min, 5,000/hour, 10,000/day, 300,000/month (monthly not enforced). Requests with more than 10 variables or more than 2 weeks of data count as several calls |
| Verified | Free use is for **non-commercial** purposes: private or non-profit sites without subscriptions or ads. The free tier can also be used "for evaluation and prototyping" |
| Verified | Limits apply per IP and per application. Shared cloud hosts (Render is named) may be rate-limited earlier |
| Verified | The data is CC BY 4.0, and attribution is required. RouteGuard shows "Weather data by Open-Meteo.com (CC BY 4.0)". No uptime guarantee |
| Not stated | How a multi-location request counts. RouteGuard's budgets count **locations**, a conservative internal estimate |
| Interpretation | A free, ad-free, unauthenticated demo built for a job application appears close to non-commercial or evaluation use, but the terms do not mention recruitment |
| Open question | Whether a public recruitment-assessment demo is acceptable on the free tier |

## OpenFreeMap (basemap)

| | Statement |
|---|---|
| Verified | Free, with no limits and no keys; commercial use is allowed. Attribution: "OpenFreeMap © OpenMapTiles Data from OpenStreetMap", which MapLibre shows automatically. No SLA |

## tzfpy and timezone-boundary-builder (time zones)

| | Statement |
|---|---|
| Verified (package metadata) | tzfpy is MIT-licensed. Its boundary data comes from timezone-boundary-builder (ODbL) |
| Interpretation | RouteGuard uses the data offline and does not redistribute a database. The README attribution covers notice. Whether ODbL share-alike applies to derived lookups only matters if the data is redistributed, which RouteGuard does not do |

## G7 re-check (2026-12-15)

**TomTom** (pricing, API key management, plans and the Freemium FAQ)
- *Verified:*
  - Freemium requests beyond the allowance are blocked, not charged.
  - The "Evaluation" billing type is "for contracted customers: billing based on an evaluation agreement."
- *Not stated anywhere:*
  - expiry or production restrictions for an Evaluation-labelled key on a Freemium account
  - public demos
  - display on other basemaps
  - attribution and caching rules
- *Terms page:* the terms-and-conditions page again showed no readable terms text.

**Open-Meteo** (terms and pricing)
- *Verified:*
  - Non-commercial examples: "private or non-profit websites or apps that do not have subscriptions or advertising", personal home automation, public research and educational content.
  - Commercial examples: subscriptions or advertising, "commercial products or promotional activities", and undisclosed research at commercial entities.
  - The pricing page separately says "use the free tier for evaluation and prototyping".
  - Contact for questions: info@open-meteo.com.
- *Not stated:* recruitment assessments.

**Hosting decision (the account owner's choice, G7):** synthetic-only until permission is confirmed. See [deployment.md](deployment.md). No provider has been contacted.

## Summary

| Provider | Readiness |
|---|---|
| OpenFreeMap | Confirmed for this use (verified terms) |
| tzfpy / timezone-boundary-builder | Attribution in place; no open issue for this use |
| Open-Meteo | **Partially confirmed.** Attribution is in place, but whether a recruitment demo counts as non-commercial is unconfirmed |
| TomTom | **Unresolved.** The Evaluation key label and public-demo, basemap and caching permissions need confirmation |
