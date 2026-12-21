"""Official sale prices from INE (Statistics Portugal), one value per municipality.

INE publishes, every quarter, the median price per m2 of the homes actually sold in the
last 12 months. Next to the asking prices of the listings, it shows how far the asking
price is from the sale price in each municipality.

The data comes from INE's public JSON service and is licensed CC BY 4.0.
"""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
import urllib.request

import pandas as pd

log = logging.getLogger(__name__)

BASE = "https://www.ine.pt/ine/json_indicador"
# INE codes start with 1 on the mainland, 2 in the Azores and 3 in Madeira
REGION_BY_CODE = {"1": "Mainland", "2": "Azores", "3": "Madeira"}
COLUMNS = ["municipality", "district", "region", "ine_code", "ine_sold_price_m2", "ine_period"]
MAP_COLUMNS = ["map_x", "map_y"]


class IneError(RuntimeError):
    """INE could not be reached, or answered with something unexpected."""


def _get_json(url: str, attempts: int = 3, pause: float = 5.0) -> object:
    """Downloads a JSON answer. INE refuses parallel requests, so they go one at a time."""
    request = urllib.request.Request(url, headers={"User-Agent": "portugal-real-estate-pipeline"})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                return json.loads(answer.read().decode("utf-8"))
        except (OSError, ValueError) as error:
            if attempt == attempts:
                raise IneError(f"INE did not answer {url}: {error}") from error
            time.sleep(pause)
    raise AssertionError("unreachable")


def quarter_label(text: str) -> str:
    """'2.º Trimestre de 2026' -> '2026-Q2'. Other texts are kept as they are."""
    found = re.search(r"(\d)\.\D*Trimestre de (\d{4})", text)
    return f"{found.group(2)}-Q{found.group(1)}" if found else text


def fetch_sale_prices(indicator: str) -> tuple[pd.DataFrame, str]:
    """Latest quarter of the indicator, one row per municipality.

    Returns the table (ine_code, ine_name, ine_sold_price_m2) and the quarter, as
    '2026-Q2'. Values INE keeps confidential come back empty.
    """
    meta = _get_json(f"{BASE}/pindicaMeta.jsp?varcd={indicator}&lang=PT")
    try:
        info = meta[0]
        latest = info["UltimoPeriodo"]
        # One entry per period, each with a list of one category, all in the same block
        periods = [
            category
            for block in info["Dimensoes"]["Categoria_Dim"]
            for key, categories in block.items()
            if key.startswith("Dim_Num1")
            for category in categories
        ]
        code = next(p["categ_cod"] for p in periods if p["categ_dsg"] == latest)
    except (KeyError, IndexError, StopIteration, TypeError) as error:
        raise IneError(f"Unexpected metadata for INE indicator {indicator}") from error

    data = _get_json(f"{BASE}/pindica.jsp?op=2&varcd={indicator}&Dim1={code}&lang=PT")
    try:
        rows = next(iter(data[0]["Dados"].values()))
    except (KeyError, IndexError, StopIteration, TypeError) as error:
        raise IneError(f"Unexpected data for INE indicator {indicator}") from error

    # Municipalities have 7-character codes; shorter ones are regions and the country
    try:
        table = pd.DataFrame(
            [
                {
                    "ine_code": str(row["geocod"]),
                    "ine_name": str(row["geodsg"]),
                    "ine_sold_price_m2": pd.to_numeric(row.get("valor"), errors="coerce"),
                }
                for row in rows
                if len(str(row.get("geocod", ""))) == 7 and row.get("dim_3_t") == "Total"
            ]
        )
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise IneError(f"Unexpected rows for INE indicator {indicator}") from error
    if table.empty:
        raise IneError(f"INE indicator {indicator} has no municipalities for {latest}")
    return table, quarter_label(latest)


def match_key(name: str) -> str:
    """Name without accents, case or text in parentheses: 'Lagoa (R.A.A.)' -> 'lagoa'.

    The region tells apart the municipalities that share a name, such as the two Lagoas.
    """
    plain = re.sub(r"\s*\(.*?\)", "", str(name))
    plain = unicodedata.normalize("NFKD", plain).encode("ascii", "ignore").decode()
    return " ".join(plain.lower().split())


def municipality_table(
    names: pd.DataFrame,
    prices: pd.DataFrame | None,
    period: str | None,
    aliases: dict[str, str],
) -> pd.DataFrame:
    """One row per municipality of the dataset, with INE's sale price when there is one.

    names: municipality, district and region, as they appear in the listings.
    """
    out = (
        names[["municipality", "district", "region"]]
        .dropna(subset=["municipality"])
        .drop_duplicates("municipality")
    )
    # Power BI compares text ignoring case, so 'Vila Nova De Gaia' and 'Vila Nova de Gaia'
    # would be a duplicate key in dMunicipality and stop the refresh. The first spelling
    # stays; the listings with the other one still link to it.
    repeated = out["municipality"].str.casefold().duplicated()
    if repeated.any():
        log.warning(
            "Municipalities that differ only in case, first spelling kept: %s",
            out.loc[repeated, "municipality"].tolist(),
        )
    out = out[~repeated].sort_values(["region", "district", "municipality"]).reset_index(drop=True)
    if prices is None or prices.empty:
        for column in COLUMNS[3:]:
            out[column] = pd.NA
        return out[COLUMNS]

    ine = prices.assign(
        key=prices["ine_name"].map(match_key),
        region=prices["ine_code"].str[0].map(REGION_BY_CODE),
    ).drop_duplicates(["key", "region"])
    out["key"] = out["municipality"].map(lambda n: match_key(aliases.get(n, n)))
    out = out.merge(ine[["key", "region", "ine_code", "ine_sold_price_m2"]], how="left")
    out["ine_period"] = period
    return out[COLUMNS]


def add_map_points(
    table: pd.DataFrame, points: pd.DataFrame, aliases: dict[str, str]
) -> pd.DataFrame:
    """Adds map_x and map_y (km, for plotting) by name and region, like the INE match.

    The name is tried first as in the dataset, then as its alias. It does not use INE's
    code, so the map still works when INE cannot be reached.
    """
    known = points.assign(key=points["municipality"].map(match_key)).drop_duplicates(
        ["key", "region"]
    )
    pairs = set(zip(known["key"], known["region"], strict=True))

    def key(name: str, region: str) -> str:
        plain = match_key(name)
        return plain if (plain, region) in pairs else match_key(aliases.get(name, name))

    keys = [key(n, r) for n, r in zip(table["municipality"], table["region"], strict=True)]
    joined = table.assign(key=keys).merge(
        known[["key", "region", *MAP_COLUMNS]], on=["key", "region"], how="left"
    )
    return joined.drop(columns="key")
