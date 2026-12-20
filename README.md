# Portugal real estate market: automated pipeline + Power BI

A Power BI dashboard fed by a pipeline that runs on its own twice a week. It downloads the Portuguese real estate listings published on Kaggle, handles the dataset's issues, stores a summary of each collection and produces the tables that Power BI reads.

**Data:** [Real Estate Listings in Portugal](https://www.kaggle.com/datasets/luvathoms/portugal-real-estate-2024), by Thomas Gaehtgens, updated weekly on Kaggle. These are listings (asking prices) scraped from Portuguese real estate websites.

> **Project status:** this project was vibe coded (built with an AI assistant) to get it working as fast as possible. Fixes, performance improvements and new features will be made by hand in the future.

> Before analyzing, read **[docs/dataset_limitations.md](docs/dataset_limitations.md)**: the dataset mixes two sources, has about 22% of properties repeated across portals, and its regional coverage is uneven.

```
Kaggle ──(kagglehub)──> GitHub Actions (Mondays and Thursdays)
                          │  1. downloads the latest version
                          │  2. compares the hash: changed?  no → only logs the check
                          │  3. cleans and standardizes (Python/pandas)
                          │  4. saves the collection snapshot (keeps the last 4)
                          │  5. updates data/gold/*.csv (history accumulates)
                          └─ 6. commits to the repository
                                     │
Power BI Service ──(Web, https)──────┘  scheduled refresh
```

## Structure

```
├── config.yaml                  # dataset, column mapping, filters and bounds
├── docs/dataset_limitations.md  # dataset issues and interpretation rules
├── src/realestate/
│   ├── ingest.py                # download (kagglehub), hash and CSV reading
│   ├── cleaning.py              # sources, types, filters, bounds, duplicates + report
│   ├── snapshots.py             # Parquet snapshots, retention and state
│   ├── aggregations.py          # history and weekly publications
│   └── pipeline.py              # orchestration and command line
├── tests/                       # pytest (includes an end-to-end test)
├── data/
│   ├── snapshots/               # last 4 full collections (Parquet)
│   ├── gold/                    # CSVs read by Power BI
│   └── state.json               # last hash, last collection, etc.
├── powerbi/
│   ├── portugal-real-estate.pbip  # dashboard: open this file in Power BI Desktop
│   └── power_query.pq             # the same queries, commented
└── .github/workflows/
    ├── update-data.yml          # schedule
    └── ci.yml                   # ruff + pytest on every push
```

## Output tables (`data/gold/`)

| File | Grain | Purpose |
|---|---|---|
| `listings_current.csv` | 1 row per listing in the latest collection | map, filters, distributions |
| `weekly_history.csv` | collection × region × district × municipality × type × source (no copies) | change over time. **It is the only long-term history: do not delete it** |
| `weekly_publications.csv` | publication week × region × district × type | pace of new listings (source A only) |
| `quality_log.csv` | 1 row per collection | how many rows each cleaning step removed |
| `metadata.csv` | 1 row | "last update" card and the share of each source |

Columns that need attention in `listings_current.csv`:
- `inferred_source` (A/B): which data format the row came from.
- `likely_copy`: `True` when the same property already appears on another portal. **Filter it to `False` when counting properties.**
- `region`: Mainland, Azores or Madeira.

## How to run

### Locally
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
python -m realestate.pipeline         # downloads from Kaggle (public dataset, no login needed)

# or with a manually downloaded CSV
python -m realestate.pipeline --local-source path/to/folder --date 2027-01-05
```

### On GitHub
1. The repository must be **public**, so Power BI can read the files without logging in.
2. Go to **Actions > Update data > Run workflow** for the first collection.
3. The download works without credentials. If it starts failing, create a token at kaggle.com/settings and add it under **Settings > Secrets and variables > Actions** as `KAGGLE_API_TOKEN`.

If the push fails with a 403 error, go to **Settings > Actions > General > Workflow permissions** and select *Read and write permissions*.

### Power BI
1. Open `powerbi/portugal-real-estate.pbip` in Power BI Desktop and refresh. The queries are explained in `powerbi/power_query.pq`.
2. Publish to the Power BI Service. Under **Settings > Data source credentials**, use *Anonymous* authentication and *Public* privacy level.
3. Schedule the refresh a few hours after the GitHub Actions run (Mondays and Thursdays).

The report has four pages:
- **Overview:** price per m² by district and property type, and listings by price band.
- **Regions:** every district and island with its sample size, and the most and least expensive municipalities.
- **Energy:** price by energy class, alone and within the same construction period.
- **Data quality:** what the pipeline leaves out, the price gap between the two sources and the log of each collection.

Medians based on fewer than 30 listings are hidden. The model is a star schema: calendar, district, property type and energy class dimensions linked to the fact tables.

## Design decisions

- **Two sources identified.** The dataset combines two data formats with different columns and prices (source A has a price/m² 20% to 30% higher in the same region). The `inferred_source` column separates them, and the history keeps each source apart to avoid fake trends.
- **Copies flagged, not deleted.** Removing copies across portals would be an irreversible decision based on an approximate rule. Flagging them allows comparing results with and without them.
- **Aggregated history + 4 snapshots.** Since the Kaggle file accumulates listings and has no ID, storing the full dataset at every collection would repeat almost everything. The repository keeps a summary of every collection and only the last 4 full ones.
- **Hash of the raw file.** Running twice a week never creates duplicate collections: if nothing changed, only the check is logged (which also produces a commit, keeping the schedule alive, since GitHub disables schedules in public repositories after 60 days without activity).
- **A guard for the history.** If the listings of a source, or the total, fall by more than 10% since the last collection, the run fails and writes nothing: an incomplete file would look like a market drop. If the drop is real, run the workflow with `accept_drop`.
- **Sums as well as medians.** `sum_price / sum_area` gives the weighted price/m² at any aggregation level. Medians are only valid at the table's grain.
- **Auditable cleaning.** Every rule lives in `config.yaml` and every step counts the affected rows in `quality_log.csv`. In the first collection, 198,224 raw rows became 119,821 residential listings, or 93,211 unique properties.

## Limitations

The summary is in [docs/dataset_limitations.md](docs/dataset_limitations.md). The main points:
- asking prices, not sale prices;
- very weak coverage in Viseu, Madeira and part of the Azores;
- source B has no publication date;
- with no listing identifier, there is no way to know when a property leaves the market.

## Credits and data license

The data comes from the [Real Estate Listings in Portugal](https://www.kaggle.com/datasets/luvathoms/portugal-real-estate-2024) dataset by Thomas Gaehtgens, published on Kaggle under the MIT license. The files in `data/` are derived from it and keep this attribution. There is an open question, raised by another user in the dataset's Discussion tab, about whether the MIT license covers the data and about the origin of the listings. This repository is a non-commercial portfolio project. Details in [docs/dataset_limitations.md](docs/dataset_limitations.md).
