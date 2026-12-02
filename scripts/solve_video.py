#!/usr/bin/env python3
"""An isolated sign's landmarks (scripts/extract_pose.py) → marionet.clip/v0, by measuring the signer.

  .venv-pose/bin/python scripts/solve_video.py FRONT.npz [--side SIDE.npz] --id csl/nationalcsl/x -o clip.json
  python3 scripts/solve_video.py self-test

This is batchplan.md's "solve" step. Every kept frame becomes a key:

- **Where the joints are.** Shoulders, elbows and wrists from the front camera's image (x, y), in units of the
  signer's torso (shoulders' midpoint to hips' midpoint), and their depth from MediaPipe's own estimate, scaled
  by `DEPTH` (it reads about 1.3 times deeper than the side camera shows).
- **Arms.** The upper arm points from shoulder to elbow and turns so the elbow bends toward the wrist; the
  forearm points from elbow to wrist and turns with the palm; the hand points along its middle finger's
  knuckle with its palm where the hand's landmarks put it. Each bone's rotation is solved exactly in VRM 1.0's
  normalized frame (T-pose, facing +Z) and written as the eulers `applyClip` adds to the rest pose.
- **Hands.** Each frame's hand is compared with every library handshape (`handshape_table.mjs`), posed on the
  sample's hand, point by point in the palm's own frame, and takes the nearest: the tracker gives a hand's
  rough shape, and the library gives it clean fingers and a thumb that `hands.js` fits to each signer.
- **Timing.** Rest at 0, the first frame a hand has left its resting place at `RISE`, then the frames as they were
  filmed; a hand that never leaves its place keeps the rest pose. The loop holds the last frame and returns.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
REST_ARM = math.pi * 0.47
RISE = 0.4
DEPTH = 0.75  # MediaPipe's pose depth, scaled to what the side camera measures
AWAY = 0.2  # torso units a wrist moves from its resting place to count as signing
TABLE = ROOT / "data/runs/handshapes.json"
SIDES = {"right": {"sgn": -1, "shoulder": 12, "elbow": 14, "wrist": 16, "hand": "rhand", "world": "rworld"},
         "left": {"sgn": 1, "shoulder": 11, "elbow": 13, "wrist": 15, "hand": "lhand", "world": "lworld"}}
DIGITS = {"Thumb": ("ThumbMetacarpal", "ThumbProximal", "ThumbDistal"), "Index": ("IndexProximal", "IndexIntermediate", "IndexDistal"),
          "Middle": ("MiddleProximal", "MiddleIntermediate", "MiddleDistal"), "Ring": ("RingProximal", "RingIntermediate", "RingDistal"),
          "Little": ("LittleProximal", "LittleIntermediate", "LittleDistal")}
# MediaPipe's 21 hand points: each digit's three joints and its tip, in DIGITS' order.
MP_DIGITS = {"Thumb": (1, 2, 3, 4), "Index": (5, 6, 7, 8), "Middle": (9, 10, 11, 12), "Ring": (13, 14, 15, 16), "Little": (17, 18, 19, 20)}
# How much each point counts when a hand is compared with a handshape: tips most, knuckles least.
WEIGHT = (0.3, 1.0, 1.0, 2.0)
THUMB_WEIGHT = (0.0, 0.5, 1.0, 2.0)


# --- rotations (three.js conventions: Euler "XYZ" is Rx · Ry · Rz) ---

def rx(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def ry(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def euler_matrix(e) -> np.ndarray:
    return rx(e[0]) @ ry(e[1]) @ rz(e[2])


def matrix_euler(m) -> np.ndarray:
    y = math.asin(max(-1.0, min(1.0, m[0, 2])))
    if abs(m[0, 2]) < 0.9999999:
        return np.array([math.atan2(-m[1, 2], m[2, 2]), y, math.atan2(-m[0, 1], m[0, 0])])
    return np.array([math.atan2(m[2, 1], m[1, 1]), y, 0.0])


def wrap_near(a, ref):
    return a + 2 * math.pi * np.round((ref - a) / (2 * math.pi))


def nearest_euler(m, ref) -> np.ndarray:
    """The eulers of `m` closest to `ref`: of its two triples, each angle taken within π of ref's, the nearer.
    Keys are blended angle by angle, so neighbouring keys must not jump between equivalent triples."""
    e = matrix_euler(m)
    other = np.array([e[0] + math.pi, math.pi - e[1], e[2] + math.pi])
    best = [wrap_near(c, ref) for c in (e, other)]
    return min(best, key=lambda c: float(np.sum((c - ref) ** 2)))


def quat(m) -> np.ndarray:
    """The unit quaternion (w, x, y, z) of a rotation matrix."""
    t = np.trace(m)
    if t > 0:
        r = math.sqrt(1 + t) * 2
        q = [0.25 * r, (m[2, 1] - m[1, 2]) / r, (m[0, 2] - m[2, 0]) / r, (m[1, 0] - m[0, 1]) / r]
    else:
        i = int(np.argmax(np.diag(m)))
        j, k = (i + 1) % 3, (i + 2) % 3
        r = math.sqrt(max(1e-12, 1 + m[i, i] - m[j, j] - m[k, k])) * 2
        q = [0.0] * 4
        q[0] = (m[k, j] - m[j, k]) / r
        q[1 + i] = 0.25 * r
        q[1 + j] = (m[j, i] + m[i, j]) / r
        q[1 + k] = (m[k, i] + m[i, k]) / r
    q = np.array(q)
    return q / np.linalg.norm(q)


def quat_matrix(q) -> np.ndarray:
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def halfway(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The rotation halfway between two, the short way round."""
    qa, qb = quat(a), quat(b)
    if np.dot(qa, qb) < 0:
        qb = -qb
    return quat_matrix((qa + qb) / np.linalg.norm(qa + qb))


def angle_between(a: np.ndarray, b: np.ndarray) -> float:
    return math.acos(max(-1.0, min(1.0, (np.trace(a.T @ b) - 1) / 2)))


EULER_DRIFT = math.radians(8)  # how far blending a key's angles may stray from turning the short way
MAX_KEY_GAP = 0.1  # seconds: no longer between keys, so that a blend refitted to another body turns little


def keyed_closely(track: list, offset=np.zeros(3), depth: int = 4) -> list:
    """The player blends two keys angle by angle; near a pole of the angles that can swing the bone the long way
    round (a hanging arm swung behind the hip between two keys where the hand hardly moved). Where the blend at
    halfway strays from the short way by more than EULER_DRIFT, a key goes in there, and both halves are looked at
    again. `offset` is what the track's values are taken from (an upper arm's rest)."""
    out = [track[0]]
    def between(t0, e0, t1, e1, n):
        a, b = euler_matrix(e0 + offset), euler_matrix(e1 + offset)
        mid = halfway(a, b)
        if n == 0 or (t1 - t0 <= MAX_KEY_GAP + 1e-9 and angle_between(mid, euler_matrix((e0 + e1) / 2 + offset)) <= EULER_DRIFT):
            return []
        tm, em = (t0 + t1) / 2, nearest_euler(mid, e0 + offset) - offset
        return between(t0, e0, tm, em, n - 1) + [[round(tm, 4), [round(float(x), 4) for x in em]]] + between(tm, em, t1, e1, n - 1)
    for (t0, e0), (t1, e1) in zip(track, track[1:]):
        out += between(t0, np.array(e0, float), t1, np.array(e1, float), depth) + [[t1, e1]]
    return out


def unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else v * 0


def frame(ex, ey):
    """Rotation whose local x and y go to ex and (ey made perpendicular to ex)."""
    ex = unit(ex)
    ey = unit(ey - np.dot(ey, ex) * ex)
    return np.column_stack([ex, ey, np.cross(ex, ey)])


# --- the sample's hand, for comparing handshapes ---

def sample_bones() -> dict:
    text = (ROOT / "src/sample_body.js").read_text()
    bones = {}
    for m in re.finditer(r'(\w+): \{"parent":(?:null|"(\w+)"),"offset":\[([-0-9.e,]+)\]\}', text):
        bones[m.group(1)] = (m.group(2), np.array([float(x) for x in m.group(3).split(",")]))
    return bones


def hand_points(bones: dict, side: str, eulers: dict) -> dict:
    """Each digit's three joints and its tip, the hand bone at the origin unrotated (T-pose)."""
    rot = {f"{side}Hand": np.eye(3)}
    pos = {f"{side}Hand": np.zeros(3)}
    out = {}
    for digit, chain in DIGITS.items():
        pts = []
        parent = f"{side}Hand"
        for b in chain:
            name = side + b
            pos[name] = pos[parent] + rot[parent] @ bones[name][1]
            rot[name] = rot[parent] @ euler_matrix(eulers.get(name, (0, 0, 0)))
            pts.append(pos[name])
            parent = name
        last = side + chain[-1]
        pts.append(pos[last] + rot[last] @ (bones[last][1] * 0.8))
        out[digit] = np.array(pts)
    return out


def palm_coords(wrist, digits: dict, side: str) -> np.ndarray:
    """All 20 digit points in the palm's own frame, scaled by the wrist-to-middle-knuckle length."""
    d = digits["Middle"][0] - wrist
    across = digits["Index"][0] - digits["Little"][0]
    n = np.cross(across, d) if side == "right" else np.cross(d, across)
    R = frame(d, n)
    scale = np.linalg.norm(d) or 1
    return np.array([(R.T @ (p - wrist)) / scale for digit in DIGITS for p in digits[digit]])


def library(side: str) -> list[tuple[str, np.ndarray, dict]]:
    if not TABLE.exists():
        TABLE.parent.mkdir(parents=True, exist_ok=True)
        TABLE.write_text(subprocess.run(["node", str(ROOT / "scripts/handshape_table.mjs")], capture_output=True, text=True, check=True).stdout)
    table = json.loads(TABLE.read_text())
    bones = sample_bones()
    out = []
    for hid, sides in table.items():
        eul = sides[side]
        pts = hand_points(bones, side, eul)
        out.append((hid, palm_coords(np.zeros(3), pts, side), eul, states(as_mp(pts), library=True)))
    return out


WEIGHTS = np.array([w for digit in DIGITS for w in (THUMB_WEIGHT if digit == "Thumb" else WEIGHT)])


def nearest_shape(points: np.ndarray, side: str, shapes) -> tuple[str, float]:
    """The library handshape nearest a hand's 21 MediaPipe points (body axes), among those whose digits are
    straight and curled where this hand's are (a digit between counts as either) and spread as it is, else
    among those that differ least."""
    digits = {digit: points[list(idx)] for digit, idx in MP_DIGITS.items()}
    mine = palm_coords(points[0], digits, side)
    st = states(points)
    clash = lambda other: sum(1 for a, b in zip(st[1:], other[1:]) if a * b < 0)  # the thumb is too often misread
    fewest = min(clash(sh[3]) for sh in shapes)
    pool = [sh for sh in shapes if clash(sh[3]) == fewest]
    return min(((sh[0], float(np.sum(WEIGHTS * np.sum((mine - sh[1]) ** 2, axis=1)))) for sh in pool), key=lambda x: x[1])


# --- where things are on the sample, and the signer's points mapped there ---

def sample_body() -> tuple[dict, dict]:
    """World positions (metres, T-pose) of the sample's bones, and of its face and body anchors."""
    text = (ROOT / "src/sample_body.js").read_text()
    bones = sample_bones()
    pos = {}

    def at(name):
        if name not in pos:
            parent, off = bones[name]
            pos[name] = off if parent is None else at(parent) + off
        return pos[name]

    for name in bones:
        at(name)
    anchors = {}
    for m in re.finditer(r'\{"name":"([\w:]+)","bone":"(\w+)","kind":"\w+","local":\[([-0-9.e,]+)\]', text):
        anchors[m.group(1)] = pos[m.group(2)] + np.array([float(x) for x in m.group(3).split(",")])
    return pos, anchors


SAMPLE_POS, SAMPLE_ANCHORS = sample_body()
SAMPLE = {
    "nose": SAMPLE_ANCHORS["right:nose"] * [0, 1, 1],
    "mouth": SAMPLE_ANCHORS["right:mouth"] * [0, 1, 1],
    "chin": SAMPLE_ANCHORS["right:chin"] * [0, 1, 1],
    "eyeL": SAMPLE_ANCHORS["left:eye"], "eyeR": SAMPLE_ANCHORS["right:eye"],
    "earL": SAMPLE_ANCHORS["left:ear"], "earR": SAMPLE_ANCHORS["right:ear"],
    "shL": SAMPLE_POS["leftUpperArm"], "shR": SAMPLE_POS["rightUpperArm"],
    "hip": SAMPLE_POS["hips"],
}
FACE_ANCHORS = ("nose", "mouth", "chin", "eyeL", "eyeR", "earL", "earR")
SAMPLE_FACE = float(np.mean([SAMPLE["eyeL"][1], SAMPLE["eyeR"][1]]) - SAMPLE["chin"][1])
SAMPLE_TORSO = float(np.mean([SAMPLE["shL"][1], SAMPLE["shR"][1]]) - SAMPLE["hip"][1])
NEAR_ANCHOR = 0.12  # torso units: how far an anchor's pull reaches before it fades
WRIST_ROOM = 0.05  # metres: the least a wrist stands in front of the sample's body (its own thickness and some)
# The sample's chest is deep for its height (0.155 m in front of the shoulders on a 0.366 m torso, against about
# a quarter of the torso in a person), so a signer's hands, placed by the torso's scale, come too near it: a point
# in front of the body is brought forward by FORWARD, all of it from z FORWARD_FROM[1] on and none behind
# FORWARD_FROM[0] (the face, which sits further back than the chest, hardly moves; a hand at the chin stays there).
FORWARD = 0.08
FORWARD_FROM = (0.10, 0.15)


def trunk_front(room: float) -> tuple[np.ndarray, float, float, float]:
    """The sample's front (scripts/measure_trunk.mjs), each cell the most forward of the cells within `room` of it,
    so that a wrist beside the edge of the chest counts as in front of it: (grid, y0, x0, step), NaN off the body."""
    d = json.loads((ROOT / "data/sample_trunk.json").read_text())
    g = np.array([[np.nan if z is None else z for z in row] for row in d["front"]], dtype=float)
    r = int(math.ceil(room / d["step"]))
    padded = np.pad(g, r, constant_values=np.nan)
    windows = [padded[r + dy : r + dy + g.shape[0], r + dx : r + dx + g.shape[1]] for dy in range(-r, r + 1) for dx in range(-r, r + 1)]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # a window wholly off the body is NaN, as it should be
        near = np.nanmax(np.stack(windows), axis=0)
    return near, d["y0"], d["x0"], d["step"]


FRONT = trunk_front(WRIST_ROOM)


def forward(T: np.ndarray) -> np.ndarray:
    a, b = FORWARD_FROM
    share = min(1.0, max(0.0, (T[2] - a) / (b - a)))
    return np.array([T[0], T[1], T[2] + FORWARD * share])


def out_of_body(T: np.ndarray, room: float = WRIST_ROOM) -> np.ndarray:
    """A wrist that one camera's depth put inside the sample's trunk, neck or head, or nearer its front than `room`,
    brought forward to `room` in front of it (a hand on the chest stays on it, a hand in it comes out)."""
    grid, y0, x0, step = FRONT
    i, j = int(round((T[1] - y0) / step)), int(round((T[0] - x0) / step))
    if not (0 <= i < grid.shape[0] and 0 <= j < grid.shape[1]) or np.isnan(grid[i, j]) or T[2] >= grid[i, j] + room:
        return T
    return np.array([T[0], T[1], grid[i, j] + room])


def signer_anchors(B, F, i) -> dict:
    """The signer's anchors in frame i, in body_points' units (the chin from the face's points, at the mouth's depth)."""
    b = B[i]
    out = {"nose": b[0], "eyeL": b[2], "eyeR": b[5], "mouth": (b[9] + b[10]) / 2, "earL": b[7], "earR": b[8],
           "shL": b[11], "shR": b[12], "hip": (b[23] + b[24]) / 2}
    if not np.isnan(F[i][1][0]):
        out["chin"] = np.array([F[i][1][0], F[i][1][1], out["mouth"][2]])
    return out


def mapped(point, anchors: dict, face_scale: float) -> np.ndarray:
    """A signer's point on the sample: each anchor puts it where it is from that anchor, scaled to the sample's face
    or torso, and the nearer an anchor the more it counts (a fingertip at the nose stays at the nose)."""
    total, acc = 0.0, np.zeros(3)
    for name, a in anchors.items():
        if name not in SAMPLE or np.isnan(a).any():
            continue
        scale = face_scale if name in FACE_ANCHORS else SAMPLE_TORSO
        w = 1.0 / (float(np.sum((point - a) ** 2)) + NEAR_ANCHOR**2)
        acc += w * (SAMPLE[name] + (point - a) * scale)
        total += w
    return acc / total


def two_bone(S, T, P, L1, L2):
    """Elbow and wrist for a shoulder S reaching for T, the elbow toward P."""
    to = T - S
    d = float(np.linalg.norm(to))
    n = unit(to) if d > 1e-9 else np.array([0, -1.0, 0])
    d = min(max(d, abs(L1 - L2) + 1e-3), L1 + L2 - 1e-4)
    T = S + n * d
    m = P - S - np.dot(P - S, n) * n
    m = unit(m) if np.linalg.norm(m) > 1e-6 else unit(np.cross(n, [0, 0, 1.0]))
    cos_a = (L1 * L1 + d * d - L2 * L2) / (2 * L1 * d)
    E = S + n * (L1 * cos_a) + m * (L1 * math.sqrt(max(0.0, 1 - cos_a * cos_a)))
    return E, T


def states(points: np.ndarray, library: bool = False) -> list[int]:
    """Each digit, thumb first: 1 straight, -1 curled, 0 between (points in MediaPipe's 21 order); then the
    fingers' spread, where the index and little fingers are both straight: 1 apart, -1 together. The library
    spreads its fingers less than people do (its "5" is 22° from index to little, a signer's 40° and more)."""
    out = []
    palm = np.linalg.norm(points[9] - points[0]) or 1
    t = np.linalg.norm(points[4] - points[5]) / palm
    out.append(1 if t > 0.75 else -1 if t < 0.45 else 0)
    for idx in list(MP_DIGITS.values())[1:]:
        seg = sum(np.linalg.norm(points[idx[j + 1]] - points[idx[j]]) for j in range(3)) or 1
        r = np.linalg.norm(points[idx[3]] - points[idx[0]]) / seg
        out.append(1 if r > 0.88 else -1 if r < 0.62 else 0)
    spread = 0
    if out[1] == 1 and out[4] == 1:
        a = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(unit(points[8] - points[5]), unit(points[20] - points[17])))))))
        apart, together = (15, 12) if library else (35, 20)
        spread = 1 if a >= apart else -1 if a < together else 0
    return out + [spread]


def as_mp(pts: dict) -> np.ndarray:
    mp = np.zeros((21, 3))
    for digit, idx in MP_DIGITS.items():
        mp[list(idx)] = pts[digit]
    return mp


# --- the signer's body ---

def body_points(d, depth=DEPTH) -> tuple[np.ndarray, np.ndarray]:
    """(frames, 33, 3) pose points: x toward the signer's left, y up, z toward the camera, in torso units,
    the shoulders' middle at the origin; and the face points (extract_pose.FACE) in the same units, without depth."""
    P, W = d["pose"], d["world"]
    S = (P[:, 11, :2] + P[:, 12, :2]) / 2
    H = (P[:, 23, :2] + P[:, 24, :2]) / 2
    torso = np.nanmedian(np.linalg.norm(S - H, axis=1))
    S0 = np.nanmedian(S, axis=0)
    X = (P[:, :, 0] - S0[0]) / torso
    Y = -(P[:, :, 1] - S0[1]) / torso
    Ws = (W[:, 11] + W[:, 12]) / 2
    tw = np.nanmedian(np.linalg.norm(Ws - (W[:, 23] + W[:, 24]) / 2, axis=1))
    Z = -(W[:, :, 2] - Ws[:, None, 2]) / tw * depth
    F = d["face"]
    face = np.stack([(F[:, :, 0] - S0[0]) / torso, -(F[:, :, 1] - S0[1]) / torso, np.full(F.shape[:2], np.nan)], axis=-1)
    return np.stack([X, Y, Z], axis=-1), face


def hand_axes(world_pts) -> np.ndarray:
    """MediaPipe's hand world points in the body's axes (x to the signer's left, y up, z forward)."""
    return world_pts * np.array([1, -1, -1])


def fill(rows: list) -> list:
    """Each missing (None) entry takes the nearest found one's value."""
    found = [i for i, r in enumerate(rows) if r is not None]
    if not found:
        return rows
    return [rows[min(found, key=lambda j: abs(j - i))] for i in range(len(rows))]


def steady(ids: list) -> list:
    """Handshapes without one-frame flickers: a shape seen for one frame between two equal ones is theirs."""
    out = list(ids)
    for i in range(1, len(ids) - 1):
        if ids[i - 1] == ids[i + 1] != ids[i]:
            out[i] = ids[i - 1]
    return out


def solve(front: dict, step: float, shapes: dict, depth=DEPTH) -> dict | None:
    B, F = body_points(front, depth)
    n = len(B)
    if n < 3:
        return None
    rest = {s: np.nanmedian(B[:2, SIDES[s]["wrist"], :2], axis=0) for s in SIDES}
    away = {s: np.nan_to_num(np.linalg.norm(B[:, SIDES[s]["wrist"], :2] - rest[s], axis=1)) for s in SIDES}
    height = np.maximum(away["right"], away["left"])
    moving = height > AWAY
    if not moving.any():
        return None
    a, b = int(np.argmax(moving)), int(n - 1 - np.argmax(moving[::-1]))
    # A frame caught on the way up or down is not part of the sign: the rise from rest and the loop's return draw those.
    for _ in range(2):
        if b > a and height[b] < 0.75 * height[b - 1]:
            b -= 1
    if b > a and height[a] < 0.75 * height[a + 1]:
        a += 1
    span = range(a, b + 1)
    eyes = (B[:, 2, 1] + B[:, 5, 1]) / 2 - F[:, 1, 1]
    signer_face = float(np.nanmedian(eyes)) if np.isfinite(np.nanmedian(eyes)) else 0.26
    face_scale = SAMPLE_FACE / max(signer_face, 0.1)
    bones: dict[str, list] = {}
    shapes_used = {}
    for side, J in SIDES.items():
        if np.max(away[side][a : b + 1]) <= AWAY:
            continue  # this hand rests throughout
        sgn = J["sgn"]
        rest_e = np.array([0, 0, -sgn * REST_ARM])  # rest euler of the upper arm: +z right, -z left
        S = SAMPLE_POS[f"{side}UpperArm"]
        L1 = float(np.linalg.norm(SAMPLE_POS[f"{side}LowerArm"] - S))
        L2 = float(np.linalg.norm(SAMPLE_POS[f"{side}Hand"] - SAMPLE_POS[f"{side}LowerArm"]))
        hands = [hand_axes(front[J["world"]][i]) if not np.isnan(front[J["world"]][i][0, 0]) else None for i in span]
        hands = fill(hands)
        ids = [nearest_shape(h, side, shapes[side])[0] if h is not None else None for h in hands]
        ids = steady(fill(ids))
        prev = {"UpperArm": rest_e.copy(), "LowerArm": np.zeros(3), "Hand": np.zeros(3)}
        p_prev = np.array([0.0, 0.0, 1.0])
        keys = {k: [[0, [0, 0, 0]]] for k in ("UpperArm", "LowerArm", "Hand")}
        # A frame where the body was not found takes the nearest found frame's wrist and elbow (a NaN would
        # stay in every key after it, each angle being taken near the one before).
        targets = []
        for i in span:
            anchors = signer_anchors(B, F, i)
            tp = (mapped(B[i, J["wrist"]], anchors, face_scale), mapped(B[i, J["elbow"]], anchors, face_scale))
            targets.append(tp if all(np.isfinite(v).all() for v in tp) else None)
        targets = fill(targets)
        if targets[0] is None:
            continue
        for k, i in enumerate(span):
            T, P = targets[k]
            E, T = two_bone(S, out_of_body(forward(T)), forward(P), L1, L2)
            u, f = unit(E - S), unit(T - E)
            p = f - np.dot(f, u) * u
            if np.linalg.norm(p) < 0.2:  # arm nearly straight: keep the last bend's side
                p = p_prev - np.dot(p_prev, u) * u
            p = unit(p)
            p_prev = p
            R_ua = frame(sgn * u, np.cross(p, sgn * u))
            h = hands[k]
            if h is not None:
                d = unit(h[9] - h[0])
                across = h[5] - h[17]
                normal = unit(np.cross(across, d) if side == "right" else np.cross(d, across))
            else:
                d, normal = f, -np.cross(p, f) * sgn
            R_fa = frame(sgn * f, -normal)
            R_h = frame(sgn * d, -normal)
            t = round(RISE + (i - a) * step, 3)
            for name, local in (("UpperArm", R_ua), ("LowerArm", R_ua.T @ R_fa), ("Hand", R_fa.T @ R_h)):
                e = nearest_euler(local, prev[name])
                prev[name] = e
                value = e - rest_e if name == "UpperArm" else e
                keys[name].append([t, [round(float(x), 4) for x in value]])
        for name, track in keys.items():
            bones[side + name] = keyed_closely(track[1:], rest_e if name == "UpperArm" else np.zeros(3))
            bones[side + name].insert(0, track[0])  # the first key, at rest, is the player's rise to blend from
        eulers = {sh[0]: sh[2] for sh in shapes[side]}
        shapes_used[side] = ids
        if ids[0] is None:  # the hand was never found: its fingers stay at rest (and the take fails ingest's check)
            continue
        for bone in eulers[ids[0]]:
            bones[bone] = [[0, [0, 0, 0]]] + [[round(RISE + k * step, 3), [round(float(x), 4) for x in eulers[hid][bone]]] for k, hid in enumerate(ids)]
    return {"bones": bones, "duration": round(RISE + (b - a) * step, 3), "handshapes": shapes_used, "frames": [a, b]}


def clip(sign_id: str, language: str, solved: dict) -> dict:
    return {"schema": "marionet.clip/v0", "signDescId": sign_id, "language": language, "source": "retargeted",
            "vrmHumanoid": "vrm1", "duration": solved["duration"], "bones": solved["bones"], "expressions": {}}


def self_test() -> None:
    # Eulers round-trip, and the nearer of two equivalent triples is taken.
    for e in ([0.3, -0.4, 1.2], [2.0, 0.1, -2.5], [-0.2, 1.4, 0.3]):
        m = euler_matrix(e)
        assert np.allclose(euler_matrix(matrix_euler(m)), m, atol=1e-9)
        assert np.allclose(nearest_euler(m, np.array(e)), e, atol=1e-9)
    # The rest pose solves to the rest pose: a right arm hanging at REST_ARM, bent nowhere.
    down = np.array([-math.cos(REST_ARM), -math.sin(REST_ARM), 0])
    R = frame(-1 * down, np.cross([0, 0, 1], -1 * down))
    assert np.allclose(nearest_euler(R, np.array([0, 0, REST_ARM])), [0, 0, REST_ARM], atol=1e-9)
    # A right forearm bent 90° forward is a +y turn of the lower arm (as baked clips bend it).
    u, f = np.array([-1.0, 0, 0]), np.array([0, 0, 1.0])
    R_ua = frame(-u, np.cross(f, -u))
    R_fa = frame(-f, [0, 1.0, 0])
    assert np.allclose(nearest_euler(R_ua.T @ R_fa, np.zeros(3)), [0, math.pi / 2, 0], atol=1e-9)
    # Every library handshape, posed on the sample, is nearest itself (the comparison sees what it must).
    for side in ("right", "left"):
        shapes = library(side)
        bones = sample_bones()
        for hid, ref, eul, _ in shapes:
            mp = as_mp(hand_points(bones, side, eul))
            got, _ = nearest_shape(mp, side, shapes)
            assert got == hid or np.allclose({sh[0]: sh[1] for sh in shapes}[got], ref, atol=1e-6), (side, hid, got)
    print("solve_video self-test: ok")


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["self-test"]:
        self_test()
        return 0
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("front")
    p.add_argument("--id", required=True)
    p.add_argument("--language", default=None)
    p.add_argument("--step", type=float, default=0.2, help="seconds between the frames tracked")
    p.add_argument("-o", "--output", required=True)
    args = p.parse_args(argv)
    shapes = {s: library(s) for s in SIDES}
    solved = solve(dict(np.load(args.front)), args.step, shapes)
    if not solved:
        print("no signing found", file=sys.stderr)
        return 1
    Path(args.output).write_text(json.dumps(clip(args.id, args.language or args.id.split("/")[0], solved), ensure_ascii=False))
    print(json.dumps({"frames": solved["frames"], "handshapes": solved["handshapes"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
