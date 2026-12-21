"""Standardizing and cleaning the raw listings."""

from __future__ import annotations

import math
import re

import pandas as pd

from realestate.config import (
    CATEGORICAL_COLUMNS,
    GEOGRAPHIC_COLUMNS,
    NUMERIC_COLUMNS,
    REQUIRED_COLUMNS,
    STANDARD_COLUMNS,
    Config,
    ConfigError,
)

_NON_NUMERIC = re.compile(r"[^\d,.\-]")
# Portuguese particles that stay lowercase inside place names
_PARTICLES = {"de", "da", "do", "das", "dos", "e", "o", "a"}
OUTPUT_ORDER = (
    "listing_id",
    "price",
    "area_m2",
    "price_m2",
    "built_area_m2",
    "price_m2_built",
    "property_type",
    "region",
    "district",
    "municipality",
    "parish",
    "bedrooms",
    "bathrooms",
    "construction_year",
    "energy_certificate",
    "publish_date",
    "latitude",
    "longitude",
    "inferred_source",
    "possible_duplicate",
    "likely_copy",
    "copy_type",
)
# Which row of a group of copies is kept: the first one in this order (newest date first)
KEEP_ORDER = (
    "inferred_source",
    "publish_date",
    "energy_certificate",
    "construction_year",
    "bedrooms",
    "bathrooms",
)


# ----------------------------------------------------------------------- numbers


def text_to_number(value: object) -> float:
    """Parses text such as '450 000 €', '1.250.000', '85,5' or '1,234.56' into a float.

    With a single kind of separator: if it appears more than once, or is followed by
    exactly 3 digits, it is a thousands separator; otherwise it is the decimal mark.
    """
    if value is None:
        return math.nan
    if isinstance(value, (int, float)):
        return float(value)
    s = _NON_NUMERIC.sub("", str(value))
    if s in ("", "-", ".", ","):
        return math.nan

    has_dot, has_comma = "." in s, "," in s
    if has_dot and has_comma:
        decimal = "." if s.rfind(".") > s.rfind(",") else ","
        thousands = "," if decimal == "." else "."
        s = s.replace(thousands, "").replace(decimal, ".")
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = s.split(sep)
        is_thousands = len(parts) > 2 or (len(parts[-1]) == 3 and parts[0] not in ("", "0", "-"))
        s = s.replace(sep, "") if is_thousands else s.replace(sep, ".")

    try:
        return float(s)
    except ValueError:
        return math.nan


def to_number(series: pd.Series) -> pd.Series:
    """Series version: fast path with to_numeric, manual rule only for what is left."""
    converted = pd.to_numeric(series, errors="coerce")
    pending = converted.isna() & series.notna()
    if pending.any():
        converted = converted.astype("float64")
        converted.loc[pending] = series.loc[pending].map(text_to_number)
    return converted.astype("float64")


# -------------------------------------------------------------------------- text


def _is_empty(value: object) -> bool:
    return value is None or value is pd.NA or (isinstance(value, float) and math.isnan(value))


def normalize_name(text: object) -> object:
    """Trims spaces and fixes the case only when the text is ALL upper or ALL lower case.

    'VILA NOVA DE GAIA' -> 'Vila Nova de Gaia'; 'lagoa (algarve)' -> 'Lagoa (Algarve)'.
    Mixed-case text is left as is, so acronyms and abbreviations are not broken.
    """
    if _is_empty(text):
        return pd.NA
    t = " ".join(str(text).split())
    if not t:
        return pd.NA
    if t != t.upper() and t != t.lower():
        return t

    def capitalize(word: str, first: bool) -> str:
        if not first and word in _PARTICLES:
            return word
        for i, ch in enumerate(word):
            if ch.isalpha():
                return word[:i] + ch.upper() + word[i + 1 :]
        return word

    words = []
    for i, word in enumerate(t.lower().split(" ")):
        pieces = [capitalize(p, i == 0 and j == 0) for j, p in enumerate(word.split("-"))]
        words.append("-".join(pieces))
    return " ".join(words)


def region_of(district: object) -> object:
    """Mainland, Azores or Madeira, from the dataset's 'district' name.

    The dataset uses the island name in place of the district for the autonomous regions.
    """
    if _is_empty(district):
        return pd.NA
    d = str(district).casefold()
    if not d.startswith("ilha"):
        return "Mainland"
    if "madeira" in d or "porto santo" in d:
        return "Madeira"
    return "Azores"


def _map_unique(series: pd.Series, function) -> pd.Series:
    mapping = {v: function(v) for v in series.dropna().unique()}
    return series.map(mapping).astype("string")


# ------------------------------------------------------------------------- steps


def _check_columns(raw: pd.DataFrame, cfg: Config) -> None:
    missing = [c for c in cfg.source_columns_used() if c not in raw.columns]
    if missing:
        raise ConfigError(
            f"Columns from config.yaml not found in the dataset: {missing}. "
            f"Available columns: {list(raw.columns)}"
        )


def _apply_row_rules(df: pd.DataFrame, cfg: Config, report: dict[str, int]) -> pd.DataFrame:
    for rule, keep in [(r, True) for r in cfg.keep] + [(r, False) for r in cfg.exclude]:
        values = df[rule.column].astype("string").str.strip().str.casefold()
        matches = values.isin({v.casefold() for v in rule.values}).fillna(False).astype(bool)
        stays = matches if keep else ~matches
        action = "keep" if keep else "exclude"
        report[f"removed_{action}_{rule.column.lower()}"] = int((~stays).sum())
        df = df[stays]
    return df


def _build_columns(df: pd.DataFrame, cfg: Config, report: dict[str, int]) -> pd.DataFrame:
    """Builds the standard columns from the original ones (plain, with fallback, or per source)."""
    out = pd.DataFrame(index=df.index)
    if cfg.source_column:
        raw_flag = df[cfg.source_column]
        filled = raw_flag.notna() & (raw_flag.astype("string").str.strip() != "")
        out["inferred_source"] = filled.map({True: "A", False: "B"}).astype("string")

    for standard in STANDARD_COLUMNS:
        origin = cfg.columns.get(standard)
        if origin is None:
            continue
        if isinstance(origin, str):
            out[standard] = df[origin]
        elif isinstance(origin, list):
            value = df[origin[0]]
            if standard in NUMERIC_COLUMNS:
                # A zero here means "not reported": without this it would block the fallback
                nonpositive = to_number(value) <= 0
                report[f"{standard}_nonpositive"] = int(nonpositive.sum())
                value = value.mask(nonpositive)
            for fallback in origin[1:]:
                use = value.isna() & df[fallback].notna()
                report[f"{standard}_from_{fallback.lower()}"] = int(use.sum())
                value = value.where(~use, df[fallback])
            out[standard] = value
        else:
            value = pd.Series(pd.NA, index=df.index, dtype="object")
            for source, column in origin.items():
                from_source = out["inferred_source"] == source
                value = value.where(~from_source, df[column])
            out[standard] = value
    return out.reset_index(drop=True)


def _convert_types(df: pd.DataFrame, cfg: Config, report: dict[str, int]) -> pd.DataFrame:
    for col in NUMERIC_COLUMNS:
        if col in df:
            df[col] = to_number(df[col])
    for col in GEOGRAPHIC_COLUMNS:
        if col in df:
            df[col] = _map_unique(df[col], normalize_name)
    for col in CATEGORICAL_COLUMNS:
        if col in df:
            df[col] = df[col].astype("string").str.strip().replace("", pd.NA)
    for col, mapping in cfg.replace.items():
        if col in df:
            df[col] = df[col].map(lambda v, m=mapping: m.get(v, v) if not _is_empty(v) else v)
            df[col] = df[col].astype("string")
    for col, (low, high) in cfg.valid_ranges.items():
        if col in df:
            outside = df[col].notna() & ~df[col].between(low, high)
            report[f"invalidated_{col}"] = int(outside.sum())
            df.loc[outside, col] = math.nan
    if "listing_id" in df:
        df["listing_id"] = df["listing_id"].astype("string").str.strip().replace("", pd.NA)
    if "publish_date" in df:
        dates = pd.to_datetime(df["publish_date"], errors="coerce", format="mixed", utc=True)
        df["publish_date"] = dates.dt.tz_localize(None).dt.normalize()
    return df


def _check_built_area(df: pd.DataFrame, cfg: Config, report: dict[str, int]) -> pd.DataFrame:
    """Keeps the built area only when it is plausible next to area_m2, and adds its price/m2.

    Zero means "not reported" and becomes empty without being counted, as with area_m2.
    """
    built = df["built_area_m2"].where(df["built_area_m2"] > 0)
    if cfg.built_area_ratio:
        low, high = cfg.built_area_ratio
        outside = built.notna() & ~(built / df["area_m2"]).between(low, high)
        report["invalidated_built_area_m2"] = int(outside.sum())
        built = built.mask(outside)
    df["built_area_m2"] = built
    df["price_m2_built"] = (df["price"] / built).round(2)
    return df


def clean(raw: pd.DataFrame, cfg: Config) -> tuple[pd.DataFrame, dict[str, int]]:
    """Applies deduplication, row filters, column mapping, types and bounds.

    Returns the clean DataFrame and a report of how many rows each step removed
    (or changed).
    """
    report: dict[str, int] = {"raw_rows": len(raw)}
    _check_columns(raw, cfg)

    # With no ID, only exact copies can be removed, comparing the whole original row
    if "listing_id" in cfg.columns:
        df = raw
    else:
        exact = raw.duplicated()
        report["removed_exact_duplicates"] = int(exact.sum())
        df = raw[~exact]

    df = _apply_row_rules(df, cfg, report)
    df = _build_columns(df, cfg, report)
    df = _convert_types(df, cfg, report)

    complete = df[list(REQUIRED_COLUMNS)].notna().all(axis=1)
    report["removed_incomplete"] = int((~complete).sum())
    df = df[complete].copy()

    df["price_m2"] = df["price"] / df["area_m2"]
    b = cfg.bounds
    inside = (
        df["price"].between(b.price_min, b.price_max)
        & df["area_m2"].between(b.area_min, b.area_max)
        & df["price_m2"].between(b.price_m2_min, b.price_m2_max)
    )
    report["removed_out_of_bounds"] = int((~inside).sum())
    df = df[inside].copy()

    if "listing_id" in df:
        repeated = df["listing_id"].notna() & df.duplicated("listing_id", keep="last")
        report["removed_repeated_id"] = int(repeated.sum())
        df = df[~repeated].copy()

    if "built_area_m2" in df:
        df = _check_built_area(df, cfg, report)

    df["region"] = _map_unique(df["district"], region_of)
    df["price_m2"] = df["price_m2"].round(2)
    for col in ("bedrooms", "bathrooms", "construction_year"):
        if col in df:  # nullable integers: written as "3" in the CSV, not "3.0"
            df[col] = df[col].round().astype("Int64")

    key = [c for c in cfg.duplicate_key if c in df]
    if key:
        # possible_duplicate: every row of a repeated group
        # likely_copy: all but one of them. The source A row, more complete, is kept, and then
        # the most recent one. The other columns only break ties, so that the choice does not
        # depend on the order of the rows in the file.
        df["possible_duplicate"] = df.duplicated(subset=key, keep=False)
        order = [c for c in KEEP_ORDER if c in df]
        ordered = df.sort_values(
            order, ascending=[c != "publish_date" for c in order], kind="stable"
        )
        df["likely_copy"] = ordered.duplicated(subset=key, keep="first").reindex(df.index)
        report["flagged_possible_duplicate"] = int(df["possible_duplicate"].sum())
        report["flagged_likely_copy"] = int(df["likely_copy"].sum())
        if "inferred_source" in df:
            # between_sources: the kept row came from the other source (two portals)
            # within_source: same source, so it can be a repost or another unit in a development
            kept = ordered.groupby(key, dropna=False)["inferred_source"].transform("first")
            same = df["inferred_source"] == kept.reindex(df.index)
            copy_type = pd.Series(pd.NA, index=df.index, dtype="string")
            copy_type[df["likely_copy"] & ~same] = "between_sources"
            copy_type[df["likely_copy"] & same] = "within_source"
            df["copy_type"] = copy_type
            for name in ("between_sources", "within_source"):
                report[f"flagged_copy_{name}"] = int((copy_type == name).sum())

    df = df[[c for c in OUTPUT_ORDER if c in df]].reset_index(drop=True)
    report["final_rows"] = len(df)
    return df, report
