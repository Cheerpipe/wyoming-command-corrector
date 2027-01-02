# Diseño de Wyoming Command Corrector

Estado: implementado. Este documento describe lo que hace el programa. Lo que cambió respecto de la propuesta original, y por qué, está en la [sección 20](#20-qué-cambió-al-construirlo).

## 1. Qué problema resolvemos

Cuando le hablas a Home Assistant, un servicio de voz a texto (STT) escribe lo que dijiste. A veces se equivoca en una letra, junta dos palabras o agrega una de más. Para una persona, "ensiende la lus del belador" se entiende perfectamente. Para Home Assistant no significa nada, y la orden termina en un modelo de lenguaje (LLM) o simplemente falla.

Este proyecto se ubica entre Home Assistant y tu STT, y arregla esos errores antes de que Home Assistant lea el texto. La meta es que la mayor cantidad posible de órdenes se resuelva de forma local.

Hay una segunda meta igual de importante: **no inventar órdenes**. Es preferible dejar pasar un error que apagar algo que nadie pidió apagar. Si dices "gracias", tiene que llegar "gracias".

### Lo que hace

- Funciona delante de cualquier STT compatible con Wyoming.
- Aprende solo los nombres de tu casa: entidades, alias, áreas, pisos y frases de tus automatizaciones.
- Corrige órdenes en español y en inglés desde la primera versión.
- Cuando no está seguro, entrega el texto original sin tocarlo.

### Lo que no hace

- No ejecuta órdenes. Solo escribe mejor el texto; quien actúa es Home Assistant.
- No reemplaza a tu agente de conversación. Si usas un LLM, sigue recibiendo lo que no se resolvió localmente.
- No divide órdenes dobles, como "apaga la cocina y enciende el living". Por este camino solo se puede devolver un texto, así que pasan intactas.
- No usa modelos de lenguaje ni de similitud semántica. Para esos modelos "enciende" y "apaga" suelen ser palabras cercanas, y esa es justo la confusión que queremos evitar.

## 2. Principios

Estas ideas mandan sobre el resto del documento. Si una decisión futura choca con alguna, gana el principio.

1. **Nunca empeorar.** Ante un error, una demora o una duda, sale el texto original.
2. **La acción no se adivina.** Encender jamás puede terminar en apagar, ni al revés.
3. **Aproximar por partes, no a ciegas.** Un nombre admite cierta tolerancia; una acción casi ninguna; un número, ninguna.
4. **Transparencia.** Lo único que cambia es el texto final de la transcripción. Todo lo demás pasa como llegó.
5. **Todo se puede explicar.** Cada decisión deja claro qué cambió y por qué.
6. **Lo privado se queda en casa.** Ni el token ni los nombres de tus cosas aparecen en el repositorio, en la imagen o en los registros normales.

## 3. Cómo encaja en Assist

```mermaid
flowchart LR
    V[Satélite de voz] --> HA[Home Assistant]
    HA -- audio --> C[Command Corrector]
    C -- audio --> S[Tu STT]
    S -- texto --> C
    C -- texto corregido --> HA
    HA -. nombres, áreas y cambios .-> C
    C -. "¿entiendes esta frase?" .-> HA
```

Para Home Assistant es un STT más. Se agrega con la integración Wyoming y se elige en el asistente de voz. Conviene activar "Preferir el manejo local de comandos", porque así Home Assistant intenta resolver la orden antes de recurrir a un LLM.

## 4. El recorrido de una frase

```mermaid
flowchart TD
    A[Llega el texto final del STT] --> B{¿La gramática local ya lo entiende?}
    B -- sí --> Z[Sale el texto original]
    B -- no --> C{¿Hay negación, pasado o condición?}
    C -- sí --> Z
    C -- no --> D[Separar en partes y aproximar cada una]
    D --> E{¿Hay una sola respuesta clara?}
    E -- no --> Z
    E -- sí --> F{¿Home Assistant no entendía la original,<br/>y entiende la nueva como se esperaba?}
    F -- no --> Z
    F -- sí --> G[Sale el texto corregido]
```

### 4.1 Mirar primero si ya se entiende

El corrector lleva dentro la gramática oficial, la misma que usa Home Assistant, armada con los nombres de tu casa. Si con ella la frase ya se entiende, no hay nada que corregir y el texto sale intacto en unos milisegundos, sin consultar a nadie. La única excepción son los disparadores con comodines, explicados en la sección 4.5.

Hay frases que solo Home Assistant conoce, como las de `custom_sentences` si no montaste esa carpeta. Por eso, cuando el motor tiene una propuesta, se consultan **la original y la corregida en una sola pregunta**. Si Home Assistant ya entendía la original, gana la original.

La consulta usa el comando `conversation/agent/homeassistant/debug`, que interpreta una frase sin ejecutarla. Revisa los disparadores de frases, las frases personalizadas y las oficiales.

### 4.2 Reglas de bloqueo

Algunas frases se parecen mucho a una orden, pero no lo son: "no apagues la luz", "ya apagué la luz", "recuérdame apagar la luz", "¿está encendida la luz?". Si aparece una de estas señales, el texto pasa intacto.

También importa la forma del verbo. "Apaga la lámpara" es una orden. "Evita apagar la lámpara" no lo es, aunque contenga casi las mismas palabras. Por eso un infinitivo solo cuenta como orden si viene precedido de una fórmula de cortesía conocida, como "puedes" o "me podrías".

### 4.3 Aproximar por partes

Tomemos "ensiende la lus del belador porfa":

| Parte | Lo que llegó | Lo que se entiende |
|---|---|---|
| Acción | ensiende | encender |
| Tipo | lus | luz |
| Nombre | belador | Velador |
| Sobrante | porfa | cortesía, se ignora |

El resultado sería "enciende Velador". Cada parte tiene sus propias reglas:

| Parte | Se compara con | Tolerancia inicial |
|---|---|---|
| Acción | Tabla de verbos y conjugaciones | Exacta o variante fonética. Si dos acciones opuestas son posibles, no se corrige |
| Tipo | luz, lámpara, persiana, escena… | Una letra o variante fonética |
| Nombre | Nombres y alias de tus entidades | Parecido de 80 %; más estricto en nombres de cuatro letras o menos |
| Área y piso | Los que tengas definidos | Parecido de 80 % |
| Valor | Números, porcentajes y colores | Números exactos; colores, una letra |
| Sobrante | Cortesías y muletillas | Una palabra desconocida, solo antes del verbo y con penalización |

**Después del verbo no se ignora ninguna palabra desconocida.** En "apaga la oscilación del ventilador", "oscilación" es justo lo que se pidió, y sin ella la orden apagaría el ventilador. Esa frase sale como llegó. No cuesta nada: ninguna de las frases de prueba dependía de ignorarlas.

Los porcentajes se comprobaron con los conjuntos de frases de la sección 13.

Hay una protección más: **una palabra que ya significa otra cosa no se toma por un nombre parecido**. "Bathroom" y "bedroom" se parecen un 88 %, pero quien dice "bathroom" quiere decir baño, aunque en la casa no haya ninguno. Para eso cada idioma trae una lista de palabras comunes, y además cuentan las que ya existen en tu casa.

El parecido entre nombres se mide de dos formas y se usa la mejor: letra por letra con RapidFuzz y por sonido. La comparación por sonido trata como casi iguales los pares que el STT suele confundir. En español son b/v, s/c/z, ll/y y la h muda. En inglés hay que definirlos aparte, porque los errores son otros.

### 4.4 Elegir, o no elegir

La puntuación de una orden es la de su **parte más débil**, no el promedio. Así, un nombre perfecto no puede tapar una acción dudosa, que es el defecto de comparar frases enteras.

Además, la mejor opción tiene que superar a la segunda por un margen (0,05 al comenzar). Si dos lámparas se parecen demasiado a lo que se escuchó, el texto queda como llegó.

Solo se consideran combinaciones que existen: una acción válida para ese tipo de entidad y, si se menciona un área, que la entidad esté en ella.

### 4.5 Frases completas

Los disparadores de automatizaciones y las frases propias, como "hora de leer", no tienen partes que separar. Se comparan completas, pero con más exigencia: un parecido de al menos 85 % y, además, que cada palabra importante encuentre su pareja. Con eso, dos frases que solo comparten el ritmo o algunas letras, como "está lloviendo" y "estoy leyendo", no se confunden.

#### Disparadores con comodines

Algunos disparadores tienen una parte abierta, como "limpia {area}" o "agrega {producto} a la lista". Home Assistant acepta cualquier cosa en ese lugar. Por eso "limpia la cosina" parece una frase entendida, aunque la automatización reciba un área que no existe.

El corrector trata cada comodín según lo que pueda saber de él:

1. Si se llama `area`, `areas`, `floor`, `name` o una variante conocida, usa los datos de Home Assistant y corrige **solo ese trozo**.
2. Si en tu archivo hay una lista con el mismo nombre, usa esa lista.
3. Si no sabe nada, deja el contenido tal como llegó. No hace falta declararlo ni inventar valores de relleno.

Un comodín desconocido nunca impide cargar los demás disparadores.

### 4.6 Confirmar antes de enviar

La frase armada se consulta con Home Assistant, junto con la original. Debe entenderla, con la acción que se quiso y apuntando a la entidad o al área elegida. Si la respuesta no convence, sale el texto original.

Si Home Assistant no responde, se aplica un criterio más duro: solo se corrige con un parecido de 92 % o más, un único candidato posible y una frase que la gramática oficial instalada en el contenedor reconozca.

### 4.7 Órdenes que dependen de la habitación

"Apaga la luz" o "pon la temperatura a 21" funcionan porque Home Assistant sabe desde qué satélite hablas. El corrector no recibe ese dato, y la consulta podría responder que no entiende una frase que sí es válida.

Por eso, cuando hay acción pero no hay nombre ni área, **nunca se agrega un destino**. Solo se arregla la palabra mal escrita ("apaja la luz" → "apaga la luz") y se comprueba con la gramática oficial local, indicando que habrá una habitación.

### 4.8 Acciones delicadas

En Home Assistant, "abre" seguido del nombre de una cerradura la desbloquea. Una corrección equivocada ahí no es una molestia, es un problema de seguridad.

Por omisión, el corrector **no arma órdenes para desbloquear cerraduras ni para abrir portones, garajes o puertas**. Si el STT las escribió bien, funcionan como siempre. Si las escribió mal, pasan intactas. Quien quiera permitirlo tendrá que activarlo expresamente.

## 5. Arquitectura

El motor de corrección no sabe nada de redes ni de Docker. Recibe un texto y una foto de la casa, y devuelve una decisión. Eso permite probarlo miles de veces por segundo sin levantar nada.

```mermaid
flowchart TB
    subgraph Entrada y salida
        W[wyoming<br/>sesiones y reenvío]
        H[hass<br/>conexión, consultas y eventos]
        F[config<br/>variables y archivos]
    end
    subgraph Núcleo
        P[service<br/>orden de los pasos y tiempo límite]
        M[engine<br/>partes, puntaje y decisión]
        K[catalog<br/>foto inmutable de la casa]
        L[languages<br/>español e inglés]
    end
    W --> P
    P --> M
    P --> H
    H --> K
    F --> K
    M --> K
    M --> L
```

### 5.1 Estructura del repositorio

```text
wyoming-command-corrector/
├── src/command_corrector/
│   ├── cli.py              Arranque, cierre ordenado y comandos
│   ├── checks.py           Los comandos check y explain
│   ├── health.py           El chequeo de salud, lo más liviano posible
│   ├── settings.py         Variables de entorno, validadas al iniciar
│   ├── service.py          Coordina los pasos de una corrección
│   ├── grammar.py          Gramática oficial con los nombres de la casa
│   ├── wyoming/            Sesiones, reenvío e información del STT
│   ├── hass/               Cliente WebSocket, lectura y suscripciones
│   ├── catalog/            Modelos de la casa e índices de búsqueda
│   ├── engine/             Normalizar, separar, puntuar y decidir
│   ├── languages/          es.yaml, en.yaml y su cargador
│   └── user_config/        Lectura y validación de tus archivos
│       └── templates/      Plantillas explicadas: es.yaml y en.yaml
├── tests/
│   ├── unit/  integration/  contract/  container/
│   ├── fakes/              Un STT y un Home Assistant simulados
│   └── datasets/           Frases de prueba con una casa inventada
├── rootfs/                 Servicios de s6-overlay
├── examples/               Compose para usar la imagen publicada
├── docs/                   Documentación en español e inglés
├── setup                   Instalación y actualización guiadas
├── compose.yaml            Construye y ejecuta el corrector
├── .env.example            Todas las opciones, explicadas
├── Dockerfile
└── pyproject.toml
```

### 5.2 La decisión como dato

El motor siempre devuelve el mismo tipo de respuesta, corrija o no:

```python
@dataclass(frozen=True, slots=True)
class Decision:
    original: str
    result: str
    outcome: Outcome      # corregida, ya_entendida, bloqueada, ambigua, sin_candidato…
    score: float | None
    parts: tuple[PartMatch, ...]
    reason: str
    check: Check | None   # lo que la confirmación tiene que demostrar
    only_candidate: bool
    confirmed_by: str
```

El registro, las métricas y las pruebas salen de ahí. No hay una explicación armada aparte que pueda contradecir lo que realmente pasó.

### 5.3 Por qué Python

Python no es el lenguaje más rápido, pero aquí no es el cuello de botella. RapidFuzz está escrito en C++, y en los prototipos la búsqueda tomó menos de un milisegundo. Lo que más demora es consultar a Home Assistant. Además, la gramática oficial y Wyoming tienen sus bibliotecas en Python; usar otro lenguaje obligaría a reescribirlas y a perseguir cada cambio.

## 6. Protocolo Wyoming y streaming

Cada conexión de Home Assistant abre su propia conexión con el STT. Dos tareas trabajan a la vez, una en cada dirección, y reenvían los eventos a medida que llegan.

| Evento | Tratamiento |
|---|---|
| `audio-start`, `audio-chunk`, `audio-stop` | Se reenvían de inmediato, sin acumular |
| `transcribe` | Se reenvía; de forma opcional se agregan los nombres de la casa |
| `transcript-start`, `transcript-chunk`, `transcript-stop` | Se reenvían sin corregir |
| `transcript` | **Es el único texto que se corrige** |
| `describe` / `info` | Se devuelve la información real del STT, con "with Command Corrector" al final del nombre para distinguirlo |
| `error` | Se reenvía, para que Home Assistant no quede esperando |
| Cualquier otro | Se reenvía tal cual, incluso si aparece en una versión futura |

Algunos detalles necesarios para que de verdad sea transparente:

- **No se anuncian capacidades que el STT no tiene.** Streaming, detección de voz, ganancia y reducción de ruido se informan según lo que diga el STT.
- **Los textos parciales no se corrigen.** Pueden cambiar a mitad de una palabra. Desde Wyoming 1.11 cada parcial reemplaza al anterior, y se respeta ese comportamiento.
- **El orden se conserva.** `transcript` sale antes que `transcript-stop`, aunque la corrección tome unos milisegundos.
- **Los cierres se propagan.** Si el STT corta sin transcribir, o no se puede llegar a él, el cliente recibe un error en vez de quedar esperando. Si el cliente se va, se cierra la conexión con el STT.
- **El audio lento frena al emisor.** No se guarda audio sin límite en memoria.

En la versión 2026.12, la integración Wyoming de Home Assistant envía el audio en streaming, pero ignora los textos parciales y espera el definitivo. Reenviarlos deja el proxy preparado para cuando los use, y sirve desde ya a otros clientes.

### Enviar los nombres al STT

Wyoming permite adjuntar una lista de nombres para que el STT los reconozca mejor (`transcript_names`, desde la versión 1.10). Home Assistant todavía no la envía, así que el corrector puede hacerlo. Es la mejora más natural de todas: el error que no se produce no hay que corregirlo.

Lo mismo pasa con las frases, que van en `transcript_terms`. El corrector elige unas pocas de cada automatización, las justas para que aparezcan todas sus palabras, y les suma las que cada persona escriba en `PHRASES`. Así, todo lo que se sabe de la casa está en un solo lugar y el STT solo se ocupa del audio.

Está **desactivado por omisión**, porque si tu STT funciona en la nube, los nombres de tus cosas saldrían de tu casa. `PHRASES` es la excepción: quien la escribe ya decidió enviarla. La documentación lo explica para que cada persona decida. También hay un máximo de nombres, ya que algunos modelos empeoran con listas largas.

## 7. Lo que se obtiene de Home Assistant

| Dato | Para qué sirve |
|---|---|
| Entidades expuestas a Assist | Limitar las correcciones a lo que Assist puede usar |
| Registro de entidades | Alias, área y nombre |
| Registro de dispositivos | Área de las entidades que la heredan de su dispositivo |
| Áreas y pisos | Nombres, alias y relaciones entre ellos |
| Estados | Nombre completo, tipo de dispositivo y funciones disponibles |
| Frases de disparadores | Frases de tus automatizaciones |

**Los nombres se resuelven igual que en Home Assistant.** Dentro de los alias puede venir un valor vacío, que significa "usa aquí el nombre completo". Descartarlo, o usar solo el nombre corto, hace que se corrija hacia algo que Home Assistant no reconoce.

**Los alias valen tanto como el nombre principal.** Se usan los de entidades, áreas y pisos, con estas reglas:

- Se corrige hacia el alias que más se parece a lo que dijiste, sin cambiarlo por el nombre formal. Si dijiste "la cafetela", sale "cafetera", aunque la entidad se llame "Máquina de espresso".
- Si quitaste el nombre principal de los alias en Home Assistant, tampoco se usa aquí.
- Si varias entidades comparten un alias, no se considera una duda: el texto final es el mismo y Home Assistant decide, igual que siempre. Solo hay ambigüedad cuando los candidatos producen **textos distintos**.
- Si el alias de una entidad coincide con el nombre de un área, se respeta lo que Home Assistant responda al confirmar la frase.
- Un alias nuevo o modificado se aplica solo, sin reiniciar.

**Las frases personalizadas** de la carpeta `custom_sentences` no se pueden pedir por la API. Se puede montar esa carpeta en modo de solo lectura. Si no se monta, esas frases siguen funcionando cuando llegan bien escritas, pero no se corrige hacia ellas.

### 7.1 Mantenerse al día

1. Al conectar, se espera a que Home Assistant termine de iniciar y se lee todo.
2. Se arma una foto nueva de la casa en segundo plano y se cambia por la anterior de una sola vez. Mientras tanto se usa la foto previa.
3. Quedan activas las suscripciones a cambios en entidades, dispositivos, áreas, pisos y automatizaciones.
4. Si llegan varios cambios seguidos, se esperan tres segundos y se actualiza una sola vez.
5. Cada quince minutos se hace una revisión completa, por si algún cambio no generó aviso.
6. Si se pierde la conexión, se reintenta con esperas cada vez más largas, hasta un minuto.
7. Si Home Assistant rechaza el token, no se reintenta. Insistir podría hacer que bloquee la dirección del corrector; hay que cambiar el token y reiniciar.

La última foto válida se guarda en `/data/cache`, con permisos solo para el usuario del contenedor. Si reinicias el corrector mientras Home Assistant está apagado, puede seguir trabajando con lo último que supo.

### 7.2 Permisos

Home Assistant exige una cuenta de administrador para leer las entidades expuestas y las frases de disparadores. La documentación recomienda crear un usuario dedicado, de modo que su token se pueda revocar sin afectar nada más. El corrector solo lee e interpreta; nunca llama a servicios ni usa `conversation/process`, que sí ejecuta órdenes. El cliente tiene una lista cerrada de comandos de lectura y rechaza cualquier otro.

### 7.3 Un límite conocido

Una automatización puede hacer una pregunta con `ask_question` y esperar ciertas respuestas. Home Assistant no ofrece una forma de consultar cuáles son, así que el corrector no puede corregir hacia ellas. Si la respuesta llega bien escrita, funciona como siempre.

## 8. Idiomas

El primer lanzamiento incluye **español e inglés**, ambos con el mismo nivel de pruebas. Publicar uno a medias daría una falsa idea de soporte.

El idioma se elige en cada solicitud, según lo que indique Home Assistant. `es-CL` y `es-ES` usan el paquete español; `en-US` y `en-GB`, el inglés. Si llega un idioma sin paquete, el texto pasa intacto.

### 8.1 Qué contiene un paquete

| Contenido | Origen |
|---|---|
| Plantillas, colores, cortesías y sinónimos | `home-assistant-intents`, los datos oficiales |
| Verbos y conjugaciones | Oficiales cuando existen, completados por nosotros |
| Acciones opuestas | Nuestro |
| Reglas fonéticas | Nuestro |
| Bloqueos: negación, pasado, condición, recordatorio | Nuestro |
| Frase final para cada acción | Nuestro, comprobado contra la gramática oficial |

### 8.2 Español e inglés no son simétricos

- En español los datos oficiales ya traen muchos verbos conjugados. En inglés vienen menos, así que esa tabla necesita más trabajo propio.
- El inglés parte los verbos: "turn the lamp **off**". La acción está en la última palabra y no se puede decidir mirando solo el comienzo.
- "On" y "off" son cortas y suenan parecido. Son el par más peligroso del inglés: si no se distinguen con certeza, no se corrige.
- El español distingue "apague" de "apagué" solo por la tilde. Las tildes se ignoran al comparar nombres, pero **se conservan al buscar bloqueos**.

### 8.3 Frases finales comprobadas

Estas frases se validaron contra `home-assistant-intents` 2026.12.1 y hassil 3.13.1, las versiones que usa Home Assistant 2026.12.4:

| Acción | Español | Inglés |
|---|---|---|
| Encender | enciende {nombre} | turn on {name} |
| Apagar | apaga {nombre} | turn off {name} |
| Luces de un área | apaga las luces de {área} | turn off the lights in {area} |
| Escena | activa {nombre} | activate {name} |
| Script | ejecuta {nombre} | run {name} |
| Abrir y cerrar persianas | abre / cierra {nombre} | open / close {name} |
| Brillo | pon el brillo de {nombre} al {valor}% | set {name} brightness to {value}% |
| Color | cambia el color de {nombre} a {color} | set {name} to {color} |
| Volumen | pon el volumen de {nombre} al {valor}% | set {name} volume to {value}% |
| Pausar | pausa {nombre} | pause {name} |
| Aspiradora a su base | devuelve {nombre} a la base | return {name} to base |

Estas once acciones definen el alcance del primer lanzamiento. Preguntas, temporizadores y listas pasan intactas.

## 9. Configuración

Hay dos lugares, cada uno con su propósito. Las **variables de entorno** dicen cómo conectarse y cómo funcionar. Los **archivos** en `/data` contienen tus palabras y frases.

### 9.1 Variables de entorno

| Variable | Obligatoria | Valor inicial | Descripción |
|---|---|---|---|
| `STT_URI` | Sí | | Dirección de tu STT, por ejemplo `tcp://stt:10300` |
| `HASS_URI` | Sí | | Por ejemplo `ws://homeassistant.local:8123/api/websocket` |
| `HASS_TOKEN` | Una de las dos | | Token de larga duración |
| `HASS_TOKEN_FILE` | Una de las dos | | Archivo que contiene el token. Es la opción recomendada |
| `URI` | No | `tcp://0.0.0.0:10310` | Dirección donde escucha el corrector |
| `LANGUAGES` | No | `es,en` | Idiomas que se cargan |
| `MODE` | No | `correct` | `correct`, `observe` u `off` |
| `MAX_DELAY_MS` | No | `500` | Demora máxima que puede agregar una corrección |
| `SEND_NAMES_TO_STT` | No | `false` | Envía al STT los nombres de la casa y las frases de las automatizaciones |
| `MAX_STT_NAMES` | No | `200` | Máximo de nombres enviados |
| `PHRASES` | No | | Más frases para el STT, separadas por comas |
| `ALLOW_SENSITIVE_ACTIONS` | No | `false` | Permite corregir órdenes que abren o desbloquean |
| `HASS_SENTENCES_DIR` | No | | Ruta donde montaste, en solo lectura, la carpeta `custom_sentences` de Home Assistant |
| `DATA_DIR` | No | `/data` | Carpeta de tus archivos |
| `LOG_LEVEL` | No | `info` | Nivel de la consola: `debug`, `verbose`, `info`, `warning` o `error` |
| `LOG_FILE_LEVEL` | No | `off` | Nivel del archivo `logs/command-corrector.jsonl`, dentro de la carpeta de datos |
| `LLM_LOG` | No | `false` | Guarda en `logs/llm.jsonl` las frases que respondió un modelo de lenguaje |

Si falta un dato obligatorio, el contenedor no arranca y explica qué falta y dónde ponerlo.

En modo `observe` el texto sale siempre como llegó, pero queda anotado qué se habría corregido. Es la forma recomendada de probarlo los primeros días. Para ver las frases hay que usar el nivel `verbose`.

### 9.2 Tus archivos

Lo normal debería ser **no necesitar ninguno**. El corrector tiene que ser útil solo con la conexión a Home Assistant, y cada dato que se pueda obtener de ahí no se pide otra vez.

| Necesidad | De dónde sale sin configurar nada |
|---|---|
| Nombres, alias, áreas y pisos | Home Assistant |
| Órdenes habituales y sus variantes | Gramática oficial |
| Colores, números y porcentajes | Gramática oficial |
| Frases de automatizaciones | Home Assistant |
| Frases personalizadas | La carpeta `custom_sentences` de Home Assistant, si se monta |
| Cortesías, bloqueos y sonidos parecidos | Paquete del idioma |

Los archivos quedan para lo que solo tú sabes: una expresión familiar, un error que tu STT repite o un comodín con valores propios. Hay uno por idioma, `/data/es.yaml` y `/data/en.yaml`. Todas sus secciones son opcionales:

| Sección | Para qué sirve |
|---|---|
| `replacements` | Errores que tu STT repite siempre |
| `aliases` | Otros nombres para tus cosas, si no puedes agregarlos en Home Assistant |
| `synonyms` | Otras formas de decir una acción o un tipo de dispositivo |
| `sentences` | Frases completas |
| `lists` | Valores para los comodines de tus disparadores |
| `never_correct` | Palabras que dejan la frase intacta |
| `thresholds` | Qué tan parecido debe ser algo para corregirlo |

**El archivo se explica solo.** Al abrirlo se ve para qué sirve cada sección, cuándo hace falta y un ejemplo listo para adaptar, sin tener que buscar la documentación. Todo viene comentado, así que para el corrector está vacío. Las líneas con `##` son explicaciones, y las que tienen un solo `#` son ejemplos que se activan quitando ese signo y el espacio que le sigue.

Las plantillas ya están escritas: [español](../src/command_corrector/user_config/templates/es.yaml) e [inglés](../src/command_corrector/user_config/templates/en.yaml). Son la única fuente de esos ejemplos, y una prueba automática comprueba que cada uno siga funcionando al descomentarlo.

No hay que confundir estos archivos con la carpeta `custom_sentences`. Esa carpeta pertenece a Home Assistant y ahí se define **qué hace** una frase. El corrector solo la lee, si la montas, para saber que esas frases existen.

Reglas de estos archivos:

- **Pueden estar vacíos o no existir.** Es el caso normal, no un error, y no genera avisos.
- **Se crean solos la primera vez.** Si falta el archivo de un idioma activo, el contenedor copia ahí la plantilla explicada. Nunca modifica uno que ya exista, y si `/data` es de solo lectura, sigue sin crearlo.
- **Se suman a lo oficial**, no lo reemplazan.
- **Se recargan al guardar**, sin reiniciar el contenedor.
- **Un error no bota todo.** Se omite esa entrada, se avisa con el número de línea y el resto se aplica. Si el archivo entero no se puede leer, sigue vigente la versión anterior.
- **Se avisan las contradicciones**: claves repetidas, listas inexistentes o un sinónimo que serviría tanto para encender como para apagar. En ese último caso, la palabra se ignora.
- **Los archivos de `wyoming_rapidfuzz_proxy` siguen sirviendo.** Se aceptan `sentences`, `lists`, `expansion_rules` y `no_correct_patterns`. Gran parte de su contenido ya no hace falta: las frases con nombres automáticos, como `enciende {name}`, se omiten con un aviso, y también se avisa cuántas frases ya tiene Home Assistant.
- **`no`, `on` y `off` son palabras.** YAML suele convertirlas en verdadero o falso; aquí solo `true` y `false` lo son.

El corrector puede escribir bien una frase, pero Home Assistant tiene que saber qué hacer con ella. Una frase nueva necesita un disparador, una frase personalizada o un `out` que Home Assistant ya entienda.

## 10. Contenedor

La imagen parte de `python:3.14-slim` y agrega s6-overlay 3.2. No se usan las imágenes base de Home Assistant porque su propia documentación las reserva para apps de Home Assistant y no las recomienda para otros proyectos Docker.

Con un solo proceso, s6 no es imprescindible, pero ordena bien tres cosas:

1. **Preparación:** revisa la configuración y los permisos de `/data` antes de empezar.
2. **Ejecución:** mantiene vivo el corrector y transmite las señales de apagado.
3. **Cierre:** si el proceso falla cinco veces en un minuto, termina el contenedor con error. Así el problema se ve desde Docker en vez de quedar escondido en un ciclo de reinicios.

Otras decisiones:

- Construcción en dos etapas, para no dejar compiladores en la imagen final.
- El corrector se ejecuta con un usuario sin privilegios. Solo la preparación inicial usa root.
- Compatible con sistema de archivos de solo lectura, salvo `/data` y `/run`.
- Imágenes para `amd64` y `arm64`.
- El chequeo de salud pregunta al propio servicio por Wyoming. Que Home Assistant esté caído no marca el contenedor como enfermo, porque el STT sigue funcionando.
- Dependencias fijadas con sus huellas, para que dos construcciones den lo mismo.

### Instalación guiada

Instalarlo tiene que ser copiar, pegar y responder unas pocas preguntas:

```bash
git clone https://github.com/Cheerpipe/wyoming-command-corrector.git && cd wyoming-command-corrector && ./setup
```

El script `setup` hace todo lo demás. Pregunta solo lo que no puede averiguar, comprueba cada respuesta en el momento y termina con el corrector funcionando:

| Dato | Cómo se obtiene |
|---|---|
| Dirección de Home Assistant | Prueba `homeassistant.local` y la sugiere si responde. Acepta la dirección tal como aparece en el navegador |
| Token | Explica dónde crearlo y lo recibe sin mostrarlo en pantalla |
| Dirección de tu STT | La pregunta y se conecta para confirmar que responde |
| Idiomas | Sugiere el que usa tu Home Assistant |
| Puerto | Sugiere `10310`, u otro si está ocupado |
| Corregir u observar | Sugiere corregir, y explica el modo `observe` |
| Enviar los nombres al STT | Opcional. Sugiere que no, y avisa que salen de la casa si el STT está en la nube |
| Carpeta `custom_sentences` | Opcional. Con Enter se omite |

Al final muestra la dirección y el puerto que hay que ingresar en Home Assistant, y los pasos para elegirlo en el asistente de voz.

Para actualizar, sin volver a responder nada:

```bash
git pull && ./setup --yes
```

El script sigue estas reglas:

- **Se puede ejecutar las veces que quieras.** Si ya hay una configuración, ofrece conservarla. Antes de cambiarla guarda una copia.
- **Nunca toca `data/` ni archivos que Git siga**, así que `git pull` no genera conflictos.
- **El token queda en `secrets/hass_token`**, con permisos solo para tu usuario. No pasa por `.env`, por la pantalla ni por la línea de comandos.
- **Si algo falla, dice qué fue y qué hacer.** Vuelve a preguntar solo el dato que falló.
- **Advierte sobre `localhost`.** Dentro de un contenedor esa palabra apunta al propio contenedor, un error muy común al ingresar la dirección del STT.

### Instalación manual

Quien prefiera hacerlo a mano tiene los mismos archivos que usa el script. `compose.yaml` está en la raíz y lee la configuración desde `.env`:

```bash
cp .env.example .env
mkdir -p data secrets
# Edita .env y guarda tu token en secrets/hass_token
docker compose up -d --build
```

El [`compose.yaml`](../compose.yaml) construye la imagen, publica el puerto, monta `data` y entrega el token como un secreto. Impide además que un proceso del contenedor gane privilegios.

La imagen se construye en tu equipo, de modo que no hace falta ningún registro de imágenes. Cuando haya versiones publicadas, se podrá usar la imagen de GHCR sin clonar el repositorio.

## 11. Versiones

Punto de partida, revisado el 29 de diciembre de 2026:

| Componente | Versión |
|---|---|
| Home Assistant | 2026.12.x |
| Python | 3.14 |
| wyoming | 1.12.0 |
| hassil | 3.13.1 |
| home-assistant-intents | 2026.12.1, la misma de Home Assistant 2026.12.4 |
| RapidFuzz | 4.0.1 |
| aiohttp | 3.14.5 |
| PyYAML | 6.0.5 |
| s6-overlay | 3.2.3.2 |

Dependabot propone las actualizaciones, y cada una debe pasar todas las pruebas. `hassil` y `home-assistant-intents` se actualizan a mano, para mantenerlas iguales a las que usa Home Assistant.

## 12. Requisitos no funcionales

| Tema | Compromiso |
|---|---|
| Demora | El motor decide en menos de 5 ms. El total agregado nunca supera `MAX_DELAY_MS` |
| Disponibilidad | Arranca y transcribe aunque Home Assistant no responda |
| Recuperación | Se reconecta sin intervención |
| Seguridad | Ninguna prueba puede terminar con una acción invertida |
| Privacidad | Token y nombres nunca aparecen en el registro normal |
| Memoria | Objetivo inicial: menos de 150 MB en una casa con 500 entidades expuestas |
| Compatibilidad | Probado contra Home Assistant 2026.12.x real antes de cada versión |
| Mantenimiento | Agregar un idioma no debería exigir cambios en el motor |

**Sobre la demora.** La mayoría de las frases se resuelve sin consultar a nadie, en unos 9 ms. Una corrección hace una sola consulta. Medido contra una casa real, el total fue de 162 ms en la mitad de los casos, 266 ms en el 95 % y 374 ms en el peor. Una segunda medición, a través de una VPN, dio casi lo mismo, salvo una consulta que tardó 2,7 segundos; con el límite activo, esa frase habría salido sin corregir. Con el límite de 300 ms propuesto al comienzo, algunas correcciones buenas se habrían perdido; por eso el valor inicial es 500 ms. Si se cumple el plazo, sale el texto original. La conexión con Home Assistant permanece abierta para no sumar tiempo en cada frase.

## 13. Cómo sabremos que funciona

### 13.1 Tipos de prueba

- **Unitarias:** cada parte del motor por separado.
- **De propiedades:** miles de frases generadas al azar para comprobar lo que jamás debe ocurrir, como invertir una acción o corregir una frase negada.
- **De integración:** un STT y un Home Assistant simulados, con cortes, demoras y eventos desconocidos.
- **De contrato:** un Home Assistant 2026.12.x real en un contenedor, para confirmar que los comandos usados siguen existiendo y responden igual.
- **De contenedor:** la imagen arranca, se apaga bien y no corre como root.

### 13.2 Conjuntos de frases

Cada idioma tendrá su conjunto, basado en una casa inventada:

1. Órdenes bien escritas, que no deben cambiar.
2. Órdenes con errores de letras, sonido y espacios.
3. Órdenes con palabras de más.
4. Frases de disparadores con errores.
5. Conversación común, que no debe convertirse en orden.
6. Disparadores con comodines, conocidos y desconocidos.
7. Frases peligrosas: negaciones, pasado, condiciones, recordatorios y preguntas.

Una parte se reserva y no se mira mientras se ajusta el motor. De lo contrario, terminaríamos afinándolo para aprobar el examen y no para funcionar.

### 13.3 La vara que hay que superar

Los prototipos se midieron con una casa real y errores simulados en español:

| Método | Órdenes correctas | Frases que no debían actuar, pero actuaron |
|---|---|---|
| Proxy anterior | 85 de 114 | 33 de 76 |
| Mejor prototipo | 107 de 114 | 2 de 76 |
| **Motor actual** | **113 de 114** | **0 de 76** |

Con las casas inventadas, y sobre las frases reservadas:

| Medición | Meta | Español | Inglés |
|---|---|---|---|
| Órdenes con errores bien resueltas | 94 % o más | 96,0 % (48 de 50) | 98,1 % (53 de 54) |
| Frases que no debían actuar y actuaron | 2,6 % o menos | 1,8 % (1 de 56) | 0 % (0 de 55) |
| Acciones invertidas | 0 | 0 | 0 |
| Acciones delicadas sin permiso | 0 | 0 | 0 |
| Órdenes bien escritas alteradas | 0 | 0 | 0 |
| Tiempo del motor con 500 entidades, 95 % de los casos | menos de 5 ms | 2,9 ms | 1,2 ms |

Ninguna versión se publica si empeora alguno de los dos números, y las frases peligrosas pesan más que los aciertos. Los errores simulados tampoco bastan: antes de la versión 1.0 habrá un período en modo `observe` con voz real.

## 14. Registro y diagnóstico

Un registro normal dice qué pasó sin revelar qué se dijo:

```text
Corrected: approximate match (91%), confirmed by Home Assistant, 162 ms
No changes: it is not an order: negation, past, condition, reminder or question, 9 ms
No changes: Home Assistant understands it, 9 ms
```

Los mensajes están en inglés, como los de Home Assistant y su comunidad, para que se puedan buscar y compartir. La documentación en español explica cada uno.

Con el nivel `verbose` se agregan la frase que entró, cada paso de la decisión con el momento en que ocurrió, lo que respondió Home Assistant y el texto que salió, todo en un solo mensaje para que dos frases simultáneas no se mezclen. Al arrancar hay un aviso, para que no quede encendido por olvido.

La consola y el archivo tienen niveles independientes, porque sirven para cosas distintas: una se lee en el momento y el otro se analiza después. Por eso el archivo guarda un objeto JSON por línea. Lo escribe otro hilo, para que un disco lento no demore una frase; rota por tamaño, solo lo puede leer su dueño y, si no se puede escribir, el corrector avisa una vez y sigue trabajando.

`LLM_LOG` agrega otro archivo, solo con lo que respondió un modelo de lenguaje. El corrector predice si una frase se entiende, pero quien decide es Home Assistant, que le deja al modelo incluso algunas que entiende. Por eso se espera a que avise quién respondió, en lugar de anotar la predicción. Los avisos llegan por la conexión que ya existe, solo se siguen las conversaciones que empiezan con una frase que salió del corrector, y nada de esto ocurre mientras una frase espera. Si Home Assistant no puede avisar, se anota la predicción y queda marcada como tal.

También hay un comando para probar una frase sin hablar, y otro, `check`, para probar las conexiones:

```bash
docker compose exec command-corrector command-corrector explain "ensiende la lus del belador"
```

## 15. Seguridad y privacidad

### En funcionamiento

- El token se lee al iniciar y se oculta en cualquier mensaje, incluidos los errores.
- Wyoming no tiene contraseña ni cifrado. El puerto debe quedar en la red local y nunca publicarse en internet.
- Si Home Assistant está en otra red, se debe usar `wss://`.
- Los archivos YAML se leen en modo seguro y con un límite de frases generadas, para que una plantilla enorme no agote la memoria.

### En el repositorio

- Nada de una casa real: ni nombres, direcciones, tokens, grabaciones o frases. Los ejemplos y las pruebas usan datos inventados.
- `.gitignore` y `.dockerignore` excluyen configuración local, secretos, audio y datos privados desde el primer día.
- Las pruebas con datos propios van en `tests/private/`, que nunca se sube.
- Un detector de secretos revisa cada cambio, tanto en el equipo local como en GitHub.
- La imagen se construye con una lista explícita de archivos, no copiando toda la carpeta.

## 16. Documentación

La documentación es parte de cada entrega, en español y en inglés. Se escribe para alguien que usa Home Assistant, no para quien programó esto.

| Documento | Responde a |
|---|---|
| `README` | ¿Qué es, me sirve, y qué copio y pego para instalarlo, actualizarlo, detenerlo o desinstalarlo? |
| Instalación | ¿Cómo creo el token, lo agrego a Home Assistant y lo instalo a mano si no quiero usar `setup`? |
| Configuración | ¿Qué hace cada opción y cuándo conviene cambiarla? |
| Cómo funciona | ¿Por qué corrigió esto, y por qué no aquello? |
| Problemas frecuentes | No conecta, no corrige, corrige mal o demora |
| Migración | ¿Cómo paso desde `wyoming_rapidfuzz_proxy`? |
| Contribuir | ¿Cómo pruebo un cambio o agrego un idioma? |

Pautas de redacción:

- Hablar de forma cercana y con frases completas. Explicar el porqué, no solo el paso.
- Evitar los textos telegráficos, las listas interminables y las promesas exageradas.
- Definir una sigla la primera vez que aparece.
- Poner ejemplos que funcionen al copiarlos. Los comandos principales se comprueban automáticamente.
- Contar también las limitaciones.

## 17. Riesgos

| Riesgo | Cómo lo manejamos |
|---|---|
| El comando `debug` de Home Assistant cambia o desaparece | Está aislado en un solo lugar, con pruebas de contrato. Sin él se trabaja con la gramática local y un criterio más estricto |
| Se corrige algo que no era una orden | Bloqueos, margen entre candidatos, confirmación y pruebas de frases peligrosas |
| Los errores reales son distintos de los simulados | Período en modo `observe` antes de la versión 1.0 |
| El inglés resulta más difícil de lo previsto | Se mide por separado y no se publica hasta alcanzar el nivel exigido |
| Home Assistant mejora su propio soporte | Es una buena noticia. Al preguntar primero, el corrector interviene cada vez menos |

Home Assistant 2026.12 ya incluye un mecanismo propio de aproximación, llamado *gazetteer*. Por ahora solo funciona en inglés y solo cuando su agente trabaja sin un LLM. De él tomamos ideas, como separar la frase en partes y rechazar lo ambiguo, pero no su código. Si más adelante aparecen muchas órdenes que no logramos resolver, se podría evaluar como un paso adicional.

## 18. Etapas

1. **Motor y mediciones.** Español e inglés, conjuntos de frases y comparación con el prototipo. Sin red ni Docker. *Si no supera la vara, se revisa el diseño antes de seguir.*
2. **Conexión con Home Assistant.** Lectura, actualización automática, consulta previa y confirmación.
3. **Proxy Wyoming.** Reenvío completo, streaming, cortes y tiempo límite.
4. **Contenedor y documentación.** s6-overlay, imágenes, guías y ejemplos.
5. **Prueba en una casa real** (pendiente). Primero en modo `observe`, después corrigiendo, en paralelo con el proxy anterior y en otro puerto. Volver atrás consiste en elegir de nuevo el STT previo.
6. **Versión 1.0** (pendiente). Publicación con español e inglés.

## 19. Decisiones pendientes

- **App de Home Assistant.** El diseño parte por Docker y no impide empaquetarlo después como app. Falta decidir si entra en la versión 1.0.

## 20. Qué cambió al construirlo

| Propuesta | Lo que se hizo | Motivo |
|---|---|---|
| Preguntar a Home Assistant si entiende la frase y, después, volver a preguntar por la corregida | Mirar primero la gramática local, y hacer una sola consulta con ambas frases | Las frases correctas y la conversación ya no esperan a la red, y una corrección necesita la mitad de las consultas |
| Límite de 300 ms | 500 ms | En una casa real una corrección llegó a tomar 374 ms |
| Un nombre se acepta con un parecido de 80 % | Lo mismo, salvo que la palabra ya signifique otra cosa | "Bathroom" terminaba convertido en "bedroom" |
| Registro en español | Registro y comandos en inglés | Los comparten todas las personas, y el resto del ecosistema está en inglés |
| Reintentar siempre la conexión | No insistir con un token rechazado | Home Assistant puede bloquear la dirección tras varios intentos fallidos |
| Los comandos de lectura del plan | Se agregan `get_config` y `auth/current_user` | El primero dice si Home Assistant terminó de iniciar y su idioma; el segundo, si el usuario es administrador |
| "On" y "off" no se corrigen si hay dudas | Además, "of", "or" y parecidas junto a "turn" nunca se corrigen | Están a la misma distancia de las dos |

También quedó a la vista un límite: el conjunto de frases en español es más difícil en su grupo reservado que en el de ajuste, y ahí hubo una frase que actuó sin deber hacerlo. Está dentro de la meta y se informa tal cual; no se revisó cuál fue, para no ajustar el motor mirando ese grupo.
