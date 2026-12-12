"""Cliente mínimo de la API JSON del INE (servicios.ine.es/wstempus), pública y sin clave.

- Reintentos: el servidor del INE a veces corta la conexión.
- Caché en memoria de 6 horas por consulta.
- Cada serie se clasifica por territorio (provincia / comunidad / nacional) leyendo sus metadatos.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

import pandas as pd
import requests

try:  # certificados del sistema (red corporativa con inspección SSL)
    import truststore

    truststore.inject_into_ssl()
except ImportError:  # pragma: no cover
    pass

BASE = "https://servicios.ine.es/wstempus/js/ES"
TTL_S = 6 * 3600
RETRIES = 3
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

_cache: dict[tuple, tuple[float, object]] = {}
_lock = threading.Lock()
_session = requests.Session()
_session.headers["User-Agent"] = "ask-to-ine (Hugging Face Space)"


class INEError(RuntimeError):
    pass


def get_json(path: str, params: list[tuple[str, str | int]]) -> object:
    key = (path, tuple(params))
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < TTL_S:
        return hit[1]
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            r = _session.get(f"{BASE}/{path}", params=params, timeout=(10, 60))
            r.raise_for_status()
            data = r.json()
            with _lock:
                _cache[key] = (time.time(), data)
            return data
        except Exception as exc:  # conexión cortada, 5xx, JSON vacío...
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise INEError(f"El INE no responde ({type(last).__name__}).")


def nivel_de(meta: list[dict]) -> tuple[str, str]:
    """(nivel, código) del territorio de una serie, a partir de sus metadatos."""
    # Primero provincia/comunidad: otras variables también contienen "Total" ("Totales de edad").
    for m in meta:
        var = str(m.get("T3_Variable") or "")
        if "Provincia" in var:
            return "provincia", str(m.get("Codigo") or "")
        if "Comunidad" in var or "Autónoma" in var:
            return "ccaa", str(m.get("Codigo") or "")
    return "nacional", "00"  # total nacional, o tabla sin desglose territorial


def periodo(anyo: int, p: str | None) -> str:
    p = (p or "").strip()
    if p.startswith("M") and p[1:].isdigit():
        return f"{MESES[int(p[1:]) - 1]} {anyo}"
    if p.startswith("T") and p[1:].isdigit():
        return f"{anyo} T{int(p[1:])}"
    if p and p not in ("A", "Anual"):  # "1 de enero de" -> "1 de enero de 2026"
        return f"{p} {anyo}"
    return str(anyo)


def fecha(punto: dict) -> pd.Timestamp:
    f = punto.get("Fecha")
    if isinstance(f, (int, float)):  # milisegundos
        return pd.Timestamp(datetime.fromtimestamp(f / 1000, tz=timezone.utc)).tz_localize(None).normalize()
    if isinstance(f, str):
        return pd.Timestamp(f[:10])
    return pd.Timestamp(year=int(punto["Anyo"]), month=1, day=1)


def datos_tabla(tabla: int, tv: tuple[str, ...], nult: int | None = None,
                desde: int | None = None, hasta: int | None = None) -> pd.DataFrame:
    """Observaciones de una tabla con filtros fijos: una fila por territorio y periodo."""
    params: list[tuple[str, str | int]] = [("tv", t) for t in tv] + [("tip", "AM")]
    if desde or hasta:
        params.append(("date", f"{desde or 1970}0101:{hasta or 2100}1231"))
    else:
        params.append(("nult", nult or 1))
    series = get_json(f"DATOS_TABLA/{tabla}", params)
    if not isinstance(series, list):
        raise INEError(f"Respuesta inesperada del INE para la tabla {tabla}.")
    rows = []
    for s in series:
        nivel, codigo = nivel_de(s.get("MetaData") or [])
        for d in s.get("Data") or []:
            if d.get("Valor") is None or d.get("Secreto"):
                continue
            rows.append({"nivel": nivel, "codigo": codigo, "serie": s.get("COD"), "fecha": fecha(d),
                         "periodo": periodo(int(d["Anyo"]), d.get("T3_Periodo")), "valor": float(d["Valor"])})
    df = pd.DataFrame(rows, columns=["nivel", "codigo", "serie", "fecha", "periodo", "valor"])
    # Si los filtros dejan más de una serie por territorio, nos quedamos con la primera (check_catalog lo vigila).
    first = df.drop_duplicates(["nivel", "codigo"])[["nivel", "codigo", "serie"]]
    return df.merge(first, on=["nivel", "codigo", "serie"]).sort_values(["nivel", "codigo", "fecha"])
