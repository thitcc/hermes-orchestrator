# Hermes Orchestrator

Choose who plans the work and who executes it in each Hermes Desktop chat. The orchestrator stays in Hermes, delegates a complete task, then checks the result. For example, use a local Qwen 4 model to lead and Gemini 4 Neon to implement a change.

**Experimental · 0.1.2** — Independent plugin. Tested against Hermes Agent 1.0.8 with a Linux backend. Not an official catalog entry.

## Install from Git

In **Capabilities → Plugins → Install from Git**, paste **one** of these sources. Review the components and commit shown before installing. Git must be available to the app.

**Already have the agent plugin on a remote backend?** Use this URL on the computer running Desktop:

```text
https://github.com/thitcc/hermes-orchestrator/tree/main/ui/hermes-orchestrator
```

The preview should list **Desktop UI · hermes-orchestrator** only. If it lists the agent too, cancel and check the full URL. Leave **Force reinstall** off. This entry works with the 0.1.1 agent when its Qwen route matches the one custom Qwen 4 model in your profile.

**New installation?** Use the repository root for the agent and Desktop UI together:

```text
https://github.com/thitcc/hermes-orchestrator
```

Choose the intended backend profile, review the code and permissions, and enable the plugin. On a remote connection the agent runs on the backend, but the Desktop UI is installed on the computer running the app. Enable the plugin in **Plugins** if it is off. If the control does not appear, run **Reload desktop plugins** and check the connected agent profile.

## Use it

1. Open a chat in a project. Click the icon next to the model and switch on **Enable for this chat**. New chats start off. The initial selection is Astra High → Neon High.
2. Pick the orchestrator, executor and reasoning effort separately. Changing the orchestrator requests a model change for this session. If Hermes asks for confirmation, confirm it there first. Disabling orchestration does not restore the previous chat model.
3. Optionally turn on **Float control** to drag the same button away from the composer. Only the floating button can show names and effort. Use **Reset position** to bring it back.

Try: “Delegate a review of the current diff to the executor. Do not edit files. Check each finding against the source before reporting it.” Inspect `orch_execute` to confirm delegation. Simple questions can be answered directly.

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

- Install only code you trust. Agent tools can read or change project files. A project folder is not a sandbox. A local orchestrator does not keep work local when the executor is a cloud service. Do not include secrets in delegated goals.
- Neon runs `agy` as a separate agent on the **backend** in an explicit project directory, with a local terminal backend. The goal can be visible in process arguments. See the [CLI contract and limits](docs/antigravity.md).
- Chat settings are stored in the agent profile under `orchestrator/preferences.sqlite3`. The plugin does not change the global default model. A refusal or timeout does not undo work already done.
- The tested setup uses in-process plugins and native delegation. The native adapter uses internal Hermes APIs for per-worker effort. The UI uses composer layout selectors. Both can change between Hermes releases; re-test after upgrades. Do not weaken your isolation settings to bypass an error.

[Testing](docs/testing.md) · [Design notes](DESIGN.md) · [Hermes documentation](https://hermes-agent.nousresearch.com/docs)
