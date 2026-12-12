"""Territorios de España con sus códigos INE y reconocimiento de nombres en texto libre.

Provincias (variable INE 115) y comunidades autónomas (variable INE 70), con los mismos
códigos que usa el INE y que llevan los polígonos de assets/*.geojson.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

CCAA = {
    "01": "Andalucía", "02": "Aragón", "03": "Asturias", "04": "Illes Balears", "05": "Canarias",
    "06": "Cantabria", "07": "Castilla y León", "08": "Castilla-La Mancha", "09": "Cataluña",
    "10": "Comunitat Valenciana", "11": "Extremadura", "12": "Galicia", "13": "Comunidad de Madrid",
    "14": "Región de Murcia", "15": "Navarra", "16": "País Vasco", "17": "La Rioja", "18": "Ceuta", "19": "Melilla",
}
# código de provincia: (nombre, código de su comunidad)
PROVINCIAS = {
    "01": ("Araba/Álava", "16"), "02": ("Albacete", "08"), "03": ("Alicante", "10"), "04": ("Almería", "01"),
    "05": ("Ávila", "07"), "06": ("Badajoz", "11"), "07": ("Illes Balears", "04"), "08": ("Barcelona", "09"),
    "09": ("Burgos", "07"), "10": ("Cáceres", "11"), "11": ("Cádiz", "01"), "12": ("Castellón", "10"),
    "13": ("Ciudad Real", "08"), "14": ("Córdoba", "01"), "15": ("A Coruña", "12"), "16": ("Cuenca", "08"),
    "17": ("Girona", "09"), "18": ("Granada", "01"), "19": ("Guadalajara", "08"), "20": ("Gipuzkoa", "16"),
    "21": ("Huelva", "01"), "22": ("Huesca", "02"), "23": ("Jaén", "01"), "24": ("León", "07"),
    "25": ("Lleida", "09"), "26": ("La Rioja", "17"), "27": ("Lugo", "12"), "28": ("Madrid", "13"),
    "29": ("Málaga", "01"), "30": ("Murcia", "14"), "31": ("Navarra", "15"), "32": ("Ourense", "12"),
    "33": ("Asturias", "03"), "34": ("Palencia", "07"), "35": ("Las Palmas", "05"), "36": ("Pontevedra", "12"),
    "37": ("Salamanca", "07"), "38": ("Santa Cruz de Tenerife", "05"), "39": ("Cantabria", "06"),
    "40": ("Segovia", "07"), "41": ("Sevilla", "01"), "42": ("Soria", "07"), "43": ("Tarragona", "09"),
    "44": ("Teruel", "02"), "45": ("Toledo", "08"), "46": ("Valencia", "10"), "47": ("Valladolid", "07"),
    "48": ("Bizkaia", "16"), "49": ("Zamora", "07"), "50": ("Zaragoza", "02"), "51": ("Ceuta", "18"),
    "52": ("Melilla", "19"),
}
NACIONAL = "00"

# Alias -> ("provincia" | "ccaa" | "nacional", código). Los uniprovinciales (Madrid, Asturias...) se
# resuelven como provincia o comunidad según el nivel que tenga el indicador (ver Territorio.en_nivel).
_ALIAS_CCAA = {
    "andalucia": "01", "aragon": "02", "principado de asturias": "03", "baleares": "04", "islas baleares": "04",
    "canarias": "05", "islas canarias": "05", "castilla y leon": "07", "castilla la mancha": "08",
    "cataluna": "09", "catalunya": "09", "comunidad valenciana": "10", "comunitat valenciana": "10",
    "pais valenciano": "10", "extremadura": "11", "galicia": "12", "comunidad de madrid": "13",
    "region de murcia": "14", "comunidad foral de navarra": "15", "pais vasco": "16", "euskadi": "16",
}
_ALIAS_PROV = {
    "alava": "01", "araba": "01", "vitoria": "01", "alicante": "03", "alacant": "03", "elche": "03",
    "palma": "07", "mallorca": "07", "castellon": "12", "castello": "12", "coruna": "15", "la coruna": "15",
    "a coruna": "15", "santiago de compostela": "15", "gerona": "17", "guipuzcoa": "20", "san sebastian": "20",
    "donostia": "20", "lerida": "25", "logrono": "26", "orense": "32", "oviedo": "33", "gijon": "33",
    "gran canaria": "35", "tenerife": "38", "santander": "39", "pamplona": "31", "vizcaya": "48",
    "bilbao": "48", "vigo": "36", "cartagena": "30", "jerez": "11", "valencia": "46",
}
_ALIAS_NACIONAL = ["espana", "nacional", "total nacional", "todo el pais", "conjunto del pais"]


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", text)).strip()


@dataclass(frozen=True)
class Territorio:
    tipo: str  # "provincia" | "ccaa" | "nacional"
    codigo: str
    nombre: str

    @property
    def ccaa(self) -> str | None:
        if self.tipo == "ccaa":
            return self.codigo
        return PROVINCIAS[self.codigo][1] if self.tipo == "provincia" else None

    def uniprovincial(self) -> str | None:
        """Código de provincia si la comunidad tiene una sola provincia (Madrid, Asturias...)."""
        provs = provincias_de(self.ccaa) if self.ccaa else []
        return provs[0] if len(provs) == 1 else None


def provincias_de(ccaa: str) -> list[str]:
    return [p for p, (_, c) in PROVINCIAS.items() if c == ccaa]


def nombre(tipo: str, codigo: str) -> str:
    if tipo == "nacional":
        return "España"
    return CCAA[codigo] if tipo == "ccaa" else PROVINCIAS[codigo][0]


def _alias_table() -> list[tuple[str, Territorio]]:
    table: dict[str, Territorio] = {}
    for code, (name, _) in PROVINCIAS.items():
        for alias in {norm(name), *[norm(p) for p in name.split("/")]}:
            table[alias] = Territorio("provincia", code, name)
    for alias, code in _ALIAS_PROV.items():
        table[alias] = Territorio("provincia", code, PROVINCIAS[code][0])
    for code, name in CCAA.items():
        if norm(name) not in table:  # "Asturias", "Cantabria"... ya están como provincia
            table[norm(name)] = Territorio("ccaa", code, name)
    for alias, code in _ALIAS_CCAA.items():
        table[alias] = Territorio("ccaa", code, CCAA[code])
    for alias in _ALIAS_NACIONAL:
        table[alias] = Territorio("nacional", NACIONAL, "España")
    return sorted(table.items(), key=lambda kv: -len(kv[0]))  # primero los alias más largos


ALIASES = _alias_table()


def buscar(texto: str) -> list[Territorio]:
    """Territorios mencionados en el texto, en orden de aparición y sin repetir."""
    q = f" {norm(texto)} "
    found: list[tuple[int, Territorio]] = []
    for alias, terr in ALIASES:
        pattern = f" {alias} "
        start = q.find(pattern)
        while start != -1:
            found.append((start, terr))
            q = q[:start] + " " + "#" * (len(pattern) - 2) + " " + q[start + len(pattern):]  # consume el texto
            start = q.find(pattern)
    out: list[Territorio] = []
    for _, terr in sorted(found, key=lambda x: x[0]):
        if terr not in out:
            out.append(terr)
    return out


def resolver(nombre_o_codigo: str) -> Territorio | None:
    """Un territorio a partir de un nombre ('Madrid', 'Cataluña') o código ('prov:28', 'ccaa:09')."""
    m = re.fullmatch(r"(prov|provincia|ccaa):(\d{2})", nombre_o_codigo.strip())
    if m:
        tipo = "provincia" if m.group(1).startswith("prov") else "ccaa"
        return Territorio(tipo, m.group(2), nombre(tipo, m.group(2)))
    found = buscar(nombre_o_codigo)
    return found[0] if found else None
