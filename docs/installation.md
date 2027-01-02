# Installing and recovering Hermes Orchestrator

Use the [Desktop installer](../README.md#install-from-git) for a new setup. Use the CLI below to choose an exact revision or run without Desktop. For a remote backend, run agent commands **on the backend, as the account and profile that own the chat**. Install the Desktop UI on the machine running native Desktop.

## What you are trusting

| Component | Access and limits |
| --- | --- |
| [Agent](../engine/plugin.py) | Registers `/orch`, two tools, three hooks and settings, activity and retention RPCs. It runs with the access Hermes gives plugin code. Switching a chat off stops new delegations, not the plugin itself. |
| [Native delegation](../engine/native.py) | In Single, a goal can use write tools and a tasks array uses file readers. In Multiple, delegation defaults to file readers. The leader can explicitly send edit tasks to named executors with the same tools as a Single goal. Workers share the project. Providers can receive tasks and file content even if the leader runs locally. |
| [Neon](antigravity.md) | Starts `agy` on the backend only for the Neon route. It can edit files and the goal may appear in process arguments. Read-only mode requests restrictions; it is not OS isolation. Skip this dependency if you use only native executors. |
| [Desktop UI](../desktop/plugin.js) | Runs JavaScript in the app, reads chat and model state, requests session model changes and calls the agent. The UI is shared across profiles in the app; settings belong to the connected profile and chat. |

Do not put credentials in a goal. Review [model access and possible charges](../README.md#models-and-prerequisites) before enabling delegation. Report suspected unauthorized access [privately](../SECURITY.md).

## Pin the agent to a commit

1. Choose a [commit](https://github.com/thitcc/hermes-orchestrator/commits/main/) and review the files **at that revision**. Record its full 40-character SHA. The repository name alone follows a moving branch, and a version number is not a Git pin.
2. Check for an existing installation with `hermes plugins info hermes-orchestrator`. If present, follow [upgrade or rollback](#upgrade-or-roll-back). Otherwise replace `FULL_COMMIT_SHA` below with the reviewed SHA. Do not use a branch, tag or abbreviated hash.

```sh
hermes plugins install thitcc/hermes-orchestrator --ref FULL_COMMIT_SHA --no-enable
```

`--no-enable` leaves a new install disabled. It does not prevent dependency preparation. Review any dependency request separately. If installation succeeds, [verify the agent](#verify-the-agent). If it stops, first identify why.

### When the scanner stops the install

With Hermes Agent 1.1.2, the [0.4.1 tree tested here](https://github.com/thitcc/hermes-orchestrator/tree/95474824aa71fce718290157099d6996bbae17f2) produced `CAUTION` and the CLI blocked installation. The scanner examined the whole repository:

- The high-severity privilege escalation warning points to [ci/offline.sh](../ci/offline.sh). That script uses administrator privileges on a GitHub runner to isolate the test network, then drops them before running tests. The plugin does not run it. **Install as your normal user, not as root.** Other findings involved workflows, tests and local test URLs.
- The subprocess in [engine/antigravity.py](../engine/antigravity.py) is real runtime behavior. Decide whether you trust the executable and the account it runs under.

Read every finding for **your** commit. If anything is unexpected, stop. For a reviewed `CAUTION` only, Hermes 1.1.2 accepts `--force` on the same pinned install command. It can also replace an existing copy: check the target and back it up first. Do not force an unexplained conflict. Leave scanning on. A `DANGEROUS` verdict is a hard stop. If the repository moved during Desktop review, review the new commit or keep the old one.

### Verify the agent

Before running `doctor`, check the `hermes-orchestrator` entry in the active profile’s `plugins/.install-metadata.json` on the backend. For a CLI pin, expect `pinned: true`, the correct GitHub `source` and the full `revision` you reviewed. If any of these differ, stop. Do not edit the file to make it match. `doctor` can load code; it is not a security scan.

```sh
hermes plugins info hermes-orchestrator
hermes plugins doctor hermes-orchestrator --ci
```

Check the name, version and status. Expect two tools and three hooks since 0.4.2 (two hooks in 0.4.1). For structural validation, `hermes plugins validate` takes the **installed directory path**, not just the plugin name.

```sh
hermes plugins enable hermes-orchestrator
```

Follow any reload instructions Hermes prints. Send `/orch status` alone in a new project chat. `Orchestrator OFF` with a model pair confirms the command reached the agent without starting a worker. Registration alone does not prove your provider or Desktop connection works. If it fails, check the active profile and [compatibility notes](compatibility.md); do not weaken plugin isolation.

## Match a remote backend

For native Desktop, [the UI-only Git source](../README.md#agent-already-installed-on-a-remote-backend) installs the UI without replacing the remote agent. Check the commit before accepting it. If the backend is pinned to a different revision:

1. Open that exact commit on GitHub and download the raw `desktop/plugin.js` file. Compare it with the installed agent’s `desktop/plugin.js` if available.
2. In native Desktop, choose **Open Desktop plugins folder**. For a new standalone installation, create `hermes-orchestrator` there and put `plugin.js` inside. Do not overwrite a folder managed by a local agent package.
3. Run **Reload desktop plugins**, enable the UI and check that the mode, models and efforts agree with `/orch status`. If either component failed to install, use commands only until the revisions match.

A local unified installation gets its UI from the agent package. The browser Webapp loads plugins from its host, not from a folder on the browser machine.

## Upgrade or roll back

**Upgrading from 0.4.4?** Each chat keeps its on/off setting. Multiple can now edit files, even if a stale Desktop still says “read-only”. Update both components, then check `/orch status` before delegating. Use `/orch off` in any chat where you want delegation to stay disabled.

1. Check `/orch jobs` in each affected chat. Let admitted work finish, or use `/orch cancel <id>` and confirm it stopped. `/orch off` does not cancel queued work. Check files and processes for unresolved writes before continuing. Restarting the gateway cannot resume a worker.
2. Record the installed revision and any separate UI version. Stop the gateway from a separate terminal. With no other profile writers, privately back up the profile’s **entire** `orchestrator/` directory. It contains `preferences.sqlite3` and `receipts.sqlite3`, including replay protection and any [saved summaries](../README.md#save-execution-summaries). Keep local plugin edits separately.
3. Review the target commit as for a new install. For a pinned CLI install, `hermes plugins update hermes-orchestrator` refuses to move the pin. Disable the plugin with `hermes plugins disable hermes-orchestrator`, then repeat the pinned install with the new SHA and `--force` only when ready to replace the reviewed copy. For rollback, select the previous known-good SHA instead.
4. Run the [agent checks](#verify-the-agent) and enable the plugin. Bring the gateway back up before testing chat commands. Match any separately installed UI. Check `/orch status` and `/orch jobs` in the original chat. If the old code cannot read the current data, stop rather than replacing it with stale receipts. Keep both copies for recovery.

Roll back **code**, not completed work. Reinstalling does not undo file edits. Do not clear a receipt or restore an older database just to retry a write.

## Uninstall

Drain work and back up the profile as above. To remove the agent from that profile:

```sh
hermes plugins disable hermes-orchestrator
hermes plugins remove hermes-orchestrator
```

Restart the gateway if stopped. Check `hermes plugins list` and reload Desktop. A package-managed UI follows the local package. A standalone UI can remain: disable it, move only its `hermes-orchestrator` folder outside the Desktop plugins folder and reload. Consider other profiles before removing a shared UI.

In the 0.4.0 → 0.4.1 → 0.4.0 test on Hermes Agent 1.1.2, upgrade, rollback and removal preserved both databases. Reinstalling 0.4.1 kept the completed receipt and did not run the same request twice. This is not a guarantee for future schema changes. Uninstalling the plugin is not a data-erasure procedure.
