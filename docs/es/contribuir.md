# Contribuir

[English](../en/contributing.md) · [Volver al inicio](../../README.es.md)

Gracias por querer ayudar. Lo más útil que puedes aportar es una frase que se corrigió mal, o que debió
corregirse, escrita con nombres inventados.

**Nada de una casa real entra al repositorio**: ni nombres, direcciones, tokens, grabaciones o frases. Las
pruebas usan casas inventadas. Lo que quieras probar con la tuya va en `tests/private/`, que Git ignora.

## Probar un cambio

Necesitas [uv](https://docs.astral.sh/uv/), que también se encarga de Python. Un solo comando da formato,
revisa y prueba todo:

```bash
scripts/check --fix
```

Antes de cada commit, este busca datos privados. Si escribes tus propias palabras en
`tests/private/words.txt`, una por línea, también las busca:

```bash
scripts/check-private
```

Para medir qué tan bien corrige:

```bash
uv run python tests/accuracy.py
uv run python tests/accuracy.py --reserved
```

El primero muestra cada fallo. El segundo solo entrega totales, y es a propósito: esas frases están
reservadas para saber la verdad. Si las lees para ajustar el programa, dejan de servir. Los detalles están
en la [explicación de los conjuntos](../../tests/datasets/README.md), en inglés.

Estos necesitan Docker. Las dos primeras líneas prueban la imagen, y la última comprueba los comandos con un
Home Assistant desechable:

```bash
docker build -t wyoming-command-corrector:test .
uv run pytest -m container
uv run pytest -m contract
```

## Reglas que un cambio debe respetar

- Ante un error, una demora o una duda, sale el texto original.
- Una acción nunca se convierte en su contraria.
- Solo cambia el texto final. El audio, los textos parciales y los eventos desconocidos pasan como llegaron.
- Con Home Assistant solo se lee. Están prohibidos los comandos que ejecutan o cambian algo, también en las
  pruebas.
- No se rebajan las metas ni se borran frases difíciles para alcanzarlas.

El código, sus comentarios y los commits se escriben en inglés, con
[Conventional Commits](https://www.conventionalcommits.org/es). Las guías se escriben en español y en inglés,
para personas que usan Home Assistant y no programan.

## Cómo orientarte

El [diseño](../diseno.md) explica las decisiones. En `src/command_corrector`:

| Carpeta | Qué contiene |
|---|---|
| `engine` | Separa la frase, compara y decide. No tiene red ni archivos |
| `languages` | Lo que necesita cada idioma: verbos, sonidos y frases que no son órdenes |
| `catalog` | La foto de la casa y sus índices |
| `hass` | La lectura de Home Assistant |
| `wyoming` | El proxy |
| `user_config` | Los archivos de `data` |
| `service.py` | El orden de los pasos y el tiempo límite |

## Agregar un idioma

1. Copia `languages/es.yaml` con el código del idioma nuevo y traduce su contenido. Los verbos y colores que
   Home Assistant ya publica vienen de sus datos oficiales; escribe solo lo que falte. Presta atención a
   `sounds`, las letras que se confunden en tu idioma, y a `guards`, las frases que parecen una orden y no lo
   son.
2. Agrega el código en `AVAILABLE`, en `languages/__init__.py`.
3. Escribe la plantilla de su archivo en `user_config/templates`.
4. Crea `tests/datasets/<código>` con una casa inventada, al menos 150 órdenes con errores y 150 frases que no
   deben cambiar, y aparta un 30 % **antes** de ajustar algo.
5. Mídelo. Un idioma se publica cuando alcanza las mismas metas que los demás, porque un soporte a medias es
   peor que ninguno.

El motor no debería necesitar cambios. Si tu idioma no se puede expresar con el archivo, abre un issue para
conversarlo.
