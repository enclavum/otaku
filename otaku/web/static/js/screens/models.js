/* The model picker: what each role is set to, across the top — writing,
   lore extraction, the story's supervisor, the illustrator's drawing,
   dictation — and, under it, the providers on the left and the models of
   the pressed role's kind from the provider picked; a search finds them
   across every provider. The last role, Settings, puts every provider's
   url and key where the
   models were — one panel, because a model that is missing is fixed on
   the provider side.

   It opens the way the terminal's picker does: on the providers on this
   machine, NOW, with each cloud catalog's rows merged in behind the open
   panel when it answers — on the tab and the provider it was left on.

   An api key's VALUE never arrives on this side, only whether one is
   set. */

import { api } from "../api/index.js";
import { askConfirm, browser, closeAll, footnote, guard, popups, report } from "../kit/browser.js";
import { $, $$, actionButton, element, row, showInStrip, span } from "../kit/dom.js";
import { contextLabel, gigabytes } from "../kit/format.js";
import * as held from "../play/held.js";
import { facts, landed, showFacts } from "../play/shell.js";

/* The roles across the top, in their order: the model each is saved
   under, what its tab calls it, the kind of model it asks, its verbs, and
   what its tab names while none is set for it — the extractor and the
   supervisor asking the writing model then — and, where that is cut
   short, its whole in the tab's tooltip. The supervisor's is the
   story's, there while a story is held; the illustrator's the story's
   where it has one, else the one kept for the stories that name none. */
const _ROLES = [
  { name: "writing", label: "writing", kind: "completion", use: "Use for writing", noneSet: "not set" },
  {
    name: "extraction",
    label: "extractor",
    kind: "completion",
    use: "Use for the extractor",
    unset: "Unset extraction model",
    noneSet: "uses writing",
    noneSetTitle: "uses the writing model",
  },
  {
    name: "supervisor",
    label: "supervisor",
    kind: "completion",
    use: "Use for the supervisor",
    unset: "Unset supervisor model",
    noneSet: "uses writing",
    noneSetTitle: "uses the writing model",
  },
  { name: "illustrator", label: "illustrator", kind: "drawing", use: "Use for the illustrator", noneSet: "not set" },
  {
    name: "dictation",
    label: "dictation",
    kind: "dictation",
    use: "Use for dictation",
    unset: "Unset dictation model",
    noneSet: "not set",
  },
];
const _SETTINGS = "settings";
// A drawing model's second verb, on the Illustrator tab: drawing cards'
// portraits with it; what its detail then says under its name, and the
// tag it carries in the list.
const _USE_FOR_PORTRAITS = "Use for portraits";
const _CHOSEN_FOR_PORTRAITS = "chosen for character card portraits";
const _PORTRAITS_TAG = "portraits";
// The providers' groups, in the panel's order (`groupOf`), and each one's
// short form, up its spine where the whole word is longer than its rows:
// three letters fit beside one row.
const _GROUPS = ["local", "drawing", "generic", "cloud"];
const _GROUP_SHORT = { local: "loc", drawing: "drw", generic: "gen", cloud: "cld" };
// Each group's name fitted again as its rows change height (`fitGroupName`).
const _groupRows = new ResizeObserver((seen) => {
  for (const each of seen) fitGroupName(each.target.closest(".otk-pgrp"));
});

// The tab a caller opens the picker on, as the role it now is: an agent's
// own among them, from its slot in the Agents tab (`tools.modelSlot`). A
// bare opening, "models", is on the tab it was left on (`openingRole`).
const _OPENED_ON = {
  dictation: "dictation",
  providers: _SETTINGS,
  extraction: "extraction",
  supervisor: "supervisor",
  illustrator: "illustrator",
  // from a card's window: the Illustrator tab, on what portraits are drawn with
  portraits: "illustrator",
};

export async function openModels(answered = "", tab = "models") {
  const popup = popups.get("/model");
  /* One opening at a time: a catalog can take seconds, so a picker
     closed and reopened inside that window has TWO openings in flight —
     and the older one's answers must not rebuild the newer's panel. */
  const epoch = ++_opening;
  const body = $(".otk-panel__body--models", popup);
  const kept = readKept();
  const story = held.story();
  // `role`: the role pressed; `provider`: the provider picked, by id;
  // `picked`: the row the reader was on, by kind
  // `drawingAsks`: what each drawing model's engine is asked this
  // opening, by spec — once, its answer kept in `_drawingFacts`
  const state = {
    popup,
    body,
    panel: null,
    role: openingRole(tab, kept, story),
    provider: null,
    picked: {},
    drawingAsks: new Map(),
  };
  state.story = story;
  // what this opening wires beside the kit, unwired by the next
  _wiring?.abort();
  _wiring = new AbortController();
  state.signal = _wiring.signal;
  // on a narrow window the detail is a page over the lists; this leaves it
  $("[data-detail-back]", body).onclick = () => delete body.dataset.detailOpen;
  /* The roles first, their models known before any provider is asked:
     the panel opens on them as the last opening left them for this story,
     at once — else once the app has read them, a moment, so its tabs
     never open empty — then as the app reads them now. The modal keeps
     further clicks from queueing screens behind it. */
  const reading = Promise.all([
    api.app.get(),
    state.story === null ? null : api.stories.settings.get(state.story, "supervisor"),
    state.story === null ? null : api.stories.settings.get(state.story, "illustrator"),
  ]);
  if (_roles?.story === state.story) state.panel = { ..._roles, providers: [] };
  else {
    const [app, supervisor, illustrator] = await reading;
    if (epoch !== _opening) return;
    state.panel = { ...rolesOf(app, supervisor, illustrator), story: state.story, providers: [] };
  }
  if (!popup.open) popup.showModal();
  drawRoles(state);
  const [app, supervisor, illustrator] = await reading;
  if (epoch !== _opening) return;
  /* Every provider as its last listing left it, in otaku's memory and
     asking nobody (`probe: false`), drawn at once — then each asked
     again behind the open panel, the engines here and the catalogs at
     their own pace, its rows drawn again only where they changed. Right
     after otaku starts nothing is known yet: the panel waits for the
     engines here then, as it always did, rather than drawing them all
     as loading. */
  const [known, machine] = await Promise.all([api.providers.list({ probe: false }), api.app.machine.get()]);
  if (epoch !== _opening) return;
  state.panel = {
    ...rolesOf(app, supervisor, illustrator),
    story: state.story,
    providers: known.providers.map(providerOf),
    phasesLeft: _PHASES.length,
  };
  drawRoles(state);
  const asking = _PHASES.map((scope) => api.providers.list({ scope }));
  const isLocalUnknown = state.panel.providers.some(
    (provider) => provider.configured && provider.locality === "local" && !provider.connected,
  );
  if (isLocalUnknown) {
    const local = await asking[0].catch(() => null);
    if (epoch !== _opening) return;
    if (local) mergeListing(state, local);
  }
  $("[data-memory]", popup).textContent = machine.memory || "";
  watchMemory(popup);
  state.view = modelsView(state);
  // opened for portraits: on the model they are drawn with, the illustration one where none is kept
  const portraits = tab === "portraits" ? state.panel.portraits || state.panel.illustration : "";
  if (portraits) state.picked.drawing = portraits;
  press(state, state.role, answered, portraits ? splitSpec(portraits)[0] : kept.provider);
  // the phases not merged yet, each as it answers; one that could not be
  // asked adds nothing — the rows stand, and the heartbeat says if otaku
  // itself is gone
  _PHASES.forEach((scope, i) => {
    if (i === 0 && isLocalUnknown) return;
    asking[i].then(
      guard((listing) => {
        if (!popup.open || epoch !== _opening) return;
        if (mergeListing(state, listing)) redraw(state);
      }),
      () => {
        if (epoch === _opening) state.panel.phasesLeft -= 1;
      },
    );
  });
}

/** A provider listing merged into the panel, in the panel's own order:
    every listing names every provider, each marked `asked`, so a
    provider's row is the one from the listing that asked it. Whether
    any row came out other than it stood — a redraw is owed only then. */
function mergeListing(state, listing) {
  const mine = new Map(state.panel.providers.map((entry) => [entry.id, entry]));
  const providers = listing.providers.map((entry) =>
    entry.asked ? providerOf(entry) : (mine.get(entry.id) ?? providerOf(entry)),
  );
  const isChanged = providers.some((entry) => sameness(entry) !== sameness(mine.get(entry.id)));
  state.panel = { ...state.panel, providers, phasesLeft: state.panel.phasesLeft - 1 };
  return isChanged;
}

/** What of a provider's row the panel draws, as one string: two rows
    alike draw alike. */
function sameness(entry) {
  if (!entry) return "";
  const models = entry.models.map((model) => [model.name, model.state, model.size, model.max_context_loaded, model.max_context_catalogue]);
  return JSON.stringify([entry.configured, entry.connected, entry.url, entry.key_source, entry.failure ?? null, models]);
}

/** The role the picker opens on: the one its opener names, else the one
    it was left on where the story held still has it, else writing. */
function openingRole(tab, kept, story) {
  if (tab !== "models") return _OPENED_ON[tab] ?? "writing";
  const roles = _ROLES.filter((role) => role.name !== "supervisor" || story !== null).map((role) => role.name);
  return [...roles, _SETTINGS].includes(kept.role) ? kept.role : "writing";
}

/** The tab and the provider the picker was last left on, as this browser
    keeps them; nothing where it keeps nothing. */
function readKept() {
  try {
    const kept = JSON.parse(localStorage.getItem(_KEPT) ?? "{}");
    return kept && typeof kept === "object" ? kept : {};
  } catch {
    return {};
  }
}

function keepPicks(state) {
  try {
    localStorage.setItem(_KEPT, JSON.stringify({ role: state.role, provider: state.provider }));
  } catch {
    // a browser that keeps nothing opens on writing
  }
}

// The opening `openModels` is on — bumped per call, so an answer that
// arrives for a superseded one is recognised and dropped.
let _opening = 0;
let _wiring = null;
// What each role was set to when the picker last drew them, and for
// which story: what the next opening draws before it asks.
let _roles = null;
// The two listings that ask the providers, the engines here first.
const _PHASES = ["local", "cloud"];
// What each drawing model's engine last said of it, by spec: its detail
// drawn at once from it (`drawingDetail`).
const _drawingFacts = new Map();
// Where this browser keeps the tab and provider the picker was left on,
// as the dossier keeps its picks.
const _KEPT = "otaku-models";

// How often the gauge is re-read while the picker is open: loading a
// model fills a machine while the reader watches, so the figure moves.
const _MEMORY_MS = 1000;

let _gauge = 0;

function watchMemory(popup) {
  /* Its own read: the picker's inventory costs every provider a probe,
     this costs a syscall. One timer at a time, dying with the panel, so
     a closed picker asks nothing. */
  clearInterval(_gauge);
  const slot = $("[data-memory]", popup);
  _gauge = setInterval(async () => {
    if (!popup.open) return clearInterval(_gauge);
    /* A gauge is not worth an error. Every other floating promise here
       goes through `guard`, which SAYS what failed; nobody asked for
       this one, so a tick that cannot be answered leaves the last figure
       standing and the next tick tries again. */
    let memory = "";
    try {
      ({ memory } = await api.app.machine.get());
    } catch {
      return;
    }
    // Only while it is still up: a read in flight when the panel closed
    // must not write into a slot the next screen is using.
    if (popup.open) slot.textContent = memory || "";
  }, _MEMORY_MS);
}

// ---------- the roles ----------

/** The roles across the top, each with the model it is set to and that
    model's provider — the supervisor's while a story is held — its name
    held to a length and the whole of it in the tab's tooltip; the roles
    scroll sideways where they outrun the band, Settings standing fixed at
    its right. */
function drawRoles(state) {
  if (state.panel) _roles = { ...state.panel, providers: undefined };
  const roles = _ROLES.filter((role) => role.name !== "supervisor" || state.story !== null);
  const buttons = roles.map((role) => {
    const button = element("button", "otk-inuse__role");
    button.type = "button";
    button.dataset.role = role.name;
    const [provider, name] = splitSpec(state.panel?.[role.name] ?? "");
    // none set, said once the roles are known
    const model = name || (state.panel ? (role.noneSet ?? "") : "");
    button.append(span("otk-inuse__who", role.label), span("otk-inuse__model", model), span("otk-inuse__prov", provider));
    button.title = name ? `${provider}/${name}` : (role.noneSetTitle ?? model);
    button.onclick = () => press(state, role.name);
    return button;
  });
  const scroll = span("otk-inuse__roles");
  scroll.append(...buttons);
  const settings = element("button", "otk-inuse__role otk-inuse__role--settings");
  settings.type = "button";
  settings.dataset.role = _SETTINGS;
  settings.append(span("otk-inuse__who", _SETTINGS));
  settings.onclick = () => press(state, _SETTINGS);
  // drawn again where the reader had scrolled them to
  const was = $(".otk-inuse__roles", state.popup)?.scrollLeft ?? 0;
  $("[data-roles]", state.popup).replaceChildren(scroll, settings);
  scroll.scrollLeft = was;
  for (const button of $$(".otk-inuse__role", state.popup)) {
    button.setAttribute("aria-pressed", String(button.dataset.role === state.role));
  }
  // the pressed role whole, clear of the fade at the strip's end (its padding)
  const pressed = $('.otk-inuse__role[aria-pressed="true"]', scroll);
  if (pressed) showInStrip(pressed, scroll, parseFloat(getComputedStyle(scroll).paddingRight) || 0);
}

/** A role pressed: the kind of model the columns list is its, `provider`
    picked where the role lists it — else the provider of the model it is
    set to — and that model's row the one the list stands on. */
function press(state, roleName, notice = "", provider = null) {
  state.role = roleName;
  delete state.body.dataset.detailOpen;
  delete state.body.dataset.page;
  const isSettings = roleName === _SETTINGS;
  const kind = isSettings ? _SETTINGS : roleOf(state).kind;
  state.body.dataset.kind = kind === "completion" ? "writing" : kind;
  $("[data-model-detail]", state.popup).hidden = isSettings;
  $("[data-settings]", state.popup).hidden = !isSettings;
  const listed = providersOf(state);
  const isListed = (id) => listed.some((entry) => entry.id === id);
  const [own] = isSettings ? [] : splitSpec(state.panel[roleName]);
  if (provider && isListed(provider)) state.provider = provider;
  else if (own && isListed(own)) state.provider = own;
  // the provider picked is one the role lists
  if (!isListed(state.provider)) {
    state.provider = listed.find((entry) => entry.connected)?.id ?? listed[0]?.id ?? null;
  }
  keepPicks(state);
  redraw(state, notice);
  // Settings opens on the provider picked
  if (isSettings) requestAnimationFrame(() => scrollToSettings(state, state.provider, { isInstant: true }));
}

/** Everything drawn again on the panel as it stands: the roles, the
    providers, and the models of the pressed role's kind — or every
    provider's settings. */
function redraw(state, notice = "") {
  drawRoles(state);
  drawProviders(state);
  if (state.role === _SETTINGS) {
    drawSettings(state, notice);
    return;
  }
  state.view.replace(rowsOf(state), (entry) => specOf(entry) === home(state));
  footnoteModels(state, notice);
}

const roleOf = (state) => _ROLES.find((role) => role.name === state.role);

/** The providers the pressed role lists: those that can serve its kind of
    model (`kinds`) — every one on Settings, where each provider's url and
    key stand. */
function providersOf(state) {
  if (state.role === _SETTINGS) return state.panel.providers;
  const kind = roleOf(state).kind;
  return state.panel.providers.filter((provider) => provider.kinds.includes(kind));
}

// ---------- the providers ----------

/** The providers the pressed role lists (`providersOf`), in the registry's
    order (`providers.registry.ALL_CLIENTS`), the terminal's picker's: each
    with its lamp, where it runs or why it did not answer, and how many
    models of the pressed role's kind it holds. */
function drawProviders(state) {
  /* The providers the pressed role lists, in their groups (`groupOf`) in
     the panel's order, each group's name up a spine beside its rows; each
     row its lamp, its name, where it runs — its address, "loading" while
     it is asked, "not set up" without one — and how many of the role's
     models it lists. */
  const kind = state.role === _SETTINGS ? null : roleOf(state).kind;
  const rows = new Map(_GROUPS.map((group) => [group, []]));
  for (const provider of providersOf(state)) {
    const item = element("button", "otk-prov");
    item.type = "button";
    item.dataset.provider = provider.id;
    if (provider.id === state.provider) item.setAttribute("aria-selected", "true");
    const status = statusOf(state, provider);
    const where = !provider.configured || !provider.url ? "not set up" : status.dot === "otk-dot--load" ? status.words : addressOf(provider.url);
    const text = element("span", "otk-prov__text");
    text.append(span("otk-prov__name", provider.label), span("otk-prov__sub", where));
    if (provider.failure) item.title = provider.failure;
    // how many it lists: "…" while it is asked, a dash where it says none
    const count = !provider.connected ? (status.dot === "otk-dot--load" ? "…" : "–") : String(ofKind(provider, kind).length);
    item.append(element("span", `otk-dot ${status.dot}`.trim()), text, span("otk-prov__count", count));
    item.onclick = () => pickProvider(state, provider.id);
    rows.get(groupOf(provider)).push(item);
  }
  const groups = [...rows].filter(([, items]) => items.length).map(([group, items]) => {
    const spine = span("otk-pgrp__spine");
    spine.append(span("otk-pgrp__name", group));
    const list = element("div", "otk-pgrp__rows");
    list.append(...items);
    const box = element("div", "otk-pgrp");
    box.dataset.group = group;
    box.append(spine, list);
    return box;
  });
  $("[data-providers]", state.popup).replaceChildren(...groups);
  _groupRows.disconnect();
  for (const box of groups) _groupRows.observe($(".otk-pgrp__rows", box));
}

/** A group's name up its spine, whole where it is no longer than the
    group's rows are tall, else its short form; nothing done while the
    group is not shown. */
function fitGroupName(box) {
  const rows = $(".otk-pgrp__rows", box);
  const name = $(".otk-pgrp__name", box);
  if (!rows?.offsetHeight || !name) return;
  const group = box.dataset.group;
  name.textContent = group;
  const spine = getComputedStyle($(".otk-pgrp__spine", box));
  const room = rows.offsetHeight - parseFloat(spine.paddingTop) - parseFloat(spine.paddingBottom);
  if (name.offsetHeight > room) name.textContent = _GROUP_SHORT[group] ?? group;
}

/** The group a provider is listed in, from what it says of itself: one
    that only draws, the drawing engines; else by where its engine runs —
    on this machine, any OpenAI-compatible address, or a hosted service. */
function groupOf(provider) {
  if (provider.kinds.length && provider.kinds.every((kind) => kind === "drawing")) return "drawing";
  return { local: "local", remote: "cloud" }[provider.locality] ?? "generic";
}

/** A provider's address as its row says it: the host and its port, the
    scheme and the path left off — the url as typed where it reads as none. */
function addressOf(url) {
  try {
    return new URL(url.includes("://") ? url : `http://${url}`).host || url;
  } catch {
    return url;
  }
}

/** A provider picked: its models listed — on a phone, as the next page —
    or, on Settings, its settings scrolled to. */
function pickProvider(state, id) {
  if (state.role === _SETTINGS) {
    scrollToSettings(state, id);
    markProvider(state, id);
    return;
  }
  state.provider = id;
  keepPicks(state);
  state.body.dataset.page = "models";
  drawProviders(state);
  state.view.replace(rowsOf(state), (entry) => specOf(entry) === home(state));
  footnoteModels(state);
}

function markProvider(state, id) {
  // kept as it changes: the list's scroll marks one on every frame
  if (state.provider !== id) {
    state.provider = id;
    keepPicks(state);
  }
  for (const item of $$(".otk-prov", state.popup)) {
    if (item.dataset.provider === id) item.setAttribute("aria-selected", "true");
    else item.removeAttribute("aria-selected");
  }
}

/** Where a provider stands, as its row and its settings say it: connected;
    not set up; still being asked; or not connected, its lamp the hollow
    one of a provider not set up. */
function statusOf(state, provider) {
  if (provider.connected) return { dot: "", words: "connected" };
  if (!provider.configured) return { dot: "otk-dot--off", words: "not set up" };
  if (!provider.asked && state.panel.phasesLeft) return { dot: "otk-dot--load", words: "loading" };
  return { dot: "otk-dot--off", words: "not connected" };
}

// ---------- the models ----------

/** The list of models, built once per opening and given its rows again
    as the role, the provider or the search moves: the provider picked,
    or — while a search is typed — every provider's, each under its
    provider. */
function modelsView(state) {
  const { popup, body } = state;
  const search = $(".otk-filter", body);
  const view = browser(popup, {
    root: body,
    rows: [],
    groupOf: (entry) => (isSearching(state) ? entry.provider : null),
    drawGroup: (provider) => (provider ? hitsHeading(state, provider) : []),
    drawRow: (entry) => modelRow(state, entry),
    drawPreview: (entry) => modelDetail(state, entry),
    /* Enter and a double click set the model for the pressed role — never
       on Settings, nor from a provider or a role, whose own Enter is
       their click. */
    onOpen: (entry) => {
      if (state.role === _SETTINGS || document.activeElement?.closest(".otk-provs, .otk-inuse")) return undefined;
      return useFor(state, entry);
    },
    onMove: (entry) => {
      if (state.role !== _SETTINGS) state.picked[roleOf(state).kind] = specOf(entry);
    },
    onKey: (event, entry) => {
      if (state.role === _SETTINGS || (event.key !== "l" && event.key !== "u")) return false;
      guard(setLoaded)(state, entry, event.key === "l");
      return true;
    },
    /* Nothing to play: the search is too narrow, or the provider has
       nothing of the kind — and the way out of that is Settings. */
    empty: (filtered) =>
      filtered
        ? { line: "No model matches that.", hint: "clear the filter, or set up a provider" }
        : roleOf(state)?.kind === "dictation"
          ? { line: "No dictation model yet.", hint: "add a speech-to-text model to an engine, or set up a provider" }
          : roleOf(state)?.kind === "drawing"
            ? { line: "Nothing to draw with yet.", hint: "start a drawing engine, or save a workflow in it" }
            : { line: "No model yet.", hint: "start a local engine, or set up a provider" },
  });
  /* A search typed swaps the rows for every provider's, and the search
     emptied — its last character taken back, or Esc, which the kit
     answers after this field — swaps the provider's back. */
  const column = $(".otk-models", body);
  // the kit empties the search as it is built
  column.dataset.searching = "false";
  const sync = () => {
    const searching = isSearching(state);
    if (searching === (column.dataset.searching === "true")) return;
    column.dataset.searching = String(searching);
    view.replace(rowsOf(state), (entry) => specOf(entry) === home(state));
    footnoteModels(state);
  };
  search.addEventListener("input", sync, { signal: state.signal });
  search.addEventListener(
    "keydown",
    (event) => {
      if (event.key === "Escape") setTimeout(sync);
    },
    { signal: state.signal },
  );
  return view;
}

const isSearching = (state) => Boolean($(".otk-filter", state.body).value.trim());

/** The rows of the pressed role's kind: the provider picked's, or every
    provider's while a search is typed. */
function rowsOf(state) {
  const kind = roleOf(state).kind;
  const listed = providersOf(state);
  const providers = isSearching(state) ? listed : listed.filter((provider) => provider.id === state.provider);
  return providers.flatMap((provider) =>
    (provider.asked ? ofKind(provider, kind) : standIn(state, provider, kind)).map((model) => ({
      provider,
      model,
      haystack: model.name.toLowerCase(),
    })),
  );
}

/** A provider not heard from yet lists nothing of its own: where it serves
    the drawing model the list opens on (`home`), that one stands in, so
    its row and its detail — the engine's to say, not the listing's — are
    there at once. */
function standIn(state, provider, kind) {
  // as its last listing left it, where otaku has that in memory
  const known = ofKind(provider, kind);
  const [own, name] = splitSpec(home(state) ?? "");
  if (known.length || kind !== "drawing" || own !== provider.id || !name) return known;
  return [{ name, kinds: [kind], loaded: false, size: "", max_context_loaded: "", max_context_catalogue: "" }];
}

const ofKind = (provider, kind) => (kind ? provider.models.filter((model) => model.kinds.includes(kind)) : provider.models);

/** The row the list opens on: where the reader was among models of the
    kind, or the pressed role's own model. */
function home(state) {
  return state.picked[roleOf(state).kind] ?? state.panel[state.role];
}

function footnoteModels(state, notice = "") {
  const kind = roleOf(state).kind;
  const listed = providersOf(state);
  const offered = listed.flatMap((provider) => ofKind(provider, kind).map(() => provider));
  const local = offered.filter((provider) => provider.locality === "local").length;
  footnote(state.popup, notice || `${local} on this machine · ${offered.length - local} over the wire`);
  // what a search has not heard from yet, under its matches
  const still = $("[data-still]", state.popup);
  const waiting = state.panel.phasesLeft
    ? listed.filter((provider) => provider.configured && !provider.asked && !provider.connected)
    : [];
  const down = listed.filter((provider) => provider.asked && provider.configured && !provider.connected);
  const words = [
    waiting.length ? `still searching ${waiting.map((provider) => provider.id).join(" · ")}` : "",
    down.length ? `${down.map((provider) => provider.id).join(" · ")} not answering` : "",
  ].filter(Boolean);
  still.hidden = !isSearching(state) || !words.length;
  still.replaceChildren(...(waiting.length ? [element("span", "otk-dot otk-dot--load")] : []), words.join(" · "));
}

function hitsHeading(state, provider) {
  /* A provider's matches under its name, the lamp before it. */
  const needle = $(".otk-filter", state.body).value.trim().toLowerCase();
  const found = ofKind(provider, roleOf(state).kind).filter((model) => model.name.toLowerCase().includes(needle)).length;
  const heading = element("div", "otk-hits__head");
  heading.append(
    element("span", provider.connected ? "otk-dot" : "otk-dot otk-dot--off"),
    span("otk-hits__name", provider.label),
    span("otk-hits__count", `${found} ${found === 1 ? "match" : "matches"}`),
  );
  return heading;
}

function modelRow(state, entry) {
  const lamp = span("otk-row__lamp", "");
  const managed = entry.provider.capabilities?.model_management;
  if (managed && entry.model.loaded) lamp.append(span("otk-dot otk-dot--sm", ""));
  // What the model is to otaku — each role it is set for, the story's
  // supervisor among them — as tags against the figures, beside the window.
  const spec = specOf(entry);
  const tags = _ROLES.filter((role) => state.panel?.[role.name] === spec).map((role) =>
    span("otk-tag otk-tag--role", role.label),
  );
  if (state.panel?.portraits === spec) tags.push(span("otk-tag otk-tag--role", _PORTRAITS_TAG));
  const button = row(
    lamp,
    span("otk-row__title", entry.model.name),
    ...tags,
    // what a request would get: the running instance's size while one
    // runs, the model's own otherwise
    span("otk-row__num otk-row__num--count", entry.model.max_context_loaded || entry.model.max_context_catalogue),
    span("otk-row__num otk-row__num--size", entry.model.size),
  );
  button.classList.add("otk-row--mono");
  /* Bold is loaded, dim is not, and only where loading is a thing that
     happens: a cloud model is always "loaded", so weighting it would
     say something true of nothing. */
  button.classList.toggle("is-loaded", managed && entry.model.loaded);
  button.classList.toggle("is-dim", managed && !entry.model.loaded);
  // on a narrow window the detail is a page of its own over the lists
  button.addEventListener("click", () => {
    state.body.dataset.detailOpen = "";
  });
  return button;
}

function modelDetail(state, entry) {
  // on Settings the list stands hidden, and so does its detail
  if (state.role === _SETTINGS) return [];
  const role = roleOf(state);
  if (role.kind === "drawing") return drawingDetail(state, entry);
  const managed = entry.provider.capabilities?.model_management;
  const loadedWords = !managed ? "" : entry.model.loaded ? " · loaded" : " · not loaded";
  const isChosen = specOf(entry) === state.panel[role.name];

  const lines = element("div", "otk-detail__section");
  if (entry.model.size) lines.append(fact("size", entry.model.size));
  if (entry.model.max_context_catalogue) lines.append(fact("max context", entry.model.max_context_catalogue));
  // the running instance's size, where it is known and is not the model's
  // own — the info report's rule (`backend.app.reports`)
  const loaded = entry.model.max_context_loaded;
  if (loaded && loaded !== entry.model.max_context_catalogue) lines.append(fact("served max context", loaded));
  // how its thinking is set, and what else it can do: the info report's
  // two rows, in the report's own words (`backend.app.reports`) — a chat
  // model's alone: a dictation model neither thinks nor does anything else
  if (role.kind !== "dictation") {
    lines.append(fact("reasoning", entry.model.reasoning_words));
    lines.append(fact("capabilities", entry.model.capability_words));
  }
  lines.append(fact("provider", entry.provider.label));

  // Pinned under the pane: the row above is a name of any length, and
  // the button must not move with it.
  const verbs = [
    actionButton(isChosen && role.unset ? role.unset : role.use, {
      kind: "otk-btn--primary",
      onclick: guard(() => useFor(state, entry)),
    }),
  ];
  if (managed) {
    verbs.push(
      actionButton(entry.model.loaded ? "Unload" : "Load", {
        onclick: guard(() => setLoaded(state, entry, !entry.model.loaded)),
      }),
    );
  }
  $("[data-actions]", state.body).replaceChildren(...verbs);

  return [
    span("otk-label otk-label--accent", `${whereItRuns(entry.provider)}${loadedWords}`),
    element("h3", "otk-detail__title", entry.model.name),
    isChosen && element("p", "otk-note otk-accent-ink", `chosen for ${role.name === "supervisor" ? "the supervisor" : role.name}`),
    lines,
  ].filter(Boolean);
}

/** A drawing model: what it is called, what it takes and why it cannot
    draw — the engine's to say (`api.providers.drawingModels`), drawn at
    once as it last said it and asked again once per opening, drawn again
    only where it says otherwise now — the provider it is served by, and
    its two verbs, using it for the illustrator and for cards' portraits
    (`useForCards`). Never asked before, the
    detail stands unseen until the engine first answers. */
function drawingDetail(state, entry) {
  const role = roleOf(state);
  const model = entry.model;
  const spec = specOf(entry);
  const title = element("h3", "otk-detail__title", model.name);
  const issue = element("p", "otk-note otk-note--error");
  const lines = element("div", "otk-detail__section");
  $("[data-actions]", state.body).replaceChildren(
    actionButton(role.use, { kind: "otk-btn--primary", onclick: guard(() => useFor(state, entry)) }),
    actionButton(_USE_FOR_PORTRAITS, { onclick: guard(() => useForCards(state, entry)) }),
  );
  const parts = [
    span("otk-label otk-label--accent", entry.provider.label),
    title,
    spec === state.panel[role.name] && element("p", "otk-note otk-accent-ink", "chosen for the illustrator"),
    spec === state.panel.portraits && element("p", "otk-note otk-accent-ink", _CHOSEN_FOR_PORTRAITS),
    issue,
    lines,
  ].filter(Boolean);

  const fill = (facts) => {
    issue.hidden = !(facts.refused || facts.issue);
    issue.textContent = facts.refused ? facts.notice : facts.issue || "";
    const known = [];
    if (!facts.refused) {
      title.textContent = facts.label;
      if (facts.title) known.push(fact("name", facts.title));
      if (!facts.issue) {
        const takes = [
          facts.references ? `up to ${facts.references} reference pictures` : "no reference pictures",
          facts.can_take_negative_prompt ? "the negative prompt" : "no negative prompt",
          facts.can_set_seed ? "a seed" : "no seed",
        ];
        known.push(fact("takes", takes.join(", ")));
      }
    }
    lines.replaceChildren(...known, fact("provider", entry.provider.label));
  };
  const show = (isShown) => {
    for (const part of parts) part.style.visibility = isShown ? "" : "hidden";
  };
  const told = _drawingFacts.get(spec);
  if (told) fill(told);
  else {
    issue.hidden = true;
    lines.replaceChildren(fact("provider", entry.provider.label));
    show(false);
  }
  if (!state.drawingAsks.has(spec)) {
    state.drawingAsks.set(
      spec,
      api.providers.drawingModels.get(entry.provider.id, model.name).then(
        (facts) => {
          _drawingFacts.set(spec, facts);
          return facts;
        },
        (error) => {
          // asked again the next time the model is shown
          state.drawingAsks.delete(spec);
          throw error;
        },
      ),
    );
  }
  state.drawingAsks.get(spec).then(
    guard((facts) => {
      if (!told || JSON.stringify(facts) !== JSON.stringify(told)) fill(facts);
      show(true);
    }),
    // no answer: what is known without one
    () => show(true),
  );
  return parts;
}

/** A drawing model set for every card's portraits, kept in the config —
    no story's, nothing else's: the tag moved, the picker staying. */
async function useForCards(state, entry) {
  const answer = await api.app.update({ models: { portraits: { provider: entry.provider.id, name: entry.model.name } } });
  if (!answer.refused) state.panel = { ...state.panel, portraits: specOf(entry) };
  built(state, answer);
}

/** The model set for the pressed role: writing switches the story to it
    and closes the picker; extraction, dictation and the supervisor pin
    it — or, on the model pinned, unpin it — the picker staying, one mark
    moved; the illustrator's is the story's, and the one kept for the
    stories that name none (`StorySettingIllustrator.on_save`), or that
    one alone with no story held. */
async function useFor(state, entry) {
  const model = { provider: entry.provider.id, name: entry.model.name };
  const spec = specOf(entry);
  if (state.role === "illustrator") {
    const answer =
      state.story !== null
        ? await api.stories.settings.update(state.story, "illustrator", { values: { drawing_model: spec } })
        : await api.app.update({ models: { illustration: model } });
    if (!answer.refused) {
      state.panel = { ...state.panel, illustrator: spec };
      // the picture button comes within reach with the drawing model
      showFacts(await facts());
    }
    built(state, answer);
    return;
  }
  if (state.role === "writing") {
    const answer = await api.app.update({ models: { writing: model } });
    // refused, the picker stays, saying why
    if (answer.refused) {
      report(answer.notice);
      return;
    }
    closeAll();
    await landed(answer.notice, { redraw: "always" });
    return;
  }
  const isPinned = spec === state.panel[state.role];
  const answer =
    state.role === "supervisor"
      ? await api.stories.settings.update(state.story, "supervisor", { values: { model: isPinned ? "" : spec } })
      : await api.app.update({ models: { [state.role]: isPinned ? null : model } });
  if (!answer.refused) {
    // the supervisor's as the story stored it, the provider's own spelling
    const stored =
      state.role === "supervisor"
        ? answer.value.values.find((value) => value.name === "model")?.value ?? ""
        : isPinned
          ? ""
          : spec;
    state.panel = { ...state.panel, [state.role]: stored };
    // the composer's microphone comes and goes with dictation's model
    if (state.role === "dictation") showFacts(await facts());
  }
  built(state, answer);
}

async function setLoaded(state, entry, wanted) {
  if (!entry?.provider.capabilities?.model_management) return;
  /* Asked first, as the terminal's picker asks: a load takes the
     engine's memory and its time, and `u` sits one key beside `l`. */
  const verb = wanted ? "Load" : "Unload";
  const choice = await askConfirm({
    title: `${verb} ${entry.model.name}?`,
    body: wanted
      ? "The engine loads it into memory, which can take a while."
      : "The engine frees its memory; picking the model later loads it again.",
    action: verb,
  });
  if (choice !== "confirm") return;
  const answer = await api.providers.models.update(entry.provider.id, entry.model.name, { loaded: wanted });
  /* One flag on one model changed, so that is what changes here:
     asking the catalogs again costs every provider a round trip to
     redraw a lamp, and moves the list under the reader. Only when the
     engine actually DID it — a refused load must not light a lamp on
     a model nothing loaded. */
  if (!answer.refused) entry.model.loaded = wanted;
  built(state, answer);
}

/** The panel drawn again on what a write answered: its notice the
    footnote, or — refused — the standing one, the refusal said over it. */
function built(state, answer) {
  redraw(state, answer.refused ? "" : answer.notice);
  if (answer.refused) report(answer.notice);
}

// ---------- settings: every provider's url and key ----------

function drawSettings(state, notice) {
  const { popup, panel } = state;
  const list = $("[data-psets]", popup);
  const top = list.scrollTop;
  const connected = panel.providers.filter((provider) => provider.connected);
  footnote(popup, notice || `${connected.length} ${connected.length === 1 ? "provider" : "providers"} connected`);
  list.replaceChildren(...panel.providers.map((provider) => providerSettings(state, provider)));
  list.scrollTop = top;
  if (state.isSettingsWired) return;
  state.isSettingsWired = true;
  const { signal } = state;
  // the provider at the top of the list is the one picked on the left
  list.addEventListener(
    "scroll",
    () => {
      if (list.dataset.jump) return;
      const edge = list.getBoundingClientRect().top + 24;
      const section = $$(".otk-pset", list).find((each) => each.getBoundingClientRect().bottom > edge);
      if (section) markProvider(state, section.dataset.provider);
    },
    { signal },
  );
  // a field entered is its provider's; the scroll it causes is not a pick
  list.addEventListener(
    "focusin",
    (event) => {
      const section = event.target.closest(".otk-pset");
      if (!section) return;
      holdScroll(list);
      markProvider(state, section.dataset.provider);
    },
    { signal },
  );
}

function scrollToSettings(state, id, { isInstant = false } = {}) {
  const list = $("[data-psets]", state.popup);
  const section = id && $(`.otk-pset[data-provider="${CSS.escape(id)}"]`, list);
  if (!section) return;
  holdScroll(list);
  list.scrollTo({ top: section.offsetTop - list.offsetTop - 6, behavior: isInstant ? "instant" : "smooth" });
}

function holdScroll(list) {
  list.dataset.jump = "true";
  clearTimeout(list._jump);
  list._jump = setTimeout(() => delete list.dataset.jump, 600);
}

function providerSettings(state, provider) {
  /* One provider's settings: its name and where it stands, its url and
     its key edited in place, and Save — marked, not removed, while there
     is nothing to save (`aria-disabled` keeps a verb in the row and out
     of reach). */
  const section = element("section", "otk-pset");
  section.dataset.provider = provider.id;
  const status = statusOf(state, provider);
  const head = element("div", "otk-pset__head");
  const standing = span("otk-pset__status");
  const models = provider.models.length;
  standing.append(
    element("span", `otk-dot otk-dot--sm ${status.dot}`.trim()),
    provider.connected ? `connected · ${models} ${models === 1 ? "model" : "models"}` : status.words,
  );
  head.append(span("otk-pset__name", provider.label), standing);
  const url = urlField(state, provider);
  const key = keyField(state, provider);
  const save = actionButton("Save", { onclick: guard(() => saveProvider(state, section, provider)) });
  const settle = () => save.setAttribute("aria-disabled", String(!dirty(section, provider)));
  settle();
  for (const input of [url, key]) input.addEventListener("input", settle);
  const buttons = element("div", "otk-pset__btns");
  buttons.append(save);
  section.append(head, settingRow("url", url), settingRow("api key", key), buttons);
  return section;
}

function settingRow(name, input) {
  const line = element("label", "otk-pset__row");
  line.append(span("otk-pset__key", name), input);
  return line;
}

function urlField(state, provider) {
  /* A local URL is editable — a port moves. A cloud URL is the
     provider's own and shown dim, because reading it is useful and
     changing it is not. */
  const input = element("input", "otk-pset__val");
  input.type = "url";
  input.dataset.provider = "url";
  input.value = provider.url;
  input.disabled = provider.locality === "remote";
  if (!input.disabled) saveOnEnter(state, input, provider, "url");
  return input;
}

/* Where a provider's server runs, as its client knows it (`providers.Locality`):
   the generic provider is a url and cannot say, so its caption says
   neither. The footnote's count above puts the unknowns with the
   remote ones — the side that may cost money. */
function whereItRuns(provider) {
  if (provider.locality === "local") return "on this machine";
  if (provider.locality === "remote") return "over the wire";
  return "wherever the url points";
}

// What a key that is SET looks like. The value never arrives on this
// side, so these stand for it: cleared when the field is entered, and
// never saved back. The web search key's dialog wears it too (`tools.keyButton`).
export const KEY_MASK = "••••••";

function keyField(state, provider) {
  /* One shape whether a key is set or not: a password field, empty for a
     provider with no key, masked for one that has it in its section, and
     captioned for one the shell carries. Entering clears
     the stand-in so a new key can be typed; leaving without typing one
     puts it back, the key still being there. Delete or Backspace on the
     bare field marks the key to be FORGOTTEN: the field stays bare with
     a caption saying so, and Save (or Enter) applies it — the terminal's
     Del, one save later. Typing a key instead replaces it. */
  const input = element("input", "otk-pset__val otk-pset__val--secret");
  input.type = "password";
  input.dataset.provider = "api_key";
  if (provider.key_source === "env") {
    /* A key the shell carries: nothing here to mask or forget, so the
       field stays bare and says where the key is until one is typed
       over it — the terminal's caption for the same fact
       (`terminal.screens.models`). */
    input.dataset.rest = "(from environment)";
    keepKey(input);
  }
  if (provider.key_source === "config") {
    const mask = () => {
      input.value = KEY_MASK;
      input.dataset.mask = "yes";
    };
    mask();
    input.addEventListener("focus", () => {
      if (!input.dataset.mask) return;
      delete input.dataset.mask;
      input.value = "";
    });
    input.addEventListener("blur", () => {
      if (!input.value && !input.dataset.forget) mask();
    });
    input.addEventListener("keydown", (event) => {
      if (event.key !== "Delete" && event.key !== "Backspace") return;
      // Erasing typed characters is ordinary editing; the bare field is
      // where the key itself is meant.
      if (input.value && !input.dataset.mask) return;
      event.preventDefault();
      forgetKey(input);
      input.dispatchEvent(new Event("input"));
    });
    input.addEventListener("input", () => {
      if (input.value) keepKey(input);
    });
  }
  saveOnEnter(state, input, provider, "api_key");
  return input;
}

function forgetKey(input) {
  delete input.dataset.mask;
  input.value = "";
  input.dataset.forget = "yes";
  input.placeholder = "cleared";
}

function keepKey(input) {
  delete input.dataset.forget;
  input.placeholder = input.dataset.rest ?? "";
}

/** What a field would write, or null for nothing: a url that differs
    from the configured one — emptied included, which clears it — a
    typed key, or "" for a key marked to be forgotten. */
function pending(input, provider, attr) {
  if (!input || input.disabled) return null;
  if (attr === "url") {
    const value = input.value.trim();
    return value === provider.url ? null : value;
  }
  if (input.dataset.forget) return "";
  return input.value.trim() && !input.dataset.mask ? input.value : null;
}

function saveOnEnter(state, input, provider, attr) {
  /* Enter saves the field it is in, as Save saves both. A field left
     without saving is left alone: a half-typed URL must not become the
     configuration because the reader clicked elsewhere. */
  input.addEventListener(
    "keydown",
    guard(async (event) => {
      /* Esc unwinds one layer, innermost first: the field, not the
         panel behind it. Stopped here, or the popup's own Esc takes the
         whole picker with the half-typed key. */
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        input.value = attr === "url" ? provider.url : "";
        if (attr === "api_key") keepKey(input);
        input.dispatchEvent(new Event("input"));
        input.blur();
        return;
      }
      if (event.key !== "Enter") return;
      event.preventDefault();
      /* What the field would write (`pending`): nothing for an unchanged
         url — writing it anyway makes the no-op surgery answer with a
         could-not-write warning for a value that needed no saving — or
         for a key nobody typed; "" for an emptied url or a forgotten
         key, which the route clears. */
      const value = pending(input, provider, attr);
      if (value === null) return;
      const answer = await api.providers.update(provider.id, { [attr]: value });
      // refused, the field keeps what was typed, to be corrected
      if (answer.refused) {
        report(answer.notice);
        return;
      }
      await refreshProvider(state, provider, answer.notice);
    }),
  );
}

function dirty(section, provider) {
  /* Whether a save would write anything (`pending`): a moved or emptied
     url, a typed key, a key marked to be forgotten. */
  const url = $('input[data-provider="url"]', section);
  const key = $('input[data-provider="api_key"]', section);
  return pending(url, provider, "url") !== null || pending(key, provider, "api_key") !== null;
}

async function saveProvider(state, section, provider) {
  /* Both fields at once, skipping what did not change; an emptied one
     is cleared. Saving nothing is an answer too. */
  const url = $('input[data-provider="url"]', section);
  const key = $('input[data-provider="api_key"]', section);
  const notices = [];
  for (const [input, attr] of [[url, "url"], [key, "api_key"]]) {
    const value = pending(input, provider, attr);
    if (value === null) continue;
    const answer = await api.providers.update(provider.id, { [attr]: value });
    // refused, the fields keep what was typed, to be corrected
    if (answer.refused) {
      report(answer.notice);
      return;
    }
    notices.push(answer.notice);
  }
  await refreshProvider(state, provider, notices.join(" ") || "Nothing to save.");
}

async function refreshProvider(state, provider, notice) {
  /* One provider re-asked and patched into the panel, wherever it now
     stands — the terminal's own one-provider refresh, over the wire. */
  const found = await asked(provider);
  if (found) {
    state.panel = {
      ...state.panel,
      providers: state.panel.providers.map((entry) => (entry.id === provider.id ? found : entry)),
    };
  }
  redraw(state, notice);
}

function fact(key, value) {
  // Clipped, never wrapped: the pane keeps its width, and a value too
  // long for it — a ladder of levels — shows as far as it fits, whole
  // in its hover hint. Measured once the pane holds it: the kit
  // attaches the preview right after drawing it, before the microtask.
  const line = element("p", "otk-fact otk-fact--clip");
  const shown = span("", value);
  line.append(span("", key), shown);
  queueMicrotask(() => {
    if (shown.isConnected && shown.scrollWidth > shown.clientWidth) shown.title = String(value);
  });
  return line;
}

/** One provider asked again — the listing's own read, scoped to it — as
    this picker draws it; none where it is not in the panel. */
async function asked(provider) {
  const fresh = await api.providers.list({ scope: provider.id });
  const found = fresh.providers?.find((entry) => entry.id === provider.id);
  return found ? providerOf(found) : null;
}

// ---------- the listing as this picker draws it ----------

/** The model each role is set to as "provider/name", the name as the
    provider lists it: writing's, lore extraction's ("" while it asks the
    writing one), dictation's ("" for none), the story's supervisor's
    ("" for the one that wrote the reply, or no story) and the
    illustrator's drawing model — the story's own, else the illustration
    role's, the one kept for the stories that name none ("" for
    neither). */
/* A role pinned to the writing model is no role of its own — extraction
   and the supervisor ask it anyway — so it takes no tag of its own (the
   terminal's `ModelPicker._marks`). */
function rolesOf(app, supervisor, illustrator) {
  const spec = (model) => (model ? `${model.provider}/${model.listed_name}` : "");
  const writing = spec(app.model);
  const extraction = spec(app.models.extraction);
  const model = supervisor && !supervisor.refused ? supervisor.values.find((value) => value.name === "model") : null;
  const supervising = model?.value ?? "";
  const drawing =
    illustrator && !illustrator.refused ? illustrator.values.find((value) => value.name === "drawing_model") : null;
  return {
    writing,
    extraction: extraction === writing ? "" : extraction,
    dictation: spec(app.models.dictation),
    supervisor: supervising === writing ? "" : supervising,
    illustrator: drawing?.value || spec(app.models.illustration),
    // what cards' portraits are drawn with: no tab of its own, a verb on the illustrator's
    portraits: spec(app.models.portraits),
    // the one kept for every story, which portraits are drawn with where none is kept
    illustration: spec(app.models.illustration),
  };
}

/** A provider as a card reads it — whether it answered (`connected`) —
    each model with whether it is loaded, and its size and windows written
    as the catalogs write them (`format.js`). */
function providerOf(entry) {
  return {
    ...entry,
    connected: entry.answered,
    models: entry.models.map((model) => ({
      ...model,
      loaded: model.state === "loaded",
      size: gigabytes(model.size),
      max_context_catalogue: contextLabel(model.context_length),
      max_context_loaded: contextLabel(model.context_loaded),
    })),
  };
}

const specOf = (entry) => `${entry.provider.id}/${entry.model.name}`;

/** A "provider/name" spec as its two halves; ["", ""] for none. */
function splitSpec(spec) {
  if (!spec) return ["", ""];
  const at = spec.indexOf("/");
  return at < 0 ? ["", spec] : [spec.slice(0, at), spec.slice(at + 1)];
}
