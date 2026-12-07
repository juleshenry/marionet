import * as THREE from "three";
import { VRMUtils } from "@pixiv/three-vrm";
import { createLoader } from "./vrm.js";

/**
 * The avatar maker's parts (avatars/build_kit.py): a body without hair, a hairstyle bound to its
 * bones, and the colours of skin, hair, eyes and top set on the materials.
 *
 * kit.json names the bodies, the builds, the hairstyles and the colours offered; the parts sit
 * beside it as {body}.vrm and {body}/{hair}.vrm. A made avatar is a recipe:
 *   { body, build, hair, skin, hairColor, eyes, top }     ids from kit.json, colours as "#rrggbb"
 * A build is how full the body is drawn: the weight of the "build" shape key every part carries
 * (build_kit.py), set before the body is measured for signing (shape()). A recipe saved before
 * there were builds has none, and is slim.
 */

const HAIR = "maker-hair"; // the group the hairstyle hangs in
const BUILD_KEY = "build"; // the shape key of a build (avatars/build_avatars.py BUILD_KEY)
const hairCalls = new WeakMap(); // per avatar, the latest wearHair()

export async function loadKit(url) {
  const base = new URL(url, location.href);
  // asked again each time (the parts it names are immutable, it is not)
  const response = await fetch(base, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${response.status} ${base}`);
  return { ...(await response.json()), base };
}

/** A recipe with every part the kit has: unknown or missing ones take the kit's default. */
export function recipeOf(kit, recipe = {}) {
  const pick = (key, ids) => (ids.includes(recipe[key]) ? recipe[key] : kit.default[key]);
  const colour = (key) => (/^#[0-9a-f]{6}$/i.test(recipe[key] ?? "") ? recipe[key].toLowerCase() : kit.default[key]);
  const builds = (kit.builds ?? []).map((b) => b.id);
  return {
    body: pick("body", kit.bodies.map((b) => b.id)),
    ...(builds.length ? { build: builds.includes(recipe.build) ? recipe.build : (kit.default.build ?? builds[0]) } : {}),
    hair: pick("hair", kit.hair.map((h) => h.id)),
    skin: colour("skin"),
    hairColor: colour("hairColor"),
    eyes: colour("eyes"),
    top: colour("top"),
  };
}

export const bodyUrl = (kit, recipe) => new URL(`${recipe.body}.vrm`, kit.base).href;

function hairUrl(kit, recipe) {
  const style = kit.hair.find((h) => h.id === recipe.hair);
  return style && !style.none ? new URL(`${recipe.body}/${recipe.hair}.vrm`, kit.base).href : null;
}

// Parts already fetched, by URL: going back to a hairstyle costs no download.
const fetched = new Map();
function fetchPart(url) {
  if (!fetched.has(url)) {
    const request = fetch(url).then((response) => {
      if (!response.ok) throw new Error(`${response.status} ${url}`);
      return response.arrayBuffer();
    });
    request.catch(() => fetched.delete(url));
    fetched.set(url, request);
  }
  return fetched.get(url);
}

function parse(buffer) {
  return new Promise((resolve, reject) => createLoader().parse(buffer, "", resolve, reject));
}

/**
 * Put the recipe's hairstyle on the avatar (a body of the kit), taking off the one it wore.
 * Returns false when a later call won.
 */
export async function wearHair(vrm, kit, recipe) {
  const token = (hairCalls.get(vrm) ?? 0) + 1;
  hairCalls.set(vrm, token);
  const url = hairUrl(kit, recipe);
  const gltf = url ? await parse(await fetchPart(url)) : null;
  if (token !== hairCalls.get(vrm)) {
    if (gltf) VRMUtils.deepDispose(gltf.scene);
    return false;
  }
  const worn = vrm.scene.getObjectByName(HAIR);
  if (worn) {
    worn.removeFromParent();
    VRMUtils.deepDispose(worn);
  }
  if (!gltf) return true;
  // The part holds the same rig as the body: bind its meshes to the body's bones of the same name.
  const bones = new Map();
  vrm.scene.traverse((obj) => {
    if (obj.isBone) bones.set(obj.name, obj);
  });
  const pieces = [];
  gltf.scene.traverse((obj) => {
    if (obj.isSkinnedMesh) pieces.push(obj);
  });
  const group = new THREE.Group();
  group.name = HAIR;
  for (const mesh of pieces) {
    const skeleton = new THREE.Skeleton(
      mesh.skeleton.bones.map((bone) => bones.get(bone.name) ?? bone),
      mesh.skeleton.boneInverses,
    );
    mesh.bind(skeleton, mesh.bindMatrix);
    mesh.frustumCulled = false;
    group.add(mesh);
  }
  shape(group, kit, recipe);
  VRMUtils.deepDispose(gltf.scene);
  vrm.scene.add(group);
  return true;
}

/**
 * Draw the avatar (or a part of it) as full as the recipe's build: the weight of the "build" shape
 * key on every mesh that has one. A body changes with its build, so the player measures it after
 * this (player.loadAvatar's `shape`); a hairstyle put on later takes it as it is put on.
 */
export function shape(root, kit, recipe) {
  const weight = kit.builds?.find((b) => b.id === recipe.build)?.weight ?? 0;
  root.traverse?.((obj) => {
    const i = obj.morphTargetDictionary?.[BUILD_KEY];
    if (i !== undefined && obj.morphTargetInfluences) obj.morphTargetInfluences[i] = weight;
  });
}

const KINDS = [
  ["skin", /_SKIN/],
  ["hair", /_HAIR/],
  ["brow", /FaceBrow/],
  ["eyes", /EyeIris/],
  ["top", /Tops|Onepice/],
];

function srgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => v / 255);
}

const linear = (r, g, b) => new THREE.Color().setRGB(r, g, b, THREE.SRGBColorSpace);

/** Set the recipe's colours on the avatar's materials (the kit's parts are neutral; see build_kit.py). */
export function tint(vrm, kit, recipe) {
  const grey = kit.neutral.tint;
  const skin = linear(kit.neutral.skin, kit.neutral.skin, kit.neutral.skin).r;
  const hair = linear(...srgb(recipe.hairColor));
  const factors = {
    skin: linear(...srgb(recipe.skin)).multiplyScalar(1 / skin),
    hair: hair.clone().multiplyScalar(1 / grey),
    brow: linear(...srgb(recipe.hairColor).map((v) => v * 0.9)).multiplyScalar(1 / grey),
    eyes: linear(...srgb(recipe.eyes)).multiplyScalar(1 / grey),
    top: linear(...srgb(recipe.top)),
  };
  // VRoid draws hair's sheen as emission in the hair's own colour
  const sheen = hair.clone().multiplyScalar(0.7).addScalar(0.025);
  vrm.scene.traverse((obj) => {
    if (!obj.isMesh) return;
    for (const material of [].concat(obj.material)) {
      const kind = KINDS.find(([, pattern]) => pattern.test(material?.name ?? ""))?.[0];
      if (!kind || !material.shadeColorFactor) continue;
      material.userData.shade ??= material.shadeColorFactor.clone();
      material.color.copy(factors[kind]);
      material.shadeColorFactor.copy(material.userData.shade).multiply(factors[kind]);
      if (kind === "hair") material.emissive?.copy(sheen);
    }
  });
}

/** Hairstyle and colours, for a body of the kit just loaded. */
export async function dress(vrm, kit, recipe) {
  const worn = await wearHair(vrm, kit, recipe);
  tint(vrm, kit, recipe);
  return worn;
}

/** The parts of a list the maker offers: not the hidden ones. */
export const offered = (list) => list.filter((item) => !item.hidden);

/** The recipe with its body as the maker offers it (a hidden body as the one it is like). */
export function offeredRecipe(kit, recipe) {
  const body = kit.bodies.find((b) => b.id === recipe.body);
  return body?.hidden && body.like ? { ...recipe, body: body.like } : recipe;
}

/** A seed for randomRecipe(): 32 random bits. */
export function newSeed() {
  return crypto.getRandomValues?.(new Uint32Array(1))[0] ?? Math.floor(Math.random() * 2 ** 32);
}

// mulberry32: numbers in [0, 1) from a 32-bit seed, the same ones every time for the same seed
function seeded(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), a | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32;
  };
}

// Hair colours nobody is born with: the dice may draw them, a viewer's first look does not.
const DYED = new Set(["Blue", "Purple", "Pink", "Green"]);

/**
 * A recipe with one of each part drawn at random from `seed`: one seed, one avatar. `natural`
 * leaves out dyed hair; the other parts are drawn the same either way.
 */
export function randomRecipe(kit, seed = newSeed(), { natural = false } = {}) {
  const random = seeded(seed);
  const any = (list) => list[Math.floor(random() * list.length)];
  const hex = (list) => any(list).hex;
  const hairColors = natural ? kit.hairColor.filter((c) => !DYED.has(c.name)) : kit.hairColor;
  const recipe = {
    body: any(offered(kit.bodies)).id,
    hair: any(kit.hair).id,
    skin: hex(kit.skin),
    hairColor: hex(hairColors.length ? hairColors : kit.hairColor),
    eyes: hex(kit.eyes),
    top: hex(kit.top),
  };
  // drawn last, so a seed gives the look it gave before there were builds, in some build
  const builds = offered(kit.builds ?? []);
  if (builds.length) recipe.build = shared(builds, random()).id;
  return recipe;
}

/** The item a number in [0, 1) falls on, each item taking its `share` of the line (equal without). */
function shared(items, x) {
  const total = items.reduce((sum, item) => sum + (item.share ?? 1), 0);
  let at = x * total;
  for (const item of items) {
    at -= item.share ?? 1;
    if (at < 0) return item;
  }
  return items[items.length - 1];
}
