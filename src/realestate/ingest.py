"""Downloading the dataset from Kaggle and reading the raw files."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pandas as pd

from realestate.config import Config

_KAGGLE_VARIABLES = ("KAGGLE_API_TOKEN", "KAGGLE_USERNAME", "KAGGLE_KEY")


def _drop_empty_credentials() -> None:
    """In GitHub Actions, a secret that was never set becomes an empty string.

    An empty variable can confuse kagglehub's authentication, so blank ones are removed.
    """
    for name in _KAGGLE_VARIABLES:
        if os.environ.get(name, None) == "":
            del os.environ[name]


def download_dataset(handle: str) -> Path:
    """Downloads the latest version of the dataset and returns the local folder."""
    if not handle or handle.startswith("OWNER/"):
        raise ValueError("Set kaggle.dataset in config.yaml before running the download.")
    _drop_empty_credentials()
    import kagglehub  # imported here so the tests do not depend on it

    return Path(kagglehub.dataset_download(handle, force_download=True))


def find_files(folder: Path, pattern: str) -> list[Path]:
    files = sorted(p for p in Path(folder).rglob(pattern) if p.is_file())
    if not files:
        raise FileNotFoundError(f"No file matching '{pattern}' found in {folder}")
    return files


def hash_files(files: list[Path]) -> str:
    """Fingerprint of the raw content: tells whether the dataset changed."""
    h = hashlib.sha256()
    for file in sorted(files, key=lambda p: p.name):
        h.update(file.name.encode())
        with file.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
    return h.hexdigest()


def read_raw(files: list[Path], cfg: Config) -> pd.DataFrame:
    parts = [
        pd.read_csv(f, sep=cfg.separator, encoding=cfg.encoding, dtype=str, low_memory=False)
        for f in files
    ]
    return pd.concat(parts, ignore_index=True)
