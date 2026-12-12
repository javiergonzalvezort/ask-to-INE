"""Comprueba el catálogo contra la API real del INE (no es un test: hace llamadas de red).

Para cada indicador y nivel: que haya una serie por territorio, que estén todas las provincias
o comunidades, y cuál es el último periodo publicado.

    python -m scripts.check_catalog
"""

from __future__ import annotations

from src.ine import api, geo
from src.ine.catalog import INDICADORES

ESPERADO = {"provincia": set(geo.PROVINCIAS), "ccaa": set(geo.CCAA)}

if __name__ == "__main__":
    problemas = 0
    for ind in INDICADORES.values():
        for nivel, f in ind.fuentes.items():
            params = [("tv", t) for t in f.tv] + [("tip", "AM"), ("nult", 1)]
            series = api.get_json(f"DATOS_TABLA/{f.tabla}", params)
            por_terr: dict[tuple, int] = {}
            for s in series:
                k = api.nivel_de(s.get("MetaData") or [])
                por_terr[k] = por_terr.get(k, 0) + 1
            dup = {k: n for k, n in por_terr.items() if n > 1}
            codigos = {c for (n, c) in por_terr if n == nivel}
            uniprov = {geo.provincias_de(cc)[0] for cc in geo.CCAA if len(geo.provincias_de(cc)) == 1}
            # Sin datos conocidos, y uniprovinciales que el INE da solo como comunidad (se completan en query.py)
            faltan = sorted(ESPERADO[nivel] - codigos - ind.extra.get("sin_datos", set())
                            - (uniprov if nivel == "provincia" and "ccaa" in ind.fuentes else set()))
            df = api.datos_tabla(f.tabla, f.tv, nult=1)
            ultimo = df["periodo"].iloc[-1] if len(df) else "—"
            ok = not dup and not faltan and ("nacional", "00") in por_terr
            problemas += not ok
            print(f"{'OK ' if ok else 'MAL'} {ind.clave:14} {nivel:9} t={f.tabla:<6} series={len(series):<4} "
                  f"territorios={len(codigos):<3} último={ultimo:10} "
                  f"{'dup=' + str(list(dup.items())[:3]) if dup else ''} {'faltan=' + str(faltan) if faltan else ''}")
    print("Problemas:", problemas)
