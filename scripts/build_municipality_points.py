"""Builds reference/municipality_points.csv: one point per municipality, for the dot map.

Source: Carta Administrativa Oficial de Portugal (CAOP 2025), Direção-Geral do Território,
CC BY 4.0. Download the three GeoPackage files from https://geo2.dgterritorio.gov.pt/caop/
(CAOP_Continente_2025, CAOP_RAA_2025, CAOP_RAM_2025), unzip them and run:

    pip install shapely pyproj
    python scripts/build_municipality_points.py path/to/unzipped/folder

Each point is inside its municipality (shapely's representative_point, not the centroid,
which can fall outside a curved shape). Coordinates are in km for plotting only:
the mainland keeps its real shape (PT-TM06), and the Azores and Madeira are scaled and
moved into boxes on the left, as in most maps of Portugal. They are not lat/long.
"""

from __future__ import annotations

import csv
import math
import sqlite3
import sys
from pathlib import Path

from pyproj import Transformer
from shapely import wkb

OUTPUT = Path(__file__).resolve().parents[1] / "reference" / "municipality_points.csv"
REGION_BY_PREFIX = {"cont": "Mainland", "raa": "Azores", "ram": "Madeira"}
# Islands: lat/long box of the archipelago -> box on the plot (km) and scale
INSETS = {
    "Azores": {"lon": (-31.3, -24.9), "lat": (36.9, 39.8), "x": -430, "y": 110, "scale": 0.45},
    "Madeira": {"lon": (-17.3, -16.2), "lat": (32.6, 33.15), "x": -360, "y": -255, "scale": 0.8},
}


def _geometry(blob: bytes):
    """GeoPackage geometry: an 8-byte header, an optional envelope, then standard WKB."""
    envelope = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(blob[3] >> 1) & 7]
    return wkb.loads(bytes(blob[8 + envelope :]))


def _points(gpkg: Path):
    con = sqlite3.connect(gpkg)
    table, srs = next(
        con.execute(
            "SELECT table_name, srs_id FROM gpkg_geometry_columns "
            "WHERE table_name LIKE '%municipios'"
        )
    )
    region = REGION_BY_PREFIX[table.split("_")[0]]
    to_lonlat = Transformer.from_crs(srs, 4326, always_xy=True)
    for dtmn, name, blob in con.execute(f'SELECT dtmn, municipio, geom FROM "{table}"'):
        point = _geometry(blob).representative_point()
        if region == "Mainland":
            x, y = point.x / 1000, point.y / 1000
        else:
            lon, lat = to_lonlat.transform(point.x, point.y)
            box = INSETS[region]
            km_per_degree = 111.32 * math.cos(math.radians(sum(box["lat"]) / 2))
            x = box["x"] + (lon - box["lon"][0]) * km_per_degree * box["scale"]
            y = box["y"] + (lat - box["lat"][0]) * 110.57 * box["scale"]
        yield {
            "dtmn": dtmn,
            "municipality": name,
            "region": region,
            "map_x": round(x, 1),
            "map_y": round(y, 1),
        }


def main(folder: str) -> None:
    rows = [row for gpkg in sorted(Path(folder).rglob("*.gpkg")) for row in _points(gpkg)]
    rows.sort(key=lambda r: r["dtmn"])
    if len({r["dtmn"] for r in rows}) != len(rows):
        raise SystemExit("Repeated municipality codes: check the input files")
    OUTPUT.parent.mkdir(exist_ok=True)
    with OUTPUT.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} municipalities -> {OUTPUT}")


if __name__ == "__main__":
    main(sys.argv[1])
