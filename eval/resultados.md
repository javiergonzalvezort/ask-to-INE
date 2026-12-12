# Evaluación de la interpretación

35 preguntas de `eval/preguntas.jsonl`.

| Intérprete | Indicador | Territorios | Serie | Todo correcto | Latencia media |
|---|---|---|---|---|---|
| reglas | 89% | 100% | 100% | **89%** | 0.00 s |
| modelo (Qwen3-1.7B en CPU (llama.cpp)) | 91% | 100% | 94% | **89%** | 13.03 s |

## Fallos: reglas

- ¿Cuánto subieron los precios en Galicia en 2022? → falla indicador (indicador=None, territorios=['ccaa:12'], serie=False)
- ¿Qué provincias tienen la población más envejecida? → falla indicador (indicador=poblacion, territorios=[], serie=False)
- ¿Qué provincia es la más rica por habitante? → falla indicador (indicador=None, territorios=[], serie=False)
- ¿Está muy cara la vida en Cantabria? → falla indicador (indicador=None, territorios=['prov:39'], serie=False)

## Fallos: modelo (Qwen3-1.7B en CPU (llama.cpp))

- ¿Cuánto subieron los precios en Galicia en 2022? → falla indicador, serie (indicador=vivienda, territorios=['ccaa:12'], serie=True)
- ¿Ha subido mucho el alquiler en Málaga? → falla serie (indicador=alquiler, territorios=['prov:29'], serie=True)
- Salarios por comunidad autónoma → falla indicador (indicador=renta, territorios=[], serie=False)
- ¿Está muy cara la vida en Cantabria? → falla indicador (indicador=vivienda, territorios=['prov:39'], serie=False)
