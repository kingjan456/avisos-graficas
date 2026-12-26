"""Guarda y lee los datos: archivos de texto dentro de la carpeta datos/."""
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DATOS = RAIZ / "datos"

CAMPOS_PRECIOS = ["fecha", "modelo", "tienda", "precio", "nombre", "url"]
CAMPOS_CHOLLOS = ["id", "fecha", "fin", "modelo", "precio", "comercio", "titulo", "cupon",
                  "caducado", "reacondicionado", "url"]


def ahora_local(zona):
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(zona))
    except Exception:  # Windows no trae la base de zonas horarias: se usa la hora del PC
        return datetime.now().astimezone()


def _leer_csv(ruta):
    if not ruta.exists():
        return []
    with ruta.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _escribir_csv(ruta, campos, filas):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, campos, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(filas)


def leer_json(nombre, defecto):
    ruta = DATOS / nombre
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else defecto


def escribir_json(nombre, valor):
    DATOS.mkdir(parents=True, exist_ok=True)
    (DATOS / nombre).write_text(json.dumps(valor, ensure_ascii=False, indent=1) + "\n",
                                encoding="utf-8", newline="\n")


def leer_analisis(hoy):
    """El análisis que deja Claude cada mañana. Si falta, es viejo o está mal escrito, se ignora."""
    try:
        a = leer_json("analisis.json", None)
    except (ValueError, OSError) as e:
        print("Análisis ignorado, no se puede leer:", e)
        return None
    if not isinstance(a, dict) or a.get("fecha") != hoy:
        return None
    parrafos, noticias = a.get("parrafos"), a.get("noticias")
    return {"fecha": hoy,
            "parrafos": [p for p in parrafos if isinstance(p, str)] if isinstance(parrafos, list) else [],
            "noticias": [n for n in noticias if isinstance(n, dict)] if isinstance(noticias, list) else []}


def leer_precios():
    filas = _leer_csv(DATOS / "precios.csv")
    for f in filas:
        f["precio"] = float(f["precio"])
    return filas


def anotar_precios(ofertas, fecha):
    """Una fila por día, modelo y tienda con el mínimo visto (solo nuevo y con stock)."""
    filas = {(f["fecha"], f["modelo"], f["tienda"]): f for f in leer_precios()}
    for o in ofertas:
        if not o["stock"] or o["reacondicionado"]:
            continue
        clave = (fecha, o["modelo"], o["tienda"])
        if clave not in filas or o["precio"] < filas[clave]["precio"]:
            filas[clave] = {"fecha": fecha, **{c: o[c] for c in CAMPOS_PRECIOS[1:]}}
    salida = [filas[k] for k in sorted(filas)]
    _escribir_csv(DATOS / "precios.csv", CAMPOS_PRECIOS, salida)
    return salida


def leer_chollos():
    filas = _leer_csv(DATOS / "chollos.csv")
    for f in filas:
        f["precio"] = float(f["precio"])
        f["caducado"] = f["caducado"] == "True"
        f["reacondicionado"] = f["reacondicionado"] == "True"
    return filas


def anotar_chollos(nuevos):
    filas = {f["id"]: f for f in leer_chollos()}
    antes = {k: dict(v) for k, v in filas.items()}
    for c in nuevos:
        filas[c["id"]] = {campo: c[campo] for campo in CAMPOS_CHOLLOS}
    salida = sorted(filas.values(), key=lambda f: (f["fecha"], f["id"]))
    if filas != antes:
        _escribir_csv(DATOS / "chollos.csv", CAMPOS_CHOLLOS, salida)
    return salida


def horas_desde(iso, ahora=None):
    """Horas transcurridas desde una fecha ISO con zona horaria."""
    return ((ahora or datetime.now(timezone.utc)) - datetime.fromisoformat(iso)) / timedelta(hours=1)
