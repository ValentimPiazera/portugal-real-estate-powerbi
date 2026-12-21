from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from realestate import ine
from realestate.config import Config, load_config

ROOT = Path(__file__).resolve().parents[1]

COLUMNS = [
    "Price",
    "District",
    "City",
    "Town",
    "Type",
    "LivingArea",
    "TotalArea",
    "NumberOfBedrooms",
    "TotalRooms",
    "NumberOfBathrooms",
    "ConstructionYear",
    "EnergyCertificate",
    "EnergyEfficiencyLevel",
    "PublishDate",
]
NA = np.nan


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never call INE: a test that needs its answers passes them in."""

    def blocked(url, *args, **kwargs):
        raise ine.IneError(f"network disabled in tests: {url}")

    monkeypatch.setattr(ine, "_get_json", blocked)


@pytest.fixture
def cfg() -> Config:
    """Uses the project's real config.yaml, so the tests check the actual rules."""
    return load_config(ROOT / "config.yaml")


@pytest.fixture
def raw() -> pd.DataFrame:
    """Rows that mimic the real dataset's structure, each one testing a rule."""
    rows = [
        # 0  source A, complete apartment -> kept
        ["250000", "Lisboa", "Lisboa", "Arroios", "Apartment", "100", "100",
         "2", "3", "1", "1990", "C", "C", "2026-12-16 10:00:00"],
        # 1  source B, no living area (uses TotalArea), bedrooms from TotalRooms -> kept
        ["300000", "Porto", "Porto", "Bonfim", "House", NA, "150",
         NA, "3", "2", NA, "D", NA, NA],
        # 2  exact copy of row 0 -> removed
        ["250000", "Lisboa", "Lisboa", "Arroios", "Apartment", "100", "100",
         "2", "3", "1", "1990", "C", "C", "2026-12-16 10:00:00"],
        # 3  land -> removed (type)
        ["50000", "Faro", "Loulé", "Almancil", "Land", "1000", "1000",
         NA, NA, NA, NA, "NC", "NC", NA],
        # 4  outside Portugal -> removed
        ["150000", "Z - Fora de Portugal", "Brasil", "Brasil", "Apartment", "80", "80",
         "2", NA, "1", NA, "NC", "NC", NA],
        # 5  rental price -> removed (bounds)
        ["2500", "Faro", "Faro", "Sé", "Apartment", "60", "60",
         "1", NA, "1", NA, "C", "C", "2026-12-15 09:00:00"],
        # 6  no price -> removed (incomplete)
        [NA, "Braga", "Braga", "Sé", "House", "120", "120",
         "3", NA, "2", NA, "E", "E", NA],
        # 7  the same property as row 0, from source B -> kept, flagged as a copy
        ["250000", "Lisboa", "Lisboa", "Arroios", "Apartment", "100", "100",
         NA, "2", "1", NA, "C", NA, NA],
        # 8  Madeira, "No Certificate", 0 bathrooms and 25 bedrooms -> kept with fixes
        ["400000", "Ilha da Madeira", "Funchal", "Sé", "Apartment", "90", "90",
         "25", "4", "0", "2005", "No Certificate", "No Certificate", "2026-12-17 08:00:00"],
        # 9  Azores, name with parentheses -> kept
        ["220000", "Ilha de São Miguel", "Lagoa (São Miguel)", "Rosário", "House", "130", "200",
         "3", "4", "2", "1980", "B", "B", "2026-12-14 12:00:00"],
        # 10 living area of zero means "not reported" -> kept, uses TotalArea
        ["180000", "Évora", "Évora", "Sé", "House", "0", "120",
         "3", "4", "2", "1975", "F", "F", "2026-12-11 12:00:00"],
    ]  # fmt: skip
    df = pd.DataFrame(rows, columns=COLUMNS, dtype="object")
    # BuiltArea, row by row. 8: below the living area and 9: almost 4 times it -> emptied;
    # 10: zero -> empty, not counted
    built = ["120", NA, "120", "1000", NA, NA, NA, "120", "80", "500", "0"]
    df.insert(COLUMNS.index("TotalArea") + 1, "BuiltArea", built)
    return df.astype("string").astype(object)
