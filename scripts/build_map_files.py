"""Builds the two map files in reference/, both from the official boundaries.

- municipality_points.csv: one point per municipality, for the dot map.
- map_outline.csv: points along the coast, the borders and the district limits, dense
  enough to read as lines, drawn under the dot map.

Source: Carta Administrativa Oficial de Portugal (CAOP 2025), Direção-Geral do Território,
CC BY 4.0. Download the three GeoPackage files from https://geo2.dgterritorio.gov.pt/caop/
(CAOP_Continente_2025, CAOP_RAA_2025, CAOP_RAM_2025), unzip them and run:

    pip install shapely pyproj
    python scripts/build_map_files.py path/to/unzipped/folder

Each municipality point is inside its municipality (shapely's representative_point, not
the centroid, which can fall outside a curved shape). Coordinates are in km for plotting
only: the mainland keeps its real shape (PT-TM06), and the Azores and Madeira are scaled
and moved into boxes on the left, as in most maps of Portugal. They are not lat/long.
"""

from __future__ import annotations

import csv
import math
import sqlite3
import sys
from pathlib import Path

import numpy as np
import shapely
from pyproj import Transformer
from shapely import wkb
from shapely.geometry import LineString, MultiPolygon, box
from shapely.ops import unary_union

REFERENCE = Path(__file__).resolve().parents[1] / "reference"
REGION_BY_PREFIX = {"cont": "Mainland", "raa": "Azores", "ram": "Madeira"}
# The only official names the listings write differently: the pipeline joins by name
DATASET_NAMES = {"0806": "Lagoa (Algarve)", "4201": "Lagoa (São Miguel)"}
# Islands: lat/long box of the archipelago -> box on the plot (km) and scale
INSETS = {
    "Azores": {"lon": (-31.3, -24.9), "lat": (36.9, 39.8), "x": -430, "y": 110, "scale": 0.45},
    "Madeira": {"lon": (-17.3, -16.2), "lat": (32.6, 33.15), "x": -360, "y": -255, "scale": 0.8},
}
# Distance between outline points, in plot km: close enough to read as a line
SPACING = {"coast": 2.0, "district": 3.0, "frame": 3.0}
SIMPLIFY = 400  # metres in the source CRS: enough for a map 600 px wide
MIN_ISLAND_KM2 = 2  # smaller islets add points without adding shape


def _geometry(blob: bytes):
    """GeoPackage geometry: an 8-byte header, an optional envelope, then standard WKB."""
    envelope = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(blob[3] >> 1) & 7]
    return wkb.loads(bytes(blob[8 + envelope :]))


def _inset_km(region: str, lon: float, lat: float) -> tuple[float, float]:
    box_ = INSETS[region]
    km_per_degree = 111.32 * math.cos(math.radians(sum(box_["lat"]) / 2))
    x = box_["x"] + (lon - box_["lon"][0]) * km_per_degree * box_["scale"]
    y = box_["y"] + (lat - box_["lat"][0]) * 110.57 * box_["scale"]
    return x, y


def _to_plot(region: str, srs: int):
    """Function that takes a geometry from its own CRS to plot km."""
    if region == "Mainland":
        return lambda geom: shapely.transform(geom, lambda c: c / 1000)
    to_lonlat = Transformer.from_crs(srs, 4326, always_xy=True)
    box_ = INSETS[region]
    km_per_degree = 111.32 * math.cos(math.radians(sum(box_["lat"]) / 2))

    def convert(coords: np.ndarray) -> np.ndarray:
        lon, lat = to_lonlat.transform(coords[:, 0], coords[:, 1])
        x = box_["x"] + (np.asarray(lon) - box_["lon"][0]) * km_per_degree * box_["scale"]
        y = box_["y"] + (np.asarray(lat) - box_["lat"][0]) * 110.57 * box_["scale"]
        return np.column_stack([x, y])

    return lambda geom: shapely.transform(geom, convert)


def _inside_inset(region: str, srs: int, polygon) -> bool:
    """False for islands outside the inset box, such as the Selvagens south of Madeira."""
    if region == "Mainland":
        return True
    point = polygon.representative_point()
    lon, lat = Transformer.from_crs(srs, 4326, always_xy=True).transform(point.x, point.y)
    box_ = INSETS[region]
    return box_["lon"][0] <= lon <= box_["lon"][1] and box_["lat"][0] <= lat <= box_["lat"][1]


def _layer(con: sqlite3.Connection, suffix: str) -> tuple[str, str, int]:
    table, srs = next(
        con.execute(
            "SELECT table_name, srs_id FROM gpkg_geometry_columns WHERE table_name LIKE ?",
            (f"%{suffix}",),
        )
    )
    return table, REGION_BY_PREFIX[table.split("_")[0]], srs


def _points(con: sqlite3.Connection):
    table, region, srs = _layer(con, "municipios")
    plot = _to_plot(region, srs)
    for dtmn, name, blob in con.execute(f'SELECT dtmn, municipio, geom FROM "{table}"'):
        point = plot(_geometry(blob).representative_point())
        yield {
            "dtmn": dtmn,
            "municipality": DATASET_NAMES.get(dtmn, name),
            "region": region,
            "map_x": round(point.x, 1),
            "map_y": round(point.y, 1),
        }


def _sample(line, spacing: float):
    """Points along a line (or lines), one every `spacing` km."""
    parts = getattr(line, "geoms", [line])
    for part in parts:
        if part.length < spacing:  # leftovers of the cut along the coast
            continue
        steps = max(int(part.length / spacing), 1)
        for i in range(steps + 1):
            point = part.interpolate(i * part.length / steps)
            yield point.x, point.y


def _outline(con: sqlite3.Connection):
    table, region, srs = _layer(con, "distritos")
    plot = _to_plot(region, srs)
    districts = [_geometry(blob) for (blob,) in con.execute(f'SELECT geom FROM "{table}"')]
    land = unary_union(districts)
    pieces = [
        piece
        for piece in getattr(land, "geoms", [land])
        if piece.area >= MIN_ISLAND_KM2 * 1e6 and _inside_inset(region, srs, piece)
    ]
    land = MultiPolygon(pieces).simplify(SIMPLIFY)
    yield from (("coast", x, y) for x, y in _sample(plot(land.boundary), SPACING["coast"]))
    if region == "Mainland":
        # Shared limits are merged before simplifying, so each one is drawn once
        limits = unary_union([d.boundary for d in districts])
        inner = limits.difference(unary_union(districts).boundary.buffer(800))
        inner = shapely.line_merge(inner).simplify(SIMPLIFY)  # pieces -> continuous lines
        yield from (("district", x, y) for x, y in _sample(plot(inner), SPACING["district"]))


def _frames():
    for region, box_ in INSETS.items():
        (x0, y0) = _inset_km(region, box_["lon"][0], box_["lat"][0])
        (x1, y1) = _inset_km(region, box_["lon"][1], box_["lat"][1])
        frame = LineString(box(x0 - 8, y0 - 8, x1 + 8, y1 + 8).exterior.coords)
        yield from (("frame", x, y) for x, y in _sample(frame, SPACING["frame"]))


def _write(name: str, rows: list[dict]) -> None:
    path = REFERENCE / name
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} rows -> {path}")


def main(folder: str) -> None:
    REFERENCE.mkdir(exist_ok=True)
    points, outline = [], []
    for gpkg in sorted(Path(folder).rglob("*.gpkg")):
        con = sqlite3.connect(gpkg)
        points += _points(con)
        outline += _outline(con)
    points.sort(key=lambda r: r["dtmn"])
    if len({r["dtmn"] for r in points}) != len(points):
        raise SystemExit("Repeated municipality codes: check the input files")
    outline += _frames()
    _write("municipality_points.csv", points)
    _write(
        "map_outline.csv",
        [
            {"point_id": i, "layer": layer, "map_x": round(x, 1), "map_y": round(y, 1)}
            for i, (layer, x, y) in enumerate(outline, 1)
        ],
    )


if __name__ == "__main__":
    main(sys.argv[1])
