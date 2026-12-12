---
title: Pregunta al INE
emoji: 📊
colorFrom: blue
colorTo: red
sdk: gradio
sdk_version: 6.32.0
python_version: "3.10"
app_file: app.py
pinned: false
license: mit
short_description: Estadísticas oficiales de España en lenguaje natural
tags:
  - mcp-server
  - spain
  - open-data
  - statistics
  - qwen
  - tool-calling
---

# 📊 Pregunta al INE (ask-to-INE)

Pregunta en lenguaje natural por las estadísticas oficiales de España y obtén la respuesta con **mapa, gráfico,
tabla descargable y la fuente citada**. Los datos se leen en directo de la API pública del
[INE](https://www.ine.es) y la pregunta la interpreta **Qwen3**, un modelo pequeño y abierto (gratis, sin APIs de pago).

> «¿Dónde es más alto el paro?» · «Compara la renta de Madrid, Cataluña y Andalucía» ·
> «Evolución del precio de la vivienda en la Comunidad Valenciana desde 2015»

## Qué incluye

- **13 indicadores** curados: paro, inflación, población, natalidad, envejecimiento, renta, pobreza,
  PIB per cápita, precio de la vivienda y del alquiler, turismo, coste laboral y empresas.
  Por provincia o comunidad, según lo que publica el INE.
- **Gráfico adaptado a la pregunta**: mapa coroplético, barras con la media de España o línea de evolución.
- **Pestaña Explorar**: la misma consulta con menús, sin modelo.
- **Servidor MCP**: la herramienta `consultar_ine` se puede usar desde otros asistentes.

## Cómo funciona

Ver [docs/como-funciona.md](docs/como-funciona.md). En resumen:

1. **Qwen interpreta** la pregunta con *tool calling*: rellena `consultar_ine(indicador, territorios, nivel, desde,
   hasta, grafico)`, con el indicador como lista cerrada. Python valida cada argumento; si falla, usa reglas.
2. **Python consulta el INE**: cada indicador tiene ya resuelta su tabla y filtros (encontrados con el
   [MCP oficial del INE](https://github.com/es-ine/mcp) y comprobados con `scripts/check_catalog.py`).
3. **Python elige el gráfico y calcula** ranking, variaciones, máximos y mínimos.
4. **Qwen redacta** 2-4 frases solo con esas cifras. La fuente la añade Python.

El modelo nunca navega el catálogo completo del INE (166 operaciones y miles de tablas, algunas con nombres
idénticos) ni escribe cifras propias: así un modelo de 4B es fiable.

## Evaluación

`eval/preguntas.jsonl`: 35 preguntas con su interpretación correcta, incluidas paráfrasis («¿está muy cara la vida?»)
y preguntas fuera del catálogo. Resultados en [eval/resultados.md](eval/resultados.md).

```bash
python -m src.ine.evaluate            # reglas y modelo
python -m src.ine.evaluate --reglas   # solo reglas
```

## Usarlo como servidor MCP

```json
{ "mcpServers": { "ine": { "url": "https://javiergo123-ask-to-ine.hf.space/gradio_api/mcp/sse" } } }
```

## Desarrollo local

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements-local.txt   # Qwen3-1.7B en CPU con llama.cpp
.venv/Scripts/python -m pytest -q                      # sin red
.venv/Scripts/python -m scripts.check_catalog          # comprueba el catálogo contra la API real
.venv/Scripts/python app.py                            # http://127.0.0.1:7860
```

`ASK_INE_LLM=off` arranca sin modelo (solo reglas y respuestas con las cifras).

## Datos y licencias

- Datos: [INE](https://www.ine.es), API JSON `servicios.ine.es/wstempus` (pública, sin clave). Cita siempre la tabla de origen.
- Mapas: límites del Instituto Geográfico Nacional (CC BY 4.0) vía [es-atlas](https://github.com/martgnz/es-atlas) (MIT);
  `scripts/build_geo.py` los convierte a GeoJSON con los códigos del INE.
- Código: MIT.
