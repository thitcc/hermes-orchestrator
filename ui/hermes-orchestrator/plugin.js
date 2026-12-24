import {
  createElement as h,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { host, useValue, useComposerSession } from "@hermes/plugin-sdk";

const short = (key) =>
  ({ astra: "Astra", opus: "Opus", neon: "Neon", qwen: "Qwen" })[key] ||
  key.split("/").slice(1).join("/");
const caps = (s) =>
  s === "xhigh" ? "XHigh" : s.charAt(0).toUpperCase() + s.slice(1);
const clamp = (n, max = 1) => Math.min(Math.max(max, 0), Math.max(0, n));
const css = `
.ho-root{--ho-surface:var(--ui-bg-elevated);--ho-tint:color-mix(in srgb,var(--ui-accent) 14%,var(--ho-surface));--ho-ink:color-mix(in srgb,var(--ui-accent) 52%,var(--ui-text-primary));display:contents}
[data-slot=composer-root]:has(.ho-root[data-docked=true]) [data-slot=portal-composer-model-slot]{margin-inline-start:36px}
.ho-trigger,.ho-panel{box-sizing:border-box;font-family:inherit;color:var(--ui-text-secondary);background:none;border:0;margin:0;padding:0;inset:auto;pointer-events:auto}
.ho-trigger{position:absolute;z-index:4;display:flex;align-items:center;justify-content:center;cursor:pointer;width:30px;height:30px;border-radius:9px;gap:7px;font-size:12px;font-weight:625;white-space:nowrap;user-select:none}
.ho-trigger>*{pointer-events:none}.ho-trigger[aria-pressed=true]{color:var(--ho-ink);background:var(--ho-tint)}
.ho-trigger[popover]{position:fixed;width:max-content;max-width:calc(100vw - 20px);height:34px;min-width:34px;border-radius:30px;cursor:grab;touch-action:none;border:1px solid color-mix(in srgb,var(--ui-accent) 32%,var(--ho-surface));box-shadow:0 2px 6px color-mix(in srgb,var(--ui-bg) 22%,transparent)}
.ho-trigger[popover]:not(:popover-open){display:none}.ho-trigger[popover]:active{cursor:grabbing}.ho-trigger.ho-text{padding-inline:12px}.ho-text span{min-width:0;overflow:hidden;text-overflow:ellipsis}.ho-panel{position:fixed;background:var(--ho-surface);color:var(--ui-text-primary);width:min(365px,calc(100vw - 20px));border:1px solid var(--ui-stroke-secondary);box-shadow:0 12px 32px color-mix(in srgb,var(--ui-bg) 60%,transparent);border-radius:15px;padding:10px;overflow:auto;overscroll-behavior:contain;font-size:13px;text-align:left}
.ho-panel button,.ho-panel select{font:inherit;background:none;color:inherit;border:none;cursor:pointer;border-radius:8px;padding:7px;min-height:34px}.ho-panel select{border:1px solid var(--ui-stroke-secondary);width:100%;background:var(--ho-surface);min-width:0}.ho-panel option{color:inherit;background:var(--ho-surface)}.ho-panel button:hover,.ho-trigger:hover{background:var(--ho-tint)}.ho-root :focus-visible{outline:2px solid var(--ui-accent);outline-offset:1px}.ho-panel header,.ho-panel button[role=switch]{display:flex;align-items:center;justify-content:space-between;width:100%;gap:12px}.ho-panel header{padding-left:7px;font-weight:650;font-size:14px}.ho-panel button[role=switch]::after{content:'';width:30px;height:18px;flex:none;border-radius:12px;background:var(--ui-stroke-secondary);box-shadow:inset 0 0 0 1px var(--ui-stroke-secondary);background-image:radial-gradient(circle at 9px center,var(--ui-text-primary) 6px, transparent 7px)}.ho-panel button[aria-checked=true]::after{background-color:var(--ui-accent);background-image:radial-gradient(circle at 21px center,var(--ho-surface) 6px,transparent 7px)}.ho-panel .ho-role{border-top:1px solid var(--ui-stroke-secondary);padding:9px 6px 5px;margin-top:6px;display:grid;grid-template-columns:minmax(0,1fr) 100px;gap:6px}.ho-role strong{grid-column:1/-1;font-size:12px;color:var(--ui-text-secondary)}.ho-panel [role=alert]{padding:6px;line-height:1.5}.ho-panel button:disabled,.ho-panel select:disabled{opacity:.55;cursor:default}
.ho-label{display:flex;justify-content:space-between;gap:8px}.ho-role small{font-weight:400;text-align:right;color:var(--ui-text-secondary);font-size:12px;overflow-wrap:anywhere}.ho-limit select{grid-column:1/-1}.ho-panel select{text-overflow:ellipsis}
@media(pointer:coarse){.ho-panel select,.ho-panel button{min-height:44px}.ho-trigger[popover]{height:44px;min-width:44px}.ho-trigger:not([popover])::after{position:absolute;content:'';inset:-7px -3px}}
`;
// Read only documented data-slot layout hooks. Never move or replace a host node.
function bounds(root, btn) {
  const card = root.closest("[data-slot=composer-root]") || root.parentElement;
  const surface = root.closest("[data-chat-surface]") || card;
  const r = surface.getBoundingClientRect(),
    b = btn.getBoundingClientRect();
  const x = Math.max(0, r.left) + 8,
    y = Math.max(0, r.top) + 8;
  const w = Math.max(0, Math.min(innerWidth, r.right) - x - b.width - 8),
    height = Math.max(0, Math.min(innerHeight, r.bottom) - y - b.height - 8);
  return { x, y, w, height, card };
}
function locate(root, btn, panel, state, pos) {
  if (!btn.isConnected) return;
  const { x, y, w, height, card } = bounds(root, btn);
  const box = card.getBoundingClientRect();
  if (state.floating) {
    btn.style.left = x + (pos ? w * pos[0] : clamp(box.left - x, w)) + "px";
    btn.style.top =
      y +
      (pos
        ? height * pos[1]
        : clamp(box.top - btn.offsetHeight - y - 6, height)) +
      "px";
  } else {
    const model = card
      .querySelector("[data-slot=portal-composer-model-slot]")
      ?.getBoundingClientRect();
    const ref = btn.offsetParent?.getBoundingClientRect() || box;
    btn.style.left = (model?.width ? model.left - ref.left - 35 : 8) + "px";
    btn.style.top =
      (model?.width
        ? model.top - ref.top + (model.height - btn.offsetHeight) / 2
        : 4) + "px";
  }
  if (!panel?.matches(":popover-open")) return;
  const b = btn.getBoundingClientRect();
  panel.style.maxHeight = Math.max(innerHeight - 20, 100) + "px";
  const above = b.top - panel.offsetHeight - 14,
    below = b.bottom + 8;
  const top =
    above >= 8
      ? above
      : below + panel.offsetHeight < innerHeight - 8
        ? below
        : clamp(
            b.top - panel.offsetHeight / 2,
            innerHeight - panel.offsetHeight - 16,
          ) + 8;
  panel.style.top = top + "px";
  panel.style.left =
    8 +
    clamp(
      b.right - panel.offsetWidth - 8,
      innerWidth - panel.offsetWidth - 16,
    ) +
    "px";
}
function Control({ id }) {
  const root = useRef(),
    btn = useRef(),
    menu = useRef(),
    drag = useRef(),
    moved = useRef(false),
    waiting = useRef(false),
    alive = useRef(true);
  const [state, set] = useState(null),
    [catalog, setCatalog] = useState(null),
    [open, show] = useState(false),
    [error, fail] = useState(""),
    [saving, save] = useState(false);
  const busy = useValue(host.state.busyBySession)[id],
    blocked = busy || saving;
  const read = async (params) => {
    const v = await host.request("plugin.hermes-orchestrator.settings", {
      session_id: id,
      ...params,
    });
    if (!v || v.error || !Number.isInteger(v.version))
      throw Error("Session settings changed or unavailable.");
    return v;
  };
  // A session event is an invalidation, never a source of routing data.
  // Reads and writes can resolve out of order across attached clients.
  const accept = (next) =>
    set((old) => (!old || next.version >= old.version ? next : old));
  useEffect(() => {
    alive.current = true;
    let disposed = false;
    const refresh = () =>
      read()
        .then((v) => {
          if (!disposed) accept(v);
        })
        .catch(() => {
          if (!disposed)
            fail("Orchestrator unavailable. Check the agent plugin.");
        });
    const unsubscribe = host.onEvent(
      "plugin.hermes-orchestrator.changed",
      (event) => {
        if (event.session_id === id) refresh();
      },
    );
    window.addEventListener("focus", refresh);
    refresh();
    return () => {
      disposed = true;
      unsubscribe();
      window.removeEventListener("focus", refresh);
      alive.current = false;
    };
  }, [id]);
  useEffect(() => {
    if (!open) return;
    let disposed = false;
    setCatalog(null);
    host
      .request("plugin.hermes-orchestrator.settings", {
        session_id: id,
        catalog: true,
      })
      .then(({ models, aliases }) => {
        if (!models || !aliases) throw Error();
        if (!disposed) setCatalog({ models, aliases });
      })
      .catch(() => {
        if (!disposed)
          fail("Catalog unavailable. Check the agent plugin and reopen.");
      });
    return () => {
      disposed = true;
    };
  }, [id, open]);
  const lookup = (k) => catalog?.models[catalog.aliases[k] || k];
  async function change(changes) {
    if (waiting.current || host.state.busyBySession.get()[id] || !state) return;
    waiting.current = true;
    save(true);
    fail("");
    let picked = false;
    try {
      for (const [field, dial] of [
        ["lead", "lead_effort"],
        ["executor", "effort"],
      ]) {
        if (!changes[field]) continue;
        const levels = lookup(changes[field])?.efforts;
        if (!levels?.length) throw Error("Model unavailable. Reopen the menu.");
        if (!levels.includes(state[dial]))
          changes = {
            ...changes,
            [dial]: levels.includes("high") ? "high" : levels[0],
          };
      }
      const v = { ...state, ...changes };
      if (
        v.enabled &&
        (changes.enabled || changes.lead || changes.lead_effort)
      ) {
        const selected = lookup(v.lead);
        if (!selected || !lookup(v.executor))
          throw Error("Choose available models for both roles.");
        const { provider, model } = selected;
        if (!alive.current || host.state.busyBySession.get()[id]) return;
        const result = await host.request("session.model", {
          session_id: id,
          payload: {
            provider,
            model,
            ...(v.lead_effort === "default"
              ? {}
              : { reasoning: v.lead_effort }),
          },
        });
        if (
          !result?.ok ||
          result.confirm_required ||
          result.deferred ||
          result.error
        )
          throw Error("Set or confirm the model in Hermes first.");
        picked = true;
      }
      const committed = await read({ changes, version: state.version });
      if (alive.current) accept(committed);
    } catch (e) {
      if (!alive.current) return;
      fail(
        picked
          ? "Model changed but the route was not saved. Check both controls."
          : e.message || "Could not save.",
      );
      try {
        const v = await read();
        if (alive.current) accept(v);
      } catch {}
      show(true);
    } finally {
      waiting.current = false;
      if (alive.current) save(false);
    }
  }
  useLayoutEffect(() => {
    if (!state) return;
    if (state.hidden) {
      drag.current = null;
      moved.current = false;
      show(false);
      fail("");
      return;
    }
    const b = btn.current,
      m = menu.current,
      r = root.current,
      card = r.closest("[data-slot=composer-root]") || r.parentElement;
    const position = () => {
      if (!drag.current) locate(r, b, m, state, state.pos);
    };
    const sync = () => {
      if (
        state.floating &&
        r.getClientRects &&
        card.getClientRects().length &&
        !b.matches(":popover-open")
      )
        b.showPopover();
      if (!card.getClientRects().length) {
        if (b.matches(":popover-open")) b.hidePopover();
        if (open) show(false);
        return;
      }
      if (open && !m.matches(":popover-open")) m.showPopover();
      else if (!open && m.matches(":popover-open")) m.hidePopover();
      position();
    };
    sync();
    const ro = new ResizeObserver(sync);
    for (const node of [
      b,
      card,
      m,
      card.querySelector("[data-slot=portal-composer-model-slot]"),
      r.closest("[data-chat-surface]"),
    ])
      if (node) ro.observe(node);
    const outside = (e) => {
      if (open && !r.contains(e.target)) show(false);
    };
    const escape = (e) => {
      if (e.key === "Escape" && open) {
        e.stopPropagation();
        show(false);
        b.focus({ preventScroll: true });
      }
    };
    window.addEventListener("resize", sync);
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("keydown", escape, true);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", sync);
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("keydown", escape, true);
    };
  }, [open, state, error, saving]);
  if (!state)
    return error
      ? h(
          "button",
          {
            type: "button",
            onClick: async () => {
              try {
                accept(await read());
                fail("");
              } catch {}
            },
          },
          error + " Retry",
        )
      : null;
  if (state.hidden) return null;
  const floating = state.enabled && state.floating;
  function start(e) {
    if (!floating || blocked || drag.current || e.button !== 0 || !e.isPrimary)
      return;
    const b = btn.current.getBoundingClientRect();
    moved.current = false;
    drag.current = {
      id: e.pointerId,
      x: e.clientX,
      y: e.clientY,
      ox: e.clientX - b.left,
      oy: e.clientY - b.top,
    };
    btn.current.setPointerCapture(e.pointerId);
  }
  function move(e) {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    if (!moved.current && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 4)
      return;
    moved.current = true;
    show(false);
    const { x, y, w, height } = bounds(root.current, btn.current);
    d.pos = [
      clamp((e.clientX - x - d.ox) / (w || 1)),
      clamp((e.clientY - y - d.oy) / (height || 1)),
    ];
    locate(root.current, btn.current, null, state, d.pos);
  }
  function end(e) {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    drag.current = null;
    if (e.type === "pointerup" && d.pos && !blocked) change({ pos: d.pos });
    else locate(root.current, btn.current, menu.current, state, state.pos);
  }
  function nudge(e) {
    if (!floating || blocked || drag.current) return;
    if (e.key === "Home") {
      e.preventDefault();
      change({ pos: null });
      return;
    }
    const dir = {
      ArrowLeft: [-1, 0],
      ArrowRight: [1, 0],
      ArrowUp: [0, -1],
      ArrowDown: [0, 1],
    }[e.key];
    if (!dir) return;
    e.preventDefault();
    e.stopPropagation();
    const { x, y, w, height } = bounds(root.current, btn.current),
      b = btn.current.getBoundingClientRect(),
      step = e.shiftKey ? 24 : 4;
    change({
      pos: [
        clamp((b.left - x + dir[0] * step) / (w || 1)),
        clamp((b.top - y + dir[1] * step) / (height || 1)),
      ],
    });
  }
  const pair = `${short(state.lead)} ${caps(state.lead_effort)} → ${short(state.executor)} ${caps(state.effort)}`;
  const toggle = (field, label) =>
    h(
      "button",
      {
        type: "button",
        role: "switch",
        "aria-checked": state[field],
        disabled: blocked || (!state.enabled && !catalog),
        onClick: () => change({ [field]: !state[field] }),
      },
      label,
    );
  const role = (name, key, eff) => {
    const value = state[key],
      current = lookup(value),
      alias = catalog?.aliases[value] || value;
    const items = Object.entries(catalog?.models || {}).filter(
      ([k]) => key !== "lead" || k !== "neon",
    );
    const groups = new Map();
    for (const [k, v] of items) {
      if (!groups.has(v.provider)) groups.set(v.provider, []);
      groups.get(v.provider).push([k, v]);
    }
    return h(
      "div",
      { className: "ho-role" },
      h(
        "strong",
        { className: "ho-label" },
        name,
        current && h("small", null, current.name),
      ),
      h(
        "select",
        {
          "aria-label": name + " model",
          title: current ? `${current.provider}/${current.model}` : value,
          value: alias,
          disabled: blocked || !catalog,
          onChange: (e) => change({ [key]: e.target.value }),
        },
        !current &&
          h(
            "option",
            { value: alias, disabled: true },
            catalog ? "Unavailable: " + value : "Loading…",
          ),
        ...Array.from(groups, ([provider, rows]) =>
          h(
            "optgroup",
            { key: provider, label: rows[0][1].name },
            ...rows.map(([k, v]) =>
              h(
                "option",
                { value: k, key: k },
                k === "neon" ? "Gemini 4 Neon" : v.model,
              ),
            ),
          ),
        ),
      ),
      h(
        "select",
        {
          "aria-label": name + " effort",
          value: state[eff],
          disabled: blocked || !current,
          onChange: (e) => change({ [eff]: e.target.value }),
        },
        ...[...new Set([...(current?.efforts || []), state[eff]])].map((k) =>
          h(
            "option",
            { value: k, key: k, disabled: !current?.efforts.includes(k) },
            caps(k),
          ),
        ),
      ),
    );
  };
  const limit = state.hermes_children;
  const limitField = h(
    "label",
    { className: "ho-role ho-limit" },
    h("strong", null, "Max concurrent children"),
    h(
      "select",
      {
        "aria-label": "Max concurrent children",
        value: state.children ?? "",
        disabled: blocked,
        onChange: (e) => change({ children: Number(e.target.value) || null }),
      },
      h("option", { value: "" }, `Hermes default (${limit})`),
      state.children > limit &&
        h(
          "option",
          { value: state.children, disabled: true },
          `${state.children} (limited to ${limit})`,
        ),
      ...Array.from({ length: Math.min(limit || 0, 64) }, (_, i) =>
        h("option", { value: i + 1, key: i + 1 }, i + 1),
      ),
    ),
  );
  return h(
    "div",
    {
      ref: root,
      className: "ho-root",
      "data-docked": !floating,
      "data-saving": saving,
    },
    h("style", null, css),
    h(
      "button",
      {
        ref: btn,
        type: "button",
        className: "ho-trigger" + (floating && state.text ? " ho-text" : ""),
        title: state.enabled ? pair : "Enable Orchestrator",
        "aria-label": state.enabled
          ? "Orchestrator: " + pair
          : "Enable Orchestrator",
        "aria-pressed": state.enabled,
        "aria-expanded": open,
        "aria-haspopup": "dialog",
        popover: floating ? "manual" : undefined,
        onClick: (e) => {
          if (e.detail && moved.current) {
            moved.current = false;
            return;
          }
          show(!open);
        },
        onPointerDown: start,
        onPointerMove: move,
        onPointerUp: end,
        onPointerCancel: end,
        onLostPointerCapture: end,
        onKeyDown: nudge,
      },
      h(
        "svg",
        {
          width: 16,
          height: 16,
          viewBox: "0 0 24 24",
          stroke: "currentColor",
          fill: "none",
          strokeWidth: 2,
          "aria-hidden": true,
        },
        h("path", {
          d: "M5 9a3 3 0 1 1 0-6 3 3 0 1 1 0 6Zm14 12a3 3 0 1 1 0-6 3 3 0 1 1 0 6ZM8 6h8a3 3 0 1 1 0 6H8a3 3 0 1 0 0 6h8",
        }),
      ),
      floating && state.text && h("span", null, pair),
    ),
    h(
      "div",
      {
        ref: menu,
        role: "dialog",
        popover: "manual",
        className: "ho-panel",
        "aria-label": "Orchestrator",
        onKeyDown: (e) => e.stopPropagation(),
      },
      h(
        "header",
        null,
        "Orchestrator",
        h(
          "button",
          {
            type: "button",
            "aria-label": "Close",
            onClick: () => {
              show(false);
              btn.current.focus();
            },
          },
          "×",
        ),
      ),
      toggle("enabled", "Enable for this chat"),
      state.enabled && toggle("floating", "Float control"),
      floating && toggle("text", "Show model names and effort"),
      floating &&
        state.pos &&
        h(
          "button",
          {
            type: "button",
            disabled: blocked,
            onClick: () => change({ pos: null }),
          },
          "Reset position",
        ),
      (state.enabled || (catalog && !lookup(state.lead))) &&
        role("Orchestrator", "lead", "lead_effort"),
      (state.enabled || (catalog && !lookup(state.executor))) &&
        role("Executor", "executor", "effort"),
      state.enabled && limitField,
      busy && h("p", null, "Wait for the current turn to finish."),
      error && h("div", { role: "alert" }, error),
    ),
  );
}
function Slot() {
  const { sessionId } = useComposerSession();
  return sessionId ? h(Control, { key: sessionId, id: sessionId }) : null;
}
export default {
  id: "hermes-orchestrator",
  name: "Hermes Orchestrator",
  register(ctx) {
    ctx.register({ id: "route", area: "composer.top", render: Slot });
  },
};
