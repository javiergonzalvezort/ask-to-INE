## Cómo funciona

```
pregunta ──► 1. interpretar ──► 2. consultar el INE ──► 3. gráfico + tabla ──► 4. redactar
             Qwen (tool calling)   API pública, en directo   Python elige        Qwen, solo con
             o reglas de respaldo  con caché y reintentos    mapa/barras/línea   cifras ya calculadas
```

1. **Interpretar.** Qwen rellena los argumentos de una sola herramienta, `consultar_ine(indicador, territorios,
   nivel, desde, hasta, grafico)`. El indicador es una lista cerrada de 13 opciones, y Python valida cada
   argumento contra el catálogo y los códigos oficiales de provincias y comunidades. Si el modelo falla, se usan
   reglas (palabras clave).
2. **Consultar.** Cada indicador ya tiene resuelta su tabla y sus filtros (se encontraron con el
   [MCP del INE](https://github.com/es-ine/mcp)). Así el modelo no tiene que navegar 166 operaciones y miles de
   tablas, algunas con nombres idénticos, que es donde un modelo pequeño se equivoca.
3. **Gráfico.** Mapa si se pide un desglose territorial, barras para comparar pocos territorios, línea para la
   evolución. Si un dato solo existe por comunidad (IPC, renta) o solo por provincia (natalidad), se adapta y se avisa.
4. **Redactar.** El modelo recibe frases con las cifras ya calculadas (ranking, variación, máximos) y escribe 2-4
   frases. La fuente (operación, tabla y filtros) la añade Python, no el modelo.

**Por qué un modelo pequeño y local.** Gratis, sin enviar datos a terceros y suficiente para una tarea acotada:
elegir entre opciones y redactar a partir de datos dados. Qwen3 sin modo razonamiento (`/no_think`) para que
responda rápido.

**Medición.** `eval/preguntas.jsonl` tiene preguntas con su interpretación correcta. `python -m src.ine.evaluate`
mide el acierto de las reglas y del modelo (indicador, territorios, tipo de periodo) y su latencia.

**También es un servidor MCP.** La herramienta `consultar_ine` se puede usar desde otros asistentes
(Claude, Cursor…) con la URL del Space terminada en `/gradio_api/mcp/sse`.

**Datos:** API JSON del INE (`servicios.ine.es/wstempus`), sin clave. Mapas: límites del IGN vía
[es-atlas](https://github.com/martgnz/es-atlas). Código abierto con licencia MIT.
