"""De un plan (indicador, territorios, años) a datos del INE listos para tabla, gráfico y respuesta.

Toda la lógica que decide *qué* se enseña es Python, no el modelo: niveles disponibles,
territorios que solo existen por comunidad, ranking, variaciones. El modelo solo redacta
a partir de `hechos()`, así que no puede inventar cifras.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from . import api, geo
from .catalog import INDICADORES, Indicador, tabla_url

AÑOS_SERIE = 10  # "evolución" sin años: los últimos 10
NULT_PUNTUAL = 4  # para "el último dato" se piden varios periodos y se elige uno común (ver _fecha_comun)
NIVEL_PLURAL = {"provincia": "provincias", "ccaa": "comunidades", "nacional": "España"}


@dataclass
class Plan:
    indicador: str | None
    territorios: list[str] = field(default_factory=list)  # nombres ("Madrid") o códigos ("prov:28")
    nivel: str | None = None  # provincia | ccaa | nacional
    desde: int | None = None
    hasta: int | None = None
    grafico: str = "auto"  # auto | mapa | barras | linea | tabla
    via: str = "reglas"  # quién interpretó la pregunta: reglas | qwen

    @property
    def serie(self) -> bool:
        if self.grafico == "linea":
            return True
        return bool(self.desde) and (self.hasta or date.today().year) > self.desde


@dataclass
class Resultado:
    indicador: Indicador
    nivel: str
    df: pd.DataFrame  # filas mostradas: nivel, codigo, territorio, fecha, periodo, valor
    todos: pd.DataFrame  # último dato de todos los territorios del nivel (ranking, mapa)
    serie: bool
    seleccion: list[tuple[str, str]]  # (nivel, código) pedidos expresamente; vacío = todos
    fuentes: list[dict]
    notas: list[str]

    @property
    def periodo(self) -> str:
        return self.df.sort_values("fecha")["periodo"].iloc[-1] if len(self.df) else ""


def _seleccion(ind: Indicador, plan: Plan) -> tuple[str, list[tuple[str, str]], list[str]]:
    """Nivel principal y territorios (nivel, código) según lo que publica el INE para el indicador."""
    disponibles, sel, notas = ind.niveles, [], []
    for nombre in plan.territorios:
        t = geo.resolver(nombre)
        if t is None:
            continue
        if t.tipo == "nacional":
            sel.append(("nacional", geo.NACIONAL))
        elif t.tipo == "provincia":
            uni = t.uniprovincial() is not None
            if "provincia" in disponibles and not (plan.nivel == "ccaa" and "ccaa" in disponibles):
                sel.append(("provincia", t.codigo))
            else:
                sel.append(("ccaa", t.ccaa))
                if not uni:
                    notas.append(f"{ind.nombre} solo se publica por comunidad autónoma: {t.nombre} se muestra "
                                 f"con {geo.CCAA[t.ccaa]}.")
        else:  # comunidad autónoma
            if "ccaa" in disponibles and plan.nivel != "provincia":
                sel.append(("ccaa", t.codigo))
            else:
                provs = geo.provincias_de(t.codigo)
                sel += [("provincia", p) for p in provs]
                if len(provs) > 1:
                    notas.append(f"{ind.nombre} se publica por provincia: se muestran las de {t.nombre}.")
    sel = list(dict.fromkeys(sel))
    niveles_sel = [n for n, _ in sel if n != "nacional"]
    if niveles_sel:
        nivel = max(set(niveles_sel), key=niveles_sel.count)
    elif sel:
        nivel = "nacional"
    elif plan.nivel in disponibles or plan.nivel == "nacional":
        nivel = plan.nivel
    else:
        nivel = "provincia" if "provincia" in disponibles else "ccaa"
    return nivel, sel, notas


def _completar_uniprovinciales(df: pd.DataFrame) -> pd.DataFrame:
    """Algunas tablas dan Madrid, Asturias... solo como comunidad: se copian como provincia."""
    tiene = set(df.loc[df["nivel"] == "provincia", "codigo"])
    if not tiene:
        return df
    extra = []
    for ccaa in geo.CCAA:
        provs = geo.provincias_de(ccaa)
        if len(provs) == 1 and provs[0] not in tiene:
            rows = df[(df["nivel"] == "ccaa") & (df["codigo"] == ccaa)].copy()
            extra.append(rows.assign(nivel="provincia", codigo=provs[0]))
    return pd.concat([df, *extra], ignore_index=True) if extra else df


def _ultimo(df: pd.DataFrame) -> pd.DataFrame:
    return df.sort_values("fecha").groupby(["nivel", "codigo"], as_index=False).tail(1)


def _fecha_comun(df: pd.DataFrame) -> pd.Timestamp | None:
    """Periodo más reciente que cubre al menos la mitad de los territorios.

    El INE publica a veces antes el dato nacional que el regional (IPC adelantado), o las comunidades
    antes que las provincias (PIB): "el último dato" de cada uno no sería comparable.
    """
    if df.empty:
        return None
    cuenta = df.groupby("fecha")["codigo"].nunique()
    validas = cuenta[cuenta >= cuenta.max() / 2]
    return validas.index.max()


def consultar(plan: Plan) -> Resultado:
    ind = INDICADORES[plan.indicador]
    nivel, sel, notas = _seleccion(ind, plan)
    serie = plan.serie
    desde, hasta = plan.desde, plan.hasta
    if serie and not desde:
        desde = date.today().year - AÑOS_SERIE
    if not serie and desde and not hasta:  # "en 2020" -> solo ese año
        hasta = desde

    niveles = {n for n, _ in sel if n != "nacional"} or ({nivel} if nivel != "nacional" else {ind.niveles[0]})
    frames, fuentes, vistas = [], [], set()
    for n in niveles:
        f = ind.fuentes[n]
        if (f.tabla, f.tv) in vistas:
            continue
        vistas.add((f.tabla, f.tv))
        frames.append(api.datos_tabla(f.tabla, f.tv, nult=None if (desde or hasta) else NULT_PUNTUAL,
                                      desde=desde, hasta=hasta))
        fuentes.append({"tabla": f.tabla, "url": tabla_url(f.tabla), "filtros": list(f.tv), "operacion": ind.operacion})
    df = _completar_uniprovinciales(pd.concat(frames, ignore_index=True).drop_duplicates(["nivel", "codigo", "fecha"]))
    df["territorio"] = [geo.nombre(n, c) if (n == "nacional" or c in (geo.PROVINCIAS if n == "provincia" else geo.CCAA))
                        else c for n, c in zip(df["nivel"], df["codigo"])]
    if df.empty:
        raise api.INEError("El INE no tiene datos para ese periodo.")

    if not serie:  # un solo periodo, el mismo para todos los territorios
        f_comun = _fecha_comun(df[df["nivel"] == nivel])
        df = df[df["fecha"] <= f_comun]
        df = df[(df["fecha"] == f_comun) | (df["nivel"] == "nacional")]
    todos = _ultimo(df[df["nivel"] == nivel])
    if sel:
        keys = set(sel)
        shown = df[[(n, c) in keys for n, c in zip(df["nivel"], df["codigo"])]]
        faltan = [geo.nombre(n, c) for n, c in sel if (n, c) not in set(zip(shown["nivel"], shown["codigo"]))]
        if faltan:
            notas.append(f"El INE no publica {ind.nombre.lower()} de: {', '.join(faltan)}.")
    else:
        shown = df[df["nivel"].isin([nivel, "nacional"])]
    if not serie:
        shown = _ultimo(shown)
    if ind.nota:
        notas.append(ind.nota)
    cols = ["nivel", "codigo", "territorio", "fecha", "periodo", "valor"]
    return Resultado(ind, nivel, shown[cols].reset_index(drop=True), todos[cols].reset_index(drop=True),
                     serie, sel, fuentes, notas)


# --- Formato y hechos para el modelo --------------------------------------------------------------

def fmt(ind: Indicador, v: float | None, unidad: bool = True) -> str:
    if v is None or pd.isna(v):
        return "—"
    s = f"{v:,.{ind.decimales}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if not unidad:
        return s
    return f"{s} {ind.unidad}" if ind.unidad != "%" else f"{s} %"


def _cambio(ind: Indicador, a: float, b: float) -> str:
    if ind.unidad == "%":
        return f"{'+' if b >= a else ''}{fmt(ind, b - a, False)} puntos"
    if a:
        pct = (b - a) / abs(a) * 100
        return f"{'+' if pct >= 0 else ''}{pct:.1f} %".replace(".", ",")
    return "—"


def hechos(res: Resultado) -> list[str]:
    """Frases con las cifras ya calculadas: es lo único que ve el modelo al redactar."""
    ind = res.indicador
    out = [f"Indicador: {ind.nombre} ({ind.descripcion}) Unidad: {ind.unidad}."]
    nac = res.df[res.df["nivel"] == "nacional"].sort_values("fecha")
    if not res.serie:
        out.append(f"Periodo: {res.periodo}.")
        if len(nac):
            out.append(f"España (total nacional): {fmt(ind, nac['valor'].iloc[-1])}.")
        ranking = res.todos.sort_values("valor", ascending=False).reset_index(drop=True)
        n = len(ranking)
        if res.seleccion:
            for _, r in res.df[res.df["nivel"] != "nacional"].iterrows():
                pos = ranking.index[ranking["codigo"] == r["codigo"]]
                puesto = (f" (puesto {pos[0] + 1} de {n} {NIVEL_PLURAL[res.nivel]}, de mayor a menor)"
                          if len(pos) and r["nivel"] == res.nivel and n > 1 else "")
                out.append(f"{r['territorio']}: {fmt(ind, r['valor'])}{puesto}.")
        elif res.nivel != "nacional" and n:
            top = "; ".join(f"{r.territorio} {fmt(ind, r.valor)}" for r in ranking.head(3).itertuples())
            low = "; ".join(f"{r.territorio} {fmt(ind, r.valor)}" for r in ranking.tail(3)[::-1].itertuples())
            out.append(f"Más altos ({NIVEL_PLURAL[res.nivel]}): {top}.")
            out.append(f"Más bajos: {low}.")
    else:
        grupos = res.df.groupby(["nivel", "codigo"], sort=False)
        for (_, _), g in list(grupos)[:8]:
            g = g.sort_values("fecha")
            a, b = g.iloc[0], g.iloc[-1]
            mx, mn = g.loc[g["valor"].idxmax()], g.loc[g["valor"].idxmin()]
            out.append(f"{b['territorio']}: {fmt(ind, a['valor'])} en {a['periodo']} → {fmt(ind, b['valor'])} en "
                       f"{b['periodo']} ({_cambio(ind, a['valor'], b['valor'])}). Máximo {fmt(ind, mx['valor'])} "
                       f"({mx['periodo']}); mínimo {fmt(ind, mn['valor'])} ({mn['periodo']}).")
    out += [f"Nota: {n}" for n in res.notas]
    return out


def fuente_md(res: Resultado) -> str:
    tablas = " · ".join(f"[tabla {f['tabla']}]({f['url']}) (filtros {', '.join(f['filtros']) or 'ninguno'})"
                        for f in res.fuentes)
    return f"**Fuente:** INE, {res.indicador.operacion}. {tablas}. Periodo: {res.periodo}."
