import math
from pathlib import Path

import pandas as pd
import pytest

from realestate.cleaning import clean, normalize_name, region_of, text_to_number
from realestate.config import ConfigError, load_config

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("450 000 €", 450_000),
        ("1.250.000", 1_250_000),
        ("1,250,000", 1_250_000),
        ("85,5", 85.5),
        ("85.5", 85.5),
        ("1.234,56", 1234.56),
        ("1,234.56", 1234.56),
        ("1.500", 1500),
        ("0.125", 0.125),
        (120, 120.0),
    ],
)
def test_text_to_number(text, expected):
    assert text_to_number(text) == pytest.approx(expected)


@pytest.mark.parametrize("text", [None, "", "on request", "-"])
def test_text_to_number_invalid_becomes_nan(text):
    assert math.isnan(text_to_number(text))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  VILA NOVA DE GAIA ", "Vila Nova de Gaia"),
        ("montemor-o-novo", "Montemor-o-Novo"),
        ("lagoa (algarve)", "Lagoa (Algarve)"),
        ("ÉVORA", "Évora"),
        # mixed case is kept: names that are already right are not touched
        ("Lagoa (São Miguel)", "Lagoa (São Miguel)"),
        ("Calheta de S. Jorge", "Calheta de S. Jorge"),
    ],
)
def test_normalize_name(text, expected):
    assert normalize_name(text) == expected


def test_normalize_name_empty():
    assert normalize_name("   ") is pd.NA
    assert normalize_name(None) is pd.NA


@pytest.mark.parametrize(
    ("district", "region"),
    [
        ("Lisboa", "Mainland"),
        ("Ilha da Madeira", "Madeira"),
        ("Ilha de Porto Santo", "Madeira"),
        ("Ilha de São Miguel", "Azores"),
        ("Ilha do Faial", "Azores"),
    ],
)
def test_region_of(district, region):
    assert region_of(district) == region


@pytest.fixture
def result(cfg, raw):
    return clean(raw, cfg)


def test_quality_report(result):
    df, report = result
    assert report["raw_rows"] == 11
    assert report["removed_exact_duplicates"] == 1
    assert report["removed_keep_type"] == 1
    assert report["removed_exclude_district"] == 1
    assert report["removed_incomplete"] == 1
    assert report["removed_out_of_bounds"] == 1
    assert report["area_m2_from_totalarea"] == 2  # one empty, one zero
    assert report["area_m2_nonpositive"] == 1
    assert report["invalidated_bedrooms"] == 1
    assert report["invalidated_bathrooms"] == 1
    assert report["invalidated_built_area_m2"] == 2  # a zero is "not reported", not counted
    assert report["final_rows"] == len(df) == 6


def test_inferred_source_and_bedrooms_by_source(result):
    df, _ = result
    porto = df[df["district"] == "Porto"].iloc[0]
    assert porto["inferred_source"] == "B"
    assert porto["bedrooms"] == 3  # TotalRooms (T typology) in source B
    assert porto["area_m2"] == 150  # taken from TotalArea

    lisbon_a = df[(df["district"] == "Lisboa") & (df["inferred_source"] == "A")].iloc[0]
    assert lisbon_a["bedrooms"] == 2  # NumberOfBedrooms in source A, not TotalRooms


def test_types_and_regions(result):
    df, _ = result
    assert set(df["property_type"]) == {"Apartment", "House"}
    assert dict(zip(df["district"], df["region"], strict=True)) == {
        "Lisboa": "Mainland",
        "Porto": "Mainland",
        "Évora": "Mainland",
        "Ilha da Madeira": "Madeira",
        "Ilha de São Miguel": "Azores",
    }


def test_invalid_values_become_empty_but_row_stays(result):
    df, _ = result
    madeira = df[df["region"] == "Madeira"].iloc[0]
    assert madeira["energy_certificate"] == "NC"
    assert pd.isna(madeira["bathrooms"])  # 0 bathrooms = not reported
    assert pd.isna(madeira["bedrooms"])  # 25 bedrooms: out of range


def test_copy_across_sources_is_flagged(result):
    df, report = result
    lisbon = df[df["district"] == "Lisboa"]
    assert len(lisbon) == 2
    assert lisbon["possible_duplicate"].all()
    copy = lisbon[lisbon["likely_copy"]]
    assert len(copy) == 1
    assert copy["inferred_source"].item() == "B"  # the source A version is kept
    assert copy["copy_type"].item() == "between_sources"
    assert report["flagged_likely_copy"] == 1
    assert report["flagged_copy_between_sources"] == 1


def test_copy_within_the_same_source_has_its_own_type(cfg, raw):
    # Row 1 again with another construction year: not an exact copy, and from the same source
    repost = raw.iloc[[1]].assign(ConstructionYear="2001")
    df, report = clean(pd.concat([raw, repost], ignore_index=True), cfg)
    porto = df[df["district"] == "Porto"]
    assert len(porto) == 2
    kept, copy = porto[~porto["likely_copy"]], porto[porto["likely_copy"]]
    assert kept["construction_year"].item() == 2001  # the more complete row is kept
    assert copy["copy_type"].item() == "within_source" and kept["copy_type"].isna().all()
    assert report["flagged_copy_within_source"] == 1
    assert report["flagged_likely_copy"] == 2


def test_kept_copy_is_the_newest_whatever_the_file_order(cfg, raw):
    old = raw.iloc[[0]].assign(PublishDate="2024-03-01 10:00:00", EnergyCertificate="D")
    undated = raw.iloc[[0]].assign(PublishDate=None, EnergyCertificate="E")
    rows = pd.concat([old, undated, raw], ignore_index=True)
    for order in (rows, rows.iloc[::-1]):
        df, _ = clean(order.reset_index(drop=True), cfg)
        kept = df[(df["district"] == "Lisboa") & ~df["likely_copy"]]
        assert kept["publish_date"].tolist() == [pd.Timestamp("2026-12-16")]
        assert kept["energy_certificate"].tolist() == ["C"]


def test_zero_living_area_uses_total_area(result):
    df, _ = result
    evora = df[df["district"] == "Évora"].iloc[0]
    assert evora["area_m2"] == 120
    assert evora["price_m2"] == 1500


def test_dates_and_price_m2(result):
    df, _ = result
    lisbon_a = df[(df["district"] == "Lisboa") & (df["inferred_source"] == "A")].iloc[0]
    assert lisbon_a["publish_date"] == pd.Timestamp("2026-12-16")
    assert lisbon_a["price_m2"] == 2500


def test_built_area_only_when_plausible(result):
    df, _ = result
    built = dict(
        zip(df["district"] + "/" + df["inferred_source"], df["built_area_m2"], strict=True)
    )
    assert built["Lisboa/A"] == 120  # 1.2 times the living area: kept
    assert pd.isna(built["Ilha da Madeira/A"])  # smaller than the living area
    assert pd.isna(built["Ilha de São Miguel/A"])  # almost 4 times it: probably the plot
    assert pd.isna(built["Évora/A"])  # zero = not reported
    lisbon_a = df[(df["district"] == "Lisboa") & (df["inferred_source"] == "A")].iloc[0]
    assert lisbon_a["price_m2_built"] == round(250000 / 120, 2)
    assert df["price_m2_built"].isna().sum() == df["built_area_m2"].isna().sum()


def test_built_area_ratio_is_checked(tmp_path):
    text = (ROOT / "config.yaml").read_text(encoding="utf-8")
    bad = text.replace("built_area_ratio: [1.0, 3.0]", "built_area_ratio: [3.0, 1.0]")
    (tmp_path / "config.yaml").write_text(bad, encoding="utf-8")
    with pytest.raises(ConfigError, match="built_area_ratio"):
        load_config(tmp_path / "config.yaml")


def test_reports_missing_column(cfg, raw):
    with pytest.raises(ConfigError, match="Available columns"):
        clean(raw.drop(columns=["LivingArea"]), cfg)
