"""Monta y envía los correos. Todo con tablas y estilos en línea, que es lo que Gmail respeta."""
import os
import smtplib
import ssl
from datetime import date, timedelta
from email.message import EmailMessage
from html import escape

from . import grafico
from .analisis import euros, pct

TINTA, GRIS, BORDE, PLANO, AZUL = "#191919", "#666666", "#e7e7e7", "#f5f5f5", "#257de0"
FUENTE = "font-family:system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;"
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
# (icono, texto, color de la etiqueta). El color nunca va solo: siempre con texto.
SENALES = {
    "chollo": ("✔", "Compra", "#006c10"),
    "bajada": ("▼", "Bajada real", "#006c10"),
    "cerca": ("●", "Casi", "#8a5a00"),
    "esperar": ("■", "Espera", "#666666"),
    "fuera": ("✕", "Se pasa", "#666666"),
    "sin_stock": ("–", "Sin stock", "#666666"),
}
VEREDICTOS = {"comprar": "#006c10", "mirar": "#8a5a00", "esperar": "#191919", "sin_datos": "#b3261e"}


def dia_corto(iso):
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {MESES[d.month - 1]}"


def enlace(url, texto, estilo=""):
    texto = escape(str(texto))
    if not str(url).startswith("https://"):
        return texto
    return f'<a href="{escape(url, quote=True)}" style="color:{AZUL};{estilo}">{texto}</a>'


def _seccion(titulo, cuerpo, nota=""):
    nota = f'<p style="margin:0 0 12px;font-size:13px;line-height:19px;color:{GRIS}">{nota}</p>' if nota else ""
    return (f'<tr><td style="padding:28px 24px 0"><h2 style="margin:0 0 4px;font-size:18px;line-height:24px;'
            f'color:{TINTA}">{escape(titulo)}</h2>{nota}{cuerpo}</td></tr>')


def _celda(txt, alinea="left", extra=""):
    return (f'<td align="{alinea}" valign="top" style="padding:10px 8px 10px 0;border-bottom:1px solid {BORDE};'
            f'font-size:14px;line-height:19px;color:{TINTA};{extra}">{txt}</td>')


def _cabecera(*cols):
    return "<tr>" + "".join(
        f'<th align="{a}" style="padding:0 8px 6px 0;border-bottom:1px solid #c2c2c2;font-size:12px;'
        f'line-height:16px;font-weight:600;color:{GRIS}">{escape(c)}</th>' for c, a in cols) + "</tr>"


def _tabla(filas):
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{filas}</table>'


def _pequeno(txt):
    return f'<br><span style="font-size:12px;line-height:17px;color:{GRIS}">{txt}</span>'


def _cambio(c, cuando):
    if not c:
        return ""
    valor = "igual" if abs(c["pct"]) < 0.005 else f"{'▼' if c['pct'] < 0 else '▲'} {pct(c['pct'])}"
    return f'<span style="white-space:nowrap">{cuando}: {valor}</span>'


def _cambios(m):
    nombres = {1: "ayer", 7: "7 días", 30: "30 días", 90: "90 días"}
    return " · ".join(filter(None, (_cambio(m["cambios"].get(n), x) for n, x in nombres.items())))


def _cifras(m):
    """Tres datos grandes de la gráfica principal."""
    if not m["mejor"]:
        return ""
    datos = [(euros(m["mejor"]["precio"]), f"{m['modelo']} más barata")]
    mes = m["cambios"].get(30)
    if mes:
        datos.append((f"{'▼' if mes['pct'] < 0 else '▲'} {pct(mes['pct'])}", f"en 30 días ({'+' if mes['euros'] > 0 else '−'}{euros(round(abs(mes['euros'])))})"))
    if m["posicion"]:
        datos.append((pct(m["posicion"]["mas_baratos"]), "de los días del año estuvo más barata"))
    celdas = "".join(
        f'<td width="{100 // len(datos)}%" valign="top" style="padding:12px;background:{PLANO};border-right:8px solid #ffffff">'
        f'<div style="font-size:21px;line-height:27px;font-weight:600;color:{TINTA};white-space:nowrap">{escape(v)}</div>'
        f'<div style="font-size:12px;line-height:17px;color:{GRIS}">{escape(k)}</div></td>' for v, k in datos)
    return f'<tr><td style="padding:20px 16px 0 24px">{_tabla(f"<tr>{celdas}</tr>")}</td></tr>'


def _tabla_modelos(modelos, opiniones):
    filas = _cabecera(("Gráfica", "left"), ("Más barata hoy", "left"), ("Qué hacer", "right"))
    for m in modelos:
        icono, texto, color = SENALES[m["senal"]]
        opinion = opiniones.get(m["modelo"], "")
        borde = "border-bottom:0;padding-bottom:4px;" if opinion else ""
        nombre = (f'<b>{escape(m["modelo"])}</b>'
                  + _pequeno(f'{"~" if m["estimado"] else ""}{m["mejora"]} % más que la tuya · {m["vram"]} GB'))
        if m["mejor"]:
            o = m["mejor"]
            extra = "" if o["vendedor"] == o["tienda"] else f' (vende {escape(o["vendedor"])})'
            if o.get("horas"):
                extra += f" · visto hace {o['horas']} h"
            cambios = _cambios(m)
            precio = (f'<b>{euros(o["precio"])}</b>' + _pequeno(enlace(o["url"], o["tienda"]) + extra)
                      + (_pequeno(cambios) if cambios else ""))
        else:
            precio = f'<span style="color:{GRIS}">Sin stock</span>'
        senal = (f'<b style="color:{color};white-space:nowrap">{icono} {texto}</b>'
                 + _pequeno(f'<span style="white-space:nowrap">objetivo {euros(m["objetivo"])}</span>'))
        filas += "<tr>" + _celda(nombre, extra=f"width:34%;{borde}") + _celda(precio, extra=borde) + _celda(senal, "right", borde) + "</tr>"
        if opinion:
            filas += (f'<tr><td colspan="3" style="padding:0 0 10px;border-bottom:1px solid {BORDE};font-size:13px;'
                      f'line-height:19px;color:{TINTA}">{escape(opinion)}</td></tr>')
    return _tabla(filas)


def _novedades(n):
    def lista(filas, flecha):
        return "".join(
            f'<li style="margin:0 0 6px">{flecha} {pct(f["pct"])} · <b>{escape(f["modelo"])}</b> en {enlace(f["url"], f["tienda"])}: '
            f'de {euros(f["antes"])} a <b>{euros(f["ahora"])}</b></li>' for f in filas)
    if not n["comparables"]:
        texto = "Hoy es el primer día con todas estas tiendas. Desde mañana verás aquí qué gráficas han bajado o subido."
    elif not n["bajan"] and not n["suben"]:
        texto = f"Nada importante: comparo {n['comparables']} gráficas una a una y las más baratas siguen igual."
    else:
        return (f'<ul style="margin:0;padding:0;list-style:none;font-size:14px;line-height:20px;color:{TINTA}">'
                f'{lista(n["bajan"], "▼")}{lista(n["suben"], "▲")}</ul>')
    return f'<p style="margin:0;font-size:14px;line-height:20px;color:{GRIS}">{texto}</p>'


def _corto(texto, largo=62):
    return texto if len(texto) <= largo else texto[:largo].rsplit(" ", 1)[0] + "…"


def _donde_comprar(modelos):
    """Las 5 tiendas más baratas de las tres gráficas que más cerca están de tu objetivo."""
    elegidas = sorted((m for m in modelos if m["mejor"] and m["en_presupuesto"]), key=lambda m: m["sobre_objetivo"])[:3]
    filas = ""
    for m in sorted(elegidas, key=lambda m: -m["mejora"]):
        filas += (f'<tr><td colspan="2" style="padding:12px 0 4px;font-size:14px;line-height:19px;color:{TINTA}">'
                  f'<b>{escape(m["modelo"])}</b> <span style="color:{GRIS}">· {len(m["por_tienda"])} tiendas con stock</span></td></tr>')
        for o in m["por_tienda"][:5]:
            envio = _pequeno(f'+ {euros(o["envio"])} de envío') if o.get("envio") else ""
            filas += ("<tr>" + _celda(enlace(o["url"], o["tienda"]) + _pequeno(escape(_corto(o["nombre"]))), extra="padding-top:6px;padding-bottom:6px;")
                      + _celda(f'<b style="white-space:nowrap">{euros(o["precio"])}</b>{envio}', "right", "padding-top:6px;padding-bottom:6px;") + "</tr>")
    return _tabla(filas) if filas else ""


def _frente_al_anio(modelos):
    con = [m for m in modelos if m["posicion"]]
    if not con:
        return ""
    filas = _cabecera(("Hoy", "left"), ("Lo normal", "right"), ("Mínimo", "right"), ("En tu objetivo", "right"))
    for m in con:
        p = m["posicion"]
        dif = m["mejor"]["precio"] / p["normal"] - 1
        ultima = (f'<span style="white-space:nowrap">{dia_corto(p["ultima_en_objetivo"])}</span>' + _pequeno("última vez")
                  if p["ultima_en_objetivo"] else "Nunca")
        filas += ("<tr>" + _celda(f'<b>{escape(m["modelo"])}</b>' + _pequeno(euros(m["mejor"]["precio"])))
                  + _celda(euros(round(p["normal"])) + _pequeno(f"hoy {pct(dif)} más {'cara' if dif > 0 else 'barata'}"), "right")
                  + _celda(euros(p["minimo"]) + _pequeno(dia_corto(p["fecha_minimo"])), "right") + _celda(ultima, "right") + "</tr>")
    return _tabla(filas)


def _barras_valor(modelos):
    """Euros por cada 1 % de mejora: cuanto más corta la barra, más renta."""
    vivos = sorted((m for m in modelos if m["mejor"]), key=lambda m: m["euros_por_punto"])
    if not vivos:
        return ""
    mayor = vivos[-1]["euros_por_punto"]
    filas = ""
    for m in vivos:
        ancho = max(2, round(m["euros_por_punto"] / mayor * 100))
        color, nota = (AZUL, "") if m["en_presupuesto"] else ("#b5b5b5", _pequeno("se pasa de tu tope"))
        filas += (
            f'<tr><td width="150" style="padding:5px 8px 5px 0;font-size:13px;line-height:18px;color:{TINTA};'
            f'white-space:nowrap">{escape(m["modelo"])}{nota}</td><td style="padding:5px 0">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td><div style="width:{ancho}%;height:16px;background:{color};border-radius:0 4px 4px 0;'
            f'font-size:0;line-height:0">&nbsp;</div></td><td width="70" align="right" style="font-size:13px;'
            f'line-height:16px;color:{TINTA};white-space:nowrap">{euros(m["euros_por_punto"], 2)}</td></tr></table></td></tr>')
    return _tabla(filas)


def _columnas_chollos(modelo, chollos, hoy):
    """Mejor chollo de cada mes, últimos 12 meses."""
    y, mes = int(hoy[:4]), int(hoy[5:7])
    claves = []
    for _ in range(12):
        claves.append(f"{y}-{mes:02d}")
        y, mes = (y, mes - 1) if mes > 1 else (y - 1, 12)
    claves.reverse()
    mejor = {}
    for c in chollos:
        k = c["fecha"][:7]
        if c["modelo"] == modelo and not c["reacondicionado"] and k in claves:
            mejor[k] = min(c["precio"], mejor.get(k, float("inf")))
    if len(mejor) < 2:
        return ""
    mayor = max(mejor.values())
    barras = pies = ""
    for k in claves:
        v = mejor.get(k)
        cuerpo = "" if v is None else (
            f'<div style="font-size:11px;line-height:15px;color:{TINTA}">{v:.0f}</div>'
            f'<div style="width:24px;height:{round(v / mayor * 110)}px;margin:0 auto;background:{AZUL};'
            f'border-radius:4px 4px 0 0;font-size:0;line-height:0">&nbsp;</div>')
        barras += f'<td align="center" valign="bottom" height="128" style="border-bottom:1px solid #c2c2c2">{cuerpo}</td>'
        pies += (f'<td align="center" style="padding-top:5px;font-size:11px;line-height:15px;color:{GRIS}">'
                 f'{MESES[int(k[5:]) - 1]}</td>')
    return _tabla(f"<tr>{barras}</tr><tr>{pies}</tr>")


def _tendencia(m, hoy, cid):
    """Línea con el precio más barato de cada día, último año. Devuelve (html, png) o (html, None)."""
    ini = date.fromisoformat(hoy) - timedelta(days=365)
    dias = [(d, p) for d, p in m["dias"].items() if d >= ini.isoformat()]
    hace90 = (date.fromisoformat(hoy) - timedelta(days=90)).isoformat()
    if len(dias) < 3 or (len(dias) > 90 and sum(d >= hace90 for d, _ in dias) < 45):
        return "", None  # sin datos recientes, la línea no dice hacia dónde va el precio
    largo = 365
    if (date.fromisoformat(dias[0][0]) - ini).days > 60:  # poco histórico: el eje empieza donde empiezan los datos
        ini = date.fromisoformat(dias[0][0])
        largo = max(1, (date.fromisoformat(hoy) - ini).days)
    puntos = [((date.fromisoformat(d) - ini).days / largo, p) for d, p in dias]
    png, abajo, arriba = grafico.linea(puntos, m["objetivo"], alto=240, hueco=10 / largo)
    bajo = min(dias, key=lambda x: x[1])
    resumen = (f"Hoy {euros(dias[-1][1])}. Mínimo: {euros(bajo[1])} el {dia_corto(bajo[0])}. "
               f"Línea discontinua: tu objetivo, {euros(m['objetivo'])}.")
    if any(b[0] - a[0] > 10 / largo for a, b in zip(puntos, puntos[1:])):
        resumen += " Los huecos son días sin datos fiables."
    eje = f"font-size:11px;line-height:14px;color:{GRIS};white-space:nowrap"
    if largo == 365:  # doce columnas iguales: cada una lleva el mes que cae en su centro
        meses = [MESES[(ini + timedelta(days=round((i + 0.5) * largo / 12))).month - 1] for i in range(12)]
        pie = "".join(f'<td width="8%" align="center" style="{eje};padding-top:4px">{x}</td>' for x in meses)
    else:
        pie = (f'<td style="{eje};padding-top:4px">{dia_corto(ini.isoformat())}</td>'
               f'<td align="right" style="{eje};padding-top:4px">{dia_corto(hoy)}</td>')
    n = pie.count("<td")
    cuerpo = _tabla(
        f'<tr><td colspan="{n}" style="padding-top:10px;font-size:14px;line-height:19px;color:{TINTA}"><b>{escape(m["modelo"])}</b></td></tr>'
        f'<tr><td colspan="{n}" style="{eje}">{euros(arriba)}</td></tr>'
        f'<tr><td colspan="{n}"><img src="cid:{cid}" width="592" style="display:block;width:100%;height:auto" '
        f'alt="{escape(resumen)}"></td></tr>'
        f'<tr><td colspan="{n}" style="{eje};border-bottom:1px solid #c2c2c2;padding-bottom:4px">{euros(abajo)}</td></tr>'
        f'<tr>{pie}</tr>')
    return cuerpo + f'<p style="margin:6px 0 14px;font-size:13px;line-height:19px;color:{GRIS}">{resumen}</p>', png


def _chollos(filas):
    paises = {"DE": " (Alemania)", "FR": " (Francia)"}
    salida = ""
    for c in filas:
        estado = "Caducado" if c["caducado"] else "Activo al leerlo"
        reac = " · reacondicionada" if c["reacondicionado"] else ""
        salida += ("<tr>" + _celda(enlace(c["url"], c["modelo"]) + _pequeno(escape(_corto(c["titulo"]))))
                   + _celda(f'{escape(c["comercio"])}{paises.get(c.get("pais"), "")}' + _pequeno(f'{dia_corto(c["fecha"])} · {estado}{reac}'))
                   + _celda(f'<b style="white-space:nowrap">{euros(c["precio"])}</b>', "right") + "</tr>")
    return _tabla(salida) if salida else ""


def _analisis_claude(a):
    """Texto que deja la tarea de Claude en datos/analisis.json. Se trata como texto, nunca como HTML."""
    parrafos = "".join(f'<p style="margin:0 0 10px;font-size:15px;line-height:22px;color:{TINTA}">{escape(str(p))}</p>'
                       for p in a.get("parrafos", [])[:6])
    noticias = "".join(
        f'<li style="margin:0 0 8px;font-size:14px;line-height:20px;color:{TINTA}">'
        f'{enlace(n.get("url", ""), n.get("titulo", ""))}<br><span style="color:{GRIS}">{escape(str(n.get("resumen", "")))}</span></li>'
        for n in a.get("noticias", [])[:6] if isinstance(n, dict))
    return parrafos, f'<ul style="margin:0;padding:0 0 0 18px">{noticias}</ul>' if noticias else ""


def _titulares(noticias):
    """Para los días sin análisis de Claude: los titulares tal cual, primero los que están en español."""
    idiomas = {"en": " · en inglés", "de": " · en alemán"}
    filas = sorted(noticias, key=lambda n: n["idioma"] != "es")[:5]
    lista = "".join(
        f'<li style="margin:0 0 8px;font-size:14px;line-height:20px;color:{TINTA}">{enlace(n["url"], n["titulo"])}'
        + _pequeno(f'{escape(n["medio"])} · {dia_corto(n["fecha"])}{idiomas.get(n["idioma"], "")}') + "</li>" for n in filas)
    return f'<ul style="margin:0;padding:0 0 0 18px">{lista}</ul>' if lista else ""


def _marco(titulo, filas, pie):
    return (f'<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width"><meta name="color-scheme" content="light"><title>{escape(titulo)}</title></head>'
            f'<body style="margin:0;padding:0;background:{PLANO};{FUENTE}">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{PLANO}">'
            f'<tr><td align="center" style="padding:16px 8px"><table role="presentation" width="100%" cellpadding="0" '
            f'cellspacing="0" border="0" bgcolor="#ffffff" style="max-width:640px;background:#ffffff;border-radius:8px">'
            f'{filas}<tr><td style="padding:28px 24px 24px;font-size:12px;line-height:18px;color:{GRIS}">{pie}</td></tr>'
            f'</table></td></tr></table></body></html>')


def _fuentes(informe):
    partes = []
    for n, i in informe.items():
        if i["ofertas"]:
            que = f'{i["con_stock"]} con stock' if "con_stock" in i else f'{i["ofertas"]} chollos'
            tiendas = f' (de {", ".join(i["tiendas"])})' if i.get("tiendas") else ""
            fallo = f', {len(i["errores"])} páginas con error' if i["errores"] else ""
            partes.append(f"{escape(n)}: {que}{escape(tiendas)}{fallo}")
        elif i.get("via"):
            partes.append(f'{escape(n)}: no me ha dejado leer, uso los precios que da {escape(i["via"])}')
        else:
            partes.append(f"{escape(n)}: <b>no me ha dejado leer precios</b>"
                          + (f", uso los de hace {i['horas']} h" if i.get("horas") else ""))
    return " · ".join(partes)


def correo_diario(res, config, chollos, informe, analisis=None, titulares=()):
    """Devuelve (asunto, texto, html, imágenes)."""
    hoy, v, modelos = res["fecha"], res["veredicto"], res["modelos"]
    principal = modelos[0]
    analisis = analisis if analisis and analisis.get("fecha") == hoy else None
    tiendas = {o["tienda"] for m in modelos for o in m["por_tienda"]}
    motivos = "".join(f'<li style="margin:0 0 6px">{escape(m)}</li>' for m in v["motivos"])
    filas = (f'<tr><td style="padding:24px 24px 0"><p style="margin:0 0 6px;font-size:13px;line-height:18px;color:{GRIS}">'
             f'{dia_corto(hoy)} · {len(tiendas)} tiendas con stock · Tu gráfica: {escape(config["grafica_actual"])}</p>'
             f'<h1 style="margin:0 0 12px;font-size:26px;line-height:32px;color:{VEREDICTOS[v["tipo"]]}">{escape(v["titular"])}</h1>'
             f'<ul style="margin:0;padding:0 0 0 18px;font-size:15px;line-height:22px;color:{TINTA}">{motivos}</ul></td></tr>')
    filas += _cifras(principal)
    noticias = ""
    if analisis:
        parrafos, noticias = _analisis_claude(analisis)
        if parrafos:
            filas += _seccion("Análisis de hoy", parrafos)
    filas += _seccion("Qué ha cambiado desde ayer", _novedades(res["novedades"]),
                      "Comparo la misma gráfica en la misma tienda.")
    filas += _seccion("Precios de hoy", _tabla_modelos(modelos, (analisis or {}).get("modelos", {})),
                      f"Solo nuevas y con stock. «Se pasa» son las que llegan a {euros(config['tope'])} o más. "
                      "Los porcentajes comparan solo tiendas que he podido leer las dos veces, o el histórico de España.")
    donde = _donde_comprar(modelos)
    if donde:
        filas += _seccion("Dónde comprarla", donde, "Las cinco tiendas más baratas de las tres gráficas más cercanas a tu objetivo.")

    anio = _frente_al_anio(modelos)
    if anio:
        filas += _seccion("¿Está cara o barata?", anio, "El precio de hoy frente al último año. «Lo normal» es el precio de un día cualquiera (la mediana).")
    imagenes, graficos = {}, ""
    for i, m in enumerate([m for m in modelos if m["mejor"] and (m is principal or (m["en_presupuesto"] and m["posicion"]))][:3]):
        cuerpo, png = _tendencia(m, hoy, f"tendencia{i}")
        if png:
            graficos += cuerpo
            imagenes[f"tendencia{i}"] = png
    if graficos:
        filas += _seccion("Tendencia", graficos, "La más barata de cada día en España.")

    reventa = config.get("valor_reventa_actual")
    nota = "Euros por cada 1 % de mejora frente a tu gráfica. Barra más corta, más renta."
    if reventa:
        nota += f" Ya resta los {euros(reventa)} que sacarías por la tuya."
    filas += _seccion("Cuál renta más", _barras_valor(modelos), nota)

    ultimos = _chollos(res["chollos"])
    if ultimos:
        filas += _seccion("Chollos de las dos últimas semanas", ultimos,
                          "Publicados en Chollometro, Mydealz y Dealabs. En los de fuera, comprueba que envían a España.")
    columnas = _columnas_chollos(principal["modelo"], [c for c in chollos if c.get("pais", "ES") == "ES"], hoy)
    if columnas:
        filas += _seccion(f"Mejor chollo de cada mes: {principal['modelo']}", columnas,
                          "Euros, según Chollometro. Los meses vacíos no tienen ninguno registrado.")
    hist = _cabecera(("Gráfica", "left"), ("Últimos 60 días", "left"), ("Último año", "left"))
    for m in modelos:
        def celda(c):
            return "–" if not c else (f'{enlace(c["url"], euros(c["precio"]))}'
                                      + _pequeno(f'{dia_corto(c["fecha"])} · {escape(c["comercio"])}'))
        hist += "<tr>" + _celda(f'<b>{escape(m["modelo"])}</b>') + _celda(celda(m["chollo_60d"])) + _celda(celda(m["chollo_anio"])) + "</tr>"
    filas += _seccion("Los mejores chollos que ha habido", _tabla(hist), "Sirven para saber qué precio es bueno de verdad.")

    noticias = noticias or _titulares(titulares)
    if noticias:
        filas += _seccion("Noticias del mercado", noticias)

    pie = ("<b>Fuentes de hoy.</b> " + _fuentes(informe)
           + "<br><br>Histórico de España: " + enlace("https://gpupricehistory.com/es", "GPU Price History")
           + " (" + enlace("https://creativecommons.org/licenses/by-nc/4.0/", "CC BY-NC 4.0") + "), sin los datos que parecen erróneos. "
             "El rendimiento es aproximado, a 1440p; «~» marca los que son estimación. "
             "Comprueba precio, stock y vendedor en la tienda antes de comprar.")
    asunto = f"Gráficas {dia_corto(hoy)}: {v['titular']}"
    texto = "\n".join([v["titular"], ""] + ["- " + m for m in v["motivos"]] + [""] + [
        f"{m['modelo']}: {euros(m['mejor']['precio'])} en {m['mejor']['tienda']} (objetivo {euros(m['objetivo'])}) {m['mejor']['url']}"
        if m["mejor"] else f"{m['modelo']}: sin stock" for m in modelos])
    cuerpo = _marco(asunto, filas, pie).replace(" €", "&nbsp;€")  # que el símbolo no salte de línea
    return asunto, texto, cuerpo, imagenes


def correo_aviso(avisos):
    a = avisos[0]
    asunto = f"¡Chollo! {a['modelo']} a {euros(a['precio'])} en {a['tienda']}"
    if len(avisos) > 1:
        asunto += f" (y {len(avisos) - 1} más)"
    filas, texto = "", []
    for a in avisos:
        extra = "Reacondicionada. " if a["reacondicionado"] else ""
        cupon = (f'<p style="margin:0 0 12px;font-size:14px;line-height:20px;color:{TINTA}">Cupón o nota: '
                 f'<b>{escape(a["cupon"])}</b></p>') if a["cupon"] else ""
        boton = (f'<a href="{escape(a["url"], quote=True)}" style="display:inline-block;padding:11px 20px;background:{AZUL};'
                 f'border-radius:6px;color:#ffffff;font-size:15px;font-weight:600;text-decoration:none">Ver oferta</a>'
                 if a["url"].startswith("https://") else "")
        filas += (f'<tr><td style="padding:24px 24px 0"><h1 style="margin:0 0 2px;font-size:28px;line-height:34px;color:{TINTA}">'
                  f'{escape(a["modelo"])} a {euros(a["precio"])}</h1><p style="margin:0 0 12px;font-size:14px;line-height:20px;'
                  f'color:{GRIS}">{escape(a["tienda"])} · {escape(a["nombre"])}</p><p style="margin:0 0 12px;font-size:15px;'
                  f'line-height:22px;color:{TINTA}">{extra}{escape(a["motivo"])} Tu objetivo: {euros(a["objetivo"])}. '
                  f'Rinde alrededor de un {a["mejora"]} % más que la tuya.</p>{cupon}{boton}</td></tr>')
        texto.append(f"{a['modelo']} a {euros(a['precio'])} en {a['tienda']}. {extra}{a['motivo']}\n{a['nombre']}\n{a['url']}\n"
                     + (f"Cupón o nota: {a['cupon']}\n" if a["cupon"] else ""))
    pie = "Estos precios suelen durar poco: comprueba el precio final y el vendedor antes de pagar."
    return asunto, "\n".join(texto) + "\n" + pie, _marco(asunto, filas, pie), {}


def hay_credenciales():
    return bool(os.environ.get("GMAIL_USUARIO") and os.environ.get("GMAIL_CLAVE"))


def enviar(asunto, texto, html, imagenes):
    usuario = os.environ["GMAIL_USUARIO"].strip()
    clave = os.environ["GMAIL_CLAVE"].replace(" ", "").strip()
    m = EmailMessage()
    m["Subject"] = " ".join(asunto.split())
    m["From"] = f"Avisos de gráficas <{usuario}>"
    m["To"] = (os.environ.get("DESTINO") or usuario).strip()
    m.set_content(texto)
    m.add_alternative(html, subtype="html")
    for cid, png in imagenes.items():
        m.get_payload()[1].add_related(png, "image", "png", cid=f"<{cid}>")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30) as s:
        s.login(usuario, clave)
        s.send_message(m)
