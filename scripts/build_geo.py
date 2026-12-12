"""Genera assets/provincias.geojson y assets/ccaa.geojson a partir de es-atlas (TopoJSON).

Fuente: es-atlas 0.6.0 (MIT, https://github.com/martgnz/es-atlas), límites del
Instituto Geográfico Nacional (CC BY 4.0). Los `id` son los códigos INE de provincia
y comunidad autónoma, así que el mapa se une directamente con los datos del INE.
Canarias se acerca a la península (como en los mapas oficiales) para que el mapa no quede tan ancho.

    python scripts/build_geo.py ruta/provinces.json ruta/autonomous_regions.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "assets"
CANARIAS_PROV, CANARIAS_CCAA = {"35", "38"}, {"05"}
SHIFT = (5.5, 7.0)  # grados que se mueve Canarias (lon, lat)


def decode_arcs(topo: dict) -> list[list[tuple[float, float]]]:
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:  # coordenadas cuantizadas y en diferencias
            x, y = x + dx, y + dy
            pts.append((round(x * sx + tx, 3), round(y * sy + ty, 3)))  # ~100 m: de sobra para un mapa de España
        arcs.append(pts)
    return arcs


def ring(indexes: list[int], arcs: list) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for i in indexes:
        pts = arcs[i] if i >= 0 else arcs[~i][::-1]
        out.extend(pts if not out else pts[1:])
    return [pt for i, pt in enumerate(out) if i == 0 or pt != out[i - 1]]  # sin puntos repetidos al redondear


def to_geojson(topo: dict, shift_ids: set[str]) -> dict:
    arcs = decode_arcs(topo)
    obj = next(iter(topo["objects"].values()))
    features = []
    for g in obj["geometries"]:
        if "Gibraltar" in g["properties"]["name"]:  # sin datos del INE
            continue
        polys = [g["arcs"]] if g["type"] == "Polygon" else g["arcs"]
        coords = [[ring(r, arcs) for r in poly] for poly in polys]
        if g["id"] in shift_ids:
            coords = [[[(round(x + SHIFT[0], 3), round(y + SHIFT[1], 3)) for x, y in r] for r in poly] for poly in coords]
        features.append({"type": "Feature", "id": g["id"], "properties": {"name": g["properties"]["name"]},
                         "geometry": {"type": "MultiPolygon", "coordinates": coords}})
    return {"type": "FeatureCollection", "features": features}


if __name__ == "__main__":
    prov, ccaa = (json.loads(Path(p).read_text(encoding="utf-8")) for p in sys.argv[1:3])
    ASSETS.mkdir(exist_ok=True)
    for name, topo, ids in (("provincias", prov, CANARIAS_PROV), ("ccaa", ccaa, CANARIAS_CCAA)):
        gj = to_geojson(topo, ids)
        (ASSETS / f"{name}.geojson").write_text(json.dumps(gj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(name, len(gj["features"]), sorted(f["id"] for f in gj["features"])[:5])
