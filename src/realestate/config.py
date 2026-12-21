"""Loading and validating config.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Union

import yaml

STANDARD_COLUMNS = (
    "listing_id",
    "price",
    "area_m2",
    "built_area_m2",
    "property_type",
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
)
REQUIRED_COLUMNS = ("price", "area_m2", "district")
NUMERIC_COLUMNS = (
    "price",
    "area_m2",
    "built_area_m2",
    "bedrooms",
    "bathrooms",
    "construction_year",
    "latitude",
    "longitude",
)
GEOGRAPHIC_COLUMNS = ("district", "municipality", "parish")
CATEGORICAL_COLUMNS = ("property_type", "energy_certificate")

# str: one column | list: first non-empty | dict: column per inferred source
Origin = Union[str, list[str], dict[str, str]]  # noqa: UP007


@dataclass(frozen=True)
class RowRule:
    column: str
    values: tuple[str, ...]


@dataclass(frozen=True)
class Bounds:
    price_min: float = 10_000
    price_max: float = 20_000_000
    area_min: float = 10
    area_max: float = 2_000
    price_m2_min: float = 100
    price_m2_max: float = 30_000


@dataclass(frozen=True)
class Config:
    dataset: str
    file: str = "*.csv"
    separator: str = ","
    encoding: str = "utf-8"
    columns: dict[str, Origin] = field(default_factory=dict)
    source_column: str | None = None
    keep: tuple[RowRule, ...] = ()
    exclude: tuple[RowRule, ...] = ()
    replace: dict[str, dict[str, str | None]] = field(default_factory=dict)
    valid_ranges: dict[str, tuple[float, float]] = field(default_factory=dict)
    built_area_ratio: tuple[float, float] | None = None
    bounds: Bounds = field(default_factory=Bounds)
    duplicate_key: tuple[str, ...] = ()
    snapshots_to_keep: int = 4
    max_drop: float = 0.10
    max_rise: float = 0.20
    max_drop_group: float = 0.30
    max_rise_group: float = 0.50
    min_group_size: int = 200
    ine_indicator: str | None = None
    ine_aliases: dict[str, str] = field(default_factory=dict)
    map_points: Path | None = None

    def source_columns_used(self) -> list[str]:
        """Every dataset column the config refers to (used for validation)."""
        used: list[str] = []
        for origin in self.columns.values():
            if isinstance(origin, str):
                used.append(origin)
            elif isinstance(origin, list):
                used.extend(origin)
            else:
                used.extend(origin.values())
        used += [r.column for r in (*self.keep, *self.exclude)]
        if self.source_column:
            used.append(self.source_column)
        return list(dict.fromkeys(used))


class ConfigError(ValueError):
    """Configuration error with a message aimed at whoever fixes the YAML."""


def _rules(items: list | None) -> tuple[RowRule, ...]:
    return tuple(
        RowRule(column=str(r["column"]), values=tuple(str(v) for v in r.get("values", [])))
        for r in (items or [])
        if r.get("column")
    )


def _origin(value: object) -> Origin | None:
    if not value:
        return None
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, dict):
        return {str(k): str(v) for k, v in value.items()}
    return str(value)


def load_config(path: str | Path = "config.yaml") -> Config:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    kaggle = data.get("kaggle") or {}
    reading = data.get("reading") or {}

    raw_columns = data.get("columns") or {}
    unknown = set(raw_columns) - set(STANDARD_COLUMNS)
    if unknown:
        raise ConfigError(
            f"Unknown names in 'columns': {sorted(unknown)}. "
            f"Accepted names: {list(STANDARD_COLUMNS)}"
        )
    columns = {k: o for k, v in raw_columns.items() if (o := _origin(v)) is not None}

    missing = [c for c in REQUIRED_COLUMNS if c not in columns]
    if missing:
        raise ConfigError(f"Map the required columns in 'columns': {missing}")

    source_column = (data.get("inferred_source") or {}).get("column") or None
    per_source = [k for k, v in columns.items() if isinstance(v, dict)]
    if per_source and not source_column:
        raise ConfigError(f"{per_source} use a column per source: set 'inferred_source.column'.")

    ranges = {
        str(k): (float(v[0]), float(v[1])) for k, v in (data.get("valid_ranges") or {}).items()
    }
    replace = {
        str(col): {str(k): (None if v is None else str(v)) for k, v in (mapping or {}).items()}
        for col, mapping in (data.get("replace_values") or {}).items()
    }

    safety = data.get("safety") or {}
    limits = {
        "max_drop": float(safety.get("max_drop", 0.10)),
        "max_drop_group": float(safety.get("max_drop_group", 0.30)),
    }
    for name, limit in limits.items():
        if not 0 <= limit < 1:
            raise ConfigError(f"'safety.{name}' must be from 0 to below 1 (0.10 = 10%): {limit}")
    for name, default in (("max_rise", 0.20), ("max_rise_group", 0.50)):
        limits[name] = float(safety.get(name, default))
        if limits[name] <= 0:
            raise ConfigError(f"'safety.{name}' must be above 0 (0.20 = 20%): {limits[name]}")

    ratio = data.get("built_area_ratio")
    if ratio is not None and not (len(ratio) == 2 and 0 < float(ratio[0]) < float(ratio[1])):
        raise ConfigError(f"'built_area_ratio' must be [low, high] with 0 < low < high: {ratio}")

    ine = data.get("ine") or {}

    return Config(
        dataset=str(kaggle.get("dataset", "")),
        file=str(kaggle.get("file", "*.csv")),
        separator=str(reading.get("separator", ",")),
        encoding=str(reading.get("encoding", "utf-8")),
        columns=columns,
        source_column=source_column,
        keep=_rules(data.get("keep_rows")),
        exclude=_rules(data.get("exclude_rows")),
        replace=replace,
        valid_ranges=ranges,
        built_area_ratio=(float(ratio[0]), float(ratio[1])) if ratio else None,
        bounds=Bounds(**(data.get("bounds") or {})),
        duplicate_key=tuple(data.get("likely_duplicate_key") or ()),
        snapshots_to_keep=int((data.get("storage") or {}).get("snapshots_to_keep", 4)),
        **limits,
        min_group_size=int(safety.get("min_group_size", 200)),
        ine_indicator=str(ine["sale_price_indicator"]) if ine.get("sale_price_indicator") else None,
        ine_aliases={str(k): str(v) for k, v in (ine.get("aliases") or {}).items()},
        # Relative to the folder of config.yaml, so it works from any working directory
        map_points=Path(path).parent / ine["map_points"] if ine.get("map_points") else None,
    )
