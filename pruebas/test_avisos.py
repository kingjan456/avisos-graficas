"""Pruebas sin internet. Ejecutar con: python -m unittest discover pruebas"""
import html
import json
import struct
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from avisos import analisis, correo, grafico, historico, noticias, tiendas  # noqa: E402
from avisos.__main__ import recordar, rescatar, toca_diario  # noqa: E402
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
            return {"item": {"@type": "Product", "name": n, "url": "https://www.caseking.de/en/x.html", "offers": {
                "@type": "Offer", "price": p, "availability": "https://schema.org/" + disp}}}
        d = {"@type": "ItemList", "itemListElement": [
            item("XFX Swift Radeon RX 9070 XT, 16384 MB GDDR6", 1139, "InStock"),
            item("XFX Radeon RX 9060 XT, 16384 MB GDDR6", 799.9, "OutOfStock"),
            item("Sapphire Radeon RX 9060 XT, 8192 MB GDDR6", 569, "InStock")]}
        r = [o for o in tiendas.leer_caseking(f'<script type="application/ld+json">{json.dumps(d)}</script>') if o]
        self.assertEqual([(o["modelo"], o["precio"], o["stock"]) for o in r],
                         [("RX 9070 XT", 1139.0, True), ("RX 9060 XT 16GB", 799.9, False)])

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

    def test_el_correo_dice_que_tienda_falta(self):
        r = analisis.analizar(CONFIG, [oferta()], [], [], HOY)
        cuerpo = correo.correo_diario(r, CONFIG, [], {"PcComponentes": {"ofertas": 0, "errores": ["403"]}})[2]
        self.assertIn("PcComponentes: <b>no me ha dejado leer precios</b>", cuerpo)


class UltimosPrecios(unittest.TestCase):
    def test_usa_lo_ultimo_de_una_tienda_bloqueada(self):
        caras = [oferta(precio=1000.0 + n, tienda="Coolmod") for n in range(5)]
        ultimas = recordar({}, caras + [oferta(precio=1.0, stock=False)], AHORA - timedelta(hours=5))
        self.assertEqual([o["precio"] for o in ultimas["Coolmod"]["ofertas"]], [1000.0, 1001.0, 1002.0])
        informe = {"Coolmod": {"ofertas": 0, "errores": ["403"]}}
        o = rescatar(informe, ultimas, AHORA)[0]
        self.assertEqual((o["horas"], informe["Coolmod"]["horas"]), (5, 5))
        cuerpo = correo.correo_diario(analisis.analizar(CONFIG, [o], [], [], HOY), CONFIG, [], informe)[2]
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


class AnalisisDeClaude(unittest.TestCase):
    def leer(self, contenido):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(historico, "DATOS", Path(d)):
            if contenido is not None:
                (Path(d) / "analisis.json").write_text(contenido, encoding="utf-8")
            return historico.leer_analisis(HOY)

    def test_uno_malo_no_tumba_el_correo(self):
        for malo in (None, "", "{roto", "[]", '"texto"', '{"fecha": "2020-01-01", "parrafos": ["x"]}'):
            with self.subTest(malo):
                self.assertIsNone(self.leer(malo))
        raro = self.leer(json.dumps({"fecha": HOY, "parrafos": "suelto", "noticias": ["x", {"titulo": "ok"}], "modelos": ["x"]}))
        self.assertEqual(raro["modelos"], {})
        self.assertEqual((raro["parrafos"], raro["noticias"]), ([], [{"titulo": "ok"}]))
        r = analisis.analizar(CONFIG, [oferta()], [], [], HOY)
        self.assertIn("ok", correo.correo_diario(r, CONFIG, [], {}, raro)[2])

    def test_uno_bueno_sale(self):
        a = self.leer(json.dumps({"fecha": HOY, "parrafos": ["Hoy esperaría."], "noticias": [], "modelos": {"RX 9070 XT": "Justo en tu tope."}}))
        r = analisis.analizar(CONFIG, [oferta()], [], [], HOY)
        cuerpo = correo.correo_diario(r, CONFIG, [], {}, a)[2]
        self.assertIn("Hoy esperaría.", cuerpo)
        self.assertIn("Justo en tu tope.", cuerpo)


class Avisos(unittest.TestCase):
    def buscar(self, ofertas=(), chollos=(), precios=(), estado=None):
        return analisis.buscar_avisos(CONFIG, list(ofertas), list(chollos), list(precios), estado or {}, HOY, AHORA)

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

    def test_sin_stock_no_avisa(self):
        self.assertEqual(self.buscar(ofertas=[oferta(precio=600.0, stock=False)]), [])

    def test_bajada_real_necesita_historico(self):
        dias = [{"fecha": f"2026-12-{d:02d}", "modelo": "RX 9070 XT", "precio": 1100.0} for d in range(10, 26)]
        self.assertEqual(self.buscar(ofertas=[oferta(precio=850.0)]), [])
        r = self.buscar(ofertas=[oferta(precio=850.0)], precios=dias)
        self.assertIn("23 %", r[0]["motivo"])

    def test_mucho_mas_barata_que_el_resto_del_mercado(self):
        hoy = {"mercado": {"RX 9070 XT": 1000.0, "RX 9070": 870.0, "RTX 5070": 950.0}}
        r = self.buscar(chollos=[chollo("RX 9070 XT", 820.0)], estado=hoy)
        self.assertIn("18 % más barata", r[0]["motivo"])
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
    def test_veredictos(self):
        for precio, tipo in ((740.0, "comprar"), (800.0, "mirar"), (1200.0, "esperar")):
            r = analisis.analizar(CONFIG, [oferta(precio=precio)], [], [], HOY)
            self.assertEqual(r["veredicto"]["tipo"], tipo)
        self.assertEqual(analisis.analizar(CONFIG, [], [], [], HOY)["veredicto"]["tipo"], "sin_datos")

    def test_variacion_y_reventa(self):
        ayer = [{"fecha": "2026-12-25", "modelo": "RX 9070 XT", "tienda": "Tienda", "precio": 1050.0}]
        m = analisis.analizar({**CONFIG, "valor_reventa_actual": 150}, [oferta(precio=1000.0)], ayer, [], HOY)["modelos"][0]
        self.assertEqual((m["cambios"][1]["euros"], m["cambios"][7], m["coste"]), (-50.0, None, 850.0))
        self.assertAlmostEqual(m["euros_por_punto"], 10.0)

    def test_una_tienda_que_falta_no_parece_una_subida(self):
        ayer = [{"fecha": "2026-12-25", "modelo": "RX 9070 XT", "tienda": t, "precio": p}
                for t, p in (("PcComponentes", 900.0), ("A", 1000.0), ("B", 1100.0))]
        hoy = [oferta(tienda="A", precio=1000.0), oferta(tienda="B", precio=1100.0)]
        c = analisis.analizar(CONFIG, hoy, ayer, [], HOY)["modelos"][0]["cambios"][1]
        self.assertEqual((c["euros"], c["base"]), (0.0, "tiendas"))

    def serie(self, precio=lambda n: 700.0):
        dia = datetime(2026, 12, 25)
        return {(dia - timedelta(days=n)).date().isoformat(): precio(n) for n in range(200)}

    def test_historico_da_cambios_y_posicion_desde_el_primer_dia(self):
        h = {"RX 9070 XT": self.serie(lambda n: 900.0 - n)}
        m = analisis.analizar(CONFIG, [oferta(precio=950.0)], [], [], HOY, h)["modelos"][0]
        self.assertEqual((m["cambios"][30]["euros"], m["cambios"][30]["base"]), (30.0, "histórico"))
        self.assertIsNone(m["cambios"][1])  # el histórico va un día por detrás: con ayer solo valen datos propios
        self.assertEqual((m["posicion"]["mas_baratos"], m["posicion"]["dias_en_objetivo"]), (1.0, 50))

    def test_una_bajada_de_hoy_cuenta_en_todos_los_plazos(self):
        ayer = [{"fecha": "2026-12-25", "modelo": "RX 9070 XT", "tienda": "Tienda", "precio": p} for p in (1000.0, 1200.0)]
        c = analisis.analizar(CONFIG, [oferta(precio=880.0)], ayer, [], HOY, {"RX 9070 XT": self.serie(lambda n: 1000.0)})["modelos"][0]["cambios"]
        self.assertEqual([round(c[n]["pct"], 2) for n in (1, 7, 30, 90)], [-0.12] * 4)

    def test_el_resumen_no_repite_el_mismo_precio(self):
        h = {"RX 9070 XT": self.serie()}
        for ofertas in ([oferta(precio=950.0)], [oferta(precio=950.0), oferta("RX 9070", 990.0)]):
            v = analisis.analizar(CONFIG, ofertas, [], [], HOY, h)["veredicto"]
            self.assertEqual((v["tipo"], " ".join(v["motivos"]).count("950 €")), ("esperar", 1))
        v = analisis.analizar(CONFIG, [oferta(precio=760.0)], [], [], HOY, h)["veredicto"]
        self.assertEqual((v["tipo"], (v["titular"] + " ".join(v["motivos"])).count("760 €")), ("mirar", 1))

    def test_limpia_precios_clavados_y_picos(self):
        s = self.serie(lambda n: 700.0 + n % 5)
        for n in range(40, 70):
            s[list(s)[n]] = 559.0
        s[list(s)[10]] = 100.0
        limpio = historico.limpiar(s)
        self.assertEqual((len(limpio), min(limpio.values())), (200 - 30 - 1, 700.0))

    def test_novedades_de_la_misma_grafica(self):
        p = historico.anotar_productos({}, [oferta(precio=1000.0, url="https://a"), oferta(precio=1100.0, url="https://b"),
                                            oferta(precio=1010.0, url="https://c")], "2026-12-25")
        hoy = [oferta(precio=950.0, url="https://a"), oferta(precio=1102.0, url="https://b"), oferta(precio=900.0, url="https://nueva")]
        p = historico.anotar_productos(p, hoy, HOY)
        r = analisis.analizar(CONFIG, hoy, [], [], HOY, {}, p)
        n = r["novedades"]
        self.assertEqual((n["comparables"], [(x["antes"], x["ahora"]) for x in n["bajan"]], n["suben"]), (2, [(1000.0, 950.0)], []))
        self.assertIn("▼ 5 %", correo.correo_diario(r, CONFIG, [], {})[2])

    def test_productos_solo_apunta_cambios(self):
        p = {}
        for fecha, precio in (("2026-12-23", 1000.0), ("2026-12-24", 1000.0), ("2026-12-25", 990.0), ("2026-12-25", 1000.0), (HOY, 900.0)):
            p = historico.anotar_productos(p, [oferta(precio=precio, url="https://a")], fecha)
        self.assertEqual(next(iter(p.values()))["precios"], [["2026-12-23", 1000.0], [HOY, 900.0]])
        self.assertEqual(historico.anotar_productos(p, [], "2027-06-01"), {})

    def test_euros(self):
        self.assertEqual([analisis.euros(x) for x in (1449.0, 999.99, 0.5)], ["1.449 €", "999,99 €", "0,50 €"])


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

    def test_titulares_solo_si_claude_no_trae_noticias(self):
        r = analisis.analizar(CONFIG, [oferta()], [], [], HOY)
        t = noticias.leer_canal(self.RSS.replace("AMD sube", "&lt;b&gt;AMD sube"), "M", "es")
        self.assertIn("https://m.es/a", correo.correo_diario(r, CONFIG, [], {}, None, t)[2])
        a = {"fecha": HOY, "parrafos": ["x"], "noticias": [{"titulo": "Otra", "url": "https://o.es", "resumen": ""}]}
        self.assertNotIn("https://m.es/a", correo.correo_diario(r, CONFIG, [], {}, a, t)[2])


class Horario(unittest.TestCase):
    def test_correo_diario(self):
        def toca(hora, estado, puede=True):
            return toca_diario(CONFIG, estado, AHORA.replace(hour=hora), puede)
        self.assertTrue(toca(8, {}))
        self.assertFalse(toca(7, {}))
        self.assertFalse(toca(8, {}, puede=False))
        self.assertFalse(toca(9, {"ultimo_correo": HOY}))
        self.assertTrue(toca(8, {"ultimo_correo": "2026-12-25"}))
        for minuto, hay, sale in ((5, False, False), (5, True, True), (45, False, True)):
            self.assertEqual(toca_diario(CONFIG, {}, AHORA.replace(hour=8, minute=minuto), True, hay), sale)
        fallo = {"ultimo_intento": AHORA.replace(hour=8).isoformat()}
        self.assertFalse(toca_diario(CONFIG, fallo, AHORA.replace(hour=8, minute=30), True))
        self.assertTrue(toca(9, fallo))

    def test_enlace_sin_tildes(self):
        o = tiendas._oferta("Alternate", "RX 9070 XT", 1199, True, "https://www.alternate.es/Tarjeta-gráfica/1?a=b")
        self.assertEqual(o["url"], "https://www.alternate.es/Tarjeta-gr%C3%A1fica/1?a=b")


class Correo(unittest.TestCase):
    def test_escapa_lo_que_viene_de_fuera(self):
        malo = "<script>alert(1)</script>"
        r = analisis.analizar(CONFIG, [oferta(tienda=malo, vendedor=malo, url="javascript:x")], [], [], HOY)
        claude = {"fecha": HOY, "parrafos": [malo], "noticias": [{"titulo": malo, "url": "javascript:x", "resumen": malo}]}
        cuerpo = correo.correo_diario(r, CONFIG, [], {}, claude)[2] + correo.correo_aviso(
            [{**self.aviso(), "nombre": malo, "cupon": malo, "url": "javascript:x"}])[2]
        self.assertNotIn("<script", cuerpo)
        self.assertNotIn("javascript:", cuerpo)

    @staticmethod
    def aviso():
        return analisis.buscar_avisos(CONFIG, [], [chollo()], [], {}, HOY, AHORA)[0]

    def test_ignora_analisis_de_otro_dia(self):
        r = analisis.analizar(CONFIG, [oferta()], [], [], HOY)
        viejo = {"fecha": "2026-12-25", "parrafos": ["texto antiguo"]}
        self.assertNotIn("texto antiguo", correo.correo_diario(r, CONFIG, [], {}, viejo)[2])

    def test_asunto_del_aviso(self):
        self.assertEqual(correo.correo_aviso([self.aviso()])[0], "¡Chollo! RX 9070 a 667 € en Amazon")

    def test_gmail_no_lo_corta(self):
        """Gmail corta los correos de más de 102 KB. Caso extremo: todo lleno."""
        largo = "Gráfica con un nombre larguísimo de los que ponen las tiendas " * 3
        ofertas = [oferta(m, 900.0 + n, tienda=f"Tienda número {n}", nombre=largo, url="https://ejemplo.es/" + "x" * 150, envio=5.0)
                   for m in CONFIG["modelos"] for n in range(15)]
        chollos = [chollo(m, 700.0 + n, id=f"{m}{n}", titulo=largo) for m in CONFIG["modelos"] for n in range(5)]
        h = {m: {(datetime(2026, 12, 25) - timedelta(days=n)).date().isoformat(): 700.0 + n % 9 for n in range(365)} for m in CONFIG["modelos"]}
        p = historico.anotar_productos({}, [{**o, "precio": o["precio"] * 1.2} for o in ofertas], "2026-12-25")
        r = analisis.analizar(CONFIG, ofertas, [], chollos, HOY, h, historico.anotar_productos(p, ofertas, HOY))
        a = {"fecha": HOY, "parrafos": ["palabra " * 80] * 5, "modelos": {m: "palabra " * 30 for m in CONFIG["modelos"]},
             "noticias": [{"titulo": "t" * 90, "url": "https://ejemplo.es/" + "x" * 150, "resumen": "palabra " * 30}] * 6}
        informe = {f"Fuente {n}": {"ofertas": 0, "errores": ["x"], "horas": 3} for n in range(15)}
        _, _, cuerpo, imagenes = correo.correo_diario(r, CONFIG, chollos, informe, a)
        self.assertLess(len(cuerpo.encode()), 100_000)
        self.assertEqual(len(imagenes), 3)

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
