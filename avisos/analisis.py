"""Convierte precios en números útiles: cuánto renta cada gráfica, si está barata de verdad y qué ha cambiado.

Cómo se comparan los precios:
- Con el último correo: la más barata de cada modelo, pasada a pasada (datos/minimos.csv), y cada gráfica en su
  tienda (datos/productos.json).
- Con hace 7, 30 y 90 días: solo entre tiendas leídas las dos veces. Si no hay datos propios, con el histórico.
- Con el último año: en qué puesto queda el precio de hoy, según el histórico de España.

Los textos del correo se escriben en redactor.py.
"""
import math
from datetime import date, datetime, timedelta, timezone
from statistics import median

from .historico import horas_desde

DIAS_ANIO = 60        # días necesarios para comparar con el último año
DIAS_MES = 15         # días necesarios para saber qué es un buen precio este mes
PERIODOS = {7: 1, 30: 4, 90: 6}  # días atrás: margen si falta justo ese día


def euros(n, decimales=None):
    if decimales is None:
        decimales = 0 if float(n).is_integer() else 2
    return f"{n:,.{decimales}f}".replace(",", "_").replace(".", ",").replace("_", ".") + " €"


def pct(x):
    return f"{abs(x) * 100:.0f} %"


def total(oferta):
    """Lo que se paga de verdad: precio más envío."""
    return round(oferta["precio"] + oferta.get("envio", 0), 2)


def _restar(hoy, n):
    return (date.fromisoformat(hoy) - timedelta(days=n)).isoformat()


def minimo_por_dia(precios, modelo):
    dias = {}
    for f in precios:
        if f["modelo"] == modelo and f["precio"] < dias.get(f["fecha"], float("inf")):
            dias[f["fecha"]] = f["precio"]
    return dict(sorted(dias.items()))


def _por_tienda_y_dia(precios, modelo):
    """{fecha: {tienda: precio mínimo}}"""
    dias = {}
    for f in precios:
        if f["modelo"] == modelo:
            dia, tienda = dias.setdefault(f["fecha"], {}), f.get("tienda", "")
            dia[tienda] = min(f["precio"], dia.get(tienda, f["precio"]))
    return dias


def referencia(modelo, precios, historico):
    """Precio más barato de cada día: el histórico de España o, si no cubre el modelo, los datos propios."""
    return historico.get(modelo) or minimo_por_dia(precios, modelo)


def cambio(n, hoy, tiendas_hoy, por_dia, externa):
    """Diferencia con hace n días, siempre entre cosas comparables. None si no se puede saber."""
    def resultado(antes, ahora, base):
        return {"antes": antes, "euros": round(ahora - antes, 2), "pct": ahora / antes - 1, "base": base}

    for resta in range(n, n + PERIODOS[n] + 1):
        antes = por_dia.get(_restar(hoy, resta), {})
        comunes = antes.keys() & tiendas_hoy.keys()
        if len(comunes) >= min(2, len(tiendas_hoy)) and comunes:
            return resultado(min(antes[t] for t in comunes), min(tiendas_hoy[t] for t in comunes), "tiendas")
    ultimo = max(externa, default="")
    if ultimo >= _restar(hoy, 3):
        for resta in range(n, n + PERIODOS[n] + 1):
            antes = externa.get(_restar(ultimo, resta))
            if antes:  # el histórico va algo por detrás: si hoy hay algo más barato, eso es lo más barato
                return resultado(antes, min([externa[ultimo], *tiendas_hoy.values()]), "histórico")
    return None


def posicion(precio, serie, objetivo, hoy):
    """Cómo queda el precio de hoy frente al último año."""
    anio = {d: p for d, p in serie.items() if _restar(hoy, 365) <= d < hoy}
    if len(anio) < DIAS_ANIO:
        return None
    dia_min = min(anio, key=anio.get)
    buenos = [d for d, p in anio.items() if p <= objetivo]
    return {
        "dias": len(anio),
        "mas_baratos": sum(p < precio for p in anio.values()) / len(anio),
        "minimo": anio[dia_min], "fecha_minimo": dia_min,
        "normal": median(anio.values()),
        "dias_en_objetivo": len(buenos), "ultima_en_objetivo": max(buenos, default=None),
    }


def analizar_modelo(nombre, cfg, config, ofertas, precios, chollos, hoy, historico):
    nuevas = sorted((o for o in ofertas if o["modelo"] == nombre and o["stock"] and not o["reacondicionado"]), key=total)
    externa = historico.get(nombre, {})
    serie = dict(sorted(referencia(nombre, precios, historico).items()))
    suyos = [c for c in chollos if c["modelo"] == nombre and not c["reacondicionado"] and c.get("pais", "ES") == "ES"]
    recientes = [c for c in suyos if c["fecha"][:10] >= _restar(hoy, 60)]
    ultimo_anio = [c for c in suyos if c["fecha"][:10] >= _restar(hoy, 365)]
    r = {
        "modelo": nombre,
        "vram": cfg["vram"],
        "objetivo": cfg["objetivo"],
        "mejora": round((cfg["rendimiento"] - 1) * 100),
        "estimado": cfg["fuente"] == "estimación",
        "mejor": nuevas[0] if nuevas else None,
        "precio": None,
        "en_presupuesto": False,
        "chollo_60d": min(recientes, key=lambda c: c["precio"]) if recientes else None,
        "chollo_anio": min(ultimo_anio, key=lambda c: c["precio"]) if ultimo_anio else None,
        "dias": serie,
        "posicion": None,
        "cambios": {},
        "por_tienda": [],
        "nivel": "",
    }
    if not nuevas:
        return r
    p = r["precio"] = total(nuevas[0])
    por_tienda = {}
    for o in nuevas:
        por_tienda.setdefault(o["tienda"], o)
    r["por_tienda"] = list(por_tienda.values())
    tiendas_hoy = {t: o["precio"] for t, o in por_tienda.items()}
    por_dia = _por_tienda_y_dia(precios, nombre)
    r["cambios"] = {n: cambio(n, hoy, tiendas_hoy, por_dia, externa) for n in PERIODOS}
    r["posicion"] = posicion(p, serie, cfg["objetivo"], hoy)
    r["dias"] = {**serie, hoy: p}
    r["euros_por_punto"] = (p - (config.get("valor_reventa_actual") or 0)) / r["mejora"]
    r["en_presupuesto"] = p < config["tope"]
    return r


def poner_limites(modelos, config, hoy):
    """A qué precio compraría hoy cada gráfica. Nunca por debajo de tu objetivo.

    Es la media de sus cinco días más baratos del último mes, o sea, un precio que de verdad se ha visto. Y si con él
    otra que entra en el presupuesto rinde más por euro, baja hasta igualarla.
    """
    reventa = config.get("valor_reventa_actual") or 0
    for m in modelos:
        mes = sorted(p for d, p in m["dias"].items() if _restar(hoy, 30) <= d < hoy)
        otras = [x["euros_por_punto"] for x in modelos if x is not m and x["en_presupuesto"]]
        limite = m["objetivo"]
        if len(mes) >= DIAS_MES:
            techo = min([sum(mes[:5]) / 5, config["tope"]] + ([min(otras) * m["mejora"] + reventa] if otras else []))
            limite = max(limite, math.ceil(techo / 5) * 5)
        m["limite"] = limite
        if m["precio"] is not None and m["precio"] <= limite:
            m["nivel"] = "chollo" if m["precio"] <= m["objetivo"] else "bueno" if m["en_presupuesto"] else ""


def protagonistas(modelos):
    """De las que se habla arriba del todo: tu favorita y las dos que más rinden por euro dentro del presupuesto."""
    resto = sorted((m for m in modelos[1:] if m["en_presupuesto"]), key=lambda m: m["euros_por_punto"])
    return [modelos[0]] + resto[:2]


def analizar(config, ofertas, precios, chollos, hoy, historico=None):
    modelos = [analizar_modelo(n, c, config, ofertas, precios, chollos, hoy, historico or {})
               for n, c in config["modelos"].items()]
    poner_limites(modelos, config, hoy)
    return {"fecha": hoy, "modelos": modelos, "protagonistas": protagonistas(modelos)}


# --- Qué ha cambiado desde el último correo ---------------------------------------------------

def movimiento(filas, desde):
    """Qué ha hecho la más barata de un modelo desde `desde`. filas: sus cambios, en orden (datos/minimos.csv).

    bajon: si entre medias estuvo más barata que al principio y que ahora, cuándo y hasta cuándo.
    """
    if not filas:
        return None
    previas = [f for f in filas if f["cuando"] <= desde]
    antes, ahora = (previas or filas)[-1 if previas else 0], filas[-1]
    i = len(filas) - 1
    while i and filas[i - 1]["precio"] == ahora["precio"]:
        i -= 1
    medias = [f for f in filas if f["cuando"] > desde]
    bajo = min(medias, key=lambda f: f["precio"], default=None)
    bajon = None
    if bajo and bajo["precio"] <= min(antes["precio"], ahora["precio"]) * 0.98:
        siguiente = next(f for f in filas if f["cuando"] > bajo["cuando"] and f["precio"] != bajo["precio"])
        bajon = {**bajo, "fin": siguiente["cuando"]}
    dif = round(ahora["precio"] - antes["precio"], 2)
    return {"antes": antes, "ahora": ahora, "dif": dif, "pct": dif / antes["precio"], "estable_desde": filas[i]["cuando"],
            "importa": abs(dif) >= 10 and abs(dif) / antes["precio"] >= 0.015, "bajon": bajon}


def novedades(productos, modelos, hoy):
    """Qué gráficas concretas han cambiado de precio desde el último correo, en la misma tienda.

    bajan: solo las que quedan cerca de la más barata de su modelo, que son las que pueden cambiar una decisión.
    pulso: {modelo: [comparadas, bajan, suben]}, para saber hacia dónde se mueve el mercado.
    """
    baratas = {m["modelo"]: m["precio"] for m in modelos if m["precio"]}
    bajan, pulso = [], {}
    for p in productos.values():
        antes = p.get("en_correo")
        if p["visto"] != hoy or not antes:
            continue
        cuenta = pulso.setdefault(p["modelo"], [0, 0, 0])
        cuenta[0] += 1
        ahora = p["precios"][-1][1]
        dif = ahora - antes
        if abs(dif) < 10 or abs(dif / antes) < 0.02:
            continue
        cuenta[1 if dif < 0 else 2] += 1
        if dif < 0 and ahora <= baratas.get(p["modelo"], 0) * 1.08:
            bajan.append({**{k: p[k] for k in ("modelo", "tienda", "nombre", "url")}, "antes": antes, "ahora": ahora, "pct": dif / antes})
    return {"bajan": sorted(bajan, key=lambda f: f["pct"]), "pulso": pulso}


def chollos_desde(chollos, desde, tope):
    """Chollos publicados desde el último correo que entran en el presupuesto, el más barato primero."""
    return sorted((c for c in chollos if datetime.fromisoformat(c["fecha"]) > desde and c["precio"] < tope and not c["reacondicionado"]),
                  key=lambda c: c["precio"])


# --- Avisos inmediatos ----------------------------------------------------------------------

def mercado(modelos):
    """Lo más barato que hay hoy de cada modelo. Sirve para saber si un chollo lo es de verdad."""
    return {m["modelo"]: m["precio"] for m in modelos if m["precio"]}


def limites(modelos):
    return {m["modelo"]: m["limite"] for m in modelos}


def _ya_avisado(estado, aviso, ahora, config):
    """La misma oferta no se repite en una semana, ni otra «solo buena» del mismo modelo en un día, salvo que baje más."""
    regla = config["aviso"]
    claves = [(aviso["clave"], regla["repetir_dias"] * 24)]
    if aviso["nivel"] != "chollo":
        claves.append(("modelo-" + aviso["modelo"], 24))
    for clave, horas in claves:
        previo = estado.get("avisos", {}).get(clave)
        if previo and horas_desde(previo["fecha"], ahora) < horas and aviso["precio"] > previo["precio"] * (1 - regla["repetir_si_baja"]):
            return True
    return False


def buscar_avisos(config, ofertas, chollos, estado, ahora=None):
    """Ofertas que merecen un correo al momento. No repite las ya avisadas.

    Avisa si llega a tu objetivo, si llega al precio al que hoy la compraría (poner_limites), o si es bastante más
    barata que todo lo demás que hay de su modelo y además ninguna otra gráfica rinde tanto por euro.
    """
    ahora = ahora or datetime.now(timezone.utc)
    regla, avisos = config["aviso"], []

    def puntos(modelo):
        return (config["modelos"][modelo]["rendimiento"] - 1) * 100

    def motivo_precio(modelo, precio, reacondicionado, otras):
        """(nivel, motivo) o None. otras: lo más barato que hay de cada modelo sin contar esta oferta."""
        factor = regla["factor_reacondicionado"] if reacondicionado else 1
        if precio <= config["modelos"][modelo]["objetivo"] * factor:
            return "chollo", "Está en tu precio objetivo o por debajo."
        if precio >= config["tope"]:
            return None
        if precio <= estado.get("limites", {}).get(modelo, 0) * factor:
            return "bueno", "No llega a tu objetivo, pero está entre lo más barato de este último mes."
        normal = otras.get(modelo)
        if not normal or precio > normal * (1 - regla["descuento_sobre_mercado"]) * factor:
            return None
        if precio / puntos(modelo) > min(v / puntos(m) for m, v in otras.items()):
            return None
        return "bueno", f"Cuesta un {pct(1 - precio / normal)} menos que cualquier otra {modelo} de hoy."

    for c in chollos:
        if c["caducado"] or horas_desde(c["fecha"], ahora) > regla["horas_max_chollo"]:
            continue
        r = motivo_precio(c["modelo"], c["precio"], c["reacondicionado"], estado.get("mercado", {}))
        if r:
            fuera = {"DE": " Publicado en Alemania: comprueba que envía a España.",
                     "FR": " Publicado en Francia: comprueba que envía a España."}.get(c.get("pais"), "")
            avisos.append({"clave": "chollo-" + c["id"], "nivel": r[0], "modelo": c["modelo"], "precio": c["precio"],
                           "tienda": c["comercio"] or "Chollometro", "nombre": c["titulo"], "url": c["url"],
                           "cupon": c["cupon"], "reacondicionado": c["reacondicionado"],
                           "motivo": "Chollo recién publicado. " + r[1] + fuera})
    vivas = [o for o in ofertas if o["stock"]]
    for o in vivas:
        otras = {}
        for x in vivas:
            if x["tienda"] != o["tienda"] and not x["reacondicionado"]:
                otras[x["modelo"]] = min(total(x), otras.get(x["modelo"], float("inf")))
        r = motivo_precio(o["modelo"], total(o), o["reacondicionado"], otras)
        if r:
            duda = " Mira en la ficha que ponga «Nuevo»: el comparador no siempre distingue las reacondicionadas." if (
                o["tienda"] == "PcComponentes" and not o["reacondicionado"]) else ""
            avisos.append({"clave": f"{o['tienda']}|{o['url']}" + ("|reacondicionada" if o["reacondicionado"] else ""),
                           "nivel": r[0], "modelo": o["modelo"], "precio": total(o),
                           "tienda": o["tienda"], "nombre": o["nombre"], "url": o["url"], "cupon": "",
                           "reacondicionado": o["reacondicionado"], "motivo": r[1] + duda})
    for a in avisos:
        a["objetivo"], a["mejora"] = config["modelos"][a["modelo"]]["objetivo"], round(puntos(a["modelo"]))
    pendientes = [a for a in avisos if not _ya_avisado(estado, a, ahora, config)]
    return sorted(pendientes, key=lambda a: a["precio"] / a["objetivo"])


def marcar_avisados(estado, avisos, ahora=None):
    ahora = ahora or datetime.now(timezone.utc)
    guardados = {k: v for k, v in estado.get("avisos", {}).items() if horas_desde(v["fecha"], ahora) < 30 * 24}
    for a in avisos:
        for clave in (a["clave"], "modelo-" + a["modelo"]):
            previo = guardados.get(clave)
            if clave == a["clave"] or not previo or a["precio"] < previo["precio"] or horas_desde(previo["fecha"], ahora) >= 24:
                guardados[clave] = {"precio": a["precio"], "fecha": ahora.isoformat(timespec="minutes")}
    estado["avisos"] = guardados
