from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from realestate import ine
from realestate.pipeline import run

ROOT = Path(__file__).resolve().parents[1]
PERIOD = "2.º Trimestre de 2026"
META = [
    {
        "UltimoPeriodo": PERIOD,
        "Dimensoes": {
            "Categoria_Dim": [
                {  # the real shape: one key per period, all in one block
                    "Dim_Num1_S5A20261": [
                        {"categ_cod": "S5A20261", "categ_dsg": "1.º Trimestre de 2026"}
                    ],
                    "Dim_Num1_S5A20262": [{"categ_cod": "S5A20262", "categ_dsg": PERIOD}],
                },
                {"Dim_Num2_PT": [{"categ_cod": "PT", "categ_dsg": "Portugal"}]},
            ]
        },
    }
]


def _row(code, name, value=None, category="Total"):
    row = {"geocod": code, "geodsg": name, "dim_3_t": category}
    return row if value is None else {**row, "valor": value}


DATA = [
    {
        "Dados": {
            PERIOD: [
                _row("PT", "Portugal", "2337"),  # the country: not a municipality
                _row("1A01106", "Lisboa", "5192"),
                _row("1A01106", "Lisboa", "5400", "Existentes"),  # only the total is used
                _row("1500806", "Lagoa", "3371"),
                _row("2004201", "Lagoa (R.A.A.)", "1975"),
                _row("2004302", "Vila da Praia da Vitória", "1500"),
                _row("1960907", "Guarda"),  # confidential: no value
            ]
        }
    }
]


@pytest.fixture
def answers(monkeypatch):
    calls = []

    def fake(url, *args, **kwargs):
        calls.append(url)
        return META if "pindicaMeta" in url else DATA

    monkeypatch.setattr(ine, "_get_json", fake)
    return calls


def test_fetch_reads_the_latest_quarter(answers):
    prices, period = ine.fetch_sale_prices("0012234")
    assert period == "2026-Q2"
    assert "Dim1=S5A20262" in answers[1]
    assert prices["ine_code"].tolist() == ["1A01106", "1500806", "2004201", "2004302", "1960907"]
    assert prices["ine_sold_price_m2"].iloc[0] == 5192
    assert pd.isna(prices["ine_sold_price_m2"].iloc[-1])


@pytest.mark.parametrize(
    ("text", "label"), [("2.º Trimestre de 2026", "2026-Q2"), ("4.º Trimestre de 2019", "2019-Q4")]
)
def test_quarter_label(text, label):
    assert ine.quarter_label(text) == label


def test_unexpected_answer_is_an_ine_error(monkeypatch):
    monkeypatch.setattr(ine, "_get_json", lambda url, *a, **k: [{"something": "else"}])
    with pytest.raises(ine.IneError):
        ine.fetch_sale_prices("0012234")


@pytest.mark.parametrize("rows", [[["1A01106", "Lisboa"]], [{"geocod": 1106, "geodsg": None}]])
def test_unexpected_rows_are_an_ine_error(monkeypatch, rows):
    data = [{"Dados": {PERIOD: rows}}]
    monkeypatch.setattr(
        ine, "_get_json", lambda url, *a, **k: META if "pindicaMeta" in url else data
    )
    with pytest.raises(ine.IneError):
        ine.fetch_sale_prices("0012234")


def test_names_match_by_region_and_alias(answers):
    prices, period = ine.fetch_sale_prices("0012234")
    names = pd.DataFrame(
        [
            ("Lisboa", "Lisboa", "Mainland"),
            ("Lagoa (Algarve)", "Faro", "Mainland"),
            ("Lagoa (São Miguel)", "Ilha de São Miguel", "Azores"),
            ("Praia da Vitória", "Ilha Terceira", "Azores"),
            ("Guarda", "Guarda", "Mainland"),
            ("Nowhere", "Lisboa", "Mainland"),
        ],
        columns=["municipality", "district", "region"],
    )
    table = ine.municipality_table(
        names, prices, period, {"Praia da Vitória": "Vila da Praia da Vitória"}
    )
    codes = dict(zip(table["municipality"], table["ine_code"], strict=True))
    assert codes["Lagoa (Algarve)"] == "1500806"
    assert codes["Lagoa (São Miguel)"] == "2004201"
    assert codes["Praia da Vitória"] == "2004302"
    assert pd.isna(codes["Nowhere"])
    guarda = table[table["municipality"] == "Guarda"].iloc[0]
    assert guarda["ine_code"] == "1960907" and pd.isna(guarda["ine_sold_price_m2"])
    assert set(table["ine_period"]) == {"2026-Q2"}


def _write_source(folder, raw):
    folder.mkdir(parents=True, exist_ok=True)
    raw.to_csv(folder / "portugal_listinigs.csv", index=False)


def test_names_that_differ_only_in_case_become_one_row(caplog):
    # Power BI ignores case, so two spellings would be a duplicate key in dMunicipality
    names = pd.DataFrame(
        [
            ("Vila Nova de Gaia", "Porto", "Mainland"),
            ("Vila Nova De Gaia", "Porto", "Mainland"),
            ("Porto", "Porto", "Mainland"),
        ],
        columns=["municipality", "district", "region"],
    )
    table = ine.municipality_table(names, None, None, {})
    assert table["municipality"].tolist() == ["Porto", "Vila Nova de Gaia"]
    assert "Vila Nova De Gaia" in caplog.text


def test_pipeline_writes_municipalities_and_survives_ine_failures(tmp_path, cfg, raw, monkeypatch):
    source = tmp_path / "kaggle"
    _write_source(source, raw)
    path = tmp_path / "data" / "gold" / "municipalities.csv"

    # INE out of reach on the first run: the table exists, without prices
    run(cfg, tmp_path, date(2027, 1, 5), local_source=source)
    first = pd.read_csv(path)
    assert set(first["municipality"]) == {
        "Lisboa",
        "Porto",
        "Évora",
        "Funchal",
        "Lagoa (São Miguel)",
    }
    assert first["ine_sold_price_m2"].isna().all()
    assert first["map_x"].notna().all()  # the map does not depend on INE

    # INE back on an unchanged file: the prices arrive without a new collection
    monkeypatch.setattr(
        ine, "_get_json", lambda url, *a, **k: META if "pindicaMeta" in url else DATA
    )
    assert run(cfg, tmp_path, date(2027, 1, 8), local_source=source) == "unchanged"
    second = pd.read_csv(path).set_index("municipality")
    assert second.loc["Lisboa", "ine_sold_price_m2"] == 5192
    assert second.loc["Lagoa (São Miguel)", "ine_code"] == "2004201"

    # INE down again: the last prices are kept
    monkeypatch.setattr(
        ine, "_get_json", lambda url, *a, **k: (_ for _ in ()).throw(ine.IneError("down"))
    )
    assert run(cfg, tmp_path, date(2027, 1, 12), local_source=source, force=True) == "updated"
    third = pd.read_csv(path).set_index("municipality")
    assert third.loc["Lisboa", "ine_sold_price_m2"] == 5192
    assert third.loc["Lisboa", "ine_period"] == "2026-Q2"

    # An error nobody foresaw, after INE answered, still keeps the last prices
    monkeypatch.setattr(
        ine, "_get_json", lambda url, *a, **k: META if "pindicaMeta" in url else DATA
    )
    original = ine.municipality_table

    def broken_with_prices(names, prices, *args):
        if prices is not None:
            raise ZeroDivisionError("a bug nobody foresaw")
        return original(names, prices, *args)

    monkeypatch.setattr(ine, "municipality_table", broken_with_prices)
    assert run(cfg, tmp_path, date(2027, 1, 15), local_source=source, force=True) == "updated"
    fourth = pd.read_csv(path).set_index("municipality")
    assert fourth.loc["Lisboa", "ine_sold_price_m2"] == 5192


def test_skip_ine_never_calls_it(tmp_path, cfg, raw, answers):
    source = tmp_path / "kaggle"
    _write_source(source, raw)
    run(cfg, tmp_path, date(2027, 1, 5), local_source=source, skip_ine=True)
    assert answers == []


def test_map_points_use_the_name_first_and_then_the_alias():
    table = pd.DataFrame(
        [
            ("Lagoa (Algarve)", "Faro", "Mainland"),
            ("Lagoa (São Miguel)", "Ilha de São Miguel", "Azores"),
            ("Praia da Vitória", "Ilha Terceira", "Azores"),
            ("Nowhere", "Lisboa", "Mainland"),
        ],
        columns=["municipality", "district", "region"],
    )
    points = pd.DataFrame(
        [
            ("0806", "Lagoa", "Mainland", -28.7, -281.4),
            ("4201", "Lagoa", "Azores", -203.2, 151.9),
            ("4302", "Praia da Vitória", "Azores", -267.2, 201.5),
        ],
        columns=["dtmn", "municipality", "region", "map_x", "map_y"],
    )
    out = ine.add_map_points(table, points, {"Praia da Vitória": "Vila da Praia da Vitória"})
    x = dict(zip(out["municipality"], out["map_x"], strict=True))
    assert x["Lagoa (Algarve)"] == -28.7 and x["Lagoa (São Miguel)"] == -203.2
    assert x["Praia da Vitória"] == -267.2
    assert pd.isna(x["Nowhere"])


def test_every_municipality_of_the_points_file_is_unique(cfg):
    points = pd.read_csv(cfg.map_points, dtype={"dtmn": str})
    assert len(points) == 308  # 278 mainland, 19 Azores, 11 Madeira
    assert points["dtmn"].is_unique
    assert not points[["map_x", "map_y"]].isna().any().any()


def test_map_outline_is_light_enough_for_a_scatter_chart():
    outline = pd.read_csv(ROOT / "reference" / "map_outline.csv")
    assert set(outline["layer"]) == {"coast", "district", "frame"}
    assert outline["point_id"].is_unique
    assert len(outline) < 3500  # the scatter chart samples above that
    # the same plot frame as the municipality points and the axes of the dot map
    assert outline["map_x"].between(-450, 175).all() and outline["map_y"].between(-310, 285).all()
