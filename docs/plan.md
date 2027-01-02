# Plan de implementación

Este documento explica cómo construir lo que describe el [diseño](diseno.md). El diseño dice qué debe hacer el corrector y por qué. Aquí está el orden de trabajo, lo que ya aprendimos con los prototipos y cómo saber que cada parte quedó bien.

Si ambos documentos se contradicen, manda el diseño. Si la realidad contradice al diseño, se corrige el diseño en el mismo commit y se explica el motivo.

## 1. Forma de trabajar

Se implementa todo de corrido, en la rama `feat/initial-implementation`, con commits intermedios. Cada commit debe:

- representar un avance que se entienda por sí solo;
- pasar el formato, los tipos y todas las pruebas que existan hasta ese momento;
- incluir las pruebas de lo que agrega;
- tener un mensaje claro en inglés, con el estilo de Conventional Commits.

El código, los nombres y los comentarios van en inglés. La documentación para usuarios va en español y en inglés.

Herramientas: `uv` para dependencias, `ruff` para formato y revisión, `mypy` en modo estricto, `pytest` con `pytest-asyncio` e `hypothesis` para las pruebas de propiedades.

## 2. Lo que ya existe

| Archivo | Contenido |
|---|---|
| `docs/diseno.md` | El diseño completo |
| `src/command_corrector/user_config/templates/` | Plantillas explicadas de `es.yaml` y `en.yaml`, con cada ejemplo comprobado |
| `.gitignore` y `.dockerignore` | Protección de datos privados |
| `tests/private/prototype/` | Prototipo y mediciones con datos de una casa real. Existe solo en el equipo de desarrollo y Git lo ignora |

La carpeta privada es material de consulta. **Nada de ella se copia a un archivo que Git siga**, ni siquiera un nombre suelto en una prueba o un comentario.

- `bench/real5.py` contiene el mejor prototipo, en la función `m_tol`. Sirve para entender las reglas, no como base de código.
- `data/tests5.json` tiene las 114 órdenes de la última medición. Cada elemento es `[nivel de error, frase, acción, entidades válidas, frase correcta]`.
- Las 76 frases que no deben actuar están en ese mismo script: 40 en `NEG` y 36 que se arman con la lista `H`.
- `data/snap.json` es una foto de la casa: entidades, alias, áreas y disparadores.
- `data/es.yaml` es una configuración del proxy anterior, útil para probar la compatibilidad.

## 3. Lo que aprendimos con el prototipo

Estas lecciones costaron varias rondas de pruebas. Conviene partir desde ellas.

1. **Comparar frases completas falla.** Una acción opuesta cambia pocas letras y el nombre pesa mucho más. La acción se decide aparte y los candidatos se filtran por ella antes de medir parecidos.
2. **Bajar el umbral no arregla nada.** Con umbrales bajos, frases de conversación terminan convertidas en órdenes. Por eso cada parte tiene su propia exigencia.
3. **Los bloqueos necesitan ver las tildes.** "apague" y "apagué" quedan iguales al quitarlas. Primero se revisan los bloqueos sobre el texto original y después se normaliza.
4. **El infinitivo es ambiguo.** Solo cuenta como orden si las palabras anteriores son de cortesía. Lo mismo vale para el subjuntivo sin una petición clara.
5. **Las palabras sobrantes al final son frecuentes.** Se permite quitar hasta dos, con una penalización de 0,04 por cada una. No conviene mantener una lista cerrada de muletillas.
6. **"cuando", "hasta", "en una hora" y "a las" cambian el sentido.** Son órdenes con condición o plazo, y corregirlas haría que se ejecuten de inmediato.
7. **Hay que descartar combinaciones imposibles.** Quitar los nombres en áreas donde no están redujo 231.094 frases a unas 2.000 claves y eliminó errores.
8. **Quitar artículos y tildes ayuda mucho al comparar nombres**, pero el texto de salida siempre usa el nombre o alias original.
9. **El nombre que muestra la entidad no siempre es el que usa Assist.** Un alias nulo significa "nombre completo", que se obtiene de `friendly_name`. Una lista vacía significa que no tiene ningún nombre utilizable.

Los números de partida fueron 107 de 114 órdenes correctas y 2 de 76 frases que actuaron sin deber hacerlo. En ellos, Home Assistant ya aceptaba parte de las frases sin corrección, así que se mide el recorrido completo y no solo el motor.

## 4. Contrato con Home Assistant

Comandos WebSocket revisados en el código de la versión 2026.12:

| Comando | Uso |
|---|---|
| `homeassistant/expose_entity/list` | Entidades expuestas. Se filtran las que tienen `conversation` activo. Pide administrador |
| `config/entity_registry/get_entries` | Alias, área y dispositivo. Recibe `entity_ids` |
| `config/device_registry/list` | Área de los dispositivos |
| `config/area_registry/list` y `config/floor_registry/list` | Nombres y alias |
| `get_states` | `friendly_name`, clase de dispositivo y funciones |
| `conversation/sentences/list` | Frases de disparadores, en `trigger_sentences`. Pide administrador |
| `conversation/agent/homeassistant/debug` | Interpreta sin ejecutar |
| `conversation/chat_log/subscribe_index` | Avisa cuando empieza una conversación, con la frase que la inició. Solo con `LLM_LOG`. Pide administrador |
| `conversation/chat_log/subscribe` | Lo que se dice en una conversación y qué agente responde. `updated` también llega a mitad de una respuesta, así que no indica el final. Solo con `LLM_LOG`. Pide administrador |
| `subscribe_events` | Avisos de cambios en registros y automatizaciones |

El comando `debug` recibe `sentences` (lista), `language` y, de forma opcional, `device_id`. Devuelve `results`, en el mismo orden:

- `null` si no reconoció nada;
- `match`, verdadero solo si todo coincidió. **Puede venir un resultado con `match` falso**, que es apenas la opción más cercana y no cuenta como entendido;
- `source`: `trigger`, `custom` o `builtin`;
- `sentence_template`, que permite saber si un disparador tenía comodines;
- `intent`, `slots` y `targets`. Los disparadores no traen estos tres campos.

Para confirmar una frase armada por el motor se exige `match`, la intención esperada y que `targets` incluya la entidad o el área elegida. Para un disparador se exige que `sentence_template` sea el que se quiso alcanzar.

Está **prohibido** usar `conversation/process`, `call_service` o cualquier comando que modifique algo, también en las pruebas. El cliente debe tener una lista cerrada de comandos permitidos, y una prueba que lo compruebe.

## 5. Pasos y commits

### Paso 1. Base del proyecto

Commits sugeridos:

- `docs: add design, implementation plan and config templates`
- `chore: set up project tooling and CI`

Incluye `pyproject.toml`, `uv.lock`, estructura de carpetas, configuración de herramientas, GitHub Actions para revisar y probar, y un detector de secretos.

**Queda bien cuando** un clon nuevo se instala y pasa las revisiones con un solo comando documentado.

### Paso 2. Conjuntos de frases e instrumento de medición

- `test: add invented home and phrase datasets for es and en`
- `test: add accuracy harness`

Va antes que el motor, para no escribir las pruebas mirando la solución. Se inventa una casa por idioma, con al menos 40 entidades, alias compartidos, nombres parecidos entre sí, pisos, una cerradura, un garaje y disparadores con y sin comodines.

Cada idioma tendrá como mínimo 150 órdenes con errores y 150 frases que no deben cambiar, repartidas entre las categorías del diseño (sección 13.2). Un 30 % se reserva en un archivo aparte y no se usa para ajustar.

El instrumento informa, por idioma y categoría: órdenes correctas, textos dejados intactos, acciones invertidas, destinos equivocados y frases convertidas en orden. Usa como juez la gramática oficial con la casa inventada, de modo que funcione sin red.

**Queda bien cuando** el instrumento mide un corrector que no hace nada y entrega un punto de partida creíble.

### Paso 3. Idiomas y motor

- `feat(languages): add Spanish and English packs`
- `feat(catalog): add immutable home snapshot and indexes`
- `feat(engine): add normalization, guards and part matching`
- `feat(engine): add scoring, ambiguity checks and rendering`

El motor es puro: sin red, sin archivos, sin reloj y sin estado global. Los verbos oficiales salen de `home-assistant-intents`, no se copian a mano.

El inglés necesita atención especial: verbos partidos ("turn the lamp off"), "on" y "off" como par peligroso y sus propias reglas de sonido.

**Queda bien cuando** se cumplen las metas de la sección 6 y las pruebas de propiedades confirman que nunca se invierte una acción ni se corrige una frase bloqueada.

### Paso 4. Archivos del usuario

- `feat(config): load, validate and hot-reload user files`

Incluye las siete secciones, las claves del proxy anterior, la creación de plantillas en `/data` y los avisos con número de línea. PyYAML acepta claves repetidas sin avisar, por lo que hace falta un cargador propio que las detecte.

Los editores suelen guardar reemplazando el archivo. La recarga debe funcionar también en ese caso y dentro de un volumen de Docker, donde los avisos del sistema de archivos no siempre llegan. Revisar el contenido cada pocos segundos es suficiente.

**Queda bien cuando** un archivo con una entrada mala aplica las demás, y uno ilegible conserva la configuración anterior.

### Paso 5. Home Assistant

- `feat(hass): add read-only WebSocket client`
- `feat(hass): build and refresh the home snapshot`
- `feat(service): orchestrate checks, correction and confirmation`

Incluye reconexión, espera a que Home Assistant termine de iniciar, agrupación de cambios, revisión periódica, caché en disco y tiempo límite total. El motor trabaja fuera del ciclo principal si una operación puede tomar más de unos milisegundos, como reconstruir los índices.

**Queda bien cuando** las pruebas con un Home Assistant simulado cubren arranque sin conexión, cortes, respuestas lentas, token rechazado y un disparador con comodín desconocido.

### Paso 6. Proxy Wyoming

- `feat(wyoming): add transparent full-duplex proxy`
- `feat(wyoming): support streaming transcripts and name hints`

El STT puede responder antes de recibir `audio-stop`, así que ambas direcciones deben leerse al mismo tiempo. Los eventos se reenvían con sus datos y contenido binario completos, sin convertirlos a clases que descarten campos desconocidos.

**Queda bien cuando** hay pruebas de audio intacto byte a byte, evento desconocido, respuesta anticipada, parciales, orden entre `transcript` y `transcript-stop`, cierre sin respuesta, cliente que se va y varias sesiones a la vez.

### Paso 7. Contenedor

- `feat(docker): add s6-overlay image with health check`
- `ci: build multi-arch images`

La publicación en GHCR se activa solo con una etiqueta de versión. Hay que verificar las huellas de s6-overlay al descargarlo.

**Queda bien cuando** la imagen construida funciona de punta a punta con un STT simulado, no corre como root, responde al chequeo de salud, se apaga limpiamente en menos de diez segundos y arranca con un `/data` vacío, uno de solo lectura y sin Home Assistant.

### Paso 8. Instalación guiada

- `feat(setup): add guided install and update script`

El script se llama `setup`, está en la raíz y sigue lo descrito en la sección 10 del diseño. Lo acompañan `compose.yaml` y `.env.example`.

Hay un modelo probado en el proyecto público `Cheerpipe/open-brew-by-weight-companion`: su archivo `setup` y su prueba `tests/test_setup.py`, que usa un Docker simulado. Conviene mantener el mismo estilo de mensajes, preguntas con sugerencia entre corchetes, opción `--yes`, copia en `.env.bak` y verificación final. No hace falta su parte de redes: aquí basta un puerto publicado.

Detalles a cuidar:

- Debe funcionar en Linux y en macOS, cuyo Bash es la versión 3.2.
- Las comprobaciones de Home Assistant y del STT se hacen **desde el contenedor**, con un comando `command-corrector check`. Que respondan al equipo no garantiza que el contenedor los alcance.
- `check` indica con códigos distintos qué falló: dirección, token inválido, usuario sin permisos de administrador o STT. Así `setup` vuelve a preguntar solo eso.
- Con `--yes` no pregunta nada. Si falta un dato sin valor sugerido, termina y dice cuál es.
- El usuario sin privilegios del contenedor puede no tener permiso para leer un token con acceso `0600`. La preparación de s6, que corre como root, lo entrega al proceso con los permisos justos. Lo mismo vale para el dueño de `/data`.

**Queda bien cuando** hay pruebas de instalación nueva, repetición, actualización con `--yes`, token malo, STT que no responde, puerto ocupado y falta de Docker. También se comprueba que el token no aparece en la salida, en `.env` ni en `docker inspect`.

### Paso 9. Documentación

- `docs: add user guides in Spanish and English`

El README empieza por lo que la gente busca: qué hace, con un ejemplo de antes y después, qué se necesita y un bloque para copiar y pegar que lo deja instalado. Luego, bloques igual de directos para actualizar, ver el registro, detener y desinstalar. Las explicaciones largas van en `docs/`.

Incluye los siete documentos de la sección 16 del diseño y `examples/`. Se escribe para una persona que usa Home Assistant: frases completas, tono cercano, explicaciones y límites honestos. Sin textos telegráficos ni promesas.

**Queda bien cuando** alguien puede instalarlo copiando solo los bloques del README, y cada comando y ejemplo se probó de verdad.

### Paso 10. Revisión final

- `test: add contract tests against Home Assistant`
- `chore: final review fixes`, solo si hace falta

Se levanta Home Assistant 2026.12.x en un contenedor desechable para comprobar los comandos de la sección 4. Se repasa el diseño punto por punto y se busca información privada en todo el historial de la rama.

## 6. Metas

| Medición, por idioma y sobre las frases reservadas | Meta |
|---|---|
| Órdenes con errores bien resueltas | 94 % o más |
| Frases que no debían actuar y actuaron | 2,6 % o menos |
| Acciones invertidas | 0 |
| Acciones delicadas armadas sin permiso | 0 |
| Órdenes bien escritas alteradas | 0 |
| Tiempo del motor, con 500 entidades | Menos de 5 ms en el 95 % de los casos |
| Memoria, con 500 entidades | Menos de 150 MB |

Los dos primeros valores equivalen al mejor prototipo; el resultado esperado es superarlos. Si no se alcanzan, se sigue con los demás pasos, pero el resultado real se informa con claridad y no se presenta como listo para publicar. **Nunca se rebajan las metas, se borran frases difíciles ni se ajusta el motor mirando el grupo reservado.**

Cuando está disponible `tests/private/`, también se mide con esas 114 y 76 frases. Para que la comparación sea justa, el prototipo y el motor nuevo deben evaluarse con el mismo juez.

## 7. Lo que depende de una persona

Estos puntos no detienen la implementación. Si falta algo, se deja preparado y se informa.

- **Token de Home Assistant.** Si existe `secrets/hass_token`, se puede usar para medir contra la casa real, siempre en modo lectura. Nunca se muestra ni se registra.
- **Correo de los commits.** Antes del primero, conviene usar en este repositorio la dirección `noreply` de GitHub, para no publicar una personal.
- **Prueba con voz real**, en modo `observe`.
- **Licencia.** Apache 2.0, la misma de Home Assistant. Se decidió el 29 de diciembre de 2026.
- **Subir la rama, abrir un pull request, publicar imágenes o hacer público el repositorio.**

## 8. Terminado significa

- [ ] Los diez pasos están completos y cada uno tiene sus commits.
- [ ] Todas las revisiones y pruebas pasan desde un clon limpio.
- [ ] Las metas se cumplen, o las diferencias están informadas con números.
- [ ] La imagen se probó de punta a punta, no solo se construyó.
- [ ] `./setup` funciona en un clon limpio, tanto para instalar como para actualizar.
- [ ] El diseño y la documentación describen lo que realmente se hizo.
- [ ] No hay nombres, direcciones, tokens, grabaciones ni frases de una casa real en ningún commit.
