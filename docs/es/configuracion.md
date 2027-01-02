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
| `SEND_NAMES_TO_STT` | `false` | Envía los nombres y las frases de tu casa al STT |
| `MAX_STT_NAMES` | `200` | Cuántos nombres enviar como máximo |
| `PHRASES` | | Más frases que tu STT debería esperar, separadas por comas |
| `LOG_LEVEL` | `info` | Nivel de lo que muestra `docker compose logs` |
| `LOG_FILE_LEVEL` | `off` | Nivel de lo que se guarda en `data/logs` |
| `LLM_LOG` | `false` | Guarda lo que respondió tu modelo de lenguaje en `data/logs/llm.jsonl` |
| `CUSTOM_SENTENCES` | | Tu carpeta `custom_sentences` de Home Assistant |

### Cuándo conviene cambiarlas

**`MODE=observe`** es una buena forma de empezar. El texto sale siempre como llegó, y el registro avisa
cuándo se habría corregido algo. Agrega `LOG_LEVEL=verbose` si quieres ver las frases.

**`MAX_DELAY_MS`** es un límite, no una demora que se agregue siempre. Cuando se acaba el tiempo, sale el
texto original. Súbelo si el registro dice a menudo `it was taking too long`; pasa cuando Home Assistant
está en un equipo lento o lejano.

**`ALLOW_SENSITIVE_ACTIONS`** está desactivada porque, para Home Assistant, "abre" seguido del nombre de
una cerradura la desbloquea. Si tu STT escribe bien la orden, funciona como siempre. Esta opción solo
decide si se puede arreglar una mal escuchada.

**`SEND_NAMES_TO_STT`** ayuda a algunos servicios a escribir bien tus nombres desde el comienzo, y eso es
mejor que cualquier corrección. Muchos ignoran la lista. Si el tuyo funciona en la nube, esto saldrá de tu
casa, así que la decisión es tuya:

- Los nombres y alias de las entidades expuestas a Assist. Las que no expones nunca se envían.
- Los nombres y alias de todas tus áreas y pisos.
- Algunas frases de tus automatizaciones, elegidas para que entre todas tengan cada una de sus palabras. Las
  partes libres, como `{película}`, no se envían.

Todo se actualiza solo cuando cambias algo en Home Assistant.

**`PHRASES`** es para lo que siga saliendo mal, como un apodo que no está en Home Assistant:
`dale comida a Firulais,luz del quincho`. Escribe la frase como la dirías, y agrega solo las que se entienden
mal, porque con demasiadas tu STT puede oírlas donde nadie las dijo. Se envían aunque `SEND_NAMES_TO_STT`
esté desactivada.

`./setup` pregunta por las dos. Si ya lo tienes instalado, responde que no quieres conservar la configuración.

**`LOG_LEVEL` y `LOG_FILE_LEVEL`** se explican [más abajo](#el-registro), igual que
[`LLM_LOG`](#lo-que-responde-tu-modelo-de-lenguaje).

**`CUSTOM_SENTENCES`** es para quien escribe sus propias frases en la carpeta `custom_sentences` de Home
Assistant, que no las comparte de otra forma. La carpeta tiene que ser accesible desde el computador del
corrector, y solo se lee. Pueden usar las reglas de Home Assistant, como `<enciende>`. Las frases creadas en
automatizaciones no necesitan esto: llegan solas.

Si no usas el `compose.yaml` del proyecto, hay algunas más: `HASS_TOKEN_FILE` es el archivo con el token,
o `HASS_TOKEN` el token mismo; `URI` es donde escucha el corrector (`tcp://0.0.0.0:10310`); `DATA_DIR` es
la carpeta de tus archivos (`/data`), y `HASS_SENTENCES_DIR` el lugar donde montaste `custom_sentences`.

## El registro

Hay dos registros, y cada uno tiene su nivel. `LOG_LEVEL` decide lo que ves con `docker compose logs`.
`LOG_FILE_LEVEL` decide lo que se guarda en `data/logs/command-corrector.jsonl`, que se conserva aunque
actualices o vuelvas a crear el contenedor.

| Nivel | Qué anota |
|---|---|
| `off` | Nada. Solo vale para el archivo |
| `error`, `warning` | Solo los problemas |
| `info` | También qué pasó con cada frase y cuánto tomó, sin revelar lo que se dijo |
| `verbose` | También la frase que entró, cada paso de la decisión y lo que salió |
| `debug` | También los detalles de las bibliotecas, para programadores |

Con `verbose` puedes saber por qué una frase terminó en tu modelo de lenguaje:

```text
INFO    Corrected: approximate match (97%), confirmed by Home Assistant, 162 ms
  in:  'ensiende la lus del belador' (language: es)
     1 ms  grammar: does not understand it
     2 ms  action: 'ensiende' -> 'enciende' (97%)
     4 ms  candidates: 'enciende Velador' (97%)
     4 ms  name: 'belador' -> 'Velador' (99%)
     4 ms  type: 'luz' -> 'luz' (99%)
     4 ms  asking Home Assistant about both sentences, without running them
   162 ms  Home Assistant, 'ensiende la lus del belador': does not understand it
   162 ms  Home Assistant, 'enciende Velador': HassTurnOn, for light.velador
  out: 'enciende Velador'
```

Para juntar datos durante unos días y revisarlos después, lo más cómodo es dejar la consola tranquila y
guardar todo en el archivo:

```bash
LOG_LEVEL=info
LOG_FILE_LEVEL=verbose
```

El archivo tiene un objeto JSON por línea, fácil de leer para otros programas. Además de los pasos, cada
frase lleva `outcome` y `reason` (qué se decidió y por qué), `understood_locally` (si Home Assistant puede
resolver sin un modelo de lenguaje el texto que salió), `took_ms` (lo que tomó el corrector) y `stt_ms` (lo
que tomó tu STT desde que terminó el audio). Si respondió antes de que terminara el audio, que es el caso más
rápido, `stt_early` es `true` y `stt_ms` es `null`. Al llegar a 5 MB empieza uno nuevo y se conservan los
cinco anteriores, así que nunca ocupa más de 30 MB.

### Lo que responde tu modelo de lenguaje

Con `LLM_LOG=true` se guardan además las frases que respondió tu modelo de lenguaje, y solo esas, en
`data/logs/llm.jsonl`. Funciona por su cuenta, sin importar los dos niveles.

`understood_locally` es una predicción. Esto es lo que pasó de verdad: cuando Home Assistant ya respondió, le
cuenta al corrector quién lo hizo. Por eso aparecen aquí frases que se podían entender pero quedaron para el
modelo, como muchas preguntas. Ocurre después y por separado, así que ninguna frase espera por esto.

Cada línea trae los mismos datos que en el otro archivo, y además:

| Campo | Qué dice |
|---|---|
| `answered_by` | El agente que respondió. Es `null` si Home Assistant no pudo decirlo, y entonces es una suposición |
| `actions` | Lo que hizo el modelo, como `HassTurnOn`, y con qué datos |
| `answer` | Lo que contestó |
| `answer_ms` | Cuánto tomó, desde que salió la frase |

Mira primero las que tienen `actions`: si el modelo encendió una luz, esa frase se podría resolver sin él.
Según el caso, el arreglo es un alias en Home Assistant, o un reemplazo, un sinónimo o una frase en
[tus palabras](#tus-palabras). Solo se guarda lo que se dijo por voz a través del corrector, no lo que
escribes en la aplicación.

**Cuida estos archivos.** Con `verbose` o `debug` el primero contiene todo lo que se le dijo a tu asistente y
los nombres de tu casa, y `llm.jsonl` siempre tiene lo que se dijo y lo que se contestó. Nunca incluyen tu
token, solo los puede leer su dueño y no salen de tu equipo, pero piénsalo antes de compartirlos. Para
borrarlos, elimina la carpeta `data/logs` y reinicia el contenedor.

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
