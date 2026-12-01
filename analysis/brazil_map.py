"""
Contorno dos estados brasileiros para o mapa do site (src/data/brazil-geo.json, ~100 kB),
a partir da malha municipal do IBGE (exploratory/instituições GIS/BR_Municipios_2024.shp, ~290 MB).

Os municípios são unidos por estado e as divisas simplificadas como uma cobertura
(shapely.coverage_simplify): cada divisa é simplificada uma única vez para os dois
estados, sem frestas nem sobreposições. Ilhas pequenas são descartadas.

    python analysis/brazil_map.py
"""
import json
from pathlib import Path

import geopandas as gpd
import shapely

ROOT = Path(__file__).resolve().parents[1]
SHP = ROOT / "exploratory" / "instituições GIS" / "BR_Municipios_2024.shp"
OUT = ROOT / "src" / "data" / "brazil-geo.json"

TOLERANCE = 0.03  # graus (~3 km)
MIN_AREA = 0.01   # graus²: ilhas menores são descartadas
DIGITS = 3

mun = gpd.read_file(SHP, columns=["SIGLA_UF", "NM_UF"])
uf = mun.dissolve(by=["SIGLA_UF", "NM_UF"]).reset_index()
geoms = shapely.coverage_simplify(shapely.make_valid(uf.geometry.values), TOLERANCE)


def parts(g):
    polys = list(g.geoms) if g.geom_type == "MultiPolygon" else [g]
    big = max(polys, key=lambda p: p.area)
    return [p for p in polys if p.area >= MIN_AREA or p is big]


def ring(r):
    return [[round(x, DIGITS), round(y, DIGITS)] for x, y in r.coords]


features = []
for (_, row), g in zip(uf.iterrows(), geoms):
    polys = [[ring(p.exterior)] + [ring(h) for h in p.interiors if shapely.Polygon(h).area >= MIN_AREA]
             for p in parts(g)]
    features.append({"type": "Feature", "properties": {"name": row.NM_UF, "uf": row.SIGLA_UF},
                     "geometry": {"type": "MultiPolygon", "coordinates": polys}})

OUT.write_text(json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False,
                          separators=(",", ":")), encoding="utf-8")
print(len(features), "estados,", f"{OUT.stat().st_size / 1e3:.0f} kB")
