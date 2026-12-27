"""Entry point: python -m realestate.pipeline

Flow: download from Kaggle -> check whether it changed -> clean
-> check for a suspicious change -> save snapshot -> update gold tables
-> update state and metadata.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from realestate import cleaning, ine
from realestate.aggregations import collection_summary, update_history, weekly_publications
from realestate.cleaning import clean
from realestate.config import Config, load_config
from realestate.github import show_warnings_on_run_page
from realestate.ingest import download_dataset, find_files, hash_files, read_raw
from realestate.snapshots import (
    apply_retention,
    list_snapshots,
    read_state,
    save_snapshot,
    write_state,
)

log = logging.getLogger("realestate")


class SuspiciousChangeError(RuntimeError):
    """The new collection is much smaller or larger than the last one: check the file."""


def _paths(root: Path) -> dict[str, Path]:
    data = root / "data"
    return {
        "snapshots": data / "snapshots",
        "gold": data / "gold",
        "state": data / "state.json",
    }


def _now_utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    """UTF-8 CSV with dot decimals and ISO dates: the most predictable format in Power Query."""
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8", date_format="%Y-%m-%d")


def _read_csv(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    return pd.read_csv(path, dtype={"collection_date": str})


def _log_quality(path: Path, collection_date: date, report: dict[str, int]) -> None:
    row = pd.DataFrame([{"collection_date": collection_date.isoformat(), **report}])
    history = _read_csv(path)
    if history is not None:
        history = history[history["collection_date"] != collection_date.isoformat()]
        row = pd.concat([history, row], ignore_index=True)
    row = row.fillna(0)
    counts = [c for c in row.columns if c != "collection_date"]
    row[counts] = row[counts].astype(int)
    _write_csv(row, path)


def _rules_version(cfg: Config) -> str:
    """Fingerprint of the cleaning rules: config.yaml plus the cleaning code.

    The INE settings and the map file do not change the cleaning, so they are left out:
    a new INE alias, or the folder the config was read from, keeps the same version.
    """
    rules = replace(cfg, ine_indicator=None, ine_aliases={}, map_points=None)
    code = Path(cleaning.__file__).read_text(encoding="utf-8")
    return hashlib.sha256((repr(rules) + code).encode()).hexdigest()[:12]


def _log_collection(path: Path, collection_date: date, fingerprint: str, rules: str) -> None:
    """One row per collection: which file and which rules produced it."""
    row = pd.DataFrame(
        [
            {
                "collection_date": collection_date.isoformat(),
                "file_hash": fingerprint,
                "rules_version": rules,
                "processed_at_utc": _now_utc(),
            }
        ]
    )
    history = _read_csv(path)
    if history is not None:
        history = history[history["collection_date"] != collection_date.isoformat()]
        row = pd.concat([history, row], ignore_index=True).sort_values("collection_date")
    _write_csv(row, path)


def _update_municipalities(gold: Path, cfg: Config, skip_ine: bool) -> None:
    """Rebuilds municipalities.csv: the dataset's municipalities with INE's sale prices.

    A failure at INE never stops the collection: the last values downloaded are kept.
    """
    columns = ["municipality", "district", "region"]
    files = [gold / "listings_current.csv", gold / "weekly_history.csv"]
    tables = [pd.read_csv(f, usecols=columns) for f in files if f.exists()]
    if not tables:
        return
    names = pd.concat(tables, ignore_index=True)
    path = gold / "municipalities.csv"
    prices = period = table = None
    if cfg.ine_indicator and not skip_ine:
        # Any error here, even one nobody foresaw, only keeps the last INE values
        try:
            prices, period = ine.fetch_sale_prices(cfg.ine_indicator)
            table = ine.municipality_table(names, prices, period, cfg.ine_aliases)
            log.info("INE sale prices for %s: %d municipalities", period, len(prices))
        except Exception as error:
            log.warning("Keeping the last INE values: %s", error)
            prices = period = table = None
    if table is None:
        table = ine.municipality_table(names, None, None, cfg.ine_aliases)
    old = _read_csv(path)
    if prices is None and old is not None:
        kept = old.set_index("municipality")[ine.COLUMNS[3:]]
        table = table[ine.COLUMNS[:3]].join(kept, on="municipality")
    if cfg.map_points and cfg.map_points.exists():
        points = pd.read_csv(cfg.map_points, dtype={"dtmn": str})
        table = ine.add_map_points(table, points, cfg.ine_aliases)
        without = table.loc[table["map_x"].isna(), "municipality"].tolist()
        if without:
            log.warning("Municipalities without a map point: %s", without)
    missing = table.loc[table["ine_code"].isna(), "municipality"].tolist()
    if prices is not None and missing:
        log.warning("Municipalities without a match in INE: %s", missing)
    _write_csv(table, path)


def _write_metadata(path: Path, state: dict) -> None:
    fields = [
        "dataset",
        "last_collection",
        "last_check_utc",
        "n_current_listings",
        "n_collections_in_history",
        "share_source_a",
    ]
    _write_csv(pd.DataFrame([{f: state.get(f) for f in fields}]), path)


def _count_by_source(total: int, share_a: float | None) -> dict[str, int]:
    counts = {"total": total}
    if share_a is not None:
        counts["source A"] = round(total * share_a)
        counts["source B"] = total - counts["source A"]
    return counts


def _changes(
    before: dict, now: dict, max_drop: float, max_rise: float, min_size: int = 0
) -> list[str]:
    """Groups whose size changed too much. Groups small before and now are ignored."""
    found = []
    for name in {**before, **now}:
        old, new = before.get(name, 0), now.get(name, 0)
        if max(old, new) < min_size:
            continue
        if new < old * (1 - max_drop) or new > old * (1 + max_rise):
            found.append(f"{name}: {old} -> {new}" + (f" ({new / old - 1:+.1%})" if old else ""))
    return found


def _check_change(
    current: pd.DataFrame,
    share_a: float | None,
    state: dict,
    cfg: Config,
    previous: pd.DataFrame | None = None,
) -> None:
    """Compares the listings with the last collection: total, source, district and type.

    Checking each source matters: growth in one could hide the other disappearing. And most
    districts hold less than 10% of the listings, so losing one would not show in the total.
    """
    if not state.get("n_current_listings"):
        return  # first collection: nothing to compare with
    before = _count_by_source(state["n_current_listings"], state.get("share_source_a"))
    now = _count_by_source(len(current), share_a)
    changes = _changes(before, now, cfg.max_drop, cfg.max_rise)
    for column in ("district", "property_type"):
        if previous is not None and column in previous and column in current:
            changes += _changes(
                previous[column].value_counts().to_dict(),
                current[column].value_counts().to_dict(),
                cfg.max_drop_group,
                cfg.max_rise_group,
                cfg.min_group_size,
            )
    if changes:
        raise SuspiciousChangeError(
            f"Listings changed too much since the {state.get('last_collection')} collection "
            f"(limits: -{cfg.max_drop:.0%} to +{cfg.max_rise:.0%} in total and per source, "
            f"-{cfg.max_drop_group:.0%} to +{cfg.max_rise_group:.0%} per district and type): "
            f"{'; '.join(changes)}. Nothing was written. If the change is real, run again "
            "with --accept-change (or the workflow's accept_change input)."
        )


def run(
    cfg: Config,
    root: Path,
    collection_date: date,
    local_source: Path | None = None,
    force: bool = False,
    accept_change: bool = False,
    skip_ine: bool = False,
) -> str:
    """Runs the pipeline. Returns 'updated' or 'unchanged'."""
    p = _paths(root)
    state = read_state(p["state"])
    state["dataset"] = cfg.dataset
    state["last_check_utc"] = _now_utc()

    folder = local_source if local_source else download_dataset(cfg.dataset)
    files = find_files(folder, cfg.file)
    fingerprint = hash_files(files)
    log.info("Files: %s | hash %s", [f.name for f in files], fingerprint[:12])

    unchanged = fingerprint == state.get("last_hash")
    if unchanged and force and state.get("last_collection"):
        # Same file, so it is the same collection: replace it instead of adding a new one
        collection_date = date.fromisoformat(state["last_collection"])
        log.info("Reprocessing the %s collection with the current rules.", collection_date)
    elif unchanged and not force:
        log.info(
            "Dataset unchanged since the %s collection. Nothing to do.",
            state.get("last_collection"),
        )
        write_state(p["state"], state)
        _write_metadata(p["gold"] / "metadata.csv", state)
        _update_municipalities(p["gold"], cfg, skip_ine)  # INE has its own quarterly calendar
        return "unchanged"

    listings, report = clean(read_raw(files, cfg), cfg)
    log.info("Quality: %s", report)
    if listings.empty:
        raise RuntimeError("No rows left after cleaning. Check config.yaml.")

    share_a = (listings["inferred_source"] == "A").mean() if "inferred_source" in listings else None
    if not accept_change:
        stored = list_snapshots(p["snapshots"])
        previous = pd.read_parquet(stored[-1]) if stored else None
        _check_change(listings, share_a, state, cfg, previous)

    current = listings.copy()
    current.insert(0, "collection_date", pd.Timestamp(collection_date))

    path = save_snapshot(current, p["snapshots"], collection_date)
    removed = apply_retention(p["snapshots"], cfg.snapshots_to_keep)
    log.info("Snapshot saved: %s | removed by retention: %s", path.name, [r.name for r in removed])

    gold = p["gold"]
    _write_csv(current, gold / "listings_current.csv")
    history = update_history(_read_csv(gold / "weekly_history.csv"), collection_summary(current))
    _write_csv(history, gold / "weekly_history.csv")
    _write_csv(weekly_publications(current), gold / "weekly_publications.csv")
    _log_quality(gold / "quality_log.csv", collection_date, report)
    _log_collection(gold / "collections.csv", collection_date, fingerprint, _rules_version(cfg))
    _update_municipalities(gold, cfg, skip_ine)

    state.update(
        last_hash=fingerprint,
        last_collection=collection_date.isoformat(),
        snapshots=[s.name for s in list_snapshots(p["snapshots"])],
        n_current_listings=len(current),
        n_collections_in_history=int(history["collection_date"].nunique()),
        share_source_a=None if share_a is None else round(float(share_a), 4),
    )
    write_state(p["state"], state)
    _write_metadata(gold / "metadata.csv", state)
    log.info("Gold tables updated: %d current listings", len(current))
    return "updated"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Updates the real estate data for Power BI.")
    parser.add_argument("--config", default="config.yaml", type=Path)
    parser.add_argument("--root", default=".", type=Path, help="Repository root folder.")
    parser.add_argument(
        "--local-source",
        type=Path,
        help="Use a local folder with the CSVs instead of downloading from Kaggle (for testing).",
    )
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        help="Collection date (YYYY-MM-DD). Default: today (UTC).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Process even if nothing changed. The same file replaces its own collection.",
    )
    parser.add_argument(
        "--accept-change",
        action="store_true",
        help="Accept a collection much smaller or larger than the last one (see safety).",
    )
    parser.add_argument(
        "--skip-ine",
        action="store_true",
        help="Do not download INE's sale prices (the last ones are kept).",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    show_warnings_on_run_page()
    cfg = load_config(args.config)
    collection_date = args.date or datetime.now(UTC).date()
    status = run(
        cfg,
        args.root,
        collection_date,
        args.local_source,
        args.force,
        args.accept_change,
        args.skip_ine,
    )
    log.info("Final status: %s", status)


if __name__ == "__main__":
    main()
