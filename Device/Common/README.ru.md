# Общий код прошивок USB HID

[English](README.md) | **Русский**

Код, общий для прошивок [Digispark](../Digispark/README.ru.md) и [Beetle](../Beetle/README.ru.md): эффекты, формат HID‑отчётов (контракт с приложением, см. [протокол](../Digispark/README.ru.md#протокол)) и вывод на WS2812B. Платы подключают его как библиотеку PlatformIO (`lib_deps = symlink://../Common` в их `platformio.ini`), так что изменения здесь попадают в обе прошивки.

| Файл | Что внутри |
|---|---|
| `src/effects.c`, `effects.h` | эффекты на чистом C, без AVR, — проверяются тестом на ПК: кольцо, узоры встроенного светодиода, разбор команды и отчёт о состоянии |
| `src/ws2812.c`, `ws2812.h` | вывод на WS2812B через порт B (ATtiny85, ATmega32U4), переработанный [light_ws2812](https://github.com/cpldcpu/light_ws2812) |
| `library.json` | описание библиотеки для PlatformIO |
| `host_test/` | тест эффектов на ПК |

Тест эффектов на ПК: `sh host_test/run.sh` (компилятор — `cc`, другой можно задать: `CC=clang sh host_test/run.sh`; если компилятор умеет, включаются AddressSanitizer и UBSan). В конце должно быть `… checks, 0 failed`.

## Встроенный светодиод

`fx_mono_level()` превращает эффект кольца в узор для одноцветного светодиода (таблица — в README плат: [Digispark](../Digispark/README.ru.md#встроенный-светодиод), [Beetle](../Beetle/README.ru.md#встроенный-светодиод)). Длительности заданы в начале `src/effects.c`; их можно переопределить в `build_flags` платы, например `-DMONO_HEARTBEAT_MS=3000`:

| Параметр | По умолчанию | Значение |
|---|---|---|
| `MONO_HEARTBEAT_MS` | 5000 | `working`: период «сердцебиения», мс |
| `MONO_HEARTBEAT_PEAK` | 64 | `working`: наибольшая яркость «сердцебиения», 1–255 (64 на глаз — примерно половина) |
| `MONO_ATTENTION_MS` | 1000 | `attention`: столько горит и столько же не горит, мс |
| `MONO_FLASH_MS` | 100 | `error`: длительность каждой из двух вспышек, мс |
| `MONO_FLASH_GAP_MS` | 200 | `error`: пауза между вспышками, мс |
| `MONO_PAUSE_MS` | 2000 | `error`: пауза после пары вспышек, мс |
