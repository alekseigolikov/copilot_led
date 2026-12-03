# Device: WS2812B ring on an ESP8266 with WLED

**English** | [Русский](README.ru.md)

A ring of 12 WS2812B LEDs, an ESP8266 board, and the ready-made [WLED](https://kno.wled.ge/) firmware. You don't need to write your own firmware: the app ([App/README.md](../App/README.md)) controls the ring through WLED's JSON API over Wi-Fi or a USB cable. The WLED v16.0.1 sources are in the `WLED/` submodule; you only need them for a [custom build](#custom-wled-build-optional).

## Device options

| Option | Connection to the computer | Instructions |
|---|---|---|
| **ESP8266 + WLED** (recommended) | Wi-Fi or USB | this file |
| **Digispark ATtiny85** | USB only (HID), no Wi-Fi | [Digispark/README.md](Digispark/README.md) |
| **Beetle ATmega32U4** | USB only (HID), no Wi-Fi; hardware USB, starts right away | [Beetle/README.md](Beetle/README.md) |

An ESP32 with WLED works too: the modes and setup are the same; just pick the data GPIO for your board (WLED's default on the ESP32 is GPIO 16).

## Which ESP8266 board

| Board | USB | Flash | WLED file | Connection modes |
|---|---|---|---|---|
| Wemos D1 mini, NodeMCU, and clones | yes (CH340 or CP2102 chip) | 4 MB | `WLED_16.0.1_ESP8266.bin` | all three |
| ESP-01 / ESP-01S | no | 1 MB | `WLED_16.0.1_ESP01.bin` | Wi-Fi only (1 and 2) |

Use an ESP-01 only if you already have one:

- flashing needs a 3.3 V USB-UART adapter, with GPIO0 connected to GND at power-on (on ESP-01 "programmer" adapters, a switch does this);
- the module runs on 3.3 V (not 5 V!), the ring on 5 V, the grounds are common, and data comes from GPIO2;
- the ESP01 build has no over-the-air (OTA) updates; you update it only through the adapter;
- old modules with 512 KB of flash won't work (`esptool -p COM5 flash-id` shows the size).

## Wiring

```text
D1 mini / NodeMCU                        WS2812B ring
5V (VIN on NodeMCU) ────────────────┬──── 5V
                                    │ +
                                  ═════  100–220 µF, ≥ 6.3 V
                                  ═════  (at the ring)
                                    │
GND ────────────────────────────────┴──── GND
D4 = GPIO2 ───[ 330 Ω ]────────────────── DIN (input, not DOUT)
```

- The 330 Ω resistor goes in series with the data wire, close to the ring. The capacitor goes between 5V and GND at the ring; mind the polarity. On USB power, use no more than 220 µF: a larger capacitor causes an inrush current when plugged in, which can make the USB port shut off and the board reboot. Use 470–1000 µF only when the ring runs from a separate 5 V power supply.
- A 3.3 V signal into a ring powered from 5 V usually works with a short wire (up to ~30 cm). If it flickers, add a 74AHCT125 level shifter powered from 5 V.
- The blue LED on the ESP-12 module is also on GPIO2 and blinks when the ring updates. That's normal.
- Don't connect the ring to GPIO1/GPIO3 (TX/RX): they're the board's USB port, and WLED then stops working over USB.
- **Power.** 12 LEDs × ~60 mA ≈ 0.7 A at full white, while a USB port supplies 500 mA. So turn on WLED's current limiter at 450 mA (see [first setup](#first-wled-setup)). The app's colors at brightness 120 draw up to ~150 mA.

## Flashing WLED

In Chrome or Edge on your computer:

1. Connect the board with a USB cable **that carries data** (many cables are charge-only).
2. Open https://install.wled.me and choose version 16.x (as in the submodule) or newer, the **Plain** variant (you don't need Audioreactive).
   - D1 mini / NodeMCU: **Basic** mode; it installs the 4 MB build.
   - ESP-01: **Advanced** mode → Flash size **1MB**.
3. **Install** → choose the board's port → check "Erase device" (wipes the board) → confirm and wait for it to finish.
4. The installer offers to set up Wi-Fi: enter your home network (mode 1) or skip this step.

If the port doesn't show up, you need a USB-UART driver: CH340 (rectangular chip) or CP2102 (square chip). Under "No device found?", the installer links to the drivers.

If the site can't download the firmware (this happens on corporate networks), download the `.bin` from the [WLED release on GitHub](https://github.com/wled/WLED/releases/tag/v16.0.1) and flash it with [esptool](https://docs.espressif.com/projects/esptool/):

```bash
pipx install esptool             # or pip install esptool inside a venv
esptool -p COM5 erase-flash      # port: Linux /dev/ttyUSB0, macOS /dev/cu.usbserial-…
esptool -p COM5 write-flash 0x0 WLED_16.0.1_ESP8266.bin
```

Or build the firmware yourself; see [Custom WLED build](#custom-wled-build-optional).

## First WLED setup

1. Until Wi-Fi is set up, WLED opens its own access point, **WLED-AP**, with the password **wled1234** (in the custom build, **Copilot-LED** with the same password). Connect to it from a phone or laptop; the page opens on its own, and if it doesn't, go to http://4.3.2.1.
2. **Config → LED & Hardware**:
   - turn on "Enable automatic brightness limiter" and set "Maximum PSU Current" to **450** mA;
   - under "LED outputs": type **WS281x RGB**, "Color Order" **GRB**, "Length" **12**, "GPIO" **2**. GPIO 2, WS281x, and GRB are already WLED's defaults, so usually only the length changes (30 → 12);
   - "General settings" → "Power up": **uncheck** "Turn LEDs on after power up/reset". Otherwise, after power-on the ring lights up in WLED's default orange, just like our "attention" (Copilot is waiting for you);
   - **Save**.
3. **Config → WiFi & Network**: set it up for your [connection mode](#three-connection-modes). On the same page, set "mDNS address" to `copilot-led` (already set in the custom build): the board becomes reachable at http://copilot-led.local, and the app finds it with no setup. **Save & Connect**.
4. Check: pick a color on WLED's main page; the ring should light up in that color.

## How the app finds the ring

The app sends WLED a complete state (color, effect, brightness) through WLED's JSON API. The `transport` key in the app's `config.json` ([all settings](../App/README.md#settings)) selects the channel:

| `transport` | Channel | Where it looks |
|---|---|---|
| `http` | Wi-Fi: `POST http://<address>/json/state` | the addresses in `hosts`, in order; by default `copilot-led.local`, then `4.3.2.1` (only when on the WLED-AP Wi-Fi) |
| `serial` | USB: the same JSON to the board's port, 115200 baud | ports with CH340, CP210x, FTDI, PL2303, or Espressif chips; for another chip, set `serial_port` |
| `auto` (default) | the first one found | USB HID (Digispark, Beetle) → WLED over USB → WLED over Wi-Fi |

`copilot-led ports` shows the ports and their chips. In the tray icon's menu, the "LED: …" line shows what the app is connected to; "Reconnect LED" starts the search again.

## Three connection modes

| | 1. Shared Wi-Fi | 2. Computer's hotspot | 3. USB only |
|---|---|---|---|
| When | at home | no Wi-Fi, or it's closed to IoT, but a hotspot is allowed | a work network where IoT isn't allowed |
| `transport` | `http` or `auto` | `http` or `auto` | `serial` or `auto` |
| Pros | no cable to the computer; the WLED page is always at hand | your own network with the laptop; no router needed | no network at all; power over the same cable |
| Cons | 2.4 GHz only; guest networks isolate devices | you turn the hotspot on by hand; often blocked on corporate laptops | the board is plugged into this computer; the WLED page is only available for 5 min after power-on; ESP-01 won't work |

### 1. Shared Wi-Fi network

1. WLED → Config → WiFi & Network: enter your network's "Network name (SSID…)" and "Network password" (the ESP8266 only sees **2.4 GHz**), set "mDNS address" to `copilot-led` → **Save & Connect**. WLED's access point closes, and the board gets an address from the router.
2. Open http://copilot-led.local in a browser. If the name doesn't work, find the board's IP in the router's client list and preferably pin it there (DHCP reservation).
3. App: with the mDNS name `copilot-led`, there's nothing to set up. With an IP:

   ```json
   {"transport": "http", "hosts": ["192.168.1.50"]}
   ```

WLED remembers up to three networks (the "+" button), for example your home network and your laptop's hotspot, and connects to whichever is available.

### 2. The computer's hotspot

Windows 10/11:

1. Settings → Network & internet → Mobile hotspot. In its properties, set the name, password, and **Network band: 2.4 GHz**. If Windows still says it's sharing a 5 GHz network, the adapter can't do that (this often happens while it's connected to 5 GHz Wi-Fi itself), and the ESP8266 won't see that network.
2. Turn off "Power saving" (otherwise the hotspot turns off when nothing is connected to it) and turn on the hotspot.
3. In WLED (through its access point), enter the hotspot's name and password → **Save & Connect**. The board shows up in the hotspot's list of connected devices with an address of **192.168.137.x**.
4. App: try `copilot-led.local` (the default); if the app doesn't find the board, add this IP to `hosts`.

After the computer restarts, you have to turn the hotspot on again.

macOS: System Settings → General → Sharing → Internet Sharing. A Mac can't share Wi-Fi over Wi-Fi: the internet connection has to come over Ethernet (or through a USB/Thunderbolt adapter). Share to Wi-Fi, and in "Wi-Fi Options" choose channel 1, 6, or 11 (2.4 GHz).

### 3. USB only

1. Connect the D1 mini / NodeMCU with a data cable. In `auto` mode, the app finds the board by itself; you can also set it explicitly:

   ```json
   {"transport": "serial", "serial_port": "COM5"}
   ```

   You need `serial_port` if the chip isn't in the list above or there are several boards; an empty value means auto-detect.
2. You don't have to set up Wi-Fi in WLED (or you can keep your home network: at work, the board just won't connect to it). But then WLED keeps its own access point open, which is unnecessary in an office. Config → WiFi & Network → "Configure Access Point":
   - "AP opens:" **Temporary (no connection after boot)** — the access point runs for 5 minutes after power-on (enough time to get into the settings) and closes if nobody is connected to it;
   - "AP password": your own, at least 8 characters, instead of `wled1234`;
   - **Save & Connect**, then reconnect the board (to reboot it) so the access point is sure to close.
3. **Don't choose** "Never (not recommended)" and don't clear "AP SSID": if the board isn't connected to Wi-Fi, you won't be able to get into the web UI. If this has already happened:
   - hold the GPIO0 button (FLASH on NodeMCU; the D1 mini has no button, so short D3 to GND with a wire) for 5–10 s and release it: an access point opens with the default name and password;
   - holding it longer than 10 s resets all WLED settings;
   - or reflash with an erase (install.wled.me or `esptool erase-flash`).

Important for USB:

- The port speed is 115200: in Config → Sync Interfaces → Serial, leave "Baud rate" at 115200.
- The board may reboot when the port opens; the app waits up to 6 s for an answer, so this is normal.
- Don't open the port in other programs (a serial monitor, the WLED installer) while the app needs it. Close the app (Quit) before flashing.

### Why not connect the computer to WLED's access point

The app can do this (`4.3.2.1` is in `hosts` and is tried when the computer is connected to the WLED-AP Wi-Fi), but the computer's Wi-Fi is then taken up by the WLED network, which has no internet: you lose your usual network, and Copilot with it. WLED's access point is for setup only.

## Custom WLED build (optional)

[`ESP8266/platformio_override.ini`](ESP8266/platformio_override.ini) is a `copilot_led` environment based on WLED's `nodemcuv2` (ESP8266, 4 MB). It sets defaults for this ring: GPIO 2, 12 WS281x GRB LEDs, a 450 mA current limiter, mDNS `copilot-led`, `Copilot-LED` as the device and access point name (password `wled1234`), and no audioreactive. After flashing, you still need to uncheck "Turn LEDs on after power up/reset" (there's no build flag for it) and set up Wi-Fi for your mode.

You need [PlatformIO Core](https://docs.platformio.org/en/latest/core/installation/index.html) (`pipx install platformio`) and Node.js ≥ 20 in `PATH`: PlatformIO runs `npm ci` and the web UI build by itself. From the repository root:

```bash
git submodule update --init Device/WLED
cp Device/ESP8266/platformio_override.ini Device/WLED/
cd Device/WLED
pio run -e copilot_led -t upload        # explicit port: --upload-port COM5
```

- The resulting file is `Device/WLED/build_output/release/WLED_16.0.1_ESP8266.bin`; you can also flash it with esptool.
- WLED's own `.gitignore` ignores the copied `platformio_override.ini` and the build output (`.pio/`, `node_modules/`, `build_output/`, `wled00/html_*.h`), so the submodule stays clean.
- The flags only set **defaults**: they take effect on a clean board. If the board already had WLED with its own settings, erase the flash before flashing:

  ```bash
  pio run -e copilot_led -t erase
  pio run -e copilot_led -t upload
  ```

  Or reset the settings: Config → Security & Updates → check "Factory reset" → Save. The message after the reset mentions WLED-AP, but the access point will be named Copilot-LED.
- You can hard-code your own Wi-Fi network with the `CLIENT_SSID`/`CLIENT_PASS` lines (commented out in the file), but only in a local copy; don't commit the password.
- The release name is still `ESP8266`, so later you can update with an official `WLED_x.y.z_ESP8266.bin` through Config → Security & Updates → "Update WLED" (WLED checks the release name).
- ESP-01: in the file, replace both `env:nodemcuv2` with `env:esp01_1m_full` to get `WLED_16.0.1_ESP01.bin` (the flash is 99% full).
- Verified: both builds compile with WLED v16.0.1 (ESP8266: RAM 57%, flash 88.5%). The custom build hasn't been tested on hardware.

## Troubleshooting

| Symptom | What to check |
|---|---|
| The ring doesn't light up | the data wire is on **DIN** (DI), not DOUT (DO); GPIO 2 = D4; common ground; "Length" 12; turn on a color by hand on the WLED page |
| Wrong colors (for example, red instead of green) | "Color Order": GRB; some rings are RGB |
| Flickering, random colors | the capacitor and the 330 Ω resistor, a short data wire, common ground; if that doesn't help, a 74AHCT125 |
| The board reboots at high brightness | power: the 450 mA current limiter, another USB port, or a power supply |
| install.wled.me doesn't download the firmware | the file from the GitHub release + esptool; see [Flashing WLED](#flashing-wled) |

The app doesn't find the board:

- Over USB: if `copilot-led ports` shows no port, the cable is charge-only or the CH340/CP210x driver is missing; if the port has no chip name, set `serial_port`; if a serial monitor or the installer tab holds the port, close them. Linux: the `dialout` group ([App/README.md](../App/README.md#first-setup)); on Ubuntu, the CH340 port may disappear right away because of the `brltty` package: `sudo apt remove brltty`.
- Over Wi-Fi: open `http://copilot-led.local` or the board's IP in a browser. If only the IP opens, add the IP to `hosts`; if the IP doesn't open either, check that the network is 2.4 GHz and not a guest network (guest networks isolate devices).
- Then use "Reconnect LED" in the tray icon's menu or `copilot-led status`; for everything else, see [App/README.md](../App/README.md#troubleshooting).
