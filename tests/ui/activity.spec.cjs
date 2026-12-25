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
async function mount(page, jobs, handle = () => null) {
  const calls = [],
    errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.exposeFunction("rpc", async (method, p) => {
    calls.push([method, p]);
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
      };
    const reply = handle(method, p);
    if (reply) return reply;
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
  await page.evaluate(async () => {
    await document.fonts.ready;
    document.activeElement?.blur();
  });
  const box = page.locator("[data-slot=composer-root]");
  await box.screenshot({
    path: require("node:path").join(
      process.env.HO_CAPTURE,
      `${test.info().project.name}-${name}.png`,
    ),
  });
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
  await action(page, "Keep").click();
  expect(calls.filter(([, p]) => p.action === "stop")).toHaveLength(0);
  await action(page, "Stop task").click();
  await action(page, "Stop").click();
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
