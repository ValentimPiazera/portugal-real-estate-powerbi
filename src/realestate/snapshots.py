"""Storing collection snapshots and the pipeline state."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

PREFIX = "snapshot_"


def save_snapshot(df: pd.DataFrame, folder: Path, collection_date: date) -> Path:
    """Writes the collection snapshot. Running again on the same date overwrites it."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{PREFIX}{collection_date.isoformat()}.parquet"
    df.to_parquet(path, index=False, compression="zstd")
    return path


def list_snapshots(folder: Path) -> list[Path]:
    return sorted(folder.glob(f"{PREFIX}*.parquet"))


def apply_retention(folder: Path, keep: int) -> list[Path]:
    """Deletes the oldest snapshots, keeping the `keep` most recent ones."""
    files = list_snapshots(folder)
    removed = files[:-keep] if keep > 0 else []
    for file in removed:
        file.unlink()
    return removed


def read_state(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
