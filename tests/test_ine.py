import io
import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from realestate import ine
from realestate.pipeline import run

ROOT = Path(__file__).resolve().parents[1]


def _row(code, name, value=None, category="Total"):
    row = {"geocod": code, "geodsg": name, "dim_3_t": category}
    return row if value is None else {**row, "valor": value}


ANSWER = [
    {
        "Dados": {
            "2.º Trimestre de 2026": [
                _row("PT", "Portugal", "2337"),  # the country: not a municipality
                _row("1A01106", "Lisboa", "5192"),
                _row("1A01106", "Lisboa", "5400", "Existentes"),  # only the total is used
                _row("1500806", "Lagoa", "3371"),
                _row("2004201", "Lagoa (R.A.A.)", "1975"),
                _row("1960907", "Guarda"),  # confidential: no value
            ]
        }
    }
]


@pytest.fixture
def ine_online(monkeypatch):
    monkeypatch.setattr(ine, "urlopen", lambda *a, **k: io.BytesIO(json.dumps(ANSWER).encode()))


def test_fetch_keeps_only_municipality_totals(ine_online):
    prices = ine.fetch_sale_prices("0012234").set_index("dtmn")
    assert prices.index.tolist() == ["1106", "0806", "4201", "0907"]
    assert prices.loc["1106", "ine_sold_price_m2"] == 5192
    assert pd.isna(prices.loc["0907", "ine_sold_price_m2"])
    assert set(prices["ine_period"]) == {"2026-Q2"}


def test_table_joins_by_official_code_and_keeps_names_unique(ine_online, cfg):
    names = pd.DataFrame(
        [
            ("Lagoa (São Miguel)", "Ilha de São Miguel", "Azores"),
            ("Lagoa (Algarve)", "Faro", "Mainland"),
            ("Porto", "Porto", "Mainland"),  # not in INE's answer: kept, without a price
            ("Porto", "Porto", "Mainland"),
            # Power BI ignores case, so this would be a duplicate key in dMunicipality
            ("PORTO", "Porto", "Mainland"),
        ],
        columns=["municipality", "district", "region"],
    )
    points = pd.read_csv(cfg.map_points, dtype={"dtmn": str})
    table = ine.municipality_table(names, points, ine.fetch_sale_prices("0012234"))
    assert table["municipality"].tolist() == ["Lagoa (São Miguel)", "Lagoa (Algarve)", "Porto"]
    assert table["ine_sold_price_m2"].tolist()[:2] == [1975, 3371]
    assert pd.isna(table["ine_sold_price_m2"].iloc[2])
    assert table["map_x"].notna().all()


def test_ine_failure_keeps_the_last_file(tmp_path, cfg, raw, ine_online, monkeypatch, capsys):
    source = tmp_path / "kaggle"
    source.mkdir()
    raw.to_csv(source / "portugal_listinigs.csv", index=False)
    path = tmp_path / "data" / "gold" / "municipalities.csv"
    run(cfg, tmp_path, date(2027, 1, 5), local_source=source)
    before = path.read_bytes()
    assert b"5192" in before

    # INE changed its answer: the collection still finishes and the run page shows a warning
    monkeypatch.setattr(ine, "urlopen", lambda *a, **k: io.BytesIO(b'[{"other": 1}]'))
    assert run(cfg, tmp_path, date(2027, 1, 12), local_source=source, force=True) == "updated"
    assert path.read_bytes() == before
    assert "::warning title=Data pipeline::Keeping the last INE values" in capsys.readouterr().out


def test_every_municipality_of_the_points_file_is_unique(cfg):
    points = pd.read_csv(cfg.map_points, dtype={"dtmn": str})
    assert len(points) == 308  # 278 mainland, 19 Azores, 11 Madeira
    assert points["dtmn"].is_unique
    assert points["municipality"].str.casefold().is_unique
    assert not points[["map_x", "map_y"]].isna().any().any()


def test_map_outline_is_light_enough_for_a_scatter_chart():
    outline = pd.read_csv(ROOT / "reference" / "map_outline.csv")
    assert set(outline["layer"]) == {"coast", "district", "frame"}
    assert outline["point_id"].is_unique
    assert len(outline) < 3500  # the scatter chart samples above that
    # the same plot frame as the municipality points and the axes of the dot map
    assert outline["map_x"].between(-450, 175).all() and outline["map_y"].between(-310, 285).all()
