#!/usr/bin/env python3
"""Global Signbank's NGT dataset (Sign Language of the Netherlands, `dse`) → SignDesc, in
data/signs/dse/signbank.json. Phonology only: no videos are fetched or used.

The public NGT glosses are under CC BY 4.0 ("A Creative Commons BY 4.0 International license applies
to all accessible lexical items", (c) Radboud University & University of Amsterdam). Name signs and
test items are not public, and example sentences (CC BY-NC-SA) are not read.

Two sources, both in data/raw/signbank-ngt/ (git-ignored):
  glosses.json   Signbank's package for the dataset (zip, 6 MB): ID glosses, Dutch and English senses,
                 handedness, strong and weak hand, location.
                   curl -A marionet-research/0.1 -o pkg.zip \
                     'https://signbank.cls.ru.nl/dictionary/package/?dataset_name=NGT' && unzip pkg.zip
  pages/{id}.html  The gloss's page, https://signbank.cls.ru.nl/dictionary/gloss/{id}: the only place
                 with movement and orientation (movSh, movDir, contType, repeat, altern, handCh, oriCh,
                 relOriMov, relOriLoc). dataingestplan.md asks for Signbank's CSV export (a registered
                 account with access to the dataset) and not the HTML viewer: run `fetch` only once that
                 is agreed. It reads one page at a time, --delay seconds apart (1.5 by default, never
                 under 1), skips pages already cached, and can be stopped and run again. By default it reads only the
                 glosses that the package's phonology makes a sign of (5,367 of 6,862).

  python3 scripts/ingest_signbank.py fetch [--ids 2847,3808 | --all] [--limit N] [--delay 1.5]
  python3 scripts/ingest_signbank.py convert [--with-named] [--out data/signs/dse/signbank.json]

The tables from Signbank's values to the library's are data/sources/signbank_ngt_map.json. A sign is
kept when node says it compiles (src/ir.js isCompilable, validateSignDesc, compileSignDesc) and its
dominant handshape, location and handedness are mapped (and the weak hand's handshape, for a sign whose
weak hand is a base). A sign whose page was read is approved as converted, labelled as not checked by
a signer; one whose page was not read has no movement to play and stays a draft. Its English is the
first of the English senses, or else Signbank's English ID gloss (source.meaning says so). What a sign does
that the library cannot play is kept in source.lost, and Signbank's own values in source.phonology.
"""

from __future__ import annotations

import argparse
import collections
import datetime
import html
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/signbank-ngt"
PACKAGE = RAW / "glosses.json"
PAGES = RAW / "pages"
MAP_PATH = ROOT / "data/sources/signbank_ngt_map.json"
OUT = ROOT / "data/signs/dse/signbank.json"
REACH = ROOT / "data/sources/glosses/reach.json"  # from glottosphere's export_gloss_meanings.py
DUTCH = ROOT / "data/sources/glosses/nld.json"  # the same: {Dutch word: [English, ...]}
TODAY = datetime.date.today().isoformat()

SITE = "https://signbank.cls.ru.nl"
GLOSS_URL = SITE + "/dictionary/gloss/{id}"
USER_AGENT = "marionet-research/0.1"

# The phonology cells of a gloss page, <td id='FIELD'>
FIELDS = ("handedness", "domhndsh", "subhndsh", "handCh", "relatArtic", "locprim", "contType", "movSh",
          "movDir", "repeat", "altern", "relOriMov", "relOriLoc", "oriCh")
# The package's names for the fields it has
PACKAGE_FIELDS = {"handedness": "Handedness", "domhndsh": "Strong Hand", "subhndsh": "Weak Hand", "locprim": "Location"}
EMPTY = {"", "-", "n/a", "none", "no", "false", "0", "&nbsp;"}
CELL = re.compile(r"<td id=['\"](\w+)['\"][^>]*>(.*?)</td>", re.S)


# ---------------------------------------------------------------- pages


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = html.unescape(re.sub(r"<[^>]+>", " ", value)).replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return None if text.lower() in EMPTY else text


def parse_page(text: str) -> dict:
    """The page's phonology {field: value} (absent and "-" cells left out), its gloss id and ID gloss."""
    cells = {}
    for field, value in CELL.findall(text):
        if field in FIELDS and field not in cells:
            v = clean(value)
            if v is not None:
                cells[field] = v
    m = re.search(r"this_gloss_id\s*=\s*(\d+)", text)
    g = re.search(r"<td id=['\"]annotation_idgloss_nl['\"][^>]*>(.*?)</td>", text, re.S)
    return {"id": m.group(1) if m else None, "gloss": clean(g.group(1)) if g else None, "phonology": cells}


def page_of(gid: str) -> dict | None:
    """The cached page of a public gloss, parsed; None if not fetched or not public."""
    path = PAGES / f"{gid}.html"
    if not path.exists():
        return None
    page = parse_page(path.read_text(encoding="utf-8", errors="replace"))
    return page if page["id"] == gid else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # a gloss that is not public redirects to the login
        return None


def fetch(ids: list[str], delay: float) -> None:
    """Each gloss page not cached yet, one request at a time, `delay` seconds apart. A page that does
    not answer 200 is recorded in pages/{id}.status and not asked for again."""
    delay = max(1.0, delay)
    PAGES.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(_NoRedirect)
    todo = [i for i in ids if not (PAGES / f"{i}.html").exists() and not (PAGES / f"{i}.status").exists()]
    print(f"{len(ids) - len(todo)} of {len(ids)} pages cached; fetching {len(todo)}, {delay:g} s apart "
          f"(about {len(todo) * (delay + 0.4) / 3600:.1f} h)", flush=True)
    last, failures, done = 0.0, 0, 0
    for gid in todo:
        for attempt in range(4):
            time.sleep(max(0.0, last + delay - time.monotonic()))
            last = time.monotonic()
            req = urllib.request.Request(GLOSS_URL.format(id=gid), headers={"User-Agent": USER_AGENT})
            try:
                with opener.open(req, timeout=60) as r:
                    body = r.read().decode("utf-8", errors="replace")
                tmp = PAGES / f"{gid}.html.part"
                tmp.write_text(body, encoding="utf-8")
                os.replace(tmp, PAGES / f"{gid}.html")
                failures = 0
                break
            except urllib.error.HTTPError as e:
                if e.code in (403, 429):  # asked to slow down or stop (dataingestplan.md): stop, to resume later
                    raise SystemExit(f"Signbank answered {e.code} at gloss {gid}; stopped. Run again later to resume.")
                if e.code < 500:  # 3xx (login: not public), 404: recorded, not retried
                    (PAGES / f"{gid}.status").write_text(f"{e.code} {e.headers.get('Location') or ''}\n")
                    failures = 0
                    break
                wait = 30 * (attempt + 1)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                wait = 30 * (attempt + 1)
                print(f"  {gid}: {e}", flush=True)
            failures += 1
            if failures >= 8:
                raise SystemExit(f"stopped after {failures} failures in a row at gloss {gid}; run again to resume")
            print(f"  {gid}: server error, waiting {wait} s", flush=True)
            time.sleep(wait)
        done += 1
        if done % 50 == 0:
            print(f"  {done}/{len(todo)} fetched (last {gid})", flush=True)
    print(f"done: {done} fetched", flush=True)


# ---------------------------------------------------------------- mapping


def slug(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^\w]+", "-", t).strip("-") or "sign"


def plain_gloss(gloss: str) -> str:
    """The ID gloss without its numbering, upper-cased: HUIS-B → HUIS, AAIEN:1 → AAIEN, 30-A → 30."""
    g = re.sub(r":\d+$", "", gloss.strip())
    g = re.sub(r"-[A-Z]$", "", g)
    return g.upper() or gloss.upper()


def outside_brackets(text: str) -> list[str]:
    """A sense's keywords: split at commas and semicolons, not inside brackets ("touch (e.g. a screen,
    button)" is one keyword, not "touch (e.g. a screen" and "button)")."""
    out, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        depth += (ch in "([") - (ch in ")]")
        if ch in ",;" and depth <= 0:
            out.append(text[start:i])
            start, depth = i + 1, 0
    out.append(text[start:])
    return out


def keywords(senses: dict | None) -> dict[str, list[str]]:
    """Signbank's numbered senses, {"1": "bestellen, bestelling", "2": …}, as their keyword lists by number,
    in order. The Dutch and English senses are numbered alike and either may lack one: KERMIS-A has
    Dutch 1 "kermis, draaien, draaimolen" and 2 "Auckland", and English only 2 "Auckland"."""
    out = {}
    for number, text in sorted((senses or {}).items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 999):
        words = [w.strip() for w in outside_brackets(text or "") if w.strip()]
        if words:
            out[number] = words
    return out


def _bare(english: str) -> str:
    e = re.sub(r"\s*\([^)]*\)", "", english.casefold()).strip()
    return e[3:] if e.startswith("to ") else e


def word_pairs(dutch: dict[str, list[str]], english: dict[str, list[str]], table: dict | None, at_most: int = 4) -> list[list]:
    """[[Dutch keyword, its English or None], …], one per distinct Dutch keyword, its English taken from
    the sense of the same number: the keyword glottosphere's Dutch table gives the word; else, where the
    sense lists as many English keywords as Dutch, the one in the same place unless another word took
    it; else the sense's first. The table comes first because the two lists are not always in step
    (JAMMER-A: helaas, shit, jammer, spijtig / too bad, unfortunate, shit, a shame). A Dutch sense with
    no English sense takes the table's first English for each word: KERMIS-A's kermis is "fair", not
    sense 2's "Auckland", which it had been given when the senses were paired by their place."""
    pairs, seen = [], set()
    for number, words in dutch.items():
        en = english.get(number, [])
        known = lambda w: {_bare(e) for e in (table or {}).get(w) or (table or {}).get(w.casefold()) or []}
        chosen = {w: next((e for e in en if _bare(e) in known(w)), None) for w in words}
        taken = {e for e in chosen.values() if e}
        for i, w in enumerate(words):
            if w.casefold() in seen or (len(w) == 1 and w.isalpha()):  # "o" (HOOFDPIJN's "o jee!") is no headword
                continue
            seen.add(w.casefold())
            e = chosen[w]
            if e is None and en:
                e = en[i] if len(en) == len(words) and en[i] not in taken else en[0]
            if e is None and not en:
                e = next(iter((table or {}).get(w) or (table or {}).get(w.casefold()) or []), None)
            if e and len(e.strip()) == 1 and e.strip().isalpha() and e.strip().lower() not in ("a", "i", "o"):  # a letter's
                e = None
            pairs.append([w, e])
            if len(pairs) == at_most:
                return pairs
    return pairs


class Tables:
    def __init__(self, mapping: dict):
        fold = lambda table: {k.casefold(): v for k, v in table.items() if k != "comment"}
        self.handed = fold(mapping["handedness"])
        self.shape = fold(mapping["handshape"])
        self.loc = fold(mapping["location"])
        self.path = fold(mapping["path"])
        self.dir = fold(mapping["direction"])
        self.ori = fold(mapping["orientationChange"])
        self.closing = fold(mapping["aperture"]["closing"])
        self.opening = fold(mapping["aperture"]["opening"])
        self.part = fold(mapping["orientation"]["part"])
        self.absolute = fold(mapping["orientation"]["absolute"])
        self.toward = fold(mapping["orientation"]["toward"])

    def handshape(self, name: str | None):
        """(library id, known): known is False for a name the table does not list."""
        if not name:
            return None, True
        key = name.strip().casefold()
        return self.shape.get(key), key in self.shape

    def location(self, name: str | None):
        if not name:
            return None, True
        key = name.strip().casefold()
        return self.loc.get(key), key in self.loc


def sequence(value: str | None) -> list[str]:
    return [p.strip() for p in re.split(r"\s*>\s*", value or "") if p.strip()]


OPPOSITE = {"out": "in", "in": "out", "up": "down", "down": "up", "ipsi": "contra", "contra": "ipsi"}


def is_direction(d: str | None) -> bool:
    parts = (d or "").split("+")
    return bool(d) and len(parts) <= 3 and len(set(parts)) == len(parts) and all(
        p in OPPOSITE and OPPOSITE[p] not in parts for p in parts)


def cos_between(a: str, b: str) -> float:
    """As ir.js cosBetween: each part a unit axis."""
    pa, pb = a.split("+"), b.split("+")
    dot = sum(1 if p in pb else -1 if OPPOSITE[p] in pb else 0 for p in pa)
    return dot / (len(pa) * len(pb)) ** 0.5


def directions(value: str | None, t: Tables) -> list[tuple[str | None, bool, bool]]:
    """movDir as (direction, back and forth, understood) per movement: "Forwards+Downwards > Upwards" →
    [("out+down", False, True), ("up", False, True)]; "Ipsilateral/contralateral" → [("ipsi", True, True)];
    "To and fro" → [(None, True, True)]."""
    out = []
    for step in sequence(value):
        ways = [w for w in re.split(r"\s*/\s*", step) if w]
        back = len(ways) > 1
        parts = [t.dir.get(p.strip().casefold()) for p in re.split(r"\s*\+\s*", ways[0])] if ways else [None]
        if parts == ["back and forth"]:
            out.append((None, True, True))
            continue
        d = "+".join(parts) if all(parts) else None
        out.append((d, back, is_direction(d)))
    return out


def movement(ph: dict, t: Tables, start: str, moves_to: list[str], shapes: list[str], lost: list[str]) -> list[dict]:
    """The dominant hand's movements from a page's phonology. `moves_to`: the library locations after
    the first (a location sequence); `shapes`: Signbank handshape names after the first."""
    moves: list[dict] = []
    if moves_to:
        moves += [{"type": "move", "to": loc} for loc in moves_to]
    else:
        shapes_seq = sequence(ph.get("movSh"))
        steps = directions(ph.get("movDir"), t)
        dirs = [d if ok else None for d, _, ok in steps]
        backs = [back for _, back, _ in steps]
        if not shapes_seq and dirs:
            shapes_seq = ["Straight"] * len(dirs)
        if len(shapes_seq) == 1 and len(dirs) > 1:
            shapes_seq = shapes_seq * len(dirs)
        for i, shape in enumerate(shapes_seq):
            kind = t.path.get(shape.casefold())
            j = i if i < len(dirs) else 0 if len(dirs) == 1 else None
            if not kind and j is not None and dirs[j]:
                kind = "linear"  # a zigzag or a traced shape, played straight the way it goes
                lost.append(f"movSh: {shape} (played straight)")
            elif not kind:
                lost.append(f"movSh: {shape}")
                continue
            m = {"type": kind}
            if kind in ("linear", "arc") and j is not None and dirs[j]:
                m["direction"] = dirs[j]
            if j is not None and backs[j]:
                m["reps"] = 2
            moves.append(m)
        if ph.get("movDir") and any(not ok for _, _, ok in steps):
            lost.append(f"movDir: {ph['movDir']}")
    contact = (ph.get("contType") or "").casefold()
    paths = [m for m in moves if m["type"] in ("linear", "arc")]
    if contact.startswith("final") and paths and "direction" in paths[0]:
        paths[0]["contact"] = "end"
    if not moves and contact and not contact.startswith("continuous") and start not in ("neutral-space",):
        moves.append({"type": "tap"})
        if contact.startswith("double"):
            moves[-1]["reps"] = 2
    if ph.get("repeat") and moves:
        moves[0]["reps"] = max(2, moves[0].get("reps", 1))
    # a turn of the forearm or a bend of the wrist; two joined with / go back and forth
    for step in re.split(r"\s*[>+,]\s*", ph.get("oriCh") or ""):
        ways = [w for w in re.split(r"\s*/\s*", step) if w]
        kinds = {t.ori.get(w.casefold()) for w in ways}
        if not ways:
            continue
        if None in kinds or len(kinds) != 1:
            lost.append(f"oriCh: {step}")
            continue
        reps = 2 if len(ways) > 1 or ph.get("repeat") else 1
        moves.append({"type": kinds.pop(), **({"reps": reps} if reps > 1 else {})})
    # a change of handshape: the sequence the handshape names, else its closed or open form
    targets = list(shapes)
    change = (ph.get("handCh") or "").casefold()
    if not targets and change:
        first = ph.get("_shape") or ""
        table = t.closing if change.startswith("clos") else t.opening if change.startswith("open") else None
        target = table.get(first.casefold()) if table is not None else None
        if target:
            targets = [target]
        else:
            lost.append(f"handCh: {ph['handCh']}")
    for name in targets:
        lib, _ = t.handshape(name)
        if lib is None:
            lost.append(f"handshape change to {name}")
            continue
        moves.append({"type": "change", "handshape": lib})
    return moves


def orientation(ph: dict, t: Tables, place: str, start: str, moves: list[dict]) -> tuple[str, str] | None:
    """Palm and fingers from relOriLoc (the part facing the location, or AO: the palm's own direction)
    and relOriMov (the part facing the way a single directed path goes), when they give both."""
    found: dict[str, str] = {}

    def facing(part: str, way: str | None) -> None:
        role = t.part.get(part.strip().casefold())
        if not way or not role:
            return
        if role in ("palm", "back"):
            found.setdefault("palm", way if role == "palm" else "+".join(OPPOSITE[p] for p in way.split("+")))
        else:
            found.setdefault("fingers", way if role == "tips" else "+".join(OPPOSITE[p] for p in way.split("+")))

    loc = ph.get("relOriLoc") or ""
    ao = re.match(r"AO:\s*palm-(\w+)", loc, re.I)
    if ao:
        if t.absolute.get(ao.group(1).casefold()):
            found["palm"] = t.absolute[ao.group(1).casefold()]
    elif loc and "/" not in loc:
        facing(loc, t.toward.get(place.casefold()) or t.toward.get(start))
    mov = ph.get("relOriMov") or ""
    paths = [m for m in moves if m["type"] in ("linear", "arc")]
    if mov and "/" not in mov and len(paths) == 1 and "direction" in paths[0] and "reps" not in paths[0]:
        facing(mov, paths[0]["direction"])
    palm, fingers = found.get("palm"), found.get("fingers")
    if is_direction(palm) and is_direction(fingers) and abs(cos_between(palm, fingers)) <= 0.5:
        return palm, fingers
    return None


def convert_gloss(gid: str, row: dict, page: dict | None, t: Tables, reach: dict | None, table: dict | None,
                  why: collections.Counter) -> dict | None:
    """One gloss as SignDesc, or None (and the reason counted in `why`)."""
    ph = dict(page["phonology"]) if page else {}
    for field, key in PACKAGE_FIELDS.items():  # the page is newer; the package fills what it lacks
        if not ph.get(field) and row.get(key):
            ph[field] = row[key]
    handed = t.handed.get((ph.get("handedness") or "").casefold())
    if not handed:
        why[f"handedness {ph.get('handedness')}"] += 1
        return None
    if handed == "2h-symmetric" and page and ph.get("altern"):
        handed = "2h-alternating"
    shapes = sequence(ph.get("domhndsh"))
    dom_shape, known = t.handshape(shapes[0] if shapes else None)
    if not dom_shape:
        why["handshape unmapped" if shapes else "no handshape"] += 1
        return None
    places = [p.split("/")[0].strip() for p in sequence(ph.get("locprim"))]
    if any("+" in p for p in places):
        why["location unmapped"] += 1
        return None
    libs = [t.location(p)[0] for p in places]
    if not libs or not all(libs):
        why["location unmapped" if places else "no location"] += 1
        return None
    if "weak-hand" in libs and handed != "2h-asymmetric":
        why[f"weak-hand location in a {handed} sign"] += 1
        return None
    weak = None
    if handed == "2h-asymmetric":
        weak, _ = t.handshape(sequence(ph.get("subhndsh"))[0] if ph.get("subhndsh") else None)
        if not weak:
            why["weak hand unmapped" if ph.get("subhndsh") else "no weak hand"] += 1
            return None
    dutch = keywords(row.get("Senses: Dutch"))
    english = keywords(row.get("Senses: English"))
    if not dutch:
        why["no Dutch senses"] += 1
        return None

    lost: list[str] = []
    turn = None
    moves_to = [loc for i, loc in enumerate(libs[1:]) if loc != libs[i]]
    if page:
        ph["_shape"] = shapes[0]
        moves = movement(ph, t, libs[0], moves_to, shapes[1:], lost)
        del ph["_shape"]
        turn = orientation(ph, t, places[0], libs[0], moves)
        for field in ("relOriMov", "relOriLoc", "relatArtic") if not turn else ("relatArtic",):
            if ph.get(field):
                lost.append(f"{field}: {ph[field]}")
        if ph.get("handCh") and not any(m["type"] == "change" for m in moves) and not any(x.startswith("handCh") for x in lost):
            lost.append(f"handCh: {ph['handCh']}")
    else:
        moves = [{"type": "move", "to": loc} for loc in moves_to]
        for name in shapes[1:]:
            lib, _ = t.handshape(name)
            if lib:
                moves.append({"type": "change", "handshape": lib})
            else:
                lost.append(f"handshape change to {name}")
    if handed == "2h-symmetric" and ph.get("subhndsh") and t.handshape(sequence(ph["subhndsh"])[0])[0] not in (None, dom_shape):
        lost.append(f"subhndsh: {ph['subhndsh']}")

    unplayed = page and not moves and any(x.startswith(("movSh", "movDir", "handCh", "oriCh", "handshape change"))
                                          for x in lost)
    gloss_id = row["Annotation ID Gloss: Dutch"]
    words = word_pairs(dutch, english, table)
    letter = plain_gloss(gloss_id)
    if len(letter) == 1 and letter.isalpha():  # a letter of the manual alphabet means the letter (fsw_signdesc.py)
        words = [[letter, letter.lower()]]
    spoken = []
    for w in (w for sense in dutch.values() for w in sense):
        if w not in spoken:
            spoken.append(w)
    # what the sign means: its first sense's English (Signbank's sense 1, or the table's for its words)
    meaning = next((e for _, e in words if e), None)
    # without English senses, Signbank's English ID gloss names the sign: GROOTOUDER-A is GRANDPARENT-B
    en_id = row.get("Annotation ID Gloss: English") or ""
    from_id = not meaning and en_id and en_id != gloss_id and re.search(r"[A-Za-z]{2}", en_id)
    if from_id:
        meaning = re.sub(r"[-_]+", " ", plain_gloss(en_id)).strip().lower()
    dom = {"handshape": dom_shape, "location": libs[0], "movement": moves}
    desc = {
        "schema": "marionet.signdesc/v0",
        "id": f"dse/signbank/check-{gid}",  # the real id once it is known to compile
        "language": "dse",
        "gloss": plain_gloss(gloss_id),
        "gloss_lang": "nld",
        "spoken": spoken,
        **({"meanings": [{"text": meaning}]} if meaning else {}),
        "words": words,
        "handed": handed,
        "dominant": dom,
        **({"nondominant": {"handshape": weak}} if weak else {}),
        "review": ({"status": "approved", "reviewer_kind": "converter", "date": TODAY,
                    "reviewer": "scripts/ingest_signbank.py: converted from Global Signbank's phonology; not checked by a signer"}
                   if page and not unplayed else
                   {"status": "draft", "reviewer_kind": "converter",
                    "note": "its movement cannot be played with the library (source.lost)" if page else
                            "the gloss's page (movement, orientation) has not been read: ingest_signbank.py fetch"}),
        "source": {
            "dataset": "signbank-ngt",
            "gloss_id": gid,
            "url": GLOSS_URL.format(id=gid),
            "id_gloss": gloss_id,
            **({"reach": lookup_reach(reach, meaning)} if meaning and reach is not None else {}),
            **({"meaning": "English ID gloss"} if from_id else {}),
            "phonology": {k: v for k, v in ph.items() if v},
            **({"lost": lost} if lost else {}),
        },
    }
    if turn:  # kept on the hand by convert() where src/fitted.js has this turn fitted
        desc["_turn"] = list(turn)
    return desc


def lookup_reach(reach: dict, meaning: str) -> int:
    return reach.get(meaning) or reach.get(meaning.lower()) or 0


def node_check(signs: list[dict]) -> list[list]:
    """For each sign, [why it does not compile or None, whether its derived turn (_turn) is fitted]. A
    fitted turn goes on the dominant hand before the sign is checked (isCompilable, validateSignDesc,
    compileSignDesc)."""
    script = """
import { compileSignDesc } from "./src/compile.js";
import { isCompilable, validateSignDesc } from "./src/ir.js";
import { isFitted, turnKey } from "./src/library.js";
import { readFileSync } from "node:fs";
const signs = JSON.parse(readFileSync(0, "utf8"));
const out = signs.map((d) => {
  let fitted = false;
  if (d._turn) {
    const [palm, fingers] = d._turn;
    const two = d.handed === "2h-symmetric" || d.handed === "2h-alternating";
    fitted = isFitted(turnKey(d.dominant.location, { palm, fingers }, two));
    if (fitted) Object.assign(d.dominant, { palm, fingers });
    delete d._turn;
  }
  if (!isCompilable(d)) return ["not compilable", fitted];
  const errors = validateSignDesc(d);
  if (errors.length) return [errors.join("; "), fitted];
  try { compileSignDesc(d); return [null, fitted]; } catch (e) { return [String(e.message || e), fitted]; }
});
process.stdout.write(JSON.stringify(out));
"""
    r = subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps(signs), cwd=ROOT,
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def convert(with_named: bool, out: Path) -> None:
    rows = json.loads(PACKAGE.read_text())
    mapping = json.loads(MAP_PATH.read_text())
    t = Tables(mapping)
    reach = json.loads(REACH.read_text()) if REACH.exists() else None
    table = json.loads(DUTCH.read_text()) if DUTCH.exists() else None
    why: collections.Counter = collections.Counter()
    unknown: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    coverage = collections.Counter()
    candidates = []
    pages_read = mismatched = 0
    for gid in sorted(rows, key=int):
        row = rows[gid]
        if row.get("Named Entity") and not with_named:
            why["named entity"] += 1
            continue
        page = page_of(gid)
        if page:
            pages_read += 1
            if page["gloss"] and page["gloss"] != row["Annotation ID Gloss: Dutch"]:
                mismatched += 1
        # what the tables do not list at all (as opposed to listing as unmapped)
        for name in sequence(row.get("Strong Hand")) + sequence(row.get("Weak Hand")):
            if not t.handshape(name)[1]:
                unknown["handshape"][name] += 1
        for name in sequence(row.get("Location")):
            if not t.location(name.split("/")[0])[1]:
                unknown["location"][name] += 1
        coverage["glosses"] += 1
        coverage["handedness"] += bool(t.handed.get((row.get("Handedness") or "").casefold()))
        s = sequence(row.get("Strong Hand"))
        coverage["strong hand"] += bool(s and t.handshape(s[0])[0])
        locs = [p.split("/")[0] for p in sequence(row.get("Location"))]
        coverage["location"] += bool(locs and all(t.location(p)[0] for p in locs))
        if row.get("Handedness") == "2a":
            coverage["2a"] += 1
            w = sequence(row.get("Weak Hand"))
            coverage["2a weak hand"] += bool(w and t.handshape(w[0])[0])
        desc = convert_gloss(gid, row, page, t, reach, table, why)
        if desc:
            candidates.append(desc)
    verdicts = node_check(candidates)
    signs, seen = [], set()
    turns = collections.Counter()
    for desc, (verdict, fitted) in zip(candidates, verdicts):
        turn = desc.pop("_turn", None)
        if turn:
            turns["fitted" if fitted else "not fitted"] += 1
            if fitted:
                dom = desc["dominant"]
                desc["dominant"] = {"handshape": dom["handshape"], "palm": turn[0], "fingers": turn[1],
                                    "location": dom["location"], "movement": dom["movement"]}
                desc["source"]["lost"] = [x for x in desc["source"].get("lost", [])
                                          if not x.startswith(("relOriMov", "relOriLoc"))] or None
                if desc["source"]["lost"] is None:
                    del desc["source"]["lost"]
            else:
                desc["source"]["orientation"] = {"palm": turn[0], "fingers": turn[1]}
        if verdict:
            why[f"does not compile: {verdict[:60]}"] += 1
            continue
        base = f"dse/signbank/{slug(desc['source']['id_gloss'])}"
        sid, n = base, 2
        while sid in seen:
            sid, n = f"{base}-{n}", n + 1
        seen.add(sid)
        desc["id"] = sid
        signs.append(desc)
    pack = {
        "dataset": "signbank-ngt",
        "source": "https://signbank.cls.ru.nl/datasets/NGT",
        "license": "CC BY 4.0 (Global Signbank, Radboud University & University of Amsterdam)",
        "note": ("Converted from Global Signbank's NGT phonology (package and gloss pages) by scripts/ingest_signbank.py, "
                 "with the tables of data/sources/signbank_ngt_map.json; not checked by a signer. Signs whose gloss page "
                 "was not read have no movement and are drafts. Crasborn et al. (2020), Klomp et al. (2025): NGT dataset in Global Signbank."),
        "n": len(signs),
        "signs": signs,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pack, ensure_ascii=False, separators=(",", ":")) + "\n")
    approved = [s for s in signs if s["review"]["status"] == "approved"]
    shown = out.relative_to(ROOT) if out.is_relative_to(ROOT) else out
    print(f"wrote {shown}: {len(signs)} signs ({len(approved)} approved, "
          f"{sum('meanings' in s for s in signs)} with English); {pages_read} pages read"
          + (f", {mismatched} whose ID gloss differs from the package's" if mismatched else ""))
    g = coverage["glosses"]
    print("mapped, of {} glosses: ".format(g) + ", ".join(
        f"{k} {100 * coverage[k] / g:.1f}%" for k in ("handedness", "strong hand", "location"))
        + f", weak hand of 2a {100 * coverage['2a weak hand'] / max(1, coverage['2a']):.1f}%")
    print("left out: " + ", ".join(f"{k} {n}" for k, n in why.most_common()))
    if turns:
        print(f"palm and fingers derived for {sum(turns.values())}: {turns['fitted']} fitted and kept on the hand, "
              f"{turns['not fitted']} kept in source.orientation")
    for kind, names in unknown.items():
        print(f"not in the tables ({kind}): " + ", ".join(f"{k} {n}" for k, n in names.most_common()))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["fetch", "convert"])
    ap.add_argument("--ids", help="fetch: comma-separated gloss ids (default: the glosses the package's phonology can make a sign of)")
    ap.add_argument("--all", action="store_true", help="fetch: every gloss of the package")
    ap.add_argument("--limit", type=int, help="fetch: at most this many pages not cached yet")
    ap.add_argument("--delay", type=float, default=1.5, help="fetch: seconds between requests (at least 1)")
    ap.add_argument("--with-named", action="store_true", help="convert: keep named entities (places, countries, brands, people)")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    if not PACKAGE.exists():
        raise SystemExit(f"missing {PACKAGE}; see the docstring")
    if a.command == "fetch":
        rows = json.loads(PACKAGE.read_text())
        if a.ids:
            ids = a.ids.split(",")
        elif a.all:
            ids = sorted(rows, key=int)
        else:  # a page adds movement and orientation to a sign, and cannot make one of a gloss without
            t, why = Tables(json.loads(MAP_PATH.read_text())), collections.Counter()
            ids = [gid for gid in sorted(rows, key=int) if (a.with_named or not rows[gid].get("Named Entity"))
                   and convert_gloss(gid, rows[gid], None, t, None, None, why)]
        if a.limit is not None:
            cached = lambda i: (PAGES / f"{i}.html").exists() or (PAGES / f"{i}.status").exists()
            ids = [i for i in ids if cached(i)] + [i for i in ids if not cached(i)][: a.limit]
        fetch(ids, a.delay)
    else:
        convert(a.with_named, a.out if a.out.is_absolute() else ROOT / a.out)


if __name__ == "__main__":
    sys.exit(main())
