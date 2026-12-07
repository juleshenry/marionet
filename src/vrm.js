import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";
import { REST_ARM, armRetargeter } from "./body.js";
import { FINGER_BONES, THUMB_BONES, thumbRetargeter } from "./hands.js";

/** Per avatar: retargets clip thumbs to this avatar's hand (null when it matches the sample's). */
const thumbRetargeters = new WeakMap();
/** Per avatar: retargets clip arms to this avatar's body (null when it is built like the sample). */
const armRetargeters = new WeakMap();

const SAMPLE_VRM =
  "https://cdn.jsdelivr.net/gh/pixiv/three-vrm@release/packages/three-vrm/examples/models/VRM1_Constraint_Twist_Sample.vrm";

export function createLoader() {
  const loader = new GLTFLoader();
  loader.register((parser) => new VRMLoaderPlugin(parser));
  loader.crossOrigin = "anonymous";
  return loader;
}

export async function loadVrm(source, loader = createLoader()) {
  const gltf = await new Promise((resolve, reject) => {
    if (source instanceof ArrayBuffer) {
      loader.parse(source, "", resolve, reject);
    } else {
      loader.load(source, resolve, undefined, reject);
    }
  });

  const vrm = gltf.userData.vrm;
  if (!vrm) throw new Error("not a VRM");

  VRMUtils.removeUnnecessaryVertices(gltf.scene);
  // Do not combineSkeletons on the twist-constraint sample: sleeve meshes are
  // weighted to Aim/Roll helper bones, and merging skeletons can leave those
  // weights bound to a stale bind pose while the hand bones still move.
  if (typeof VRMUtils.combineMorphs === "function") VRMUtils.combineMorphs(vrm);
  vrm.scene.traverse((obj) => {
    obj.frustumCulled = false;
  });
  // VRM 0.x faces -Z; VRM 1.0 already faces the camera.
  if (typeof VRMUtils.rotateVRM0 === "function") VRMUtils.rotateVRM0(vrm);
  // Aim/Roll helpers carry sleeve weights. Keep constraint updates, but drop the
  // TopsUpperArm Aim constraints — on this sample they swing the sleeve-inside
  // bones into the torso so the mesh looks detached from the hand.
  const nodeConstraintManager = vrm.nodeConstraintManager;
  if (nodeConstraintManager) {
    for (const constraint of [...nodeConstraintManager.constraints]) {
      const dest = constraint.destination?.name ?? "";
      if (/TopsUpperArm/i.test(dest)) nodeConstraintManager.deleteConstraint(constraint);
    }
  }

  // Sec_*UpperArm* joints are spring bones on this sample — soft-body lag makes
  // sleeves float while the hand moves. Remove them so they stay rigidly parented.
  stripArmSleeveSprings(vrm.springBoneManager);

  const humanoid = vrm.humanoid;
  const lookAt = vrm.lookAt;
  const expressionManager = vrm.expressionManager;
  const springBoneManager = vrm.springBoneManager;
  const materials = vrm.materials;
  const sleevePairs = cacheTopsSleevePairs(vrm);
  vrm.update = (delta) => {
    humanoid.update();
    lookAt?.update(delta);
    expressionManager?.update();
    nodeConstraintManager?.update();
    for (const { upper, aim } of sleevePairs) {
      // Same parent (shoulder): copy local rotation so Sec_* sleeve children follow.
      aim.quaternion.copy(upper.quaternion);
      aim.rotation.setFromQuaternion(aim.quaternion);
    }
    springBoneManager?.update(delta);
    if (materials) {
      for (const material of materials) material.update?.(delta);
    }
  };
  // Clip thumbs are authored on the sample's hand; this avatar's thumb may be built differently.
  thumbRetargeters.set(vrm, thumbRetargeter(vrm));
  // Clip arms put the hand on the sample's face and body; this avatar's are shaped differently.
  armRetargeters.set(vrm, armRetargeter(vrm));
  return vrm;
}

function stripArmSleeveSprings(springBoneManager) {
  if (!springBoneManager) return;
  const joints = springBoneManager._joints;
  if (!joints || typeof joints.values !== "function") return;
  for (const joint of [...joints]) {
    const name = joint.bone?.name ?? "";
    if (/TopsUpperArm/i.test(name)) {
      if (typeof springBoneManager.deleteJoint === "function") springBoneManager.deleteJoint(joint);
      else joints.delete(joint);
    }
  }
  springBoneManager._isSortedJointsDirty = true;
}

function cacheTopsSleevePairs(vrm) {
  const byName = new Map();
  vrm.scene.traverse((obj) => {
    if (obj.name) byName.set(obj.name, obj);
  });
  const pairs = [];
  for (const side of ["L", "R"]) {
    const upper = byName.get(`J_Bip_${side}_UpperArm`);
    const aim = byName.get(`J_Aim_${side}_TopsUpperArm`);
    if (upper && aim) pairs.push({ upper, aim });
  }
  return pairs;
}

/**
 * 1 for VRM 1.0, -1 for VRM 0.x. A VRM 0.x model faces -Z, and three-vrm's normalized bones
 * keep its axes: a rotation authored for VRM 1.0 turns the other way about X and Z there. Clips
 * are authored for VRM 1.0, so their X and Z angles are multiplied by this.
 */
export function axisSign(vrm) {
  return vrm.meta?.metaVersion === "0" ? -1 : 1;
}

export function applyRestPose(vrm) {
  const left = vrm.humanoid.getNormalizedBoneNode("leftUpperArm");
  const right = vrm.humanoid.getNormalizedBoneNode("rightUpperArm");
  // Normalized VRM 1.0: negative Z on the left, positive Z on the right, drops T-pose arms.
  const s = axisSign(vrm);
  if (left) left.rotation.z -= s * REST_ARM;
  if (right) right.rotation.z += s * REST_ARM;
  // A body fuller than the sample's hangs its arms further out (src/body.js restOpening),
  // measured as it stands with its arms down.
  const arms = armRetargeters.get(vrm);
  if (arms?.opening) {
    vrm.humanoid.update();
    vrm.scene.updateMatrixWorld(true);
    const open = arms.opening();
    if (left) left.rotation.z += s * (open.leftUpperArm?.[2] ?? 0);
    if (right) right.rotation.z += s * (open.rightUpperArm?.[2] ?? 0);
  }
  // Re-base Aim/Roll sleeve helpers on the arms-down rest, not the T-pose bind.
  vrm.humanoid.update();
  vrm.nodeConstraintManager?.setInitState?.();
  vrm.nodeConstraintManager?.update?.();
}

export function snapshotPose(vrm) {
  const snap = new Map();
  for (const name of vrm.humanoid.humanBones ? Object.keys(vrm.humanoid.humanBones) : []) {
    const node = vrm.humanoid.getNormalizedBoneNode(name);
    if (node) snap.set(name, node.quaternion.clone());
  }
  // three-vrm 3 exposes humanBones on the humanoid; fall back to a known list.
  if (snap.size === 0) {
    for (const name of BONE_NAMES) {
      const node = vrm.humanoid.getNormalizedBoneNode(name);
      if (node) snap.set(name, node.quaternion.clone());
    }
  }
  return snap;
}

export function restorePose(vrm, snap) {
  for (const [name, quat] of snap) {
    const node = vrm.humanoid.getNormalizedBoneNode(name);
    if (!node) continue;
    node.quaternion.copy(quat);
    node.rotation.setFromQuaternion(quat);
  }
}

function lerpEuler(a, b, t) {
  return new THREE.Euler(
    a[0] + (b[0] - a[0]) * t,
    a[1] + (b[1] - a[1]) * t,
    a[2] + (b[2] - a[2]) * t
  );
}

export function sampleTrack(keys, time) {
  if (!keys.length) return [0, 0, 0];
  if (time <= keys[0][0]) return keys[0][1];
  if (time >= keys[keys.length - 1][0]) return keys[keys.length - 1][1];
  for (let i = 0; i < keys.length - 1; i++) {
    const [t0, v0] = keys[i];
    const [t1, v1] = keys[i + 1];
    if (time >= t0 && time <= t1) {
      const u = (time - t0) / Math.max(t1 - t0, 1e-6);
      const e = lerpEuler(v0, v1, u);
      return [e.x, e.y, e.z];
    }
  }
  return keys[keys.length - 1][1];
}

/**
 * Apply a MarionetClip at time `t` as Euler offsets on top of a rest snapshot.
 * Re-sync quaternion after euler writes so humanoid.update() cannot ignore them.
 */
const EXPR_RESET = [
  "happy",
  "angry",
  "sad",
  "relaxed",
  "surprised",
  "aa",
  "ih",
  "ou",
  "ee",
  "oh",
  "blink",
  "lookUp",
  "lookDown",
  "lookLeft",
  "lookRight",
];

function sampleScalar(keys, time) {
  if (!keys?.length) return 0;
  if (time <= keys[0][0]) return Number(keys[0][1]) || 0;
  const last = keys[keys.length - 1];
  if (time >= last[0]) return Number(last[1]) || 0;
  for (let i = 0; i < keys.length - 1; i++) {
    const [t0, v0] = keys[i];
    const [t1, v1] = keys[i + 1];
    if (time >= t0 && time <= t1) {
      const u = (time - t0) / Math.max(t1 - t0, 1e-6);
      return (Number(v0) || 0) + ((Number(v1) || 0) - (Number(v0) || 0)) * u;
    }
  }
  return Number(last[1]) || 0;
}

/** The clip as this avatar plays it: arm tracks moved to fit its body. */
export function retargetedClip(vrm, clip) {
  return armRetargeters.get(vrm)?.(clip) ?? clip;
}

export function applyClip(vrm, clip, rest, t, { raw = false } = {}) {
  restorePose(vrm, rest);
  // raw: the clip's eulers as they are, as on the sample (for checking the retargeting itself)
  const arms = raw ? null : armRetargeters.get(vrm);
  if (arms) clip = arms(clip);
  const s = axisSign(vrm);
  const time = clip.duration > 0 ? Math.min(Math.max(t, 0), clip.duration) : 0;
  for (const [bone, keys] of Object.entries(clip.bones)) {
    const node = vrm.humanoid.getNormalizedBoneNode(bone);
    if (!node) continue;
    const [x, y, z] = sampleTrack(keys, time);
    node.rotation.x += s * x;
    node.rotation.y += y;
    node.rotation.z += s * z;
    node.quaternion.setFromEuler(node.rotation);
  }
  const retarget = raw ? null : thumbRetargeters.get(vrm);
  if (retarget) {
    for (const side of ["right", "left"]) {
      const names = THUMB_BONES.map((b) => `${side}${b}`);
      if (!names.some((n) => clip.bones[n])) continue;
      const eulers = names.map((n) => (clip.bones[n] ? sampleTrack(clip.bones[n], time) : [0, 0, 0]));
      const fingers = {};
      for (const bone of FINGER_BONES) {
        const keys = clip.bones[`${side}${bone}`];
        const finger = bone.replace(/(Proximal|Intermediate|Distal)$/, "");
        (fingers[finger] ??= [[0, 0, 0], [0, 0, 0], [0, 0, 0]])[["Proximal", "Intermediate", "Distal"].findIndex((p) => bone.endsWith(p))] = keys
          ? sampleTrack(keys, time)
          : [0, 0, 0];
      }
      retarget(side, eulers, fingers).forEach((e, i) => {
        const node = vrm.humanoid.getNormalizedBoneNode(names[i]);
        const restQ = rest.get(names[i]);
        if (!node || !restQ) return;
        node.quaternion.copy(restQ);
        node.rotation.setFromQuaternion(restQ);
        node.rotation.x += s * e[0];
        node.rotation.y += e[1];
        node.rotation.z += s * e[2];
        node.quaternion.setFromEuler(node.rotation);
      });
    }
  }
  const em = vrm.expressionManager;
  if (em?.setValue) {
    for (const name of EXPR_RESET) em.setValue(name, 0);
    for (const [name, keys] of Object.entries(clip.expressions || {})) {
      try {
        em.setValue(name, sampleScalar(keys, time));
      } catch {
        /* preset missing on this avatar */
      }
    }
  }
}

export function sampleUrl() {
  return SAMPLE_VRM;
}

const BONE_NAMES = [
  "hips",
  "spine",
  "chest",
  "upperChest",
  "neck",
  "head",
  "leftShoulder",
  "leftUpperArm",
  "leftLowerArm",
  "leftHand",
  "rightShoulder",
  "rightUpperArm",
  "rightLowerArm",
  "rightHand",
  "leftThumbMetacarpal",
  "leftThumbProximal",
  "leftThumbDistal",
  "leftIndexProximal",
  "leftIndexIntermediate",
  "leftIndexDistal",
  "leftMiddleProximal",
  "leftMiddleIntermediate",
  "leftMiddleDistal",
  "leftRingProximal",
  "leftRingIntermediate",
  "leftRingDistal",
  "leftLittleProximal",
  "leftLittleIntermediate",
  "leftLittleDistal",
  "rightThumbMetacarpal",
  "rightThumbProximal",
  "rightThumbDistal",
  "rightIndexProximal",
  "rightIndexIntermediate",
  "rightIndexDistal",
  "rightMiddleProximal",
  "rightMiddleIntermediate",
  "rightMiddleDistal",
  "rightRingProximal",
  "rightRingIntermediate",
  "rightRingDistal",
  "rightLittleProximal",
  "rightLittleIntermediate",
  "rightLittleDistal",
];
