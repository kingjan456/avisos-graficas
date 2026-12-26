"""Monta y envía los correos. Todo con tablas y estilos en línea, que es lo que Gmail respeta."""
import os
import smtplib
import ssl
from datetime import date, timedelta
from email.message import EmailMessage
from html import escape

from . import grafico
from .analisis import euros

TINTA, GRIS, BORDE, PLANO, AZUL = "#191919", "#666666", "#e7e7e7", "#f5f5f5", "#257de0"
FUENTE = "font-family:system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;"
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
# (icono, texto, color de la etiqueta). El color nunca va solo: siempre con texto.
SENALES = {
    "chollo": ("✔", "Compra", "#006c10"),
    "bajada": ("▼", "Bajada real", "#006c10"),
    "cerca": ("●", "Casi", "#8a5a00"),
    "esperar": ("■", "Espera", "#666666"),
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


def _variacion(v, dias):
    if v is None:
        return ""
    cuando = {1: "1 día", 7: "7 días", 30: "30 días"}[dias]
    cambio = "igual" if abs(v) < 0.5 else f"{'▼' if v < 0 else '▲'} {euros(round(abs(v)))}"
    return f'<span style="white-space:nowrap">{cuando}: {cambio}</span>'


def _tabla_modelos(modelos):
    filas = _cabecera(("Gráfica", "left"), ("Más barata hoy", "left"), ("Qué hacer", "right"))
    for m in modelos:
        icono, texto, color = SENALES[m["senal"]]
        aprox = "~" if m["estimado"] else ""
        nombre = (f'<b>{escape(m["modelo"])}</b>'
                  + _pequeno(f'{aprox}{m["mejora"]} % más que la tuya · {m["vram"]} GB'))
        if m["mejor"]:
            o = m["mejor"]
            cambios = " · ".join(filter(None, (_variacion(m["variacion"][n], n) for n in (1, 7, 30))))
            vendedor = "" if o["vendedor"] == o["tienda"] else f' (vende {escape(o["vendedor"])})'
            if o.get("horas"):
                vendedor += f" · visto hace {o['horas']} h"
            precio = (f'<b>{euros(o["precio"])}</b>' + _pequeno(enlace(o["url"], o["tienda"]) + vendedor)
                      + (_pequeno(cambios) if cambios else ""))
        else:
            precio = f'<span style="color:{GRIS}">Sin stock</span>'
        senal = (f'<b style="color:{color};white-space:nowrap">{icono} {texto}</b>'
                 + _pequeno(f'<span style="white-space:nowrap">objetivo {euros(m["objetivo"])}</span>'))
        filas += "<tr>" + _celda(nombre, extra="width:36%;") + _celda(precio) + _celda(senal, "right") + "</tr>"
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
        filas += (
            f'<tr><td width="150" style="padding:5px 8px 5px 0;font-size:13px;line-height:18px;color:{TINTA};'
            f'white-space:nowrap">{escape(m["modelo"])}</td><td style="padding:5px 0">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td><div style="width:{ancho}%;height:16px;background:{AZUL};border-radius:0 4px 4px 0;'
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


def _tendencia(m, hoy):
    """Línea con el precio mínimo diario en tiendas. Devuelve (html, png) o (html, None)."""
    desde = (date.fromisoformat(hoy) - timedelta(days=60)).isoformat()
    dias = [(d, p) for d, p in m["dias"].items() if d >= desde]
    if len(dias) < 3:
        return (f'<p style="margin:0;font-size:14px;line-height:20px;color:{GRIS}">La línea de tendencia aparecerá '
                f'cuando haya 3 días de datos. Llevo {len(dias)}.</p>', None)
    ini = date.fromisoformat(dias[0][0]).toordinal()
    largo = date.fromisoformat(dias[-1][0]).toordinal() - ini
    puntos = [((date.fromisoformat(d).toordinal() - ini) / largo, p) for d, p in dias]
    png, abajo, arriba = grafico.linea(puntos, m["objetivo"])
    bajo = min(dias, key=lambda x: x[1])
    resumen = (f"Hoy {euros(dias[-1][1])}. Mínimo del periodo: {euros(bajo[1])} el {dia_corto(bajo[0])}. "
               f"Línea discontinua: tu objetivo, {euros(m['objetivo'])}.")
    eje = f"font-size:11px;line-height:14px;color:{GRIS};white-space:nowrap"
    cuerpo = _tabla(
        f'<tr><td colspan="2" style="{eje}">{euros(arriba)}</td></tr>'
        f'<tr><td colspan="2"><img src="cid:tendencia" width="592" style="display:block;width:100%;height:auto" '
        f'alt="{escape(resumen)}"></td></tr>'
        f'<tr><td colspan="2" style="{eje};border-bottom:1px solid #c2c2c2;padding-bottom:4px">{euros(abajo)}</td></tr>'
        f'<tr><td style="{eje};padding-top:4px">{dia_corto(dias[0][0])}</td>'
        f'<td align="right" style="{eje};padding-top:4px">{dia_corto(dias[-1][0])}</td></tr>')
    cuerpo += f'<p style="margin:8px 0 0;font-size:13px;line-height:19px;color:{GRIS}">{resumen}</p>'
    return cuerpo, png


def _analisis_claude(a):
    """Texto que deja la tarea de Claude en datos/analisis.json. Se trata como texto, nunca como HTML."""
    parrafos = "".join(f'<p style="margin:0 0 10px;font-size:15px;line-height:22px;color:{TINTA}">{escape(str(p))}</p>'
                       for p in a.get("parrafos", [])[:6])
    noticias = "".join(
        f'<li style="margin:0 0 8px;font-size:14px;line-height:20px;color:{TINTA}">'
        f'{enlace(n.get("url", ""), n.get("titulo", ""))}<br><span style="color:{GRIS}">{escape(str(n.get("resumen", "")))}</span></li>'
        for n in a.get("noticias", [])[:6] if isinstance(n, dict))
    return parrafos, f'<ul style="margin:0;padding:0 0 0 18px">{noticias}</ul>' if noticias else ""


def _marco(titulo, filas, pie):
    return (f'<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width"><meta name="color-scheme" content="light"><title>{escape(titulo)}</title></head>'
            f'<body style="margin:0;padding:0;background:{PLANO};{FUENTE}">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{PLANO}">'
            f'<tr><td align="center" style="padding:16px 8px"><table role="presentation" width="100%" cellpadding="0" '
            f'cellspacing="0" border="0" bgcolor="#ffffff" style="max-width:640px;background:#ffffff;border-radius:8px">'
            f'{filas}<tr><td style="padding:28px 24px 24px;font-size:12px;line-height:18px;color:{GRIS}">{pie}</td></tr>'
            f'</table></td></tr></table></body></html>')


def correo_diario(res, config, chollos, informe, analisis=None):
    """Devuelve (asunto, texto, html, imágenes)."""
    hoy, v, modelos = res["fecha"], res["veredicto"], res["modelos"]
    principal = modelos[0]
    analisis = analisis if analisis and analisis.get("fecha") == hoy else None
    motivos = "".join(f'<li style="margin:0 0 6px">{escape(m)}</li>' for m in v["motivos"])
    filas = (f'<tr><td style="padding:24px 24px 0"><p style="margin:0 0 6px;font-size:13px;line-height:18px;color:{GRIS}">'
             f'{dia_corto(hoy)} · Tu gráfica: {escape(config["grafica_actual"])}</p>'
             f'<h1 style="margin:0 0 12px;font-size:26px;line-height:32px;color:{VEREDICTOS[v["tipo"]]}">{escape(v["titular"])}</h1>'
             f'<ul style="margin:0;padding:0 0 0 18px;font-size:15px;line-height:22px;color:{TINTA}">{motivos}</ul></td></tr>')
    noticias = ""
    if analisis:
        parrafos, noticias = _analisis_claude(analisis)
        if parrafos:
            filas += _seccion("Análisis de hoy", parrafos)
    filas += _seccion("Precios de hoy", _tabla_modelos(modelos),
                      "Solo gráficas nuevas y con stock. El objetivo es el precio al que merece la pena comprar.")

    reventa = config.get("valor_reventa_actual")
    nota = "Euros por cada 1 % de mejora frente a tu gráfica. Barra más corta, más renta."
    if reventa:
        nota += f" Ya resta los {euros(reventa)} que sacarías por la tuya."
    filas += _seccion("Cuál renta más", _barras_valor(modelos), nota)

    cuerpo, png = _tendencia(principal, hoy)
    filas += _seccion(f"Tendencia de la {principal['modelo']}", cuerpo, "Precio más bajo en tiendas cada día.")
    columnas = _columnas_chollos(principal["modelo"], chollos, hoy)
    if columnas:
        filas += _seccion(f"Mejor chollo de cada mes: {principal['modelo']}", columnas,
                          "Euros, según Chollometro. Los meses vacíos no tienen ninguno registrado.")

    hist = _cabecera(("Gráfica", "left"), ("Últimos 60 días", "left"), ("Último año", "left"))
    for m in modelos:
        def celda(c):
            return "–" if not c else (f'{enlace(c["url"], euros(c["precio"]))}'
                                      + _pequeno(f'{dia_corto(c["fecha"])} · {escape(c["comercio"])}'))
        hist += "<tr>" + _celda(f'<b>{escape(m["modelo"])}</b>') + _celda(celda(m["chollo_60d"])) + _celda(celda(m["chollo_anio"])) + "</tr>"
    filas += _seccion("A cuánto han llegado a estar", _tabla(hist), "Mejores chollos publicados. Sirven para saber qué precio es bueno de verdad.")

    if noticias:
        filas += _seccion("Noticias del mercado", noticias)

    fuentes = []
    for n, i in informe.items():
        if not i["ofertas"]:
            fuentes.append(f"{escape(n)}: <b>no me ha dejado leer precios</b>"
                           + (f", uso los de hace {i['horas']} h" if i.get("horas") else ""))
            continue
        fallo = f', {len(i["errores"])} páginas con error' if i["errores"] else ""
        fuentes.append(f'{escape(n)}: {i.get("con_stock", i["ofertas"])} {"con stock" if "con_stock" in i else "chollos"}{fallo}')
    pie = ("<b>Fuentes de hoy.</b> " + " · ".join(fuentes)
           + "<br>El rendimiento es aproximado, a 1440p; «~» marca los que son estimación. "
             "Comprueba precio y stock en la tienda antes de comprar.")
    asunto = f"Gráficas {dia_corto(hoy)}: {v['titular']}"
    texto = "\n".join([v["titular"], ""] + ["- " + m for m in v["motivos"]] + [""] + [
        f"{m['modelo']}: {euros(m['mejor']['precio'])} en {m['mejor']['tienda']} (objetivo {euros(m['objetivo'])}) {m['mejor']['url']}"
        if m["mejor"] else f"{m['modelo']}: sin stock" for m in modelos])
    return asunto, texto, _marco(asunto, filas, pie), ({"tendencia": png} if png else {})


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
                  f'line-height:22px;color:{TINTA}">{extra}{escape(a["motivo"])}. Tu objetivo: {euros(a["objetivo"])}. '
                  f'Rinde alrededor de un {a["mejora"]} % más que la tuya.</p>{cupon}{boton}</td></tr>')
        texto.append(f"{a['modelo']} a {euros(a['precio'])} en {a['tienda']}. {extra}{a['motivo']}.\n{a['nombre']}\n{a['url']}\n"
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
