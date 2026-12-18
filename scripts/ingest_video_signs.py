#!/usr/bin/env python3
"""Dictionaries filmed sign by sign → signs whose clips are measured from the video (scripts/solve_video.py).

  .venv-pose/bin/python scripts/ingest_video_signs.py nationalcsl --source DIR --landmarks DIR [--out PACK]
  .venv-pose/bin/python scripts/ingest_video_signs.py bcs-isl --source DIR --landmarks DIR [--out PACK]

--source holds the dataset's own files (NationalCSL-DP's gloss.csv; the ISL dictionary's {n}.json); --landmarks
the .npz that scripts/extract_pose.py wrote from its videos or stills, one a sign, named by the dataset's key.
Each solved clip is written to data/clips/recorded/{language}/{key}.json (out of git, like the other bulk
clips) and the pack names it as the sign's `recorded`: scripts/bake_clips.mjs copies it instead of compiling a
description. A sign's words and English are found as a converted dictionary's are (fsw_signdesc.convert_puddle),
its signs grouped by headword and their best-tracked take kept.

A take goes in only when the signer's moving hands were found in most of its frames (`MIN_TRACKED`) and the
signing lasts a plausible time; the others are listed in the run's counts and left out.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import fsw_signdesc as fsw  # noqa: E402
import solve_video as sv  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RECORDED = Path("data/clips/recorded")
MIN_TRACKED = 0.5  # the share of a moving hand's frames in which MediaPipe found it (half: a sign of four frames found in two)
MAX_SECONDS = 6.0  # longer is a phrase, or a take that ran on

DATASETS = {
    "nationalcsl": {
        "dataset": "video-nationalcsl", "language": "csl", "gloss_lang": "zho", "also": ["eng"], "step": 0.2,
        "authors_english": True,
        "source": "https://doi.org/10.6084/m9.figshare.27261843", "license": "CC BY 4.0",
        "note": "Measured from NationalCSL-DP's front-view frames of its first signer (Jin et al. 2025, Scientific "
                "Data 12:660) by scripts/extract_pose.py and scripts/solve_video.py; not checked by a signer.",
    },
    "bcs-isl": {
        "dataset": "video-bcs-isl", "language": "ins", "gloss_lang": "eng", "also": [], "step": 0.1,
        "authors_english": False,
        "source": "https://huggingface.co/datasets/bridgeconn/sign-dictionary-isl", "license": "CC BY-SA 4.0",
        "note": "Measured from the videos of the Indian Sign Language Bible (ISLV) Dictionary of Bridge Connectivity "
                "Solutions by scripts/extract_pose.py and scripts/solve_video.py; not checked by a signer. The clips "
                "are adapted from those videos and kept under CC BY-SA 4.0.",
    },
    "islrtc": {
        "dataset": "video-islrtc", "language": "ins", "gloss_lang": "eng", "also": [], "step": 0.1,
        "authors_english": False, "pack": "video-islrtc",
        "source": "https://www.data.gov.in/catalog/indian-sign-language-dictionary", "license": "GODL-India",
        "note": "Measured from the videos of the Indian Sign Language Dictionary of the Indian Sign Language Research "
                "and Training Centre (ISLRTC), Government of India, published on data.gov.in under the Government Open "
                "Data License - India (read from the H.265 copy silentone0725/Indian_Sign_Language_Data.gov_Rencoded on "
                "Hugging Face), by scripts/extract_pose.py and scripts/solve_video.py; not checked by a signer.",
    },
}


def nationalcsl_entries(source: Path) -> list[dict]:
    """gloss.csv: #ID, the Chinese word, its English. A word filmed twice carries "1-1"/"1-2" (one gloss, two
    meanings: the aircraft's safety belt and the car's) or "2-1"/"2-2" (one meaning, two ways of signing it),
    the English then ending "(sign 1-2)". Signs of one word and one English are one sign, its best take kept;
    the English's own note in brackets ("Tenderness (on pressure)") is left out."""
    rows = list(csv.reader(open(source / "gloss.csv", encoding="utf-8-sig")))[1:]
    out = []
    for key, word, english in rows:
        word, english = csl_gloss(word, english)
        if word and english:
            out.append({"key": key, "word": word, "english": english})
    return out


def csl_gloss(word: str, english: str) -> tuple[str, str]:
    word = re.sub(r"\d-\d+$", "", word).strip().replace("······", "…").replace("……", "…")
    english = re.sub(r"\s*\(sign \d-\d+\)\s*$", "", english).strip()
    # a note that the word is a surname stays, as the English of a surname's sign ("Xi Men (a surname)")
    surname = re.search(r"\(\s*(?:a\s+)?surname\s*\)", english, re.I)
    english = re.sub(r"\s*\([^()]*\)", "", english).strip(" .")
    return word, f"Surname {english}" if surname and english else english


def bcs_entries(source: Path) -> list[dict]:
    """{n}.json: the English gloss as transcript.text, a second way of signing it numbered ("help (2)", "causes 1").
    A gloss names a passage after a name ("herod-(mark-6)": the Herod of Mark 6), which is left out; two words
    joined by "&" ("curd & yogurt") are both the sign's; a possessive is its noun ("camel’s")."""
    out = []
    for path in sorted(source.glob("*.json"), key=lambda p: int(p.stem) if p.stem.isdigit() else 0):
        meta = json.loads(path.read_text())
        word = bcs_gloss((meta.get("transcript") or {}).get("text", ""))
        if word:
            out.append({"key": path.stem, "word": word, "english": None})
    return out


# The dictionary's own slips, where the word meant is plain (the others, "louded", "unharm", stay as written)
BCS_SPELLING = {
    "dishounor": "dishonour", "responsiblity": "responsibility", "explianed": "explained", "caapital": "capital",
    "forieth": "fortieth", "unknow": "unknown", "ostriche": "ostrich", "hopelesss": "hopeless", "familys": "families",
    "dersert": "desert", "herbew": "hebrew", "eqypt": "egypt", "eqyptians": "egyptians", "isrealites": "israelites",
    "havean": "heaven", "discusse": "discuss", "forteenth": "fourteenth", "artstarchus": "aristarchus",
    "olympass": "olympas", "losts": "lost",
}
TENS = r"(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
UNITS = r"(first|second|third|fourth|forth|fifth|sixth|seventh|eighth|ninth)"


def bcs_gloss(text: str) -> str:
    word = re.sub(r"\s*\(\d+\)\s*$|[\s-]+\d+$", "", text.strip().replace("’", "'")).strip()  # "help (2)", "causes 1", "mary-1"
    word = re.sub(r"-?\((?:[a-z0-9 ]+-)?\d+[^()]*\)$", "", word).strip(" -")
    word = re.sub(r"'s\b", "", word).replace(" & ", " / ")
    word = BCS_SPELLING.get(word.lower(), word)
    ordinal = re.fullmatch(TENS + UNITS, word.lower())  # "thirtyfirst", "twentyforth": thirty-first, twenty-fourth
    if ordinal:
        word = f"{ordinal[1]}-{'fourth' if ordinal[2] == 'forth' else ordinal[2]}"
    return word


NOT_A_SIGN = re.compile(r"Expla(?:i)?nation|Example|\(Video\)", re.I)  # a sign explained or shown in use, not the sign


def islrtc_gloss(path: str) -> str | None:
    """The English of an ISLRTC video from its file name: "W/Water.mp4" water, "R/Rajasthan_(Sign_2).mp4" (a second
    sign) Rajasthan, "R/Round_Off_(Maths).mp4" (a field) round off, "C/Cunning - English.mp4" cunning,
    "Numbers/21_Twenty_One.mp4" twenty-one. Explanations and examples are not signs; nor are the regional number
    series ("Numbers_1-10_(Odisha)")."""
    folder, name = path.split("/", 1)
    name = re.sub(r"\.mp4$", "", name)
    if NOT_A_SIGN.search(name) or name.startswith("Numbers"):
        return None
    if folder == "Numbers":
        m = re.fullmatch(r"\d+_([A-Za-z_]+)", name)
        if not m:
            return None  # "3G", "404 error", "120 Volt": not numbers
        words = m.group(1).split("_")
        tens = "Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split()
        if len(words) == 2 and words[0] in tens and words[1] in "One Two Three Four Five Six Seven Eight Nine".split():
            return f"{words[0]}-{words[1]}".lower()
        return " ".join(words).lower()
    name = re.sub(r"\s*-\s*English$", "", name)
    name = re.sub(r"[\s_]*\([^()]*\)", "", name)  # (Sign_2), (1), (Academic), (ADR): a variant, a field, a short name
    words = re.sub(r"[\s_]+", " ", name).strip().split(" ")
    if len(words) > 2 and words[-1].isupper() and words[-1] == "".join(w[0] for w in words[:-1]).upper():
        words = words[:-1]  # "Air_Conditioner_AC": its initials again
    return " ".join(words) or None


def plain_case(word: str, names: dict) -> str:
    """ISLRTC's file names are in title case ("Dairy_Products"): a word keeps its capitals only as a name English
    writes so (eng.cased.json: Rajasthan, Arunachal Pradesh, Kannada) or an abbreviation (ADR, BJP)."""
    if word.lower() in names:
        return names[word.lower()][0]
    return " ".join(t if len(t) > 1 and t.isupper() else names[t.lower()][0] if t.lower() in names else t.lower()
                    for t in word.split(" "))


# foreign words two English words must share to be taken as one meaning (5 until 2026-12-12, when the tables came
# to hold three meanings a word ranked by its entry: branch and subdivision share 4, reflect and reflection 4)
SYNONYMS = 4


def segments(tokens: list[str], known) -> list[str] | None:
    """The fewest English words or phrases a name is made of ("mother tongue first language": mother tongue,
    first language), or None."""
    best = {0: []}
    for i in range(1, len(tokens) + 1):
        for j in range(i):
            phrase = " ".join(tokens[j:i])
            if j in best and known(phrase) and (i not in best or len(best[j]) + 1 < len(best[i])):
                best[i] = best[j] + [phrase]
    return best.get(len(tokens))


def synonym_list(word: str, known, shared) -> list[str] | None:
    """ISLRTC names a sign by several words that mean the same ("Crowd_Horde_Mass_Throng", "Cheap_Inexpensive"),
    and some signs by a phrase ("Change_Clothes", "Disposable_Cup"). A name that is no English phrase, made of
    English words of which two or more each share SYNONYMS translations or more in the gloss tables with another
    of them, is a list of those words (cheap and inexpensive share 78; change and clothes none); a word that
    shares none with the others ("potty" in "Excrement_Faeces_Potty") is left out; a word written twice makes
    no list (phrases that share it, "…_Athletic_Shoes")."""
    tokens = word.split(" ")
    if len(tokens) < 2 or known(word.lower()):
        return None
    parts = segments([t.lower() for t in tokens], known)
    if not parts or len(parts) < 2:
        return None
    if len(set(parts)) < len(parts):
        # a word twice is phrases that share it, which the tables do not know: "Sports_Shoes_Sneakers_Trainers_
        # Athletic_Shoes" is no "sports, athletic"
        return None
    kept = [parts[0]]
    grew = True
    while grew:
        grew = False
        for p in parts:
            if p not in kept and any(shared(p, k) >= SYNONYMS for k in kept):
                kept.append(p)
                grew = True
    return [p for p in parts if p in kept] if len(kept) >= 2 else None


def shared_translations(words: set[str]):
    """shared(a, b): how many words of the gloss tables (data/sources/glosses/{iso}.json) give both a and b."""
    found = collections.defaultdict(set)
    wanted = words | {f"to {w}" for w in words}
    for path in sorted(fsw.GLOSSES.glob("*.json")):
        iso = path.name[: -len(".json")]
        if "." in iso or iso in ("eng", "reach"):
            continue
        for word, meanings in json.loads(path.read_text()).items():
            for m in meanings:
                if m.lower() in wanted:
                    found[m.lower().removeprefix("to ")].add((iso, word))
    return lambda a, b: len(found[a] & found[b])


def singulars(token: str) -> list[str]:
    t = token.strip("'")
    return [t] + ([t[:-3] + "y"] if t.endswith("ies") else []) + ([t[:-2]] if t.endswith("es") else []) + \
        ([t[:-1]] if t.endswith("s") else [])


def a_name(word: str, known, names: dict) -> bool:
    """A phrase that is no English phrase and has a word English does not have, or writes only with a capital:
    a name (Bharatiya Janata Party, Shah Rukh Khan, Haji Ali Dargah, Taj Hotel), which stays a draft as the
    converted dictionaries' names do; "disposable cup", "litter of kittens" and "see you tomorrow" are signs."""
    if " " not in word or known(word.lower()):
        return False
    tokens = [t for t in re.split(r"[\s-]+", word) if t]
    return any(t.lower() in names or (len(t) > 1 and t.isupper()) or not any(known(v) for v in singulars(t.lower()))
               for t in tokens)


def islrtc_entries(source: Path) -> list[dict]:
    """meta.json, written by data/runs/islrtc/run.py: {n: the file's path in the listing}. A take's key is
    "islrtc-{n}", its landmarks {n}.npz."""
    meta = json.loads((source / "meta.json").read_text())
    cased = fsw.GLOSSES / "eng.cased.json"
    names = json.loads(cased.read_text()) if cased.exists() else {}
    out = []
    eng = json.loads((fsw.GLOSSES / "eng.json").read_text())
    reach = json.loads((fsw.GLOSSES / "reach.json").read_text())
    known = lambda w: w in eng or w in reach or f"to {w}" in reach  # noqa: E731
    glossed = {n: islrtc_gloss(path) for n, path in meta.items()}
    parts = {n: segments(w.lower().split(" "), known) for n, w in glossed.items() if w and " " in w and not known(w.lower())}
    shared = shared_translations({p for ps in parts.values() if ps for p in ps})
    for n, path in sorted(meta.items(), key=lambda kv: int(kv[0])):
        word = glossed[n]
        if word:
            listed = synonym_list(word, known, shared)
            word = ", ".join(plain_case(w, names) for w in listed) if listed else plain_case(word, names)
            out.append({"key": f"islrtc-{n}", "npz": n, "word": word, "english": None})
    return out


def self_test() -> None:
    """The glosses' readings, on the datasets' own rows."""
    assert csl_gloss("利用1-2", "Use (sign 1-2)") == ("利用", "Use")
    assert csl_gloss("压痛", "Tenderness (on pressure)") == ("压痛", "Tenderness")
    assert csl_gloss("西门", "Xi Men (a surname)") == ("西门", "Surname Xi Men")
    assert csl_gloss("要么······要么······", "Either...or...") == ("要么…要么…", "Either...or")
    assert [bcs_gloss(t) for t in ("help (2)", "causes 1", "mary-1", "herod-(mark-6)", "curd & yogurt", "camel’s")] == \
        ["help", "causes", "mary", "herod", "curd / yogurt", "camel"]
    assert fsw.chinese_digits({0: ["空", "zero"], 2: ["二", "two"], 100: ["百", "hundred"]}) == \
        {0: ["零", "zero"], 2: ["二", "two"], 100: ["百", "hundred"]}
    assert [islrtc_gloss(p) for p in ("W/Water.mp4", "R/Rajasthan_(Sign_2).mp4", "R/Round_Off_(Maths).mp4",
            "C/Cunning - English.mp4", "Numbers/21_Twenty_One.mp4", "Numbers/100000_One_Lakh.mp4", "Numbers/3G.mp4",
            "G/Greenhouse_(Explanation).mp4", "C/Convex_lens (1).mp4", "A/Alternative_Dispute_Resolution_(ADR).mp4",
            "A/Air_Conditioner_AC.mp4")] == \
        ["Water", "Rajasthan", "Round Off", "Cunning", "twenty-one", "one lakh", None, None, "Convex lens",
         "Alternative Dispute Resolution", "Air Conditioner"]
    assert [bcs_gloss(t) for t in ("eqypt", "twentyforth", "thirtyfirst", "louded")] == \
        ["egypt", "twenty-fourth", "thirty-first", "louded"]
    eng = {"to stimulate": 69, "dance": 515, "to lose": 400, "lawsuit": 30, "display": 90, "extravagance": 5}
    signs = [{"gloss": f"{w} ({e})", "spoken": [w], "review": {"status": "draft"}} for w, e in
             (("刺激", "STIMULATE"), ("舞蹈", "DANCE"), ("败诉", "LOSE A LAWSUIT"), ("邱", "SURNAME QIU"), ("单反相机", "DSLR CAMERA"))]
    authors_english(signs, [], eng, english={})
    got = [(s["review"]["status"], (s.get("meanings") or [{}])[0].get("text")) for s in signs]
    assert got == [("approved", "to stimulate"), ("approved", "dance"), ("approved", "to lose a lawsuit"),
                   ("draft", None), ("draft", None)], got
    signs = [{"gloss": f"{w} ({e})", "spoken": [w], "review": {"status": "draft"}, "meanings": [{"text": t}]}
             for w, e, t in (("阎", "A SURNAME (YÁN)", "Yan"), ("西门", "XI MEN (A SURNAME)", "Ximen"),
                             ("姓", "SURNAME", "surname"), ("馕", "NANG", "naan"), ("袜子", "SOCKS", "sock"))]
    authors_english(signs, [], {"surname": 120, "naan": 36, "sock": 254, "socks": 51}, english={"nang": ["slang"]})
    got = [(s["review"]["status"], (s.get("meanings") or [{}])[0].get("text")) for s in signs]
    assert got == [("draft", None), ("draft", None), ("approved", "surname"), ("approved", "naan"),
                   ("approved", "socks")], got
    assert [spelt_otherwise(a, b, {"naan": 36, "antiterrorism": 22, "sock": 254, "socks": 51, "perceptive": 58,
                                   "perceptual": 13, "airdrop": 10})
            for a, b in (("nang", "naan"), ("anti-terrorism", "antiterrorism"), ("socks", "sock"),
                         ("perceptual", "perceptive"), ("airdrop", "air-drop"), ("shower head", "shower"))] == \
        [True, True, False, False, False, False]
    assert [plain_case(w, {"rajasthan": ["Rajasthan"], "arunachal pradesh": ["Arunachal Pradesh"], "indian": ["Indian"]})
            for w in ("Dairy Products", "Rajasthan", "Arunachal Pradesh", "Alternative Dispute Resolution ADR",
                      "Indian Railways")] == \
        ["dairy products", "Rajasthan", "Arunachal Pradesh", "alternative dispute resolution ADR", "Indian railways"]
    words = {"cheap", "inexpensive", "change", "clothes", "excrement", "faeces", "potty", "mother tongue", "first language"}
    pairs = {frozenset(("cheap", "inexpensive")): 78, frozenset(("excrement", "faeces")): 15}
    shared = lambda a, b: pairs.get(frozenset((a, b)), 0)  # noqa: E731
    assert [synonym_list(w, words.__contains__, shared) for w in
            ("Cheap Inexpensive", "Change Clothes", "Excrement Faeces Potty", "Mother Tongue First Language")] == \
        [["cheap", "inexpensive"], None, ["excrement", "faeces"], None]
    common = {"party", "shah", "khan", "disposable", "cup", "litter", "of", "kitten", "see", "you", "tomorrow", "air",
              "conditioner"}
    assert [a_name(w, common.__contains__, {"mumbai": ["Mumbai"]}) for w in
            ("bharatiya janata party", "shah rukh khan", "disposable cup", "litter of kittens", "see you tomorrow",
             "english Mumbai", "air conditioner AC")] == [True, True, False, False, False, True, True]
    english = {"guizhou": ["Guizhou"], "tv": ["TV"]}
    assert [as_named(m, n, english) for m, n in (("azerbaijan", ["Azerbaijan"]), ("guizhou province", ["Guizhou"]),
            ("the united states", ["USA", "United States"]), ("moon", []), ("tv tower", ["TV"]),
            ("plastic wrap", ["Glad Wrap"]), ("the solomon islands", ["Solomon Islands"]))] == \
        ["Azerbaijan", "Guizhou province", "the United States", "moon", "TV tower", "plastic wrap", "the Solomon Islands"]
    english = {"christmas day": ["Christmas Day"], "inner mongolia": ["Inner Mongolia"], "the game": ["The Game"],
               "ningxia": ["Ningxia"], "hui": ["Hui"], "mongolia": ["Mongolia"], "xisha": ["Xisha"],
               "memorial day": ["Memorial Day"], "overseas chinese": ["overseas Chinese"]}
    lexicon = {"islands", "christmas", "day", "inner", "autonomous", "region", "hui", "plastic", "wrap", "the", "give",
               "game", "away", "xisha", "national", "memorial", "returned", "overseas", "chinese"}
    assert [as_named(m, n, english, lexicon) for m, n in (
            ("nansha islands", ["Spratly Islands"]), ("the xisha islands", ["Paracel Islands"]),
            ("christmas day", ["Christmas"]), ("inner mongolia autonomous region", ["Inner Mongolia"]),
            ("ningxia hui autonomous region", ["Ningxia"]), ("plastic wrap", ["Glad Wrap"]),
            ("give the game away", []), ("valentine's day", ["Saint Valentine's Day"]),
            ("national memorial day", []), ("returned overseas chinese", []))] == \
        ["Nansha Islands", "the Xisha Islands", "Christmas Day", "Inner Mongolia autonomous region",
         "Ningxia Hui autonomous region", "plastic wrap", "give the game away", "Valentine's Day",
         "national memorial day", "returned overseas Chinese"]
    signs = [{"words": [["阿塞拜疆", "azerbaijan"]], "meanings": [{"text": "azerbaijan"}]},
             {"words": [["galilee", "galilee"]], "meanings": [{"text": "galilee"}]}]
    named(signs[:1], {"阿塞拜疆": ["Azerbaijan"]}, "zho")
    named(signs[1:], {"galilee": ["Galilee"]}, "eng")
    assert [(s["words"][0][1], s["meanings"][0]["text"]) for s in signs] == [("Azerbaijan", "Azerbaijan"), ("Galilee", "Galilee")]
    print("ingest_video_signs self-test ok")


def tracked(front: dict, side: str, frames: list[int]) -> float:
    a, b = frames
    hand = front[sv.SIDES[side]["world"]][a : b + 1, 0, 0]
    return float(np.mean(~np.isnan(hand))) if len(hand) else 0.0


def solve_all(entries: list[dict], landmarks: Path, language: str, step: float, why: collections.Counter) -> dict:
    """{key: quality} for the takes kept; each solved clip written under data/clips/recorded/{language}/."""
    shapes = {s: sv.library(s) for s in sv.SIDES}
    out_dir = ROOT / RECORDED / language
    out_dir.mkdir(parents=True, exist_ok=True)
    kept = {}
    for n, e in enumerate(entries):
        npz = landmarks / f"{e.get('npz', e['key'])}.npz"
        if not npz.exists():
            why["no landmarks"] += 1
            continue
        front = dict(np.load(npz))
        solved = sv.solve(front, step, shapes)
        if not solved:
            why["no signing found"] += 1
            continue
        moving = [s for s in sv.SIDES if f"{s}UpperArm" in solved["bones"]]
        share = min(tracked(front, s, solved["frames"]) for s in moving)
        seconds = solved["duration"] - sv.RISE
        if share < MIN_TRACKED:
            why["hands not found"] += 1
            continue
        if not 0 < seconds <= MAX_SECONDS:
            why["too long" if seconds > MAX_SECONDS else "too short"] += 1
            continue
        clip = sv.clip(f"{language}/video/{e['key']}", language, solved)
        if not all(math.isfinite(x) for track in clip["bones"].values() for _, value in track for x in value):
            why["not solved"] += 1  # a guard: the solver fills frames without a body, so none should be left
            continue
        (out_dir / f"{e['key']}.json").write_text(json.dumps(clip, ensure_ascii=False, allow_nan=False))
        kept[e["key"]] = {"tracked": round(share, 2), "hands": len(moving), "seconds": round(seconds, 2)}
        why["solved"] += 1
        if n % 500 == 0:
            print(f"  {n} of {len(entries)}", flush=True)
    return kept


def to_desc(language: str):
    """convert_puddle's description of a take: nothing to compile; the take's key rides in `dominant`."""
    def make(entry: dict, gloss: str) -> dict:
        return {"schema": "marionet.signdesc/v0", "language": language, "gloss": gloss.upper(),
                "handed": "2h" if entry["quality"]["hands"] == 2 else "1h",
                "dominant": {"handshape": "-", "location": "-", "movement": [], "take": entry["key"]}}
    return make


def english_known(word: str, reach: dict, english: dict) -> bool:
    return word in reach or f"to {word}" in reach or word in english


# Words a name's own words leave in lower case, even where English does not have them as words (a name's "de")
NAME_SMALL_WORDS = frozenset("the of and a an de du des la le les von van der da di del y".split())


def as_named(meaning: str, names: list[str], english: dict | None = None, lexicon=None) -> str:
    """The authors' English with the capitals of the names the tables give the word ({iso}.cased.json, written
    by glottosphere's export_gloss_meanings.py): 阿塞拜疆 AZERBAIJAN is Azerbaijan, 美国 THE UNITED STATES the
    United States; 月亮 MOON, listed under "moon" too, stays the moon. Within a longer English, a word of a
    name takes its capital only where English writes it so alone (eng.cased.json, `english`): 贵州 GUIZHOU
    PROVINCE is Guizhou province, but PLASTIC WRAP (Glad Wrap) stays plastic wrap. Words English writes as one
    name take its capitals (CHRISTMAS DAY: Christmas Day; INNER MONGOLIA AUTONOMOUS REGION: Inner Mongolia
    autonomous region). Once a phrase holds a name, a word of it that English does not have is the name's
    (`lexicon`, eng.json: NANSHA ISLANDS, Nansha Islands, where the tables give 南沙群岛 only as the Spratly
    Islands), and so is one English writes only with a capital (NINGXIA HUI AUTONOMOUS REGION: Ningxia Hui)."""
    the, rest = ("the ", meaning[4:]) if meaning.startswith("the ") else ("", meaning)
    whole = next((n for n in names if n.lower() == rest.lower()), None)
    if whole:
        return the + whole
    capitals = {t.lower(): t for n in names for t in n.split() if t != t.lower()}
    tokens = meaning.split(" ")
    out = [capitals[t] if t in capitals and (english is None or t in english) else t for t in tokens]
    if english:
        def name_word(t):  # a word only a name has: written with a capital, by English (Nansha) or here, or not English
            return t != t.lower() or t in english or (lexicon is not None and t not in lexicon)

        joined, i = [], 0
        while i < len(tokens):
            # a name English writes so, from the phrase's start, a small word or a word of a name: not from a small
            # word (GIVE THE GAME AWAY is no The Game), nor after a common one (NATIONAL MEMORIAL DAY, China's day of
            # mourning, is no Memorial Day); one English writes in lower case goes anywhere (overseas Chinese)
            j = None
            if tokens[i] not in NAME_SMALL_WORDS:
                j = next((j for j in range(len(tokens), i + 1, -1) if " ".join(tokens[i:j]) in english), None)
                if j and english[" ".join(tokens[i:j])][0][:1].isupper() and i and \
                        tokens[i - 1] not in NAME_SMALL_WORDS and not name_word(joined[-1]):
                    j = None
            joined += english[" ".join(tokens[i:j])][0].split(" ") if j else [out[i]]
            i = j or i + 1
        out = joined
        # a name like one of the tables', ending in its last word, whose other words are a name's
        if lexicon is not None and len(out) > 1:
            for n in names:
                last = n.split(" ")[-1]
                if " " in n and last != last.lower() and out[-1] == last.lower() and \
                        all(t in NAME_SMALL_WORDS or name_word(t) for t in out[:-1]) and \
                        any(t not in NAME_SMALL_WORDS for t in out[:-1]):
                    out[-1] = last
                    break
        if lexicon is not None and any(t != t.lower() for t in out):
            out = [english[t][0] if t in english else
                   t[:1].upper() + t[1:] if re.fullmatch(r"[a-z][a-z'’-]*", t) and t not in lexicon
                   and t not in NAME_SMALL_WORDS else t
                   for t in out]
    return " ".join(out)


def named(signs: list[dict], cased: dict, gloss_lang: str, english: dict | None = None, lexicon=None) -> None:
    """Each sign's English in lower case written with the capitals of its names (as_named): by the word for a
    dictionary that glosses in Chinese, by the English itself for one that glosses in English (Galilee)."""
    for sign in signs:
        moved = {}
        for pair in sign.get("words") or []:
            word, meaning = pair
            if meaning and meaning == meaning.lower():
                names = cased.get(word.lower()) or (cased.get(meaning.lower()) if gloss_lang == "eng" else None) or []
                pair[1] = moved[meaning] = as_named(meaning, names, english, lexicon)
        for m in sign.get("meanings") or []:
            m["text"] = moved.get(m["text"], m["text"])


# What a word becomes with an ending: two such spellings are two words (socks, sock), not one spelt two ways
ENDINGS = ("s", "es", "d", "ed", "ing", "er", "r")


def letters_apart(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row, last = [i], row
        for j, y in enumerate(b, 1):
            row.append(min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (x != y)))
    return row[-1]


def spelt_otherwise(mine: str, theirs: str, reach: dict) -> bool:
    """Two spellings of one word, the dictionaries' far commoner across languages (`reach`): NationalCSL's NANG,
    the pinyin of 馕, which English has only as slang, is the dictionaries' naan; ANTI-TERRORISM antiterrorism.
    One word each, two letters apart at most, and neither the other with an ending (socks is not sock, nor
    perceptual perceptive)."""
    if " " in mine or " " in theirs:
        return False
    a, b = (w.lower().replace("-", "") for w in (mine, theirs))
    if letters_apart(a, b) > 2 or any(a == b + e or b == a + e for e in ENDINGS):
        return False
    common = lambda w: max(reach.get(w.lower()) or 0, reach.get(f"to {w.lower()}") or 0)  # noqa: E731
    return common(theirs) >= 4 * max(common(mine), 1)


# The dataset's English for a surname's sign: "A surname (Yán)", "A surname Sui", "Xi Men (a surname)", "SURNAME
# QIU"; the word 姓 itself is "Surname"
SURNAME = re.compile(r"\bsurname\b")


def authors_english(signs: list[dict], tables: list, reach: dict, english: dict | None = None) -> None:
    """The dataset's English is what the sign means, before the Chinese word's first sense in the dictionaries
    (as hamnosys_signdesc.authors_first takes IsharaKotha's): 采矿 (MINE) is "mine". A bare verb is a verb's
    gloss where English has the word only so ("stimulate": "to stimulate"); a phrase stands if its words are
    English ("lose a lawsuit": "to lose a lawsuit", "written confession"), with the dictionaries' capitals where
    they give the same (Berlin), and their spelling where they spell the word otherwise (spelt_otherwise(): 馕,
    NANG, is naan). Where its words are not English (DSLR CAMERA, YUANXIAO FESTIVAL), the Chinese word's English
    from the dictionaries stands, and the sign is a draft if it has none. A surname's sign (邱, "Surname Qiu";
    阎, "A surname (Yán)") is a name and stays a draft."""
    if english is None:
        english = json.loads((fsw.GLOSSES / "eng.json").read_text())
    for sign in signs:
        m = re.search(r"\(([^()]*)\)\s*$", sign["gloss"])
        said = re.match(r"[^(]*\((.*)\)\s*$", sign["gloss"])
        said = said.group(1).lower().strip(" .") if said else ""
        word = next(iter(sign.get("spoken") or []), None)
        theirs = (sign.get("meanings") or [{}])[0].get("text")
        sign["review"] = {"status": "approved" if theirs or sign.get("words") else "draft", "reviewer_kind": "converter"}
        if word and SURNAME.search(said) and said != "surname":  # before the note: "A surname (Yán)" ends in two brackets
            sign.pop("meanings", None)
            sign.pop("words", None)
            sign["review"] = {"status": "draft", "reviewer_kind": "converter"}
            continue
        if not m or not word:
            continue
        note = re.sub(r"\s+", " ", m.group(1).lower().replace("’", "'")).strip(" .!?")
        tokens = [t for t in re.split(r"[\s/.\-]+", note) if t]
        meaning = None
        if note in reach:
            meaning = note
        elif f"to {note}" in reach:
            meaning = f"to {note}"
        elif tokens and all(english_known(t.strip("'-"), reach, english) for t in tokens if len(t) >= 3 and "'" not in t):
            first = tokens[0]
            meaning = f"to {note}" if f"to {first}" in reach and first not in reach and first not in ("the", "a", "an") else note
        if meaning and theirs and theirs.lower() == meaning.lower():
            other = None
            if theirs != meaning and theirs[:1].isupper():
                # a name given to the dataset's common word may be another sense's spelling: 馕's NANG is naan,
                # though a concept named "nang" (Nang County's) gives its English beside it as "Nang"
                hit = fsw.look_up(word, tables)
                other = next((t for t in (fsw.english_words(hit[1]) if hit else []) if spelt_otherwise(meaning, t, reach)), None)
            meaning = other or theirs  # else the dictionaries' capitals: Berlin, Chengdu
        elif meaning and theirs and spelt_otherwise(meaning, theirs, reach):
            meaning = theirs
        meaning = meaning or theirs
        if not meaning:
            sign.pop("meanings", None)
            sign.pop("words", None)
            sign["review"] = {"status": "draft", "reviewer_kind": "converter"}
            continue
        sign["meanings"] = [{"text": meaning}]
        sign["words"] = [[word, meaning]]
        sign["review"] = {"status": "approved", "reviewer_kind": "converter"}


def reused(pack: Path, why: collections.Counter) -> dict:
    """{key: quality} of the takes an earlier run's pack kept whose clip is still on this machine, so that a change
    to the words solves nothing again (a take the pack dropped, as the second of one word's, stays out)."""
    kept = {}
    for sign in json.loads(pack.read_text())["signs"]:
        if (ROOT / sign["recorded"]).exists():
            kept[sign["source"]["take"]] = {k: sign["source"][k] for k in ("tracked", "hands", "seconds")}
    why["reused"] = len(kept)
    return kept


def ingest(name: str, source: Path, landmarks: Path, reuse: Path | None = None) -> tuple[list[dict], collections.Counter]:
    spec = DATASETS[name]
    language = spec["language"]
    why = collections.Counter()
    entries = {"nationalcsl": nationalcsl_entries, "bcs-isl": bcs_entries, "islrtc": islrtc_entries}[name](source)
    why["read"] = len(entries)
    quality = reused(reuse, why) if reuse else solve_all(entries, landmarks, language, spec["step"], why)
    takes = []
    for e in entries:
        if e["key"] not in quality:
            continue
        gloss = f"{e['word']} ({e['english']})" if e["english"] else e["word"]
        takes.append({"glosses": [gloss], "dataset": spec["dataset"], "key": e["key"], "quality": quality[e["key"]]})
    # the best-tracked take of a headword first: convert_puddle keeps the first of equal variants
    takes.sort(key=lambda t: -t["quality"]["tracked"])
    reach = json.loads((fsw.GLOSSES / "reach.json").read_text())
    tables = fsw.meaning_tables(spec["gloss_lang"], spec["also"], reach)
    signs = fsw.convert_puddle(None, language, spec["gloss_lang"], spec["dataset"], {}, tables, reach,
                               entries=takes, to_desc=to_desc(language), pack=spec.get("pack", "video"))
    if spec["authors_english"]:
        authors_english(signs, tables, reach)
    cased = fsw.GLOSSES / f"{spec['gloss_lang']}.cased.json"
    english = fsw.GLOSSES / "eng.cased.json"
    names = json.loads(english.read_text()) if english.exists() else {}
    eng = json.loads((fsw.GLOSSES / "eng.json").read_text())
    named(signs, json.loads(cased.read_text()) if cased.exists() else {}, spec["gloss_lang"], names, eng)
    if name == "islrtc":  # its file names are in title case: a name is told by its words
        known = lambda w: w in eng or w in reach or f"to {w}" in reach  # noqa: E731
        for sign in signs:
            if sign.get("words") and all(a_name(w, known, names) for w, _ in sign["words"]):
                sign.pop("meanings", None)
                sign.pop("words", None)
                sign["review"] = {"status": "draft", "reviewer_kind": "converter"}
    by_key = {t["key"]: t for t in takes}
    # a sign whose words a run with --reuse leaves as they were keeps its review, and its date
    before = {b["id"]: b for b in json.loads(reuse.read_text())["signs"]} if reuse else {}
    out = []
    # and its id: a take keeps the id it was published under where the gloss it is read as changes (the gloss
    # tables changed ISLRTC's "Back_Go_Back_Reverse" from BACK, REVERSE to BACK, GO BACK, REVERSE: one video)
    was_id = {b["source"]["take"]: b["id"] for b in before.values()}
    ids = {s["id"] for s in signs}
    for s in signs:
        key = s.pop("dominant")["take"]
        if was_id.get(key, s["id"]) != s["id"] and was_id[key] not in ids:
            ids.discard(s["id"])
            s["id"] = was_id[key]
            ids.add(s["id"])
        approved = s["review"]["status"] == "approved" and (s.get("meanings") or s.get("words"))
        s["review"] = ({"status": "approved", "reviewer_kind": "converter", "date": fsw.TODAY,
                        "reviewer": "scripts/ingest_video_signs.py: measured from video by scripts/solve_video.py; "
                                    "not checked by a signer"}
                       if approved else {"status": "draft", "reviewer_kind": "converter"})
        if not approved:
            s.pop("meanings", None)
            s.pop("words", None)
        was = before.get(s["id"])
        if was and was["review"]["status"] == s["review"]["status"] and \
                (was.get("words"), was.get("meanings")) == (s.get("words"), s.get("meanings")):
            s["review"] = was["review"]
        s["recorded"] = str(RECORDED / language / f"{key}.json")
        s["source"] = {"dataset": spec["dataset"], "take": key, **by_key[key]["quality"],
                       **({"reach": s["source"]["reach"]} if "reach" in s["source"] else {})}
        out.append(s)
    if before:  # and its place: the order convert_puddle gives one word's signs is not the same from run to run
        place = {sign_id: n for n, sign_id in enumerate(before)}
        out.sort(key=lambda s: place.get(s["id"], len(place)))
    return out, why


def main(argv=None) -> int:
    if (sys.argv[1:] if argv is None else argv)[:1] == ["self-test"]:
        self_test()
        return 0
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dataset", choices=sorted(DATASETS))
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--landmarks", type=Path, required=True)
    p.add_argument("--out", type=Path)
    p.add_argument("--reuse", action="store_true",
                   help="keep the takes of the pack at --out and solve nothing: for a change to the words")
    args = p.parse_args(argv)
    spec = DATASETS[args.dataset]
    if args.reuse and not (args.out and args.out.exists()):
        p.error("--reuse reads the pack at --out")
    signs, why = ingest(args.dataset, args.source, args.landmarks, args.out if args.reuse else None)
    published = [s for s in signs if s["review"]["status"] == "approved"]
    print(f"{args.dataset}: {dict(why)}; {len(signs)} signs, {len(published)} published")
    if args.out:
        pack = {"dataset": spec["dataset"], "source": spec["source"], "license": spec["license"], "note": spec["note"],
                "n": len(signs), "signs": signs}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(pack, ensure_ascii=False, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
