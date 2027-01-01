# Avisos de gráficas

Vigila precios de gráficas en España y manda dos tipos de correo:

- **Diario**, a partir de las 8:00 de Madrid: qué ha cambiado desde el correo anterior, si conviene comprar o esperar, precios de hoy y un tema distinto cada día de la semana.
- **Al momento**, si una gráfica llega al precio objetivo o a un precio bueno para este mes.

Se ejecuta en GitHub Actions, así que no hace falta tener ningún ordenador encendido. Los textos se escriben con reglas fijas (`avisos/redactor.py`): no usa ninguna inteligencia artificial ni servicio de pago.

## El correo diario

1. **Titular:** lo más útil que haya pasado. Si no ha cambiado nada, lo dice y desde cuándo.
2. **Consejo:** comprar o esperar, y a qué precio compensaría. Si es el mismo del día anterior, ocupa una frase.
3. **Rebajas:** solo si faltan 7 días o menos, o si están en marcha.
4. **Desde el último correo:** subidas, bajadas, chollos publicados y precios que aparecieron y ya no están.
5. **Precios de hoy.**
6. **Tema del día:** lunes, dónde comprar; martes, cuál renta más; miércoles, cómo son los chollos; jueves, si está cara o barata; viernes, los mejores chollos del año; sábado, tendencia; domingo, resumen de la semana.
7. **Noticias:** tres como mucho, sin repetir ninguna ya enviada. Si no hay, no sale el apartado.

## Qué mira

| Fuente | Qué da | Cada cuánto |
|---|---|---|
| Chollometro | Chollos de Amazon, MediaMarkt y otras tiendas | 15 minutos |
| Mydealz y Dealabs | Chollos de Amazon y PcComponentes en Alemania y Francia | 2 horas |
| Coolmod, Alternate, Neobyte, RedComputer, Life Informática, Ibertrónica y Caseking | Precio y stock, leídos en la propia tienda | 2 horas |
| Geeknetic | Precio en PcComponentes, PCBox, PowerPlanet, Pixmania, Senetic, Electropolis y otras | 2 horas |
| GPU Price History | El precio más barato de cada día en España, desde 2025 | 6 horas |
| Diez medios de tecnología (RSS) | Titulares sobre precios de gráficas de los últimos 10 días | 6 horas |

- El precio lleva sumado el envío a la península. Ibertrónica no lo enseña hasta el pago, y el correo lo dice.
- Geeknetic da por nuevas las reacondicionadas de PcComponentes. Si la tienda sale dos veces en la misma ficha, la barata se trata como reacondicionada: no cuenta como la más barata y para avisar se le pide un 15 % menos.
- Si una tienda bloquea la lectura no se insiste: se usa lo que da Geeknetic o su último precio, con un máximo de 24 horas.
- Cada fuente se lee con pausas y respetando su `robots.txt`.
- GitHub puede retrasar o saltarse su horario. Por eso cada pasada pide la siguiente tras 15 minutos de espera, con el entorno `espera` (Settings → Environments → `espera` → Wait timer: 15). Sin esa espera configurada, la cadena no arranca. Para pararlo todo, desactiva «Avisos de gráficas» en la pestaña Actions.

## Cómo compara los precios

- **Con el correo anterior:** la más barata de cada modelo, pasada a pasada (`datos/minimos.csv`), y cada gráfica en su misma tienda.
- **Con hace 7, 30 y 90 días:** solo entre tiendas leídas las dos veces. Así, si un día falta una tienda, no parece una subida. Si faltan datos propios, con el histórico de España.
- **Con el último año:** cuántos días estuvo más barata, el precio normal (la mediana) y la última vez que estuvo en el objetivo.

Del histórico se descartan los picos sueltos y los precios clavados tres semanas o más, que suelen ser anuncios muertos.

## Cuándo avisa al momento

- **¡Chollo!** El precio está en el objetivo o por debajo.
- **Buen precio.** No llega al tope y cumple una de estas dos:
  - Está a la altura de sus cinco días más baratos del último mes, y ninguna otra gráfica rinde más por euro a los precios de hoy. Es el precio que sale en el correo como «Yo la compraría a».
  - Es un 15 % más barata que cualquier otra de su modelo y ninguna otra gráfica rinde tanto por euro.

La misma oferta no se repite en 7 días, y un «buen precio» del mismo modelo, en 24 horas, salvo que baje otro 3 %.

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
- `prueba` manda un aviso de chollo inventado, marcado como prueba.

En un ordenador con Python 3.11 o posterior:

```
python -m avisos correo --previa previa
python -m unittest discover pruebas
```

La primera orden guarda el correo en `previa/diario.html` sin enviar nada.

## Créditos

`datos/historico.csv` contiene datos de [GPU Price History](https://gpupricehistory.com/es), con licencia [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Este proyecto es personal y sin fines comerciales.
