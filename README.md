# Hermes Orchestrator

Choose who plans the work and who executes it in each Hermes chat. The orchestrator stays in Hermes, delegates a complete task, then checks the result. For example, use a local Qwen 4 model to lead and Gemini 4 Neon to implement a change.

**Experimental · 0.4.1** — Independent plugin for Hermes Agent 1.1.0 and 1.1.1 on Linux, with optional Hermes Desktop 1.1.0 controls. Not an official catalog entry.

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

## Use commands without an icon

The **agent plugin** handles `/orch` directly. Send one command at a time in a project chat. It does not interpret ordinary text as settings, run an executor or change the global model. No Desktop extension is required to use the commands.

| Command | Effect in this chat |
| --- | --- |
| `/orch` or `/orch status` | Show the saved pair, on/off state and Desktop visibility preference. |
| `/orch help` | List syntax and supported choices. |
| `/orch on` | Enable the saved pair. The first default is Astra High → Neon High. |
| `/orch qwen low neon high` | Choose the lead, lead effort, executor and executor effort, then enable. |
| `/orch models [query] [page]` | Find exact provider/model IDs and available effort levels. Try `/orch models qwen`. |
| `/orch children 2` or `/orch children default` | Set a concurrency ceiling or inherit the current Hermes setting. |
| `/orch jobs` | Show recent IDs, progress, outcomes, time, peak and initial queue without prompts or outputs. |
| `/orch cancel <id>` | Request cancellation, including queued items. No undo. |
| `/orch clear <id>` | Forget an inactive receipt **after** checking effects. Not needed for a fresh request after completion. |
| `/orch off` | Block new delegations. The admitted batch and its queue continue. |
| `/orch hide` or `/orch show` | Hide or restore the Desktop control without toggling orchestration. |

Use the exact `provider/model` from the list, preserving case, or a shortcut below. For example, `/orch custom:studio/Qwen4-Demo low neon high` requires that exact configured model. Levels are route-specific; use `none` for Off where offered and `default` for a model without an effort control. Settings changes require an idle chat. Cancel and status are available during work if the client forwards them.

**Select the matching lead and effort in Hermes.** Unlike the Desktop picker, a command saves the pair but does not switch the native chat model. For example, choose Astra and High in the chat, then send `/orch astra high neon high`. `ON` means enabled, not proof that an executor ran. If the reply says **paused** or **unverified**, check the native controls and run `/orch status` again. The running agent is checked before delegation.

Commands require a connected client that forwards plugin slash commands to the gateway. Start with `/orch status` and expect `Orchestrator OFF` in a fresh chat. If the app treats this as a prompt or reports an unknown command, stop: that is not a plugin response. On Hermes Mobile, use commands and select the lead manually. The Desktop extension does not add a Mobile icon.

Upgrading from 0.4.0? Update the agent plugin. The Desktop UI is unchanged. On Hermes Desktop 1.1.0, separate installations can show two cards: `User` is the agent and `Disk` is the local Desktop UI. Keep both for graphical controls. The host groups a unified install by package metadata, not by display name. If another device changed the settings while disconnected, refocus or reopen the chat. Don't disable the whole plugin to hide its icon.

![Desktop composer with only native controls after hiding the Orchestrator](docs/command-only.png)

## Use the Desktop control

1. Open a chat in a project. Click the icon next to the model and switch on **Enable for this chat**. New chats start off. The initial selection is Astra High → Neon High.
2. Pick the orchestrator, executor and reasoning effort separately. Changing the orchestrator requests a model change for this session. If Hermes asks for confirmation, confirm it there first. Disabling orchestration does not restore the previous chat model.
3. Leave **Maximum parallel executors** at **Hermes default** or choose a lower limit for this chat.
4. Optionally turn on **Floating control** to drag the same button away from the composer. Only the floating button can show names and effort. Use **Reset position** to bring it back.

![Searchable executor catalog with read-only favorites](docs/catalog.png)

[Touch catalog](docs/catalog-touch.png)

Search by model or provider. The selected provider starts open. The picker reads compatible Desktop favorites on this device; it cannot add or remove them. If the list is missing, blocked or has no matches, both the section and its filter disappear. Within each provider, newer known releases come first, then undated models by name. Keep the provider and any context suffix when comparing similar options. **Off** disables reasoning where offered; **Default** is not the same setting.

## Follow delegated work

![A four-task batch in the Hermes composer](docs/supervision.png)

Open **Orchestration** above the message field. The fraction counts finished tasks, including warnings, failures and cancellations. It is not a percentage of the work. Elapsed time and time since the last observed activity are different clocks. A queued task has not started its run clock.

- **Tasks** belongs to the leader’s plan. **Subagents** belongs to Hermes. A native executor can appear there and in the batch: it is one worker, not two. The plugin does not add these counts together.
- Select a task for its status. **Prompt** shows a preview; expand it or copy the public delegation text. **View session** follows the verified Hermes child and shows its tool sequence and public result, not raw tool data. **View activity** shows recorded events for external work such as Neon, which has no Hermes child session.
- **Stop task** asks for confirmation. A requested stop does not undo writes or mean that a running task has already stopped. Other tasks can finish. If the connection drops, refresh the view rather than starting another batch.
- **Leader working** means the observed batch has finished and Hermes still reports its turn as started. It does not confirm a review or a successful result. **Previous orchestration** keeps recent batches separate from **Previous tasks**. Details are temporary, not a persisted transcript archive. [Compact example](docs/supervision-touch.png).

### Read the result

**12/12** means twelve tasks ended. It does not mean twelve succeeded. Open a batch to see clean successes, warnings, failures, cancellations and interruptions. Filter for items that need attention. A warning can include usable output; an unverified review or a response marked incomplete by the executor is not a success. The native adapter flags its own 32,000-character cut separately.

The leader gets the same `summary` automatically, even for one goal. `orch_status` and `/orch jobs` report it without retrieving the answers. Duration includes time in the queue and stops at the final outcome. Peak is the highest number of occupied supervisor slots in this batch, not simultaneous model requests. The initial queue is measured after scheduling; another batch or writer can keep a slot unavailable.

Turning orchestration off or hiding the control does not stop admitted work. To stop the batch, use the panel or `/orch cancel <id>`. Pending tasks are cancelled before launch. Running tasks may finish before the stop reaches them. Check each outcome even when the batch says `cancelled`.

### Save execution summaries

**Save execution summaries** is off by default. Turn it on once for your Hermes profile, across chats and devices. Each chat sees only its own batches. Only new batches admitted and finished while saving remains on qualify. Saved summaries expire 30 days after the batch ends. Turning saving off stops new saves, including work still running. Confirm clearing separately to remove saved summaries without changing live results, admission receipts or Hermes history.

A saved summary contains aggregate counts, route labels and efforts, timing and scheduling metrics. It does not store task text, transcripts or outputs. **Summary only** means the answers and details are unavailable. **Receipt only** is evidence of admission, not proof of success or delivery. **Outcome unknown** means you need to check the work before taking further action.

## Review project files

For Neon reviews, provide relative paths when possible. The leader should call `orch_execute` with `read_only: true`. This requests CLI restrictions for this task only, not OS-level isolation. A denied action fails the task even when the CLI exits successfully.

For named Neon review targets the leader can pass `required_files` alongside `read_only: true`: one array of project-relative paths per goal, in task order. Example:

```json
{"tasks":["Review engine/jobs.py","Review engine/routes.py"],"titles":["Check shutdown","Review routing"],"read_only":true,"required_files":[["engine/jobs.py"],["engine/routes.py"]]}
```

Optional `titles` are public panel labels, one per goal (up to 96 characters each). Omit them to use numbered task names. Changing only titles within the same request does not start another job.

A single `goal` also takes a nested list, e.g. `[["engine/jobs.py"]]`. These are verification targets, not a read allowlist. `completed_with_warnings` means all declared targets reported successful reads but additional file probes missed or hit directories. Check the answer against the source. An unverified candidate (`review_required`, `ok: false`) is **not** a successful review. Verify its scope before using it. A completed batch can still contain failures. Do not replay a completed request, expand writes after an unanswered question, or retry a terminal failure without new evidence and a changed plan. These are leader instructions, not a sandbox.

Try: “Delegate a review of `engine/plugin.py` to the executor. Do not edit files. Check each finding against the source before reporting it.” Inspect `orch_execute` to confirm delegation. Simple questions can be answered directly.

![Orchestrator settings in a test chat with separate model and effort fields](docs/settings.png)
[Compact touch layout](docs/settings-touch.png)

## Longer jobs and independent tasks

Ask the leader to split independent work into a single batch, for example: “Review the routes, scheduler and command handler in parallel. Give each worker one file. Do not edit anything. Verify and consolidate the findings.” The leader decides what to split and checks the outputs. A batch uses one selected executor route, not a mix of providers. The limit is a ceiling, not a quota; providers may queue requests.

- If Hermes cannot read the delegation limits or recover a known-good configuration, the plugin refuses new work. `/orch status` reports `unavailable`. Check the backend configuration before submitting again. A missing setting still uses the Hermes default. Already admitted batches keep their limit and queue; you can still follow or cancel them. The concurrency limit does not cap total tasks or spending.
- `orch_execute` accepts one `goal` or `tasks` (1–32 distinct strings, up to 16,000 characters each). Native batches use file readers, not the full tools of a single native goal. For parallel Neon reviews use `read_only: true`. Writes to the same or nested workspace are serialized by this supervisor. This is not a filesystem lock or isolation from other apps.
- A short job returns directly. Otherwise the leader waits on the same `job_id` in bounded calls within the original turn. No gateway injection, global permission change or user-selected timeout is required. Other chats stay usable. Each wait may need another model call. Model behavior, turn limits, provider limits and inactivity can still interrupt the flow.
- If the leader stops early, check `/orch jobs` and ask it to retrieve the existing ID, not start over. `stopping` is not `cancelled`. Results are held in memory for up to one hour and at most the latest 64 completed batches per supervisor. Admission receipts persist in `orchestrator/receipts.sqlite3` (chat, fingerprint, ID and state, not raw goals or outputs). Hermes and provider histories are separate.
- **Same request, same job.** Identical submissions in one host admission return the same ID, including retries with different public titles. Use `job_id` alone to wait or explicitly retrieve an earlier answer. An explicit historical read is not a fresh run. A summary or receipt never stands in for an answer.
- **New request, fresh work.** Ask again after changing a file, even with the exact same wording. A new host admission runs the task again. There is no freshness guess based on wording or age. If the host supplies neither an admission nor a turn identity, the plugin refuses new work rather than guessing.
- **Unresolved writes:** an identical outstanding or uncertain write blocks automatic replay. Check `/orch jobs`, the original ID, files and processes. Only after verifying effects and confirming no worker is active, use `/orch clear <id>` if you need to release an uncertain receipt. A restart cannot resume workers. Do not run multiple gateways against one profile.

## Models and prerequisites

| Model | Orchestrator | Executor | Required on the agent host |
| --- | --- | --- | --- |
| GPT-6.3 Astra | Yes | Yes | `openai-codex` with `gpt-6.3-astra` |
| Claude Opus 5.6 | Yes | Yes | `claude-subscription-directsdk-experimental` with `claude-opus-5-6[1m]` |
| Qwen 4 | Yes | Yes | One custom provider model with a Qwen 4 ID, e.g. `qwen4-mini` |
| Gemini 4 Neon | No | Yes | Official [Antigravity CLI](https://antigravity.google/docs/install?tab=cli) (`agy`), signed in, with access to Neon |

These are shortcuts and examples, not a fixed list. The picker uses configured Hermes routes, with separate provider groups for subscriptions and APIs. The `opus` shortcut never selects the Anthropic API. Selecting another provider explicitly may incur charges. An advertised route is not a guarantee of access or provider support. Neon is executor-only and uses the official CLI, not a Hermes inference provider.

`qwen` requires exactly one matching custom Qwen 4 ID. When there are several, select the exact route instead. Verify the endpoint: a custom provider is not necessarily local. A saved qualified route does not follow changes to the provider slug.

## Upgrade and rollback

Finish or cancel outstanding work first. Back up the profile's `orchestrator` directory with the gateway stopped. Update the agent and UI together; reload the agent and Desktop plugins and verify `/orch status` plus `/orch models`. The Desktop-only Git installer may follow the latest commit; use matching files from the intended revision when pinning or reverting.

Existing chat settings stay in place. Old unqualified Qwen routes stay disabled until you explicitly select the provider and model. Choose the entry under the correct provider in Desktop, or copy the full `provider/model` from `/orch models qwen` into the pair command. Changing effort or enabling alone cannot confirm the endpoint. No YAML changes are needed. To roll back, restore both components from the same previous revision. Unsupported routes appear disabled to the older build. Editing a chat on the old version supersedes that chat's newer policy. Keep the receipt database; reverting software does not revert project edits.

## Trust and compatibility

- Install only code you trust. Agent tools can read or change project files. A project folder is not a sandbox. A local orchestrator does not keep work local when the executor is a cloud service. Do not include secrets in delegated goals.
- Neon runs `agy` as a separate agent on the **backend** in the project directory already bound to the chat, with a local terminal backend. The goal can be visible in process arguments. See the [CLI contract and limits](docs/antigravity.md).
- Chat settings are stored in the agent profile under `orchestrator/preferences.sqlite3`. The plugin does not change the global default model. A refusal or timeout does not undo work already done.
- The tested setup uses in-process plugins and native delegation. The native adapter uses internal Hermes APIs for per-worker effort. The UI uses composer layout selectors. Both can change between Hermes releases; re-test after upgrades. Do not weaken your isolation settings to bypass an error.

[Compatibility](docs/compatibility.md) · [Testing](docs/testing.md) · [Design notes](DESIGN.md) · [Hermes documentation](https://hermes-agent.nousresearch.com/docs)

## License

Hermes Orchestrator is free to use under the [MIT License](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md) for the test fixture adapted from Hermes Agent.
