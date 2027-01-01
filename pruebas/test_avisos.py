"""Pruebas sin internet. Ejecutar con: python -m unittest discover pruebas"""
import contextlib
import html
import io
import json
import struct
import sys
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from avisos import analisis, correo, grafico, historico, noticias, redactor, tiendas  # noqa: E402
import avisos.__main__ as principal  # noqa: E402
from avisos.__main__ import AVISO_DE_PRUEBA, recordar, rescatar, toca_diario  # noqa: E402
from avisos.modelos import es_reacondicionado, identificar  # noqa: E402

CONFIG = json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))
# Objetivos fijos: cambiar los de config.json no debe romper las pruebas.
for _modelo, _objetivo in {"RX 9070 XT": 750, "RX 9070": 675, "RTX 5070": 600, "RTX 5080": 1050}.items():
    CONFIG["modelos"][_modelo]["objetivo"] = _objetivo
AHORA = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
HOY = "2026-12-26"


def oferta(modelo="RX 9070 XT", precio=1000.0, **k):
    return {"modelo": modelo, "tienda": "Tienda", "vendedor": "Tienda", "nombre": modelo, "precio": precio,
            "stock": True, "reacondicionado": False, "url": f"https://ejemplo.es/{modelo}-{precio}", **k}


def chollo(modelo="RX 9070", precio=667.0, hace_horas=1, **k):
    f = (AHORA - timedelta(hours=hace_horas)).isoformat(timespec="minutes")
    return {"id": "1", "fecha": f, "fin": "", "modelo": modelo, "precio": precio, "comercio": "Amazon",
            "titulo": modelo, "cupon": "", "caducado": False, "reacondicionado": False,
            "url": "https://www.chollometro.com/ofertas/x-1", **k}


def minimo(precio, hace_horas, modelo="RX 9070 XT", tienda="Tienda"):
    """Fila de datos/minimos.csv."""
    return {"cuando": AHORA - timedelta(hours=hace_horas), "modelo": modelo, "precio": precio, "tienda": tienda,
            "nombre": modelo, "url": f"https://ejemplo.es/{modelo}-{precio}"}


def diario(ofertas, minimos=(), chollos=(), productos=None, estado=None, historico_=None, informe=None, ahora=AHORA, titulares=(), precios=(),
           config=CONFIG):
    """Monta el correo diario completo. Devuelve (textos, asunto, texto plano, html, imágenes)."""
    hoy, historico_ = ahora.date().isoformat(), historico_ or {}
    res = analisis.analizar(config, list(ofertas), list(precios), list(chollos), hoy, historico_)
    textos = redactor.redactar(res, config, historico_, list(minimos), analisis.novedades(productos or {}, res["modelos"], hoy), list(chollos),
                               list(ofertas), ahora - timedelta(days=1), ahora, estado or {})
    return (textos, *correo.correo_diario(res, textos, config, list(precios), list(chollos), informe or {}, titulares))


class Modelos(unittest.TestCase):
    def test_reconoce(self):
        for nombre, esperado in {
            "Sapphire PULSE AMD Radeon RX 9070 XT 16GB GDDR6 FSR 4": "RX 9070 XT",
            "ASUS Prime -RX9070XT-O16G-WHITE": "RX 9070 XT",
            "GIGABYTE Radeon RX 9070 GAMING OC 16G, PCI-E 5.0, GV-R9070GAMING OC-16GD": "RX 9070",
            "ASRock Radeon RX 9070 GRE Challenger 12GB": "RX 9070 GRE",
            "PNY RTX 5070Ti 16GB OC": "RTX 5070 Ti",
            "ZOTAC GeForce RTX 5070 AMP": "RTX 5070",
            "PowerColor Radeon RX 9060 XT Hellhound Spectral White 16G": "RX 9060 XT 16GB",
            "GIGABYTE GeForce RTX 5060 Ti AORUS ARI 8G": None,
            "ASRock Radeon RX 9060 XT STEEL LEGEND OC 8GB": None,
            "Alphacool Core Geforce RTX 5080/5070Ti GamingPro, Refrigeración por agua": None,
            "PC NEO Gaming Ryzen 5 RTX 5070 SSD 1TB": None,
            "MSI Vector 16 con la nueva RTX 5070 Ti, Core Ultra 7 y 32GB RAM": None,
            "MSI RTX 5070 Super 18GB": None,
            "Radeon RX 7800 XT": None,
        }.items():
            with self.subTest(nombre):
                self.assertEqual(identificar(nombre), esperado)

    def test_reacondicionado(self):
        self.assertTrue(es_reacondicionado("RTX 5070 Ti (como nueva)"))
        self.assertTrue(es_reacondicionado("Sapphire Nitro+ (Reacondicionada Como Nueva)"))
        self.assertFalse(es_reacondicionado("Sapphire Nitro+ RX 9070 XT"))


class Lectores(unittest.TestCase):
    def test_caseking(self):
        def item(n, p, disp):
            return {"item": {"@type": "Product", "name": n, "url": "https://www.caseking.es/x.html", "offers": {
                "@type": "Offer", "price": p, "availability": "https://schema.org/" + disp}}}
        d = {"@type": "ItemList", "itemListElement": [
            item("XFX Swift Radeon RX 9070 XT, 16384 MB GDDR6", 1139, "InStock"),
            item("XFX Radeon RX 9060 XT, 16384 MB GDDR6", 799.9, "OutOfStock"),
            item("Gigabyte Radeon RX 9070 Gaming OC 16GB GDDR6", 1062.3, "LimitedAvailability"),
            item("MSI GeForce® RTX 5080 GAMING TRIO OC 16GB GDDR7", 2255.6, "PreOrder"),
            item("Sapphire Radeon RX 9060 XT, 8192 MB GDDR6", 569, "InStock")]}
        r = [o for o in tiendas.leer_caseking(f'<script type="application/ld+json">{json.dumps(d)}</script>') if o]
        self.assertEqual([(o["modelo"], o["precio"], o["stock"]) for o in r],
                         [("RX 9070 XT", 1139.0, True), ("RX 9060 XT 16GB", 799.9, False),
                          ("RX 9070", 1062.3, True), ("RTX 5080", 2255.6, False)])

    def test_life(self):
        def ficha(nombre, precio, pie="Añadir al carrito"):
            return (f'<li class="post-1 product type-product"><a href="https://lifeinformatica.com/tienda/x/" class="l">'
                    f'<h2 class="woocommerce-loop-product__title">{nombre}</h2></a><span class="price">{precio}</span>{pie}</li>')
        def imp(p):
            return f'<span class="woocommerce-Price-amount amount">{p}<span>€</span></span>'
        r = tiendas.leer_life(ficha("Asrock RX 9070 XT", imp("1119,74")) + ficha("PNY RTX 5080", imp("2199"), "Agotado")
                              + ficha("PNY RTX 5070", f'<del>{imp("1200")}</del> <ins>{imp("987,5")}</ins>'))
        self.assertEqual([(o["precio"], o["stock"]) for o in r], [(1119.74, True), (2199.0, False), (987.5, True)])

    def test_ibertronica(self):
        def prod(nombre, stock, centimos):
            return ('{"id":"' + "A" * 26 + f'","name":"{nombre}","type":"simple","brand":{{"slug":"Asus"}},"slug":"asus-x","soon":false,'
                    f'"condition":"new","storehouse":{{"id":"B","stock":{stock},"price":{{"tax":1,"discountTax":{centimos}}}}}}}')
        r = tiendas.leer_ibertronica("[" + prod("Asus RTX 5070 Prime 12Gb", 4, 112700) + "," + prod("Asus RX 9070 XT 16Gb", 0, 130800) + "]")
        self.assertEqual([(o["precio"], o["stock"], o["url"]) for o in r],
                         [(1127.0, True, "https://www.ibertronica.es/asus-x"), (1308.0, False, "https://www.ibertronica.es/asus-x")])

    GEEK_LISTA = ("<article class='product' id='product-1'><h3 class='product-title'><a href='/comparador-precios/x/comprar/' title=''>"
                  "ASUS Radeon RX 9070 XT PRIME</a></h3><span class='product-price-amount'>999,99 <span>€</span></span></article>")

    @staticmethod
    def geek_oferta(tienda, precio, total, hay="yes", estado="new"):
        return (f"<div id='offer-1' data-availablilty='{hay}' data-condition='{estado}' data-price='{precio}'>"
                f"<div product-merchant>{tienda}</div><div class='product-offer-total'>Con Transporte {total}€</div></div>")

    def test_geeknetic(self):
        self.assertEqual(tiendas.leer_geeknetic_lista(self.GEEK_LISTA),
                         [("RX 9070 XT", "ASUS Radeon RX 9070 XT PRIME", "/comparador-precios/x/comprar/", 999.99)])
        t = (self.geek_oferta("PC Componentes", "999.99", "999,99") + self.geek_oferta("Beep", "1648.54", "1.654,53")
             + self.geek_oferta("Pixmania", "900", "900,00", estado="used") + self.geek_oferta("Coolmod", "950", "950,00", hay="no"))
        r = tiendas.leer_geeknetic_ficha(t, "RX 9070 XT", "/comparador-precios/x/comprar/")
        self.assertEqual([(o["tienda"], o["precio"], o["envio"], o["stock"], o["reacondicionado"]) for o in r], [
            ("PcComponentes", 999.99, 0, True, False), ("PCBox / Beep", 1648.54, 5.99, True, False),
            ("Pixmania", 900.0, 0, True, True), ("Coolmod", 950.0, 0, False, False)])

    def test_geeknetic_no_repite_fichas_sin_cambios(self):
        pedidas = []
        def leer(_, url):
            pedidas.append(url)
            return self.geek_oferta("PC Componentes", "999.99", "999,99") if url.endswith("/comprar/") else self.GEEK_LISTA
        with mock.patch.object(tiendas.Navegador, "leer", leer):
            _, _, cache = tiendas.recoger_geeknetic({}, AHORA)
            self.assertEqual(sum(u.endswith("/comprar/") for u in pedidas), 1)
            pedidas.clear()
            ofertas, _, _ = tiendas.recoger_geeknetic(cache, AHORA + timedelta(hours=2))
            self.assertEqual((sum(u.endswith("/comprar/") for u in pedidas), len(ofertas)), (0, 1))
            tiendas.recoger_geeknetic(cache, AHORA + timedelta(hours=13))
            self.assertEqual(sum(u.endswith("/comprar/") for u in pedidas), 1)

    def test_geeknetic_reacondicionadas_de_pccomponentes(self):
        def ficha(*precios, tienda="PC Componentes"):
            t = "".join(self.geek_oferta(tienda, p, f"{p:.2f}".replace(".", ",")) for p in precios)
            return tiendas.leer_geeknetic_ficha(t, "RX 9070 XT", "/comparador-precios/x/comprar/")
        def usadas(ofertas, sabidas=()):
            return [o["precio"] for o in tiendas.marcar_reacondicionadas(ofertas, sabidas) if o["reacondicionado"]]
        self.assertEqual(usadas(ficha(1100.99, 1265.96)), [1100.99])
        self.assertEqual(usadas(ficha(1265.96)), [])
        self.assertEqual(usadas(ficha(1099.99, 1100.99)), [])  # la nueva, rebajada hasta el precio de la otra
        self.assertEqual(usadas(ficha(1099.99, 1100.99), {1100.99}), [1100.99])
        self.assertEqual(usadas(ficha(1100.99), {1100.99}), [1100.99])  # la nueva se ha agotado
        self.assertEqual(usadas(ficha(900, 1200, tienda="PCBox")), [])

    def test_geeknetic_corrige_y_recuerda_las_reacondicionadas(self):
        precios = [1100.99, 1265.96]
        def leer(_, url):
            return "".join(self.geek_oferta("PC Componentes", p, str(p).replace(".", ",")) for p in precios) if url.endswith("/comprar/") else self.GEEK_LISTA
        with mock.patch.object(tiendas.Navegador, "leer", leer):
            _, _, cache = tiendas.recoger_geeknetic({}, AHORA)
            for o in cache["/comparador-precios/x/comprar/"]["ofertas"]:
                o["reacondicionado"] = False  # como la guardaba la versión anterior
            ofertas, _, cache = tiendas.recoger_geeknetic(cache, AHORA + timedelta(hours=2))
            self.assertEqual([o["reacondicionado"] for o in ofertas], [True, False])
            precios.pop()
            ofertas, _, _ = tiendas.recoger_geeknetic(cache, AHORA + timedelta(hours=13))
            self.assertEqual([(o["precio"], o["reacondicionado"]) for o in ofertas], [(1100.99, True)])

    def test_una_tienda_repetida_en_la_misma_ficha(self):
        u = "https://ejemplo.es/ficha"
        geek = [oferta(tienda="PcComponentes", precio=1100.99, url=u, reacondicionado=True), oferta(tienda="PcComponentes", precio=1265.96, url=u),
                oferta(tienda="PCBox / Beep", precio=1300.0, url=u), oferta(tienda="PCBox / Beep", precio=1310.0, url=u),
                oferta(tienda="PCBox / Beep", precio=1200.0, url=u, stock=False)]
        with mock.patch.object(tiendas, "TIENDAS", {"Neobyte": (None, [], 0)}), \
                mock.patch.object(tiendas, "_mirar", lambda *a: ([oferta(precio=1250.0, tienda="Neobyte")], [])), \
                mock.patch.object(tiendas, "recoger_geeknetic", lambda *a: (geek, [], {})):
            ofertas, _, _ = tiendas.recoger_precios(CONFIG)
        self.assertEqual([(o["tienda"], analisis.total(o), o["reacondicionado"]) for o in ofertas],
                         [("PcComponentes", 1100.99, True), ("Neobyte", 1255.9, False), ("PcComponentes", 1265.96, False), ("PCBox / Beep", 1300.0, False)])

    def test_manda_el_precio_de_la_propia_tienda(self):
        directa = [oferta(tienda="Coolmod", precio=1200.0)]
        geek = [oferta(tienda="Coolmod", precio=1100.0), oferta(tienda="PcComponentes", precio=999.0)]
        with mock.patch.object(tiendas, "TIENDAS", {"Coolmod": (None, [], 0)}), \
                mock.patch.object(tiendas, "_mirar", lambda *a: (directa, [])), \
                mock.patch.object(tiendas, "recoger_geeknetic", lambda *a: (geek, [], {})):
            ofertas, informe, _ = tiendas.recoger_precios(CONFIG)
        self.assertEqual([(o["tienda"], o["precio"]) for o in ofertas], [("PcComponentes", 999.0), ("Coolmod", 1200.0)])
        self.assertEqual(informe["Geeknetic"]["tiendas"], ["PcComponentes"])

    def test_historico_escapado(self):
        t = r'[{\"date\":\"2026-01-01T05:02:10.981Z\",\"price\":{\"min\":767,\"average\":847.3}},{\"date\":\"2026-01-01T09:00:00Z\",\"price\":{\"min\":750,\"average\":1}}]'
        self.assertEqual(tiendas.leer_historico(t), {"2026-01-01": 750.0})

    def test_coolmod_agotado(self):
        def tarjeta(p, pie):
            return (f'<article class="product-card card"><a href="/x-{p}/" data-itemname="XFX RX 9070 XT 16GB " '
                    f'data-itemid="1" data-itemprice="{p}"></a><p>{pie}</p></article>')
        r = tiendas.leer_coolmod(tarjeta(862.95, "Agotado") + tarjeta(1199.95, "Recíbelo mañana"))
        self.assertEqual([(o["precio"], o["stock"]) for o in r], [(862.95, False), (1199.95, True)])
        self.assertEqual(r[0]["url"], "https://www.coolmod.com/x-862.95/")

    def test_alternate(self):
        def caja(p, estado):
            return (f'<a class="card productBox boxCounter" href="/html/product/{p[0]}"><div class="product-name '
                    f'font-weight-bold"><span>XFX</span> Radeon RX 9070 XT Swift</div><span class="price ">€ {p}</span>'
                    f'<div class="col-auto delivery-info text-right"><span>{estado}</span></div></a>')
        r = tiendas.leer_alternate(caja("1.199,00", "En stock") + caja("999,50", "El artículo no puede ser comprado"))
        self.assertEqual([(o["precio"], o["stock"]) for o in r], [(1199.0, True), (999.5, False)])

    def test_neobyte_sin_boton_es_agotado(self):
        def ficha(p, pie):
            return (f'<article class="product-miniature js-product-miniature"><h2 class="h3 product-title"> '
                    f'<a href="https://www.neobyte.es/{p}">XFX RX 9070 XT</a></h2>'
                    f'<span class="product-price" content="{p}"> </span>{pie}</article>')
        r = tiendas.leer_neobyte(ficha(1094.9, '<a class="btn btn-product-list">Más detalles</a>')
                                 + ficha(1299.89, '<button data-button-action="add-to-cart">Añadir</button>'))
        self.assertEqual([(o["precio"], o["stock"]) for o in r], [(1094.9, False), (1299.89, True)])

    def test_chollometro(self):
        h = {"threadId": "2123596", "titleSlug": "asus-prime", "title": "ASUS Prime Radeon RX 9070 EVO", "type": "Deal",
             "price": 667, "isExpired": True, "publishedAt": 1797704177, "endDate": {"timestamp": 1797707768},
             "merchant": {"merchantName": "Amazon"}, "voucherCode": "it's"}
        datos = html.escape(json.dumps({"name": "ThreadMainListItemNormalizer", "props": {"thread": h}}), quote=False)
        r = tiendas.leer_chollometro(f"<div data-vue3='{datos.replace(chr(39), '&#039;')}'></div>")
        self.assertEqual((r[0]["modelo"], r[0]["precio"], r[0]["caducado"], r[0]["cupon"]), ("RX 9070", 667.0, True, "it's"))
        pagina = f"<div data-vue3='{datos.replace(chr(39), '&#039;')}'></div>"
        self.assertEqual([(c["id"], c["pais"]) for c in tiendas.leer_mydealz(pagina)], [("DE-2123596", "DE")])
        self.assertEqual(tiendas.leer_mydealz(pagina.replace("Amazon", "Coolblue")), [])  # no envía a España


class Bloqueos(unittest.TestCase):
    def test_no_insiste_si_la_tienda_bloquea(self):
        def leer(_, url):
            raise urllib.error.HTTPError(url, 403, "Forbidden", None, None)
        with mock.patch.object(tiendas.Navegador, "leer", leer):
            filas, errores = tiendas._mirar(tiendas.leer_coolmod, ["https://a", "https://b", "https://c"])
        self.assertEqual((filas, len(errores)), ([], 1))

    def test_una_pagina_rota_no_para_el_resto(self):
        def leer(_, url):
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        with mock.patch.object(tiendas.Navegador, "leer", leer):
            self.assertEqual(len(tiendas._mirar(tiendas.leer_coolmod, ["https://a", "https://b"])[1]), 2)

    def test_el_pie_distingue_bloqueada_de_vacia(self):
        cuerpo = diario([oferta()], informe={"Coolmod": {"ofertas": 0, "errores": ["403"]}, "Mydealz": {"ofertas": 0, "errores": []},
                                             "Neobyte": {"ofertas": 5, "errores": []}})[3]
        self.assertIn("Coolmod: <b>no he podido leer sus precios</b>", cuerpo)
        self.assertIn("Mydealz: leída, hoy no tiene ninguna oferta", cuerpo)
        self.assertIn("He leído Neobyte.", cuerpo)


class UltimosPrecios(unittest.TestCase):
    def test_usa_lo_ultimo_de_una_tienda_bloqueada(self):
        caras = [oferta(precio=1000.0 + n, tienda="Coolmod") for n in range(5)]
        ultimas = recordar({}, caras + [oferta(precio=1.0, stock=False)], AHORA - timedelta(hours=5))
        self.assertEqual([o["precio"] for o in ultimas["Coolmod"]["ofertas"]], [1000.0, 1001.0, 1002.0])
        informe = {"Coolmod": {"ofertas": 0, "errores": ["403"]}}
        o = rescatar(informe, ultimas, AHORA)[0]
        self.assertEqual((o["horas"], informe["Coolmod"]["horas"]), (5, 5))
        cuerpo = diario([o], informe=informe)[3]
        self.assertIn("visto hace 5 h", cuerpo)
        self.assertIn("uso los de hace 5 h", cuerpo)

    def test_si_otra_fuente_da_esa_tienda_no_hace_falta(self):
        ultimas = recordar({}, [oferta(tienda="Coolmod", precio=1.0)], AHORA)
        informe = {"Coolmod": {"ofertas": 0, "errores": ["307"]}}
        self.assertEqual(rescatar(informe, ultimas, AHORA, [oferta(tienda="Coolmod", fuente="Geeknetic")]), [])
        self.assertEqual(informe["Coolmod"]["via"], "Geeknetic")

    def test_no_usa_precios_viejos_ni_si_la_tienda_responde(self):
        ultimas = recordar({}, [oferta(tienda="Coolmod")], AHORA - timedelta(hours=30))
        self.assertEqual(rescatar({"Coolmod": {"ofertas": 0, "errores": []}}, ultimas, AHORA), [])
        ultimas = recordar({}, [oferta(tienda="Coolmod")], AHORA)
        self.assertEqual(rescatar({"Coolmod": {"ofertas": 9, "errores": []}}, ultimas, AHORA), [])


class Avisos(unittest.TestCase):
    def buscar(self, ofertas=(), chollos=(), estado=None, ahora=AHORA):
        return analisis.buscar_avisos(CONFIG, list(ofertas), list(chollos), estado or {}, ahora)

    def test_chollo_nuevo_avisa_y_caducado_o_viejo_no(self):
        self.assertEqual(len(self.buscar(chollos=[chollo()])), 1)
        self.assertEqual(self.buscar(chollos=[chollo(caducado=True)]), [])
        self.assertEqual(self.buscar(chollos=[chollo(hace_horas=30)]), [])
        self.assertEqual(self.buscar(chollos=[chollo(precio=800.0)]), [])

    def test_reacondicionado_exige_mas_descuento(self):
        self.assertEqual(self.buscar(chollos=[chollo(precio=600.0, reacondicionado=True)]), [])
        self.assertEqual(len(self.buscar(chollos=[chollo(precio=550.0, reacondicionado=True)])), 1)

    def test_no_repite_salvo_que_baje(self):
        estado = {}
        analisis.marcar_avisados(estado, self.buscar(ofertas=[oferta(precio=740.0, url="https://a")]), AHORA)
        self.assertEqual(self.buscar(ofertas=[oferta(precio=740.0, url="https://a")], estado=estado), [])
        self.assertEqual(len(self.buscar(ofertas=[oferta(precio=700.0, url="https://a")], estado=estado)), 1)

    def test_duda_de_las_reacondicionadas(self):
        u = "https://ejemplo.es/ficha"
        usada = oferta(tienda="PcComponentes", precio=630.0, url=u, reacondicionado=True)
        nueva = oferta(tienda="PcComponentes", precio=740.0, url=u)
        estado = {}
        avisos = analisis.buscar_avisos(CONFIG, [usada], [], estado, AHORA)
        self.assertEqual([(a["precio"], "Nuevo" in a["motivo"]) for a in avisos], [(630.0, False)])
        analisis.marcar_avisados(estado, avisos, AHORA)
        # Haber avisado de la reacondicionada no tapa el chollo de la nueva.
        avisos = analisis.buscar_avisos(CONFIG, [usada, nueva], [], estado, AHORA)
        self.assertEqual([(a["precio"], "Nuevo" in a["motivo"]) for a in avisos], [(740.0, True)])

    def test_sin_stock_no_avisa(self):
        self.assertEqual(self.buscar(ofertas=[oferta(precio=600.0, stock=False)]), [])

    def test_buen_precio_aunque_no_llegue_al_objetivo(self):
        estado = {"limites": {"RX 9070 XT": 855, "RTX 5080": 1050}}
        r = self.buscar(ofertas=[oferta(precio=849.0)], estado=estado)
        self.assertEqual((r[0]["nivel"], correo.correo_aviso(r)[0]), ("bueno", "Buen precio: RX 9070 XT a 849 € en Tienda"))
        self.assertEqual(self.buscar(ofertas=[oferta(precio=860.0)], estado=estado), [])
        self.assertEqual(self.buscar(ofertas=[oferta(precio=849.0, envio=10.0)], estado=estado), [])  # cuenta el envío
        self.assertEqual(self.buscar(ofertas=[oferta(precio=800.0, reacondicionado=True)], estado=estado), [])

    def test_buen_precio_avisa_una_vez_al_dia_por_modelo(self):
        estado = {"limites": {"RX 9070 XT": 855}}
        analisis.marcar_avisados(estado, self.buscar(ofertas=[oferta(precio=849.0, tienda="A")], estado=estado), AHORA)
        otra = [oferta(precio=845.0, tienda="B")]
        self.assertEqual(self.buscar(ofertas=otra, estado=estado), [])
        self.assertEqual(len(self.buscar(ofertas=[oferta(precio=810.0, tienda="B")], estado=estado)), 1)    # baja bastante más
        self.assertEqual(len(self.buscar(ofertas=[oferta(precio=740.0, tienda="B")], estado=estado)), 1)    # un chollo nunca se calla
        self.assertEqual(len(self.buscar(ofertas=otra, estado=estado, ahora=AHORA + timedelta(hours=25))), 1)

    def test_los_avisos_viejos_se_olvidan(self):
        estado = {"avisos": {"x": {"precio": 1.0, "fecha": (AHORA - timedelta(days=40)).isoformat()}}}
        analisis.marcar_avisados(estado, [], AHORA)
        self.assertEqual(estado["avisos"], {})

    def test_mucho_mas_barata_que_el_resto_del_mercado(self):
        hoy = {"mercado": {"RX 9070 XT": 1000.0, "RX 9070": 870.0, "RTX 5070": 950.0}}
        r = self.buscar(chollos=[chollo("RX 9070 XT", 820.0)], estado=hoy)
        self.assertIn("18 % menos que cualquier otra", r[0]["motivo"])
        self.assertEqual(self.buscar(chollos=[chollo("RX 9070 XT", 900.0)], estado=hoy), [])   # solo un 10 %
        self.assertEqual(self.buscar(chollos=[chollo("RTX 5070", 700.0)], estado=hoy), [])     # rinde menos por euro
        caras = {"mercado": {"RTX 5080": 1900.0}}
        self.assertEqual(self.buscar(chollos=[chollo("RTX 5080", 1400.0)], estado=caras), [])  # se pasa del tope
        r = self.buscar(ofertas=[oferta(precio=820.0, tienda="A"), oferta(precio=1000.0, tienda="B")])
        self.assertEqual([a["tienda"] for a in r], ["A"])

    def test_chollo_de_fuera_avisa_del_envio(self):
        r = self.buscar(chollos=[chollo(pais="DE")])
        self.assertIn("comprueba que envía a España", r[0]["motivo"])


class Analisis(unittest.TestCase):
    def serie(self, precio=lambda n: 700.0, dias=200):
        dia = datetime(2026, 12, 25)
        return {(dia - timedelta(days=n)).date().isoformat(): precio(n) for n in range(dias)}

    def modelo(self, ofertas, **k):
        r = analisis.analizar(k.pop("config", CONFIG), ofertas, k.pop("precios", []), [], HOY, k.pop("historico", None))
        return r["modelos"][k.pop("n", 0)]

    def test_reventa(self):
        m = self.modelo([oferta(precio=1000.0)], config={**CONFIG, "valor_reventa_actual": 150})
        self.assertAlmostEqual(m["euros_por_punto"], 10.0)

    def test_el_envio_cuenta_para_elegir_la_mas_barata(self):
        m = self.modelo([oferta(precio=900.0, envio=30.0, tienda="A"), oferta(precio=910.0, tienda="B")])
        self.assertEqual((m["mejor"]["tienda"], m["precio"]), ("B", 910.0))

    def test_una_tienda_que_falta_no_parece_una_subida(self):
        antes = [{"fecha": "2026-12-19", "modelo": "RX 9070 XT", "tienda": t, "precio": p}
                 for t, p in (("PcComponentes", 900.0), ("A", 1000.0), ("B", 1100.0))]
        c = self.modelo([oferta(tienda="A", precio=1000.0), oferta(tienda="B", precio=1100.0)], precios=antes)["cambios"][7]
        self.assertEqual((c["euros"], c["base"]), (0.0, "tiendas"))

    def test_historico_da_cambios_y_posicion_desde_el_primer_dia(self):
        m = self.modelo([oferta(precio=950.0)], historico={"RX 9070 XT": self.serie(lambda n: 900.0 - n)})
        self.assertEqual((m["cambios"][30]["euros"], m["cambios"][30]["base"]), (30.0, "histórico"))
        self.assertEqual((m["posicion"]["mas_baratos"], m["posicion"]["dias_en_objetivo"]), (1.0, 50))

    def test_una_bajada_de_hoy_cuenta_en_todos_los_plazos(self):
        c = self.modelo([oferta(precio=880.0)], historico={"RX 9070 XT": self.serie(lambda n: 1000.0)})["cambios"]
        self.assertEqual([round(c[n]["pct"], 2) for n in (7, 30, 90)], [-0.12] * 3)

    def test_limite_es_un_precio_visto_este_mes(self):
        h = {"RX 9070 XT": self.serie(lambda n: 820.0 if n in (3, 9) else 900.0)}   # media de los 5 más baratos: 868
        m = self.modelo([oferta(precio=950.0)], historico=h)
        self.assertEqual((m["limite"], m["nivel"]), (870, ""))
        self.assertEqual(self.modelo([oferta(precio=865.0)], historico=h)["nivel"], "bueno")
        self.assertEqual(self.modelo([oferta(precio=740.0)], historico=h)["nivel"], "chollo")
        self.assertEqual(self.modelo([oferta(precio=950.0)])["limite"], 750)                       # sin histórico, tu objetivo
        barato = {"RX 9070 XT": self.serie(lambda n: 600.0)}
        self.assertEqual(self.modelo([oferta(precio=950.0)], historico=barato)["limite"], 750)     # nunca por debajo del objetivo
        caro = {"RX 9070 XT": self.serie(lambda n: 1500.0)}
        self.assertEqual(self.modelo([oferta(precio=1600.0)], historico=caro)["limite"], 1000)     # ni por encima de tu tope

    def test_limite_no_recomienda_una_que_rinde_menos_por_euro(self):
        h = {"RTX 5070": self.serie(lambda n: 900.0)}
        m = self.modelo([oferta("RTX 5070", 920.0), oferta("RX 9070", 858.0)], historico=h, n=3)
        self.assertEqual((m["modelo"], m["limite"]), ("RTX 5070", 680))   # 858 / 66 puntos * 52 puntos = 676

    def test_limpia_precios_clavados_y_picos(self):
        s = self.serie(lambda n: 700.0 + n % 5)
        for n in range(40, 70):
            s[list(s)[n]] = 559.0
        s[list(s)[10]] = 100.0
        limpio = historico.limpiar(s)
        self.assertEqual((len(limpio), min(limpio.values())), (200 - 30 - 1, 700.0))

    def test_euros(self):
        self.assertEqual([analisis.euros(x) for x in (1449.0, 999.99, 0.5)], ["1.449 €", "999,99 €", "0,50 €"])


class Memoria(unittest.TestCase):
    def test_productos_solo_apunta_cambios(self):
        p = {}
        for fecha, precio in (("2026-12-23", 1000.0), ("2026-12-24", 1000.0), ("2026-12-25", 990.0), ("2026-12-25", 1000.0), (HOY, 900.0)):
            p = historico.anotar_productos(p, [oferta(precio=precio, url="https://a")], fecha)
        self.assertEqual(next(iter(p.values()))["precios"], [["2026-12-23", 1000.0], [HOY, 900.0]])
        self.assertEqual(historico.anotar_productos(p, [], "2027-06-01"), {})

    def test_minimos_apunta_solo_cambios_y_se_lee_igual(self):
        def m(precio, tienda="A"):
            return [{"modelo": "RX 9070 XT", "precio": precio, "mejor": oferta(precio=precio, tienda=tienda)}]
        filas = historico.anotar_minimos([], m(900.0), AHORA)
        filas = historico.anotar_minimos(filas, m(900.0), AHORA + timedelta(hours=2))
        filas = historico.anotar_minimos(filas, [{"modelo": "RX 9070 XT", "precio": None, "mejor": None}], AHORA + timedelta(hours=3))
        filas = historico.anotar_minimos(filas, m(900.0, "B"), AHORA + timedelta(hours=4))
        filas = historico.anotar_minimos(filas, m(850.0, "B"), AHORA + timedelta(hours=6))
        self.assertEqual([(f["precio"], f["tienda"]) for f in filas], [(900.0, "A"), (900.0, "B"), (850.0, "B")])
        with tempfile.TemporaryDirectory() as d, mock.patch.object(historico, "DATOS", Path(d)):
            historico.escribir_minimos(filas)
            self.assertEqual(historico.leer_minimos()[2]["cuando"], filas[2]["cuando"])

    def test_compara_con_el_ultimo_correo_y_no_con_ayer(self):
        """Fallo real del 1 de enero: repetía las subidas que ya había contado el día antes."""
        p = historico.anotar_productos({}, [oferta(precio=1000.0, url="https://a")], "2026-12-25")
        historico.marcar_en_correo(p, "2026-12-25")
        p = historico.anotar_productos(p, [oferta(precio=950.0, url="https://a")], HOY)
        modelos = analisis.analizar(CONFIG, [oferta(precio=950.0)], [], [], HOY)["modelos"]
        n = analisis.novedades(p, modelos, HOY)
        self.assertEqual(([(x["antes"], x["ahora"]) for x in n["bajan"]], n["pulso"]), ([(1000.0, 950.0)], {"RX 9070 XT": [1, 1, 0]}))
        historico.marcar_en_correo(p, HOY)
        n = analisis.novedades(p, modelos, HOY)
        self.assertEqual((n["bajan"], n["pulso"]), ([], {"RX 9070 XT": [1, 0, 0]}))


class Redactor(unittest.TestCase):
    """El fallo que motivó esta parte: siete correos seguidos con el mismo titular."""

    def titular(self, minimos, ofertas=None, **k):
        ultimo = {f["modelo"]: f for f in minimos}
        ofertas = ofertas or [oferta(m, f["precio"], tienda=f["tienda"], url=f["url"]) for m, f in ultimo.items()]
        return diario(ofertas, minimos, **k)

    def test_cada_situacion_tiene_su_titular(self):
        xt, otra = minimo(950.0, 90), minimo(900.0, 90, "RX 9070")
        casos = {
            "Sin cambios desde el 22 dic: RX 9070 XT a 950 €": [xt, otra],
            "Baja la RX 9070: 850 € (−50 €)": [xt, otra, minimo(850.0, 5, "RX 9070")],
            "Sube la RX 9070 XT: 990 € (+40 €)": [xt, otra, minimo(990.0, 5)],
            "Suben la RX 9070 XT (+40 €) y la RX 9070 (+60 €)": [xt, otra, minimo(990.0, 5), minimo(960.0, 5, "RX 9070")],
            "Baja la RX 9070 (−50 €) y sube la RX 9070 XT (+40 €)": [xt, otra, minimo(990.0, 5), minimo(850.0, 5, "RX 9070")],
            "La RX 9070 bajó a 820 € y ya ha vuelto a 900 €": [xt, otra, minimo(820.0, 10, "RX 9070"), minimo(900.0, 5, "RX 9070")],
            "Compra: RX 9070 a 650 € en Tienda": [xt, otra, minimo(650.0, 5, "RX 9070")],
        }
        asuntos = set()
        for esperado, minimos in casos.items():
            with self.subTest(esperado):
                t, asunto, *_ = self.titular(minimos)
                self.assertEqual(t["titular"], esperado)
                asuntos.add(asunto)
        self.assertEqual(len(asuntos), len(casos))

    def test_dos_dias_iguales_no_dan_el_mismo_correo(self):
        minimos = [minimo(950.0, 900)]
        vistos = []
        for dia in range(7):
            t, asunto, *_ = self.titular(minimos, ahora=AHORA + timedelta(days=dia + 20), estado={"consejo": "esperar|RX 9070 XT|RX 9070 XT"})
            vistos.append((asunto.split(": ", 1)[1], t["tema"]))
        self.assertEqual(len(set(vistos)), 7)

    def test_cuenta_una_bajada_que_ya_ha_pasado(self):
        """Fallo real: la RX 9070 estuvo unas horas a 849,99 € y el correo decía que no había cambiado nada."""
        minimos = [minimo(929.99, 90, "RX 9070"), minimo(849.99, 20, "RX 9070"), minimo(929.99, 4, "RX 9070")]
        t, _, plano, html, _ = self.titular(minimos)
        self.assertIn("estuvo a 849,99 € en Tienda. La vi ayer a las 16:00 y duró unas 16 h.", plano)
        self.assertIn("849,99&nbsp;€", html)

    def test_dice_si_la_barata_ha_desaparecido(self):
        minimos = [minimo(999.0, 90, tienda="PcComponentes"), minimo(1072.0, 5, tienda="Otra")]
        caras = [oferta(precio=1072.0, tienda="Otra"), oferta(precio=1100.0, tienda="PcComponentes")]
        self.assertIn("La de PcComponentes a 999 € ya no aparece.", self.titular(minimos, caras)[2])
        self.assertNotIn("ya no aparece", self.titular(minimos, caras[:1])[2])   # si hoy no he leído la tienda, no lo sé

    def test_el_consejo_no_se_repite_entero(self):
        minimos = [minimo(950.0, 90)]
        primero = self.titular(minimos)[0]
        self.assertTrue(primero["consejo"][0].startswith("Yo esperaría"))
        segundo = self.titular(minimos, estado={"consejo": primero["firma"]})[0]
        self.assertEqual(len(segundo["consejo"]), 1)
        self.assertIn("no cambia", segundo["consejo"][0])

    def test_sin_cambios_no_dice_desde_hoy(self):
        self.assertEqual(self.titular([minimo(950.0, 90), minimo(945.0, 2)])[0]["titular"], "Sin cambios importantes: RX 9070 XT a 945 €")

    def test_chollo_activo_o_de_fuera(self):
        t = self.titular([minimo(950.0, 90)], chollos=[chollo(pais="DE")])[0]
        self.assertEqual(t["titular"], "Chollo publicado: RX 9070 a 667 € en Amazon (Alemania)")

    def test_chollo_publicado_desde_el_ultimo_correo(self):
        t, _, plano, *_ = self.titular([minimo(950.0, 90)], chollos=[chollo(caducado=True), chollo(hace_horas=50, id="2", precio=600.0)])
        self.assertEqual(t["titular"], "Hubo un chollo: RX 9070 a 667 € en Amazon")
        self.assertIn("chollo publicado a 667 € en Amazon. Ya ha caducado.", plano)
        self.assertNotIn("600 €", plano)

    def test_sin_precios(self):
        t, asunto, *_ = diario([])
        self.assertEqual((t["tipo"], asunto), ("sin_datos", "Gráficas 26 dic: Hoy no he podido leer precios"))

    def test_black_friday(self):
        self.assertEqual([redactor.rebajas(a)[2][1:] for a in (2026, 2027)],
                         [(date(2026, 11, 23), date(2026, 11, 30)), (date(2027, 11, 22), date(2027, 11, 29))])

    def test_calendario(self):
        serie = {(date(2025, 12, 20) + timedelta(days=n)).isoformat(): 600.0 if n < 18 else 540.0 for n in range(60)}
        prota = [{"modelo": "RX 9070 XT", "precio": 950.0}]
        def frase(hoy, minimos=()):
            return redactor.calendario(hoy, prota, {"RX 9070 XT": serie}, list(minimos))
        self.assertEqual(frase("2026-12-31"), "Faltan 7 días para las rebajas de enero. En las últimas bajaron la RX 9070 XT un 10 % (llegó a 540 €).")
        self.assertEqual(frase("2027-01-06")[:12], "Falta 1 día ")
        self.assertEqual(frase("2026-12-20"), "")
        self.assertEqual(frase("2027-01-07"), "Hoy empieza la campaña: las rebajas de enero.")
        self.assertEqual(frase("2027-01-09", [minimo(1000.0, 10)]), "Día 3 de las rebajas de enero. Desde que empezaron: RX 9070 XT −50 €.")


class Lectura(unittest.TestCase):
    def test_dice_cuando_ha_leido_y_cuantas_cambian(self):
        self.assertEqual(redactor.lectura({}, AHORA), "Leídos en las tiendas hoy a las 12:00.")
        self.assertIn("De 15 gráficas que comparo una a una con el último correo, han bajado 3 y han subido 1",
                      redactor.lectura({"RX 9070": [10, 2, 1], "RTX 5070": [5, 1, 0]}, AHORA))


class Noticias(unittest.TestCase):
    RSS = ("<?xml version='1.0'?><rss><channel><item><title><![CDATA[AMD sube el precio de las Radeon RX 9070]]></title>"
           "<link>https://m.es/a</link><pubDate>Fri, 25 Dec 2026 16:15:18 +0000</pubDate>"
           "<description><![CDATA[<p>La memoria GDDR6 &amp; m\u00e1s</p>]]></description></item>"
           "<item><title>Un juego nuevo</title><link>https://m.es/b</link><pubDate>Fri, 25 Dec 2026 16:15:18 +0000</pubDate></item>"
           "</channel></rss>")
    ATOM = ("<feed xmlns='http://www.w3.org/2005/Atom'><entry><title>Grafikkarten werden teurer</title>"
            "<link href='https://m.de/a'/><updated>2026-12-26T17:31:00+01:00</updated><summary>x</summary></entry></feed>")

    def test_lee_rss_y_atom(self):
        r = noticias.leer_canal(self.RSS, "M", "es")
        self.assertEqual([(n["url"], n["fecha"], n["extracto"]) for n in r], [("https://m.es/a", "2026-12-25", "La memoria GDDR6 & más")])
        self.assertEqual(noticias.leer_canal(self.ATOM, "D", "de")[0]["url"], "https://m.de/a")

    def test_filtro(self):
        for si in ("AMD Board Partners Reportedly Delay Radeon RX 9000 Price Increase to January", "La RTX 5070 baja de precio"):
            self.assertTrue(noticias.relevante(si), si)
        for no in ("Portátil con RTX 5070 en oferta", "Un mod de Skyrim con RTX 5080", "El precio de la luz sube"):
            self.assertFalse(noticias.relevante(no), no)

    def test_acumula_olvida_lo_viejo_y_aguanta_un_medio_caido(self):
        def leer(_, url):
            if url == "https://caido":
                raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
            return self.RSS
        previas = [{"fecha": f, "medio": "M", "idioma": "es", "titulo": "t", "url": u, "extracto": ""}
                   for f, u in (("2026-12-20", "https://m.es/c"), ("2026-12-01", "https://m.es/vieja"))]
        with mock.patch.object(tiendas.Navegador, "leer", leer), \
                mock.patch.object(noticias, "CANALES", {"M": ("https://bien", "es"), "N": ("https://caido", "es")}):
            r, medios = noticias.recoger(previas, AHORA)
        self.assertEqual([n["url"] for n in r], ["https://m.es/a", "https://m.es/c"])
        self.assertIsNone(medios["M"])
        self.assertIn("403", medios["N"])

    @staticmethod
    def titular(titulo, idioma="es", fecha=HOY, url=None):
        return {"fecha": fecha, "medio": "M", "idioma": idioma, "titulo": titulo, "url": url or "https://m.es/" + str(len(titulo)), "extracto": ""}

    def test_elige_las_que_afectan_a_la_compra(self):
        buenas = ["El precio de las tarjetas gráficas sube un 59% de media en Europa", "La RX 9070 baja de precio en España"]
        malas = ["Moore Threads lanza una tarjeta gráfica para gaming con 96 GB", "El precio de la RTX 3070 Ti baja", "NVIDIA sube el precio de sus chips de IA",
                 "Colorful prepara su GeForce RTX 5080 Mini", "Análisis de la RX 9070 XT: precio y rendimiento"]
        r = noticias.elegir([self.titular(x) for x in malas + buenas])
        self.assertEqual({n["titulo"] for n in r}, set(buenas))

    def test_no_repite_noticias(self):
        es = self.titular("ASUS rectifica su anuncio de nuevas tarjetas gráficas para el CES 2027")
        en = self.titular("ASUS Walks Back Next-Gen Graphics Cards Promise for CES 2027", "en")
        self.assertEqual(noticias.elegir([en, es]), [es])           # cuentan lo mismo: gana la que está en español
        self.assertEqual(noticias.elegir([en, es], [es["url"]]), [])  # ya salió ayer
        cuerpo = diario([oferta()], titulares=noticias.elegir([es]))[3]
        self.assertIn("Noticias nuevas", cuerpo)
        self.assertNotIn("Noticias nuevas", diario([oferta()])[3])


class WebsQueCambian(unittest.TestCase):
    """Si una web cambia de formato tiene que salir un error, no un cero que parece normal."""

    def test_chollos(self):
        with self.assertRaises(ValueError):
            tiendas.leer_chollometro("<html>otra cosa</html>")

    def test_tiendas(self):
        self.assertTrue(tiendas._informe([], [])["errores"])
        self.assertEqual(tiendas._informe([oferta()], [])["errores"], [])


class DosDias(unittest.TestCase):
    """El programa entero, sin red ni Gmail: lo que pasa de verdad de una pasada a otra."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.enviados, self.falla, self.chollos = [], False, []
        def enviar(asunto, *_):
            if self.falla:
                raise OSError("Gmail no responde")
            self.enviados.append(asunto)
        self.ofertas = [oferta(precio=1000.0, url="https://a"), oferta("RX 9070", 930.0, url="https://b")]
        self.titulares = [Noticias.titular("La RX 9070 baja de precio en España")]
        self.cuerpos = []
        original = correo.correo_diario
        def guardar(*a):
            self.cuerpos.append(original(*a))
            return self.cuerpos[-1]
        bien = {"ofertas": 1, "errores": []}
        for objeto, nombre, valor in (
                (historico, "DATOS", Path(carpeta.name)), (historico, "ahora_local", lambda zona: self.ahora),
                (principal.tiendas, "recoger_precios", lambda *a: (list(self.ofertas), {"Tienda": dict(bien)}, {})),
                (principal.tiendas, "recoger_chollos", lambda *a, **k: (list(self.chollos), {"Chollometro": dict(bien)})),
                (principal.tiendas, "recoger_historico", lambda: ({}, [])),
                (noticias, "recoger", lambda *a: (self.titulares, {})),
                (correo, "correo_diario", guardar), (correo, "hay_credenciales", lambda: True), (correo, "enviar", enviar)):
            p = mock.patch.object(objeto, nombre, valor)
            p.start()
            self.addCleanup(p.stop)

    def pasada(self, momento, orden="auto"):
        """Devuelve los asuntos enviados en esta pasada."""
        self.ahora = datetime.fromisoformat(momento + "+01:00")
        antes = len(self.enviados)
        with mock.patch.object(sys, "argv", ["avisos", orden]), contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
            principal.main()
        return self.enviados[antes:]

    def test_dos_dias(self):
        self.assertEqual(self.pasada("2027-01-04T07:50"), [])
        self.assertEqual(len(self.pasada("2027-01-04T08:03")), 1)
        self.assertIn("Noticias nuevas", self.cuerpos[-1][2])
        self.assertEqual(self.pasada("2027-01-04T08:18"), [])                      # uno al día
        self.ofertas[1] = oferta("RX 9070", 850.0, url="https://b")
        self.assertEqual(self.pasada("2027-01-04T12:00"), [])                      # mejor, pero lejos de un buen precio
        self.ofertas[1] = oferta("RX 9070", 930.0, url="https://b")
        self.assertEqual(self.pasada("2027-01-04T16:00"), [])
        self.chollos = [chollo(precio=640.0, pais="ES", fecha="2027-01-04T20:00+01:00")]
        self.assertEqual(self.pasada("2027-01-04T20:10"), ["¡Chollo! RX 9070 a 640 € en Amazon"])
        self.assertEqual(self.pasada("2027-01-04T20:25"), [])                      # no repite
        self.chollos = []
        self.assertEqual(self.pasada("2027-01-05T08:05"), ["Gráficas 5 ene: Chollo publicado: RX 9070 a 640 € en Amazon"])
        _, texto, html, _ = self.cuerpos[-1]
        self.assertIn("RX 9070: estuvo a 850 € en Tienda. La vi ayer a las 12:00 y duró unas 4 h.", texto)
        self.assertIn("El anterior salió ayer a las 08:03.", html)
        self.assertIn("Mi consejo no cambia", texto)
        self.assertNotIn("Noticias nuevas", html)

    def test_gmail_falla_y_se_reintenta(self):
        self.falla = True
        with self.assertRaises(OSError):
            self.pasada("2027-01-04T08:03")
        self.falla = False
        self.assertEqual(self.pasada("2027-01-04T08:18"), [])
        self.assertEqual(len(self.pasada("2027-01-04T09:05")), 1)

    def test_uno_a_mano_no_quita_el_de_la_manana(self):
        self.assertEqual(len(self.pasada("2027-01-04T07:40", "correo")), 1)
        self.assertEqual(len(self.pasada("2027-01-04T08:03")), 1)
        self.assertIn("El anterior salió hoy a las 07:40.", self.cuerpos[-1][2])


class Horario(unittest.TestCase):
    def test_correo_diario(self):
        def toca(hora, estado, puede=True):
            return toca_diario(CONFIG, estado, AHORA.replace(hour=hora), puede)
        self.assertTrue(toca(8, {}))
        self.assertFalse(toca(7, {}))
        self.assertFalse(toca(8, {}, puede=False))
        self.assertFalse(toca(9, {"ultimo_correo": HOY}))
        self.assertTrue(toca(8, {"ultimo_correo": "2026-12-25"}))
        fallo = {"ultimo_intento": AHORA.replace(hour=8).isoformat()}
        self.assertFalse(toca_diario(CONFIG, fallo, AHORA.replace(hour=8, minute=30), True))
        self.assertTrue(toca(9, fallo))

    def test_enlace_sin_tildes(self):
        o = tiendas._oferta("Alternate", "RX 9070 XT", 1199, True, "https://www.alternate.es/Tarjeta-gráfica/1?a=b")
        self.assertEqual(o["url"], "https://www.alternate.es/Tarjeta-gr%C3%A1fica/1?a=b")


class Correo(unittest.TestCase):
    def test_escapa_lo_que_viene_de_fuera(self):
        malo = "<script>alert(1)</script>"
        for dia in range(7):  # los siete temas
            cuerpo = diario([oferta(tienda=malo, vendedor=malo, nombre=malo, url="javascript:x")],
                            [{**minimo(1100.0, 90, tienda=malo), "url": "javascript:x"}, {**minimo(1000.0, 5, tienda=malo), "url": "javascript:x"}],
                            [chollo(comercio=malo, titulo=malo, url="javascript:x")], ahora=AHORA + timedelta(days=dia),
                            titulares=[{"fecha": HOY, "medio": malo, "idioma": "es", "titulo": malo, "url": "javascript:x", "extracto": malo}])[3]
            self.assertNotIn("<script", cuerpo)
            self.assertNotIn("javascript:", cuerpo)
        cuerpo = correo.correo_aviso([{**self.aviso(), "nombre": malo, "cupon": malo, "url": "javascript:x"}])[2]
        self.assertNotIn("<script", cuerpo)
        self.assertNotIn("javascript:", cuerpo)

    @staticmethod
    def aviso():
        return analisis.buscar_avisos(CONFIG, [], [chollo()], {}, AHORA)[0]

    def test_asunto_del_aviso(self):
        self.assertEqual(correo.correo_aviso([self.aviso()])[0], "¡Chollo! RX 9070 a 667 € en Amazon")
        self.assertTrue(correo.correo_aviso([AVISO_DE_PRUEBA], prueba=True)[0].startswith("[PRUEBA] ¡Chollo!"))

    def test_gmail_no_lo_corta(self):
        """Gmail corta los correos de más de 102 KB. Caso extremo, con todo lleno, en los siete temas."""
        largo = "Gráfica con un nombre larguísimo de los que ponen las tiendas " * 3
        ofertas = [oferta(m, 900.0 + n, tienda=f"Tienda número {n}", nombre=largo, url="https://ejemplo.es/" + "x" * 150 + f"{m}{n}", envio=5.0)
                   for m in CONFIG["modelos"] for n in range(15)]
        h = {m: {(datetime(2027, 1, 2) - timedelta(days=n)).date().isoformat(): 700.0 + n % 9 for n in range(400)} for m in CONFIG["modelos"]}
        temas = set()
        for dia in range(7):
            ahora = AHORA + timedelta(days=dia)
            hoy = ahora.date().isoformat()
            chollos = [chollo(m, 700.0 + n, id=f"{m}{n}", titulo=largo, fecha=ahora.isoformat()) for m in CONFIG["modelos"] for n in range(5)]
            minimos = [{**f, "cuando": ahora - timedelta(hours=x)} for m in CONFIG["modelos"] for f, x in (
                (minimo(980.0, 0, m), 90), (minimo(700.0, 0, m), 9), (minimo(905.0, 0, m), 5))]
            p = historico.anotar_productos({}, [{**o, "precio": o["precio"] * 1.2} for o in ofertas], hoy)
            historico.marcar_en_correo(p, hoy)
            informe = {f"Fuente {n}": {"ofertas": 0, "errores": ["x"], "horas": 3} for n in range(15)}
            titulares = [{"fecha": hoy, "medio": "M", "idioma": "en", "titulo": "t" * 150, "url": "https://ejemplo.es/" + "x" * 150, "extracto": ""}] * 3
            t, _, _, cuerpo, imagenes = diario(ofertas, minimos, chollos, historico.anotar_productos(p, ofertas, hoy), {}, h, informe, ahora, titulares)
            self.assertIn(f'color:#191919">{t["tema"]}</h2>', cuerpo)  # el tema sale de verdad, no vacío
            self.assertLess(len(cuerpo.encode()), 60_000)
            self.assertEqual(len(imagenes), 3 if t["tema"] == "Tendencia" else 0)
            temas.add(t["tema"])
        self.assertEqual(temas, set(redactor.TEMAS))

    def test_enviar_monta_bien_el_mensaje(self):
        entorno = {"GMAIL_USUARIO": "yo@example.com", "GMAIL_CLAVE": "abcd efgh ijkl mnop", "DESTINO": ""}
        with mock.patch.dict("os.environ", entorno), mock.patch("smtplib.SMTP_SSL") as smtp:
            correo.enviar("Asunto\ncon salto", "texto", '<img src="cid:tendencia">', {"tendencia": b"\x89PNG"})
        s = smtp.return_value.__enter__.return_value
        s.login.assert_called_once_with("yo@example.com", "abcdefghijklmnop")
        m = s.send_message.call_args[0][0]
        self.assertEqual((m["To"], m["Subject"]), ("yo@example.com", "Asunto con salto"))
        partes = list(m.walk())
        self.assertEqual([p.get_content_type() for p in partes],
                         ["multipart/alternative", "text/plain", "multipart/related", "text/html", "image/png"])
        self.assertEqual(partes[-1]["Content-ID"], "<tendencia>")

    def test_grafico_es_png(self):
        png, abajo, arriba = grafico.linea([(0, 1100.0), (0.5, 1000.0), (1, 1050.0)], 750, ancho=200, alto=80)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", png[16:24]), (200, 80))
        self.assertTrue(abajo <= 750 and arriba >= 1100)


if __name__ == "__main__":
    unittest.main()
