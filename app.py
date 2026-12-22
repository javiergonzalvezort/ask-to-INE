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

from src.ine import api, charts, chat, geo, llm, router
from src.ine.catalog import INDICADORES
from src.ine.query import Plan, consultar, fuente_md

# Etiqueta corta del botón -> pregunta completa.
EJEMPLOS = {
    "Paro por provincias": "¿Cuál es la tasa de paro por provincias?",
    "Renta: Madrid, Cataluña, Andalucía": "Compara la renta media de Madrid, Cataluña y Andalucía",
    "Vivienda en la C. Valenciana": "Evolución del precio de la vivienda en la Comunidad Valenciana desde 2015",
    "Provincias más envejecidas": "¿Qué provincias tienen la población más envejecida?",
    "Inflación en Galicia, 2022": "Inflación en Galicia en 2022",
    "PIB per cápita: Sevilla y Bizkaia": "PIB per cápita en Sevilla y Bizkaia",
}
BASE_URL = f"https://{os.environ['SPACE_HOST']}" if os.environ.get("SPACE_HOST") else "http://127.0.0.1:7860"

THEME = gr.themes.Soft(primary_hue="blue", secondary_hue="slate", neutral_hue="slate",
                       font=[gr.themes.GoogleFont("Inter"), "ui-sans-serif", "system-ui", "sans-serif"])
CSS = """
.gradio-container {max-width: 1040px !important; margin: 0 auto !important;}
.hero h1 {font-size: 2rem; margin: .3em 0 .15em;}
.hero p {color: var(--body-text-color-subdued); margin: 0 0 .4em;}
#caja textarea {font-size: 1.05rem;}
.chips {gap: 6px !important; flex-wrap: wrap !important;}
.chips > button {flex: 0 1 auto !important; width: auto !important; border-radius: 999px !important;}
.nota-ayuda p {font-size: .82rem; color: var(--body-text-color-subdued); margin: 0;}
.estado p {color: var(--color-accent); font-weight: 600; margin: .3em 0;}
.tarjeta {border: 1px solid var(--border-color-primary); border-radius: 14px; padding: 16px !important;
          background: var(--block-background-fill);}
.pregunta h3 {margin: 0 0 .2em;}
.kpi-head {font-size: .78rem; text-transform: uppercase; letter-spacing: .05em;
           color: var(--body-text-color-subdued); margin-bottom: 8px;}
.kpi-row {display: flex; flex-wrap: wrap; gap: 10px;}
.kpi {flex: 1 1 150px; border-radius: 12px; padding: 10px 14px; background: var(--background-fill-secondary);
      border-left: 4px solid var(--color-accent);}
.kpi-lab {font-size: .85rem; color: var(--body-text-color-subdued);}
.kpi-val {font-size: 1.8rem; font-weight: 700; line-height: 1.2; font-variant-numeric: tabular-nums;}
.kpi-det {font-size: .78rem; color: var(--body-text-color-subdued);}
.respuesta {font-size: 1.02rem;}
.fuente, .enlace {font-size: .85rem; color: var(--body-text-color-subdued);}
@media (max-width: 640px) {#busqueda {flex-direction: column !important;} #busqueda > * {width: 100% !important;}
 .acciones {flex-wrap: wrap !important;}.hero h1 {font-size: 1.45rem;} .kpi-val {font-size: 1.45rem;} .tarjeta {padding: 10px !important;}}
"""
HERO = """<div class="hero"><h1>📊 Pregunta al INE</h1>
<p>Estadísticas oficiales de España en lenguaje natural: paro, precios, población, renta, vivienda…
Las cifras salen en directo de la API del INE; un modelo de lenguaje solo interpreta la pregunta y redacta.</p></div>"""


# --- Pestaña "Pregunta" ------------------------------------------------------------------------------
# Todas las acciones (escribir, pulsar un ejemplo, una sugerencia o abrir un enlace compartido) acaban en
# `_flujo`, que devuelve siempre las mismas salidas en el orden de SALIDAS.

SALIDAS = ["estado", "tarjeta", "titulo", "kpi", "respuesta", "grafico", "fuente", "info", "tabla", "csv",
           "plan", "sugs", "b0", "b1", "b2", "b3", "historial", "hist", "enlace"]


def _out(**kw):
    return tuple(kw.get(k, gr.skip()) for k in SALIDAS)


def _estado(texto: str) -> str:
    return f"⏳ {texto}"


def _botones(sugs) -> dict:
    out = {f"b{i}": gr.Button(visible=False) for i in range(4)}
    for i, (etiqueta, _) in enumerate(sugs[:4]):
        out[f"b{i}"] = gr.Button(value=etiqueta, visible=True)
    return out


def _historial_md(hist: list[dict]) -> str:
    anteriores = hist[:-1][::-1]
    if not anteriores:
        return "*Aún no hay preguntas anteriores.*"
    return "\n\n---\n\n".join(f"**{h['q']}**\n\n{h['a'][:500]}" for h in anteriores)


def _enlace(plan: Plan) -> str:
    return f"🔗 [Enlace a esta consulta]({BASE_URL}/?{chat.plan_a_query(plan)})"


def _flujo(pregunta: str, plan: Plan | None, hist: list[dict] | None, anterior: Plan | None):
    pregunta = (pregunta or "").strip()[:300]
    if not pregunta and plan is None:
        yield _out()
        return
    hist = list(hist or [])
    titulo = f"### {pregunta}"
    yield _out(estado=_estado("Entendiendo la pregunta…" if plan is None else "Consultando al INE…"))
    if plan is None:
        plan = router.interpretar(pregunta, llm.completar, anterior)
        if plan.indicador:
            yield _out(estado=_estado("Consultando al INE…"))
    r = chat.resolver_plan(plan) if plan.indicador else chat.Respuesta(plan, error="fuera")
    if r.error:
        texto = chat.mensaje_fuera() if r.error == "fuera" else f"⚠️ {r.error} Inténtalo de nuevo en un momento."
        hist.append({"q": pregunta, "a": texto})
        yield _out(estado="", tarjeta=gr.Column(visible=True), titulo=titulo, kpi="", respuesta=texto, grafico=None,
                   fuente="", info=chat.interpretacion_md(plan), tabla=None, csv=None, sugs=[], **_botones([]),
                   historial=_historial_md(hist), hist=hist, enlace="")
        return
    res = r.resultado
    sugs = chat.sugerencias(plan, res)
    fig, tabla = chat.figura_y_tabla(res, plan)
    notas = "".join(f"\n\n*{n}*" for n in res.notas)
    # Gráfico y tabla se envían una sola vez, antes de redactar: el mapa pesa ~180 KB y reenviarlo con cada
    # trozo de texto del modelo bloquea el navegador.
    yield _out(estado=_estado("Redactando la respuesta…"), tarjeta=gr.Column(visible=True), titulo=titulo,
               kpi=chat.destacado(res), respuesta="", grafico=fig, fuente=fuente_md(res) + notas,
               info=chat.interpretacion_md(plan), tabla=tabla, csv=chat.csv(res), plan=plan, sugs=sugs,
               **_botones(sugs), enlace=_enlace(plan))
    texto = ""
    for texto in chat.redactar(pregunta, res):
        yield _out(respuesta=texto)
    hist.append({"q": pregunta, "a": texto})
    yield _out(estado="", historial=_historial_md(hist), hist=hist)


def preguntar(mensaje: str, hist: list[dict], anterior: Plan | None):
    """Pregunta escrita. `anterior` permite seguir la conversación ("añade Valencia", "¿y en Sevilla?")."""
    yield from _flujo(mensaje, None, hist, anterior)


def ejemplo(etiqueta: str, hist: list[dict]):
    yield from _flujo(EJEMPLOS.get(etiqueta, etiqueta), None, hist, None)


def _titulo(plan: Plan) -> str:
    """Título legible para una consulta que no se escribió (sugerencia o enlace compartido)."""
    terrs = ", ".join(t.nombre for t in map(geo.resolver, plan.territorios) if t)
    periodo = f" desde {plan.desde}" if plan.serie and plan.desde else ""
    return INDICADORES[plan.indicador].nombre + (f": {terrs}" if terrs else "") + periodo


def _sugerencia(i: int):
    def ejecutar(sugs, hist):
        if not sugs or i >= len(sugs):
            yield _out()
            return
        _, plan = sugs[i]
        yield from _flujo(_titulo(plan), plan, hist, None)
    return ejecutar


def desde_url(hist: list[dict], request: gr.Request):
    """Enlace compartido: ?i=paro&t=prov:11 (plan, sin modelo) o ?q=pregunta en texto."""
    params = dict(request.query_params) if request else {}
    plan = chat.plan_de_query(params)
    if plan:
        yield from _flujo(_titulo(plan), plan, hist, None)
    elif params.get("q"):
        yield from _flujo(params["q"], None, hist, None)
    else:
        yield _out()


def nueva_conversacion():
    return _out(estado="", tarjeta=gr.Column(visible=False), titulo="", kpi="", respuesta="", grafico=None,
                fuente="", info="", tabla=None, csv=None, plan=None, sugs=[], **_botones([]),
                historial="*Aún no hay preguntas anteriores.*", hist=[], enlace="")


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
    gr.HTML(HERO)
    with gr.Tabs() as tabs:
        with gr.Tab("Pregunta", id="pregunta"):
            plan_state, sug_state, hist_state = gr.State(None), gr.State([]), gr.State([])
            with gr.Row(equal_height=True, elem_id="busqueda"):
                caja = gr.Textbox(placeholder="¿Dónde es más alto el paro?",
                                  show_label=False, scale=6, elem_id="caja", autofocus=True, max_lines=2)
                enviar = gr.Button("Preguntar", variant="primary", scale=1, min_width=110)
            with gr.Row(elem_classes="chips"):
                ej_btns = [gr.Button(e, size="sm", variant="secondary", min_width=0) for e in EJEMPLOS]
            gr.Markdown(f"Después puedes seguir: *«añade Valencia»*, *«¿y en Sevilla?»*, *«ahora desde 2015»*. "
                        f"Modelo: {llm.NOMBRE}.", elem_classes="nota-ayuda")
            estado = gr.Markdown(elem_classes="estado")
            with gr.Column(visible=False, elem_classes="tarjeta") as tarjeta:
                titulo = gr.Markdown(elem_classes="pregunta")
                kpi = gr.HTML()
                respuesta = gr.Markdown(elem_classes="respuesta")
                with gr.Row(elem_classes="chips"):
                    sug_btns = [gr.Button("", visible=False, size="sm", variant="secondary", min_width=0)
                                for _ in range(4)]
                grafico = gr.Plot(show_label=False)
                fuente = gr.Markdown(elem_classes="fuente")
                with gr.Row(equal_height=True, elem_classes="acciones"):
                    enlace = gr.Markdown(elem_classes="enlace")
                    editar = gr.Button("✏️ Editar el gráfico", size="sm", scale=0, min_width=170)
                    nueva = gr.Button("🧹 Nueva conversación", size="sm", scale=0, min_width=190)
                with gr.Accordion("¿Cómo lo he entendido?", open=False):
                    info = gr.Markdown()
                with gr.Accordion("Datos: tabla y CSV", open=False):
                    tabla = gr.Dataframe(interactive=False, wrap=True)
                    descarga = gr.File(label="Descargar CSV")
            with gr.Accordion("Preguntas anteriores", open=False):
                historial = gr.Markdown("*Aún no hay preguntas anteriores.*")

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

    comps = dict(estado=estado, tarjeta=tarjeta, titulo=titulo, kpi=kpi, respuesta=respuesta, grafico=grafico,
                 fuente=fuente, info=info, tabla=tabla, csv=descarga, plan=plan_state, sugs=sug_state,
                 b0=sug_btns[0], b1=sug_btns[1], b2=sug_btns[2], b3=sug_btns[3], historial=historial,
                 hist=hist_state, enlace=enlace)
    salidas = [comps[k] for k in SALIDAS]
    privado = dict(api_visibility="private")
    for disparador in (caja.submit, enviar.click):
        disparador(preguntar, [caja, hist_state, plan_state], salidas, **privado).then(lambda: "", None, caja, **privado)
    for b in ej_btns:
        b.click(ejemplo, [b, hist_state], salidas, **privado)
    for i, b in enumerate(sug_btns):
        b.click(_sugerencia(i), [sug_state, hist_state], salidas, **privado)
    nueva.click(nueva_conversacion, None, salidas, **privado)
    editar.click(a_explorar, plan_state, [tabs, e_ind, e_nivel, e_terr, e_desde, e_hasta, e_graf], **privado)
    demo.load(desde_url, hist_state, salidas, **privado)

    e_inputs = [e_ind, e_nivel, e_terr, e_desde, e_hasta, e_graf, e_titulo, e_paleta, e_orden, e_media, e_etiq]
    e_outputs = [e_plot, e_tabla, e_fuente, e_csv, e_html]
    for comp in e_inputs:
        evento = comp.blur if isinstance(comp, (gr.Textbox, gr.Number)) else comp.change
        evento(explorar, e_inputs, e_outputs, trigger_mode="always_last", **privado)
    for comp in (e_titulo, e_desde, e_hasta):
        comp.submit(explorar, e_inputs, e_outputs, trigger_mode="always_last", **privado)
    demo.load(explorar, e_inputs, e_outputs, **privado)

    gr.api(consultar_ine)


if __name__ == "__main__":
    llm.precargar()
    demo.launch(mcp_server=True, server_name="0.0.0.0" if os.environ.get("SPACE_ID") else "127.0.0.1",
                theme=THEME, css=CSS)
