# Avisos de gráficas

Vigila precios de gráficas en tiendas españolas y manda dos tipos de correo:

- **Diario**, a partir de las 8:00 de Madrid: precios, tendencia, cuál renta más y si conviene comprar o esperar.
- **Al momento**, si aparece una gráfica por debajo del precio objetivo.

Se ejecuta en GitHub Actions, así que no hace falta tener ningún ordenador encendido.

## Qué mira

| Fuente | Cada cuánto |
|---|---|
| Chollometro (incluye Amazon y otras tiendas) | 15 minutos |
| PcComponentes, Coolmod, Alternate, Neobyte | 2 horas |

GitHub puede retrasar o saltarse alguna ejecución cuando tiene mucha carga. El correo diario sale en la siguiente.

## Cambiar ajustes

Todo está en `config.json`:

- `objetivo` de cada modelo: precio por debajo del cual llega un aviso al momento.
- `valor_reventa_actual`: lo que esperas sacar por tu gráfica actual. Con `null` no se resta nada.
- `hora_correo`: hora a partir de la que sale el correo diario.

## Secretos del repositorio

En Settings → Secrets and variables → Actions:

- `GMAIL_USUARIO`: dirección de Gmail que envía.
- `GMAIL_CLAVE`: contraseña de aplicación de Gmail, no la normal.
- `DESTINO` (opcional): a quién se envía. Si falta, al propio `GMAIL_USUARIO`.

## Probarlo a mano

En la pestaña Actions → «Avisos de gráficas» → Run workflow:

- `correo` manda ya el correo diario.
- `tiendas` solo comprueba qué tiendas responden.

En un ordenador con Python 3.11 o posterior:

```
python -m avisos correo --previa previa
python -m unittest discover pruebas
```

La primera orden guarda el correo en `previa/diario.html` sin enviar nada.

## Análisis escrito (opcional)

Si existe `datos/analisis.json` con la fecha de hoy, su texto y sus noticias se añaden al correo:

```json
{"fecha": "2026-12-26", "parrafos": ["..."], "noticias": [{"titulo": "...", "url": "https://...", "resumen": "..."}]}
```
