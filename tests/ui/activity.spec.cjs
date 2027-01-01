const { test, expect } = require("@playwright/test");
test.setTimeout(75000);
const id = "portal-composer-alignment";
const task = (index, state, title) => ({
  index,
  state,
  title,
  elapsed_ms: state === "queued" ? 0 : 12000,
  activity_ms: 2100,
  stage: state === "running" ? "CLI update" : "",
});
function batch() {
  return {
    job_id: "first",
    admission_id: "first-turn",
    lead: "GPT-6.3 Astra",
    lead_effort: "high",
    executor: "neon",
    effort: "high",
    limit: 2,
    state: "running",
    completed: 1,
    total: 4,
    elapsed_ms: 24000,
    activity_ms: 2200,
    items: [
      task(0, "warning", "Inspect permissions"),
      task(1, "running", "Verify model routing"),
      task(2, "running", "Check worker shutdown"),
      task(3, "queued", "Review module exports"),
    ],
  };
}
async function mount(page, jobs, handle = () => null, settings = {}) {
  const calls = [],
    errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.exposeFunction("rpc", async (method, p) => {
    calls.push([method, p]);
    const reply = handle(method, p);
    if (reply) return reply;
    if (method === "plugin.hermes-orchestrator.settings" && p.catalog)
      return {
        aliases: {},
        models: {
          astra: {
            provider: "openai-codex",
            model: "gpt-6.3-astra",
            name: "Codex",
            efforts: ["high"],
          },
          neon: {
            provider: "antigravity",
            model: "neon",
            name: "Antigravity CLI",
            efforts: ["high"],
          },
        },
      };
    if (method === "plugin.hermes-orchestrator.settings")
      return {
        version: 1,
        enabled: true,
        lead: "astra",
        lead_effort: "high",
        effort: "high",
        executor: "neon",
        effective_children: 2,
        hermes_children: 10,
        ...settings,
      };
    if (method === "session.resume")
      return { pending: [{ admission_id: "first-turn", status: "started" }] };
    if (method === "plugin.hermes-orchestrator.activity" && !p.action)
      return { jobs: p.session_id === id ? jobs : [] };
    throw Error("Unexpected request");
  });
  await page.goto(
    `http://127.0.0.1:${Number(process.env.HO_NATIVE)}/orch.html`,
    { waitUntil: "domcontentloaded" },
  );
  await expect(page.locator("html")).toHaveAttribute(
    "data-orch",
    "hermes-orchestrator",
    { timeout: 20000 },
  );
  await page.locator(".ho-trigger").waitFor({ timeout: 8000 });
  return { calls, errors };
}
async function capture(page, name) {
  if (!process.env.HO_CAPTURE) return;
  await page.mouse.move(0, 0);
  const focused = await page.evaluateHandle(() => document.activeElement);
  await page.evaluate(() => document.fonts.ready);
  await focused.evaluate((el) => el?.blur());
  const box = page.locator("[data-slot=composer-root]");
  await box.screenshot({
    path: require("node:path").join(
      process.env.HO_CAPTURE,
      `${test.info().project.name}-${name}.png`,
    ),
  });
  await focused.evaluate((el) => el?.focus({ preventScroll: true }));
  await focused.dispose();
}
const busy = (page, value) => page.evaluate((b) => window.orchBusy(b), value);
const bar = (page) => page.locator(".ho-summary");
test("supervise a batch in the original composer without reviving history", async ({
  page,
}) => {
  const job = batch(),
    jobs = [],
    { errors } = await mount(page, jobs);
  await busy(page, true);
  jobs.push(job);
  await expect(bar(page)).toContainText("Orchestration 1/4", { timeout: 8000 });
  await expect(bar(page)).toContainText("2 running · 1 queued");
  await expect(bar(page)).toContainText("Last activity");
  await bar(page).click();
  await expect(page.locator(".ho-task")).toHaveCount(4);
  await expect(page.locator(".ho-task").last()).toContainText("Queued");
  await expect(page.locator(".ho-task").last()).not.toContainText("0s");
  await expect(page.locator(".ho-jobs")).toContainText("Limit 2");
  await expect(page.locator(".ho-jobs")).not.toContainText("%");
  const bounds = await page.locator(".ho-jobs").boundingBox();
  const composer = await page.getByRole("textbox").first().boundingBox();
  expect(bounds.y).toBeGreaterThan(0);
  expect(bounds.y + bounds.height).toBeLessThanOrEqual(composer.y + 1);
  expect(
    await page
      .locator(".ho-jobs")
      .evaluate((el) => el.scrollWidth - el.clientWidth),
  ).toBeLessThanOrEqual(1);
  await capture(page, "supervision");
  job.completed = 4;
  job.state = "complete";
  job.items.slice(1).forEach((t) => (t.state = "completed"));
  await expect(bar(page)).toContainText("Leader working", { timeout: 8000 });
  await busy(page, false);
  await page.evaluate(() => window.orchTasks());
  await expect(bar(page)).toContainText("Previous orchestration 4/4");
  await expect(bar(page)).toContainText("1 warning");
  const drawer = page.locator("[data-slot=status-drawer-toggle]");
  if ((await drawer.getAttribute("aria-expanded")) === "false")
    await drawer.click();
  await expect(page.getByText(/Previous tasks/).first()).toBeVisible();
  await expect(bar(page)).toHaveAttribute("aria-expanded", "false");
  await capture(page, "history");
  await busy(page, true);
  await expect(bar(page)).not.toContainText("Leader working");
  await page.evaluate(() => window.orchChat("another"));
  await expect(bar(page)).toHaveCount(0);
  expect(errors).toEqual([]);
});

const action = (page, name) => page.getByRole("button", { name, exact: true });
test("expand a task, copy only its prompt and confirm a scoped stop", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const job = batch(),
    prompt =
      "Read only.\n\nVerify model routing against the configured provider.";
  const { errors, calls } = await mount(page, [job], (method, p) => {
    if (p.action === "detail")
      return {
        goal: "Verify model routing against the configured provider.",
        prompt,
        events: [{ elapsed_ms: 2100, stage: "File read" }],
      };
    if (p.action === "stop") {
      job.items[p.index].state = "stopping";
      return { ok: true };
    }
  });
  await bar(page).click();
  expect(calls.filter(([, p]) => p.action)).toHaveLength(0);
  const row = page.locator(".ho-task");
  await row.nth(1).click();
  const panel = page.locator(".ho-detail");
  await expect(panel).toContainText("Running for");
  await action(page, "Prompt").click();
  await expect(panel).not.toContainText("Read only.");
  await action(page, "Show full prompt").click();
  await action(page, "Copy").click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe(prompt);
  await action(page, "View activity").click();
  await expect(panel).toContainText("File read");
  await capture(page, "detail");
  await expect(action(page, "View session")).toHaveCount(0);
  await action(page, "Stop task").click();
  await expect(action(page, "Keep running")).toBeFocused();
  await action(page, "Keep running").click();
  expect(calls.filter(([, p]) => p.action === "stop")).toHaveLength(0);
  await action(page, "Stop task").click();
  await action(page, "Stop task").click();
  await expect(row.nth(1)).toContainText("Stopping");
  expect(calls.filter(([, p]) => p.action === "stop")).toEqual([
    [
      "plugin.hermes-orchestrator.activity",
      { action: "stop", job_id: "first", index: 1, session_id: id },
    ],
  ]);
  await row.last().click();
  await expect(panel).toContainText("Waiting for a slot");
  await expect(action(page, "View activity")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(row.last()).toBeFocused();
  expect(errors).toEqual([]);
});

test("use only verified native session rows and discard stale transcript pages", async ({
  page,
}) => {
  const job = batch();
  job.executor = "astra";
  const ids = { subagent_id: "child", child_session_id: "stored" };
  Object.assign(job.items[1], ids);
  Object.assign(job.items[2], { ...ids, subagent_id: "other" });
  let reset = false;
  const { errors, calls } = await mount(page, [job], (method, p) => {
    if (p.action === "detail") return { goal: "Inspect project", ...ids };
    if (method === "session.transcript") {
      expect(p.session_id).toBe(id);
      expect(p.subagent_id).toBe("child");
      const row = {
        row_kind: "message",
        role: "tool",
        name: "read_file",
        text: "private file contents",
      };
      if (!p.cursor)
        return {
          ...ids,
          available: true,
          running: true,
          reset: true,
          next_cursor: "one",
          rows: [
            row,
            {
              row_kind: "reasoning",
              role: "assistant",
              text: "internal reasoning",
            },
          ],
        };
      reset = true;
      return {
        ...ids,
        available: true,
        running: false,
        reset: true,
        next_cursor: "two",
        rows: [{ ...row, name: "search_files" }],
      };
    }
  });
  await bar(page).click();
  const row = page.locator(".ho-task");
  await row.nth(1).click();
  await expect(action(page, "View session")).toBeVisible();
  expect(calls.filter(([m]) => m === "session.transcript")).toHaveLength(0);
  await action(page, "View session").click();
  const panel = page.locator(".ho-detail");
  await expect(panel).toContainText("read_file");
  await expect(panel).not.toContainText(/private file|internal reasoning/);
  await expect(panel).toContainText("search_files", { timeout: 8000 });
  expect(reset).toBe(true);
  await expect(panel).not.toContainText("read_file");
  await row.nth(2).click();
  await expect(page.locator(".ho-detail")).toContainText("Running");
  await expect(action(page, "View session")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("recover multiple batches without exposing stale details after a failed refresh", async ({
  page,
}) => {
  const job = batch(),
    older = {
      ...batch(),
      job_id: "older",
      state: "complete",
      items: [task(0, "completed", "Earlier review")],
      total: 1,
      completed: 1,
    };
  let offline = false;
  const { errors } = await mount(page, [job, older], (name, p) => {
    if (name.endsWith(".activity") && offline)
      throw Error("gateway disconnected");
    if (p.action === "detail")
      return { goal: "Earlier review", output: "Earlier answer" };
  });
  await bar(page).click();
  await expect(page.locator(".ho-batch")).toHaveCount(2);
  await page
    .getByRole("button", { name: /Earlier review/ })
    .first()
    .click();
  await page.locator(".ho-task").last().click();
  await expect(page.locator(".ho-detail")).toContainText("Earlier answer");
  offline = true;
  await expect(bar(page)).toContainText("Activity unavailable", {
    timeout: 8500,
  });
  await expect(page.locator(".ho-detail")).toHaveCount(0);
  offline = false;
  await action(page, "Refresh activity").click();
  await expect(bar(page)).toContainText("2 running");
  await expect(page.locator(".ho-detail")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("do not attribute a leftover worker to another turn", async ({ page }) => {
  const job = batch();
  const { errors } = await mount(page, [job]);
  await expect(bar(page)).toContainText("2 running");
  // The first turn was already over when this tile observed a still-running worker.
  await busy(page, true);
  job.state = "complete";
  job.completed = job.total;
  job.items.forEach((t) => (t.state = "completed"));
  await expect(bar(page)).toContainText("Previous orchestration 4/4", {
    timeout: 7500,
  });
  await expect(bar(page)).not.toContainText("Leader working");
  expect(errors).toEqual([]);
});
test("verify the admission before attributing the batch to a busy leader", async ({
  page,
}) => {
  const job = batch();
  const jobs = [];
  const { calls } = await mount(page, jobs, (method) =>
    method === "session.resume"
      ? { pending: [{ admission_id: "other", status: "started" }] }
      : null,
  );
  await busy(page, true);
  jobs.push(job);
  await expect(bar(page)).toContainText("2 running", { timeout: 8000 });
  job.state = "complete";
  job.completed = 4;
  job.items.forEach((t) => (t.state = "completed"));
  await expect(bar(page)).toContainText("Previous orchestration 4/4", {
    timeout: 8500,
  });
  expect(
    calls.some(([name, p]) => name === "session.resume" && p.session_id === id),
  ).toBeTruthy();
  await expect(bar(page)).not.toContainText("Leader working");
});

test("retry the first failed activity request while idle", async ({ page }) => {
  let offline = true;
  const { calls } = await mount(page, [], (method, p) => {
    if (method.endsWith(".activity") && offline) throw Error("offline");
  });
  const retry = action(page, "Refresh activity");
  await expect(retry).toBeVisible();
  offline = false;
  await retry.click();
  await expect(retry).toHaveCount(0);
  expect(calls.filter(([m]) => m.endsWith(".activity")).length).toBeGreaterThan(
    1,
  );
  await expect(page.locator(".ho-jobs")).toHaveCount(0);
});

test("verify late child identity without reopening a running task", async ({
  page,
}) => {
  const job = batch();
  job.executor = "astra";
  let ids = {};
  const { calls } = await mount(page, [job], (method, p) => {
    if (p.action === "detail") return { goal: "Inspect", ...ids };
  });
  await bar(page).click();
  await page.locator(".ho-task").nth(1).click();
  await expect
    .poll(() => calls.filter(([, p]) => p.action === "detail").length)
    .toBe(1);
  await expect(action(page, "View session")).toHaveCount(0);
  ids = { subagent_id: "child", child_session_id: "stored" };
  Object.assign(job.items[1], ids);
  await expect(action(page, "View session")).toBeVisible({ timeout: 8000 });
  expect(calls.filter(([m]) => m === "session.transcript")).toHaveLength(0);
});
const modern = { summary_version: 1 };
function snapshot(job, overrides = {}) {
  const count = (state) => job.items.filter((t) => t.state === state).length;
  job.summary = {
    counts: Object.fromEntries(
      ["completed", "warning", "failed", "cancelled", "interrupted"].map(
        (s) => [s, count(s)],
      ),
    ),
    route: {
      lead: job.lead,
      executor: job.executor,
      effort: job.effort,
      lead_effort: job.lead_effort,
    },
    running: count("running"),
    stopping: count("stopping"),
    queued: count("queued"),
    total: job.total,
    elapsed_ms: job.elapsed_ms,
    limit: job.limit,
    queued_initial: 3,
    peak: 2,
    stop_requested: false,
    ...overrides,
  };
  return job;
}
function mixed() {
  const job = batch();
  job.state = "complete";
  job.total = job.completed = 5;
  job.items = [
    "completed",
    "warning",
    "failed",
    "cancelled",
    "interrupted",
  ].map((state, i) => task(i, state, `Review ${i + 1}`));
  return snapshot(job, { elapsed_ms: 321000 });
}

test("Multiple keeps provider and effort attached to each answer", async ({
  page,
}) => {
  const job = batch();
  job.executor = "Multiple";
  delete job.effort;
  job.items = ["subscription", "anthropic", "antigravity"].map(
    (provider, i) => ({
      ...task(i, "completed", i === 2 ? "Gemini 4 Neon" : "Claude Opus 5.6"),
      route: {
        provider,
        executor: i === 2 ? "neon" : "opus",
        model: i === 2 ? "gemini-4-neon" : "claude-opus-5-6",
        effort: i ? "medium" : "high",
      },
    }),
  );
  job.total = job.completed = job.items.length;
  job.state = "complete";
  const { errors } = await mount(
    page,
    [snapshot(job)],
    (_, p) => {
      if (p.action === "detail")
        return { output: `Answer ${p.index}`, events: [] };
    },
    modern,
  );
  await press(bar(page));
  const rows = page.locator(".ho-task");
  await expect(rows.first()).toContainText("subscription · High");
  await expect(rows.nth(1)).toContainText("anthropic · Medium");
  await press(rows.nth(1));
  const detail = page.locator(".ho-detail");
  await expect(detail).toContainText("Answer 1");
  await expect(detail).toContainText("claude-opus-5-6 · anthropic · Medium");
  await press(rows.last());
  await expect(detail).toContainText("Answer 2");
  await expect(detail).toContainText("gemini-4-neon · antigravity · Medium");
  await expect(detail).not.toContainText("Answer 1");
  await press(action(page, "View activity"));
  await expect(detail).toContainText("Antigravity CLI · Activity");
  expect(errors).toEqual([]);
});

test("Multiple distinguishes full model IDs behind identical truncated titles", async ({
  page,
}) => {
  const job = batch();
  job.executor = "Multiple";
  delete job.effort;
  const title = "research-".padEnd(96, "x");
  job.items = ["alpha", "beta"].map((suffix, i) => {
    const model = `${title}-${suffix}`;
    return {
      ...task(i, "completed", title),
      route: {
        provider: "custom:studio",
        executor: `custom:studio/${model}`,
        model,
        effort: "high",
      },
    };
  });
  job.total = job.completed = job.items.length;
  job.state = "complete";
  const { errors } = await mount(
    page,
    [snapshot(job, { queued_initial: 0 })],
    (_, p) => {
      if (p.action === "detail") return { output: `Answer ${p.index}` };
    },
    modern,
  );
  await press(bar(page));
  for (const { index, route } of job.items) {
    const row = page.locator(".ho-task").nth(index);
    const identity = `${route.model} · custom:studio · High`;
    await expect(row).toHaveAccessibleName(`${identity} · Completed`);
    await expect(row.getByTitle(identity, { exact: true })).toBeVisible();
    await press(row);
    const detail = page.locator(".ho-detail");
    await expect(detail).toContainText(`Answer ${index}`);
    const label = detail.getByText(identity, { exact: true });
    await expect(label).toBeVisible();
    expect(await label.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
      true,
    );
  }
  await capture(page, "full-model");
  expect(errors).toEqual([]);
});

test("show measured outcomes and initial queue without counting warnings as successes", async ({
  page,
}) => {
  const { calls, errors } = await mount(page, [mixed()], undefined, modern);
  const header = bar(page);
  await expect(header).toContainText("Previous orchestration 5/5");
  await expect(header).toContainText(
    "1 failed · 1 warning · 1 cancelled · 1 interrupted",
  );
  await expect(header).not.toContainText(/succeeded|Reused/);
  await expect(header.locator("time")).toHaveText("5m 21s");
  await header.press("Enter");
  await expect(header).toContainText("1 succeeded");
  await expect(page.locator(".ho-meta")).toContainText(
    "Peak 2 of 2 · 3 initially queued",
  );
  await expect(page.locator(".ho-meta")).toContainText("GPT-6.3 Astra · High");
  expect(
    calls
      .filter(([m]) => m.endsWith(".activity"))
      .every(([, p]) => p.history === true),
  ).toBe(true);
  expect(errors).toEqual([]);
});
const press = (el) =>
  test.info().project.name === "mobile" ? el.tap() : el.click();
test("filter issues by original task index and read usable output alongside a warning", async ({
  page,
}) => {
  const { calls, errors } = await mount(
    page,
    [mixed()],
    (_, p) => {
      if (p.action === "detail")
        return p.index === 1
          ? {
              goal: "Review permissions",
              output: "Required files verified.",
              error: "Optional file missing.",
            }
          : {
              goal: "Check file access",
              error: "Review not verified.",
              output: "PRIVATE_CANDIDATE",
              code: "review_required",
            };
    },
    modern,
  );
  await press(bar(page));
  const filter = action(page, "Needs attention (2)");
  await expect(filter).toHaveAttribute("aria-pressed", "false");
  await press(filter);
  const all = action(page, "Show all tasks"),
    rows = page.locator(".ho-task"),
    detail = page.locator(".ho-detail");
  await expect(all).toHaveAttribute("aria-pressed", "true");
  await expect(rows).toHaveCount(2);
  await press(rows.first());
  await expect(detail).toContainText("Optional file missing.");
  await expect(detail).toContainText("Required files verified.");
  await press(rows.last());
  await expect(detail).toContainText("Review not verified.");
  await expect(detail).not.toContainText("PRIVATE_CANDIDATE");
  await press(action(page, "View activity"));
  await expect(detail).toContainText("Review not verified.");
  await expect(detail).not.toContainText("PRIVATE_CANDIDATE");
  expect(calls.filter(([, p]) => p.action).map(([, p]) => p.index)).toEqual([
    1, 2,
  ]);
  await page.keyboard.press("Escape");
  await expect(rows.last()).toBeFocused();
  await press(all);
  await expect(rows).toHaveCount(5);
  await page.keyboard.press("Escape");
  await expect(bar(page)).toHaveAttribute("aria-expanded", "false");
  await expect(bar(page)).toBeFocused();
  expect(errors).toEqual([]);
});
function savedJob() {
  return {
    job_id: "saved",
    state: "complete",
    availability: "summary_only",
    items: [],
    ended_at: 1798035600,
    summary: mixed().summary,
  };
}
test("present saved metrics and receipt states without inventing details or resubmitting", async ({
  page,
}) => {
  const jobs = [savedJob()];
  const { calls, errors } = await mount(page, jobs, undefined, modern);
  const header = bar(page),
    panel = page.locator(".ho-runs");
  await expect(header).toContainText("Summary only");
  await expect(header).toContainText("Previous orchestration 5/5");
  await expect(header).toContainText("1 failed · 1 warning");
  await press(header);
  await expect(panel).toContainText("Dec");
  await expect(panel).toContainText(
    "Task details and outputs are unavailable.",
  );
  await expect(panel).toContainText("Peak 2 of 2 · 3 initially queued");
  await expect(panel.getByRole("button")).toHaveCount(0);
  await capture(page, "saved");
  for (const [availability, title, explanation] of [
    ["receipt", "Receipt only", "Batch finished · Results unavailable"],
    ["uncertain", "Outcome unknown", "Completion not confirmed"],
  ]) {
    jobs[0] = {
      job_id: availability,
      availability,
      state: availability === "receipt" ? "complete" : "unknown",
      items: [],
    };
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(header).toContainText(title, { timeout: 15000 });
    await expect(header).not.toContainText(/0\/0|succeeded|0s|Reused/);
    await press(header);
    await expect(panel).toContainText(explanation);
    await expect(panel).toContainText("No tasks were resubmitted.");
    await expect(panel.getByRole("button")).toHaveCount(0);
  }
  expect(calls.filter(([, p]) => p.action)).toEqual([]);
  expect(errors).toEqual([]);
});
test("keep mixed history scoped and mark reuse only for an explicit previous result", async ({
  page,
}) => {
  const current = { ...mixed(), reused_age_ms: 720000 };
  const older = { ...mixed(), job_id: "previous", save_failed: true };
  const { errors } = await mount(
    page,
    [
      current,
      older,
      savedJob(),
      { job_id: "lost", availability: "uncertain", items: [] },
    ],
    undefined,
    modern,
  );
  await expect(bar(page)).toContainText("Reused · 12m ago");
  await press(bar(page));
  const groups = page.locator(".ho-batch");
  await expect(groups).toHaveCount(4);
  await expect(groups.nth(2)).toContainText("Summary only");
  await expect(groups.last()).toContainText("Outcome unknown");
  await expect(groups.last()).not.toContainText(/0\/0|undefined|NaN|0s/);
  await press(groups.first().getByRole("button"));
  await expect(groups.first()).toContainText(
    "Previous result reused. No new tasks were started.",
  );
  await press(groups.nth(1).getByRole("button"));
  await expect(groups.nth(1)).not.toContainText(/reused/i);
  await expect(groups.nth(1)).toContainText("Summary not saved");
  await expect(groups.nth(1)).toContainText("1 succeeded");
  await expect(groups.nth(1)).toContainText("5m 21s");
  expect(errors).toEqual([]);
});
test("scope cancellation to one live batch; a request is not a terminal outcome", async ({
  page,
}) => {
  const job = snapshot(batch()),
    sibling = snapshot(
      { ...batch(), job_id: "second" },
      { peak: 1, elapsed_ms: 5000, queued_initial: 2 },
    );
  let attempt = 0;
  const { calls, errors } = await mount(
    page,
    [job, sibling],
    (_, p) => {
      if (p.action === "detail")
        return { goal: "Check routing", output: "Routes checked." };
      if (p.action !== "cancel") return;
      if (!attempt++) return { error: "PRIVATE_SDK_ERROR" };
      job.state = "stopping";
      for (const t of job.items.slice(1))
        Object.assign(t, {
          state: t.state === "queued" ? "cancelled" : "stopping",
          stop_requested: true,
        });
      snapshot(job, { stop_requested: true });
      return { job_id: job.job_id, state: "stopping" };
    },
    modern,
  );
  await press(bar(page));
  const [first, second] = ["first", "second"].map((key) =>
    page.locator(".ho-batch").filter({ hasText: `· ${key}` }),
  );
  const cancel = first.getByRole("button", {
    name: "Cancel batch",
    exact: true,
  });
  await expect(cancel).toBeVisible();
  await expect(second).toContainText("Peak 1 of 2 · 2 initially queued");
  await press(cancel);
  const keep = action(page, "Keep running");
  await expect(keep).toBeFocused();
  await expect(first).toContainText(
    "Queued tasks won’t start. Changes won’t be undone.",
  );
  await expect(second).not.toContainText("Keep running");
  await capture(page, "cancel");
  await page.keyboard.press("Escape");
  await expect(cancel).toBeFocused();
  await press(cancel);
  await press(keep);
  expect(attempt).toBe(0);
  await press(cancel);
  await press(cancel);
  await expect(first.getByRole("alert")).toContainText(
    "Stop request failed. No stop was confirmed.",
  );
  await expect(first).not.toContainText(/PRIVATE|Stopping|Cancelled/);
  await press(cancel);
  await press(cancel);
  await expect(first).toContainText("2 stopping");
  await expect(first).toContainText("1 cancelled");
  await expect(cancel).toHaveCount(0);
  await expect(second).toContainText("2 running · 1 queued");
  expect(
    calls.filter(([, p]) => p.action === "cancel").map(([, p]) => p),
  ).toEqual(
    Array(2).fill({ session_id: id, action: "cancel", job_id: "first" }),
  );
  job.state = "cancelled";
  job.completed = 4;
  job.items[1].state = "completed";
  job.items[2].state = "cancelled";
  snapshot(job, { stop_requested: true, elapsed_ms: 35000 });
  await expect(first).toContainText(
    "Some tasks finished before they could stop.",
    { timeout: 8000 },
  );
  await expect(first).toContainText("1 succeeded");
  await expect(first).toContainText("2 cancelled");
  await expect(first).toContainText("35s");
  await press(first.locator(".ho-task").nth(1));
  await expect(first.locator(".ho-detail")).toContainText(
    "Succeeded after the stop request.",
  );
  await expect(first.locator(".ho-detail")).toContainText("Routes checked.");
  expect(errors).toEqual([]);
});
const invalidate = (page) =>
  page.evaluate(
    (session_id) =>
      window.orchEvent({
        type: "plugin.hermes-orchestrator.changed",
        session_id,
        payload: {},
      }),
    id,
  );
test("turning off or hiding the trigger preserves live supervision and queued task stops", async ({
  page,
}) => {
  const settings = { ...modern, enabled: false, version: 1 };
  const job = snapshot(batch());
  const { errors, calls } = await mount(
    page,
    [job, savedJob()],
    (_, p) => {
      if (p.action === "detail") return { goal: "Review exports" };
      if (p.action === "stop") {
        Object.assign(job.items[p.index], {
          state: "cancelled",
          stop_requested: true,
          elapsed_ms: 0,
        });
        snapshot(job, { stop_requested: true });
        return { state: "cancelled", index: p.index, job_id: job.job_id };
      }
    },
    settings,
  );
  await expect(bar(page)).toContainText("2 running · 1 queued");
  await press(bar(page));
  await expect(page.locator(".ho-meta").first()).toContainText(
    "Orchestrator is off. This batch and its queue will continue.",
  );
  await press(page.locator(".ho-task").last());
  const stop = action(page, "Stop task");
  await press(stop);
  await expect(action(page, "Keep running")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(stop).toBeFocused();
  Object.assign(settings, { hidden: true, version: 2 });
  await invalidate(page);
  await expect(page.locator(".ho-trigger")).toHaveCount(0);
  await expect(page.locator(".ho-detail")).toContainText("Waiting for a slot");
  await press(stop);
  await press(stop);
  await expect(page.locator(".ho-detail")).toContainText("Cancelled");
  // Zero milliseconds on a cancellation is not proof that a worker ran.
  await expect(page.locator(".ho-task").last()).not.toContainText("0s");
  await expect(bar(page)).toContainText("2 running");
  expect(
    calls.filter(([, p]) => p.action === "stop").map(([, p]) => p),
  ).toEqual([{ action: "stop", session_id: id, job_id: "first", index: 3 }]);
  job.items.slice(1, 3).forEach((t) => (t.state = "completed"));
  job.state = "complete";
  snapshot(job, { stop_requested: true });
  await expect(bar(page)).toHaveCount(0, { timeout: 8000 });
  await expect(page.locator(".ho-root[data-docked=true]")).toHaveCount(0);
  expect(errors).toEqual([]);
});
const retention = "plugin.hermes-orchestrator.retention";
const saving = (page) =>
  page.getByRole("switch", { name: "Save execution summaries" });
const changeChat = (page, sid) => page.evaluate((s) => window.orchChat(s), sid);
test("personal retention is refreshed on reopen and follows the owner without exposing a different chat", async ({
  page,
}) => {
  let save = false;
  const { errors, calls } = await mount(
    page,
    [savedJob()],
    (m, p) => {
      if (m === retention) {
        if ("save" in p) save = p.save;
        return { save, has_saved: true };
      }
    },
    { ...modern, enabled: false },
  );
  const trigger = page.locator(".ho-trigger"),
    panel = page.getByRole("dialog", { name: "Orchestrator" });
  await expect(trigger).toHaveAccessibleName("Orchestrator settings");
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
  await press(trigger);
  await expect(trigger).toHaveAttribute("aria-expanded", "true");
  await expect(panel).toContainText(
    "Personal settings · All chats in this profile",
  );
  await expect(panel).toContainText(
    "Keep new summaries for 30 days. Each stays in its original chat. No prompts, outputs or transcripts.",
  );
  await expect(saving(page)).not.toBeChecked();
  await press(saving(page));
  await expect(saving(page)).toBeChecked();
  await expect(panel).toContainText("Saving is on for future batches.");
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  await changeChat(page, "another");
  await expect(bar(page)).toHaveCount(0);
  await press(trigger);
  await expect(saving(page)).toBeChecked();
  await press(saving(page));
  await expect(panel).toContainText(
    "Saving is off. Existing summaries stay until they expire.",
  );
  await press(action(page, "Close"));
  await expect(trigger).toBeFocused();
  save = true;
  await press(trigger);
  await expect(saving(page)).toBeChecked();
  expect(calls.filter(([m]) => m === retention).map(([, p]) => p)).toEqual([
    { session_id: id },
    { session_id: id, save: true },
    { session_id: "another" },
    { session_id: "another", save: false },
    { session_id: "another" },
  ]);
  expect(calls.some(([m, p]) => p.changes || m === "session.model")).toBe(
    false,
  );
  expect(errors).toEqual([]);
});
test("confirm clearing independently of saving and refresh saved rows only on success", async ({
  page,
}) => {
  const jobs = [savedJob()];
  let attempts = 0;
  const { calls, errors } = await mount(
    page,
    jobs,
    (m, p) => {
      if (m !== retention) return;
      if (p.clear) {
        if (!attempts++) return { error: "PRIVATE_SDK_ERROR" };
        jobs[0] = {
          job_id: "saved",
          availability: "receipt",
          items: [],
          state: "complete",
        };
      }
      return { save: true, has_saved: !p.clear };
    },
    modern,
  );
  await expect(bar(page)).toContainText("Summary only");
  const trigger = page.locator(".ho-trigger"),
    ask = action(page, "Clear saved summaries…"),
    keep = action(page, "Keep"),
    confirm = action(page, "Clear summaries");
  await expect(trigger).toHaveAccessibleName(/Orchestrator settings/);
  await press(trigger);
  await expect(ask).toBeVisible();
  await press(ask);
  await expect(keep).toBeFocused();
  await expect(page.getByRole("dialog")).toContainText(
    "Clear saved summaries for all chats?",
  );
  await expect(page.getByRole("dialog")).toContainText(
    "Chat history and duplicate protection stay intact. This can’t be undone.",
  );
  await page.keyboard.press("Escape");
  await expect(ask).toBeFocused();
  await press(ask);
  await press(keep);
  await expect(ask).toBeFocused();
  expect(attempts).toBe(0);
  await press(ask);
  await press(confirm);
  await expect(page.getByRole("dialog")).toContainText("Change not confirmed");
  await expect(page.getByRole("dialog")).not.toContainText(
    /PRIVATE|summaries cleared/,
  );
  await expect(bar(page)).toContainText("Summary only");
  await press(ask);
  await press(confirm);
  await expect(page.getByRole("dialog")).toContainText(
    "Saved summaries cleared.",
  );
  await expect(ask).toHaveCount(0);
  await expect(saving(page)).toBeChecked();
  await expect(saving(page)).toBeFocused();
  await expect(bar(page)).toContainText("Receipt only");
  expect(calls.filter(([m]) => m === retention).map(([, p]) => p)).toEqual([
    { session_id: id },
    { session_id: id, clear: true },
    { session_id: id, clear: true },
  ]);
  expect(errors).toEqual([]);
});
test("do not leak a stale session's pending preference, detail or stop confirmation into the next composer", async ({
  page,
}) => {
  let complete, release;
  const { calls, errors } = await mount(
    page,
    [snapshot(batch())],
    (m, p) => {
      if (m === retention) {
        if (p.session_id === id)
          return new Promise((resolve) => {
            complete = resolve;
          });
        return { save: false, has_saved: false };
      }
      if (p.action === "detail")
        return new Promise((resolve) => {
          release = resolve;
        });
    },
    modern,
  );
  const trigger = page.locator(".ho-trigger");
  await press(bar(page));
  await press(page.locator(".ho-task").nth(1));
  await expect.poll(() => typeof release).toBe("function");
  await press(action(page, "Stop task"));
  await expect(action(page, "Keep running")).toBeFocused();
  await press(trigger);
  await expect.poll(() => typeof complete).toBe("function");
  await changeChat(page, "another");
  await expect(bar(page)).toHaveCount(0);
  await press(trigger);
  await expect(saving(page)).toBeVisible();
  complete({ save: true, has_saved: true });
  release({ goal: "PRIVATE_OLD_SESSION", output: "PRIVATE_OLD_SESSION" });
  await page.evaluate(
    () =>
      new Promise((done) =>
        requestAnimationFrame(() => requestAnimationFrame(done)),
      ),
  );
  await expect(saving(page)).not.toBeChecked();
  await expect(page.locator(".ho-root")).not.toContainText(
    /PRIVATE|Keep running|Clear saved summaries/,
  );
  expect(
    calls.filter(([, p]) => p.action === "stop" || p.action === "cancel"),
  ).toEqual([]);
  expect(errors).toEqual([]);
});
test("a routing write without capability metadata does not remove supervision or personal settings", async ({
  page,
}) => {
  const job = snapshot(batch());
  const { calls, errors } = await mount(
    page,
    [job],
    (m, p) => {
      if (m === retention) return { save: false, has_saved: false };
      if (p.changes)
        return {
          version: 2,
          enabled: false,
          lead: "astra",
          lead_effort: "high",
          effort: "high",
          executor: "neon",
          hermes_children: 10,
        };
    },
    modern,
  );
  const trigger = page.locator(".ho-trigger");
  await press(bar(page));
  await press(trigger);
  await expect(saving(page)).toBeVisible();
  await press(page.getByRole("switch", { name: "Enable for this chat" }));
  await expect(trigger).toHaveAttribute("aria-pressed", "false");
  await expect(saving(page)).toBeVisible();
  await expect(bar(page)).toHaveAttribute("aria-expanded", "true");
  await press(action(page, "Close"));
  await expect(action(page, "Cancel batch")).toBeVisible();
  expect(calls.filter(([, p]) => p.action)).toEqual([]);
  expect(errors).toEqual([]);
});

const mode = (page, name) =>
  page
    .getByRole("radiogroup", { name: "Taskbar" })
    .getByRole("radio", { name, exact: true });

test("Taskbar visibility preserves live supervision and hides only the requested states", async ({
  page,
}) => {
  const jobs = [],
    job = batch();
  const { calls, errors } = await mount(page, jobs);
  const trigger = page.locator(".ho-trigger");
  await busy(page, true);
  jobs.push(job);
  await expect(bar(page)).toContainText("2 running · 1 queued", {
    timeout: 8000,
  });
  await press(trigger);
  await expect(mode(page, "All")).toBeChecked();
  await press(mode(page, "Hidden"));
  await expect(page.locator(".ho-jobs")).toHaveCount(0);
  await expect(trigger).toHaveAttribute("aria-pressed", "true");
  job.completed = 4;
  job.state = "complete";
  job.items.slice(1).forEach((item) => (item.state = "completed"));
  await expect
    .poll(() => calls.some(([m]) => m === "session.resume"), { timeout: 8000 })
    .toBe(true);
  await expect(bar(page)).toHaveCount(0);
  await press(mode(page, "Active only"));
  await expect(bar(page)).toContainText("Leader working");
  await busy(page, false);
  await expect(bar(page)).toHaveCount(0);
  await press(mode(page, "All"));
  await expect(bar(page)).toContainText("Previous orchestration 4/4");
  await expect(bar(page)).toContainText("1 warning");
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  expect(
    calls.filter(([m, p]) => m === "session.model" || p.changes || p.action),
  ).toEqual([]);
  expect(errors).toEqual([]);
});

test("Taskbar syncs across chats, windows and reloads independently of Bird", async ({
  page,
  context,
}) => {
  const other = await context.newPage();
  const { errors } = await mount(page, [batch()]);
  const peer = await mount(other, [batch()]);
  await expect(bar(other)).toContainText("2 running");
  await page.bringToFront();
  const trigger = page.locator(".ho-trigger");
  await press(trigger);
  await press(page.getByRole("switch", { name: "Bird" }));
  await mode(page, "All").press("ArrowRight");
  await expect(mode(page, "Active only")).toBeChecked();
  await expect(bar(page)).toContainText("2 running");
  await press(mode(page, "Hidden"));
  await expect(bar(other)).toHaveCount(0);
  await page.keyboard.press("Escape");
  await changeChat(page, "another");
  await expect(bar(page)).toHaveCount(0);
  await press(trigger);
  await expect(mode(page, "Hidden")).toBeChecked();
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(trigger).toBeVisible({ timeout: 15000 });
  await press(trigger);
  await expect(mode(page, "Hidden")).toBeChecked();
  await expect(page.getByRole("switch", { name: "Bird" })).toBeChecked();
  await press(mode(page, "Active only"));
  await expect(bar(other)).toContainText("2 running");
  await expect(bar(page)).toContainText("2 running");
  expect([...errors, ...peer.errors]).toEqual([]);
});

test("Taskbar offers refresh on an unknown state in Active only but not Hidden", async ({
  page,
}) => {
  let offline = true;
  const { calls, errors } = await mount(page, [batch()], (method) => {
    if (method.endsWith(".activity") && offline) throw Error("offline");
  });
  const retry = action(page, "Refresh activity");
  await expect(retry).toBeVisible();
  await press(page.locator(".ho-trigger"));
  await press(mode(page, "Hidden"));
  await expect(page.locator(".ho-jobs")).toHaveCount(0);
  await press(mode(page, "Active only"));
  await page.keyboard.press("Escape");
  await expect(retry).toBeVisible();
  offline = false;
  await press(retry);
  await expect(bar(page)).toContainText("2 running · 1 queued");
  expect(calls.filter(([, p]) => p.action || p.changes)).toEqual([]);
  expect(errors).toEqual([]);
});

test("Taskbar keeps the bar visible when storage is invalid or a save fails", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const key = "hermes.plugin.hermes-orchestrator.taskbar";
    localStorage.setItem(key, JSON.stringify("invalid"));
    const set = Storage.prototype.setItem;
    Storage.prototype.setItem = function (k, value) {
      if (k === key)
        throw new DOMException("Storage full", "QuotaExceededError");
      return set.call(this, k, value);
    };
  });
  const { errors } = await mount(page, [batch()]);
  await press(page.locator(".ho-trigger"));
  await expect(mode(page, "All")).toBeChecked();
  await press(mode(page, "Hidden"));
  await expect(page.getByRole("alert")).toContainText("Could not save Taskbar");
  await expect(mode(page, "All")).toBeChecked();
  await expect(bar(page)).toContainText("2 running");
  expect(errors).toEqual([]);
});

test("Bird changes only the Desktop icon across chats and reloads", async ({
  page,
}) => {
  const settings = { enabled: false };
  const { calls, errors } = await mount(page, [], undefined, settings);
  const trigger = page.locator(".ho-trigger");
  const path = trigger.locator("svg path");
  const original = await path.getAttribute("d");
  const bird = page.getByRole("switch", { name: "Bird", exact: true });
  await press(trigger);
  await expect(bird).not.toBeChecked();
  await press(bird);
  await expect(bird).toBeChecked();
  const fold = await bird.locator("svg path").getAttribute("d");
  expect(fold).not.toBe(original);
  await expect(path).toHaveAttribute("d", fold);
  await expect(trigger).toHaveAttribute("aria-pressed", "false");
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();

  Object.assign(settings, { enabled: true, floating: true, text: true });
  await changeChat(page, "another");
  await expect(trigger).toHaveText("Astra High → Neon High");
  await expect(path).toHaveAttribute("d", fold);
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(path).toHaveAttribute("d", fold, { timeout: 15000 });
  await press(trigger);
  await bird.press("Space");
  await expect(bird).not.toBeChecked();
  await expect(path).toHaveAttribute("d", original);
  expect(calls.filter(([m, p]) => m === "session.model" || p.changes)).toEqual(
    [],
  );
  expect(errors).toEqual([]);
});

test("Bird reports a blocked save without changing the icon", async ({
  page,
}) => {
  const { errors } = await mount(page, []);
  const trigger = page.locator(".ho-trigger");
  const path = trigger.locator("svg path");
  const original = await path.getAttribute("d");
  await press(trigger);
  await page.evaluate(() => {
    const set = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (key === "hermes.plugin.hermes-orchestrator.bird")
        throw new DOMException("Storage full", "QuotaExceededError");
      return set.call(this, key, value);
    };
  });
  const bird = page.getByRole("switch", { name: "Bird" });
  await press(bird);
  await expect(page.getByRole("alert")).toContainText("Could not save Bird");
  await expect(bird).not.toBeChecked();
  await expect(path).toHaveAttribute("d", original);
  expect(errors).toEqual([]);
});

test("old settings never receive history, retention or batch cancellation requests", async ({
  page,
}) => {
  const { calls, errors } = await mount(page, [batch()]);
  await press(bar(page));
  await expect(page.locator(".ho-meta")).toContainText("Limit 2");
  await expect(page.locator(".ho-meta")).not.toContainText(
    /Peak|initially queued/,
  );
  await expect(action(page, "Cancel batch")).toHaveCount(0);
  await press(page.locator(".ho-trigger"));
  await expect(action(page, "Leader model")).toBeEnabled();
  await expect(saving(page)).toHaveCount(0);
  expect(calls.filter(([m]) => m === retention)).toEqual([]);
  for (const [, params] of calls.filter(([m]) => m.endsWith(".activity"))) {
    expect(params).toEqual({ session_id: id });
  }
  expect(errors).toEqual([]);
});

test("keep an open task when another batch arrives and preserve measured 12-task concurrency", async ({
  page,
}) => {
  const job = batch();
  Object.assign(job, {
    total: 12,
    completed: 0,
    limit: 10,
    items: Array.from({ length: 12 }, (_, i) =>
      task(i, i < 10 ? "running" : "queued", `Check ${i + 1}`),
    ),
  });
  const jobs = [snapshot(job, { peak: 10, queued_initial: 2 })];
  const { errors } = await mount(
    page,
    jobs,
    (_, p) =>
      p.action === "detail"
        ? { goal: "Check report", prompt: "Inspect report, read-only." }
        : null,
    modern,
  );
  await expect(bar(page)).toContainText("10 running · 2 queued");
  await press(bar(page));
  await expect(page.locator(".ho-meta")).toContainText(
    "Peak 10 of 10 · 2 initially queued",
  );
  await press(page.locator(".ho-task").first());
  await press(action(page, "Prompt"));
  await press(action(page, "Show full prompt"));
  jobs.unshift(snapshot({ ...batch(), job_id: "second" }));
  await expect(page.locator(".ho-batch")).toHaveCount(2, { timeout: 8000 });
  await expect(
    page
      .locator(".ho-batch")
      .filter({ hasText: "Peak 10" })
      .locator(".ho-detail"),
  ).toContainText("Inspect report, read-only.");
  await expect(
    page
      .locator(".ho-batch")
      .filter({ hasText: "Peak 2" })
      .locator(".ho-detail"),
  ).toHaveCount(0);
  expect(errors).toEqual([]);
});
test("touch and desktop keep the modern panel and composer controls usable with retention unavailable", async ({
  page,
}) => {
  const job = batch();
  job.items[0].state = "completed";
  let unavailable = false;
  const { calls, errors } = await mount(
    page,
    [snapshot(job, { queued_initial: 2 })],
    (m, p) => {
      if (m === retention) {
        if (unavailable) throw Error("PRIVATE_RPC_ERROR");
        return { save: false, has_saved: false };
      }
      if (p.action === "detail")
        return {
          goal: "Check model routing",
          events: [{ elapsed_ms: 2100, stage: "File read" }],
        };
    },
    modern,
  );
  await press(bar(page));
  const list = page.locator(".ho-jobs"),
    rows = list.locator(".ho-task");
  await expect(rows).toHaveCount(4);
  await expect(list).toContainText("Peak 2 of 2 · 2 initially queued");
  await capture(page, "current");
  await press(rows.nth(1));
  await press(action(page, "View activity"));
  await expect(list).toContainText("File read");
  await capture(page, "current-detail");
  await press(bar(page));
  await changeChat(page, "another");
  await expect(bar(page)).toHaveCount(0);
  const trigger = page.locator(".ho-trigger"),
    panel = page.locator(".ho-panel:visible");
  await press(trigger);
  await expect(saving(page)).toBeVisible();
  await expect(action(page, "Leader model")).toHaveText("gpt-6.3-astra");
  await expect(action(page, "Clear saved summaries…")).toHaveCount(0);
  await expect(panel).toBeInViewport({ ratio: 1 });
  if (process.env.HO_CAPTURE) {
    await page.mouse.move(0, 0);
    await page.evaluate(async () => {
      await document.fonts.ready;
      document.activeElement?.blur();
    });
    await panel.screenshot({
      path: require("node:path").join(
        process.env.HO_CAPTURE,
        `${test.info().project.name}-personal.png`,
      ),
    });
  }
  if (test.info().project.name === "mobile")
    expect((await saving(page).boundingBox()).height).toBeGreaterThanOrEqual(
      44,
    );
  await press(action(page, "Close"));
  unavailable = true;
  await press(trigger);
  await expect
    .poll(() => calls.filter(([m]) => m === retention).length)
    .toBe(2);
  await expect(action(page, "Executor model")).toBeEnabled();
  await expect(saving(page)).toHaveCount(0);
  await expect(panel).not.toContainText("PRIVATE_RPC_ERROR");
  await press(action(page, "Close"));
  await changeChat(page, id);
  await page.setViewportSize({ width: 320, height: 568 });
  await press(bar(page));
  const bounds = await list.boundingBox();
  expect(bounds.y).toBeGreaterThan(0);
  expect(bounds.y + bounds.height).toBeLessThanOrEqual(
    (await page.getByRole("textbox").first().boundingBox()).y + 1,
  );
  expect(
    await list.evaluate((el) => el.scrollWidth - el.clientWidth),
  ).toBeLessThanOrEqual(1);
  expect(errors).toEqual([]);
});
test("a batch confirmation replaces an item prompt and a failed item stop leaves other tasks running", async ({
  page,
}) => {
  const job = snapshot(batch());
  const { calls, errors } = await mount(
    page,
    [job],
    (_, p) => {
      if (p.action === "detail") return { goal: "Check routing" };
      if (p.action === "stop") throw Error("PRIVATE_STOP_ERROR");
    },
    modern,
  );
  await press(bar(page));
  const row = page.locator(".ho-task").nth(1),
    stop = action(page, "Stop task");
  await press(row);
  await press(stop);
  await expect(action(page, "Keep running")).toBeFocused();
  await press(action(page, "Cancel batch"));
  await expect(action(page, "Keep running")).toHaveCount(1);
  await expect(row).toHaveAttribute("aria-expanded", "false");
  await press(action(page, "Keep running"));
  await press(row);
  await press(stop);
  await press(stop);
  await expect(page.locator(".ho-detail").getByRole("alert")).toContainText(
    "No stop was confirmed",
  );
  await expect(stop).toBeFocused();
  await expect(bar(page)).toContainText("2 running · 1 queued");
  await expect(page.locator(".ho-jobs")).not.toContainText(
    /Cancelled|PRIVATE_STOP_ERROR/,
  );
  expect(
    calls
      .filter(([, p]) => ["cancel", "stop"].includes(p.action))
      .map(([, p]) => p),
  ).toEqual([{ session_id: id, action: "stop", index: 1, job_id: "first" }]);
  expect(errors).toEqual([]);
});
