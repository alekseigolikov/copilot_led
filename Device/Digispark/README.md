# Device: Digispark ATtiny85 (USB HID)

**English** | [Русский](README.ru.md)

A cheap alternative to [ESP8266 + WLED](../README.md) without Wi-Fi: a Digispark ATtiny85 board with custom firmware drives the same ring of 12 WS2812B LEDs. The computer sees the board as the USB HID device `16c0:05df` "Copilot Status LED"; no drivers are needed to use it. The ring is controlled by the app from [App](../../App/README.md#usb-hid-digispark-beetle) (transport `hid`; in `auto` mode, the app looks for USB HID boards first).

> The firmware hasn't been tested on a real board yet: it builds, and the effects have been checked by a test on a PC.

A similar board with hardware USB is the [Beetle ATmega32U4](../Beetle/README.md): to the computer it's the same device, but it starts right after it's plugged in and can be flashed without drivers.

## Limitations compared to WLED

- USB only: no Wi-Fi, web interface, or WLED app.
- The effects are built into the firmware: off, solid, blinking, "breathing", and "comet". The app sets the effect, color, brightness, and speed; WLED effects from the app's settings are mapped to these five.
- After the board is plugged in, the Micronucleus bootloader runs for ~5 s, and only then does the board show up as "Copilot Status LED".
- The firmware caps the brightness (`MAX_BRIGHTNESS`, 140 of 255 by default) so that the ring doesn't draw more than 500 mA from USB.
- The board doesn't turn the ring off by itself: the last effect it received stays on as long as USB power is present, including when the app has exited without turning the ring off, or the computer has gone to sleep without cutting power to its ports (the firmware doesn't support USB suspend).

## Wiring

You'll need: a Digispark ATtiny85 (the original or a clone with the Micronucleus bootloader), a ring of 12 WS2812B LEDs, a 330 Ω resistor, and a 100–220 µF capacitor.

```text
Digispark                            WS2812B ring
5V ─────────────────────────────┬──── 5V
                                │ +
                              ═════  100–220 µF, 6.3 V or higher
                              ═════  (at the ring)
                                │
GND ────────────────────────────┴──── GND
P2 ───[ 330 Ω ]────────────────────── DIN (input, not DOUT)
```

- Put the 330 Ω resistor in series with the data wire, close to the ring. Connect the capacitor between 5V and GND at the ring, observing polarity. When the ring is powered from USB, use no more than 220 µF: a larger capacitor causes an inrush current on plug-in that can make the USB port shut down and the board reset. Use 470–1000 µF only when the ring is powered from a separate 5 V supply.
- The ATtiny85 runs on 5 V, so no level shifter is needed.
- Don't use P3 and P4, which are the USB lines, or P5, which is the reset pin. P0 and P1 also work (see `LED_PIN` in [build options](#build-options)), but on most boards the onboard LED is on P1 (on model B boards, on P0): normally it shows the state (see [below](#onboard-led)), but on the data pin it would only flicker when the ring updates.
- **Power.** 12 LEDs × ~60 mA ≈ 0.7 A at full white, while a USB port supplies 500 mA. That's why the firmware limits the brightness: with `MAX_BRIGHTNESS` = 140, full white draws ~0.4 A.

## Building and flashing

You need Python 3; PlatformIO downloads the AVR compiler and the `micronucleus` tool by itself on the first build (internet access required). You don't need the Arduino IDE.

1. Windows: first install the [bootloader driver](#drivers). Linux: install the [udev rules](#drivers), otherwise only root can flash the board.
2. Install PlatformIO and start flashing from the repository root:

   ```bash
   pipx install platformio
   cd Device/Digispark
   pio run -t upload
   ```

   If you don't have pipx: on Windows, run `py -m pip install --user pipx`, then `py -m pipx ensurepath`, and open a new terminal; on other OSes, see the [pipx documentation](https://pipx.pypa.io/). `pip install platformio` also works, but the system Python of recent Linux distributions and Homebrew's Python refuse it with `externally-managed-environment`; there you need pipx or a venv.

3. When `> Please plug in the device (will time out in 60 seconds)` appears, plug in the board within 60 s. If it was already plugged in, unplug it and plug it back in: the bootloader waits for firmware for only ~5 s after it's plugged in.
4. Flashing is done when `>> Micronucleus done. Thank you!` appears. A couple of seconds later, the ring spins a dim white "comet" once; this is the self-test.

To build only, without flashing: `pio run` (the end of the output shows how much Flash and RAM is used; the Flash limit is 6012 bytes).

## Drivers

| OS | Flashing (bootloader `16d0:0753`) | Use with the app (HID `16c0:05df`) |
|---|---|---|
| Windows | libusb-win32 driver required, see below | not needed; the DigiUSB driver gets in the way, see below |
| Linux | udev rules | the same udev rules |
| macOS | not needed | not needed |

**Windows.** Only the bootloader needs a driver, so you need it only for flashing. Use [Zadig](https://zadig.akeo.ie/) to install the **libusb-win32** driver for the `16D0 0753` device. The bootloader is visible for only ~5 s after the board is plugged in, so select it in the list and click Install Driver right away (if it isn't listed, use Options → List All Devices).

Don't install the Digistump Drivers package (`Install Drivers.exe`): besides the bootloader driver, it installs the DigiUSB driver, which also claims the board running our firmware (`16c0:05df`, like the Beetle), and then the app can't see the board. If it's already installed, remove it; see [App/README.md](../../App/README.md#troubleshooting).

**Linux.** Without the rules, only root can flash the board or open it from the app. The [99-copilot-led.rules](99-copilot-led.rules) file gives all users access to the bootloader and to the HID device (`hidraw` and `usb`), but only to the one named "Copilot Status LED", not to every device with the shared `16c0:05df`. To install it, run this from the repository root, then replug the board:

```bash
sudo cp Device/Digispark/99-copilot-led.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
```

## Operation

1. For the first ~5 s after the board is plugged in, the bootloader runs; then the firmware starts. The ring is off.
2. About 2 s after the computer has recognized the board (or after power-on, if the board is powered without a computer), the ring spins a dim white "comet" once (~1 s) and goes dark. If the app has already sent a state, there's no self-test.
3. From then on, the ring shows what the app sends. The board renders the effects itself (~50 fps), so the app sends data only when the state changes and, for reliability, once every 30 s.

To check it with the app: `copilot-led ports` shows the board it found, and `copilot-led state working` turns on a blue "comet" (for details, see [App/README.md](../../App/README.md#usb-hid-digispark-beetle)).

### Onboard LED

The board's onboard LED mirrors the state. It can't show colors, so each ring effect has its own pattern:

| State (ring effect) | LED |
|---|---|
| `working` ("comet") | "heartbeat": smoothly glows up to half brightness and fades out, once every 5 s |
| `attention` ("breathing") | on for 1 s, off for 1 s |
| `error` (blinking) | two short flashes (0.1 s each, with a 0.2 s gap), 2 s pause |
| `done` (solid) | steady on, at the ring's brightness |
| `idle` | off; with `idle: "dim"`, glows dimly |

The pattern depends on the effect, not on the state: if you change the effects in the app's `looks`, the pattern changes too. The firmware drives pin P1 (the onboard LED on most boards). If yours has it on P0 (model B), set `STATUS_LED_PIN=0`; to turn it off, set `STATUS_LED=0`; the pattern timings are set with `MONO_*` (see [build options](#build-options)). If the ring is connected to the LED's pin, the pattern turns off automatically.

## Protocol

This is the contract with the app (`App/copilot_led/wled.py`): it can only be changed together with the app. The device is a HID device with usage page `0xFF00` (vendor-defined) and no report IDs: one Feature report and one Input report, 8 bytes each; the computer reads the Input report through the interrupt-IN endpoint (EP1) every 20 ms. In hidapi, a `0x00` byte (the report ID) is added before the data; it isn't sent over USB.

Command: SET_REPORT (Feature), computer → board:

| Byte | Meaning |
|---|---|
| 0 | command: `0x01` = show an effect; other commands are ignored |
| 1 | effect: 0 off, 1 solid, 2 blinking, 3 "breathing", 4 "comet"; unknown values are shown as solid |
| 2, 3, 4 | red, green, blue, 0–255 (before brightness is applied) |
| 5 | brightness 0–255; the firmware caps it at `MAX_BRIGHTNESS` (140) |
| 6 | speed 0–255, like `sx` in WLED: 128 is normal, higher is faster |
| 7 | reserved, 0 |

Status: GET_REPORT (Feature) and every Input report, board → computer:

| Byte | Meaning |
|---|---|
| 0, 1 | `C`, `S` (`0x43`, `0x53`) |
| 2 | protocol version: 1 |
| 3, 4 | firmware version: 0, 1 |
| 5 | number of LEDs (`NUM_LEDS`) |
| 6 | effect from the computer's last command (0–4) |
| 7 | brightness from the computer's last command (already capped) |

Effects (s is the speed from byte 6):

| Effect | What it looks like | Period, ms (at s = 128) |
|---|---|---|
| 0 off | all LEDs off | — |
| 1 solid | the whole ring in one color | — |
| 2 blinking | on and off in equal halves | 2000 − 6·s (1232) |
| 3 "breathing" | smoothly from ~8% to 100% brightness and back | 4000 − 12·s (2464) |
| 4 "comet" | a bright "head" and three fading "tail" LEDs run around the ring from DIN to DOUT | one revolution: 2000 − 6·s (1232) |

To test without the app (Python, `pip install hidapi`):

```python
import hid

dev = hid.device()
dev.open(0x16C0, 0x05DF)  # first device with these IDs; the app also checks the names
dev.send_feature_report([0x00, 0x01, 4, 0, 0, 255, 128, 128, 0])  # blue "comet"
print(bytes(dev.get_feature_report(0, 9)))  # b'\x00CS\x01\x00\x01\x0c\x04\x80' (on some OSes without the leading \x00)
dev.close()
```

## Build options

Set them in `platformio.ini` (`build_flags`); after a change, flash the board again (`pio run -t upload`). The code has the same defaults, and invalid values stop the build.

| Option | Default | Meaning |
|---|---|---|
| `NUM_LEDS` | 12 | number of LEDs, 1–60 |
| `LED_PIN` | 2 | data pin: 0, 1, or 2 (P0, P1, P2) |
| `MAX_BRIGHTNESS` | 140 | brightness cap, 1–255 |
| `STATUS_LED` | 1 (0 if `LED_PIN` = `STATUS_LED_PIN`) | 1: the onboard LED shows the state; 0: the firmware leaves it alone |
| `STATUS_LED_PIN` | 1 | onboard LED pin: 1 or 0 (P1, P0) |
| `MONO_*` | see [Common](../Common/README.md#onboard-led) | onboard LED pattern timings |

More LEDs need a lower brightness cap, about 140 × 12 / `NUM_LEDS` (70 for 24 LEDs); otherwise the build warns that white may draw more than 500 mA from USB. Alternatively, power the ring from a separate 5 V supply: then connect only GND and DIN to the board, and you can raise `MAX_BRIGHTNESS` to match the supply's current rating.

## Troubleshooting

- **`pio run -t upload` doesn't see the board** (`timed out`). Plug in the board after the `Please plug in the device` message (if it was already plugged in, replug it). On Windows, you need the [bootloader driver](#drivers); on Linux, the udev rules.
- **The board isn't detected or keeps reconnecting.** Try another port (preferably USB 2.0), a short cable, or a powered hub: some USB 3 ports don't work well with low-speed V-USB devices, and an unpowered hub may refuse a board that requests 500 mA.
- **The app doesn't find the board.** Wait ~5 s after plugging it in (the bootloader is running) and check `copilot-led ports`; on Linux, check the udev rules; on Windows, check whether the DigiUSB driver has claimed the board ([App/README.md](../../App/README.md#troubleshooting)); on Windows on ARM and 32-bit ARM Linux, check the `hidapi` package (see [App/README.md](../../App/README.md#usb-hid-digispark-beetle)).
- **The ring doesn't light up, not even for the self-test.** The data wire must go to DIN (the arrows on the ring point from DIN to DOUT), the board's GND must be connected to the ring's GND, and the pin must match `LED_PIN`.
- **Flickering or random colors.** Check the capacitor and the 330 Ω resistor, and shorten the data wire. If the ring flashes only during the first ~5 s after plug-in, while the bootloader is running (the board's data output is floating then and picks up noise), add a 10 kΩ resistor between DIN and GND.

## For developers

| File | What's inside |
|---|---|
| `platformio.ini` | build: avr-gcc without Arduino, upload via micronucleus |
| `include/usbconfig.h` | V-USB settings: USB pins, VID/PID, manufacturer and product strings |
| `src/main.c` | USB HID and the protocol, frame output, the onboard LED, clock calibration |
| `lib/usbdrv/` | [V-USB](https://github.com/obdev/v-usb) (commit `825abb8`), unmodified, + `library.json` for PlatformIO |
| `../Common/` | shared with the Beetle: effects, report format, WS2812B output, PC test ([Common/README.md](../Common/README.md)) |

How USB and the LEDs get along. V-USB receives packets in an interrupt, while a WS2812B frame is sent with interrupts disabled (~0.4 ms for 12 LEDs), and a packet that arrives during that time is lost. The computer will resend it, but it's better not to interfere. So:

- the board renders the effects, and the computer sends commands only rarely;
- a frame is sent right after the computer has read the Input report (the next poll is at least ~8 ms away). If there are no polls for more than 100 ms (Linux doesn't poll until the device is opened; a board powered without a computer isn't polled at all), frames are sent on a timer every 20 ms;
- no frames are sent for 30 ms after any packet from the computer, or for 2 s after a USB bus reset;
- solid and "off" are refreshed once per second.

The 16.5 MHz clock comes from the internal oscillator. The bootloader calibrates it against USB, and the firmware repeats the calibration after each bus reset (using the USB frame length, like V-USB's `osccal.c`). The watchdog restarts the board (through the bootloader, so ~5 s without a connection) if the firmware hangs for more than 1 s.

The onboard LED is driven by Timer0 PWM (~4 kHz; Timer1 is the firmware's clock). The timer toggles the pin, so writing a frame to port B doesn't disturb it; `fx_mono_level()` from `../Common/src/effects.c` computes the level every 10 ms.

## License and USB ID

- The firmware, like the whole repository, is distributed under the GNU GPL v3 ([LICENSE](../../LICENSE)). This is compatible with the licenses of its parts: V-USB is under the GNU GPL v2 or v3 (text in `lib/usbdrv/License.txt`; obdev also offers a commercial license), and the WS2812B output is based on light_ws2812, under the GNU GPL v2 or later; its original header is kept in `../Common/src/ws2812.c`.
- `16c0:05df` is the shared VID/PID pair for V-USB HID devices; the terms are in `lib/usbdrv/USB-IDs-for-free.txt`. Such devices are told apart by their manufacturer and product strings (the app matches both in full), and the manufacturer string must contain an internet domain or email address that you own. `github.com/alekseigolikov` is the project's address, not your own domain, so if you give away or sell devices, put your own domain or email address in `include/usbconfig.h` (`USB_CFG_VENDOR_NAME` and its length, `USB_CFG_VENDOR_NAME_LEN`; the build checks the length) and the same value in `HID_MANUFACTURER` in `App/copilot_led/wled.py`; otherwise the app won't find the board. Both the app and the udev rules look for the product name "Copilot Status LED", so it's best not to change it.
