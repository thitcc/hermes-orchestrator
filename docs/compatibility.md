# Compatibility is a set of behaviors

## Why two releases were tested

1.0.8 was our pre-upgrade baseline, not a minimum version. The move to 1.1.0 introduced an SDK activation path alongside the existing Python plugin loader. The new catalog convention is `hermes_sdk.Plugin`, but the loader still accepts `register(ctx)`.[1][2] Native delegation also gained execution receipts, which can change the result envelope without changing the actual answer.[3]

The question for this standalone plugin is whether Hermes still loads it and delivers the right result. It is not whether a particular class exists. `plugins validate` and `plugins doctor --ci` complement a real settings RPC through the host. Neither a successful import nor catalog eligibility alone proves the RPC works. The existing private core imports and Desktop selectors remain compatibility risks. Review warnings; do not suppress a missing capability with a skip.

A second constraint spans both releases: injecting a new message is privileged.[4] Background notifications do not replace a reply in the original turn. Do not enable `allow_gateway_injection` for the test. Losing the client is not the same as restarting the gateway: a process restart cannot resume a running worker.

## What must keep working

| Boundary | Failure we guard against | Executable evidence | When to retire the adaptation |
| --- | --- | --- | --- |
| Plugin activation | RPC works but `/orch`, a tool or a policy hook silently disappears | `tests/test_rpc.py` checks the loaded package, registration counts, handler and session permissions | Retire the native entry point only after the SDK replacement passes the same checks. Update counts for deliberate surface changes. |
| Native children | Wrong provider, effort, read permissions or answer when the host changes child execution | `tests/test_native.py`, `tests/test_routes.py` use a real child with inference replaced and synthetic catalogs | Replace private APIs when public delegation enforces the same policies. Keep the assertions. |
| Native completion | A worker stops early but returns a nonempty summary and `status=completed` | `test_incomplete_exit_is_not_success` checks the result; `test_guardrail_halt_only_fails_its_worker` checks the matching `on_session_end` event | Without that event, a guardrail stop reported as a normal completion is indistinguishable from success. Retire the hook when all supported hosts preserve the stop reason in the child result. |
| Project and session isolation | A conflicting working directory or unrelated chat controls another job | `tests/test_dispatch.py`, `tests/test_rpc.py` | Replace workspace reconciliation only with an authoritative per-chat binding. |
| Delegation limits | An unreadable configuration silently raises concurrency | `test_unreadable_limits_refuse_new_work`, `test_limits_can_change_during_preflight` and `test_limit_outage_keeps_admitted_queue` | Hermes 1.1.0 exposes failed reads on the full configuration only. Drop that adapter when all supported hosts can check availability and parse the ceiling from the same delegation snapshot, as in 1.1.1. |
| Supervision | A tool deadline cuts off work, a join starts another child, or cancellation admits queued work | `tests/test_jobs.py`, `test_batch_wait_rejoin` and the loopback gateway suite | Replace polling only if the host can finish once in the same turn without extra permissions. |
| Desktop | An old unqualified route silently switches provider, or the real composer loses the control | `control.spec.cjs` and `native.spec.cjs` in desktop and mobile-touch Chromium | Remove markup selectors when an SDK slot covers both layouts. Keep the migration case until those records are no longer readable. |
| Activity | Reconnecting reveals another session, attaches a transcript by title, or revives old history as live work | `activity.spec.cjs` uses the real ChatBar, synthetic jobs and cursor resets; the gateway suite exercises the agent independently | Keep the scoped adapter until public host APIs expose queued and external workers, progress and control under the same authority. |
| Role picker | Editing a worker switches the parent, changes favorites or allows a CLI-only leader | Desktop route tests and `test_routes.py` | Adopt the full host menu when it restricts choices by role and supports read-only favorites for pointer and keyboard. |

## 0.4 request and storage boundaries

The local gateway binds a prompt's `MessageEvent.message_id` to its admission. A worker without that binding can use Hermes's per-turn token. Neither is a tool argument. This relies on internal host APIs; replace the adapter when a public stable request ID is available. A context-only token cannot identify the same request across independent host turns. Use `job_id` for recovery, never a reconstructed prompt. Idempotency covers matching dispatch parameters, not paraphrased goals or changes of route or workspace.

The same transaction records the request fingerprint and a receipt. A new admission can replace the current task fingerprint without deleting the previous receipt or its request mapping. An older agent still sees the latest receipt on rollback. A pending legacy write must be reconciled before another identical write. Neither an expired summary nor a missing live result releases this protection.

`settings.summary_version` advertises aggregate support. Old clients receive live rows only; new clients can request history. A client without counts must not infer successes from `completed`. Only the host's session-control RPC can change retention. This is a single-owner profile setting, not a multi-tenant identity layer. Keep separate owners in separate profiles.

## Choosing a runtime

* **PR, main push and manual CI:** resolve the latest stable release once and send the exact commit to backend, gateway and Chromium in parallel. Check names end in `stable` so they stay the same across releases. `resolve` records the exact tag and commit in the run summary. A new run may resolve a newer release. A rerun of one job uses its existing matrix. The SHA pins an experiment, not our support policy.
* **Hermes compatibility:** every Tuesday at 08:23 UTC and on manual dispatch, run the same suites against stable and upstream `main`, once if identical. Matrix failures are independent. This workflow runs on the default branch on schedule; it does not make development HEAD a PR prerequisite.
* **Historical releases:** reproduce locally with a detached checkout of the recorded commit and that checkout’s tools and dependencies. Use [the local procedure](testing.md). No rotating N−1 matrix. Add a historical job only for a still-supported behavior that fixtures and stable cannot cover. Record the upstream change, representative commit, distinguishing assertion and removal criterion here first. Replace or delete it once redundant or out of support.

## Diagnosing failures

1. A resolver, checkout, toolchain or package failure is not a verdict on the plugin. Check the failed step and retry infrastructure separately. For a new release tag format, review the resolver rather than falling back to a stale core.
2. For a failing contract, compare the PR and base with the **same** Hermes SHA. A PR-only failure suggests a plugin regression. If both fail, rerun against the last good SHA and inspect the upstream change. A `main`-only failure is an early warning, not a reason to weaken an assertion.
3. After setup, GitHub-hosted Linux runs tests in a loopback-only network namespace with a fresh home. No model credentials, live CLI, installation in use or deploy access. Playwright failures alone retain screenshots and retry traces for five days. A retry cannot turn a flaky test green. Real models, subscriptions, long tasks and physical clients remain manual checks.
4. Compare setup time with `pytest --durations` and Playwright timings. Use two Chromium workers before splitting the job. Shard only if repeated runs show test volume dominates the critical path and the savings exceed repeated setup. Keep both profiles and every contract represented across shards.

The PR title check validates format, case and length on edits without rerunning the suites. Reviewers check imperative English. External Actions use audited commit pins with release comments; update those independently of the Hermes resolver.

GitHub runs CodeQL separately through its default setup for Python, JavaScript/TypeScript and GitHub Actions. A successful analysis job means the scan ran, not that it found nothing. Check the CodeQL results on the PR before merging. If an alert appears in both `desktop/plugin.js` and `ui/hermes-orchestrator/plugin.js`, verify the fix in both copies. [Report suspected vulnerabilities privately](../SECURITY.md).

## Sources

[1] https://github.com/NousResearch/hermes-agent/compare/v1.0.8...v1.1.0
[2] https://github.com/NousResearch/hermes-agent/blob/064c0c9df2d1df27a813b5978bcd11fd757dcb2d/hermes_cli/plugin_sdk/runtime.py
[3] https://github.com/NousResearch/hermes-agent/blob/064c0c9df2d1df27a813b5978bcd11fd757dcb2d/agent/subagents/child_run.py
[4] https://github.com/NousResearch/hermes-agent/blob/064c0c9df2d1df27a813b5978bcd11fd757dcb2d/hermes_cli/plugins_injection.py
