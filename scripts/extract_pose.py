#!/usr/bin/env python3
"""Isolated-sign videos on disk → per-frame landmarks (MediaPipe Holistic, Tasks API), cached as .npz.

  .venv-pose/bin/python scripts/extract_pose.py VIDEO... --out DIR [--fps 25] [--crop 0.2,0.8]
  .venv-pose/bin/python scripts/extract_pose.py STILLS_DIR... --out DIR --fps 5 [--upscale 3]

Each video gives DIR/{stem}.npz with, per kept frame (`t`, seconds):
  pose   (T, 33, 3)  image landmarks: x, y in pixels of the full frame, z MediaPipe's relative depth
  vis    (T, 33)     pose visibility
  world  (T, 33, 3)  pose world landmarks (metres, hip-centred)
  lhand, rhand (T, 21, 3)  the signer's left and right hand, image landmarks in pixels (NaN when not found)
  lworld, rworld (T, 21, 3) hand world landmarks (metres, about the hand's centre)
  face   (T, len(FACE), 3) a few face points (FACE names them), pixels
The video is read once; frames are cropped to the signer's column before tracking (the hands are
found from the body, so the crop keeps them at full resolution). Never fetches anything.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "data/runs/models/holistic_landmarker.task"

# Face mesh indices: nose tip, chin, forehead, left/right cheek, mouth corners, upper/lower lip, eyes' outer corners.
FACE = {"nose": 1, "chin": 152, "forehead": 10, "cheekL": 454, "cheekR": 234, "mouthL": 291, "mouthR": 61,
        "lipU": 13, "lipD": 14, "eyeL": 263, "eyeR": 33, "earL": 356, "earR": 127}


def landmarks(lms, w, h, x0, n):
    out = np.full((n, 3), np.nan, dtype=np.float32)
    if lms:
        for i, p in enumerate(lms[:n]):
            out[i] = (x0 + p.x * w, p.y * h, p.z * w)
    return out


def world(lms, n):
    out = np.full((n, 3), np.nan, dtype=np.float32)
    if lms:
        for i, p in enumerate(lms[:n]):
            out[i] = (p.x, p.y, p.z)
    return out


def frames_of(source: Path, fps: float, crop: tuple[float, float], upscale: int):
    """(seconds, RGB image, x offset of the crop, scale) for the frames to track: a video's, one in
    `src_fps / fps`; or a folder of stills taken every `1 / fps` seconds (NationalCSL-DP's), each
    enlarged `upscale` times so that MediaPipe finds small hands."""
    import cv2

    if source.is_dir():
        for i, f in enumerate(sorted(source.glob("*.jpg"))):
            img = cv2.imread(str(f))
            if upscale > 1:
                img = cv2.resize(img, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)
            yield i / fps, cv2.cvtColor(img, cv2.COLOR_BGR2RGB), 0, upscale
        return
    cap = cv2.VideoCapture(str(source))
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 50
    step = max(1, round(src_fps / fps))
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    x0, x1 = int(W * crop[0]), int(W * crop[1])
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if i % step == 0:
            yield i / src_fps, cv2.cvtColor(frame[:, x0:x1], cv2.COLOR_BGR2RGB), x0, 1
        i += 1
    cap.release()


def extract(source: Path, fps: float, crop: tuple[float, float], landmarker_factory, upscale: int = 3) -> dict:
    import mediapipe as mp

    rows = {k: [] for k in ("t", "pose", "vis", "world", "lhand", "rhand", "lworld", "rworld", "face")}
    size, k = None, 1
    with landmarker_factory() as lm:
        for t, img, x0, k in frames_of(source, fps, crop, upscale):
            h, w = img.shape[:2]
            size = size or (w + x0, h)
            ms = int(round(t * 1000))
            r = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(img)), ms)
            rows["t"].append(t)
            rows["pose"].append(landmarks(r.pose_landmarks, w, h, x0, 33))
            rows["vis"].append(np.array([getattr(p, "visibility", 0) or 0 for p in r.pose_landmarks] or [0] * 33, dtype=np.float32))
            rows["world"].append(world(r.pose_world_landmarks, 33))
            rows["lhand"].append(landmarks(r.left_hand_landmarks, w, h, x0, 21))
            rows["rhand"].append(landmarks(r.right_hand_landmarks, w, h, x0, 21))
            rows["lworld"].append(world(r.left_hand_world_landmarks, 21))
            rows["rworld"].append(world(r.right_hand_world_landmarks, 21))
            face = landmarks(r.face_landmarks, w, h, x0, 478)
            rows["face"].append(face[list(FACE.values())])
    out = {k: np.array(v, dtype=np.float32) for k, v in rows.items()}
    for key in ("pose", "lhand", "rhand", "face"):  # back to the source's pixels
        if out[key].size:
            out[key] /= k
    out["size"] = np.array(size or (0, 0), dtype=np.int32) // k
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("videos", nargs="*", help="videos, or folders of stills (one sign each)")
    p.add_argument("--out", required=True)
    p.add_argument("--fps", type=float, default=25)
    p.add_argument("--crop", default="0.2,0.8", help="the column of the frame the signer stands in, as fractions of its width")
    p.add_argument("--upscale", type=int, default=3, help="enlarge stills this many times before tracking")
    p.add_argument("--list", help="a file of videos or still folders, one a line, instead of arguments")
    args = p.parse_args(argv)
    from mediapipe.tasks.python import BaseOptions, vision

    def factory():
        return vision.HolisticLandmarker.create_from_options(vision.HolisticLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODEL)), running_mode=vision.RunningMode.VIDEO,
            min_pose_detection_confidence=0.5, min_hand_landmarks_confidence=0.5))

    crop = tuple(float(x) for x in args.crop.split(","))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sources = list(args.videos) + (Path(args.list).read_text().split() if args.list else [])
    for v in sources:
        v = Path(v)
        dest = out / f"{v.stem if v.is_file() else v.name}.npz"
        if dest.exists():
            continue
        data = extract(v, args.fps, crop, factory, args.upscale)
        np.savez_compressed(dest, **data)
        found = lambda a: float(np.mean(~np.isnan(a[:, 0, 0]))) if len(a) else 0.0
        print(f"{v}: {len(data['t'])} frames, right hand {found(data['rhand']):.0%}, left hand {found(data['lhand']):.0%}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
