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
  Start, Stop, Restart, Model, Context, Status, Settings, Copy the URL, Copy the API key.
- **Model and context, chosen apart**: the Model menu has the models you pick in Setup (from the ones you set up
  with `strata launch`), with the name you give each one; the Context menu has the sizes of the chosen model.
  Changing the model keeps the context, and the other way round. Choosing one while a model is serving stops it
  and starts again on the same address, port and key; otherwise it is used at the next Start.
- **New contexts without setting the model up again** (Qwen4 family): 64K, 128K and 256K are always offered. One
  marked "(new)" is made at the next start from another context of the same model, with the same settings (K/V
  format, RAM...); if it does not start, set it up with `strata launch`. Other families only offer the
  contexts you set up, because `strata launch` works out memory amounts for each one. A model that does not have
  the chosen context uses the nearest one it has.
- **Stop means stopped**: after Stop no request starts the model; clients get an error that says so, until you press
  Start (or open the app again, also after restarting the PC).
- **If the model stops on its own** the app tells you, keeps what it said (`data\crash-<time>.log`, the last five)
  and starts it again. If it happens twice in half an hour, the second time it only tells you, and the next request
  for that model starts it. (If only Strata's engine fails and its server goes on, Strata loads it again by itself
  with the next request: the app tells you.)
- **Address and key at start**: the server listens where you choose (this PC, your LAN, a VPN address such as
  Tailscale) with your API key, passed to `strata serve` when it starts. Strata's files are not rewritten for that.
- **Optional proxy** (recommended for agents), see below.
- **Optional fine tuning** (thinking budget, sampling, idle unload...). Each setting is "Strata default" unless you
  set it; only what you set is written into Strata's run config.

## Requirements

- Windows 10 or 11.
- [Strata Terminal](https://github.com/Niko1221/Strata) (`strata.cmd`), with at least one model set up: run
  `strata launch` once per model (it downloads, tunes and serves it; close it afterwards).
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
   - which models go in the menu, and the name clients ask for each one by,
   - the address to listen on and the port,
   - whether to use the proxy,
   - the API key: keep the one Strata already has for those models (clients keep working) or make a new one.
     An address other computers can reach always gets a key.

If other devices cannot connect, Windows Firewall may be blocking Python: in *Allow an app through Windows Firewall*
allow the `pythonw.exe` that runs the proxy (without the proxy, the `python.exe` that runs Strata), only for the kind
of network you use.

**To update it**: quit it from its icon, replace the files (`git pull`, or unzip the new version over the old one;
`data\` is not in the download) and open it again. The model keeps serving meanwhile. The proxy of the old version is
replaced as soon as no request is in flight; after that, each conversation is read in full once. The Status window
shows the versions.

To remove it: quit it from its icon, run `install.cmd -Uninstall` (removes the shortcuts) and delete the folder. Its
`data\` subfolder holds the settings, the API key and the logs.

## Connecting a client

In the tray menu use **Copy the URL** and **Copy the API key**. Any OpenAI-compatible client works:

```
Base URL:  http://<address>:<port>/v1       (the proxy port when the proxy is on)
API key:   the copied key (Authorization: Bearer ... or x-api-key)
Model:     any name; or one from /v1/models to switch to that model (with the context chosen in the app)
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
  stops half-way, the client gets an error instead of a tool call that looks finished;
- lists the models of the menu by name in `GET /v1/models`, and loads the one a request names (it waits for the requests
  in flight, switches, and goes on). Any other model name is served by the loaded model. The list, and
  `GET /v1/models/<name>`, say the context of each model, so clients do not have to guess it;
- optionally (off by default) fixes Chinese/Japanese/Korean words that the model slips into text in another
  language, asking the same model for the right word. That extra request makes Strata lose the conversation it
  had in memory, so it costs one re-read.

Only `/v1/chat/completions` is processed (`/v1/completions` only for the model switch); other GET, POST, DELETE and
OPTIONS requests are passed through unchanged. The proxy itself checks the app's API key for `/v1/models` and every
POST and DELETE; Strata checks the rest. With no key (this PC only), web pages open in a browser cannot switch the
model. Its log (`data\proxy.log`) has one line per chat answer (model, tokens, how much was reused, seconds until it
began and in all, counting a model switch, and why it ended) and, with the CJK fix on, the fragments it replaced.

## Settings

| Setting | What it writes in Strata's run config |
|---|---|
| Thinking budget | `reasoning_budget_tokens` (0 = no limit) |
| Reasoning effort (Qwen4 family only) | `effort`, `thinking`, `ui_thinking_written` |
| Temperature, top_p, top_k | merged into `sampling` (other keys kept) |
| Unload the model after | `idle_unload_s` |
| If the thinking repeats itself | `reasoning_loop_recovery` |

They apply to every model of the menu. "Strata default" leaves the key as it is. Before the first change the app keeps
a copy next to the config (`<config>.strata-tray.bak`). A value you set and later put back to "Strata default" stays
as last written: restore the copy, or set the model up again with `strata launch`.

Engine flags (`--ram-budget-mib`, `--vram-reserve`...) are not settings of this app: they depend on the model
family and the hardware. Strata applies the `user_args` list of the run config on top of its own arguments, so
that is the place for them, for example `"user_args": ["--vram-reserve", "960"]`. `--ram-budget-mib` needs the fix
below: without it Strata leaves that flag out for Qwen4.

## Optional fixes for Qwen4 (Status window)

The Status window can change your Strata installation for each of these (one line for the first two):

- **Thinking wrap-up** (`serve\server.py`). With a thinking budget, when Strata cuts the thinking it closes it with a
  line ending in `\n</think>\n\n`. Qwen4's chat template writes past turns as `<think>...</think>answer` without
  those line breaks, so after every cut the next turn does not match and the whole conversation is read again.
  Strata's pull request [#8562](https://github.com/Niko1221/Strata/pull/8562) changes that line for Qwen4; this is
  the same change.
- **RAM budget** (`strata_control\qwen4_family.py`). The Qwen4 engine takes `--ram-budget-mib`, how much RAM it may
  pin for the model, but `strata serve` leaves it out of its start. On a PC with little RAM (seen with 16 GB) the
  engine may then fail to start with "could not pin RAM". The fix lets the flag through; it does nothing unless the
  run config has it, for example `"user_args": ["--ram-budget-mib", "5000"]`. The Status window shows its value.
- **Conversation reuse** (`serve\server.py`, `serve\qwen4_dialect.py`, `serve\frontend.py`). The Qwen4 engine goes on with
  a conversation only if the new prompt starts with exactly the tokens it holds. The client sends the last answer back
  as text and Strata splits it into tokens again. If the model wrote a word in other pieces, or the client reordered the
  arguments of a tool or dropped the thinking, they differ and the whole conversation is read again (about a minute at
  70,000 tokens on an RTX 3080 Ti). With the fix the server puts the engine's own tokens back when the answer is the
  same. It is Strata's pull request [#9262](https://github.com/Niko1221/Strata/pull/9262) by pkailas (about 430 lines,
  not merged when this was written), in `patches\reuse.patch`. Strata then writes one `qwen4 reuse:` line per request in
  the engine's log; when an answer came back changed, that line quotes a few words of it.

For all of them:

- the app asks first, keeps a copy (`<file>.strata-tray.orig`) and removes the fix with one click;
- if your Strata version already has its own, or that code changed, it does nothing;
- `strata update` brings a new version without them: the app puts the fixes you applied with it back the next time it starts a
  model, and says so if it cannot. Remove a fix in the Status window to stop that.

Also from a console: `python fixes.py status`, `python fixes.py apply wrap_up`, `python fixes.py revert ram_budget`
(the third one is `reuse`). Removing a fix takes out those lines and nothing else.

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

MIT. Strata and the models have their own licenses. `patches\reuse.patch` is code of Strata's contributors, also MIT: its
license is at the top of the file.
