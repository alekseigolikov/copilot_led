# Shared code of the USB HID firmwares

**English** | [Русский](README.ru.md)

Code shared by the [Digispark](../Digispark/README.md) and [Beetle](../Beetle/README.md) firmwares: the effects, the HID report format (the contract with the app, see the [protocol](../Digispark/README.md#protocol)), and the WS2812B output. The boards include it as a PlatformIO library (`lib_deps = symlink://../Common` in their `platformio.ini`), so changes here go into both firmwares.

| File | What's inside |
|---|---|
| `src/effects.c`, `effects.h` | effects in plain C without AVR code, checked by the PC test: the ring, the onboard LED patterns, command parsing, and the status report |
| `src/ws2812.c`, `ws2812.h` | WS2812B output through port B (ATtiny85, ATmega32U4), a reworked [light_ws2812](https://github.com/cpldcpu/light_ws2812) |
| `library.json` | library description for PlatformIO |
| `host_test/` | effects test on the PC |

Run the effects test on the PC with `sh host_test/run.sh` (it uses `cc`; to use another compiler: `CC=clang sh host_test/run.sh`; AddressSanitizer and UBSan are enabled if the compiler supports them). The output should end with `… checks, 0 failed`.

## Onboard LED

`fx_mono_level()` turns a ring effect into a pattern for a single-color LED (the table is in the board READMEs: [Digispark](../Digispark/README.md#onboard-led), [Beetle](../Beetle/README.md#onboard-led)). The timings are defined at the top of `src/effects.c`; you can override them in the board's `build_flags`, for example `-DMONO_HEARTBEAT_MS=3000`:

| Option | Default | Meaning |
|---|---|---|
| `MONO_HEARTBEAT_MS` | 5000 | `working`: "heartbeat" period, ms |
| `MONO_HEARTBEAT_PEAK` | 64 | `working`: peak "heartbeat" brightness, 1–255 (to the eye, 64 is about half) |
| `MONO_ATTENTION_MS` | 1000 | `attention`: on for this long, then off for as long, ms |
| `MONO_FLASH_MS` | 100 | `error`: duration of each of the two flashes, ms |
| `MONO_FLASH_GAP_MS` | 200 | `error`: pause between the flashes, ms |
| `MONO_PAUSE_MS` | 2000 | `error`: pause after the pair of flashes, ms |
