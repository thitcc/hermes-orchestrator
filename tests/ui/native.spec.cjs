const { test, expect } = require("@playwright/test"),
  path = require("node:path"),
  fs = require("node:fs"),
  os = require("node:os"),
  settings = require("./settings.cjs");
const root = path.resolve(__dirname, "../..");
test("real ChatBar", async ({ page }, info) => {
  test.setTimeout(70000);
  const errors = [],
    picks = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (e) => {
    if (e.type() === "error") console.log("CONSOLE", e.text().slice(0, 130));
  });
  test.skip(
    !process.env.HO_NATIVE,
    "Requires isolated Hermes Desktop test checkout",
  );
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
  await page.exposeFunction("rpc", async (name, p) => {
    if (name === "session.model") {
      expect(p.session_id).toBe("portal-composer-alignment");
      picks.push(p.payload);
      return { ok: true };
    }
    if (name === "plugin.hermes-orchestrator.activity") return { jobs: [] };
    // Retention has its own owner-scoped RPC, exercised in activity.spec.
    if (name === "plugin.hermes-orchestrator.retention")
      return { save: false, has_saved: false };
    expect(name).toBe("plugin.hermes-orchestrator.settings");
    return settings(env, p);
  });
  await page.goto(
    "http://127.0.0.1:" + Number(process.env.HO_NATIVE) + "/orch.html",
    { waitUntil: "domcontentloaded" },
  );
  const btn = page.locator(".ho-trigger");
  await expect(page.locator("html")).toHaveAttribute(
    "data-orch",
    "hermes-orchestrator",
    { timeout: 15000 },
  );
  await btn.waitFor({ timeout: 8000 });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(500);
  const snap = async (name) => {
    console.log(
      name,
      await page.evaluate(() =>
        [
          ".ho-trigger",
          "[data-slot=portal-composer-model-slot]",
          "[data-slot=composer-root]",
          "[data-chat-surface]",
        ].map((s) => {
          let b = document.querySelector(s)?.getBoundingClientRect();
          return b ? [b.x, b.y, b.width, b.height].map(Math.round) : null;
        }),
      ),
    );
    if (process.env.HO_CAPTURE) {
      await page.mouse.move(0, 0);
      const focused = await page.evaluateHandle(() => document.activeElement);
      await focused.evaluate((el) => el?.blur());
      await page.screenshot({
        path: path.join(
          process.env.HO_CAPTURE,
          info.project.name + name + ".png",
        ),
      });
      if (["menu", "catalog"].includes(name))
        await page.locator(".ho-panel:visible").screenshot({
          path: path.join(
            process.env.HO_CAPTURE,
            `${info.project.name}-${name}.png`,
          ),
        });
      await focused.evaluate((el) => el?.focus({ preventScroll: true }));
      await focused.dispose();
    }
  };
  const mobile = info.project.name === "mobile";
  const press = (target) => (mobile ? target.tap() : target.click());
  const panel = page.locator(".ho-panel:visible");
  const button = (name) => panel.getByRole("button", { name, exact: true });
  const native = page.locator("[data-slot=portal-composer-model-slot] button");
  await expect(native).toHaveCount(2);
  const original = await native.allTextContents();
  await page.evaluate(() => {
    const key = "hermes.desktop.favorite-models";
    localStorage.setItem(
      key,
      JSON.stringify([
        "openai-codex::gpt-6.3-astra",
        "anthropic::claude-opus-5-6[1m]",
        "custom:studio::Qwen4-Demo",
      ]),
    );
    window.favoriteWrites = [];
    for (const name of ["setItem", "removeItem", "clear"]) {
      const fn = Storage.prototype[name];
      Storage.prototype[name] = function (...args) {
        if (args[0] === key || name === "clear")
          window.favoriteWrites.push(name);
        return fn.apply(this, args);
      };
    }
  });
  await snap("base");
  const model = await page
      .locator("[data-slot=portal-composer-model-slot]")
      .boundingBox(),
    pos = await btn.boundingBox();
  expect(model.x - pos.width - pos.x).toBeCloseTo(5, 0);
  const initial = await page.locator("[data-slot=composer-root]").boundingBox();
  await btn.click({ timeout: 2400 });
  const enable = page.getByRole("switch", { name: "Enable for this chat" });
  await expect(enable).toBeEnabled();
  await enable.click({ timeout: 2400 });
  await expect(btn).toHaveAttribute("aria-pressed", "true");
  const centered = await button("Decrease").evaluate((el) => {
    const range = document.createRange();
    range.selectNodeContents(el);
    const glyph = range.getBoundingClientRect(),
      box = el.getBoundingClientRect();
    return Math.abs(glyph.x + glyph.width / 2 - box.x - box.width / 2);
  });
  expect(centered).toBeLessThan(1);
  await snap("menu");
  const draft = page.locator("[data-slot=composer-rich-input]");
  await press(button("Executor model"));
  const search = panel.getByRole("searchbox");
  await expect(search).toBeFocused();
  await expect(panel.getByRole("group", { name: "Favorites" })).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
    true,
  );
  if (mobile) {
    const row = panel
      .getByRole("group", { name: "Favorites" })
      .getByText("Qwen4-Demo");
    expect(
      (await row.locator("..").boundingBox()).height,
    ).toBeGreaterThanOrEqual(44);
  }
  await page.mouse.move(1, 1);
  await snap("catalog");
  await search.fill("Claude");
  await search.press("Shift+Enter");
  await expect(search).toBeFocused();
  await search.press("ArrowDown");
  await page.keyboard.press("Shift+Enter");
  await expect(panel.getByText("claude-opus-5-6[1m]")).toHaveCount(2);
  await snap("providers");
  await press(panel.getByTitle("anthropic/claude-opus-5-6[1m]"));
  await expect(button("Executor model")).toHaveAttribute(
    "title",
    "anthropic/claude-opus-5-6[1m]",
  );
  await expect(button("Leader model")).toHaveText("gpt-6.3-astra");
  await press(button("Executor effort"));
  await press(button("Off"));
  await expect(button("Executor effort")).toHaveText("Off");
  await press(button("Executor model"));
  await search.fill("Neon");
  await search.press("Enter");
  await expect(button("Executor effort")).toHaveText("High");
  await press(button("Decrease"));
  await expect(panel.getByLabel("Maximum parallel executors")).toHaveText("9");
  await press(button("Increase"));
  await expect(panel.getByText("Hermes default")).toBeVisible();
  await press(button("Multiple"));
  await expect(search).toBeFocused();
  await press(
    panel.getByRole("group", { name: "Favorites" }).getByText("Qwen4-Demo"),
  );
  await expect(btn).toHaveText("2");
  await press(button("Add executor"));
  await search.fill("Claude Code");
  await search.press("Enter");
  await expect(btn).toHaveText("3");
  await expect(panel.getByText(/one, some or all executors/)).toBeVisible();
  await expect(panel.getByText(/Up to 10 at a time/)).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
    true,
  );
  await press(button("Single"));
  await expect(button("Executor effort")).toHaveText("High");
  expect(picks).toHaveLength(1);
  expect(await native.allTextContents()).toEqual(original);
  await page.getByRole("switch", { name: "Floating control" }).click();
  await expect(btn).toHaveText("Astra High → Neon High");
  await page.keyboard.press("Escape");
  await snap("float");
  expect(
    (await page.locator("[data-slot=composer-root]").boundingBox()).height,
  ).toBe(initial.height);
  expect((await btn.boundingBox()).y).toBeLessThan(initial.y);
  await btn.click({ timeout: 2400 });
  await expect(
    page.getByRole("switch", { name: "Show model names and effort" }),
  ).toBeVisible();
  await press(button("Executor effort"));
  await press(button("XHigh"));
  await expect(btn).toHaveText("Astra High → Neon XHigh");
  await snap("xhigh");
  const visibility = async (hidden) =>
    page.evaluate(async (hidden) => {
      const session_id = "portal-composer-alignment";
      const rpc = (p) =>
        window.rpc("plugin.hermes-orchestrator.settings", { session_id, ...p });
      const { version } = await rpc({});
      const saved = await rpc({ version, changes: { hidden } });
      if (saved.hidden !== hidden || !saved.enabled)
        throw Error("unexpected state");
      window.orchEvent({
        type: "plugin.hermes-orchestrator.changed",
        session_id,
        payload: { version: saved.version },
      });
    }, hidden);
  await press(button("Leader model"));
  await expect(search).toBeFocused();
  await visibility(true);
  await expect(btn).toHaveCount(0);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(
    page.locator("[data-slot=portal-composer-model-slot]"),
  ).toBeVisible();
  await snap("hidden");
  await visibility(false);
  await expect(btn).toHaveText("Astra High → Neon XHigh");
  await expect(btn).toHaveAttribute("aria-expanded", "false");
  await btn.click();
  await expect(button("Executor effort")).toHaveText("XHigh");
  await press(button("Close"));
  await expect(btn).toBeFocused();
  await expect(draft).toBeVisible();
  await draft.fill("Keep this draft");
  await press(btn);
  await press(button("Leader model"));
  await search.fill("neon");
  await expect(panel.getByText("No matching models.")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(button("Leader model")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(btn).toBeFocused();
  await expect(draft).toContainText("Keep this draft");
  expect(await page.evaluate(() => window.favoriteWrites)).toEqual([]);
  expect(errors).toEqual([]);
});
