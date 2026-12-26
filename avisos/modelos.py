"""Reconoce qué gráfica es un producto a partir de su nombre."""
import re

# Cosas que mencionan una gráfica pero no lo son: ordenadores, portátiles y accesorios.
_NO_ES_GRAFICA = re.compile(
    r"\bPCs?\b|ordenador|ordinateur|port[aá]til|portable|laptop|notebook|sobremesa|workstation|\bryzen\b|\bcore\s+(?:ultra|i\d)"
    r"|\bSSD\b|\bRAM\b|pulgadas|refrigeraci[oó]n\s+(?:por\s+agua|l[ií]quida)|water\s?block"
    r"|wasserk[uü]hler|bloque\s+de\s+agua|backplate|soporte|\bcable\b|adaptador|\briser\b|\begpu\b|\bcaja\b"
    r"|fuente\s+de\s+alimentaci[oó]n|\bmonitor\b",
    re.I,
)
_REACONDICIONADO = re.compile(
    r"reacondicionad|reconditionn|gebraucht|\breaco\b|como\s+nuev|segunda\s+mano|renewed|refurbished|\busad[oa]\b|\boutlet\b", re.I
)

# El orden importa: primero los nombres más largos.
_PATRONES = [
    ("RX 9070 XT", re.compile(r"(?<!\d)9070\s*-?\s*XT", re.I), None),
    ("RX 9070 GRE", re.compile(r"(?<!\d)9070\s*-?\s*GRE", re.I), None),
    ("RX 9070", re.compile(r"(?<!\d)9070(?!\d)", re.I), None),
    ("RTX 5070 Ti", re.compile(r"(?<!\d)5070\s*-?\s*Ti", re.I), None),
    ("RTX 5070", re.compile(r"(?<!\d)5070(?!\d)", re.I), None),
    ("RTX 5080", re.compile(r"(?<!\d)5080(?!\d)", re.I), None),
    ("RX 9060 XT 16GB", re.compile(r"(?<!\d)9060\s*-?\s*XT", re.I), 16),
    ("RTX 5060 Ti 16GB", re.compile(r"(?<!\d)5060\s*-?\s*Ti", re.I), 16),
]


def es_reacondicionado(nombre):
    return bool(_REACONDICIONADO.search(nombre))


def identificar(nombre):
    """Devuelve el modelo ('RX 9070 XT') o None si no es una gráfica que vigilemos."""
    if _NO_ES_GRAFICA.search(nombre) or re.search(r"\bsuper\b", nombre, re.I):
        return None
    for modelo, patron, memoria in _PATRONES:
        if patron.search(nombre):
            # "16GB", "16 Go" o "16384 MB"
            if memoria and not re.search(rf"(?<!\d)(?:{memoria}\s?G|{memoria}[.,]?384\s?MB)", nombre, re.I):
                return None  # versión de 8 GB o memoria sin indicar
            return modelo
    return None
