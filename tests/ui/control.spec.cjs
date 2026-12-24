const { test, expect } = require("@playwright/test"),
  esbuild = require("esbuild"),
  path = require("node:path"),
  fs = require("node:fs"),
  os = require("node:os"),
  { execFileSync } = require("node:child_process");
const root = path.resolve(__dirname, "../..");
test("one control; scoped settings, drag and refusal", async ({
  page,
}, info) => {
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
    deny = false;
  await page.exposeFunction("rpc", async (name, p) => {
    if (name === "session.model") {
      picks.push(p);
      return deny ? { confirm_required: true } : { ok: true };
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
  const bundle = esbuild.buildSync({
    entryPoints: [path.join(__dirname, "app.js")],
    bundle: true,
    write: false,
    alias: { "@hermes/plugin-sdk": path.join(__dirname, "sdk.js") },
    nodePaths: (process.env.NODE_PATH || "")
      .split(path.delimiter)
      .filter(Boolean),
  }).outputFiles[0].text;
  const open = async (sid) => {
    await page.goto("about:blank");
    await page.setContent(
      fs.readFileSync(path.join(__dirname, "fixture.html"), "utf8"),
    );
    await page.evaluate((id) => (window.sid = id), sid);
    await page.addScriptTag({ content: bundle });
    await expect(btn).toBeEnabled();
  };
  const btn = page.locator(".ho-trigger"),
    menu = page.locator(".ho-panel:visible"),
    flip = (name) => page.getByRole("switch", { name }).click(),
    tap = () => (mobile ? btn.tap() : btn.click()),
    stable = () => expect(page.locator("[data-saving=true]")).toHaveCount(0);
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
  await expect(
    page.locator('[aria-label="Orchestrator model"] option[value=neon]'),
  ).toHaveCount(0);
  await expect(page.getByText("Show model names and effort")).toHaveCount(0);
  await expect(
    page.getByLabel("Orchestrator model").locator("option:checked"),
  ).toHaveText("gpt-6.3-astra");
  await expect(
    page.getByLabel("Executor model").locator("option:checked"),
  ).toHaveText("Gemini 4 Neon");
  await expect(
    page
      .getByLabel("Orchestrator model")
      .locator("optgroup[label='Claude Code (subscription)'] option"),
  ).toHaveText("claude-opus-5-6[1m]");
  await expect(
    page
      .getByLabel("Orchestrator model")
      .locator("optgroup[label='Anthropic'] option"),
  ).toHaveText("claude-opus-5-6[1m]");
  const children = page.getByLabel("Max concurrent children");
  await expect(children.locator("option:checked")).toHaveText(
    "Hermes default (10)",
  );
  await children.selectOption("2");
  await stable();
  await expect(children).toHaveValue("2");
  await flip("Float control");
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
  await expect(children).toHaveValue("2");
  await children.selectOption("");
  await stable();
  await flip("Show model names and effort");
  await stable();
  const level = page.getByLabel("Executor effort");
  await expect(level.locator('option[value="xhigh"]')).toHaveText("XHigh", {
    timeout: 2000,
  });
  await expect(
    page.getByLabel("Orchestrator effort").locator('option[value="xhigh"]'),
  ).toHaveCount(0);
  await level.selectOption("xhigh");
  await expect(btn).toHaveText("Astra High → Neon XHigh");
  await stable();
  await page.getByLabel("Executor model").selectOption("astra");
  await expect(btn).toHaveText("Astra High → Astra High");
  await expect(level.locator('option[value="xhigh"]')).toHaveCount(0);
  await stable();
  await page.getByLabel("Executor model").selectOption("neon");
  await stable();
  await page.getByLabel("Executor effort").selectOption("low");
  await expect(btn).toHaveText("Astra High → Neon Low");
  expect(picks.length).toBe(1);
  await page
    .getByLabel("Orchestrator model")
    .selectOption("custom:studio/Qwen4-Demo");
  await stable();
  expect(picks.at(-1).payload).toMatchObject({
    provider: "custom:studio",
    model: "Qwen4-Demo",
  });
  await page.getByLabel("Orchestrator model").selectOption("astra");
  await stable();
  deny = true;
  await page.getByLabel("Orchestrator model").selectOption("opus");
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(btn).toHaveText("Astra High → Neon Low");
  await flip("Float control");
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
  deny = false;
  const prior = picks.length;
  await open("local-legacy");
  await tap();
  const legacy = page.getByLabel("Orchestrator model");
  await expect(legacy.locator("option:checked")).toHaveText(
    "Unavailable: qwen",
  );
  await flip("Enable for this chat");
  await expect(page.getByRole("alert")).toBeVisible();
  await stable();
  expect(picks.length).toBe(prior);
  await legacy.selectOption("custom:studio/Qwen4-Demo");
  await expect(legacy).toBeHidden();
  await stable();
  expect(picks.length).toBe(prior);
  await flip("Enable for this chat");
  await expect(btn).toHaveAttribute("aria-pressed", "true");
  expect(picks.at(-1).payload.provider).toBe("custom:studio");
});
