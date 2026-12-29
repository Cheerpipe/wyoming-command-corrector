# Problemas frecuentes

[English](../en/troubleshooting.md) · [Volver al inicio](../../README.es.md)

Empieza por estos dos. El primero prueba las conexiones; el segundo muestra qué está pasando:

```bash
docker compose exec command-corrector command-corrector check
docker compose logs --tail 50
```

Los mensajes están en inglés; aquí se explica qué significan.

## No conecta

**`Home Assistant cannot be reached`: no se puede llegar a Home Assistant.** Abre esa misma dirección en un
navegador. Si ahí funciona y aquí no, la culpa suele ser del nombre: los que terminan en `.local` muchas
veces no existen dentro de un contenedor. Usa la dirección IP. `localhost` tampoco sirve, porque dentro de
un contenedor significa el propio contenedor.

**`Home Assistant answers, but it rejects the token`: responde, pero rechaza el token.** El token se eliminó
o está incompleto. Crea otro y ejecuta `./setup`; solo vuelve a preguntar lo que falla. Después de un
rechazo el corrector deja de intentar, para que Home Assistant no bloquee su dirección. Vuelve a probar
cuando lo reinicies.

**`its user is not an administrator`: el usuario no es administrador.** Home Assistant solo entrega los
nombres a los administradores. Actívalo en **Ajustes → Personas**, o usa el token de otro usuario.

**`The speech-to-text cannot be reached`: no se puede llegar al STT.** Revisa que esté funcionando y que el
puerto sea el de Wyoming, normalmente 10300.

**Home Assistant no logra conectar al agregar la integración.** Ahora es Home Assistant el que no llega al
computador del corrector. Revisa que escribiste la dirección de ese computador y no `localhost`, que su
cortafuegos permite el puerto 10310 y que ambos están en la misma red. Una VPN muchas veces funciona en un
solo sentido.

## No escucha nada, o da un error

Elige tu STT de siempre en **Ajustes → Asistentes de voz**. Si ese también falla, el problema está ahí. Si
solo falla con el corrector, `check` dirá qué conexión falta.

## No corrige

Pregúntale con la frase exacta:

```bash
docker compose exec command-corrector command-corrector explain "la frase"
```

| Dice | Significa |
|---|---|
| `nothing in the home is close enough` | Ningún dispositivo o área se parece lo suficiente. ¿Está expuesto a Assist? Si lo llamas de otra forma, agrega un alias en Home Assistant |
| `it is not an order` | Tiene una negación, un pasado, una condición, un recordatorio o una pregunta |
| `it would open or unlock something` | Mira [`ALLOW_SENSITIVE_ACTIONS`](configuracion.md#cuándo-conviene-cambiarlas) |
| `Home Assistant understands it` | No había nada que corregir |
| `the result would not do what was asked` | Encontró algo, pero Home Assistant no habría hecho lo que querías |
| `it was taking too long` | Mira más abajo, en "Demora" |
| `the home is not known yet` | Todavía no ha podido leer Home Assistant ni una vez |
| `there is no pack for this language` | Solo hay español e inglés, y tienen que estar en `LANGUAGES` |

Si tu STT siempre escribe la misma palabra mal, anótala en `replacements`, en
[tu archivo](configuracion.md#tus-palabras).

Si `explain` la corrige pero tu asistente no, mira qué STT está elegido en **Ajustes → Asistentes de voz**
y revisa que `MODE` sea `correct`.

Para ver lo mismo con todo lo que dices, usa por un tiempo el nivel `verbose` del
[registro](configuracion.md#el-registro).

## Corrige bien, pero responde el modelo de lenguaje

Activa **Preferir manejar comandos localmente** en tu asistente de voz. Sin eso, Home Assistant le envía
todo al modelo.

## Corrige lo que no debería

Primero, `explain` te mostrará qué confundió con qué. Después, de lo más simple a lo más drástico:

- Agrega un alias en Home Assistant, si estabas llamando a algo de otra forma.
- Escribe la palabra en `never_correct`, si quieres que esas frases queden tranquilas.
- Sube un poco `thresholds`.

Una orden que haga lo contrario de lo que dijiste sería un error grave. Por favor repórtalo, con nombres
inventados en vez de los tuyos.

## Demora

El registro dice cuánto tomó cada frase. Una corrección le pregunta una vez a Home Assistant, así que casi
todo el tiempo es de Home Assistant y de la red. Si ves seguido `it was taking too long`, sube
`MAX_DELAY_MS`. Si el total es lento pero el registro muestra pocos milisegundos, la demora está en tu STT.

## El contenedor se detiene

Lo hace a propósito en dos casos, y en ambos el registro explica el motivo: una opción está mal, o el
programa falló cinco veces en un minuto.

```bash
docker compose logs --tail 20
```
