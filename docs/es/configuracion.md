# Configuración

[English](../en/configuration.md) · [Volver al inicio](../../README.es.md)

Con dos direcciones y un token basta. Todo lo de esta página es opcional.

Hay dos lugares para configurar. El archivo `.env` dice cómo conectarse y cómo comportarse. Los
archivos de `data` guardan tus propias palabras.

## Opciones de `.env`

Después de cambiar algo, aplícalo con:

```bash
docker compose up -d
```

| Opción | Valor inicial | Para qué sirve |
|---|---|---|
| `STT_URI` | | Dirección de tu STT, como `tcp://192.168.1.20:10300`. Obligatoria |
| `HASS_URI` | | Dirección de Home Assistant, tal como aparece en tu navegador. Obligatoria |
| `PORT` | `10310` | Puerto donde Home Assistant encuentra al corrector |
| `LANGUAGES` | `es,en` | Idiomas en que le hablas |
| `MODE` | `correct` | `correct`, `observe` u `off` |
| `MAX_DELAY_MS` | `500` | Lo máximo que puede tomar una corrección, en milisegundos |
| `ALLOW_SENSITIVE_ACTIONS` | `false` | Permite corregir órdenes que abren o desbloquean |
| `SEND_NAMES_TO_STT` | `false` | Envía los nombres de tu casa al STT |
| `MAX_STT_NAMES` | `200` | Cuántos nombres enviar como máximo |
| `LOG_LEVEL` | `info` | `debug`, `info`, `warning` o `error` |
| `LOG_TRANSCRIPTS` | `false` | Anota en el registro lo que se escuchó y lo que salió |
| `CUSTOM_SENTENCES` | | Tu carpeta `custom_sentences` de Home Assistant |

### Cuándo conviene cambiarlas

**`MODE=observe`** es una buena forma de empezar. El texto sale siempre como llegó, y el registro avisa
cuándo se habría corregido algo. Activa también `LOG_TRANSCRIPTS` si quieres ver las frases.

**`MAX_DELAY_MS`** es un límite, no una demora que se agregue siempre. Cuando se acaba el tiempo, sale el
texto original. Súbelo si el registro dice a menudo `it was taking too long`; pasa cuando Home Assistant
está en un equipo lento o lejano.

**`ALLOW_SENSITIVE_ACTIONS`** está desactivada porque, para Home Assistant, "abre" seguido del nombre de
una cerradura la desbloquea. Si tu STT escribe bien la orden, funciona como siempre. Esta opción solo
decide si se puede arreglar una mal escuchada.

**`SEND_NAMES_TO_STT`** ayuda a algunos servicios a escribir bien tus nombres desde el comienzo, y eso es
mejor que cualquier corrección. Muchos ignoran la lista. Si el tuyo funciona en la nube, los nombres de
tus dispositivos y habitaciones saldrán de tu casa, así que la decisión es tuya.

**`LOG_TRANSCRIPTS`** sirve para encontrar un problema. Acuérdate de desactivarla después: todo lo que se
le diga a tu asistente quedaría escrito ahí.

**`CUSTOM_SENTENCES`** es para quien escribe sus propias frases en la carpeta `custom_sentences` de Home
Assistant, que no las comparte de otra forma. La carpeta tiene que ser accesible desde el computador del
corrector, y solo se lee. Las frases creadas en automatizaciones no necesitan esto: llegan solas.

Si no usas el `compose.yaml` del proyecto, hay algunas más: `HASS_TOKEN_FILE` es el archivo con el token,
o `HASS_TOKEN` el token mismo; `URI` es donde escucha el corrector (`tcp://0.0.0.0:10310`); `DATA_DIR` es
la carpeta de tus archivos (`/data`), y `HASS_SENTENCES_DIR` el lugar donde montaste `custom_sentences`.

## Tus palabras

La primera vez que se inicia, el corrector crea un archivo por idioma: `data/es.yaml` y `data/en.yaml`.
Cada uno se explica solo, y todo su contenido viene desactivado. La mayoría de las personas nunca tiene
que tocarlos.

Están pensados para lo que solo tú sabes: una expresión familiar, o un error que tu STT repite siempre.
Para activar un ejemplo, borra el `#` y el espacio que le sigue, también en el título de la sección:

```yaml
replacements:
  "lus": "luz"

never_correct: ["reproduce", "pregunta"]
```

| Sección | Para qué sirve |
|---|---|
| `replacements` | Errores que tu STT repite siempre |
| `aliases` | Otros nombres para tus cosas, si no puedes agregarlos en Home Assistant |
| `synonyms` | Otras formas de decir una acción o un tipo de dispositivo |
| `sentences` | Frases completas |
| `lists` | Valores para las partes abiertas de tus automatizaciones, como `{mascota}` |
| `never_correct` | Palabras que dejan la frase intacta |
| `thresholds` | Qué tan parecido tiene que ser algo |

Los cambios se aplican unos segundos después de guardar. Si algo está mal escrito, se omite esa entrada y
el registro dice en qué línea; lo demás funciona. Si el archivo entero no se puede leer, sigue vigente la
versión anterior.

**Cuando puedas, agrega mejor un alias en Home Assistant.** Sirve para los dos y lo mantienes en un solo
lugar.

El corrector puede escribir perfecto una frase, y aun así hace falta que Home Assistant sepa qué hacer con
ella. Una frase nueva necesita una automatización, una frase personalizada o un `out` con una orden que
Home Assistant ya entienda.
