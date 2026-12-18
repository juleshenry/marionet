#!/usr/bin/env python3
"""HamNoSys (as symbol names, the way SiGML and the eSIGN editor write them) → SignDesc drafts.

HamNoSys writes a sign as: an optional symmetry (symmlr: the other hand mirrors the dominant one;
symmpar: it moves in parallel), the hand's configuration (a basic shape with its thumb and bending
diacritics, then the extended finger direction and the palm orientation), a location (a body part,
with touch or close for contact), and the movements (move, arc, circle, replace for a change of shape
or orientation, twisting, nodding, repeats). parbegin … plus … parend gives the two hands each their own
part; parbegin … parend without plus is several things the hand does at once.

Directions are the signer's: o away from the body, i toward it, l and r the signer's left and right,
which for the dominant (right) hand are contra and ipsi. The palm orientation is read relative to the
extended finger direction: its symbols mean what they say for fingers pointing away from the body, and
turn with the hand for the others (fingers up, "palm down" is the palm facing away: tilt a flat hand,
fingers forward and palm down, until the fingers point up).

  python3 scripts/hamnosys_signdesc.py check --tsv FILE        parse a TSV (word, …, hand) and report
  python3 scripts/hamnosys_signdesc.py convert --dataset vsl --source dict.txt --language hos --out data/signs/hos/hamnosys.json
  python3 scripts/hamnosys_signdesc.py convert --dataset isharakotha --source DIR --language qbs --out data/signs/qbs/hamnosys.json
  python3 scripts/hamnosys_signdesc.py self-test

The VSL dictionary is the "Dictionary VSL HamNoSys" file of github.com/raianrido/VSL (GPL-3.0; its signs stay
under it). IsharaKotha is Mendeley Data's 6ykgx65ks5 v2 (CC BY 4.0): DIR holds the API's file list as
files.json and the files, in its order, as files/0000.sigml …. Bangla Sign Language has no ISO 639-3 code
and goes by qbs, of ISO's range for local use. The words get their English as SignPuddle's do
(fsw_signdesc.convert_puddle), from glottosphere's export_gloss_meanings.py vie ben.
"""

from __future__ import annotations

import collections
import math
import re

SHAPES = {"fist", "flathand", "finger2", "finger23", "finger23spread", "finger2345", "pinch12", "pinchall",
          "pinch12open", "cee12", "ceeall", "ceeopen", "cee12open"}
THUMB = {"thumbacrossmod", "thumboutmod", "thumbopenmod"}
BEND = {"fingerstraightmod", "fingerbendmod", "fingerhookmod", "doublebent", "doublehooked", "fingerroundmod"}
FINGERS = {"thumb": "thumb", "indexfinger": "index", "indxfinger": "index", "middlefinger": "middle",
           "ringfinger": "ring", "pinky": "little"}
HAND_PARTS = {"fingertip", "fingernail", "fingerpad", "fingermidjoint", "fingerbase", "fingerside", "thumbside",
              "pinkyside", "palm", "handback", "wristback", "thumbball", "wristpulse", "wristtop", "wristpalm"}
# the body part touched, near it (close) and in front of it (no distance written), where they differ: a
# hand at the shoulders' height that does not touch them is in the space before the upper chest
BODY = {"head": ("head", "head"), "headtop": ("head", "head", "neutral-space-high"), "forehead": ("forehead", "forehead"),
        "eyebrows": ("forehead", "forehead"), "eyes": ("eye", "eye"), "nose": ("nose", "nose"),
        "nostrils": ("nose", "nose"), "ear": ("ear", "ear"), "earlobe": ("ear", "ear"), "cheek": ("cheek", "cheek"),
        "lips": ("mouth", "mouth"), "teeth": ("mouth", "mouth"), "tongue": ("mouth", "mouth"),
        "chin": ("chin", "chin"), "underchin": ("chin", "chin"), "neck": ("neck", "neck"),
        "shouldertop": ("shoulder", "shoulder"), "shoulders": ("chest", "chest-front", "neutral-space-high"),
        "chest": ("chest", "chest", "chest-front"), "stomach": ("belly", "belly", "neutral-space"),
        "belowstomach": ("belly", "belly", "neutral-space")}
TOUCH = {"touch", "interlock", "cross"}
CONTACT = {"touch", "close", "interlock", "cross"}
ACTION = re.compile(r"^(?:move[udlrio]{1,3}|circle[udlrio]{1,3}|clock[udlrio]{1,3}|ellipse\w+|stir\w+|replace|"
                    r"twisting|nodding|swinging|fingerplay|nomotion|wavy|zigzag)$")
MOVE = re.compile(r"^move([udlrio]{1,3})$")
ARC = re.compile(r"^arc([udlr])$")
EXTFINGER = re.compile(r"^extfinger([udlrio]{1,3})$")
PALM = re.compile(r"^palm([udlr]{1,2})$")
REPEATS = {"repeatfromstart": 2, "repeatfromstartseveral": 3, "repeatcontinue": 2, "repeatcontinueseveral": 3,
           "repeatreverse": 2}

# the signer's directions as vectors: x the signer's right, y up, z away from the body
AXES = {"u": (0, 1, 0), "d": (0, -1, 0), "o": (0, 0, 1), "i": (0, 0, -1), "r": (1, 0, 0), "l": (-1, 0, 0)}
WORDS = {"u": "up", "d": "down", "o": "out", "i": "in"}


def vec(letters: str) -> tuple[float, float, float]:
    v = [sum(AXES[c][k] for c in letters) for k in range(3)]
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def rotate(p: tuple, a: tuple, b: tuple) -> tuple:
    """p turned by the smallest rotation that takes the unit vector a to b."""
    k = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    s = math.sqrt(sum(x * x for x in k))
    c = sum(a[i] * b[i] for i in range(3))
    if s < 1e-9:
        return p if c > 0 else (-p[0], p[1], -p[2])  # turned round about the vertical: up stays up
    k = tuple(x / s for x in k)
    dot = sum(k[i] * p[i] for i in range(3))
    cross = (k[1] * p[2] - k[2] * p[1], k[2] * p[0] - k[0] * p[2], k[0] * p[1] - k[1] * p[0])
    return tuple(p[i] * c + cross[i] * s + k[i] * dot * (1 - c) for i in range(3))


def rotate_from_out(f: tuple, p: tuple) -> tuple:
    """The palm direction p names, for fingers pointing f: the hand, fingers forward, turned about the
    vertical to face where the fingers head, then tilted up or down to them. Fingers up, "palm down" is
    the palm facing away (Vietnamese CON_VOI lays the back of the hand on the nose so); fingers up and
    left, "palm down" is down and left (NHÀ, the roof); fingers toward the body, "palm down and right"
    is down and to the left (TÔI, the index at the chest)."""
    flat = math.hypot(f[0], f[2])
    heading = (f[0] / flat, 0.0, f[2] / flat) if flat > 1e-6 else (0.0, 0.0, 1.0)
    return rotate(rotate(p, (0.0, 0.0, 1.0), heading), heading, f)


def label(v: tuple, hand: str = "dom") -> str:
    """A vector in SignDesc's words; the right (dominant) hand's ipsi is the signer's right."""
    x = v[0] if hand == "dom" else -v[0]
    parts = {"ipsi": max(x, 0), "contra": max(-x, 0), "up": max(v[1], 0), "down": max(-v[1], 0),
             "out": max(v[2], 0), "in": max(-v[2], 0)}
    chosen = [k for k, w in sorted(parts.items(), key=lambda kv: -kv[1]) if w > 0.38]
    return "+".join(chosen[:2]) or "out"


def direction(letters: str, hand: str = "dom") -> str:
    """A movement's letters (ul, do…) as SignDesc's direction: "up+contra"."""
    side = {"r": "ipsi", "l": "contra"} if hand == "dom" else {"r": "contra", "l": "ipsi"}
    parts = []
    for c in letters:
        w = WORDS.get(c) or side[c]
        if w not in parts:
            parts.append(w)
    return "+".join(parts)


# --- reading the symbols into the two hands' parts -------------------------------------------------------

def tag_hands(tokens: list[str]) -> list[tuple[str, str]]:
    """Each symbol with the hand it is for: 'both', 'dom' or 'nd'. In parbegin … plus … parend the part
    before plus is the dominant hand's; a par without plus is things done at once, by whoever was doing them."""
    out: list[tuple[str, str]] = []

    def walk(i: int, hand: str) -> int:
        while i < len(tokens):
            t = tokens[i]
            if t == "parbegin":
                j, depth, plus = i + 1, 1, None
                while j < len(tokens) and depth:
                    depth += {"parbegin": 1, "parend": -1}.get(tokens[j], 0)
                    if tokens[j] == "plus" and depth == 1 and plus is None:
                        plus = j
                    j += 1
                end = j - 1  # the matching parend
                if plus is not None:
                    walk_range(i + 1, plus, "dom" if hand == "both" else hand)
                    walk_range(plus + 1, end, "nd" if hand == "both" else hand)
                else:
                    walk_range(i + 1, end, hand)
                i = end + 1
                continue
            if t == "parend":
                return i
            if t not in ("seqbegin", "seqend", "fusionbegin", "fusionend", "plus"):
                out.append((t, hand))
            i += 1
        return i

    def walk_range(a: int, b: int, hand: str) -> None:
        nonlocal tokens
        saved = tokens
        tokens = saved[:b]
        walk(a, hand)
        tokens = saved

    walk(0, "both")
    return out


ALL = ("index", "middle", "ring", "little")
EXTENDED = {"fist": (), "flathand": ALL, "finger2": ("index",), "finger23": ("index", "middle"),
            "finger23spread": ("index", "middle"), "finger2345": ALL}
CLOSING = {"doublebent", "doublehooked", "fingerhookmod"}


def shape_of(run: list[str]) -> str | None:
    """A basic handshape with its diacritics → one of marionet's handshapes. After the basic shape, a
    finger named and not followed by a diacritic is which finger is out (finger2 then pinky: the little
    finger alone, the letter I); a finger followed by one is bent so (indexfinger doublebent: the index
    closed, VSL's T, with the other three out)."""
    base = next((t for t in run if t in SHAPES), None)
    if base is None:
        return None
    thumb = next((t for t in run if t in THUMB), None)
    rest = run[run.index(base) + 1:]
    whole = []  # diacritics for every finger: those before any finger is named
    for t in rest:
        if t in FINGERS:
            break
        if t in BEND:
            whole.append(t)
    out = list(EXTENDED.get(base, ()))
    chosen = []
    for k, t in enumerate(rest):
        if t not in FINGERS or FINGERS[t] == "thumb":
            continue
        mod = rest[k + 1] if k + 1 < len(rest) and rest[k + 1] in BEND else None
        finger = FINGERS[t]
        if mod is None and base in ("finger2", "finger23", "finger23spread"):
            chosen.append(finger)
        elif mod in CLOSING and finger in out:
            out.remove(finger)
        elif mod == "fingerstraightmod" and finger not in out:
            out.append(finger)
    if chosen:
        out = sorted(set(chosen), key=ALL.index) if len(chosen) >= len(EXTENDED[base]) else \
            sorted(set(out) - {"index"} | set(chosen), key=ALL.index)
    hooked = any(t in ("fingerhookmod", "doublehooked", "doublebent") for t in whole)
    bent = bool(whole) and set(whole) != {"fingerstraightmod"}
    thumb_out = thumb in ("thumboutmod", "thumbopenmod")
    if base in ("pinch12", "pinch12open"):
        return "F"
    if base == "pinchall":
        return "flat_o"
    if base in ("cee12", "cee12open"):
        return "baby_c"
    if base in ("ceeall", "ceeopen"):
        return "C"
    fingers = tuple(out)
    if not fingers:
        return {"thumbacrossmod": "S", "thumboutmod": "10", "thumbopenmod": "10"}.get(thumb, "A")
    if fingers == ("index",):
        return "X" if bent else "L" if thumb_out else "1"
    if fingers == ("little",):
        return "Y" if thumb_out else "I"
    if fingers == ("index", "little"):
        return "ILY" if thumb_out else "horns"
    if fingers == ("index", "middle"):
        return "bent_v" if bent else "3" if thumb_out else "V" if base != "finger23" else "U"
    if fingers == ("index", "middle", "ring"):
        return "W"
    if fingers == ("middle", "ring", "little"):
        return "F"
    if len(fingers) == 4:
        if base == "flathand":
            if hooked and thumb == "thumbacrossmod":
                return "E"
            if bent:
                return "bent_b"
            return {"thumbacrossmod": "B", "thumboutmod": "open_b", "thumbopenmod": "open_b"}.get(thumb, "flat_b")
        if hooked or bent:
            return "curved_5"
        return "4" if thumb == "thumbacrossmod" else "5"
    return "5" if len(fingers) >= 3 else "V"


def first_shape(items: list[str]) -> str | None:
    """The handshape the symbols start with: a basic shape and the diacritics after it, up to "between"."""
    for k, t in enumerate(items):
        if t in SHAPES:
            run = [t]
            for u in items[k + 1:]:
                if u in THUMB or u in BEND or u in FINGERS:
                    run.append(u)
                else:
                    break
            return shape_of(run)
    return None


def palm_letters(items: list[str]) -> str | None:
    return next((PALM.match(t).group(1) for t in items if PALM.match(t)), None)


def finger_letters(items: list[str]) -> str | None:
    return next((EXTFINGER.match(t).group(1) for t in items if EXTFINGER.match(t)), None)


def orientation(items: list[str], hand: str, held: str | None = None) -> tuple[str | None, str | None]:
    """(palm, fingers) from the first extended finger direction and palm orientation. A palm given
    alone (a replace that only turns the hand) is read against the fingers' direction `held`."""
    f = finger_letters(items)
    p = next((PALM.match(t).group(1) for t in items if PALM.match(t)), None)
    fv = vec(f or held) if (f or held) else None
    if fv is None:
        return (label(vec(p), hand) if p else None), None
    pv = rotate_from_out(fv, vec(p)) if p else None
    return (label(pv, hand) if pv else None), (label(fv, hand) if f else None)


SITES = {"fingertip": "fingertips", "fingerpad": "fingertips", "fingernail": "fingertips", "palm": "palm",
         "handback": "back", "pinkyside": "pinky-side", "thumbside": "thumb", "thumbball": "thumb"}


def convert(tokens: list[str]) -> dict | None:
    """SignDesc's handed, dominant and nondominant parts of a sign written as HamNoSys symbol names
    (without their "ham"), or None for one this cannot read (no handshape)."""
    tokens = [t[3:] if t.startswith("ham") else t for t in tokens if t]
    tokens = [t.strip(' !"') for t in tokens]
    tagged = tag_hands(tokens)
    start = next((k for k, (t, _) in enumerate(tagged) if ACTION.match(t)), len(tagged))
    head, rest = tagged[:start], tagged[start:]
    for_hand = lambda part, h: [t for t, who in part if who in ("both", h)]
    dom_items, nd_items = for_hand(head, "dom"), for_hand(head, "nd")
    two_part = any(who == "nd" for _, who in tagged)
    symm = next((t for t in tokens if t in ("symmlr", "symmpar", "symmud", "symmlrud")), None)
    alternating = "alternatingmotion" in tokens

    shape = first_shape(dom_items)
    if shape is None:
        return None
    palm, fingers = orientation(dom_items, "dom")
    dom = {"handshape": shape}
    if palm:
        dom["palm"] = palm
    if fingers:
        dom["fingers"] = fingers

    places = [t for t in dom_items if t in BODY]
    # contact with the body is written after the place (chest touch; lips close fingertip); a touch before
    # it is of the hands with each other (NHÀ's fingertips meeting at the shoulders' height)
    after = dom_items[dom_items.index(places[0]) + 1:] if places else []
    contact = any(t in TOUCH for t in after)
    near = not contact and "close" in after
    weak = "nondominant" in dom_items or "nondominant" in tokens[:start + 3]
    parts = [t for t in dom_items if t in HAND_PARTS]
    if weak or (two_part and not symm and not places and (parts or contact)):
        location = "weak-hand"
    elif places:
        where = BODY[places[0]]
        location = where[0] if contact else where[1] if near else where[-1]
        if places[0] == "shoulders" and contact and "lrbeside" in dom_items:
            location = "shoulder"  # touching beside the shoulder line: the shoulder itself
    else:
        location = "neutral-space"
    dom["location"] = location
    site = next((SITES[t] for t in parts if t in SITES), None)
    if site and contact and location not in ("weak-hand", "neutral-space", "neutral-space-high", "chest-front"):
        if site == "fingertips" and shape in ("1", "L", "X", "ILY", "horns"):
            site = "index"
        dom["site"] = site

    dom["movement"] = movements([(t, who) for t, who in rest if who in ("both", "dom")], tokens,
                                finger_letters(dom_items), palm_letters(dom_items))

    if symm:
        handed = "2h-alternating" if alternating else "2h-symmetric"
    elif two_part or location == "weak-hand":
        handed = "2h-asymmetric"
    else:
        handed = "1h"
    desc = {"handed": handed, "dominant": dom}
    if handed != "1h":
        nd_shape = first_shape(nd_items) if two_part else None
        if symm and not nd_shape:
            nd_shape, (npalm, nfingers) = shape, (palm, fingers) if symm == "symmlr" else orientation(dom_items, "nd")
        else:
            npalm, nfingers = orientation(nd_items, "nd") if two_part else (None, None)
            if not nd_shape:
                nd_shape = "flat_b" if location == "weak-hand" else shape
            if not npalm and not nfingers and location == "weak-hand":
                npalm, nfingers = "up", "contra"
        nd = {"handshape": nd_shape}
        if npalm:
            nd["palm"] = npalm
        if nfingers:
            nd["fingers"] = nfingers
        desc["nondominant"] = nd
    return desc


def movements(rest: list[tuple[str, str]], tokens: list[str], held: str | None = None,
              held_palm: str | None = None) -> list[dict]:
    """The dominant hand's movements: paths (move, with arc for a curved one), circles, a change of shape or
    orientation (replace), twisting and nodding; touch after a path is contact at its end."""
    items = [t for t, _ in rest]
    out: list[dict] = []
    k = 0
    while k < len(items):
        t = items[k]
        m = MOVE.match(t)
        if m:
            way = direction(m.group(1))
            if valid_direction(way):
                move = {"type": "linear", "direction": way}
                nxt = items[k + 1:k + 4]
                if any(ARC.match(u) for u in nxt):
                    move["type"] = "arc"
                if out and out[-1].get("direction") == way and out[-1]["type"] == move["type"]:
                    out[-1]["reps"] = out[-1].get("reps", 1) + 1  # moved, moved: the same stroke twice
                else:
                    out.append(move)
                if "touch" in nxt[:2]:
                    out[-1]["contact"] = "end"
        elif t.startswith(("circle", "clock", "ellipse", "stir")):
            if not (out and out[-1]["type"] == "circle"):
                out.append({"type": "circle"})
        elif t == "replace":
            after = []
            for u in items[k + 1:]:
                if ACTION.match(u):
                    break
                after.append(u)
            change = {"type": "change"}
            shape = first_shape(after)
            f, p = finger_letters(after), palm_letters(after)
            palm = fingers = None
            if (f or p) and (f or held) and (p or held_palm):
                held, held_palm = f or held, p or held_palm  # a turn names what changes; the rest is held
                fv = vec(held)
                palm, fingers = label(rotate_from_out(fv, vec(held_palm))), label(fv)
            if shape:
                change["handshape"] = shape
            if palm:
                change["palm"] = palm
            if fingers:
                change["fingers"] = fingers
            if len(change) > 1:
                out.append(change)
        elif t == "twisting":
            out.append({"type": "twist", "reps": 2})
        elif t in ("nodding", "swinging"):
            out.append({"type": "nod", "reps": 2})
        k += 1
    reps = next((REPEATS[t] for t in tokens if t in REPEATS), None)
    if reps and out:
        first = out[0]
        first["reps"] = max(first.get("reps", 1), reps)
    return out[:4]


def valid_direction(way: str) -> bool:
    opposite = {"out": "in", "in": "out", "up": "down", "down": "up", "contra": "ipsi", "ipsi": "contra"}
    parts = way.split("+")
    return 0 < len(parts) <= 3 and len(set(parts)) == len(parts) and not any(opposite[p] in parts for p in parts)


# --- reading the sources -------------------------------------------------------------------------------

def read_tsv(path) -> list[dict]:
    """The VSL dictionary's rows: Word, Mouth, the other non-manual columns, Hand (comma-separated symbol names)."""
    import csv
    rows = list(csv.reader(open(path, encoding="utf-8"), delimiter="\t"))
    head = rows[0]
    hand, mouth = head.index("Hand"), head.index("Mouth")
    return [{"word": r[0], "mouth": r[mouth], "tokens": r[hand].split(","), "row": k}
            for k, r in enumerate(rows[1:]) if len(r) > hand]


SIGML_SYMBOL = re.compile(r"<(ham\w+)\s*/>")
SIGML_MANUAL = re.compile(r"<hamnosys_manual>(.*?)</hamnosys_manual>", re.S)


def read_sigml(text: str) -> list[list[str]]:
    """The manual part of each sign of a SiGML file, as symbol names."""
    return [SIGML_SYMBOL.findall(m) for m in SIGML_MANUAL.findall(text)]


# --- Vietnamese Sign Language (raianrido/VSL, GPL-3.0) ---------------------------------------------------

VI_ONSET = "(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|b|c|d|g|h|k|l|m|n|p|r|s|t|v|x)?"
VI_SYLLABLE = re.compile(VI_ONSET + "[aeiouy]{1,3}(?:ng|nh|ch|c|m|n|p|t)?")
VI_LETTERS = set("aăâbcdđeêghiklmnoôơpqrstuưvxy") | set("fjwz")
SAMPA = re.compile(r"[{@:_]|^[A-Z]\d\d$")  # BSL mouth pictures (bO:l, {nd) and mouth gestures (L07)


def vfold(word: str) -> str:
    import unicodedata
    word = word.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", word) if not unicodedata.combining(c)).lower()


def marked(word: str) -> bool:
    return vfold(word) != word.lower()


def vietnamese_shaped(word: str) -> bool:
    parts = [p for p in word.lower().split() if p]
    return bool(parts) and all(VI_SYLLABLE.fullmatch(p) for p in parts)


def vsl_entries(rows: list[dict], known: set[str], english: dict) -> tuple[list[dict], collections.Counter]:
    """The VSL dictionary's signs, each named by its Vietnamese word. The file holds besides them the
    English-named BSL signs of JASigning's examples (ball_bouncing, all_over_norfolk), told by their BSL
    mouth pictures (bO:l) or, without one, by being English words; they are left out. About a third of the
    Vietnamese is written without its marks (con_voi, phuong_phap): a word gets them back where one word
    the file writes with marks, or else one word of the Vietnamese dictionary (`known`), folds to it, and
    is left out where several do (ban: bạn, bàn, bán). The marks of the tones (ʾ, ˅) and a word with a tone
    of one letter (ủ) are not signs this reads."""
    marked_words = collections.defaultdict(set)
    for r in rows:
        w = re.sub(r"\d+$", "", r["word"]).replace("_", " ").strip().lower()
        if marked(w):
            marked_words[vfold(w)].add(w)
    dictionary = collections.defaultdict(set)
    for w in known:
        dictionary[vfold(w)].add(w.lower())
    why = collections.Counter()
    out = []
    for r in rows:
        w = re.sub(r"\d+$", "", r["word"]).replace("_", " ").strip().lower()
        if not w or not re.search(r"\w", w):
            why["mark"] += 1
            continue
        if w.isdigit():
            out.append({"glosses": [w], "hamnosys": ",".join(r["tokens"]), "tokens": r["tokens"], "dataset": "hamnosys-vsl"})
            why["number"] += 1
            continue
        if len(w) == 1 and w not in VI_LETTERS:
            why["one letter, a word"] += 1
            continue
        if not marked(w):
            if SAMPA.search(r["mouth"]) and r["mouth"] != r["word"]:
                why["BSL"] += 1
                continue
            if not vietnamese_shaped(w) and len(w) > 1:
                why["not Vietnamese"] += 1
                continue
            parts = w.split()
            if len(w) > 1 and r["mouth"] != r["word"] and (english.get(w, 0) > 0 or all(english.get(p, 0) > 0 for p in parts)) \
                    and not marked_words.get(w) and not (dictionary.get(w) and w in dictionary[w]):
                why["English"] += 1
                continue
            if len(w) > 1:
                twins = marked_words.get(w) or dictionary.get(w) or set()
                if w in twins:
                    pass  # a word written without marks (cao, hoa)
                elif len(twins) == 1:
                    w = next(iter(twins))
                    why["marks back"] += 1
                else:
                    why["ambiguous" if twins else "unknown"] += 1
                    continue
        out.append({"glosses": [w], "hamnosys": ",".join(r["tokens"]), "tokens": r["tokens"], "dataset": "hamnosys-vsl"})
        why["read"] += 1
    return out, why


# --- Bangla Sign Language (IsharaKotha, CC BY 4.0) ------------------------------------------------------

ISHARA_NAME = re.compile(r"^(.+?)\s*(?:\(([^()]*)\))?\s*\.sigml$")


def ishara_entries(folder) -> tuple[list[dict], collections.Counter]:
    """IsharaKotha's signs, one SiGML file each, named by its file: "কুকুর (Dog).sigml", the Bangla word and
    the authors' English; a word's file without the English is a copy. The sentences' folder is left out."""
    import json
    from pathlib import Path
    folder = Path(folder)
    files = json.loads((folder / "files.json").read_text())
    why = collections.Counter()
    out = []
    for k, f in enumerate(files):
        if f["folder"].startswith("Sentence"):
            why["sentence"] += 1
            continue
        path = folder / "files" / f"{k:04d}.sigml"
        if not path.exists():
            why["missing"] += 1
            continue
        signs = read_sigml(path.read_text(encoding="utf-8"))
        m = ISHARA_NAME.match(f["name"])
        if not signs or not m:
            why["unread"] += 1
            continue
        bangla, english = m.group(1).strip(), (m.group(2) or "").strip()
        tail = re.match(r"^(.*?[^\x00-\x7f])_([A-Za-z][A-Za-z _]*)$", bangla)  # বসা_LIVE: the English after "_"
        if tail:
            bangla, english = tail.group(1), english or tail.group(2)
        english = re.sub(r"_S\b", "'S", english).replace("_", " ").strip()  # EARTH_S SURFACE
        gloss = f"{bangla} ({english})" if english else bangla
        out.append({"glosses": [gloss], "hamnosys": ",".join(signs[0]), "tokens": signs[0],
                    "dataset": "hamnosys-isharakotha", "category": f["folder"]})
        why["read"] += 1
    return out, why


def to_desc(language: str):
    def make(entry: dict, gloss: str) -> dict | None:
        desc = convert(entry["tokens"])
        if not desc:
            return None
        return {"schema": "marionet.signdesc/v0", "language": language, "gloss": gloss.upper(), **desc}
    return make


DATASETS = {
    "vsl": {"dataset": "hamnosys-vsl", "pack": "hamnosys", "gloss_lang": "vie", "also": [],
            "source": "https://github.com/raianrido/VSL", "license": "GPL-3.0",
            "note": "Converted from HamNoSys by scripts/hamnosys_signdesc.py. The data is GPL-3.0 (the repository's "
                    "licence): kept under it, apart from marionet's code."},
    "isharakotha": {"dataset": "hamnosys-isharakotha", "pack": "hamnosys", "gloss_lang": "ben", "also": ["eng"],
                    "source": "https://data.mendeley.com/datasets/6ykgx65ks5/2", "license": "CC BY 4.0",
                    "note": "Converted from HamNoSys (SiGML) by scripts/hamnosys_signdesc.py."},
}


def convert_dataset(name: str, path, language: str, out=None) -> tuple[list[dict], collections.Counter]:
    import json
    import fsw_signdesc as fsw
    spec = DATASETS[name]
    reach = json.loads((fsw.GLOSSES / "reach.json").read_text())
    tables = fsw.meaning_tables(spec["gloss_lang"], spec["also"], reach)
    if name == "vsl":
        known = set(tables[0][2])
        words = fsw.GLOSSES / f"{spec['gloss_lang']}.words.json"
        if words.exists():
            known |= set(json.loads(words.read_text()))
        entries, why = vsl_entries(read_tsv(path), known, reach)
    else:
        entries, why = ishara_entries(path)
    signs = fsw.convert_puddle(None, language, spec["gloss_lang"], spec["dataset"], {}, tables, reach,
                               entries=entries, to_desc=to_desc(language), pack=spec["pack"],
                               kept=fsw.pack_variants(out) if out else None)  # a sign keeps the variant it was converted from
    if name == "isharakotha":
        authors_first(signs, [t for t in tables if t[0] == "eng"], reach, tables)
    return signs, why


def authors_first(signs: list[dict], english: list, reach: dict, tables: list | None = None) -> None:
    """IsharaKotha names each sign in Bangla and in English: the authors' English is what the sign means
    where English has the word, before the Bangla word's first sense in the dictionaries (খুন, MURDER, is
    not "worried"). Where it is not an English headword, the dictionaries' sense stands only if it is the
    same word spelt otherwise (CHATTOGRAM: Chittagong, MALERIA: malaria); else the authors' English
    stands if its words are English (WAVE A HAND, where the dictionaries give হাত মারা a vulgar sense),
    and the sign is left a draft if not (BHOLA, a district, is not ভোলা "to forget"). A letter keeps its letter."""
    import difflib
    import json
    import fsw_signdesc as fsw
    path = fsw.GLOSSES / "eng.cased.json"  # the words English writes only with capitals: AIDS, not aids, "aid"
    cased = json.loads(path.read_text()) if path.exists() else {}
    for sign in signs:
        m = re.search(r"\(([^()]*)\)\s*$", sign["gloss"])
        word = next(iter(sign.get("spoken") or []), None)
        if not m or not word or fsw.alphabet_letter([word]) or sign["review"]["status"] != "approved":
            continue
        note = m.group(1).lower().strip()
        acronym = next((c for c in cased.get(note, ()) if c.isupper() and len(c) > 1), None)
        meaning = fsw.english_of([acronym or note], english)
        if not meaning:
            theirs = (sign.get("meanings") or [{}])[0].get("text") or ""
            plain = re.sub(r"[-_]+", " ", note)
            alike = lambda e: difflib.SequenceMatcher(None, plain.replace(" ", ""), e.lower().replace(" ", "")).ratio() >= 0.7
            if theirs and alike(theirs):
                continue
            # or another of the word's senses (ডাব, GREEN COCOANUT, whose entry gives "green" first: coconut)
            hit = fsw.look_up(word, tables or english)
            other = next((e for e in fsw.english_words(hit[1]) if alike(e)), None) if hit else None
            if other:
                sign["meanings"] = [{"text": other}]
                sign["words"] = [[word, other]]
                continue
            if all(w in reach for w in plain.split() if len(w) >= 3):
                meaning = plain
            else:
                sign.pop("meanings", None)
                sign.pop("words", None)
                sign["review"] = {"status": "draft", "reviewer_kind": "converter"}
                continue
        sign["meanings"] = [{"text": meaning}]
        sign["words"] = [[word, meaning]]


def self_test() -> None:
    """The readings this converter must keep, from the VSL dictionary's own rows."""
    sign = lambda text: convert(text.split(","))
    five = sign("hamfinger2345,hamthumboutmod,hamextfingeru,hampalmd,hamshoulders,hamlrat")
    assert five["dominant"] == {"handshape": "5", "palm": "out", "fingers": "up", "location": "neutral-space-high",
                                "movement": []}, five
    roof = sign("hamsymmlr,hamflathand,hamextfingerul,hampalmd,hamseqbegin,hamtouch,hamfingertip,hammiddlefinger,"
                "hamseqend,hamshoulders")  # NHÀ: the hands meet at the fingertips, at the shoulders' height
    assert roof["handed"] == "2h-symmetric" and roof["dominant"]["palm"] == "contra+down", roof
    assert roof["dominant"]["location"] == "neutral-space-high" and "site" not in roof["dominant"], roof
    me = sign("hamfinger2,hamthumbacrossmod,hamextfingeril,hambetween,hamextfingeri,hampalmdr,hamchest,hamtouch")
    assert me["dominant"]["location"] == "chest" and me["dominant"]["palm"] == "down+contra", me
    eleven = sign("hamfinger2,hamthumbacrossmod,hamextfingeru,hampalml,hamshoulders,hamlrat,hamparbegin,hamreplace,"
                  "hamfinger2,hamthumbacrossmod,hampalmd,hambetween,hampalml,hammover,hamsmallmod,hamarcd,hamsmallmod,hamparend")
    assert eleven["dominant"]["movement"][0] == {"type": "change", "handshape": "1", "palm": "out", "fingers": "up"}, eleven
    assert eleven["dominant"]["movement"][1] == {"type": "arc", "direction": "ipsi"}, eleven
    letters = {"a": "hamfist,hamindexfinger,hamdoublebent,hammiddlefinger,hamdoublebent,hamringfinger,hamdoublebent,"
                    "hampinky,hamdoublebent,hamextfingeru,hampalmd",
               "i": "hamfinger2,hampinky,hamextfingeru,hampalmd",
               "l": "hamfinger2,hamthumboutmod,hammiddlefinger,hamdoublebent,hamringfinger,hamdoublebent,hampinky,"
                    "hamdoublebent,hamextfingeru,hampalmd",
               "y": "hamfinger2,hamthumboutmod,hampinky,hamindexfinger,hamdoublebent,hammiddlefinger,hamdoublebent,"
                    "hamringfinger,hamdoublebent,hamextfingeru,hampalmd",
               "t": "hamfinger2345,hamthumbopenmod,hamindexfinger,hamdoublebent,hamextfingeru,hampalmd",
               "w": "hamfinger2345,hamthumbacrossmod,hampinky,hamdoublebent,hamextfingeru,hampalmd",
               "e": "hamflathand,hamfingerhookmod,hamthumbacrossmod,hamextfingeru,hampalmd"}
    shapes = {k: sign(v)["dominant"]["handshape"] for k, v in letters.items()}
    assert shapes == {"a": "A", "i": "I", "l": "L", "y": "Y", "t": "F", "w": "W", "e": "E"}, shapes
    rows = [{"word": "con_voi", "mouth": "", "tokens": ["hamflathand"], "row": 0},
            {"word": "ball_bouncing", "mouth": "bO:l", "tokens": ["hamflathand"], "row": 1},
            {"word": "get", "mouth": "", "tokens": ["hamflathand"], "row": 2},
            {"word": "ban", "mouth": "", "tokens": ["hamflathand"], "row": 3},
            {"word": "ʾ", "mouth": "ʾ", "tokens": ["hamflathand"], "row": 4}]
    entries, why = vsl_entries(rows, {"con voi", "bạn", "bàn", "bán"}, {"get": 600, "ball": 500})
    assert [e["glosses"] for e in entries] == [["con voi"]], entries
    assert why["BSL"] == 1 and why["English"] == 1 and why["ambiguous"] == 1 and why["one letter, a word"] == 1, why
    print("hamnosys_signdesc self-test ok")


def main() -> None:
    import argparse
    import json
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["check", "convert", "self-test"])
    ap.add_argument("--tsv", help="check: a TSV of word, …, Hand")
    ap.add_argument("--dataset", choices=sorted(DATASETS), help="convert: which dictionary")
    ap.add_argument("--source", help="convert: the VSL TSV, or IsharaKotha's folder (files.json and files/)")
    ap.add_argument("--language", help="convert: the sign language's code")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--show", type=int, default=12)
    args = ap.parse_args()
    if args.command == "self-test":
        self_test()
        return
    if args.command == "convert":
        signs, why = convert_dataset(args.dataset, args.source, args.language, args.out)
        spec = DATASETS[args.dataset]
        published = [s for s in signs if s["review"]["status"] == "approved"]
        print(f"{args.dataset}: {dict(why)}; {len(signs)} signs, {len(published)} published, "
              f"{sum(1 for s in published if s.get('meanings'))} with English")
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            pack = {"dataset": spec["dataset"], "source": spec["source"], "license": spec["license"],
                    "note": spec["note"], "n": len(signs), "signs": signs}
            args.out.write_text(json.dumps(pack, ensure_ascii=False, indent=1) + "\n")
        return
    rows = read_tsv(args.tsv)
    out = [(r["word"], convert(r["tokens"])) for r in rows]
    ok = [(w, d) for w, d in out if d]
    print(f"{len(ok)} of {len(out)} read")
    print(collections.Counter(d["handed"] for _, d in ok))
    print(collections.Counter(d["dominant"]["handshape"] for _, d in ok).most_common())
    print(collections.Counter(d["dominant"]["location"] for _, d in ok).most_common())
    print(collections.Counter((d["dominant"]["movement"] or [{"type": "-"}])[0]["type"] for _, d in ok).most_common())
    for w, d in ok[:args.show]:
        print(w, json.dumps(d, ensure_ascii=False))


if __name__ == "__main__":
    main()
