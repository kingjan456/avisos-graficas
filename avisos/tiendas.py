"""Descarga y lee los precios de cada fuente.

Cada fuente va en su propio hilo, con una pausa entre páginas para no molestar.
Si una falla o bloquea, se anota el error y se sigue con las demás.

Hay cuatro tipos de fuente:
- Tiendas leídas directamente (TIENDAS).
- Geeknetic, un comparador que da el precio de otras tiendas, como PcComponentes o PCBox.
- Chollos publicados por la comunidad: Chollometro, Mydealz (Alemania) y Dealabs (Francia).
- GPU Price History, con el precio de cada día en España desde 2025.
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
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urljoin

from .modelos import es_reacondicionado, identificar

AGENTE = "Mozilla/5.0 (compatible; price-check/0.1)"
PAUSA = 0.7


class Navegador:
    def __init__(self, pausa=PAUSA):
        self._pausa = pausa
        self._abrir = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self._primera = True

    def leer(self, url):
        if not self._primera:
            time.sleep(self._pausa)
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


def _oferta(tienda, nombre, precio, stock, url, vendedor=None, usado=False, fuente=None, envio=0):
    nombre = _texto(nombre)
    modelo = identificar(nombre)
    if not modelo or not precio:
        return None
    return {
        "modelo": modelo,
        "tienda": tienda,
        "fuente": fuente or tienda,
        "vendedor": vendedor or tienda,
        "nombre": nombre,
        "precio": round(float(precio), 2),
        "stock": bool(stock),
        "envio": round(float(envio), 2),
        "reacondicionado": usado or es_reacondicionado(nombre),
        "url": quote(url, safe=":/?&=%#+,;@~"),  # sin tildes, que algunos correos rompen
    }


# --- Lectores: reciben el HTML y devuelven ofertas -------------------------------------------

def _productos_ld(t):
    """Productos con precio dentro de los datos estructurados (JSON-LD) de la página."""
    def baja(d):
        if isinstance(d, list):
            for x in d:
                yield from baja(x)
        elif isinstance(d, dict):
            if d.get("@type") == "Product" and isinstance(d.get("offers"), dict):
                yield d
            else:
                for v in d.values():
                    yield from baja(v)

    for m in re.finditer(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", t, re.S):
        try:
            yield from baja(json.loads(m[1], strict=False))
        except ValueError:
            continue


def leer_caseking(t):
    """La web española: la alemana enseña otros precios y otro stock. «Limited» es que quedan pocas."""
    return [_oferta("Caseking", p.get("name", ""), p["offers"].get("price"),
                    str(p["offers"].get("availability", "")).endswith(("InStock", "LimitedAvailability")), p.get("url", ""))
            for p in _productos_ld(t)]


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


def _prestashop(tienda):
    def leer(t):
        salida = []
        for b in re.split(r"(?=<(?:article|div)[^>]*js-product-miniature)", t)[1:]:
            nombre = re.search(r'product-title">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
            precio = re.search(r'class="product-price"[^>]*content="([\d.]+)"', b)
            if not (nombre and precio):
                continue
            # Algunas agotadas salen con precio y sin aviso: solo les falta el botón de compra.
            comprable = 'data-button-action="add-to-cart"' in b and "product-unavailable" not in b
            salida.append(_oferta(tienda, nombre[2], float(precio[1]), comprable, nombre[1]))
        return salida
    return leer


leer_neobyte = _prestashop("Neobyte")
leer_redcomputer = _prestashop("RedComputer")  # ASUS by Macman tiene el mismo catálogo y precios: no se cuenta aparte


def leer_life(t):
    salida = []
    for b in re.findall(r'<li class="post-\d+ product.*?</li>', t, re.S):
        nombre = re.search(r'loop-product__title">(.*?)</h2>', b, re.S)
        enlace = re.search(r'<a href="(https://lifeinformatica\.com/tienda/[^"]+)"', b)
        zona = re.search(r"<ins\b.*?</ins>", b, re.S)  # precio rebajado, si lo hay
        precio = re.search(r'Price-amount amount">\s*(?:<bdi>)?\s*([\d.]+(?:,\d{1,2})?)', zona[0] if zona else b)
        if nombre and enlace and precio:
            texto = _texto(b)
            stock = "Añadir al carrito" in texto and not re.search(r"agotado|sin stock", texto, re.I)
            salida.append(_oferta("Life Informática", nombre[1], _euros(precio[1]), stock, enlace[1]))
    return salida


def leer_ibertronica(t):
    salida = []
    for b in re.split(r'(?=\{"id":"\w{26}","name":"(?:[^"\\]|\\.)*","type":"simple")', t)[1:]:
        m = re.match(r'\{"id":"\w+","name":"((?:[^"\\]|\\.)*)".*?"slug":"([^"]+)","soon":(\w+),"condition":"(\w+)"'
                     r'.*?"storehouse":\{"id":"[^"]*","stock":(\d+).*?"discountTax":(\d+)', b, re.S)
        if m:
            stock = int(m[5]) > 0 and m[3] == "false"
            salida.append(_oferta("Ibertrónica", json.loads(f'"{m[1]}"'), int(m[6]) / 100, stock,
                                  "https://www.ibertronica.es/" + m[2], usado=m[4] != "new"))
    return salida


# --- Geeknetic: comparador con el precio de muchas tiendas -----------------------------------

_GEEK = "https://www.geeknetic.es"
GEEKNETIC = [f"{_GEEK}/comparador-precios/tarjetas-graficas/{s}/" for s in (
    "amd-radeon-rx-9070-xt", "amd-radeon-rx-9070", "nvidia-geforce-rtx-5070-ti", "nvidia-geforce-rtx-5070",
    "nvidia-geforce-rtx-5080", "amd-radeon-rx-9060-xt", "nvidia-geforce-rtx-5060-ti")]
# PCBox, Beep y App Informática son la misma empresa, con los mismos precios.
_NOMBRES = {"PC Componentes": "PcComponentes", "NeoByte": "Neobyte", "PCBox": "PCBox / Beep", "Beep": "PCBox / Beep",
            "Life Informatica": "Life Informática", "Ibertronica": "Ibertrónica", "Powerplanet": "PowerPlanet"}
FICHAS_POR_MODELO = 4
HORAS_FICHA = 12


def leer_geeknetic_lista(t):
    """[(modelo, nombre, ruta de la ficha, precio desde)]"""
    salida = []
    for b in re.findall(r"<article class='product'.*?</article>", t, re.S):
        titulo = re.search(r"product-title'>\s*<a href='([^']+/comprar/)'[^>]*>(.*?)</a>", b, re.S)
        precio = re.search(r"product-price-amount'>\s*([\d.]+(?:,\d+)?)", b)
        modelo = titulo and identificar(_texto(titulo[2]))
        if modelo and precio:
            salida.append((modelo, _texto(titulo[2]), titulo[1], _euros(precio[1])))
    return salida


def leer_geeknetic_ficha(t, nombre, ruta):
    salida = []
    for b in re.split(r"(?=<div id='offer-\d+')", t)[1:]:
        datos = re.search(r"data-availablilty='(\w*)' data-condition='(\w*)' data-price='([\d.]+)'", b)
        tienda = re.search(r"product-merchant>(.*?)</div>", b, re.S)
        total = re.search(r"product-offer-total'>.*?([\d.]+,\d{2})", b, re.S)
        if datos and tienda:
            precio, tienda = float(datos[3]), _texto(tienda[1])
            envio = max(0, _euros(total[1]) - precio) if total else 0
            salida.append(_oferta(_NOMBRES.get(tienda, tienda), nombre, precio, datos[1] == "yes", _GEEK + ruta,
                                  usado=datos[2] != "new", fuente="Geeknetic", envio=envio))
    return [o for o in salida if o]


def marcar_reacondicionadas(ofertas, sabidas=()):
    """Geeknetic da por nuevas las reacondicionadas de PcComponentes, que salen en la misma ficha que la nueva.

    Si la tienda aparece dos veces, la cara es la nueva. sabidas: precios que ya se vio que eran de una
    reacondicionada, por si la nueva se agota y la otra se queda sola.
    """
    suyas = [o for o in ofertas if o["tienda"] == "PcComponentes"]
    nueva = max((o["precio"] for o in suyas), default=0)
    for o in suyas:
        if o["precio"] < nueva * 0.97 or o["precio"] in sabidas:
            o["reacondicionado"] = True
    return ofertas


def recoger_geeknetic(cache, ahora):
    """Mira la lista de cada modelo y abre solo las fichas más baratas que hayan cambiado.

    Devuelve (ofertas, errores, cache nueva). La cache evita pedir otra vez una ficha con el mismo precio.
    """
    nav, vistos, ofertas, errores, nueva = Navegador(), {}, [], [], {}
    for u in GEEKNETIC:
        try:
            for modelo, nombre, ruta, precio in leer_geeknetic_lista(nav.leer(u)):
                vistos.setdefault(modelo, {})[ruta] = (precio, nombre)
        except Exception as e:
            errores.append(f"{u}: {type(e).__name__} {e}"[:200])
            if not vistos and getattr(e, "code", None) in (401, 403, 429):
                break
    for fichas in vistos.values():
        for ruta, (precio, nombre) in sorted(fichas.items(), key=lambda x: x[1])[:FICHAS_POR_MODELO]:
            previa = cache.get(ruta)
            if previa and previa["desde"] == precio and (
                    ahora - datetime.fromisoformat(previa["fecha"])) < timedelta(hours=HORAS_FICHA):
                nueva[ruta] = previa
                marcar_reacondicionadas(previa["ofertas"])
            else:
                try:
                    sabidas = {o["precio"] for o in previa["ofertas"] if o["reacondicionado"]} if previa else ()
                    filas = marcar_reacondicionadas(leer_geeknetic_ficha(nav.leer(_GEEK + ruta), nombre, ruta), sabidas)
                    nueva[ruta] = {"fecha": ahora.isoformat(timespec="minutes"), "desde": precio, "ofertas": filas}
                except Exception as e:
                    errores.append(f"{ruta}: {type(e).__name__} {e}"[:200])
                    continue
            ofertas += nueva[ruta]["ofertas"]
    return ofertas, errores, nueva


# --- Histórico de precios en España ----------------------------------------------------------

# Datos de gpupricehistory.com, licencia CC BY-NC 4.0. No están los modelos de 16 GB que esa web mezcla con los de 8.
HISTORICO = {"RX 9070 XT": "rx-9070-xt", "RX 9070": "rx-9070", "RTX 5070 Ti": "rtx-5070-ti",
             "RTX 5070": "rtx-5070", "RTX 5080": "rtx-5080"}


def leer_historico(t):
    """{fecha: precio mínimo de ese día}, tal como lo publica la web. Se limpia al usarlo (historico.limpiar)."""
    dias = {}
    for f, p in re.findall(r'\{"date":"(\d{4}-\d\d-\d\d)[^"]*","price":\{"min":([\d.]+)', t.replace('\\"', '"')):
        dias[f] = min(float(p), dias.get(f, float("inf")))
    return dias


def recoger_historico():
    nav, salida, errores = Navegador(), {}, []
    for modelo, s in HISTORICO.items():
        u = f"https://gpupricehistory.com/es/{s}"
        try:
            salida[modelo] = leer_historico(nav.leer(u))
        except Exception as e:
            errores.append(f"{u}: {type(e).__name__} {e}"[:200])
            if getattr(e, "code", None) in (401, 403, 429):
                break
    return salida, errores


# --- Chollos de la comunidad -----------------------------------------------------------------

def leer_chollometro(t, web="https://www.chollometro.com/ofertas/", pais="ES"):
    """Chollos publicados por la comunidad: incluye Amazon, MediaMarkt y otras tiendas.

    Mydealz y Dealabs usan el mismo sistema. De ellas solo valen Amazon y PcComponentes, que suelen enviar a España.
    """
    salida = {}
    hilos = list(re.finditer(r"data-vue3='([^']*ThreadMainListItemNormalizer[^']*)'", t))
    if not hilos:
        raise ValueError("no trae ningún chollo de nada: puede que la web haya cambiado")
    for m in hilos:
        try:
            h = json.loads(html.unescape(m.group(1)))["props"]["thread"]
        except (ValueError, KeyError):
            continue
        titulo, precio = h.get("title") or "", h.get("price")
        modelo = identificar(titulo)
        if not modelo or not precio or h.get("type") != "Deal":
            continue
        comercio = (h.get("merchant") or {}).get("merchantName") or h.get("linkHost") or ""
        if pais != "ES" and not re.search(r"amazon|pc ?componentes", comercio, re.I):
            continue
        fin = (h.get("endDate") or {}).get("timestamp")
        salida[h["threadId"]] = {
            "id": ("" if pais == "ES" else pais + "-") + str(h["threadId"]),
            "pais": pais,
            "fecha": datetime.fromtimestamp(h["publishedAt"], timezone.utc).isoformat(timespec="minutes"),
            "fin": datetime.fromtimestamp(fin, timezone.utc).isoformat(timespec="minutes") if fin else "",
            "modelo": modelo,
            "precio": round(float(precio), 2),
            "comercio": comercio,
            "titulo": titulo.strip(),
            "cupon": h.get("voucherCode") or "",
            "caducado": bool(h.get("isExpired")),
            "reacondicionado": es_reacondicionado(titulo),
            "url": f"{web}{h['titleSlug']}-{h['threadId']}",
        }
    return list(salida.values())


def leer_mydealz(t):
    return leer_chollometro(t, "https://www.mydealz.de/deals/", "DE")


def leer_dealabs(t):
    return leer_chollometro(t, "https://www.dealabs.com/bons-plans/", "FR")


# --- Qué páginas se miran -------------------------------------------------------------------

_CM = "https://www.coolmod.com/tarjetas-graficas/serie-"
_ALT = "https://www.alternate.es/listing.xhtml?q="
_RED = "https://www.redcomputer.es/tarjetas-graficas-"
_LIFE = "https://lifeinformatica.com/"
_IBER = "https://www.ibertronica.es/componentes/integracion/tarjetas-graficas?page="
_CK = "https://www.caseking.es/componentes/tarjetas-graficas/tarjetas-graficas-"
_CH = "https://www.chollometro.com/categorias/"

# nombre: (lector, páginas, segundos entre páginas)
TIENDAS = {
    "Coolmod": (leer_coolmod, [_CM + s + "/" for s in (
        "rx-9070-xt", "rx-9070", "rtx-5070-ti", "rtx-5070", "rtx-5080", "rx-9060-xt", "rtx-5060-ti")], PAUSA),
    "Alternate": (leer_alternate, [_ALT + s for s in (
        "rx+9070+xt", "rx+9070", "rx+9070+gre", "rtx+5070+ti", "rtx+5070", "rtx+5080",
        "rx+9060+xt+16gb", "rtx+5060+ti+16gb")], PAUSA),
    "Neobyte": (leer_neobyte, [
        "https://www.neobyte.es/tarjetas-graficas-amd-150",
        "https://www.neobyte.es/tarjetas-graficas-amd-150?page=2",
        "https://www.neobyte.es/tarjetas-graficas-nvidia-149",
        "https://www.neobyte.es/tarjetas-graficas-nvidia-149?page=2"], PAUSA),
    "RedComputer": (leer_redcomputer, [_RED + s for s in (
        "amd-130", "amd-130?page=2", "nvidia-rtx-10000020", "nvidia-rtx-10000020?page=2",
        "nvidia-rtx-10000020?page=3", "nvidia-rtx-10000020?page=4")], PAUSA),
    "Life Informática": (leer_life, [_LIFE + "amd-radeon-rx-9000-series/"] + [
        _LIFE + f"tarjetas-graficas-geforce-rtx-serie-50/nvidia-geforce-rtx-{s}/"
        for s in ("5080", "5070-ti", "5070", "5060-ti")], PAUSA),
    "Ibertrónica": (leer_ibertronica, [_IBER + str(n) for n in (3, 4, 5, 6)], 10),  # su robots.txt pide 10 s
    "Caseking": (leer_caseking, [_CK + s for s in (
        "amd/radeon-rx-9070-xt", "amd/radeon-rx-9070", "amd/radeon-rx-9070-gre", "amd/radeon-rx-9060-xt",
        "nvidia/geforce-rtx-5070-ti", "nvidia/geforce-rtx-5070", "nvidia/geforce-rtx-5080",
        "nvidia/geforce-rtx-5060-ti")], PAUSA),
}
# Lo que cobra cada una por enviar una gráfica a la península. Coolmod no cobra e Ibertrónica no lo dice hasta pagar.
ENVIOS = {"Alternate": 11.99, "Neobyte": 5.90, "RedComputer": 4.90, "Life Informática": 4.00, "Caseking": 5.20}
# La primera solo enseña los chollos activos, de cualquier gráfica: es normal que a veces no haya ninguno que sirva.
CHOLLOS_ULTIMOS = {"Chollometro": (leer_chollometro, [_CH + s for s in ("tarjetas-graficas", "radeon-rx-9070-xt", "radeon-rx-9070")], PAUSA)}
CHOLLOS_TODOS = {
    "Chollometro": (leer_chollometro, [_CH + "tarjetas-graficas"] + [_CH + s for s in (
        "radeon-rx-9070-xt", "radeon-rx-9070", "rtx-5070-ti", "rtx-5070")], PAUSA),
    "Mydealz": (leer_mydealz, ["https://www.mydealz.de/gruppe/grafikkarten"], PAUSA),
    "Dealabs": (leer_dealabs, ["https://www.dealabs.com/groupe/cartes-graphiques"], PAUSA),
}


def _mirar(lector, urls, pausa=PAUSA):
    nav, filas, errores = Navegador(pausa), [], []
    for u in urls:
        try:
            filas += [x for x in lector(nav.leer(u)) if x]
        except Exception as e:  # una página rota no debe tirar el resto
            errores.append(f"{u}: {type(e).__name__} {e}"[:200])
            if not filas and getattr(e, "code", None) in (307, 401, 403, 429):
                break  # la tienda no nos deja entrar: no se insiste con el resto
    return filas, errores


def recoger_precios(config, cache=None, ahora=None):
    """Devuelve (ofertas, informe por fuente, cache de Geeknetic)."""
    ahora = ahora or datetime.now(timezone.utc)
    with ThreadPoolExecutor(len(TIENDAS) + 1) as ex:
        geek = ex.submit(recoger_geeknetic, cache or {}, ahora)
        tareas = {n: ex.submit(_mirar, *v) for n, v in TIENDAS.items()}
    creible = lambda o: o["precio"] >= config["modelos"][o["modelo"]]["minimo_creible"]
    ofertas, informe = {}, {}
    for nombre, tarea in tareas.items():
        filas, errores = tarea.result()
        propias = {o["url"]: {**o, "envio": ENVIOS.get(nombre, 0)} for o in filas if creible(o)}
        ofertas.update(propias)
        informe[nombre] = _informe(propias.values(), errores)
    leidas = {o["tienda"] for o in ofertas.values()}
    filas, errores, cache = geek.result()
    informe["Geeknetic"] = _informe(filas, errores)
    # De las tiendas ya leídas directamente manda el dato de la propia tienda.
    # Si una tienda sale varias veces en una ficha, vale la más barata con stock; las reacondicionadas van aparte.
    ajenas = {(o["tienda"], o["url"], o["reacondicionado"]): o for o in sorted(filas, key=lambda o: (o["stock"], -o["precio"]))
              if creible(o) and o["tienda"] not in leidas}
    informe["Geeknetic"]["tiendas"] = sorted({o["tienda"] for o in ajenas.values()})
    todas = list(ofertas.values()) + list(ajenas.values())
    return sorted(todas, key=lambda o: (o["modelo"], o["precio"])), informe, cache


def _informe(filas, errores):
    if not filas and not errores:  # una tienda sin ninguna gráfica no es normal: mejor decirlo que callarlo
        errores = ["no trae ninguna gráfica: puede que la web haya cambiado"]
    return {"ofertas": len(filas), "con_stock": sum(o["stock"] for o in filas), "errores": errores}


def recoger_chollos(config, todos=False):
    """Devuelve (chollos, informe por web)."""
    webs = CHOLLOS_TODOS if todos else CHOLLOS_ULTIMOS
    with ThreadPoolExecutor(len(webs)) as ex:
        tareas = {n: ex.submit(_mirar, *v) for n, v in webs.items()}
    unicos, informe = {}, {}
    for nombre, tarea in tareas.items():
        filas, errores = tarea.result()
        propios = {c["id"]: c for c in filas if c["precio"] >= config["modelos"][c["modelo"]]["minimo_creible"]}
        unicos.update(propios)
        informe[nombre] = {"ofertas": len(propios), "errores": errores}
    return list(unicos.values()), informe
