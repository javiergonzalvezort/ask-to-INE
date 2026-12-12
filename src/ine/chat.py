"""Una pregunta de principio a fin: interpretar -> consultar el INE -> gráfico y tabla -> respuesta redactada.

El modelo interviene dos veces, y en ninguna puede inventar cifras:
1. interpreta la pregunta (tool calling, validado por Python contra el catálogo);
2. redacta 2-4 frases a partir de `query.hechos()`, que ya trae las cifras calculadas.
La fuente (operación, tabla, filtros, periodo) la añade Python, no el modelo.
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from . import api, charts, geo, llm, router
from .catalog import INDICADORES, lista_para_usuario
from .query import Plan, Resultado, consultar, fuente_md, hechos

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
