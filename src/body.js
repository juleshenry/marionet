import * as THREE from "three";
import { SAMPLE_BODY } from "./sample_body.js";

/**
 * Arm retargeting. Locations are fitted on the sample VRM: an index fingertip a centimetre
 * off its chin, a hand a set distance in front of its chest. Other avatars are built
 * differently (the VRoid signers' heads sit about 2 cm further forward on the neck than the
 * sample's; the men stand taller, with wider shoulders), so the same eulers put a fingertip
 * inside the face or short of it.
 *
 * So the player measures points on this avatar's face and body, the same points the fits
 * aimed at, and for each keyframe: finds where the clip puts the sample's hand among the
 * sample's points, carries that place over to this avatar's points, and bends this arm to
 * put the hand there, facing the way it faced on the sample. The hand's point that comes
 * closest to the body (a fingertip on the chin, a knuckle on the chest, the palm in neutral
 * space) is the one placed; then the hand is lifted wherever another of its points would
 * sink into this avatar's skin.
 *
 * Coordinates are the avatar's own: metres, +x its left, +y up, +z its front, with the scene
 * unscaled and unmirrored. Rotations are clip eulers on top of the rest pose, as applyClip
 * adds them.
 */

export const REST_ARM = Math.PI * 0.47;

const SIDES = ["right", "left"];
const TORSO = ["hips", "spine", "chest", "upperChest", "neck", "head"];
const ARM = ["Shoulder", "UpperArm", "LowerArm", "Hand"];
const DIGITS = {
  Thumb: ["ThumbMetacarpal", "ThumbProximal", "ThumbDistal"],
  Index: ["IndexProximal", "IndexIntermediate", "IndexDistal"],
  Middle: ["MiddleProximal", "MiddleIntermediate", "MiddleDistal"],
  Ring: ["RingProximal", "RingIntermediate", "RingDistal"],
  Little: ["LittleProximal", "LittleIntermediate", "LittleDistal"],
};
const BONES = [...TORSO, ...SIDES.flatMap((s) => [...ARM, ...Object.values(DIGITS).flat()].map((b) => s + b))];

// The sample's face (eye line to chin) and torso (hips to neck), in metres: anchor offsets
// below are written for these and scale with the avatar's own.
const FACE = 0.095;
const TORSO_LEN = 0.405;

// Where the fits aimed, right side, from the eye line (x, y) in metres on the sample's face.
const FACE_POINTS = {
  forehead: [-0.012, 0.045],
  eye: [-0.03, 0.004],
  nose: [-0.004, -0.03],
  cheek: [-0.046, -0.035],
  mouth: [-0.004, -0.058],
  chin: [0, -0.085],
  head: [-0.06, 0.03],
};
const NEAR = 0.08; // a hand point within this of the body is the one placed
const SKIN = 0.008; // no hand point nearer the skin than this (a fingertip resting on it)
const TIP_BIAS = 0.01;
const MAX_LIFT = 0.03;
const MAX_OUT = 0.05; // the furthest the body's solid brings a hand out
const OUT_ROUNDS = 3;
const EPS2 = 0.01 ** 2;

const V = THREE.Vector3;
const Q = THREE.Quaternion;
const _e = new THREE.Euler();
const ZERO = [0, 0, 0];

// An avatar fuller than the sample hangs its arms further out at rest, or they would be in its
// sides (restOpening()): `open` is that turn, as eulers on top of REST_ARM, per upper arm, and
// the player gives the avatar that rest (src/vrm.js applyRestPose). A clip's eulers are on top
// of the avatar's own rest, so such an avatar signs with its elbows out by as much, as a heavier
// signer does, and the fit puts the hands back where the sign has them; while a clip is fitted
// (retargetClip), OPEN is that avatar's.
const NONE = {};
let OPEN = NONE;

function restOf(name, open = OPEN) {
  const o = open[name];
  if (name === "rightUpperArm") return o ? [o[0], o[1], REST_ARM + o[2]] : [0, 0, REST_ARM];
  if (name === "leftUpperArm") return o ? [o[0], o[1], -REST_ARM + o[2]] : [0, 0, -REST_ARM];
  return ZERO;
}

function localQ(name, e, out = new Q(), open = OPEN) {
  const r = restOf(name, open);
  return out.setFromEuler(_e.set(e[0] + r[0], e[1] + r[1], e[2] + r[2]));
}

/** Each humanoid bone's parent and its offset from it, in the avatar's frame at T-pose. */
export function readSkeleton(vrm) {
  const h = vrm.humanoid;
  const rootQ = h.normalizedHumanBonesRoot.getWorldQuaternion(new Q());
  const nodes = new Map();
  for (const name of BONES) {
    const node = h.getNormalizedBoneNode(name);
    if (node) nodes.set(node, name);
  }
  const bones = {};
  for (const [node, name] of nodes) {
    let p = node.parent;
    while (p && !nodes.has(p)) p = p.parent;
    bones[name] = { parent: p ? nodes.get(p) : null, offset: node.position.clone().applyQuaternion(rootQ).toArray() };
  }
  return bones;
}

function order(bones) {
  const depth = (n) => (bones[n].parent ? 1 + depth(bones[n].parent) : 0);
  return Object.keys(bones).sort((a, b) => depth(a) - depth(b));
}

/** World rotation and position of every bone for clip eulers `eul` (bone → [x, y, z]). */
export function posed(skel, eul) {
  skel.order ??= order(skel.bones);
  const q = {};
  const p = {};
  for (const name of skel.order) {
    const b = skel.bones[name];
    const lq = localQ(name, eul[name] ?? ZERO, new Q(), skel.open ?? NONE);
    if (b.parent) {
      q[name] = q[b.parent].clone().multiply(lq);
      p[name] = new V(...b.offset).applyQuaternion(q[b.parent]).add(p[b.parent]);
    } else {
      q[name] = lq;
      p[name] = new V(...b.offset);
    }
  }
  return { q, p };
}

/** Points of one hand that may touch something: fingertips, middle knuckles, the palm. */
export function handPoints(skel, P, side) {
  const wrist = P.p[`${side}Hand`];
  const mid = P.p[`${side}MiddleProximal`];
  const pts = { palm: mid ? wrist.clone().lerp(mid, 0.6) : wrist.clone() };
  for (const [digit, chain] of Object.entries(DIGITS)) {
    const names = chain.map((b) => side + b);
    if (!names.every((n) => P.p[n])) continue;
    const last = names[2];
    // No end bone: the tip is 0.8 of the last segment past the distal joint.
    pts[digit] = new V(...skel.bones[last].offset).multiplyScalar(0.8).applyQuaternion(P.q[last]).add(P.p[last]);
    if (digit !== "Thumb") pts[`${digit}Knuckle`] = P.p[names[1]].clone();
  }
  return pts;
}

/** handPoints and every joint of the digits between (the thumb's two, each finger's middle one). */
function handJoints(skel, P, side, pts = handPoints(skel, P, side)) {
  const all = { ...pts };
  for (const [digit, chain] of Object.entries(DIGITS)) {
    for (const b of digit === "Thumb" ? chain.slice(1) : chain.slice(2)) if (P.p[side + b]) all[b] = P.p[side + b].clone();
  }
  return all;
}

/** The anchors where the pose P has moved them, with their surface normals. */
function anchorsAt(body, skel, P) {
  return body.anchors.map((a) => ({
    p: new V(...a.local).applyQuaternion(P.q[a.bone]).add(P.p[a.bone]),
    n: new V(...a.normal).applyQuaternion(P.q[a.bone]),
  }));
}

// --- measuring --------------------------------------------------------------------------

// Hair hangs over the forehead and cheeks: a hand on the face goes under it.
function isHair(obj) {
  const named = (x) => /hair/i.test(x?.name ?? "");
  return named(obj) || [].concat(obj.material).some(named);
}

/**
 * The avatar's face and body at T-pose, without hair or limbs: a mesh to cast rays at, and
 * its triangles, each with the torso bone (hips … head) that moves it.
 */
function bakeSurface(vrm) {
  const h = vrm.humanoid;
  const head = h.getRawBoneNode("head");
  const hairBones = new Set();
  for (const joint of vrm.springBoneManager?.joints ?? []) {
    for (let o = joint.bone?.parent; o; o = o.parent) {
      if (o === head) {
        hairBones.add(joint.bone);
        break;
      }
    }
  }
  // Raw bone → the torso bone it hangs from, or null for limbs (and hair).
  const humanoid = new Map();
  for (const name of BONES.concat(["leftUpperLeg", "rightUpperLeg", "leftLowerLeg", "rightLowerLeg", "leftFoot", "rightFoot"])) {
    const node = h.getRawBoneNode(name);
    if (node) humanoid.set(node, TORSO.includes(name) ? name : null);
  }
  const owner = new Map();
  const torsoOf = (bone) => {
    if (owner.has(bone)) return owner.get(bone);
    let o = bone;
    while (o && !humanoid.has(o)) o = o.parent;
    const name = hairBones.has(bone) || !o ? null : humanoid.get(o);
    owner.set(bone, name);
    return name;
  };
  const tris = [];
  const groups = [];
  const v = new V();
  vrm.scene.traverse((obj) => {
    if (!obj.isMesh || !obj.visible || isHair(obj)) return;
    const g = obj.geometry;
    const pos = g.attributes.position;
    const skin = obj.isSkinnedMesh ? [g.attributes.skinIndex, g.attributes.skinWeight] : null;
    const index = g.index;
    const count = index ? index.count : pos.count;
    const world = new Map();
    const at = (i) => {
      let w = world.get(i);
      if (!w) {
        obj.getVertexPosition(i, v);
        w = v.clone().applyMatrix4(obj.matrixWorld);
        world.set(i, w);
      }
      return w;
    };
    const boneOf = (i) => {
      if (!skin) return torsoOf(obj);
      let best = -1;
      let bone = 0;
      for (let k = 0; k < 4; k++) {
        const w = skin[1].getComponent(i, k);
        if (w > best) [best, bone] = [w, skin[0].getComponent(i, k)];
      }
      return torsoOf(obj.skeleton.bones[bone]);
    };
    for (let t = 0; t < count; t += 3) {
      const ids = index ? [index.getX(t), index.getX(t + 1), index.getX(t + 2)] : [t, t + 1, t + 2];
      const group = boneOf(ids[0]);
      if (!group) continue;
      const [a, b, c] = ids.map(at);
      tris.push(a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z);
      groups.push(group);
    }
  });
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(tris, 3));
  const mesh = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
  mesh.updateMatrixWorld(true);
  return { mesh, tris, groups };
}

const CELL = 0.015;

/**
 * The baked body in cells, to find the skin near a point fast. A point is looked up in each
 * torso bone's frame, so a head that turns or a body that leans takes its skin with it.
 * Outward is away from the middle of the head or of the torso there: ears, collars and
 * layered clothes are wound every which way, so a triangle's own facing cannot say.
 */
function skinGrid(baked, rest, centers) {
  const count = baked.groups.length;
  const triangles = [];
  // Each triangle's cells, and its bounding sphere (the middle of its corners, and the farthest
  // corner from it): no point of it is nearer p than p is to the middle, less the radius.
  const span = new Int32Array(count * 6);
  const sphere = new Float64Array(count * 4);
  const bounds = new Map();
  for (let t = 0; t < count; t++) {
    const o = t * 9;
    const pts = [0, 1, 2].map((k) => new V(baked.tris[o + 3 * k], baked.tris[o + 3 * k + 1], baked.tris[o + 3 * k + 2]));
    const tri = new THREE.Triangle(...pts);
    const n = tri.getNormal(new V());
    triangles.push({ tri, n });
    const lo = pts.reduce((m, p) => m.min(p), pts[0].clone()).divideScalar(CELL).floor();
    const hi = pts.reduce((m, p) => m.max(p), pts[0].clone()).divideScalar(CELL).floor();
    span.set([lo.x, lo.y, lo.z, hi.x, hi.y, hi.z], t * 6);
    const g = baked.groups[t];
    const b = bounds.get(g);
    if (!b) bounds.set(g, [lo.x, lo.y, lo.z, hi.x, hi.y, hi.z]);
    else for (let a = 0; a < 3; a++) [b[a], b[a + 3]] = [Math.min(b[a], span[t * 6 + a]), Math.max(b[a + 3], span[t * 6 + a + 3])];
    const m = pts[0].clone().add(pts[1]).add(pts[2]).divideScalar(3);
    sphere.set([m.x, m.y, m.z, Math.max(...pts.map((p) => p.distanceTo(m)))], t * 4);
  }
  // Each torso bone's cells as one flat table over its box: a cell's triangles are list[start[c]]
  // up to list[start[c + 1]], in the order they were added, as a lookup by key gave them.
  const grids = new Map();
  for (const [g, [i0, j0, k0, i1, j1, k1]] of bounds) {
    const nj = j1 - j0 + 1;
    const nk = k1 - k0 + 1;
    grids.set(g, { i0, j0, k0, i1, j1, k1, nj, nk, start: new Int32Array((i1 - i0 + 1) * nj * nk + 1), list: null });
  }
  const eachCell = (t, fn) => {
    const G = grids.get(baked.groups[t]);
    const o = t * 6;
    for (let i = span[o]; i <= span[o + 3]; i++)
      for (let j = span[o + 1]; j <= span[o + 4]; j++)
        for (let k = span[o + 2]; k <= span[o + 5]; k++) fn(G, ((i - G.i0) * G.nj + (j - G.j0)) * G.nk + (k - G.k0));
  };
  for (let t = 0; t < count; t++) eachCell(t, (G, cell) => G.start[cell + 1]++);
  const fill = new Map();
  for (const [g, G] of grids) {
    for (let c = 1; c < G.start.length; c++) G.start[c] += G.start[c - 1];
    G.list = new Int32Array(G.start[G.start.length - 1]);
    fill.set(G, G.start.slice());
  }
  for (let t = 0; t < count; t++) eachCell(t, (G, cell) => (G.list[fill.get(G)[cell]++] = t));
  const groups = [...new Set(baked.groups)];
  const seen = new Int32Array(count);
  let visit = 0;
  const c = new V();
  const local = new V();
  const inv = new Q();
  return {
    /**
     * The skin nearest p (within `cellsOut` cells) for pose P: its distance, the outward
     * normal there in world terms, and whether p seems to be inside (a guess, for checking);
     * null if there is no skin that near.
     */
    nearest(p, P, cellsOut = 1) {
      let best = null;
      // Triangles as near as the nearest, to a millimetre: where it is an edge or a corner they
      // share, one wound the other way would make the point inside on one frame and outside
      // on the next, as the cells are visited in another order. Inside only if all say so.
      const TIE = 1e-3;
      visit++;
      for (const g of groups) {
        const G = grids.get(g);
        inv.copy(P.q[g]).invert();
        local.copy(p).sub(P.p[g]).applyQuaternion(inv).add(rest[g]);
        const i0 = Math.floor(local.x / CELL);
        const j0 = Math.floor(local.y / CELL);
        const k0 = Math.floor(local.z / CELL);
        const r = cellsOut;
        // only the cells of the search that the bone's skin reaches
        const ia = Math.max(i0 - r, G.i0), ib = Math.min(i0 + r, G.i1);
        const ja = Math.max(j0 - r, G.j0), jb = Math.min(j0 + r, G.j1);
        const ka = Math.max(k0 - r, G.k0), kb = Math.min(k0 + r, G.k1);
        for (let i = ia; i <= ib; i++)
          for (let j = ja; j <= jb; j++)
            for (let k = ka; k <= kb; k++) {
              const cell = ((i - G.i0) * G.nj + (j - G.j0)) * G.nk + (k - G.k0);
              for (let s = G.start[cell], e = G.start[cell + 1]; s < e; s++) {
                const t = G.list[s];
                if (seen[t] === visit) continue;
                seen[t] = visit;
                // further than the best by more than TIE whatever its nearest point: passed by,
                // as measuring it would pass it by (a nanometre to spare for rounding)
                if (best) {
                  const dx = local.x - sphere[4 * t];
                  const dy = local.y - sphere[4 * t + 1];
                  const dz = local.z - sphere[4 * t + 2];
                  if (Math.sqrt(dx * dx + dy * dy + dz * dz) - sphere[4 * t + 3] > best.d + TIE + 1e-9) continue;
                }
                triangles[t].tri.closestPointToPoint(local, c);
                const d = c.distanceTo(local);
                if (best && d > best.d + TIE) continue;
                const n = triangles[t].n;
                // inside: behind the triangle as wound, and on the middle's side of it too
                // (either alone is fooled by ears, collars and layered clothes); facing away
                // from the middle, it is turned round, and then nothing behind it is inside
                const lx = local.x - c.x;
                const ly = local.y - c.y;
                const lz = local.z - c.z;
                const behind = n.x * lx + n.y * ly + n.z * lz < 0;
                const cg = centers[g];
                const away = n.x * (c.x - cg.x) + n.y * (c.y - cg.y) + n.z * (c.z - cg.z) < 0;
                const inside = behind && !away;
                if (best && d >= best.d) {
                  best.inside &&= inside;
                  continue;
                }
                const tied = best && d > best.d - TIE ? best.inside : true;
                const out = n.clone();
                if (away) out.negate();
                best = { d, n: out.applyQuaternion(P.q[g]), g, inside: inside && tied };
              }
            }
      }
      return best;
    },
  };
}

// --- the body as a solid ------------------------------------------------------------------

const SLICE = 0.01;
// The trunk up to this far over the hips bone is where the arms hang at rest, the forearm 1 to
// 2 cm inside a flared shirt's outline: the arm's clearance leaves it out, as the skin's does.
const HIPS_OPEN = 0.06;
// The parts an arm must not pass through, each a stack of level slices of the baked body: the
// trunk (hips to upper chest, which no clip bends, so it moves as one with the hips), the
// neck, and the head.
const SOLID_PARTS = { trunk: ["hips", "spine", "chest", "upperChest"], neck: ["neck"], head: ["head"] };

/** The convex hull of points [x, z], counter-clockwise (Andrew's monotone chain). */
function hull2(points) {
  const p = points.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (p.length < 3) return null;
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const chain = (pts) => {
    const out = [];
    for (const q of pts) {
      while (out.length >= 2 && cross(out[out.length - 2], out[out.length - 1], q) <= 0) out.pop();
      out.push(q);
    }
    out.pop();
    return out;
  };
  const h = chain(p).concat(chain(p.reverse()));
  return h.length >= 3 ? h : null;
}

/** Signed distance from (x, z) to a counter-clockwise hull (negative inside), and the outward direction. */
function hullDistance(h, x, z) {
  let d = Infinity;
  let inside = true;
  let nx = 0;
  let nz = 0;
  for (let i = 0; i < h.length; i++) {
    const [ax, az] = h[i];
    const [bx, bz] = h[(i + 1) % h.length];
    const ex = bx - ax;
    const ez = bz - az;
    if (ex * (z - az) - ez * (x - ax) < 0) inside = false;
    const len = ex * ex + ez * ez;
    const u = len > 0 ? Math.max(0, Math.min(1, ((x - ax) * ex + (z - az) * ez) / len)) : 0;
    const dx = x - ax - u * ex;
    const dz = z - az - u * ez;
    const di = Math.hypot(dx, dz);
    if (di < d) [d, nx, nz] = [di, dx, dz];
  }
  const k = d > 1e-9 ? (inside ? -1 : 1) / d : 0;
  return { d: inside ? -d : d, nx: nx * k, nz: nz * k };
}

/**
 * The trunk, neck and head as solids, for keeping the arms out of them: each part a stack of
 * level slices 1 cm high, each slice the convex hull of where the skin crosses it. A point is
 * inside or not by its slice, however deep and however the clothes are layered (the skin
 * grid's "inside" is a guess near the skin and says nothing deeper than a few cells). The
 * hull fills the hollows of a slice: between the breasts, between the nose and the ears.
 */
function bodySolid(baked, rest) {
  const parts = [];
  for (const [name, bones] of Object.entries(SOLID_PARTS)) {
    const own = new Set(bones);
    const frame = bones.find((b) => rest[b]);
    if (!frame) continue;
    const tris = [];
    let lo = Infinity;
    let hi = -Infinity;
    for (let t = 0; t < baked.groups.length; t++) {
      if (!own.has(baked.groups[t])) continue;
      const o = t * 9;
      const v = [0, 1, 2].map((k) => [baked.tris[o + 3 * k], baked.tris[o + 3 * k + 1], baked.tris[o + 3 * k + 2]]);
      tris.push(v);
      for (const q of v) [lo, hi] = [Math.min(lo, q[1]), Math.max(hi, q[1])];
    }
    if (!tris.length) continue;
    const pts = Array.from({ length: Math.floor((hi - lo) / SLICE) + 1 }, () => []);
    for (const v of tris) {
      const ys = v.map((q) => q[1]);
      const i0 = Math.floor((Math.min(...ys) - lo) / SLICE);
      const i1 = Math.floor((Math.max(...ys) - lo) / SLICE);
      for (let i = i0; i <= i1; i++) {
        const y0 = lo + i * SLICE;
        const yc = y0 + SLICE / 2;
        for (const q of v) if (q[1] >= y0 && q[1] < y0 + SLICE) pts[i].push([q[0], q[2]]);
        // where the triangle crosses the slice's middle
        for (let e = 0; e < 3; e++) {
          const [a, b] = [v[e], v[(e + 1) % 3]];
          if ((a[1] - yc) * (b[1] - yc) < 0) {
            const u = (yc - a[1]) / (b[1] - a[1]);
            pts[i].push([a[0] + (b[0] - a[0]) * u, a[2] + (b[2] - a[2]) * u]);
          }
        }
      }
    }
    const slices = pts.map(hull2);
    // each slice's box, to pass it by quickly when a point is nowhere near
    const boxes = slices.map((h) => h && h.reduce((b, [x, z]) => [Math.min(b[0], x), Math.max(b[1], x), Math.min(b[2], z), Math.max(b[3], z)], [Infinity, -Infinity, Infinity, -Infinity]));
    parts.push({ name, frame, lo, slices, boxes, rest: rest[frame].clone(), floor: name === "trunk" && rest.hips ? rest.hips.y + HIPS_OPEN : -Infinity });
  }
  const local = new V();
  const inv = new Q();
  return {
    parts: parts.map((p) => p.name),
    /**
     * How far p is outside the body for pose P (negative: inside), level with it, the part it
     * is nearest or deepest in, and the outward direction there in world terms; d is
     * Infinity above and below every part. `open`: not the trunk low on the hips, where the
     * hands hang at rest (HIPS_OPEN).
     */
    signed(p, P, open = false) {
      let best = { d: Infinity, part: null, n: null };
      for (const part of parts) {
        inv.copy(P.q[part.frame]).invert();
        local.copy(p).sub(P.p[part.frame]).applyQuaternion(inv).add(part.rest);
        if (open && local.y < part.floor) continue;
        const h = part.slices[Math.floor((local.y - part.lo) / SLICE)];
        if (!h) continue;
        const r = hullDistance(h, local.x, local.z);
        if (r.d < best.d) best = { d: r.d, part: part.name, n: new V(r.nx, 0, r.nz).applyQuaternion(P.q[part.frame]) };
      }
      return best;
    },
    /**
     * Whether no skin is within r of p for pose P: no slice within r above or below comes within
     * r of it across. A point of skin lies in its own slice, so this never misses one (to the
     * slice's thickness); it spares the skin grid's search where the arm is in the open.
     */
    clear(p, P, r) {
      for (const part of parts) {
        inv.copy(P.q[part.frame]).invert();
        local.copy(p).sub(P.p[part.frame]).applyQuaternion(inv).add(part.rest);
        const i0 = Math.max(0, Math.floor((local.y - r - part.lo) / SLICE));
        const i1 = Math.min(part.slices.length - 1, Math.floor((local.y + r - part.lo) / SLICE));
        for (let i = i0; i <= i1; i++) {
          const b = part.boxes[i];
          if (!b) continue;
          const dx = Math.max(b[0] - local.x, 0, local.x - b[1]);
          const dz = Math.max(b[2] - local.z, 0, local.z - b[3]);
          if (Math.hypot(dx, dz) <= r && hullDistance(part.slices[i], local.x, local.z).d <= r) return false;
        }
      }
      return true;
    },
  };
}

/** Run fn with the avatar at T-pose, unscaled and unmirrored at the origin; then put it back. */
function atTPose(vrm, fn) {
  const h = vrm.humanoid;
  const scene = vrm.scene;
  const saved = { position: scene.position.clone(), scale: scene.scale.clone(), pose: new Map() };
  for (const name of BONES.concat(["leftEye", "rightEye"])) {
    const node = h.getNormalizedBoneNode(name);
    if (node) saved.pose.set(node, node.quaternion.clone());
  }
  scene.position.set(0, 0, 0);
  scene.scale.set(1, 1, 1);
  for (const node of saved.pose.keys()) node.quaternion.identity();
  h.update();
  scene.updateMatrixWorld(true);
  try {
    return fn();
  } finally {
    scene.position.copy(saved.position);
    scene.scale.copy(saved.scale);
    for (const [node, q] of saved.pose) node.quaternion.copy(q);
    h.update();
    scene.updateMatrixWorld(true);
  }
}

/** The avatar's face and body at T-pose as one static mesh, without hair or limbs. */
export { bodySolid, armsGap };

export function bodySurface(vrm) {
  const skel = { bones: readSkeleton(vrm) };
  return atTPose(vrm, () => bakeSurface(vrm).mesh);
}

/**
 * Points on the avatar's face and body (the ones the location fits aim at, both sides),
 * each held in the frame of the bone it moves with, plus the face and torso sizes.
 */
export function measureBody(vrm, skel = { bones: readSkeleton(vrm) }, { skin = false } = {}) {
  skel.order ??= order(skel.bones);
  const h = vrm.humanoid;
  return atTPose(vrm, () => {
    const P = posed(skel, {}).p;
    // posed() lowers the arms to rest, which leaves the torso and head as they are.
    const baked = bakeSurface(vrm);
    const surface = baked.mesh;
    const rc = new THREE.Raycaster();
    // The point a ray meets the body, the surface's normal there (facing the ray), and the
    // torso bone that moves it.
    const hit = (origin, dir) => {
      rc.set(origin, dir);
      const x = rc.intersectObject(surface, false)[0];
      if (!x) return null;
      const n = x.face.normal.clone();
      if (n.dot(dir) > 0) n.negate();
      return { p: x.point, n, g: baked.groups[x.faceIndex] };
    };
    const front = (x, y) => hit(new V(x, y, 2), new V(0, 0, -1));
    // On the face, for certain: a ray past a narrow head's edge would find the shoulder
    // behind it, so step in toward the middle until it meets the head.
    const onFace = (x, y) => {
      for (let k = 0; k < 8; k++) {
        const h = front(x + (E.x - x) * k * 0.08, y);
        if (h?.g === "head") return h;
      }
      return null;
    };

    const eyes = ["leftEye", "rightEye"].map((n) => h.getNormalizedBoneNode(n)?.getWorldPosition(new V())).filter(Boolean);
    const E = eyes.length === 2 ? eyes[0].clone().lerp(eyes[1], 0.5) : P.head.clone().lerp(P.neck, -0.85);
    // Chin: going down the midline, where the face gives way to the neck.
    let chinY = null;
    let prev = null;
    for (let dy = 0.05; dy <= 0.17; dy += 0.003) {
      const p = front(E.x, E.y - dy)?.p;
      if (p && prev && p.z < prev.z - 0.015) {
        chinY = prev.y;
        break;
      }
      if (p) prev = p;
    }
    const faceLen = chinY == null ? FACE : E.y - chinY;
    const torsoLen = P.neck.y - P.hips.y;
    const kf = faceLen / FACE;
    const kt = torsoLen / TORSO_LEN;
    const torsoBone = (y) => ["upperChest", "chest", "spine", "hips"].find((b) => P[b] && P[b].y <= y) ?? "hips";

    const anchors = [];
    const r4 = (v) => v.toArray().map((x) => +x.toFixed(4));
    const add = (name, bone, h, kind) => {
      if (h && P[bone]) anchors.push({ name, bone, kind, local: r4(h.p.clone().sub(P[bone])), normal: r4(h.n) });
    };
    for (const [s, sign] of [["right", 1], ["left", -1]]) {
      for (const [name, [x, y]] of Object.entries(FACE_POINTS)) {
        if (sign < 0 && Math.abs(x) < 0.02) continue;
        add(`${s}:${name}`, "head", onFace(E.x + sign * x * kf, E.y + y * kf), "face");
      }
      const ear = hit(new V(-2 * sign, E.y - 0.015 * kf, P.head.z + 0.015 * kf), new V(sign, 0, 0));
      add(`${s}:ear`, "head", ear?.g === "head" ? ear : null, "face");
      const arm = P[`${s}UpperArm`];
      if (arm) {
        const shoulder = skel.bones[`${s}Shoulder`] ? `${s}Shoulder` : torsoBone(arm.y);
        add(`${s}:shoulder`, shoulder, front(arm.x * 0.78, arm.y - 0.02 * kt), "torso");
      }
      const chestY = P.hips.y + 0.65 * torsoLen;
      add(`${s}:chest`, torsoBone(chestY), front(-sign * 0.025 * kt, chestY), "torso");
      const bellyY = P.hips.y + 0.2 * torsoLen;
      add(`${s}:belly`, torsoBone(bellyY), front(-sign * 0.03 * kt, bellyY), "torso");
    }
    add("neck", skel.bones.neck ? "neck" : "upperChest", front(E.x, P.neck.y + 0.005 * kt), "torso");
    const sternumY = P.hips.y + 0.82 * torsoLen;
    add("sternum", torsoBone(sternumY), front(0, sternumY), "torso");
    surface.geometry.dispose();
    const out = { faceLen: +faceLen.toFixed(4), torsoLen: +torsoLen.toFixed(4), anchors };
    // skin: the body as a grid, for keeping hands out of it (not serializable)
    if (skin) {
      // The head's middle at eye height, over the neck; the torso's along the spine.
      const centers = Object.fromEntries(TORSO.filter((b) => P[b]).map((b) => [b, P[b].clone()]));
      if (centers.head) centers.head = new V(P.head.x, E.y, P.head.z);
      out.skin = skinGrid(baked, P, centers);
      out.solid = bodySolid(baked, P);
    }
    return out;
  });
}

// --- retargeting -------------------------------------------------------------------------

function track(keys, t) {
  if (!keys?.length) return ZERO;
  if (t <= keys[0][0]) return keys[0][1];
  for (let i = 0; i < keys.length - 1; i++) {
    const [t0, a] = keys[i];
    const [t1, b] = keys[i + 1];
    if (t <= t1) {
      const u = (t - t0) / Math.max(t1 - t0, 1e-6);
      return a.map((x, k) => x + (b[k] - x) * u);
    }
  }
  return keys[keys.length - 1][1];
}

const TAU = Math.PI * 2;

/** Euler angles for `q` closest to `ref`, so keyframes still interpolate the short way. */
function nearestEuler(q, ref) {
  _e.setFromQuaternion(q, "XYZ");
  const a = [_e.x, _e.y, _e.z];
  const b = [_e.x + Math.PI, Math.PI - _e.y, _e.z + Math.PI];
  const near = (e) => e.map((x, i) => x + TAU * Math.round((ref[i] - x) / TAU));
  const d = (e) => e.reduce((s, x, i) => s + (x - ref[i]) ** 2, 0);
  const [na, nb] = [near(a), near(b)];
  return d(na) <= d(nb) ? na : nb;
}

function solve3(A, b) {
  const [[a, b1, c], [d, e, f], [g, h, i]] = A;
  const det = a * (e * i - f * h) - b1 * (d * i - f * g) + c * (d * h - e * g);
  const inv = [
    [e * i - f * h, c * h - b1 * i, b1 * f - c * e],
    [f * g - d * i, a * i - c * g, c * d - a * f],
    [d * h - e * g, b1 * g - a * h, a * e - b1 * d],
  ];
  return inv.map((r) => (r[0] * b[0] + r[1] * b[1] + r[2] * b[2]) / det);
}

/**
 * Move the wrist to `goal` by changing the upper arm (x, y, z) and the elbow bend: the
 * smallest change that gets there (damped least squares), so the elbow does not swing.
 */
function reach(skel, P, side, eul, goal) {
  const upper = `${side}UpperArm`;
  const lower = `${side}LowerArm`;
  const q0 = P.q[skel.bones[upper].parent];
  const pU = P.p[upper];
  const offL = new V(...skel.bones[lower].offset);
  const offH = new V(...skel.bones[`${side}Hand`].offset);
  const eU = eul[upper] ?? ZERO;
  const eL = eul[lower] ?? ZERO;
  const qU = new Q();
  const qL = new Q();
  const wrist = (d) => {
    qU.copy(q0).multiply(localQ(upper, [eU[0] + d[0], eU[1] + d[1], eU[2] + d[2]]));
    qL.copy(qU).multiply(localQ(lower, [eL[0], eL[1] + d[3], eL[2]]));
    return offL.clone().applyQuaternion(qU).add(pU).add(offH.clone().applyQuaternion(qL));
  };
  const d = [0, 0, 0, 0];
  const h = 1e-4;
  for (let it = 0; it < 20; it++) {
    const w = wrist(d);
    const err = goal.clone().sub(w);
    if (err.length() < 2e-4) break;
    const J = [0, 1, 2, 3].map((j) => {
      const dd = [...d];
      dd[j] += h;
      return wrist(dd).sub(w).divideScalar(h).toArray();
    });
    const lambda2 = 0.02 ** 2;
    const A = [0, 1, 2].map((r) => [0, 1, 2].map((c) => J.reduce((s, col) => s + col[r] * col[c], 0) + (r === c ? lambda2 : 0)));
    const y = solve3(A, err.toArray());
    const step = J.map((col) => col[0] * y[0] + col[1] * y[1] + col[2] * y[2]);
    const norm = Math.hypot(...step);
    const k = norm > 0.3 ? 0.3 / norm : 1;
    for (let j = 0; j < 4; j++) d[j] += step[j] * k;
  }
  // The elbow bends one way only.
  const s = side === "right" ? 1 : -1;
  const bend = s * (eL[1] + d[3]);
  if (bend < 0.02) d[3] = s * 0.02 - eL[1];
  const miss = wrist(d).distanceTo(goal);
  return { upper: [eU[0] + d[0], eU[1] + d[1], eU[2] + d[2]], lower: [eL[0], eL[1] + d[3], eL[2]], qLower: qL.clone(), miss };
}

const isRest = (eul, side) => ARM.every((b) => (eul[side + b] ?? ZERO).every((x) => Math.abs(x) < 1e-3));

// The arm's half-thickness, in metres: a VRoid forearm is about 6 cm across, its wrist 5.
const FOREARM = 0.03;
const WRIST = 0.025;
// The skin's "inside" is a guess (collars and layered clothes fold back on themselves), and a
// point this far off the nearest skin that seems inside is not: an arm is not that deep in a body.
const DEEPEST = 0.06;
// How far the arm's middle line must keep out of the body's outline (bodySolid), by which way
// the outline faces there: at the side, where an arm at rest hangs against the body with its
// middle about on the outline, nothing; in front and behind, where an arm half in the body is
// an arm hidden in it, the arm's own thickness, less a little. `n` is the outline's outward
// direction there.
export const FRONT_ROOM = 0.025;
export const room = (n) => FRONT_ROOM * n.z * n.z;
// how far the skin grid's search for the forearm reaches: four cells and the rest of its own
const SKIN_REACH = 5 * CELL + 0.005;
const MIN_STRETCH = 0.06; // seconds between keyframes too few to fit another between them
const SWING_STEP = 0.1; // radians the elbow is turned out by at a time,
const MAX_SWING = 1.0; // and at most
const RAMP = 0.2; // seconds the elbow takes to turn out before the frame that needs it, and back

/**
 * How far the arm keeps out of the body (negative: in it) for clip eulers `eul`, and the way out
 * where it is worst. The forearm by the skin near it, less its thickness: the hips are left out
 * there, since an arm at rest hangs against them. And the upper arm and forearm by the body as a
 * solid, their middle line against the outline (room()): the skin says nothing of an arm deeper
 * than a few centimetres, and an upper arm swept down across the chest, between a raised elbow
 * and an arm held out (Libras ESSE), went through it unseen.
 */
function armGap(skel, body, eul, side, back = false) {
  const P = posed(skel, eul);
  const shoulder = P.p[`${side}UpperArm`];
  const elbow = P.p[`${side}LowerArm`];
  const wrist = P.p[`${side}Hand`];
  let worst = { gap: Infinity, n: null };
  // `back`: on the way back to rest, by the solid only, the hand too: the skin's 3 cm for the
  // forearm is more than an arm hanging at the waist keeps
  for (const u of back ? [] : [0, 0.25, 0.5, 0.75, 1]) {
    const q = elbow.clone().lerp(wrist, u);
    // the search reaches four cells, 6 cm and part of a cell: nothing there, nothing found
    if (body.solid?.clear(q, P, SKIN_REACH)) continue;
    const hit = body.skin.nearest(q, P, 4);
    if (!hit || hit.g === "hips" || (hit.inside && hit.d > DEEPEST)) continue;
    const gap = (hit.inside ? -hit.d : hit.d) - (u === 1 ? WRIST : FOREARM);
    if (gap < worst.gap) worst = { gap, n: hit.n };
  }
  if (body.solid) {
    // not nearer the shoulder: hanging at rest, the upper arm's top lies against the chest's side
    const lines = [[shoulder, elbow, [0.6, 0.8, 1]], [elbow, wrist, [0.25, 0.5, 0.75]]];
    // the hand, where it is not meant to touch anything (on the way back to rest)
    const knuckle = P.p[`${side}MiddleProximal`];
    if (back && knuckle) lines.push([wrist, knuckle, [0.5, 1]]);
    for (const [a, b, us] of lines) {
      for (const u of us) {
        const s = body.solid.signed(a.clone().lerp(b, u), P, true);
        if (s.n && s.d - room(s.n) < worst.gap) worst = { gap: s.d - room(s.n), n: s.n };
      }
    }
  }
  return worst;
}

/**
 * The upper arm's eulers with the elbow turned about the line from the shoulder to the wrist by
 * `angle`: the wrist stays where it is, and the forearm and hand turn with the upper arm.
 */
function swung(skel, P, side, upperEul, angle) {
  const upper = `${side}UpperArm`;
  const axis = P.p[`${side}Hand`].clone().sub(P.p[upper]).normalize();
  const turn = new Q().setFromAxisAngle(axis, angle);
  const parent = P.q[skel.bones[upper].parent];
  const local = parent.clone().invert().multiply(turn).multiply(P.q[upper]);
  const r = restOf(upper);
  const e = nearestEuler(local, upperEul.map((x, i) => x + r[i]));
  return { upper: e.map((x, i) => x - r[i]), turn };
}

const WING_DROP = 0.05; // metres below the shoulder an elbow may be turned up to

/**
 * Whether turning the elbow by `angle` about the shoulder–wrist line lifts it above the shoulder
 * (less WING_DROP) and above where it was: a forearm kept off the chest by an elbow raised level
 * with the shoulder, the forearm hanging from it (Spanish HAMBURGUESA's base arm on a signer
 * broader than the sample), is no way to hold an arm, and the hand comes off the body instead.
 */
function raisesElbow(P, side, angle) {
  const shoulder = P.p[`${side}UpperArm`];
  const elbow = P.p[`${side}LowerArm`];
  const axis = P.p[`${side}Hand`].clone().sub(shoulder).normalize();
  const y = elbow.clone().sub(shoulder).applyAxisAngle(axis, angle).add(shoulder).y;
  return y > Math.max(elbow.y, shoulder.y - WING_DROP) + 1e-4;
}

/**
 * Keep the arm out of the body, the hand where it was put: a hand flat on the heart had the
 * forearm across the chest, through it (Libras AMOR, 3 cm into a woman signer's chest). The
 * elbow is turned out, the least that clears the body, the way it turned at the keyframe before
 * first (`prefer`, so it does not flip from one side to the other); where no turn clears it,
 * the turn that comes nearest.
 */
function clearArm(skel, body, side, eul, r, prefer, back = false) {
  const upper = `${side}UpperArm`;
  const lower = `${side}LowerArm`;
  const at = { ...eul, [upper]: r.upper, [lower]: r.lower };
  const before = armGap(skel, body, at, side, back);
  if (before.gap >= 0) return { ...r, turn: null, angle: 0, gap: before.gap, sign: prefer };
  const P = posed(skel, at);
  let best = { gap: before.gap, upper: r.upper, turn: null, angle: 0, sign: prefer };
  for (let angle = SWING_STEP; angle <= MAX_SWING + 1e-9; angle += SWING_STEP) {
    for (const sign of [prefer, -prefer]) {
      if (raisesElbow(P, side, sign * angle)) continue;
      const s = swung(skel, P, side, r.upper, sign * angle);
      const { gap } = armGap(skel, body, { ...at, [upper]: s.upper }, side, back);
      if (gap > best.gap) best = { gap, upper: s.upper, turn: s.turn, angle: sign * angle, sign };
      if (gap >= 0) return { ...r, upper: s.upper, turn: s.turn, angle: sign * angle, gap, sign };
    }
  }
  return { ...r, ...best };
}

// six, not three: a hand held up before a fuller chest needed more (300 signs on one signer's
// body built heavy: an upper arm in the chest in 15.7% of them with three rounds, 12.7% with six;
// on the slim body, 10.3% and 8.7%, the hands no further from where the sign has them; 2026-12-04)
const LIFT_ROUNDS = 6;

/**
 * clearArm, and where no turn of the elbow is enough, the hand brought off the body by what is
 * left, the way out from where the arm is deepest, the arm bent to put it there, and the elbow
 * turned again: up to LIFT_ROUNDS times (a hand held up before the chest, the other forearm
 * under it, had its arm through the chest at every turn). Returns clearArm's answer with the
 * arm as last reached (`r`) and how far the hand came off (`lift`, m).
 */
function clearHard(skel, body, side, eul, r, prefer, back = false) {
  const upper = `${side}UpperArm`;
  const lower = `${side}LowerArm`;
  let c = clearArm(skel, body, side, eul, r, prefer, back);
  let lift = 0;
  for (let round = 0; round < LIFT_ROUNDS && c.gap < 0; round++) {
    const { n, gap } = armGap(skel, body, { ...eul, [upper]: c.upper, [lower]: c.lower }, side, back);
    if (!n) break;
    const at = { ...eul, [upper]: r.upper, [lower]: r.lower };
    const P = posed(skel, at);
    const step = -gap + 0.005;
    lift += step;
    r = reach(skel, P, side, at, P.p[`${side}Hand`].clone().addScaledVector(n, step));
    c = clearArm(skel, body, side, eul, r, c.sign, back);
  }
  return { ...c, r, lift };
}

function mapper(ref, mine) {
  const names = new Set(mine.anchors.map((a) => a.name));
  const pairs = ref.anchors.filter((a) => names.has(a.name)).map((a) => [a, mine.anchors.find((b) => b.name === a.name)]);
  const kf = mine.faceLen / ref.faceLen;
  const kt = mine.torsoLen / ref.torsoLen;
  const scales = pairs.map(([a]) => (a.kind === "face" ? kf : kt));
  return {
    scale: (i) => scales[i],
    ref: { anchors: pairs.map(([a]) => a) },
    mine: { anchors: pairs.map(([, b]) => b) },
    /**
     * Where point p near the sample's anchors A falls among this avatar's anchors B: its offset
     * from each anchor, scaled to this face or torso and turned as this surface is turned, in
     * a blend weighted to the nearest anchors.
     */
    map(p, A, B) {
      const acc = new V();
      const turn = new Q();
      let wsum = 0;
      for (let i = 0; i < A.length; i++) {
        const w = 1 / (p.distanceToSquared(A[i].p) + EPS2) ** 3;
        const off = p.clone().sub(A[i].p).applyQuaternion(turn.setFromUnitVectors(A[i].n, B[i].n));
        acc.addScaledVector(off.multiplyScalar(scales[i]).add(B[i].p), w);
        wsum += w;
      }
      return acc.divideScalar(wsum);
    },
  };
}

function retargetClip(clip, ref, mine, body) {
  OPEN = mine.open ?? NONE;
  try {
    return retargetOpen(clip, ref, mine, body);
  } finally {
    OPEN = NONE;
  }
}

// A hand that rests on the other arm or hand (COCA-COLA's index in the crook of the other elbow,
// COLLEGE's palm on the other palm) is placed by that arm as this avatar holds it, near the moment
// it touches: placed by the face and trunk it went where the sample's other arm was, and on a
// signer whose arms are not the sample's missed this one's (scripts/check_contact.mjs, 2026-12-06:
// of the ASL-LEX signs coded as touching, 59 that touch on the sample missed on a signer, most a
// hand on the other hand). Away from the other arm the trunk places the hand as before: a first
// try that let the other arm pull the hand wherever it was the nearer (COLLEGE's circle above the
// other palm, the rise from rest) made 17 signs worse.
const CARRIER_STEPS = 8;
const TOUCH_FULL = 0.025; // on the sample this near the other arm or hand: placed by it alone,
const TOUCH_NONE = 0.06; // this far or further: by the face and trunk alone
const RESTS_ON = 0.035; // on the sample this near the other arm or hand, nearer than to the face or trunk: a hand that rests on it
const BRING_MAX = 0.16; // how far the other arm may come forward to meet it
const BRING_ROUNDS = 3;

/** Points of an arm a hand can rest on: along the upper arm and forearm, and the hand's own. */
function carrierPoints(skel, P, side) {
  const out = [];
  for (const [a, b] of [["UpperArm", "LowerArm"], ["LowerArm", "Hand"]]) {
    const pa = P.p[side + a];
    const pb = P.p[side + b];
    if (!pa || !pb) continue;
    // the middle line, so less an arm's half-thickness
    for (let i = 0; i <= CARRIER_STEPS; i++) out.push({ key: `${a}:${i}`, bone: side + a, slack: ARM_HALF, p: pa.clone().lerp(pb, i / CARRIER_STEPS) });
  }
  for (const [name, p] of Object.entries(handPoints(skel, P, side))) out.push({ key: `hand:${name}`, bone: `${side}Hand`, slack: 0, p });
  return out;
}

/** The nearest of the other arm's points to p, less the arm's thickness: {i, d}. */
function nearestCarrier(carriers, p) {
  let best = { i: 0, d: Infinity };
  carriers.forEach((c, i) => {
    const d = Math.max(0, c.p.distanceTo(p) - c.slack);
    if (d < best.d) best = { i, d };
  });
  return best;
}

const touchWeight = (d) => Math.min(1, Math.max(0, (TOUCH_NONE - d) / (TOUCH_NONE - TOUCH_FULL)));

function retargetOpen(clip, ref, mine, body) {
  // retargeted: per side, the hand point placed and the worst miss (cm), for checking.
  const out = { ...clip, bones: { ...clip.bones }, retargeted: {} };
  const all = Object.keys(clip.bones);
  const swings = {};
  // Which hand comes onto the other arm or hand: on the sample, at some moment within RESTS_ON of
  // that arm or hand and nearer to it than to the face or trunk. That hand is placed after the
  // other, by it. Moment by moment, not by its nearest approach of all: WIFE's hand starts at the
  // chin and ends clasping the other hand, and the chin had made it a hand placed by the face.
  const onOther = {};
  const nearest = {};
  for (const side of SIDES) {
    const other = side === "right" ? "left" : "right";
    const names = ARM.map((b) => side + b).filter((n) => clip.bones[n]);
    const times = [...new Set(names.flatMap((n) => clip.bones[n].map((k) => k[0])))];
    let rests = false;
    const near = { body: Infinity, other: Infinity };
    for (const t of times) {
      const eul = Object.fromEntries(all.map((n) => [n, track(clip.bones[n], t)]));
      if (isRest(eul, side) || isRest(eul, other)) continue;
      const S = posed(ref, eul);
      const A = anchorsAt(body.ref, ref, S);
      const carriers = carrierPoints(ref, S, other);
      // at this moment, how near the hand comes to the other arm or hand, and to the face or trunk
      const now = { body: Infinity, other: Infinity };
      for (const [name, p] of Object.entries(handPoints(ref, S, side))) {
        const bias = name in DIGITS ? TIP_BIAS : 0;
        now.body = Math.min(now.body, Math.min(...A.map((a) => a.p.distanceTo(p))) - bias);
        now.other = Math.min(now.other, nearestCarrier(carriers, p).d - bias);
      }
      if (now.other <= RESTS_ON && now.other < now.body) rests = true;
      near.body = Math.min(near.body, now.body);
      near.other = Math.min(near.other, now.other);
    }
    onOther[side] = rests;
    nearest[side] = { body: +(near.body * 100).toFixed(1), other: +(near.other * 100).toFixed(1) };
  }
  // Hands that meet each other: the left is placed by the face and trunk, the right by it.
  if (onOther.right && onOther.left) onOther.left = false;
  // One side placed: `shift(t)`, where given, moves its hand's goal (the other arm brought forward
  // to the hand that rests on it, below).
  const fitSide = (side, shift = null) => {
    const arm = ARM.map((b) => side + b).filter((n) => clip.bones[n]);
    if (!arm.length || !mine.bones[`${side}UpperArm`] || !mine.bones[`${side}LowerArm`] || !mine.bones[`${side}Hand`]) return;
    const times = [...new Set(arm.flatMap((n) => clip.bones[n].map((k) => k[0])))].sort((a, b) => a - b);
    const frames = times.map((t) => Object.fromEntries(all.map((n) => [n, track(clip.bones[n], t)])));
    const other = side === "right" ? "left" : "right";

    // Per frame: the sample's pose and anchors, and this avatar's.
    const liveAt = (eul) => {
      if (isRest(eul, side)) return null;
      const S = posed(ref, eul);
      const M = posed(mine, eul);
      return { eul, S, M, A: anchorsAt(body.ref, ref, S), B: anchorsAt(body.mine, mine, M), pts: handPoints(ref, S, side) };
    };
    const live = frames.map(liveAt);
    if (!live.some(Boolean)) return;

    // The hand point that comes closest to the body or the other hand, over the clip; for a hand
    // that rests on the other arm, the one that comes closest to that arm (COCA-COLA's index, not
    // its thumb, which was nearer the chest).
    let best = { name: "palm", d: Infinity };
    for (const f of live.filter(Boolean)) {
      const targets = onOther[side]
        ? carrierPoints(ref, f.S, other)
        : [...f.A.map((a) => a.p), ...Object.values(handPoints(ref, f.S, other))].map((p) => ({ p, slack: 0 }));
      for (const [name, p] of Object.entries(f.pts)) {
        // Signs touch with the fingertips more than anything: they win near-ties.
        const d = Math.min(...targets.map((a) => a.p.distanceTo(p) - a.slack)) - (name in DIGITS ? TIP_BIAS : 0);
        if (d < best.d) best = { name, d };
      }
    }
    const point = best.d <= NEAR ? best.name : "palm";

    const PARTS = ["UpperArm", "LowerArm", "Hand"];
    const report = { point, missCm: 0, liftCm: 0, near: nearest[side], ...(onOther[side] ? { on: other } : {}) };
    // Where the hand goes at time t: by the face and trunk, and near the other arm by that arm as
    // this avatar holds it, the hand at the sample's offset from that arm's nearest point, turned
    // as that part of the arm is turned.
    const goalAt = (f, t) => {
      const p = f.pts[point];
      const byBody = body.map(p, f.A, f.B);
      if (shift && t != null) byBody.add(shift(t));
      if (!onOther[side] || t == null) return { goal: byBody, w: 0 };
      const theirs = carrierPoints(ref, f.S, other);
      const near = nearestCarrier(theirs, p);
      const w = touchWeight(near.d);
      if (!w) return { goal: byBody, w };
      const held = { ...f.eul };
      for (const part of PARTS) if (out.bones[other + part]) held[other + part] = track(out.bones[other + part], t);
      const M = posed(mine, held);
      const at = carrierPoints(mine, M, other)[near.i];
      if (!at || at.key !== theirs[near.i].key) return { goal: byBody, w: 0 };
      const turn = M.q[at.bone].clone().multiply(f.S.q[theirs[near.i].bone].clone().invert());
      const byArm = p.clone().sub(theirs[near.i].p).applyQuaternion(turn).add(at.p);
      return { goal: byBody.lerp(byArm, w), w };
    };
    // One frame fitted to this avatar: where the arm puts the hand (`r`), and how far the elbow
    // must turn out to keep the forearm out of the body there (`angle`, signed; the way it turned
    // at the frame before, `swing`, is tried first).
    const fit = (eul, f, swing, t) => {
      if (!f) return { eul, f, angle: 0, swing };
      const { goal, w } = goalAt(f, t);
      const mp = handPoints(mine, f.M, side);
      const wrist = f.M.p[`${side}Hand`];
      const wristGoal = goal.sub(mp[point].clone().sub(wrist));
      const contactGoal = wristGoal.clone();
      // Placing one point can sink another (a palm on the chest, the fingertips then in a
      // neck that sits further forward): lift the hand off the skin, away from the middle of
      // the head or torso, until no point is nearer it than SKIN. Inside and outside are not
      // told apart (ears, collars and layered clothes fold back on themselves); a point just
      // under the skin comes out over a few rounds all the same.
      const lift = new V();
      if (body.skin) {
        for (let it = 0; it < 4; it++) {
          let worst = null;
          for (const q of Object.values(mp)) {
            const at = q.clone().sub(wrist).add(wristGoal);
            const hit = body.skin.nearest(at, f.M);
            if (hit && hit.d < SKIN && (!worst || hit.d < worst.d)) worst = hit;
          }
          if (!worst || lift.length() >= MAX_LIFT) break;
          const step = worst.n.multiplyScalar(SKIN - worst.d + 1e-4);
          lift.add(step);
          wristGoal.add(step);
        }
      }
      report.liftCm = Math.max(report.liftCm, +(lift.length() * 100).toFixed(1));
      let r = reach(mine, f.M, side, eul, wristGoal);
      report.missCm = Math.max(report.missCm, +(r.miss * 100).toFixed(1));
      let angle = 0;
      if (body.skin) {
        // No turn of the elbow clears the body: the hand comes off it by what is left.
        const c = clearHard(mine, body, side, eul, r, swing);
        r = c.r;
        if (c.lift) report.liftCm = Math.max(report.liftCm, +(c.lift * 100).toFixed(1));
        swing = c.sign;
        angle = c.angle;
        report.clearCm = Math.min(report.clearCm ?? Infinity, +(c.gap * 100).toFixed(1));
      }
      // The skin is searched only near a point, and inside is not told from out, so a point
      // deeper than SKIN stayed in (Argentine LEY: the open hand's thumb 1.6 cm into a fuller
      // chest; Brazilian CORAÇÃO's fingers 5 cm in, 2026-12-04). The body's solid tells them
      // apart: where a joint or tip of the hand, as the arm now holds it, is in the head or
      // trunk, the hand comes out the nearest way and the arm reaches and clears again. Not
      // through the back of the trunk: a point nearer the back than the front is a hand put
      // deep in it, which the arm's clearing has brought out as far as it goes.
      if (body.solid) {
        const offsets = Object.values(handJoints(mine, f.M, side, mp)).map((q) => q.clone().sub(wrist));
        let out = 0;
        for (let round = 0; round < OUT_ROUNDS && out < MAX_OUT; round++) {
          const W = posed(mine, { ...eul, [`${side}UpperArm`]: r.upper, [`${side}LowerArm`]: r.lower }).p[`${side}Hand`];
          let worst = null;
          for (const o of offsets) {
            const s = body.solid.signed(o.clone().add(W), f.M, true);
            if (!s.n || s.d >= SKIN || (s.part === "trunk" && s.n.z < -0.5)) continue;
            if (!worst || s.d < worst.d) worst = s;
          }
          if (!worst) break;
          const step = Math.min(SKIN - worst.d + 1e-4, MAX_OUT - out);
          out += step;
          r = reach(mine, f.M, side, eul, W.clone().addScaledVector(worst.n, step));
          if (body.skin) {
            const c = clearHard(mine, body, side, eul, r, swing);
            r = c.r;
            swing = c.sign;
            angle = c.angle;
          }
        }
        if (out) report.liftCm = Math.max(report.liftCm, +(out * 100).toFixed(1));
      }
      // How far from where it rests on the other arm the hand ended up (lifted off the body,
      // or out of reach), as much as it rests there
      const off = w
        ? posed(mine, { ...eul, [`${side}UpperArm`]: r.upper, [`${side}LowerArm`]: r.lower }).p[`${side}Hand`].sub(contactGoal).multiplyScalar(w)
        : null;
      return { eul, f, r, angle, swing, off };
    };
    // A fitted frame's eulers [UpperArm, LowerArm, Hand], with the elbow turned out by `angle`.
    const pose = ({ eul, f, r }, angle) => {
      if (!f) return PARTS.map((b) => [...(eul[side + b] ?? ZERO)]);
      let { upper, qLower } = r;
      if (angle) {
        const P = posed(mine, { ...eul, [`${side}UpperArm`]: r.upper, [`${side}LowerArm`]: r.lower });
        const s = swung(mine, P, side, r.upper, angle);
        upper = s.upper;
        qLower = s.turn.clone().multiply(r.qLower);
      }
      // The hand keeps its facing: undo what the new arm turned.
      const qHand = qLower.clone().invert().multiply(f.M.q[`${side}Hand`]);
      return [upper, r.lower, nearestEuler(qHand, eul[`${side}Hand`] ?? ZERO)];
    };
    let swing = side === "right" ? 1 : -1;
    const keys = times.map((t, i) => {
      const k = fit(frames[i], live[i], swing, t);
      swing = k.swing;
      return { t, ...k };
    });
    // Turned out at one keyframe and not at the next, the elbow would flick out and back: it
    // turns out over RAMP before the frame that needs it, and back over RAMP after.
    const turnArms = () => {
      for (const k of keys) {
        let angle = 0;
        for (const j of keys) {
          const a = Math.abs(j.angle) * Math.max(0, 1 - Math.abs(k.t - j.t) / RAMP);
          if (a > Math.abs(angle)) angle = Math.sign(j.angle) * a;
        }
        k.arm = pose(k, angle);
      }
    };
    turnArms();
    // Between keyframes the arm moves along a straight line of eulers, which can still take the
    // forearm through the body where both ends are clear of it (rising from rest past a woman
    // signer's chest). Where a stretch does at a quarter, half or three quarters of the way, a
    // keyframe is fitted at the worst of them, and the stretches it makes are looked at again.
    if (body.skin) {
      for (let round = 0; round < 3; round++) {
        let added = false;
        for (let i = keys.length - 2; i >= 0; i--) {
          const [a, b] = [keys[i], keys[i + 1]];
          if (b.t - a.t < MIN_STRETCH) continue;
          let worst = null;
          for (const u of [0.25, 0.5, 0.75]) {
            const t = a.t + (b.t - a.t) * u;
            const between = Object.fromEntries(all.map((n) => [n, track(clip.bones[n], t)]));
            PARTS.forEach((part, k) => (between[side + part] = a.arm[k].map((x, j) => x + (b.arm[k][j] - x) * u)));
            const { gap } = armGap(mine, body, between, side);
            if (gap < 0 && (!worst || gap < worst.gap)) worst = { t, gap };
          }
          if (!worst) continue;
          const eul = Object.fromEntries(all.map((n) => [n, track(clip.bones[n], worst.t)]));
          keys.splice(i + 1, 0, { t: worst.t, ...fit(eul, liveAt(eul), a.swing, worst.t) });
          added = true;
        }
        if (!added) break;
        turnArms();
      }
    }
    PARTS.forEach((part, k) => (out.bones[side + part] = keys.map(({ t, arm }) => [t, arm[k]])));
    out.retargeted[side] = report;
    swings[side] = swing;
    return keys.filter((k) => k.off).map((k) => ({ t: k.t, off: k.off }));
  };
  const order = onOther.right ? ["left", "right"] : ["right", "left"];
  const offs = {};
  for (const side of order) offs[side] = fitSide(side);
  // A hand that rests on the other arm and had to come off the body to get there (its forearm
  // across a fuller chest: COCA-COLA's L hand 4.6 cm in front of the other elbow on a woman
  // signer) is not lifted off that arm: the other arm comes forward by as much, as a signer holds
  // it, and the hand is placed on it again. Twice at most, the other arm brought 8 cm at most.
  const resting = order.find((side) => onOther[side]);
  if (resting && offs[resting]?.length) {
    const base = resting === "right" ? "left" : "right";
    let shiftKeys = [];
    for (let round = 0; round < BRING_ROUNDS; round++) {
      const worst = Math.max(...offs[resting].map((k) => k.off.length()));
      if (worst < 0.01) break;
      // added to what the other arm was brought before, at the resting hand's keys
      const before = shiftKeys;
      const at = (keys, t) => {
        if (!keys.length) return new V();
        if (t <= keys[0].t) return keys[0].off.clone();
        for (let i = 1; i < keys.length; i++) {
          if (t <= keys[i].t) {
            const u = (t - keys[i - 1].t) / Math.max(1e-6, keys[i].t - keys[i - 1].t);
            return keys[i - 1].off.clone().lerp(keys[i].off, u);
          }
        }
        return keys[keys.length - 1].off.clone();
      };
      shiftKeys = offs[resting].map((k) => {
        const total = at(before, k.t).add(k.off);
        if (total.length() > BRING_MAX) total.setLength(BRING_MAX);
        return { t: k.t, off: total };
      });
      // between the resting hand's keys the shift eases in and out over RAMP
      const shift = (t) => {
        let best = null;
        for (const k of shiftKeys) {
          const u = Math.max(0, 1 - Math.abs(t - k.t) / RAMP);
          if (u && (!best || k.off.length() * u > best.length())) best = k.off.clone().multiplyScalar(u);
        }
        const inside = shiftKeys.length && t >= shiftKeys[0].t && t <= shiftKeys[shiftKeys.length - 1].t;
        return inside ? at(shiftKeys, t) : best ?? new V();
      };
      fitSide(base, shift);
      offs[resting] = fitSide(resting);
      out.retargeted[base].broughtCm = +(Math.max(...shiftKeys.map((k) => k.off.length())) * 100).toFixed(1);
    }
  }
  // The arms are parted before the way back is worked out, which starts where they end.
  if (body.solid) {
    // A hand that rests on the other arm or hand is let as near it as on the sample, no nearer:
    // it is meant to be that near (ASL COLLEGE, MONEY, SAVE: pushed up to 10 cm off the other hand
    // on every signer but the sample, which plays its clips as they are; scripts/check_contact.mjs,
    // 2026-12-06). Only that hand against that arm: forearms the sample crosses are parted, as
    // they were, or they went through each other in 7% of signs, not 2% (scripts/check_arms.mjs).
    const allowAt = resting
      ? (t) => ({ [resting]: Math.min(0, handArmGap(ref, Object.fromEntries(all.map((n) => [n, track(clip.bones[n], t)])), resting)) - 0.005 })
      : () => null;
    separateArms(out, mine, body, allowAt);
    for (const side of SIDES) {
      if (!out.retargeted[side]) continue;
      riseClear(out, clip, mine, body, side, all, swings[side], out.retargeted[side]);
      returnClear(out, mine, body, side, all, swings[side], out.retargeted[side]);
    }
    separateReturn(out, mine, body);
  }
  unwrapArms(out);
  return out;
}

/**
 * The player moves a bone along a straight line between two keyframes' eulers, and one
 * orientation has many: reaching for the hand adds to the angles without wrapping them, and a
 * key could read -3.73 where the one before read 1.47, the same arm a little further on, which
 * the player played as a turn of five radians, the upper arm swept round through the chest
 * (Spanish HAMBURGUESA's rise). Each key of the arms' tracks, and of their way back, is written
 * as the euler of its orientation nearest the key before.
 */
function unwrapTrack(name, keys, from = null) {
  const r = restOf(name);
  let prev = from ? from.map((x, i) => x + r[i]) : null;
  return keys.map(([t, e]) => {
    if (!prev) {
      prev = e.map((x, i) => x + r[i]);
      return [t, e];
    }
    const n = nearestEuler(localQ(name, e), prev);
    prev = n;
    return [t, n.map((x, i) => x - r[i])];
  });
}

function unwrapArms(out) {
  for (const side of SIDES) {
    for (const n of ["UpperArm", "LowerArm", "Hand"].map((b) => side + b)) {
      if (!out.bones[n]) continue;
      out.bones[n] = unwrapTrack(n, out.bones[n]);
      if (out.back?.bones?.[n]) out.back.bones[n] = unwrapTrack(n, out.back.bones[n], out.bones[n].at(-1)[1]);
    }
  }
}

// --- the two arms -------------------------------------------------------------------------

/** Every bone's eulers at u of the loop's way back: `back.bones` where the clip has them, else as the player turns it. */
function backAt(out, all, end, u) {
  const way = out.back?.bones ?? {};
  return Object.fromEntries(
    all.map((n) => {
      if (way[n]) return [n, track(way[n], u)];
      const r = restOf(n);
      const q = localQ(n, end[n]).slerp(localQ(n, ZERO), u);
      return [n, nearestEuler(q, end[n].map((x, i) => x * (1 - u) + r[i])).map((x, i) => x - r[i])];
    }),
  );
}

const ARM_HALF = 0.03; // an arm's half-thickness, upper arm and forearm alike
const HAND_HALF = 0.012; // a hand's
const SEPARATE_MAX = 1.2; // radians an elbow is turned out by at most to keep the arms apart
const PUSH_MAX = 0.1; // metres a hand is moved by at most to keep it out of the other arm
// seconds a parting eases in before the frame that needs it, and out after: an elbow turned out
// by a radian over 0.2 s swung 15 cm while the hand held still, a flick
const PART_RAMP = 0.4;

/** Where the segments ab and cd come nearest: the distance, and the two points (on ab, on cd). */
function nearestPoints(a, b, c, d) {
  const u = b.clone().sub(a);
  const w = d.clone().sub(c);
  const r = a.clone().sub(c);
  const A = u.dot(u);
  const E = w.dot(w);
  const F = w.dot(r);
  const C = u.dot(r);
  const B = u.dot(w);
  const den = A * E - B * B;
  let s = den > 1e-12 ? Math.min(1, Math.max(0, (B * F - C * E) / den)) : 0;
  let t = E > 1e-12 ? (B * s + F) / E : 0;
  if (t < 0) [t, s] = [0, A > 1e-12 ? Math.min(1, Math.max(0, -C / A)) : 0];
  else if (t > 1) [t, s] = [1, A > 1e-12 ? Math.min(1, Math.max(0, (B - C) / A)) : 0];
  const p = a.clone().addScaledVector(u, s);
  const q = c.clone().addScaledVector(w, t);
  return { d: p.distanceTo(q), p, q, u, w };
}

/**
 * Where the two arms come nearest, less their thickness (`gap`, negative: one through the
 * other), for clip eulers `eul`: upper arms and forearms against each other, and each hand
 * against the other arm. `mover` is the arm to move to part them: the one whose hand went in,
 * or either (null) where two arms meet; `away`, the direction from the other part to the mover's
 * (right arm's where null). Hands against hands are left out: signs clasp them, lay one on the
 * other, lock their fingers.
 */
function armsWorst(skel, eul, allow = null) {
  const P = posed(skel, eul);
  const arm = (side) => [
    [P.p[`${side}UpperArm`], P.p[`${side}LowerArm`]],
    [P.p[`${side}LowerArm`], P.p[`${side}Hand`]],
  ];
  let worst = { gap: Infinity };
  const consider = (n, less, mover) => {
    if (n.d - less >= worst.gap) return;
    let away = n.p.clone().sub(n.q);
    // through each other: across both, forward
    if (away.length() < 1e-4) away = n.u.clone().cross(n.w);
    if (away.length() < 1e-8) away = new V(0, 0, 1);
    if (n.d < 1e-4 && away.z < 0) away.negate();
    worst = { gap: n.d - less, mover, away: away.normalize() };
  };
  for (const [a, b] of arm("right")) for (const [c, d] of arm("left")) consider(nearestPoints(a, b, c, d), 2 * ARM_HALF, null);
  for (const [side, other] of [["right", "left"], ["left", "right"]]) {
    const knuckle = P.p[`${side}MiddleProximal`];
    if (!knuckle) continue;
    for (const [c, d] of arm(other)) consider(nearestPoints(P.p[`${side}Hand`], knuckle, c, d), HAND_HALF + ARM_HALF + (allow?.[side] ?? 0), side);
  }
  return worst;
}

const armsGap = (skel, eul, allow = null) => armsWorst(skel, eul, allow).gap;

/** How near one hand's middle line comes to the other arm, less their thickness (armsWorst's measure). */
function handArmGap(skel, eul, side) {
  const P = posed(skel, eul);
  const other = side === "right" ? "left" : "right";
  const knuckle = P.p[`${side}MiddleProximal`];
  if (!knuckle) return Infinity;
  const segs = [[`${other}UpperArm`, `${other}LowerArm`], [`${other}LowerArm`, `${other}Hand`]];
  return Math.min(...segs.map(([a, b]) => nearestPoints(P.p[`${side}Hand`], knuckle, P.p[a], P.p[b]).d)) - HAND_HALF - ARM_HALF;
}

/** `eul` with one arm's elbow turned about the line from its shoulder to its wrist, the hand facing as it did. */
function swingArm(skel, eul, side, angle) {
  const upper = `${side}UpperArm`;
  const lower = `${side}LowerArm`;
  const hand = `${side}Hand`;
  const P = posed(skel, eul);
  const s = swung(skel, P, side, eul[upper] ?? ZERO, angle);
  const qHand = s.turn.clone().multiply(P.q[lower]).invert().multiply(P.q[hand]);
  return { ...eul, [upper]: s.upper, [hand]: nearestEuler(qHand, eul[hand] ?? ZERO) };
}

/** `eul` with one arm's wrist moved by `move` (world, metres), the hand facing as it did. */
function moveHand(skel, eul, side, move) {
  const upper = `${side}UpperArm`;
  const lower = `${side}LowerArm`;
  const hand = `${side}Hand`;
  const P = posed(skel, eul);
  const r = reach(skel, P, side, eul, P.p[hand].clone().add(move));
  const qHand = r.qLower.clone().invert().multiply(P.q[hand]);
  return { ...eul, [upper]: r.upper, [lower]: r.lower, [hand]: nearestEuler(qHand, eul[hand] ?? ZERO) };
}

/** A parting (see partArms) applied to `eul`, scaled by w (0 to 1). */
function applyParting(skel, eul, part, w = 1) {
  let out = eul;
  if (part.swing && !isRest(out, part.swing.side)) out = swingArm(skel, out, part.swing.side, part.swing.angle * w);
  if (part.move && !isRest(out, part.move.side)) out = moveHand(skel, out, part.move.side, new V(...part.move.by).multiplyScalar(w));
  return out;
}

/**
 * What parts the arms in pose `eul`, or null where they do not meet or an arm is at rest:
 * { gap (what it leaves), swing: { side, angle } (an elbow turned out, the hand where it was),
 * move: { side, by } (where no turn is enough, a hand moved off the other arm, at most PUSH_MAX) }.
 * A turn or a move that takes the arm further into the body is not taken.
 */
function partArms(skel, body, eul, back = false, prefer = null, allow = null) {
  if (SIDES.some((side) => isRest(eul, side))) return null;
  const before = armsGap(skel, eul, allow);
  if (before >= 0) return null;
  const inBody = Object.fromEntries(SIDES.map((side) => [side, Math.min(0, armGap(skel, body, eul, side, back).gap)]));
  const deeper = (pose, side) => armGap(skel, body, pose, side, back).gap < inBody[side] - 0.005;
  let best = { gap: before, swing: null, move: null };
  const P = posed(skel, eul);
  // the arm and the way the frame before turned first, so that the elbow does not turn one way
  // and then the other from one frame to the next
  const sides = prefer?.side === "left" ? ["left", "right"] : SIDES;
  const signs = prefer?.angle < 0 ? [-1, 1] : [1, -1];
  for (const side of sides) {
    for (let a = SWING_STEP; a <= SEPARATE_MAX + 1e-9 && best.gap < 0; a += SWING_STEP) {
      for (const sign of side === prefer?.side ? signs : [1, -1]) {
        if (raisesElbow(P, side, sign * a)) continue;
        const turned = swingArm(skel, eul, side, sign * a);
        const gap = armsGap(skel, turned, allow);
        if (gap <= best.gap + 1e-4 || deeper(turned, side)) continue;
        best = { gap, swing: { side, angle: sign * a }, move: null };
        if (gap >= 0) break;
      }
    }
    if (best.gap >= 0) return best;
  }
  // No turn is enough: from the best turn, the hand that went in moves out of the other arm
  // (where two arms meet, either hand, the one that parts them with less).
  const from = best.swing ? applyParting(skel, eul, best) : eul;
  const w = armsWorst(skel, from, allow);
  let pushed = null;
  for (const side of w.mover ? [w.mover] : SIDES) {
    let pose = from;
    const by = new V();
    for (let round = 0; round < LIFT_ROUNDS; round++) {
      const now = armsWorst(skel, pose, allow);
      if (now.gap >= 0) break;
      const dir = now.mover === side || (now.mover === null && side === "right") ? now.away : now.away.clone().negate();
      const step = dir.multiplyScalar(-now.gap + 0.005);
      if (by.clone().add(step).length() > PUSH_MAX) break;
      by.add(step);
      pose = moveHand(skel, from, side, by);
    }
    if (!by.lengthSq() || deeper(pose, side)) continue;
    const gap = armsGap(skel, pose, allow);
    if (gap > (pushed?.gap ?? best.gap) + 1e-4 || (pushed && gap >= 0 && pushed.gap >= 0 && by.length() < pushed.by.length())) pushed = { gap, side, by };
  }
  if (pushed) best = { gap: pushed.gap, swing: best.swing, move: { side: pushed.side, by: pushed.by.toArray() } };
  return best.swing || best.move ? best : null;
}

/** partArms at each of `times` (pose `at(t)`), each preferring the turn of the one before. */
function probeParts(times, at, skel, body, back = false, allowAt = () => null) {
  const found = [];
  let prefer = null;
  for (const t of times) {
    const part = partArms(skel, body, at(t), back, prefer, allowAt(t));
    if (!part) continue;
    found.push({ t, part });
    if (part.swing) prefer = part.swing;
  }
  return found;
}

/**
 * The partings found at times `at` (each { t, part }), at time t: the strongest of them near t,
 * each eased in and out over `ramp`, per side, swing and move apart.
 */
function partingAt(found, t, ramp) {
  const out = { swing: null, move: null };
  let ws = 0;
  let wm = 0;
  for (const { t: u, part } of found) {
    const k = Math.max(0, 1 - Math.abs(t - u) / ramp);
    if (!k) continue;
    if (part.swing && k * Math.abs(part.swing.angle) > ws) {
      ws = k * Math.abs(part.swing.angle);
      out.swing = { side: part.swing.side, angle: part.swing.angle * k };
    }
    const len = part.move ? Math.hypot(...part.move.by) : 0;
    if (len && k * len > wm) {
      wm = k * len;
      out.move = { side: part.move.side, by: part.move.by.map((x) => x * k) };
    }
  }
  return out;
}

const brief = (found, key) =>
  found.map((f) => ({
    [key]: +f.t.toFixed(3),
    gapCm: +(f.part.gap * 100).toFixed(1),
    ...(f.part.swing && { swing: `${f.part.swing.side} ${f.part.swing.angle.toFixed(1)}` }),
    ...(f.part.move && { move: `${f.part.move.side} ${(Math.hypot(...f.part.move.by) * 100).toFixed(1)}cm` }),
  }));

/** A pose's bones of the sides a parting changes: the side of its swing and of its move. */
const partedSides = (found) => SIDES.filter((side) => found.some(({ part }) => part.swing?.side === side || part.move?.side === side));

const BACK_PROBE = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9];
const BACK_RAMP = 0.2;

/**
 * The same for the way back to rest: arms crossed at the end of a sign (one forearm over the
 * other) are turned back each the shortest way, through each other. Where they meet on the way,
 * they are parted as during the sign, eased in and out, and the arm's way back is written as keys
 * (`back.bones`), nothing changed at its two ends (the sign's last pose, already parted, and rest).
 */
function separateReturn(out, skel, body) {
  const all = Object.keys(out.bones);
  const end = Object.fromEntries(all.map((n) => [n, track(out.bones[n], out.duration)]));
  if (SIDES.some((side) => !out.bones[`${side}UpperArm`] || isRest(end, side))) return;
  const found = probeParts(BACK_PROBE, (u) => backAt(out, all, end, u), skel, body, true);
  if (!found.length) return;
  const sides = partedSides(found);
  const had = sides.flatMap((side) => out.back?.bones?.[`${side}UpperArm`]?.map((k) => k[0]) ?? []);
  const steps = [...new Set([0, ...BACK_PROBE, 1, ...had])].sort((x, y) => x - y);
  const keys = steps.map((u) => {
    const eul = backAt(out, all, end, u);
    const ends = Math.min(1, u / BACK_PROBE[0], (1 - u) / BACK_PROBE[0]);
    return [u, ends > 0 ? applyParting(skel, eul, partingAt(found, u, BACK_RAMP), ends) : eul];
  });
  out.back ??= { bones: {} };
  for (const side of sides) for (const n of ["UpperArm", "LowerArm", "Hand"].map((b) => side + b)) out.back.bones[n] = keys.map(([u, eul]) => [u, eul[n]]);
  out.separatedBack = brief(found, "u");
}

/**
 * Keep the two arms out of each other. A hand put on the other (French-Swiss TEXTE: the right
 * hand on the left forearm, both forearms level across the body) went 4 cm into it on a signer
 * whose arms are not the sample's; two arms brought to the middle went through each other. At
 * each keyframe and between them, where the arms meet, an elbow is turned out, the least that
 * parts them, the hand where the sign puts it (the dominant arm's first); where no turn is
 * enough, the hand that went in moves off the other arm. Eased in and out over PART_RAMP.
 */
function separateArms(out, skel, body, allowAt = () => null) {
  const all = Object.keys(out.bones);
  const parts = (side) => ["UpperArm", "LowerArm", "Hand"].map((b) => side + b);
  if (!SIDES.every((side) => parts(side).every((n) => out.bones[n]))) return;
  const at = (t) => Object.fromEntries(all.map((n) => [n, track(out.bones[n], t)]));
  const times = [...new Set(SIDES.flatMap((side) => parts(side).flatMap((n) => out.bones[n].map((k) => k[0]))))].sort((a, b) => a - b);
  // keyframes, and halfway between them
  const probe = times.flatMap((t, i) => (i ? [(times[i - 1] + t) / 2, t] : [t]));
  const found = probeParts(probe, at, skel, body, false, allowAt);
  if (!found.length) return;
  const sides = partedSides(found);
  const own = [...new Set([...sides.flatMap((side) => parts(side).flatMap((n) => out.bones[n].map((k) => k[0]))), ...found.map((x) => x.t)])].sort((a, b) => a - b);
  const keys = own.map((t) => [t, applyParting(skel, at(t), partingAt(found, t, PART_RAMP))]);
  for (const side of sides) for (const n of parts(side)) out.bones[n] = keys.map(([t, eul]) => [t, eul[n]]);
  out.separated = brief(found, "t");
}

const BACK_STEPS = [0, 0.25, 0.5, 0.75, 1];

/**
 * The loop's return to rest (src/player.js applyCycle) turns every bone back the shortest way,
 * and that can take the arm through the body as a stretch between keyframes could: a hand held
 * out under a raised elbow, swept down past the chest (Libras ESSE). It is followed here as the
 * player plays it; where it goes in, the elbow turns out, and where that is not enough the hand
 * comes off the body. Then the clip carries the arm's way back as keyframes over the return's
 * course, 0 to 1 (`back.bones`), which the player plays in place of turning it back.
 */
function returnClear(out, mine, body, side, all, swing, report) {
  const end = Object.fromEntries(all.map((n) => [n, track(out.bones[n], out.duration)]));
  if (isRest(end, side)) return;
  // every bone at u of the way back, as the player turns it (the clip's eulers on the rest pose)
  const along = (u) =>
    Object.fromEntries(
      all.map((n) => {
        const r = restOf(n);
        const q = localQ(n, end[n]).slerp(localQ(n, ZERO), u);
        return [n, nearestEuler(q, end[n].map((x, i) => x * (1 - u) + r[i])).map((x, i) => x - r[i])];
      }),
    );
  const PARTS = ["UpperArm", "LowerArm", "Hand"].map((b) => side + b);
  const upper = `${side}UpperArm`;
  const lower = `${side}LowerArm`;
  // one frame of the way back, kept out of the body, the hand too
  const clear = (eul) => {
    const P = posed(mine, eul);
    const c = clearHard(mine, body, side, eul, { upper: eul[upper], lower: eul[lower], qLower: P.q[lower] }, swing, true);
    report.backCm = Math.min(report.backCm ?? Infinity, +(c.gap * 100).toFixed(1));
    return { ...eul, [upper]: c.upper, [lower]: c.lower };
  };
  let changed = false;
  const keys = BACK_STEPS.map((u) => {
    const eul = along(u);
    if (u === 0 || u === 1 || armGap(mine, body, eul, side, true).gap >= 0) return { u, eul };
    changed = true;
    return { u, eul: clear(eul) };
  });
  // between two of them the arm moves along a straight line of eulers, as between keyframes
  for (let round = 0; round < 2 && changed; round++) {
    for (let i = keys.length - 2; i >= 0; i--) {
      const u = (keys[i].u + keys[i + 1].u) / 2;
      const eul = along(u);
      for (const n of PARTS) if (eul[n]) eul[n] = keys[i].eul[n].map((x, j) => (x + keys[i + 1].eul[n][j]) / 2);
      if (armGap(mine, body, eul, side, true).gap < 0) keys.splice(i + 1, 0, { u, eul: clear(along(u)) });
    }
  }
  if (!changed) return;
  out.back ??= { bones: {} };
  for (const n of PARTS) if (out.bones[n]) out.back.bones[n] = keys.map(({ u, eul }) => [u, eul[n]]);
}

/**
 * The rise from rest to the sign's first pose is the way back played forwards, and it went
 * through the body the same way: a base hand brought before the other side of the chest swept
 * its forearm through the belly and its upper arm through the chest's side (Spanish HAMBURGUESA,
 * 8 cm in), and the keyframes fitted between followed the sample's own rise, through its body
 * too. Where it goes in, the arm rises instead as the bones turn the shortest way from rest,
 * each step kept out of the body as on the way back, written as keyframes.
 */
function riseClear(out, clip, mine, body, side, all, swing, report) {
  const PARTS = ["UpperArm", "LowerArm", "Hand"].map((b) => side + b);
  if (!PARTS.every((n) => out.bones[n] && clip.bones[n])) return;
  const at = (t) => Object.fromEntries(all.map((n) => [n, track(out.bones[n], t)]));
  // from the last time at rest to the sign's first pose, as the clip has them (not the keyframes
  // fitted between, which follow the sample's rise)
  const inClip = (t) => Object.fromEntries(PARTS.map((n) => [n, track(clip.bones[n], t)]));
  const times = [...new Set(PARTS.flatMap((n) => clip.bones[n].map((k) => k[0])))].sort((a, b) => a - b);
  const i = times.findIndex((t) => !isRest(inClip(t), side));
  if (i < 1 || !isRest(inClip(times[i - 1]), side)) return;
  const [t0, t1] = [times[i - 1], times[i]];
  const end = at(t1);
  const upper = `${side}UpperArm`;
  const lower = `${side}LowerArm`;
  // the arm u of the way up, turned the shortest way; the rest of the body as the clip has it
  const along = (u) => {
    const eul = at(t0 + (t1 - t0) * u);
    for (const n of PARTS) {
      const r = restOf(n);
      const q = localQ(n, ZERO).slerp(localQ(n, end[n]), u);
      eul[n] = nearestEuler(q, end[n].map((x, j) => x * u + r[j])).map((x, j) => x - r[j]);
    }
    return eul;
  };
  const clear = (eul) => {
    const P = posed(mine, eul);
    const c = clearHard(mine, body, side, eul, { upper: eul[upper], lower: eul[lower], qLower: P.q[lower] }, swing, true);
    report.riseCm = Math.min(report.riseCm ?? Infinity, +(c.gap * 100).toFixed(1));
    return { ...eul, [upper]: c.upper, [lower]: c.lower };
  };
  // does the rise as the clip has it go in?
  const clipGoesIn = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9].some((u) => armGap(mine, body, at(t0 + (t1 - t0) * u), side, true).gap < 0);
  if (!clipGoesIn) return;
  const keys = BACK_STEPS.map((u) => {
    const eul = along(u);
    if (u === 0 || u === 1 || armGap(mine, body, eul, side, true).gap >= 0) return { u, eul };
    return { u, eul: clear(eul) };
  });
  for (let round = 0; round < 2; round++) {
    for (let k = keys.length - 2; k >= 0; k--) {
      const u = (keys[k].u + keys[k + 1].u) / 2;
      const eul = along(u);
      for (const n of PARTS) eul[n] = keys[k].eul[n].map((x, j) => (x + keys[k + 1].eul[n][j]) / 2);
      if (armGap(mine, body, eul, side, true).gap < 0) keys.splice(k + 1, 0, { u, eul: clear(along(u)) });
    }
  }
  // the keys between t0 and t1 give way to the rise's
  for (const n of PARTS) {
    const kept = out.bones[n].filter(([t]) => t <= t0 || t >= t1);
    const rise = keys.filter(({ u }) => u > 0 && u < 1).map(({ u, eul }) => [t0 + (t1 - t0) * u, eul[n]]);
    out.bones[n] = [...kept, ...rise].sort((a, b) => a[0] - b[0]);
  }
  report.rise = keys.length - 2;
}

const OPEN_STEP = 0.01; // radians the arms at rest are opened by at a time,
const OPEN_MAX = 0.35; // and at most (20 degrees)
const OPEN_ROOM = 0.003; // metres the arm at rest keeps from the body's side, beyond room()

/** How far the arm at rest is short of the room it needs out of the trunk (m; negative: in it). */
function restGap(P, body, side) {
  const [S, E, W] = ["UpperArm", "LowerArm", "Hand"].map((b) => P.p[side + b]);
  let worst = Infinity;
  for (const [a, b, us] of [[S, E, [0.6, 0.8, 1]], [E, W, [0.25, 0.5, 0.75, 1]]]) {
    for (const u of us) {
      const s = body.solid.signed(a.clone().lerp(b, u), P, true);
      if (s.n) worst = Math.min(worst, s.d - room(s.n));
    }
  }
  return worst;
}

/**
 * The turn of each upper arm, outward about the shoulder, that keeps the arm at rest out of the
 * body: none for a body like the sample's, a few degrees for a fuller one, at most OPEN_MAX.
 * As eulers on top of REST_ARM, by upper arm (`open`).
 */
export function restOpening(skel, body) {
  const open = {};
  if (!body?.solid) return open;
  const plain = { bones: skel.bones, order: skel.order };
  for (const side of SIDES) {
    const upper = `${side}UpperArm`;
    if (!skel.bones[upper]) continue;
    const out = side === "right" ? -1 : 1; // less of REST_ARM's drop
    for (let d = 0; d <= OPEN_MAX + 1e-9; d += OPEN_STEP) {
      const e = [0, 0, out * d];
      if (restGap(posed(plain, { [upper]: e }), body, side) >= OPEN_ROOM || d + OPEN_STEP > OPEN_MAX + 1e-9) {
        if (d > 0) open[upper] = e.map((x) => +x.toFixed(3));
        break;
      }
    }
  }
  return open;
}

const sameBones = (a, b) =>
  Object.keys(b).every((n) => a[n] && a[n].parent === b[n].parent && a[n].offset.every((x, i) => Math.abs(x - b[n].offset[i]) < 1e-3));

/**
 * Per-avatar arm retargeter, or null when the avatar is built like the sample (no work).
 * `retarget(clip)` returns the clip with this avatar's arm and hand tracks; results are
 * cached per clip. The body is measured on the first clip.
 */
export function armRetargeter(vrm, reference = SAMPLE_BODY) {
  if (!reference) return null;
  const bones = readSkeleton(vrm);
  if (sameBones(bones, reference.bones)) return null;
  const mine = { bones, order: order(bones) };
  const ref = { bones: reference.bones, order: order(reference.bones) };
  let body = null;
  const cache = new WeakMap();
  const measure = () => {
    if (!body) {
      const measured = measureBody(vrm, mine, { skin: true });
      body = { ...mapper(reference.body, measured), skin: measured.skin, solid: measured.solid };
      mine.open = restOpening(mine, body);
    }
    return body;
  };
  function retarget(clip) {
    let out = cache.get(clip);
    if (out) return out;
    out = retargetClip(clip, ref, mine, measure());
    cache.set(clip, out);
    return out;
  }
  /** The avatar's arms at rest, opened as restOpening() finds (measuring the body if not yet). */
  retarget.opening = () => (measure(), mine.open);
  return retarget;
}
