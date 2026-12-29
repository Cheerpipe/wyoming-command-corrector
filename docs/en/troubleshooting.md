# Troubleshooting

[Español](../es/problemas.md) · [Back to the start](../../README.md)

Start with these two. The first one tries the connections; the second one shows what is going on:

```bash
docker compose exec command-corrector command-corrector check
docker compose logs --tail 50
```

## It doesn't connect

**`Home Assistant cannot be reached`.** Open that same address in a browser. If it works there but not
here, the name is usually to blame: those that end in `.local` often don't exist inside a container.
Use the IP address. `localhost` doesn't work either, because inside a container it means the container.

**`Home Assistant answers, but it rejects the token`.** The token was deleted or is not complete. Create
another one and run `./setup`; it only asks again for what fails. After a rejection the corrector stops
trying, so that Home Assistant doesn't block its address. It starts again when you restart it.

**`its user is not an administrator`.** Home Assistant only gives the names to administrators. Turn it
on in **Settings → People**, or use a token of another user.

**`The speech-to-text cannot be reached`.** Check that it is running and that the port is its Wyoming
port, usually 10300.

**Home Assistant says "Failed to connect" when adding the integration.** Now it is Home Assistant that
can't reach the computer of the corrector. Check that you entered the address of that computer and not
`localhost`, that its firewall allows port 10310, and that both are in the same network. A VPN often
works in only one direction.

## It hears nothing, or gives an error

Choose your usual speech-to-text in **Settings → Voice assistants**. If that one fails too, the problem
is there. If it only fails with the corrector, `check` will tell which connection is missing.

## It doesn't correct

Ask it with the exact sentence:

```bash
docker compose exec command-corrector command-corrector explain "the sentence"
```

| It says | It means |
|---|---|
| `nothing in the home is close enough` | No device or area is similar enough. Is it exposed to Assist? If you call it by another name, add an alias in Home Assistant |
| `it is not an order` | It has a negation, a past tense, a condition, a reminder or a question |
| `it would open or unlock something` | See [`ALLOW_SENSITIVE_ACTIONS`](configuration.md#when-it-is-worth-changing-them) |
| `Home Assistant understands it` | There was nothing to correct |
| `the result would not do what was asked` | It found something, but Home Assistant wouldn't have done what you meant |
| `it was taking too long` | See the next section |
| `the home is not known yet` | It has never been able to read Home Assistant |
| `there is no pack for this language` | Only English and Spanish are available, and they have to be in `LANGUAGES` |

If your speech-to-text always writes the same wrong word, add it to `replacements` in
[your file](configuration.md#your-words).

If `explain` corrects it but your assistant doesn't, look at which speech-to-text is chosen in **Settings
→ Voice assistants**, and check that `MODE` is `correct`.

To see the same for everything you say, use the `verbose` level of [the log](configuration.md#the-log) for
a while.

## It corrects well, but the language model answers

Turn on **Prefer handling commands locally** in your voice assistant. Without that, Home Assistant sends
everything to the model.

## It corrects what it shouldn't

First, `explain` will show what was mistaken for what. Then, from the simplest to the most drastic:

- Add an alias in Home Assistant, if you were calling something by another name.
- Write the word in `never_correct`, if you want those sentences left alone.
- Raise `thresholds` a little.

A command that did the opposite of what you said would be a serious bug. Please report it, with invented
names instead of yours.

## It is slow

The log says how long each sentence took. A correction asks Home Assistant once, so most of the time is
Home Assistant and the network. If you see `it was taking too long` often, raise `MAX_DELAY_MS`. If the
total is slow but the log shows few milliseconds, the time is spent by your speech-to-text.

## The container stops

It does so on purpose in two cases, and in both the log explains why: a setting is wrong, or the program
failed five times in a minute.

```bash
docker compose logs --tail 20
```
