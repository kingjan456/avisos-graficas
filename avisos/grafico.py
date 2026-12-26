"""Dibuja la línea de tendencia como PNG, sin librerías externas (Gmail no muestra SVG)."""
import math
import struct
import zlib

FONDO = (255, 255, 255)
LINEA = (37, 125, 224)     # azul, serie única
REJILLA = (231, 231, 231)
OBJETIVO = (102, 102, 102)


def _png(ancho, alto, pix):
    filas = b"".join(b"\0" + bytes(pix[y * ancho * 3:(y + 1) * ancho * 3]) for y in range(alto))

    def trozo(tipo, datos):
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos))

    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(filas, 9)) + trozo(b"IEND", b""))


def escala(valores, objetivo):
    """Límites redondos del eje, que incluyen siempre el precio objetivo."""
    menor, mayor = min(valores + [objetivo]), max(valores + [objetivo])
    paso = next(p for p in (20, 50, 100, 200, 500, 1000) if (mayor - menor) / p <= 4)
    return math.floor(menor / paso) * paso, math.ceil(mayor / paso) * paso or paso, paso


def linea(puntos, objetivo, ancho=1040, alto=300, hueco=1):
    """puntos: lista de (posición 0..1, precio). Se dibuja al doble de tamaño para pantallas nítidas.

    Si entre dos puntos hay más distancia que `hueco`, no se unen: ahí no hay datos.
    """
    abajo, arriba, paso = escala([p for _, p in puntos], objetivo)
    if arriba == abajo:
        arriba += paso
    margen = 14
    pix = bytearray(bytes(FONDO) * (ancho * alto))

    def pinta(x, y, color, a):
        if 0 <= x < ancho and 0 <= y < alto and a > 0:
            i = (y * ancho + x) * 3
            for k in range(3):
                pix[i + k] = round(pix[i + k] * (1 - a) + color[k] * a)

    def Y(v):
        return margen + (arriba - v) / (arriba - abajo) * (alto - 2 * margen)

    def X(f):
        return margen + f * (ancho - 2 * margen)

    v = abajo
    while v <= arriba:
        y = round(Y(v))
        for x in range(ancho):
            for dy in (0, 1):
                pinta(x, y + dy, REJILLA, 1)
        v += paso

    pts = [(X(f), Y(p)) for f, p in puntos]
    tramos = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1) if puntos[i + 1][0] - puntos[i][0] <= hueco]
    base = Y(abajo)
    for (x0, y0), (x1, y1) in tramos:  # relleno suave bajo la línea
        for x in range(math.ceil(x0), math.ceil(x1)):
            tope = y0 + (y1 - y0) * (x - x0) / (x1 - x0)
            for y in range(math.ceil(tope), round(base)):
                pinta(x, y, LINEA, 0.10)

    y = round(Y(objetivo))  # objetivo: línea discontinua
    for x in range(ancho):
        if x % 20 < 12:
            for dy in (-1, 0, 1):
                pinta(x, y + dy, OBJETIVO, 1)

    def distancia(px, py, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        largo = dx * dx + dy * dy
        t = 0 if not largo else max(0, min(1, ((px - a[0]) * dx + (py - a[1]) * dy) / largo))
        return math.hypot(px - a[0] - t * dx, py - a[1] - t * dy)

    cobertura = {}
    for a, b in tramos:
        for px in range(int(min(a[0], b[0])) - 3, int(max(a[0], b[0])) + 4):
            for py in range(int(min(a[1], b[1])) - 3, int(max(a[1], b[1])) + 4):
                c = min(1, max(0, 2.5 - distancia(px, py, a, b)))
                if c > cobertura.get((px, py), 0):
                    cobertura[px, py] = c
    for (px, py), c in cobertura.items():
        pinta(px, py, LINEA, c)

    cx, cy = pts[-1]  # punto final, con borde blanco
    for radio, color in ((12, FONDO), (8, LINEA)):
        for px in range(int(cx) - 14, int(cx) + 15):
            for py in range(int(cy) - 14, int(cy) + 15):
                pinta(px, py, color, min(1, max(0, radio + 0.5 - math.hypot(px - cx, py - cy))))
    return _png(ancho, alto, pix), abajo, arriba
