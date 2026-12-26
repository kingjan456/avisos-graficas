"""Titulares sobre el precio de las gráficas, leídos de los canales RSS de varios medios.

Cada canal solo guarda sus últimos días, así que aquí se van acumulando. Los usa la tarea de Claude,
que desde su nube no puede abrir esas webs, y el correo cuando un día no hay análisis.
"""
import html
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from .tiendas import Navegador

DIAS = 10
MAXIMO = 40
CANALES = {  # medio: (canal, idioma)
    "El Chapuzas Informático": ("https://elchapuzasinformatico.com/feed/", "es"),
    "HardZone": ("https://hardzone.es/feed/", "es"),
    "Profesional Review": ("https://www.profesionalreview.com/feed/", "es"),
    "MuyComputer": ("https://www.muycomputer.com/feed/", "es"),
    "Xataka": ("https://www.xataka.com/feedburner.xml", "es"),
    "TechPowerUp": ("https://www.techpowerup.com/rss/news", "en"),
    "Tom's Hardware": ("https://www.tomshardware.com/feeds.xml", "en"),
    "Wccftech": ("https://wccftech.com/feed/", "en"),
    "PC Games Hardware": ("https://www.pcgameshardware.de/feed.cfm?menu_alias=home", "de"),
    "ComputerBase": ("https://www.computerbase.de/rss/news.xml", "de"),
}

_GRAFICAS = re.compile(
    r"\bRX ?[79]\d{3}|\bRTX ?[56]0\d\d|\bRadeon|\bGeForce|\bGDDR\d|\bRDNA|tarjetas? gr[áa]ficas?|graphics cards?|"
    r"video cards?|Grafikkarten?|\bGPUs?\b", re.I)
_MERCADO = re.compile(
    r"\bpreci|\bprice|\bpricing|\bpreis|\bMSRP|\bPVP|\bUVP|\bsub(e|en|ir|ida|irá|irán)\b|\bbaj(a|an|ar|ada|ará)\b|\bcar[ao]s?\b|"
    r"\bbarat|\bcheap|\bexpensive|\bteur|\bgünstig|\bstock\b|\bshortage|\bsupply|\bescasez|\bknapp|\bagotad|\brestock|"
    r"\boferta|\brebaja|\bdescuento|\bdiscount|\bdeals?\b|\blanza(rá|miento)?\b|\blaunch|\brelease date|\bdiscontinu|"
    r"\bdescatalog|\bCES 20\d\d", re.I)
_FUERA = re.compile(r"port[áa]til|laptop|notebook|preensamblad|prebuilt|mini.?pc|smartphone|galaxy|iphone|giveaway|sorteo", re.I)


def relevante(titulo, extracto=""):
    """Habla de gráficas de sobremesa y de algo que mueve su precio. La gráfica o el precio tienen que salir en el titular."""
    if _FUERA.search(titulo):
        return False
    todo = f"{titulo} {extracto}"
    en_titular = bool(_GRAFICAS.search(titulo)) + bool(_MERCADO.search(titulo))
    return en_titular >= 1 and bool(_GRAFICAS.search(todo)) and bool(_MERCADO.search(todo))


def _limpio(texto, largo):
    texto = re.sub(r"<[^>]+>", " ", html.unescape(texto or ""))
    texto = re.sub(r"\s+", " ", html.unescape(texto)).strip()
    return texto if len(texto) <= largo else texto[:largo].rsplit(" ", 1)[0] + "…"


def _fecha(texto):
    texto = (texto or "").strip()
    try:
        f = parsedate_to_datetime(texto)
    except (TypeError, ValueError):
        try:
            f = datetime.fromisoformat(texto)
        except ValueError:
            return None
    return f if f.tzinfo else f.replace(tzinfo=timezone.utc)


def leer_canal(texto, medio, idioma):
    """Entradas de un canal RSS o Atom que tratan de precios de gráficas."""
    salida = []
    for e in ET.fromstring(texto.lstrip("\ufeff \r\n")).iter():
        if e.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        campos, url = {}, ""
        for c in e:
            nombre = c.tag.rsplit("}", 1)[-1]
            campos.setdefault(nombre, c.text or "")
            if nombre == "link" and not url:
                url = (c.get("href") or c.text or "").strip()
        titulo = _limpio(campos.get("title"), 160)
        extracto = _limpio(campos.get("description") or campos.get("summary"), 300)
        fecha = _fecha(campos.get("pubDate") or campos.get("published") or campos.get("updated") or campos.get("date"))
        if fecha and url.startswith("https://") and relevante(titulo, extracto):
            salida.append({"fecha": fecha.date().isoformat(), "medio": medio, "idioma": idioma,
                           "titulo": titulo, "url": url, "extracto": extracto})
    return salida


def recoger(previas, ahora):
    """Junta lo nuevo con lo ya guardado. Devuelve (noticias, informe por medio)."""
    def uno(par):
        medio, (canal, idioma) = par
        try:
            return medio, leer_canal(Navegador().leer(canal), medio, idioma), None
        except Exception as e:  # un medio caído no debe parar el resto
            return medio, [], f"{type(e).__name__} {e}"[:120]

    with ThreadPoolExecutor(5) as grupo:
        leidas = list(grupo.map(uno, CANALES.items()))
    todas = {n["url"]: n for n in previas}
    for _, nuevas, _ in leidas:
        todas.update({n["url"]: n for n in nuevas})
    limite = (ahora - timedelta(days=DIAS)).date().isoformat()
    vivas = sorted((n for n in todas.values() if n["fecha"] >= limite), key=lambda n: n["fecha"], reverse=True)
    return vivas[:MAXIMO], {medio: error for medio, _, error in leidas}
