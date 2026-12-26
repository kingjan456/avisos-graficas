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
from avisos import analisis, correo, grafico, historico, tiendas  # noqa: E402
from avisos.__main__ import recordar, rescatar, toca_diario  # noqa: E402
from avisos.modelos import es_reacondicionado, identificar  # noqa: E402

CONFIG = json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))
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
    def test_pccomponentes(self):
        def item(n, p, disp, v):
            return {"item": {"name": n, "url": "https://pcc/" + n, "offers": {
                "price": p, "availability": "https://schema.org/" + disp, "seller": {"name": v}}}}
        d = {"@type": "ItemList", "itemListElement": [
            item("RX 9070 XT", 999.99, "InStock", "PcComponentes"), item("RX 9070", 900, "OutOfStock", "MORELE")]}
        r = tiendas.leer_pccomponentes(f'<script type="application/ld+json">{json.dumps(d)}</script>')
        self.assertEqual([(o["precio"], o["stock"], o["vendedor"]) for o in r],
                         [(999.99, True, "PcComponentes"), (900, False, "MORELE")])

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
        raro = self.leer(json.dumps({"fecha": HOY, "parrafos": "suelto", "noticias": ["x", {"titulo": "ok"}]}))
        self.assertEqual((raro["parrafos"], raro["noticias"]), ([], [{"titulo": "ok"}]))
        r = analisis.analizar(CONFIG, [oferta()], [], [], HOY)
        self.assertIn("ok", correo.correo_diario(r, CONFIG, [], {}, raro)[2])

    def test_uno_bueno_sale(self):
        a = self.leer(json.dumps({"fecha": HOY, "parrafos": ["Hoy esperaría."], "noticias": []}))
        r = analisis.analizar(CONFIG, [oferta()], [], [], HOY)
        self.assertIn("Hoy esperaría.", correo.correo_diario(r, CONFIG, [], {}, a)[2])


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
        self.assertIn("23%", r[0]["motivo"])


class Analisis(unittest.TestCase):
    def test_veredictos(self):
        for precio, tipo in ((740.0, "comprar"), (800.0, "mirar"), (1200.0, "esperar")):
            r = analisis.analizar(CONFIG, [oferta(precio=precio)], [], [], HOY)
            self.assertEqual(r["veredicto"]["tipo"], tipo)
        self.assertEqual(analisis.analizar(CONFIG, [], [], [], HOY)["veredicto"]["tipo"], "sin_datos")

    def test_variacion_y_reventa(self):
        ayer = [{"fecha": "2026-12-25", "modelo": "RX 9070 XT", "precio": 1050.0}]
        m = analisis.analizar({**CONFIG, "valor_reventa_actual": 150}, [oferta(precio=1000.0)], ayer, [], HOY)["modelos"][0]
        self.assertEqual((m["variacion"][1], m["variacion"][7], m["coste"]), (-50.0, None, 850.0))
        self.assertAlmostEqual(m["euros_por_punto"], 10.0)

    def test_euros(self):
        self.assertEqual([analisis.euros(x) for x in (1449.0, 999.99, 0.5)], ["1.449 €", "999,99 €", "0,50 €"])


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
