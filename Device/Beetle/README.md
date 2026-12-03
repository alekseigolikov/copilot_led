# Device: Beetle ATmega32U4 (USB HID)

**English** | [Русский](README.ru.md)

A variant of the [Digispark](../Digispark/README.md) device on a Beetle board (the DFRobot DFR0282 or a clone such as the CJMCU Beetle): an ATmega32U4 with the Arduino Leonardo bootloader. To the computer it is the same device: USB HID `16c0:05df` "Copilot Status LED" with the same protocol. It needs no drivers to work, and the app from [App](../../App/README.md#usb-hid-digispark-beetle) doesn't care which of the two boards is connected (`hid` transport).

> The firmware hasn't been tested on a real board yet: it builds, and the effects have been checked by a test on a PC.

How the Beetle is more convenient than the Digispark:

- USB is done in hardware, not in software (V-USB): no trouble with USB 3 ports, and sending frames to the LEDs doesn't interfere with it.
- The board starts right after it's plugged in, without the ~5 s wait for the bootloader.
- Flashing needs no drivers on any OS.

The one inconvenience: to flash the board again, you have to reset it by hand (see [Building and flashing](#building-and-flashing)).

## Limitations compared to WLED

- USB only: no Wi-Fi, web interface, or WLED app.
- The effects are built into the firmware: off, solid, blinking, "breathing", and "comet". The app sets the effect, color, brightness, and speed; WLED effects from the app's settings are mapped to these five.
- The firmware caps the brightness (`MAX_BRIGHTNESS`, 140 of 255 by default) so that the ring doesn't draw more than 500 mA from USB.
- The board doesn't turn the ring off by itself: the last effect it received stays on as long as there is USB power, including when the app has quit without turning the ring off, or the computer has gone to sleep without cutting power to its ports (the firmware doesn't support USB suspend mode).

## Wiring

You'll need a Beetle (ATmega32U4, 16 MHz, 5 V, Arduino Leonardo bootloader), a ring of 12 WS2812B LEDs, a 330 Ω resistor, and a 100–220 µF capacitor.

```text
Beetle                               WS2812B ring
5V ─────────────────────────────┬──── 5V
                                │ +
                              ═════  100–220 µF, 6.3 V or higher
                              ═════  (at the ring)
                                │
GND ────────────────────────────┴──── GND
D10 ──[ 330 Ω ]────────────────────── DIN (input, not DOUT)
```

- Put the 330 Ω resistor in series with the data wire, close to the ring. Connect the capacitor between 5V and GND at the ring, observing polarity. When the ring is powered from USB, use no more than 220 µF: a larger capacitor causes an inrush current on plug-in that can make the USB port shut down and the board reset. Use 470–1000 µF only when the ring is powered from a separate 5 V supply.
- 5V and GND are the board's power pins (often labeled `+` and `−`). The ATmega32U4 on the Beetle runs at 5 V, so you don't need a level shifter.
- The data pin is D10 (pin `10` on the board); D9 and D11 also work (see `LED_PIN` in [build options](#build-options)). The firmware doesn't support other pins for the ring.
- **Power.** 12 LEDs × ~60 mA ≈ 0.7 A at full white, while a USB port supplies 500 mA. That's why the firmware caps the brightness: at `MAX_BRIGHTNESS` = 140, full white draws ~0.4 A.
- The onboard "L" LED (D13, as on the Arduino Leonardo), if the board has one, mirrors the state with its own pattern (see [below](#onboard-led)). If there isn't one, you can add your own: an LED with a 330 Ω – 1 kΩ resistor between D9 or D11 and GND, and set `STATUS_LED_PIN`.

## Building and flashing

You need Python 3; PlatformIO downloads the AVR compiler, the Arduino core, and avrdude by itself on the first build (internet access required). You don't need the Arduino IDE. No drivers are needed for flashing or for normal use (Windows 10 and later, macOS, Linux), but on Linux you need access to the port and to the device; see [Linux](#linux). Windows: if you installed Digistump Drivers for a Digispark, their DigiUSB driver claims the Beetle too. Remove it; see [App/README.md](../../App/README.md#troubleshooting).

1. Connect the board and start flashing from the repository root:

   ```bash
   pipx install platformio
   cd Device/Beetle
   pio run -t upload
   ```

   If you don't have pipx: on Windows, run `py -m pip install --user pipx`, then `py -m pipx ensurepath`, and open a new terminal; on other OSes, see the [pipx documentation](https://pipx.pypa.io/). `pip install platformio` also works, but the system Python of recent Linux distributions and Homebrew's Python refuse it with `externally-managed-environment`; there you need pipx or a venv.

2. **First flash.** A new board usually runs an Arduino example sketch with a USB serial port, and the script puts the board into the bootloader by itself (`Resetting … into the bootloader (1200 bps)...`). If the bootloader doesn't show up, reset the board by hand as in step 3.
3. **Later flashes.** Our firmware doesn't create a USB serial port, so only a reset can put the board into the bootloader. When `Reset the board now: connect RST to GND…` appears, briefly connect RESET to GND with a wire. On the DFRobot Beetle, these are pins 5 and 6 of the ICSP header (clones may have a button or an RST pin). The bootloader waits 8 s for the firmware, and the script waits up to 60 s for the bootloader. Replugging USB won't help: on power-up the board starts the firmware right away.
4. It's done when PlatformIO prints `[SUCCESS]`. The board restarts right away, and the ring spins a dim white "comet" once: that's the self-test.

It's best to unplug other Arduino boards while flashing: the script finds the bootloader's port by itself and may mistake one of them for the Beetle.

To build without flashing, run `pio run` (at the end it shows how much Flash and RAM is used; the Flash limit is 28672 bytes). The two Arduino core warnings during the build, `Disabled serial console via USB (CDC)` and `you'll have to use the Arduino's reset button/pin to flash`, are expected: the USB serial port is disabled on purpose.

## Linux

- **Flashing.** The bootloader's port (`/dev/ttyACM*`) is accessible only to the `dialout` group (`uucp` on Arch). Add yourself to it and log in again:

  ```bash
  sudo usermod -aG dialout $USER
  ```

- **Using the app.** Without udev rules, only root can open the board. The Digispark rules work: they match the device by its name, "Copilot Status LED", which is the same on both boards ([99-copilot-led.rules](../Digispark/99-copilot-led.rules)). Install them (from the repository root), then replug the board:

  ```bash
  sudo cp Device/Digispark/99-copilot-led.rules /etc/udev/rules.d/
  sudo udevadm control --reload-rules && sudo udevadm trigger
  ```

## Operation

1. The firmware starts right after the board is plugged in (on power-up the bootloader doesn't wait), and the ring spins a dim white "comet" once (~1 s): that's the self-test. If the app has already sent a state, the self-test is cut short.
2. After that, the ring shows what the app has sent. The board renders the effects itself (~50 frames/s), so the app sends data only when the state changes, plus once every 30 s for reliability.

To check it with the app: `copilot-led ports` shows the board it found, and `copilot-led state working` turns on a blue "comet" (for details, see [App/README.md](../../App/README.md#usb-hid-digispark-beetle)).

### Onboard LED

The "L" LED (D13), if the board has one, mirrors the state. It can't show colors, so each ring effect has its own pattern:

| State (ring effect) | LED |
|---|---|
| `working` ("comet") | "heartbeat": smoothly glows up to half brightness and fades out, once every 5 s |
| `attention` ("breathing") | on for 1 s, off for 1 s |
| `error` (blinking) | two short flashes (0.1 s each, with a 0.2 s gap), 2 s pause |
| `done` (solid) | steady on, at the ring's brightness |
| `idle` | off; with `idle: "dim"`, glows dimly |

The pattern depends on the effect, not on the state: if you change the effects in the app's `looks`, the pattern changes too. To turn the LED off or move it to another pin, use `STATUS_LED` and `STATUS_LED_PIN`; for the pattern timings, `MONO_*` (see [build options](#build-options)).

## Build options

Set them in `platformio.ini` (`build_flags`); after a change, flash the board again (`pio run -t upload`). The same defaults are also written in the code, and invalid values stop the build.

| Option | Default | Meaning |
|---|---|---|
| `NUM_LEDS` | 12 | number of LEDs, 1–60 |
| `LED_PIN` | 10 | data pin: 9, 10, or 11 (D9–D11) |
| `MAX_BRIGHTNESS` | 140 | brightness cap, 1–255 |
| `STATUS_LED` | 1 (0 if `LED_PIN` = `STATUS_LED_PIN`) | 1: the onboard LED shows the state; 0: the firmware leaves it alone |
| `STATUS_LED_PIN` | 13 | that LED's pin: 13 ("L") or another PWM pin not used by the ring — 3 (SCL), 9, 10, 11; on a pin without PWM the "heartbeat" won't be visible (the build warns about it) |
| `MONO_*` | see [Common](../Common/README.md#onboard-led) | onboard LED pattern timings |

Don't remove the `-DCDC_DISABLED` flag: the board must be only an HID device, and without the flag the build stops.

More LEDs need a lower brightness cap, about 140 × 12 / `NUM_LEDS` (70 for 24 LEDs); otherwise the build warns that white may draw more than 500 mA from USB. Or power the ring from a separate 5 V supply: then connect only GND and DIN to the board, and you can raise `MAX_BRIGHTNESS` to match the supply's current.

## Troubleshooting

- **`pio run -t upload` prints `the bootloader's serial port did not appear`.** Reset the board (RESET to GND) after the `Reset the board now` message; on Linux, check the `dialout` group (see [Linux](#linux)). If the bootloader appeared but avrdude didn't make it in time (`programmer is not responding`), reset again: the bootloader waits only 8 s.
- **Linux: flashing aborts with a port error.** ModemManager may have grabbed the bootloader's port. Flash again, or stop it while flashing: `sudo systemctl stop ModemManager`.
- **The app doesn't find the board.** Check `copilot-led ports`; on Linux, the udev rules (see [Linux](#linux)); on Windows, whether the DigiUSB driver has claimed the board ([App/README.md](../../App/README.md#troubleshooting)); on Windows on ARM and 32-bit ARM Linux, the `hidapi` package (see [App/README.md](../../App/README.md#usb-hid-digispark-beetle)).
- **The ring doesn't light up, not even for the self-test.** The data wire must go to DIN (the arrows on the ring point from DIN to DOUT), the board's GND must be connected to the ring's GND, and the pin must match `LED_PIN`.
- **Flickering or random colors.** Check the capacitor and the 330 Ω resistor, and shorten the data wire. If the ring flares up only during flashing (while the bootloader runs, the data output floats and picks up noise), add a 10 kΩ resistor between DIN and GND.

## For developers

| File | What's inside |
|---|---|
| `platformio.ini` | build: the Arduino core without the USB serial port (`-DCDC_DISABLED`), upload via avrdude |
| `boards/copilot_beetle.json` | board definition for PlatformIO: a Leonardo with this device's USB IDs and strings |
| `upload.py` | finds the bootloader's port before avrdude runs: a 1200 baud reset, or a prompt to reset the board by hand |
| `src/main.cpp` | USB HID and the protocol, frame output, onboard LED |
| `../Common/` | shared with the Digispark: effects, report format, WS2812B output, PC test ([Common/README.md](../Common/README.md)) |

The protocol and testing without the app are the same as for the Digispark: [Digispark/README.md](../Digispark/README.md#protocol). There's one difference: the interrupt-IN endpoint exists (the HID standard requires it), but the Beetle doesn't send Input reports; the app doesn't read them anyway.

USB is done in hardware, through the Arduino core: a PluggableUSB module adds an HID interface with the same report descriptor as the Digispark's. The USB serial port (CDC) is disabled, so the board shows up only as an HID device, and it can't be put into the bootloader with a 1200 baud reset. The USB controller answers the computer by itself, so frames simply go out on a timer: every 20 ms for animations, once a second for solid light, and right away when the effect changes. The watchdog restarts the board if the firmware hangs for more than 1 s (for example, if the computer didn't send all of the SET_REPORT data); after such a reset, the bootloader starts the firmware right away.

The onboard LED uses `analogWrite()` (on D13, that's Timer4 PWM, ~490 Hz); its level is computed every 10 ms by `fx_mono_level()` from `../Common/src/effects.c`.

## License and USB ID

- The firmware, like the whole repository, is distributed under the GNU GPL v3 ([LICENSE](../../LICENSE)). This is compatible with the licenses of its parts: the Arduino core is under the GNU LGPL v2.1 or later; the WS2812B output is based on light_ws2812, under the GNU GPL v2 or later, and its original header is kept in `../Common/src/ws2812.c`.
- The USB IDs and strings are the same as on the Digispark: the shared pair `16c0:05df` (the terms are in [Digispark/README.md](../Digispark/README.md#license-and-usb-id); they also allow it for devices not based on V-USB). Here the strings are set in `boards/copilot_beetle.json`: the manufacturer in `vendor`, the product in `usb_product`. If you change the manufacturer, put the same value into `HID_MANUFACTURER` in `App/copilot_led/wled.py`; otherwise the app won't find the board. Both the app and the udev rules look for the product name "Copilot Status LED", so it's best not to change it.
