/**
 * Whether the signs bend any joint further than a human joint bends (src/anatomy.js): each baked
 * clip's eulers played on the normalized VRM skeleton, without an avatar or a browser, so that
 * every sign can be checked in a minute. Per sign and side, the worst frame of each measure:
 *
 *   wrist     degrees past the wrist's range (flexion 80°, extension 70°, radial 20°, ulnar 30°)
 *   twist     degrees past the forearm's turn (pronation and supination 80° from the thumb up)
 *   elbow     degrees past 150° closed
 *
 * The clip on the sample, its arms' keys unwrapped as the player unwraps them (`unwrapped()`;
 * `--as-baked` measures the eulers as written): the player's retargeting turns the arm for each
 * signer's build and keeps the hand facing as it did, so it changes these little; check_arms.mjs
 * plays the signs on their signers.
 *
 * Usage:
 *   node scripts/check_joints.mjs                         every clip of clips/ and data/clips/converted
 *   node scripts/check_joints.mjs --ids bzs/signpuddle/cocaina,…   [--frames] those, with each frame's angles
 *   [--clips clips,data/clips/converted] [--languages bzs,ase] [--fps 30] [--as-baked]
 *   [--out data/runs/joints.jsonl]   one line per sign that goes past a range by 5° or more
 *   [--gate data/runs/joints-before.jsonl]   fail if more signs go 15° past than in that run
 *   node scripts/check_joints.mjs --self-test        the measure against arms whose angles are known
 */
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as THREE from "three";
import { armAngles, normalizedArm } from "../src/anatomy.js";
import { sampleTrack } from "../src/vrm.js";
import { REST_ARM } from "../src/body.js";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const argv = process.argv.slice(2);
const opt = (name, fallback) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : fallback);
const fps = Number(opt("--fps", 30));
const ids = opt("--ids", null)?.split(",");
const languages = opt("--languages", null)?.split(",");
const out = opt("--out", null);
const frames = argv.includes("--frames");
const asBaked = argv.includes("--as-baked");
const NOTE = 5;
const THRESHOLDS = [15, 45];
const MEASURES = ["wrist", "twist", "elbow"];

const CHAIN = ["Shoulder", "UpperArm", "LowerArm", "Hand"];
const restOf = (name) => (name === "rightUpperArm" ? [0, 0, REST_ARM] : name === "leftUpperArm" ? [0, 0, -REST_ARM] : [0, 0, 0]);
const euler = new THREE.Euler();
const TAU = 2 * Math.PI;

/**
 * The clip as the player plays it: its retargeting (src/body.js, unwrapArms) writes each key of
 * the arms as the euler of its orientation nearest the key before, so that a bone blends the
 * short way. Without it, a hand keyed at [-1.68, 2.99, -1.9] rises from rest through half a
 * turn that [1.46, 0.15, 1.24], the same hand, does not take. The same rule as body.js's, which
 * is not exported (a change to that module redraws every video).
 */
export function unwrapped(clip) {
  const q = new THREE.Quaternion();
  const e = new THREE.Euler();
  const bones = { ...clip.bones };
  for (const side of ["right", "left"]) {
    for (const name of ["UpperArm", "LowerArm", "Hand"].map((b) => side + b)) {
      if (!bones[name]) continue;
      const r = restOf(name);
      let prev = null;
      bones[name] = bones[name].map(([t, v]) => {
        const full = v.map((x, i) => x + r[i]);
        if (!prev) {
          prev = full;
          return [t, v];
        }
        e.setFromQuaternion(q.setFromEuler(euler.set(...full)), "XYZ");
        const a = [e.x, e.y, e.z];
        const b = [e.x + Math.PI, Math.PI - e.y, e.z + Math.PI];
        const near = (s) => s.map((x, i) => x + TAU * Math.round((prev[i] - x) / TAU));
        const d = (s) => s.reduce((sum, x, i) => sum + (x - prev[i]) ** 2, 0);
        const [na, nb] = [near(a), near(b)];
        prev = d(na) <= d(nb) ? na : nb;
        return [t, prev.map((x, i) => x - r[i])];
      });
    }
  }
  return { ...clip, bones };
}

/** Each side's joint angles at time t of the clip, as applyClip poses it. */
export function anglesAt(clip, t) {
  const result = {};
  for (const side of ["right", "left"]) {
    if (!CHAIN.some((b) => clip.bones[side + b])) continue;
    const world = new Map();
    let q = new THREE.Quaternion();
    for (const b of CHAIN) {
      const name = side + b;
      const e = clip.bones[name] ? sampleTrack(clip.bones[name], t) : [0, 0, 0];
      const r = restOf(name);
      q = q.clone().multiply(new THREE.Quaternion().setFromEuler(euler.set(e[0] + r[0], e[1] + r[1], e[2] + r[2])));
      world.set(name, q);
    }
    result[side] = armAngles(normalizedArm(side, (n) => world.get(n), THREE.Vector3));
  }
  return result;
}

/**
 * The measure against arms whose angles are known: upper arm hanging, forearm forward (+z), the
 * hand turned by hand. Right arm: medial is +x; left arm: -x.
 */
function selfTest() {
  const d = Math.PI / 180;
  const arm = (side, fingers, palm, radial) => armAngles({ side, shoulder: [0, 0, 0], elbow: [0, -0.3, 0], wrist: [0, -0.3, 0.25], fingers, palm, radial });
  const m = (side) => (side === "right" ? 1 : -1);
  const cases = [];
  for (const side of ["right", "left"]) {
    const x = m(side);
    cases.push(
      [`${side} neutral`, arm(side, [0, 0, 1], [x, 0, 0], [0, 1, 0]), { flexion: 0, deviation: 0, twist: 0, wristPast: 0, twistPast: 0, elbow: 90 }],
      [`${side} flexed 60°`, arm(side, [x * Math.sin(60 * d), 0, Math.cos(60 * d)], [x * Math.cos(60 * d), 0, -Math.sin(60 * d)], [0, 1, 0]), { flexion: 60, deviation: 0, wristPast: 0 }],
      [`${side} folded back 170°`, arm(side, [-x * Math.sin(170 * d), 0, Math.cos(170 * d)], [x * Math.cos(170 * d), 0, Math.sin(170 * d)], [0, 1, 0]), { flexion: -170, wristPast: 100 }],
      [`${side} radial 40°`, arm(side, [0, Math.sin(40 * d), Math.cos(40 * d)], [x, 0, 0], [0, Math.cos(40 * d), -Math.sin(40 * d)]), { deviation: 40, wristPast: 20 }],
      [`${side} palm up`, arm(side, [0, 0, 1], [0, 1, 0], [-x, 0, 0]), { twist: 90, twistPast: 10, wristPast: 0 }],
      [`${side} palm down`, arm(side, [0, 0, 1], [0, -1, 0], [x, 0, 0]), { twist: -90, twistPast: 10, wristPast: 0 }],
    );
  }
  let failed = 0;
  for (const [name, got, want] of cases) {
    const wrong = Object.entries(want).filter(([k, v]) => Math.abs(got[k] - v) > 0.5);
    if (wrong.length) {
      failed++;
      console.error(`  ${name}: ${wrong.map(([k, v]) => `${k} ${got[k]}, not ${v}`).join("; ")}`);
    }
  }
  console.log(`check_joints self-test: ${cases.length - failed} of ${cases.length} as expected`);
  if (failed) process.exit(1);
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) (process.argv.includes("--self-test") ? selfTest() : main());

function main() {
const clips = [];
for (const dir of opt("--clips", "clips,data/clips/converted").split(",")) {
  const index = path.join(root, dir, "index.json");
  if (!existsSync(index)) continue;
  for (const c of JSON.parse(readFileSync(index, "utf8")).clips) {
    if (ids && !ids.includes(c.id)) continue;
    if (languages && !languages.includes(c.language)) continue;
    clips.push({ id: c.id, language: c.language, file: path.join(root, dir, c.path) });
  }
}

const rows = [];
let checked = 0;
for (const { id, language, file } of clips) {
  const baked = JSON.parse(readFileSync(file, "utf8"));
  const clip = asBaked ? baked : unwrapped(baked);
  checked++;
  const worst = {};
  const shown = [];
  const n = Math.max(1, Math.round(clip.duration * fps));
  for (let i = 0; i <= n; i++) {
    const t = (i / n) * clip.duration;
    const sides = anglesAt(clip, t);
    if (frames) shown.push({ t: +t.toFixed(2), ...sides });
    for (const [side, a] of Object.entries(sides)) {
      if (!a) continue;
      const past = { wrist: a.wristPast, twist: a.twistPast ?? 0, elbow: a.elbowPast };
      for (const m of MEASURES) {
        if (!worst[m] || past[m] > worst[m].past) {
          worst[m] = { past: past[m], side, t: +t.toFixed(2), flexion: a.flexion, deviation: a.deviation, twist: a.twist, elbow: a.elbow };
        }
      }
    }
  }
  if (frames) for (const f of shown) console.log(id, JSON.stringify(f));
  const max = Math.max(0, ...MEASURES.map((m) => worst[m]?.past ?? 0));
  if (max >= NOTE || ids) rows.push({ id, language, max, worst });
}

const pct = (k) => `${((100 * k) / Math.max(checked, 1)).toFixed(2)}%`;
console.log(`${checked} signs; past a joint's range by at least ${THRESHOLDS.join("° and ")}°:`);
for (const m of MEASURES) {
  const counts = THRESHOLDS.map((th) => rows.filter((r) => (r.worst[m]?.past ?? 0) >= th).length);
  console.log(`  ${m.padEnd(6)} ${counts.map((k) => `${String(k).padStart(6)} ${pct(k).padStart(7)}`).join("   ")}`);
}
const any = THRESHOLDS.map((th) => rows.filter((r) => r.max >= th).length);
console.log(`  any    ${any.map((k) => `${String(k).padStart(6)} ${pct(k).padStart(7)}`).join("   ")}`);
const byLanguage = {};
for (const r of rows.filter((r) => r.max >= THRESHOLDS[0])) byLanguage[r.language] = (byLanguage[r.language] ?? 0) + 1;
console.log(`  by language (${THRESHOLDS[0]}°): ${JSON.stringify(Object.fromEntries(Object.entries(byLanguage).sort((a, b) => b[1] - a[1])))}`);
if (ids) for (const r of rows) console.log(r.id, JSON.stringify(r.worst));
if (out) {
  writeFileSync(path.resolve(root, out), rows.map((r) => JSON.stringify(r)).join("\n") + "\n");
  console.log(`→ ${out}`);
}
const gate = opt("--gate", null);
if (gate) {
  const before = readFileSync(path.resolve(root, gate), "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
  const was = before.filter((r) => r.max >= THRESHOLDS[0]).length;
  if (any[0] > was) {
    console.error(`gate: ${any[0]} signs ${THRESHOLDS[0]}° past a range, ${was} in ${gate}`);
    process.exit(1);
  }
}
}
