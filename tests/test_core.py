"""Tests sin red: la API del INE se sustituye por datos sintéticos."""

import json

import pandas as pd
import pytest

from src.ine import api, charts, chat, evaluate, geo, query, router
from src.ine.query import Plan


# --- geo ---------------------------------------------------------------------------------------------

def test_buscar_prefiere_el_nombre_mas_largo():
    assert [t.codigo for t in geo.buscar("precio en la Comunidad Valenciana")] == ["10"]
    assert [(t.tipo, t.codigo) for t in geo.buscar("paro en Valencia")] == [("provincia", "46")]


def test_buscar_varios_en_orden_y_alias():
    assert [t.codigo for t in geo.buscar("Bilbao, Sevilla y Gerona")] == ["48", "41", "17"]
    assert geo.buscar("en toda España")[0].tipo == "nacional"


def test_uniprovinciales():
    madrid = geo.resolver("Madrid")
    assert madrid.tipo == "provincia" and madrid.ccaa == "13" and madrid.uniprovincial() == "28"
    assert geo.resolver("Andalucía").uniprovincial() is None
    assert geo.resolver("ccaa:09").nombre == "Cataluña"


# --- api ---------------------------------------------------------------------------------------------

def test_nivel_de_no_confunde_totales_de_edad():
    meta = [{"T3_Variable": "Totales de edad", "Codigo": ""}, {"T3_Variable": "Provincias", "Codigo": "02"}]
    assert api.nivel_de(meta) == ("provincia", "02")
    assert api.nivel_de([{"T3_Variable": "Total Nacional", "Codigo": "00"}]) == ("nacional", "00")


def test_periodos():
    assert api.periodo(2026, "M11") == "nov 2026"
    assert api.periodo(2026, "T3") == "2026 T3"
    assert api.periodo(2025, "A") == "2025"


def test_datos_tabla_parsea_y_quita_duplicados(monkeypatch):
    def serie(cod, var, codigo, valores):
        return {"COD": cod, "MetaData": [{"T3_Variable": var, "Codigo": codigo}],
                "Data": [{"Fecha": f"{y}-01-01T00:00:00.000+01:00", "Anyo": y, "T3_Periodo": "A", "Valor": v}
                         for y, v in valores]}
    fake = [serie("A", "Total Nacional", "00", [(2024, 10.0)]), serie("B", "Provincias", "28", [(2024, 8.0)]),
            serie("C", "Provincias", "28", [(2024, 99.0)])]  # segunda serie del mismo territorio: se ignora
    monkeypatch.setattr(api, "get_json", lambda *a, **k: fake)
    df = api.datos_tabla(1, ())
    assert len(df) == 2 and df.loc[df["codigo"] == "28", "valor"].item() == 8.0


# --- query (con API sintética) ------------------------------------------------------------------------

def _filas(nivel, codigos, fechas, base=10.0):
    return [{"nivel": nivel, "codigo": c, "serie": f"{nivel}{c}", "fecha": pd.Timestamp(f), "periodo": f[:7],
             "valor": base + i} for i, c in enumerate(codigos) for f in fechas]


@pytest.fixture
def ine_falso(monkeypatch):
    llamadas = []

    def datos_tabla(tabla, tv, nult=None, desde=None, hasta=None):
        llamadas.append(tabla)
        provs = [p for p in geo.PROVINCIAS if p != "28"]  # Madrid solo como comunidad (como el PIB)
        rows = (_filas("nacional", ["00"], ["2025-01-01", "2026-01-01"])  # el nacional va un periodo por delante
                + _filas("provincia", provs, ["2024-01-01", "2025-01-01"])
                + _filas("ccaa", list(geo.CCAA), ["2024-01-01", "2025-01-01"], base=100))
        return pd.DataFrame(rows)

    monkeypatch.setattr(api, "datos_tabla", datos_tabla)
    return llamadas


def test_periodo_comun_y_uniprovinciales(ine_falso):
    res = query.consultar(Plan("pib_pc", nivel="provincia"))
    assert res.periodo == "2025-01"  # no el 2026 que solo tiene el total nacional
    assert "28" in set(res.todos["codigo"])  # Madrid copiada de la comunidad
    assert len(res.todos) == 52


def test_comunidad_en_indicador_provincial_muestra_sus_provincias(ine_falso):
    res = query.consultar(Plan("natalidad", ["Andalucía"]))
    assert res.nivel == "provincia" and len(res.df) == 8
    assert any("se publica por provincia" in n for n in res.notas)


def test_provincia_en_indicador_autonomico_usa_su_comunidad(ine_falso):
    res = query.consultar(Plan("renta", ["Sevilla"]))
    assert res.df["territorio"].tolist() == ["Andalucía"]
    assert any("solo se publica por comunidad" in n for n in res.notas)


def test_hechos_con_ranking_y_formato_espanol(ine_falso):
    res = query.consultar(Plan("paro", ["Madrid"]))
    texto = " ".join(query.hechos(res))
    assert "puesto" in texto and "de 52 provincias" in texto
    assert query.fmt(res.indicador, 1234.5) == "1.234,50 %"


def test_serie_temporal(ine_falso):
    res = query.consultar(Plan("paro", ["España"], desde=2015))
    assert res.serie and charts.elegir(res) == "linea"
    assert "→" in query.hechos(res)[1]


# --- gráficos -----------------------------------------------------------------------------------------

def test_eleccion_de_grafico(ine_falso):
    todos = query.consultar(Plan("paro"))
    dos = query.consultar(Plan("paro", ["Cádiz", "Jaén"]))
    assert charts.elegir(todos) == "mapa" and charts.elegir(dos) == "barras"
    assert charts.elegir(dos, "tabla") == "tabla"
    for r in (todos, dos):
        assert charts.figura(r) is not None and len(charts.tabla(r))


# --- router -------------------------------------------------------------------------------------------

def test_reglas_basicas():
    p = router.por_reglas("Evolución del paro en Jaén desde 2010")
    assert (p.indicador, p.territorios, p.desde, p.serie) == ("paro", ["prov:23"], 2010, True)
    p = router.por_reglas("Inflación por comunidades autónomas")
    assert (p.indicador, p.nivel, p.territorios) == ("ipc", "ccaa", [])
    p = router.por_reglas("IPC en Galicia en 2022")
    assert (p.desde, p.hasta, p.serie) == (2022, 2022, False)


def test_leer_llamada_tolerante():
    assert router.leer_llamada('{"name": "consultar_ine", "arguments": {"indicador": "paro"}}') == {"indicador": "paro"}
    assert router.leer_llamada('{"indicador": "ipc"}\n') == {"indicador": "ipc"}
    assert router.leer_llamada("no sé") is None


def test_validar_descarta_lo_que_no_existe():
    p = router.validar({"indicador": "inventado", "territorios": ["Atlántida", "Murcia"], "nivel": "barrio",
                        "desde": "dos mil", "grafico": "3d"}, "")
    assert (p.indicador, p.territorios, p.nivel, p.desde, p.grafico) == (None, ["prov:30"], None, None, "auto")


def test_interpretar_cae_a_reglas_si_el_modelo_falla():
    def roto(*a):
        raise RuntimeError

    assert router.interpretar("paro en Cádiz", roto).via == "reglas (respaldo)"
    assert router.interpretar("paro en Cádiz", lambda *a: "basura").indicador == "paro"
    fuera = json.dumps({"indicador": "fuera_de_catalogo", "territorios": []})
    assert router.interpretar("¿Cuántos cines hay en Bilbao?", lambda *a: fuera).indicador is None


def test_prompt_formato_qwen():
    p = router.prompt("paro en Cádiz")
    assert "<tools>" in p and p.endswith("<tool_call>\n") and "/no_think" in p


def test_reglas_no_empeoran():
    casos = [json.loads(l) for l in evaluate.PREGUNTAS.read_text(encoding="utf-8").splitlines() if l.strip()]
    resumen, _ = evaluate.evaluar(router.por_reglas, casos)
    assert resumen["todo"] >= 0.85


# --- chat sin modelo -----------------------------------------------------------------------------------

def test_respuesta_sin_modelo(ine_falso, monkeypatch):
    monkeypatch.setattr(chat.llm, "completar", None)
    monkeypatch.setattr(chat.llm, "stream", None)
    r = chat.resolver("¿Cuál es la tasa de paro en Cádiz?")
    assert r.error is None and r.plan.via == "reglas"
    assert "Cádiz" in "".join(chat.redactar("paro en Cádiz", r.resultado))
    assert chat.resolver("¿Quién ganó el mundial?").error == "fuera"


# --- conversación ---------------------------------------------------------------------------------------

def test_seguimiento_anade_quita_y_cambia():
    base = router.interpretar("Compara la tasa de paro entre Valencia, Madrid y Barcelona")
    p = router.interpretar("añádeme Valencia y Andalucía", None, base)
    assert (p.indicador, p.territorios) == ("paro", ["prov:46", "prov:28", "prov:08", "ccaa:01"])
    p = router.interpretar("quita Madrid", None, p)
    assert "prov:28" not in p.territorios and "prov:08" in p.territorios
    p = router.interpretar("¿y en Bilbao?", None, p)
    assert p.territorios == ["prov:48"]
    p = router.interpretar("ahora desde 2015", None, p)
    assert p.desde == 2015 and p.serie
    p = router.interpretar("¿y la inflación?", None, p)
    assert p.indicador == "ipc" and p.territorios == ["prov:48"]


def test_pregunta_nueva_no_hereda():
    base = router.interpretar("paro en Cádiz")
    p = router.interpretar("¿Cuál es la renta media en Galicia?", None, base)
    assert (p.indicador, p.territorios, p.via) == ("renta", ["ccaa:12"], "reglas")


def test_estilo_del_grafico(ine_falso):
    res = query.consultar(Plan("paro", ["Cádiz", "Jaén", "Madrid"]))
    fig = charts.figura(res, "barras", charts.Estilo("Mi título", "Rojos", "alfabético", media=False, etiquetas=False))
    assert fig.layout.title.text == "Mi título" and fig.data[0].marker.color == "#c0392b"
    assert list(fig.data[0].y) == sorted(fig.data[0].y, reverse=True)  # alfabético visto de arriba abajo
    assert not fig.layout.shapes  # sin la línea de la media
