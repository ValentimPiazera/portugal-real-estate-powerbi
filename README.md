# Portugal real estate: automated pipeline and Power BI dashboard

[![Update data](https://github.com/ValentimPiazera/portugal-real-estate-powerbi/actions/workflows/update-data.yml/badge.svg)](https://github.com/ValentimPiazera/portugal-real-estate-powerbi/actions/workflows/update-data.yml)
[![CI](https://github.com/ValentimPiazera/portugal-real-estate-powerbi/actions/workflows/ci.yml/badge.svg)](https://github.com/ValentimPiazera/portugal-real-estate-powerbi/actions/workflows/ci.yml)

How much have sellers been asking for homes across Portugal, and how far can the data be trusted? This project collects about 200,000 property listings, cleans them with Python, compares them with official sale prices and presents them in a five-page Power BI dashboard. The data updates itself through GitHub Actions.

> **Project status:** this project was vibe coded (built with an AI assistant) to get it working as fast as possible. Fixes, performance improvements and new features will be made by hand in the future.

![A tour of the five dashboard pages: Overview, Regions, Asking vs sold, Energy and Data quality](docs/images/tour.gif)

## What the data shows

Asking prices from the collection of 2026-12-20, with 93,389 unique residential listings:

- **Prices vary widely by district.** The median is 4,441 €/m² in the district of Lisboa and 753 €/m² in Guarda, almost six times less.
- **Apartments cost more per m² than houses, but mostly because of where they are.** The national medians are 3,576 € and 1,875 €, a ratio of 1.9. Within the same municipality, the typical ratio is 1.3.
- **Better energy classes are listed at higher prices.** Classes A+ to B- have a median of 4,016 €/m², twice that of classes E to G, and the gap is similar among buildings from 2010 or later. This is not proof of cause: location and quality also differ.
- **The two sources in the file have different price levels.** Within each of the six districts with the most listings, the median of one source is 19% to 31% higher. The reason is unknown, so trends have to be read by source.
- **Whether sellers ask more than homes sell for depends on how the area is measured.** INE divides sale prices by the gross area, walls included, while listings mostly give the living area, which is smaller. In the 92 municipalities with at least 100 listings that also give the built area, the median gap goes from −12% on the built area to +18% on the living area. Only 16% stay above the sale price on both, Lisboa (+4% to +32%) and Porto among them; in 73% the answer depends on the area. Either way it is a gap, not a negotiation margin: the listings include some old ones.
- **Many prices are not recent.** The file keeps old listings: of those with a publication date, 41% were published more than 12 months before the collection. The median of the last 12 months is 3,524 €/m², against 2,883 € for the whole file. Only one of the sources has dates, so the two figures do not cover the same listings.

These are asking prices, not sale prices, and some regions are barely covered. The [dataset limitations](docs/dataset_limitations.md) explain what can and cannot be concluded.

## The dashboard

| Asking vs sold | Regions |
|---|---|
| ![Asking vs sold page: dot map of where asking prices are above or below the sale price on both area definitions, with the gaps as ranges](docs/images/sales.png) | ![Regions page: districts with sample size, most and least expensive municipalities](docs/images/regions.png) |
| Asking prices against INE's sale prices, municipality by municipality, as a range from the built area to the living area | Every district and island, with a warning when there are too few listings |

| Energy certificate |
|---|
| ![Energy page: price by energy class and construction period](docs/images/energy.png) |
| Price by energy class, alone and within the same construction period |

| Data quality |
|---|
| ![Data quality page: rows left out by reason, price gap between sources and the log of each collection](docs/images/quality.png) |
| What the cleaning leaves out, the price gap between the two sources and the log of each collection |

To explore it, open `powerbi/portugal-real-estate.pbip` in Power BI Desktop and select **Refresh**. The data comes straight from this repository, so no account is needed (choose *Anonymous* access if asked). GitHub caches the files for a few minutes, so wait about 5 minutes after a collection: the *Data files* card on the Data quality page warns if the files come from different versions.

## How it works

```mermaid
flowchart LR
    K[Kaggle dataset] --> H{File changed?}
    H -- no --> L[Log the check]
    H -- yes --> C[Clean and standardize]
    C --> G{Suspicious change?}
    G -- yes --> X[Stop, write nothing]
    G -- no --> S[Update the CSV tables]
    S --> P[Power BI]
```

GitHub Actions runs the pipeline every Monday and Thursday and commits the result to this repository. Each run also downloads INE's latest quarter of sale prices; if INE cannot be reached, the last values are kept and the collection goes on. Warnings like that one also appear on the run's page, under Annotations.

| Output in `data/gold/` | One row per | Used for |
|---|---|---|
| `listings_current.csv` | listing in the latest collection | prices, filters and distributions |
| `weekly_history.csv` | collection, district, municipality, property type and source | change over time |
| `weekly_publications.csv` | publication week, district and property type | pace of new listings (source A only) |
| `quality_log.csv` | collection | rows affected by each cleaning step |
| `collections.csv` | collection | file and cleaning rules that produced it |
| `municipalities.csv` | municipality | INE's median sale price per m² (last 12 months), next to the asking prices |
| `metadata.csv` | file | last update and share of each source |

## Design decisions

- **Two sources, kept apart.** The file combines two formats with different columns and price levels. The pipeline labels each row in `inferred_source`, so a change in the mix is not mistaken for a change in the market. The history also keeps each source with its copies, because copies are dropped mostly from one of them.
- **Copies flagged, not deleted.** About 22% of the listings look like copies of another one. They are left out of the counts but stay in the data, because the rule is approximate. Within a source, the most recent listing of each group is the one that counts. `copy_type` separates the same listing in both sources (19,057) from repeats within one source (7,583), which can be reposts or identical units in a development.
- **Small samples hidden.** Charts and cards do not show a median based on fewer than 30 listings.
- **History protected.** The run stops before writing anything if the listings change too much since the last collection: a fall of more than 10% or a rise of more than 20% in total or in either source, or -30% to +50% in a district or property type. An incomplete file would look like a market drop, and a new source like growth. Reprocessing the same file replaces its collection instead of adding a new one.
- **Compact history.** The source file has no listing ID, so each collection is added to the history as a summary. The full listings are kept only for the latest one, and git holds the earlier versions of the file.
- **Auditable cleaning.** Every rule is in [`config.yaml`](config.yaml) and every step counts the rows it affects. In the first collection, 198,224 raw rows became 120,029 residential listings, or 93,389 without copies.

## Tech stack

Python (pandas), pytest and Ruff, GitHub Actions, Power BI (Power Query, DAX, star schema). The report is saved as a Power BI project, so the model and the pages are readable text files.

```
├── config.yaml        # cleaning rules and limits
├── src/realestate/    # pipeline: download, cleaning, INE prices, aggregations
├── tests/             # unit tests and an end-to-end test
├── data/              # output tables, written by GitHub Actions
├── powerbi/           # Power BI project and commented queries
├── reference/         # map points and outline (official boundaries)
├── scripts/           # dashboard screenshots and the map points
├── docs/              # dataset limitations and images
└── .github/workflows/ # scheduled update and CI
```

## Run it locally

Requires Python 3.11 or later. The dataset is public and downloads without an account.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
python -m realestate.pipeline --root ./output
```

To refresh the screenshots on Windows, with Power BI Desktop installed, and then the page tour at the top of this README:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/capture_pages.ps1
pip install pillow
python scripts/build_tour_gif.py
```

## License and data credits

The code is released under the [MIT license](LICENSE). That license does not cover the data.

The data comes from [Real Estate Listings in Portugal](https://www.kaggle.com/datasets/luvathoms/portugal-real-estate-2024), by Thomas Gaehtgens, published on Kaggle under the MIT license. The files in `data/` are derived from it. Another Kaggle user has asked whether that license covers the listings themselves, and the question was still open on 2026-12-20 ([details](docs/dataset_limitations.md#9-open-questions)). This is a non-commercial portfolio project.

The sale prices by municipality come from [INE, Statistics Portugal](https://www.ine.pt) (indicator 0012234, median sale price per m² in the last 12 months), under the CC BY 4.0 license. They are joined to the asking prices without changing them. INE divides by the gross private area, so the comparison is made twice, on the living area and on the built area of the same listings. The map points and the outline of the coast and the districts come from the [Carta Administrativa Oficial de Portugal (CAOP 2025)](https://www.dgterritorio.gov.pt), by Direção-Geral do Território, under the CC BY 4.0 license, simplified for the map, with the Azores and Madeira moved next to the mainland and not to scale.
