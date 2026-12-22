"""Una pregunta de principio a fin: interpretar -> consultar el INE -> gráfico y tabla -> respuesta redactada.

El modelo interviene dos veces, y en ninguna puede inventar cifras:
1. interpreta la pregunta (tool calling, validado por Python contra el catálogo);
2. redacta 2-4 frases a partir de `query.hechos()`, que ya trae las cifras calculadas.
La fuente (operación, tabla, filtros, periodo) la añade Python, no el modelo.
"""

from __future__ import annotations

import html
import re
import tempfile
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Iterator
from urllib.parse import urlencode

from . import api, charts, geo, llm, router
from .catalog import INDICADORES, lista_para_usuario
from .query import NIVEL_PLURAL, Plan, Resultado, _cambio, consultar, fmt, fuente_md, hechos

SYSTEM = ("Explicas estadísticas oficiales del INE de España. Responde en español, en 2 a 4 frases, usando SOLO "
          "las cifras de los datos que te doy: no inventes, no redondees de otra forma y no calcules cifras nuevas. "
          "Menciona el periodo. No cites la fuente: se añade aparte. /no_think")


@dataclass
class Respuesta:
    plan: Plan
    resultado: Resultado | None = None
    error: str | None = None


def _turn(role: str, text: str) -> str:
    return f"<|im_start|>{role}\n{text}<|im_end|>\n"


def prompt_respuesta(pregunta: str, datos: list[str]) -> str:
    user = f"Pregunta: {pregunta}\n\nDatos del INE:\n" + "\n".join(f"- {d}" for d in datos)
    return _turn("system", SYSTEM) + _turn("user", user) + "<|im_start|>assistant\n<think>\n\n</think>\n\n"


def resolver(pregunta: str, anterior: Plan | None = None) -> Respuesta:
    plan = router.interpretar(pregunta, llm.completar, anterior)
    if not plan.indicador:
        return Respuesta(plan, error="fuera")
    try:
        return Respuesta(plan, consultar(plan))
    except api.INEError as exc:
        return Respuesta(plan, error=str(exc))


def interpretacion_md(plan: Plan) -> str:
    if not plan.indicador:
        return f"*Interpretado por {plan.via}: fuera del catálogo.*"
    terrs = [geo.resolver(t) for t in plan.territorios]
    nombres = ", ".join(t.nombre for t in terrs if t) or "todos"
    if plan.desde and plan.hasta and plan.desde == plan.hasta:
        periodo = str(plan.desde)
    elif plan.serie:
        periodo = f"desde {plan.desde or 'hace 10 años'}" + (f" hasta {plan.hasta}" if plan.hasta else "")
    else:
        periodo = "último dato"
    return (f"*Interpretado por **{plan.via}** · {INDICADORES[plan.indicador].nombre} · {nombres}"
            f"{' · por ' + ('comunidades' if plan.nivel == 'ccaa' else plan.nivel) if plan.nivel else ''} · {periodo}*")


def texto_sin_modelo(datos: list[str]) -> str:
    return "\n".join(f"- {d}" for d in datos[1:])


def limpiar(texto: str) -> str:
    texto = re.sub(r"<think>.*?</think>", "", texto, flags=re.DOTALL)
    return re.sub(r"<think>.*|<\|im_end\|>.*", "", texto, flags=re.DOTALL).strip()


def redactar(pregunta: str, res: Resultado) -> Iterator[str]:
    datos = hechos(res)
    if llm.stream is None:
        yield texto_sin_modelo(datos)
        return
    texto = ""
    try:
        for trozo in llm.stream(prompt_respuesta(pregunta, datos)):
            texto += trozo
            if limpiar(texto):
                yield limpiar(texto)
    except Exception:
        yield texto_sin_modelo(datos)
        return
    if not limpiar(texto):
        yield texto_sin_modelo(datos)


def mensaje_fuera() -> str:
    return ("No encuentro esa pregunta en los indicadores que tengo preparados. Ahora mismo puedo responder sobre:\n\n"
            f"{lista_para_usuario()}\n\nPrueba, por ejemplo: *¿Cuál es la tasa de paro en Cádiz?*")


def csv(res: Resultado) -> str:
    path = Path(tempfile.gettempdir()) / f"ine_{res.indicador.clave}.csv"
    out = res.df.rename(columns={"valor": f"valor ({res.indicador.unidad})"}).drop(columns=["fecha"])
    out.to_csv(path, index=False, encoding="utf-8-sig")
    return str(path)


def figura_y_tabla(res: Resultado, plan: Plan):
    return charts.figura(res, plan.grafico), charts.tabla(res)


# --- Presentación: cifra destacada, sugerencias de seguimiento y enlace -------------------------------

def resolver_plan(plan: Plan) -> Respuesta:
    """Como `resolver`, pero con el plan ya decidido (sugerencias y enlaces compartidos: sin modelo)."""
    try:
        return Respuesta(plan, consultar(plan))
    except api.INEError as exc:
        return Respuesta(plan, error=str(exc))


def _esc(texto: str) -> str:
    return html.escape(str(texto), quote=True)


def _tile(etiqueta: str, valor: str, detalle: str = "") -> str:
    det = f'<div class="kpi-det">{_esc(detalle)}</div>' if detalle else ""
    return f'<div class="kpi"><div class="kpi-lab">{_esc(etiqueta)}</div><div class="kpi-val">{_esc(valor)}</div>{det}</div>'


def destacado(res: Resultado) -> str:
    """Las 1-4 cifras clave de la respuesta, en tarjetas (HTML)."""
    ind = res.indicador
    df = res.df.sort_values("fecha")
    tiles: list[str] = []
    if res.serie:
        for (_, _), g in list(df.groupby(["nivel", "codigo"], sort=False))[:4]:
            a, b = g.iloc[0], g.iloc[-1]
            tiles.append(_tile(b["territorio"], fmt(ind, b["valor"]),
                               f"{b['periodo']} · {_cambio(ind, a['valor'], b['valor'])} desde {a['periodo']}"))
        cabecera = f"{ind.nombre} · evolución"
    else:
        ranking = res.todos.sort_values("valor", ascending=False).reset_index(drop=True)
        n = len(ranking)
        nac = df[df["nivel"] == "nacional"]
        locales = df[df["nivel"] != "nacional"]
        if res.seleccion:
            for _, r in locales.head(4).iterrows():
                pos = ranking.index[ranking["codigo"] == r["codigo"]]
                det = (f"{pos[0] + 1}.º de {n} {NIVEL_PLURAL[res.nivel]}"
                       if len(pos) and r["nivel"] == res.nivel and n > 1 else "")
                tiles.append(_tile(r["territorio"], fmt(ind, r["valor"]), det))
        elif n:
            top, low = ranking.iloc[0], ranking.iloc[-1]
            tiles.append(_tile(f"Más alto: {top['territorio']}", fmt(ind, top["valor"])))
            tiles.append(_tile(f"Más bajo: {low['territorio']}", fmt(ind, low["valor"])))
        if len(nac) and len(tiles) < 4:
            tiles.append(_tile("España", fmt(ind, nac["valor"].iloc[-1]), "total nacional"))
        cabecera = f"{ind.nombre} · {res.periodo}"
    if not tiles:
        return ""
    return (f'<div class="kpi-head">{_esc(cabecera)}</div>'
            f'<div class="kpi-row">{"".join(tiles)}</div>')


CORTO = {"paro": "el paro", "ipc": "la inflación", "poblacion": "la población", "natalidad": "la natalidad",
         "envejecimiento": "el envejecimiento", "renta": "la renta", "pobreza": "la pobreza",
         "pib_pc": "el PIB per cápita", "vivienda": "el precio de la vivienda", "alquiler": "el alquiler",
         "turismo": "el turismo", "coste_laboral": "el coste laboral", "empresas": "las empresas"}
RELACIONADO = {"paro": "renta", "ipc": "vivienda", "poblacion": "envejecimiento", "natalidad": "envejecimiento",
               "envejecimiento": "natalidad", "renta": "pobreza", "pobreza": "renta", "pib_pc": "renta",
               "vivienda": "alquiler", "alquiler": "vivienda", "turismo": "empresas", "coste_laboral": "renta",
               "empresas": "pib_pc"}


def sugerencias(plan: Plan, res: Resultado) -> list[tuple[str, Plan]]:
    """Siguientes pasos con un clic. Cada uno lleva su plan ya hecho: no pasa por el modelo."""
    out: list[tuple[str, Plan]] = []
    base = replace(plan, via="sugerencia")
    if res.serie:
        out.append(("📍 Solo el último dato", replace(base, desde=None, hasta=None, grafico="auto")))
    else:
        desde = date.today().year - 10
        terrs = plan.territorios or ["España"]  # sin territorios serían 52 líneas: se enseña el total nacional
        out.append((f"📈 Evolución desde {desde}",
                    replace(base, territorios=terrs, nivel=None, desde=desde, hasta=None, grafico="linea")))
    if plan.territorios and "España" not in plan.territorios:
        out.append(("➕ Comparar con España", replace(base, territorios=[*plan.territorios, "España"])))
    if plan.territorios and not res.serie and res.nivel in ("provincia", "ccaa"):
        out.append((f"🗺️ Todas las {NIVEL_PLURAL[res.nivel]} en el mapa",
                    replace(base, territorios=[], nivel=res.nivel, grafico="mapa")))
    elif not plan.territorios and not res.serie and charts.elegir(res, plan.grafico) == "mapa":
        out.append(("📊 Ver como ranking", replace(base, grafico="barras")))
    rel = RELACIONADO.get(plan.indicador)
    if rel:
        nivel = plan.nivel if plan.nivel in INDICADORES[rel].niveles else None
        out.append((f"🔁 ¿Y {CORTO[rel]}?", replace(base, indicador=rel, nivel=nivel)))
    return out[:4]


def plan_a_query(plan: Plan) -> str:
    """El plan como parámetros de URL, para compartir la consulta."""
    p = {"i": plan.indicador}
    if plan.territorios:
        p["t"] = ",".join(plan.territorios)
    if plan.nivel:
        p["n"] = plan.nivel
    if plan.desde:
        p["d"] = plan.desde
    if plan.hasta:
        p["h"] = plan.hasta
    if plan.grafico != "auto":
        p["g"] = plan.grafico
    return urlencode(p, safe=":,")


def plan_de_query(params: dict) -> Plan | None:
    """Inverso de `plan_a_query`, validando cada valor (la URL la puede escribir cualquiera)."""
    ind = params.get("i")
    if ind not in INDICADORES:
        return None

    def año(v):
        try:
            v = int(v)
        except (TypeError, ValueError):
            return None
        return v if 1970 <= v <= 2100 else None

    terrs = [t for t in (params.get("t") or "").split(",") if t and geo.resolver(t)][:20]
    nivel = params.get("n") if params.get("n") in ("provincia", "ccaa", "nacional") else None
    grafico = params.get("g") if params.get("g") in charts.TIPOS else "auto"
    return Plan(ind, terrs, nivel, año(params.get("d")), año(params.get("h")), grafico, via="enlace compartido")
