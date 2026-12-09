/**
 * Whether the arms pass through the body or each other: each sign's clip played as the player
 * plays it (on its signer, retargeted, with the loop's hold and return to rest; src/player.js
 * applyCycle), and at each frame:
 *
 *   upperArm, forearm, wrist, hand: how far that part's middle line is short of the room it
 *     needs out of the trunk, neck or head (src/body.js bodySolid, level slices of the baked
 *     body, and room(): none at the body's side, where an arm at rest hangs against it, 2.5 cm
 *     in front and behind, where an arm half in is hidden). The trunk low on the hips, where the
 *     hands hang at rest, is left out, as the player's clearance leaves it. 1 cm short is an arm
 *     into the body; 3 cm deep in it.
 *   fingers: how deep the thumb and fingers go into the trunk, neck or head: each digit's joints
 *     past the knuckle and its tip (the distal bone's 0.85 past its end), the deepest of them.
 *     The hand's middle line can be clear while a thumb held across it is in the chest (Argentine
 *     LEY's open hand on a fuller chest, Brazilian CORAÇÃO's fingers 5 cm in, 2026-12-04). A
 *     fingertip resting on the skin has its middle half a centimetre out; 1 cm in is a finger
 *     into the body, 3 cm deep in it.
 *   arms: how near the middle lines of the two arms come (upper arms and forearms), less the
 *     two arms' thickness (ARM): under 0, one arm is in the other.
 *   handArm: how near either hand's middle line comes to the other arm, less their thickness.
 *     Hands may touch and clasp each other, so hand against hand is not counted.
 *   elbowFlip: in any 0.2 s, how much further the elbow travels than the wrist (cm, as a
 *     negative number so that worse is lower, like the others). Moving the hand, the elbow
 *     travels less than the wrist, being nearer the shoulder; an elbow that swings round while
 *     the hand hardly moves is the arm changing from one way of holding it to another (Libras
 *     ESSE: from an elbow raised beside the shoulder to an arm held out).
 *   wing: how far the elbow is over the shoulder while the hand hangs under the elbow (cm,
 *     negative): an arm held like a wing, a shirt's sleeve stretched up with it.
 *
 * Per sign, each measure's worst frame (cm, and where in the loop) goes to --out as a line of
 * JSON, signer by signer as each is done; the table counts the signs past each threshold.
 *
 * Usage: python3 -m http.server 8765 &
 *        node scripts/check_arms.mjs                      every sign of dist/signs, video or not
 *        node scripts/check_arms.mjs --signs 800 [--seed 1]   a fixed sample
 *        node scripts/check_arms.mjs --shard 0/4 --out data/runs/arms-0.jsonl   a quarter (by signer)
 *        node scripts/check_arms.mjs --ids bzs/signpuddle/esse,…   those signs only
 *        node scripts/check_arms.mjs --summary data/runs/arms-*.jsonl   the table of runs already made
 *        [--languages bzs,gsg] [--fps 15] [--clips clips,data/clips/converted]   (the clips as baked, not as drawn)
 *        [--dist dist-next/signs]   the signs and signers of a render made elsewhere (default dist/signs)
 *        [--as m-latino]   every sign of the sample on that signer (avatars/out/{id}.vrm), not its
 *                          own: a signer rebuilt (another build, roster.json) checked before it draws
 *        [--code .old-src]   play the clips with the player in that folder (a copy of src/ as it
 *                            was, to compare): the measuring is src/body.js's all the same
 */
import { chromium } from "playwright";
import { appendFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const baseUrl = process.env.MARIONET_URL || "http://127.0.0.1:8765";
const argv = process.argv.slice(2);
const opt = (name, fallback) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : fallback);

// thresholds, cm: [half in, all in]
const BODY = [-1, -3];
const BETWEEN = [-1, -2.5];
const MEASURES = { upperArm: BODY, forearm: BODY, wrist: BODY, hand: BODY, fingers: BODY, arms: BETWEEN, handArm: BETWEEN, elbowFlip: [-8, -15], wing: [-3, -8] };

function summary(rows) {
  const n = rows.length;
  const pct = (k) => `${((100 * k) / n).toFixed(1)}%`.padStart(7);
  const lines = [`${n} signs; per measure, the signs whose worst frame is past the first and second threshold (cm), and where the first ones are`];
  for (const [m, [a, b]] of Object.entries(MEASURES)) {
    const worst = rows.map((r) => r.worst[m]).filter(Boolean);
    const past = (c) => worst.filter((x) => x.gap < c);
    const phases = {};
    const bodies = {};
    for (const x of past(a)) {
      phases[x.phase] = (phases[x.phase] ?? 0) + 1;
      if (x.body) bodies[x.body] = (bodies[x.body] ?? 0) + 1;
    }
    lines.push(`${m.padEnd(9)} ${String(a).padStart(4)} ${pct(past(a).length)}  ${String(b).padStart(4)} ${pct(past(b).length)}   ${JSON.stringify(phases)} ${JSON.stringify(bodies)}`);
  }
  const into = ["upperArm", "forearm", "wrist", "arms", "handArm"];
  const bad = rows.filter((r) => into.some((m) => r.worst[m] && r.worst[m].gap < MEASURES[m][0])).length;
  lines.push(`an arm into the body or the other arm (${into.join(", ")}): ${pct(bad)} (${bad})`);
  const fingers = rows.filter((r) => r.worst.fingers && r.worst.fingers.gap < MEASURES.fingers[0]).length;
  lines.push(`a thumb or finger into the body (fingers): ${pct(fingers)} (${fingers})`);
  return lines.join("\n");
}

if (argv.includes("--summary")) {
  const files = argv.slice(argv.indexOf("--summary") + 1).filter((f) => !f.startsWith("--"));
  const rows = files.flatMap((f) => readFileSync(f, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)));
  console.log(summary(rows));
  process.exit(0);
}

const fps = Number(opt("--fps", 15));
const code = opt("--code", "src");
const out = path.resolve(root, opt("--out", "data/runs/arms.jsonl"));
const ids = opt("--ids", null)?.split(",");
const shard = opt("--shard", null)?.split("/").map(Number);
const dist = opt("--dist", "dist/signs");
const languages = opt("--languages", null)?.split(",") ?? readdirSync(path.join(root, dist)).filter((d) => existsSync(path.join(root, dist, d, "manifest.json")));

// Every sign with a clip (a video or the 3D player's only), with its signer. With --clips, the
// clips as baked there (data/clips/converted) rather than as last drawn: to check a bake before
// drawing it.
const clipsDir = opt("--clips", null);
const baked = clipsDir
  ? new Map(clipsDir.split(",").flatMap((dir) => JSON.parse(readFileSync(path.join(root, dir, "index.json"), "utf8")).clips.map((c) => [c.id, path.join(root, dir, c.path)])))
  : null;
let signs = [];
for (const iso of languages) {
  const manifest = JSON.parse(readFileSync(path.join(root, dist, iso, "manifest.json"), "utf8"));
  for (const s of manifest.signs) {
    if (!s.avatar) continue;
    const clip = baked ? baked.get(s.id) : path.join(root, dist, iso, `${s.slug}.clip.json`);
    if (clip && existsSync(clip)) signs.push({ id: s.id, iso, avatar: s.avatar, clip });
  }
}
if (ids) signs = signs.filter((s) => ids.includes(s.id));
else if (argv.includes("--signs")) {
  // a fixed sample: the same signs each run with the same seed
  let x = Number(opt("--seed", 1)) >>> 0 || 1;
  const rand = () => ((x = (x * 1664525 + 1013904223) >>> 0) / 2 ** 32);
  for (let i = signs.length - 1; i > 0; i--) {
    const j = Math.floor(rand() * (i + 1));
    [signs[i], signs[j]] = [signs[j], signs[i]];
  }
  signs = signs.slice(0, Number(opt("--signs", 1000)));
}
const as = opt("--as", null);
if (as) signs = signs.map((s) => ({ ...s, avatar: as }));
const avatars = [...new Set(signs.map((s) => s.avatar))].sort();
const mine = shard ? avatars.filter((_, i) => i % shard[1] === shard[0]) : avatars;
signs = signs.filter((s) => mine.includes(s.avatar));
// A run that stopped goes on: signers already in --out are done.
const done = new Set(existsSync(out) ? readFileSync(out, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l).avatar) : []);
console.log(`${signs.length} signs, ${mine.length} signers${done.size ? `, ${done.size} done before` : ""}`);

/** In the page: per sign, each measure's worst frame over the loop. */
async function measure({ avatar, clips, fps, code }) {
  const vrmMod = await import(`./${code}/vrm.js`);
  const body = await import("./src/body.js");
  const { applyCycle, cycleLength } = await import(`./${code}/player.js`);
  const THREE = await import("three");
  // one signer loaded at a time, kept across batches
  if (window.__arms?.avatar !== avatar) {
    const v = await vrmMod.loadVrm(`/avatars/out/${avatar}.vrm`);
    vrmMod.applyRestPose(v);
    const skel = { bones: body.readSkeleton(v) };
    window.__arms = { avatar, v, rest: vrmMod.snapshotPose(v), solid: body.measureBody(v, skel, { skin: true }).solid, P0: body.posed(skel, {}) };
  }
  const { v, rest, solid, P0 } = window.__arms;
  const at = (n) => v.humanoid.getRawBoneNode(n)?.getWorldPosition(new THREE.Vector3());
  const ARM = 0.06; // two arms' half-thicknesses, 3 cm each
  const HAND_ARM = 0.042; // a hand's (1.2 cm) and an arm's
  // the nearest the segments ab and cd come
  const segments = (a, b, c, d) => {
    const u = b.clone().sub(a);
    const w = d.clone().sub(c);
    const r = a.clone().sub(c);
    const A = u.dot(u);
    const E = w.dot(w);
    const F = w.dot(r);
    let s = 0;
    let t = 0;
    const C = u.dot(r);
    const B = u.dot(w);
    const den = A * E - B * B;
    s = den > 1e-12 ? Math.min(1, Math.max(0, (B * F - C * E) / den)) : 0;
    t = (B * s + F) / E;
    if (t < 0) [t, s] = [0, Math.min(1, Math.max(0, -C / A))];
    else if (t > 1) [t, s] = [1, Math.min(1, Math.max(0, (B - C) / A))];
    return a.clone().addScaledVector(u, s).distanceTo(c.clone().addScaledVector(w, t));
  };
  const PARTS = {
    upperArm: ["UpperArm", "LowerArm", [0.6, 0.8, 1]], // nearer the shoulder it lies against the chest at rest
    forearm: ["LowerArm", "Hand", [0.25, 0.5, 0.75]],
    wrist: ["LowerArm", "Hand", [1]],
    hand: ["Hand", "MiddleProximal", [0.5, 1]],
  };
  // per digit, the joints past the knuckle; the tip is past the last
  const DIGITS = {
    Thumb: ["ThumbProximal", "ThumbDistal"],
    Index: ["IndexIntermediate", "IndexDistal"],
    Middle: ["MiddleIntermediate", "MiddleDistal"],
    Ring: ["RingIntermediate", "RingDistal"],
    Little: ["LittleIntermediate", "LittleDistal"],
  };
  const results = [];
  let restWorst = Infinity;
  for (const { id, clip } of clips) {
    const cycle = cycleLength(clip);
    const worst = {};
    const note = (m, gap, t, phase, extra) => {
      gap = +(gap * 100).toFixed(1);
      if (!worst[m] || gap < worst[m].gap) worst[m] = { gap, t: +t.toFixed(2), phase, ...extra };
    };
    const track = { right: [], left: [] };
    for (let f = 0; f <= Math.round(cycle * fps); f++) {
      const t = Math.min(f / fps, cycle);
      applyCycle(v, clip, rest, t);
      v.humanoid.update();
      v.scene.updateMatrixWorld(true);
      const phase = t <= clip.duration ? "clip" : t <= clip.duration + 0.6 ? "hold" : "return";
      const J = {};
      for (const side of ["right", "left"]) for (const b of ["UpperArm", "LowerArm", "Hand", "MiddleProximal"]) J[side + b] = at(side + b);
      for (const side of ["right", "left"]) {
        for (const [part, [a, b, us]] of Object.entries(PARTS)) {
          const [A, B] = [J[side + a], J[side + b]];
          if (!A || !B) continue;
          for (const u of us) {
            const s = solid.signed(A.clone().lerp(B, u), P0, true);
            if (s.d === Infinity) continue;
            const gap = s.d - body.room(s.n);
            if (f === 0 && part !== "hand") restWorst = Math.min(restWorst, gap * 100);
            note(part, gap, t, phase, { side, body: s.part });
          }
        }
      }
      for (const side of ["right", "left"]) {
        for (const [digit, [mid, end]] of Object.entries(DIGITS)) {
          const a = at(side + mid);
          const b = at(side + end);
          if (!a || !b) continue;
          for (const p of [a, b, b.clone().addScaledVector(b.clone().sub(a), 0.85)]) {
            const s = solid.signed(p, P0, true);
            if (s.d !== Infinity) note("fingers", s.d, t, phase, { side, digit, body: s.part });
          }
        }
      }
      for (const side of ["right", "left"]) {
        const [S, E, W] = [J[side + "UpperArm"], J[side + "LowerArm"], J[side + "Hand"]];
        if (!S || !E || !W) continue;
        const tr = track[side];
        tr.push({ E, W });
        // over the last 0.2 s, the elbow's way against the wrist's
        const back = Math.round(0.2 * fps);
        if (tr.length > back) {
          let e = 0;
          let w = 0;
          for (let k = tr.length - back; k < tr.length; k++) {
            e += tr[k].E.distanceTo(tr[k - 1].E);
            w += tr[k].W.distanceTo(tr[k - 1].W);
          }
          note("elbowFlip", -Math.max(0, e - w), t, phase, { side });
        }
        if (W.y < E.y) note("wing", -Math.max(0, E.y - S.y), t, phase, { side });
      }
      const seg = (side, a, b) => [J[side + a], J[side + b]];
      if (J.rightHand && J.leftHand) {
        for (const [p, q] of [["UpperArm", "LowerArm"], ["LowerArm", "Hand"]].flatMap((x) => [["UpperArm", "LowerArm"], ["LowerArm", "Hand"]].map((y) => [x, y]))) {
          note("arms", segments(...seg("right", ...p), ...seg("left", ...q)) - ARM, t, phase, { parts: `${p[0]}/${q[0]}` });
        }
        for (const [side, other] of [["right", "left"], ["left", "right"]]) {
          for (const p of [["UpperArm", "LowerArm"], ["LowerArm", "Hand"]]) {
            note("handArm", segments(...seg(side, "Hand", "MiddleProximal"), ...seg(other, ...p)) - HAND_ARM, t, phase, { side, parts: p[0] });
          }
        }
      }
    }
    // what the retargeter did (src/body.js): per side the hand's miss and lift (cm), and where it parted the arms
    const shown = vrmMod.retargetedClip?.(v, clip);
    const did = shown?.retargeted
      ? {
          ...Object.fromEntries(Object.entries(shown.retargeted).map(([side, r]) => [side, { miss: r.missCm, lift: r.liftCm ?? 0, back: r.backCm ?? null, ...(r.rise && { rise: r.riseCm }), ...(r.on && { on: r.on }), ...(r.near && { near: r.near }), ...(r.broughtCm != null && { brought: r.broughtCm }) }])),
          parted: (shown.separated?.length ?? 0) + (shown.separatedBack?.length ?? 0),
        }
      : null;
    results.push({ id, avatar, worst, ...(did && { did }) });
  }
  return { results, rest: +restWorst.toFixed(1) };
}

const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage();
page.on("pageerror", (e) => console.error("page:", e.message));
// several runs side by side start slowly
await page.goto(`${baseUrl}/render.html?w=64&h=64&scale=1`, { waitUntil: "load", timeout: 90000 });
await page.waitForFunction(() => window.marionetRender?.ready, null, { timeout: 90000 });
mkdirSync(path.dirname(out), { recursive: true });
if (!done.size) writeFileSync(out, "");
try {
  for (const avatar of mine) {
    if (done.has(avatar)) continue;
    const list = signs.filter((s) => s.avatar === avatar);
    const started = Date.now();
    // in batches, so the page is not handed a few thousand clips at once
    let rest = null;
    const rows = [];
    for (let i = 0; i < list.length; i += 200) {
      const clips = list.slice(i, i + 200).map((s) => ({ id: s.id, clip: JSON.parse(readFileSync(s.clip, "utf8")) }));
      const r = await page.evaluate(measure, { avatar, clips, fps, code });
      rows.push(...r.results);
      rest = r.rest;
    }
    appendFileSync(out, rows.map((r) => JSON.stringify(r)).join("\n") + (rows.length ? "\n" : ""));
    process.stdout.write(`  ${avatar}: ${rows.length} signs in ${((Date.now() - started) / 1000).toFixed(0)} s; at rest the arms are ${rest} cm from the room they need at worst\n`);
  }
} finally {
  await browser.close();
}
const rows = readFileSync(out, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
console.log(`\n${summary(rows)}\n→ ${path.relative(root, out)}`);
