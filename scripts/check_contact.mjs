/**
 * Whether the hand gets to where its sign says it goes: each sign's clip played as the player
 * plays it (on its signer, retargeted; src/player.js applyCycle), and for every place its
 * description puts a hand, the nearest that hand's contact site comes to it while the sign plays.
 *
 * check_arms.mjs and check_joints.mjs measure an arm in the body and a joint past its range: a
 * hand that stops short of where it should be passes both. ASL COCA-COLA (2026-12-05) had its L
 * hand's index in front of the chest, pointing at nothing, where its description put it on the
 * other upper arm. This is the check that sees that.
 *
 * What a sign's description says (src/ir.js), and what is measured:
 *   - the dominant hand's location, and each move's "to"; in a two-handed symmetric or
 *     alternating sign the other hand's too (mirrored), and in an asymmetric one the other
 *     hand's own location where it is on the body;
 *   - the contact site on the hand (`site`; ir.js SITES, as scripts/fit_arm.mjs places them:
 *     index, thumb, fingertips, palm, back, pinky-side), else the hand's centre where it is held
 *     in front of the chest or belly and elsewhere whichever part of the hand comes nearest
 *     ("hand": every joint and tip, the palm, its back, its edge): a sign that names no site
 *     says the hand is there, not which part of it (the compiler fits the location's pose and
 *     then turns the hand, so the index tip the location was fitted with moves);
 *   - the place, on this signer:
 *       face, head, neck, shoulder, chest: the point the location fits aimed at (fit_arm.mjs
 *         locationJobs), which src/body.js measures on every avatar (its anchors), moved off the
 *         skin as the fit held it (1 to 2.5 cm), aside as the two-handed fits put each hand
 *         (fit_arm.mjs two-hand), and by the hold's `offset`;
 *       chest-front, belly: the chest's or belly's point, 7 or 5 cm in front of it;
 *       upper-arm, forearm: the other arm, its middle line less an arm's half-thickness (3 cm):
 *         the nearest the site comes to the arm's surface; elbow: its joint, less the same;
 *       weak-hand: the other hand as it is shaped, the bones of its palm and fingers to their
 *         tips, less a finger's half-thickness (1 cm).
 * Per place also `touch`: the nearest any part of the hand (every joint and tip, the palm, its
 * back, its edge) comes to the skin of the trunk, neck or head (src/body.js's solid), or to the
 * other arm or hand. The site's distance says whether the hand reached the spot the description
 * names; `touch` whether it touched there at all (a fist's knuckles on the chest, its index
 * tip folded inside: off its spot, touching).
 * Per place, the nearest the site comes to it in any frame of the clip (the loop's hold and
 * return left out), in cm: a hand that passes through its place once has reached it. A sign's
 * distance is its worst place's; over 3 cm it is flagged (its hand never got there).
 * neutral-space, the fingerspelling station and rest are no place on the body and are not
 * measured, nor a sign measured from video (12c) that names no location.
 *
 * Usage: python3 -m http.server 8765 &
 *        node scripts/check_contact.mjs --signs 1600 --clips clips,data/clips/converted   a fixed sample
 *        node scripts/check_contact.mjs --ids ase/asllex/cocacola,…     those signs only
 *        node scripts/check_contact.mjs --prefix ase/asllex/           every sign whose id starts so
 *        node scripts/check_contact.mjs --summary data/runs/contact.jsonl   the table of a run
 *        node scripts/check_contact.mjs --self-test    the frozen COCA-COLA and STOP flagged, DON'T-KNOW and CAN'T pass
 *        [--out data/runs/contact.jsonl] [--seed 1] [--languages ase,bzs] [--fps 15] [--as m-latino|sample]
 *        [--trace]   each frame's distance, site and target, to see where a hand goes
 * Without --clips the clips are the drawn ones (dist/signs/{iso}/{slug}.clip.json), as the videos show them.
 * Each signer's signs go to --out as lines of JSON as the signer is done; a run that stopped
 * goes on from the signers already there.
 */
import { chromium } from "playwright";
import { appendFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const baseUrl = process.env.MARIONET_URL || "http://127.0.0.1:8765";
const argv = process.argv.slice(2);
const opt = (name, fallback) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : fallback);

const FLAG = 3; // cm: a hand this far from its place never got there
const FAR = 6;

// Where the fits put the index fingertip (fit_arm.mjs AT_INDEX) and how far off the skin
// (its locationJobs' gap), in metres; body.js names the point "right:{location}" or "neck".
const ON_BODY = {
  forehead: 0.012, eye: 0.025, nose: 0.012, cheek: 0.01, mouth: 0.012, chin: 0.012, head: 0.012, ear: 0.012,
  neck: 0.015, shoulder: 0.015, chest: 0.012,
};
// Held in front of the body: the hand's centre, so far out.
const IN_FRONT = { "chest-front": [0.07, "chest"], belly: [0.05, "belly"] };
// Two hands near the middle keep each to its own side (fit_arm.mjs two-hand: its x less the
// one-handed fit's), on the sample's face (f) or torso (t), scaled to this signer's.
const TWO_HANDED_ASIDE = {
  forehead: [-0.033, "f"], nose: [-0.036, "f"], mouth: [-0.036, "f"], chin: [-0.04, "f"], neck: [-0.045, "t"],
  "chest-front": [-0.05, "t"], belly: [-0.045, "t"],
};
// The other arm or hand: its bones, and how far from their middle line the surface is.
const ON_OTHER = {
  "upper-arm": [["UpperArm", "LowerArm"], 0.03],
  forearm: [["LowerArm", "Hand"], 0.03],
  // the crook of the other elbow (COCA-COLA's injection; fit_arm.mjs elbow aims 3.5 cm above the joint)
  elbow: [["LowerArm", "LowerArm"], 0.03],
  // the other hand as it is shaped: the bones of its palm and of each finger to its tip (an L hand's
  // index, a fist's knuckles), each a finger's half-thickness round
  "weak-hand": [["Hand", "Fingers"], 0.01],
};
const UNIT = { out: [0, 0, 1], in: [0, 0, -1], up: [0, 1, 0], down: [0, -1, 0], contra: [1, 0, 0], ipsi: [-1, 0, 0] };

const measured = (loc) => loc in ON_BODY || loc in IN_FRONT || loc in ON_OTHER;
// A description without a site: the hand's centre held in front of the chest or belly, and
// elsewhere whatever part of the hand comes nearest ("hand")
const defaultSite = (loc) => (loc in IN_FRONT ? "center" : "hand");

/**
 * The places a description puts a hand: [{ hand, location, site, offset, twoHanded }].
 * The dominant hand is the right one, as every clip is baked.
 */
export function placesOf(desc) {
  const out = [];
  const art = desc.dominant;
  if (!art) return out;
  const twoHanded = desc.handed === "2h-symmetric" || desc.handed === "2h-alternating";
  const seq = [];
  let site = art.site;
  seq.push({ location: art.location ?? "fs-station", site: art.site, offset: art.offset });
  for (const m of art.movement ?? []) {
    // a site belongs to its location: a move to another drops it unless the move gives its own
    if (m.type === "move" && m.to) {
      site = m.site;
      seq.push({ location: m.to, site, offset: m.offset });
    }
  }
  for (const s of seq) {
    if (!measured(s.location)) continue;
    out.push({ hand: "right", location: s.location, site: s.site ?? defaultSite(s.location), offset: s.offset ?? null, twoHanded });
    // the other hand mirrors the dominant one, on the body (not on itself)
    if (twoHanded && !(s.location in ON_OTHER)) out.push({ hand: "left", location: s.location, site: s.site ?? defaultSite(s.location), offset: s.offset ?? null, twoHanded });
  }
  const nd = desc.nondominant;
  if (desc.handed === "2h-asymmetric" && nd?.location && measured(nd.location) && !(nd.location in ON_OTHER)) {
    out.push({ hand: "left", location: nd.location, site: nd.site ?? defaultSite(nd.location), offset: nd.offset ?? null, twoHanded: false });
  }
  return out;
}

const contactOf = (desc) => {
  const c = desc.source?.phonology?.["Contact.2.0"];
  return c === "1" ? 1 : c === "0" ? 0 : null;
};
const datasetOf = (id) => id.split("/")[1];

function summary(rows) {
  const n = rows.length;
  if (!n) return "no signs";
  const pct = (k, of = n) => `${((100 * k) / of).toFixed(1)}%`;
  const flagged = rows.filter((r) => r.d > FLAG);
  const touching = rows.filter((r) => r.touch != null);
  const apart = touching.filter((r) => r.touch > FLAG);
  const lines = [
    `${n} signs with a place on the body, the other arm or hand; the hand's site never within ${FLAG} cm of one of its places: ${pct(flagged.length)} (${flagged.length}); ${FAR} cm: ${pct(rows.filter((r) => r.d > FAR).length)}`,
    `of the ${touching.length} with a place to touch, no part of the hand ever within ${FLAG} cm of the body part, arm or hand: ${pct(apart.length, touching.length)} (${apart.length}); ${FAR} cm: ${pct(touching.filter((r) => r.touch > FAR).length, touching.length)}`,
  ];
  const by = (key, label) => {
    const groups = {};
    for (const r of rows) for (const k of [].concat(key(r))) (groups[k] ??= { n: 0, f: 0 }), groups[k].n++, (groups[k].f += r.d > FLAG ? 1 : 0);
    lines.push(`by ${label} (off its place: site over ${FLAG} cm from it; apart: no part of the hand within ${FLAG} cm):`);
    const apartOf = {};
    for (const r of rows) for (const k of [].concat(key(r))) (apartOf[k] ??= [0, 0]), r.touch != null && (apartOf[k][0]++, (apartOf[k][1] += r.touch > FLAG ? 1 : 0));
    for (const [k, g] of Object.entries(groups).sort((a, b) => b[1].f / b[1].n - a[1].f / a[1].n || b[1].n - a[1].n)) {
      const [tn, tf] = apartOf[k];
      lines.push(`  ${String(k).padEnd(18)} ${String(g.n).padStart(6)} signs  ${pct(g.f, g.n).padStart(6)} off its place  ${tn ? `${pct(tf, tn).padStart(6)} apart` : ""}`);
    }
  };
  // a sign's location: the place that was furthest
  by((r) => r.worst.location, "the location furthest from the hand");
  by((r) => datasetOf(r.id), "where the sign came from");
  by((r) => r.handed, "hands");
  by((r) => (r.contact == null ? "not coded" : r.contact ? "contact" : "no contact"), "ASL-LEX's Contact");
  return lines.join("\n");
}

if (argv.includes("--summary")) {
  const files = argv.slice(argv.indexOf("--summary") + 1).filter((f, i, all) => !f.startsWith("--") && !all[i - 1]?.startsWith("--"));
  const rows = files.flatMap((f) => readFileSync(f, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)));
  console.log(summary(rows));
  const worst = rows.filter((r) => r.d > FLAG).sort((a, b) => b.d - a.d).slice(0, Number(opt("--worst", 20)));
  for (const r of worst) console.log(`  ${r.d.toFixed(1).padStart(5)} cm  ${r.id}  ${r.worst.hand} ${r.worst.site} → ${r.worst.location}  (${r.avatar}${r.touch != null ? `; any part of the hand ${r.touch} cm` : ""})`);
  process.exit(0);
}

/** In the page: per sign, the nearest each hand's site comes to each of its places over the clip. */
async function measure({ avatar, items, fps, ON_BODY, IN_FRONT, TWO_HANDED_ASIDE, ON_OTHER, UNIT }) {
  const vrmMod = await import("./src/vrm.js");
  const body = await import("./src/body.js");
  const { applyCycle } = await import("./src/player.js");
  const THREE = await import("three");
  const V = THREE.Vector3;
  const h0 = () => window.__contact.v.humanoid;
  if (window.__contact?.avatar !== avatar) {
    // "sample": the avatar the clips were fitted on, played as baked (where a fit's error is its own)
    const v = await vrmMod.loadVrm(avatar === "sample" ? vrmMod.sampleUrl() : `/avatars/out/${avatar}.vrm`);
    vrmMod.applyRestPose(v);
    const skel = { bones: body.readSkeleton(v) };
    const measuredBody = body.measureBody(v, skel, { skin: true });
    const P0 = body.posed(skel, {});
    // Each anchor where it was at T-pose, against its raw bone then (src/body.js anchors are
    // offsets from the skeleton's T-pose), so that it follows its bone's turn in any frame.
    const h = v.humanoid;
    const saved = new Map();
    const names = Object.keys(skel.bones);
    for (const n of names) {
      const node = h.getNormalizedBoneNode(n);
      if (node) saved.set(node, node.quaternion.clone());
    }
    const pos = v.scene.position.clone();
    const scale = v.scene.scale.clone();
    v.scene.position.set(0, 0, 0);
    v.scene.scale.set(1, 1, 1);
    for (const node of saved.keys()) node.quaternion.identity();
    h.update();
    v.scene.updateMatrixWorld(true);
    const anchors = {};
    for (const a of measuredBody.anchors) {
      const raw = h.getRawBoneNode(a.bone);
      const at = new V(...a.local).add(P0.p[a.bone]);
      anchors[a.name] = {
        bone: a.bone,
        off: at.sub(raw.getWorldPosition(new V())),
        normal: new V(...a.normal),
        q0inv: raw.getWorldQuaternion(new THREE.Quaternion()).invert(),
      };
    }
    v.scene.position.copy(pos);
    v.scene.scale.copy(scale);
    for (const [node, q] of saved) node.quaternion.copy(q);
    h.update();
    v.scene.updateMatrixWorld(true);
    window.__contact = {
      avatar, v, rest: vrmMod.snapshotPose(v), anchors, solid: measuredBody.solid, P0,
      kf: measuredBody.faceLen / 0.095, kt: measuredBody.torsoLen / 0.405,
    };
  }
  const { v, rest, anchors, kf, kt } = window.__contact;
  const h = h0();
  const raw = (n) => h.getRawBoneNode(n);
  const at = (n) => raw(n)?.getWorldPosition(new V());
  const tip = (side, finger) => {
    const d = raw(`${side}${finger}Distal`);
    return d ? (d.children[0] ?? d).getWorldPosition(new V()) : null;
  };
  // The parts of a hand a sign can touch with, as scripts/fit_arm.mjs's fitter places them
  const sitesOf = (side) => {
    const w = at(`${side}Hand`), mm = at(`${side}MiddleProximal`), im = at(`${side}IndexProximal`), lm = at(`${side}LittleProximal`);
    if (!w || !mm || !im || !lm) return null;
    const f = mm.clone().sub(w).normalize();
    const a = im.clone().sub(lm);
    a.sub(f.clone().multiplyScalar(a.dot(f))).normalize();
    const palm = (side === "right" ? a.clone().cross(f) : f.clone().cross(a)).normalize();
    const center = w.clone().lerp(mm, 0.6);
    const tips = ["Index", "Middle", "Ring"].map((d) => tip(side, d));
    return {
      index: tips[0],
      thumb: tip(side, "Thumb"),
      fingertips: tips[0].clone().add(tips[1]).add(tips[2]).multiplyScalar(1 / 3),
      palm: center.clone().addScaledVector(palm, 0.012),
      back: center.clone().addScaledVector(palm, -0.012),
      "pinky-side": lm.clone().lerp(w, 0.4),
      center,
      wrist: w,
      middleTip: tips[1],
      // the hand as segments: wrist to each knuckle, and each finger's bones to its tip
      bones: ["Thumb", "Index", "Middle", "Ring", "Little"].flatMap((d) => {
        const chain = [w, at(`${side}${d}${d === "Thumb" ? "Metacarpal" : "Proximal"}`) ?? at(`${side}${d}Proximal`), at(`${side}${d}Proximal`), at(`${side}${d}Intermediate`), at(`${side}${d}Distal`), tip(side, d)].filter(Boolean);
        return chain.slice(1).map((q, k) => [chain[k], q]).filter(([a, b]) => a.distanceToSquared(b) > 1e-8);
      }),
      // every point of the hand, for whether any part of it touches
      all: [
        ...["Thumb", "Index", "Middle", "Ring", "Little"].map((d) => tip(side, d)),
        ...["Thumb", "Index", "Middle", "Ring", "Little"].flatMap((d) => [at(`${side}${d}Intermediate`), at(`${side}${d}Distal`), at(`${side}${d}Proximal`)]),
        center.clone().addScaledVector(palm, 0.012), center.clone().addScaledVector(palm, -0.012), lm.clone().lerp(w, 0.4), w,
      ].filter(Boolean),
    };
  };
  // The signer's frame: which way is out (the face's normal) and which way the signer's left
  const neck = anchors.neck ?? anchors["right:chest"];
  const outSign = Math.sign(neck.normal.z) || 1;
  const leftward = Math.sign(at("leftUpperArm").x - at("rightUpperArm").x) || 1;
  const midX = () => at("hips").x;
  const anchorNow = (name) => {
    const a = anchors[name];
    if (!a) return null;
    const node = raw(a.bone);
    const turn = node.getWorldQuaternion(new THREE.Quaternion()).multiply(a.q0inv);
    return { p: a.off.clone().applyQuaternion(turn).add(node.getWorldPosition(new V())), n: a.normal.clone().applyQuaternion(turn) };
  };
  // The hold's offset (cm per direction, from the signer, right hand) in world terms
  const offsetOf = (offset, hand) => {
    const o = new V();
    for (const [dir, cm] of Object.entries(offset ?? {})) {
      const u = UNIT[dir];
      if (!u) continue;
      o.add(new V(u[0] * leftward * (hand === "left" ? -1 : 1), u[1], u[2] * outSign).multiplyScalar(cm / 100));
    }
    return o;
  };
  // the point a place on the body is, now, for this hand
  const targetOf = (place) => {
    const isFront = place.location in IN_FRONT;
    const [gap, spot] = isFront ? IN_FRONT[place.location] : [ON_BODY[place.location], place.location];
    const name = spot === "neck" ? "neck" : `right:${spot}`;
    const a = anchorNow(name);
    if (!a) return null;
    const p = a.p.clone().addScaledVector(a.n, gap);
    if (place.twoHanded && TWO_HANDED_ASIDE[place.location]) {
      const [dx, k] = TWO_HANDED_ASIDE[place.location];
      // toward the signer's right (the fits' -x)
      p.x += -leftward * -dx * (k === "f" ? kf : kt);
    }
    // the left hand's place is the right one's mirror image
    if (place.hand === "left") p.x = 2 * midX() - p.x;
    return p.add(offsetOf(place.offset, place.hand));
  };
  const toSegment = (p, a, b) => {
    const ab = b.clone().sub(a);
    const u = ab.lengthSq() < 1e-12 ? 0 : Math.min(1, Math.max(0, p.clone().sub(a).dot(ab) / ab.lengthSq()));
    return p.distanceTo(a.clone().addScaledVector(ab, u));
  };
  const results = [];
  for (const { id, clip, places, trace } of items) {
    const best = places.map(() => ({ d: Infinity, t: null, touch: Infinity }));
    const traced = [];
    const frames = Math.round(clip.duration * fps);
    for (let f = 0; f <= frames; f++) {
      const t = Math.min(f / fps, clip.duration);
      applyCycle(v, clip, rest, t);
      v.humanoid.update();
      v.scene.updateMatrixWorld(true);
      const sites = { right: sitesOf("right"), left: sitesOf("left") };
      places.forEach((place, i) => {
        const s = sites[place.hand];
        // no site named: the part of the hand nearest the place (the compiler turns the hand about
        // the location's pose, and which part ends up on the body is the turn's)
        const p = place.site === "hand" ? s?.center : s?.[place.site];
        if (!p) return;
        const fromHand = (dist) => (place.site === "hand" ? Math.min(...s.all.map(dist)) : dist(p));
        let d;
        if (place.location in ON_OTHER) {
          const other = place.hand === "right" ? "left" : "right";
          const [[from, to], radius] = ON_OTHER[place.location];
          const segs = to === "Fingers" ? sites[other]?.bones : [[at(other + from), at(other + to)]];
          if (!segs?.length || segs.some(([a, b]) => !a || !b)) return;
          const near = (q) => Math.min(...segs.map(([a, b]) => toSegment(q, a, b))) - radius;
          const [a, b] = segs[0];
          d = fromHand(near);
          const touch = Math.min(...s.all.map(near));
          if (touch < best[i].touch) best[i].touch = touch;
          if (trace) traced.push({ t: +t.toFixed(2), d: +(d * 100).toFixed(1), site: p.toArray().map((x) => +x.toFixed(3)), from: a.toArray().map((x) => +x.toFixed(3)), to: b.toArray().map((x) => +x.toFixed(3)) });
        } else {
          const target = targetOf(place);
          if (!target) return;
          d = fromHand((q) => q.distanceTo(target));
          // on the body: how near any part of the hand comes to the skin of the trunk, neck or head
          if (!(place.location in IN_FRONT)) {
            const touch = Math.min(...s.all.map((q) => window.__contact.solid.signed(q, window.__contact.P0, true).d));
            if (touch < best[i].touch) best[i].touch = touch;
          }
          if (trace) traced.push({ t: +t.toFixed(2), d: +(d * 100).toFixed(1), site: p.toArray().map((x) => +x.toFixed(3)), target: target.toArray().map((x) => +x.toFixed(3)) });
        }
        if (d < best[i].d) Object.assign(best[i], { d, t });
      });
    }
    const checks = places.map((place, i) => ({
      hand: place.hand, location: place.location, site: place.site,
      d: best[i].d === Infinity ? null : +(Math.max(0, best[i].d) * 100).toFixed(1),
      t: best[i].t == null ? null : +best[i].t.toFixed(2),
      touch: best[i].touch === Infinity ? null : +(Math.max(0, best[i].touch) * 100).toFixed(1),
    }));
    // what the retargeting did to the arms (src/body.js): the hand placed, lifted, the arms parted
    const shown = trace ? vrmMod.retargetedClip?.(v, clip) : null;
    const did = shown?.retargeted ? { ...shown.retargeted, separated: shown.separated ?? null } : null;
    results.push({ id, checks, ...(trace && { traced, did }) });
  }
  return results;
}

async function openPage() {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  const page = await browser.newPage();
  page.on("pageerror", (e) => console.error("page:", e.message));
  await page.goto(`${baseUrl}/render.html?w=64&h=64&scale=1`, { waitUntil: "load", timeout: 90000 });
  await page.waitForFunction(() => window.marionetRender?.ready, null, { timeout: 90000 });
  return { browser, page };
}

const fps = Number(opt("--fps", 15));
const TABLES = { ON_BODY, IN_FRONT, TWO_HANDED_ASIDE, ON_OTHER, UNIT };

function rowOf(sign, checks) {
  const valid = checks.filter((c) => c.d != null);
  const worst = valid.reduce((w, c) => (!w || c.d > w.d ? c : w), null);
  return {
    id: sign.id, avatar: sign.avatar, handed: sign.desc.handed, contact: contactOf(sign.desc),
    d: worst ? worst.d : null, worst, checks,
    // the place no part of the hand came nearest to (on the body, the other arm or hand)
    touch: checks.some((c) => c.touch != null) ? Math.max(...checks.filter((c) => c.touch != null).map((c) => c.touch)) : null,
  };
}

if (argv.includes("--self-test")) {
  // Frozen from the commit that published them (2026-12-05): COCA-COLA's index stops in front
  // of the chest, short of the other upper arm; DON'T-KNOW's fingertips reach the side of the
  // head and STOP's edge of the hand the other palm.
  const fixtures = JSON.parse(readFileSync(path.join(root, "scripts/fixtures/contact/self-test.json"), "utf8"));
  const { browser, page } = await openPage();
  let failed = 0;
  try {
    for (const fx of fixtures) {
      const places = placesOf(fx.desc);
      const [r] = await page.evaluate(measure, { avatar: fx.avatar, items: [{ id: fx.id, clip: fx.clip, places, trace: argv.includes("--trace") }], fps, ...TABLES });
      if (r.traced) for (const x of r.traced) console.log("   ", JSON.stringify(x));
      if (r.did) console.log("    retargeted:", JSON.stringify(r.did));
      const row = rowOf({ id: fx.id, avatar: fx.avatar, desc: fx.desc }, r.checks);
      const flagged = row.d > FLAG;
      const ok = (fx.expect === "flagged") === flagged;
      if (!ok) failed++;
      console.log(`${ok ? "ok  " : "FAIL"} ${fx.id} on ${fx.avatar}: ${row.checks.map((c) => `${c.hand} ${c.site} → ${c.location} ${c.d} cm (any part ${c.touch} cm)`).join("; ")} (${flagged ? "flagged" : "passes"}, expected ${fx.expect}: ${fx.why})`);
    }
  } finally {
    await browser.close();
  }
  if (failed) {
    console.error(`check_contact self-test: ${failed} failed`);
    process.exit(1);
  }
  console.log("check_contact self-test: ok");
  process.exit(0);
}

// --- every sign, or a sample ------------------------------------------------------------------

const out = path.resolve(root, opt("--out", "data/runs/contact.jsonl"));
const ids = opt("--ids", null)?.split(",");
const prefix = opt("--prefix", null);
const languages = opt("--languages", null)?.split(",") ?? readdirSync(path.join(root, "dist/signs")).filter((d) => existsSync(path.join(root, "dist/signs", d, "manifest.json")));
const clipsDir = opt("--clips", null);
const baked = clipsDir
  ? new Map(clipsDir.split(",").flatMap((dir) => JSON.parse(readFileSync(path.join(root, dir, "index.json"), "utf8")).clips.map((c) => [c.id, path.join(root, dir, c.path)])))
  : null;
// Every description, by id, from the packs data/signs/index.json lists
const descs = new Map();
for (const pack of JSON.parse(readFileSync(path.join(root, "data/signs/index.json"), "utf8")).packs) {
  const file = path.join(root, pack.path);
  if (!existsSync(file)) continue;
  for (const d of JSON.parse(readFileSync(file, "utf8")).signs ?? []) if (d.id && !descs.has(d.id)) descs.set(d.id, d);
}
let signs = [];
for (const iso of languages) {
  const manifest = JSON.parse(readFileSync(path.join(root, "dist/signs", iso, "manifest.json"), "utf8"));
  for (const s of manifest.signs) {
    if (!s.avatar) continue;
    const desc = descs.get(s.id);
    if (!desc) continue;
    const clip = baked ? baked.get(s.id) : path.join(root, "dist/signs", iso, `${s.slug}.clip.json`);
    if (!clip || !existsSync(clip)) continue;
    const places = placesOf(desc);
    if (places.length) signs.push({ id: s.id, iso, avatar: s.avatar, clip, desc, places });
  }
}
if (ids) signs = signs.filter((s) => ids.includes(s.id));
else if (prefix) signs = signs.filter((s) => s.id.startsWith(prefix));
else if (argv.includes("--signs")) {
  // a fixed sample, drawn as check_arms.mjs draws its (the same seed, the same signs)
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
const done = new Set(existsSync(out) ? readFileSync(out, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l).avatar) : []);
console.log(`${signs.length} signs with a place to reach, ${avatars.length} signers${done.size ? `, ${done.size} done before` : ""}`);

const { browser, page } = await openPage();
mkdirSync(path.dirname(out), { recursive: true });
if (!done.size) writeFileSync(out, "");
try {
  for (const avatar of avatars) {
    if (done.has(avatar)) continue;
    const list = signs.filter((s) => s.avatar === avatar);
    const started = Date.now();
    const rows = [];
    for (let i = 0; i < list.length; i += 200) {
      const batch = list.slice(i, i + 200);
      const items = batch.map((s) => ({ id: s.id, clip: JSON.parse(readFileSync(s.clip, "utf8")), places: s.places, trace: argv.includes("--trace") }));
      const r = await page.evaluate(measure, { avatar, items, fps, ...TABLES });
      r.forEach((x, k) => {
        rows.push(rowOf(batch[k], x.checks));
        if (x.traced) for (const y of x.traced) console.log("   ", x.id, JSON.stringify(y));
        if (x.did) console.log("   ", x.id, "retargeted:", JSON.stringify(x.did));
      });
    }
    appendFileSync(out, rows.map((r) => JSON.stringify(r)).join("\n") + (rows.length ? "\n" : ""));
    const flagged = rows.filter((r) => r.d > FLAG).length;
    process.stdout.write(`  ${avatar}: ${rows.length} signs in ${((Date.now() - started) / 1000).toFixed(0)} s, ${flagged} flagged\n`);
  }
} finally {
  await browser.close();
}
const rows = readFileSync(out, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)).filter((r) => r.d != null);
console.log(`\n${summary(rows)}\n→ ${path.relative(root, out)}`);
