# Copilot Status LED — приложение

[English](README.md) | **Русский**

Приложение в трее (Python), которое связывает GitHub Copilot со светодиодным индикатором:

- принимает события хуков Copilot на `http://127.0.0.1:8787/hook/<событие>` — их отправляет [плагин](../Copilot/README.ru.md);
- хранит состояние каждой сессии Copilot и выбирает самое срочное;
- управляет устройством: WLED по Wi‑Fi (HTTP JSON API) или по USB (тот же JSON через последовательный порт), либо плата Digispark или Beetle по USB HID (см. [ниже](#usb-hid-digispark-beetle)).

Значок: macOS — в строке меню (без значка в Dock), Windows — в области уведомлений, Linux — в трее.

## Требования

- Python 3.9+. Зависимости (`pyserial`, `pystray`, `Pillow`, `hidapi`) ставятся автоматически; `hidapi` (нужен только для плат USB HID) — только на x86, x86‑64 и ARM64, кроме Windows on ARM, см. [ниже](#usb-hid-digispark-beetle).
- [pipx](https://pipx.pypa.io/) — рекомендуемый способ установки.
- **Linux, значок с меню.** pystray нужны PyGObject, GTK 3 и (Ayatana)AppIndicator. Без них значок рисуется через X11 (backend `xorg`), но **без меню** — нет даже «Quit». Debian/Ubuntu:

  ```bash
  sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1
  pipx install --system-site-packages ./App   # иначе venv pipx не увидит системный gi
  ```

  В GNOME нужно расширение «AppIndicator and KStatusNotifierItem Support» (в Ubuntu уже есть). Backend можно задать явно: `PYSTRAY_BACKEND=appindicator` (или `gtk`, `xorg`). Без графической сессии приложение пишет предупреждение в лог и работает без значка.

## Установка

Из клона репозитория:

```bash
git clone https://github.com/alekseigolikov/copilot_led.git
cd copilot_led
pipx install ./App
```

Обновление: `git pull && pipx install --force ./App`.

С прежней версии `copilot-status-led`: `pipx uninstall copilot-status-led`, установите приложение заново и, если автозапуск был включён, выполните `copilot-led autostart on`. Настройки переносятся сами.

Без клона, прямо из GitHub:

```bash
pipx install "git+https://github.com/alekseigolikov/copilot_led.git#subdirectory=App"
```

pip при этом скачивает и подмодуль `Device/WLED`, поэтому установка из git заметно дольше, чем из клона.

Можно и без pipx: `pip install ./App` в любом venv, запуск — `copilot-led` или `python -m copilot_led`.

## Запуск

```bash
copilot-led                 # то же, что copilot-led run: значок в трее
copilot-led --no-tray -v    # без значка, подробный лог в консоль; остановка — Ctrl+C
```

- Windows: `copilot-led-tray` запускает приложение без окна консоли.
- Работает только одна копия: вторая завершится с ошибкой `Cannot listen on 127.0.0.1:8787 (...). Is the app already running?`.
- При выходе светодиод гасится.

Глобальные опции пишутся **до** команды: `copilot-led --port 9000 status`. Они важнее файла настроек и сохраняются при его перечитывании.

| Опция | Что делает |
|---|---|
| `--config FILE` | другой файл настроек (лог `app.log` пишется рядом с ним) |
| `--port PORT` | порт для хуков (по умолчанию 8787) |
| `--transport auto\|hid\|serial\|http` | как искать устройство (см. `transport` в [настройках](#настройки)) |
| `--serial-port PORT` | конкретный последовательный порт: `COM5`, `/dev/ttyUSB0`, `/dev/cu.usbserial-1410` |
| `--host HOST` | адрес WLED в сети; можно повторять; заменяет список `hosts` |
| `--no-tray` | работать без значка |
| `-v`, `--verbose` | отладочный лог |
| `--version` | версия |

## Первая настройка

1. Подготовьте устройство: [WLED на ESP8266](../Device/README.ru.md) или своя прошивка на [Digispark](../Device/Digispark/README.ru.md) или [Beetle](../Device/Beetle/README.ru.md).
2. Запустите приложение и выберите подключение:
   - **USB (WLED)** — подключите плату кабелем. В режиме `auto` приложение само опрашивает порты с известными USB‑UART‑чипами: CH340, CP210x, FTDI, PL2303, Espressif (имя чипа видно в `copilot-led ports`). Другой чип или несколько плат — укажите `serial_port`.
   - **Wi‑Fi (WLED)** — по умолчанию проверяются `copilot-led.local`, затем `4.3.2.1` (адрес собственной точки доступа WLED; проверяется, только когда компьютер подключён к её Wi‑Fi). Задайте в WLED mDNS‑имя `copilot-led` (Config → WiFi & Network → mDNS address; в сборке WLED из [Device](../Device/README.ru.md) оно уже задано) или впишите IP платы в `hosts`.
   - **Digispark или Beetle (USB HID)** — см. [ниже](#usb-hid-digispark-beetle).
3. Проверьте кольцо: меню «Test colors» (каждый цвет на 5 с) или

   ```bash
   copilot-led state working                  # синяя «комета»
   copilot-led state clear --session manual   # убрать ручное состояние
   ```

4. Установите [плагин Copilot](../Copilot/README.ru.md) и при желании включите [автозапуск](#автозапуск).

Как идёт поиск: в режиме `auto` сначала платы USB HID (Digispark, Beetle), затем WLED по USB, затем WLED по Wi‑Fi (список `hosts`). Если устройство не найдено, поиск повторяется каждые 10 с; состояние переотправляется каждые 30 с. Порт, который открылся, но не ответил как WLED, больше не опрашивается, пока его не переподключат или не нажмут «Reconnect LED»; занятый порт (его держит другая программа) проверяется снова при следующем поиске. Открытие порта может перезагрузить другие Arduino‑подобные платы — чтобы их не трогать, задайте `transport: "http"` или конкретный `serial_port`.

Linux: для доступа к последовательному порту добавьте себя в группу `dialout` (Debian/Ubuntu/Fedora) или `uucp` (Arch) и перелогиньтесь:

```bash
sudo usermod -aG dialout "$USER"
```

## Настройки

Файл `config.json`:

| ОС | Путь |
|---|---|
| macOS | `~/Library/Application Support/copilot-led/config.json` |
| Windows | `%APPDATA%\copilot-led\config.json` |
| Linux | `~/.config/copilot-led/config.json` (или `$XDG_CONFIG_HOME/copilot-led/`) |

- Папку можно переопределить переменной окружения `COPILOT_LED_HOME` (прежнее имя `COPILOT_STATUS_LED_HOME` тоже работает), файл — опцией `--config`. Рядом с файлом пишется лог `app.log` (до 1 МБ, плюс 2 старых файла).
- Папку прежней версии (`copilot-status-led`) приложение при запуске переименовывает в `copilot-led`.
- Сам файл не создаётся: пункт меню «Open settings file» создаёт его со значениями по умолчанию и открывает. Можно написать и вручную — только нужные ключи, остальное берётся по умолчанию (вложенные объекты объединяются).
- Изменения применяются автоматически примерно через секунду; `port` — только после перезапуска. Неверное значение заменяется значением по умолчанию с предупреждением в логе. Если файл не читается (например, ошибка в JSON) или пропал, при запуске берутся значения по умолчанию, а при правке на ходу остаются текущие настройки, пока файл не исправят (тоже с предупреждением в логе).
- Кодировка — UTF-8 (с BOM или без) или UTF-16 с BOM: годится файл из Блокнота или из Windows PowerShell 5.1.

| Ключ | По умолчанию | Описание |
|---|---|---|
| `port` | `8787` | Порт локального сервера для хуков. Хуки плагина жёстко используют 8787: при смене порта замените `8787` во всех хуках `Copilot/com.github.copilot/hooks/hooks.json` — и в URL, и в проверке порта в PowerShell (`ConnectAsync('127.0.0.1',8787)`). |
| `transport` | `"auto"` | `auto` — первое найденное: плата USB HID (Digispark, Beetle), WLED по USB, WLED по Wi‑Fi; `hid` — только плата USB HID ([ниже](#usb-hid-digispark-beetle)); `serial` — только WLED по USB; `http` — только WLED по Wi‑Fi. |
| `serial_port` | `""` | Порт USB (`COM5`, `/dev/ttyUSB0`, `/dev/cu.usbserial-1410`); пусто — автопоиск. |
| `hosts` | `["copilot-led.local", "4.3.2.1"]` | Адреса WLED (имя или IP), проверяются по порядку. Адреса `4.3.2.x` (точка доступа WLED) — только когда компьютер подключён к Wi‑Fi WLED-AP. |
| `brightness` | `120` | Яркость 1–255. |
| `idle` | `"off"` | Когда ничего не происходит: `off` — выключить, `dim` — слабое свечение. |
| `ttl_minutes` | `{"done": 20, "error": 30, "working": 60, "attention": 720, "session": 720}` | Через сколько минут без событий состояние сбрасывается в idle; `session` — через сколько минут молчания сессия забывается. |
| `looks` | `{}` | Свой вид состояний, см. ниже. |

Пример (указываются только изменённые ключи):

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

`looks` — для каждого состояния (`working`, `attention`, `error`, `done`, `idle`) можно переопределить: `color` (`"#RRGGBB"` или `[r, g, b]`), `fx` — номер эффекта WLED, `sx` — скорость, `ix` — интенсивность эффекта (обе 0–255), `bri` — яркость именно этого состояния.

## Состояния

| Состояние | В меню | Цвет | Эффект WLED |
|---|---|---|---|
| `working` — Copilot работает | Working | синий `#0050FF` | 47 Loading — бегущая «комета» (sx 160, ix 16) |
| `attention` — Copilot ждёт вас | Needs you | оранжевый `#FF6400` | 2 Breathe — «дыхание» (sx 200) |
| `error` — ошибка | Error | красный `#FF0000` | 1 Blink — мигание (sx 200) |
| `done` — ход завершён | Done | зелёный `#00FF28` | 0 Solid — ровный свет |
| `idle` — ничего не происходит | Idle | выключено; при `idle: "dim"` — `#141428`, яркость 10 | 0 Solid |

Какие события Copilot дают какое состояние — в [Copilot/README.md](../Copilot/README.ru.md#события-и-состояния).

- **Несколько сессий** (несколько терминалов или окон Copilot) учитываются отдельно; индикатор показывает самую срочную: **attention > error > working > done > idle**. Например, одна сессия работает, а другая ждёт разрешения — горит оранжевый.
- **Автосброс** (отсчёт от последнего события сессии, а для ошибки с флагом `recoverable` — от момента, когда загорелся красный; см. `ttl_minutes`): done гаснет через 20 мин, error — через 30, working — через 60 (если Copilot завершился, не сообщив об этом), attention — через 12 ч; сессия, молчащая 12 ч, забывается.
- **Конец сессии**: обычное завершение — зелёный до истечения TTL; завершение с ошибкой или по тайм‑ауту — красный; выход пользователя или прерывание — сессия сразу удаляется.
- **Ошибка с флагом `recoverable`** становится красной, только если за 30 с от основного агента не пришло других событий (иначе Copilot сам повторил запрос и продолжил работу).
- **Субагенты** относятся к сессии основного агента: она синяя, пока работает хоть один из них, а их ошибки не делают её красной. **Оранжевый** держится, пока ждёт хотя бы один агент, см. [Copilot/README.md](../Copilot/README.ru.md#события-и-состояния).

Значок повторяет кольцо: 12 точек цвета состояния; серые — idle или пауза; полые — устройство не подключено. Подсказка у значка, например: `Copilot: Working - LED not connected`.

## Меню

| Пункт | Что делает |
|---|---|
| `Copilot: …`, `LED: …` | текущее состояние и устройство (`not connected (searching...)` — идёт поиск) |
| Sessions | сессии («состояние - папка»); «Clear all» — забыть все |
| Test colors | показать Working / Needs you / Error / Done / Off на 5 с |
| Pause | погасить индикатор (события продолжают учитываться) |
| Reconnect LED | переподключиться и заново опросить пропущенные порты |
| Open WLED page | веб‑интерфейс WLED (только при подключении по Wi‑Fi) |
| Open status page | страница статуса http://127.0.0.1:8787/ |
| Open settings file | создать (если нет) и открыть `config.json` |
| Start at login | автозапуск |
| Quit | выход |

## Команды

| Команда | Что делает |
|---|---|
| `copilot-led [run]` | запустить приложение |
| `copilot-led status` | состояние запущенного приложения (JSON: сессии, последние события, устройство) |
| `copilot-led state <состояние> [--session ID]` | задать состояние вручную: `working`, `attention`, `error`, `done`, `idle` или `clear` |
| `copilot-led ports` | последовательные порты (`порт<TAB>чип<TAB>описание`; порты с именем чипа опрашиваются автоматически) и платы USB HID — Digispark, Beetle (`путь<TAB>HID<TAB>Copilot Status LED`) |
| `copilot-led autostart on\|off\|status` | автозапуск при входе в систему |

- `state` без `--session` пишет в сессию `manual`. Она живёт как обычная сессия до своего TTL (`attention` — 12 ч), поэтому после проверки уберите её: `copilot-led state clear --session manual`.
- ⚠️ `state clear` без `--session` забывает **все** сессии, включая настоящие сессии Copilot.
- `status` и `state` обращаются к запущенному приложению; если его нет — код выхода 1 и `The app is not running on port 8787 (...)`.

## Автозапуск

```bash
copilot-led autostart on      # или пункт меню «Start at login»
copilot-led autostart status
copilot-led autostart off
```

Включается со следующего входа в систему.

| ОС | Где |
|---|---|
| macOS | LaunchAgent `~/Library/LaunchAgents/io.github.alekseigolikov.copilot-led.plist` |
| Windows | реестр `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, значение `CopilotLED` (через `pythonw.exe`, без окна консоли) |
| Linux | `~/.config/autostart/copilot-led.desktop` |

Запускается `python -m copilot_led` из того же окружения (venv pipx) **без опций командной строки** — все настройки держите в `config.json`. Если переустановили приложение в другое окружение, выполните `autostart on` ещё раз. `autostart on` и `off` заодно удаляют запись прежней версии (`copilot-status-led`).

## Локальный HTTP API

Сервер слушает только `127.0.0.1:<port>`.

| Запрос | Ответ |
|---|---|
| `POST /hook/<событие>` | Событие хука, тело — JSON со служебными полями события (какие поля присылают хуки — [Copilot/README.md](../Copilot/README.ru.md#какие-данные-уходят-в-приложение)). Всегда `200 {}`, даже при ошибке: хук не должен мешать Copilot. Имя события можно передать и в теле: `POST /hook` с полем `hook_event_name`. |
| `POST /state` | `{"state": "working", "session": "manual"}` — как команда `state`. Ответ — статус; `400` при неверном состоянии. |
| `GET /status` | JSON: `state`, `label`, `sessions`, `events` (последние 50), `display`, `paused`, `device`, `version`. |
| `GET /` | HTML‑страница статуса, обновляется каждые 2 с. |

Запросы с заголовком `Origin` (из веб‑страниц) или с `Host`, отличным от `127.0.0.1`, `localhost` и `[::1]`, получают `403` — защита от сайтов и DNS rebinding. Кроме имён Copilot CLI (`userPromptSubmitted`, `sessionId`) принимаются и варианты в стиле VS Code / Claude Code (`UserPromptSubmit`, `session_id`). Тело запроса — до 8 МиБ, весь запрос должен прийти за 10 с, одновременно — не больше 32 соединений.

Из тела события приложение сразу оставляет только служебные поля с простыми значениями; остальное (текст запроса, аргументы инструментов, тексты уведомлений и ошибок, если их прислал другой клиент) отбрасывается. Тела запросов не пишутся в журнал. В статусе видны только состояние, папка (`cwd`) и короткое описание события сессии (имя инструмента, «Copilot needs your permission», «Model error» и т. п.), а в `events` — время, сессия, субагент (`agent`, пусто для основного агента), событие и результат.

Проверить приём событий вручную:

```bash
curl -s --noproxy '*' -X POST http://127.0.0.1:8787/hook/userPromptSubmitted -d '{"sessionId":"test"}'
copilot-led state clear --session test
```

## USB HID (Digispark, Beetle)

Вместо WLED можно использовать плату со своей прошивкой: Digispark ATtiny85 ([Device/Digispark](../Device/Digispark/README.ru.md)) или Beetle ATmega32U4 ([Device/Beetle](../Device/Beetle/README.ru.md)). Для приложения они одинаковы: USB HID‑устройство `16c0:05df` «Copilot Status LED» с одним протоколом; драйверы для работы не нужны.

- Транспорт `hid`; в режиме `auto` такие платы проверяются первыми. Найденные платы показывает `copilot-led ports`.
- Digispark после подключения ~5 с работает как загрузчик и только потом появляется как «Copilot Status LED»; Beetle появляется сразу.
- Нужен Python‑пакет `hidapi`. Он ставится вместе с приложением на x86, x86‑64 и ARM64, кроме Windows on ARM: там для него есть готовые сборки. На других платформах (например, Windows on ARM и 32‑битный ARM Linux) поставьте его сами — он будет собираться из исходников:

  ```bash
  pipx inject copilot-led hidapi     # или: pip install hidapi — в venv приложения
  ```

- Linux: установите udev‑правило, иначе доступ к устройству будет только у root, затем переподключите плату (правило одно для обеих плат):

  ```bash
  sudo cp Device/Digispark/99-copilot-led.rules /etc/udev/rules.d/
  sudo udevadm control --reload-rules && sudo udevadm trigger
  ```

- Эффекты плата рисует сама: ей передаются цвет, яркость и скорость `sx` (`ix` не используется). Эффекты WLED из `looks` переводятся так: 0 Solid, 1 Blink, 2 Breathe, 47 Loading («комета»); любой другой `fx` показывается ровным светом.

## Решение проблем

- **Индикатор не реагирует на Copilot.** Выполните `copilot-led status`.
  - `The app is not running` — запустите приложение. Без него хуки молча ничего не делают, Copilot работает как обычно.
  - В `events` нет событий — хуки не срабатывают: проверьте, что плагин установлен и включён, а папка доверенная ([Copilot/README.md](../Copilot/README.ru.md#проверка)).
  - Windows: событий нет, хотя плагин включён и папка доверенная, — выполните в PowerShell `$ExecutionContext.SessionState.LanguageMode`. Хукам нужен `FullLanguage`. Режим `ConstrainedLanguage` включают политики компании (например, AppLocker или WDAC). В нём запрещены вызовы .NET, на которых построены хуки, поэтому на этом компьютере хуки молча ничего не делают. Исправить это может только администратор — попросите исключение из политики.
  - События есть, но `"connected": false` в `device` — см. следующий пункт.
- **`LED: not connected`.** Причина — в `device.error` (`copilot-led status`) и в `app.log`; для частых проблем с платами USB HID краткая подсказка видна и в меню: `LED: not connected (<подсказка>)`.
  - Wi‑Fi: открывается ли в браузере `http://copilot-led.local/` или IP платы; та же ли сеть; не мешает ли VPN. При необходимости впишите IP в `hosts`.
  - USB: виден ли порт в `copilot-led ports` и есть ли у него имя чипа (если нет — задайте `serial_port`). WLED должна ответить на запрос версии за ~6 с (115200 бод).
  - Платы USB HID (см. [выше](#usb-hid-digispark-beetle)): `install hidapi: …` (только при `"transport": "hid"`, в режиме `auto` HID без `hidapi` просто пропускается) — установите `hidapi`; `no USB permission: install the udev rule` (Linux) — udev‑правило; `firmware protocol N is not supported` — версии приложения и прошивки не совместимы, обновите отстающее.
  - Windows: плата подключена, но `copilot-led ports` пишет `No USB HID boards (Digispark, Beetle) found`, а в Диспетчере устройств она в разделе «libusb-win32 devices» под именем DigiUSB. Её забрал драйвер DigiUSB, который ставит `Install Drivers.exe` из Digistump Drivers, — с ним Windows не видит плату как HID. Удалите этот драйвер в PowerShell от имени администратора и переподключите плату (драйвер загрузчика Digispark останется):

    ```powershell
    Get-WindowsDriver -Online | Where-Object OriginalFileName -like '*\digiusb.inf' | ForEach-Object { pnputil /delete-driver $_.Driver /uninstall /force }
    ```

  - После исправления — «Reconnect LED» в меню.
- **`Cannot listen on 127.0.0.1:8787 ... Is the app already running?`** Приложение уже запущено (значок, `copilot-led status`) или порт занят другой программой: `lsof -iTCP:8787 -sTCP:LISTEN` (macOS/Linux), `netstat -ano | findstr :8787` (Windows).
- **Последовательный порт занят или нет доступа.** Закройте программы, которые держат порт (Serial Monitor в Arduino IDE/PlatformIO, esptool). Linux — группа `dialout`/`uucp`, см. [первую настройку](#первая-настройка).
- **В Linux у значка нет меню.** Не найдены PyGObject/AppIndicator, см. [требования](#требования). Выйти можно через Ctrl+C в терминале или завершив процесс.
- **Настройки не применились.** Смотрите `app.log`: неверные значения заменяются значениями по умолчанию; `port` применяется только после перезапуска.
- **Красный загорается не сразу, а через ~30 с после ошибки.** Так задумано, см. [состояния](#состояния).

## Разработка

```bash
cd App
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
python -m pytest
```
