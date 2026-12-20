"""Final (gold) tables read by Power BI."""

from __future__ import annotations

import pandas as pd

HISTORY_KEYS = ("region", "district", "municipality", "property_type", "inferred_source")
PUBLICATION_KEYS = ("region", "district", "property_type")


def without_copies(df: pd.DataFrame) -> pd.DataFrame:
    """Drops likely copies (listings equal in price, place, type and area), if flagged."""
    if "likely_copy" not in df:
        return df
    return df[~df["likely_copy"].astype(bool)]


def _aggregate(groups) -> pd.DataFrame:
    return groups.agg(
        n_listings=("price", "size"),
        sum_price=("price", "sum"),
        sum_area=("area_m2", "sum"),
        median_price=("price", "median"),
        median_price_m2=("price_m2", "median"),
    ).reset_index()


def collection_summary(current: pd.DataFrame) -> pd.DataFrame:
    """Summary of one collection: one row per region x district x municipality x type x source.

    The main columns leave out likely copies, so each property counts once. sum_price and
    sum_area give the weighted price/m² at any level in DAX
    (DIVIDE(SUM(sum_price), SUM(sum_area))).
    The *_with_copies columns keep every listing. Use them to compare sources: copies are
    dropped mostly from source B, so without them B depends on what source A covers.
    Medians are only valid at this table's grain: a median of medians is not a median.
    """
    keys = ["collection_date", *[c for c in HISTORY_KEYS if c in current]]
    out = _aggregate(current.groupby(keys, dropna=False, observed=True))
    out = out.drop(columns="median_price").rename(
        columns={
            "n_listings": "n_with_copies",
            "sum_price": "sum_price_with_copies",
            "sum_area": "sum_area_with_copies",
            "median_price_m2": "median_price_m2_with_copies",
        }
    )
    unique = _aggregate(without_copies(current).groupby(keys, dropna=False, observed=True))
    # Every group exists with copies, but a group made only of copies has no unique listing
    out = unique.merge(out, on=keys, how="right")
    out[["sum_price", "sum_area"]] = out[["sum_price", "sum_area"]].fillna(0)
    out["n_listings"] = out["n_listings"].fillna(0).astype("int64")
    out["collection_date"] = pd.to_datetime(out["collection_date"]).dt.strftime("%Y-%m-%d")
    return out.round({c: 2 for c in out.columns if c.startswith(("sum_area", "median"))})


def update_history(existing: pd.DataFrame | None, new: pd.DataFrame) -> pd.DataFrame:
    """Appends the collection summary to the history. Re-running the same date replaces it."""
    if existing is None or existing.empty:
        return new.reset_index(drop=True)
    new_dates = set(new["collection_date"])
    kept = existing[~existing["collection_date"].isin(new_dates)]
    out = pd.concat([kept, new], ignore_index=True)
    if "n_with_copies" in out:  # collections stored before this column existed stay empty
        out["n_with_copies"] = out["n_with_copies"].astype("Int64")
    order = ["collection_date", *[c for c in HISTORY_KEYS if c in out]]
    return out.sort_values(order).reset_index(drop=True)


def weekly_publications(current: pd.DataFrame) -> pd.DataFrame:
    """Listings per publication week (weeks start on Monday).

    Only listings with publish_date (in this dataset, none of source B) and without
    likely copies are counted.
    """
    current = without_copies(current)
    columns = ["publication_week", *[c for c in PUBLICATION_KEYS if c in current]]
    if "publish_date" not in current:
        return pd.DataFrame(columns=[*columns, "n_listings", "median_price_m2"])
    dated = current.dropna(subset=["publish_date"]).copy()
    dates = pd.to_datetime(dated["publish_date"])
    monday = dates - pd.to_timedelta(dates.dt.day_of_week, unit="D")
    dated["publication_week"] = monday.dt.normalize()
    out = (
        dated.groupby(columns, dropna=False, observed=True)
        .agg(n_listings=("price", "size"), median_price_m2=("price_m2", "median"))
        .reset_index()
    )
    return out.round({"median_price_m2": 2})
