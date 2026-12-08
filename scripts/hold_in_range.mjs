/**
 * A sign measured from video held to the joints' ranges (src/anatomy.js). solve_video.py gives
 * each frame the hand it sees, with no limit on the wrist, and of the 10,829 such signs 2,631 had
 * a joint folded 90° or more past its range (2026-12-07): Chinese PRISON's hand bent back at the
 * shoulder, Indian TOILET's wrist folded. A fitted sign is held to the ranges as it is fitted
 * (fit_arm.mjs); a measured one is held to them here, as it is baked (bake_clips.mjs). A fitted
 * sign is held here too, to 30° past: a change of the hand added where a stroke ended was fitted
 * for neither (DGS WIESE, 94°).
 *
 * At each key of an arm, as the player plays it (the keys unwrapped, check_joints.mjs):
 *   the forearm's turn past pronation or supination is taken out by turning the forearm about its
 *   own length, which leaves the wrist where the video put it and turns the hand with it;
 *   the wrist's bend past its ellipse is taken out by bending the hand back toward the forearm, the
 *   same way it was bent, which leaves the forearm and the hand's turn as they were.
 * Each to LIMIT past the range (a supple signer), no further. The forearm and hand get a key at
 * every time any bone of that arm has one, the same pose where nothing was past (a key on a
 * straight blend changes no frame). An arm with nothing past keeps its keys.
 *
 *   node scripts/hold_in_range.mjs [--ids csl/video/…,…] [--languages csl,ins]   what it would change
 *   node scripts/hold_in_range.mjs --self-test   an arm folded both ways held (to 5° and to 30°), one in range left alone
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as THREE from "three";
import { armAngles, normalizedArm } from "../src/anatomy.js";
import { sampleTrack } from "../src/vrm.js";
import { REST_ARM } from "../src/body.js";
import { anglesAt, unwrapped } from "./check_joints.mjs";

export const LIMIT = 5;
const TAU = 2 * Math.PI;
const CHAIN = ["Shoulder", "UpperArm", "LowerArm", "Hand"];
const restOf = (name) => (name === "rightUpperArm" ? [0, 0, REST_ARM] : name === "leftUpperArm" ? [0, 0, -REST_ARM] : [0, 0, 0]);
const quatOf = (e) => new THREE.Quaternion().setFromEuler(new THREE.Euler(e[0], e[1], e[2], "XYZ"));

/** The euler of q nearest `prev`, as the player's retargeting writes a key (body.js unwrapArms). */
function eulerNear(q, prev) {
  const e = new THREE.Euler().setFromQuaternion(q, "XYZ");
  const a = [e.x, e.y, e.z];
  const b = [e.x + Math.PI, Math.PI - e.y, e.z + Math.PI];
  const near = (s) => s.map((x, i) => x + TAU * Math.round((prev[i] - x) / TAU));
  const d = (s) => s.reduce((sum, x, i) => sum + (x - prev[i]) ** 2, 0);
  const [na, nb] = [near(a), near(b)];
  return d(na) <= d(nb) ? na : nb;
}

/** One side's local rotations at time t (rest included) and its joint angles. */
function poseAt(bones, side, t) {
  const local = {};
  for (const b of CHAIN) {
    const name = side + b;
    const e = bones[name] ? sampleTrack(bones[name], t) : [0, 0, 0];
    const r = restOf(name);
    local[b] = quatOf([e[0] + r[0], e[1] + r[1], e[2] + r[2]]);
  }
  return local;
}

function measure(side, local) {
  const world = new Map();
  let q = new THREE.Quaternion();
  for (const b of CHAIN) {
    q = q.clone().multiply(local[b]);
    world.set(side + b, q);
  }
  return { world, angles: armAngles(normalizedArm(side, (n) => world.get(n), THREE.Vector3)) };
}

const past = (a) => Math.max(a?.wristPast ?? 0, a?.twistPast ?? 0);

/** The forearm turned about its own length by `rad` (its bone lies along ∓x at T-pose). */
const turned = (lower, rad) => lower.clone().multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), rad));

const TURN = 80; // pronation and supination are both 80° (RANGES.forearm)
const off = (a, b) => Math.abs(((a - b + 540) % 360) - 180);

/**
 * One key's forearm and hand, held to the ranges. `turn` is the forearm's turn followed from key
 * to key (a turn past 180° is not the other way's 180° less: Chinese MARCH's hand went on from
 * 150° to 210°, which, read as -150°, held each key to opposite limits and the blend between
 * them round through the 180° they skip).
 */
function holdKey(side, local, turn, limit) {
  let { angles } = measure(side, local);
  const out = { ...local };
  const target = Math.max(-TURN - limit, Math.min(TURN + limit, turn ?? 0));
  if (turn != null && Math.abs(target - turn) > 0.01) {
    const by = ((target - turn) * Math.PI) / 180;
    const best = [by, -by]
      .map((rad) => {
        const lower = turned(local.LowerArm, rad);
        return { lower, angles: measure(side, { ...out, LowerArm: lower }).angles };
      })
      .sort((a, b) => off(a.angles?.twist ?? 0, target) - off(b.angles?.twist ?? 0, target))[0];
    out.LowerArm = best.lower;
    angles = best.angles;
  }
  if ((angles?.wristPast ?? 0) > limit) {
    const { world } = measure(side, out);
    const sign = side === "right" ? -1 : 1;
    const along = (name) => new THREE.Vector3(sign, 0, 0).applyQuaternion(world.get(side + name));
    const a = along("LowerArm");
    const f = along("Hand");
    const k = new THREE.Vector3().crossVectors(a, f);
    if (k.lengthSq() > 1e-12) {
      k.normalize();
      const by = ((angles.wristPast - limit) * Math.PI) / 180;
      const hand = new THREE.Quaternion().setFromAxisAngle(k, -by).multiply(world.get(side + "Hand"));
      const local = world.get(side + "LowerArm").clone().invert().multiply(hand);
      const next = measure(side, { ...out, Hand: local }).angles;
      if ((next?.wristPast ?? 0) < angles.wristPast) {
        out.Hand = local;
        angles = next;
      }
    }
  }
  return { out, angles };
}

/**
 * The clip with each arm held to the ranges, and what changed:
 * { clip, keys: keys changed, worst: [before, after] degrees past }. `limit`: how far past a range
 * is let be (a sign fitted from a description is held only where it goes 30° past, bake_clips.mjs).
 */
export function holdInRange(clip, { limit = LIMIT } = {}) {
  const u = unwrapped(clip);
  const bones = { ...clip.bones };
  let keys = 0;
  let before = 0;
  let after = 0;
  for (const side of ["right", "left"]) {
    const lowerName = side + "LowerArm";
    const handName = side + "Hand";
    if (!u.bones[lowerName] || !u.bones[handName]) continue;
    const times = [...new Set(CHAIN.flatMap((b) => (u.bones[side + b] ?? []).map(([t]) => t)))].sort((x, y) => x - y);
    const poses = times.map((t) => poseAt(u.bones, side, t));
    const worst = Math.max(...poses.map((p) => past(measure(side, p).angles)));
    before = Math.max(before, worst);
    if (worst <= limit) {
      after = Math.max(after, worst);
      continue;
    }
    const lower = [];
    const hand = [];
    let prevLower = u.bones[lowerName][0][1];
    let prevHand = u.bones[handName][0][1];
    let turn = null;
    times.forEach((t, i) => {
      const twist = measure(side, poses[i]).angles?.twist ?? null;
      // the turn followed on from the key before; lost where the elbow is too straight to tell
      turn = twist == null ? null : turn == null ? twist : twist + 360 * Math.round((turn - twist) / 360);
      const { out, angles } = holdKey(side, poses[i], turn, limit);
      if (out.LowerArm !== poses[i].LowerArm || out.Hand !== poses[i].Hand) keys++;
      after = Math.max(after, past(angles));
      prevLower = eulerNear(out.LowerArm, prevLower);
      prevHand = eulerNear(out.Hand, prevHand);
      lower.push([t, prevLower]);
      hand.push([t, prevHand]);
    });
    bones[lowerName] = lower;
    bones[handName] = hand;
  }
  return { clip: keys ? { ...clip, bones } : clip, keys, worst: [before, after] };
}

function main() {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
  const argv = process.argv.slice(2);
  const opt = (name) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : null);
  const ids = opt("--ids") ? new Set(opt("--ids").split(",")) : null;
  const languages = opt("--languages") ? new Set(opt("--languages").split(",")) : null;
  const load = (p) => JSON.parse(readFileSync(path.join(root, p), "utf8"));
  let n = 0;
  let changed = 0;
  const bands = { before: [0, 0, 0], after: [0, 0, 0] };
  const band = (row, d) => [15, 45, 90].forEach((cut, i) => (row[i] += d >= cut));
  for (const pack of load("data/signs/index.json").packs) {
    for (const desc of load(pack.path).signs ?? []) {
      if (!desc.recorded || desc.review?.status !== "approved") continue;
      if (ids && !ids.has(desc.id)) continue;
      if (languages && !languages.has(desc.id.split("/")[0])) continue;
      let clip;
      try {
        clip = load(desc.recorded);
      } catch {
        continue;
      }
      const { keys, worst } = holdInRange(clip);
      n++;
      changed += keys > 0;
      band(bands.before, worst[0]);
      band(bands.after, worst[1]);
      if (ids) console.log(`${desc.id}  ${keys} keys  worst ${worst[0].toFixed(1)}° → ${worst[1].toFixed(1)}° past (at the keys)`);
    }
  }
  console.log(`${n} signs measured from video, ${changed} changed; at the keys, past by 15°, 45°, 90°: before ${bands.before.join(", ")}, after ${bands.after.join(", ")}`);
}

/** Against arms whose faults are known, played frame by frame as check_joints.mjs plays them. */
function selfTest() {
  const worst = (clip) => {
    const u = unwrapped(clip);
    let w = 0;
    for (let t = 0; t <= clip.duration + 1e-6; t += 1 / 30) w = Math.max(w, past(anglesAt(u, t).right));
    return w;
  };
  // the elbow bent 90°, the forearm turned 180° (read +180° at one key, -180° at the others), the
  // wrist bending on to 69° past its range
  const folded = {
    duration: 1,
    bones: {
      rightUpperArm: [[0, [0, 0, 0]], [1, [0, 0, 0]]],
      rightLowerArm: [[0, [0, -1.6, 0]], [0.5, [1.2, -1.6, 0]], [1, [2.6, -1.6, 0]]],
      rightHand: [[0, [0, 0, 0]], [0.5, [0, 0, 1.8]], [1, [0, 0, 2.6]]],
    },
  };
  // the elbow bent 69°, the thumb up, the wrist a little bent
  const inRange = { duration: 1, bones: { rightUpperArm: [[0, [0, 0, 0]]], rightLowerArm: [[0, [0, 1.2, 0]]], rightHand: [[0, [0, 0, 0.3]]] } };
  const cases = [
    ["folded", folded, (before, after, held) => before > 90 && after <= LIMIT + 0.5 && held.keys > 0],
    ["in range", inRange, (before, after, held) => before <= LIMIT && held.clip === inRange && held.keys === 0],
    // a fitted sign is let go 30° past: held to that, not to LIMIT
    ["folded, held to 30°", folded, (before, after, held) => before > 90 && after <= 30.5 && after > LIMIT + 10 && held.keys > 0, { limit: 30 }],
  ];
  let failed = 0;
  for (const [name, clip, ok, opts] of cases) {
    const held = holdInRange(clip, opts);
    const [before, after] = [worst(clip), worst(held.clip)];
    if (!ok(before, after, held)) {
      failed++;
      console.error(`  ${name}: ${before.toFixed(1)}° past before, ${after.toFixed(1)}° after, ${held.keys} keys changed`);
    }
  }
  console.log(`hold_in_range self-test: ${cases.length - failed} of ${cases.length} as expected`);
  if (failed) process.exit(1);
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) (process.argv.includes("--self-test") ? selfTest() : main());
