# Hermes Orchestrator

Pick a **leader** for a Hermes chat and choose which models it can delegate to. Ask them to compare answers, build independent versions or split the work on one project. Your global model stays the same.

![Four tasks in the Hermes composer: one finished, two running and one queued](docs/supervision.png)

## Install from Git

The agent plugin runs on your backend. The optional Desktop UI adds controls beside the model picker. Delegated tasks can edit files and send project content to a provider, so [review permissions and scanner warnings](docs/installation.md) before installing.

In Hermes Desktop, open **Plugins → Install from Git** and paste:

```text
thitcc/hermes-orchestrator
```

Choose **Review repository**. Check the profile, commit and both components (**Agent plugin** and **Desktop UI**) before confirming. Without Desktop, [install the agent from a specific commit](docs/installation.md#pin-the-agent-to-a-commit).

To verify the installation without starting a task, send `/orch status` alone in a new project chat. You should see `Orchestrator OFF` and a model pair.

### Agent already installed on a remote backend

If `/orch status` works but the control is missing, try `/orch show` and **Reload desktop plugins**. To install just the UI on the computer running Desktop, paste this into **Install from Git**:

```text
thitcc/hermes-orchestrator/ui/hermes-orchestrator
```

Check that only **Desktop UI** appears and the [commit matches the backend](docs/installation.md#match-a-remote-backend). Leave **Force reinstall** off.

## Models and prerequisites

The picker lists compatible models from the providers you configure in Hermes. Search by model or provider, filter by your Desktop favorites, or send `/orch models` to see the available IDs and reasoning levels. Check access and pricing with your provider. The [optional CLI executor](docs/antigravity.md) requires a separate sign-in on the backend.

## Set up a chat

Using Hermes without Desktop? Skip to [slash commands](#slash-commands).

1. Open the control beside the model picker and turn on **Enable for this chat**.
2. Choose a leader and an executor in **Single** (the default). Set the reasoning effort for each where available. Confirm the chat model change if Hermes asks.
3. Leave **Maximum parallel executors** at **Hermes default** or set a lower limit for this chat.

<p align="center">
  <img src="docs/settings.png" width="48%" align="top" alt="Chat settings with separate model and reasoning controls for each role">
  <img src="docs/catalog.png" width="48%" align="top" alt="Executor picker with search, favorites and provider groups">
</p>

Compact view: [Settings](docs/settings-touch.png) · [Model picker](docs/catalog-touch.png) · [Activity](docs/supervision-touch.png)

Turn on **Bird** to use a paper bird as the control icon across chats on this device. Turn it off to restore the original icon. Neither choice affects which models run.

## Work with a team

Choose **Multiple** and pick a second executor. Use **Add executor** for more (2–32 distinct provider/model pairs). The leader can send the same goal or different assignments to everyone, a subset or just one executor. Each run counts toward usage and can send project content to the provider.

<p align="center">
  <img src="docs/multiple.png" width="48%" align="top" alt="Three executors with individual providers and effort settings, two running at a time">
  <img src="docs/multiple-touch.png" width="48%" align="top" alt="Multiple mode and its executor list on a touch screen">
</p>

Try one of these requests:

- **Compare:** “Have everyone review the cache for leaks between chats. Don't edit files. Show each answer by model, provider and effort, then give me your recommendation.”
- **Build:** “Have each executor build a playable maze in a separate folder. Test each game and send feedback only to the ones that need fixes.”
- **Collaborate:** “Split the importer and its tests between two executors. Agree on the input format first. Have one person handle changes to shared files.”

**Executors share the project and can edit the same files.** Ask the leader to run overlapping edits one at a time and check the combined result. Separate folders are a convention, not a sandbox. A follow-up starts a fresh worker, so the leader needs to pass along the relevant paths and feedback. No model is substituted if one fails.

Multiple defaults to read-only delegation. For edits, the leader must explicitly name the targets and request write access within each executor's existing permissions. Read-only requests restrict native workers to file reads and searches and use Neon's CLI policy. These restrictions don't apply to the leader.

## Follow the work

When work starts, open **Orchestration** above the message field. A count of `1/4` means one task has finished. Open it to check the outcome: warnings, failures and cancellations count too.

In **Taskbar**, choose what to show across chats on this device. **All** (default) keeps the previous run visible. **Active only** hides it when the turn ends. **Hidden** hides the bar even while tasks run. You can change this setting mid-run or check progress with `/orch jobs`. Hiding the bar doesn't stop tasks or clear history.

Turning orchestration off blocks new delegations. Running and queued tasks continue. To stop them, choose **Stop task** for one task or **Cancel batch** for the group. Cancellation does not undo file changes.

### Save execution summaries

This profile setting is off by default. Turn it on to keep task counts, timing and route information for 30 days in the original chat. In Multiple, the summary records the mode and batch totals, not the individual executors. Summaries exclude prompts, transcripts and outputs. Clearing them leaves the chat history and execution receipts intact.

## Slash commands

Use `/orch` even with the [Desktop control hidden](docs/command-only.png). Send one command at a time in a client that forwards plugin commands.

| Command | What it does |
| --- | --- |
| `/orch status` · `/orch help` | Check the saved models and mode, or see command syntax. |
| `/orch models [query] [page]` | Find model IDs and supported reasoning levels. |
| `/orch <leader> <effort> <executor> <effort>` | Save the pair and enable Single. |
| `/orch multiple astra high opus high neon medium` | Enable Multiple with Astra leading Opus and Neon. Append more model/effort pairs as needed. |
| `/orch on` · `/orch off` | Enable or disable delegation for this chat. |
| `/orch children 2` · `/orch children default` | Limit parallel executors to two or restore the Hermes limit. |
| `/orch jobs` · `/orch cancel <id>` | List recent jobs or request cancellation. |
| `/orch hide` · `/orch show` | Hide or restore the Desktop control without changing delegation. |

Setting models with `/orch` does not switch the chat model. Select the matching leader and effort in Hermes, then check `/orch status`. Change settings while the chat is idle.

## Documentation

[Upgrade, roll back or uninstall](docs/installation.md#upgrade-or-roll-back) · [Security](SECURITY.md) · [Compatibility](docs/compatibility.md) · [Testing](docs/testing.md) · [Design](DESIGN.md) · [Hermes docs](https://hermes-agent.nousresearch.com/docs)

## License

[MIT](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
