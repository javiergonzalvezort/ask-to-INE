"""Mide cuánto aciertan los intérpretes (reglas y modelo) con las preguntas de eval/preguntas.jsonl.

Por pregunta se compara: indicador (o "fuera de catálogo"), territorios y si pide una serie temporal.
Madrid provincia y Comunidad de Madrid cuentan como el mismo territorio (uniprovinciales).

    python -m src.ine.evaluate            # reglas y modelo
    python -m src.ine.evaluate --reglas   # solo reglas (rápido, sin modelo)
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from . import geo, router
from .query import Plan

PREGUNTAS = Path(__file__).resolve().parents[2] / "eval" / "preguntas.jsonl"
RESULTADOS = PREGUNTAS.with_name("resultados.md")


def canon(territorio: str) -> str:
    t = geo.resolver(territorio)
    if t is None:
        return f"?{territorio}"
    if t.tipo == "nacional":
        return "España"
    uni = t.uniprovincial()
    return f"ccaa:{t.ccaa}" if (t.tipo == "ccaa" or uni) and t.ccaa else f"prov:{t.codigo}"


def puntuar(plan: Plan, esperado: dict) -> dict[str, bool]:
    return {
        "indicador": plan.indicador == esperado["indicador"],
        "territorios": sorted(map(canon, plan.territorios)) == sorted(map(canon, esperado["territorios"])),
        "serie": plan.serie == esperado["serie"],
    }


def evaluar(interprete, casos: list[dict]) -> tuple[dict, list]:
    aciertos = {"indicador": 0, "territorios": 0, "serie": 0, "todo": 0}
    fallos, tiempos = [], []
    for c in casos:
        t0 = time.time()
        plan = interprete(c["q"])
        tiempos.append(time.time() - t0)
        p = puntuar(plan, c)
        for k, ok in p.items():
            aciertos[k] += ok
        aciertos["todo"] += all(p.values())
        if not all(p.values()):
            fallos.append((c["q"], [k for k, ok in p.items() if not ok], plan))
    n = len(casos)
    resumen = {k: v / n for k, v in aciertos.items()} | {"latencia_media_s": sum(tiempos) / n, "n": n}
    return resumen, fallos


def main(con_modelo: bool = True) -> None:
    casos = [json.loads(l) for l in PREGUNTAS.read_text(encoding="utf-8").splitlines() if l.strip()]
    interpretes = {"reglas": router.por_reglas}
    if con_modelo:
        from . import llm

        if llm.completar is not None:
            def modelo(q: str) -> Plan:
                plan = router.por_modelo(q, llm.completar)
                return plan or Plan(None, via="qwen (sin llamada válida)")

            interpretes[f"modelo ({llm.NOMBRE})"] = modelo
    lineas = ["# Evaluación de la interpretación", "", f"{len(casos)} preguntas de `eval/preguntas.jsonl`.", "",
              "| Intérprete | Indicador | Territorios | Serie | Todo correcto | Latencia media |",
              "|---|---|---|---|---|---|"]
    detalle = []
    for nombre, f in interpretes.items():
        r, fallos = evaluar(f, casos)
        lineas.append(f"| {nombre} | {r['indicador']:.0%} | {r['territorios']:.0%} | {r['serie']:.0%} | "
                      f"**{r['todo']:.0%}** | {r['latencia_media_s']:.2f} s |")
        detalle += ["", f"## Fallos: {nombre}", ""] + [
            f"- {q} → falla {', '.join(k)} (indicador={p.indicador}, territorios={p.territorios}, serie={p.serie})"
            for q, k, p in fallos]
    texto = "\n".join(lineas + detalle) + "\n"
    RESULTADOS.write_text(texto, encoding="utf-8")
    print(texto)


if __name__ == "__main__":
    main(con_modelo="--reglas" not in sys.argv)
