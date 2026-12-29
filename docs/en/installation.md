# Installation

[Español](../es/instalacion.md) · [Back to the start](../../README.md)

The short way is in the [README](../../README.md): one block to copy, and `./setup` does the rest.
This page explains each part, and how to do it by hand if you prefer to.

## Where to install it

Any computer that is always on will do: a home server, a NAS or a Raspberry Pi with a 64-bit system.
The images are made for `amd64` and `arm64`. The corrector uses about 50 MB of memory.

Two connections have to work: from that computer to Home Assistant, and **from Home Assistant to that
computer**. The second one is easy to forget. A laptop on a VPN, for example, may see Home Assistant
without being visible from it.

It works on a Mac or on Windows with Docker Desktop too, but when that computer sleeps, your voice
assistant stops answering.

## The token

The corrector reads the names of your devices with a long-lived access token. Home Assistant only
gives that information to administrators, so the token has to belong to one.

You can use your own user, but we suggest creating one just for this. That way you can remove it one
day without affecting anything else:

1. In Home Assistant, go to **Settings → People → Add person**. Allow it to log in and turn on
   **Administrator**.
2. Log in as that user, for example in a private window.
3. Click its name, at the bottom left, and open the **Security** tab.
4. In **Long-lived access tokens**, choose **Create token**, give it a name and copy it. It is only
   shown once.

A token of an administrator can do anything in your Home Assistant, so take care of it as you would
of a password. The corrector limits itself: it has a closed list of commands that only read, and a
test that checks it. `./setup` saves the token in `secrets/hass_token`, which only your user can read.
It is never in the image, in `.env` or in the log.

## Add it to Home Assistant

1. Go to **Settings → Devices & services → Add integration** and look for **Wyoming Protocol**.
2. Enter the address of the computer and the port, which is 10310 unless you changed it. Don't use
   `localhost`.
3. Go to **Settings → Voice assistants** and open your assistant.
4. In **Speech-to-text**, choose the one with the name of your usual speech-to-text and **with
   Command Corrector** at the end.
5. If you use a language model, turn on **Prefer handling commands locally**.

Home Assistant reads the details of the speech-to-text only when the integration loads. If you change
your speech-to-text for another one, reload the integration.

## Install it by hand

`./setup` uses the same files you would. Download the project and prepare them:

```bash
git clone https://github.com/Cheerpipe/wyoming-command-corrector.git
cd wyoming-command-corrector
cp .env.example .env
mkdir -p data secrets
```

Open `.env` and fill in `STT_URI` and `HASS_URI`; the file explains each option. Save your token in
`secrets/hass_token` with any text editor, and protect it:

```bash
chmod 600 secrets/hass_token
```

Start it, and check the connections from inside the container:

```bash
docker compose up -d --build
docker compose exec command-corrector command-corrector check
```

## Use a published image

When there are published versions, you will be able to use them without downloading the project. The
[example](../../examples/compose.yaml) shows how. There are none yet, so for now the image is built on
your computer, which takes a minute or two.

## Security

- The Wyoming protocol has no password and no encryption. Keep the port in your home network and
  never open it to the internet.
- If Home Assistant is in another network, use an `https://` address.
- The program runs without privileges. Only the first step, which prepares the token and the data
  folder, uses root inside the container.
- If you want to go further, the container also works with a read-only file system. Add this to a
  file called `compose.override.yaml`:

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
