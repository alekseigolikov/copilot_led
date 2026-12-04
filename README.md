# Copilot Status LED

**English** | [Русский](README.ru.md)

A physical status light for GitHub Copilot: a ring of 12 WS2812B LEDs shows whether Copilot is working, waiting for you, done, or stopped with an error. You don't have to watch the terminal while the agent works.

![The ring's four states: a blue comet while Copilot works, orange breathing while it waits for you, red blinking after an error, solid green when the turn is done](docs/ring-states.gif)

*Drawn by [docs/render_ring.py](docs/render_ring.py) with the firmware's own effect code; not a photo of the device.*

An unofficial project, not affiliated with GitHub.

## How it works

```
Copilot CLI or the GitHub Copilot app
  │  event: prompt, question, permission, end of turn, error…
  ▼
plugin (Copilot/): the hook keeps only the event's metadata fields
  │  curl (macOS, Linux) or PowerShell (Windows):
  │  POST http://127.0.0.1:8787/hook/<event>
  ▼
tray app (App/): state of each session → the most urgent one → color and effect
  │
  ├─ Wi-Fi, HTTP ──┐
  ├─ USB, serial ──┴─► ESP8266 + WLED ────────┐
  └─ USB HID ────────► Digispark or Beetle ───┴─► ring of 12 × WS2812B
```

- Everything stays local: the hooks only talk to `127.0.0.1`, and only a color and an effect go to the device.
- The text of your prompts, commands, tool results and error messages never reaches the app: the hooks send it only metadata fields — session ID, time, folder, tool name, notification or error type ([list](Copilot/README.md#what-data-goes-to-the-app)).
- If the app isn't running, the hooks do nothing and Copilot works as usual.

| Ring | State | When |
|---|---|---|
| blue running "comet" | working | Copilot is working on a prompt |
| orange "breathing" | attention | Copilot is waiting for you: permission for an action or an answer to a question |
| red blinking | error | Copilot stopped with an error |
| solid green | done | the turn is complete |
| off | idle | nothing is going on (or a faint glow with `idle: "dim"`) |

With several Copilot sessions open, the ring shows the most urgent one: attention > error > working > done > idle. States reset by themselves over time (done after 20 min). Colors, effects and timeouts are configurable — [App/README.md](App/README.md#settings).

## What's inside

| Folder | What it is | Docs |
|---|---|---|
| `Device/` | The device: an ESP8266 (Wemos D1 mini, NodeMCU) running [WLED](https://kno.wled.ge/), and the ring; connects over Wi-Fi or USB. The WLED v16.0.1 sources are the `Device/WLED` submodule. | [Device/README.md](Device/README.md) |
| `Device/Digispark/` | An alternative without Wi-Fi: a Digispark ATtiny85 with its own firmware, driverless USB HID. | [Device/Digispark/README.md](Device/Digispark/README.md) |
| `Device/Beetle/` | The same on a Beetle ATmega32U4 with hardware USB: to the app it is the same device. The code shared by both firmwares is in `Device/Common/`. | [Device/Beetle/README.md](Device/Beetle/README.md) |
| `App/` | A Python tray app for Windows, macOS and Linux: receives hook events and drives the device. | [App/README.md](App/README.md) |
| `Copilot/` | A plugin for Copilot CLI and the GitHub Copilot app: event hooks. The repository is a plugin marketplace (`.github/plugin/marketplace.json`). | [Copilot/README.md](Copilot/README.md) |

## Quick start

You need the device, Python 3.9+ with [pipx](https://pipx.pypa.io/), and Copilot CLI.

```bash
git clone --recurse-submodules https://github.com/alekseigolikov/copilot_led.git
cd copilot_led
```

The `Device/WLED` submodule is only needed to build your own WLED firmware. If you cloned without it: `git submodule update --init --recursive`.

1. **Device.** ESP8266 + WLED — [Device/README.md](Device/README.md), Digispark — [Device/Digispark/README.md](Device/Digispark/README.md), Beetle — [Device/Beetle/README.md](Device/Beetle/README.md).
2. **App.**

   ```bash
   pipx install ./App
   copilot-led               # tray icon
   ```

   "Test colors" in the icon's menu shows every color on the ring in turn. Choosing the connection, start at login and settings — [App/README.md](App/README.md).
3. **Plugin.**

   ```bash
   copilot plugin marketplace add .
   copilot plugin install copilot-led@copilot-led
   ```

   Hooks only run in a trusted folder: when you start `copilot` in a project, confirm that you trust the folder. Installing from GitHub and in the GitHub Copilot app — [Copilot/README.md](Copilot/README.md).

Check: send a prompt in `copilot` — the ring turns blue, then green after the answer. If it doesn't, run `copilot-led status` and see [troubleshooting](App/README.md#troubleshooting).

## What has been tested

| Part | Status |
|---|---|
| Hooks in Copilot CLI | Tested with Copilot CLI 1.0.117 (Linux, with a simulated model): all 9 events reach the app, and the colors change as described. |
| Installing the plugin in Copilot CLI | Tested: local marketplace and `--plugin-dir`. Installing from GitHub has not been tested. |
| App | Automated tests and an end-to-end check with Copilot CLI against a WLED emulator (HTTP and serial port). The tray icon hasn't been tested live. |
| Hooks on Windows (PowerShell) | Tested only in PowerShell 7 on Linux. |
| GitHub Copilot app | Untested. |
| ESP8266 + WLED | Standard WLED setup; not tested with this project on real hardware. |
| Digispark, Beetle | The firmwares and USB HID have not been tested on real hardware yet. |

## License

[GNU GPL v3.0](LICENSE). Third-party components have their own licenses:

- WLED (the `Device/WLED` submodule, a separate repository) — EUPL v1.2 or later ([LICENSE](https://github.com/wled/WLED/blob/v16.0.1/LICENSE));
- V-USB (the USB stack of the Digispark firmware, `Device/Digispark/lib/usbdrv`) — GNU GPL v2 or v3, used here under v3;
- light_ws2812 (the basis of `Device/Common/src/ws2812.c`) — GNU GPL v2 or later;
- the Arduino core (the Beetle firmware is built with it; PlatformIO downloads it at build time) — GNU LGPL v2.1 or later.
