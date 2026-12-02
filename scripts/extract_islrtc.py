"""ISLRTC's Indian Sign Language dictionary (data.gov.in, Government Open Data License - India), read from its H.265
copy on Hugging Face and tracked as it downloads: eight downloads at a time, at most 400 videos on disk, five
extractors (scripts/extract_pose.py, 10 frames a second) on batches of 30, each batch's videos deleted once read.
Only videos of 3 MB or less (about twelve seconds): a longer one explains the term after signing it. Resumes: a key
whose .npz exists is done. A key is the file's place in the sorted listing; data/runs/islrtc/meta.json maps each to
its path, which names its sign (ingest_video_signs.py islrtc --source data/runs/islrtc).

FILES_JSON is the dataset's file listing ([{"path", "size"}, ...]), written from the Hugging Face API when it does not
exist; VIDEO_DIR a folder of its own for the downloads (keep them apart from code: they are untrusted).
python3 -I scripts/extract_islrtc.py FILES_JSON VIDEO_DIR"""
import json, re, subprocess, sys, threading, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MARIONET = Path(__file__).resolve().parent.parent
OUT = MARIONET / "data/runs/islrtc/front"
REPO = "silentone0725/Indian_Sign_Language_Data.gov_Rencoded"
WORKERS, BATCH, ON_DISK = 5, 30, 400


def list_files(path: Path) -> list[dict]:
    """The repository's files, following the tree API's cursor."""
    if not path.exists():
        url, files = f"https://huggingface.co/api/datasets/{REPO}/tree/main?recursive=1&expand=false", []
        while url:
            req = urllib.request.Request(url, headers={"User-Agent": "glottosphere-fetch"})
            with urllib.request.urlopen(req, timeout=60) as r:
                page, link = json.load(r), r.headers.get("Link") or ""
            files += [{"path": x["path"], "size": x.get("size", 0)} for x in page if x.get("type") == "file"]
            m = re.search(r'<([^>]+)>;\s*rel="next"', link)
            url = m.group(1) if m else None
        path.write_text(json.dumps(files, ensure_ascii=False))
    return json.loads(path.read_text())


listing = [f for f in list_files(Path(sys.argv[1])) if f["path"].endswith(".mp4")]
files = sorted(f["path"] for f in listing)
size = {f["path"]: f["size"] for f in listing}
LONGEST = 3_000_000  # bytes, about 12 s: a longer video signs and then explains the term, past ingest's 6 s of signing
vdir = Path(sys.argv[2])
vdir.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)
meta = {str(i): p for i, p in enumerate(files)}
(MARIONET / "data/runs/islrtc/meta.json").write_text(json.dumps(meta, ensure_ascii=False))
todo = [k for k in meta if not (OUT / f"{k}.npz").exists() and size[meta[k]] <= LONGEST]
print(f"{len(todo)} of {len(meta)} to do", flush=True)
room = threading.Semaphore(ON_DISK)


def get(k):
    room.acquire()
    dest = vdir / f"{k}.mp4"
    url = f"https://huggingface.co/datasets/{REPO}/resolve/main/" + urllib.parse.quote(meta[k])
    last = None
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "glottosphere-fetch"})
            with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            return dest
        except Exception as e:
            last = e
            time.sleep(5 * (attempt + 1))
    print(f"  {k} {meta[k]}: not downloaded ({last})", flush=True)
    dest.unlink(missing_ok=True)
    room.release()
    return None


running = []  # (process, batch)
n_batch = 0


def reap(block=False):
    for proc, batch in list(running):
        if block or proc.poll() is not None:
            proc.wait()
            for p in batch:
                p.unlink(missing_ok=True)
                room.release()
            running.remove((proc, batch))


def launch(batch):
    global n_batch
    while len(running) >= WORKERS:
        reap()
        time.sleep(0.5)
    lst = vdir / f"list-{n_batch}.txt"
    n_batch += 1
    lst.write_text("\n".join(map(str, batch)) + "\n")
    proc = subprocess.Popen([str(MARIONET / ".venv-pose/bin/python"), str(MARIONET / "scripts/extract_pose.py"), "--list", str(lst),
                             "--out", str(OUT), "--fps", "10", "--crop", "0.15,0.85"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=MARIONET)
    running.append((proc, batch))


with ThreadPoolExecutor(8) as pool:
    batch, last_report = [], time.time()
    for path in pool.map(get, todo):
        if path:
            batch.append(path)
        if len(batch) >= BATCH:
            launch(batch)
            batch = []
        reap()
        if time.time() - last_report > 300:
            last_report = time.time()
            print(f"{time.strftime('%H:%M')} {sum(1 for _ in OUT.glob('*.npz'))} of {len(meta)}", flush=True)
    if batch:
        launch(batch)
    reap(block=True)
print(f"finished: {sum(1 for _ in OUT.glob('*.npz'))} of {len(meta)}", flush=True)
