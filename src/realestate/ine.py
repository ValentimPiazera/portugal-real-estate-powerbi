"""Official sale prices from INE (Statistics Portugal), one value per municipality.

INE publishes, every quarter, the median price per m2 of the homes actually sold in the
last 12 months. Next to the asking prices of the listings, it shows how far the asking
price is from the sale price in each municipality.

The data comes from INE's public JSON service and is licensed CC BY 4.0.
"""

from __future__ import annotations

import json
from urllib.request import urlopen

import pandas as pd

URL = "https://www.ine.pt/ine/json_indicador/pindica.jsp?op=2&varcd={indicator}&lang=PT"
COLUMNS = [
    "municipality",
    "district",
    "region",
    "ine_code",
    "ine_sold_price_m2",
    "ine_period",
    "map_x",
    "map_y",
]


def fetch_sale_prices(indicator: str) -> pd.DataFrame:
    """Latest quarter of the indicator, one row per municipality.

    Values INE keeps confidential come back empty.
    """
    with urlopen(URL.format(indicator=indicator), timeout=60) as answer:
        data = json.load(answer)
    # Without a period in the URL, INE answers with the latest one: '2.º Trimestre de 2026'
    period, rows = next(iter(data[0]["Dados"].items()))
    # Municipalities have 7-character codes; shorter ones are regions and the country
    table = pd.DataFrame(
        [row for row in rows if len(row["geocod"]) == 7 and row["dim_3_t"] == "Total"]
    )
    return pd.DataFrame(
        {
            # The last 4 digits are the official municipality code, also in the map points
            "dtmn": table["geocod"].str[-4:],
            "ine_code": table["geocod"],
            "ine_sold_price_m2": pd.to_numeric(table["valor"]),
            "ine_period": f"{period[-4:]}-Q{period[0]}",
        }
    )


def municipality_table(
    names: pd.DataFrame, points: pd.DataFrame, prices: pd.DataFrame
) -> pd.DataFrame:
    """One row per municipality of the dataset, with INE's sale price and its map point.

    names: municipality, district and region, as they appear in the listings.
    points: reference/municipality_points.csv, which uses the dataset's names. Only names
    in that file are kept, so each municipality appears once, as dMunicipality needs.
    """
    return (
        names.drop_duplicates("municipality")
        .merge(points.drop(columns="region"), on="municipality")
        .merge(prices, on="dtmn", how="left")
        .sort_values(["region", "district", "municipality"])[COLUMNS]
    )
