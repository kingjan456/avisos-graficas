# Avisos de gráficas

Vigila precios de gráficas en España y manda dos tipos de correo:

- **Diario**, a partir de las 8:00 de Madrid: si conviene comprar o esperar, qué ha cambiado desde ayer, precios, tiendas, tendencia y cuál renta más.
- **Al momento**, si aparece una gráfica por debajo del precio objetivo, o mucho más barata que el resto del mercado.

Se ejecuta en GitHub Actions, así que no hace falta tener ningún ordenador encendido.

## Qué mira

| Fuente | Qué da | Cada cuánto |
|---|---|---|
| Chollometro | Chollos de Amazon, MediaMarkt y otras tiendas | 15 minutos |
| Mydealz y Dealabs | Chollos de Amazon y PcComponentes en Alemania y Francia | 2 horas |
| Coolmod, Alternate, Neobyte, RedComputer, Life Informática, Ibertrónica y Caseking | Precio y stock, leídos en la propia tienda | 2 horas |
| Geeknetic | Precio en PcComponentes, PCBox, PowerPlanet, Pixmania, Senetic, Electropolis y otras | 2 horas |
| GPU Price History | El precio más barato de cada día en España, desde 2025 | 6 horas |
| Diez medios de tecnología (RSS) | Titulares sobre precios de gráficas de los últimos 10 días | 6 horas |

- Si una tienda bloquea la lectura no se insiste: se usa lo que da Geeknetic o su último precio, con un máximo de 24 horas.
- Cada fuente se lee con pausas y respetando su `robots.txt`.
- GitHub puede retrasar o saltarse su horario. Por eso cada pasada pide la siguiente tras 15 minutos de espera, con el entorno `espera` (Settings → Environments → `espera` → Wait timer: 15). Sin esa espera configurada, la cadena no arranca. Para pararlo todo, desactiva «Avisos de gráficas» en la pestaña Actions.

## Cómo compara los precios

- **Con ayer:** la misma gráfica en la misma tienda. Por modelo, solo entre las tiendas leídas los dos días. Así, si un día falta una tienda, no parece una subida.
- **Con hace 7, 30 y 90 días:** igual, cuando hay datos propios. Mientras tanto, con el histórico de España.
- **Con el último año:** cuántos días estuvo más barata, el precio normal (la mediana) y la última vez que estuvo en el objetivo.

Del histórico se descartan los picos sueltos y los precios clavados tres semanas o más, que suelen ser anuncios muertos.

## Cuándo avisa al momento

- El precio está en el objetivo o por debajo.
- O es un 15 % más barata que cualquier otra de su modelo, no llega al tope y ninguna otra gráfica rinde tanto por euro.
- O ha bajado un 20 % frente a lo normal del último mes y está cerca del objetivo.

## Cambiar ajustes

Todo está en `config.json`:

- `objetivo` de cada modelo: precio por debajo del cual llega un aviso al momento.
- `tope`: a partir de este precio no se recomienda ninguna.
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
- `tiendas` solo comprueba qué fuentes responden.

En un ordenador con Python 3.11 o posterior:

```
python -m avisos correo --previa previa
python -m unittest discover pruebas
```

La primera orden guarda el correo en `previa/diario.html` sin enviar nada.

## Análisis escrito (opcional)

Si existe `datos/analisis.json` con la fecha de hoy, se añade al correo. Subirlo a `main` hace salir el correo diario si aún no ha salido. Si no llega antes de las 8:45, el correo sale sin él, con los titulares de `datos/noticias.json`.

```json
{"fecha": "2026-12-26", "parrafos": ["..."], "modelos": {"RX 9070": "..."}, "noticias": [{"titulo": "...", "url": "https://...", "resumen": "..."}]}
```

## Créditos

`datos/historico.csv` contiene datos de [GPU Price History](https://gpupricehistory.com/es), con licencia [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Este proyecto es personal y sin fines comerciales.
