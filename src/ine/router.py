"""Interpretar la pregunta: de texto libre a un `Plan` (indicador, territorios, años, gráfico).

Dos intérpretes con la misma salida, para poder compararlos (ver src/ine/evaluate.py):
- `por_reglas`: palabras clave y nombres de territorios. Rápido y predecible, pero rígido.
- `por_modelo`: Qwen con *tool calling*. Rellena los argumentos de una única herramienta,
  `consultar_ine`, cuyo campo `indicador` es una lista cerrada. Python valida todo lo que devuelve.
"""

from __future__ import annotations

import json
import re
from datetime import date

from . import geo
from .catalog import FUERA, INDICADORES
from .query import Plan

# --- Reglas ----------------------------------------------------------------------------------------

_SERIE = r"evolucion|evoluciona|historic|serie|tendencia|ha cambiado|ha variado|a lo largo|desde|ultimos \d+ anos|ultimos anos|como ha"
_GRAFICO = [("tabla", r"\btabla\b"), ("mapa", r"\bmapa\b"), ("barras", r"barras|ranking|compar"),
            ("linea", r"\blinea\b|grafico de evolucion")]


def _indicador(q: str) -> str | None:
    scores = {k: sum(1 for w in i.palabras if re.search(rf"\b{re.escape(w)}", q)) for k, i in INDICADORES.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else None


def _años(q: str) -> tuple[int | None, int | None]:
    hoy = date.today().year
    years = [int(y) for y in re.findall(r"\b(19[89]\d|20\d\d)\b", q)]
    m = re.search(r"ultimos (\d+) anos", q)
    if m:
        return hoy - int(m.group(1)), None
    if re.search(r"\b(entre|de)\b.*\b(y|a)\b", q) and len(years) >= 2:
        return min(years), max(years)
    if years and re.search(r"\bdesde\b", q):
        return years[0], None
    if years:
        return years[0], years[0]
    return None, None


def por_reglas(pregunta: str) -> Plan:
    q = geo.norm(pregunta)
    territorios = [f"{'prov' if t.tipo == 'provincia' else t.tipo}:{t.codigo}" if t.tipo != "nacional" else "España"
                   for t in geo.buscar(pregunta)]
    nivel = ("ccaa" if re.search(r"comunidad|autonom|ccaa|region", q)
             else "provincia" if re.search(r"provincia", q) else None)
    if nivel == "ccaa" and any(t.startswith("ccaa:") for t in territorios) and not re.search(r"comunidades|por comunidad", q):
        nivel = None  # "la Comunidad de Madrid" nombra un territorio, no pide un desglose
    desde, hasta = _años(q)
    grafico = next((g for g, pat in _GRAFICO if re.search(pat, q)), "auto")
    if re.search(_SERIE, q) and grafico == "auto":
        grafico = "linea"
        if desde and desde == hasta:
            hasta = None
    return Plan(_indicador(q), territorios, nivel, desde, hasta, grafico, via="reglas")


# --- Modelo (tool calling) -----------------------------------------------------------------------

def herramienta() -> dict:
    """Definición de la herramienta en el formato de function calling (JSON Schema)."""
    claves = list(INDICADORES) + [FUERA]
    descripcion = "; ".join(f"{k}: {i.nombre}" for k, i in INDICADORES.items())
    return {"type": "function", "function": {
        "name": "consultar_ine",
        "description": "Consulta un indicador oficial del INE por territorio y periodo.",
        "parameters": {"type": "object", "properties": {
            "indicador": {"type": "string", "enum": claves,
                          "description": f"{descripcion}; {FUERA}: si no es ninguno de los anteriores."},
            "territorios": {"type": "array", "items": {"type": "string"},
                            "description": "Provincias, comunidades o 'España' que nombra la pregunta. Vacío si no nombra ninguno."},
            "nivel": {"type": "string", "enum": ["provincia", "ccaa", "nacional"],
                      "description": "Solo si pide un desglose: 'por provincias' o 'por comunidades'."},
            "desde": {"type": "integer", "description": "Año inicial si pide evolución o un año concreto."},
            "hasta": {"type": "integer", "description": "Año final, si lo hay."},
            "grafico": {"type": "string", "enum": ["auto", "mapa", "barras", "linea", "tabla"],
                        "description": "linea si pide evolución; mapa, barras o tabla si lo pide; si no, auto."},
        }, "required": ["indicador"]},
    }}


SYSTEM = ("Traduces preguntas sobre estadísticas de España a una llamada a la herramienta consultar_ine. "
          f"Hoy es {date.today().isoformat()}. Responde solo con la llamada. /no_think")

EJEMPLOS = [
    ("¿Cuál es la tasa de paro en Sevilla?", {"indicador": "paro", "territorios": ["Sevilla"], "grafico": "auto"}),
    ("Evolución del IPC en Cataluña desde 2018", {"indicador": "ipc", "territorios": ["Cataluña"], "desde": 2018,
                                                 "grafico": "linea"}),
    ("Mapa de la renta por comunidades", {"indicador": "renta", "territorios": [], "nivel": "ccaa", "grafico": "mapa"}),
    ("¿Cuántos cines hay en Bilbao?", {"indicador": FUERA, "territorios": ["Bilbao"], "grafico": "auto"}),
]


def _turn(role: str, text: str) -> str:
    return f"<|im_start|>{role}\n{text}<|im_end|>\n"


def prompt(pregunta: str) -> str:
    """Prompt ChatML de Qwen3 con la herramienta (mismo formato que su plantilla oficial) y ejemplos."""
    tools = json.dumps(herramienta(), ensure_ascii=False)
    system = (f"{SYSTEM}\n\n# Tools\n\nYou may call one or more functions to assist with the user query.\n\n"
              f"You are provided with function signatures within <tools></tools> XML tags:\n<tools>\n{tools}\n</tools>\n\n"
              "For each function call, return a json object with function name and arguments within "
              "<tool_call></tool_call> XML tags:\n<tool_call>\n{\"name\": <function-name>, \"arguments\": <args-json-object>}\n</tool_call>")
    parts = [_turn("system", system)]
    for q, args in EJEMPLOS:
        call = json.dumps({"name": "consultar_ine", "arguments": args}, ensure_ascii=False)
        parts += [_turn("user", q), _turn("assistant", f"<think>\n\n</think>\n\n<tool_call>\n{call}\n</tool_call>")]
    parts.append(_turn("user", pregunta))
    return "".join(parts) + "<|im_start|>assistant\n<think>\n\n</think>\n\n<tool_call>\n"


def leer_llamada(texto: str) -> dict | None:
    """Argumentos de la llamada a consultar_ine (el prompt ya abre <tool_call>)."""
    m = re.search(r"\{.*\}", texto, re.DOTALL)
    if not m:
        return None
    raw = m.group(0)
    for candidate in (raw, raw[: raw.rfind("}") + 1]):
        try:
            data = json.loads(candidate)
            break
        except json.JSONDecodeError:
            data = None
    if not isinstance(data, dict):
        return None
    return data.get("arguments", data) if isinstance(data.get("arguments", data), dict) else None


def validar(args: dict, pregunta: str) -> Plan:
    """De los argumentos del modelo a un Plan seguro: todo se comprueba contra el catálogo."""
    ind = args.get("indicador")
    if ind not in INDICADORES:
        ind = None if ind == FUERA else _indicador(geo.norm(str(ind or "")))
    territorios = []
    for t in args.get("territorios") or []:
        terr = geo.resolver(str(t))
        if terr:
            territorios.append("España" if terr.tipo == "nacional" else
                               f"{'prov' if terr.tipo == 'provincia' else 'ccaa'}:{terr.codigo}")
    nivel = args.get("nivel") if args.get("nivel") in ("provincia", "ccaa", "nacional") else None
    hoy = date.today().year

    def año(v):
        try:
            v = int(v)
        except (TypeError, ValueError):
            return None
        return v if 1970 <= v <= hoy else None

    grafico = args.get("grafico") if args.get("grafico") in ("auto", "mapa", "barras", "linea", "tabla") else "auto"
    return Plan(ind, list(dict.fromkeys(territorios)), nivel, año(args.get("desde")), año(args.get("hasta")),
                grafico, via="qwen")


def por_modelo(pregunta: str, completar) -> Plan | None:
    """`completar(prompt, max_tokens, stop)` es el backend del modelo (ver llm.py)."""
    salida = completar(prompt(pregunta), 160, ["</tool_call>", "<|im_end|>"])
    args = leer_llamada(salida)
    return validar(args, pregunta) if args is not None else None


_AÑADIR = r"\b(anade|anademe|anademe|anadir|agrega|agregame|incluye|incluyeme|suma|sumale|tambien|ademas)\b"
_QUITAR = r"\b(quita|quitame|elimina|eliminame|sin|excepto|menos)\b"
_SEGUIMIENTO = (_AÑADIR + "|" + _QUITAR + r"|^(y|e|pero|ahora|vale|ok|lo mismo|igual)\b|\b(compara|comparalo|"
                r"comparame|ponme|muestrame|hazlo|en lugar de|en vez de)\b")


def es_seguimiento(pregunta: str, anterior: Plan | None) -> bool:
    """La pregunta continúa la anterior ("añade Valencia", "¿y en Sevilla?", "ahora desde 2015")."""
    if anterior is None or not anterior.indicador:
        return False
    q = geo.norm(pregunta)
    nueva = por_reglas(pregunta)
    if nueva.indicador is None:
        return bool(nueva.territorios or nueva.desde or nueva.grafico != "auto" or re.search(_SEGUIMIENTO, q))
    return bool(re.search(_SEGUIMIENTO, q)) and len(q.split()) <= 8  # "¿y la inflación?" cambia de indicador


def continuar(pregunta: str, anterior: Plan) -> Plan:
    """Combina la pregunta de seguimiento con el plan anterior: hereda lo que no se dice."""
    q = geo.norm(pregunta)
    nueva = por_reglas(pregunta)
    territorios = list(anterior.territorios)
    if nueva.territorios:
        if re.search(_QUITAR, q):
            quitar = {evaluar_canon(t) for t in nueva.territorios}
            territorios = [t for t in territorios if evaluar_canon(t) not in quitar]
        elif re.search(_AÑADIR, q) or (nueva.indicador is None and re.search(r"^(y|e)\b", q) is None
                                        and len(nueva.territorios) > 1):
            territorios += [t for t in nueva.territorios if t not in territorios]
        else:  # "¿y en Sevilla?": cambia el territorio
            territorios = nueva.territorios
    nivel = nueva.nivel or (anterior.nivel if not nueva.territorios else None)
    desde, hasta = (nueva.desde, nueva.hasta) if nueva.desde else (anterior.desde, anterior.hasta)
    grafico = nueva.grafico if nueva.grafico != "auto" else ("linea" if anterior.serie and desde else "auto")
    return Plan(nueva.indicador or anterior.indicador, territorios, nivel, desde, hasta, grafico,
                via="seguimiento de la pregunta anterior")


def evaluar_canon(territorio: str) -> str:
    t = geo.resolver(territorio)
    return f"{t.tipo}:{t.codigo}" if t else territorio


def interpretar(pregunta: str, completar=None, anterior: Plan | None = None) -> Plan:
    if es_seguimiento(pregunta, anterior):
        return continuar(pregunta, anterior)
    return _interpretar_nueva(pregunta, completar)


def _interpretar_nueva(pregunta: str, completar=None) -> Plan:
    """Modelo si está disponible; si falla o no devuelve una llamada válida, reglas."""
    reglas = por_reglas(pregunta)
    if completar is not None:
        try:
            plan = por_modelo(pregunta, completar)
        except Exception:
            plan = None
        if plan is not None and (plan.indicador or not reglas.indicador):
            return plan
        reglas.via = "reglas (respaldo)"
    return reglas
