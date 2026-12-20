# Portugal real estate: automated pipeline and Power BI dashboard

[![Update data](https://github.com/ValentimPiazera/portugal-real-estate-powerbi/actions/workflows/update-data.yml/badge.svg)](https://github.com/ValentimPiazera/portugal-real-estate-powerbi/actions/workflows/update-data.yml)
[![CI](https://github.com/ValentimPiazera/portugal-real-estate-powerbi/actions/workflows/ci.yml/badge.svg)](https://github.com/ValentimPiazera/portugal-real-estate-powerbi/actions/workflows/ci.yml)

How much do sellers ask for homes across Portugal, and how far can the data be trusted? This project collects about 200,000 property listings, cleans them with Python and presents them in a four-page Power BI dashboard. The data updates itself through GitHub Actions.

> **Project status:** this project was vibe coded (built with an AI assistant) to get it working as fast as possible. Fixes, performance improvements and new features will be made by hand in the future.

![Overview page: median asking price per square metre by district and property type, and listings by price band](docs/images/overview.png)

## What the data shows

Asking prices from the collection of 2026-12-20, with 93,211 unique residential listings:

- **Prices vary widely by district.** The median is 4,439 €/m² in the district of Lisboa and 753 €/m² in Guarda, almost six times less.
- **Apartments are listed at almost twice the price of houses per m²:** 3,576 € against 1,875 €.
- **Better energy classes cost more, but age changes the picture.** Classes A+ to B- have a median of 4,016 €/m², twice that of classes E to G. Among buildings from before 1960 the order breaks, and class C is more expensive than class A.
- **The source of a listing changes the price.** The file mixes two sources, and one of them is 19% to 33% more expensive in the six districts with the most listings.

These are asking prices, not sale prices, and some regions are barely covered. The [dataset limitations](docs/dataset_limitations.md) explain what can and cannot be concluded.

## The dashboard

| Regions | Energy certificate |
|---|---|
| ![Regions page: districts with sample size, most and least expensive municipalities](docs/images/regions.png) | ![Energy page: price by energy class and construction period](docs/images/energy.png) |
| Every district and island, with a warning when there are too few listings | Price by energy class, alone and within the same construction period |

| Data quality |
|---|
| ![Data quality page: rows left out by reason, price gap between sources and the log of each collection](docs/images/quality.png) |
| What the cleaning leaves out, the price gap between the two sources and the log of each collection |

To explore it, open `powerbi/portugal-real-estate.pbip` in Power BI Desktop and select **Refresh**. The data comes straight from this repository, so no account is needed (choose *Anonymous* access if asked).

## How it works

```mermaid
flowchart LR
    K[Kaggle dataset] --> H{File changed?}
    H -- no --> L[Log the check]
    H -- yes --> C[Clean and standardize]
    C --> G{Suspicious drop?}
    G -- yes --> X[Stop, write nothing]
    G -- no --> S[Save snapshot and CSV tables]
    S --> P[Power BI]
```

GitHub Actions runs the pipeline every Monday and Thursday and commits the result to this repository.

| Output in `data/gold/` | One row per | Used for |
|---|---|---|
| `listings_current.csv` | listing in the latest collection | prices, filters and distributions |
| `weekly_history.csv` | collection, district, municipality, property type and source | change over time |
| `weekly_publications.csv` | publication week, district and property type | pace of new listings (source A only) |
| `quality_log.csv` | collection | rows affected by each cleaning step |
| `metadata.csv` | file | last update and share of each source |

## Design decisions

- **Two sources, kept apart.** The file combines two formats with different columns and price levels. The pipeline labels each row in `inferred_source`, so a change in the mix is not mistaken for a change in the market.
- **Copies flagged, not deleted.** About 22% of the listings look like copies of another one. They are marked in `likely_copy` and left out of the counts, but the rule is approximate, so the rows stay available.
- **Small samples hidden.** Charts do not show a median based on fewer than 30 listings.
- **History protected.** If the listings fall by more than 10% in a collection, in total or in either source, the run stops before writing anything. An incomplete file would look like a market drop.
- **Compact history.** The source file has no listing ID, so each collection is stored as a summary, and only the last four are kept in full.
- **Auditable cleaning.** Every rule is in [`config.yaml`](config.yaml) and every step counts the rows it affects. In the first collection, 198,224 raw rows became 119,821 residential listings, or 93,211 without copies.

## Tech stack

Python (pandas, PyArrow), pytest and Ruff, GitHub Actions, Power BI (Power Query, DAX, star schema). The report is saved as a Power BI project, so the model and the pages are readable text files.

```
├── config.yaml        # cleaning rules and limits
├── src/realestate/    # pipeline: download, cleaning, aggregations, snapshots
├── tests/             # unit tests and an end-to-end test
├── data/              # output tables, written by GitHub Actions
├── powerbi/           # Power BI project and commented queries
├── scripts/           # dashboard screenshots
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

To refresh the screenshots on Windows, with Power BI Desktop installed:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/capture_pages.ps1
```

## License and data credits

The code is released under the [MIT license](LICENSE). That license does not cover the data.

The data comes from [Real Estate Listings in Portugal](https://www.kaggle.com/datasets/luvathoms/portugal-real-estate-2024), by Thomas Gaehtgens, published on Kaggle under the MIT license. The files in `data/` are derived from it. Another Kaggle user has asked whether that license covers the listings themselves, and the question was still open on 2026-12-20 ([details](docs/dataset_limitations.md#9-open-questions)). This is a non-commercial portfolio project.
