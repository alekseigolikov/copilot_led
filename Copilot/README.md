# Плагин Copilot для Copilot Status LED

Плагин `copilot-status-led` подключает к GitHub Copilot CLI (и к приложению GitHub Copilot) хуки, которые пересылают события Copilot в [приложение Copilot Status LED](../App/README.md) на `http://127.0.0.1:8787/hook/<событие>`. Кроме хуков, плагин ничего не добавляет.

| Файл | Назначение |
|---|---|
| `plugin.json` | манифест (Agent Plugins 1.0): имя `copilot-status-led`, версия 0.1.0 |
| `com.github.copilot/hooks/hooks.json` | хуки |
| `../.github/plugin/marketplace.json` | делает репозиторий маркетплейсом плагинов `copilot-status-led` |

## Какие данные уходят в приложение

Copilot передаёт хуку JSON события (stdin). В нём бывают текст вашего запроса, аргументы и результаты инструментов, тексты уведомлений и ошибок, путь к журналу сессии. Хук ничего из этого не пересылает — в приложение уходят только служебные поля:

| Поле | Зачем приложению |
|---|---|
| `sessionId`, `agentId` | различать сессии и субагентов |
| `timestamp` | отбрасывать устаревшие события |
| `cwd` | папка сессии в меню «Sessions» и на странице статуса |
| `toolName` | узнать вопрос `ask_user` |
| `notification_type`, `errorContext`, `recoverable`, `reason` | выбрать состояние |

Берутся только поля верхнего уровня с простым значением (строка, число, `true`, `false`, `null`). Поле с тем же именем внутри вложенного объекта или внутри текста не проходит. Фильтр стоит в самом хуке: если приложение не запущено, порт 8787 может занять другая программа. Приложение при получении тоже отбрасывает всё, кроме этих полей.

- macOS/Linux: `LC_ALL=C grep -oE '…' | awk '…' | curl -q -s -m 2 --noproxy '*' ... --data-binary @- http://127.0.0.1:8787/hook/<событие>`. `grep` разбивает JSON на строки, числа и скобки, `awk` оставляет разрешённые поля, `curl` отправляет их (`-q` — без настроек из `~/.curlrc`).
- Windows: то же на PowerShell — фильтр тем же регулярным выражением через `[regex]`, отправка через `[Net.WebRequest]` (тайм‑аут 1,5 с, без прокси). Если порт 8787 не открывается за 0,25 с (приложение не запущено), хук сразу выходит.

Вывод подавлен, код выхода всегда 0: если приложение не запущено, Copilot работает как обычно. Прокси отключён, чтобы корпоративный прокси не перехватывал запросы к localhost. Нужны `grep`, `awk` и `curl` (macOS/Linux) или PowerShell (Windows).

Фильтр проверен с GNU grep и BusyBox grep в паре с mawk, gawk, BusyBox awk и awk из macOS (собран на Linux), в `bash` и `dash`. JSON в несколько мегабайт он обрабатывает за доли секунды. `grep` из macOS не проверялся.

## События и состояния

| Событие | Когда | Состояние |
|---|---|---|
| `sessionStart` | начало сессии | сессия зарегистрирована, цвет не меняется |
| `userPromptSubmitted` | вы отправили запрос | working (синий) |
| `preToolUse` (только `ask_user`) | Copilot задаёт вам вопрос | attention (оранжевый) |
| `postToolUse`, `postToolUseFailure` | инструмент отработал или завершился с ошибкой | working (если Copilot ждёт вас — см. ниже) |
| `notification` (`permission_prompt`, `elicitation_dialog`, `elicitation_url_dialog`) | нужно разрешение или ответ в диалоге | attention |
| `agentStop` | Copilot закончил ход | done (зелёный) |
| `errorOccurred` | ошибка | error (красный); ошибка с `recoverable: true` — только если за 30 с не пришло других событий |
| `sessionEnd` | сессия закончилась | `complete` → done; `error`/`timeout` → error; выход или прерывание → сессия удаляется |

- `preToolUse` вызывается только для `ask_user` (поле `matcher`). Для этого события сбой хука (падение, ненулевой код выхода) запрещает вызов инструмента, поэтому хук не запускается для остальных инструментов и всегда завершается с кодом 0.
- Остальные уведомления (`shell_completed`, `agent_completed`, `agent_idle` …) отсекает `matcher`.
- **Оранжевый держится, пока Copilot ждёт вас.** События других агентов (субагентов, работающих параллельно) его не сбрасывают.
  - Вопрос `ask_user` — до ответа на него (`postToolUse` или `postToolUseFailure` для `ask_user`).
  - Запрос разрешения или диалог — до следующего события инструмента того же агента (инструмент выполнился или отклонён). Исключение: если в это время завершится другой инструмент того же агента, запущенный параллельно, оранжевый сменится синим раньше.
  - Ваш новый запрос, конец хода, ошибка и конец сессии сбрасывают оранжевый всегда.
- Copilot помечает как `recoverable` и временные ошибки (например, 503, которые он сам повторяет), и фатальные ошибки модели, после которых в интерактивном режиме больше ничего не присылает. Поэтому после фатальной ошибки красный загорается примерно через 30 с, а при успешных повторах его нет. Повторы отсрочку не продлевают: если они идут дольше 30 с, красный горит до следующего события.
- `sessionStart` иногда приходит после `userPromptSubmitted`; приложение отбрасывает такие устаревшие события по метке времени, на цвет это не влияет.
- Состояния нескольких сессий объединяются — см. [App/README.md](../App/README.md#состояния).

## Установка в Copilot CLI

Сначала установите и запустите [приложение](../App/README.md).

### Из GitHub (маркетплейс)

```bash
copilot plugin marketplace add alekseigolikov/copilot_status_led
copilot plugin install copilot-status-led@copilot-status-led
```

То же внутри интерактивного `copilot`: `/plugin marketplace add alekseigolikov/copilot_status_led`, затем `/plugin install copilot-status-led@copilot-status-led` (или через панель `/plugin`).

Репозиторий приватный. CLI клонирует его через `git clone https://github.com/...`; если git не настроен, CLI один раз повторяет попытку с токеном пользователя, вошедшего в Copilot. Если и это не помогло (`Failed to add marketplace ... unable to get password from user`), выполните `/login` в Copilot или настройте git: `gh auth login && gh auth setup-git`.

### Из локального клона

```bash
cd copilot_status_led
copilot plugin marketplace add .
copilot plugin install copilot-status-led@copilot-status-led
```

Локальный маркетплейс подключается «вживую»: файлы не копируются, изменения в `Copilot/` действуют с новой сессии (или после `/restart`). Не перемещайте и не удаляйте клон.

Прямая установка без маркетплейса (`copilot plugin install alekseigolikov/copilot_status_led:Copilot` или путь к папке `Copilot`) тоже работает, но CLI помечает её как устаревшую.

### Для разработки

```bash
copilot --plugin-dir ./Copilot               # только на этот запуск, без установки
copilot --plugin-dir ./Copilot plugin list   # плагин в разделе "External Plugins (via --plugin-dir)"
```

## Доверенная папка

Хуки (и репозитория, и плагинов) загружаются только в доверенной папке.

- Интерактивный `copilot` спрашивает об этом при запуске — подтвердите (выбор можно запомнить).
- `copilot -p "..."` — добавьте `--trust-folder` (доверие только на эту сессию, не сохраняется) или один раз подтвердите папку в интерактивном режиме. `COPILOT_ALLOW_ALL=true` тоже включает хуки, но заодно разрешает все инструменты без подтверждения — не используйте его только ради индикатора.

## Установка в приложении GitHub Copilot (не проверено)

Приложение поддерживает хуки из плагинов. По документации:

1. **Customize** → кнопка настроек маркетплейсов рядом со списком маркетплейсов → добавьте репозиторий `alekseigolikov/copilot_status_led` (или его Git URL).
2. Найдите `copilot-status-led` на странице **Customize** и нажмите **Install**.
3. Включить или выключить: **Customize** → **Installed** → переключатель у плагина.

Не проверено, присылает ли приложение уведомления `notification` (запрос разрешения) так же, как CLI.

## Windows и PowerShell

- Copilot выполняет поле `powershell` хука через `pwsh.exe`, если он есть в PATH, иначе через `powershell.exe` (с `-NoProfile`). Код встроен прямо в `hooks.json`, файлов `.ps1` нет, поэтому политика выполнения (execution policy) не мешает.
- Запуск PowerShell добавляет ~0,3–0,5 с к каждому событию. Если приложение не запущено, хук ещё до HTTP‑запроса проверяет порт 8787 и выходит не позже чем через 0,25 с (отказа в соединении Windows ждёт до ~2 с).
- Если PowerShell запрещён полностью (политики компании), хуки не работают, а сбой хука `preToolUse` может запретить Copilot задавать вопросы (`ask_user`).
- Если PowerShell работает в режиме `ConstrainedLanguage` (его включают политики компании, например AppLocker или WDAC), хуки тоже не работают: в этом режиме запрещены вызовы .NET, на которых они построены. Ошибки не видно — хук завершается с кодом 0, Copilot работает как обычно. Проверка: `$ExecutionContext.SessionState.LanguageMode` в том PowerShell, которым Copilot запускает хуки, — нужен `FullLanguage`. Исправить это может только администратор (исключение из политики).
- Хуки PowerShell проверены только в pwsh 7 на Linux; на Windows (PowerShell 5.1 и 7) не проверялись.

## Проверка

1. Запустите приложение (`copilot-status-led`) и `copilot` в доверенной папке.
2. В Copilot выполните `/env` — в списке хуков и плагинов должен быть `copilot-status-led`. Снаружи: `copilot plugin list` — плагин в состоянии `enabled`.
3. Отправьте запрос — индикатор синий, по окончании зелёный. `copilot-status-led status` (или страница http://127.0.0.1:8787/) показывает события `userPromptSubmitted`, `postToolUse`, `agentStop`.
4. Если событий нет — включите подробный лог Copilot: `copilot --log-dir ./copilot-logs --log-level all` и найдите в нём запуски хуков.
5. На рабочем компьютере хуки плагина может запретить политика компании: управляемая настройка `allowManagedHooksOnly: true` оставляет только хуки из управляемых настроек и из плагинов, включённых политикой (`enabledPlugins`), см. [справочник хуков](https://docs.github.com/en/copilot/reference/hooks-reference). Разрешить хуки может только администратор.

Если включена локальная песочница Copilot CLI (`/sandbox status`), хуки плагинов выполняются внутри неё по тем же правилам, что и команды агента. Доступ из песочницы к 127.0.0.1 не проверялся; ошибка хука не видна (он всегда завершается с кодом 0), поэтому если индикатор не реагирует, посмотрите сетевые настройки в `/sandbox policy`.

## Обновление и удаление

```bash
copilot plugin marketplace update copilot-status-led          # обновить каталог
copilot plugin update copilot-status-led@copilot-status-led
copilot plugin disable copilot-status-led@copilot-status-led  # временно выключить (enable — включить)
copilot plugin uninstall copilot-status-led@copilot-status-led
copilot plugin marketplace remove copilot-status-led
```

Локальный маркетплейс обновляется через `git pull` в клоне; `uninstall` для него только выключает плагин, файлы остаются на месте.

Порт: хуки обращаются к порту 8787. Если в приложении изменён `port`, замените `8787` во всех хуках `hooks.json` (и в `bash`, и в `powershell`).
