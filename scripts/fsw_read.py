"""What a SignWriting sign says the hands do, read symbol by symbol for fsw_signdesc.convert().

ISWA 2010's symbols are named in Unicode's Sutton SignWriting block (U+1D800…, base 0x100 at U+1D800, in
the same order), and the names say what each movement symbol is: its plane (wall, floor, diagonal), its
shape (straight, wrist flex, curve, hump, loop, circle, rotation…), how many times (single, double,
triple) and whether it alternates. An arrow's fill says whose it is (0 the right hand, 1 the left, 2
both together); its rotation where it goes, as a hand's does. A hand drawn more than once is its start
and its end, in the order the sign's spelling (the A prefix) gives. Contacts (touch, grasp, strike,
brush, rub), finger movements (squeeze, flick, hinge) and the arm (limb) are read where they are drawn.
"""

from __future__ import annotations

import functools
import math
import unicodedata

HAND = (0x100, 0x204)
CONTACT = (0x205, 0x215)
FINGER = (0x216, 0x229)
ARROWS = (0x22a, 0x2f4)
DYNAMIC = (0x2f5, 0x2fe)
HEADS = (0x2ff, 0x36c)
TRUNK = (0x36d, 0x375)
LIMB = (0x376, 0x37d)


def within(base: int, r: tuple[int, int]) -> bool:
    return r[0] <= base <= r[1]


@functools.lru_cache(maxsize=None)
def name_of(base: int) -> str:
    try:
        return unicodedata.name(chr(0x1D800 + base - 0x100)).removeprefix("SIGNWRITING ")
    except ValueError:
        return ""


def _count(words: list[str], default: int = 1) -> int:
    for w, n in (("TRIPLE", 3), ("DOUBLE", 2), ("MULTIPLE", 2), ("SINGLE", 1)):
        if w in words:
            return n
    return default


@functools.lru_cache(maxsize=None)
def info(base: int) -> dict:
    """What a contact, finger-movement, movement or dynamics symbol is."""
    n = name_of(base)
    words = n.replace("-", " ").split()
    if within(base, CONTACT):
        return {"cls": "contact", "kind": words[0].lower(), "count": _count(words), "between": "BETWEEN" in words}
    if within(base, FINGER):
        if n.startswith("SQUEEZE FLICK"):
            kind = "squeeze-flick"
        elif n.startswith("SQUEEZE"):
            kind = "squeeze"
        elif n.startswith("FLICK"):
            kind = "flick"
        elif "HINGE" in n:
            kind = "hinge"
        else:
            kind = "finger-contact"
        many = any(w in words for w in ("MULTIPLE", "SEQUENTIAL", "ALTERNATING", "SCISSORS")) or "UP DOWN" in n
        return {"cls": "finger", "kind": kind, "count": 2 if many else 1}
    if within(base, DYNAMIC):
        kind = ("alternating" if "ALTERNATING" in n else "simultaneous" if "SIMULTANEOUS" in n
                else "every-other" if "EVERY OTHER" in n else "arrowhead" if "ARROWHEAD" in n else words[-1].lower())
        return {"cls": "dynamic", "kind": kind}
    if not within(base, ARROWS):
        return {"cls": "other"}
    head = n.split()[0]  # MOVEMENT-WALLPLANE, TRAVEL-FLOORPLANE, ROTATION-WALLPLANE, MOVEMENT-DIAGONAL
    plane = "diagonal" if "DIAGONAL" in head else "floor" if "FLOORPLANE" in head else "wall"
    hitting = next((h for h, key in (("front", "FRONT WALL"), ("chest", "CHEST"), ("ceiling", "CEILING"),
                                     ("floor", "HITTING FLOOR"), ("wall", "HITTING WALL")) if key in n), None)
    count = _count(words)
    alternating = "ALTERNATING" in words or "ALTERNATE" in words
    if head.startswith("ROTATION"):
        kind, count = "rotation", 2 if (alternating or count > 1) else 1
    elif head.startswith("TRAVEL"):
        kind = "spiral" if "SPIRAL" in n else "shake" if "SHAKING" in n else "travel"
    elif "WRIST FLEX" in n:
        kind = "flex"
    elif "CIRCLE" in n and "HALF" not in n and "THREE" not in n and "QUARTER" not in n:
        kind = "circle"  # arm, wrist and finger circles
    elif "THREE QUARTER" in n.replace("-", " "):
        kind, count = "circle", 1
    elif "LOOP" in words:
        kind = "loop"
    elif "HUMP" in words or "WAVE" in words:
        kind = "hump"
        count = max(count, 2 if "WAVE" in words else 1)
    elif "SHAKING" in n:
        kind = "shake"
    elif "ZIGZAG" in n or "PEAKS" in n:
        kind = "zigzag"
    elif "WALLPLANE CURVE QUARTER" in n:
        kind = "straight"  # a quarter curve is how writers draw most paths that bow a little
    elif "CURVE" in n or "CURVED" in n:
        kind = "curve"
    elif plane == "diagonal":
        kind = "diagonal"
    else:
        kind = "straight"  # single, double, triple; cross, bend, corner, check, box
    if kind == "straight" and alternating:
        kind = "back-and-forth"
    return {"cls": "arrow", "kind": kind, "plane": plane, "count": count, "alternating": alternating,
            "hitting": hitting, "away": "AWAY" in words, "towards": "TOWARDS" in words}


FIRST = {"out": 0, "in": 0, "up": 1, "down": 1, "ipsi": 2, "contra": 2}


def _label(vec: dict[str, float]) -> str:
    """{'up': .7, 'contra': .7} → 'up+contra': the larger first, out and in, then up and down, before the sides."""
    parts = [k for k, v in sorted(vec.items(), key=lambda kv: (-round(kv[1], 2), FIRST[kv[0]])) if v > 0.38]
    return "+".join(parts[:2]) or "out"


def page_vector(rot: int) -> tuple[float, float]:
    """Where rotation 0–7 (8–f mirrored) points on the page: x to the signer's right, y up."""
    r = rot % 8
    ang = math.radians(90 + 45 * r) if rot < 8 else math.radians(90 - 45 * r)
    return math.cos(ang), math.sin(ang)


def chord_turn(base: int) -> int:
    """How far an arrow's way from its start to its end is turned from where its rotation points, in
    45° steps counterclockwise (clockwise when mirrored). A quarter curve drawn upright goes up and to the
    left; a curve on the floor drawn upright goes across, bowing forward; the others go where they point."""
    n = name_of(base)
    if "WALLPLANE CURVE QUARTER" in n or ("WALLPLANE CURVE HITTING" in n):
        return 1
    if n.startswith("MOVEMENT-FLOORPLANE CURVE") and "HITTING" not in n:
        return 2
    return 0


def arrow_direction(sym: dict, right_hand: bool = True) -> str | None:
    """Where an arrow takes the hand, from the signer, for the right hand (mirrored for the left):
    on the wall plane up, down and sideways; on the floor plane out, in and sideways; a diagonal arrow
    away (out) or towards (in) the signer as well as its way on the wall."""
    i = info(sym["base"])
    if i["cls"] != "arrow":
        return None
    turn = chord_turn(sym["base"])
    rot = sym["rot"]
    rot = (rot + turn) % 8 if rot < 8 else 8 + (rot - 8 + turn) % 8
    x, y = page_vector(rot)
    if not right_hand:
        x = -x
    side = {"ipsi": max(x, 0), "contra": max(-x, 0)}
    if i["plane"] == "floor":
        return _label({**side, "out": max(y, 0), "in": max(-y, 0)})
    vec = {**side, "up": max(y, 0), "down": max(-y, 0)}
    if i["plane"] == "diagonal":
        vec = {k: v * 0.75 for k, v in vec.items()}
        vec["in" if i["towards"] else "out"] = 0.75
    return _label(vec)


OPPOSITE = {"out": "in", "in": "out", "up": "down", "down": "up", "contra": "ipsi", "ipsi": "contra"}


def opposite(a: str | None, b: str | None) -> bool:
    """Two arrows going opposite ways on the wall or along the floor: up against down, out against in."""
    if not a or not b:
        return False
    pa, pb = a.split("+"), b.split("+")
    return any(OPPOSITE[p] in pb for p in pa if p in ("up", "down", "out", "in"))


def owner(sym: dict, hands: list[dict] | None = None) -> str:
    """Whose an arrow is: SignWriting fills its head black for the right hand, white for the left,
    and overlaps the two for both. Another fill (a circle's 4) is the hand it is drawn beside."""
    if sym["fill"] in (0, 1, 2):
        return {0: "right", 1: "left", 2: "both"}[sym["fill"]]
    if hands:
        h = min(hands, key=lambda h: dist(h, sym))
        return "right" if h["rot"] < 8 else "left"
    return "both"


# finger movements turn the hand into another shape
SQUEEZED = {"5": "S", "open_b": "flat_o", "B": "flat_o", "flat_b": "flat_o", "curved_5": "S", "C": "S", "baby_c": "baby_o",
            "open_8": "8", "1": "X", "L": "A", "V": "bent_v", "4": "E", "3": "A", "F": "baby_o", "W": "S", "Y": "S", "ILY": "S"}
FLICKED = {"S": "5", "A": "5", "O": "5", "flat_o": "5", "baby_o": "F", "8": "5", "T": "5", "E": "5", "X": "1", "10": "5",
           "M": "5", "N": "5", "bent_v": "V", "C": "5", "baby_c": "L", "open_8": "5"}
HINGED = {"open_b": "bent_b", "B": "bent_b", "flat_b": "bent_b", "5": "curved_5", "V": "bent_v", "1": "X", "4": "bent_b",
          "H": "bent_v", "U": "bent_v", "3": "curved_5", "W": "curved_5", "L": "baby_c", "C": "flat_o"}


def finger_change(kind: str, shape: str) -> str | None:
    table = {"squeeze": SQUEEZED, "flick": FLICKED, "hinge": HINGED, "squeeze-flick": FLICKED}.get(kind, {})
    return table.get(shape)


def center(s: dict) -> tuple[float, float]:
    return s["cx"], s["cy"]


def dist(a: dict, b: dict) -> float:
    return math.hypot(a["cx"] - b["cx"], a["cy"] - b["cy"])


def nearest(syms: list[dict], to: dict) -> dict | None:
    return min(syms, key=lambda s: dist(s, to)) if syms else None


def order_of(sign: dict, sym: dict) -> int:
    """Where a symbol stands in the sign's spelling: the A prefix lists them in the order they happen."""
    return sym.get("order", 0)
