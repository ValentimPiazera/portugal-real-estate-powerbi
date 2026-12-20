# CLAUDE.md

Portfolio project: an automated pipeline (GitHub Actions) that downloads a weekly-updated Kaggle dataset of Portuguese real estate listings, cleans it and writes CSV tables that a Power BI dashboard reads from this public repository.

The owner is a data science student building a portfolio. He is learning DAX and Power BI, so explain the reasoning behind changes, not only the result. Talk to him in Brazilian Portuguese; everything committed to the repository (code, comments, docs, commit messages, column names) stays in English.

## Commands

```bash
pip install -e ".[dev]"          # install (Python 3.11+)
pytest                           # 40 tests, must stay green
ruff check . && ruff format .    # lint/format, line length 100
python -m realestate.pipeline --root /tmp/run --local-source path/to/csv_folder --date 2027-01-05
powershell -ExecutionPolicy Bypass -File scripts/capture_pages.ps1   # README screenshots (Windows, Power BI Desktop)
```

Run the pipeline locally with `--root` pointing outside the repo, so local runs never touch `data/`.

## Architecture

- `config.yaml`: every dataset-specific rule (column mapping, row filters, value replacements, valid ranges, bounds, duplicate key, drop limit, snapshot retention). Change rules here, not in code.
- `src/realestate/ingest.py`: kagglehub download, raw file hash, CSV reading.
- `src/realestate/cleaning.py`: `clean()` returns the clean DataFrame plus a report dict counting the rows affected by each step. Any new step must add its own count to the report.
- `src/realestate/aggregations.py`: `collection_summary`, `update_history`, `weekly_publications`.
- `src/realestate/snapshots.py`: Parquet snapshots, retention, `data/state.json`.
- `src/realestate/pipeline.py`: orchestration and CLI.
- `powerbi/power_query.pq`: Power Query (M) code. **Renaming or removing an output column breaks these queries and the dashboard: update this file in the same change.**
- `powerbi/portugal-real-estate.pbip`: Power BI project (model in TMDL, report). It holds its own copy of the M code in `*.SemanticModel/definition/`: change both places together. Pages: Overview, Regions, Energy, Data quality. Charts hide medians below 30 listings through the `Reliable Median Price m2` measure. New cleaning steps or energy classes must be added to `dCleaningStep` (and the `Rows Left Out` measure) or `dEnergyClass`.
- `docs/dataset_limitations.md`: dataset issues and interpretation rules. Read it before any analysis or cleaning change.

## Data flow and what not to touch

- `.github/workflows/update-data.yml` runs Mondays and Thursdays at 06:23 UTC (plus manual dispatch) and **commits to `main`**. Always `git pull --rebase` before working and before pushing.
- `data/` is written only by the workflow. Do not edit or commit files there by hand.
- `data/gold/weekly_history.csv` is the only long-term history (Kaggle keeps no old versions and only the last 4 snapshots are stored). Never delete it or regenerate it from scratch.
- If the raw file hash is unchanged, the pipeline only refreshes `metadata.csv` and `state.json`. Use `--force` (or the workflow's `force` input) to reprocess.
- If the total or either source falls by more than `safety.max_drop` since the last collection, the run fails before writing anything. Check the Kaggle file first; `--accept-drop` (workflow input `accept_drop`) accepts a real drop. `--force` does not skip this check.

## Dataset facts that drive the design

- Asking prices from portals, not sale prices.
- Two sources mixed in one file, inferred from `EnergyEfficiencyLevel` (filled = A, empty = B). Source A's price/m² is 20-30% higher within the same district. Source B has no `PublishDate` and no `NumberOfBedrooms`.
- `bedrooms` comes from `NumberOfBedrooms` in A and from `TotalRooms` in B, where it is the Portuguese T typology (T2 = 2 bedrooms, T0 = studio). In A, `TotalRooms` counts all rooms.
- About 22% of clean residential rows are the same property on two portals: flagged in `likely_copy` (the source A row is kept), never removed. Counts and the history exclude copies.
- No listing ID, so removed or repriced listings cannot be tracked.
- Very weak coverage in Viseu, Madeira and parts of the Azores. Islands appear in `District`, hence the `region` column.
- `ConstructionYear` has spikes at 1937, 1950 and 1951 (probably portal defaults); "NC" is the most common energy certificate and its meaning is undocumented.
- `bounds.price_min` stays at 10,000 € (decided on 2026-12-20): it drops the rentals mixed in, and the listings between 10,000 and 20,000 € are mostly low-priced houses (386 of 502). Changing it later would break the comparison with earlier collections.

## Conventions

- Must work with pandas 2.2 and 3.x.
- Tests load the real `config.yaml`, so a rule change usually needs a test update. `tests/conftest.py` holds raw rows that mimic the real structure, one rule per row.
- Output CSVs: UTF-8, dot decimals, ISO dates (Power Query reads them with the `en-US` culture).
- Data credit: Thomas Gaehtgens, Kaggle, MIT license (see README).

## Roadmap

1. Pipeline live: done (first collection on 2026-12-20).
2. DAX study (PL-300 path on Microsoft Learn).
3. Dashboard: model, measures and the four pages are done. A trend page waits for a few weeks of collections.
4. Publish to the Power BI Service with scheduled refresh. README screenshots: done, refresh them with the script when the pages change.
5. PL-300 exam.

Personal notes live in `personal/` and `docs/limitacoes_dataset.md`, which are git-ignored. Never commit them.
