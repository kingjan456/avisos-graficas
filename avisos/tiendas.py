"""Descarga y lee los precios de cada tienda.

Cada tienda va en su propio hilo, con una pausa entre páginas para no molestar.
Si una tienda falla o bloquea, se anota el error y se sigue con las demás.
"""
import gzip
import html
import http.cookiejar
import json
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote, urljoin

from .modelos import es_reacondicionado, identificar

AGENTE = "Mozilla/5.0 (compatible; price-check/0.1)"
PAUSA = 0.7


class Navegador:
    def __init__(self):
        self._abrir = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self._primera = True

    def leer(self, url):
        if not self._primera:
            time.sleep(PAUSA)
        self._primera = False
        pedido = urllib.request.Request(
            url,
            headers={"User-Agent": AGENTE, "Accept-Encoding": "gzip", "Accept-Language": "es-ES,es;q=0.9"},
        )
        for intento in (1, 2):
            try:
                with self._abrir.open(pedido, timeout=20) as r:
                    datos = r.read()
                    if r.headers.get("Content-Encoding") == "gzip":
                        datos = gzip.decompress(datos)
                    return datos.decode("utf-8", "replace")
            except urllib.error.HTTPError as e:
                # Un 4xx es una negativa: no se insiste.
                if e.code < 500 or intento == 2:
                    raise
            except (urllib.error.URLError, TimeoutError):
                if intento == 2:
                    raise
            time.sleep(2)


def _texto(trozo):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", trozo))).strip()


def _euros(texto):
    """'1.449,00' -> 1449.0"""
    return float(re.sub(r"[^\d,]", "", texto).replace(",", "."))


def _oferta(tienda, nombre, precio, stock, url, vendedor=None):
    nombre = _texto(nombre)
    modelo = identificar(nombre)
    if not modelo or not precio:
        return None
    return {
        "modelo": modelo,
        "tienda": tienda,
        "vendedor": vendedor or tienda,
        "nombre": nombre,
        "precio": round(float(precio), 2),
        "stock": bool(stock),
        "reacondicionado": es_reacondicionado(nombre),
        "url": quote(url, safe=":/?&=%#+,;@~"),  # sin tildes, que algunos correos rompen
    }


# --- Lectores: reciben el HTML y devuelven ofertas -------------------------------------------

def leer_pccomponentes(t):
    salida = []
    for m in re.finditer(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", t, re.S):
        try:
            d = json.loads(m.group(1), strict=False)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("@type") != "ItemList":
            continue
        for e in d.get("itemListElement", []):
            p = e.get("item") or {}
            o = p.get("offers") or {}
            salida.append(_oferta(
                "PcComponentes", p.get("name", ""), o.get("price"),
                str(o.get("availability", "")).endswith("InStock"),
                p.get("url", ""), (o.get("seller") or {}).get("name"),
            ))
    return salida


def leer_coolmod(t):
    salida = []
    for b in re.findall(r"<article[^>]*product-card.*?</article>", t, re.S):
        m = re.search(r'<a href="([^"]+)"\s+data-itemname="([^"]+)".*?data-itemprice="([\d.]+)"', b, re.S)
        if not m:
            continue
        # El dato interno dice "InStock" aunque esté agotado: manda el texto visible.
        agotado = re.search(r"agotado|sin stock|no disponible", _texto(b), re.I)
        salida.append(_oferta("Coolmod", m[2], float(m[3]), not agotado, urljoin("https://www.coolmod.com", m[1])))
    return salida


def leer_alternate(t):
    salida = []
    for b in re.split(r'(?=<a[^>]*class="[^"]*productBox)', t)[1:]:
        enlace = re.search(r'href="([^"]+)"', b)
        nombre = re.search(r'class="product-name[^"]*">(.*?)</div>', b, re.S)
        precio = re.search(r'class="price[^"]*">\s*€\s*([\d.]+,\d{2})', b)
        estado = re.search(r'class="[^"]*delivery-info[^"]*">(.*?)</div>', b, re.S)
        if not (enlace and nombre and precio):
            continue
        estado = _texto(estado[1]) if estado else ""
        stock = re.search(r"en stock|disponible", estado, re.I) and not re.search(r"\bno\b", estado, re.I)
        salida.append(_oferta("Alternate", nombre[1], _euros(precio[1]), stock,
                              urljoin("https://www.alternate.es", html.unescape(enlace[1]))))
    return salida


def leer_neobyte(t):
    salida = []
    for b in re.findall(r"<article[^>]*js-product-miniature.*?</article>", t, re.S):
        nombre = re.search(r'product-title">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        precio = re.search(r'class="product-price"[^>]*content="([\d.]+)"', b)
        if not (nombre and precio):
            continue
        # Las agotadas salen con precio y sin ningún aviso: solo les falta el botón de compra.
        comprable = 'data-button-action="add-to-cart"' in b
        salida.append(_oferta("Neobyte", nombre[2], float(precio[1]), comprable, nombre[1]))
    return salida


def leer_chollometro(t):
    """Chollos publicados por la comunidad: incluye Amazon, MediaMarkt y otras tiendas."""
    salida = {}
    for m in re.finditer(r"data-vue3='([^']*ThreadMainListItemNormalizer[^']*)'", t):
        try:
            h = json.loads(html.unescape(m.group(1)))["props"]["thread"]
        except (ValueError, KeyError):
            continue
        titulo, precio = h.get("title") or "", h.get("price")
        modelo = identificar(titulo)
        if not modelo or not precio or h.get("type") != "Deal":
            continue
        fin = (h.get("endDate") or {}).get("timestamp")
        salida[h["threadId"]] = {
            "id": str(h["threadId"]),
            "fecha": datetime.fromtimestamp(h["publishedAt"], timezone.utc).isoformat(timespec="minutes"),
            "fin": datetime.fromtimestamp(fin, timezone.utc).isoformat(timespec="minutes") if fin else "",
            "modelo": modelo,
            "precio": round(float(precio), 2),
            "comercio": (h.get("merchant") or {}).get("merchantName") or h.get("linkHost") or "",
            "titulo": titulo.strip(),
            "cupon": h.get("voucherCode") or "",
            "caducado": bool(h.get("isExpired")),
            "reacondicionado": es_reacondicionado(titulo),
            "url": f"https://www.chollometro.com/ofertas/{h['titleSlug']}-{h['threadId']}",
        }
    return list(salida.values())


# --- Qué páginas se miran -------------------------------------------------------------------

_PCC = "https://www.pccomponentes.com/categorias/tarjetas-graficas/"
_CM = "https://www.coolmod.com/tarjetas-graficas/serie-"
_ALT = "https://www.alternate.es/listing.xhtml?q="
_CH = "https://www.chollometro.com/categorias/"

TIENDAS = {
    "PcComponentes": (leer_pccomponentes, [_PCC + s for s in (
        "amd-rx-9070-xt", "amd-rx-9070", "nvidia-rtx-5070-ti", "nvidia-rtx-5070",
        "nvidia-rtx-5080", "amd-rx-9060-xt", "nvidia-rtx-5060-ti")]),
    "Coolmod": (leer_coolmod, [_CM + s + "/" for s in (
        "rx-9070-xt", "rx-9070", "rtx-5070-ti", "rtx-5070", "rtx-5080", "rx-9060-xt", "rtx-5060-ti")]),
    "Alternate": (leer_alternate, [_ALT + s for s in (
        "rx+9070+xt", "rx+9070", "rx+9070+gre", "rtx+5070+ti", "rtx+5070", "rtx+5080",
        "rx+9060+xt+16gb", "rtx+5060+ti+16gb")]),
    "Neobyte": (leer_neobyte, [
        "https://www.neobyte.es/tarjetas-graficas-amd-150",
        "https://www.neobyte.es/tarjetas-graficas-amd-150?page=2",
        "https://www.neobyte.es/tarjetas-graficas-nvidia-149",
        "https://www.neobyte.es/tarjetas-graficas-nvidia-149?page=2"]),
}
CHOLLOS_ULTIMOS = [_CH + "tarjetas-graficas"]
CHOLLOS_TODOS = CHOLLOS_ULTIMOS + [_CH + s for s in (
    "radeon-rx-9070-xt", "radeon-rx-9070", "rtx-5070-ti", "rtx-5070")]


def _mirar(lector, urls):
    nav, filas, errores = Navegador(), [], []
    for u in urls:
        try:
            filas += [x for x in lector(nav.leer(u)) if x]
        except Exception as e:  # una página rota no debe tirar el resto
            errores.append(f"{u}: {type(e).__name__} {e}"[:200])
            if not filas and getattr(e, "code", None) in (401, 403, 429):
                break  # la tienda no nos deja entrar: no se insiste con el resto
    return filas, errores


def recoger_precios(config):
    """Devuelve (ofertas, informe por tienda)."""
    with ThreadPoolExecutor(len(TIENDAS)) as ex:
        tareas = {n: ex.submit(_mirar, *v) for n, v in TIENDAS.items()}
    ofertas, informe = {}, {}
    for nombre, tarea in tareas.items():
        filas, errores = tarea.result()
        for o in filas:
            if o["precio"] >= config["modelos"][o["modelo"]]["minimo_creible"]:
                ofertas[o["url"]] = o
        propias = [o for o in ofertas.values() if o["tienda"] == nombre]
        informe[nombre] = {
            "paginas": len(TIENDAS[nombre][1]),
            "ofertas": len(propias),
            "con_stock": sum(o["stock"] for o in propias),
            "errores": errores,
        }
    return sorted(ofertas.values(), key=lambda o: (o["modelo"], o["precio"])), informe


def recoger_chollos(config, todos=False):
    filas, errores = _mirar(leer_chollometro, CHOLLOS_TODOS if todos else CHOLLOS_ULTIMOS)
    unicos = {c["id"]: c for c in filas if c["precio"] >= config["modelos"][c["modelo"]]["minimo_creible"]}
    return list(unicos.values()), {"ofertas": len(unicos), "errores": errores}
