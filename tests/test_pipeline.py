from dataclasses import replace
from datetime import date

import pandas as pd

from realestate.pipeline import run


def _write_source(folder, raw):
    folder.mkdir(parents=True, exist_ok=True)
    raw.to_csv(folder / "portugal_listinigs.csv", index=False)


def test_pipeline_end_to_end(tmp_path, cfg, raw):
    cfg = replace(cfg, snapshots_to_keep=2)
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
    assert history.groupby("collection_date")["n_listings"].sum().tolist() == [4, 5, 6]

    current = pd.read_csv(gold / "listings_current.csv")
    assert len(current) == 7
    assert current["likely_copy"].sum() == 1

    assert len(pd.read_csv(gold / "quality_log.csv")) == 3
    assert (gold / "weekly_publications.csv").exists()

    meta = pd.read_csv(gold / "metadata.csv")
    assert meta["last_collection"].item() == "2027-01-19"
    assert meta["n_collections_in_history"].item() == 3
