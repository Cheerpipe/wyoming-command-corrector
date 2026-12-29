# Instalación

[English](../en/installation.md) · [Volver al inicio](../../README.es.md)

El camino corto está en el [README](../../README.es.md): un bloque para copiar, y `./setup` hace el
resto. Aquí se explica cada parte, y cómo hacerlo a mano si lo prefieres.

## Dónde instalarlo

Sirve cualquier computador que esté siempre encendido: un servidor casero, un NAS o una Raspberry Pi
con sistema de 64 bits. Las imágenes son para `amd64` y `arm64`. El corrector usa cerca de 50 MB de
memoria.

Tienen que funcionar dos conexiones: desde ese computador hacia Home Assistant, y **desde Home
Assistant hacia ese computador**. La segunda se olvida con facilidad. Un notebook conectado por VPN,
por ejemplo, puede ver a Home Assistant sin que Home Assistant lo vea a él.

También funciona en un Mac o en Windows con Docker Desktop, pero cuando ese computador se suspenda, tu
asistente de voz dejará de responder.

## El token

El corrector lee los nombres de tus dispositivos con un token de acceso de larga duración. Home
Assistant solo entrega esa información a los administradores, así que el token tiene que ser de uno.

Puedes usar tu propio usuario, aunque te sugerimos crear uno solo para esto. Así podrás eliminarlo
algún día sin afectar nada más:

1. En Home Assistant, entra a **Ajustes → Personas → Añadir persona**. Permítele iniciar sesión y
   activa **Administrador**.
2. Inicia sesión con ese usuario, por ejemplo en una ventana privada.
3. Haz clic en su nombre, abajo a la izquierda, y abre la pestaña **Seguridad**.
4. En **Tokens de acceso de larga duración**, elige **Crear token**, ponle un nombre y cópialo. Solo
   se muestra una vez.

El token de un administrador puede hacer cualquier cosa en tu Home Assistant, así que cuídalo como una
contraseña. El corrector se limita a sí mismo: tiene una lista cerrada de comandos que solo leen, y una
prueba que lo comprueba. `./setup` guarda el token en `secrets/hass_token`, que solo tu usuario puede
leer. Nunca queda en la imagen, en `.env` ni en el registro.

## Agrégalo a Home Assistant

1. Entra a **Ajustes → Dispositivos y servicios → Añadir integración** y busca **Wyoming Protocol**.
2. Escribe la dirección del computador y el puerto, que es 10310 si no lo cambiaste. No uses
   `localhost`.
3. Entra a **Ajustes → Asistentes de voz** y abre tu asistente.
4. En **Voz a texto**, elige el que tiene el nombre de tu STT de siempre y termina en **with Command
   Corrector**.
5. Si usas un modelo de lenguaje, activa **Preferir manejar comandos localmente**.

Home Assistant lee los datos del STT solo al cargar la integración. Si cambias tu STT por otro, vuelve
a cargarla.

## Instálalo a mano

`./setup` usa los mismos archivos que usarías tú. Descarga el proyecto y prepáralos:

```bash
git clone https://github.com/Cheerpipe/wyoming-command-corrector.git
cd wyoming-command-corrector
cp .env.example .env
mkdir -p data secrets
```

Abre `.env` y completa `STT_URI` y `HASS_URI`; el archivo explica cada opción, en inglés. Guarda tu
token en `secrets/hass_token` con cualquier editor de texto, y protégelo:

```bash
chmod 600 secrets/hass_token
```

Inícialo y comprueba las conexiones desde el contenedor:

```bash
docker compose up -d --build
docker compose exec command-corrector command-corrector check
```

## Usa una imagen publicada

Cuando haya versiones publicadas, podrás usarlas sin descargar el proyecto. El
[ejemplo](../../examples/compose.yaml) muestra cómo. Todavía no hay ninguna, así que por ahora la
imagen se construye en tu computador, lo que toma uno o dos minutos.

## Seguridad

- El protocolo Wyoming no tiene contraseña ni cifrado. Mantén el puerto en tu red local y nunca lo
  abras a internet.
- Si Home Assistant está en otra red, usa una dirección `https://`.
- El programa funciona sin privilegios. Solo el primer paso, que prepara el token y la carpeta de
  datos, usa root dentro del contenedor.
- Si quieres ir más lejos, el contenedor también funciona con un sistema de archivos de solo lectura.
  Agrega esto en un archivo llamado `compose.override.yaml`:

```yaml
services:
  command-corrector:
    read_only: true
    tmpfs:
      - /run:exec
      - /tmp
    environment:
      S6_READ_ONLY_ROOT: "1"
```
