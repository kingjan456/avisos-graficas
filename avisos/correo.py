"""Monta y envía los correos. Todo con tablas y estilos en línea, que es lo que Gmail respeta.

Los textos llegan escritos de redactor.py. Aquí solo se maquetan, siempre escapados: nunca como HTML.
"""
import os
import smtplib
import ssl
from collections import Counter
from datetime import date, timedelta
from email.message import EmailMessage
from html import escape

from . import grafico
from .analisis import euros, pct, total
from .redactor import MESES, dia_corto, diferencia, vida_de_los_chollos

TINTA, GRIS, BORDE, PLANO, AZUL = "#191919", "#666666", "#e7e7e7", "#f5f5f5", "#257de0"
FUENTE = "font-family:system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;"
COLORES = {"comprar": "#006c10", "mirar": "#8a5a00", "esperar": "#191919", "tranquilo": "#191919", "sin_datos": "#b3261e"}


def enlace(url, texto, estilo=""):
    texto = escape(str(texto))
    if not str(url).startswith("https://"):
        return texto
    return f'<a href="{escape(url, quote=True)}" style="color:{AZUL};{estilo}">{texto}</a>'


def _seccion(titulo, cuerpo, nota=""):
    nota = f'<p style="margin:0 0 12px;font-size:13px;line-height:19px;color:{GRIS}">{nota}</p>' if nota else ""
    return (f'<tr><td style="padding:28px 24px 0"><h2 style="margin:0 0 6px;font-size:18px;line-height:24px;'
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


def _parrafo(txt, color=TINTA, abajo=8):
    return f'<p style="margin:0 0 {abajo}px;font-size:15px;line-height:22px;color:{color}">{txt}</p>'


def _corto(texto, largo=62):
    return texto if len(texto) <= largo else texto[:largo].rsplit(" ", 1)[0] + "…"


# --- Lo de cada día ---------------------------------------------------------------------------

def _cambios(t):
    if not t["cambios"]:
        nada = (f"Nada importante. Comparo {t['comparables']} gráficas una a una y las más baratas siguen igual."
                if t["comparables"] else "Nada importante: las más baratas siguen igual.")
        return f'<p style="margin:0;font-size:14px;line-height:20px;color:{GRIS}">{nada}</p>'
    lineas = "".join(
        f'<tr><td width="22" valign="top" style="padding:4px 0;font-size:14px;line-height:20px;color:{TINTA}">{c["icono"]}</td>'
        f'<td style="padding:4px 0;font-size:14px;line-height:20px;color:{TINTA}"><b>{escape(c["modelo"])}</b>: {escape(c["antes"])}'
        f'{" " + enlace(c["url"], c["tienda"]) if c["tienda"] else ""}.<span style="color:{GRIS}">{escape(c["despues"])}</span></td></tr>' for c in t["cambios"])
    return _tabla(lineas)


def _variacion(m, movs):
    v = movs.get(m["modelo"])
    return "igual" if not v or abs(v["dif"]) < 1 else diferencia(v["dif"])


def _envio(oferta):
    if oferta.get("envio"):
        return "envío incluido"
    return "más envío" if oferta["tienda"] == "Ibertrónica" else ""  # no lo enseña hasta el momento de pagar


def _precios(res, movs, tope):
    filas = _cabecera(("Gráfica", "left"), ("Más barata", "left"), ("Yo la compraría a", "right"))
    for m in res["protagonistas"]:
        nombre = f'<b>{escape(m["modelo"])}</b>' + _pequeno(f'{"~" if m["estimado"] else ""}{m["mejora"]} % más que la tuya · {m["vram"]} GB')
        if m["mejor"]:
            o = m["mejor"]
            extra = (f" · {_envio(o)}" if _envio(o) else "") + (f" · visto hace {o['horas']} h" if o.get("horas") else "")
            precio = (f'<b>{euros(m["precio"])}</b> <span style="color:{GRIS};white-space:nowrap">({_variacion(m, movs)})</span>'
                      + _pequeno(enlace(o["url"], o["tienda"]) + extra))
        else:
            precio = f'<span style="color:{GRIS}">Sin stock</span>'
        filas += "<tr>" + _celda(nombre) + _celda(precio) + _celda(
            f'<b style="white-space:nowrap">{euros(m["limite"])}</b>'
            + (_pequeno(f'<span style="white-space:nowrap">tu objetivo: {euros(m["objetivo"])}</span>') if m["limite"] != m["objetivo"]
               else _pequeno("tu objetivo")), "right") + "</tr>"
    resto = [m for m in res["modelos"] if m not in res["protagonistas"]]
    def frase(lista):
        return ", ".join(f'{escape(m["modelo"])} {enlace(m["mejor"]["url"], euros(m["precio"]))} ({_variacion(m, movs)})' for m in lista)
    dentro, fuera = [m for m in resto if m["en_presupuesto"]], [m for m in resto if m["mejor"] and not m["en_presupuesto"]]
    notas = [f"<b>Rinden menos por euro:</b> {frase(dentro)}." if dentro else "",
             f"<b>Llegan a {euros(tope)} o más:</b> {frase(fuera)}." if fuera else ""]
    return _tabla(filas) + "".join(f'<p style="margin:10px 0 0;font-size:13px;line-height:19px;color:{GRIS}">{n}</p>' for n in notas if n)


def _noticias(filas):
    idiomas = {"en": " · en inglés", "de": " · en alemán"}
    lista = "".join(
        f'<li style="margin:0 0 8px;font-size:14px;line-height:20px;color:{TINTA}">{enlace(n["url"], n["titulo"])}'
        + _pequeno(f'{escape(n["medio"])} · {dia_corto(n["fecha"])}{idiomas.get(n["idioma"], "")}') + "</li>" for n in filas)
    return f'<ul style="margin:0;padding:0 0 0 18px">{lista}</ul>'


# --- Temas: uno distinto cada día de la semana. Devuelven (nota, html, imágenes) ----------------

def _tema_tiendas(d):
    """Las cinco tiendas más baratas de las tres gráficas con más sentido, y cuál suele ganar."""
    filas = ""
    for m in d["res"]["protagonistas"]:
        if not m["mejor"]:
            continue
        por_dia = {}
        for f in d["precios"]:
            if f["modelo"] == m["modelo"] and f["fecha"] >= d["hace30"] and f["precio"] < por_dia.get(f["fecha"], (float("inf"),))[0]:
                por_dia[f["fecha"]] = (f["precio"], f["tienda"])
        gana = Counter(t for _, t in por_dia.values()).most_common(1)
        nota = f"la más barata casi siempre: {gana[0][0]}, {gana[0][1]} de {len(por_dia)} días" if gana and len(por_dia) >= 5 else f"{len(m['por_tienda'])} tiendas con stock"
        filas += (f'<tr><td colspan="2" style="padding:12px 0 4px;font-size:14px;line-height:19px;color:{TINTA}">'
                  f'<b>{escape(m["modelo"])}</b> <span style="color:{GRIS}">· {escape(nota)}</span></td></tr>')
        for o in m["por_tienda"][:5]:
            envio = _pequeno(_envio(o)) if _envio(o) else ""
            estilo = "padding-top:6px;padding-bottom:6px;"
            filas += ("<tr>" + _celda(enlace(o["url"], o["tienda"]) + _pequeno(escape(_corto(o["nombre"]))), extra=estilo)
                      + _celda(f'<b style="white-space:nowrap">{euros(total(o))}</b>{envio}', "right", estilo) + "</tr>")
    return "Las cinco tiendas más baratas hoy.", _tabla(filas) if filas else "", {}


def _tema_renta(d):
    """Euros por cada 1 % de mejora: cuanto más corta la barra, más renta."""
    vivos = sorted((m for m in d["res"]["modelos"] if m["mejor"]), key=lambda m: m["euros_por_punto"])
    filas = ""
    for m in vivos:
        ancho = max(2, round(m["euros_por_punto"] / vivos[-1]["euros_por_punto"] * 100))
        color, nota = (AZUL, "") if m["en_presupuesto"] else ("#b5b5b5", _pequeno("se pasa de tu tope"))
        filas += (
            f'<tr><td width="150" style="padding:5px 8px 5px 0;font-size:13px;line-height:18px;color:{TINTA};'
            f'white-space:nowrap">{escape(m["modelo"])}{nota}</td><td style="padding:5px 0">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td><div style="width:{ancho}%;height:16px;background:{color};border-radius:0 4px 4px 0;'
            f'font-size:0;line-height:0">&nbsp;</div></td><td width="70" align="right" style="font-size:13px;'
            f'line-height:16px;color:{TINTA};white-space:nowrap">{euros(m["euros_por_punto"], 2)}</td></tr></table></td></tr>')
    nota = "Euros por cada 1 % de mejora frente a tu gráfica. Barra más corta, más renta."
    if d["config"].get("valor_reventa_actual"):
        nota += f" Ya resta los {euros(d['config']['valor_reventa_actual'])} que sacarías por la tuya."
    return nota, _tabla(filas) if filas else "", {}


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
        if c["modelo"] == modelo and c.get("pais", "ES") == "ES" and not c["reacondicionado"] and k in claves:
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
        pies += f'<td align="center" style="padding-top:5px;font-size:11px;line-height:15px;color:{GRIS}">{MESES[int(k[5:]) - 1]}</td>'
    return (f'<p style="margin:14px 0 4px;font-size:14px;line-height:19px;color:{TINTA}"><b>{escape(modelo)}: el mejor chollo de cada mes</b></p>'
            + _tabla(f"<tr>{barras}</tr><tr>{pies}</tr>")
            + f'<p style="margin:6px 0 0;font-size:12px;line-height:17px;color:{GRIS}">Euros, según Chollometro. Los meses vacíos no tienen ninguno.</p>')


def _tema_vida(d):
    frases = vida_de_los_chollos(d["chollos"], d["res"]["fecha"], d["config"])
    return "", "".join(_parrafo(escape(f)) for f in frases) + _columnas_chollos(d["res"]["modelos"][0]["modelo"], d["chollos"], d["res"]["fecha"]), {}


def _tema_anio(d):
    con = [m for m in d["res"]["modelos"] if m["posicion"]]
    if not con:
        return "", "", {}
    filas = _cabecera(("Hoy", "left"), ("Lo normal", "right"), ("Mínimo", "right"), ("En tu objetivo", "right"))
    for m in con:
        p = m["posicion"]
        dif = m["precio"] / p["normal"] - 1
        ultima = (f'<span style="white-space:nowrap">{dia_corto(p["ultima_en_objetivo"])}</span>' + _pequeno("última vez")
                  if p["ultima_en_objetivo"] else "Nunca")
        filas += ("<tr>" + _celda(f'<b style="white-space:nowrap">{escape(m["modelo"])}</b>' + _pequeno(euros(m["precio"])))
                  + _celda(euros(round(p["normal"])) + _pequeno(f"hoy {pct(dif)} más {'cara' if dif > 0 else 'barata'}"), "right")
                  + _celda(euros(p["minimo"]) + _pequeno(dia_corto(p["fecha_minimo"])), "right") + _celda(ultima, "right") + "</tr>")
    return "El precio de hoy frente al último año. «Lo normal» es el precio de un día cualquiera (la mediana).", _tabla(filas), {}


def _tema_mejores(d):
    def celda(c):
        return "–" if not c else f'{enlace(c["url"], euros(c["precio"]))}' + _pequeno(f'{dia_corto(c["fecha"])} · {escape(c["comercio"])}')
    filas = _cabecera(("Gráfica", "left"), ("Últimos 60 días", "left"), ("Último año", "left"))
    con = [m for m in d["res"]["modelos"] if m["chollo_anio"]]
    for m in con:
        filas += "<tr>" + _celda(f'<b>{escape(m["modelo"])}</b>') + _celda(celda(m["chollo_60d"])) + _celda(celda(m["chollo_anio"])) + "</tr>"
    return "Sirven para saber qué precio es bueno de verdad.", _tabla(filas) if con else "", {}


def _linea(m, hoy, cid):
    """Línea con el precio más barato de cada día, último año. Devuelve (html, png) o ("", None)."""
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
    plazos = [f"{'+' if c['pct'] > 0 else '−'}{pct(c['pct'])} en {n} días" for n, c in m["cambios"].items() if c]
    if plazos:
        resumen += f" Cambio: {', '.join(plazos)}."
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


def _tema_tendencia(d):
    html, imagenes = "", {}
    for i, m in enumerate(x for x in d["res"]["protagonistas"] if x["mejor"]):
        cuerpo, png = _linea(m, d["res"]["fecha"], f"tendencia{i}")
        if png:
            html += cuerpo
            imagenes[f"tendencia{i}"] = png
    return "La más barata de cada día en España.", html, imagenes


def _tema_semana(d):
    filas = d["textos"]["semana"]
    if not filas:
        return "", "", {}
    t = _cabecera(("Gráfica", "left"), ("Hoy", "right"), ("Lo más bajo", "right"))
    for f in filas:
        dif = f["ahora"] - f["antes"]
        t += ("<tr>" + _celda(f'<b>{escape(f["modelo"])}</b>')
              + _celda(f'<b>{euros(f["ahora"])}</b>' + _pequeno("igual" if abs(dif) < 1 else f"{diferencia(dif)} en la semana"), "right")
              + _celda(euros(f["bajo"]["precio"]) + _pequeno(f'{dia_corto(f["bajo"]["cuando"].date())} · {escape(f["bajo"]["tienda"])}'), "right") + "</tr>")
    return "Cómo ha ido la semana, con el precio más bajo que vi en cada una.", _tabla(t), {}


_TEMAS = {"Dónde comprar": _tema_tiendas, "Cuál renta más": _tema_renta, "Cómo son los chollos": _tema_vida,
          "¿Está cara o barata?": _tema_anio, "Los mejores chollos del año": _tema_mejores, "Tendencia": _tema_tendencia,
          "Resumen de la semana": _tema_semana}


# --- Montaje ---------------------------------------------------------------------------------

def _marco(titulo, filas, pie):
    return (f'<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width"><meta name="color-scheme" content="light"><title>{escape(titulo)}</title></head>'
            f'<body style="margin:0;padding:0;background:{PLANO};{FUENTE}">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{PLANO}">'
            f'<tr><td align="center" style="padding:16px 8px"><table role="presentation" width="100%" cellpadding="0" '
            f'cellspacing="0" border="0" bgcolor="#ffffff" style="max-width:640px;background:#ffffff;border-radius:8px">'
            f'{filas}<tr><td style="padding:28px 24px 24px;font-size:12px;line-height:18px;color:{GRIS}">{pie}</td></tr>'
            f'</table></td></tr></table></body></html>').replace(" €", "&nbsp;€")  # que el símbolo no salte de línea


def _fuentes(informe):
    """Las que han ido bien, en una línea. De las que fallan se dice qué se ha hecho."""
    bien = [n for n, i in informe.items() if i["ofertas"]]
    partes = [f"He leído {escape(', '.join(bien))}."] if bien else []
    for n, i in informe.items():
        if i["ofertas"]:
            if i["errores"]:
                partes.append(f"{escape(n)}: {len(i['errores'])} páginas con error.")
        elif not i["errores"]:
            partes.append(f"{escape(n)}: leída, hoy no tiene ninguna oferta que sirva.")
        elif i.get("via"):
            partes.append(f'{escape(n)}: no he podido leerla, uso los precios que da {escape(i["via"])}.')
        else:
            partes.append(f"{escape(n)}: <b>no he podido leer sus precios</b>" + (f", uso los de hace {i['horas']} h." if i.get("horas") else "."))
    return " ".join(partes)


def correo_diario(res, textos, config, precios, chollos, informe, noticias=()):
    """Devuelve (asunto, texto, html, imágenes)."""
    t = textos
    tiendas = {o["tienda"] for m in res["modelos"] for o in m["por_tienda"]}
    filas = (f'<tr><td style="padding:24px 24px 0"><p style="margin:0 0 6px;font-size:13px;line-height:18px;color:{GRIS}">'
             f'{dia_corto(res["fecha"])} · {len(tiendas)} tiendas con stock</p>'
             f'<h1 style="margin:0 0 12px;font-size:26px;line-height:32px;color:{COLORES[t["tipo"]]}">{escape(t["titular"])}</h1>'
             + "".join(_parrafo(escape(f)) for f in t["consejo"]) + "</td></tr>")
    if t["calendario"]:
        filas += (f'<tr><td style="padding:8px 24px 0"><div style="padding:12px 14px;background:{PLANO};border-radius:6px;font-size:14px;'
                  f'line-height:20px;color:{TINTA}">{escape(t["calendario"])}</div></td></tr>')
    filas += _seccion("Desde el último correo", _cambios(t), f"El anterior salió {escape(t['desde'])}.")
    filas += _seccion("Precios de hoy", _precios(res, t["movimientos"], config["tope"]),
                      escape(t["lectura"]) + " Nuevas y con stock. Entre paréntesis, lo que cambia desde el último correo. «Yo la compraría a» es tu objetivo o, "
                      "si el mercado está más caro, la media de sus cinco días más baratos del último mes.")
    hace30 = (date.fromisoformat(res["fecha"]) - timedelta(days=30)).isoformat()
    datos = {"res": res, "textos": t, "config": config, "precios": precios, "chollos": chollos, "hace30": hace30}
    nota, cuerpo, imagenes = _TEMAS[t["tema"]](datos)
    if cuerpo:
        filas += _seccion(t["tema"], cuerpo, nota)
    if noticias:
        filas += _seccion("Noticias nuevas", _noticias(noticias))
    pie = (_fuentes(informe) + "<br><br>Escrito con reglas fijas, sin inteligencia artificial. Histórico de España: "
           + enlace("https://gpupricehistory.com/es", "GPU Price History") + " (" + enlace("https://creativecommons.org/licenses/by-nc/4.0/", "CC BY-NC 4.0")
           + "), sin los datos que parecen erróneos. El rendimiento es aproximado, a 1440p; «~» marca los que son estimación. "
             "Comprueba precio, stock y vendedor en la tienda antes de comprar.")
    plano = [t["titular"], "", *t["consejo"]] + ([t["calendario"]] if t["calendario"] else []) + ["", "Desde el último correo:"]
    plano += [f"- {c['modelo']}: {(c['antes'] + ' ' + c['tienda']).strip()}.{c['despues']}" for c in t["cambios"]] or ["- Nada importante."]
    plano += [""] + [f"{m['modelo']}: {euros(m['precio'])} en {m['mejor']['tienda']} (la compraría a {euros(m['limite'])}) {m['mejor']['url']}"
                     if m["mejor"] else f"{m['modelo']}: sin stock" for m in res["modelos"]]
    return t["asunto"], "\n".join(plano), _marco(t["asunto"], filas, pie), imagenes


def correo_aviso(avisos, prueba=False):
    a = avisos[0]
    asunto = f"{'¡Chollo!' if a['nivel'] == 'chollo' else 'Buen precio:'} {a['modelo']} a {euros(a['precio'])} en {a['tienda']}"
    if len(avisos) > 1:
        asunto += f" (y {len(avisos) - 1} más)"
    if prueba:
        asunto = "[PRUEBA] " + asunto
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
