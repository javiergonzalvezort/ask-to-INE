"""Catálogo curado de indicadores del INE.

Cada indicador ya tiene resuelta su tabla y los filtros fijos (`tv`, formato `FK_Variable:Id`),
encontrados con el MCP del INE (es-ine/mcp) y comprobados con scripts/check_catalog.py.
Así el modelo solo tiene que elegir *qué* indicador y *dónde*, nunca navegar el catálogo
completo del INE (166 operaciones, miles de tablas, tablas con nombres idénticos).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Fuente:
    tabla: int
    tv: tuple[str, ...]  # filtros fijos (todo menos el territorio)


@dataclass(frozen=True)
class Indicador:
    clave: str
    nombre: str
    descripcion: str  # también la lee el modelo para elegir
    unidad: str
    operacion: str  # nombre y código de la operación estadística
    fuentes: dict[str, Fuente]  # nivel ("provincia" | "ccaa") -> tabla
    palabras: tuple[str, ...]  # para el intérprete por reglas (sin tildes, minúsculas)
    decimales: int = 1
    periodicidad: str = "anual"  # anual | trimestral | mensual
    nota: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def niveles(self) -> list[str]:
        return list(self.fuentes)


INDICADORES: dict[str, Indicador] = {i.clave: i for i in [
    Indicador(
        "paro", "Tasa de paro", "Porcentaje de la población activa que está en paro (EPA), trimestral.",
        "%", "Encuesta de Población Activa (EPA, 293)",
        {"provincia": Fuente(65349, ("3:283910", "18:454")), "ccaa": Fuente(14506, ("18:454", "356:15668"))},
        ("paro", "desempleo", "parados", "desempleados", "epa", "sin trabajo"), 2, "trimestral"),
    Indicador(
        "ipc", "Inflación (IPC, variación anual)", "Variación anual del índice de precios de consumo, mensual.",
        "%", "Índice de Precios de Consumo (IPC, 25)",
        {"ccaa": Fuente(76136, ("762:304092", "3:74"))},
        ("ipc", "inflacion", "precios de consumo", "coste de la vida", "suben los precios", "carestia"), 1, "mensual"),
    Indicador(
        "poblacion", "Población residente", "Número de habitantes (Estadística Continua de Población), trimestral.",
        "personas", "Estadística Continua de Población (ECP, 450)",
        {"provincia": Fuente(56945, ("356:15668", "18:451"))},
        ("poblacion", "habitantes", "residentes", "cuanta gente", "censo", "padron"), 0, "trimestral",
        extra={"sumable": True}),
    Indicador(
        "natalidad", "Tasa bruta de natalidad", "Nacimientos por cada mil habitantes, anual.",
        "nacidos por mil habitantes", "Indicadores Demográficos Básicos (IDB, 33)",
        {"provincia": Fuente(1470, ())},
        ("natalidad", "nacimientos", "nacen", "bebes", "fecundidad"), 2),
    Indicador(
        "envejecimiento", "Población de 65 y más años", "Porcentaje de la población con 65 años o más, anual.",
        "%", "Indicadores Demográficos Básicos (IDB, 33)",
        {"provincia": Fuente(48887, ("357:10584",))},
        ("envejecimiento", "envejecida", "mayores", "65 anos", "tercera edad", "jubilados", "ancianos"), 2),
    Indicador(
        "renta", "Renta neta media por persona", "Renta anual neta media por persona (Encuesta de Condiciones de Vida).",
        "€", "Encuesta de Condiciones de Vida (ECV, 155)",
        {"ccaa": Fuente(49145, ("482:284048",))},
        ("renta", "ingresos", "salario medio de los hogares", "ricos", "riqueza", "cuanto se gana", "dinero"), 0,
        nota="La renta de cada año se refiere a los ingresos del año anterior a la encuesta."),
    Indicador(
        "pobreza", "Tasa de riesgo de pobreza", "Porcentaje de personas en riesgo de pobreza (ECV), anual.",
        "%", "Encuesta de Condiciones de Vida (ECV, 155)",
        {"ccaa": Fuente(49148, ("260:284042",))},
        ("pobreza", "pobres", "exclusion", "vulnerabilidad"), 1),
    Indicador(
        "pib_pc", "PIB per cápita", "Producto interior bruto por habitante a precios corrientes, anual.",
        "€", "Contabilidad Regional de España (CRE, 257)",
        {"provincia": Fuente(82285, ("3:72",)), "ccaa": Fuente(82285, ("3:72",))},
        ("pib", "producto interior bruto", "per capita", "economia", "riqueza por habitante", "crecimiento"), 0),
    Indicador(
        "vivienda", "Precio de la vivienda (variación anual)",
        "Variación anual del índice de precios de vivienda (compraventa, nueva y usada), trimestral.",
        "%", "Índice de Precios de Vivienda (IPV, 15)",
        {"ccaa": Fuente(79563, ("345:16463", "3:74"))},
        ("vivienda", "pisos", "casas", "comprar casa", "precio de la vivienda", "inmobiliario", "ipv"), 1, "trimestral"),
    Indicador(
        "alquiler", "Precio del alquiler (variación anual)", "Variación anual del índice de precios de vivienda en alquiler, anual.",
        "%", "Índice de Precios de Vivienda en Alquiler (IPVA, 432)",
        {"provincia": Fuente(59058, ("933:391802", "3:74"))},
        ("alquiler", "alquilar", "arrendamiento", "rentas de alquiler", "ipva"), 1,
        nota="Se publica con más de un año de retraso. No incluye País Vasco ni Navarra (régimen foral).",
        extra={"sin_datos": {"01", "20", "31", "48"}}),
    Indicador(
        "turismo", "Pernoctaciones hoteleras", "Noches que pasan los viajeros en hoteles (Encuesta de Ocupación Hotelera), mensual.",
        "pernoctaciones", "Encuesta de Ocupación Hotelera (EOH, 238)",
        {"provincia": Fuente(2074, ("433:284333", "96:9975")), "ccaa": Fuente(2074, ("433:284333", "96:9975"))},
        ("turismo", "turistas", "hoteles", "pernoctaciones", "viajeros", "visitantes"), 0, "mensual",
        extra={"sumable": True, "sin_datos": {"51", "52"}}),
    Indicador(
        "coste_laboral", "Coste laboral por trabajador", "Coste laboral total mensual por trabajador (ETCL), trimestral.",
        "€/mes", "Encuesta Trimestral de Coste Laboral (ETCL, 303)",
        {"ccaa": Fuente(6061, ("506:284446", "230:12096"))},
        ("coste laboral", "salario", "salarios", "sueldo", "sueldos", "cuanto cuesta un trabajador", "coste por trabajador"),
        0, "trimestral", nota="Sin datos de Ceuta y Melilla.", extra={"sin_datos": {"18", "19"}}),
    Indicador(
        "empresas", "Empresas activas", "Número de empresas activas (Directorio Central de Empresas, DIRCE), anual.",
        "empresas", "Directorio Central de Empresas (DIRCE, 43)",
        {"provincia": Fuente(39374, ("336:15723",))},
        ("empresas", "negocios", "companias", "dirce", "tejido empresarial"), 0, extra={"sumable": True}),
]}

FUERA = "fuera_de_catalogo"


def tabla_url(tabla: int) -> str:
    return f"https://www.ine.es/jaxiT3/Tabla.htm?t={tabla}"


def lista_para_usuario() -> str:
    return "\n".join(f"- **{i.nombre}** ({'/'.join(n.replace('ccaa', 'comunidad') for n in i.niveles)})"
                     for i in INDICADORES.values())
