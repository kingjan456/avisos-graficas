"""Guarda y lee los datos: archivos de texto dentro de la carpeta datos/."""
import csv
import json
from datetime import date, datetime, timedelta, timezone
from itertools import groupby
from pathlib import Path
from statistics import median

RAIZ = Path(__file__).resolve().parent.parent
DATOS = RAIZ / "datos"

CAMPOS_PRECIOS = ["fecha", "modelo", "tienda", "precio", "nombre", "url"]
CAMPOS_CHOLLOS = ["id", "fecha", "fin", "modelo", "precio", "comercio", "titulo", "cupon",
                  "caducado", "reacondicionado", "url", "pais"]
CAMPOS_HISTORICO = ["fecha", "modelo", "precio"]
CAMPOS_MINIMOS = ["cuando", "modelo", "precio", "tienda", "nombre", "url"]
DIAS_CLAVADO = 21
DIAS_PRODUCTO = 120  # un producto que nadie vende desde hace tanto se olvida
DIAS_MINIMOS = 400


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


def leer_minimos():
    """Cada vez que ha cambiado la más barata de un modelo: cuándo, a qué precio y en qué tienda."""
    filas = _leer_csv(DATOS / "minimos.csv")
    for f in filas:
        f["precio"], f["cuando"] = float(f["precio"]), datetime.fromisoformat(f["cuando"])
    return filas


def anotar_minimos(minimos, modelos, ahora):
    """Añade una fila por modelo solo si ha cambiado el precio o la tienda de la más barata."""
    ultimo = {f["modelo"]: f for f in minimos}
    nuevas = []
    for m in modelos:
        previo = ultimo.get(m["modelo"])
        if m["mejor"] and (not previo or (previo["precio"], previo["tienda"]) != (m["precio"], m["mejor"]["tienda"])):
            nuevas.append({"cuando": ahora.replace(second=0, microsecond=0), "modelo": m["modelo"], "precio": m["precio"],
                           **{k: m["mejor"][k] for k in ("tienda", "nombre", "url")}})
    return [f for f in minimos if ahora - f["cuando"] < timedelta(days=DIAS_MINIMOS)] + nuevas


def escribir_minimos(minimos):
    _escribir_csv(DATOS / "minimos.csv", CAMPOS_MINIMOS, [{**f, "cuando": f["cuando"].isoformat(timespec="minutes")} for f in minimos])


def leer_chollos():
    filas = _leer_csv(DATOS / "chollos.csv")
    for f in filas:
        f["precio"] = float(f["precio"])
        f["caducado"] = f["caducado"] == "True"
        f["reacondicionado"] = f["reacondicionado"] == "True"
        f["pais"] = f.get("pais") or "ES"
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


def limpiar(dias):
    """Quita lo que no puede ser real: picos sueltos y precios clavados tres semanas o más.

    Lo segundo pasa cuando la web sigue leyendo un anuncio muerto. Ejemplo real: la RTX 5070 salió a 559 €
    del 26/8 al 14/12 de 2026, cuando el mejor chollo publicado en noviembre era de 765 €.
    """
    orden, limpio = sorted(dias), {}
    for i, f in enumerate(orden):
        normal = median(dias[x] for x in orden[max(0, i - 15):i + 16])
        if 0.72 * normal <= dias[f] <= 1.4 * normal:
            limpio[f] = dias[f]
    for _, tramo in groupby(orden, key=dias.get):
        tramo = list(tramo)
        if len(tramo) >= DIAS_CLAVADO:
            for f in tramo:
                limpio.pop(f, None)
    return limpio


def leer_historico():
    """{modelo: {fecha: precio}}: el más barato de cada día en España (gpupricehistory.com, CC BY-NC 4.0)."""
    salida = {}
    for f in _leer_csv(DATOS / "historico.csv"):
        salida.setdefault(f["modelo"], {})[f["fecha"]] = float(f["precio"])
    return salida


def anotar_historico(nuevo):
    """Añade los días nuevos y conserva los que ya había, por si esa web deja de funcionar."""
    todo = leer_historico()
    antes = json.dumps(todo, sort_keys=True)
    for modelo, dias in nuevo.items():
        todo.setdefault(modelo, {}).update(dias)
    if json.dumps(todo, sort_keys=True) != antes:
        _escribir_csv(DATOS / "historico.csv", CAMPOS_HISTORICO, [
            {"fecha": f, "modelo": m, "precio": f"{todo[m][f]:g}"} for m in sorted(todo) for f in sorted(todo[m])])
    return todo


def anotar_productos(productos, ofertas, hoy):
    """Apunta el precio de cada producto en cada tienda, solo cuando cambia. Así se compara la misma gráfica.

    productos: {"tienda|url": {"modelo", "tienda", "nombre", "url", "visto", "precios": [[fecha, precio], ...],
    "en_correo": precio que tenía en el último correo diario}}
    """
    for o in ofertas:
        if not o["stock"] or o["reacondicionado"]:
            continue
        p = productos.setdefault(f"{o['tienda']}|{o['url']}", {"precios": []})
        p.update(modelo=o["modelo"], tienda=o["tienda"], nombre=o["nombre"], url=o["url"], visto=hoy)
        if p["precios"] and p["precios"][-1][0] == hoy:
            p["precios"].pop()  # del día se guarda el último precio
        if not p["precios"] or p["precios"][-1][1] != o["precio"]:
            p["precios"].append([hoy, o["precio"]])
    limite = (date.fromisoformat(hoy) - timedelta(days=DIAS_PRODUCTO)).isoformat()
    return {k: v for k, v in sorted(productos.items()) if v["visto"] >= limite}


def marcar_en_correo(productos, hoy):
    """Recuerda el precio de cada gráfica al salir el correo, para comparar con él en el siguiente."""
    for p in productos.values():
        p.pop("en_correo", None)
        if p["visto"] == hoy:
            p["en_correo"] = p["precios"][-1][1]


def escribir_productos(productos):
    """Una línea por producto, para que los cambios ocupen poco en el repositorio."""
    DATOS.mkdir(parents=True, exist_ok=True)
    lineas = ",\n".join(f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}" for k, v in productos.items())
    (DATOS / "productos.json").write_text("{\n" + lineas + "\n}\n", encoding="utf-8", newline="\n")


def horas_desde(iso, ahora=None):
    """Horas transcurridas desde una fecha ISO con zona horaria."""
    return ((ahora or datetime.now(timezone.utc)) - datetime.fromisoformat(iso)) / timedelta(hours=1)
