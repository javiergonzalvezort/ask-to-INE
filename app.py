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


# --- Pestaña "Pregunta" ------------------------------------------------------------------------------

def preguntar(mensaje: str, historial: list[dict]):
    """Generador: (historial, figura, tabla, interpretación, fuente, csv)."""
    mensaje = (mensaje or "").strip()
    if not mensaje:
        yield historial, *VACIO
        return
    historial = historial + [{"role": "user", "content": mensaje}, {"role": "assistant", "content": "Consultando al INE…"}]
    yield historial, *VACIO
    r = chat.resolver(mensaje)
    info = chat.interpretacion_md(r.plan)
    if r.error == "fuera":
        historial[-1]["content"] = chat.mensaje_fuera()
        yield historial, None, None, info, "", None
        return
    if r.error:
        historial[-1]["content"] = f"⚠️ {r.error} Inténtalo de nuevo en un momento."
        yield historial, None, None, info, "", None
        return
    # Gráfico y tabla se envían una sola vez, antes de redactar: el mapa lleva ~200 KB de geometrías y
    # reenviarlo con cada trozo de texto del modelo bloquea el navegador.
    fig, tabla = chat.figura_y_tabla(r.resultado, r.plan)
    historial[-1]["content"] = "Redactando la respuesta…"
    yield historial, fig, tabla, info, fuente_md(r.resultado), chat.csv(r.resultado)
    resto = (gr.skip(),) * 5
    for texto in chat.redactar(mensaje, r.resultado):
        historial[-1]["content"] = texto
        yield historial, *resto
    notas = "".join(f"\n\n*{n}*" for n in r.resultado.notas)
    historial[-1]["content"] += f"{notas}\n\n<sub>Fuente: INE, {r.resultado.indicador.operacion}.</sub>"
    yield historial, *resto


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


def explorar(indicador, nivel, territorios, desde, hasta, grafico):
    plan = Plan(indicador, [_terr(t) for t in territorios or []], None if nivel == "auto" else nivel,
                int(desde) if desde else None, int(hasta) if hasta else None, grafico)
    try:
        res = consultar(plan)
    except api.INEError as exc:
        return None, None, f"⚠️ {exc}", None
    fig, tabla = chat.figura_y_tabla(res, plan)
    notas = "".join(f"\n\n*{n}*" for n in res.notas)
    return fig, tabla, fuente_md(res) + notas, chat.csv(res)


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
    with gr.Tab("Pregunta"):
        with gr.Row():
            with gr.Column(scale=2, min_width=320):
                bot = gr.Chatbot(height=460, label="Conversación", show_label=False)
                caja = gr.Textbox(placeholder="p. ej. ¿Dónde es más alto el paro?", show_label=False, submit_btn=True)
                gr.Examples(EJEMPLOS, inputs=caja, label="Ejemplos")
            with gr.Column(scale=3):
                info = gr.Markdown()
                grafico = gr.Plot(show_label=False)
                fuente = gr.Markdown()
                with gr.Accordion("Tabla de datos", open=False):
                    tabla = gr.Dataframe(interactive=False, wrap=True)
                    descarga = gr.File(label="Descargar CSV")
        salidas = [bot, grafico, tabla, info, fuente, descarga]
        caja.submit(preguntar, [caja, bot], salidas, api_visibility="private").then(
            lambda: "", None, caja, api_visibility="private")

    with gr.Tab("Explorar"):
        gr.Markdown("Consulta directa al catálogo, sin modelo de lenguaje.")
        with gr.Row():
            with gr.Column(scale=1, min_width=260):
                e_ind = gr.Dropdown(OPCIONES_IND, value="paro", label="Indicador")
                e_nivel = gr.Radio(["auto", "provincia", "ccaa"], value="auto", label="Desglose")
                e_terr = gr.Dropdown(OPCIONES_TERR, multiselect=True, label="Territorios (vacío = todos)")
                with gr.Row():
                    e_desde = gr.Number(label="Desde (año)", precision=0)
                    e_hasta = gr.Number(label="Hasta (año)", precision=0)
                e_graf = gr.Radio(list(charts.TIPOS), value="auto", label="Gráfico")
                e_btn = gr.Button("Consultar", variant="primary")
            with gr.Column(scale=3):
                e_plot = gr.Plot(show_label=False)
                e_fuente = gr.Markdown()
                with gr.Accordion("Tabla de datos", open=False):
                    e_tabla = gr.Dataframe(interactive=False, wrap=True)
                    e_csv = gr.File(label="Descargar CSV")
        e_btn.click(explorar, [e_ind, e_nivel, e_terr, e_desde, e_hasta, e_graf], [e_plot, e_tabla, e_fuente, e_csv],
                    api_visibility="private")

    with gr.Tab("Cómo funciona"):
        gr.Markdown(open("docs/como-funciona.md", encoding="utf-8").read())

    gr.api(consultar_ine)


if __name__ == "__main__":
    llm.precargar()
    demo.launch(mcp_server=True, server_name="0.0.0.0" if os.environ.get("SPACE_ID") else "127.0.0.1")
