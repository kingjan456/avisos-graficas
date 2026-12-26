"""Punto de entrada: python -m avisos [auto|precios|correo|tiendas] [--previa carpeta]

auto     Lo que ejecuta GitHub cada pocos minutos. Mira chollos siempre, las tiendas cada 2 horas,
         avisa si hay algo bueno y manda el correo diario cuando toca.
precios  Igual que auto, pero obliga a mirar las tiendas.
correo   Mira las tiendas y manda ya el correo diario.
tiendas  Solo comprueba qué tiendas responden. No guarda ni envía nada.

--previa Guarda los correos como HTML en una carpeta en lugar de enviarlos, y no toca los datos.
"""
import argparse
import json
import os
import sys
from pathlib import Path

from . import correo, historico as h, tiendas
from .analisis import analizar, buscar_avisos, marcar_avisados

HORAS_ENTRE_TIENDAS = 1.8
HORAS_VALIDAS = 24  # cuánto sirve el último precio leído de una tienda que ahora bloquea


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="avisos", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("orden", nargs="?", default="auto", choices=["auto", "precios", "correo", "tiendas"])
    ap.add_argument("--previa", type=Path)
    args = ap.parse_args()
    config = json.loads((h.RAIZ / "config.json").read_text(encoding="utf-8"))

    if args.orden == "tiendas":
        return probar_tiendas(config)

    estado = h.leer_json("estado.json", {})
    ahora = h.ahora_local(config["zona_horaria"])
    hoy = ahora.date().isoformat()
    toca_correo = args.orden == "correo" or toca_diario(config, estado, ahora, correo.hay_credenciales())
    completo = (args.orden != "auto" or toca_correo or not estado.get("ultimo_completo")
                or h.horas_desde(estado["ultimo_completo"], ahora) >= HORAS_ENTRE_TIENDAS)

    chollos_nuevos, inf_chollos = tiendas.recoger_chollos(config, todos=completo)
    ofertas, informe = tiendas.recoger_precios(config) if completo else ([], {})
    informe["Chollometro"] = inf_chollos
    for n, i in informe.items():
        print(f"{n}: {i['ofertas']} ofertas, {len(i['errores'])} errores")
        for e in i["errores"]:
            print("   ", e)

    if args.previa:
        precios, chollos = h.leer_precios(), {c["id"]: c for c in h.leer_chollos()}
        precios += [{"fecha": hoy, **o} for o in ofertas if o["stock"] and not o["reacondicionado"]]
        chollos.update({c["id"]: c for c in chollos_nuevos})
        chollos = list(chollos.values())
    else:
        chollos = h.anotar_chollos(chollos_nuevos)
        precios = h.anotar_precios(ofertas, hoy) if completo else h.leer_precios()

    avisos = buscar_avisos(config, ofertas, chollos_nuevos, precios, estado, hoy, ahora)
    print(f"Avisos: {len(avisos)}")
    if avisos and _entregar(correo.correo_aviso(avisos), args.previa, "aviso"):
        marcar_avisados(estado, avisos, ahora)

    if completo:
        ultimas = h.leer_json("ultimas.json", {})
        guardadas = rescatar(informe, ultimas, ahora)
        res = analizar(config, ofertas + guardadas, precios, chollos, hoy)
        print("Veredicto:", res["veredicto"]["titular"])
        estado["ultimo_completo"] = ahora.isoformat(timespec="minutes")
        if not args.previa:
            _guardar_resumen(res, informe, ahora)
            h.escribir_json("ultimas.json", recordar(ultimas, ofertas, ahora))
        if toca_correo:
            partes = correo.correo_diario(res, config, chollos, informe, h.leer_json("analisis.json", None))
            if not args.previa:
                # Se anota antes de enviar: si Gmail falla, el siguiente intento espera una hora.
                estado["ultimo_intento"] = ahora.isoformat(timespec="minutes")
                h.escribir_json("estado.json", estado)
            if _entregar(partes, args.previa, "diario") and args.orden != "correo":
                estado["ultimo_correo"] = hoy
    if not args.previa and (completo or avisos):
        h.escribir_json("estado.json", estado)


def toca_diario(config, estado, ahora, puede_enviar):
    """¿Sale ahora el correo de cada mañana? Uno al día, y si falla se reintenta cada hora."""
    if not puede_enviar or ahora.hour < config["hora_correo"]:
        return False
    if estado.get("ultimo_correo") == ahora.date().isoformat():
        return False
    intento = estado.get("ultimo_intento")
    return not intento or h.horas_desde(intento, ahora) >= 1


def recordar(ultimas, ofertas, ahora):
    """Guarda las 3 más baratas de cada modelo y tienda que sí ha respondido."""
    nuevas = {}
    for o in sorted(ofertas, key=lambda o: o["precio"]):
        if o["stock"] and not o["reacondicionado"]:
            lista = nuevas.setdefault(o["tienda"], {"fecha": ahora.isoformat(timespec="minutes"), "ofertas": []})["ofertas"]
            if sum(x["modelo"] == o["modelo"] for x in lista) < 3:
                lista.append(o)
    return {**ultimas, **nuevas}


def rescatar(informe, ultimas, ahora):
    """Para las tiendas que ahora no responden, sus últimos precios si son recientes."""
    salida = []
    for tienda, i in informe.items():
        previo = ultimas.get(tienda)
        if i["ofertas"] or not previo:
            continue
        horas = h.horas_desde(previo["fecha"], ahora)
        if horas <= HORAS_VALIDAS:
            i["horas"] = max(1, round(horas))
            salida += [{**o, "horas": i["horas"]} for o in previo["ofertas"]]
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


def _guardar_resumen(res, informe, ahora):
    """Lo que lee la tarea de Claude cada mañana para escribir su análisis."""
    modelos = [{k: v for k, v in m.items() if k != "dias"} | {"ultimos_30_dias": dict(list(m["dias"].items())[-30:])}
               for m in res["modelos"]]
    h.escribir_json("resumen.json", {"actualizado": ahora.isoformat(timespec="minutes"),
                                     "veredicto": res["veredicto"], "modelos": modelos, "fuentes": informe})


def probar_tiendas(config):
    ofertas, informe = tiendas.recoger_precios(config)
    _, informe["Chollometro"] = tiendas.recoger_chollos(config, todos=True)
    malas = 0
    for n, i in informe.items():
        bien = i["ofertas"] > 0
        malas += not bien
        linea = (f"{'OK' if bien else 'FALLA'}: {i['ofertas']} ofertas, {i.get('con_stock', '-')} con stock, "
                 f"{len(i['errores'])} errores")
        print(f"{n}: {linea}")
        for e in i["errores"]:
            print("       ", e)
        if os.environ.get("GITHUB_ACTIONS"):  # nota visible en el resumen de la ejecución
            detalle = f". {i['errores'][0]}" if i["errores"] else ""
            print(f"::{'warning' if i['errores'] or not bien else 'notice'} title={n}::{linea}{detalle}")
    print(f"\n{len(informe) - malas} de {len(informe)} fuentes funcionan desde aquí.")
    return 1 if malas == len(informe) else 0


if __name__ == "__main__":
    sys.exit(main())
