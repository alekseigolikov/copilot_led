# Copilot Status LED

[English](README.md) | **Русский**

Физический индикатор состояния GitHub Copilot: кольцо из 12 светодиодов WS2812B показывает, что Copilot работает, ждёт вас, закончил или остановился с ошибкой. Можно не следить за терминалом, пока агент работает.

![Четыре состояния кольца: синяя «комета», пока Copilot работает, оранжевое «дыхание», пока он ждёт вас, красное мигание после ошибки, зелёный свет, когда ход завершён](docs/ring-states.gif)

*Нарисовано скриптом [docs/render_ring.py](docs/render_ring.py) по коду эффектов самой прошивки; это не фото устройства.*

Неофициальный проект, не связан с GitHub.

## Как это работает

```
Copilot CLI или приложение GitHub Copilot
  │  событие: запрос, вопрос, разрешение, конец хода, ошибка…
  ▼
плагин (Copilot/): хук оставляет только служебные поля события
  │  curl (macOS, Linux) или PowerShell (Windows):
  │  POST http://127.0.0.1:8787/hook/<событие>
  ▼
приложение в трее (App/): состояние каждой сессии → самое срочное → цвет и эффект
  │
  ├─ Wi-Fi, HTTP ──┐
  ├─ USB, serial ──┴─► ESP8266 + WLED ────────┐
  └─ USB HID ────────► Digispark или Beetle ──┴─► кольцо 12 × WS2812B
```

- Всё локально: хуки обращаются только к `127.0.0.1`, на устройство уходят только цвет и эффект.
- Текст запросов, команды, результаты инструментов и тексты ошибок в приложение не попадают: хуки отправляют ему только служебные поля — номер сессии, время, папку, имя инструмента, тип уведомления или ошибки ([список](Copilot/README.ru.md#какие-данные-уходят-в-приложение)).
- Если приложение не запущено, хуки ничего не делают — Copilot работает как обычно.

| Кольцо | Состояние | Когда |
|---|---|---|
| синяя бегущая «комета» | working | Copilot работает над запросом |
| оранжевое «дыхание» | attention | Copilot ждёт вас: разрешение на действие или ответ на вопрос |
| красное мигание | error | Copilot остановился с ошибкой |
| зелёный ровный свет | done | ход завершён |
| не горит | idle | ничего не происходит (или слабый свет при `idle: "dim"`) |

Если открыто несколько сессий Copilot, кольцо показывает самую срочную: attention > error > working > done > idle. Состояния сами сбрасываются со временем (done — через 20 мин). Цвета, эффекты и сроки настраиваются — [App/README.md](App/README.ru.md#настройки).

## Состав

| Папка | Что это | Документация |
|---|---|---|
| `Device/` | Устройство: ESP8266 (Wemos D1 mini, NodeMCU) с прошивкой [WLED](https://kno.wled.ge/) и кольцо; подключается по Wi‑Fi или USB. Исходники WLED v16.0.1 — подмодуль `Device/WLED`. | [Device/README.md](Device/README.ru.md) |
| `Device/Digispark/` | Альтернатива без Wi‑Fi: Digispark ATtiny85 со своей прошивкой, USB HID без драйверов. | [Device/Digispark/README.md](Device/Digispark/README.ru.md) |
| `Device/Beetle/` | То же на Beetle ATmega32U4 с аппаратным USB: для приложения — то же устройство. Общий код обеих прошивок — `Device/Common/`. | [Device/Beetle/README.md](Device/Beetle/README.ru.md) |
| `App/` | Приложение в трее на Python для Windows, macOS и Linux: принимает события хуков и управляет устройством. | [App/README.md](App/README.ru.md) |
| `Copilot/` | Плагин для Copilot CLI и приложения GitHub Copilot: хуки событий. Репозиторий — маркетплейс плагинов (`.github/plugin/marketplace.json`). | [Copilot/README.md](Copilot/README.ru.md) |

## Быстрый старт

Нужны: устройство, Python 3.9+ с [pipx](https://pipx.pypa.io/), Copilot CLI.

```bash
git clone --recurse-submodules https://github.com/alekseigolikov/copilot_led.git
cd copilot_led
```

Подмодуль `Device/WLED` нужен только для сборки своей прошивки WLED. Если клонировали без него: `git submodule update --init --recursive`.

1. **Устройство.** ESP8266 + WLED — [Device/README.md](Device/README.ru.md), Digispark — [Device/Digispark/README.md](Device/Digispark/README.ru.md), Beetle — [Device/Beetle/README.md](Device/Beetle/README.ru.md).
2. **Приложение.**

   ```bash
   pipx install ./App
   copilot-led               # значок в трее
   ```

   В меню значка «Test colors» — кольцо по очереди покажет все цвета. Выбор подключения, автозапуск и настройки — [App/README.md](App/README.ru.md).
3. **Плагин.**

   ```bash
   copilot plugin marketplace add .
   copilot plugin install copilot-led@copilot-led
   ```

   Хуки работают только в доверенной папке: при запуске `copilot` в проекте подтвердите доверие к папке. Установка из GitHub и в приложение GitHub Copilot — [Copilot/README.md](Copilot/README.ru.md).

Проверка: отправьте запрос в `copilot` — кольцо станет синим, после ответа — зелёным. Если нет — `copilot-led status` и [решение проблем](App/README.ru.md#решение-проблем).

## Что проверено

| Часть | Статус |
|---|---|
| Хуки в Copilot CLI | Проверено с Copilot CLI 1.0.117 (Linux, с имитацией модели): все 9 событий доходят до приложения, цвета меняются, как описано. |
| Установка плагина в Copilot CLI | Проверено: локальный маркетплейс и `--plugin-dir`. Установка из GitHub не проверялась. |
| Приложение | Автотесты и сквозная проверка с Copilot CLI на эмуляторе WLED (HTTP и последовательный порт). Значок в трее вживую не проверялся. |
| Хуки в Windows (PowerShell) | Проверены только в PowerShell 7 на Linux. |
| Приложение GitHub Copilot | Не проверено. |
| ESP8266 + WLED | Стандартная настройка WLED; с этим проектом на реальном железе не проверялось. |
| Digispark, Beetle | Прошивки и USB HID на реальном железе пока не проверялись. |

## Лицензия

[GNU GPL v3.0](LICENSE). У сторонних компонентов свои лицензии:

- WLED (подмодуль `Device/WLED`, отдельный репозиторий) — EUPL v1.2 или более поздняя ([LICENSE](https://github.com/wled/WLED/blob/v16.0.1/LICENSE));
- V-USB (USB‑стек прошивки Digispark, `Device/Digispark/lib/usbdrv`) — GNU GPL v2 или v3, здесь используется по v3;
- light_ws2812 (основа `Device/Common/src/ws2812.c`) — GNU GPL v2 или более поздняя;
- ядро Arduino (с ним собирается прошивка Beetle, PlatformIO скачивает его при сборке) — GNU LGPL v2.1 или более поздняя.
