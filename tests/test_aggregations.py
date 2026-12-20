import pandas as pd
import pytest

from realestate.aggregations import collection_summary, update_history, weekly_publications


@pytest.fixture
def current() -> pd.DataFrame:
    collection = pd.Timestamp("2027-01-05")
    return pd.DataFrame(
        {
            "collection_date": [collection] * 4,
            "price": [100_000, 200_000, 200_000, 300_000],
            "area_m2": [50, 100, 100, 100],
            "price_m2": [2000, 2000, 2000, 3000],
            "property_type": ["Apartment"] * 4,
            "region": ["Mainland"] * 4,
            "district": ["Lisboa", "Lisboa", "Lisboa", "Porto"],
            "municipality": ["Lisboa", "Lisboa", "Lisboa", "Porto"],
            "inferred_source": ["A", "A", "B", "A"],
            "publish_date": pd.to_datetime(["2026-12-30", "2027-01-01", None, None]),
            "likely_copy": [False, False, True, False],
        }
    )


def test_summary_skips_copies_and_has_sums(current):
    summary = collection_summary(current)
    assert summary["n_listings"].sum() == 3  # the copy is left out
    lisbon = summary[summary["district"] == "Lisboa"]
    a, b = (lisbon[lisbon["inferred_source"] == s].iloc[0] for s in ("A", "B"))
    assert a["sum_price"] / a["sum_area"] == pytest.approx(2000)
    # Source B only has a copy here: no unique listing, but it stays visible with copies
    assert (b["n_listings"], b["sum_price"], b["n_with_copies"]) == (0, 0, 1)
    assert b["sum_price_with_copies"] == 200_000
    assert pd.isna(b["median_price_m2"]) and b["median_price_m2_with_copies"] == 2000
    assert summary["collection_date"].unique().tolist() == ["2027-01-05"]


def test_update_history_appends_and_replaces_same_date(current):
    week1 = collection_summary(current)
    week2 = week1.assign(collection_date="2027-01-12")
    history = update_history(update_history(None, week1), week2)
    assert sorted(history["collection_date"].unique()) == ["2027-01-05", "2027-01-12"]

    redone = update_history(history, week2.assign(n_listings=99))
    assert len(redone) == len(history)
    assert (redone.loc[redone["collection_date"] == "2027-01-12", "n_listings"] == 99).all()


def test_history_from_before_the_copy_columns_stays_empty(current):
    new = collection_summary(current)
    old = new.drop(columns=[c for c in new if c.endswith("with_copies")])
    history = update_history(old.assign(collection_date="2026-12-20"), new)
    before = history[history["collection_date"] == "2026-12-20"]
    assert before["n_with_copies"].isna().all()
    assert str(history["n_with_copies"].dtype) == "Int64"  # "3" in the CSV, not "3.0"


def test_publication_weeks_start_on_monday(current):
    pub = weekly_publications(current)
    # 2026-12-30 (Wednesday) and 2027-01-01 (Friday) fall in the week of 2026-12-28
    assert pub["publication_week"].tolist() == [pd.Timestamp("2026-12-28")]
    assert pub["n_listings"].item() == 2  # rows without a date are left out
