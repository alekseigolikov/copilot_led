# Copilot Status LED app

**English** | [Русский](README.ru.md)

A tray app (Python) that connects GitHub Copilot to an LED indicator:

- receives Copilot hook events at `http://127.0.0.1:8787/hook/<event>`, sent by the [plugin](../Copilot/README.md);
- keeps the state of each Copilot session and picks the most urgent one;
- drives the device: WLED over Wi-Fi (HTTP JSON API) or USB (the same JSON over a serial port), or a Digispark or Beetle board over USB HID (see [below](#usb-hid-digispark-beetle)).

The icon sits in the menu bar on macOS (no Dock icon), in the notification area on Windows, and in the tray on Linux.

## Requirements

- Python 3.9+. The dependencies (`pyserial`, `pystray`, `Pillow`, `hidapi`) are installed automatically; `hidapi` (needed only for USB HID boards) only on x86, x86-64 and ARM64, except Windows on ARM; see [below](#usb-hid-digispark-beetle).
- [pipx](https://pipx.pypa.io/), the recommended way to install.
- **Linux, icon with a menu.** pystray needs PyGObject, GTK 3 and (Ayatana)AppIndicator. Without them, the icon is drawn through X11 (the `xorg` backend) but **without a menu**, not even "Quit". Debian/Ubuntu:

  ```bash
  sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1
  pipx install --system-site-packages ./App   # otherwise the pipx venv won't see the system gi
  ```

  GNOME needs the "AppIndicator and KStatusNotifierItem Support" extension (Ubuntu already has it). You can set the backend explicitly: `PYSTRAY_BACKEND=appindicator` (or `gtk`, `xorg`). Without a graphical session, the app logs a warning and runs without an icon.

## Installation

From a clone of the repository:

```bash
git clone https://github.com/alekseigolikov/copilot_led.git
cd copilot_led
pipx install ./App
```

To update: `git pull && pipx install --force ./App`.

Upgrading from the earlier version (`copilot-status-led`): run `pipx uninstall copilot-status-led`, install the app again and, if start at login was on, run `copilot-led autostart on`. The settings carry over on their own.

Without a clone, straight from GitHub:

```bash
pipx install "git+https://github.com/alekseigolikov/copilot_led.git#subdirectory=App"
```

In this case pip also downloads the `Device/WLED` submodule, so installing from git takes noticeably longer than from a clone.

You can also do without pipx: `pip install ./App` in any venv, then run `copilot-led` or `python -m copilot_led`.

## Running

```bash
copilot-led                 # same as copilot-led run: tray icon
copilot-led --no-tray -v    # no icon, verbose log to the console; stop with Ctrl+C
```

- Windows: `copilot-led-tray` starts the app without a console window.
- Only one copy can run: a second one exits with the error `Cannot listen on 127.0.0.1:8787 (...). Is the app already running?`.
- On exit, the LED is turned off.

Global options go **before** the command: `copilot-led --port 9000 status`. They take precedence over the settings file and are kept when it is reloaded.

| Option | What it does |
|---|---|
| `--config FILE` | a different settings file (the log, `app.log`, is written next to it) |
| `--port PORT` | port for the hooks (default 8787) |
| `--transport auto\|hid\|serial\|http` | how to look for the device (see `transport` in [Settings](#settings)) |
| `--serial-port PORT` | a specific serial port: `COM5`, `/dev/ttyUSB0`, `/dev/cu.usbserial-1410` |
| `--host HOST` | WLED's network address; can be repeated; replaces the `hosts` list |
| `--no-tray` | run without the icon |
| `-v`, `--verbose` | debug log |
| `--version` | show the version |

## First setup

1. Prepare the device: [WLED on an ESP8266](../Device/README.md) or the custom firmware on a [Digispark](../Device/Digispark/README.md) or [Beetle](../Device/Beetle/README.md).
2. Start the app and choose a connection:
   - **USB (WLED)**: connect the board with a cable. In `auto` mode, the app probes ports with known USB-UART chips on its own: CH340, CP210x, FTDI, PL2303, Espressif (`copilot-led ports` shows the chip name). For a different chip or several boards, set `serial_port`.
   - **Wi-Fi (WLED)**: by default, the app tries `copilot-led.local`, then `4.3.2.1` (the address of WLED's own access point; tried only when the computer is connected to its Wi-Fi). Set WLED's mDNS name to `copilot-led` (Config → WiFi & Network → mDNS address; the WLED build from [Device](../Device/README.md) already has it set) or add the board's IP to `hosts`.
   - **Digispark or Beetle (USB HID)**: see [below](#usb-hid-digispark-beetle).
3. Test the ring: the "Test colors" menu (each color for 5 s) or

   ```bash
   copilot-led state working                  # blue "comet"
   copilot-led state clear --session manual   # remove the manual state
   ```

4. Install the [Copilot plugin](../Copilot/README.md) and, if you like, turn on [start at login](#start-at-login).

How the search works: in `auto` mode, the app tries USB HID boards (Digispark, Beetle) first, then WLED over USB, then WLED over Wi-Fi (the `hosts` list). If no device is found, the search repeats every 10 s; the state is resent every 30 s. A port that opened but didn't answer like WLED isn't probed again until it is replugged or you click "Reconnect LED"; a busy port (held by another program) is checked again on the next search. Opening a port can reset other Arduino-like boards; to leave them alone, set `transport: "http"` or a specific `serial_port`.

Linux: to access the serial port, add yourself to the `dialout` group (Debian/Ubuntu/Fedora) or `uucp` (Arch) and log out and back in:

```bash
sudo usermod -aG dialout "$USER"
```

## Settings

The `config.json` file:

| OS | Path |
|---|---|
| macOS | `~/Library/Application Support/copilot-led/config.json` |
| Windows | `%APPDATA%\copilot-led\config.json` |
| Linux | `~/.config/copilot-led/config.json` (or `$XDG_CONFIG_HOME/copilot-led/`) |

- You can override the folder with the `COPILOT_LED_HOME` environment variable (the old name `COPILOT_STATUS_LED_HOME` works too) and the file with the `--config` option. The log, `app.log`, is written next to the file (up to 1 MB, plus 2 old files).
- At startup, the app renames the earlier version's folder (`copilot-status-led`) to `copilot-led`.
- The file isn't created by itself: the "Open settings file" menu item creates it with the defaults and opens it. You can also write it by hand with just the keys you need; the rest comes from the defaults (nested objects are merged).
- Changes apply automatically in about a second; `port` only after a restart. An invalid value is replaced with the default, with a warning in the log. If the file can't be read (for example, a JSON error) or is gone, the app uses the defaults at startup; if this happens while it is running, it keeps the current settings until the file is fixed (also with a warning in the log).
- Encoding: UTF-8 (with or without a BOM) or UTF-16 with a BOM, so a file from Notepad or Windows PowerShell 5.1 works.

| Key | Default | Description |
|---|---|---|
| `port` | `8787` | Port of the local server for hooks. The plugin's hooks have 8787 hard-coded: if you change the port, replace `8787` in every hook in `Copilot/com.github.copilot/hooks/hooks.json`, both in the URLs and in the PowerShell port check (`ConnectAsync('127.0.0.1',8787)`). |
| `transport` | `"auto"` | `auto` — the first one found: a USB HID board (Digispark, Beetle), WLED over USB, WLED over Wi-Fi; `hid` — only a USB HID board ([below](#usb-hid-digispark-beetle)); `serial` — only WLED over USB; `http` — only WLED over Wi-Fi. |
| `serial_port` | `""` | USB port (`COM5`, `/dev/ttyUSB0`, `/dev/cu.usbserial-1410`); empty means auto-detect. |
| `hosts` | `["copilot-led.local", "4.3.2.1"]` | WLED addresses (name or IP), tried in order. `4.3.2.x` addresses (WLED's access point) are tried only when the computer is connected to the WLED-AP Wi-Fi. |
| `brightness` | `120` | Brightness, 1–255. |
| `idle` | `"off"` | When nothing is going on: `off` turns the light off, `dim` keeps a faint glow. |
| `ttl_minutes` | `{"done": 20, "error": 30, "working": 60, "attention": 720, "session": 720}` | Minutes without events after which a state resets to idle; `session`: minutes of silence after which a session is forgotten. |
| `looks` | `{}` | Custom look for the states, see below. |

Example (only the changed keys are listed):

```json
{
  "transport": "http",
  "hosts": ["192.168.1.50"],
  "brightness": 60,
  "idle": "dim",
  "ttl_minutes": {"done": 5},
  "looks": {"done": {"color": "#00FFFF"}, "attention": {"sx": 255}}
}
```

`looks`: for each state (`working`, `attention`, `error`, `done`, `idle`), you can override `color` (`"#RRGGBB"` or `[r, g, b]`), `fx` — the WLED effect number, `sx` — speed, `ix` — effect intensity (both 0–255), `bri` — the brightness of this state only.

## States

| State | In the menu | Color | WLED effect |
|---|---|---|---|
| `working` — Copilot is working | Working | blue `#0050FF` | 47 Loading — a spinning "comet" (sx 160, ix 16) |
| `attention` — Copilot is waiting for you | Needs you | orange `#FF6400` | 2 Breathe — "breathing" (sx 200) |
| `error` — an error | Error | red `#FF0000` | 1 Blink — blinking (sx 200) |
| `done` — the turn is finished | Done | green `#00FF28` | 0 Solid — solid light |
| `idle` — nothing is going on | Idle | off; with `idle: "dim"`, `#141428` at brightness 10 | 0 Solid |

Which Copilot events lead to which state: see [Copilot/README.md](../Copilot/README.md#events-and-states).

- **Several sessions** (several Copilot terminals or windows) are tracked separately; the indicator shows the most urgent one: **attention > error > working > done > idle**. For example, if one session is working and another is waiting for permission, the ring glows orange.
- **Auto-reset** (counted from the session's last event, and for an error flagged `recoverable` from when it turned red; see `ttl_minutes`): done goes off after 20 min, error after 30, working after 60 (in case Copilot exited without reporting it), attention after 12 h; a session that has been silent for 12 h is forgotten.
- **Session end**: a normal end shows green until the TTL runs out; an end with an error or a timeout shows red; if the user exits or the session is aborted, it is removed right away.
- **An error flagged `recoverable`** turns red only if no other events come from the main agent within 30 s (otherwise Copilot retried the request itself and carried on).
- **Subagents** belong to the main agent's session: it stays blue while at least one of them is working, and their errors don't turn it red. **Orange** stays on while at least one agent is waiting, see [Copilot/README.md](../Copilot/README.md#events-and-states).

The icon mirrors the ring: 12 dots in the state's color; gray means idle or paused; hollow means the device isn't connected. The icon's tooltip reads, for example: `Copilot: Working - LED not connected`.

## Menu

| Item | What it does |
|---|---|
| `Copilot: …`, `LED: …` | the current state and device (`not connected (searching...)` means a search is in progress) |
| Sessions | sessions ("state - folder"); "Clear all" forgets them all |
| Test colors | show Working / Needs you / Error / Done / Off for 5 s |
| Pause | turn the indicator off (events are still tracked) |
| Reconnect LED | reconnect and probe the skipped ports again |
| Open WLED page | the WLED web UI (only when connected over Wi-Fi) |
| Open status page | the status page at http://127.0.0.1:8787/ |
| Open settings file | create `config.json` (if missing) and open it |
| Start at login | start the app at login |
| Quit | exit the app |

## Commands

| Command | What it does |
|---|---|
| `copilot-led [run]` | run the app |
| `copilot-led status` | status of the running app (JSON: sessions, recent events, device) |
| `copilot-led state <state> [--session ID]` | set a state by hand: `working`, `attention`, `error`, `done`, `idle` or `clear` |
| `copilot-led ports` | serial ports (`port<TAB>chip<TAB>description`; ports with a chip name are probed automatically) and USB HID boards, Digispark and Beetle (`path<TAB>HID<TAB>Copilot Status LED`) |
| `copilot-led autostart on\|off\|status` | start the app at login |

- `state` without `--session` writes to the `manual` session. It persists like a regular session until its TTL runs out (12 h for `attention`), so remove it after testing: `copilot-led state clear --session manual`.
- ⚠️ `state clear` without `--session` forgets **all** sessions, including real Copilot sessions.
- `status` and `state` talk to the running app; if it isn't running, they exit with code 1 and `The app is not running on port 8787 (...)`.

## Start at login

```bash
copilot-led autostart on      # or the "Start at login" menu item
copilot-led autostart status
copilot-led autostart off
```

It takes effect at the next login.

| OS | Where |
|---|---|
| macOS | LaunchAgent `~/Library/LaunchAgents/io.github.alekseigolikov.copilot-led.plist` |
| Windows | registry key `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, value `CopilotLED` (through `pythonw.exe`, no console window) |
| Linux | `~/.config/autostart/copilot-led.desktop` |

It runs `python -m copilot_led` from the same environment (the pipx venv) **without command-line options**, so keep all settings in `config.json`. If you've reinstalled the app into a different environment, run `autostart on` again. `autostart on` and `off` also remove the earlier version's entry (`copilot-status-led`).

## Local HTTP API

The server listens only on `127.0.0.1:<port>`.

| Request | Response |
|---|---|
| `POST /hook/<event>` | A hook event; the body is JSON with the event's metadata fields (which fields the hooks send: [Copilot/README.md](../Copilot/README.md#what-data-goes-to-the-app)). Always `200 {}`, even on error: a hook must not get in Copilot's way. The event name can also go in the body: `POST /hook` with a `hook_event_name` field. |
| `POST /state` | `{"state": "working", "session": "manual"}`, like the `state` command. Returns the status; `400` for an invalid state. |
| `GET /status` | JSON: `state`, `label`, `sessions`, `events` (the last 50), `display`, `paused`, `device`, `version`. |
| `GET /` | HTML status page, refreshed every 2 s. |

Requests with an `Origin` header (from web pages) or with a `Host` other than `127.0.0.1`, `localhost` and `[::1]` get `403`, which protects against websites and DNS rebinding. Besides the Copilot CLI names (`userPromptSubmitted`, `sessionId`), VS Code / Claude Code style variants (`UserPromptSubmit`, `session_id`) are accepted too. The request body can be up to 8 MiB, the whole request must arrive within 10 s, and at most 32 connections are allowed at once.

The app immediately strips an event's body down to the metadata fields with simple values; everything else (the prompt text, tool arguments, notification and error texts, if another client sent them) is dropped. Request bodies are not written to the log. The status shows only a session's state, folder (`cwd`) and a short description of its event (the tool name, "Copilot needs your permission", "Model error" and so on), and `events` shows the time, session, subagent (`agent`, empty for the main agent), event and result.

To check by hand that events arrive:

```bash
curl -s --noproxy '*' -X POST http://127.0.0.1:8787/hook/userPromptSubmitted -d '{"sessionId":"test"}'
copilot-led state clear --session test
```

## USB HID (Digispark, Beetle)

Instead of WLED, you can use a board with custom firmware: a Digispark ATtiny85 ([Device/Digispark](../Device/Digispark/README.md)) or a Beetle ATmega32U4 ([Device/Beetle](../Device/Beetle/README.md)). To the app they are the same: a USB HID device `16c0:05df` "Copilot Status LED" with the same protocol; they need no drivers to work.

- The transport is `hid`; in `auto` mode, these boards are checked first. `copilot-led ports` lists the boards it finds.
- After it is plugged in, a Digispark runs as a bootloader for ~5 s and only then shows up as "Copilot Status LED"; a Beetle shows up right away.
- The `hidapi` Python package is required. It is installed with the app on x86, x86-64 and ARM64, except Windows on ARM: prebuilt wheels exist for it there. On other platforms (for example, Windows on ARM and 32-bit ARM Linux), install it yourself; it will be built from source:

  ```bash
  pipx inject copilot-led hidapi     # or: pip install hidapi in the app's venv
  ```

- Linux: install the udev rule, otherwise only root can access the device, then replug the board (one rule covers both boards):

  ```bash
  sudo cp Device/Digispark/99-copilot-led.rules /etc/udev/rules.d/
  sudo udevadm control --reload-rules && sudo udevadm trigger
  ```

- The board draws the effects itself: it receives the color, brightness and speed `sx` (`ix` is not used). WLED effects from `looks` are mapped as follows: 0 Solid, 1 Blink, 2 Breathe, 47 Loading ("comet"); any other `fx` is shown as solid light.

## Troubleshooting

- **The indicator doesn't react to Copilot.** Run `copilot-led status`.
  - `The app is not running`: start the app. Without it, the hooks silently do nothing, and Copilot works as usual.
  - No events in `events`: the hooks don't fire. Check that the plugin is installed and enabled and that the folder is trusted ([Copilot/README.md](../Copilot/README.md#verifying-the-setup)).
  - Windows: if there are no events although the plugin is enabled and the folder is trusted, run `$ExecutionContext.SessionState.LanguageMode` in PowerShell. The hooks need `FullLanguage`. `ConstrainedLanguage` mode is turned on by company policies (for example, AppLocker or WDAC). It blocks the .NET calls the hooks are built on, so on that computer the hooks silently do nothing. Only an administrator can fix this: ask for an exception to the policy.
  - There are events, but `device` shows `"connected": false`: see the next item.
- **`LED: not connected`.** The reason is in `device.error` (`copilot-led status`) and in `app.log`; for common problems with USB HID boards, a short hint also shows in the menu: `LED: not connected (<hint>)`.
  - Wi-Fi: check that `http://copilot-led.local/` or the board's IP opens in a browser, that you're on the same network, and that a VPN isn't getting in the way. If needed, add the IP to `hosts`.
  - USB: check that the port shows up in `copilot-led ports` and has a chip name (if not, set `serial_port`). WLED must answer the version request within ~6 s (115200 baud).
  - USB HID boards (see [above](#usb-hid-digispark-beetle)): `install hidapi: …` (only with `"transport": "hid"`; in `auto` mode, HID is simply skipped without `hidapi`) — install `hidapi`; `no USB permission: install the udev rule` (Linux) — install the udev rule; `firmware protocol N is not supported` — the app and firmware versions are incompatible, update the one that's behind.
  - Windows: the board is plugged in, but `copilot-led ports` says `No USB HID boards (Digispark, Beetle) found`, and Device Manager lists it under "libusb-win32 devices" as DigiUSB. The DigiUSB driver installed by `Install Drivers.exe` from Digistump Drivers has taken it over, and with that driver Windows doesn't see the board as HID. Remove this driver in PowerShell as administrator and replug the board (the Digispark bootloader driver stays):

    ```powershell
    Get-WindowsDriver -Online | Where-Object OriginalFileName -like '*\digiusb.inf' | ForEach-Object { pnputil /delete-driver $_.Driver /uninstall /force }
    ```

  - Once it's fixed, click "Reconnect LED" in the menu.
- **`Cannot listen on 127.0.0.1:8787 ... Is the app already running?`** The app is already running (see the icon or `copilot-led status`), or another program holds the port: `lsof -iTCP:8787 -sTCP:LISTEN` (macOS/Linux), `netstat -ano | findstr :8787` (Windows).
- **The serial port is busy or access is denied.** Close the programs that hold the port (Serial Monitor in Arduino IDE/PlatformIO, esptool). Linux: the `dialout`/`uucp` group, see [First setup](#first-setup).
- **On Linux, the icon has no menu.** PyGObject/AppIndicator were not found, see [Requirements](#requirements). To quit, press Ctrl+C in the terminal or end the process.
- **Settings didn't apply.** Check `app.log`: invalid values are replaced with the defaults; `port` applies only after a restart.
- **Red comes on ~30 s after an error, not right away.** That's by design, see [States](#states).

## Development

```bash
cd App
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
python -m pytest
```
