# Si vienes de `wyoming_rapidfuzz_proxy`

[English](../en/migration.md) · [Volver al inicio](../../README.es.md)

Este proyecto reemplaza al proxy anterior. Ocupa el mismo lugar, entre Home Assistant y tu STT, pero decide
de otra manera. El anterior comparaba la frase entera con una lista larga; este entiende cada parte por
separado y le pregunta a Home Assistant antes de cambiar algo.

Puedes tener los dos funcionando mientras los comparas, y volver atrás es tan simple como elegir el STT
anterior.

## Pasos

1. Instala el corrector con el bloque del [README](../../README.es.md#instálalo). En `STT_URI` escribe tu
   STT **real** y no el proxy anterior; si no, el texto se corregiría dos veces. Si ambos están en el mismo
   computador y el puerto está ocupado, la instalación sugiere otro.
2. Agrégalo a Home Assistant como una integración Wyoming nueva, sin borrar la anterior.
3. En tu asistente de voz, elige el que termina en **with Command Corrector** y úsalo unos días.
4. Cuando estés conforme, elimina la integración anterior y detén su contenedor.

## Tu archivo de frases

Lo más probable es que ya no lo necesites. El proxy anterior obligaba a escribir las órdenes con todos los
nombres; ahora vienen de Home Assistant.

Te sugerimos empezar sin él. Si echas algo de menos, copia tu archivo en `data/es.yaml` o `data/en.yaml`.
Las secciones antiguas `sentences`, `lists`, `expansion_rules` y `no_correct_patterns` se siguen aceptando.
El registro te dirá qué puedes borrar:

- Las frases con nombres automáticos, como `enciende {name}`, se omiten, porque esas órdenes ya funcionan.
- Las frases que Home Assistant ya tiene están repetidas, y te dice cuántas son.

## Tus opciones

| Antes | Ahora |
|---|---|
| `STT_URI`, `HASS_URI`, `HASS_TOKEN` | Iguales. `./setup` guarda el token en un archivo aparte |
| `URI` | `PORT` en `.env` |
| `LANGUAGE` | `LANGUAGES`, que acepta más de uno. El idioma de cada frase es el que indica Home Assistant |
| `CORRECTION_THRESHOLD` | `thresholds` en tu archivo. Es otra escala, de 0 a 1, y un número más alto corrige **menos**. No copies el valor anterior |
| `CORRECTION_THRESHOLD=0` | `MODE=off` |
| `LIMIT_SENTENCES` | No existe. Lo que no se reconoce sale como llegó, para que tu modelo de lenguaje pueda responder |
| `ALLOW_UNKNOWN` | No existe, por la misma razón |
| `DEBUG_LOGGING` | `LOG_LEVEL=debug`, y `LOG_TRANSCRIPTS=true` para ver las frases |

## Qué vas a notar

Corrige menos frases que no eran órdenes. Es a propósito: con el anterior era fácil que un comentario
terminara apagando algo. A cambio, una frase con varios errores en el mismo nombre puede quedar como estaba.
Si pasa seguido con el mismo, un alias en Home Assistant lo resuelve.
