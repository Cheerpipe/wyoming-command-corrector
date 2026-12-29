# Cómo funciona

[English](../en/how-it-works.md) · [Volver al inicio](../../README.es.md)

Esta página ayuda a entender por qué corrigió una frase y otra no. Para verlo con las tuyas, usa
`explain`. Le consulta a tu Home Assistant, pero no ejecuta nada:

```bash
docker compose exec command-corrector command-corrector explain "ensiende la lus del belador porfa"
```

```text
Heard:   ensiende la lus del belador porfa
Result:  enciende Velador
Reason:  Corrected: approximate match (97%), confirmed by Home Assistant
  action: ensiende -> enciende (97%)
  name: belador -> Velador (99%)
  type: luz -> luz (99%)
Home Assistant: HassTurnOn, for light.velador
```

El programa escribe en inglés. *Heard* es lo que se escuchó; *Result*, lo que sale; *Reason*, el motivo.
Debajo aparece cada parte de la frase, con su parecido.

## El recorrido de una frase

1. Home Assistant envía el audio, que pasa a tu STT a medida que llega, sin esperar el final. De vuelta
   viene el texto.
2. **¿Ya se entiende?** El corrector lleva la misma gramática que Home Assistant, con los nombres de tu
   casa. Si entiende la frase, el texto sale intacto. Esto toma alrededor de una centésima de segundo.
3. **¿De verdad es una orden?** "No apagues la luz", "ya apagué la luz" o "recuérdame apagar la luz" se
   parecen mucho a una, y no lo son. Salen intactas.
4. **¿Qué se quiso decir?** La frase se separa en partes (acción, nombre, área, valor) y cada una se
   compara por su cuenta.
5. **¿Home Assistant está de acuerdo?** La frase nueva se envía a Home Assistant, que responde qué haría
   con ella, sin hacerlo. Si no haría lo que se quiso, con el dispositivo correcto, sale la original.

## Por qué por partes

"Enciende la lámpara" y "apaga la lámpara" se parecen mucho letra por letra y significan lo contrario.
Comparar frases enteras termina, tarde o temprano, en ese error. Por eso cada parte tiene sus exigencias:

- **La acción** casi no admite errores: solo palabras que suenan parecido y que no podrían ser la
  contraria.
- **Un nombre** admite algunos, cerca de una letra de cada cinco. Los nombres cortos, menos.
- **Un número** no admite ninguno.

El puntaje de una frase es el de su **parte más débil**. Un nombre perfecto no puede tapar una acción
dudosa. Si dos de tus dispositivos se parecen casi lo mismo a lo que se escuchó, no elige: el texto queda
como estaba.

## Cosas que pueden sorprenderte

**El resultado es más corto que lo que dijiste.** De "ensiende la lus del belador porfa" sale "enciende
Velador". Lo que importa es que Home Assistant haga lo mismo.

**"Apaja la luz", sin habitación, nunca recibe una.** Home Assistant sabe a qué aparato le estás
hablando; el corrector no. Arregla la palabra mal escrita y no agrega nada.

**Las órdenes para abrir o desbloquear quedan como llegaron.** Un error ahí es un problema de seguridad.
Puedes [permitirlo](configuracion.md#cuándo-conviene-cambiarlas).

**La parte abierta de una automatización queda como la dijiste.** En "agrega {producto} a la despensa"
nadie sabe qué productos existen, así que no se tocan. Si la parte se llama `{area}` o `{name}`, sí se
corrige, con los nombres de tu casa. Para las demás, puedes escribir los valores en `lists`.

**"Quiero dormir" no activa tu automatización "a dormir".** Pedirla sí funciona: de "¿me haces el favor de
limpiar la cocina?" sale "limpia la cocina". Contar un deseo o decir "hay que limpiar" no es pedirlo.

**En inglés, "turn of the lamp" no se corrige.** "Of" está tan cerca de "on" como de "off". Nadie puede
saber cuál dijiste, así que no adivina.

## Qué sabe de tu casa

Los nombres, alias, áreas y pisos de lo que **expones a Assist**, y las frases de tus automatizaciones. Un
alias vale tanto como el nombre principal, y si dijiste el alias, sale el alias.

Está atento a los cambios, de modo que un nombre nuevo queda listo unos segundos después de guardarlo, y
cada quince minutos revisa todo. La última versión se guarda en `data/cache`, así puede seguir corrigiendo
si Home Assistant tarda en iniciar. En ese caso es más estricto: sin nadie que confirme, solo corrige lo
que está muy claro.

## Límites conocidos

- Las respuestas a una automatización que te pregunta algo (`ask_question`) no se pueden corregir, porque
  Home Assistant no dice cuáles espera. Si llegan bien escritas, funcionan.
- Los textos parciales, que algunas pantallas muestran mientras hablas, pasan como están. Solo se corrige
  el texto final.
- Las correcciones se midieron con errores escritos. Los que provoque tu voz pueden ser otros.
