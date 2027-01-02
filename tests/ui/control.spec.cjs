const { test, expect } = require("@playwright/test"),
  esbuild = require("esbuild"),
  path = require("node:path"),
  fs = require("node:fs"),
  os = require("node:os"),
  settings = require("./settings.cjs"),
  { execFileSync } = require("node:child_process");
const root = path.resolve(__dirname, "../..");
async function setup(page, info, respond = settings) {
  const mobile = info.project.name === "mobile";
  const env = {
    ...process.env,
    PYTHONPATH: [root, process.env.PYTHONPATH]
      .filter(Boolean)
      .join(path.delimiter),
    HERMES_HOME: path.join(
      fs.mkdtempSync(path.join(os.tmpdir(), "ho-ui-")),
      "test-orchestrator-home",
    ),
  };
  let picks = [],
    deny = false,
    outage = false;
  await page.exposeFunction("rpc", async (name, p) => {
    if (name === "session.model") {
      picks.push(p);
      return deny ? { confirm_required: true } : { ok: true };
    }
    if (name === "plugin.hermes-orchestrator.activity") return { jobs: [] };
    // Retention has its own owner-scoped RPC, exercised in activity.spec.
    if (name === "plugin.hermes-orchestrator.retention")
      return { save: false, has_saved: false };
    expect(name).toBe("plugin.hermes-orchestrator.settings");
    if (p.catalog && outage) return { error: "offline" };
    return respond(env, p);
  });
  const bundle = esbuild.buildSync({
    entryPoints: [path.join(__dirname, "app.js")],
    bundle: true,
    write: false,
    alias: { "@hermes/plugin-sdk": path.join(__dirname, "sdk.js") },
    nodePaths: (process.env.NODE_PATH || "")
      .split(path.delimiter)
      .filter(Boolean),
  }).outputFiles[0].text;
  await page.route("http://127.0.0.1/fixture", (route) =>
    route.fulfill({
      path: path.join(__dirname, "fixture.html"),
      contentType: "text/html",
    }),
  );
  const open = async (sid) => {
    await page.goto("http://127.0.0.1/fixture");
    await page.evaluate((id) => (window.sid = id), sid);
    await page.addScriptTag({ content: bundle });
    await expect(btn).toBeEnabled();
  };
  const btn = page.locator(".ho-trigger"),
    menu = page.locator(".ho-panel:visible"),
    flip = (name) => page.getByRole("switch", { name }).click(),
    tap = () => (mobile ? btn.tap() : btn.click()),
    stable = () => expect(page.locator("[data-saving=true]")).toHaveCount(0);
  const button = (name) => menu.getByRole("button", { name, exact: true });
  const press = (target) => (mobile ? target.tap() : target.click());
  return {
    mobile,
    env,
    picks,
    offline: (value) => {
      outage = value;
    },
    refuse: () => {
      deny = true;
    },
    allow: () => {
      deny = false;
    },
    open,
    btn,
    menu,
    flip,
    tap,
    stable,
    button,
    press,
  };
}

test("Multiple starts with an explicit second pick, excludes selected favorites and saves only executor routes", async ({
  page,
}, info) => {
  const writes = [];
  const { open, tap, flip, button, press, menu, stable, picks, btn } =
    await setup(page, info, async (env, p) => {
      if (p.changes) writes.push(p.changes);
      return settings(env, p);
    });
  await open("multiple");
  await page.evaluate(() =>
    localStorage.setItem(
      "hermes.desktop.favorite-models",
      JSON.stringify([
        "antigravity::gemini-4-neon",
        "claude-subscription-directsdk-experimental::claude-opus-5-6[1m]",
      ]),
    ),
  );
  await tap();
  await flip("Enable for this chat");
  await expect(button("Single")).toHaveAttribute("aria-pressed", "true");
  await press(button("Multiple"));
  await expect(menu).toHaveAccessibleName("Add executor");
  await expect(menu.getByRole("searchbox")).toBeFocused();
  await expect(menu.getByText(/Neon|Antigravity/)).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(button("Multiple")).toBeFocused();
  expect(writes).toEqual([{ enabled: true }]);
  await page.keyboard.press("Enter");
  const favorite = menu.getByRole("group", { name: "Favorites" });
  await press(favorite.getByText("claude-opus-5-6[1m]"));
  await stable();
  const executors = [
    { executor: "neon", effort: "high" },
    { executor: "opus", effort: "high" },
  ];
  expect(writes.at(-1)).toEqual({ executors });
  await expect(button("Multiple")).toHaveAttribute("aria-pressed", "true");
  await expect(btn).toHaveAccessibleName(/Astra High → 2 executors/);
  await expect(btn).toHaveText("2");
  await expect(menu).toContainText(
    "The leader can assign the same or different tasks to one, some or all executors.",
  );
  await expect(menu).toContainText("They can edit files.");
  await expect(menu).toContainText("Each run counts toward usage.");
  await expect(menu).not.toContainText(/read-only|queued at start/);
  await flip("Floating control");
  await expect(btn).toHaveText("Astra High → 2 executors");
  await flip("Show model names and effort");
  await expect(btn).toHaveText("2");
  expect(picks).toHaveLength(1);
});

test("Multiple keeps independent efforts, ordered providers and the last route when removing", async ({
  page,
}, info) => {
  const { open, tap, button, press, menu, stable, picks, env, btn, mobile } =
    await setup(page, info);
  const session_id = "limit";
  const first = { executor: "neon", effort: "low" };
  const second = { executor: "opus", effort: "high" };
  const third = { executor: "anthropic/claude-opus-5-6[1m]", effort: "high" };
  const saved = () => settings(env, { session_id });
  await settings(env, {
    session_id,
    version: 0,
    changes: { enabled: true, children: 2, executors: [first, second] },
  });
  await open(session_id);
  await tap();
  const neon = button("Change Gemini 4 Neon, Antigravity CLI");
  await expect(neon).toBeEnabled();
  await press(button("Add executor"));
  const search = menu.getByRole("searchbox");
  await search.fill("claude");
  await expect(menu.getByText("claude-opus-5-6[1m]")).toHaveCount(1);
  await search.press("Enter");
  await stable();
  const api = button("Change claude-opus-5-6[1m], Anthropic");
  await expect(api).toBeFocused();
  expect((await saved()).executors).toEqual([first, second, third]);
  const cap = menu.locator(".ho-limit .ho-note");
  await expect(cap).toHaveText(
    "Up to 2 at a time. Each run counts toward usage.",
  );
  await press(button("Decrease"));
  await expect(cap).toHaveText(
    "Up to 1 at a time. Each run counts toward usage.",
  );
  await press(api);
  await expect(menu.getByTitle(third.executor)).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await search.fill("Qwen4-Demo");
  await search.press("Enter");
  await stable();
  await expect(button("Change Qwen4-Demo, Local Models")).toBeFocused();
  await press(button("Qwen4-Demo effort: High, Local Models"));
  await expect(button("XHigh")).toHaveCount(0);
  await expect(button("High")).toBeFocused();
  await press(button("Off"));
  await stable();
  await expect(button("Qwen4-Demo effort: Off, Local Models")).toBeFocused();
  const remaining = { executor: "custom:studio/Qwen4-Demo", effort: "none" };
  expect((await saved()).executors).toEqual([first, second, remaining]);
  const remove = button("Remove Gemini 4 Neon, Antigravity CLI");
  if (mobile) {
    for (const control of [
      remove,
      neon,
      button("Multiple"),
      button("Add executor"),
    ]) {
      const box = await control.boundingBox();
      expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(44);
    }
  }
  expect(await menu.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
    true,
  );
  await press(remove);
  await stable();
  await expect(btn).toHaveText("2");
  await press(button("Remove claude-opus-5-6[1m], Claude Code (subscription)"));
  await stable();
  await expect(button("Single")).toBeFocused();
  await expect(button("Executor model")).toHaveText("Qwen4-Demo");
  await expect(button("Executor effort")).toHaveText("Off");
  expect(await saved()).toMatchObject({ ...remaining, executors: [] });
  await press(button("Multiple"));
  await expect(search).toBeFocused();
  expect(picks).toHaveLength(0);
});

test("Multiple restores only by explicit choice in the same chat, never from a stale picker", async ({
  page,
}, info) => {
  const { open, tap, flip, button, press, menu, stable, picks, env } =
    await setup(page, info);
  const session_id = "remember";
  const executors = [
    { executor: "opus", effort: "low" },
    { executor: "custom:studio/other", effort: "default" },
  ];
  await settings(env, {
    session_id,
    version: 0,
    changes: { enabled: true, executors },
  });
  await open(session_id);
  await tap();
  await press(button("Single"));
  await stable();
  await expect(button("Executor model")).toHaveText("Gemini 4 Neon");
  expect((await settings(env, { session_id })).executors).toEqual([]);
  await press(button("Multiple"));
  await stable();
  await expect(button("Add executor")).toBeEnabled();
  const saved = await settings(env, { session_id });
  expect(saved.executors).toEqual(executors);
  await press(button("Add executor"));
  await expect(menu.getByRole("searchbox")).toBeFocused();
  await settings(env, {
    session_id,
    version: saved.version,
    changes: { executors: [] },
  });
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(button("Single")).toHaveAttribute("aria-pressed", "true");
  await press(button("Multiple"));
  await expect(menu.getByRole("searchbox")).toBeFocused();
  expect(picks).toHaveLength(0);
  await open("different");
  await tap();
  await flip("Enable for this chat");
  await press(button("Multiple"));
  await expect(menu.getByRole("searchbox")).toBeFocused();
  await expect(button("Back")).toBeEnabled();
  await press(button("Back"));
  await expect(button("Single")).toHaveAttribute("aria-pressed", "true");
});

for (const field of ["model", "effort"]) {
  test(`Single closes its stale ${field} picker when another client switches to Multiple`, async ({
    page,
  }, info) => {
    const writes = [];
    const { open, tap, button, press, menu, picks, env } = await setup(
      page,
      info,
      (env, p) => {
        if (p.changes) writes.push(p.changes);
        return settings(env, p);
      },
    );
    const session_id = "stale-single";
    const saved = await settings(env, {
      session_id,
      version: 0,
      changes: { enabled: true },
    });
    await open(session_id);
    await tap();
    await press(button(`Executor ${field}`));
    await expect(button("Back")).toBeVisible();
    await settings(env, {
      session_id,
      version: saved.version,
      changes: {
        executors: [
          { executor: "opus", effort: "low" },
          { executor: "custom:studio/other", effort: "default" },
        ],
      },
    });
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(button("Multiple")).toHaveAttribute("aria-pressed", "true");
    await expect(menu).toHaveAccessibleName("Orchestrator");
    await expect(button(`Executor ${field}`)).toHaveCount(0);
    expect(writes).toEqual([]);
    expect(picks).toEqual([]);
  });
}

test("Multiple checks active routes before changing the leader, not the dormant Single selection", async ({
  page,
}, info) => {
  let unavailable = "opus";
  const { open, tap, button, press, flip, menu, stable, picks, env } =
    await setup(page, info, async (env, p) => {
      const result = await settings(env, p);
      if (p.catalog) delete result.models[unavailable];
      return result;
    });
  const session_id = "availability";
  await settings(env, {
    session_id,
    version: 0,
    changes: {
      executors: [
        { executor: "opus", effort: "high" },
        { executor: "custom:studio/other", effort: "default" },
      ],
    },
  });
  await open(session_id);
  await tap();
  await flip("Enable for this chat");
  await stable();
  await expect(menu.getByRole("alert")).toContainText("Choose available");
  await expect(menu.getByText("Unavailable: opus")).toBeVisible();
  expect(picks).toHaveLength(0);
  unavailable = "neon";
  await press(button("Close"));
  await tap();
  await flip("Enable for this chat");
  await stable();
  await expect(button("Single")).toBeDisabled();
  await expect(button("Leader model")).toHaveText("gpt-6.3-astra");
  expect(picks).toHaveLength(1);
  await flip("Enable for this chat");
  await stable();
  await expect(
    menu.getByRole("switch", { name: "Enable for this chat · 2 executors" }),
  ).not.toBeChecked();
  await press(button("Single"));
  await stable();
  await flip("Enable for this chat");
  await stable();
  expect((await settings(env, { session_id })).executors).toEqual([]);
  expect(picks).toHaveLength(1);
});

test("Multiple follows the agent capability even when the chat revision stays the same", async ({
  page,
}, info) => {
  let legacy = true;
  const { env, open, tap, flip, menu, stable } = await setup(
    page,
    info,
    async (env, p) => {
      const result = await settings(env, p);
      if (legacy) delete result.multiple_version;
      return result;
    },
  );
  const session_id = "limit";
  await settings(env, {
    session_id,
    version: 0,
    changes: {
      enabled: true,
      children: 1,
      executors: [
        { executor: "neon", effort: "high" },
        { executor: "opus", effort: "high" },
      ],
    },
  });
  await open(session_id);
  await tap();
  await expect(menu.getByText(/same read-only task.*usage/)).toBeVisible();
  await expect(menu).not.toContainText(
    /edit files|different tasks|queued at start/,
  );
  legacy = false;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(menu).toContainText("edit files");
  await expect(menu).not.toContainText(/read-only|queued at start/);
  await flip("Enable for this chat");
  await stable();
  await expect(menu).toContainText("Only the session model will respond.");
  await expect(menu).toContainText("Each run counts toward usage.");
  await expect(menu.locator(".ho-limit")).toHaveCount(0);
});

test("Multiple is absent on older agents and unavailable without a second distinct route", async ({
  page,
}, info) => {
  const { open, tap, button, flip, menu, press } = await setup(
    page,
    info,
    async (env, p) => {
      const result = await settings(env, p);
      if (p.session_id === "legacy") delete result.executors;
      if (p.catalog)
        result.models = {
          astra: result.models.astra,
          neon: result.models.neon,
        };
      return result;
    },
  );
  await open("legacy");
  await tap();
  await flip("Enable for this chat");
  await expect(button("Executor model")).toBeEnabled();
  await expect(button("Multiple")).toHaveCount(0);
  await open("two");
  await tap();
  await flip("Enable for this chat");
  await press(button("Multiple"));
  await menu.getByRole("searchbox").fill("astra");
  await menu.getByRole("searchbox").press("Enter");
  await expect(button("Add executor")).toBeDisabled();
  await expect(button("Single")).toBeEnabled();
});

test("Multiple with 32 routes keeps the trigger and last row reachable, never adds a 33rd", async ({
  page,
}, info) => {
  const executors = Array.from({ length: 32 }, (_, i) => ({
    executor: `custom:studio/Local-${i}`,
    effort: "high",
  }));
  const { open, tap, button, press, menu, btn } = await setup(
    page,
    info,
    async (env, p) => {
      const result = await settings(env, p);
      if (!p.catalog) return { ...result, executors, enabled: true };
      for (const [i, { executor }] of executors.entries())
        result.models[executor] = {
          ...result.models["custom:studio/Qwen4-Demo"],
          model: `Local-${i}`,
        };
      return result;
    },
  );
  await open("many");
  await tap();
  const last = button("Change Local-31, Local Models");
  await expect(last).toBeEnabled();
  await expect(button("Add executor")).toBeDisabled();
  await expect(btn).toHaveText("32");
  const panel = await menu.boundingBox();
  expect(panel.y + panel.height).toBeLessThan((await btn.boundingBox()).y);
  await press(last);
  await expect(menu.getByRole("searchbox")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(last).toBeFocused();
  await expect(last).toBeInViewport({ ratio: 1 });
});

test("role catalog groups by provider, sorts by release and preserves exact identity", async ({
  page,
}, info) => {
  const { open, tap, flip, button, press, menu, stable, picks } = await setup(
    page,
    info,
  );
  await open("groups");
  await tap();
  await flip("Enable for this chat");
  const leader = button("Leader model"),
    executor = button("Executor model");
  await expect(leader).toHaveText("gpt-6.3-astra");
  await expect(executor).toHaveText("Gemini 4 Neon");
  await press(leader);
  await expect(menu).toHaveAccessibleName("Select leader");
  await expect(menu.locator("button[aria-expanded]")).toHaveText([
    /Anthropic/,
    /Claude Code/,
    /Codex/,
    /Local Models/,
  ]);
  await expect(menu.locator("button[aria-expanded=true]")).toHaveText(/Codex/);
  await expect(menu.getByText(/Neon|Antigravity/i)).toHaveCount(0);
  await press(menu.getByRole("button", { name: /^Local Models/ }));
  const local = menu.getByRole("group", { name: "Local Models" });
  await expect(local.locator("button[aria-pressed]")).toHaveText([
    /Qwen4-Demo.*Mar 2026/,
    /Alpha.*Jan 2026/,
    /Beta.*Jan 2026/,
    "atlas",
    "other",
    "zed",
  ]);
  await press(local.getByText("Qwen4-Demo"));
  await stable();
  await expect(leader).toHaveText("Qwen4-Demo");
  await expect(leader).toBeFocused();
  expect(picks.at(-1).payload).toEqual({
    provider: "custom:studio",
    model: "Qwen4-Demo",
    reasoning: "high",
  });
  await press(executor);
  await expect(menu).toHaveAccessibleName("Select executor");
  await expect(menu.locator("button[aria-expanded=true]")).toHaveText(
    /Antigravity CLI/,
  );
  for (const name of [/^Anthropic/, /^Claude Code/])
    await press(menu.getByRole("button", { name }));
  const same = menu.getByText("claude-opus-5-6[1m]");
  await expect(same).toHaveCount(2);
  await press(same.first());
  await stable();
  await expect(executor).toHaveAttribute(
    "title",
    "anthropic/claude-opus-5-6[1m]",
  );
  await expect(leader).toHaveText("Qwen4-Demo");
  expect(picks).toHaveLength(2);
  await press(executor);
  await page.keyboard.press("Escape");
  await expect(executor).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
});

test("search opens only matching groups and restores folds; keyboard selects without submitting", async ({
  page,
}, info) => {
  const { open, tap, flip, button, press, menu, stable, picks } = await setup(
    page,
    info,
  );
  await open("keyboard");
  await tap();
  await flip("Enable for this chat");
  await press(button("Leader model"));
  const search = menu.getByRole("searchbox", { name: "Search" });
  await expect(search).toBeFocused();
  await press(menu.getByRole("button", { name: /^Codex/ }));
  await press(menu.getByRole("button", { name: /^Local Models/ }));
  await search.fill("nÉon");
  await expect(menu.getByText("No matching models.")).toBeVisible();
  await press(button("Clear filters"));
  await expect(search).toBeFocused();
  await expect(menu.locator("button[aria-expanded=true]")).toHaveText(
    /Local Models/,
  );
  await search.fill("  ClÁuDe  ");
  await expect(menu.getByText("claude-opus-5-6[1m]")).toHaveCount(2);
  await search.press("ArrowUp");
  const subscription = menu.getByTitle(
    "claude-subscription-directsdk-experimental/claude-opus-5-6[1m]",
  );
  await expect(subscription).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(menu.getByTitle("anthropic/claude-opus-5-6[1m]")).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("Enter");
  await stable();
  await expect(button("Leader model")).toHaveAttribute(
    "title",
    "claude-subscription-directsdk-experimental/claude-opus-5-6[1m]",
  );
  await press(button("Executor model"));
  await search.fill("custom:studio");
  await search.press("Enter");
  await stable();
  await expect(button("Executor model")).toHaveText("Qwen4-Demo");
  expect(picks).toHaveLength(2);
});

test("read-only compatible favorites follow Desktop order and combine with provider and search", async ({
  page,
}, info) => {
  const { open, tap, flip, button, press, menu, stable } = await setup(
    page,
    info,
  );
  await open("favorites");
  const ids = [
    "antigravity::gemini-4-neon",
    "custom:studio::Beta",
    "anthropic::claude-opus-5-6[1m]",
    "custom:studio::Beta",
    "missing::Beta",
  ];
  await page.evaluate(
    (ids) =>
      localStorage.setItem(
        "hermes.desktop.favorite-models",
        JSON.stringify(ids),
      ),
    ids,
  );
  await tap();
  await flip("Enable for this chat");
  await press(button("Leader model"));
  const pin = menu.getByRole("group", { name: "Favorites" });
  await expect(pin.locator("button[aria-pressed]")).toHaveText([
    /Beta.*Local Models/,
    /claude-opus.*Anthropic/,
  ]);
  await expect(menu.locator("button[aria-expanded]").first()).toHaveText(
    /Favorites/,
  );
  await expect(menu.locator("button[aria-expanded=true]")).toHaveCount(2);
  const provider = menu.getByRole("combobox", { name: "Provider" });
  await expect(provider.locator("option")).toHaveText([
    "All providers",
    "Anthropic",
    "Claude Code (subscription)",
    "Codex",
    "Local Models",
  ]);
  await provider.selectOption("custom:studio");
  await expect(pin).toHaveCount(0);
  const only = button("Favorites only");
  await press(only);
  await expect(only).toHaveAttribute("aria-pressed", "true");
  await expect(menu.getByRole("group").locator("button")).toHaveText([/Beta/]);
  await menu.getByRole("searchbox").fill("alpha");
  await expect(menu.getByText("No matching models.")).toBeVisible();
  await press(button("Clear filters"));
  await expect(provider).toHaveValue("");
  await expect(only).toHaveAttribute("aria-pressed", "false");
  await press(button("Back"));
  await press(button("Executor model"));
  await expect(pin.locator("button[aria-pressed]").first()).toHaveText(
    /Gemini 4 Neon.*Antigravity/,
  );
  await press(pin.getByText("Beta"));
  await stable();
  await expect(button("Executor model")).toHaveText("Beta");
  expect(
    await page.evaluate(() =>
      JSON.parse(localStorage.getItem("hermes.desktop.favorite-models")),
    ),
  ).toEqual(ids);
});

test("Off and Default are distinct; only leader effort switches the chat model", async ({
  page,
}, info) => {
  const { open, tap, flip, button, press, menu, stable, picks } = await setup(
    page,
    info,
  );
  await open("levels");
  await tap();
  await flip("Enable for this chat");
  await expect(button("Leader effort")).toBeVisible();
  await press(button("Leader effort"));
  await expect(menu).toHaveAccessibleName("Effort · gpt-6.3-astra");
  await press(button("XHigh"));
  await stable();
  expect(picks.at(-1).payload.reasoning).toBe("xhigh");
  await expect(button("Leader effort")).toBeFocused();
  await press(button("Leader model"));
  await menu.getByRole("searchbox").fill("Qwen4-Demo");
  await menu.getByRole("searchbox").press("Enter");
  await stable();
  await expect(button("Leader effort")).toHaveText("High");
  await press(button("Leader effort"));
  await press(button("Off"));
  await stable();
  expect(picks.at(-1).payload.reasoning).toBe("none");
  await press(button("Leader model"));
  await menu.getByRole("searchbox").fill("other");
  await menu.getByRole("searchbox").press("Enter");
  await stable();
  await expect(button("Leader effort")).toHaveText("Default");
  expect(picks.at(-1).payload).toEqual({
    provider: "custom:studio",
    model: "other",
  });
  await press(button("Executor effort"));
  await expect(button("High")).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await stable();
  await expect(button("Executor effort")).toHaveText("XHigh");
  expect(picks).toHaveLength(5);
});

test("unavailable saved effort needs explicit repair before switching the chat", async ({
  page,
}, info) => {
  const { open, tap, flip, button, press, menu, stable, picks } = await setup(
    page,
    info,
  );
  await open("changed-levels");
  await tap();
  await expect(button("Leader effort")).toHaveText("High");
  await expect(menu.getByText(/Unavailable effort: High/)).toBeVisible();
  await flip("Enable for this chat");
  await expect(menu.getByRole("alert")).toBeVisible();
  await stable();
  expect(picks).toHaveLength(0);
  await press(button("Leader effort"));
  await press(button("Default"));
  await stable();
  await flip("Enable for this chat");
  await expect(button("Leader effort")).toHaveText("Default");
  expect(picks.map((p) => p.payload)).toEqual([
    { model: "gpt-6.3-astra", provider: "openai-codex" },
  ]);
});

test("reopening after a catalog outage recovers even if Desktop favorites are unreadable", async ({
  page,
}, info) => {
  const { open, tap, flip, button, press, menu, offline } = await setup(
    page,
    info,
  );
  await open("recovery");
  offline(true);
  await tap();
  await expect(menu.getByRole("alert")).toContainText("Catalog unavailable");
  await expect(
    menu.getByRole("switch", { name: "Enable for this chat" }),
  ).toBeDisabled();
  await press(button("Close"));
  offline(false);
  await tap();
  await expect(
    menu.getByRole("switch", { name: "Enable for this chat" }),
  ).toBeEnabled();
  await expect(menu.getByRole("alert")).toHaveCount(0);
  await flip("Enable for this chat");
  for (const value of [
    null,
    "{",
    '["other::Qwen4-Demo"]',
    '["antigravity::gemini-4-neon"]',
    "blocked",
  ]) {
    await page.evaluate((value) => {
      if (value === "blocked") {
        Object.defineProperty(window, "localStorage", {
          get() {
            throw new Error("Denied");
          },
        });
      } else if (value)
        localStorage.setItem("hermes.desktop.favorite-models", value);
    }, value);
    await press(button("Leader model"));
    await expect(menu.getByRole("combobox")).toBeVisible();
    await expect(menu.getByText(/Favorites/)).toHaveCount(0);
    await press(button("Back"));
  }
});

test("providers with identical labels and long model IDs stay distinguishable on narrow screens", async ({
  page,
}, info) => {
  const { open, tap, flip, button, press, menu, stable, picks } = await setup(
    page,
    info,
  );
  await page.setViewportSize({ width: 320, height: 480 });
  await open("similar");
  await tap();
  await flip("Enable for this chat");
  await press(button("Leader model"));
  const provider = menu.getByRole("combobox");
  await expect(provider.locator('option[value="custom:lab"]')).toHaveText(
    "Local Models · custom:lab",
  );
  await menu.getByRole("searchbox").fill("qwen");
  await expect(
    menu.getByRole("group", { name: "Local Models · custom:studio" }),
  ).toBeVisible();
  await expect(
    menu.getByRole("group", { name: "Local Models · custom:lab" }),
  ).toBeVisible();
  await menu.getByRole("searchbox").fill("long-model");
  const id = "unusually-long-model-name-".repeat(5);
  await press(menu.getByTitle("custom:lab/" + id));
  await stable();
  await expect(menu.getByText("Local Models · custom:lab")).toBeVisible();
  await expect(button("Leader model")).toHaveAttribute(
    "title",
    "custom:lab/" + id,
  );
  expect(picks.at(-1).payload.model).toBe(id);
  expect(await menu.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
    true,
  );
});

for (const mode of ["Single", "Multiple"]) {
  test(`${mode} does not predict a queue or offer a reset when limits are unavailable`, async ({
    page,
  }, info) => {
    let unavailable = true;
    const { env, open, tap, button, menu } = await setup(
      page,
      info,
      async (env, p) => {
        const result = await settings(env, p);
        return unavailable && !p.catalog
          ? { ...result, hermes_children: 0, effective_children: 0 }
          : result;
      },
    );
    const multiple = mode === "Multiple";
    const session_id = "limit";
    await settings(env, {
      session_id,
      version: 0,
      changes: multiple
        ? {
            enabled: true,
            children: 1,
            executors: [
              { executor: "neon", effort: "high" },
              { executor: "opus", effort: "low" },
            ],
          }
        : { enabled: true },
    });
    await open(session_id);
    await tap();
    await expect(button(mode)).toHaveAttribute("aria-pressed", "true");
    const limit = menu.locator(".ho-limit");
    const value = limit.getByLabel("Maximum parallel executors");
    await expect(value).toHaveText("—");
    await expect(limit.getByText("Limits unavailable")).toBeVisible();
    await expect(limit).not.toContainText(
      /Hermes default|limited to|queued|run together/,
    );
    await expect(button("Use Hermes default")).toHaveCount(0);
    await expect(button("Increase")).toBeDisabled();
    await expect(button("Decrease")).toBeDisabled();
    if (multiple) {
      await expect(limit.getByText("No new tasks can start.")).toBeVisible();
      await expect(menu).toContainText("Each run counts toward usage.");
    }
    unavailable = false;
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(value).toHaveText(multiple ? "1" : "3");
    await expect(button(multiple ? "Increase" : "Decrease")).toBeEnabled();
    await expect(limit).not.toContainText(/unavailable|No new tasks/);
  });
}

test("parallel limit saves per chat, honors the ceiling and returns to inheritance", async ({
  page,
}, info) => {
  const { open, tap, flip, button, stable, press, menu } = await setup(
    page,
    info,
  );
  await open("limit");
  await tap();
  await expect(
    menu.getByText("Only the session model will respond."),
  ).toBeVisible();
  await flip("Enable for this chat");
  const value = menu.getByLabel("Maximum parallel executors", { exact: true });
  const up = button("Increase"),
    down = button("Decrease");
  await expect(value).toHaveText("3");
  await expect(up).toBeDisabled();
  await expect(menu.getByText("Hermes default")).toBeVisible();
  for (const n of [2, 1]) {
    await press(down);
    await stable();
    await expect(value).toHaveText(String(n));
  }
  await expect(down).toBeDisabled();
  await expect(menu.getByText("Hermes limit: 3")).toBeVisible();
  await open("limit");
  await tap();
  await expect(value).toHaveText("1");
  for (const n of [2, 3]) {
    await press(up);
    await stable();
    await expect(value).toHaveText(String(n));
  }
  await expect(menu.getByText("Hermes default")).toBeVisible();
  const saved = await page.evaluate(() =>
    window.rpc("plugin.hermes-orchestrator.settings", { session_id: "limit" }),
  );
  expect(saved.children).toBeNull();
});

test("one control; scoped settings, drag and refusal", async ({
  page,
}, info) => {
  test.setTimeout(90000);
  const {
    mobile,
    env,
    picks,
    refuse,
    allow,
    open,
    btn,
    menu,
    flip,
    tap,
    stable,
    button,
    press,
  } = await setup(page, info);
  await open("local-a");
  await expect(btn).toHaveCount(1);
  await expect(btn).toHaveAttribute("aria-pressed", "false");
  let r = await btn.boundingBox(),
    n = await page.locator("#native").boundingBox();
  expect(Math.abs(n.x - r.x - r.width)).toBeLessThan(10);
  await tap();
  await flip("Enable for this chat");
  await expect(btn).toHaveAttribute("aria-pressed", "true");
  expect(picks[0].payload).toEqual({
    model: "gpt-6.3-astra",
    provider: "openai-codex",
    reasoning: "high",
  });
  await expect(page.getByText("Show model names and effort")).toHaveCount(0);
  await flip("Floating control");
  await expect(btn).toHaveText("Astra High → Neon High");
  await flip("Show model names and effort");
  await expect(btn).toHaveText("");
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect(btn).toBeFocused();
  let b = await btn.boundingBox(),
    x = b.x + 12,
    y = b.y + 15;
  const cdp = await page.context().newCDPSession(page);
  const touch = (type, x, y) =>
    cdp.send("Input.dispatchTouchEvent", {
      type,
      touchPoints: x == null ? [] : [{ x, y, id: 2 }],
    });
  if (mobile) await touch("touchStart", x, y);
  else {
    await page.mouse.move(x, y);
    await page.mouse.down();
  }
  for (let i = 1; i <= 12; i++) {
    const xx = x + ((181 - x) * i) / 12,
      yy = y + ((212 - y) * i) / 12;
    mobile ? await touch("touchMove", xx, yy) : await page.mouse.move(xx, yy);
    await page.waitForTimeout(17);
    if (i == 6) expect((await btn.boundingBox()).y).toBeLessThan(b.y - 50);
  }
  if (mobile) await touch("touchEnd");
  else await page.mouse.up();
  await stable();
  await expect(menu).toHaveCount(0);
  expect(Math.abs((await btn.boundingBox()).y - 197)).toBeLessThan(3);
  await open("local-b");
  await expect(btn).toHaveAttribute("aria-pressed", "false");
  await open("local-a");
  await expect(btn).toHaveAttribute("aria-pressed", "true");
  expect(Math.abs((await btn.boundingBox()).y - 197)).toBeLessThan(3);
  await tap();
  await flip("Show model names and effort");
  await stable();
  await press(button("Executor effort"));
  await expect(menu.getByRole("button", { pressed: true })).toHaveText("High");
  await expect(button("Off")).toHaveCount(0);
  await expect(button("Default")).toHaveCount(0);
  await press(button("XHigh"));
  await expect(btn).toHaveText("Astra High → Neon XHigh");
  const model = async (role, query) => {
    await press(button(role + " model"));
    const input = menu.getByRole("searchbox");
    await input.fill(query);
    await input.press("Enter");
    await stable();
  };
  await model("Executor", "Qwen4-Demo");
  await expect(btn).toHaveText("Astra High → Qwen4-Demo High");
  await press(button("Executor effort"));
  await expect(button("XHigh")).toHaveCount(0);
  await press(button("Back"));
  await model("Executor", "neon");
  await press(button("Executor effort"));
  await press(button("Low"));
  await expect(btn).toHaveText("Astra High → Neon Low");
  expect(picks.length).toBe(1);
  await model("Leader", "Qwen4-Demo");
  expect(picks.at(-1).payload).toMatchObject({
    provider: "custom:studio",
    model: "Qwen4-Demo",
  });
  await model("Leader", "astra");
  refuse();
  await model("Leader", "Claude Code");
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(btn).toHaveText("Astra High → Neon Low");
  await flip("Floating control");
  await expect(btn).toHaveText("");
  await flip("Enable for this chat");
  await expect(btn).toHaveAttribute("aria-pressed", "false");
  await expect(btn).toHaveCount(1);

  // Seed the pre-catalog settings shape, without a provider or a policy row.
  execFileSync(
    "python",
    [
      "-c",
      `import json, os, sqlite3
from engine.routes import DEFAULT
with sqlite3.connect(os.path.join(os.environ['HERMES_HOME'], 'orchestrator', 'preferences.sqlite3')) as con:
    con.execute('INSERT INTO preferences VALUES(?,?,?)', ('local-legacy', 1, json.dumps(dict(DEFAULT, lead='qwen', enabled=True))))`,
    ],
    { env },
  );
  allow();
  const prior = picks.length;
  await open("local-legacy");
  await tap();
  const legacy = button("Leader model");
  await expect(legacy).toHaveText("Unavailable: qwen");
  await flip("Enable for this chat");
  await expect(page.getByRole("alert")).toBeVisible();
  await stable();
  expect(picks.length).toBe(prior);
  await model("Leader", "Qwen4-Demo");
  await expect(legacy).toBeHidden();
  await stable();
  expect(picks.length).toBe(prior);
  await flip("Enable for this chat");
  await expect(btn).toHaveAttribute("aria-pressed", "true");
  expect(picks.at(-1).payload.provider).toBe("custom:studio");
});
