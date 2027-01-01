"""Punto de entrada: python -m avisos [auto|precios|correo|tiendas|prueba] [--previa carpeta]

auto     Lo que ejecuta GitHub cada pocos minutos. Mira chollos siempre, las tiendas cada 2 horas,
         avisa si hay algo bueno y manda el correo diario cuando toca.
precios  Igual que auto, pero obliga a mirar las tiendas.
correo   Mira las tiendas y manda ya el correo diario.
tiendas  Solo comprueba qué tiendas responden. No guarda ni envía nada.
prueba   Manda un aviso de chollo inventado, marcado como prueba, para ver que llega.

--previa Guarda los correos como HTML en una carpeta en lugar de enviarlos, y no toca los datos.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

from . import correo, historico as h, noticias, redactor, tiendas
from .analisis import analizar, buscar_avisos, limites, marcar_avisados, mercado, novedades

HORAS_ENTRE_TIENDAS = 1.8
HORAS_ENTRE_HISTORICOS = 6
HORAS_VALIDAS = 24  # cuánto sirve el último precio leído de una tienda que ahora bloquea
AVISO_DE_PRUEBA = {"clave": "prueba", "nivel": "chollo", "modelo": "RX 9070 XT", "precio": 799.0, "tienda": "Tienda inventada",
                   "nombre": "Esto es una prueba: no es una oferta real", "url": "https://github.com", "cupon": "", "reacondicionado": False,
                   "motivo": "Así te llegará un chollo de verdad.", "objetivo": 800, "mejora": 85}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="avisos", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("orden", nargs="?", default="auto", choices=["auto", "precios", "correo", "tiendas", "prueba"])
    ap.add_argument("--previa", type=Path)
    args = ap.parse_args()
    config = json.loads((h.RAIZ / "config.json").read_text(encoding="utf-8"))

    if args.orden == "tiendas":
        return probar_tiendas(config)
    if args.orden == "prueba":
        _entregar(correo.correo_aviso([AVISO_DE_PRUEBA], prueba=True), args.previa, "prueba")
        return 0

    estado = h.leer_json("estado.json", {})
    ahora = h.ahora_local(config["zona_horaria"])
    hoy = ahora.date().isoformat()
    toca_correo = args.orden == "correo" or toca_diario(config, estado, ahora, correo.hay_credenciales())
    completo = (args.orden != "auto" or toca_correo or not estado.get("ultimo_completo")
                or h.horas_desde(estado["ultimo_completo"], ahora) >= HORAS_ENTRE_TIENDAS)

    chollos_nuevos, inf_chollos = tiendas.recoger_chollos(config, todos=completo)
    ofertas, informe, historico = [], {}, h.leer_historico()
    titulares = h.leer_json("noticias.json", [])
    if completo:
        ofertas, informe, cache = tiendas.recoger_precios(config, h.leer_json("geeknetic.json", {}), ahora)
        if toca_historico(estado, ahora) or not titulares:
            nuevo, errores = tiendas.recoger_historico()
            print("Histórico:", {m: len(d) for m, d in nuevo.items()}, *errores)
            if nuevo and not args.previa:
                estado["ultimo_historico"] = ahora.isoformat(timespec="minutes")
                h.anotar_historico(nuevo)
            for m, d in nuevo.items():
                historico[m] = {**historico.get(m, {}), **d}
            titulares, medios = noticias.recoger(titulares, ahora)
            print(f"Noticias: {len(titulares)} guardadas,", {m: e for m, e in medios.items() if e} or "todos los medios responden")
            if not args.previa:
                h.escribir_json("noticias.json", titulares)
    historico = {m: h.limpiar(d) for m, d in historico.items()}
    informe.update(inf_chollos)
    for n, i in informe.items():
        print(f"{n}: {i['ofertas']} ofertas, {len(i['errores'])} errores")
        for e in i["errores"]:
            print("   ", e)

    productos = h.leer_json("productos.json", {})
    if completo:
        productos = h.anotar_productos(productos, ofertas, hoy)
    if args.previa:
        precios, chollos = h.leer_precios(), {c["id"]: c for c in h.leer_chollos()}
        precios += [{**o, "fecha": hoy} for o in ofertas if o["stock"] and not o["reacondicionado"]]
        chollos.update({c["id"]: c for c in chollos_nuevos})
        chollos = list(chollos.values())
    else:
        chollos = h.anotar_chollos(chollos_nuevos)
        precios = h.anotar_precios(ofertas, hoy) if completo else h.leer_precios()

    if completo:
        ultimas = h.leer_json("ultimas.json", {})
        ofertas_y_guardadas = ofertas + rescatar(informe, ultimas, ahora, ofertas)
        res = analizar(config, ofertas_y_guardadas, precios, chollos, hoy, historico)
        minimos = h.anotar_minimos(h.leer_minimos(), res["modelos"], ahora)
        estado.update(ultimo_completo=ahora.isoformat(timespec="minutes"), mercado=mercado(res["modelos"]), limites=limites(res["modelos"]))
        if not args.previa:
            h.escribir_json("ultimas.json", recordar(ultimas, ofertas, ahora))
            h.escribir_json("geeknetic.json", cache)
            h.escribir_productos(productos)
            h.escribir_minimos(minimos)

    avisos = buscar_avisos(config, ofertas, chollos_nuevos, estado, ahora)
    print(f"Avisos: {len(avisos)}", [(a["nivel"], a["modelo"], a["precio"], a["tienda"]) for a in avisos])
    if avisos and _entregar(correo.correo_aviso(avisos), args.previa, "aviso"):
        marcar_avisados(estado, avisos, ahora)

    if toca_correo:
        desde = datetime.fromisoformat(estado["correo_anterior"]) if estado.get("correo_anterior") else ahora - timedelta(days=1)
        textos = redactor.redactar(res, config, historico, minimos, novedades(productos, res["modelos"], hoy), chollos,
                                   ofertas_y_guardadas, desde, ahora, estado)
        nuevas = noticias.elegir(titulares, estado.get("noticias_enviadas", []))
        partes = correo.correo_diario(res, textos, config, precios, chollos, informe, nuevas)
        if not args.previa and args.orden != "correo":
            # Se anota antes de enviar: si Gmail falla, el siguiente intento espera una hora.
            estado["ultimo_intento"] = ahora.isoformat(timespec="minutes")
            h.escribir_json("estado.json", estado)
        if _entregar(partes, args.previa, "diario"):
            if args.orden != "correo":  # uno pedido a mano no sustituye al de la mañana
                estado["ultimo_correo"] = hoy
            estado.update(correo_anterior=ahora.isoformat(timespec="minutes"), consejo=textos["firma"],
                          noticias_enviadas=(estado.get("noticias_enviadas", []) + [n["url"] for n in nuevas])[-60:])
            h.marcar_en_correo(productos, hoy)
            h.escribir_productos(productos)
    if not args.previa and (completo or avisos):
        h.escribir_json("estado.json", estado)


def toca_historico(estado, ahora):
    ultimo = estado.get("ultimo_historico")
    return not ultimo or h.horas_desde(ultimo, ahora) >= HORAS_ENTRE_HISTORICOS


def toca_diario(config, estado, ahora, puede_enviar):
    """¿Sale ahora el correo de cada mañana? Uno al día, y si falla se reintenta cada hora."""
    if not puede_enviar or ahora.hour < config["hora_correo"]:
        return False
    if estado.get("ultimo_correo") == ahora.date().isoformat():
        return False
    intento = estado.get("ultimo_intento")
    return not intento or h.horas_desde(intento, ahora) >= 1


def recordar(ultimas, ofertas, ahora):
    """Guarda las 3 más baratas de cada modelo y tienda, agrupadas por la fuente que sí ha respondido."""
    nuevas, cuenta = {}, {}
    for o in sorted(ofertas, key=lambda o: o["precio"]):
        clave = (o["tienda"], o["modelo"])
        if o["stock"] and not o["reacondicionado"] and cuenta.get(clave, 0) < 3:
            cuenta[clave] = cuenta.get(clave, 0) + 1
            fuente = o.get("fuente", o["tienda"])
            nuevas.setdefault(fuente, {"fecha": ahora.isoformat(timespec="minutes"), "ofertas": []})["ofertas"].append(o)
    # Lo que ya no se lee desde hace días sobra.
    vivas = {f: u for f, u in ultimas.items() if h.horas_desde(u["fecha"], ahora) <= HORAS_VALIDAS}
    return {**vivas, **nuevas}


def rescatar(informe, ultimas, ahora, ofertas=()):
    """Para las fuentes que ahora no responden, sus últimos precios si son recientes.

    Si otra fuente ya da hoy los precios de esa tienda, no hace falta.
    """
    por_tienda = {o["tienda"]: o.get("fuente", o["tienda"]) for o in ofertas}
    salida = []
    for nombre, i in informe.items():
        if i["ofertas"]:
            continue
        if nombre in por_tienda:
            i["via"] = por_tienda[nombre]
            continue
        previo = ultimas.get(nombre)
        horas = h.horas_desde(previo["fecha"], ahora) if previo else HORAS_VALIDAS + 1
        if horas <= HORAS_VALIDAS:
            i["horas"] = max(1, round(horas))
            salida += [{**o, "horas": i["horas"]} for o in previo["ofertas"] if o["tienda"] not in por_tienda]
    return salida


def _entregar(partes, previa, nombre):
    if previa:
        previa.mkdir(parents=True, exist_ok=True)
        asunto, texto, html, imagenes = partes
        for cid, png in imagenes.items():
            (previa / f"{cid}.png").write_bytes(png)
            html = html.replace(f"cid:{cid}", f"{cid}.png")
        (previa / f"{nombre}.html").write_text(html, encoding="utf-8")
        print(f"Vista previa: {previa / (nombre + '.html')} | {asunto}")
        return False
    if not correo.hay_credenciales():
        print("Sin enviar: faltan los secretos GMAIL_USUARIO y GMAIL_CLAVE.")
        return False
    correo.enviar(*partes)
    print("Enviado:", partes[0])
    return True


def probar_tiendas(config):
    _, informe, _ = tiendas.recoger_precios(config)
    informe.update(tiendas.recoger_chollos(config, todos=True)[1])
    dias, errores = tiendas.recoger_historico()
    informe["GPU Price History"] = {"ofertas": sum(map(len, dias.values())), "errores": errores}
    medios = noticias.recoger([], h.ahora_local(config["zona_horaria"]))[1]
    informe["Noticias"] = {"ofertas": sum(not e for e in medios.values()), "errores": [f"{m}: {e}" for m, e in medios.items() if e]}
    malas, en_github = 0, os.environ.get("GITHUB_ACTIONS")
    for n, i in informe.items():
        bien = i["ofertas"] > 0
        malas += not bien
        linea = (f"{'OK' if bien else 'FALLA'}: {i['ofertas']} datos, {i.get('con_stock', '-')} con stock, "
                 f"{len(i['errores'])} errores")
        print(f"{n}: {linea}")
        for e in i["errores"]:
            print("       ", e)
        if en_github and (i["errores"] or not bien):  # nota visible en el resumen de la ejecución
            print(f"::warning title={n}::{n}. {linea}. {' | '.join(i['errores'][:3])}")
    print(f"\n{len(informe) - malas} de {len(informe)} fuentes funcionan desde aquí.")
    if en_github:
        print("::notice title=Fuentes::" + ", ".join(f"{n} {i['ofertas']}" for n, i in informe.items()))
    return 1 if malas == len(informe) else 0


if __name__ == "__main__":
    sys.exit(main())
