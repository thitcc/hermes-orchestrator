const { test, expect } = require("@playwright/test"),
  path = require("node:path"),
  fs = require("node:fs"),
  os = require("node:os"),
  { execFileSync } = require("node:child_process");
const root = path.resolve(__dirname, "../..");
test("real ChatBar", async ({ page }, info) => {
  test.setTimeout(70000);
  let errors = [];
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
      return { ok: true };
    }
    expect(name).toBe("plugin.hermes-orchestrator.settings");
    return JSON.parse(
      execFileSync("python", [path.join(__dirname, "rpc.py")], {
        env,
        input: JSON.stringify(p),
        encoding: "utf8",
      }),
    );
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
    if (process.env.HO_CAPTURE)
      await page.screenshot({
        path: path.join(
          process.env.HO_CAPTURE,
          info.project.name + name + ".png",
        ),
      });
  };
  await snap("base");
  const model = await page
      .locator("[data-slot=portal-composer-model-slot]")
      .boundingBox(),
    pos = await btn.boundingBox();
  expect(model.x - pos.width - pos.x).toBeCloseTo(5, 0);
  const initial = await page.locator("[data-slot=composer-root]").boundingBox();
  await btn.click({ timeout: 2400 });
  await page
    .getByRole("switch", { name: "Enable for this chat" })
    .click({ timeout: 2400 });
  await expect(btn).toHaveAttribute("aria-pressed", "true");
  await snap("menu");
  await page.getByRole("switch", { name: "Float control" }).click();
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
  await page.getByLabel("Executor effort").selectOption("xhigh");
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
  await expect(page.getByLabel("Executor effort")).toHaveValue("xhigh");
  expect(errors).toEqual([]);
});
