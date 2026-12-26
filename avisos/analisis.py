"""Convierte precios en conclusiones: cuánto renta, si está barata de verdad y si conviene esperar.

Cómo se comparan los precios:
- Con ayer: la misma gráfica en la misma tienda (datos/productos.json), y por modelo solo entre las
  tiendas leídas los dos días. Si hoy falta una tienda, no parece que el precio haya subido.
- Con hace 7, 30 y 90 días: igual, si hay datos propios. Si no, con el histórico de España.
- Con el último año: en qué puesto queda el precio de hoy, según el histórico de España.
"""
from datetime import date, datetime, timedelta, timezone
from statistics import median

from .historico import horas_desde

DIAS_MINIMOS = 7      # con menos histórico no se habla de "bajada real"
DIAS_ANIO = 60        # días necesarios para comparar con el último año
PERIODOS = {1: 0, 7: 1, 30: 4, 90: 6}  # días atrás: margen si falta justo ese día


def euros(n, decimales=None):
    if decimales is None:
        decimales = 0 if float(n).is_integer() else 2
    return f"{n:,.{decimales}f}".replace(",", "_").replace(".", ",").replace("_", ".") + " €"


def pct(x):
    return f"{abs(x) * 100:.0f} %"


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


def _bajada_real(precio, dias, hoy):
    """Descuento frente a lo normal en los 30 días anteriores (no frente al precio tachado)."""
    previos = [p for d, p in dias.items() if _restar(hoy, 30) <= d < hoy]
    if len(previos) < DIAS_MINIMOS:
        return None
    return 1 - precio / median(previos)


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
    if n > 1 and ultimo >= _restar(hoy, 3):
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
    propias = [o for o in ofertas if o["modelo"] == nombre and o["stock"]]
    nuevas = sorted((o for o in propias if not o["reacondicionado"]), key=lambda o: o["precio"])
    reac = sorted((o for o in propias if o["reacondicionado"]), key=lambda o: o["precio"])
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
        "reacondicionada": reac[0] if reac else None,
        "con_stock": len(nuevas),
        "chollo_60d": min(recientes, key=lambda c: c["precio"]) if recientes else None,
        "chollo_anio": min(ultimo_anio, key=lambda c: c["precio"]) if ultimo_anio else None,
        "dias": serie,
        "posicion": None,
        "cambios": {},
        "por_tienda": [],
        "senal": "sin_stock",
    }
    if not nuevas:
        return r

    p = nuevas[0]["precio"]
    por_tienda = {}
    for o in nuevas:
        por_tienda.setdefault(o["tienda"], o)
    r["por_tienda"] = sorted(por_tienda.values(), key=lambda o: o["precio"] + o.get("envio", 0))
    tiendas_hoy = {t: o["precio"] for t, o in por_tienda.items()}
    por_dia = _por_tienda_y_dia(precios, nombre)
    r["cambios"] = {n: cambio(n, hoy, tiendas_hoy, por_dia, externa) for n in PERIODOS}
    r["posicion"] = posicion(p, serie, cfg["objetivo"], hoy)
    r["dias"] = {**serie, hoy: p}
    r["bajada_real"] = _bajada_real(p, serie, hoy)
    r["coste"] = p - (config.get("valor_reventa_actual") or 0)
    r["euros_por_punto"] = r["coste"] / r["mejora"]
    r["sobre_objetivo"] = p / cfg["objetivo"] - 1
    r["en_presupuesto"] = p < config["tope"]
    if p <= cfg["objetivo"]:
        r["senal"] = "chollo"
    elif r["bajada_real"] is not None and r["bajada_real"] >= config["aviso"]["bajada_real_minima"]:
        r["senal"] = "bajada"
    elif r["sobre_objetivo"] <= 0.10:
        r["senal"] = "cerca"
    elif not r["en_presupuesto"]:
        r["senal"] = "fuera"
    else:
        r["senal"] = "esperar"
    return r


def novedades(productos, modelos, hoy):
    """Qué gráficas concretas han cambiado de precio desde ayer, en la misma tienda.

    Solo cuentan las que están cerca de la más barata de su modelo: el resto no cambia ninguna decisión.
    """
    ayer = _restar(hoy, 1)
    baratas = {m["modelo"]: m["mejor"]["precio"] for m in modelos if m["mejor"]}
    bajan, suben, comparables = [], [], 0
    for p in productos.values():
        previos = [x for f, x in p["precios"] if f <= ayer]
        if p["visto"] != hoy or not previos:
            continue
        comparables += 1
        antes, ahora = previos[-1], p["precios"][-1][1]
        dif = ahora - antes
        fila = {**{k: p[k] for k in ("modelo", "tienda", "nombre", "url")}, "antes": antes, "ahora": ahora, "pct": dif / antes}
        if abs(dif) < 10 or abs(fila["pct"]) < 0.02 or p["modelo"] not in baratas:
            continue
        if min(antes, ahora) <= baratas[p["modelo"]] * 1.12:
            (bajan if dif < 0 else suben).append(fila)
    return {"comparables": comparables, "bajan": sorted(bajan, key=lambda x: x["pct"])[:6],
            "suben": sorted(suben, key=lambda x: -x["pct"])[:4]}


def chollos_recientes(chollos, config, hoy, dias=14):
    """Los mejores chollos publicados estos días, también los de Amazon y PcComponentes en Alemania y Francia."""
    filas = [c for c in chollos if c["fecha"][:10] >= _restar(hoy, dias)]
    filas.sort(key=lambda c: (c["precio"] / config["modelos"][c["modelo"]]["objetivo"], c["fecha"]))
    return filas[:6]


def analizar(config, ofertas, precios, chollos, hoy, historico=None, productos=None):
    modelos = [analizar_modelo(n, c, config, ofertas, precios, chollos, hoy, historico or {})
               for n, c in config["modelos"].items()]
    return {"fecha": hoy, "modelos": modelos, "veredicto": _veredicto(modelos, config),
            "novedades": novedades(productos or {}, modelos, hoy),
            "chollos": chollos_recientes(chollos, config, hoy)}


def _veredicto(modelos, config):
    vivos = [m for m in modelos if m["mejor"]]
    if not vivos:
        return {"tipo": "sin_datos", "titular": "Hoy no he podido leer precios",
                "motivos": ["Ninguna tienda ha devuelto gráficas con stock. Revisa el apartado de fuentes."]}
    dentro = [m for m in vivos if m["en_presupuesto"]]
    cerca = min(dentro or vivos, key=lambda m: m["sobre_objetivo"])
    renta = min(dentro or vivos, key=lambda m: m["euros_por_punto"])
    principal = modelos[0] if modelos[0]["mejor"] else cerca
    pos, p, tienda = principal["posicion"], cerca["mejor"]["precio"], cerca["mejor"]["tienda"]
    motivos = []
    dicha = cerca  # la gráfica cuyo precio ya sale arriba, para no repetirlo

    if cerca["senal"] == "chollo":
        tipo, titular = "comprar", f"Compra: {cerca['modelo']} a {euros(p)} en {tienda}"
        motivos.append(f"Está por debajo de tu precio objetivo ({euros(cerca['objetivo'])}).")
        if cerca["posicion"]:
            motivos.append(f"Es más barata que el {pct(1 - cerca['posicion']['mas_baratos'])} de los días del último año.")
    elif any(m["senal"] == "bajada" and m["en_presupuesto"] for m in vivos):
        b = max((m for m in dentro if m["senal"] == "bajada"), key=lambda m: m["bajada_real"])
        tipo, titular, dicha = "mirar", f"Bajada fuerte: {b['modelo']} a {euros(b['mejor']['precio'])}", b
        motivos.append(f"Ha bajado un {pct(b['bajada_real'])} frente a lo normal de este último mes, "
                       f"aunque sigue por encima de tu objetivo ({euros(b['objetivo'])}).")
    elif cerca["senal"] == "cerca":
        tipo, titular = "mirar", f"Casi: {cerca['modelo']} a {euros(p)} en {tienda}"
        motivos.append(f"Le faltan {euros(p - cerca['objetivo'])} para llegar a tu objetivo.")
    else:
        tipo, titular = "esperar", "Espera: hoy no hay nada a buen precio"
        if pos and pos["mas_baratos"] >= 0.9:
            titular = "Espera si puedes: están en lo más caro del año"
        if pos:
            dicha = principal
            motivos.append(f"La {principal['modelo']} está a {euros(principal['mejor']['precio'])}. El "
                           f"{pct(pos['mas_baratos'])} de los días del último año estuvo más barata, y lo normal era pagar "
                           f"{euros(round(pos['normal']))}.")
        sobra = euros(round(p - cerca["objetivo"], 2))
        if pos and cerca is principal:
            motivos.append(f"Es la que más cerca está de tu objetivo, pero aún tiene que bajar {sobra} para llegar a {euros(cerca['objetivo'])}.")
        else:
            motivos.append(f"La que más se acerca a tu objetivo es la {cerca['modelo']}, a {euros(p)} en {tienda}: le sobran {sobra}.")

    mes, tres = principal["cambios"].get(30), principal["cambios"].get(90)
    if tipo != "comprar" and mes and mes["pct"] >= 0.05:
        largo = f" y un {pct(tres['pct'])} en 90" if tres and tres["pct"] > mes["pct"] else ""
        motivos.append(f"Esperar tiene un riesgo: la {principal['modelo']} ha subido un {pct(mes['pct'])} en 30 días{largo}, "
                       "y nadie sabe cuándo parará.")
    elif mes and mes["pct"] <= -0.05:
        motivos.append(f"Los precios van a la baja: la {principal['modelo']} ha caído un {pct(mes['pct'])} en 30 días.")
    if renta["en_presupuesto"] and renta is dicha:
        cual = f"Si no puedes esperar, la {renta['modelo']} de {renta['mejor']['tienda']}" if tipo == "esperar" else "Además"
        motivos.append(f"{cual} es la que más rinde por euro sin llegar a {euros(config['tope'])}: "
                       f"un {renta['mejora']} % más potente que la tuya.")
    elif renta["en_presupuesto"]:
        motivos.append(f"{'Si no puedes esperar, la' if tipo == 'esperar' else 'La'} que más rinde por euro sin llegar a "
                       f"{euros(config['tope'])} es la {renta['modelo']}: {euros(renta['mejor']['precio'])} en "
                       f"{renta['mejor']['tienda']}, un {renta['mejora']} % más potente que la tuya.")
    con_chollo = [m for m in modelos if m["chollo_60d"] and m["mejor"]
                  and m["chollo_60d"]["precio"] < min(m["mejor"]["precio"] * 0.9, config["tope"])]
    if tipo == "esperar" and con_chollo:
        m = min(con_chollo, key=lambda m: m["chollo_60d"]["precio"] / m["objetivo"])
        c = m["chollo_60d"]
        motivos.append(f"Aún salen chollos: la {m['modelo']} estuvo a {euros(c['precio'])} en {c['comercio']} el "
                       f"{int(c['fecha'][8:10])}/{int(c['fecha'][5:7])}. Si sale otro, te aviso al momento.")
    return {"tipo": tipo, "titular": titular, "motivos": motivos}


# --- Avisos inmediatos ----------------------------------------------------------------------

def mercado(modelos):
    """Lo más barato que hay hoy de cada modelo. Sirve para saber si un chollo lo es de verdad."""
    return {m["modelo"]: m["mejor"]["precio"] for m in modelos if m["mejor"]}


def _ya_avisado(estado, clave, precio, ahora, config):
    previo = estado.get("avisos", {}).get(clave)
    if not previo:
        return False
    reciente = horas_desde(previo["fecha"], ahora) < config["aviso"]["repetir_dias"] * 24
    return reciente and precio > previo["precio"] * (1 - config["aviso"]["repetir_si_baja"])


def buscar_avisos(config, ofertas, chollos, precios, estado, hoy, ahora=None, historico=None):
    """Ofertas que merecen un correo al momento. No repite las ya avisadas.

    Avisa si está por debajo del objetivo, o si es bastante más barata que todo lo demás que hay hoy de su
    modelo y además ninguna otra gráfica rinde tanto por euro.
    """
    ahora = ahora or datetime.now(timezone.utc)
    regla, avisos, resto = config["aviso"], [], estado.get("mercado", {})

    def puntos(modelo):
        return (config["modelos"][modelo]["rendimiento"] - 1) * 100

    def motivo_precio(modelo, precio, reacondicionado, otras):
        """otras: lo más barato que hay de cada modelo sin contar esta oferta."""
        factor = regla["factor_reacondicionado"] if reacondicionado else 1
        if precio <= config["modelos"][modelo]["objetivo"] * factor:
            return "Por debajo de tu precio objetivo"
        normal = otras.get(modelo)
        if not normal or precio >= config["tope"] or precio > normal * (1 - regla["descuento_sobre_mercado"]) * factor:
            return None
        if precio / puntos(modelo) > min(v / puntos(m) for m, v in otras.items()):
            return None
        return f"Un {pct(1 - precio / normal)} más barata que cualquier otra {modelo} de hoy"

    for c in chollos:
        if c["caducado"] or horas_desde(c["fecha"], ahora) > regla["horas_max_chollo"]:
            continue
        motivo = motivo_precio(c["modelo"], c["precio"], c["reacondicionado"], resto)
        if motivo:
            fuera = {"DE": " Publicado en Alemania: comprueba que envía a España.",
                     "FR": " Publicado en Francia: comprueba que envía a España."}.get(c.get("pais"), "")
            avisos.append({"clave": "chollo-" + c["id"], "modelo": c["modelo"], "precio": c["precio"],
                           "tienda": c["comercio"] or "Chollometro", "nombre": c["titulo"], "url": c["url"],
                           "cupon": c["cupon"], "reacondicionado": c["reacondicionado"],
                           "motivo": "Chollo recién publicado. " + motivo + "." + fuera})
    series = {m: referencia(m, precios, historico or {}) for m in config["modelos"]}
    vivas = [o for o in ofertas if o["stock"]]
    for o in vivas:
        otras = {}
        for x in vivas:
            if x["tienda"] != o["tienda"] and not x["reacondicionado"]:
                otras[x["modelo"]] = min(x["precio"], otras.get(x["modelo"], float("inf")))
        motivo = motivo_precio(o["modelo"], o["precio"], o["reacondicionado"], otras)
        bajada = None if o["reacondicionado"] else _bajada_real(o["precio"], series[o["modelo"]], hoy)
        if not motivo and bajada is not None and bajada >= regla["bajada_real_minima"] and (
                o["precio"] <= config["modelos"][o["modelo"]]["objetivo"] * regla["margen_bajada_sobre_objetivo"]):
            motivo = f"Bajada real del {pct(bajada)} frente al último mes"
        if motivo:
            avisos.append({"clave": f"{o['tienda']}|{o['url']}", "modelo": o["modelo"], "precio": o["precio"],
                           "tienda": o["tienda"], "nombre": o["nombre"], "url": o["url"], "cupon": "",
                           "reacondicionado": o["reacondicionado"], "motivo": motivo + "."})

    for a in avisos:
        cfg = config["modelos"][a["modelo"]]
        a["objetivo"], a["mejora"] = cfg["objetivo"], round(puntos(a["modelo"]))
    pendientes = [a for a in avisos if not _ya_avisado(estado, a["clave"], a["precio"], ahora, config)]
    return sorted(pendientes, key=lambda a: a["precio"] / a["objetivo"])


def marcar_avisados(estado, avisos, ahora=None):
    fecha = (ahora or datetime.now(timezone.utc)).isoformat(timespec="minutes")
    for a in avisos:
        estado.setdefault("avisos", {})[a["clave"]] = {"precio": a["precio"], "fecha": fecha}
