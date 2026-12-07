#!/usr/bin/env python3
"""
A sampled audit of the drawn signs: agents look at each sign's video beside the source it was read
from and say whether it is the sign, and how to correct it where it is not. A correction is kept
only where the sign, drawn again from it, is then judged right.

The checks of the player (check_arms, check_joints, check_contact) measure arms in the body, joints
past their range and hands short of where they aim; none asks whether a video is the sign. On
2026-12-06, of 30 ASL signs converted from SignWriting and drawn at random, about 6 looked right and
8 were plainly wrong (MAXIMUM, OPPRESS, ENIGMA...), read by eye; this makes that reading a measure.

  python3 scripts/audit_signs.py draw --language ase --n 100 --seed 1 --run ase-1 [--controls 10] [--batch 12]
      n published signs at random (dist/signs/{iso}/manifest.json, those with a video), an image each:
      six frames of its video, left to right, and its source (SignWriting, drawn as fsw_signdesc.py
      png draws it; none for a sign described by hand or measured from video). Among them, controls
      the agents are not told of: a sign shown with another sign's frames, which must be judged
      wrong. data/runs/audit/{run}/: img/, batch-{k}.json (what an agent reads), key.json.
  python3 scripts/audit_signs.py instructions
      what an agent is told: one Read of its batch, one of each image, one Write of its verdicts.
  python3 scripts/audit_signs.py gather --run ase-1
      the verdicts: counted only where the agents called the controls wrong (nine in ten); a line in
      data/audit/{iso}.jsonl (in git: the run, the rates by source, the controls), the run's
      verdicts.jsonl, and corrections.jsonl (corrected SignDescs that validate and compile).
  python3 scripts/audit_signs.py stage --run ase-1
      the corrections into data/signs/{iso}/audit-staging.json (a deferred pack listed first, so
      bake_clips --ids and render_videos take them), fitted, baked and drawn into the run, and the
      recheck batches drawn from those videos (data/runs/audit/{run}/recheck/), for agents again.
  python3 scripts/audit_signs.py accept --run ase-1
      the corrections judged right when drawn again into data/signs/{iso}/corrected.json, listed
      before the language's other packs, reviewed by "classifier"; staging emptied.
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

RUNS = ROOT / "data" / "runs" / "audit"
RECORD = ROOT / "data" / "audit"
FRAMES = 6
TILE = 300
TALL = 352
VERDICTS = ("right", "partly", "wrong", "unsure")
FAULTS = ("handshape", "place", "palm", "movement", "hands", "contact", "meaning")
CONTROLS_RIGHT = 0.9


def load(path: Path):
    return json.loads(Path(path).read_text())


def packs():
    return load(ROOT / "data" / "signs" / "index.json")["packs"]


def pack_signs(data) -> list:
    """As src/lexicon.js packSigns: a pack's signs, or a pack that is one SignDesc."""
    if isinstance(data, dict) and isinstance(data.get("signs"), list):
        return data["signs"]
    if isinstance(data, dict) and data.get("schema") == "marionet.signdesc/v0":
        return [data]
    return []


def descriptions(iso: str) -> dict:
    """Each sign's SignDesc as the bake takes it: the first pack that lists it."""
    found = {}
    for pack in packs():
        if pack["language"] != iso:
            continue
        for desc in pack_signs(load(ROOT / pack["path"])):
            found.setdefault(desc["id"], desc)
    return found


def source_of(slug: str) -> str:
    for prefix, name in (("signpuddle-", "SignWriting"), ("signbank-", "Global Signbank"), ("hamnosys-", "HamNoSys"),
                         ("video-", "video of a signer")):
        if slug.startswith(prefix):
            return name
    return "described by hand"


def compact(desc: dict) -> dict:
    """What an agent needs of a SignDesc, and what a correction replaces."""
    keep = {k: desc[k] for k in ("handed", "dominant", "nondominant") if k in desc}
    return json.loads(json.dumps(keep))


def strip(video: Path, out: Path, source_png: Path | None) -> None:
    """Six frames of the video side by side, and the source at the right."""
    from PIL import Image, ImageDraw

    duration = float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)], text=True))
    tmp = out.with_suffix(".frames.png")
    # the whole signer, head to hips (a hand held low is at the frame's foot), less the sides;
    # three frames a row, two rows, large enough to see a handshape (at 210 pixels in one row of six
    # the agents said they could not)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf",
                    f"fps={FRAMES / duration:.4f},crop=460:540:40:0,scale={TILE}:{TALL},tile=3x2",
                    "-frames:v", "1", str(tmp)], check=True)
    frames = Image.open(tmp).convert("RGB")
    width = frames.width + (TILE + 10 if source_png else 0)
    sheet = Image.new("RGB", (width, frames.height), "white")
    sheet.paste(frames, (0, 0))
    draw = ImageDraw.Draw(sheet)
    for k in range(FRAMES):
        draw.rectangle((k % 3 * TILE, k // 3 * TALL, k % 3 * TILE + 62, k // 3 * TALL + 14), fill="white")
        draw.text((k % 3 * TILE + 3, k // 3 * TALL + 2), f"frame {k + 1}", fill="black")
    if source_png:
        src = Image.open(source_png).convert("RGB")
        src.thumbnail((TILE, TILE))
        sheet.paste(src, (frames.width + 10, 20))
        draw.text((frames.width + 14, 4), "source", fill="black")
    sheet.save(out)
    tmp.unlink()


def draw_run(args) -> None:
    from fsw_signdesc import fsw_png

    iso = args.language
    run = RUNS / args.run
    (run / "img").mkdir(parents=True, exist_ok=True)
    dist = ROOT / "dist" / "signs" / iso
    manifest = load(dist / "manifest.json")["signs"]
    descs = descriptions(iso)
    rng = random.Random(args.seed)
    if args.ids:
        wanted = set(args.ids.split(","))
        chosen = [s for s in manifest if s["id"] in wanted]
    else:
        chosen = rng.sample(manifest, min(args.n, len(manifest)))
    # Most signs are drawn for the 3D player only (render_videos.mjs --videos 500): those are drawn
    # here, from the clips the bake wrote for each pack, on the signers render_videos deals them.
    videos = run / "videos"
    # --fresh: every sign drawn again into the run (after its description or the player changed), on
    # the signer the published manifest gives it, so that a run can be judged against an earlier one
    unfilmed = chosen if args.fresh else [s for s in chosen if not (dist / f"{s['slug']}.mp4").exists()]
    if args.fresh:
        (videos / iso).mkdir(parents=True, exist_ok=True)
        (videos / iso / "manifest.json").write_text((dist / "manifest.json").read_text())
    clips_of = {p["path"]: p.get("clips", "clips") for p in packs() if p["language"] == iso}
    by_clips: dict = {}
    for s in unfilmed:
        pack = next((p for p in packs() if p["language"] == iso and any(d["id"] == s["id"] for d in pack_signs(load(ROOT / p["path"])))), None)
        by_clips.setdefault(clips_of.get(pack["path"], "clips") if pack else "clips", []).append(s["id"])
    for clips, ids in by_clips.items():
        subprocess.run(["node", "scripts/render_videos.mjs", "--ids", ",".join(ids), "--language", iso, "--clips", clips,
                        "--out", str(videos.relative_to(ROOT))], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)

    def video_of(sign):
        for folder in ((videos / iso, dist) if args.fresh else (dist, videos / iso)):
            if (folder / f"{sign['slug']}.mp4").exists():
                return folder / f"{sign['slug']}.mp4"
        return None

    chosen = [s for s in chosen if video_of(s)]
    filmed = chosen
    controls = rng.sample(range(len(chosen)), min(args.controls, len(chosen))) if args.controls else []
    items, key = [], {}
    for i, sign in enumerate(chosen):
        desc = descs.get(sign["id"])
        if not desc:
            continue
        shown = sign
        if i in controls:
            # another sign's frames under this sign's name and description
            others = [s for s in filmed if s["gloss"] != sign["gloss"]]
            shown = rng.choice(others)
            key[str(len(items) + 1)] = {"id": sign["id"], "control": "swapped", "shown": shown["id"]}
        else:
            key[str(len(items) + 1)] = {"id": sign["id"]}
        source = source_of(sign["slug"])
        fsw = (desc.get("source") or {}).get("fsw")
        src_png = None
        if fsw:
            src_png = run / "img" / f"{sign['slug']}.source.png"
            fsw_png(fsw, src_png)
        n = len(items) + 1
        image = run / "img" / f"{n:03d}.png"
        strip(video_of(shown), image, src_png)
        items.append({
            "n": n,
            "gloss": sign["gloss"],
            "meanings": [m.get("text") for m in desc.get("meanings", [])][:4] or desc.get("spoken", [])[:4],
            "source": source,
            "image": str(image),
            "description": compact(desc),
        })
    write_batches(run, iso, items, args.batch)
    (run / "key.json").write_text(json.dumps({"language": iso, "seed": args.seed, "items": key}, indent=1))
    print(f"{len(items)} signs ({len(controls)} controls) in {(len(items) + args.batch - 1) // args.batch} batches → {run}")


def write_batches(folder: Path, iso: str, items: list, size: int) -> None:
    """What an agent judges from (batch-k.json: no description, which it would only check the video
    against) and, apart, the descriptions it corrects once it has judged (descriptions-k.json)."""
    for k in range(0, len(items), size):
        part = items[k:k + size]
        name = f"{k // size + 1:02d}"
        (folder / f"batch-{name}.json").write_text(json.dumps(
            {"language": iso, "items": [{f: v for f, v in item.items() if f != "description"} for item in part]},
            ensure_ascii=False, indent=1))
        (folder / f"descriptions-{name}.json").write_text(json.dumps(
            {"language": iso, "items": [{"n": item["n"], "gloss": item["gloss"], "description": item["description"]} for item in part]},
            ensure_ascii=False, indent=1))


def vocabulary() -> dict:
    out = subprocess.check_output(["node", "--input-type=module", "-e", """
import * as ir from './src/ir.js';
import { HANDSHAPES } from './src/library.js';
console.log(JSON.stringify({ handshapes: Object.keys(HANDSHAPES), locations: ir.LOCATIONS, handed: ir.HANDED,
  directions: ir.DIRECTIONS, movements: ir.MOVEMENT_TYPES, sites: ir.SITES }));
"""], cwd=ROOT, text=True)
    return json.loads(out)


INSTRUCTIONS = """You audit computer-animated signs of {language_name}. Each sign was drawn by a program
from a description (handshape, place, palm and finger direction, movement), most of them converted
by another program from the dictionary's SignWriting, and many are wrong. Your job is to say whether
each video is the sign its name says, as a signer of {language_name} makes it, and then how to
correct the description where it is not. Some videos are not of the sign named at all: say so.

STEP 1, JUDGE. Read your batch file (one Read). It lists items: n, gloss (the sign's name),
meanings (English), source (where the drawing came from), image (a path). Read each image (one Read
each). An image is six frames of the video, frames 1 to 3 in the top row and 4 to 6 below, the
signer facing you: the signer's RIGHT hand is on YOUR LEFT. Where the source is SignWriting, the
dictionary's own writing of the sign is at the right of the image.

Judge the video against the sign itself: how {language_name} makes the sign named by the gloss and
meanings, from your own knowledge, and from the SignWriting where there is one. Do not judge it by
whether it looks like a plausible sign: a video can be a clean, real-looking sign and still be
another sign than the one named.

Reading SignWriting: it is written from the signer's point of view, as if you were the signer
looking at your own hands. A hand symbol: a square is a fist, lines out of it the fingers extended;
WHITE means the palm faces the signer, BLACK the back of the hand, half white and half black the side
of the hand. A line drawn from the hand symbol shows the fingers' direction. Arrows are movements (a
filled arrowhead the right hand, an open one the left hand); an asterisk * is a touch, a # a grasp; a
circle is the head, and the hands' position against it is where the sign is made.

Verdicts:
- "right": a signer would recognise this as the sign: handshape, place, palm direction, movement and
  number of hands as the sign has them (small differences of angle or size do not matter);
- "partly": recognisable as the sign, but one of those is wrong;
- "wrong": not the sign: two or more are wrong, or the frames show another sign;
- "unsure": you cannot tell, because you do not know the sign and cannot read its source, or it is
  fingerspelled and six frames do not show its letters. Do not use it for a sign you know.
List the faults among: {faults}.

Write your verdicts with one Write, to the verdicts path your prompt gives, one JSON object a line,
one for every item, in order:
{{"n": 1, "verdict": "wrong", "faults": ["handshape", "movement"], "why": "one sentence: what the video
does and what the sign does"}}

STEP 2, CORRECT. Only after the verdicts are written, Read the descriptions file your prompt gives
(one Read): each item's current description (handed, dominant, nondominant). For each item you judged
"partly" or "wrong" and whose making you know, write the corrected description: the whole of handed,
dominant and, for two hands, nondominant, starting from the current one and changing what is wrong.
Use only these values:
- handed: {handed}
- handshape: {handshapes}
- location: {locations}  (weak-hand: on the other hand; forearm, upper-arm, elbow: on the other
  arm; for two hands acting together give both the same location; the nondominant of a sign made on
  it is {{"location": "base-hand", "role": "base"}} with its handshape, palm and fingers)
- palm, fingers: where they face or point, from the signer: {directions}; "contra" is across the body
  toward the other side, "ipsi" toward the hand's own side, "out" away from the body
- site (what touches, where it touches): {sites}
- movement: a list of steps, each {{"type": one of {movements}, ...}}: linear and arc take
  "direction" (one to three of the directions joined by "+", e.g. "out+down"); tap, nod and twist
  take "reps"; change takes "handshape" (the shape it changes to), or "palm" and "fingers" (where
  they turn to), and "reps"; move takes "to" (a location) and may change "handshape", "palm" and
  "fingers" on the way; a linear or arc path that ends touching the location takes "contact": "end".
  Any step may take "reps". An empty list holds the hand still.
Write the corrections with one Write, to the corrections path your prompt gives, one JSON object a
line, only for the items you correct:
{{"n": 3, "correct": {{"handed": "2h-asymmetric", "dominant": {{...}}, "nondominant": {{...}}}}}}
Write an empty file if you correct none. Do not read or write any other file.
"""


def instructions(language_name: str = "the sign language") -> str:
    v = vocabulary()
    return INSTRUCTIONS.format(language_name=language_name, faults=", ".join(FAULTS), handed=", ".join(v["handed"]),
                               handshapes=", ".join(v["handshapes"]), locations=", ".join(v["locations"]),
                               directions=", ".join(v["directions"]), sites=", ".join(v["sites"]),
                               movements=", ".join(v["movements"]))


def check_descs(descs: list[dict]) -> list[list[str]]:
    """validateSignDesc and isCompilable of each, by the IR itself."""
    out = subprocess.run(["node", "--input-type=module", "-e", """
import { validateSignDesc, isCompilable } from './src/ir.js';
let text = ''; for await (const c of process.stdin) text += c;
console.log(JSON.stringify(JSON.parse(text).map((d) => {
  const errors = validateSignDesc(d);
  if (!errors.length && !isCompilable(d)) errors.push('does not compile');
  return errors;
})));
"""], cwd=ROOT, input=json.dumps(descs), text=True, capture_output=True, check=True)
    return json.loads(out.stdout)


def read_lines(path: Path) -> list:
    rows = []
    for line in path.read_text().splitlines() if path.exists() else []:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def read_verdicts(folder: Path) -> dict:
    """Each item's verdict, with its correction (corrections-k.jsonl) where one was written."""
    found = {}
    for path in sorted(folder.glob("corrections-*.jsonl")):
        for row in read_lines(path):
            if isinstance(row, dict) and isinstance(row.get("correct"), dict):
                found.setdefault(str(row.get("n")), {})["correct"] = row["correct"]
    verdicts = {}
    for path in sorted(folder.glob("verdicts-*.jsonl")):
        batch = load(folder / path.name.replace("verdicts-", "batch-").replace(".jsonl", ".json"))
        numbers = [item["n"] for item in batch["items"]]
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("n") in numbers and row.get("verdict") in VERDICTS:
                verdicts[str(row["n"])] = {**row, **found.get(str(row["n"]), {})}
    return verdicts


def gather(args) -> None:
    run = RUNS / args.run
    key = load(run / "key.json")
    iso = key["language"]
    verdicts = read_verdicts(run)
    descs = descriptions(iso)
    controls = [(n, k) for n, k in key["items"].items() if k.get("control")]
    called = sum(1 for n, _ in controls if verdicts.get(n, {}).get("verdict") == "wrong")
    # A control is another sign's video: called right (or partly) the judges cannot see, and the run
    # is not counted; "unsure" is a sign they say they do not know, and is not held against them.
    judged = [n for n, _ in controls if verdicts.get(n, {}).get("verdict") not in (None, "unsure")]
    missed = [n for n in judged if verdicts[n]["verdict"] != "wrong"]
    trusted = not controls or (len(judged) >= len(controls) / 2 and len(missed) <= (1 - CONTROLS_RIGHT) * len(judged))
    counts: dict = {}
    rows, candidates = [], []
    for n, k in key["items"].items():
        if k.get("control"):
            continue
        v = verdicts.get(n)
        slug_source = source_of(k["id"].split("/")[1] + "-")
        if not v:
            continue
        counts.setdefault(slug_source, {name: 0 for name in VERDICTS})[v["verdict"]] += 1
        rows.append({"id": k["id"], **{f: v.get(f) for f in ("verdict", "faults", "why")}})
        if v["verdict"] in ("partly", "wrong") and isinstance(v.get("correct"), dict):
            desc = descs[k["id"]]
            fixed = {**{f: desc[f] for f in desc if f not in ("handed", "dominant", "nondominant")}, **v["correct"]}
            if fixed.get("handed") == "1h":
                fixed.pop("nondominant", None)
            # the same description again: the fault is in how it is drawn, not in what it says
            if compact(fixed) != compact(desc):
                candidates.append(fixed)
    errors = check_descs(candidates) if candidates else []
    corrections = [d for d, e in zip(candidates, errors) if not e]
    with open(run / "verdicts.jsonl", "w") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    with open(run / "corrections.jsonl", "w") as f:
        for desc in corrections:
            f.write(json.dumps(desc, ensure_ascii=False) + "\n")
    summary = {
        "run": args.run, "date": date.today().isoformat(), "language": iso, "seed": key.get("seed"),
        "judged": len(rows), "by_source": counts,
        "controls": {"count": len(controls), "called_wrong": called, "judged": len(judged), "missed": len(missed)}, "trusted": trusted,
        "corrections": {"proposed": len(candidates), "valid": len(corrections)},
    }
    if args.record:
        RECORD.mkdir(parents=True, exist_ok=True)
        with open(RECORD / f"{iso}.jsonl", "a") as f:
            f.write(json.dumps(summary, ensure_ascii=False) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    for desc, e in zip(candidates, errors):
        if e:
            print("  invalid correction", desc["id"], e[:3])


def staging_pack(iso: str) -> Path:
    return ROOT / "data" / "signs" / iso / "audit-staging.json"


def list_pack(path: Path, iso: str, *, defer: bool, before_language: bool, clips: str | None) -> None:
    index_path = ROOT / "data" / "signs" / "index.json"
    index = load(index_path)
    rel = "./" + str(path.relative_to(ROOT))
    index["packs"] = [p for p in index["packs"] if p["path"] != rel]
    entry = {"language": iso, "path": rel, "kind": "audit", **({"defer": True} if defer else {}),
             **({"clips": clips} if clips else {})}
    at = next((i for i, p in enumerate(index["packs"]) if p["language"] == iso), len(index["packs"])) if before_language else len(index["packs"])
    index["packs"].insert(at, entry)
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n")


def stage(args) -> None:
    run = RUNS / args.run
    key = load(run / "key.json")
    iso = key["language"]
    corrections = [json.loads(l) for l in (run / "corrections.jsonl").read_text().splitlines() if l.strip()]
    if not corrections:
        print("no corrections")
        return
    for desc in corrections:
        desc["review"] = {"status": "draft", "reviewer_kind": "classifier", "date": date.today().isoformat(),
                          "reviewer": f"scripts/audit_signs.py run {args.run}: corrected, not yet judged again"}
    path = staging_pack(iso)
    path.write_text(json.dumps({"signs": corrections}, ensure_ascii=False, indent=1) + "\n")
    list_pack(path, iso, defer=True, before_language=True, clips=None)
    ids = ",".join(d["id"] for d in corrections)
    clips = run / "clips"
    subprocess.run(["node", "scripts/fit_arm.mjs", "jobs", "--ids", ids], cwd=ROOT, check=True)
    subprocess.run(["node", "scripts/bake_clips.mjs", "--ids", ids, "--out", str(clips.relative_to(ROOT))], cwd=ROOT, check=True)
    subprocess.run(["node", "scripts/render_videos.mjs", "--ids", ids, "--language", iso, "--clips", str(clips.relative_to(ROOT)),
                    "--out", str((run / "videos").relative_to(ROOT))], cwd=ROOT, check=True)
    # the recheck: the corrected videos, under the same numbers' signs, no controls
    recheck = run / "recheck"
    (recheck / "img").mkdir(parents=True, exist_ok=True)
    from fsw_signdesc import fsw_png
    manifest = {s["id"]: s for s in load(run / "videos" / iso / "manifest.json")["signs"]}
    items, rkey = [], {}
    for desc in corrections:
        sign = manifest.get(desc["id"])
        if not sign:
            continue
        n = len(items) + 1
        fsw = (desc.get("source") or {}).get("fsw")
        src_png = None
        if fsw:
            src_png = recheck / "img" / f"{sign['slug']}.source.png"
            fsw_png(fsw, src_png)
        image = recheck / "img" / f"{n:03d}.png"
        strip(run / "videos" / iso / f"{sign['slug']}.mp4", image, src_png)
        items.append({"n": n, "gloss": desc["gloss"], "meanings": [m.get("text") for m in desc.get("meanings", [])][:4],
                      "source": source_of(sign["slug"]), "image": str(image), "description": compact(desc)})
        rkey[str(n)] = {"id": desc["id"]}
    write_batches(recheck, iso, items, args.batch)
    (recheck / "key.json").write_text(json.dumps({"language": iso, "items": rkey}, indent=1))
    print(f"{len(items)} corrected signs drawn; recheck batches in {recheck}")


def accept(args) -> None:
    run = RUNS / args.run
    recheck = run / "recheck"
    key = load(recheck / "key.json")
    iso = key["language"]
    verdicts = read_verdicts(recheck)
    staged = {d["id"]: d for d in load(staging_pack(iso))["signs"]}
    rejected = {i for i in args.reject.split(",") if i}
    right = [k["id"] for n, k in key["items"].items() if verdicts.get(n, {}).get("verdict") == "right"]
    if rejected - set(right):
        raise SystemExit(f"--reject names signs not judged right: {sorted(rejected - set(right))}")
    # one judge's "right" is not enough: two runs of judges on the same signs disagree (2026-12-06), so the
    # signs judged right are looked at by eye as well, and the ones that are not the sign stay out
    kept = [staged[i] for i in right if i not in rejected]
    if rejected:
        (recheck / "rejected.json").write_text(json.dumps({"ids": sorted(rejected), "why": args.why}, ensure_ascii=False, indent=1) + "\n")
    corrected_path = ROOT / "data" / "signs" / iso / "corrected.json"
    current = {d["id"]: d for d in (load(corrected_path)["signs"] if corrected_path.exists() else [])}
    for desc in kept:
        desc["review"] = {"status": "approved", "reviewer_kind": "classifier", "date": date.today().isoformat(),
                          "reviewer": f"scripts/audit_signs.py run {args.run}: judged wrong against its source, corrected, "
                                      "and judged right when drawn again, by AI agents, its frames then looked at again by another; "
                                      "not checked by a signer"}
        current[desc["id"]] = desc
    if current:
        corrected_path.write_text(json.dumps({"signs": list(current.values())}, ensure_ascii=False, indent=1) + "\n")
        clips = next((p.get("clips") for p in packs() if p["language"] == iso and p.get("clips")), None)
        list_pack(corrected_path, iso, defer=False, before_language=True, clips=clips)
    staging_pack(iso).write_text(json.dumps({"signs": []}) + "\n")
    print(f"{len(kept)} of {len(key['items'])} corrections judged right when drawn again"
          f"{f' ({len(rejected)} more turned down by eye)' if rejected else ''} → {corrected_path}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    d = sub.add_parser("draw")
    d.add_argument("--language", required=True)
    d.add_argument("--n", type=int, default=100)
    d.add_argument("--seed", type=int, default=1)
    d.add_argument("--run", required=True)
    d.add_argument("--controls", type=int, default=10)
    d.add_argument("--batch", type=int, default=12)
    d.add_argument("--ids")
    d.add_argument("--fresh", action="store_true")
    i = sub.add_parser("instructions")
    i.add_argument("--language-name", default="the sign language")
    g = sub.add_parser("gather")
    g.add_argument("--run", required=True)
    g.add_argument("--record", action="store_true", help="add the run's line to data/audit/{iso}.jsonl")
    s = sub.add_parser("stage")
    s.add_argument("--run", required=True)
    s.add_argument("--batch", type=int, default=12)
    a = sub.add_parser("accept")
    a.add_argument("--run", required=True)
    a.add_argument("--reject", default="", help="ids judged right that a reading by eye turned down, comma-separated")
    a.add_argument("--why", default="", help="what the reading by eye found, recorded in the run")
    args = ap.parse_args()
    if args.command == "draw":
        draw_run(args)
    elif args.command == "instructions":
        print(instructions(args.language_name))
    elif args.command == "gather":
        gather(args)
    elif args.command == "stage":
        stage(args)
    elif args.command == "accept":
        accept(args)


if __name__ == "__main__":
    main()
