from dataclasses import replace
from datetime import date

import pandas as pd
import pytest

from realestate.config import Bounds
from realestate.pipeline import SuspiciousChangeError, _rules_version, run


def _write_source(folder, raw):
    folder.mkdir(parents=True, exist_ok=True)
    raw.to_csv(folder / "portugal_listinigs.csv", index=False)


def test_pipeline_end_to_end(tmp_path, cfg, raw):
    cfg = replace(cfg, snapshots_to_keep=2, max_rise=1)  # with so few rows, +1 is a lot
    source = tmp_path / "kaggle"
    _write_source(source, raw)

    assert run(cfg, tmp_path, date(2027, 1, 5), local_source=source) == "updated"
    # Same file again: nothing changes
    assert run(cfg, tmp_path, date(2027, 1, 8), local_source=source) == "unchanged"

    # Two new dataset versions, each with one more listing
    for day, price in [(12, "180000"), (19, "190000")]:
        new = raw.iloc[[9]].assign(Price=price)
        raw = pd.concat([raw, new], ignore_index=True)
        _write_source(source, raw)
        assert run(cfg, tmp_path, date(2027, 1, day), local_source=source) == "updated"

    snapshots = sorted(p.name for p in (tmp_path / "data" / "snapshots").glob("*.parquet"))
    assert snapshots == ["snapshot_2027-01-12.parquet", "snapshot_2027-01-19.parquet"]

    gold = tmp_path / "data" / "gold"
    history = pd.read_csv(gold / "weekly_history.csv")
    # The history keeps all 3 collections, even with only 2 snapshots stored
    assert sorted(history["collection_date"].unique()) == ["2027-01-05", "2027-01-12", "2027-01-19"]
    assert history.groupby("collection_date")["n_listings"].sum().tolist() == [5, 6, 7]

    current = pd.read_csv(gold / "listings_current.csv")
    assert len(current) == 8
    assert current["likely_copy"].sum() == 1

    assert len(pd.read_csv(gold / "quality_log.csv")) == 3
    collections = pd.read_csv(gold / "collections.csv")
    assert collections["file_hash"].nunique() == 3  # one file per collection
    assert collections["rules_version"].nunique() == 1
    assert (gold / "weekly_publications.csv").exists()

    meta = pd.read_csv(gold / "metadata.csv")
    assert meta["last_collection"].item() == "2027-01-19"
    assert meta["n_collections_in_history"].item() == 3


def _many_rows(raw, n_a, n_b):
    """n_a listings from source A and n_b from source B, all different."""
    rows = raw.iloc[[0] * n_a + [1] * n_b].reset_index(drop=True)
    return rows.assign(Price=[str(200_000 + i) for i in range(len(rows))])


def _files(root):
    return {p: p.read_bytes() for p in (root / "data").rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    ("n_a", "n_b", "message"),
    [
        (10, 10, "total: 40 -> 20"),  # half of the file
        (50, 0, "source B: 20 -> 0"),  # source B disappears, hidden by the growth of A
        (30, 30, r"total: 40 -> 60 \(\+50.0%\)"),  # repeated blocks, or a new source
    ],
)
def test_suspicious_change_stops_before_writing(tmp_path, cfg, raw, n_a, n_b, message):
    source = tmp_path / "kaggle"
    _write_source(source, _many_rows(raw, 20, 20))
    run(cfg, tmp_path, date(2027, 1, 5), local_source=source)
    before = _files(tmp_path)

    _write_source(source, _many_rows(raw, n_a, n_b))
    with pytest.raises(SuspiciousChangeError, match=message):
        run(cfg, tmp_path, date(2027, 1, 12), local_source=source)
    # --force alone does not skip the check
    with pytest.raises(SuspiciousChangeError):
        run(cfg, tmp_path, date(2027, 1, 12), local_source=source, force=True)
    assert _files(tmp_path) == before

    accepted = run(cfg, tmp_path, date(2027, 1, 12), local_source=source, accept_change=True)
    assert accepted == "updated"


def test_missing_district_stops_even_when_the_total_barely_changes(tmp_path, cfg, raw):
    cfg = replace(cfg, min_group_size=5)
    source = tmp_path / "kaggle"
    rows = _many_rows(raw, 100, 100)
    rows.loc[:7, ["District", "City", "Town"]] = ["Faro", "Faro", "Sé"]
    _write_source(source, rows)
    run(cfg, tmp_path, date(2027, 1, 5), local_source=source)
    _write_source(source, rows.iloc[8:])  # 4% of the total, but all of Faro
    with pytest.raises(SuspiciousChangeError, match="Faro: 8 -> 0"):
        run(cfg, tmp_path, date(2027, 1, 12), local_source=source)


def test_district_that_grows_too_much_stops(tmp_path, cfg, raw):
    cfg = replace(cfg, min_group_size=5)
    source = tmp_path / "kaggle"
    rows = _many_rows(raw, 100, 100)
    rows.loc[:1, ["District", "City", "Town"]] = ["Viseu", "Viseu", "Sé"]
    _write_source(source, rows)
    run(cfg, tmp_path, date(2027, 1, 5), local_source=source)
    rows.loc[2:9, ["District", "City", "Town"]] = ["Viseu", "Viseu", "Sé"]
    _write_source(source, rows)  # the total is the same, Viseu goes from 2 to 10
    with pytest.raises(SuspiciousChangeError, match="Viseu: 2 -> 10"):
        run(cfg, tmp_path, date(2027, 1, 12), local_source=source)


def test_force_with_the_same_file_replaces_the_collection(tmp_path, cfg, raw):
    source = tmp_path / "kaggle"
    _write_source(source, raw)
    run(cfg, tmp_path, date(2027, 1, 5), local_source=source)
    new_rules = replace(cfg, bounds=replace(cfg.bounds, price_min=190_000))
    run(new_rules, tmp_path, date(2027, 1, 8), local_source=source, force=True, accept_change=True)

    gold = tmp_path / "data" / "gold"
    history = pd.read_csv(gold / "weekly_history.csv")
    assert history["collection_date"].unique().tolist() == ["2027-01-05"]
    assert history["n_listings"].sum() == 4  # the 180,000 € listing is now out of bounds
    assert pd.read_csv(gold / "collections.csv")["collection_date"].tolist() == ["2027-01-05"]


def test_small_change_is_accepted(tmp_path, cfg, raw):
    source = tmp_path / "kaggle"
    _write_source(source, _many_rows(raw, 20, 20))
    run(cfg, tmp_path, date(2027, 1, 5), local_source=source)
    _write_source(source, _many_rows(raw, 19, 19))  # 5% fewer, below the 10% limit
    assert run(cfg, tmp_path, date(2027, 1, 12), local_source=source) == "updated"


def test_rules_version_follows_only_the_cleaning_rules(cfg, tmp_path):
    version = _rules_version(cfg)
    ine_only = replace(
        cfg,
        ine_indicator="0000000",
        ine_aliases={"Praia da Vitória": "Vila da Praia da Vitória", "New": "Alias"},
        map_points=tmp_path / "elsewhere.csv",
    )
    assert _rules_version(ine_only) == version
    assert _rules_version(replace(cfg, bounds=Bounds(price_min=20_000))) != version
