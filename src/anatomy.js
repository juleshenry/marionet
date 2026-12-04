/**
 * Whether an arm is posed as a human arm can be: the wrist bent no further than a wrist bends,
 * the forearm turned no further than it turns, the elbow closed no further than it closes.
 *
 * Measured from directions, not from a rig's eulers, so the same test holds on every VRM and
 * on any source of a pose: a clip's eulers on the normalized skeleton (scripts/check_joints.mjs),
 * a posed avatar's bones (the fit in scripts/fit_arm.mjs), a signer measured from video.
 *
 *   wrist     the hand against the forearm: flexion (the fingers toward the palm) and extension,
 *             radial deviation (toward the thumb) and ulnar (toward the little finger). The limit
 *             is an ellipse through the four, so a hand bent both ways at once is held to less
 *             than either alone.
 *   forearm   pronation and supination, from the thumb up with the elbow bent (the forearm's
 *             neutral). Only measured where the elbow is bent: a straight arm turns at the
 *             shoulder as well, and the two cannot be told apart.
 *   elbow     how far it closes.
 *
 * Ranges are the American Academy of Orthopaedic Surgeons' normal active ranges (Joint Motion:
 * Method of Measuring and Recording, 1965), as clinical goniometry still uses them (Norkin and
 * White). A measure's `past` is how many degrees beyond its range the pose goes: a few is a
 * supple signer, 15 is strained, 45 is a joint folded the wrong way (Libras COCAÍNA had its
 * wrist turned 178°, the hand laid back along its own forearm).
 */
export const RANGES = Object.freeze({
  wrist: Object.freeze({ flexion: 80, extension: 70, radial: 20, ulnar: 30 }),
  forearm: Object.freeze({ pronation: 80, supination: 80 }),
  elbow: Object.freeze({ flexion: 150 }),
});

// Below this the elbow is straight enough that the forearm's turn is the shoulder's too.
const BENT = 30;
const DEG = 180 / Math.PI;

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const scale = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
const norm = (a) => {
  const n = Math.hypot(a[0], a[1], a[2]);
  return n > 1e-9 ? scale(a, 1 / n) : null;
};
const along = (v, axis) => sub(v, scale(axis, dot(v, axis)));
const angle = (a, b) => Math.acos(Math.max(-1, Math.min(1, dot(a, b)))) * DEG;
const vec = (p) => (Array.isArray(p) ? p : [p.x, p.y, p.z]);

/** v turned by `rad` about the unit axis k (Rodrigues). */
function turn(v, k, rad) {
  const c = Math.cos(rad);
  const s = Math.sin(rad);
  const kv = cross(k, v);
  const d = dot(k, v) * (1 - c);
  return [v[0] * c + kv[0] * s + k[0] * d, v[1] * c + kv[1] * s + k[1] * d, v[2] * c + kv[2] * s + k[2] * d];
}

/**
 * One arm's joint angles, in degrees.
 *   side      "right" or "left"
 *   shoulder, elbow, wrist   joint positions ([x, y, z] or {x, y, z}), any units
 *   fingers   the hand's long axis, wrist to the middle finger's knuckle
 *   palm      out of the palm
 *   radial    across the hand toward the thumb (index knuckle less little knuckle)
 * Returns { flexion, deviation, wristPast, twist, twistPast, elbow, elbowPast }: flexion
 * positive toward the palm, deviation positive toward the thumb, twist positive in supination;
 * twist and twistPast are null where the elbow is too straight to tell.
 */
export function armAngles({ side, shoulder, elbow, wrist, fingers, palm, radial }) {
  const S = vec(shoulder);
  const E = vec(elbow);
  const W = vec(wrist);
  const a = norm(sub(W, E));
  const f = norm(vec(fingers));
  const upper = norm(sub(E, S));
  if (!a || !f || !upper) return null;
  // The hand's frame with the wrist's bend taken out: the forearm's own, at its far end.
  let p = norm(along(vec(palm), f)) ?? vec(palm);
  let r = norm(along(vec(radial), f)) ?? vec(radial);
  const swing = angle(a, f);
  const k = norm(cross(a, f));
  if (k) {
    p = turn(p, k, -swing / DEG);
    r = turn(r, k, -swing / DEG);
  }
  // Which way the hand is bent, in that frame, and how far its ellipse allows that way.
  const u = norm(along(f, a));
  let cf = u ? dot(u, p) : 0;
  let cr = u ? dot(u, r) : 0;
  const c = Math.hypot(cf, cr) || 1;
  cf /= c;
  cr /= c;
  const W_ = RANGES.wrist;
  const A = cf >= 0 ? W_.flexion : W_.extension;
  const B = cr >= 0 ? W_.radial : W_.ulnar;
  const reach = u ? 1 / Math.hypot(cf / A, cr / B) : Math.min(A, B);
  const out = {
    flexion: +(swing * cf).toFixed(1),
    deviation: +(swing * cr).toFixed(1),
    wristPast: +Math.max(0, swing - reach).toFixed(1),
    twist: null,
    twistPast: null,
    elbow: +angle(upper, a).toFixed(1),
    elbowPast: 0,
  };
  out.elbowPast = +Math.max(0, out.elbow - RANGES.elbow.flexion).toFixed(1);
  if (out.elbow >= BENT) {
    // Neutral: the thumb toward the shoulder's side of the forearm, in the plane the elbow bends in.
    const up = norm(along(scale(upper, -1), a));
    const medial = side === "right" ? cross(up, a) : cross(a, up);
    const rr = norm(along(r, a)) ?? r;
    const twist = Math.atan2(-dot(rr, medial), dot(rr, up)) * DEG;
    out.twist = +twist.toFixed(1);
    out.twistPast = +Math.max(0, -twist - RANGES.forearm.pronation, twist - RANGES.forearm.supination).toFixed(1);
  }
  return out;
}

/** The worst of a pose's three: degrees past any range. */
export function pastRange(angles) {
  return angles ? Math.max(angles.wristPast, angles.twistPast ?? 0, angles.elbowPast) : 0;
}

/**
 * The directions armAngles reads, for a clip's eulers on a normalized VRM humanoid (every bone's
 * axes the avatar's at T-pose; arms along ∓x, palms down, thumbs forward): `world(name)` gives a
 * bone's rotation in the avatar's frame as a three.js Quaternion. Lengths do not matter.
 */
export function normalizedArm(side, world, Vector3) {
  const out = side === "right" ? -1 : 1;
  const dir = (name, x, y, z) => world(`${side}${name}`) && new Vector3(x, y, z).applyQuaternion(world(`${side}${name}`)).toArray();
  const upper = dir("UpperArm", out, 0, 0);
  const fore = dir("LowerArm", out, 0, 0);
  if (!upper || !fore) return null;
  const elbow = upper;
  const wrist = [elbow[0] + fore[0], elbow[1] + fore[1], elbow[2] + fore[2]];
  return {
    side,
    shoulder: [0, 0, 0],
    elbow,
    wrist,
    fingers: dir("Hand", out, 0, 0) ?? fore,
    palm: dir("Hand", 0, -1, 0),
    radial: dir("Hand", 0, 0, 1),
  };
}
