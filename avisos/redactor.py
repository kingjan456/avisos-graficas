"""Decide qué contar hoy y lo escribe con reglas. No usa ninguna IA ni servicio externo.

La idea: el correo cuenta lo que ha cambiado desde el anterior. Si no ha cambiado nada, lo dice en una línea
y deja sitio al tema del día, que es distinto cada día de la semana.
"""
from datetime import date, datetime, timedelta
from statistics import median

from .analisis import chollos_desde, euros, movimiento, pct

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
TEMAS = ["Dónde comprar", "Cuál renta más", "Cómo son los chollos", "¿Está cara o barata?",
         "Los mejores chollos del año", "Tendencia", "Resumen de la semana"]  # de lunes a domingo


def dia_corto(iso):
    d = date.fromisoformat(str(iso)[:10])
    return f"{d.day} {MESES[d.month - 1]}"


def cuando(momento, ahora):
    momento = momento.astimezone(ahora.tzinfo)
    dias = (ahora.date() - momento.date()).days
    dia = {0: "hoy", 1: "ayer"}.get(dias, f"el {dia_corto(momento.date())}")
    return f"{dia} a las {momento:%H:%M}"


def diferencia(n):
    return f"{'+' if n > 0 else '−'}{euros(abs(round(n)))}"


def _lista(partes):
    return " y ".join(filter(None, [", ".join(partes[:-1]), partes[-1]]))


def _duracion(horas):
    return "menos de una hora" if horas < 1 else f"unas {round(horas)} h" if horas < 48 else f"{round(horas / 24)} días"


def _pais(chollo):
    return {"DE": " (Alemania)", "FR": " (Francia)"}.get(chollo.get("pais"), "")


# --- Titular ---------------------------------------------------------------------------------

def titular(res, movs, nuevos):
    """(tipo, texto). Manda lo más útil que haya pasado. El tipo decide el color; «tranquilo» es que no hay nada que contar."""
    vivos = [m for m in res["modelos"] if m["mejor"]]
    if not vivos:
        return "sin_datos", "Hoy no he podido leer precios"
    for nivel, tipo, texto in (("chollo", "comprar", "Compra"), ("bueno", "mirar", "Buen precio")):
        buenas = [m for m in vivos if m["nivel"] == nivel]
        if buenas:
            m = min(buenas, key=lambda m: m["precio"] / m["limite"])
            return tipo, f"{texto}: {m['modelo']} a {euros(m['precio'])} en {m['mejor']['tienda']}"
    limites = {m["modelo"]: m["limite"] for m in res["modelos"]}
    bueno = next((c for c in nuevos if c["precio"] <= limites[c["modelo"]]), None)
    if bueno:
        return "mirar", (f"{'Hubo un chollo' if bueno['caducado'] else 'Chollo publicado'}: {bueno['modelo']} a {euros(bueno['precio'])} "
                         f"en {bueno['comercio']}{_pais(bueno)}")
    suyos = [(m["modelo"], movs[m["modelo"]]) for m in res["protagonistas"] if m["mejor"] and movs.get(m["modelo"])]
    cambios = [(n, v) for n, v in suyos if v["importa"]]
    bajan, suben = [x for x in cambios if x[1]["dif"] < 0], [x for x in cambios if x[1]["dif"] > 0]
    if len(cambios) == 1:
        n, v = cambios[0]
        return "esperar", f"{'Baja' if v['dif'] < 0 else 'Sube'} la {n}: {euros(v['ahora']['precio'])} ({diferencia(v['dif'])})"
    if cambios:
        frases = [f"{uno if len(g) == 1 else varios} " + _lista([f"la {n} ({diferencia(v['dif'])})" for n, v in g])
                  for g, uno, varios in ((bajan, "baja", "bajan"), (suben, "sube", "suben")) if g]
        texto = " y ".join(frases)
        return "esperar", texto[0].upper() + texto[1:]
    bajones = [(n, v) for n, v in suyos if v["bajon"]]
    if bajones:
        n, v = bajones[0]
        return "esperar", f"La {n} bajó a {euros(v['bajon']['precio'])} y ya ha vuelto a {euros(v['ahora']['precio'])}"
    dentro = [m for m in res["protagonistas"] if m["en_presupuesto"]] or [m for m in res["protagonistas"] if m["mejor"]] or vivos
    desde = max((v["estable_desde"] for _, v in suyos[:2]), default=None)
    desde = f" desde el {dia_corto(desde.date())}" if desde and desde.date().isoformat() < res["fecha"] else " importantes"
    return "tranquilo", f"Sin cambios{desde}: {dentro[0]['modelo']} a {euros(dentro[0]['precio'])}"


# --- Consejo ---------------------------------------------------------------------------------

def consejo(res, config, anterior=None):
    """(firma, frases). Si el consejo es el mismo que en el último correo, se dice en una frase."""
    vivos = [m for m in res["modelos"] if m["mejor"]]
    if not vivos:
        return "", ["Ninguna tienda ha devuelto gráficas con stock. Mira el pie del correo."]
    cerca = min(vivos, key=lambda m: m["precio"] / m["limite"])
    dentro = [m for m in vivos if m["en_presupuesto"]]
    renta = min(dentro, key=lambda m: m["euros_por_punto"]) if dentro else None
    tope = euros(config["tope"])
    firma = f"{cerca['nivel'] or 'esperar'}|{cerca['modelo']}|{renta and renta['modelo']}"
    if cerca["nivel"] == "chollo":
        return firma, [f"Yo la compraría. Está en tu precio objetivo ({euros(cerca['objetivo'])}) o por debajo, y rinde alrededor "
                       f"de un {cerca['mejora']} % más que la tuya."]
    if cerca["nivel"] == "bueno":
        return firma, [f"Si tienes ganas de cambiar ya, yo la compraría: es de lo más barato de este último mes. No llega a tu "
                       f"objetivo ({euros(cerca['objetivo'])}), así que si no tienes prisa también puedes esperar."]
    falta = (f"La que más cerca está de un buen precio es la {cerca['modelo']}: tendría que bajar {euros(round(cerca['precio'] - cerca['limite']))}, "
             f"hasta {euros(cerca['limite'])}.")
    if firma == anterior:
        return firma, ["Mi consejo no cambia: esperar. " + falta]
    frases = ["Yo esperaría: hoy ninguna está a buen precio. " + falta]
    if renta:
        frases.append(f"Si no puedes esperar, la {renta['modelo']} de {renta['mejor']['tienda']}, a {euros(renta['precio'])}, es la que más "
                      f"rinde por euro sin llegar a {tope}.")
    sube = max((m for m in res["protagonistas"] if m["cambios"].get(30)), key=lambda m: m["cambios"][30]["pct"], default=None)
    if sube and sube["cambios"][30]["pct"] >= 0.05:
        frases.append(f"Esperar tiene un riesgo: la {sube['modelo']} ha subido un {pct(sube['cambios'][30]['pct'])} en 30 días.")
    return firma, frases


# --- Calendario de rebajas -------------------------------------------------------------------

def rebajas(anio):
    """[(nombre, primer día, último día)] de las campañas con fecha conocida."""
    noviembre = date(anio, 11, 1)
    viernes = noviembre + timedelta(days=(3 - noviembre.weekday()) % 7 + 22)  # el día siguiente al cuarto jueves
    return [("las rebajas de enero", date(anio, 1, 7), date(anio, 1, 31)),
            ("las rebajas de verano", date(anio, 7, 1), date(anio, 7, 31)),
            ("el Black Friday", viernes - timedelta(days=4), viernes + timedelta(days=3))]


def efecto(serie, inicio, fin):
    """Cuánto bajó una gráfica en una campaña: el mínimo de esos días frente a lo normal de las dos semanas de antes."""
    a, b = inicio.isoformat(), fin.isoformat()
    antes = [p for d, p in serie.items() if (inicio - timedelta(days=14)).isoformat() <= d < a]
    durante = [p for d, p in serie.items() if a <= d <= b]
    if len(antes) < 5 or len(durante) < 5:
        return None
    return {"minimo": min(durante), "pct": min(durante) / median(antes) - 1}


def calendario(hoy, protagonistas, historico, minimos):
    """Una frase si hay rebajas cerca o en marcha, con lo que pasó en las últimas de las que hay datos."""
    d = date.fromisoformat(hoy)
    for nombre, inicio, fin in rebajas(d.year) + rebajas(d.year + 1):
        faltan = (inicio - d).days
        if not (0 < faltan <= 7 or inicio <= d <= fin):
            continue
        if faltan > 0:
            previo = next(x for x in rebajas(inicio.year - 1) if x[0] == nombre)
            efectos = [(m["modelo"], efecto(historico.get(m["modelo"], {}), *previo[1:])) for m in protagonistas]
            efectos = [(n, e) for n, e in efectos if e]
            bajaron = [f"la {n} un {pct(e['pct'])} (llegó a {euros(e['minimo'])})" for n, e in efectos if e["pct"] <= -0.03]
            pasado = (f" En las últimas bajaron {_lista(bajaron[:2])}." if bajaron
                      else " En las últimas, estas gráficas apenas bajaron." if efectos else "")
            return f"{'Falta 1 día' if faltan == 1 else f'Faltan {faltan} días'} para {nombre}.{pasado}"
        partes = []
        for m in protagonistas:
            filas = [f for f in minimos if f["modelo"] == m["modelo"]]
            antes = [f for f in filas if f["cuando"].date() < inicio]
            if antes and m["precio"]:
                dif = m["precio"] - antes[-1]["precio"]
                partes.append(f"{m['modelo']} {'igual' if abs(dif) < 1 else diferencia(dif)}")
        resumen = f" Desde que empezaron: {', '.join(partes)}." if partes and d > inicio else ""
        return f"Hoy empieza la campaña: {nombre}." if d == inicio else f"Día {(d - inicio).days + 1} de {nombre}.{resumen}"
    return ""


# --- Cambios desde el último correo ----------------------------------------------------------

def cambios(res, movs, nov, nuevos, ofertas, ahora):
    """Líneas del apartado «Desde el último correo»: [{icono, modelo, antes, tienda, url, despues}]. La tienda puede faltar."""
    vivas = {(o["tienda"], o["url"]): o for o in ofertas if o["stock"]}
    leidas = {o["tienda"] for o in ofertas if not o.get("horas")}
    lineas, dichas = [], set()
    orden = {m["modelo"]: i for i, m in enumerate(res["protagonistas"])}
    for m in sorted(res["modelos"], key=lambda m: orden.get(m["modelo"], 9)):
        v = movs.get(m["modelo"])
        if not v or not m["mejor"]:
            continue
        a, b = v["antes"], v["ahora"]
        if v["importa"]:
            despues = ""
            if v["dif"] > 0 and a["tienda"] in leidas:
                sigue = vivas.get((a["tienda"], a["url"]))
                despues = (f" {a['tienda']} ha subido la que era más barata a {euros(sigue['precio'])}." if sigue and sigue["precio"] > a["precio"]
                           and a["tienda"] != b["tienda"] else "" if sigue else f" La de {a['tienda']} a {euros(a['precio'])} ya no aparece.")
            lineas.append({"icono": "▼" if v["dif"] < 0 else "▲", "modelo": m["modelo"], "antes": f"de {euros(a['precio'])} a {euros(b['precio'])} en",
                           "tienda": b["tienda"], "url": b["url"], "despues": despues})
            dichas |= {(a["tienda"], a["url"]), (b["tienda"], b["url"])}
        if v["bajon"]:
            j = v["bajon"]
            horas = (j["fin"] - j["cuando"]).total_seconds() / 3600
            lineas.append({"icono": "↕", "modelo": m["modelo"], "antes": f"estuvo a {euros(j['precio'])} en", "tienda": j["tienda"], "url": j["url"],
                           "despues": f" La vi {cuando(j['cuando'], ahora)} y duró {_duracion(horas)}."})
            dichas.add((j["tienda"], j["url"]))
    for c in nuevos[:3]:
        lineas.append({"icono": "★", "modelo": c["modelo"], "antes": f"chollo publicado a {euros(c['precio'])} en", "tienda": c["comercio"] + _pais(c),
                       "url": c["url"], "despues": " Ya ha caducado." if c["caducado"] else ""})
    sueltas = [f for f in nov["bajan"] if f["modelo"] in orden and (f["tienda"], f["url"]) not in dichas]
    for f in sorted(sueltas, key=lambda f: orden[f["modelo"]])[:3]:
        lineas.append({"icono": "▼", "modelo": f["modelo"], "antes": f"otra baja de {euros(f['antes'])} a {euros(f['ahora'])} en",
                       "tienda": f["tienda"], "url": f["url"], "despues": ""})
    for modelo in orden:
        n, bajan, suben = nov["pulso"].get(modelo, (0, 0, 0))
        if bajan or suben:
            lineas.append({"icono": "•", "modelo": modelo, "tienda": "", "url": "", "despues": "",
                           "antes": f"de {n} que comparo una a una, {bajan or 'ninguna'} {'baja' if bajan <= 1 else 'bajan'} y {suben or 'ninguna'} {'sube' if suben <= 1 else 'suben'}"})
    return lineas


# --- Resumen de la semana --------------------------------------------------------------------

def semana(modelos, minimos, ahora):
    """Por modelo: precio de hace 7 días, el de ahora y el más bajo visto en medio."""
    inicio, filas = ahora - timedelta(days=7), []
    for m in modelos:
        suyas = [f for f in minimos if f["modelo"] == m["modelo"]]
        if not suyas or not m["precio"]:
            continue
        previas = [f for f in suyas if f["cuando"] <= inicio]
        antes = (previas or suyas)[-1 if previas else 0]
        bajo = min([antes] + [f for f in suyas if f["cuando"] > inicio], key=lambda f: f["precio"])
        filas.append({"modelo": m["modelo"], "antes": antes["precio"], "ahora": m["precio"], "bajo": bajo})
    return filas


def vida_de_los_chollos(chollos, hoy, config):
    """Frases sobre cuántos chollos llegan a tu objetivo y cuánto duran. Solo los de España del último año."""
    hace = lambda n: (date.fromisoformat(hoy) - timedelta(days=n)).isoformat()
    suyos = [c for c in chollos if c.get("pais", "ES") == "ES" and not c["reacondicionado"] and c["fecha"][:10] >= hace(365)
             and c["precio"] <= config["modelos"][c["modelo"]]["objetivo"]]
    if not suyos:
        return ["En el último año no se ha publicado ningún chollo por debajo de tus objetivos."]
    recientes = [c for c in suyos if c["fecha"][:10] >= hace(90)]
    ultimo = max(suyos, key=lambda c: c["fecha"])
    frases = [f"En el último año se publicaron {len(suyos)} chollos en tus precios objetivo, pero solo {len(recientes)} en los últimos 90 días.",
              f"El último: {ultimo['modelo']} a {euros(ultimo['precio'])} en {ultimo['comercio']}, el {dia_corto(ultimo['fecha'])}."]
    horas = sorted((datetime.fromisoformat(c["fin"]) - datetime.fromisoformat(c["fecha"])).total_seconds() / 3600
                   for c in suyos if c["fin"] and c["caducado"])
    if len(horas) >= 8:
        frases.append(f"Uno de cada cuatro duró {_duracion(horas[len(horas) // 4])} o menos, y la mitad, {_duracion(median(horas))} o menos. "
                      "Por eso los chollos te llegan en un correo aparte, sin esperar a este.")
    return frases


def lectura(pulso, ahora):
    """Para que un precio que no se mueve no parezca un fallo: cuándo se ha leído y cuántas otras sí han cambiado."""
    n, bajan, suben = (sum(v[i] for v in pulso.values()) for i in range(3))
    frase = f"Leídos en las tiendas hoy a las {ahora.hour}:{ahora.minute:02}."
    if n:
        frase += f" De {n} gráficas que comparo una a una con el último correo, han bajado {bajan} y han subido {suben}, sin contar cambios mínimos."
    return frase


def redactar(res, config, historico, minimos, nov, chollos, ofertas, desde, ahora, estado):
    """Todo lo que cambia cada día, listo para maquetar."""
    movs = {m["modelo"]: movimiento([f for f in minimos if f["modelo"] == m["modelo"]], desde) for m in res["modelos"]}
    nuevos = chollos_desde(chollos, desde, config["tope"])
    tipo, frase = titular(res, movs, nuevos)
    firma, frases = consejo(res, config, None if ahora.weekday() == 6 else estado.get("consejo"))
    lineas = cambios(res, movs, nov, nuevos, ofertas, ahora)
    tema = TEMAS[ahora.weekday()]
    return {
        "tipo": tipo, "titular": frase, "firma": firma, "consejo": frases, "movimientos": movs,
        "calendario": calendario(res["fecha"], res["protagonistas"], historico, minimos),
        "cambios": lineas, "comparables": sum(v[0] for v in nov["pulso"].values()), "desde": cuando(desde, ahora),
        "lectura": lectura(nov["pulso"], ahora),
        "tema": tema, "semana": semana(res["modelos"], minimos, ahora) if ahora.weekday() == 6 else [],
        "asunto": f"Gráficas {dia_corto(res['fecha'])}: {frase}" + (f" · {tema}" if tipo == "tranquilo" else ""),
    }
