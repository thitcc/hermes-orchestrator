import {
  createElement as h,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import {
  useQuery,
  queryClient,
  writeClipboardText,
  host,
  useValue,
  useComposerSession,
} from "@hermes/plugin-sdk";

const short = (key) =>
  ({ astra: "Astra", opus: "Opus", neon: "Neon", qwen: "Qwen" })[key] ||
  key.split("/").slice(1).join("/");
const caps = (s) =>
  s === "none"
    ? "Off"
    : s === "xhigh"
      ? "XHigh"
      : s.charAt(0).toUpperCase() + s.slice(1);
const clamp = (n, max = 1) => Math.min(Math.max(max, 0), Math.max(0, n));
const css = `
.ho-root{--ho-surface:var(--ui-bg-elevated);--ho-tint:color-mix(in srgb,var(--ui-accent) 14%,var(--ho-surface));--ho-ink:color-mix(in srgb,var(--ui-accent) 52%,var(--ui-text-primary));display:contents}
[data-slot=composer-root]:has(.ho-root[data-docked=true]) [data-slot=portal-composer-model-slot]{margin-inline-start:36px}
.ho-trigger,.ho-panel{box-sizing:border-box;font-family:inherit;color:var(--ui-text-secondary);background:none;border:0;margin:0;padding:0;inset:auto;pointer-events:auto}
.ho-trigger{position:absolute;z-index:4;display:flex;align-items:center;justify-content:center;cursor:pointer;width:30px;height:30px;border-radius:9px;gap:7px;font-size:12px;font-weight:625;white-space:nowrap;user-select:none}
.ho-trigger>*{pointer-events:none}.ho-trigger[aria-pressed=true]{color:var(--ho-ink);background:var(--ho-tint)}
.ho-trigger[popover]{position:fixed;width:max-content;max-width:calc(100vw - 20px);height:34px;min-width:34px;border-radius:30px;cursor:grab;touch-action:none;border:1px solid color-mix(in srgb,var(--ui-accent) 32%,var(--ho-surface));box-shadow:0 2px 6px color-mix(in srgb,var(--ui-bg) 22%,transparent)}
.ho-trigger[popover]:not(:popover-open){display:none}.ho-trigger[popover]:active{cursor:grabbing}.ho-trigger.ho-text{padding-inline:12px}.ho-text span{min-width:0;overflow:hidden;text-overflow:ellipsis}.ho-panel{position:fixed;background:var(--ho-surface);color:var(--ui-text-primary);width:min(365px,calc(100vw - 20px));border:1px solid var(--ui-stroke-secondary);box-shadow:0 12px 32px color-mix(in srgb,var(--ui-bg) 60%,transparent);border-radius:15px;overflow:auto;overscroll-behavior:contain;font-size:13px;text-align:left}

.ho-panel{padding:6px;line-height:1.4;scrollbar-width:thin}
.ho-panel[data-catalog=true]{width:min(378px,calc(100vw - 20px))}
.ho-panel button,.ho-panel select,.ho-group{display:flex;align-items:center;gap:7px;text-align:left;font:inherit;color:inherit;border:0;border-radius:8px;background:none;padding:5px 9px;min-height:34px;min-width:0}
.ho-panel button,.ho-panel select{cursor:pointer}
.ho-panel button:disabled{opacity:.5;cursor:default}
@media(hover:hover){.ho-panel button:enabled:hover,.ho-trigger:hover{background:color-mix(in srgb,currentColor 7%,transparent)}}
.ho-root :focus-visible{outline:2px solid var(--ui-accent);outline-offset:-2px}
.ho-panel button[aria-pressed=true]{background:var(--ho-tint);color:var(--ho-ink)}
.ho-panel header{display:flex;align-items:center;gap:6px;font-size:13px;padding:3px 7px 6px;font-weight:610}
.ho-panel header button{min-height:30px;min-width:30px;padding:6px;justify-content:center}
.ho-panel svg{flex:none}
.ho-cut{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.ho-panel header span{flex:1}
.ho-panel button[role=switch]{justify-content:space-between;width:100%}
.ho-panel button[role=switch] svg{margin-right:auto}
.ho-panel button[role=switch]::after{content:'';width:30px;height:18px;flex:none;border-radius:12px;background:var(--ui-stroke-secondary);box-shadow:inset 0 0 0 1px var(--ui-stroke-secondary);background-image:radial-gradient(circle at 9px center,var(--ui-text-primary) 6px,transparent 7px)}
.ho-panel button[aria-checked=true]::after{background-color:var(--ho-ink);background-image:radial-gradient(circle at 21px center,var(--ho-surface) 6px,transparent 7px)}
.ho-settings:not(:empty){border-top:1px solid var(--ui-stroke-secondary);margin-top:6px}
.ho-personal>div{padding:0 10px 7px;font-size:12px;color:var(--ui-text-secondary);line-height:1.45}.ho-personal>.ho-foot{font-size:11.5px;padding:5px 10px 0}.ho-personal>[role=status]{padding-top:4px;color:var(--ho-ink)}.ho-personal button[role=switch]{font-weight:550}
.ho-confirm{display:flex;flex-wrap:wrap;align-items:center;gap:6px;flex-basis:100%;padding:7px 9px;border-radius:8px;line-height:1.45;background:color-mix(in srgb,var(--ui-text-primary) 6%,transparent);margin-top:6px;color:var(--ui-text-primary)}.ho-confirm span{flex-basis:100%;white-space:normal}.ho-confirm button{width:auto;min-width:44px;min-height:30px;padding:4px 7px;border-radius:7px;font-size:12px;background:var(--ho-surface)}.ho-confirm button:last-child{color:var(--ui-status-warning,var(--ui-text-primary))}
.ho-panel .ho-confirm{margin:5px 5px 7px}.ho-panel .ho-clean{font-size:12px;padding:4px 10px;color:var(--ho-ink)}
.ho-role{display:grid;grid-template-columns:minmax(0,1fr) 90px;gap:4px 6px;margin:7px 5px 10px}
.ho-role>span,.ho-role small{grid-column:1/-1;font-size:12px;color:var(--ui-text-secondary);overflow-wrap:anywhere}
.ho-role small{font-size:11.5px}
.ho-role button{justify-content:space-between;min-height:36px;border:1px solid var(--ui-stroke-secondary);font-weight:540}
.ho-trigger .ho-count{position:absolute;right:-1px;top:0;min-width:12px;line-height:13px;font-size:10px;font-weight:680;text-align:center;border-radius:6px;background:var(--ho-surface)}
.ho-trigger[popover] .ho-count{right:1px}
.ho-mode{display:flex;align-items:center;justify-content:space-between;margin:4px 5px 7px;font-size:12px;font-weight:600;color:var(--ui-text-secondary)}
.ho-mode>div{display:flex;gap:2px;padding:2px;background:color-mix(in srgb,currentColor 5%,transparent);border:1px solid var(--ui-stroke-secondary);border-radius:8px}
.ho-mode button{padding:0 12px;min-height:28px;border-radius:6px}
.ho-mode button[aria-pressed=true]{box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-accent) 33%,transparent)}
.ho-executor{display:grid;align-items:center;grid-template-columns:minmax(0,1fr) auto auto;gap:3px;margin:0 1px 3px}
.ho-executor button{min-height:38px;padding:5px 7px;font-size:12px;color:var(--ui-text-secondary);justify-content:space-between;background:color-mix(in srgb,currentColor 5%,transparent)}
.ho-executor svg{width:12px;height:12px}
.ho-executor span{display:grid;gap:1px;min-width:0;overflow-wrap:anywhere;white-space:normal}
.ho-executor b{color:var(--ui-text-primary);font-size:13px;font-weight:600;line-height:1.25}
.ho-executor small{font-size:11.5px;line-height:1.35}
.ho-executor .ho-dial{min-width:76px}
.ho-executor .ho-remove{background:none;min-width:32px;justify-content:center}
.ho-executor .ho-remove:hover{color:var(--ui-status-warning,var(--ui-text-primary))}
.ho-panel .ho-add{color:var(--ho-ink);font-weight:550;padding:0 7px;gap:6px}
.ho-note{font-size:12px;line-height:1.4;color:var(--ui-text-secondary);margin:2px 8px 8px;text-wrap:pretty}
.ho-panel [role=alert]{padding:6px;line-height:1.5;overflow-wrap:anywhere}
.ho-search{display:flex;align-items:center;gap:8px;margin:8px 4px 6px;padding:0 9px;color:var(--ui-text-secondary);border-radius:8px;border:1px solid var(--ui-stroke-secondary);min-height:36px}
.ho-search:focus-within{border-color:var(--ui-accent)}
.ho-panel .ho-search input{flex:1;min-width:0;outline:none;color:var(--ui-text-primary);font:inherit;background:none;border:0;padding:0}
.ho-filters{display:flex;gap:6px;margin:0 4px 6px}
.ho-filters select,.ho-filters button{font-size:12px;white-space:nowrap;background:color-mix(in srgb,currentColor 6%,transparent)}
.ho-filters select{flex:1;text-overflow:ellipsis}.ho-filters option{color:var(--ui-text-primary);background:var(--ho-surface)}
.ho-pin svg:first-child{color:var(--ui-status-warning,var(--ho-ink));fill:currentColor}
.ho-empty{padding:20px 12px}.ho-empty button{color:var(--ho-ink);margin-top:6px}
.ho-rows{max-height:min(380px,calc(100dvh - 188px));overflow-y:auto;overscroll-behavior:contain;scrollbar-width:thin}
.ho-rows button,.ho-group{width:100%}
.ho-panel .ho-group{overflow-wrap:anywhere;font-size:12px;font-weight:620;color:var(--ui-text-secondary)}
.ho-rows small{white-space:nowrap;margin-left:auto;color:var(--ui-text-secondary);font-size:11.5px;font-weight:450;max-width:45%;overflow:hidden;text-overflow:ellipsis}
.ho-rows .ho-entry{padding-left:27px}
.ho-levels button{justify-content:space-between}
.ho-foot,.ho-limit small{display:block;color:var(--ui-text-secondary);font-size:11.5px}
.ho-foot{padding:6px 9px}
.ho-taskbar{display:flex;align-items:center;justify-content:space-between;gap:4px 8px;flex-wrap:wrap;padding:3px 9px;min-height:40px}
.ho-taskbar>div{display:flex;gap:2px;padding:2px;border-radius:9px;background:color-mix(in srgb,var(--ui-text-primary) 6%,transparent)}
.ho-taskbar label{box-sizing:border-box;position:relative;display:grid;place-items:center;padding:0 11px;min-width:44px;min-height:28px;border-radius:7px;color:var(--ui-text-secondary);font-size:12px;font-weight:530;white-space:nowrap}
.ho-taskbar input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:pointer}
@media(hover:hover){.ho-taskbar label:hover{background:color-mix(in srgb,currentColor 7%,transparent)}}
.ho-taskbar label:has(:checked){color:var(--ho-ink);background:var(--ho-tint);font-weight:625}
.ho-taskbar label:has(:focus-visible){outline:2px solid var(--ui-accent);outline-offset:-2px}
.ho-taskbar+div{color:var(--ui-text-secondary);padding:1px 9px 6px;font-size:12px}
.ho-limit{display:flex;flex-wrap:wrap;align-items:center;gap:4px;padding:8px 9px;margin:6px 0;border-block:1px solid var(--ui-stroke-secondary)}
.ho-limit .ho-note{flex-basis:100%;margin:0}
.ho-limit div{flex:1}.ho-limit output{width:24px;text-align:center;font-variant-numeric:tabular-nums}
.ho-limit button{justify-content:center;min-width:30px;background:color-mix(in srgb,currentColor 6%,transparent)}
@media(pointer:coarse),(max-width:730px){.ho-limit{font-size:12px}.ho-limit button{min-width:44px}}
@media(pointer:coarse),(max-width:730px){
.ho-mode button{padding-inline:8px}.ho-note{margin-inline:6px}
.ho-executor{gap:1px}.ho-executor button{padding-inline:4px}.ho-executor .ho-remove{min-width:44px}
.ho-taskbar label{min-height:44px;padding-inline:8px}
.ho-panel select,.ho-panel button,.ho-panel header button,.ho-group,.ho-search{min-height:44px}
.ho-panel header button{min-width:44px}.ho-role{grid-template-columns:minmax(0,1fr) 80px;font-size:12.5px}
.ho-rows .ho-entry{padding-left:18px}}
@media(pointer:coarse){.ho-trigger[popover]{height:44px;min-width:44px}.ho-trigger:not([popover])::after{position:absolute;content:'';inset:-7px -3px}}
`;
const paths = {
  plus: "M4 12h16M12 4v16",
  filter: "M3 5h18l-7 8v5l-4 2v-7Z",
  down: "M5 9l7 7 7-7",
  search: "M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0",
  right: "M9 5l7 7-7 7",
  star: "m12 3 2.9 5.8 6.5 1-4.7 4.6 1.1 6.4-5.8-3-5.8 3 1.1-6.4-4.7-4.6 6.5-1Z",
  back: "M15 5l-7 7 7 7",
  close: "M6 6l12 12M6 18L18 6",
  check: "M4 13l5 5L20 6",
};
const icon = (name) =>
  h(
    "svg",
    {
      viewBox: "0 0 24 24",
      width: 14,
      height: 14,
      stroke: "currentColor",
      fill: "none",
      strokeWidth: 2,
      strokeLinecap: "round",
      strokeLinejoin: "round",
      "aria-hidden": true,
    },
    h("path", { d: paths[name] }),
  );
const triggerIcon = (bird) =>
  h(
    "svg",
    {
      width: 16,
      height: 16,
      viewBox: bird ? "0 0 100 100" : "0 0 24 24",
      fill: bird ? "currentColor" : "none",
      stroke: bird ? "none" : "currentColor",
      strokeWidth: 2,
      "aria-hidden": true,
    },
    h("path", {
      d: bird
        ? "M2 23L59 42L48 60Z M42 3L69 33L65 39L42 31Z M49 66L65 44L83 29L99 39L85 39L70 67L15 92L40 65L52 61Z"
        : "M5 9a3 3 0 1 1 0-6 3 3 0 1 1 0 6Zm14 12a3 3 0 1 1 0-6 3 3 0 1 1 0 6ZM8 6h8a3 3 0 1 1 0 6H8a3 3 0 1 0 0 6h8",
    }),
  );
const modelName = (key, item) =>
  key === "neon" ? "Gemini 4 Neon" : item.model;
const month = new Intl.DateTimeFormat("en-US", {
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
function release(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value))
    return "";
  const time = Date.parse(value);
  return Number.isFinite(time) && new Date(time).toISOString().startsWith(value)
    ? value
    : "";
}
const normalize = (value) =>
  value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
function navigate(e) {
  if (e.nativeEvent.isComposing || e.target.tagName === "SELECT") return;
  if (!["Enter", "ArrowUp", "ArrowDown"].includes(e.key)) return;
  const rows = Array.from(
    e.currentTarget.querySelectorAll(".ho-rows button[aria-pressed]:enabled"),
  );
  if (e.key === "Enter") {
    if (e.shiftKey || e.target.tagName === "INPUT") {
      e.preventDefault();
      if (!e.shiftKey) rows[0]?.click();
    }
    return;
  }
  if (!rows.length) return;
  e.preventDefault();
  const i = rows.indexOf(e.target);
  rows[
    e.key === "ArrowDown"
      ? (i + 1) % rows.length
      : i <= 0
        ? rows.length - 1
        : i - 1
  ].focus();
}
// This renderer preference is optional. Never write it or send it to the gateway.
function readFavorites() {
  try {
    const ids = JSON.parse(
      localStorage.getItem("hermes.desktop.favorite-models"),
    );
    if (Array.isArray(ids))
      return new Set(ids.filter((id) => typeof id === "string"));
  } catch {}
  return new Set();
}
// Provider labels can be identical for separate endpoints. Keep the slug visible then.
function catalogWithLabels(models, aliases) {
  const names = new Map(),
    ambiguous = new Set(["Favorites"]);
  for (const { name, provider } of Object.values(models)) {
    if (names.has(name) && names.get(name) !== provider) ambiguous.add(name);
    names.set(name, provider);
  }
  const entries = Object.entries(models).map(([key, item]) => [
    key,
    ambiguous.has(item.name)
      ? { ...item, name: `${item.name} · ${item.provider}` }
      : item,
  ]);
  return { models: Object.fromEntries(entries), aliases };
}
const routeId = (item) => item && `${item.provider}/${item.model}`;
function ModelPicker({ catalog, current, leader, blocked, choose, exclude }) {
  const [fold, setFold] = useState(new Map());
  const [query, setQuery] = useState("");
  const [favorites] = useState(readFavorites);
  const [only, setOnly] = useState(false);
  const [filter, setFilter] = useState("");
  const search = useRef(),
    list = useRef();
  const q = normalize(query.trim());
  const filtered = !!q || !!filter || only;
  useLayoutEffect(() => {
    list.current.scrollTop = 0;
  }, [query, filter, only]);
  const providers = new Map(),
    pinned = new Map();
  for (const [key, item] of Object.entries(catalog.models)) {
    if ((leader && key === "neon") || exclude?.has(routeId(item))) continue;
    const { provider, name } = item;
    if (!providers.has(provider))
      providers.set(provider, { provider, name, rows: [] });
    const row = {
      key,
      item,
      label: modelName(key, item),
      date: release(item.release_date),
    };
    const id = `${provider}::${item.model}`;
    if (favorites.has(id)) pinned.set(id, row);
    if (
      (!only || favorites.has(id)) &&
      (!filter || filter === provider) &&
      normalize(
        [key, row.label, item.model, provider, name].join(" "),
      ).includes(q)
    ) {
      providers.get(provider).rows.push(row);
    }
  }
  const groups = Array.from(providers.values()).sort((a, b) =>
    a.name.localeCompare(b.name, "en"),
  );
  function group({ provider, name, rows }, pin = false) {
    if (!rows.length) return null;
    const expanded =
      filtered ||
      (fold.get(provider) ?? (pin || provider === current?.provider));
    if (!pin)
      rows.sort(
        (a, b) =>
          b.date.localeCompare(a.date) || a.label.localeCompare(b.label, "en"),
      );
    return h(
      "div",
      { key: provider, role: "group", "aria-label": name },
      h(
        filtered ? "div" : "button",
        filtered
          ? { className: "ho-group" }
          : {
              className: "ho-group",
              type: "button",
              "aria-expanded": expanded,
              onClick: () => setFold(new Map(fold).set(provider, !expanded)),
            },
        !filtered && icon(expanded ? "down" : "right"),
        name,
        h("small", null, rows.length),
      ),
      expanded &&
        rows.map(({ key, item, label, date }) =>
          h(
            "button",
            {
              key,
              type: "button",
              className: pin ? "ho-pin" : "ho-entry",
              title: `${item.provider}/${item.model}`,
              disabled: blocked,
              "aria-pressed": current === item,
              onClick: () => choose(key),
            },
            pin && icon("star"),
            h("span", { className: "ho-cut" }, label),
            h(
              "small",
              null,
              pin ? item.name : date && month.format(Date.parse(date)),
            ),
            current === item && icon("check"),
          ),
        ),
    );
  }
  const visible = groups.map((g) => group(g)).filter(Boolean);
  if (!filtered && pinned.size) {
    const rows = Array.from(favorites, (id) => pinned.get(id)).filter(Boolean);
    visible.unshift(group({ provider: "", name: "Favorites", rows }, true));
  }
  return h(
    "div",
    { onKeyDown: navigate },
    h(
      "label",
      { className: "ho-search" },
      icon("search"),
      h("input", {
        type: "search",
        ref: search,
        autoFocus: true,
        autoComplete: "off",
        "aria-label": "Search",
        placeholder: "Search models or providers",
        value: query,
        onChange: (e) => setQuery(e.target.value),
      }),
    ),
    h(
      "div",
      { className: "ho-filters" },
      h(
        "select",
        {
          "aria-label": "Provider",
          value: filter,
          onChange: (e) => setFilter(e.target.value),
        },
        h("option", { value: "" }, "All providers"),
        groups.map(({ provider, name }) =>
          h("option", { key: provider, value: provider }, name),
        ),
      ),
      pinned.size > 0 &&
        h(
          "button",
          {
            type: "button",
            "aria-pressed": only,
            onClick: () => setOnly(!only),
          },
          icon("star"),
          "Favorites only",
        ),
    ),
    h(
      "div",
      { className: "ho-rows", ref: list },
      visible.length
        ? visible
        : h(
            "div",
            { className: "ho-empty" },
            h("span", null, "No matching models."),
            h(
              "button",
              {
                type: "button",
                onClick: () => {
                  setOnly(false);
                  setFilter("");
                  setQuery("");
                  search.current.focus();
                },
              },
              "Clear filters",
            ),
          ),
    ),
  );
}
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
  // Long executor lists scroll on the larger side of the trigger. Keep the
  // count and the native composer reachable, even at the 32-route limit.
  const room = Math.max(b.top - 22, innerHeight - b.bottom - 17);
  const heightLimit = panel.querySelector(".ho-executor")
    ? Math.min(692, Math.floor(room))
    : innerHeight - 20;
  panel.style.maxHeight = Math.max(heightLimit, 100) + "px";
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
async function retentionRequest(id, params) {
  const value = await host.request("plugin.hermes-orchestrator.retention", {
    session_id: id,
    ...params,
  });
  if (
    value?.error ||
    typeof value?.save !== "boolean" ||
    typeof value?.has_saved !== "boolean"
  )
    throw Error();
  return value;
}
// The preference belongs to the owner, not the chat settings revision. Re-read
// on each menu mount; never show another chat's cached preference or notices.
function PersonalSettings({ id, dismiss }) {
  const [clearing, confirm] = useState(false),
    toggle = useRef(),
    ask = useRef(),
    keep = useRef(),
    target = useRef();
  function back() {
    target.current = ask;
    confirm(false);
  }
  useLayoutEffect(() => {
    if (clearing) {
      dismiss.current = back;
      keep.current?.focus();
    } else if (target.current) {
      target.current.current?.focus();
      target.current = null;
    }
    return () => {
      dismiss.current = null;
    };
  });
  const [value, update] = useState(null),
    [pending, wait] = useState(false),
    [notice, notify] = useState("");
  useEffect(() => {
    let disposed = false;
    retentionRequest(id, {})
      .then((v) => {
        if (!disposed) update(v);
      })
      .catch(() => {});
    return () => {
      disposed = true;
    };
  }, [id]);
  if (!value) return null;
  async function change(clear) {
    confirm(false);
    wait(true);
    notify("");
    try {
      const next = await retentionRequest(
        id,
        clear ? { clear: true } : { save: !value.save },
      );
      update(next);
      target.current = toggle;
      if (clear) {
        notify("Saved summaries cleared.");
        // Another open composer can have a summary for the same owner. Each
        // must use its own session authorization when refreshing its list.
        queryClient.invalidateQueries({
          predicate: ({ queryKey: key }) =>
            key[0] === "hermes-orchestrator" && key[3] === "activity",
        });
        return;
      }
      notify(
        next.save
          ? "Saving is on for future batches."
          : next.has_saved
            ? "Saving is off. Existing summaries stay until they expire."
            : "Saving is off.",
      );
    } catch {
      target.current = clear ? ask : toggle;
      notify("Change not confirmed. Reopen settings to check.");
    } finally {
      wait(false);
    }
  }
  return h(
    "div",
    { className: "ho-settings ho-personal" },
    h(
      "div",
      { className: "ho-foot" },
      "Personal settings · All chats in this profile",
    ),
    h(
      "button",
      {
        type: "button",
        role: "switch",
        "aria-checked": value.save,
        disabled: pending,
        ref: toggle,
        onClick: () => change(false),
      },
      "Save execution summaries",
    ),
    h(
      "div",
      null,
      "Keep new summaries for 30 days. Each stays in its original chat. No prompts, outputs or transcripts.",
    ),
    value.has_saved &&
      (clearing
        ? h(
            "div",
            { className: "ho-confirm" },
            h("b", null, "Clear saved summaries for all chats?"),
            h(
              "span",
              null,
              "Chat history and duplicate protection stay intact. This can’t be undone.",
            ),
            tool("Keep", back, { ref: keep }),
            tool("Clear summaries", () => change(true)),
          )
        : tool(
            "Clear saved summaries…",
            () => {
              notify("");
              confirm(true);
            },
            { className: "ho-clean", ref: ask, disabled: pending },
          )),
    notice && h("div", { role: "status" }, notice),
  );
}
const taskbarModes = {
  all: ["All", "Show active and previous runs on this device."],
  active: ["Active only", "Hide the bar when the turn ends."],
  hidden: ["Hidden", "Tasks keep running. Use /orch jobs to check progress."],
};

function TaskbarSettings({ mode, onChange }) {
  const name = useId();
  return h(
    "div",
    null,
    h(
      "div",
      {
        className: "ho-taskbar",
        role: "radiogroup",
        "aria-label": "Taskbar",
        "aria-describedby": name,
      },
      "Taskbar",
      h(
        "div",
        null,
        Object.entries(taskbarModes).map(([value, [label]]) =>
          h(
            "label",
            { key: value },
            h("input", {
              type: "radio",
              name,
              value,
              checked: mode === value,
              onChange: () => onChange(value),
            }),
            label,
          ),
        ),
      ),
    ),
    h("div", { id: name, "aria-live": "polite" }, taskbarModes[mode][1]),
  );
}

function Control({ id, bird, taskbar, savePreference }) {
  const root = useRef(),
    btn = useRef(),
    menu = useRef(),
    backTo = useRef(),
    dismissClear = useRef(),
    drag = useRef(),
    moved = useRef(false),
    waiting = useRef(false),
    alive = useRef(true);
  const [state, set] = useState(null),
    [previous, remember] = useState(null),
    [catalog, setCatalog] = useState(null),
    [open, setOpen] = useState(false),
    [view, setView] = useState(null),
    [error, fail] = useState(""),
    [catalogError, setCatalogError] = useState(""),
    [appearanceError, setAppearanceError] = useState(""),
    [saving, save] = useState(false);
  const busy = useValue(host.state.busyBySession)[id],
    blocked = busy || saving;
  function show(value) {
    setOpen(value);
    if (!value) {
      backTo.current = null;
      setAppearanceError("");
      setView(null);
    }
  }
  function back() {
    backTo.current = view.label;
    setView(null);
  }
  // Another client can replace a row or switch modes while a picker is open.
  const openPicker = (picker) => setView({ ...picker, version: state.version });
  useLayoutEffect(() => {
    if (view && view.version !== state?.version) back();
  }, [view, state?.version]);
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
    setCatalogError("");
    host
      .request("plugin.hermes-orchestrator.settings", {
        session_id: id,
        catalog: true,
      })
      .then(({ models, aliases }) => {
        if (!models || !aliases) throw Error();
        if (!disposed) setCatalog(catalogWithLabels(models, aliases));
      })
      .catch(() => {
        if (!disposed)
          setCatalogError(
            "Catalog unavailable. Check the agent plugin and reopen.",
          );
      });
    return () => {
      disposed = true;
    };
  }, [id, open]);
  const lookup = (k) => catalog?.models[catalog.aliases[k] || k];
  const available = ({ executor, effort }) =>
    lookup(executor)?.efforts.includes(effort);
  const distinct = (rows) =>
    new Set(rows.map(({ executor }) => routeId(lookup(executor))));
  const validList = (rows) =>
    rows.length >= 2 &&
    rows.length <= 32 &&
    rows.every(available) &&
    distinct(rows).size === rows.length;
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
        if (!levels.includes(changes[dial] ?? state[dial]))
          changes = {
            ...changes,
            [dial]: levels.includes("high") ? "high" : levels[0],
          };
      }
      const v = { ...state, ...changes };
      const validExecutors =
        Array.isArray(v.executors) && v.executors.length
          ? validList(v.executors)
          : available(v);
      if (changes.executors?.length && !validExecutors)
        throw Error(
          "Choose distinct, available executors and supported efforts.",
        );
      if (
        v.enabled &&
        (changes.enabled || changes.lead || changes.lead_effort)
      ) {
        const selected = lookup(v.lead);
        if (!selected?.efforts.includes(v.lead_effort) || !validExecutors)
          throw Error("Choose available models and efforts for both roles.");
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
      if (alive.current) {
        if (changes.executors)
          remember(
            !changes.executors.length && !changes.executor
              ? { version: committed.version, routes: state.executors }
              : null,
          );
        accept({ summary_version: state.summary_version, ...committed });
      }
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
        e.preventDefault();
        if (view) return back();
        if (dismissClear.current) return dismissClear.current();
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
  }, [open, state, error, saving, view]);
  useLayoutEffect(() => {
    const panel = menu.current;
    if (!open || !panel) return;
    if (!view && backTo.current && !blocked) {
      const target = panel.querySelector(
        `[aria-label="${backTo.current}"],[data-route-focus="${backTo.current}"]`,
      );
      (target || panel.querySelector("[role=switch]"))?.focus();
      backTo.current = null;
    }
  }, [open, view, blocked]);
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
  const history = state.summary_version === 1;
  const activity =
    (history || state.enabled) &&
    h(Activity, {
      id,
      busy: !!busy,
      history,
      taskbar,
      hidden: state.hidden,
      off: !state.enabled,
    });
  if (state.hidden)
    return h("div", { className: "ho-root" }, h("style", null, css), activity);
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
  const supported = Array.isArray(state.executors),
    multiple = supported && state.executors.length >= 2,
    single = { executor: state.executor, effort: state.effort },
    routes = multiple ? state.executors : [single];
  const target = multiple
    ? `${routes.length} executors`
    : `${short(state.executor)} ${caps(state.effort)}`;
  const pair = `${short(state.lead)} ${caps(state.lead_effort)} → ${target}`;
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
      label = name + " model";
    if (!state.enabled && (!catalog || current?.efforts.includes(state[eff])))
      return null;
    const title = current ? `${current.provider}/${current.model}` : value;
    return h(
      "div",
      { className: "ho-role" },
      !(supported && state.enabled && key === "executor") &&
        h("span", null, name),
      h(
        "button",
        {
          type: "button",
          "aria-label": label,
          title,
          disabled: blocked || !catalog,
          onClick: () =>
            openPicker({ key, label, title: "Select " + name.toLowerCase() }),
        },
        h(
          "span",
          { className: "ho-cut" },
          current
            ? modelName(value, current)
            : catalog
              ? "Unavailable: " + value
              : catalogError
                ? value
                : "Loading…",
        ),
        icon("down"),
      ),
      h(
        "button",
        {
          type: "button",
          "aria-label": name + " effort",
          disabled: blocked || !current,
          onClick: () =>
            openPicker({
              key,
              eff,
              label: name + " effort",
              title: "Effort · " + modelName(value, current),
            }),
        },
        h("span", { className: "ho-cut" }, caps(state[eff])),
        icon("down"),
      ),
      current &&
        h(
          "small",
          null,
          current.name,
          !current.efforts.includes(state[eff]) &&
            ` · Unavailable effort: ${caps(state[eff])}`,
        ),
    );
  };
  const index = view?.index,
    selection = index != null ? routes[index] : state,
    selectedModel = view && lookup(selection?.[view.key]),
    selectedEffort = view && selection?.[view.eff];
  const used = distinct(routes.filter((_, i) => i !== index));
  const canAdd =
    catalog &&
    routes.every(available) &&
    routes.length < 32 &&
    Object.values(catalog.models).some((item) => !used.has(routeId(item)));
  const openRoute = (index, label, title, eff) =>
    openPicker({ key: "executor", index, label, title, eff });
  const add = () =>
    openRoute(
      routes.length,
      multiple ? "Add executor" : "Multiple",
      "Add executor",
    );
  function editRoute(changes) {
    const next = routes.slice();
    next[index] = { ...selection, ...changes };
    change({ executors: next });
    backTo.current = view.eff ? `effort-${index}` : `model-${index}`;
    setView(null);
  }
  function removeRoute(i) {
    const next = routes.filter((_, j) => i !== j);
    if (next.length === 1) {
      backTo.current = "Single";
      change({ executors: [], ...next[0] });
    } else {
      backTo.current = `model-${Math.min(i, next.length - 1)}`;
      change({ executors: next });
    }
  }
  function executorRow({ executor, effort }, i) {
    const item = lookup(executor),
      name = item
        ? modelName(executor, item)
        : catalog
          ? `Unavailable: ${executor}`
          : executor,
      provider = item ? `, ${item.name}` : "",
      disabled = blocked || !catalog;
    return h(
      "div",
      { className: "ho-executor", key: executor },
      h(
        "button",
        {
          type: "button",
          "aria-label": `Change ${name}${provider}`,
          "data-route-focus": `model-${i}`,
          title: routeId(item) || executor,
          disabled,
          onClick: () => openRoute(i, `model-${i}`, "Select executor"),
        },
        h(
          "span",
          null,
          h("b", null, name),
          item &&
            h(
              "small",
              null,
              item.name,
              !item.efforts.includes(effort) &&
                ` · Unavailable effort: ${caps(effort)}`,
            ),
        ),
        icon("down"),
      ),
      h(
        "button",
        {
          type: "button",
          className: "ho-dial",
          "aria-label": `${name} effort: ${caps(effort)}${provider}`,
          "data-route-focus": `effort-${i}`,
          disabled: disabled || !item,
          onClick: () =>
            openRoute(i, `effort-${i}`, "Effort · " + name, "effort"),
        },
        caps(effort),
        icon("down"),
      ),
      h(
        "button",
        {
          type: "button",
          className: "ho-remove",
          "aria-label": `Remove ${name}${provider}`,
          disabled:
            disabled || (routes.length === 2 && !available(routes[1 - i])),
          onClick: () => removeRoute(i),
        },
        icon("close"),
      ),
    );
  }
  function switchMode(label) {
    const restore =
      previous?.version === state.version && validList(previous.routes);
    if (label === "Multiple" && !restore) return add();
    backTo.current = label;
    change({ executors: label === "Single" ? [] : previous.routes });
  }
  const mode = (label, active, disabled) =>
    h(
      "button",
      {
        type: "button",
        "aria-label": label,
        "aria-pressed": active,
        disabled: blocked || (!active && disabled),
        onClick: active ? undefined : () => switchMode(label),
      },
      label,
    );
  const execution =
    supported &&
    (state.enabled || multiple) &&
    h(
      "div",
      { className: "ho-mode" },
      "Executors",
      h(
        "div",
        { role: "group", "aria-label": "Execution mode" },
        mode(
          "Single",
          !multiple,
          !catalog || (state.enabled && !available(single)),
        ),
        mode("Multiple", multiple, !canAdd),
      ),
    );
  const limit = state.hermes_children,
    limitsAvailable = limit > 0,
    count = Math.min(state.children ?? limit, limit);
  const teamRouting = state.multiple_version === 2;
  const usage = "Each run counts toward usage.";
  const teamHint = teamRouting
    ? "The leader can assign the same or different tasks to one, some or all executors. They can edit files."
    : "Each executor gets the same read-only task.";
  const usageByLimit = teamRouting && state.enabled && limitsAvailable;
  const step = (label, delta, icon) =>
    h(
      "button",
      {
        type: "button",
        "aria-label": label,
        disabled:
          blocked ||
          !limitsAvailable ||
          (delta < 0 ? count <= 1 : count >= limit),
        onClick: () =>
          change({ children: count + delta === limit ? null : count + delta }),
      },
      icon,
    );
  const limitField = h(
    "div",
    { className: "ho-limit" },
    h(
      "div",
      null,
      "Maximum parallel executors",
      h(
        "small",
        null,
        !limitsAvailable
          ? "Limits unavailable"
          : state.children == null
            ? "Hermes default"
            : state.children > limit
              ? `${state.children} limited to ${limit}`
              : `Hermes limit: ${limit}`,
      ),
      limitsAvailable &&
        state.children >= limit &&
        h(
          "button",
          {
            type: "button",
            disabled: blocked,
            onClick: () => change({ children: null }),
          },
          "Use Hermes default",
        ),
    ),
    step("Decrease", -1, "−"),
    h(
      "output",
      { "aria-label": "Maximum parallel executors" },
      limitsAvailable ? count : "—",
    ),
    step("Increase", 1, "+"),
    multiple &&
      h(
        "span",
        { className: "ho-note" },
        !limitsAvailable
          ? "No new tasks can start."
          : teamRouting
            ? `Up to ${count} at a time. ${usage}`
            : `Up to ${count} at a time.`,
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
    activity,
    h(
      "button",
      {
        ref: btn,
        type: "button",
        className: "ho-trigger" + (floating && state.text ? " ho-text" : ""),
        title: state.enabled ? pair : "Orchestrator settings",
        "aria-label": state.enabled
          ? "Orchestrator settings: " + pair
          : "Orchestrator settings",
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
      triggerIcon(bird),
      floating && state.text
        ? h("span", null, pair)
        : state.enabled &&
            multiple &&
            h(
              "span",
              { className: "ho-count", "aria-hidden": true },
              routes.length,
            ),
    ),
    h(
      "div",
      {
        ref: menu,
        role: "dialog",
        popover: "manual",
        className: "ho-panel",
        "aria-label": view?.title || "Orchestrator",
        "data-catalog": !!view && !view.eff,
        onKeyDown: (e) => e.stopPropagation(),
      },
      h(
        "header",
        null,
        view &&
          h(
            "button",
            { type: "button", "aria-label": "Back", onClick: back },
            icon("back"),
          ),
        h("span", { className: "ho-cut" }, view?.title || "Orchestrator"),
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
          icon("close"),
        ),
      ),
      view?.eff
        ? h(
            "div",
            { className: "ho-rows ho-levels", onKeyDown: navigate },
            selectedModel?.efforts.map((level, i, levels) => {
              const selected = selectedEffort === level;
              return h(
                "button",
                {
                  key: level,
                  type: "button",
                  disabled: blocked,
                  autoFocus:
                    selected || (!i && !levels.includes(selectedEffort)),
                  "aria-pressed": selected,
                  onClick: () => {
                    if (!selected && index != null)
                      return editRoute({ effort: level });
                    if (!selected) change({ [view.eff]: level });
                    back();
                  },
                },
                caps(level),
                selected && icon("check"),
              );
            }),
          )
        : view && catalog
          ? h(ModelPicker, {
              catalog,
              exclude: index != null ? used : undefined,
              current: selectedModel,
              leader: view.key === "lead",
              blocked,
              choose: (key) => {
                if (catalog.models[key] === selectedModel) return back();
                if (index != null) {
                  const { efforts } = catalog.models[key];
                  const effort = efforts.includes(selection?.effort)
                    ? selection.effort
                    : efforts.includes("high")
                      ? "high"
                      : efforts[0];
                  return editRoute({ executor: key, effort });
                }
                change({ [view.key]: key });
                back();
              },
            })
          : h(
              "div",
              null,
              toggle(
                "enabled",
                !state.enabled && multiple
                  ? `Enable for this chat · ${target}`
                  : "Enable for this chat",
              ),
              !state.enabled &&
                h(
                  "div",
                  { className: "ho-foot" },
                  "Only the session model will respond.",
                ),
              h(
                "div",
                { className: "ho-settings" },
                role("Leader", "lead", "lead_effort"),
                execution,
                !multiple && role("Executor", "executor", "effort"),
                multiple && routes.map(executorRow),
                multiple &&
                  h(
                    "button",
                    {
                      type: "button",
                      className: "ho-add",
                      "aria-label": "Add executor",
                      disabled: blocked || !canAdd,
                      onClick: add,
                    },
                    icon("plus"),
                    "Add executor",
                  ),
                multiple &&
                  h(
                    "div",
                    { className: "ho-note" },
                    usageByLimit ? teamHint : `${teamHint} ${usage}`,
                  ),
              ),
              state.enabled && limitField,
              state.enabled && toggle("floating", "Floating control"),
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
              h(
                "button",
                {
                  type: "button",
                  role: "switch",
                  "aria-checked": bird,
                  title: "Use the bird icon in all chats on this device",
                  onClick: () =>
                    setAppearanceError(
                      savePreference("bird", !bird) ? "" : "Bird",
                    ),
                },
                "Bird",
                triggerIcon(true),
              ),
              h(TaskbarSettings, {
                mode: taskbar,
                onChange: (value) =>
                  setAppearanceError(
                    savePreference("taskbar", value) ? "" : "Taskbar",
                  ),
              }),
              appearanceError &&
                h(
                  "div",
                  { role: "alert" },
                  `Could not save ${appearanceError} on this device.`,
                ),
              history &&
                open &&
                h(PersonalSettings, { id, dismiss: dismissClear }),
            ),
      busy && h("p", null, "Wait for the current turn to finish."),
      (catalogError || error) &&
        h("div", { role: "alert" }, catalogError || error),
    ),
  );
}
const activityCss = `
.ho-jobs{width:100%;min-width:0;overflow:hidden;container-type:inline-size;border-bottom:1px solid var(--ui-stroke-secondary);font:inherit;font-size:12px;font-weight:450;line-height:1.42;color:var(--ui-text-primary);--ho-muted:var(--ui-text-secondary);--ho-hover:color-mix(in srgb,currentColor 6%,transparent)}
.ho-jobs button{font:inherit;color:inherit;text-align:left;background:none;border:0;width:100%;display:flex;align-items:center;gap:7px;min-height:32px;padding:5px 11px;cursor:pointer}
.ho-jobs button:hover,.ho-jobs .ho-task[aria-expanded=true]{background:var(--ho-hover)}.ho-jobs button:focus-visible{outline:2px solid var(--ui-accent);outline-offset:-2px}
.ho-jobs svg{flex:none}.ho-jobs time{margin-left:auto;font-size:12px;color:var(--ho-muted);font-variant-numeric:tabular-nums;white-space:nowrap}
.ho-jobs .ho-summary{color:var(--ho-muted);flex-wrap:wrap;row-gap:2px}.ho-summary strong,.ho-highlight{font-weight:610;color:var(--ho-ink)}
.ho-runs{max-height:min(360px,43dvh);overflow:auto;overscroll-behavior:contain;padding:0 5px 5px;scrollbar-width:thin}
.ho-meta{color:var(--ho-muted);margin:0 9px 4px 26px;padding:6px 0 9px;line-height:1.6;border-bottom:1px solid var(--ui-stroke-secondary);overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.ho-notice{display:flex;gap:6px;margin-top:6px;color:var(--ui-text-primary)}.ho-notice svg{margin-top:2px}.ho-meta strong{font-weight:550;color:var(--ui-text-primary)}
.ho-pair,.ho-line{display:flex;align-items:center;flex-wrap:wrap;gap:2px 6px}.ho-pair{color:var(--ui-text-primary);margin-bottom:2px}.ho-line{justify-content:space-between}
.ho-status span{white-space:nowrap}.ho-jobs .ho-summary{min-height:34px}
.ho-jobs .ho-task{padding:6px 9px 6px 23px;font-size:13px;border-radius:7px}.ho-task > span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.ho-task small{display:block;font-size:11.5px;overflow:hidden;text-overflow:ellipsis;color:var(--ho-muted)}
.ho-task[data-state=completed],.ho-task[data-state=queued]{color:var(--ho-muted)}.ho-task[data-state=completed] svg:first-child{color:var(--ui-green,var(--ho-muted))}.ho-task[data-state=running] svg:first-child{color:var(--ho-ink)} .ho-jobs :is([data-state=warning],[data-state=stopping],[data-state=interrupted]) :is(svg:first-child,small),.ho-status :is([data-state=warning],[data-state=stopping],[data-state=interrupted]){color:var(--ui-status-warning,var(--ho-muted))}
.ho-task[data-state=failed] :is(svg:first-child,small),.ho-status [data-state=failed]{color:var(--ui-red,var(--ui-text-primary))}
.ho-jobs .ho-filter{width:auto;padding:4px 7px;margin-left:19px;color:var(--ho-ink);border-radius:8px;font-weight:540}.ho-filter>span{display:flex;align-items:center;gap:6px}.ho-jobs .ho-filter[aria-pressed=true]{background:var(--ho-tint)}
.ho-batch{border-top:1px solid var(--ui-stroke-secondary)}.ho-batch>button{font-weight:600;flex-wrap:wrap}.ho-batch .ho-cut{max-width:60%}.ho-batch .ho-status{font-weight:450;color:var(--ho-muted)}
.ho-detail{margin:3px 10px 7px 44px;border-bottom:1px solid var(--ui-stroke-secondary);padding:4px 0 8px;overflow-wrap:anywhere;white-space:pre-wrap;color:var(--ho-muted);user-select:text}
.ho-detail .ho-tools{display:flex;flex-wrap:wrap;gap:4px;align-items:center;margin-block:3px;color:var(--ho-ink)}.ho-detail button{min-height:30px;width:auto;border-radius:6px;padding:4px 6px}.ho-detail button[aria-pressed=true]{background:var(--ho-tint)}.ho-detail button:disabled{opacity:.6;cursor:default}.ho-detail strong{color:var(--ui-text-primary);font-weight:600;margin-right:auto}.ho-detail time{margin-left:0;margin-right:10px;font-size:11px}
.ho-stop{margin-left:auto;color:var(--ui-status-warning,var(--ui-text-primary))}.ho-stop button{width:auto;min-height:30px;border-radius:7px;padding:4px 7px;margin-left:auto}.ho-jobs [role=alert]{padding-block:6px;color:var(--ui-red,var(--ui-text-primary))}
@container (max-width:610px){.ho-jobs .ho-filter{margin-left:3px}.ho-detail{margin-left:16px}.ho-jobs .ho-status{flex-basis:100%;order:5;padding-left:20px;font-size:11.5px}.ho-jobs .ho-task{padding-left:10px}.ho-meta{margin-inline:10px 8px}.ho-pair{font-size:11.5px}.ho-jobs button,.ho-jobs .ho-summary{min-height:44px}.ho-runs{max-height:min(350px,41dvh)}}
@media(pointer:coarse){.ho-jobs button,.ho-jobs .ho-summary{min-height:44px}}
`;
const runningJob = (job) =>
  job.items.length > 0 && ["running", "stopping"].includes(job.state);
const receipt = (job) => ["receipt", "uncertain"].includes(job.availability);
const reused = (job) =>
  job.items.length > 0 &&
  !runningJob(job) &&
  Number.isFinite(job.reused_age_ms) &&
  job.reused_age_ms >= 0;
function historyLabel(job) {
  if (reused(job))
    return `Reused · ${duration(job.reused_age_ms).replace(/m 0s$/, "m")} ago`;
  if (job.availability === "summary_only") return "Summary only";
  if (job.availability === "receipt") return "Receipt only";
  if (job.availability === "uncertain") return "Outcome unknown";
  return "";
}
function Receipt({ job }) {
  const finished = job.availability === "receipt";
  return h(
    "div",
    { className: "ho-meta" },
    h(
      "strong",
      null,
      finished
        ? "Batch finished · Results unavailable"
        : "Completion not confirmed",
    ),
    h(
      "div",
      null,
      finished
        ? "Only the receipt remains. Counts and duration are unavailable."
        : "The gateway stopped before the outcome was recorded. Check your files before retrying.",
      " No tasks were resubmitted.",
    ),
  );
}
const endTime = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const moving = (task) => ["running", "stopping"].includes(task.state);
function duration(ms) {
  if (!Number.isFinite(ms)) return "—";
  const s = Math.floor(Math.max(0, ms) / 1000),
    m = Math.floor(s / 60);
  return m >= 60
    ? `${Math.floor(m / 60)}h ${m % 60}m`
    : `${m ? m + "m " : ""}${s % 60}s`;
}
function marker(kind) {
  const paths = {
    open: "m5 9 7 7 7-7",
    closed: "m9 5 7 7-7 7",
    running: "M20 12a8 8 0 1 1-8-8l3 1M12 10v4m-2-2h4",
    archive: "M3 4h18v4H3zM5 8v12h14V8M10 12h4",
    queued: "M12 3a9 9 0 1 1-.1 0M12 7v5l3 2",
    completed: "m4 12 5 5L20 6",
    stopping: "M6 6h12v12H6Z",
    warning: "M12 3 2 20h20ZM12 9v4m0 3v.2",
    failed: "M12 3a9 9 0 1 1-.1 0M9 9l6 6m0-6-6 6",
    route:
      "M5 9a3 3 0 1 1 0-6 3 3 0 1 1 0 6Zm14 12a3 3 0 1 1 0-6 3 3 0 1 1 0 6ZM8 6h8a3 3 0 1 1 0 6H8a3 3 0 1 0 0 6h8",
  };
  return h(
    "svg",
    {
      viewBox: "0 0 24 24",
      width: 14,
      height: 14,
      "aria-hidden": true,
      fill: "none",
      stroke: "currentColor",
      strokeWidth: 1.8,
      strokeLinecap: "round",
      strokeLinejoin: "round",
    },
    h("path", { d: paths[kind] || "M6 6l12 12M18 6 6 18" }),
  );
}
const arrow = (open) => marker(open ? "open" : "closed");
function activityRequest(id, params = {}) {
  return host
    .request("plugin.hermes-orchestrator.activity", {
      session_id: id,
      ...params,
    })
    .then((result) => {
      if (!result || (result.error && !("goal" in result)))
        throw Error("Activity unavailable");
      return result;
    });
}
// Only terminal states prove an outcome on older gateways. Never promote
// a batch's legacy `completed` or `ok` fields to a count of successes.
const outcomes = ["completed", "failed", "warning", "cancelled", "interrupted"];
function metrics(job) {
  if (job.summary) return job.summary;
  const count = (key) => job.items.filter((t) => t.state === key).length;
  return {
    counts: Object.fromEntries(outcomes.map((key) => [key, count(key)])),
    running: count("running"),
    stopping: count("stopping"),
    queued: count("queued"),
    total: job.items.length,
    elapsed_ms: job.elapsed_ms,
    route: job,
    limit: job.limit,
  };
}
function progress(rows) {
  const total = rows.reduce((n, row) => n + row.total, 0);
  const done = rows.reduce(
    (n, row) => n + outcomes.reduce((sum, key) => sum + row.counts[key], 0),
    0,
  );
  return `${done}/${total}`;
}
function summary(rows, live, leader, age, expanded, label) {
  const count = (key) =>
    rows.reduce(
      (n, row) => n + (outcomes.includes(key) ? row.counts[key] : row[key]),
      0,
    );
  const number = (key, label = key) =>
    count(key) &&
    h("span", { key, "data-state": key }, `${count(key)} ${label}`);
  const parts = [
    label,
    leader && "Leader working",
    live && number("running"),
    live && number("stopping"),
    live && number("queued"),
    !live &&
      (expanded || (!count("warning") && !count("failed"))) &&
      number("completed", "succeeded"),
    number("failed"),
    number("warning", count("warning") === 1 ? "warning" : "warnings"),
    number("cancelled"),
    number("interrupted"),
    live && Number.isFinite(age) && `Last activity ${duration(age)} ago`,
  ].filter(Boolean);
  return parts.flatMap((part, i) => (i ? [" · ", part] : [part]));
}
function tool(label, onClick, attrs = {}) {
  return h("button", { type: "button", onClick, ...attrs }, label);
}
function Prompt({ data, queued }) {
  const [full, expand] = useState(false),
    [copy, caption] = useState("Copy");
  const text = queued ? data.goal : data.prompt || data.goal;
  async function save() {
    try {
      await writeClipboardText(text);
      caption("Copied");
    } catch {
      caption("Copy failed");
    }
  }
  return h(
    "div",
    null,
    h(
      "div",
      { className: "ho-tools" },
      h("strong", null, queued ? "Queued task" : "Prompt"),
      text &&
        tool(full ? "Show less" : "Show full prompt", () => expand(!full), {
          "aria-expanded": full,
        }),
      text && tool(copy, save, { "aria-label": "Copy" }),
    ),
    full
      ? text
      : data.goal
        ? data.goal.slice(0, 160) + (data.goal.length > 160 ? "…" : "")
        : "Prompt unavailable",
  );
}
function StopAction({ id, job, task, refresh, onAsk, hasDetail }) {
  const [phase, set] = useState("idle"),
    asking = phase === "confirm",
    pending = phase === "pending",
    requested = phase === "requested",
    trigger = useRef(null),
    keep = useRef(null),
    restore = useRef(false);
  const label = task ? "Stop task" : "Cancel batch";
  useEffect(() => {
    if (asking && hasDetail) set("idle");
  }, [asking, hasDetail]);
  useLayoutEffect(() => {
    if (asking) keep.current?.focus();
    else if (restore.current) {
      trigger.current?.focus();
      restore.current = false;
    }
  }, [phase]);
  function dismiss() {
    restore.current = true;
    set("idle");
  }
  async function stop() {
    set("pending");
    try {
      const reply = await activityRequest(id, {
        job_id: job.job_id,
        ...(task
          ? { action: "stop", index: task.index }
          : { action: "cancel" }),
      });
      if (reply.error || reply.ok === false) throw Error();
      set("requested");
    } catch {
      restore.current = true;
      set("error");
    } finally {
      refresh();
    }
  }
  if (asking)
    return h(
      "div",
      {
        className: "ho-confirm",
        role: "group",
        "aria-label": "Confirm stop",
        onKeyDown: (e) => {
          if (e.key === "Escape") {
            e.stopPropagation();
            e.preventDefault();
            dismiss();
          }
        },
      },
      h(
        "span",
        null,
        task
          ? "Stop this task? Changes won’t be undone."
          : "Cancel all unfinished tasks? Queued tasks won’t start. Changes won’t be undone.",
      ),
      tool("Keep running", dismiss, {
        ref: keep,
      }),
      tool(label, stop),
    );
  return h(
    "div",
    { className: "ho-stop" },
    tool(
      requested ? "Stop requested" : label,
      () => {
        onAsk?.();
        set("confirm");
      },
      {
        ref: trigger,
        disabled: pending || requested,
      },
    ),
    phase === "error" &&
      h(
        "div",
        { role: "alert" },
        "Stop request failed. No stop was confirmed. Check activity, then try again.",
      ),
  );
}
// Never render private context, reasoning, tool arguments or raw tool results.
// Only display the native activity sequence and the adapter's public task/result.
function resultText(data) {
  return [data?.warning || data?.error, data?.output]
    .filter(Boolean)
    .join("\n");
}
function SessionView({ id, scope, data }) {
  const { subagent_id, child_session_id } = data;
  const session = useQuery(
    {
      queryKey: [
        "hermes-orchestrator",
        id,
        scope,
        "session",
        subagent_id,
        child_session_id,
      ],
      gcTime: 0,
      retry: false,
      queryFn: async ({ queryKey, signal }) => {
        const last = queryClient.getQueryData(queryKey);
        const page = await host.request("session.transcript", {
          session_id: id,
          subagent_id,
          limit: 100,
          ...(last?.cursor ? { cursor: last.cursor } : {}),
        });
        if (
          signal.aborted ||
          !page?.available ||
          page.subagent_id !== subagent_id ||
          page.child_session_id !== child_session_id ||
          !Array.isArray(page.rows)
        )
          throw Error("Session unavailable");
        const rows = page.reset || !last?.cursor ? [] : [...last.rows];
        for (const row of page.rows) {
          if (row.row_kind !== "message") continue;
          if (row.role === "tool")
            rows.push(`Tool · ${row.name || "Tool call"}`);
          if (row.role === "assistant" && row.text)
            rows.push("Assistant response");
        }
        return {
          rows: rows.slice(-100),
          cursor: page.next_cursor,
          more:
            page.running || (page.rows.length === 100 && !!page.next_cursor),
        };
      },
      refetchInterval: (q) => (q.state.data?.more ? 3000 : false),
    },
    queryClient,
  );
  if (session.isError)
    return h("span", { role: "alert" }, "Hermes session unavailable.");
  return h(
    "div",
    null,
    h("strong", null, "Hermes session"),
    h("div", null, data.goal),
    session.data
      ? session.data.rows.map((line, i) => h("div", { key: i }, line))
      : "Loading…",
    resultText(data) && h("div", null, resultText(data)),
  );
}
function Detail({ id, job, task, age, refresh, scope, identity }) {
  const [tab, select] = useState("");
  const queued = task.state === "queued",
    external = (task.route?.executor ?? job.executor) === "neon",
    active = moving(task);
  const { data, isError } = useQuery(
    {
      queryKey: [
        "hermes-orchestrator",
        id,
        scope,
        job.job_id,
        task.index,
        task.state,
        task.subagent_id,
        task.child_session_id,
      ],
      queryFn: async () => {
        const detail = await activityRequest(id, {
          job_id: job.job_id,
          index: task.index,
          action: "detail",
        });
        // A failed review may carry an unverified candidate, not a usable answer.
        return ["completed", "warning"].includes(task.state) &&
          detail.code !== "review_required"
          ? detail
          : { ...detail, output: "" };
      },
      gcTime: 0,
      retry: false,
      refetchInterval: active && tab === "view" ? 4000 : false,
    },
    queryClient,
  );
  const linked =
    !external &&
    !isError &&
    !!task.subagent_id &&
    !!task.child_session_id &&
    data?.subagent_id === task.subagent_id &&
    data?.child_session_id === task.child_session_id;
  const choose = (key, label) =>
    tool(label, () => select(tab === key ? "" : key), {
      "aria-pressed": tab === key,
    });
  let content = queued
    ? "Waiting for a slot. Not started."
    : task.state === "stopping"
      ? "Waiting for the executor to stop."
      : active
        ? `Running for ${duration(task.elapsed_ms + age)} · Last activity ${duration(task.activity_ms + age)} ago`
        : resultText(data) || caps(task.state);
  if (task.state === "cancelled" && task.started === false)
    content = "Cancelled before starting. No executor ran.";
  if (tab === "prompt" && data) content = h(Prompt, { data, queued });
  if (tab === "view" && data)
    content = linked
      ? h(SessionView, { id, scope, data })
      : h(
          "div",
          null,
          h(
            "strong",
            null,
            external ? "Antigravity CLI · Activity" : "Activity",
          ),
          data.events?.map((event, i) =>
            h(
              "div",
              { key: i },
              h("time", null, duration(event.elapsed_ms)),
              event.stage,
            ),
          ),
          resultText(data) || (!data.events?.length && "No activity recorded."),
        );
  if (isError)
    content = h("span", { role: "alert" }, "Task details unavailable.");
  else if (tab && !data) content = "Loading…";
  const area = useRef(null);
  useLayoutEffect(() => {
    const node = area.current,
      box = node.closest(".ho-runs"),
      bounds = box.getBoundingClientRect(),
      top = node.previousElementSibling.getBoundingClientRect().top;
    const delta = node.getBoundingClientRect().bottom - bounds.bottom + 6;
    if (delta > 0 || top < bounds.top)
      box.scrollTop += Math.min(top - bounds.top, delta > 0 ? delta : 0);
  }, [tab, data, task.state]);
  return h(
    "div",
    { className: "ho-detail", ref: area },
    identity && h("div", null, identity),
    h(
      "div",
      { className: "ho-tools" },
      !queued && choose("view", linked ? "View session" : "View activity"),
      choose("prompt", queued ? "Task" : "Prompt"),
      (queued || task.state === "running") &&
        h(StopAction, { id, job, task, refresh }),
    ),
    task.stop_requested &&
      task.state === "completed" &&
      h("div", null, "Succeeded after the stop request."),
    content,
  );
}
function TaskList({ job, age, ...props }) {
  const [selected, select] = useState(null),
    [issues, filter] = useState(false);
  const attention = job.items.filter((t) =>
    ["warning", "failed"].includes(t.state),
  );
  if (receipt(job)) return h(Receipt, { job });
  const { route, limit, peak, queued_initial } = metrics(job);
  const label = (model, level) =>
    [model === "neon" ? "Gemini 4 Neon" : model, level && caps(level)]
      .filter(Boolean)
      .join(" · ");
  return h(
    "div",
    null,
    h(
      "div",
      { className: "ho-meta" },
      route?.lead &&
        route.executor &&
        h(
          "div",
          { className: "ho-pair" },
          h("span", null, label(route.lead, route.lead_effort)),
          " → ",
          h(
            "span",
            null,
            route.executor === "Multiple" && !route.effort
              ? `${job.total} executors`
              : label(route.executor, route.effort),
          ),
        ),
      h(
        "div",
        { className: "ho-line" },
        h(
          "span",
          null,
          Number.isInteger(peak)
            ? `Peak ${peak} of ${limit}`
            : Number.isInteger(limit) && `Limit ${limit}`,
          Number.isInteger(queued_initial) &&
            ` · ${queued_initial} initially queued`,
        ),
        props.history &&
          runningJob(job) &&
          job.items.some((t) => ["running", "queued"].includes(t.state)) &&
          h(StopAction, {
            id: props.id,
            job,
            refresh: props.refresh,
            onAsk: () => select(null),
            hasDetail: selected !== null,
          }),
      ),
      !runningJob(job) &&
        job.summary?.stop_requested &&
        h(
          "div",
          { className: "ho-notice" },
          job.items.some(
            (t) =>
              t.stop_requested && ["completed", "warning"].includes(t.state),
          )
            ? "Some tasks finished before they could stop."
            : "Stop requested. Completed results were kept.",
        ),
      props.off &&
        runningJob(job) &&
        h(
          "div",
          { className: "ho-notice" },
          "Orchestrator is off. This batch and its queue will continue.",
        ),
      reused(job) &&
        h(
          "div",
          { className: "ho-notice" },
          "Previous result reused. No new tasks were started.",
        ),
      job.save_failed &&
        h(
          "div",
          { className: "ho-notice", role: "status" },
          "Summary not saved. This batch’s results are unchanged.",
        ),
      job.availability === "summary_only" &&
        h(
          "div",
          { className: "ho-notice" },
          marker("archive"),
          h(
            "span",
            null,
            Number.isFinite(job.ended_at) &&
              `${endTime.format(job.ended_at * 1000)} · `,
            "Task details and outputs are unavailable.",
          ),
        ),
    ),
    attention.length > 0 &&
      tool(
        h(
          "span",
          null,
          icon("filter"),
          issues ? "Show all tasks" : `Needs attention (${attention.length})`,
        ),
        () => {
          select(null);
          filter(!issues);
        },
        { className: "ho-filter", "aria-pressed": issues },
      ),
    (issues && attention.length ? attention : job.items).map((t) => {
      const expanded = selected === t.index;
      const source = t.route && `${t.route.provider} · ${caps(t.route.effort)}`;
      const model = t.route?.model || t.title;
      const title = source ? `${model} · ${source}` : t.title;
      const status =
        t.state === "running"
          ? t.stage || "Running"
          : t.state === "warning"
            ? "Completed with a warning"
            : caps(t.state);
      return h(
        "div",
        {
          key: t.index,
          onKeyDown: (e) => {
            if (expanded && e.key === "Escape") {
              e.stopPropagation();
              select(null);
              e.currentTarget.firstElementChild.focus();
            }
          },
        },
        h(
          "button",
          {
            type: "button",
            className: "ho-task",
            "data-state": t.state,
            "aria-expanded": expanded,
            onClick: () => select(expanded ? null : t.index),
            "aria-label": `${title} · ${status}`,
          },
          marker(t.state),
          h(
            "span",
            { title },
            t.title,
            source && h("small", null, source),
            !["queued", "completed"].includes(t.state) &&
              h("small", null, status),
          ),
          h(
            "time",
            null,
            t.state === "queued"
              ? "Queued"
              : t.started === false
                ? "Not started"
                : t.state === "cancelled" && t.elapsed_ms === 0
                  ? "—"
                  : duration(t.elapsed_ms + (moving(t) ? age : 0)),
          ),
          arrow(expanded),
        ),
        expanded &&
          h(Detail, {
            ...props,
            task: t,
            job,
            age,
            identity: source && title,
          }),
      );
    }),
  );
}
function BatchGroup({ job, age, grouped, ...props }) {
  const live = runningJob(job),
    [show, toggle] = useState(live);
  const row = metrics(job);
  return h(
    "div",
    { className: grouped ? "ho-batch" : undefined },
    grouped &&
      h(
        "button",
        { type: "button", "aria-expanded": show, onClick: () => toggle(!show) },
        arrow(show),
        h(
          "span",
          { className: "ho-cut" },
          `${job.items[0]?.title || "Batch"} · ${job.job_id.slice(0, 6)}`,
        ),
        !receipt(job) && progress([row]),
        h(
          "span",
          { className: "ho-status" },
          receipt(job)
            ? historyLabel(job)
            : summary(
                [row],
                live,
                false,
                job.activity_ms + age,
                show,
                historyLabel(job),
              ),
        ),
        !receipt(job) &&
          h("time", null, duration(row.elapsed_ms + (live ? age : 0))),
      ),
    (!grouped || show) && h(TaskList, { job, age, ...props }),
  );
}
let mountId = 0;
function Activity({ id, busy, history, taskbar, hidden, off }) {
  const [scope] = useState(() => ++mountId),
    [open, toggle] = useState(false),
    [now, tick] = useState(Date.now);
  // Do not assign a job seen outside this turn to a subsequent busy turn.
  const observed = useRef(new Set()),
    leftovers = useRef(new Set());
  const query = useQuery(
    {
      queryKey: ["hermes-orchestrator", id, scope, "activity", history],
      queryFn: async () => {
        const { jobs } = await activityRequest(
          id,
          history ? { history: true } : {},
        );
        if (!Array.isArray(jobs)) throw Error("Invalid activity");
        return jobs.filter(
          (job) =>
            Array.isArray(job.items) &&
            (job.items.length ||
              (history &&
                (receipt(job) ||
                  (job.availability === "summary_only" &&
                    job.summary?.counts)))),
        );
      },
      gcTime: 0,
      retry: false,
      refetchOnWindowFocus: "always",
      refetchInterval: (q) =>
        busy || q.state.data?.some(runningJob) ? 3000 : false,
    },
    queryClient,
  );
  const jobs = query.data || [],
    live = jobs.filter(runningJob),
    current = live[0] || jobs[0];
  useEffect(() => {
    query.refetch();
  }, [busy, query.refetch]);
  useEffect(() => {
    if (!busy) {
      observed.current.clear();
      leftovers.current = new Set(live.map((j) => j.job_id));
      return;
    }
    for (const job of live)
      if (!leftovers.current.has(job.job_id)) observed.current.add(job.job_id);
  }, [busy, query.data]);
  // Busy is not a turn ID. Confirm the active admission once, not on every clock tick.
  const admission =
    busy && !live.length && observed.current.has(current?.job_id)
      ? current?.admission_id
      : null;
  const turn = useQuery(
    {
      queryKey: ["hermes-orchestrator", id, scope, "turn", admission],
      enabled: !!admission,
      gcTime: 0,
      retry: false,
      refetchOnWindowFocus: "always",
      queryFn: async () => {
        const snapshot = await host.request("session.resume", {
          session_id: id,
        });
        return (
          snapshot?.pending?.some(
            (p) => p.admission_id === admission && p.status === "started",
          ) === true
        );
      },
    },
    queryClient,
  );
  const leader = !!admission && !turn.isError && turn.data === true;
  const active = !!live.length || leader;
  // A failed refresh is not evidence that the turn ended.
  const visible =
    taskbar !== "hidden" && (taskbar === "all" || active || query.isError);
  useEffect(() => {
    if (!visible || (!active && !(admission && turn.isPending))) toggle(false);
  }, [visible, active, admission, turn.isPending]);
  useEffect(() => {
    if (!visible || !live.length || query.isError) return;
    const timer = setInterval(() => tick(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [visible, !!live.length, query.isError]);
  if (!visible || (hidden && !live.length)) return null;
  if (query.isError)
    return h(
      "section",
      { className: "ho-jobs", "aria-label": "Orchestration" },
      h("style", null, activityCss),
      tool("Activity unavailable · Refresh", () => query.refetch(), {
        className: "ho-summary",
        "aria-label": "Refresh activity",
        disabled: query.isFetching,
      }),
    );
  if (!current) return null;
  const age = Math.max(0, now - query.dataUpdatedAt),
    rows = (live.length ? live : [current]).map(metrics);
  const elapsed = live.length
    ? Math.max(...rows.map((row) => row.elapsed_ms)) + age
    : rows[0].elapsed_ms;
  const last = live.length
    ? Math.min(...live.map((j) => j.activity_ms)) + age
    : null;
  return h(
    "section",
    {
      className: "ho-jobs",
      "aria-label": "Orchestration",
      onKeyDown: (e) => {
        if (open && e.key === "Escape") {
          e.stopPropagation();
          toggle(false);
          e.currentTarget.querySelector(".ho-summary").focus();
        }
      },
    },
    h("style", null, activityCss),
    h(
      "button",
      {
        type: "button",
        className: "ho-summary",
        "aria-expanded": open,
        onClick: () => toggle(!open),
      },
      arrow(open),
      marker("route"),
      h(
        "strong",
        null,
        `${active ? "Orchestration" : "Previous orchestration"}${receipt(current) ? "" : " " + progress(rows)}`,
      ),
      h(
        "span",
        { className: "ho-status" },
        receipt(current)
          ? historyLabel(current)
          : summary(
              rows,
              !!live.length,
              leader,
              last,
              open,
              historyLabel(current),
            ),
      ),
      !receipt(current) && h("time", null, duration(elapsed)),
    ),
    open &&
      h(
        "div",
        { className: "ho-runs" },
        [...live, ...jobs.filter((j) => !runningJob(j))].map((job) =>
          h(BatchGroup, {
            key: job.job_id,
            grouped: jobs.length > 1,
            job,
            age,
            id,
            scope,
            refresh: query.refetch,
            history,
            off,
          }),
        ),
      ),
  );
}

// Storage events reach other windows, not sibling composers in this one.
const appearanceChanged = "hermes-orchestrator:appearance";
function subscribeAppearance(refresh) {
  window.addEventListener("storage", refresh);
  window.addEventListener(appearanceChanged, refresh);
  return () => {
    window.removeEventListener("storage", refresh);
    window.removeEventListener(appearanceChanged, refresh);
  };
}
export default {
  id: "hermes-orchestrator",
  name: "Hermes Orchestrator",
  register(ctx) {
    const readBird = () => ctx.storage.get("bird", false) === true;
    function readTaskbar() {
      const mode = ctx.storage.get("taskbar", "all");
      return typeof mode === "string" && Object.hasOwn(taskbarModes, mode)
        ? mode
        : "all";
    }
    function savePreference(key, next) {
      ctx.storage.set(key, next);
      if (ctx.storage.get(key, null) !== next) return false;
      window.dispatchEvent(new Event(appearanceChanged));
      return true;
    }
    function Slot() {
      const { sessionId } = useComposerSession();
      const bird = useSyncExternalStore(subscribeAppearance, readBird);
      const taskbar = useSyncExternalStore(subscribeAppearance, readTaskbar);
      return sessionId
        ? h(Control, {
            key: sessionId,
            id: sessionId,
            bird,
            taskbar,
            savePreference,
          })
        : null;
    }
    ctx.register({ id: "route", area: "composer.top", render: Slot });
  },
};
