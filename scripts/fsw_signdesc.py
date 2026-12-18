#!/usr/bin/env python3
"""SignWriting (FSW, as SignPuddle stores it) → SignDesc drafts, and their score against ASL signs written by hand.

SignWriting is written from the signer's point of view. A hand symbol's base says which handshape it is,
its fill which way the palm faces (0 toward the signer, 1 sideways, 2 away; 3–5 the same with the hand
flat, seen from above: palm up, sideways, down), its rotation where the fingers point (0–7 the right hand,
turning counterclockwise by 45°, from up, or from forward when flat; 8–f the left hand, mirrored).
Where the hand sits is read from its place beside the head symbol; what the hand does, from the arrows
and contact stars.

The handshape a symbol stands for, and where on the face a place beside the head is, are learnt from ASL:
SignPuddle's ASL dictionary (sgn4) written for the same English gloss as an ASL-LEX sign gives pairs of
(symbol, handshape) and (place beside the head, location). The 407 approved signs of core.json are kept
out of the learning and are what the conversion is scored on.

  python3 scripts/fsw_signdesc.py score [--show N]     learn from ASL-LEX, score on core.json
  python3 scripts/fsw_signdesc.py learn                 write data/sources/iswa_learnt.json
  python3 scripts/fsw_signdesc.py convert --spml data/raw/sgn53.spml --language gsg --gloss-lang deu \
      --out data/signs/gsg/signpuddle.json [--also eng]
  python3 scripts/fsw_signdesc.py png --pack data/signs/gsg/signpuddle.json --ids gsg/signpuddle/haus --out DIR
  python3 scripts/fsw_signdesc.py convert-all [--only kvk,sgg] [--at-least 300]
                                                        every language of the registry, its puddles together

Converting a dictionary of another sign language: one sign per headword (the medoid of its
variants), named by the dictionary's word for it (`spoken`, in `gloss_lang`) and given the English
that word leads to in glottosphere, which approves it as converted (published, labelled unchecked).
`words` lists the words it is published under, each with its English, or null for a word with none
that its language's words make up or its own dictionary defines (published defined in that language).
The tables of English are glottosphere's, not in git: from the glottosphere checkout,
  python3 scripts/build/export_gloss_meanings.py deu spa por … --out ../marionet/data/sources/glosses
writes data/sources/glosses/{iso}.json, {iso}.forms.json, {iso}.words.json (the words only the
language's own dictionaries define) and reach.json (how many languages share each meaning, by which
render_videos.mjs --videos picks the signs that get a video). --also names other languages the
dictionary mixes in: Maltese's "Hobz / Bread", Paraguay's "Jueves (Thursday)". Which SignPuddle
dictionary is which language, and what it is glossed in, is in glottosphere's
data/sign_languages.json (`puddles`, `gloss_language`): Tunisian's is in French, the Yugoslav one in
Slovene, International Sign's in Esperanto roots. data/sources/iswa_hand_names.json has ISWA 2010's
name for each hand symbol (signbank.org/iswa), for the handshapes to come.

Needs data/raw/sgn4.spml (see ingest_signpuddle.py) and data/raw/fonts/SuttonSignWritingLine.ttf
(`npm pack @sutton-signwriting/font-ttf`, font/SuttonSignWritingLine.ttf) for the symbols' sizes.
"""

from __future__ import annotations

import argparse
import os
import collections
import functools
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fsw_read as R  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SPML = ROOT / "data/raw/sgn4.spml"
FONT = ROOT / "data/raw/fonts/SuttonSignWritingLine.ttf"
ASLLEX = ROOT / "data/signs/ase/asllex_signdesc.json"
CORE = ROOT / "data/signs/ase/core.json"
LEARNT = ROOT / "data/sources/iswa_learnt.json"
REPORT = ROOT / "data/runs/fsw-score.json"
GLOSSES = ROOT / "data/sources/glosses"  # {iso}.json from glottosphere's export_gloss_meanings.py
TODAY = __import__("datetime").date.today().isoformat()

ENTRY_RE = re.compile(r"<entry\b[^>]*>(.*?)</entry>", re.S)
TERM_RE = re.compile(r"<term>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</term>", re.S)
SIGN_RE = re.compile(r"(?:A(?:S[0-9a-f]{5})+)?[BLMR]\d{3}x\d{3}(?:S[0-9a-f]{5}\d{3}x\d{3})*")
SYM_RE = re.compile(r"(S[0-9a-f]{5})(\d{3})x(\d{3})")
# ASL's sgn105 sets a sign's looser English in italics, "woman, women", "<i>lady</i>, <i>ladies</i>"
# (glottosphere's TASKS.md SGN-9). Until 2026-12-11 the markup was read as words ("<i>lady<", "i>") and
# shown in two signs' names ("YOU, <I>HE</I>, <I>HIM</I>…"). An italic word is now one of the sign's
# words after its own, where the sign has English of its own, but never its name, its meaning or what
# approves it; and the sign keeps the id its first gloss gave it, markup and all, so that no
# published sign is renamed or merged with another. An entry all in italics stays as it was, a draft.
ITALIC = re.compile(r"<i>(.*?)</i>", re.S)
# The italic words that do not mean their sign, read entry by entry (2026-12-11): another person's
# pronoun (the YOU sign's he and him, YOUR's his), the auxiliaries of the question marker (am, is,
# did), what a phrase's sign is not alone (TURN-ON's on, BECOME's into, the age signs' numbers, "and
# I"), an affix (C's -hundred), an abbreviation of two letters (Dr Pepper's DP), a word with a sign of
# its own (SPANISH's Mexico, DINING-ROOM's restaurant, IF's when), and a word whose sense here is not
# its first (EQUAL's draw and just, CEILING-FAN's fan, SLIPPER's put on, ONE-DOLLAR's single).
ITALIC_DROPPED = {
    "he", "him", "she", "her", "they", "them", "it", "you", "your", "yours", "his", "hers", "its", "their", "theirs",
    "himself", "herself", "itself", "themselves", "yourself",
    "am", "is", "are", "was", "were", "do", "does", "did", "have", "has", "had", "to be", "do do", "for for",
    "on", "off", "into", "then", "and then", "across", "and i", "and me", "when", "more", "-er", "-est", "-hundred",
    "dp", "pb", "fb", "ot", "oh", "single", "singles", "just", "draw", "draws", "got", "get", "gets", "getting", "gotten",
    "run", "runs", "running", "ran", "place", "places", "placing", "placed", "put on", "puts on", "putting on",
    "water", "fan", "fans", "range", "ranges", "garden", "gardens", "resource", "resources", "equipment", "equipments",
    "mexico", "mexican", "spain", "spaniard", "restaurant", "pa system", "pa systems", "baby", "steady", "showing",
    "minus", "minuses", "minusing", "minused", "treatment", "treatments", "therapy", "therapies", "therapist",
    "therapists", "delegate", "delegates", "delegating", "delegated", "story", "playa", "playas", "share", "shares",
    "sharing", "shared",
    *(f"{n}" for n in range(1, 26)),
    *"one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
     "eighteen nineteen twenty twenty-one twenty-two twenty-three twenty-four twenty-five".split(),
}

# ISWA 2010 ranges (sutton-signwriting/core, fsw-structure.js)
HAND = (0x100, 0x204)
CONTACT = (0x205, 0x215)
FINGER_MOVE = (0x216, 0x229)
STRAIGHT = (0x22a, 0x287)
CURVE = (0x288, 0x2e2)
CIRCLE = (0x2e3, 0x2f6)
HEAD = (0x2ff, 0x309)  # head outlines; faces and features come after
FACE = (0x30a, 0x36c)
TRUNK = (0x36d, 0x375)
HAND_GROUPS = [0x100, 0x10e, 0x11e, 0x144, 0x14c, 0x186, 0x1a4, 0x1ba, 0x1cd, 0x1f5, 0x205]


def within(base: int, r: tuple[int, int]) -> bool:
    return r[0] <= base <= r[1]


def group_of(base: int) -> int:
    for lo, hi in zip(HAND_GROUPS, HAND_GROUPS[1:]):
        if lo <= base < hi:
            return lo
    return 0


@functools.lru_cache(maxsize=None)
def _font():
    from PIL import ImageFont

    return ImageFont.truetype(str(FONT), 30)


@functools.lru_cache(maxsize=None)
def symbol_size(key: str) -> tuple[int, int]:
    base, fill, rot = int(key[1:4], 16), int(key[4], 16), int(key[5], 16)
    box = _font().getmask(chr(0xF0000 + (base - 0x100) * 96 + fill * 16 + rot + 1)).getbbox()
    return (box[2] - box[0], box[3] - box[1]) if box else (20, 20)


def parse_sign(fsw: str) -> dict | None:
    """The first sign of an FSW string: its symbols in the order the prefix gives, with their centres."""
    m = SIGN_RE.search(fsw)
    if not m:
        return None
    text = m.group(0)
    order = re.findall(r"S[0-9a-f]{5}", text.split("M")[0].split("B")[0].split("L")[0].split("R")[0]) if text.startswith("A") else []
    syms = []
    for key, x, y in SYM_RE.findall(text):
        w, h = symbol_size(key)
        syms.append({"key": key, "base": int(key[1:4], 16), "fill": int(key[4], 16), "rot": int(key[5], 16),
                     "x": int(x), "y": int(y), "cx": int(x) + w / 2, "cy": int(y) + h / 2, "w": w, "h": h})
    if order:
        # each symbol takes the next place its key has in the spelling (TOAST spells S15a00 twice)
        places = collections.defaultdict(list)
        for i, k in enumerate(order):
            places[k].append(i)
        for s in syms:
            s["order"] = places[s["key"]].pop(0) if places[s["key"]] else 99
        syms.sort(key=lambda s: s["order"])
    else:
        for i, s in enumerate(syms):
            s["order"] = i
    return {"symbols": syms, "spelled": bool(order)}


def singulars(word: str) -> set[str]:
    """An English word and what it is the plural of, if it is one (ladies: lady; classes: class),
    for ITALIC's words; not a verb's forms, whose stems mislead (striped is not strip)."""
    w = word.casefold()
    out = {w}
    if w.endswith("ies") and len(w) > 4:
        out.add(w[:-3] + "y")
    elif w.endswith("es") and len(w) > 4:
        out |= {w[:-2], w[:-1]}
    elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        out.add(w[:-1])
    return out


def regular_bases(word: str) -> set[str]:
    """What an English word is a regular form of, by its ending: neighbors neighbor, cried cry, jotting jot,
    biggest big, laying lay; not the irregular ones (mice, brought, maria)."""
    w = word.casefold()
    out = set(singulars(w)) - {w}
    for end, adds in (("ied", ("y",)), ("ed", ("", "e")), ("ing", ("", "e")), ("est", ("", "e")), ("er", ("", "e"))):
        if w.endswith(end) and len(w) > len(end) + 1:
            stem = w[: -len(end)]
            out |= {stem + a for a in adds}
            if len(stem) > 2 and stem[-1] == stem[-2]:  # jotting, biggest
                out.add(stem[:-1])
    if w.endswith("iest") and len(w) > 5:
        out.add(w[:-4] + "y")
    if w.endswith("men") and len(w) > 4:  # craftsmen
        out.add(w[:-3] + "man")
    return out


def book_named(form: str, lemma: str | None, cased: dict) -> bool:
    """A regular form written with a capital, in a dictionary that capitalises only names, is a name where
    its word is no name: the ASL Bible's Acts and Judges are the books, not act and judge, and Keros and
    Lars are no keros and lars; but Pharisees are Pharisee's and Hittites Hittite's."""
    return bool(CAPITAL_NAMES and lemma and form[:1].isupper() and not form.isupper() and " " not in form
                and form.lower() not in LOWER_WRITTEN and lemma in regular_bases(form.lower())
                and not cased.get(lemma) and lemma[:1].upper() + lemma[1:] not in capitals_given())


def american(form: str, lemma: str, english: dict) -> str:
    """The lemma of an English form, in the spelling the form is of: Wiktionary files neighbors and
    worshipers under neighbour and worshipper, the British spellings; the form says neighbor, worshiper."""
    if lemma in regular_bases(form):
        return lemma
    return next((b for b in sorted(regular_bases(form)) if b in english and british(b, lemma)), lemma)


def british(american: str, other: str) -> bool:
    """Whether `other` is the British spelling of `american`: neighbour, centre, worshipper, organise."""
    if other == american:
        return False
    if american.replace("or", "our") == other or american.replace("ize", "ise") == other:
        return True
    if american.endswith("er") and american[:-2] + "re" == other:
        return True
    return any(other == american[:i] + american[i - 1] + american[i:] for i in range(1, len(american) + 1))


def unitalic(glosses: list[str]) -> dict:
    """An entry's glosses without their italic words, the id's gloss as written (`named`), and the italic
    words (`italic`); as written where every gloss is in italics (ITALIC)."""
    italic = [w.strip() for g in glosses for w in ITALIC.findall(g) if w.strip()]
    if not italic:
        return {"glosses": glosses}
    own = [re.sub(r"\s*,\s*$|^\s*,\s*", "", re.sub(r"(?:,\s*)?<i>.*?</i>", "", g)).strip() for g in glosses]
    own = [g for g in own if g]
    if not own:
        return {"glosses": glosses}
    return {"glosses": own, "named": glosses[0], "italic": italic}


# A dictionary's slips, by puddle, where the word meant is plain: ASL's attention-getter "Hay, Over here,
# Look at me" is hey (it had been defined as dried grass). The id stays the slip's (`key`), so no
# sign is renamed and none merges with the dictionary's other sign for the word (ASL's HEY)
SLIPS = {"sgn4": {"Hay": "Hey"}}


# A tag of the SIL workshops whose signs were added (2007, 2009), written as a gloss: ASL's ['SIL2007',
# 'lonely'], Swedish Sign Language's ['SIL2007', 'Ont (=hurt)'], whose ten such signs had been one sign "SIL"
SIL_TAG = re.compile(r"SIL20\d\d")


def read_spml(path: Path) -> list[dict]:
    out = []
    slips = SLIPS.get(path.stem, {})
    for body in ENTRY_RE.findall(path.read_text(encoding="utf-8", errors="replace")):
        terms = [t.strip() for t in TERM_RE.findall(body) if t.strip()]
        fsw = next((t for t in terms if re.match(r"(?:AS[0-9a-f]{5}|[BLMR]\d{3}x\d{3})", t)), None)
        glosses = [t for n, t in enumerate(t for t in terms if t is not fsw)
                   if not SIL_TAG.fullmatch(t) and not (n and t == "SIL")]  # a later "SIL" too: pys's ['agua', 'SIL']
        if fsw and glosses:
            entry = unitalic(glosses)
            if any(g in slips for g in entry["glosses"]):
                entry = {**entry, "named": entry.get("named", entry["glosses"][0]),
                         "glosses": [slips.get(g, g) for g in entry["glosses"]]}
            out.append({"fsw": fsw, **entry})
    return out


# --- directions -------------------------------------------------------------------------------------------

def _label(vec: dict[str, float]) -> str:
    """{'up': .7, 'contra': .7} → 'up+contra'; components under 0.38 are left out."""
    parts = [k for k, v in sorted(vec.items(), key=lambda kv: -kv[1]) if v > 0.38]
    return "+".join(parts[:2]) or "out"


def hand_directions(sym: dict) -> tuple[str, str, bool]:
    """(palm, fingers, right hand?) of a hand symbol, in SignDesc's terms."""
    rot, fill = sym["rot"], sym["fill"]
    right = rot < 8
    r = rot if right else rot - 8
    ang = math.radians(90 + 45 * r) if right else math.radians(90 - 45 * r)
    fx, fy = math.cos(ang), math.sin(ang)  # page: x to the signer's right, y up (or forward, flat)
    if fill in (1, 4):  # sideways: the palm is the fingers turned a quarter, toward the other side
        px, py = (-fy, fx) if right else (fy, -fx)
    else:
        px = py = 0.0

    def side(x: float) -> dict[str, float]:
        # the right hand's contra is the signer's left (page left); the left hand's, page right
        ipsi = x if right else -x
        return {"ipsi": max(ipsi, 0), "contra": max(-ipsi, 0)}

    flat = fill >= 3
    if flat:
        fingers = {**side(fx), "out": max(fy, 0), "in": max(-fy, 0)}
        palm = {"up": 1.0} if fill == 3 else {"down": 1.0} if fill == 5 else {**side(px), "out": max(py, 0), "in": max(-py, 0)}
    else:
        fingers = {**side(fx), "up": max(fy, 0), "down": max(-fy, 0)}
        palm = {"in": 1.0} if fill == 0 else {"out": 1.0} if fill == 2 else {**side(px), "up": max(py, 0), "down": max(-py, 0)}
    return _label(palm), _label(fingers), right


# --- conversion -------------------------------------------------------------------------------------------

def arrow_between(a: dict, b: dict, arrows: list[dict]) -> bool:
    """A movement arrow inside the box the two hands' centres span: one hand going from one to the
    other, or opening on the way (DGS SONNE, a fist and then a spread hand, drawn on a diagonal)."""
    x0, x1 = sorted((a["cx"], b["cx"]))
    y0, y1 = sorted((a["cy"], b["cy"]))
    return any(x0 - 4 <= r["cx"] <= x1 + 4 and y0 - 4 <= r["cy"] <= y1 + 4 for r in arrows)


def split_hands(hands: list[dict], arrows: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """The dominant hand's symbols and the other hand's.

    A mirrored symbol (rotation 8–f) is the left hand, but writers often draw the left hand unmirrored,
    so with one kind only, measured on SignPuddle ASL against ASL-LEX: two symbols close together, or
    the same shape twice, are two hands (two in three); two shapes apart are one hand changing shape
    when one is above the other, two hands when side by side. Of two hands the dominant one is the one
    not lying flat palm up, else the upper one, else the one on the signer's right.
    """
    plain = [h for h in hands if h["rot"] < 8]
    mirrored = [h for h in hands if h["rot"] >= 8]
    if plain and mirrored:
        return plain, mirrored
    if len(hands) < 2:
        return hands, []
    a, b = hands[0], hands[1]
    dx, dy = a["cx"] - b["cx"], a["cy"] - b["cy"]
    near = math.hypot(dx, dy) <= 22
    if not (near or a["base"] == b["base"] or abs(dy) < abs(dx)):
        return hands, []  # one hand, changing shape
    if len(hands) == 2 and a["base"] != b["base"] and arrow_between(a, b, arrows or []):
        return hands, []
    if (a["fill"] == 3) != (b["fill"] == 3):
        dom, base = (b, a) if a["fill"] == 3 else (a, b)
    elif abs(dy) > abs(dx):
        dom, base = (a, b) if a["cy"] < b["cy"] else (b, a)
    else:
        dom, base = (a, b) if a["cx"] > b["cx"] else (b, a)
    rest = [h for h in hands[2:]]
    return [dom] + [h for h in rest if h["base"] == dom["base"]], [base] + [h for h in rest if h["base"] != dom["base"]]


def features(sign: dict) -> dict:
    syms = sign["symbols"]
    hands = [s for s in syms if within(s["base"], HAND)]
    arrows = [s for s in syms if within(s["base"], (STRAIGHT[0], CIRCLE[1]))]
    right, left = split_hands(hands, arrows)
    heads = [s for s in syms if within(s["base"], (HEAD[0], FACE[1])) and s["w"] >= 30]
    contacts = [s for s in syms if within(s["base"], CONTACT)]
    fingermoves = [s for s in syms if within(s["base"], FINGER_MOVE)]
    trunk = [s for s in syms if within(s["base"], TRUNK)]
    dom = right[0] if right else None
    # several faces in a row are mouthing (DGS writes the mouthed word so): the head is the face nearest
    # the hand, and the hand is at the face only where it touches it (see location())
    at = (dom["cx"], dom["cy"]) if dom else (500, 500)
    head = min(heads, key=lambda h: math.hypot(h["cx"] - at[0], h["cy"] - at[1])) if heads else None
    f = {"hands": hands, "right": right, "left": left, "head": head, "mouthing": len(heads) >= 2, "arrows": arrows,
         "contacts": contacts, "fingermoves": fingermoves, "trunk": trunk, "dom": dom, "spelled": sign.get("spelled", False)}
    if dom and f["head"]:
        hd = f["head"]
        f["rel"] = ((dom["cx"] - hd["cx"]) / hd["w"], (dom["cy"] - hd["cy"]) / hd["h"])
    return f


def handed(f: dict) -> str:
    if not (f["right"] and f["left"]):
        return "1h"
    r, l = f["right"][0], f["left"][0]
    if r["base"] != l["base"]:
        return "2h-asymmetric"
    # the same shape on both hands: one on top of the other is a hand acting on the other (WORK, COFFEE, PET)
    dx, dy = abs(r["cx"] - l["cx"]), abs(r["cy"] - l["cy"])
    if dy > dx and math.hypot(dx, dy) <= 1.7 * max(r["h"], l["h"]):
        return "2h-asymmetric"
    # side by side: symmetric when both move, asymmetric when one is the base the other acts on
    movers = {("r" if a["cx"] > (r["cx"] + l["cx"]) / 2 else "l") for a in f["arrows"]}
    return "2h-symmetric" if len(movers) != 1 or len(f["arrows"]) >= 2 else "2h-asymmetric"


def movement_kind(f: dict) -> str:
    bases = [a["base"] for a in f["arrows"]]
    if any(within(b, CIRCLE) for b in bases):
        return "circle"
    if any(within(b, CURVE) for b in bases):
        return "arc"
    if bases:
        return "linear"
    if f["contacts"]:
        return "contact"
    if f["fingermoves"]:
        return "fingers"
    return "none"


def arrow_direction(a: dict) -> str | None:
    """Where a straight arrow points: on the wall (22a–254) up, down and sideways, on the floor (265–287)
    forward, back and sideways; its rotation turns as a hand's does, mirrored for 8–f."""
    r = a["rot"] % 8
    ang = math.radians(90 + 45 * r) if a["rot"] < 8 else math.radians(90 - 45 * r)
    x, y = math.cos(ang), math.sin(ang)
    side = {"ipsi": max(x, 0), "contra": max(-x, 0)}
    if 0x22a <= a["base"] <= 0x254:
        return _label({**side, "up": max(y, 0), "down": max(-y, 0)})
    if 0x265 <= a["base"] <= 0x287:
        return _label({**side, "out": max(y, 0), "in": max(-y, 0)})
    return None


def touches_face(f: dict) -> bool:
    """The dominant hand, or a contact star, inside the head's box grown by a quarter."""
    hd, dom = f["head"], f["dom"]
    gx, gy = hd["w"] * 0.25, hd["h"] * 0.25
    inside = lambda x, y: hd["x"] - gx <= x <= hd["x"] + hd["w"] + gx and hd["y"] - gy <= y <= hd["y"] + hd["h"] + gy
    hand = not (dom["x"] > hd["x"] + hd["w"] + gx or dom["x"] + dom["w"] < hd["x"] - gx
                or dom["y"] > hd["y"] + hd["h"] + gy or dom["y"] + dom["h"] < hd["y"] - gy)
    return hand or any(inside(c["cx"], c["cy"]) for c in f["contacts"])


def below_shoulders(f: dict) -> bool:
    """The dominant hand under the shoulder line SignWriting draws below the head (S36d…)."""
    lines = [t for t in f["trunk"] if t["w"] > 2 * t["h"]]
    return bool(lines and f["dom"]) and f["dom"]["cy"] > min(t["cy"] for t in lines)


def location(f: dict, learnt: dict, handed_as: str | None = None) -> str:
    if f.get("rel") is not None:
        x, y = f["rel"]
        near = sorted(learnt["places"], key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)[:9]
        # the region first, then the place within it: the face's points split among mouth, cheek,
        # eye and chin and would lose to neutral space one by one (DGS AUGE, an index at the eye)
        regions = collections.Counter(REGION.get(p[2]) for p in near)
        top = max(regions.values())
        region = next(REGION.get(p[2]) for p in near if regions[REGION.get(p[2])] == top)
        if region == "face" and below_shoulders(f):
            region = "body"  # KSL 여자, DGS FRAU: under the shoulder line, whatever the points say
        within = [p for p in near if REGION.get(p[2]) == region]
        votes = collections.Counter(p[2] for p in within)
        place = next(p[2] for p in within if votes[p[2]] == max(votes.values())) if within else None
        if place is None and region == "body":
            place = "chest" if f["contacts"] else "neutral-space"
        if f["mouthing"] and REGION.get(place) == "face" and not touches_face(f):
            place = None  # under a row of mouthed faces, a hand that does not touch one is below them
        if place and (place not in ("weak-hand", "forearm") or f["left"]):
            return place
    if f["left"] and (handed_as or handed(f)) == "2h-asymmetric":
        r, l = f["dom"], f["left"][0]
        if math.hypot(r["cx"] - l["cx"], r["cy"] - l["cy"]) <= 1.7 * max(r["h"], l["h"]):
            return "weak-hand"
    if f["trunk"] or (not f["left"] and f["contacts"] and not f["head"]):
        return "chest"
    return "neutral-space"


def convert_v1(fsw: str, gloss: str, language: str, learnt: dict) -> dict | None:
    sign = parse_sign(fsw)
    if not sign:
        return None
    syms = sign["symbols"]
    if not syms:
        return None
    if max(s["x"] + s["w"] for s in syms) - min(s["x"] for s in syms) > 250:
        return None  # a phrase or a mouthed sentence written as one sign
    f = features(sign)
    if not f["dom"]:
        return None
    palm, fingers, _ = hand_directions(f["dom"])
    shape = handshape_of(f["dom"]["base"], learnt)
    dom = {"handshape": shape, "palm": palm, "fingers": fingers, "location": location(f, learnt)}
    kind = movement_kind(f)
    dom["movement"] = [] if kind in ("none", "fingers") else [{"type": "tap" if kind == "contact" else kind}]
    if kind == "linear":
        way = arrow_direction(f["arrows"][0])
        if way:
            dom["movement"][0]["direction"] = way
    later = [s for s in f["right"][1:] if s["base"] != f["dom"]["base"]]
    if later:
        dom["movement"].append({"type": "change", "handshape": handshape_of(later[0]["base"], learnt)})
    desc = {"schema": "marionet.signdesc/v0", "language": language, "gloss": gloss.upper(), "handed": handed(f),
            "dominant": dom, "source": {"dataset": "signpuddle", "fsw": fsw}}
    if desc["handed"] != "1h":
        nd = f["left"][0]
        npalm, nfingers, _ = hand_directions(nd)
        desc["nondominant"] = {"handshape": handshape_of(nd["base"], learnt), "palm": npalm, "fingers": nfingers}
    return desc



NUMBER_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                          "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
NUMBER_WORDS.update({w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())})


def gloss_number(gloss: str) -> int | None:
    """A gloss that is a number of two digits or more, in figures or in English words (FIFTY-EIGHT, ONE-HUNDRED-FOUR)."""
    g = gloss.strip().lower()
    if re.fullmatch(r"\d{2,}", g):
        return int(g)
    parts = [p for p in re.split(r"[\s\-]+", g) if p and p != "and"]
    if not parts or not all(p in NUMBER_WORDS or p in ("hundred", "thousand") for p in parts):
        return None
    total = cur = 0
    for p in parts:
        if p == "hundred":
            cur = max(cur, 1) * 100
        elif p == "thousand":
            total, cur = total + max(cur, 1) * 1000, 0
        else:
            cur += NUMBER_WORDS[p]
    n = total + cur
    return n if n >= 10 else None


def sequence_of_shapes(f: dict, gloss: str) -> list[dict] | None:
    """One hand making shape after shape: a number of two digits and more (24 is a 2 and then a 4, written
    side by side), or a word spelled letter by letter (DEC), its letters in a row or, as most writers of
    ASL and Libras set them, in a column (GENESIS, Libras BABA), read in the order the sign's spelling gives
    (PARE) or else left to right or top to bottom. None where the hands are two hands: a hand drawn mirrored
    is the left (BSL spells with both hands: PARENTS), and so is one a contact is drawn between (Czech INDEX).
    Until 2026-12-06 a column was read as its first and last letter (RESIDENCE: R, then E) and a word
    kept its first four letters."""
    hands = f["hands"]
    if len(hands) < 2 or any(h["rot"] >= 8 for h in hands):
        return None
    if gloss_number(gloss) is not None:
        return sorted(hands, key=lambda h: (h["order"], h["cx"]))
    if len(hands) < 3 or f["arrows"] or f["contacts"] or len({h["base"] for h in hands}) < 2:
        return None
    wide = max(h["cx"] for h in hands) - min(h["cx"] for h in hands)
    tall = max(h["cy"] for h in hands) - min(h["cy"] for h in hands)
    first = (lambda h: h["order"]) if f.get("spelled") else (lambda h: 0)
    if tall < 25:
        return sorted(hands, key=lambda h: (first(h), h["cx"]))
    if wide < 25:
        return sorted(hands, key=lambda h: (first(h), h["cy"]))
    return None


def movements_of(arrows: list[dict], right_hand: bool) -> list[dict]:
    """The IR movements an arrow or two of one hand say: a path and its way, a wrist's nod, a forearm's
    turn, a circle, each as many times as the arrow is drawn."""
    out = []
    for a in arrows:
        i = R.info(a["base"])
        d = R.arrow_direction(a, right_hand)
        k, n = i["kind"], i["count"]
        if k in ("straight", "diagonal", "travel"):
            m = {"type": "linear", "direction": d}
            if n > 1:
                m["reps"] = n
        elif k in ("back-and-forth", "zigzag"):
            m = {"type": "linear", "direction": d, "reps": max(n, 2)}
        elif k == "flex":
            m = {"type": "nod", "reps": n}
        elif k == "curve":
            m = {"type": "arc", "direction": d}
        elif k == "hump":
            m = {"type": "arc", "direction": d, **({"reps": n} if n > 1 else {})}
        elif k in ("loop", "circle", "spiral"):
            m = {"type": "circle", "reps": max(n, 2)}
        elif k == "rotation":
            m = {"type": "twist", "reps": n}
        elif k == "shake":
            m = {"type": "twist", "reps": 3}
        else:
            continue
        if m.get("reps") == 1:
            del m["reps"]
        same = next((o for o in out if o["type"] == m["type"] and o.get("direction") == m.get("direction")), None)
        if same:  # the same arrow drawn twice is the movement twice
            same["reps"] = max(same.get("reps", 1) + 1, 2)
            continue
        out.append(m)
    return out[:2]


def changes_of(syms: list[dict], learnt: dict, start_shape: str, has_path: bool) -> list[dict]:
    """A hand drawn again is where it ends: another handshape, or the palm turned."""
    if len(syms) < 2:
        return []
    a, b = syms[0], syms[-1]
    if b["base"] != a["base"]:
        shape = handshape_of(b["base"], learnt)
        if shape != start_shape:
            return [{"type": "change", "handshape": shape}]
        return []
    if (a["fill"], a["rot"] % 8) != (b["fill"], b["rot"] % 8):
        palm, fingers, _ = hand_directions(b)
        p0, f0, _ = hand_directions(a)
        if (palm, fingers) != (p0, f0) and abs(cos_dirs(palm, fingers)) <= 0.5:
            return [{"type": "change", "palm": palm, "fingers": fingers}]
    return []


def cos_dirs(a: str, b: str) -> float:
    pa, pb = a.split("+"), b.split("+")
    dot = sum(1 if p in pb else -1 if R.OPPOSITE[p] in pb else 0 for p in pa)
    return dot / math.sqrt(len(pa) * len(pb))


def moved_to(syms: list[dict]) -> str | None:
    """Where a hand drawn twice in the same shape goes, with no arrow: on the page, up, down or sideways."""
    if len(syms) < 2:
        return None
    a, b = syms[0], syms[-1]
    dx, dy = b["cx"] - a["cx"], b["cy"] - a["cy"]
    if math.hypot(dx, dy) < 1.2 * max(a["h"], a["w"]):
        return None
    right = a["rot"] < 8
    x = dx if right else -dx
    return R._label({"ipsi": max(x, 0), "contra": max(-x, 0), "up": max(-dy, 0), "down": max(dy, 0)})


def near_hand(sym: dict, hand: dict, k: float = 1.3) -> bool:
    return R.dist(sym, hand) <= k * max(hand["w"], hand["h"], 20)


# Where a symmetric sign's other hand is held apart from the dominant one: in front of the body. At the face
# the hand below came up across it (NACHDENKEN, the other forearm over the face, 2026-12-06).
APART_AT = {"neutral-space", "chest", "chest-front", "belly"}


def held_apart(r: dict, l: dict) -> dict | None:
    """Two hands of a symmetric or alternating sign written one above the other, upright (the wall plane):
    where the other hand is held from the dominant one, in centimetres: six for a hand's height of the page
    between them, 6 to 10 (JOY's and ENJOY's hands on the chest, CLIMB's); at 16 the lower arm hung at the
    hips (HOMOZIGOTOS, 2026-12-06), the dominant hand staying where its place is. Mirrored at one
    height they had met and crossed in the middle (2026-12-06). None for hands side by side or on a
    diagonal, or flat, where up the page is out from the body. Only in front of the body (APART_AT)."""
    if r["fill"] >= 3 or l["fill"] >= 3:
        return None
    dx, dy = abs(r["cx"] - l["cx"]), l["cy"] - r["cy"]
    if abs(dy) <= dx:
        return None
    cm = min(10, max(6, round(abs(dy) / max(r["h"], l["h"], 1) * 3) * 2))
    return {"down" if dy > 0 else "up": cm}


def body_touch(r: dict, l: dict, contacts: list[dict], hands: int) -> bool:
    """Two hands each beside a contact of their own touch the body (ENJOY, VACATION), unless more hands are
    drawn than two (a path in positions: FIELDS, PROBLEM, BISCUIT), the contacts are of a hand between two
    surfaces, or the hands touch each other: side by side and close (SHOES's fists, a touch over each), a
    contact between hands side by side (fingers rubbing, MATIÈRE), a star between hands one above the other
    (one striking the other, EDIFICAR, CORRECT). Rubs beside hands one above the other are on the body
    (JOY, RELIEF, ENJOY)."""
    if hands != 2 or any(R.info(c["base"]).get("between") for c in contacts):
        return False
    dx, dy = abs(r["cx"] - l["cx"]), abs(r["cy"] - l["cy"])
    d = math.hypot(dx, dy)
    if dy > dx:
        return all(R.info(c["base"])["kind"] == "rub" for c in contacts)
    if d <= 1.3 * max(r["w"], l["w"]):
        return False
    ux, uy = (l["cx"] - r["cx"]) / d, (l["cy"] - r["cy"]) / d
    for c in contacts:
        t = ((c["cx"] - r["cx"]) * ux + (c["cy"] - r["cy"]) * uy) / d
        perp = abs((c["cx"] - r["cx"]) * uy - (c["cy"] - r["cy"]) * ux)
        if (0.1 < t < 0.9 and perp < 0.4 * d) or 0.25 < t < 0.75:
            return False  # between them, or above or below the middle of the two (NAGER's stars, AARON's)
    return True


def convert(fsw: str, gloss: str, language: str, learnt: dict) -> dict | None:
    sign = parse_sign(fsw)
    if not sign:
        return None
    syms = sign["symbols"]
    if not syms:
        return None
    if max(s["x"] + s["w"] for s in syms) - min(s["x"] for s in syms) > 250:
        return None  # a phrase or a mouthed sentence written as one sign
    f = features(sign)
    if not f["dom"]:
        return None
    src = {"dataset": "signpuddle", "fsw": fsw}

    shapes = sequence_of_shapes(f, gloss)
    if shapes:
        first = shapes[0]
        palm, fingers, _ = hand_directions(first)
        f1 = dict(f, right=[first], left=[], dom=first)
        f1["rel"] = f.get("rel")
        letter = lambda base: SPELLED_LETTERS.get(f"{base:03x}") or handshape_of(base, learnt)
        dom = {"handshape": letter(first["base"]), "palm": palm, "fingers": fingers,
               "location": location(f1, learnt, "1h"), "movement": []}
        prev = dom["handshape"]
        for h in shapes[1:]:
            shape = letter(h["base"])
            if shape != prev:
                dom["movement"].append({"type": "change", "handshape": shape})
                prev = shape
        return {"schema": "marionet.signdesc/v0", "language": language, "gloss": gloss.upper(), "handed": "1h",
                "dominant": dom, "source": src}

    right, left = f["right"], f["left"]
    dom_sym = right[0]
    right_hand = dom_sym["rot"] < 8
    arrows = [s for s in syms if R.info(s["base"])["cls"] == "arrow"]
    contacts = [s for s in syms if R.info(s["base"])["cls"] == "contact"]
    fingermoves = [s for s in syms if R.info(s["base"])["cls"] == "finger"]
    dynamics = {R.info(s["base"])["kind"] for s in syms if R.info(s["base"])["cls"] == "dynamic"}
    limbs = [s for s in syms if R.within(s["base"], R.LIMB)]
    two = bool(left)
    if two:
        hands_drawn = right[:1] + left[:1]
        r_arrows = [a for a in arrows if R.owner(a, hands_drawn) in ("right", "both")]
        l_arrows = [a for a in arrows if R.owner(a, hands_drawn) in ("left", "both")]
    else:
        r_arrows, l_arrows = arrows, []

    # how the two hands go together
    handed_as = "1h"
    each = False
    if two:
        l0 = left[0]
        # a contact by each hand and not between them: both hands touch the body (JOY, HAVE)
        own = lambda c, h, o: R.dist(c, h) < R.dist(c, o) and near_hand(c, h, 1.2) and not near_hand(c, o, 0.9)
        each = any(own(c, dom_sym, l0) for c in contacts) and any(own(c, l0, dom_sym) for c in contacts)
        if (not each and len(contacts) == 2 and contacts[0]["base"] == contacts[1]["base"]
                and R.info(contacts[0]["base"])["kind"] == "rub" and not R.info(contacts[0]["base"])["between"]):
            # two rubs, one beside each hand (JOY, ENJOY, APPRECIATE: the hands one above the other, the upper
            # hand's rub between them): each hand rubs the body. Not two stars, which between two hands are
            # the hands striking each other (CORRECT, DEZELFDE), 2026-12-06
            c, d = contacts
            mine = R.dist(c, dom_sym) + R.dist(d, l0)
            theirs = R.dist(c, l0) + R.dist(d, dom_sym)
            each = min(mine, theirs) < 0.7 * max(mine, theirs) and all(
                near_hand(x, h, 1.2) for x, h in ((c, dom_sym), (d, l0)) if mine <= theirs) and all(
                near_hand(x, h, 1.2) for x, h in ((c, l0), (d, dom_sym)) if theirs < mine)
        r_moves = bool(r_arrows) or any(near_hand(m, dom_sym) for m in fingermoves) or each
        l_moves = bool(l_arrows) or ("simultaneous" in dynamics and r_moves) or each
        stacked = (abs(dom_sym["cy"] - l0["cy"]) > abs(dom_sym["cx"] - l0["cx"])
                   and R.dist(dom_sym, l0) <= 1.7 * max(dom_sym["h"], l0["h"]))
        between = any(R.dist(c, dom_sym) + R.dist(c, l0) <= 1.6 * R.dist(dom_sym, l0) + 30 for c in contacts)
        alternating = bool({"alternating", "every-other"} & dynamics) or any(
            R.owner(a) == "both" and R.info(a["base"])["alternating"] for a in arrows) or (
            # each hand going back and forth: by turns (EXPLAIN, WHICH, RACE)
            any(R.info(a["base"])["alternating"] for a in r_arrows if a not in l_arrows)
            and any(R.info(a["base"])["alternating"] for a in l_arrows if a not in r_arrows))
        if r_moves and l_moves:
            ra = next((a for a in r_arrows if a not in l_arrows), None)
            la = next((a for a in l_arrows if a not in r_arrows), None)
            if ra and la and R.info(ra["base"])["plane"] == R.info(la["base"])["plane"]:
                # up against down, or out against in, on the page: the hands take turns
                alternating = alternating or R.opposite(R.arrow_direction(ra, True), R.arrow_direction(la, True))
            handed_as = "2h-alternating" if alternating else "2h-symmetric"
        elif (not r_moves and not l_moves and not stacked and dom_sym["base"] == l0["base"]
              and R.dist(dom_sym, l0) > 0.9 * max(dom_sym["w"], l0["w"], dom_sym["h"], l0["h"])):
            handed_as = "2h-symmetric"  # side by side and apart, the same shape: touching each other (LICENSE) or not
        else:
            handed_as = "2h-asymmetric"
        if handed_as != "2h-asymmetric" and group_of(dom_sym["base"]) != group_of(l0["base"]):
            handed_as = "2h-asymmetric"

    palm, fingers, _ = hand_directions(dom_sym)
    shape = handshape_of(dom_sym["base"], learnt)
    where = location(f, learnt, handed_as)
    if two and each and handed_as != "2h-asymmetric" and where == "neutral-space" and body_touch(dom_sym, left[0], contacts, len(f["hands"])):
        # each hand touching on its own and no head drawn: the hands touch the body, at the chest (ENJOY,
        # TIRED, CLOTHES, VACATION), where they had stayed in the air (2026-12-06)
        where = "chest"
    nondominant = None
    if handed_as == "2h-asymmetric":
        l0 = left[0]
        # on the other hand where drawn close to it, above, below or beside it (WORK's fists side by side)
        close = R.dist(dom_sym, l0) <= 1.5 * max(dom_sym["h"], dom_sym["w"], l0["h"], l0["w"])
        touching = any(near_hand(c, l0, 1.2) for c in contacts)
        if (close or touching) and REGION.get(where) != "face":
            where = "weak-hand"
        npalm, nfingers, _ = hand_directions(l0)
        nondominant = {"handshape": handshape_of(l0["base"], learnt), "palm": npalm, "fingers": nfingers}
    elif handed_as != "1h":
        l0 = left[0]
        npalm, nfingers, _ = hand_directions(l0)
        nondominant = {"handshape": handshape_of(l0["base"], learnt), "palm": npalm, "fingers": nfingers}
    if limbs and any(near_hand(l, dom_sym, 2.5) for l in limbs) and REGION.get(where) != "face":
        limb = min(limbs, key=lambda l: R.dist(l, dom_sym))
        where = "upper-arm" if dom_sym["cy"] < limb["y"] + limb["h"] * 0.45 else "forearm"
        handed_as = "2h-asymmetric"
        nondominant = nondominant or {"handshape": "S"}
        nondominant["location"] = "base-hand"

    moves = movements_of(r_arrows, right_hand)
    # contacts: a touch alone is a tap; a touch after the path is where the path arrives
    mine = [c for c in contacts if not two or handed_as == "2h-asymmetric" or near_hand(c, dom_sym, 2.0)] or contacts
    if mine:
        c0 = min(mine, key=lambda c: c["order"])
        ci = R.info(c0["base"])
        if not moves:
            if ci["kind"] == "rub":
                moves = [{"type": "circle", "reps": 2}]
            elif ci["kind"] in ("touch", "strike", "brush", "grasp", "surface"):
                moves = [{"type": "tap", **({"reps": ci["count"]} if ci["count"] > 1 else {})}]
        else:
            m0 = moves[0]
            after = sign["spelled"] and all(c["order"] > a["order"] for c in mine for a in r_arrows[:1])
            if (ci["kind"] in ("touch", "strike") and after and not near_hand(c0, dom_sym, 1.0)
                    and m0["type"] in ("linear", "arc") and m0.get("direction")):
                m0["contact"] = "end"
            elif ci["count"] > 1 and m0["type"] in ("linear", "arc") and "reps" not in m0:
                m0["reps"] = 2
    # finger movements near the hand change its shape
    fm = [m for m in fingermoves if not two or near_hand(m, dom_sym, 2.0)]
    ends = changes_of(right, learnt, shape, bool(moves))
    if any("palm" in e for e in ends):
        # a forearm's turn drawn with the hand where it ends is the palm turning, once
        moves = [m for m in moves if m["type"] != "twist"]
    if not ends and fm:
        i = R.info(fm[0]["base"])
        to = R.finger_change(i["kind"], shape)
        if to:
            ends = [{"type": "change", "handshape": to, **({"reps": 2} if i["count"] > 1 or i["kind"] == "hinge" else {})}]
        elif i["kind"] == "finger-contact" and not moves:
            moves = [{"type": "tap"}]
    if not moves and not ends:
        way = moved_to(right)
        if way:
            moves = [{"type": "linear", "direction": way}]
    dom = {"handshape": shape, "palm": palm, "fingers": fingers, "location": where, "movement": moves + ends}
    if handed_as in ("2h-symmetric", "2h-alternating") and nondominant and where in APART_AT:
        apart = held_apart(dom_sym, left[0])
        if apart and nondominant.get("palm"):
            nondominant["offset"] = apart
    desc = {"schema": "marionet.signdesc/v0", "language": language, "gloss": gloss.upper(), "handed": handed_as,
            "dominant": dom, "source": src}
    if handed_as != "1h" and nondominant:
        desc["nondominant"] = nondominant
    return desc


def choose(convs: list[dict]) -> dict:
    """Of a gloss's variants, the one most like the others: SignPuddle's first is often a rarer form."""
    keys = lambda c: (c["dominant"]["handshape"], c["handed"].split("-")[0], c["dominant"]["location"],
                      (c["dominant"]["movement"] or [{}])[0].get("type"))
    ks = [keys(c) for c in convs]
    scores = [sum(sum(x == y for x, y in zip(k, o)) for o in ks) for k in ks]
    return convs[scores.index(max(scores))]


# Symbols ASL writes too seldom to learn, read off their glyphs (the commonest in DGS, LSE and Libras).
MANUAL_SHAPES = {
    "1ed": "baby_c", "1d2": "F", "18c": "W", "1d3": "F", "16c": "C", "1de": "L", "1f8": "A", "10c": "1",
    "1f1": "G", "1ef": "G", "160": "B", "1df": "L", "1f2": "G", "17f": "bent_b", "175": "O", "13d": "3",
    "1e4": "D", "158": "curved_5", "127": "bent_v", "17c": "flat_b", "129": "T", "1d0": "F", "113": "V",
    "1a7": "5", "173": "flat_o", "18b": "curved_5", "174": "O", "19d": "Y", "156": "C", "1cf": "F",
    "112": "bent_v", "145": "curved_5", "179": "bent_b", "1e2": "X", "109": "X", "1a3": "Y", "124": "V",
    "17b": "open_b", "12b": "3", "198": "I", "10f": "1", "1c2": "open_8", "166": "open_b", "189": "W",
    "16e": "bent_b", "1a5": "F", "161": "open_b", "1f6": "10",
}


# Symbols whose name says the shape and the learnt table says another: learning pairs a SignPuddle sign with an
# ASL-LEX sign by gloss, and a variant or a number sign under the same gloss can outvote the symbol (2026-12-06).
# HAND-CIRCLE INDEX RING LITTLE is the 8 (the middle finger on the thumb), learnt as 1 from number signs;
# HAND-FIST INDEX MIDDLE RING is W, learnt as 5; HAND-FIST THUMB BETWEEN INDEX MIDDLE is T, learnt as baby_o;
# the hinges (fingers straight, bent at the knuckles) are bent B, learnt as flat_b, 8 or C. On the 405 ASL
# signs scored (held out of the learning) the shape went from 75.1% to 78.0% right, its family 83.7% to 84.9%.
# In a word spelled letter by letter, the letters these symbols are in every one-handed alphabet of the
# puddles (each puddle's own letter signs: ASL, Libras, LSQ, DGS, Honduran, Tunisian): two fingers and three
# bent at the knuckle over the thumb, N and M, which the table learnt from ASL-LEX reads as H and 8
# (CLEMENT had been C-L-E-8-E-H-T). Elsewhere they are a bent H and three fingers bent, and stay as read.
SPELLED_LETTERS = {"119": "N", "18d": "M"}
NAMED_SHAPES = {"1bb": "8", "186": "W", "1fb": "T", "17d": "bent_b", "180": "bent_b", "182": "bent_b", "14b": "bent_b",
                # (2026-12-06) FIST INDEX MIDDLE BENT and FIST INDEX MIDDLE THUMB BENT are the bent V (STEAL's
                # end), read V and 1; HINGE INDEX MIDDLE RING CONJOINED is the M of every alphabet, read 8;
                # HINGE INDEX THUMB OPEN an open beak (CROW, CLOSE-EYES before it shuts), read G, which is closed;
                # CLAW the bent 5, read a flat hand
                "110": "bent_v", "122": "bent_v", "18d": "M", "1ee": "baby_c", "166": "curved_5"}


def handshape_of(base: int, learnt: dict) -> str:
    key = f"{base:03x}"
    return (NAMED_SHAPES.get(key) or learnt["shapes"].get(key) or MANUAL_SHAPES.get(key)
            or learnt["groups"].get(f"{group_of(base):03x}") or "5")


# --- learning and scoring on ASL --------------------------------------------------------------------------

def norm(s: str) -> str:
    s = re.sub(r"[_\-]+", " ", s.lower())
    s = re.sub(r"\s*\(.*?\)|\s*\d+$", "", s)
    return re.sub(r"[^a-z0-9' ]+", "", s).strip()


def gloss_keys(sign: dict) -> set[str]:
    keys = {norm(sign.get("gloss", ""))}
    keys |= {norm(t) for t in sign.get("spoken", [])}
    keys |= {norm(a) for a in (sign.get("source") or {}).get("aliases", []) or []}
    return {k for k in keys if k}


def puddle_index(entries: list[dict]) -> dict[str, list[str]]:
    idx = collections.defaultdict(list)
    for e in entries:
        for g in e["glosses"]:
            for part in re.split(r"[,;/]", g):
                k = norm(part)
                if k and len(k.split()) <= 4:
                    idx[k].append(e["fsw"])
    return idx


def first_fsw(sign: dict, idx: dict) -> list[str]:
    # shortest key first, ties by the key: a set's order changes with the run's hash seed, and with it the
    # score moved by half a point (shape 77.8% to 78.3% on the same code, 2026-12-06)
    for k in sorted(gloss_keys(sign), key=lambda k: (len(k), k)):
        if k in idx:
            return idx[k]
    return []


def learn(asllex: list[dict], idx: dict, exclude: set[str]) -> dict:
    pairs = collections.defaultdict(collections.Counter)
    groups = collections.defaultdict(collections.Counter)
    places = collections.defaultdict(list)
    for s in asllex:
        if not s.get("compileReady") or gloss_keys(s) & exclude:
            continue
        shape = s["dominant"]["handshape"]
        if not isinstance(shape, str):
            continue
        for fsw in first_fsw(s, idx)[:3]:
            sign = parse_sign(fsw)
            if not sign:
                continue
            f = features(sign)
            if not f["dom"]:
                continue
            pairs[f"{f['dom']['base']:03x}"][shape] += 1
            groups[f"{group_of(f['dom']['base']):03x}"][shape] += 1
            if f.get("rel") is not None and s["dominant"].get("location"):
                places[s["dominant"]["location"]].append(f["rel"])
    shapes = {}
    for base, c in pairs.items():
        top, n = c.most_common(1)[0]
        if n >= 2:
            shapes[base] = top
    return {
        "comment": "Learnt from SignPuddle ASL (sgn4) against ASL-LEX 2.0 by gloss; see scripts/fsw_signdesc.py",
        "shapes": dict(sorted(shapes.items())),
        "groups": {g: c.most_common(1)[0][0] for g, c in sorted(groups.items())},
        # every (x, y, place) seen with a head: places beside the head are told by their nearest neighbours
        "places": sorted([round(x, 2), round(y, 2), k] for k, v in places.items() if len(v) >= 3 for x, y in v),
        "counts": {base: dict(c.most_common(4)) for base, c in sorted(pairs.items())},
    }


FAMILY = {"open_b": "B", "flat_b": "B", "bent_b": "B", "curved_5": "5", "open_8": "5", "baby_o": "F", "flat_o": "O",
          "X": "1", "G": "1", "D": "1", "H": "V", "R": "V", "3": "V", "K": "V", "P": "V", "W": "V", "E": "S",
          "T": "S", "A": "S", "10": "S", "baby_c": "C", "bent_v": "V"}

REGION = {"forehead": "face", "eye": "face", "nose": "face", "mouth": "face", "chin": "face", "cheek": "face",
          "ear": "face", "head": "face", "neck": "body", "shoulder": "body", "chest": "body", "chest-front": "body",
          "belly": "body", "neutral-space": "neutral", "neutral-space-high": "neutral", "weak-hand": "hand",
          "forearm": "hand"}


def axis(label: str) -> str:
    return (label or "").split("+")[0]


def move_class(sign: dict) -> str:
    moves = [m for m in sign["dominant"].get("movement", []) if m.get("type") not in ("change",)]
    if not moves:
        return "none"
    t = moves[0]["type"]
    return {"move": "linear", "present": "linear", "hook": "arc", "trace": "linear", "nod": "none",
            "twist": "none", "whisker": "linear"}.get(t, t)


def move_type(sign: dict) -> str:
    """The first movement as the player plays it: a path, an arc, a circle, a tap, a nod, a twist, a change."""
    moves = sign["dominant"].get("movement", [])
    if not moves:
        return "none"
    t = moves[0]["type"]
    return {"move": "linear", "present": "linear", "hook": "arc", "trace": "linear", "whisker": "linear"}.get(t, t)


def repeated(sign: dict) -> bool:
    return any((m.get("reps") or 1) > 1 for m in sign["dominant"].get("movement", []))


def path_way(sign: dict) -> str | None:
    for m in sign["dominant"].get("movement", []):
        if m.get("type") in ("linear", "arc") and m.get("direction"):
            return m["direction"].split("+")[0]
    return None


def score(show: int) -> None:
    entries = read_spml(SPML)
    idx = puddle_index(entries)
    core = [s for s in json.loads(CORE.read_text())["signs"] if s.get("review", {}).get("status") == "approved"]
    asllex = json.loads(ASLLEX.read_text())["signs"]
    test_keys = set().union(*(gloss_keys(s) for s in core))
    learnt = learn(asllex, idx, test_keys)
    rows = []
    for s in core:
        if isinstance(s["dominant"].get("handshape"), list) or "/fs/" in s["id"]:
            continue
        options = first_fsw(s, idx)
        if not options:
            continue
        conv = convert_v1 if os.environ.get("FSW_V1") else convert
        convs = [c for c in (conv(o, s["gloss"], "ase", learnt) for o in options[:6]) if c]
        if not convs:
            continue
        want = {"family": FAMILY.get(s["dominant"]["handshape"], s["dominant"]["handshape"]),
                "shape": s["dominant"]["handshape"], "handed": s["handed"].split("-")[0],
                "region": REGION.get(s["dominant"].get("location"), "other"), "loc": s["dominant"].get("location"),
                "palm": axis(s["dominant"].get("palm")), "fingers": axis(s["dominant"].get("fingers")),
                "move": move_class(s), "handed4": s["handed"], "mtype": move_type(s), "reps": repeated(s),
                "way": path_way(s), "nd": FAMILY.get((s.get("nondominant") or {}).get("handshape"), (s.get("nondominant") or {}).get("handshape"))}

        def got(c: dict) -> dict:
            d = c["dominant"]
            return {"family": FAMILY.get(d["handshape"], d["handshape"]), "shape": d["handshape"], "handed": c["handed"].split("-")[0], "region": REGION.get(d["location"], "other"),
                    "loc": d["location"], "palm": axis(d["palm"]), "fingers": axis(d["fingers"]), "move": move_class(c),
                    "handed4": c["handed"], "mtype": move_type(c), "reps": repeated(c), "way": path_way(c),
                    "nd": FAMILY.get((c.get("nondominant") or {}).get("handshape"), (c.get("nondominant") or {}).get("handshape"))}

        firsts = got(choose(convs))
        hits = {k: firsts[k] == want[k] for k in want}
        best = {k: any(got(c)[k] == want[k] for c in convs) for k in want}
        rows.append({"id": s["id"], "want": want, "got": firsts, "hit": hits, "best": best, "variants": len(convs)})
    n = len(rows)
    print(f"{len(entries)} SignPuddle ASL entries; {len(core)} approved core signs; {n} found in SignPuddle by gloss")
    print(f"learnt {len(learnt['shapes'])} handshape symbols, {len(learnt['places'])} hand places beside a head")
    print(f"{'':10} chosen variant  best of variants")
    for k in ("shape", "family", "handed", "region", "loc", "palm", "fingers", "move", "handed4", "mtype", "reps"):
        a = sum(r["hit"][k] for r in rows) / n
        b = sum(r["best"][k] for r in rows) / n
        print(f"{k:10} {a:6.1%}          {b:6.1%}")
    ways = [r for r in rows if r["want"]["way"]]
    print(f"{'way':10} {sum(r['hit']['way'] for r in ways) / len(ways):6.1%}          of {len(ways)} with a path")
    nds = [r for r in rows if r["want"]["handed4"] == "2h-asymmetric"]
    print(f"{'nd shape':10} {sum(r['hit']['nd'] for r in nds) / len(nds):6.1%}          of {len(nds)} with a base hand")
    whole = sum(r["hit"]["handed"] and r["hit"]["family"] and r["hit"]["region"] and r["hit"]["palm"] and r["hit"]["mtype"]
                for r in rows) / n
    print(f"handed, shape family, region, palm and movement together: {whole:.1%}")
    for k in ("handed4", "mtype"):
        c = collections.Counter((r["want"][k], r["got"][k]) for r in rows if not r["hit"][k])
        print(f"commonest {k} misses (wanted, got):", c.most_common(10))
    both = sum(r["hit"]["family"] and r["hit"]["region"] for r in rows) / n
    print(f"shape family + region together (chosen variant): {both:.1%}")
    misses = collections.Counter((r["want"]["shape"], r["got"]["shape"]) for r in rows if not r["hit"]["shape"])
    print("commonest handshape misses (wanted, got):", misses.most_common(12))
    lmiss = collections.Counter((r["want"]["loc"], r["got"]["loc"]) for r in rows if not r["hit"]["region"])
    print("commonest region misses (wanted, got):", lmiss.most_common(10))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps({"learnt": learnt, "rows": rows}, indent=1))
    for r in rows[:show]:
        print(r["id"], {k: (r["want"][k], r["got"][k]) for k in r["want"] if not r["hit"][k]})


def slug(text: str) -> str:
    import unicodedata

    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^\w]+", "-", t).strip("-") or "sign"


def clean_gloss(g: str) -> str:
    """A dictionary's word without its numbering: "serpiente 14", "보지못하다1_1_2", "도박(4)", "casa_2"."""
    g = re.sub(r"\s*\(\d+\)\s*$", "", g.strip())
    g = re.sub(r"[\s_\-]*\d+(?:[_\-]\d+)*$", "", g)
    return g.strip()


# Letters a keyboard without them is written around, which NFKD does not take apart: Maltese ħ (Oht for
# oħt), the ligatures (oeuvre for œuvre). Not ß: Swiss German writes ss.
UNLIGATED = str.maketrans({"ħ": "h", "œ": "oe", "æ": "ae"})


def fold(word: str) -> str:
    import unicodedata

    return "".join(ch for ch in unicodedata.normalize("NFKD", word.lower().translate(UNLIGATED)) if not unicodedata.combining(ch))


BRACKET = re.compile(r"\s*\(([^()]*)\)\s*$")
# A dictionary that names its signs by a word's root: International Sign's SignPuddle writes Esperanto
# without its endings (trov, kant, danc), and the root of a verb, noun or adjective is all three
ENDINGS = {"epo": ("i", "o", "a", "e")}


def headword(gloss: str) -> tuple[str, str | None]:
    """A gloss without the note in brackets after it, and the note: "Jueves (Thursday)", "aîné
    (personne âgée)", "Wirt_1 (Krl)". The note is a gloss's English in some dictionaries."""
    g = clean_gloss(gloss)
    m = BRACKET.search(g)
    if not m or not m.start():
        return g, None
    return clean_gloss(g[:m.start()]), m.group(1).strip() or None


# Letters a dictionary may have lost: SignPuddle's Swiss German dictionary (sgn48) has 11 terms with
# a letter outside ASCII in 12,679, DGS's 7%, and writes GEFHL for Gefühl, BERWINDEN for überwinden
DROPPED = {"deu": "äöü"}
DROPPED_SHARE = 0.005  # under this share of glosses with one of the letters, the dictionary lost them


def dropped_letters(entries: list[dict], gloss_lang: str) -> str:
    letters = DROPPED.get(gloss_lang, "")
    terms = [g for e in entries for g in e["glosses"]]
    if not letters or not terms:
        return ""
    have = sum(1 for g in terms if any(c in g.lower() for c in letters))
    return letters if have / len(terms) < DROPPED_SHARE else ""


def restore(word: str, letters: str, known: tuple[set, set]) -> str:
    """A word with the letters its dictionary dropped put back (one, else two), where exactly one way
    of doing so gives a word of the language, an entry before a form: GEFHL is GEFÜHL, RCKEN RÜCKEN
    (Rücken, not röcken, a form of Rock). Else the word as it is. `known`: (entries, forms)."""
    entries, forms = known
    if len(word) < 2 or word.lower() in entries or word.lower() in forms:
        return word

    def put(w: str, i: int, c: str) -> str:
        upper = w[i - 1: i].isupper() and (i == len(w) or w[i:i + 1].isupper() or i == 1 and len(w) > 1 and w[1:2].isupper())
        upper = upper or (i == 0 and w[:2].isupper())
        return w[:i] + (c.upper() if upper else c) + w[i:]

    tried = {word}
    for _ in range(2):
        found = {}
        for w in list(tried):
            for i in range(len(w) + 1):
                for c in letters:
                    candidate = put(w, i, c)
                    tried.add(candidate)
                    if candidate.lower() in entries or candidate.lower() in forms:
                        found[candidate.lower()] = candidate
        for kind in (entries, forms):
            one = [w for k, w in found.items() if k in kind]
            if len(one) == 1:
                return one[0]
            if one:
                return word
    return word


def restore_gloss(gloss: str, letters: str, known) -> str:
    return re.sub(r"[^\W\d_]+", lambda m: restore(m.group(0), letters, known), gloss)


# Words of a nearby language that a dictionary's words are looked up in where its own language has
# none: the Slovene of the Yugoslav dictionary (dobrota, recepcija) in Croatian and Serbian, Norwegian in Danish
SIBLINGS = {"slv": ["hrv", "srp"], "nor": ["dan"]}


class Forms(dict):
    """A table's inflected forms, and its verbs' forms by their spelling without marks, where only one
    verb's form folds to it (a verb: its first English is "to …"): Maltese NAHDEM is naħdem, a form of ħadem, NIGRI nigri, of ġera. Those are
    read only in a dictionary that writes almost none of its marks (RARELY_MARKED): elsewhere a word
    without them is more often a name (Olten is not ölten, of ölen; Flavia not flávia, of flávio), and a
    noun's form a place (Maltese Xagħra, Baħrija)."""
    unmarked: dict = {}

    def get(self, key, default=None):
        if key in self:
            return self[key]
        if RARELY_MARKED and key in self.unmarked:
            return self.unmarked[key]
        return default


def meaning_tables(gloss_lang: str, also: list[str], reach: dict | None = None) -> list[tuple[str, str, dict, dict, dict]]:
    """The English of the gloss language's words, then of its SIBLINGS', then of the languages a
    dictionary mixes in (Maltese's "Hobz / Bread"), from glottosphere's scripts/build/export_gloss_meanings.py:
    per language (code, kind, its words' English, the same by folded spelling, its inflected forms'
    entries ({iso}.forms.json: estrellas, estrella)), so that a sign named by a form has its word's
    English. English mixed into another language's dictionary counts only for the words a concept is
    named by (`reach`): "woman", "elephant", not "tst" or "bh"."""
    global REACH
    REACH = reach or REACH
    tables = []
    kinds = [(gloss_lang, "own")] + [(c, "sibling") for c in SIBLINGS.get(gloss_lang, [])] + [(c, "also") for c in also]
    for code, kind in kinds:
        path = GLOSSES / f"{code}.json"
        if not path.exists():
            continue
        english = json.loads(path.read_text())
        forms_path = GLOSSES / f"{code}.forms.json"
        forms = json.loads(forms_path.read_text()) if forms_path.exists() else {}
        if kind == "also" and code == "eng":
            english = {w: m for w, m in english.items() if len(w) >= 3 and (reach is None or w in reach)}
            # a form only where it is a concept's gloss too, as the table's words are: LSF's DIED is die, Libras'
            # PRINCIPLES principle (the export files such a form under its word, self_forms())
            forms = {f: l for f, l in forms.items() if len(f) >= 3 and reach is not None and f in reach}
        folded = {}
        for word, meanings in english.items():
            folded.setdefault(fold(word), meanings)
        unmarked = {}
        for form, lemma in forms.items():
            if fold(form) != form and len(form) > 3:  # three letters fold to too much: mea, "medium-sized"
                unmarked.setdefault(fold(form), set()).add(lemma)
        forms = Forms(forms)
        lesser_path = GLOSSES / f"{code}.lesser.json"  # export_gloss_meanings.py's lesser_twins(): rather_marked()
        forms.lesser = json.loads(lesser_path.read_text()) if kind != "also" and lesser_path.exists() else {}
        cased_path = GLOSSES / f"{code}.cased.json"  # export_gloss_meanings.py's cased_names(): names_capitalised()
        forms.cased = json.loads(cased_path.read_text()) if kind != "also" and cased_path.exists() else {}
        names_path = GLOSSES / "eng.names.json"  # English's names that are a word in lower case too: China, china
        if code == "eng" and kind != "also" and names_path.exists():
            for lower, names in json.loads(names_path.read_text()).items():
                forms.cased[lower] = list(dict.fromkeys(forms.cased.get(lower, []) + names))
        forms.unmarked = {f: next(iter(lemmas)) for f, lemmas in unmarked.items()
                          if len(lemmas) == 1 and f not in english and f not in folded
                          and (english.get(next(iter(lemmas))) or ["-"])[0].startswith("to ")}
        tables.append((code, kind, english, folded, forms))
    return tables


# What a dictionary writes besides its words: ".LSC vocab Alfabeto" (a note), "#fysikk" (a tag),
# "liste: ADJECTIF", "S3-05007-K" (a catalogue number), "EAP_targa", "22-6006-359516"
# "성폭행1_보류": a KSL sign the dictionary holds back (보류, on hold)
# Thai Sign Language names the vowels and tone marks of the alphabet (สระอี, the vowel ii; ไม้เอก,
# the first tone mark): letters, not words; their syllables are not อี "it" and โอ "tuna"
# (a vowel is named on its carrier อ: สระอา, สระเอ; สระว่ายน้ำ is a swimming pool)
THAI_LETTER_NAME = re.compile(r"^(?:สระ[เแโใไ]?อ|ไม้(?:เอก|โท|ตรี|จัตวา|ไต่คู้|ยมก|หันอากาศ|มลาย|ม้วน|ทัณฑฆาต))")
# The hand a sign is made with, noted after its word: VGT's "kus in hand (re)" and "(li)" (rechts, links)
SIDE_NOTE = re.compile(r"(?:re|li|rechts|links|izq|der|izda|dcha|esq|dir|rh|lh)", re.I)
NOT_A_WORD = re.compile(r"^(?:[.#]|[Ll]iste\s*:|[A-Z]\d-\d|[A-Z]{2}_\d)|^[\d\s\-_.:/]+$|_보류$")
# LSC and others mark a sign's grammar on its word: cuánto-INT, alumno-PL, chico-PL
GRAMMAR_TAG = re.compile(r"-(?:INT|PL|NEG|POS|LOC|CL|IMP|DIR|INTERR|QU)\b")
# The side a Spanish-glossed sign is made on: "apoyar-izq", "río-der"
SIDE = re.compile(r"[-_](?:izq|der|izda|dcha|esq|dir)$")
# A Korean sign named as a variant of another: 탄핵의 변이형 (the variant of 탄핵), 물고기1의 변이형
KOREAN_VARIANT = re.compile(r"\d*[A-Z]?\s*의\s*변이형\s*\d*[A-Z]?$")
HANGUL = re.compile(r"[\uac00-\ud7a3]")
REFLEXIVE = {"ces": (" se", " si"), "slk": (" sa", " si"), "pol": (" się",), "slv": (" se", " si"), "hrv": (" se",),
             "srp": (" se",), "deu": (" sich",)}
SPLIT = re.compile(r"\s*(?:/|;|,|\s\|\s|\s-\s)\s*")
# Languages that write a compound as one word: Norwegian's dictionary writes "vill-svin" for villsvin
CLOSED_COMPOUNDS = {"nor", "dan", "swe", "isl", "deu", "nld", "fin", "epo"}
# How a keyboard without a language's letters spells them: Norwegian "noeyaktig" (nøyaktig), German
# "kraeftig" (kräftig), Esperanto's h-system "vengh" (venĝ), International Sign's roots
ASCII_SPELLINGS = {
    "nor": (("oe", "ø"), ("ae", "æ"), ("aa", "å")), "dan": (("oe", "ø"), ("ae", "æ"), ("aa", "å")),
    "swe": (("ae", "ä"), ("oe", "ö"), ("aa", "å")), "deu": (("ae", "ä"), ("oe", "ö"), ("ue", "ü")),
    "epo": (("ch", "ĉ"), ("gh", "ĝ"), ("hh", "ĥ"), ("jh", "ĵ"), ("sh", "ŝ")),
}


def readings(word: str, code: str | None = None) -> list[str]:
    """The spellings a dictionary's word may be looked up by, as written first: "brosse_à_dents" is
    "brosse à dents", "cuánto-INT" "cuánto", "1.없다" "없다", "물고기1의 변이형" "물고기", "Tu!!" "Tu";
    in a language of CLOSED_COMPOUNDS "vill-svin" is villsvin, and ASCII_SPELLINGS undoes a keyboard's."""
    w = re.sub(r"^\d+(?:-\d+)?\s*[.)]\s*", "", word.strip())
    w = KOREAN_VARIANT.sub("", w.replace("(동의어)", ""))
    w = GRAMMAR_TAG.sub("", w)
    if HANGUL.search(w):
        # KSL's "(최지혜)진하다": a signer's name before the word; "입1+심심": a compound's parts
        w = re.sub(r"^\([^)]*\)\s*", "", w)
        w = re.sub(r"\d+[A-Z]?", "", w.replace("[", "").replace("]", "")).replace("+", " ")
    # a variant's letter or number, as Czech's "výborný B", LSQ's "rappeler-b", "bylo^"
    w = re.sub(r"(?<=[a-zà-ÿ\u0100-\u024f])(?:\s+[A-Z]|-[a-z])$", "", w)
    w = SIDE.sub("", w)
    # a catalogue number or a variant's number: DSGS's "SPORT-05062-V", "WACHSEN-C-S3-00190-V",
    # "MILCH-2V", "LANGWEILIG-2-", the international sign of a country ("Venezuela-int"), Maltese "NESA_1"
    w = w.rstrip("-")
    w = re.sub(r"[-_](?:[A-Z]-)?(?:S\d-)?\d{3,}(?:-[A-Z])?$|(?<=[^\W\d_]{2})(?:_\d{1,2}|-\d{1,2}[A-Za-z]?)$|-int$", "", w, flags=re.I)
    # a word and the name of the story's character it was signed by: "ERDBEERE--BABU-"
    w = re.sub(r"^([^\W\d_]+)--[^\W\d_]+-?$", r"\1", w)
    w = w.strip(" !?¿¡.:;'\"^*-")
    out = [w]
    spaced = re.sub(r"\s+", " ", re.sub(r"[_\-‐]+", " ", w)).strip()
    if spaced != w:
        out.append(spaced)
    if code in CLOSED_COMPOUNDS and re.search(r"[_\-‐]", w):
        out.append(re.sub(r"[_\-‐\s]+", "", w))
    for old, new in ASCII_SPELLINGS.get(code, ()):
        out += [r.replace(old, new) for r in out if old in r]
    return [r for r in dict.fromkeys(out) if r]


# English's translation tables give another language's familiar "you" as "thou" (Spanish tú, Albanian ti),
# and its "who" as the object's "whom" first (Spanish quien): a sign's English is the word as English cites it
ARCHAIC = {"thou": "you", "thee": "you", "ye": "you", "thy": "your", "thine": "yours", "whom": "who"}


def look_up(word: str, tables: list, only=None) -> tuple[str, list[str]] | None:
    """look_up_as_written()'s English as English writes it today: the pronoun I in its capital (the
    concepts' gloss is "i", and Spanish yo had been "i"), "you" for "thou", and a name with its capitals
    (eng.cased.json, the words English writes only so), whatever the gloss file's date."""
    found = look_up_as_written(word, tables, only)
    if not found:
        return None
    code, english = found
    if not _ENGLISH_CASED:
        path = GLOSSES / "eng.cased.json"
        _ENGLISH_CASED.update(json.loads(path.read_text()) if path.exists() else {"": []})
    shown = []
    for e in english:
        e = "I" if e == "i" else (e if code == "eng" else ARCHAIC.get(e, e))
        if e.islower():  # a name as English writes it: Icelandic Ísland "Iceland", not "iceland"
            e = (_ENGLISH_CASED.get(e) or [e])[0]
        if e not in shown:
            shown.append(e)
    return code, shown


def look_up_as_written(word: str, tables: list, only=None) -> tuple[str, list[str]] | None:
    """(language, English) of one word, in the gloss language before any other: as written, by its
    folded spelling, as a form of its entry, without a reflexive pronoun (Czech mýt se: mýt). `only`
    names the tables to look in: a code, or a set of kinds ("own", "sibling", "also")."""
    if ROMANIZED and word.lower() in ROMANIZED:  # JSL's ['tsu'] is the kana つ, not Tsu, the city
        return None
    for code, kind, english, folded, forms in tables:
        if only and code != only and not (isinstance(only, (set, frozenset)) and kind in only):
            continue
        if kind in OWN and script_of(word) == "LATIN" and not_in_latin(code, english) and not ROMANIZED:
            # Taiwan Sign Language's DOG and HOPE are English: Chinese's own "dog" is slang, "unreasonably";
            # but JSL's romaji is Japanese (romanized()): shiro is 白, "white"
            continue
        rs = readings(word, code)
        for reading in rs:
            for form in (reading,):
                named = name_of(form, getattr(forms, "cased", {}), english.get(form.lower(), ()))
                if named:  # Chilean Sign Language's "Chile" is the country, its table's chile the pepper
                    return code, named
                lemma = rather_marked(form.lower(), english, forms, code) if form.lower() in english else None
                hit = english[lemma] if lemma else english.get(form.lower())
                if not hit:
                    # a form of two letters is too often another word's: Slovene "ok" is a form of oko, "eye", and OK is okay
                    lemma = forms.get(form.lower()) if (len(form) > 2 or form.lower() == "is") and forms.get(form.lower()) in english else None
                    if lemma and code == "eng" and lemma not in regular_bases(form.lower()):
                        base = american(form.lower(), lemma, english)
                        if base != lemma:  # ASL's neighbors is neighbor's, not neighbour's, the spelling Wiktionary files it under
                            lemma = base
                        elif (CAPITAL_NAMES and form[:1].isupper() and not form.isupper() and " " not in form
                              and not getattr(forms, "cased", {}).get(lemma) and lemma[:1].upper() + lemma[1:] not in capitals_given()):
                            # a name, in a dictionary that capitalises only names, and no form of a word but another
                            # name's (Achaia, Achaea's): ASL's Maria is not mare's Latin plural, Lois no form of
                            # "intent", HELI no form of "helus", HARIM of "harem"
                            lemma = None
                            continue
                    by_fold = folded.get(fold(form)) if code not in TONAL else None
                    if lemma and (not by_fold or lemma_rather(form, english[lemma], by_fold, english, code)):
                        hit = english[lemma]
                    else:
                        lemma, hit = None, by_fold
                root = root_not_name(form, english, forms, code) if hit and not lemma else None
                if root:  # IS's DON is doni, "to give", not the Don
                    return code, root[1]
                if hit:
                    # a dictionary glossed in English names its sign by what it means: CUDDLE is "cuddle",
                    # whatever concept the word is filed under first, and "makers" "maker"; a name as English
                    # writes it (VALERIE is "Valerie")
                    word = lemma or (form if len(form) == 1 else next((h for h in hit if h.lower() == form.lower()), form.lower()))
                    if (code == "eng" and CAPITAL_NAMES and form[:1].isupper() and not form.isupper() and " " not in form
                            and (word == form.lower() and word not in LOWER_WRITTEN or book_named(form, lemma, getattr(forms, "cased", {})))):
                        # an English word a dictionary that capitalises only names writes with a capital is the name,
                        # however few languages have it: the ASL Bible's Salamis and Uz (the table's salamis is salami's plural)
                        word = form
                    if code == "eng" and len(word) > 1 and word.isupper() and not form.isupper():
                        # an acronym is not the dictionary's word written in lower case: ASL's "cats" is
                        # cat's plural, not CATS, "aids" aid's, not AIDS; and "Felix" the name, not FELIX
                        base = next((s for s in sorted(singulars(form)) if s != form.lower() and s in english), None)
                        if base:
                            word, hit = base, english[base]
                        elif form[:1].isupper():
                            word = form
                    return code, ([word, *hit] if code == "eng" else hit)
            for pronoun in REFLEXIVE.get(code, ()):
                if reading.lower().endswith(pronoun):
                    bare = reading[: -len(pronoun)].lower()
                    hit = english.get(bare) or english.get(forms.get(bare, ""))
                    if hit:
                        return code, hit
        found = ended(rs, english, forms, code)
        if found:
            return code, found[1]
    return None


OWN = frozenset({"own", "sibling"})
# Languages whose marks are tones, written on every word: a word is only itself, never another of its
# letters with other marks (Vietnamese lá thư, a letter, is not la thứ, A minor; con bò, a cow, not con bọ, a beetle)
TONAL = frozenset({"vie"})


# The endings a dictionary signs as words of their own, written as one (AFFIXES, by its gloss language):
# International Sign's Esperanto participles, ANT, INT, ATO (-ant-, -int-, -ato), are no "ant", nor the gamer's
# "int" (ant is formiko)
GLOSS_AFFIXES = {"epo": frozenset("ant int ont at it ot anto into onto ato ito oto".split())}
AFFIXES: frozenset = frozenset()


def no_word(w: str) -> bool:
    """A piece of a gloss that is no word of the sign's: an ending ("-SE", "-á", Esperanto's "ant"), a letter or
    a mark however it is written ("D-B", '"P"', Thai ไม้เอก's ่), or letters spelled one by one."""
    if w.strip().startswith("-") or w.strip().lower() in AFFIXES:
        return True
    return all(is_letter(r) or spelled_out(r) or not any(ch.isalpha() for ch in r) for r in readings(w) or [w.strip(" -")])


def spelled_out(reading: str) -> bool:
    """Letters joined by hyphens or spaces, fingerspelled one by one: Ethiopian "A-A-" and Philippine "R-R"
    are no word of English (they had been "air-to-air" and "rolls-royce"). An abbreviation written with
    full stops is one: Libras "D.C.", depois de Cristo, is AD."""
    pieces = [p for p in re.split(r"[\s-]+", reading.strip()) if p]
    return len(pieces) > 1 and all(is_letter(p) for p in pieces)


# English of one letter is a letter's (fingerspelled signs mean their letter, alphabet_letter()), save
# the two English words of one letter: solfège "re" is "d" and "do" "c", texting "vc" (você) is "u"
ONE_LETTER_WORDS = {"a", "i", "o"}  # the article, the pronoun, the vocative (Arabic يا)


def english_words(english: list[str]) -> list[str]:
    """A word's English as a sign's meaning: without a lone letter (a digit is a number's)."""
    return [e for e in english if not (len(e.strip()) == 1 and e.strip().isalpha()) or e.strip().lower() in ONE_LETTER_WORDS]


# The English a dictionary gives its word itself, after an equals sign in brackets: "Suomi (= Finland)"
EQUALS = re.compile(r"^=\s*([^,;]+)")
_ENGLISH_CASED: dict = {}


def said_in_english(notes: list[str]) -> str | None:
    """The English a dictionary gives its word itself, in brackets after an equals sign, where it is English
    a concept is named by (reach.json): Finnish Sign Language's "Suomi (= Finland)" is Finland, not suomi's
    "Finnish", and "viittoa ( = to sign)" "to sign", not "to beckon". A name as English writes it
    (eng.cased.json), or as the dictionary does where it is one word ("=America"). Korean Sign Language's notes after an equals sign are Korean, and give none."""
    for note in notes:
        m = EQUALS.match(note.strip())
        said = m[1].strip().lower() if m else ""
        if said and said in REACH:
            if not _ENGLISH_CASED:
                path = GLOSSES / "eng.cased.json"
                _ENGLISH_CASED.update(json.loads(path.read_text()) if path.exists() else {"": []})
            written = m[1].strip()  # one word written as a name, "=America", keeps its capital
            return (_ENGLISH_CASED.get(said) or [written if re.fullmatch(r"[A-Z][a-z]+", written) else said])[0]
    return None


# A dictionary that writes English beside this share of its entries or more gives each sign its own English
# (written_beside()): Albanian's ['shurdhër', 'deaf'], Hungarian's ['Isten', 'God'], Romanian's ['luni', 'Monday']
WRITES_ENGLISH = 0.3
# English's months and days, written only with a capital in that sense (August, May, March)
CALENDAR = frozenset("January February March April May June July August September October November December "
                     "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split())
WRITES_BESIDE = False
# The notes in brackets a dictionary writes after this many different words or more are its tags, not
# English: Maltese's (Em), (Do), (Krl), (Lrn), its signs' fields, after hundreds; Venezuelan's "(Bible)" once
TAG_WORDS = 5
NOTE_TAGS: set[str] = set()
# and a part of speech is none: Thai Sign Language's "SECOND (NOUN)" is the second, not "noun"
GRAMMAR_NOTES = frozenset("noun verb adjective adverb pronoun preposition conjunction interjection n v adj adv".split())


def note_tags(entries: list[dict]) -> set[str]:
    words = collections.defaultdict(set)
    for e in entries:
        for g in e["glosses"]:
            word, note = headword(g)
            if note and note.strip():
                words[note.strip().casefold()].add(word.strip().casefold())
    return {note for note, heads in words.items() if len(heads) >= TAG_WORDS}


def english_beside(glosses: list[str], tables: list, code: str) -> str | None:
    """The English a dictionary writes after its word, as other glosses of the entry: of those, one the
    language's table gives the word too, as the table writes it (Albanian ['lexoj', 'read'] is "to read",
    ['Unë', 'unë', 'me', 'I', 'im', 'my'] "I", ['pse', 'reason', 'why'] "why"); else the first English word
    a concept is named by (reach.json) that is no word of the language's (Albanian "me" is "with"); never a
    letter alone (['mal', 'x', 'times'] is "times")."""
    if not glosses:
        return None
    first, note = headword(glosses[0])
    own = next((t[2] for t in tables if t[0] == code and t[1] == "own"), None)
    if own is not None and script_of(first) == "LATIN" and not_in_latin(code, own):
        return None  # Thai Sign Language's ['AFRAID', 'scared'] is named in English, and means "afraid"
    hit = look_up(first, tables, only=code)
    table = hit[1] if hit else []
    # and in brackets after it: Venezuelan Sign Language's "Biblia (Bible)", "si (yes)", "buscar (to seek)",
    # which is English by its place, though the language has the word too (Spanish's tables list "yes")
    # (not a tag the dictionary puts after many words: Maltese "Awtopsja_1 (Em)", "Ross il-Forn (Do)")
    noted = note.strip() if note and "=" not in note and note.strip().casefold() not in NOTE_TAGS | GRAMMAR_NOTES else ""
    later = [noted] if noted else []
    later += [headword(g)[0].strip() for g in glosses[1:]]
    later = [w for w in later if w and not w.isdigit() and (len(w) > 1 or w.lower() in ONE_LETTER_WORDS)]
    for word in later:
        if word in CALENDAR:  # Romanian ['August', 'August']: the month, not august, "venerable"
            return word
        if word.capitalize() in CALENDAR and word.capitalize() in {t.capitalize() for t in table[:1]}:
            return word.capitalize()  # "mayo (may)", whose table's first is "may": the month
    for word in later:
        low = word.lower()
        bare = low[3:] if low.startswith("to ") else low
        same = [t for t in table if t.lower() in (bare, f"to {bare}")]
        if same:  # as the dictionary writes it where the table has it so: Romanian ['august', 'August'] is August
            if low != bare:  # a verb the dictionary cites with its "to": buscar's "(to seek)", whose table has "seek"
                return low
            return next((t for t in same if t in (word, f"to {word}")), same[0])
    for word in later:
        low = word.lower()
        if low.startswith("to ") and low[3:] in REACH and not look_up(word[3:], tables, only=code):
            return low
        if low in REACH and (word == noted or not look_up(word, tables, only=code)):
            if not _ENGLISH_CASED:
                path = GLOSSES / "eng.cased.json"
                _ENGLISH_CASED.update(json.loads(path.read_text()) if path.exists() else {"": []})
            # a name as English writes it; not as the dictionary does, which writes "Familia (Family)" as well;
            # and I as English writes it (Thai's ['ฉัน', 'I'])
            # or as English's table writes the concept's gloss (Thai's 'United Nations Organization')
            english = next((t[2] for t in tables if t[0] == "eng"), {})
            written = [x for x in english.get(low, ())[:1] if x.lower() == low]
            return "I" if low == "i" else (_ENGLISH_CASED.get(low) or written or [low])[0]
    return None


def english_before(glosses: list[str], tables: list, code: str) -> tuple[str, str] | None:
    """(word, English) where a dictionary of a language not written in Latin letters (not_in_latin()) writes
    English before the word: Taiwan Sign Language's ['hope', '望'] is 望, "hope", not its table's "locality",
    ['faith', '信'] 信, "faith", not "verifiable". The English the word's table gives too comes as the table
    writes it, else an English word a concept is named by (reach.json); else none."""
    own = next((t[2] for t in tables if t[0] == code and t[1] == "own"), None)
    if not glosses or own is None or not not_in_latin(code, own):
        return None
    english = []
    for gloss in glosses:
        written = headword(gloss)[0].strip()
        if script_of(written) != "LATIN":
            break
        english += [w.strip() for w in written.split(",") if w.strip()]
    else:
        return None
    # of the words after it ("逝 殂 身亡"), the first the language's table has
    found = next(((w, hit) for w in written.split() if not no_word(w) for hit in [look_up(w, tables, only=code)] if hit), None)
    if not english or not found:
        return None
    word, (_, table) = found
    for said in english:
        low = said.lower()
        same = [t for t in table if t.lower() in (low, f"to {low}")]
        if same:
            return word, same[0]
    for said in english:
        low = said.lower()
        if low in REACH:
            if not _ENGLISH_CASED:
                path = GLOSSES / "eng.cased.json"
                _ENGLISH_CASED.update(json.loads(path.read_text()) if path.exists() else {"": []})
            return word, (_ENGLISH_CASED.get(low) or [low])[0]
    return None


def written_beside(entries: list[dict], tables: list, code: str) -> float:
    """The share of a dictionary's entries with English beside the word (english_beside()): Hungarian's 93%,
    Romanian's 78%, Albanian's 64%, Maltese 41%; Libras 1%, LSF-CH's ("bonjour", "VROOM") 0.6%."""
    if not entries:
        return 0.0
    return sum(1 for e in entries if english_beside(e["glosses"], tables, code)) / len(entries)


def english_of(words: list[str], tables: list) -> str | None:
    words = [w for w in words if not no_word(w)]  # as in sign_words
    for code, *_ in tables:  # every word in the gloss language before any in another
        for w in words:
            hit = look_up(w, tables, only=code)
            english = english_words(hit[1]) if hit else []
            if english:
                return english[0]
    return None


# The scripts whose one character is a letter of the manual alphabet; a Hangul syllable (개, dog) or a
# kanji (山) is a word. JSL fingerspells kana, KSL the jamo (ㄱ), Thai Sign Language the consonants.
LETTER_SCRIPTS = ("LATIN ", "CYRILLIC ", "GREEK ", "HEBREW LETTER", "ARABIC LETTER", "THAI CHARACTER",
                  "HIRAGANA LETTER", "KATAKANA LETTER", "HANGUL LETTER", "BENGALI LETTER")
# Bengali letters written with the nukta, which Unicode does not compose: য় is YYA
NUKTA = {"\u09af\u09bc": "\u09df", "\u09a1\u09bc": "\u09dc", "\u09a2\u09bc": "\u09dd"}
# How a dictionary names a letter: Slovene "ČRKA A", ASL's "LETTER A", Portuguese "ALFABETO A", Libras "LETRA-D"
ALPHABET_WORD = (r"(?:letter|letra|lettre|lettera|buchstabe|bokstav|bogstav|bokstaf|letra com|črka|crka|alfabeto|alphabet|"
                 r"alfabet|abeceda|litera|písmeno|pismeno|буква|harf)")
LETTER_NAMED = re.compile(rf"^(?:{ALPHABET_WORD}[\s\-_:]+)?(\w)(?:\s*\({ALPHABET_WORD}\))?$", re.I)


# A sign a dictionary names by its numeral: "3", "15 (UPOL)", "0 (NUMBER)", "1 (ONE)"; not "1 CORINTIOS",
# "2 HEURES", "1.없다" (a sense's number) or "1/" (a fraction)
NUMERAL = re.compile(r"^\s*(\d{1,7})\s*(?:\(([^()\d]{1,30})\))?\s*$")


# The Chinese manual alphabet spells pinyin, and its dictionaries name the signs of its initials and finals
# (ZH, NG, AO, ING): they are fingerspelled, not words, though the Chinese table has Latin words that look the
# same ("ao" 奥, "profound"; NG, "outtake"; in, "in fashion")
PINYIN_UNITS = frozenset("zh ch sh ng ai ei ao ou an en ang eng ong er ia ie iao iu ian in iang ing iong ua uo uai ui "
                         "uan un uang ueng üe üan ün ue".split())
ZH_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
# the banker's numerals, written beside the plain ones in a numeral's sign (一 壹): each is its number there,
# whatever else the character means (壹 "committed", 捌 "know", 拾 "pick up")
ZH_FORMAL = {"壹": 1, "贰": 2, "貳": 2, "叁": 3, "參": 3, "肆": 4, "伍": 5, "陆": 6, "陸": 6, "柒": 7, "捌": 8, "玖": 9}
NUMBER_ENGLISH = "zero one two three four five six seven eight nine ten".split()


def pinyin_unit(gloss: str) -> bool:
    g = clean_gloss(gloss).strip()
    return bool(re.fullmatch(r"[A-Za-zÜüÊê]{2,4}", g)) and g.lower() in PINYIN_UNITS


def zh_number(word: str, formal: bool = False) -> int | None:
    """A Chinese numeral under a hundred (三, 十, 二十, 四十五), or with `formal` a banker's one (壹, 拾)."""
    digits = {**ZH_DIGITS, **(ZH_FORMAL if formal else {})}
    tens = ("十", "拾") if formal else ("十",)
    if len(word) == 1 and word in digits:
        return digits[word]
    m = re.fullmatch(f"([{''.join(digits)}]?)([{''.join(tens)}])([{''.join(digits)}]?)", word)
    if not m:
        return None
    return (digits[m.group(1)] if m.group(1) else 1) * 10 + (digits[m.group(3)] if m.group(3) else 0)


def numeral(gloss: str) -> int | None:
    m = NUMERAL.match(re.sub(r"\s*\(\d+\)\s*$", "", gloss))  # "2 (2)": the second sign for 2
    return int(m.group(1)) if m else None


def number_words(gloss_lang: str) -> dict[int, list[str]]:
    """{number: [the gloss language's word for it, its English]} from glottosphere's export
    ({iso}.numbers.json): Spanish 3, ["tres", "three"]."""
    path = GLOSSES / f"{gloss_lang}.numbers.json"
    numbers = {int(n): pair for n, pair in json.loads(path.read_text()).items()} if path.exists() else {}
    return chinese_digits(numbers) if gloss_lang == "zho" else numbers


def chinese_digits(numbers: dict[int, list[str]]) -> dict[int, list[str]]:
    """A Chinese digit is the digit: the English Wiktionary's table for zero lists 空, "empty", before 零."""
    out = dict(numbers)
    for digit, n in ZH_DIGITS.items():
        if n in out and zh_number(out[n][0]) != n and digit not in "〇两":
            out[n] = [digit, out[n][1]]
    return out


def number_sign(n: int, entries: list[dict], numbers: dict, tables: list) -> list[str] | None:
    """[word, English] of a sign named by the numeral n: the word for the number the dictionary gives
    with it, in any entry of the numeral (KSL ['3', '삼', '셋', 'three']: 삼; Libras ['2', 'dois',
    'número']: dois, and not the sign for "number"), or else the language's own (Honduran ['3']:
    tres). None where the language's word for the number is not known. Only the gloss language's
    own table counts (`tables[:1]`): Thai Sign Language's 80 also says "eighty", and is แปดสิบ."""
    if n not in numbers:
        return None
    word, english = numbers[n]
    given = [w for e in entries for g in e["glosses"][1:] for w in gloss_words([g])[0]]
    for w in given:  # the language's word, as the dictionary spells it
        if w.casefold() == word.casefold():
            return [w, english]
    for w in given:  # another of its words for the number (KSL 삼 beside 셋), not English (Thai "eighty")
        if english_of([w], tables[:1]) == english:
            return [w, english]
    return [word, english]


def is_letter(ch: str) -> bool:
    import unicodedata

    return len(ch) == 1 and ch.isalpha() and unicodedata.name(ch, "").startswith(LETTER_SCRIPTS)


def alphabet_letter(glosses: list[str]) -> str | None:
    """The letter a sign of the manual alphabet spells, from its first gloss: "D", "d", "LETRA-D",
    "ČRKA A", "LETTER A", "ALFABETO A", "X (LETRA)", "ㄱ", "あ", as dictionaries write it (a capital where the
    script has one). A one-letter word of the spoken language is not what a sign dictionary names
    by one letter: Libras' D is the letter, not Portuguese "d", whose English the tables gave as
    "q", nor its E "and". A fingerspelled word ("R - D - E - S") is not a letter."""
    if not glosses:
        return None
    gloss = clean_gloss(glosses[0]).strip(" .!?")
    for pair, letter in NUKTA.items():
        gloss = gloss.replace(pair, letter)
    m = LETTER_NAMED.match(gloss)
    if not m or not is_letter(m.group(1)):
        return None
    return m.group(1).upper()


# ASL's note on a fingerspelled word that became a sign (#BACK, #EARLY): "back lexicalized" is back
LEXICALIZED = re.compile(r"\s+lexicali[sz]ed\s*$", re.I)


def gloss_words(glosses: list[str]) -> tuple[list[str], list[str]]:
    """A dictionary entry's words and its notes in brackets: each gloss without its numbering, split at
    "/", ";", "," and " - ": "dimanche / sunday", "gros / grand", "négligences, carences". Notes, tags,
    catalogue numbers and sentences (more than four words: KSL's usage examples) are left out."""
    words, notes = [], []
    if any(g.strip() == "수형" for g in glosses):  # KSL's handshapes ("I형", "칼1+닫는 형태"), not signs of a word
        return [], []
    if glosses and THAI_LETTER_NAME.search(glosses[0].strip()):  # ['สระอี', 'อี', 'vowel /iː/', 'e', 'ี']: a letter
        return [], []
    for n, g in enumerate(glosses):
        if NOT_A_WORD.search(g.strip()):
            continue
        # KSL names a sign's signer after its word by family name: 아내 "박", 펭귄 "최" (not "gourd", "most");
        # after a number the syllable is the number's name (4, 사)
        if n and g.strip() in KOREAN_SURNAMES and not glosses[0].strip().isdigit():
            continue
        w, note = headword(g)
        w = LEXICALIZED.sub("", w)
        for part in [w, *SPLIT.split(w)] if SPLIT.search(w) else [w]:
            part = part.strip()
            if part and len(part.split()) <= 4 and not part.isdigit() and not NOT_A_WORD.search(part):
                words.append(part)
        # a note of one or two capitals is a tag (VGT's "KUS IN HAND (RE)"), not solfège re, "d"
        if note and len(note.split()) <= 4 and not re.fullmatch(r"[A-Z]{1,2}", note) and not SIDE_NOTE.fullmatch(note):
            notes.append(note)
    return list(dict.fromkeys(words)), list(dict.fromkeys(notes))


def shown_as(word: str, tables: list, code: str) -> str:
    """How a word goes on the page: its first reading that has English, else its spelling with spaces;
    spelled as the language spells it (spelled())."""
    rs = readings(word, code)
    if not rs:
        return ""
    # (not in English, where a sign's gloss joins its words with hyphens: ASL's THANK-YOU is "thank you")
    own = [t[2] for t in tables if t[0] == code and t[1] == "own" and code != "eng"]
    # a reading joined by a hyphen that is a word of the table, as written or without its marks: Libras
    # QUARTA-FEIRA is quarta-feira and Maltese IT-TNEJN it-tnejn, not "quarta feira", "It Tnejn"
    joined = [r for r in rs if "-" in r]
    shown = next((r for r in joined for english in own if r.lower() in english), None) or \
        next((r for r in joined for english in own if spellings(english).get(fold(r.lower()))), None) or \
        next((r for r in rs[1:] if look_up(r, tables, only=OWN)), rs[1] if len(rs) > 1 and " " in rs[1] else rs[0])
    word = spelled(shown, tables, code)
    if NO_ESZETT and word.replace("ß", "ss").replace("ẞ", "SS").lower() == shown.lower():
        return shown  # Switzerland writes gross, not groß, and means "big" by it
    return word


_SPELLINGS: dict[int, tuple] = {}  # id of a table: (the table, kept alive so that its id is not reused, its spellings)


def spellings(english: dict) -> dict:
    """{folded spelling: the words of the table that fold to it} (papa, papá)."""
    key = id(english)
    if key not in _SPELLINGS or _SPELLINGS[key][0] is not english:
        import unicodedata

        out = {}
        for word in english:
            twins = out.setdefault(fold(word), [])
            if unicodedata.normalize("NFC", word) not in twins:  # raġel twice, ġ composed and not
                twins.append(unicodedata.normalize("NFC", word))
        _SPELLINGS[key] = (english, out)
    return _SPELLINGS[key][1]


def sentence_case_off(word: str, english: str | None, tables: list) -> str:
    """A word of a dictionary glossed in English, written with a capital only because the dictionary's terms
    begin with one, as English writes it: BSL's "Look at me", "Food", ASL's "Rural area", "Exactly", Auslan's
    "Yesterday" are look at me, food, rural area, exactly, yesterday. Not where English has the word with its
    capital as a name ten languages' tables give (`capitals_given()`: God, Lord, Catholic, French, August,
    Trinity; not Animal, Black, Price or Water, which English has as names too, a Muppet's and surnames), and
    not a letter (B). A verb's "to" aside: Auslan's "Eat", "to eat", is eat."""
    bare = english[3:] if english and english.startswith("to ") else english
    if not bare or len(word) < 2 or not word[:1].isupper() or not bare[:1].islower():
        return word
    if word[1:] != bare[1:] or not word[1:2].islower():
        return word
    return word if word in capitals_given() else bare


CAPITAL_LANGUAGES = 10
_CAPITALS: set | None = None


def capitals_given() -> set:
    """The English that the tables of CAPITAL_LANGUAGES languages or more (export_gloss_meanings.py's
    {iso}.json) give one of their words, among its first two, written with a capital."""
    global _CAPITALS
    if _CAPITALS is None:
        counts: dict = {}
        for path in GLOSSES.glob("*.json"):
            if "." in path.stem or path.name == "reach.json":
                continue
            table = json.loads(path.read_text())
            given = {e for v in table.values() if isinstance(v, list) for e in v[:2] if isinstance(e, str) and e[:1].isupper()}
            for e in given:
                counts[e] = counts.get(e, 0) + 1
        _CAPITALS = {e for e, n in counts.items() if n >= CAPITAL_LANGUAGES}
    return _CAPITALS


def recase(written: str, word: str) -> str:
    """`word` in the capitals the dictionary wrote it with: HABIB ĦABIB, Sabado Sábado, cafe café."""
    if len(written) > 1 and written.isupper():
        return word.upper()
    if written[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


# Whether the dictionary being converted writes its language's marks (writes_marks()): then a word
# written without them is another word or a form (German Kunden, "customers", is not künden, "to tell"),
# and a form goes before a folded spelling; a dictionary that drops them (NUMERO, INGLES) is read the
# other way round (número, not numerar)
FORMS_FIRST = False
# A dictionary that writes almost none of its marks (Maltese 6%, Nicaraguan 0%, LSF 8%, LSE 11%), where a
# word of three letters gets them back too: Maltese OHT is oħt, LSF THE thé, LSE OIR oír
RARELY = 0.15
RARELY_MARKED = False
# A dictionary of Switzerland, whose German has no ß (DSGS's GROSS is gross)
SWISS = {"sgg"}
NO_ESZETT = False
WRITES_MARKS = 0.95
# A dictionary that writes fewer of its marked words with their marks than this drops them more often than
# not: a word it writes without marks is read as its marked twin where that is the usual word (rather_marked())
DROPS = 0.6
DROPS_MARKS = False
# A dictionary that writes its words in lower case writes a name with a capital: there a capitalised word
# the language's tables have as a name (export_gloss_meanings.py's {iso}.cased.json) is the name, Chile and
# not chile, "chili pepper"; not in one that capitalises every word (Swedish "Vodka") or every noun (German)
CAPITALISED = 0.35
CAPITAL_NAMES = False
NOUNS_CAPITALISED = frozenset({"deu", "ltz", "gsw", "bar"})
NAME_REACH = 40
# A name this many times as common as the one spelled exactly like the word goes first, where the word's own
# table lists it before: Europa is Europe (255 languages), not Jupiter's moon (69); German Rom and Portuguese
# Roma Rome (182), not a Romani person (60) or the Roma; Vietnamese Lào Laos. Indiana stays the state, its
# table listing it before Indian; Granada stays Granada beside Grenada (94).
NAME_COMMONER = 3
LOWER_WRITTEN: set[str] = set()  # the words the dictionary writes in lower case as well: its "uno" beside "Uno"


def spelled_alike(name: str, word: str) -> bool:
    """A name spelled as the word is, but for its marks and a letter (Perú Peru, Brasil Brazil, Corea Korea):
    the cased table also gives a word names that are not it (Spanish hola, "Coptic"; rayo, "Blitzen")."""
    a, b = fold(name.lower()), fold(word.lower())
    if a == b:
        return True
    if len(a) < 4 or abs(len(a) - len(b)) > 1:
        return False
    i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
    return a[i + 1:] == b[i + 1:] or a[i + 1:] == b[i:] or a[i:] == b[i + 1:]


def name_of(form: str, cased: dict, listed=()) -> list[str] | None:
    """The names a capitalised word is, in a dictionary that capitalises only names (CAPITAL_NAMES), where
    it does not write the word in lower case too and the name is spelled like it: Chile, Jesús Jesus (not
    "gesundheit"), Moisés Moses (not "bassinet"), Granada and not Grenada; never Uno or Pan, which
    Chilean and Spanish Sign Language write both ways, nor a name few languages have (NAME_REACH)."""
    if not (CAPITAL_NAMES and form[:1].isupper() and not form.isupper()) or form.lower() in LOWER_WRITTEN:
        return None
    # and a name the concepts have in 40 languages at least (reach.json): Chile 154, Lima 70, Granada 46;
    # not Como, Lake Como's town (25), nor Magyar (29), which Hungarian Sign Language means as Hungarian
    names = [n for n in cased.get(form.lower(), ()) if spelled_alike(n, form) and REACH.get(n.lower(), 0) >= NAME_REACH]
    names.sort(key=lambda n: fold(n.lower()) != fold(form.lower()))
    if len(names) > 1:  # `listed`: the word's English in its table (NAME_COMMONER)
        place = {n: i for i, n in enumerate(listed)}
        exact = names[0]
        commoner = [n for n in names[1:] if REACH.get(n.lower(), 0) >= NAME_COMMONER * REACH.get(exact.lower(), 0)
                    and place.get(n, len(place)) < place.get(exact, len(place))]
        if commoner:
            names.remove(commoner[0])
            names.insert(0, commoner[0])
    return names or None


BESIDE_WORDS = 30  # English words beside a dictionary's own it takes to tell how it writes them


def capitalised(entries: list[dict], beside=False) -> float:
    """The share of a dictionary's words written in mixed case that start with a capital: its first glosses,
    or, `beside`, the English it writes after them (Egypt's "الصين, صيني, China, Chinese", "أب, father"). A
    dictionary glossed in English that names each sign by one English word writes it as a title (Ethiopia's
    "Truth", South Africa's "Happen"), and says nothing of names: it has too few words beside to count."""
    words = [headword(g)[0].strip() for e in entries for g in (e.get("glosses") or [])[slice(1, None) if beside else slice(1)]]
    mixed = [w for w in words if any(ch.islower() for ch in w)]
    if beside and len(mixed) < BESIDE_WORDS:
        return 1.0
    return sum(1 for w in mixed if w[:1].isupper()) / len(mixed) if mixed else 1.0
REACH: dict = {}  # {English: languages}, reach.json: how common a meaning is
COMMONER = 4  # how much commoner the other word's meaning must be to go against the dictionary's order


def reach_of(english: list[str]) -> int:
    """How common a word's first meaning is: the languages that have a word for it."""
    first = (english or [""])[0].lower()
    return max(REACH.get(first, 0), REACH.get(f"to {first}", 0), REACH.get(f"a {first}", 0))


def ended(rs: list[str], english: dict, forms: dict, code: str) -> tuple[str, list[str]] | None:
    """(word, English) of a root a dictionary writes without its ending (ENDINGS: International Sign's
    SignPuddle writes Esperanto so), by any of its readings (`rs`; "fish" is fiŝ in the h-system): of the
    words it is the root of, the one whose English the most languages have a concept for, and on a tie
    the first ending (the verb). FISH is fiŝo "fish", not fiŝi "to fish"; FELICH feliĉa "happy", not
    feliĉi "to be happy"; aud aŭdi "to hear", not Aude. look_up() and spelled() both choose by it, so a
    sign's word and its English are of one word (FISH had been fiŝi, "fish")."""
    found: dict[str, int] = {}
    for reading in rs:
        for place, ending in enumerate(ENDINGS.get(code, ())):
            form = (reading + ending).lower()
            word = form if form in english else forms.get(form) if forms.get(form) in english else None
            if word is None and with_hats(form) in english:  # kauĉuk: kaŭĉuko
                word = with_hats(form)
            if word is None and not HATS.search(form):  # a hat is a letter: paĝi is not pagi, "to pay"
                twins = spellings(english).get(fold(form), [])
                word = twins[0] if len(twins) == 1 else None
            if word:
                found[word] = min(found.get(word, place), place)
    if not found:
        return None
    # and of two spellings of one word, the one printed with its hats (reĝino, not the h-system's reghino)
    word = max(found, key=lambda w: (REACH.get((english[w] or [""])[0].lower(), 0), -found[w], with_hats(w) == w))
    return word, english[word]


def root_not_name(word: str, english: dict, forms: dict, code: str) -> tuple[str, list[str]] | None:
    """ended()'s word for a root written in lower case that the table has as written only as a name, in a
    dictionary that writes Esperanto's roots (ENDINGS): International Sign's DON is doni, "to give", not
    the Don, the river; HEL hela, "bright", not Hel; DAN dana, "Danish", not Dan."""
    if code not in ENDINGS or not word[:1].islower():
        return None
    hit = english.get(word.lower())
    if not hit or not all(h[:1].isupper() for h in hit):
        return None
    return ended([word.lower()], english, forms, code)


def rather_marked(low: str, english: dict, forms, code: str) -> str | None:
    """In a dictionary that drops most of its marks (DROPS_MARKS), the marked twin of a word as written
    where the word is no concept's usual word and its twin is (the export's {iso}.lesser.json) and means a
    thing as common or commoner (reach.json): Finnish Sign Language's MIKA, MINA and TANAAN are mikä "what",
    minä "I" and tänään "today", not Mika, mina "minute" and tanaan "erect"; Spanish NINO and RAPIDO niño and
    rápido, not "boykin" and "expeditious"; LSF's ANE and SOEUR âne and sœur. The word stays itself where
    its own meaning is the commoner (Spanish MAS "but", not más), and in a dictionary that writes most of
    its marks, where a word without them is another (Norwegian SKAL is skal, "shall", not skål); and in
    Esperanto, whose hats are letters (si is "oneself", ŝi "she")."""
    if not DROPS_MARKS or code in ENDINGS:
        return None
    twin = getattr(forms, "lesser", {}).get(low)
    if twin and twin in english and written(twin, code) and reach_of(english[twin]) >= reach_of(english[low]):
        return twin
    return None


def lemma_rather(word: str, lemma_english: list[str], folded_english: list[str], english: dict, code: str) -> bool:
    """For a word that is a form of one word and, without its marks, another (Kunden: Kunde, künden;
    camera: camer, caméra; numero: numerar, número), whether it is the form. In a dictionary that drops
    its marks it is not (NUMERO is número, TOMAS Tomás and not tomar, TANNE tanné "fed up"); in one that
    writes them it is, unless the other's meaning is far commoner (camera is the camera, not "to take
    drugs"; handicape "disabled", not "to handicap"). A word the table has with only marks its language
    does not write (слышащий) is that word."""
    if not FORMS_FIRST or unmarked(word, english, code):
        return False
    return reach_of(folded_english) + 1 < COMMONER * (reach_of(lemma_english) + 1)


def writes_marks(entries: list[dict], tables: list, code: str) -> float | None:
    """The share of a dictionary's marked words that it writes with their marks: of its headwords' words
    that the language's table has with a mark, those it writes so (Korean, German, French 0.98; Libras
    0.79; Spanish ssp 0.11, Maltese 0.07; NCS none)."""
    own = next((t for t in tables if t[0] == code and t[1] == "own"), None)
    if not own:
        return None
    _, _, english, folded, _ = own
    written_so = dropped = 0
    for e in entries:
        for reading in readings(e["glosses"][0], code) if e["glosses"] else []:
            low = reading.lower()
            if low in english and fold(low) != low.translate(UNLIGATED):
                written_so += 1
            elif low not in english and fold(low) == low and low in folded:
                dropped += 1
    return written_so / (written_so + dropped) if written_so + dropped else None


# Marks a language's tables write that its spelling does not: Russian stress (слы́шащий), Slovene tone
# (agresívnost; only č, š, ž are letters), Arabic and Hebrew vowel points (يَمُوتُ)
STRESS = {"\u0300", "\u0301"}
UNWRITTEN = {"rus": STRESS, "ukr": STRESS, "bel": STRESS, "bul": STRESS, "mkd": STRESS, "srp": STRESS | {"\u030f", "\u0311", "\u0304"},
             "hrv": {"\u0300", "\u030f", "\u0311", "\u0304"}, "slv": "all but caron",
             "ara": {chr(c) for c in range(0x064B, 0x0653)} | {"\u0670"}, "heb": {chr(c) for c in range(0x05B0, 0x05C8)}}


def written(word: str, code: str) -> bool:
    """Whether a spelling has only the marks its language writes."""
    import unicodedata

    marks = {ch for ch in unicodedata.normalize("NFD", word) if unicodedata.combining(ch)}
    banned = UNWRITTEN.get(code)
    if banned == "all but caron":
        return marks <= {"\u030c"}
    return not (marks & (banned or set()))


def unwritten_off(word: str, code: str) -> str:
    """A spelling without the marks its language does not write: слы́шащий, слышащий."""
    import unicodedata

    banned = UNWRITTEN.get(code)
    if not banned:
        return word
    keep = (lambda ch: ch == "\u030c") if banned == "all but caron" else (lambda ch: ch not in banned)
    return unicodedata.normalize("NFC", "".join(ch for ch in unicodedata.normalize("NFD", word)
                                                 if not unicodedata.combining(ch) or keep(ch)))


def unmarked(word: str, english: dict, code: str) -> bool:
    """Whether a word is one of the table's written without the marks its language does not write:
    слышащий is слы́шащий, the same word, not another one without its marks."""
    low = word.lower()
    return any(unwritten_off(twin, code) == low for twin in spellings(english).get(fold(low), []))


_NOT_IN_LATIN: dict[str, bool] = {}


def not_in_latin(code: str, english: dict) -> bool:
    """Whether a language's table is all but wholly in another script than Latin: Chinese's has 675 words
    in Latin letters of its 237,460 (who: "WHO", look: "physical appearance"), which are not what a sign
    language glossed in Chinese means by its English glosses."""
    if code not in _NOT_IN_LATIN:
        words = list(english)
        words = words[:: max(1, len(words) // 20000)]  # across the table, which is sorted: Latin first
        latin = sum(1 for w in words if script_of(w) == "LATIN")
        _NOT_IN_LATIN[code] = bool(words) and latin / len(words) < 0.05
    return _NOT_IN_LATIN[code]


# A dictionary of a language not in Latin letters whose Latin glosses are mostly the language's own words,
# written in its romanization (romanized()): {the names it gives its syllabary's letters}, or empty
ROMANIZED: set[str] = set()


def romanized(entries: list[dict], tables: list, code: str) -> set[str] | None:
    """Whether a dictionary glossed in a language not written in Latin letters (not_in_latin()) writes that
    language in Latin letters too: of its signs named in Latin letters, twice as many by a word of the
    language's table (as written or as a romanization its table lists: shiro, 白) as by an English word.
    JSL's romaji are 68 of 103 and English 10 (Inaka, taberu, shiro); Taiwan's English 118 of 191 (HOPE,
    SISTER), Korean's 14 of 213. Returns the Latin names of the dictionary's letters (['か', 'カ', 'ka']),
    which a sign named by one alone is (JSL's ['ki'] is the kana, not 木, "tree"), or None."""
    own = next((t for t in tables if t[0] == code and t[1] == "own"), None)
    if own is None or not not_in_latin(code, own[2]):
        return None
    english, forms = own[2], own[4]
    letters = {headword(g)[0].strip().lower() for e in entries if e["glosses"] and alphabet_letter(e["glosses"])
               for g in e["glosses"][1:] if script_of(g) == "LATIN"}
    named = [w for e in entries if e["glosses"] for w in [headword(e["glosses"][0])[0].strip()]
             if script_of(w) == "LATIN" and len(w) > 1 and w.lower() not in letters]
    theirs = sum(1 for w in named if w.lower() in english or forms.get(w.lower()) in english)
    said = sum(1 for w in named if w.lower() in REACH)
    if len(named) < BESIDE_WORDS or theirs < 2 * said:
        return None
    return letters or {""}


def script_of(word: str) -> str:
    import unicodedata

    return next((unicodedata.name(ch, "").split()[0] for ch in word if ch.isalpha()), "")


HATS = re.compile("[ĉĝĥĵŝŭĈĜĤĴŜŬ]")
H_SYSTEM = (("ch", "ĉ"), ("gh", "ĝ"), ("hh", "ĥ"), ("jh", "ĵ"), ("sh", "ŝ"), ("au", "aŭ"), ("eu", "eŭ"))


def with_hats(word: str) -> str:
    """Esperanto written in the h-system, or without its breve, as it is printed: reghino reĝino, baldau
    baldaŭ. Used only where the table has the result (the concepts list reghino and baldau too)."""
    for plain, hat in H_SYSTEM:
        word = word.replace(plain, hat)
    return word


def spelled(word: str, tables: list, code: str) -> str:
    """spelled_as(), and Esperanto with its hats where the table has the word so (IS's AUTUN: aŭtuno)."""
    out = spelled_as(word, tables, code)
    if code == "epo":
        hatted = with_hats(out.lower())
        if hatted != out.lower() and any(hatted in t[2] for t in tables if t[0] == code and t[1] == "own"):
            return recase(out, hatted)
    return out


def spelled_as(word: str, tables: list, code: str) -> str:
    """A sign's word as its language spells it, where the dictionary wrote it otherwise and its English was
    found the other way: as Esperanto's root (IS's dom, hund: domo, hundo), as a form of the word (vou,
    spricht, Kunden, bebidas: ir, sprechen, Kunde, bebida), or without marks (cafe, dia, arbol: café, día,
    árbol; Maltese Ragel: Raġel), in the order look_up() found its English: in a dictionary that writes its
    marks a form first (Kunden is Kunde, not künden), in one that drops them the marked spelling first
    (NUMERO is número, not numerar). A spelling two words fold to stays as written (experiencia: experiência,
    experienciar), and so does a word of under four letters (God, MA); no mark is put in that the
    language does not write (Russian stress, Slovene tone, Arabic vowels)."""
    for c, kind, english, folded, forms in tables:
        if c != code or kind != "own":
            continue
        low = word.lower()
        hatted = with_hats(low) if code == "epo" else low
        if hatted != low and hatted in english:
            return recase(word, hatted)  # IS's REGH_IN, BALDAU: reĝino, baldaŭ, not the h-system's reghino
        twin = rather_marked(low, english, forms, code) if low in english else None
        if twin:  # Finnish MINA is minä where the dictionary drops most of its marks
            return recase(word, twin)
        root = root_not_name(word, english, forms, code)
        if root:  # IS's don: doni
            return recase(word, root[0])
        if low in english or code in TONAL:  # a Vietnamese word as written: con bò is not con bọ
            return word
        twins = spellings(english).get(fold(low), [])
        if code in ENDINGS and len(twins) == 1:  # antau is antaŭ, a word, before antaŭi
            return recase(word, twins[0])
        found = ended(readings(low, code), english, forms, code)  # a root of any length: IS's dom, domo
        if found:
            return recase(word, found[0])
        if len(low) < 4:  # "God" is not Swiss Göd, MA not MÁ, ASL not AGE
            twins = spellings(english).get(fold(low), [])
            if len(low) == 3 and RARELY_MARKED and len(twins) == 1 and twins[0] != low and written(twins[0], code):
                return recase(word, twins[0])  # Maltese OHT is oħt where the dictionary writes almost no marks
            return word
        twins = spellings(english).get(fold(low), [])
        if unmarked(low, english, code):  # слы́шащий is слышащий: the word as written
            return word
        lemma = forms.get(low) if forms.get(low) in english else None
        if lemma and code == "eng":
            lemma = american(low, lemma, english)
            if book_named(word, lemma, getattr(forms, "cased", {})):
                return word
        by_fold = folded.get(fold(low))
        if lemma and (not by_fold or lemma_rather(low, english[lemma], by_fold, english, code)):
            return recase(word, lemma) if written(lemma, code) else word
        if len(twins) == 1 and written(twins[0], code) and script_of(twins[0]) == script_of(low):
            return recase(word, twins[0])
    return word


def sign_words(words: list[str], notes: list[str], tables: list, gloss_lang: str) -> list[list]:
    """[word, English] for each word of the gloss language that has English, as the dictionary writes it
    (cleaned: "brosse à dents"): the headwords the sign is published under. A word of a phrase split at
    a slash ("gros / grand") counts on its own; the phrase whole only where its parts have no English.
    Forms of one word side by side ("accepter, accepte, acceptes") are one headword, the first."""
    found = []
    for w in words:
        # one letter is no word of a sign's: "R - D - E - S" is fingerspelled, its R not Portuguese "r" ("k");
        # nor is an ending: Catalan "CANSAR/-SE" is not "se" ("oneself"), Czech "zmatený,-á,-é" not "á" ("and")
        if no_word(w):
            continue
        hit = look_up(w, tables, only=OWN)
        english = english_words(hit[1]) if hit else []
        if english:
            shown = shown_as(w, tables, gloss_lang)
            # the same once cleaned ("D-B", '"P"', "FA'EN"'s F), and a mark that is no letter (Thai ไม้เอก's ่)
            if is_letter(shown) or not any(ch.isalpha() for ch in shown):
                continue
            found.append([shown, english[0]])
    whole = [w for w in words if SPLIT.search(w)]
    if whole and len(found) > len(whole):
        found = [f for f in found if not SPLIT.search(f[0])]
    out = []
    for word, meaning in found:
        if not any(word.casefold() == kept.casefold() or inflected(word, kept) for kept, _ in out):
            out.append([word, meaning])
    return out


def inflected(word: str, other: str) -> bool:
    """Whether two of a sign's words are forms of one word, as a dictionary lists them side by side:
    LSQ's "accepter, accepte, acceptes, acceptons", "épice, épices", "lesbien, lesbienne". They
    share the start of the shorter, all but its last two letters at most and four at least. A word of two
    joined by a hyphen is a word of its own: Libras' desculpar-se ("to apologize") and desculpa ("excuse")."""
    a, b = word.casefold(), other.casefold()
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n >= 4 and n >= min(len(a), len(b)) - 2 and not re.search(r"[\s-]", a + b)


# The commonest Korean family names: a name of three syllables that starts with one (조미주, 안재현) is a
# person, whatever words its pieces make (미주, the Americas), and is not split
KOREAN_SURNAMES = frozenset("김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민진지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용")


def korean_pieces(word: str, known, english) -> list[str] | None:
    """A Korean word written without its space, as KSL's dictionary writes its glosses, split into the
    two words it is made of: 키크다 is 키 크다 ("be tall"), 돈보내다 돈 보내다, 부부싸움 부부 싸움. The
    second ends a verb or an adjective (…다), or both pieces have two syllables at least. Of several
    splits, the one with the most pieces that have English, the commoner words, if one has the most:
    안통하다 is 안 통하다 ("not get through"), not 안통 ("eye pain") 하다. A name (KOREAN_SURNAMES) and a
    grammatical ending ("~하자") are not split."""
    if not re.fullmatch(r"[\uac00-\ud7a3]{3,8}", word) or (len(word) == 3 and word[0] in KOREAN_SURNAMES):
        return None
    splits = [[word[:i], word[i:]] for i in range(1, len(word))
              if known(word[:i]) and known(word[i:]) and (word.endswith("다") or min(i, len(word) - i) >= 2)]
    if len(splits) > 1:
        scores = [sum(map(english, split)) for split in splits]
        splits = [split for split, score in zip(splits, scores) if score == max(scores)]
    return splits[0] if len(splits) == 1 else None


_DEFINED: dict[str, frozenset] = {}


def defined_only(code: str) -> frozenset:
    """The words a dictionary of the language itself defines and no table gives English for
    (export_gloss_meanings.py's {code}.words.json): 억울하다, natančno."""
    if code not in _DEFINED:
        path = GLOSSES / f"{code}.words.json"
        _DEFINED[code] = frozenset(json.loads(path.read_text())) if path.exists() else frozenset()
    return _DEFINED[code]


def named_phrase(words: list[str], tables: list, gloss_lang: str) -> str | None:
    """A sign's name where it has no English, if it is made of the gloss language's words: LSQ's
    "marcher-rapidement" is "marcher rapidement", Honduras' "mirar-lejos" "mirar lejos", each word one
    the language has. Such a sign is published defined in that language. A name (capitalised, where
    the language does not capitalise its nouns), a number, a word nobody defines, or more than three
    words ("person left hand" describes a classifier), is not. A word a dictionary of the language
    defines counts, with no English (Korean 억울하다, defined by 표준국어대사전)."""
    defined = defined_only(gloss_lang)
    for w in words[:1]:
        if w.strip().startswith("-"):  # an ending ("-LOGI", -logy) is no word: Norwegian logi is lodgings
            continue
        phrase = shown_as(w, tables, gloss_lang)
        tokens = phrase.split()
        if not 1 <= len(tokens) <= 3 or re.search(r"\d", phrase) or not re.fullmatch(r"[\w' ]+", phrase):
            continue
        if len(tokens) == 1 and is_letter(phrase):  # Czech "R (UPOL)" is no word r; Korean 농 is a word
            continue
        if phrase[:1].isupper() and gloss_lang != "deu" and not HANGUL.search(phrase):
            continue
        def english(t):
            return bool(look_up(t, tables, only=OWN))

        def known(t):
            return english(t) or t.lower() in defined

        if all(known(t) for t in tokens):
            return phrase
        if len(tokens) == 1 and gloss_lang == "kor":
            pieces = korean_pieces(phrase, known, english)
            if pieces:
                return " ".join(pieces)
    return None


# KSL keeps each sign of its usage examples as an entry, numbered word, sense, example and place:
# ['샤워3_1_1', '얘, 너 몸에서 지독한 냄새가 나! 샤워 좀 해!', '1'] is the sentence's first sign, 얘
# ("hey"), and not 샤워. 41,661 of its 64,908 entries are such. A number sign ("1-2-3-4") is not.
EXAMPLE_SIGN = re.compile(r"[^\W\d_]\d+[_-]\d+[_-]\d+$")


def convert_puddle(spml: Path | list[Path], language: str, gloss_lang: str, dataset: str | None, learnt: dict,
                   tables: list[tuple[str, dict, dict, dict]] | None = None, reach: dict | None = None,
                   entries: list[dict] | None = None, to_desc=None, pack: str = "signpuddle",
                   authored: set[str] | None = None, kept: dict[str, str] | None = None,
                   published: set[str] | None = None) -> list[dict]:
    """One SignDesc per headword (an entry's first gloss): of its variants, the one most like the others,
    or the one it was converted from before (`kept`, {sign id: its SignWriting or HamNoSys}, from the pack
    this writes over), so that a converted sign keeps its variant, and its video, as the rules change:
    reading a sign's other variants anew had moved 262 of ASL's published signs to another (2026-12-13).
    `published` (its ids) keeps a sign published when a sign filled out by hand comes in for its word later
    (ASL's older Coca-Cola sign, beside SignPuddle's).
    A language with several dictionaries (ASL's five, Libras' two) reads them in order, the first's
    signs keeping their ids; each sign names the dictionary its SignWriting is from.

    With `tables` (meaning_tables(): {word: [English, ...]}) a sign whose words
    lead to English takes the first as its meaning and is approved as converted: published, and
    labelled as not checked by a signer. The others stay drafts. `reach` ({English: languages},
    reach.json beside the tables) goes in the sign's source, for render_videos.mjs --videos to draw the
    commonest signs first.

    `entries` ({"glosses", "dataset", and the notation: "fsw" or "hamnosys"}) and `to_desc(entry, gloss)`
    convert a dictionary written in another notation the same way (scripts/hamnosys_signdesc.py), its
    signs' ids under `pack` ({language}/{pack}/{slug}).
    """
    groups: dict[str, list[dict]] = collections.defaultdict(list)
    if entries is None:
        spmls = spml if isinstance(spml, list) else [spml]
        entries = [dict(e, dataset=dataset if dataset and len(spmls) == 1 else f"signpuddle-{path.stem}")
                   for path in spmls for e in read_spml(path)]
    to_desc = to_desc or (lambda e, gloss: convert(e["fsw"], gloss, language, learnt))
    letters = dropped_letters(entries, gloss_lang) if tables else ""
    if letters:
        known = (set(tables[0][2]), set(tables[0][4]))
        entries = [dict(e, glosses=[restore_gloss(g, letters, known) for g in e["glosses"]]) for e in entries]
        print(f"  {language}: glosses with {', '.join(letters)} put back where one way gives a word", flush=True)
    global FORMS_FIRST, NO_ESZETT, RARELY_MARKED, DROPS_MARKS, WRITES_BESIDE, CAPITAL_NAMES, ROMANIZED, AFFIXES
    AFFIXES = GLOSS_AFFIXES.get(gloss_lang, frozenset())
    # a dictionary glossed in English writes its English beside its own words (Egypt's Arabic), if at all
    beside = gloss_lang == "eng"
    capitals = capitalised(entries, beside)
    LOWER_WRITTEN.clear()
    LOWER_WRITTEN.update(w.lower() for e in entries for g in e["glosses"][slice(1, None) if beside else slice(1)]
                         for w in [headword(g)[0].strip()] if w[:1].islower())
    CAPITAL_NAMES = bool(tables) and gloss_lang not in NOUNS_CAPITALISED and capitals < CAPITALISED
    if CAPITAL_NAMES:
        print(f"  {language}: {capitals:.0%} of its words capitalised, a capital taken for a name's", flush=True)
    NO_ESZETT = language in SWISS
    ROMANIZED = (romanized(entries, tables, gloss_lang) if tables else None) or set()
    if ROMANIZED:
        print(f"  {language}: its Latin glosses are {gloss_lang} romanized, its syllabary's names aside", flush=True)
    share = writes_marks(entries, tables, gloss_lang) if tables else None
    FORMS_FIRST = share is not None and share >= WRITES_MARKS
    RARELY_MARKED = share is not None and share < RARELY and gloss_lang != "eng"  # English has next to no marks
    DROPS_MARKS = share is not None and share < DROPS and gloss_lang != "eng"
    NOTE_TAGS.clear()
    NOTE_TAGS.update(note_tags(entries))
    beside = written_beside(entries, tables, gloss_lang) if tables and gloss_lang != "eng" else 0.0
    WRITES_BESIDE = beside >= WRITES_ENGLISH
    if WRITES_BESIDE:
        print(f"  {language}: English beside {beside:.0%} of its entries, taken as each sign's own", flush=True)
    if share is not None:
        print(f"  {language}: {share:.0%} of marked words written with their marks; "
              f"{'a form before a folded spelling' if FORMS_FIRST else 'a folded spelling before a form'}", flush=True)
    numbers = number_words(gloss_lang) if tables else {}
    digits = set()  # the signs named by a numeral alone, read since 2026-11-30
    for e in entries:
        # (`named`, not `key`: a video take's key is its number, "0000", which clean_gloss reads as numbering)
        head = clean_gloss(e.get("named", e["glosses"][0]))
        if not head and numeral(e["glosses"][0]) is not None:  # "3": clean_gloss takes numbering off
            head = f"#{numeral(e['glosses'][0])}"  # a group of its own: NSL's "1000 000" is "1000" too
            digits.add(head)
        if not head or head.startswith("용례"):  # KSL's usage examples are sentences, not signs
            continue
        if EXAMPLE_SIGN.search(e["glosses"][0].strip()):  # nor is a sign of one the word's
            continue
        groups[head.lower()].append(e)
    signs, seen = [], set()
    italic = []  # (the sign's place, its italic words, [word, English] of them): ITALIC
    # after the others, so that no sign takes the id of one published before: ASL's "1/", one fourth, is ase/signpuddle/1
    for key, es in sorted(groups.items(), key=lambda group: group[0] in digits):
        pairs = [(c, e) for c, e in ((to_desc(e, clean_gloss(e["glosses"][0]) or key.lstrip("#")), e) for e in es) if c]
        if not pairs:
            continue
        chosen = choose([c for c, _ in pairs])
        entry = next(e for c, e in pairs if c is chosen)
        sid = f"{language}/{pack}/{slug(key)}"
        n = 2
        while sid in seen:
            sid, n = f"{language}/{pack}/{slug(key)}-{n}", n + 1
        seen.add(sid)
        was = (kept or {}).get(sid)
        chosen, entry = next(((c, e) for c, e in pairs if was and was in (e.get("fsw"), e.get("hamnosys"))), (chosen, entry))
        words, notes = gloss_words(entry["glosses"])
        letter = alphabet_letter(entry["glosses"])
        number = numeral(entry["glosses"][0])
        counted = number_sign(number, es, numbers, tables) if number is not None and tables else None
        if counted:
            # a numeral means its number, in the language's word: "0 (NUMBER)" is not the sign for "number"
            words, notes = [counted[0]], []
            meaning, named = counted[1], [counted]
        elif number is not None and tables:
            # nor, where the language's word for it is not known, the English of what is written beside it
            # (Libras' 134, "número": "numeric")
            words, notes, meaning, named = [], [], None, []
        elif letter:
            # a letter of the manual alphabet means the letter, and is not the sign for "alphabet" or "letter"
            words, notes = [letter], []
            meaning, named = letter.lower(), [[letter, letter.lower()]]
        elif gloss_lang == "zho" and pinyin_unit(entry["glosses"][0]):
            words, notes, meaning, named = [], [], None, []
        elif gloss_lang == "zho" and words and zh_number(words[0]) is not None and tables:
            # a sign named by a Chinese numeral is the number (零 is zero, not "scattered"), and the numeral's
            # other forms beside it are the same number or nothing
            n = zh_number(words[0])
            english = (numbers.get(n) or [None, None])[1] or (NUMBER_ENGLISH[n] if n < len(NUMBER_ENGLISH) else None)
            if english:
                words, notes = [w for w in words if zh_number(w, formal=True) == n], []
                meaning, named = english, [[w, english] for w in words]
            else:
                meaning = english_of(words + notes, tables)
                named = sign_words(words, notes, tables, gloss_lang)
        else:
            meaning = english_of(words + notes, tables) if tables else None
            named = sign_words(words, notes, tables, gloss_lang) if tables else []
            # the dictionary's own English, each gloss's for its word: "Suomi (= Finland)"
            # (the first gloss's where two are one word: "Suomi (= Finland)", "suomi (= Finnish)")
            said = {}
            for g in entry["glosses"] if tables and gloss_lang != "eng" else []:
                word, note = headword(g)
                english = said_in_english([note or ""])
                if english:
                    said.setdefault(word.casefold(), english)
            # or written beside it, in a dictionary that does so (WRITES_BESIDE): Albanian ['shurdhër', 'deaf'] is
            # deaf, not "muffled"; ['dre', '3', 'three'] three, not "deer"
            # (an entry gloss_words() reads no word of is no word's: Thai's vowel สระโอ, ['สระโอ', 'โ', 'o'])
            beside = english_beside(entry["glosses"], tables, gloss_lang) if WRITES_BESIDE and not said and words else None
            # or before it, in a dictionary not written in Latin letters: Taiwan's ['hope', '望'] is 望, "hope"
            before = english_before(entry["glosses"], tables, gloss_lang) if tables and not said and not beside else None
            if before:
                said[before[0].casefold()] = before[1]
                if not any(w.casefold() == before[0].casefold() for w, _ in named):
                    named = [list(before)] + named
            if beside:
                said[headword(entry["glosses"][0])[0].casefold()] = beside
                # and the English beside the word is no word of the language's: Albanian ['bëj', 'make'] is not makë, "scum"
                own_table = next((t[2] for t in tables if t[0] == gloss_lang and t[1] == "own"), {})
                english_glosses = {fold(w.lower()) for w in (headword(g)[0].strip() for g in entry["glosses"][1:])
                                   if w.lower() in REACH and w.lower() not in own_table}
                first = headword(entry["glosses"][0])[0].casefold()
                named = [[w, e] for w, e in named if w.casefold() == first or fold(w.lower()) not in english_glosses]
            if said:
                meaning = next(iter(said.values()))
                named = [[w, said.get(w.casefold(), english)] for w, english in named]
                first = headword(entry["glosses"][0])[0].strip()
                if not named and first and not no_word(first):  # a word the table lacks, with the dictionary's English
                    named = [[shown_as(first, tables, gloss_lang) or first, meaning]]
        if tables and not meaning and not letter and number is None:
            phrase = named_phrase(words, tables, gloss_lang)
            if phrase and gloss_lang == "eng":
                meaning, named = phrase, [[phrase, phrase]]
            elif phrase:
                named = [[phrase, None]]
        if gloss_lang == "eng":
            named = [[sentence_case_off(w, e, tables), e] for w, e in named]
        review = ({"status": "approved", "reviewer_kind": "converter", "date": TODAY,
                   "reviewer": "scripts/fsw_signdesc.py: converted from SignWriting; not checked by a signer"
                               + ("" if meaning else f"; named in {gloss_lang} only, with no English")}
                  if meaning or named else {"status": "draft", "reviewer_kind": "converter"})
        # A word a sign filled out by hand already shows (ASL's core) is not given a converted one too:
        # judged by the sign's own words, before its italic ones (MILK is the core's milk, lactose or not)
        if authored and named and sid not in (published or ()) and all(w.casefold() in authored for w, _ in named):
            review = {"status": "draft", "reviewer_kind": "converter", "note": "a sign filled out by hand has this word"}
        # the italic words that mean the sign, where it has English of its own (ITALIC): added below,
        # once every sign's own words are known
        looser = [w for w in entry.get("italic", []) if w.casefold() not in ITALIC_DROPPED]
        if looser and meaning and tables and not letter and number is None:
            more, _ = gloss_words(looser)
            italic.append((len(signs), more, sign_words(more, [], tables, gloss_lang)))
        signs.append({"schema": chosen["schema"], "id": sid, "language": language, "gloss": chosen["gloss"],
                      "gloss_lang": gloss_lang, "spoken": words,
                      **({"meanings": [{"text": meaning}]} if meaning else {}),
                      **({"words": named} if named else {}), "handed": chosen["handed"],
                      "dominant": chosen["dominant"], **({"nondominant": chosen["nondominant"]} if "nondominant" in chosen else {}),
                      "review": review, "source": {"dataset": entry["dataset"],
                                                   **{k: entry[k] for k in ("fsw", "hamnosys") if k in entry}, "variants": len(pairs),
                                                   **({"reach": reach.get(meaning, 0)} if meaning and reach else {})}})
    # An italic word goes after the sign's own, and only where no sign has it as one of its own words:
    # GRASS's hay is HAY's, WOMAN's lady LADY's, IRAN's Persia PERSIA's; CAT's kitty and CHECK's verify
    # are theirs. Otherwise the word's entry would list the looser sign first, in the order of the pack.
    own = {w.casefold() for sign in signs for w, _ in sign.get("words") or []} | (authored or set())
    for at, more, pairs in italic:
        sign = signs[at]
        theirs = lambda w: bool((singulars(w) if gloss_lang == "eng" else {w.casefold()}) & own)
        taken = [w for w, _ in pairs if not theirs(w)]
        if not taken:
            continue
        kept = {w.casefold() for w, _ in sign.get("words") or []}
        sign["words"] = (sign.get("words") or []) + [[sentence_case_off(w, m, tables) if gloss_lang == "eng" else w, m]
                                                     for w, m in pairs if w in taken and w.casefold() not in kept]
        # and the forms beside them, as the dictionary lists them (kitty, kitties), but no other sign's word
        sign["spoken"] = sign["spoken"] + [w for w in more if w not in sign["spoken"] and (w in taken or (
            not theirs(w) and any(inflected(t, w) for t in taken)))]
    return signs


def fsw_png(fsw: str, path: Path, size: int = 200) -> None:
    """Draw a sign's SignWriting: each symbol's fill in white, its lines in black."""
    from PIL import Image, ImageDraw, ImageFont

    sign = parse_sign(fsw)
    if not sign or not sign["symbols"]:
        return
    line = ImageFont.truetype(str(FONT), 30)
    fill = ImageFont.truetype(str(FONT.with_name("SuttonSignWritingFill.ttf")), 30)
    syms = sign["symbols"]
    x0, y0 = min(s["x"] for s in syms), min(s["y"] for s in syms)
    x1, y1 = max(s["x"] + s["w"] for s in syms), max(s["y"] + s["h"] for s in syms)
    pad = 6
    im = Image.new("RGB", (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), "white")
    d = ImageDraw.Draw(im)
    for s in syms:
        ch = chr(0xF0000 + (s["base"] - 0x100) * 96 + s["fill"] * 16 + s["rot"] + 1)
        at = (s["x"] - x0 + pad, s["y"] - y0 + pad)
        for font, colour in ((fill, "white"), (line, "black")):
            box = font.getmask(ch).getbbox() or (0, 0, 0, 0)
            d.text((at[0] - box[0], at[1] - box[1]), ch, font=font, fill=colour)
    side = max(im.size)
    sq = Image.new("RGB", (side, side), "white")
    sq.paste(im, ((side - im.size[0]) // 2, (side - im.size[1]) // 2))
    sq.resize((size, size), Image.LANCZOS).save(path)


REGISTRY = ROOT.parent / "glottosphere" / "data" / "sign_languages.json"
INDEX = ROOT / "data/signs/index.json"
# The SPML dumps, newest first: data/raw/fresh/ (fetched again), then data/raw/
RAW_DIRS = [ROOT / "data/raw/fresh", ROOT / "data/raw"]
# Puddles of these kinds are dictionaries of single signs; literature and encyclopedias are texts
LEXICAL = ("dictionary", "signs")


def raw_spml(puddle: int) -> Path | None:
    return next((d / f"sgn{puddle}.spml" for d in RAW_DIRS if (d / f"sgn{puddle}.spml").exists()), None)


def pack_variants(path: Path) -> dict[str, str]:
    """{sign id: the SignWriting or HamNoSys it was converted from} of a converted pack, where there is one."""
    if not path.exists():
        return {}
    return {s["id"]: (s.get("source") or {}).get("fsw") or (s.get("source") or {}).get("hamnosys")
            for s in json.loads(path.read_text())["signs"] if (s.get("source") or {}).get("fsw") or (s.get("source") or {}).get("hamnosys")}


def pack_published(path: Path) -> set[str]:
    """The ids of a pack's published signs, where there is one."""
    if not path.exists():
        return set()
    return {s["id"] for s in json.loads(path.read_text())["signs"] if (s.get("review") or {}).get("status") == "approved"}


def authored_words(iso: str, index: dict) -> set[str]:
    """The words (casefolded) the approved signs of a language's other packs mean: its signs filled out
    by hand, fingerspelling, ILY."""
    words = set()
    for pack in index["packs"]:
        if pack["language"] != iso or pack.get("defer") or pack.get("clips"):
            continue
        data = json.loads((ROOT / pack["path"]).read_text())
        for sign in data.get("signs") or [data]:
            if (sign.get("review") or {}).get("status", "approved") != "approved":
                continue
            for m in sign.get("meanings") or sign.get("spoken") or []:
                text = m.get("text") if isinstance(m, dict) else m
                if text:
                    words.add(text.casefold())
    return words


def convert_all(registry: Path, at_least: int, only: set[str] | None, also: list[str]) -> None:
    """Every sign language of glottosphere's registry with `at_least` entries in its SignPuddle
    dictionaries, converted into data/signs/{iso}/signpuddle.json and listed in data/signs/index.json:
    its dictionaries in the registry's order (the largest of each kind first), named in its
    `gloss_language`, with `also` (English) for the words a dictionary writes in it beside its own."""
    learnt = json.loads(LEARNT.read_text())
    reach = json.loads((GLOSSES / "reach.json").read_text()) if (GLOSSES / "reach.json").exists() else None
    languages = json.loads(registry.read_text())["languages"]
    index = json.loads(INDEX.read_text())
    listed = {(p["language"], p["path"]) for p in index["packs"]}
    for iso, lang in languages.items():
        if only and iso not in only:
            continue
        puddles = [p for p in lang.get("puddles") or [] if p["type"] in LEXICAL]
        puddles.sort(key=lambda p: (p["type"] != "dictionary", -p["entries"]))
        if sum(p["entries"] for p in puddles) < at_least or not lang.get("gloss_language"):
            continue
        spmls = [path for path in (raw_spml(p["id"]) for p in puddles) if path]
        if not spmls:
            print(f"{iso}: no SPML in {', '.join(str(d) for d in RAW_DIRS)}")
            continue
        gloss_lang = lang["gloss_language"]
        tables = meaning_tables(gloss_lang, [a for a in also if a != gloss_lang], reach)
        # A word a sign filled out by hand already shows (ASL's core) is not given a converted one too
        out = ROOT / "data/signs" / iso / "signpuddle.json"
        signs = convert_puddle(spmls, iso, gloss_lang, None, learnt, tables, reach, authored=authored_words(iso, index),
                               kept=pack_variants(out), published=pack_published(out))
        out.parent.mkdir(parents=True, exist_ok=True)
        pack = {"dataset": "+".join(f"signpuddle-{p.stem}" for p in spmls),
                "source": ", ".join(f"https://www.signbank.org/signpuddle2.0/data/spml/{p.name}" for p in spmls),
                "license": "CC BY-SA (SignPuddle)", "note": "Converted from SignWriting by scripts/fsw_signdesc.py; drafts.",
                "n": len(signs), "signs": signs}
        out.write_text(json.dumps(pack, ensure_ascii=False, separators=(",", ":")) + "\n")
        path = f"./data/signs/{iso}/signpuddle.json"
        if (iso, path) not in listed:
            index["packs"].append({"language": iso, "path": path, "kind": "lexicon", "clips": "data/clips/converted"})
            listed.add((iso, path))
        approved = [x for x in signs if x["review"]["status"] == "approved"]
        english = {w.casefold() for x in approved for w, m in x.get("words") or [] if m}
        heads = {w.casefold() for x in approved for w, _ in x.get("words") or []}
        print(f"{iso} ({gloss_lang}, {'+'.join(p.stem for p in spmls)}): {len(signs)} signs, {len(approved)} published, "
              f"{len(english)} words with English, {len(heads)} words in all", flush=True)
    rows = ",\n".join("    { " + ", ".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in pack.items()) + " }"
                      for pack in index["packs"])
    INDEX.write_text('{\n  "packs": [\n' + rows + "\n  ]\n}\n")


def redescribe(paths: list[Path]) -> None:
    """Each converted sign described again from the SignWriting it was converted from, as convert() now
    reads it: its words, meanings, review and id stay as they are."""
    learnt = json.loads(LEARNT.read_text())
    for path in paths:
        pack = json.loads(path.read_text())
        changed = 0
        for x in pack["signs"]:
            fsw = (x.get("source") or {}).get("fsw")
            if not fsw:
                continue
            c = convert(fsw, x["gloss"], x["language"], learnt)
            if not c:
                continue
            before = (x["handed"], x["dominant"], x.get("nondominant"))
            x["handed"], x["dominant"] = c["handed"], c["dominant"]
            if "nondominant" in c:
                x["nondominant"] = c["nondominant"]
            else:
                x.pop("nondominant", None)
            changed += before != (x["handed"], x["dominant"], x.get("nondominant"))
        # written beside and renamed over, so that a render reading the pack never reads half of it
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(pack, ensure_ascii=False, separators=(",", ":")) + "\n")
        os.replace(tmp, path)
        print(f"{path.relative_to(ROOT)}: {changed} of {len(pack['signs'])} signs described otherwise", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["score", "learn", "convert", "convert-all", "png", "redescribe"])
    ap.add_argument("--registry", type=Path, default=REGISTRY, help="convert-all: glottosphere's data/sign_languages.json")
    ap.add_argument("--at-least", type=int, default=300, help="convert-all: entries a language's SignPuddle dictionaries need")
    ap.add_argument("--only", help="convert-all: comma-separated ISO codes")
    ap.add_argument("--show", type=int, default=0)
    ap.add_argument("--spml", type=Path)
    ap.add_argument("--language")
    ap.add_argument("--gloss-lang")
    ap.add_argument("--also", help="convert: languages besides --gloss-lang the dictionary names its signs in, e.g. eng")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--ids", help="png: comma-separated sign ids of --pack to draw into --out")
    ap.add_argument("--pack", type=Path)
    a = ap.parse_args()
    if a.command == "score":
        score(a.show)
    elif a.command == "redescribe":
        index = json.loads(INDEX.read_text())
        paths = [ROOT / p["path"] for p in index["packs"] if p["path"].endswith("/signpuddle.json")
                 and (not a.only or p["language"] in a.only.split(","))]
        redescribe(paths)
    elif a.command == "convert":
        learnt = json.loads(LEARNT.read_text())
        dataset = f"signpuddle-{a.spml.stem}"
        reach = json.loads((GLOSSES / "reach.json").read_text()) if (GLOSSES / "reach.json").exists() else None
        tables = meaning_tables(a.gloss_lang, a.also.split(",") if a.also else [], reach)
        signs = convert_puddle(a.spml, a.language, a.gloss_lang, dataset, learnt, tables, reach)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        pack = {"dataset": dataset, "source": f"https://www.signbank.org/signpuddle2.0/data/spml/{a.spml.name}",
                "license": "CC BY-SA (SignPuddle)", "note": "Converted from SignWriting by scripts/fsw_signdesc.py; drafts.",
                "n": len(signs), "signs": signs}
        a.out.write_text(json.dumps(pack, ensure_ascii=False, separators=(",", ":")) + "\n")
        print(f"{len(signs)} signs from {a.spml.name} → {a.out}; {sum('meanings' in s for s in signs)} with an English meaning")
    elif a.command == "convert-all":
        convert_all(a.registry, a.at_least, set(a.only.split(",")) if a.only else None, a.also.split(",") if a.also else ["eng"])
    elif a.command == "png":
        want = set(a.ids.split(","))
        a.out.mkdir(parents=True, exist_ok=True)
        for s in json.loads(a.pack.read_text())["signs"]:
            if s["id"] in want:
                fsw_png(s["source"]["fsw"], a.out / (s["id"].split("/")[-1] + ".png"))
    else:
        entries = read_spml(SPML)
        learnt = learn(json.loads(ASLLEX.read_text())["signs"], puddle_index(entries), set())
        LEARNT.write_text(json.dumps(learnt, indent=1, ensure_ascii=False) + "\n")
        print(f"wrote {LEARNT.relative_to(ROOT)}: {len(learnt['shapes'])} shapes, {len(learnt['places'])} places")


if __name__ == "__main__":
    sys.exit(main())
