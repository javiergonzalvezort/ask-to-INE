"""Gráfico adecuado a cada pregunta: mapa (por territorios), barras (pocos territorios) o línea (evolución)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from .query import Resultado, fmt

ASSETS = Path(__file__).resolve().parents[2] / "assets"
GEOJSON = {"provincia": "provincias.geojson", "ccaa": "ccaa.geojson"}
MAX_BARRAS = 12
TIPOS = ("auto", "mapa", "barras", "linea", "tabla")
PALETAS = {  # nombre -> (escala continua para el mapa, color de barras/líneas)
    "Azules": ("Blues", "#2c6fbb"), "Rojos": ("Reds", "#c0392b"), "Verdes": ("Greens", "#2e8b57"),
    "Morados": ("Purples", "#6a3d9a"), "Divergente": ("RdBu_r", "#2c6fbb"),
}
ORDENES = ("mayor a menor", "menor a mayor", "alfabético")


@dataclass
class Estilo:
    """Lo que el usuario puede cambiar del gráfico sin volver a consultar."""
    titulo: str = ""
    paleta: str = "auto"
    orden: str = "mayor a menor"
    media: bool = True  # línea de la media de España en barras
    etiquetas: bool = True  # valor en cada barra


@lru_cache(maxsize=2)
def geojson(nivel: str) -> dict:
    return json.loads((ASSETS / GEOJSON[nivel]).read_text(encoding="utf-8"))


def elegir(res: Resultado, pedido: str = "auto") -> str:
    if pedido in ("tabla", "linea") or (pedido == "mapa" and res.nivel in GEOJSON):
        return pedido if pedido != "linea" or res.serie else "barras"
    if res.serie:
        return "linea"
    if pedido == "barras":
        return "barras"
    territorios = res.df[res.df["nivel"] != "nacional"]
    if res.nivel in GEOJSON and (not res.seleccion or len(territorios) > MAX_BARRAS):
        return "mapa"
    return "barras"


def _divergente(res: Resultado) -> bool:
    return res.indicador.unidad == "%" and "variación" in res.indicador.nombre.lower()


def _layout(fig: go.Figure, titulo: str, height: int = 520) -> go.Figure:
    # Leyenda horizontal debajo: en el móvil, a la derecha se comía la mitad del gráfico.
    fig.update_layout(title=dict(text=titulo, x=0.01, font=dict(size=15)), height=height, separators=",.",
                      template="plotly_white", margin=dict(l=10, r=10, t=50, b=10),
                      legend=dict(title=None, orientation="h", yanchor="top", y=-0.12, x=0))
    return fig


def _escala(res: Resultado, est: Estilo) -> dict:
    if est.paleta in PALETAS and est.paleta != "Divergente":
        return dict(color_continuous_scale=PALETAS[est.paleta][0])
    if est.paleta == "Divergente" or (est.paleta == "auto" and _divergente(res)):
        return dict(color_continuous_scale="RdBu_r", color_continuous_midpoint=0)
    return dict(color_continuous_scale="Blues")


def _color(est: Estilo) -> str:
    return PALETAS.get(est.paleta, PALETAS["Azules"])[1]


def mapa(res: Resultado, est: Estilo) -> go.Figure:
    ind = res.indicador
    d = res.todos.copy()
    if res.seleccion:  # se pidieron territorios concretos: solo esos
        d = res.df[res.df["nivel"] == res.nivel]
    d["texto"] = [fmt(ind, v) for v in d["valor"]]
    kw = _escala(res, est)
    fig = px.choropleth_map(d, geojson=geojson(res.nivel), locations="codigo", featureidkey="id", color="valor",
                            hover_name="territorio", hover_data={"texto": True, "valor": False, "codigo": False},
                            labels={"texto": ind.nombre, "valor": ind.unidad}, map_style="carto-positron",
                            center={"lat": 38.6, "lon": -5.0}, zoom=4.25, opacity=0.85, **kw)
    fig.update_traces(marker_line_width=0.5, marker_line_color="white")
    fig.update_layout(map_layers=[_recuadro_canarias(res.nivel)])
    return _layout(fig, est.titulo or f"{ind.nombre} · {res.periodo}")


@lru_cache(maxsize=None)
def _caja_canarias(nivel: str) -> tuple[float, float, float, float]:
    """Límites de Canarias (ya acercada a la península en el GeoJSON), con margen."""
    ids = {"35", "38"} if nivel == "provincia" else {"05"}
    xs, ys = [], []

    def recorrer(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0]); ys.append(c[1])
        else:
            for x in c:
                recorrer(x)

    for f in geojson(nivel)["features"]:
        if str(f["id"]) in ids:
            recorrer(f["geometry"]["coordinates"])
    m = 0.25
    return min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m


def _recuadro_canarias(nivel: str) -> dict:
    """Marco alrededor de Canarias para que se vea que no está en su sitio real."""
    x0, y0, x1, y1 = _caja_canarias(nivel)
    linea = {"type": "Feature", "properties": {},
             "geometry": {"type": "LineString", "coordinates": [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]}}
    return dict(sourcetype="geojson", source=linea, type="line", color="#8a94a6", line=dict(width=1))


def barras(res: Resultado, est: Estilo) -> go.Figure:
    ind = res.indicador
    d = res.df[res.df["nivel"] != "nacional"] if res.seleccion else res.todos
    # Plotly dibuja las barras horizontales de abajo arriba: se ordena al revés de lo que se ve.
    if est.orden == "alfabético":
        d = d.sort_values("territorio", ascending=False)
    else:
        d = d.sort_values("valor", ascending=est.orden == "mayor a menor")
    fig = px.bar(d, x="valor", y="territorio", orientation="h",
                 text=[fmt(ind, v, False) for v in d["valor"]] if est.etiquetas else None,
                 labels={"valor": ind.unidad, "territorio": ""}, color_discrete_sequence=[_color(est)])
    nac = res.df[res.df["nivel"] == "nacional"]
    if len(nac) and est.media:
        v = nac["valor"].iloc[-1]
        fig.add_vline(x=v, line_dash="dash", line_color="#555",
                      annotation_text=f"España {fmt(ind, v, False)}", annotation_position="top")
    fig.update_traces(textposition="outside", cliponaxis=False)
    return _layout(fig, est.titulo or f"{ind.nombre} · {res.periodo}", height=max(320, 26 * len(d) + 120))


def linea(res: Resultado, est: Estilo) -> go.Figure:
    ind = res.indicador
    d = res.df.copy()
    if not res.seleccion:  # sin territorios concretos: total nacional (si no, serían 52 líneas)
        nac = d[d["nivel"] == "nacional"]
        d = nac if len(nac) else d
    d = d.sort_values("fecha")
    kw = {} if est.paleta in ("auto", "Divergente") or d["territorio"].nunique() > 1 \
        else dict(color_discrete_sequence=[_color(est)])
    fig = px.line(d, x="fecha", y="valor", color="territorio", markers=d["fecha"].nunique() <= 24,
                  hover_data={"periodo": True, "fecha": False}, labels={"valor": ind.unidad, "fecha": ""}, **kw)
    return _layout(fig, est.titulo or f"{ind.nombre} · {d['periodo'].iloc[0]} – {d['periodo'].iloc[-1]}")


def figura(res: Resultado, pedido: str = "auto", estilo: Estilo | None = None) -> go.Figure | None:
    tipo = elegir(res, pedido)
    dibujar = {"mapa": mapa, "barras": barras, "linea": linea}.get(tipo)
    return dibujar(res, estilo or Estilo()) if dibujar else None


def html(fig: go.Figure, nombre: str) -> str:
    """El gráfico como página HTML interactiva (zoom, hover, PNG), para descargar."""
    import tempfile

    path = Path(tempfile.gettempdir()) / f"{nombre}.html"
    fig.write_html(path, include_plotlyjs="cdn", full_html=True)
    return str(path)


def tabla(res: Resultado) -> pd.DataFrame:
    d = res.df.sort_values(["nivel", "fecha", "valor"], ascending=[True, True, False])
    return pd.DataFrame({"Territorio": d["territorio"], "Periodo": d["periodo"],
                         res.indicador.nombre: [fmt(res.indicador, v) for v in d["valor"]]})
