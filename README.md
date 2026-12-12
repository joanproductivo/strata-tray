# Strata Tray

A small Windows tray app to start, stop and switch the local models of
[Strata](https://github.com/Niko1221/Strata), and to serve them to other apps and devices as an
OpenAI-compatible endpoint. Built for Qwen4-35B-A3B and models that work like it, with an optional proxy that
keeps agents (coding assistants, automation tools...) from making Strata read the whole conversation again on
every turn.

*Leer en español: [README.es.md](README.es.md)*

> Strata Tray is an independent project. It is not part of Strata and not endorsed by its authors. It does not
> include Strata or any model. The installer only installs two Python packages from PyPI.

## What it does

- **Tray icon** with the state (grey stopped, orange loading, green serving, blue unloaded, red failed) and a menu:
  Start, Stop, Restart, Model, Status, Settings, Copy the URL, Copy the API key.
- **Models menu**: the models you pick in Setup (from the ones you set up with `strata launch`). Choosing one while
  a model is serving stops it and starts the other on the same address, port and key; otherwise it becomes the
  model for the next Start.
- **Address and key at start**: the server listens where you choose (this PC, your LAN, a VPN address such as
  Tailscale) with your API key, passed to `strata serve` when it starts. Strata's files are not rewritten for that.
- **Optional proxy** (recommended for agents), see below.
- **Optional fine tuning** (thinking budget, sampling, idle unload...). Each setting is "Strata default" unless you
  set it; only what you set is written into Strata's run config.

## Requirements

- Windows 10 or 11.
- [Strata Terminal](https://github.com/Niko1221/Strata) (`strata.cmd`), with at least one model set up: run
  `strata launch` once per model and context size (it downloads, tunes and serves it; close it afterwards).
- Python 3.10 or newer from [python.org](https://www.python.org/downloads/windows/), with "Add python.exe to PATH".
  The Microsoft Store Python is not supported: it keeps a private copy of AppData, so shortcuts and settings
  would end up where Windows and Strata do not look.

## Install

1. Download this repository (green **Code** button → Download ZIP, and unzip it) or `git clone` it, into a folder
   of your own, for example `Documents\strata-tray` (not under `C:\` or `Program Files`, where other users could
   change it).
2. Double-click `install.cmd`. It installs the two Python packages it needs (`pystray`, `pillow`) for your user and
   adds **Strata Tray** to the Start menu. `install.cmd -Desktop` also adds a desktop shortcut.
3. Open **Strata Tray** from the Start menu. The first time it opens **Setup**:
   - where `strata.cmd` is (found automatically when it is on the PATH or in `%LOCALAPPDATA%\Strata`),
   - which models go in the menu,
   - the address to listen on and the port,
   - whether to use the proxy,
   - the API key: keep the one Strata already has for those models (clients keep working) or make a new one.
     An address other computers can reach always gets a key.

To remove it: quit it from its icon, run `install.cmd -Uninstall` (removes the shortcuts) and delete the folder. Its
`data\` subfolder holds the settings, the API key and the logs.

## Connecting a client

In the tray menu use **Copy the URL** and **Copy the API key**. Any OpenAI-compatible client works:

```
Base URL:  http://<address>:<port>/v1       (the proxy port when the proxy is on)
API key:   the copied key (Authorization: Bearer ... or x-api-key)
Model:     any name; or a model id from /v1/models to switch to that model
```

## The proxy

Strata reuses the part of a conversation it already read only when the next request continues **exactly** the
conversation it has in memory. Many agents send the assistant's previous turns back changed: without the
reasoning, or with the tool-call arguments re-serialized in another key order. Then Strata reads the whole
conversation again on every turn (at 100K tokens that can be most of a minute).

The proxy sits in front of Strata and:

- remembers each answer as the engine generated it and puts it back in the history before passing the request on
  (the client still sees what it got);
- in streamed answers, sends a keep-alive comment when the client has had nothing for a few seconds (a long
  prompt, a long tool call), so it does not drop the connection; while it switches models it sends nothing;
- tells Strata at once when the client goes away, so the graphics card does not work for nobody; and if Strata
  stops half-way, the client gets an error, never half a tool call;
- lists the models of the menu in `GET /v1/models`, and loads the one a request names (it waits for the requests
  in flight, switches, and goes on). Any other model name is served by the loaded model;
- optionally (off by default) fixes Chinese/Japanese/Korean words that the model slips into text in another
  language, asking the same model for the right word. That extra request makes Strata lose the conversation it
  had in memory, so it costs one re-read.

Only `/v1/chat/completions` is processed (`/v1/completions` only for the model switch); other GET, POST, DELETE
and OPTIONS requests are passed through unchanged. The proxy itself checks the app's API key for `/v1/models` and
every POST and DELETE; Strata checks the rest. With no key (this PC only), web pages open in a browser cannot
switch the model. Its log (`data\proxy.log`) has counters per request and, with the CJK fix on, the fragments it
replaced.

## Settings

| Setting | What it writes in Strata's run config |
|---|---|
| Thinking budget | `reasoning_budget_tokens` (0 = no limit) |
| Reasoning effort (Qwen4 family only) | `effort`, `thinking`, `ui_thinking_written` |
| Temperature, top_p, top_k | merged into `sampling` (other keys kept) |
| Unload the model after | `idle_unload_s` |
| If the thinking repeats itself | `reasoning_loop_recovery` |

"Strata default" leaves the key as it is. Before the first change the app keeps a copy next to the config
(`<config>.strata-tray.bak`). A value you set and later put back to "Strata default" stays as last written: restore
the copy, or set the model up again with `strata launch`.

Engine flags (`--ram-budget-mib`, `--vram-reserve`...) are not settings of this app: they depend on the model
family and the hardware. Strata applies the `user_args` list of the run config on top of its own arguments, so
that is the place for them, for example `"user_args": ["--ram-budget-mib", "8000"]`.

## Optional fix for Qwen4 (Status window)

With a thinking budget, when Strata cuts the thinking it closes it with a line ending in `\n</think>\n\n`. Qwen4's
chat template writes past turns as `<think>...</think>answer` without those line breaks, so after every cut the
next turn does not match and the whole conversation is read again. Strata's pull request
[#8562](https://github.com/Niko1221/Strata/pull/8562) changes that line for Qwen4; until a release includes it,
the Status window can apply the same change to your Strata installation (`serve\server.py`):

- it asks first, keeps a copy (`server.py.strata-tray.orig`) and can be removed with one click;
- if your Strata version already has its own fix, or that code changed, it does nothing;
- `strata update` replaces the file: apply it again after updating, and restart the model.

Also from a console: `python fixes.py status|apply|revert`. Revert takes the line back to Strata's original, which
removes the fix and nothing else.

## Security

- The default address is `127.0.0.1` (this PC only). Addresses are IPv4. For other devices prefer a VPN address
  (Tailscale) over `0.0.0.0`. The app does not start a server that other computers can reach without an API key.
- The key is kept in `data\api-key.txt` and passed to Strata in an environment variable; it is not written to logs.
  It must be one plain key (Strata reads commas and `none` differently).
- **Stop** ends the process tree the app started, a `strata launch` of the same model, and a Strata server that
  listens on the model's port. Another program on that port is left alone and reported.

## Development

```
python -m unittest discover -s tests -t .
```

The tests use a temporary data folder and fake Strata files; they need neither Strata nor a GPU.
`STRATA_TRAY_DATA` sets another data folder (the tests use it), and the `api_key_file` setting in
`data\settings.json` keeps the key in another file.

## License

MIT. Strata and the models have their own licenses.
