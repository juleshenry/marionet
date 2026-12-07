import { validateClip } from "./ir.js";
import { bodyUrl, dress, loadKit, newSeed, offered, offeredRecipe, randomRecipe, recipeOf, shape, tint, wearHair } from "./maker.js";
import { createPlayer } from "./player.js";
import { sampleUrl } from "./vrm.js";

/**
 * The player as a page another page frames:
 *
 *   embed.html?clip=<clip.json>&avatars=<roster.json>&speed=0.5
 *             &kit=<kit.json>            (the avatar maker's parts, src/maker.js; by default
 *                                         kit/kit.json beside the roster, when it is there)
 *             &seed=<n>                  (the look to start on, drawn from the kit's parts: one
 *                                         seed, one look; without it, a seed drawn at random)
 *             &avatar=<roster id or .vrm url>   (an avatar to start on instead of a look)
 *             &theme=light&bg=f4ecd8      (match a light page whatever the viewer's system prefers)
 *
 * A viewer's first avatar is a look drawn from a random seed, and it is theirs from then on: the
 * dice draws another, the palette changes one part at a time, and either is kept as their look.
 * What the viewer chose wins over the `avatar` or `seed` a page asks for.
 *
 * The framing page (same origin only) can then post
 *   { type: "marionet:play", clip: <url or MarionetClip> }
 *   { type: "marionet:avatar", avatar: <roster id or .vrm url> }
 *   { type: "marionet:make" }      (open the palette)
 * and hears { type: "marionet:ready" } once an avatar is on stage, and
 * { type: "marionet:error", message } when something fails.
 *
 * A viewer's look, the looks they save and the .vrm files they add are kept in their browser (the
 * look in localStorage, the others in IndexedDB under names they can change); nothing is uploaded.
 */

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
if (params.get("theme") === "light") document.documentElement.dataset.theme = "light";
if (/^[0-9a-f]{6}$/i.test(params.get("bg") || "")) document.documentElement.style.setProperty("--bg", `#${params.get("bg")}`);
// Where the player loads clips, rosters, kits and avatars by address from: the page's own site and
// the media bucket. Anyone can make a link to the player, which would otherwise show, on this site,
// whatever another server sent. A viewer's own .vrm files are read from their disk, not by address.
const MEDIA_ORIGINS = new Set([location.origin, "https://media.glottosphere.com"]);
function trusted(url) {
  try {
    return MEDIA_ORIGINS.has(new URL(url, location.href).origin);
  } catch {
    return false;
  }
}
const OWN = "own:"; // before the id of one of the viewer's own avatars, in the saved choice
const LOOK = "look"; // the saved choice of the viewer's look, kept under LOOK_KEY
const CHOICE_KEY = "marionet.avatar";
const LOOK_KEY = "marionet.look";
const NAME_LENGTH = 40;

const remember = {
  get(key) {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set(key, value) {
    try {
      if (value == null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    } catch {
      /* storage blocked: the choice lasts for this visit */
    }
  },
};

// One IndexedDB store of the viewer's own avatars: id → { name, file: Blob, added } for a file they
// added, { name, recipe, added } for one they made. Listing them reads no file: a stored Blob is
// read when its avatar goes on stage. `act` gives a request, or
// several, whose results the promise resolves to.
function ownStore(mode, act) {
  return new Promise((resolve, reject) => {
    try {
      const open = indexedDB.open("marionet", 1);
      open.onupgradeneeded = () => open.result.createObjectStore("avatars");
      open.onerror = () => reject(open.error);
      open.onsuccess = () => {
        const db = open.result;
        const tx = db.transaction("avatars", mode);
        const requests = act(tx.objectStore("avatars"));
        tx.oncomplete = () => {
          db.close();
          resolve(Array.isArray(requests) ? requests.map((r) => r.result) : requests.result);
        };
        tx.onerror = () => {
          db.close();
          reject(tx.error);
        };
      };
    } catch (err) {
      reject(err);
    }
  });
}

const LEGACY = "own"; // the id of the one avatar kept before there could be several

async function listOwn() {
  const [ids, records] = await ownStore("readonly", (store) => [store.getAllKeys(), store.getAll()]);
  const own = [];
  for (const [i, id] of ids.entries()) {
    let record = records[i];
    if (id === LEGACY && record instanceof ArrayBuffer) {
      record = { name: "Your avatar", file: new Blob([record]), added: 0 };
      await ownStore("readwrite", (store) => store.put(record, id)).catch(() => null);
    }
    const kept = { id: String(id), name: record?.name || "Your avatar", added: record?.added || 0, kept: true };
    if (record?.file instanceof Blob) own.push({ ...kept, file: record.file });
    else if (record?.recipe) own.push({ ...kept, recipe: record.recipe });
  }
  return own.sort((a, b) => a.added - b.added);
}

/** Keep an avatar in the browser; false when it would not (storage full or blocked). */
async function keepOwn(avatar) {
  try {
    const { name, file, recipe, added } = avatar;
    await ownStore("readwrite", (store) => store.put(recipe ? { name, recipe, added } : { name, file, added }, avatar.id));
  } catch (err) {
    console.error(err);
    return false;
  }
  avatar.kept = true;
  // Ask the browser not to clear it when space runs short. Chrome decides by itself, Firefox asks.
  navigator.storage?.persist?.().catch(() => null);
  return true;
}

const forgetOwn = (id) => ownStore("readwrite", (store) => store.delete(id)).catch(() => null);

function newId() {
  return crypto.randomUUID?.() ?? `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`;
}

const nameOf = (file) => file.name.replace(/\.vrm$/i, "").trim().slice(0, NAME_LENGTH) || "Your avatar";

let statusTimer = 0;
function setStatus(text, { for: ms } = {}) {
  clearTimeout(statusTimer);
  $("status").textContent = text;
  if (ms) statusTimer = setTimeout(() => setStatus(""), ms);
}

function post(message) {
  if (window.parent !== window) window.parent.postMessage(message, location.origin);
}

function fail(text, err) {
  if (err) console.error(err);
  setStatus(text);
  post({ type: "marionet:error", message: text });
}

async function loadRoster(url) {
  if (!url) return [];
  try {
    const base = new URL(url, location.href);
    if (!trusted(base)) throw new Error(`not loaded from another site: ${base}`);
    const response = await fetch(base);
    if (!response.ok) throw new Error(`${response.status} ${base}`);
    const { avatars = [] } = await response.json();
    return avatars.map((a) => ({ id: a.id, label: a.label || a.id, url: new URL(a.url, base).href }));
  } catch (err) {
    console.error(err);
    return [];
  }
}

// No floor: the frame sits on the host page's own background.
const player = createPlayer($("stage"), { floor: false });
// choice: what is on stage, or on its way: LOOK, OWN + id, a roster id or a .vrm URL.
// worn: { vrm, recipe } while the avatar on stage is a body of the kit dressed by a recipe.
const state = { roster: [], kit: null, choice: null, look: null, own: [], vrm: null, worn: null, clip: null, ready: false };
let playToken = 0;

const isOwn = (choice) => typeof choice === "string" && choice.startsWith(OWN);
const ownOf = (choice) => (isOwn(choice) ? state.own.find((a) => a.id === choice.slice(OWN.length)) : null);
// a made avatar needs the kit to be shown
const showable = (avatar) => Boolean(avatar && (avatar.file || state.kit));

/** The recipe a choice is dressed by: the viewer's look, or one they saved. Null for a file or an address. */
function recipeFor(choice) {
  if (!state.kit) return null;
  if (choice === LOOK) return state.look;
  const own = ownOf(choice);
  return own?.recipe ? recipeOf(state.kit, own.recipe) : null;
}

/** The recipe of the avatar on stage, or on its way: a look, or a signer's. Null for a file. */
function recipeOnStage() {
  const signer = state.kit?.signers?.[state.choice];
  return recipeFor(state.choice) ?? (signer ? recipeOf(state.kit, signer) : null);
}

const keepLook = () => remember.set(LOOK_KEY, JSON.stringify(state.look));

function choose(choice) {
  state.choice = choice;
  remember.set(CHOICE_KEY, choice);
}

/** What a choice that is not a look loads: one of the viewer's files, a roster avatar or a .vrm URL. */
async function sourceOf(choice) {
  const avatar = ownOf(choice);
  if (avatar?.file) return avatar.file.arrayBuffer().catch(() => null);
  const listed = state.roster.find((a) => a.id === choice);
  const url = listed?.url ?? (choice && /[/.]/.test(choice) ? new URL(choice, location.href).href : null);
  return url && trusted(url) ? url : null;
}

// Put a VRM on stage, dressed by `prepare` (the maker's hair and colours) before it shows. Done here
// rather than in player.js: a change there redraws every sign's video (scripts/render_videos.mjs).
let staging = 0;
async function stage(source, prepare, shape) {
  const token = ++staging;
  const vrm = await player.loadAvatar(source, { shape });
  if (!vrm || !prepare) return vrm;
  vrm.scene.visible = false;
  try {
    await prepare(vrm);
  } finally {
    vrm.scene.visible = true;
  }
  return token === staging ? vrm : null;
}

// An avatar is on stage: frame it, and tell the page the first time.
function arrived() {
  player.frameSigningSpace();
  markPicked();
  setStatus("");
  if (!state.ready) {
    state.ready = true;
    post({ type: "marionet:ready" });
  }
}

/**
 * Put a choice on stage: true once it is there, false when it fails, null when a later choice won.
 * A look is dressed on a body of the kit (dressUp); a file or an address loads whole. A choice that
 * is neither falls back on the viewer's look, or without the kit on the roster's first avatar.
 */
async function wear(choice) {
  if (recipeFor(choice)) {
    state.choice = choice;
    markPicked();
    return dressUp();
  }
  let source = await sourceOf(choice);
  if (source == null) {
    if (state.kit) return wear(LOOK);
    source = state.roster[0]?.url ?? sampleUrl();
    choice = state.roster[0]?.id ?? null;
  }
  const before = state.choice;
  state.choice = choice;
  markPicked();
  setStatus("Loading avatar…");
  try {
    const vrm = await stage(source);
    if (!vrm) return null;
    state.vrm = vrm;
    state.worn = null;
  } catch (err) {
    if (state.choice === choice) state.choice = before;
    if (choice === remember.get(CHOICE_KEY)) remember.set(CHOICE_KEY, null);
    fail(ownOf(choice)?.file ? "That file is not a VRM avatar this player can read." : "Could not load this avatar.", err);
    markPicked();
    return false;
  }
  arrived();
  return true;
}

// One dressing at a time; picks made meanwhile are shown when it is done.
let dressing = null;
let again = false;
function dressUp() {
  if (dressing) {
    again = true;
    return dressing;
  }
  dressing = (async () => {
    let shown;
    do {
      again = false;
      shown = await showRecipe();
    } while (again);
    return shown;
  })().finally(() => (dressing = null));
  return dressing;
}

/** Bring the stage up to the chosen look: a new body loads, a new hairstyle is put on, colours are set. */
async function showRecipe() {
  const recipe = recipeFor(state.choice);
  if (!recipe) return null; // a file was chosen meanwhile
  const { kit, worn } = state;
  // a new build is a new body: it is measured again for signing (shape())
  if (!worn || worn.vrm !== state.vrm || worn.recipe.body !== recipe.body || worn.recipe.build !== recipe.build) {
    setStatus("Loading avatar…");
    let vrm;
    try {
      vrm = await stage(bodyUrl(kit, recipe), (v) => dress(v, kit, recipe), (scene) => shape(scene, kit, recipe));
    } catch (err) {
      fail("Could not load this avatar.", err);
      return false;
    }
    if (!vrm) return null;
    state.vrm = vrm;
    state.worn = { vrm, recipe };
    arrived();
    return true;
  }
  if (worn.recipe.hair !== recipe.hair) {
    try {
      if (!(await wearHair(worn.vrm, kit, recipe))) return null;
    } catch (err) {
      fail("Could not load this hairstyle.", err);
      return false;
    }
  }
  tint(worn.vrm, kit, recipe);
  worn.recipe = recipe;
  return true;
}

/**
 * A part picked in the palette. It changes the viewer's look, starting from the avatar on stage:
 * a look saved under "Yours" stays as it was saved.
 */
function pick(key, value) {
  if (!state.kit) return;
  state.look = { ...(recipeOnStage() ?? state.look), [key]: value };
  keepLook();
  choose(LOOK);
  markPicked();
  dressUp();
}

/** The dice: another look, drawn from a new seed. */
function roll() {
  if (!state.kit) return;
  state.look = randomRecipe(state.kit, newSeed());
  keepLook();
  choose(LOOK);
  markPicked();
  dressUp();
}

/** A file the viewer picked: kept only once it has loaded as an avatar. */
async function addOwn(file) {
  const avatar = { id: newId(), name: nameOf(file), file, added: Date.now(), kept: false };
  state.own.push(avatar);
  const choice = OWN + avatar.id;
  if ((await wear(choice)) === false) {
    state.own = state.own.filter((a) => a !== avatar);
    renderYours();
    renderMine();
    return;
  }
  remember.set(CHOICE_KEY, choice);
  if (!(await keepOwn(avatar))) setStatus("This browser would not keep the file: the avatar lasts for this visit.", { for: 6000 });
  renderYours();
  renderMine();
}

/** Keep the look on stage under a name, among "Yours", to come back to. */
async function saveLook() {
  const recipe = recipeOnStage() ?? state.look;
  const made = state.own.filter((a) => a.recipe).length;
  const avatar = { id: newId(), name: `My avatar ${made + 1}`, recipe: { ...recipe }, added: Date.now(), kept: false };
  state.own.push(avatar);
  choose(OWN + avatar.id);
  renderYours();
  wear(state.choice);
  if (!(await keepOwn(avatar))) setStatus("This browser would not keep it: the avatar lasts for this visit.", { for: 6000 });
  renderMine();
}

async function renameOwn(avatar, name) {
  avatar.name = name.trim().slice(0, NAME_LENGTH) || avatar.name;
  if (avatar.kept) await keepOwn(avatar);
  renderYours();
}

async function removeOwn(avatar) {
  await forgetOwn(avatar.id);
  state.own = state.own.filter((a) => a !== avatar);
  if (state.choice === OWN + avatar.id) {
    if (state.kit) choose(LOOK);
    else {
      remember.set(CHOICE_KEY, null);
      state.choice = null;
    }
    await wear(state.kit ? LOOK : params.get("avatar"));
  }
  renderYours();
  renderMine();
  if (!state.own.length) closeMine();
}

// The panel that lists the viewer's own avatars, to rename or remove them.
function renderMine() {
  const list = $("mine-list");
  list.innerHTML = "";
  for (const avatar of state.own) {
    const row = document.createElement("li");
    const name = document.createElement("input");
    name.value = avatar.name;
    name.maxLength = NAME_LENGTH;
    name.setAttribute("aria-label", "Name");
    name.addEventListener("change", () => renameOwn(avatar, name.value).then(() => (name.value = avatar.name)));
    name.addEventListener("keydown", (event) => event.key === "Enter" && name.blur());
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Remove";
    // A second press removes it, while the button asks.
    let asking = 0;
    remove.addEventListener("click", () => {
      if (!asking) {
        remove.textContent = "Sure?";
        asking = setTimeout(() => {
          remove.textContent = "Remove";
          asking = 0;
        }, 3000);
        return;
      }
      clearTimeout(asking);
      removeOwn(avatar);
    });
    row.append(name, remove);
    if (!avatar.kept) {
      const note = document.createElement("small");
      note.textContent = "this visit only";
      row.append(note);
    }
    list.append(row);
  }
}

function openMine() {
  renderMine();
  $("mine").hidden = false;
  $("mine-done").focus();
}

function closeMine() {
  if ($("mine").hidden) return;
  $("mine").hidden = true;
  ($("maker").hidden ? $("gear") : $(`mk-tab-${YOURS}`)).focus();
}

// The palette: a body, a hairstyle and colours from the kit, each shown on stage as it is picked,
// and under "Yours" the looks the viewer saved and the .vrm files they added.
const PARTS = [
  ["body", "Body", "bodies"],
  ["build", "Build", "builds"],
  ["hair", "Hair", "hair"],
  ["hairColor", "Hair colour", "hairColor"],
  ["skin", "Skin", "skin"],
  ["eyes", "Eyes", "eyes"],
  ["top", "Top", "top"],
];
const YOURS = "yours";
const tabs = [];

function buildPanel() {
  $("mk-tabs").innerHTML = "";
  $("mk-parts").innerHTML = "";
  tabs.length = 0;
  const addTab = (key, label) => {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.id = `mk-tab-${key}`;
    tab.textContent = label;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", `mk-${key}`);
    tab.addEventListener("click", () => showPart(key));
    $("mk-tabs").append(tab);
    const strip = document.createElement("div");
    strip.className = "strip";
    strip.id = `mk-${key}`;
    strip.setAttribute("role", "tabpanel");
    strip.setAttribute("aria-labelledby", tab.id);
    $("mk-parts").append(strip);
    tabs.push(key);
    return strip;
  };
  // a kit published before there were builds has none
  for (const [key, label, list] of state.kit ? PARTS.filter(([, , list]) => state.kit[list]) : []) {
    const strip = addTab(key, label);
    for (const item of offered(state.kit[list])) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.part = key;
      if (item.hex) {
        button.className = "swatch";
        button.dataset.value = item.hex;
        button.style.background = item.hex;
        button.title = item.name;
        button.setAttribute("aria-label", item.name);
      } else {
        button.className = "chip";
        button.dataset.value = item.id;
        button.textContent = item.label;
      }
      button.addEventListener("click", () => pick(key, button.dataset.value));
      strip.append(button);
    }
  }
  addTab(YOURS, "Yours");
  renderYours();
  showPart(tabs[0]);
}

/** The "Yours" strip: the viewer's own avatars, and what can be done with them. */
function renderYours() {
  const strip = $(`mk-${YOURS}`);
  if (!strip) return;
  strip.innerHTML = "";
  const chip = (label, onClick, own) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = own ? "chip" : "chip act";
    button.textContent = label;
    if (own) button.dataset.own = own;
    button.addEventListener("click", onClick);
    strip.append(button);
  };
  for (const avatar of state.own.filter(showable)) {
    chip(avatar.name, () => wear(OWN + avatar.id).then((worn) => worn && remember.set(CHOICE_KEY, OWN + avatar.id)), avatar.id);
  }
  if (state.kit) chip("Save this look", saveLook);
  chip("Add a .vrm…", () => $("file").click());
  if (state.own.length) chip("Rename or remove…", openMine);
  markPicked();
}

/** Show one part's choices, scrolled to the one picked. */
function showPart(key) {
  for (const part of tabs) {
    $(`mk-tab-${part}`).setAttribute("aria-selected", String(part === key));
    $(`mk-${part}`).hidden = part !== key;
  }
  const strip = $(`mk-${key}`);
  const picked = strip.querySelector("[aria-pressed=true]");
  if (picked) strip.scrollLeft = picked.offsetLeft - strip.offsetLeft - (strip.clientWidth - picked.offsetWidth) / 2;
}

/** Mark the parts of the look on stage (none for a file), and the avatar of "Yours" it is. */
function markPicked() {
  const recipe = recipeOnStage();
  const shown = recipe && offeredRecipe(state.kit, recipe);
  for (const button of $("mk-parts").querySelectorAll("[data-part]")) {
    button.setAttribute("aria-pressed", String(shown?.[button.dataset.part] === button.dataset.value));
  }
  for (const button of $("mk-parts").querySelectorAll("[data-own]")) {
    button.setAttribute("aria-pressed", String(state.choice === OWN + button.dataset.own));
  }
}

function openPanel() {
  $("mine").hidden = true;
  $("maker").hidden = false;
  $("gear").setAttribute("aria-expanded", "true");
  renderYours();
  const open = tabs.find((key) => $(`mk-tab-${key}`).getAttribute("aria-selected") === "true") ?? tabs[0];
  showPart(open);
  $(`mk-tab-${open}`).focus();
}

function closePanel() {
  $("maker").hidden = true;
  $("gear").setAttribute("aria-expanded", "false");
  $("gear").focus();
}

async function playClip(source) {
  const token = ++playToken;
  try {
    let clip = source;
    if (typeof source === "string") {
      const address = new URL(source, location.href);
      if (!trusted(address)) throw new Error(`not loaded from another site: ${source}`);
      const response = await fetch(address);
      if (!response.ok) throw new Error(`${response.status} ${source}`);
      clip = await response.json();
    }
    if (token !== playToken) return;
    const errors = validateClip(clip);
    if (errors.length) throw new Error(errors[0]);
    state.clip = clip;
    player.play(clip, { loop: true });
  } catch (err) {
    fail("Could not load this sign.", err);
  }
}

function setSpeed(speed) {
  player.setSpeed(speed);
  for (const button of document.querySelectorAll("[data-speed]")) {
    button.setAttribute("aria-pressed", String(Number(button.dataset.speed) === speed));
  }
}

$("file").addEventListener("change", (event) => {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (file) addOwn(file);
});

$("mine-add").addEventListener("click", () => $("file").click());
$("mine-done").addEventListener("click", closeMine);
$("mine").addEventListener("keydown", (event) => event.key === "Escape" && closeMine());
$("gear").addEventListener("click", () => ($("maker").hidden ? openPanel() : closePanel()));
$("roll").addEventListener("click", roll);
$("maker").addEventListener("keydown", (event) => event.key === "Escape" && closePanel());

for (const button of document.querySelectorAll("[data-speed]")) {
  button.addEventListener("click", () => setSpeed(Number(button.dataset.speed)));
}

$("replay").addEventListener("click", () => {
  if (state.clip) player.play(state.clip, { loop: true });
});

window.addEventListener("message", (event) => {
  if (event.origin !== location.origin) return;
  const message = event.data || {};
  if (message.type === "marionet:play" && message.clip) playClip(message.clip);
  else if (message.type === "marionet:avatar" && message.avatar) wear(message.avatar);
  else if (message.type === "marionet:make" && $("maker").hidden) openPanel();
});

// The camera's framing depends on the stage's shape; keep it when the frame is resized.
new ResizeObserver(() => player.frameSigningSpace()).observe($("stage"));

function kitUrl() {
  const roster = params.get("avatars");
  const url = params.get("kit") || (roster ? new URL("kit/kit.json", new URL(roster, location.href)).href : null);
  return url && trusted(url) ? url : null;
}

async function boot() {
  if (!player.ok) {
    fail("The 3D avatar needs WebGL, which this browser does not offer.");
    return;
  }
  const speed = Number(params.get("speed"));
  if ([0.25, 0.5, 1].includes(speed)) setSpeed(speed);
  const asked = params.get("avatar");
  [state.kit, state.own] = await Promise.all([
    kitUrl() ? loadKit(kitUrl()).catch(() => null) : null,
    listOwn().catch(() => []),
  ]);
  let saved = remember.get(CHOICE_KEY);
  if (saved === LEGACY) remember.set(CHOICE_KEY, (saved = OWN + LEGACY));
  // The roster's avatars are loaded whole only when asked for by id, or when there is no kit to dress.
  if (!state.kit || (asked && !/[/.]/.test(asked)) || (saved && !isOwn(saved) && saved !== LOOK && !state.kit.signers?.[saved])) {
    state.roster = await loadRoster(params.get("avatars"));
  }
  let look = null;
  try {
    look = JSON.parse(remember.get(LOOK_KEY));
  } catch {
    /* none kept, or not one */
  }
  const seed = /^\d+$/.test(params.get("seed") ?? "") ? Number(params.get("seed")) % 2 ** 32 : null;
  if (state.kit) {
    // A signer chosen from the list of signers there used to be becomes the viewer's look.
    const signer = state.kit.signers?.[saved];
    if (signer) {
      look = signer;
      remember.set(CHOICE_KEY, (saved = LOOK));
    }
    state.look = look ? recipeOf(state.kit, look) : randomRecipe(state.kit, seed ?? newSeed(), { natural: true });
    if (look) keepLook();
  }
  // What the viewer chose wins over what the page asks for; with neither, the look.
  let first;
  if (showable(ownOf(saved)) || (saved === LOOK && look) || (saved && state.roster.some((a) => a.id === saved))) first = saved;
  else if (asked) first = asked;
  else if (state.kit) {
    first = LOOK;
    // a look drawn from a random seed is the viewer's own from now on; one the page asked for is not
    if (seed === null) {
      keepLook();
      remember.set(CHOICE_KEY, LOOK);
    }
  } else first = null;
  $("roll").hidden = !state.kit;
  buildPanel();
  const clip = params.get("clip");
  await Promise.all([wear(first), clip ? playClip(clip) : null]);
}

boot().catch((err) => fail("The player could not start.", err));
