"""Pregunta al INE: estadísticas oficiales de España en lenguaje natural, con mapa, gráfico y tabla.

Space de Gradio. También es un servidor MCP: la herramienta `consultar_ine` se puede usar desde
otros asistentes (ver README).
"""

from __future__ import annotations

import os
import sys

# En la consola de Windows (cp1252) Gradio se cae al imprimir el emoji del aviso del servidor MCP.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

import gradio as gr

from src.ine import api, charts, chat, geo, llm
from src.ine.catalog import INDICADORES
from src.ine.query import Plan, consultar, fuente_md

EJEMPLOS = [
    "¿Cuál es la tasa de paro por provincias?",
    "Compara la renta media de Madrid, Cataluña y Andalucía",
    "Evolución del precio de la vivienda en la Comunidad Valenciana desde 2015",
    "¿Qué provincias tienen la población más envejecida?",
    "Inflación en Galicia en 2022",
    "PIB per cápita en Sevilla y Bizkaia",
]
VACIO = (None, None, "", "", None)
SIN_CAMBIO = (gr.skip(),) * 6  # figura, tabla, info, fuente, csv, plan


# --- Pestaña "Pregunta" ------------------------------------------------------------------------------

def preguntar(mensaje: str, historial: list[dict], anterior: Plan | None):
    """Generador: (historial, figura, tabla, interpretación, fuente, csv, plan).

    `anterior` es el plan de la última respuesta: permite seguir la conversación
    ("añade Valencia", "¿y en Sevilla?", "ahora desde 2015", "en un mapa").
    """
    mensaje = (mensaje or "").strip()
    if not mensaje:
        yield historial, *SIN_CAMBIO
        return
    historial = historial + [{"role": "user", "content": mensaje}, {"role": "assistant", "content": "Consultando al INE…"}]
    yield historial, *SIN_CAMBIO
    r = chat.resolver(mensaje, anterior)
    info = chat.interpretacion_md(r.plan)
    if r.error == "fuera":
        historial[-1]["content"] = chat.mensaje_fuera()
        yield historial, gr.skip(), gr.skip(), info, gr.skip(), gr.skip(), anterior
        return
    if r.error:
        historial[-1]["content"] = f"⚠️ {r.error} Inténtalo de nuevo en un momento."
        yield historial, gr.skip(), gr.skip(), info, gr.skip(), gr.skip(), anterior
        return
    # Gráfico y tabla se envían una sola vez, antes de redactar: el mapa lleva ~200 KB de geometrías y
    # reenviarlo con cada trozo de texto del modelo bloquea el navegador.
    fig, tabla = chat.figura_y_tabla(r.resultado, r.plan)
    historial[-1]["content"] = "Redactando la respuesta…"
    yield historial, fig, tabla, info, fuente_md(r.resultado), chat.csv(r.resultado), r.plan
    for texto in chat.redactar(mensaje, r.resultado):
        historial[-1]["content"] = texto
        yield historial, *SIN_CAMBIO
    notas = "".join(f"\n\n*{n}*" for n in r.resultado.notas)
    historial[-1]["content"] += f"{notas}\n\n<sub>Fuente: INE, {r.resultado.indicador.operacion}.</sub>"
    yield historial, *SIN_CAMBIO


def nueva_conversacion():
    return [], None, None, "", "", None, None


# --- Pestaña "Explorar" (sin modelo) -----------------------------------------------------------------

OPCIONES_IND = [(i.nombre, k) for k, i in INDICADORES.items()]
OPCIONES_TERR = (["España"] + [f"{n} (comunidad)" for n in geo.CCAA.values()]
                 + [n for n, _ in geo.PROVINCIAS.values()])


def _terr(nombre: str) -> str:
    if nombre.endswith(" (comunidad)"):
        code = next(c for c, n in geo.CCAA.items() if n == nombre[:-12])
        return f"ccaa:{code}"
    if nombre == "España":
        return "España"
    return f"prov:{next(c for c, (n, _) in geo.PROVINCIAS.items() if n == nombre)}"


def _nombre_opcion(territorio: str) -> str | None:
    t = geo.resolver(territorio)
    if t is None:
        return None
    return "España" if t.tipo == "nacional" else (f"{t.nombre} (comunidad)" if t.tipo == "ccaa" else t.nombre)


def _año(v) -> int | None:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return None
    return v if 1970 <= v <= 2100 else None  # mientras se escribe "2015" llegan 2, 20, 201...


def explorar(indicador, nivel, territorios, desde, hasta, grafico, titulo, paleta, orden, media, etiquetas):
    """Se ejecuta con cada cambio de cualquier control: el gráfico se va modificando."""
    if not indicador:
        return gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip()
    plan = Plan(indicador, [_terr(t) for t in territorios or []], None if nivel == "auto" else nivel,
                _año(desde), _año(hasta), grafico)
    try:
        res = consultar(plan)
    except api.INEError as exc:
        return gr.skip(), gr.skip(), f"⚠️ {exc}", gr.skip(), gr.skip()
    estilo = charts.Estilo((titulo or "").strip(), paleta, orden, bool(media), bool(etiquetas))
    fig = charts.figura(res, grafico, estilo)
    notas = "".join(f"\n\n*{n}*" for n in res.notas)
    archivo_html = charts.html(fig, f"ine_{indicador}_grafico") if fig is not None else None
    return fig, charts.tabla(res), fuente_md(res) + notas, chat.csv(res), archivo_html


def a_explorar(plan: Plan | None):
    """Lleva la última respuesta del chat a Explorar para seguir modificándola a mano."""
    if plan is None or not plan.indicador:
        return (gr.skip(),) * 7
    terrs = [n for n in (_nombre_opcion(t) for t in plan.territorios) if n]
    return (gr.Tabs(selected="explorar"), plan.indicador, plan.nivel or "auto", terrs, plan.desde, plan.hasta,
            plan.grafico if plan.grafico in charts.TIPOS else "auto")


# --- Herramienta MCP ---------------------------------------------------------------------------------

def consultar_ine(indicador: str, territorios: str = "", nivel: str = "", desde: int = 0, hasta: int = 0) -> dict:
    """Consulta un indicador oficial del INE (Instituto Nacional de Estadística de España).

    Args:
        indicador: uno de: paro, ipc, poblacion, natalidad, envejecimiento, renta, pobreza, pib_pc, vivienda, alquiler, turismo, coste_laboral, empresas.
        territorios: provincias, comunidades o "España", separados por comas (p. ej. "Madrid, Sevilla"). Vacío = todos.
        nivel: "provincia", "ccaa" o "nacional" para pedir un desglose concreto. Vacío = el más detallado disponible.
        desde: año inicial para obtener una serie temporal. 0 = solo el último dato.
        hasta: año final de la serie. 0 = hasta el último dato.

    Returns:
        Diccionario con indicador, unidad, periodo, datos (territorio, periodo, valor), notas y fuente (tabla del INE y URL).
    """
    if indicador not in INDICADORES:
        return {"error": f"Indicador desconocido. Opciones: {', '.join(INDICADORES)}"}
    plan = Plan(indicador, [t.strip() for t in territorios.split(",") if t.strip()], nivel or None,
                desde or None, hasta or None, "linea" if desde else "auto")
    try:
        res = consultar(plan)
    except api.INEError as exc:
        return {"error": str(exc)}
    return {"indicador": res.indicador.nombre, "unidad": res.indicador.unidad, "periodo": res.periodo,
            "datos": res.df[["territorio", "periodo", "valor"]].to_dict("records"), "notas": res.notas,
            "fuente": {"operacion": res.indicador.operacion, "tablas": res.fuentes}}


# --- Interfaz ----------------------------------------------------------------------------------------

with gr.Blocks(title="Pregunta al INE") as demo:
    gr.Markdown("# 📊 Pregunta al INE\nEstadísticas oficiales de España en lenguaje natural: paro, precios, población, "
                f"renta, vivienda… con mapa, gráfico y tabla. Datos en directo de la API del INE · modelo: **{llm.NOMBRE}**.")
    with gr.Tabs() as tabs:
        with gr.Tab("Pregunta", id="pregunta"):
            plan_state = gr.State(None)
            with gr.Row():
                with gr.Column(scale=2, min_width=320):
                    bot = gr.Chatbot(height=460, label="Conversación", show_label=False)
                    caja = gr.Textbox(placeholder="p. ej. ¿Dónde es más alto el paro? · luego: «añade Sevilla»",
                                      show_label=False, submit_btn=True)
                    with gr.Row():
                        nueva = gr.Button("Nueva conversación", size="sm")
                        editar = gr.Button("Editar el gráfico en Explorar ✏️", size="sm")
                    gr.Examples(EJEMPLOS, inputs=caja, label="Ejemplos")
                with gr.Column(scale=3):
                    info = gr.Markdown()
                    grafico = gr.Plot(show_label=False)
                    fuente = gr.Markdown()
                    with gr.Accordion("Tabla de datos", open=False):
                        tabla = gr.Dataframe(interactive=False, wrap=True)
                        descarga = gr.File(label="Descargar CSV")

        with gr.Tab("Explorar", id="explorar"):
            gr.Markdown("Consulta directa al catálogo, sin modelo de lenguaje. **El gráfico se actualiza con cada "
                        "cambio.** Pasa el ratón por encima para hacer zoom o bajarlo como PNG (icono de la cámara).")
            with gr.Row():
                with gr.Column(scale=1, min_width=270):
                    with gr.Accordion("Datos", open=True):
                        e_ind = gr.Dropdown(OPCIONES_IND, value="paro", label="Indicador")
                        e_nivel = gr.Radio(["auto", "provincia", "ccaa"], value="auto", label="Desglose")
                        e_terr = gr.Dropdown(OPCIONES_TERR, multiselect=True, label="Territorios (vacío = todos)")
                        with gr.Row():
                            e_desde = gr.Number(label="Desde (año)", precision=0)
                            e_hasta = gr.Number(label="Hasta (año)", precision=0)
                    with gr.Accordion("Gráfico", open=True):
                        e_graf = gr.Radio(list(charts.TIPOS), value="auto", label="Tipo")
                        e_titulo = gr.Textbox(label="Título (vacío = automático)")
                        e_paleta = gr.Dropdown(["auto", *charts.PALETAS], value="auto", label="Colores")
                        e_orden = gr.Radio(list(charts.ORDENES), value="mayor a menor", label="Orden de las barras")
                        with gr.Row():
                            e_media = gr.Checkbox(True, label="Media de España")
                            e_etiq = gr.Checkbox(True, label="Valores en las barras")
                with gr.Column(scale=3):
                    e_plot = gr.Plot(show_label=False)
                    e_fuente = gr.Markdown()
                    with gr.Row():
                        e_html = gr.File(label="Gráfico interactivo (HTML)")
                        e_csv = gr.File(label="Datos (CSV)")
                    with gr.Accordion("Tabla de datos", open=False):
                        e_tabla = gr.Dataframe(interactive=False, wrap=True)
        with gr.Tab("Cómo funciona", id="como"):
            gr.Markdown(open("docs/como-funciona.md", encoding="utf-8").read())

    salidas = [bot, grafico, tabla, info, fuente, descarga, plan_state]
    caja.submit(preguntar, [caja, bot, plan_state], salidas, api_visibility="private").then(
        lambda: "", None, caja, api_visibility="private")
    nueva.click(nueva_conversacion, None, salidas, api_visibility="private")

    e_inputs = [e_ind, e_nivel, e_terr, e_desde, e_hasta, e_graf, e_titulo, e_paleta, e_orden, e_media, e_etiq]
    e_outputs = [e_plot, e_tabla, e_fuente, e_csv, e_html]
    for comp in e_inputs:
        evento = comp.blur if isinstance(comp, (gr.Textbox, gr.Number)) else comp.change
        evento(explorar, e_inputs, e_outputs, api_visibility="private", trigger_mode="always_last")
    for comp in (e_titulo, e_desde, e_hasta):
        comp.submit(explorar, e_inputs, e_outputs, api_visibility="private", trigger_mode="always_last")
    editar.click(a_explorar, plan_state, [tabs, e_ind, e_nivel, e_terr, e_desde, e_hasta, e_graf],
                 api_visibility="private")
    demo.load(explorar, e_inputs, e_outputs, api_visibility="private")

    gr.api(consultar_ine)


if __name__ == "__main__":
    llm.precargar()
    demo.launch(mcp_server=True, server_name="0.0.0.0" if os.environ.get("SPACE_ID") else "127.0.0.1")
