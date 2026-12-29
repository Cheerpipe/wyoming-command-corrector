# Wyoming Command Corrector

[English](README.md)

Tu servicio de voz a texto (STT, el que escribe lo que dices) a veces se equivoca en una letra, y
entonces Home Assistant no sabe qué le pediste. Este proyecto se ubica entre los dos y arregla la
frase antes de que Home Assistant la lea. Así, más órdenes se resuelven en tu casa, rápido y sin
pasar por un modelo de lenguaje.

| Lo que escribió tu STT | Lo que recibe Home Assistant |
|---|---|
| ensiende la lus del belador porfa | enciende Velador |
| apaja las luces de la cosina | apaga las luces de Cocina |
| pon el brillo del belador al 40 por ciento | pon el brillo de Velador al 40% |
| no apagues el belador | no apagues el belador |
| gracias | gracias |

Las dos últimas filas importan tanto como las otras. **Cuando no está seguro, no cambia nada.** Una
frase que no es una orden queda como estaba, y "enciende" nunca se convierte en "apaga".

- **Aprende tu casa por su cuenta.** Los nombres, los alias, las áreas, los pisos y las frases de tus
  automatizaciones vienen de Home Assistant, y lo que cambies ahí llega en segundos.
- **Funciona con cualquier STT** que use el protocolo Wyoming, en español y en inglés.
- **Solo lee.** Nunca ejecuta una orden: quien decide qué hacer sigue siendo Home Assistant.
- **Si algo falla, tu voz sigue funcionando.** Pasa el texto original.

## Qué necesitas

- Home Assistant con un asistente de voz que ya funcione. Está probado con la versión 2026.12.
- Un STT compatible con Wyoming, como Whisper, y su dirección.
- Un computador que esté siempre encendido, con **Docker** y **Git**. Tiene que poder conectarse con
  Home Assistant, y Home Assistant con él.

## Instálalo

Copia este bloque en una terminal de ese computador:

```bash
git clone https://github.com/Cheerpipe/wyoming-command-corrector.git && cd wyoming-command-corrector && ./setup
```

Te hace unas pocas preguntas, en inglés, prueba cada respuesta en el momento y deja el corrector
funcionando. Necesita un token para leer tu casa, y te explica dónde crearlo.

Después, en Home Assistant:

1. Entra a **Ajustes → Dispositivos y servicios → Añadir integración → Wyoming Protocol** y escribe
   la dirección y el puerto que apareció al final de la instalación.
2. Entra a **Ajustes → Asistentes de voz**, abre el tuyo y, en **Voz a texto**, elige el que termina
   en **with Command Corrector**.
3. En la misma ventana, activa **Preferir manejar comandos localmente** si usas un modelo de
   lenguaje. Sin eso, el modelo recibe todo y la corrección aporta poco.

Si te arrepientes, vuelve a elegir tu STT anterior. No se cambió nada más.

## Los comandos de siempre

Ejecútalos dentro de la carpeta `wyoming-command-corrector`.

Actualizarlo, sin volver a responder nada:

```bash
git pull && ./setup --yes
```

Ver lo que está haciendo:

```bash
docker compose logs -f
```

Preguntarle por qué corregiría una frase, o por qué no. No se ejecuta nada:

```bash
docker compose exec command-corrector command-corrector explain "ensiende la lus del belador"
```

Detenerlo. Antes elige otro STT en Home Assistant, o te quedarás sin voz:

```bash
docker compose down
```

Desinstalarlo. Después puedes borrar la carpeta, la integración y el token:

```bash
docker compose down --rmi all
```

## Qué puedes esperar

Estos son los resultados con casas inventadas y frases que se dejaron aparte, de modo que el programa
nunca se ajustó mirándolas:

| | Español | Inglés |
|---|---|---|
| Órdenes con errores bien resueltas | 48 de 50 | 53 de 54 |
| Frases que no debían hacer nada y algo hicieron | 1 de 56 | 0 de 55 |
| Órdenes convertidas en la contraria | 0 | 0 |

Son errores escritos, no grabaciones, así que tus números serán distintos. Si prefieres mirarlo antes
de confiar, elige el modo `observe` al instalarlo: no cambia nada y anota en el registro cuándo habría
corregido algo.

Hay cosas que no hace:

- No corrige órdenes que abren o desbloquean puertas, portones o garajes, salvo que lo permitas.
- No separa dos órdenes en una frase, como "apaga la cocina y enciende el living".
- No toca preguntas, temporizadores ni listas de compras.
- Una corrección agrega algo de demora: cerca de un sexto de segundo en nuestras pruebas y nunca más
  de medio segundo. Con las frases que ya venían bien es de alrededor de una centésima.

## Para saber más

- [Instalación](docs/es/instalacion.md): el token, Home Assistant y cómo instalarlo a mano.
- [Configuración](docs/es/configuracion.md): todas las opciones y tus propias palabras.
- [Cómo funciona](docs/es/como-funciona.md): por qué corrigió esto y no aquello.
- [Problemas frecuentes](docs/es/problemas.md): no conecta, no corrige o demora.
- [Migración](docs/es/migracion.md): si vienes de `wyoming_rapidfuzz_proxy`.
- [Contribuir](docs/es/contribuir.md): probar un cambio o agregar un idioma.

El [diseño](docs/diseno.md) y el [plan](docs/plan.md) explican las decisiones de fondo. El proyecto se
escribió con mucha ayuda de inteligencia artificial, y se prueba en consecuencia.
