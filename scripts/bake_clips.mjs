/**
 * Bake every SignDesc in the non-deferred packs that is ready for the dictionary (isPublishable:
 * compiles, and approved if it carries a review) to MarionetClip JSON.
 * No video: the clip is the compiler's output, written once so players need no compiler.
 * A sign listed by two packs is baked from the first: reviewed rows come before the lexicon's.
 *
 * Usage: node scripts/bake_clips.mjs           write clips/ + clips/index.json
 *        node scripts/bake_clips.mjs --check   fail if clips/ is stale
 *        node scripts/bake_clips.mjs --ids ase/asllex/tree,ase/asllex/cat --out data/runs/preview
 *          bake chosen signs from any pack (deferred ones too, drafts too) to review them
 * A pack with "clips": "<dir>" (signs converted by the thousand, data/clips/ being out of git) is
 * baked into that folder with its own index.json, and --check leaves it alone.
 * A sign with "recorded": "<file>" was measured from video (scripts/solve_video.py, out of git like the
 * other bulk clips): its clip is that file, copied, not compiled; it goes in when approved.
 */
import { compileSignDesc } from "../src/compile.js";
import { isCompilable, isPublishable, validateClip } from "../src/ir.js";
import { packSigns } from "../src/lexicon.js";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { holdInRange } from "./hold_in_range.mjs";

const FITTED_LIMIT = 30;

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const arg = (name) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : null;
};
const ids = arg("ids") ? new Set(arg("ids").split(",")) : null;
// A bake of chosen signs writes each folder's index.json with those signs only: into clips/ and
// data/clips/converted/ it emptied both (2026-12-06). Chosen signs go to a folder of their own.
if (ids && !arg("out")) throw new Error("--ids needs --out: the indexes of clips/ and the packs' folders list every sign");
const outDir = arg("out") ? join(root, arg("out")) : join(root, "clips");
const check = process.argv.includes("--check");
const load = (p) => JSON.parse(readFileSync(join(root, p), "utf8"));

const round = (v) => Math.round(v * 1e4) / 1e4;

function roundClip(clip) {
  const bones = {};
  for (const [bone, keys] of Object.entries(clip.bones)) {
    bones[bone] = keys.map(([t, e]) => [round(t), e.map(round)]);
  }
  const expressions = {};
  for (const [name, keys] of Object.entries(clip.expressions || {})) {
    expressions[name] = keys.map(([t, v]) => [round(t), round(v)]);
  }
  return { ...clip, duration: round(clip.duration), bones, expressions };
}

const index = [];
const stale = [];
const unrecorded = []; // recorded signs whose clip is not on this machine
const seen = new Set();
const ownIndex = new Map(); // a pack's own clips folder → its index
for (const pack of load("data/signs/index.json").packs) {
  if (pack.defer && !ids) continue;
  const own = pack.clips && !arg("out") ? join(root, pack.clips) : null;
  if (own && check) continue;
  const into = own ?? outDir;
  const list = own ? (ownIndex.get(own) ?? ownIndex.set(own, []).get(own)) : index;
  for (const desc of packSigns(load(pack.path))) {
    if (seen.has(desc.id)) continue;
    seen.add(desc.id);
    if (ids && !ids.has(desc.id)) continue;
    if (desc.recorded) {
      if (!ids && desc.review?.status !== "approved") continue;
      if (!existsSync(join(root, desc.recorded))) {
        unrecorded.push(desc.id);
        continue;
      }
    } else {
      if (!isCompilable(desc)) continue;
      if (!ids && !isPublishable(desc)) continue;
    }
    // a sign measured from video held to the joints' ranges as it is baked (hold_in_range.mjs); one
    // compiled from a description only where it goes FITTED_LIMIT past (its fits allow 10° and
    // seldom more, but a change of the hand after a stroke is added where the stroke ended: DGS
    // WIESE, 94°)
    const clip = roundClip(desc.recorded ? { ...holdInRange(load(desc.recorded)).clip, signDescId: desc.id } : holdInRange(compileSignDesc(desc), { limit: FITTED_LIMIT }).clip);
    const errors = validateClip(clip);
    if (errors.length) throw new Error(`${desc.id}: ${errors.join("; ")}`);
    const rel = `${desc.id}.json`;
    const text = JSON.stringify(clip) + "\n";
    const file = join(into, rel);
    let prev = null;
    try {
      prev = readFileSync(file, "utf8");
    } catch {
      /* missing */
    }
    if (check) {
      if (prev !== text) stale.push(rel);
    } else if (prev !== text) {
      // an unchanged clip is left alone, so a render reading the folder meanwhile never meets a half-written one
      mkdirSync(dirname(file), { recursive: true });
      writeFileSync(file, text);
    }
    list.push({ id: desc.id, language: desc.language, gloss: desc.gloss, duration: clip.duration, path: rel });
  }
}

const indexText = JSON.stringify({ schema: "marionet.clipindex/v0", clips: index }, null, 2) + "\n";
if (check) {
  let prev = null;
  try {
    prev = readFileSync(join(outDir, "index.json"), "utf8");
  } catch {
    /* missing */
  }
  if (prev !== indexText) stale.push("index.json");
  if (stale.length) {
    console.error(`clips/ is stale (${stale.join(", ")}); run node scripts/bake_clips.mjs`);
    process.exit(1);
  }
  console.log(`bake_clips ok  ${index.length} clips current`);
} else {
  if (unrecorded.length) console.warn(`${unrecorded.length} recorded signs have no clip here (${unrecorded.slice(0, 3).join(", ")}…): run scripts/ingest_video_signs.py`);
  writeFileSync(join(outDir, "index.json"), indexText);
  console.log(`baked ${index.length} clips → ${outDir.slice(root.length + 1)}/`);
  for (const [dir, list] of ownIndex) {
    writeFileSync(join(dir, "index.json"), JSON.stringify({ schema: "marionet.clipindex/v0", clips: list }) + "\n");
    console.log(`baked ${list.length} clips → ${dir.slice(root.length + 1)}/`);
  }
}
