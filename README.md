# Hermes Orchestrator

Choose who plans the work and who executes it in each Hermes Desktop chat. The orchestrator stays in Hermes, delegates a complete task, then checks the result. For example, use a local Qwen 4 model to lead and Gemini 4 Neon to implement a change.

**Experimental · 0.1.3** — Independent plugin. Tested against Hermes Agent 1.0.8 with a Linux backend. Not an official catalog entry.

## Install from Git

In **Capabilities → Plugins → Install from Git**, paste **one** of these sources. Review the components and commit shown before installing. Git must be available to the app.

### Agent already installed on a remote backend

On the computer running Hermes Desktop, paste this path exactly as shown. On Windows, you don't need to find or create a plugin folder.

```text
thitcc/hermes-orchestrator/ui/hermes-orchestrator
```

Under **Advanced → This package includes**, check that **Desktop UI · hermes-orchestrator** is the only component. If **Agent plugin** also appears, cancel and paste the full path above. Leave **Force reinstall** off for the first attempt.

### New installation

To install both **Agent plugin** and **Desktop UI**, use the repository root:

```text
https://github.com/thitcc/hermes-orchestrator
```

Choose the backend profile and enable the plugin. With a remote connection, the agent runs on the backend and the UI runs on the computer running Desktop.

### If the installer says “already exists”

- **`Plugin 'hermes-orchestrator' already exists`** means the agent plugin is already installed. If you only need the UI, cancel and use the [Desktop-only path](#agent-already-installed-on-a-remote-backend). Don't force a reinstall of both components.
- **`Desktop plugin 'hermes-orchestrator' already exists`** means the local plugin folder already exists. If the control already works, cancel. To replace the local copy, first confirm the preview lists **Desktop UI only**. Back up any local edits, turn on **Force reinstall**, then click **Retry**. This replaces the local UI folder without reinstalling the remote agent.

After installation, look for the icon next to the model selector. Click it to open **Orchestrator → Enable for this chat**. If the icon is missing, check that the plugin is enabled in **Plugins**, run **Reload desktop plugins**, and verify the connected agent profile.

## Use it

1. Open a chat in a project. Click the icon next to the model and switch on **Enable for this chat**. New chats start off. The initial selection is Astra High → Neon High.
2. Pick the orchestrator, executor and reasoning effort separately. Changing the orchestrator requests a model change for this session. If Hermes asks for confirmation, confirm it there first. Disabling orchestration does not restore the previous chat model.
3. Optionally turn on **Float control** to drag the same button away from the composer. Only the floating button can show names and effort. Use **Reset position** to bring it back.

For Neon reviews, provide relative paths when possible. The leader should call `orch_execute` with `read_only: true`. This requests CLI restrictions for this task only, not OS-level isolation. A denied action fails the task even when the CLI exits successfully.

Try: “Delegate a review of `engine/plugin.py` to the executor. Do not edit files. Check each finding against the source before reporting it.” Inspect `orch_execute` to confirm delegation. Simple questions can be answered directly.

![Orchestrator settings in a test chat with separate model and effort fields](docs/settings.png)

## Models and prerequisites

| Model | Orchestrator | Executor | Required on the agent host |
| --- | --- | --- | --- |
| GPT-6.3 Astra | Yes | Yes | `openai-codex` with `gpt-6.3-astra` |
| Claude Opus 5.6 | Yes | Yes | `claude-subscription-directsdk-experimental` with `claude-opus-5-6[1m]` |
| Qwen 4 | Yes | Yes | One custom provider model with a Qwen 4 ID, e.g. `qwen4-mini` |
| Gemini 4 Neon | No | Yes | Official [Antigravity CLI](https://antigravity.google/docs/install?tab=cli) (`agy`), signed in, with access to Neon |

Only configure the routes you intend to use. Low, Medium and High are selectable for both roles. XHigh is exclusive to Neon. Provider support and billing depend on your account. The plugin does not supply models, accounts or credentials.

Qwen discovery checks custom providers, not endpoint locality. Verify the endpoint is yours before sending work. Give exactly one configured model an ID beginning with `qwen4`, `qwen-4`, `qwen_4` or `qwen 4` followed by a separator or the end of the ID. Ambiguous routes are refused.

## Trust and compatibility

- The 0.1.2 Desktop UI works with the 0.1.1 agent when its Qwen route matches the one custom Qwen 4 model in your profile.
- Install only code you trust. Agent tools can read or change project files. A project folder is not a sandbox. A local orchestrator does not keep work local when the executor is a cloud service. Do not include secrets in delegated goals.
- Neon runs `agy` as a separate agent on the **backend** in an explicit project directory, with a local terminal backend. The goal can be visible in process arguments. See the [CLI contract and limits](docs/antigravity.md).
- Chat settings are stored in the agent profile under `orchestrator/preferences.sqlite3`. The plugin does not change the global default model. A refusal or timeout does not undo work already done.
- The tested setup uses in-process plugins and native delegation. The native adapter uses internal Hermes APIs for per-worker effort. The UI uses composer layout selectors. Both can change between Hermes releases; re-test after upgrades. Do not weaken your isolation settings to bypass an error.

[Testing](docs/testing.md) · [Design notes](DESIGN.md) · [Hermes documentation](https://hermes-agent.nousresearch.com/docs)
