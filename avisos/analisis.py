"""Convierte precios en conclusiones: cuánto renta, si está barata de verdad y si conviene esperar."""
from datetime import date, datetime, timedelta, timezone
from statistics import median

from .historico import horas_desde

DIAS_MINIMOS = 7  # con menos histórico no se habla de "bajada real"


def euros(n, decimales=None):
    if decimales is None:
        decimales = 0 if float(n).is_integer() else 2
    return f"{n:,.{decimales}f}".replace(",", "_").replace(".", ",").replace("_", ".") + " €"


def minimo_por_dia(precios, modelo):
    dias = {}
    for f in precios:
        if f["modelo"] == modelo and f["precio"] < dias.get(f["fecha"], float("inf")):
            dias[f["fecha"]] = f["precio"]
    return dict(sorted(dias.items()))


def _precio_hace(dias, hoy, n):
    return dias.get((date.fromisoformat(hoy) - timedelta(days=n)).isoformat())


def _bajada_real(precio, dias, hoy):
    """Descuento frente a la mediana de los 30 días anteriores (no frente al precio tachado)."""
    desde = (date.fromisoformat(hoy) - timedelta(days=30)).isoformat()
    previos = [p for d, p in dias.items() if desde <= d < hoy]
    if len(previos) < DIAS_MINIMOS:
        return None
    return 1 - precio / median(previos)


def analizar_modelo(nombre, cfg, config, ofertas, precios, chollos, hoy):
    propias = [o for o in ofertas if o["modelo"] == nombre and o["stock"]]
    nuevas = sorted((o for o in propias if not o["reacondicionado"]), key=lambda o: o["precio"])
    reac = sorted((o for o in propias if o["reacondicionado"]), key=lambda o: o["precio"])
    dias = minimo_por_dia(precios, nombre)
    suyos = [c for c in chollos if c["modelo"] == nombre and not c["reacondicionado"]]
    hace60 = (date.fromisoformat(hoy) - timedelta(days=60)).isoformat()
    hace365 = (date.fromisoformat(hoy) - timedelta(days=365)).isoformat()
    recientes = [c for c in suyos if c["fecha"][:10] >= hace60]
    ultimo_anio = [c for c in suyos if c["fecha"][:10] >= hace365]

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
        "dias": dias,
        "senal": "sin_stock",
    }
    if not nuevas:
        return r

    p = nuevas[0]["precio"]
    porTienda = {}
    for o in nuevas:
        porTienda.setdefault(o["tienda"], o)
    r["por_tienda"] = list(porTienda.values())
    r["variacion"] = {}
    for n in (1, 7, 30):
        antes = _precio_hace(dias, hoy, n)
        r["variacion"][n] = None if antes is None else round(p - antes, 2)
    r["bajada_real"] = _bajada_real(p, dias, hoy)
    r["coste"] = p - (config.get("valor_reventa_actual") or 0)
    r["euros_por_punto"] = r["coste"] / r["mejora"]
    r["sobre_objetivo"] = p / cfg["objetivo"] - 1
    if p <= cfg["objetivo"]:
        r["senal"] = "chollo"
    elif r["bajada_real"] is not None and r["bajada_real"] >= config["aviso"]["bajada_real_minima"]:
        r["senal"] = "bajada"
    elif r["sobre_objetivo"] <= 0.10:
        r["senal"] = "cerca"
    else:
        r["senal"] = "esperar"
    return r


def analizar(config, ofertas, precios, chollos, hoy):
    modelos = [analizar_modelo(n, c, config, ofertas, precios, chollos, hoy)
               for n, c in config["modelos"].items()]
    return {"fecha": hoy, "modelos": modelos, "veredicto": _veredicto(modelos)}


def _veredicto(modelos):
    vivos = [m for m in modelos if m["mejor"]]
    if not vivos:
        return {"tipo": "sin_datos", "titular": "Hoy no he podido leer precios",
                "motivos": ["Ninguna tienda ha devuelto gráficas con stock. Revisa el apartado de fuentes."]}
    cerca = min(vivos, key=lambda m: m["sobre_objetivo"])
    renta = min(vivos, key=lambda m: m["euros_por_punto"])
    p, tienda = cerca["mejor"]["precio"], cerca["mejor"]["tienda"]
    motivos = []

    if cerca["senal"] == "chollo":
        tipo, titular = "comprar", f"Compra: {cerca['modelo']} a {euros(p)} en {tienda}"
        motivos.append(f"Está por debajo de tu precio objetivo ({euros(cerca['objetivo'])}).")
    elif any(m["senal"] == "bajada" for m in vivos):
        b = max((m for m in vivos if m["senal"] == "bajada"), key=lambda m: m["bajada_real"])
        tipo, titular = "mirar", f"Bajada fuerte: {b['modelo']} a {euros(b['mejor']['precio'])}"
        motivos.append(f"Ha bajado un {b['bajada_real']:.0%} frente a lo que costaba este último mes, "
                       f"aunque sigue por encima de tu objetivo ({euros(b['objetivo'])}).")
    elif cerca["senal"] == "cerca":
        tipo, titular = "mirar", f"Casi: {cerca['modelo']} a {euros(p)} en {tienda}"
        motivos.append(f"Le faltan {euros(p - cerca['objetivo'])} para llegar a tu objetivo.")
    else:
        tipo, titular = "esperar", "Espera: hoy no hay nada a buen precio"
        motivos.append(f"La que más se acerca a tu objetivo es la {cerca['modelo']}, a {euros(p)} en {tienda}: "
                       f"{euros(p - cerca['objetivo'])} por encima de los {euros(cerca['objetivo'])} que buscas.")

    motivos.append(f"La que más rendimiento da por euro es la {renta['modelo']}: "
                   f"{euros(renta['mejor']['precio'])} por un {renta['mejora']} % más que tu gráfica.")
    chollos = [m for m in modelos if m["chollo_60d"] and m["mejor"]
               and m["chollo_60d"]["precio"] < m["mejor"]["precio"] * 0.9]
    if tipo == "esperar" and chollos:
        m = max(chollos, key=lambda m: 1 - m["chollo_60d"]["precio"] / m["mejor"]["precio"])
        c = m["chollo_60d"]
        motivos.append(f"En los últimos 60 días salió una {m['modelo']} a {euros(c['precio'])} en {c['comercio']}, "
                       f"{euros(m['mejor']['precio'] - c['precio'])} menos que la más barata de hoy.")
    return {"tipo": tipo, "titular": titular, "motivos": motivos}


# --- Avisos inmediatos ----------------------------------------------------------------------

def _ya_avisado(estado, clave, precio, ahora, config):
    previo = estado.get("avisos", {}).get(clave)
    if not previo:
        return False
    reciente = horas_desde(previo["fecha"], ahora) < config["aviso"]["repetir_dias"] * 24
    return reciente and precio > previo["precio"] * (1 - config["aviso"]["repetir_si_baja"])


def buscar_avisos(config, ofertas, chollos, precios, estado, hoy, ahora=None):
    """Ofertas que merecen un correo al momento. No repite las ya avisadas."""
    ahora = ahora or datetime.now(timezone.utc)
    regla, avisos = config["aviso"], []

    def limite(modelo, reacondicionado):
        return config["modelos"][modelo]["objetivo"] * (regla["factor_reacondicionado"] if reacondicionado else 1)

    for c in chollos:
        if c["caducado"] or horas_desde(c["fecha"], ahora) > regla["horas_max_chollo"]:
            continue
        if c["precio"] <= limite(c["modelo"], c["reacondicionado"]):
            avisos.append({"clave": "chollo-" + c["id"], "modelo": c["modelo"], "precio": c["precio"],
                           "tienda": c["comercio"] or "Chollometro", "nombre": c["titulo"], "url": c["url"],
                           "cupon": c["cupon"], "reacondicionado": c["reacondicionado"],
                           "motivo": "Chollo recién publicado, por debajo de tu objetivo"})
    minimos = {m: minimo_por_dia(precios, m) for m in config["modelos"]}
    for o in ofertas:
        if not o["stock"]:
            continue
        tope = limite(o["modelo"], o["reacondicionado"])
        bajada = None if o["reacondicionado"] else _bajada_real(o["precio"], minimos[o["modelo"]], hoy)
        if o["precio"] <= tope:
            motivo = "Por debajo de tu precio objetivo"
        elif (bajada is not None and bajada >= regla["bajada_real_minima"]
              and o["precio"] <= tope * regla["margen_bajada_sobre_objetivo"]):
            motivo = f"Bajada real del {bajada:.0%} frente al último mes"
        else:
            continue
        avisos.append({"clave": o["url"], "modelo": o["modelo"], "precio": o["precio"], "tienda": o["tienda"],
                       "nombre": o["nombre"], "url": o["url"], "cupon": "",
                       "reacondicionado": o["reacondicionado"], "motivo": motivo})

    for a in avisos:
        cfg = config["modelos"][a["modelo"]]
        a["objetivo"], a["mejora"] = cfg["objetivo"], round((cfg["rendimiento"] - 1) * 100)
    pendientes = [a for a in avisos if not _ya_avisado(estado, a["clave"], a["precio"], ahora, config)]
    return sorted(pendientes, key=lambda a: a["precio"] / a["objetivo"])


def marcar_avisados(estado, avisos, ahora=None):
    fecha = (ahora or datetime.now(timezone.utc)).isoformat(timespec="minutes")
    for a in avisos:
        estado.setdefault("avisos", {})[a["clave"]] = {"precio": a["precio"], "fecha": fecha}
