# Copilot plugin for Copilot Status LED

**English** | [Русский](README.ru.md)

The `copilot-led` plugin adds hooks to GitHub Copilot CLI (and to the GitHub Copilot app). The hooks forward Copilot events to the [Copilot Status LED app](../App/README.md) at `http://127.0.0.1:8787/hook/<event>`. The plugin adds nothing but these hooks.

![The ring's four states: a blue comet while Copilot works, orange breathing while it waits for you, red blinking after an error, solid green when the turn is done](../docs/ring-states.gif)

*Drawn by [docs/render_ring.py](../docs/render_ring.py) with the firmware's own effect code; not a photo of the device.*

| File | Purpose |
|---|---|
| `plugin.json` | manifest (Agent Plugins 1.0): name `copilot-led`, version 0.1.0 |
| `com.github.copilot/hooks/hooks.json` | hooks |
| `../.github/plugin/marketplace.json` | turns the repository into the `copilot-led` plugin marketplace |

## What data goes to the app

Copilot passes the event JSON to the hook on stdin. It can contain the text of your prompt, tool arguments and results, notification and error messages, and the path to the session log. The hook forwards none of this. Only metadata fields go to the app:

| Field | Why the app needs it |
|---|---|
| `sessionId`, `agentId`, `parentAgentId` | tell sessions and subagents apart; attribute a subagent to its main agent's session |
| `timestamp` | drop stale events |
| `cwd` | the session folder in the "Sessions" menu and on the status page |
| `toolName` | recognize an `ask_user` question and a `task` subagent launch |
| `notification_type`, `errorContext`, `recoverable`, `reason` | choose the state |

The hook takes only top-level fields with a scalar value (a string, a number, `true`, `false`, or `null`). A field with the same name inside a nested object or inside text doesn't get through. The filter runs in the hook itself: if the app isn't running, another program may have taken port 8787. On receipt, the app also drops everything except these fields.

- macOS/Linux: `LC_ALL=C grep -oE '…' | awk '…' | curl -q -s -m 2 --noproxy '*' ... --data-binary @- http://127.0.0.1:8787/hook/<event>`. `grep` splits the JSON into strings, key-value pairs, and brackets, `awk` keeps the allowed fields, and `curl` sends them (`-q` ignores the settings in `~/.curlrc`).
- Windows: the same in PowerShell. The filter uses the same regular expression through `[regex]`, and `[Net.WebRequest]` sends the result (1.5 s timeout, no proxy). If the hook can't connect to port 8787 within 0.25 s (the app isn't running), it exits right away.

Output is suppressed and the exit code is always 0: if the app isn't running, Copilot works as usual. The proxy is disabled so that a corporate proxy doesn't intercept requests to localhost. The hooks need `grep`, `awk`, and `curl` (macOS/Linux) or PowerShell (Windows).

The filter has been tested with GNU grep and BusyBox grep paired with mawk, gawk, BusyBox awk, and the macOS awk (built on Linux), in `bash` and `dash`. It processes JSON of several megabytes in a fraction of a second. The macOS `grep` hasn't been tested.

## Events and states

| Event | When | State |
|---|---|---|
| `sessionStart` | a session starts | the session is registered; the color doesn't change |
| `userPromptSubmitted` | you submit a prompt | working (blue) |
| `preToolUse` (`ask_user` and `task` only) | Copilot asks you a question or starts a subagent | `ask_user` → attention (orange), `task` → working |
| `postToolUse`, `postToolUseFailure` | a tool finishes or fails | working (if Copilot is waiting for you, see below) |
| `notification` (`permission_prompt`, `elicitation_dialog`, `elicitation_url_dialog`) | Copilot needs permission or an answer in a dialog | attention |
| `agentStop` | Copilot finishes its turn | done (green), unless subagents are working |
| `errorOccurred` | an error occurs | error (red), for the main agent only; an error with `recoverable: true` only if no other events come from the main agent within 30 s |
| `sessionEnd` | the session ends | `complete` → done; `error`/`timeout` → error; exit or abort → the session is removed |

- `preToolUse` runs only for `ask_user` and `task` (the `matcher` field). For this event, a hook failure (a crash or a nonzero exit code) denies the tool call, so the hook doesn't run for other tools and always exits with code 0. A `task` call tells the app that the agent is waiting for its subagent (in background mode, the call returns at once).
- The `matcher` filters out the other notifications (`shell_completed`, `agent_completed`, `agent_idle`, …).
- **Subagents.** Copilot CLI sends a subagent's events under the subagent's own `sessionId` (the same as its `agentId`) and with the `parentAgentId` of the agent that started it. The app attributes them to the main agent's session.
  - The session is blue while the main agent or at least one of its subagents is working. A background subagent keeps the session blue even after the main agent has finished its turn.
  - A subagent's error doesn't turn the session red: after the error, Copilot CLI sends nothing more from that subagent, and the agent that started it handles the error.
  - If the plugin is an older version that doesn't forward `parentAgentId`, a subagent shows up as a separate session. That session disappears when the subagent stops.
- **Orange stays on while Copilot is waiting for you.** Events from other agents (subagents working in parallel) don't clear it. If several agents are waiting, orange stays on until the last of them gets its answer.
  - An `ask_user` question: until you answer it (`postToolUse` or `postToolUseFailure` for `ask_user`).
  - A permission prompt or a dialog: until the next event from the agent that asked (the tool ran or was denied). Exception: if another tool of the same agent, started in parallel, finishes in the meantime, orange changes to blue sooner.
  - Copilot CLI doesn't say which agent is asking for permission. So orange stays on until every working agent that could have asked has sent its next event. An agent waiting for its subagent (`task`) can't ask.
  - When an agent ends its turn or hits an error, it no longer counts as waiting. A new prompt from you and the end of the session always clear orange.
  - If you cancel a permission prompt (Esc), Copilot CLI sends nothing, and the subagent that asked stops silently. Orange stays on until your next prompt.
- Copilot marks as `recoverable` both temporary errors (for example, 503s that it retries by itself) and fatal model errors, after which it sends nothing more in interactive mode. So red comes on about 30 s after a fatal error and doesn't come on at all when retries succeed. Retries don't extend this delay: if they go on for longer than 30 s, red stays on until the next event.
- `sessionStart` sometimes arrives after `userPromptSubmitted`. The app drops such stale events by their timestamp; the color isn't affected.
- The states of several sessions are combined; see [App/README.md](../App/README.md#states).

## Installing in Copilot CLI

First, install and start the [app](../App/README.md).

### From GitHub (marketplace)

```bash
copilot plugin marketplace add alekseigolikov/copilot_led
copilot plugin install copilot-led@copilot-led
```

To do the same inside interactive `copilot`, run `/plugin marketplace add alekseigolikov/copilot_led`, then `/plugin install copilot-led@copilot-led` (or use the `/plugin` panel).

### From a local clone

```bash
cd copilot_led
copilot plugin marketplace add .
copilot plugin install copilot-led@copilot-led
```

A local marketplace is linked live: the files aren't copied, and changes in `Copilot/` take effect in a new session (or after `/restart`). Don't move or delete the clone.

Direct installation without a marketplace (`copilot plugin install alekseigolikov/copilot_led:Copilot` or a path to the `Copilot` folder) also works, but the CLI marks it as deprecated.

### For development

```bash
copilot --plugin-dir ./Copilot               # this run only, without installing
copilot --plugin-dir ./Copilot plugin list   # the plugin is under "External Plugins (via --plugin-dir)"
```

## Trusted folder

Hooks (both repository and plugin hooks) load only in a trusted folder.

- Interactive `copilot` asks about this at startup. Confirm the folder (you can have it remember your choice).
- `copilot -p "..."`: add `--trust-folder` (trusts the folder for this session only; this isn't saved), or confirm the folder once in interactive mode. `COPILOT_ALLOW_ALL=true` enables hooks too, but it also allows all tools without confirmation. Don't use it just for the indicator.

## Installing in the GitHub Copilot app (untested)

The GitHub Copilot app supports hooks from plugins. According to the documentation:

1. **Customize** → the marketplace settings button next to the list of marketplaces → add the `alekseigolikov/copilot_led` repository (or its Git URL).
2. Find `copilot-led` on the **Customize** page and click **Install**.
3. To turn the plugin on or off: **Customize** → **Installed** → the plugin's toggle.

Whether the GitHub Copilot app sends `notification` events (permission prompts) the same way as the CLI hasn't been tested.

## Windows and PowerShell

- Copilot runs the hook's `powershell` field with `pwsh.exe` if it's on the PATH, or else with `powershell.exe` (passing `-NoProfile`). The code is embedded right in `hooks.json` and there are no `.ps1` files, so the execution policy doesn't get in the way.
- Starting PowerShell adds ~0.3–0.5 s to every event. If the app isn't running, the hook checks port 8787 before even making the HTTP request and exits within 0.25 s (Windows waits up to ~2 s before reporting a refused connection).
- If PowerShell is blocked entirely (by company policies), the hooks don't work, and a failing `preToolUse` hook can prevent Copilot from asking questions (`ask_user`) and starting subagents (`task`). In that case, remove the plugin.
- If PowerShell runs in `ConstrainedLanguage` mode (company policies such as AppLocker or WDAC turn it on), the hooks don't work either: this mode blocks the .NET calls they're built on. No error is visible: the hook exits with code 0, and Copilot works as usual. To check, run `$ExecutionContext.SessionState.LanguageMode` in the PowerShell that Copilot uses to run hooks; it must be `FullLanguage`. Only an administrator can fix this (with a policy exception).
- The PowerShell hooks have been tested only with pwsh 7 on Linux; they haven't been tested on Windows (PowerShell 5.1 and 7).

## Verifying the setup

1. Start the app (`copilot-led`) and `copilot` in a trusted folder.
2. In Copilot, run `/env`: `copilot-led` should be in the list of hooks and plugins. Outside Copilot, `copilot plugin list` shows the plugin as `enabled`.
3. Send a prompt: the indicator turns blue, then green when Copilot finishes. `copilot-led status` (or the page at http://127.0.0.1:8787/) shows the `userPromptSubmitted`, `postToolUse`, and `agentStop` events.
4. If there are no events, turn on Copilot's verbose log with `copilot --log-dir ./copilot-logs --log-level all`, and look for hook runs in it.
5. On a work computer, a company policy may block plugin hooks: the managed setting `allowManagedHooksOnly: true` keeps only hooks from managed settings and from plugins enabled by the policy (`enabledPlugins`); see the [hooks reference](https://docs.github.com/en/copilot/reference/hooks-reference). Only an administrator can allow the hooks.

If the Copilot CLI local sandbox is on (`/sandbox status`), plugin hooks run inside it under the same rules as the agent's commands. Access to 127.0.0.1 from the sandbox hasn't been tested. A hook error isn't visible (the hook always exits with code 0), so if the indicator doesn't respond, check the network settings in `/sandbox policy`.

## Updating and removing

```bash
copilot plugin marketplace update copilot-led          # refresh the catalog
copilot plugin update copilot-led@copilot-led
copilot plugin disable copilot-led@copilot-led  # turn off temporarily (enable turns it back on)
copilot plugin uninstall copilot-led@copilot-led
copilot plugin marketplace remove copilot-led
```

Update a local marketplace with `git pull` in the clone. For a local marketplace, `uninstall` only turns the plugin off; the files stay in place.

Port: the hooks connect to port 8787. If you changed `port` in the app settings, replace `8787` in every hook in `hooks.json` (in both `bash` and `powershell`).
