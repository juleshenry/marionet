# Data ingest plan

Treat the five catalogs as **indexes and dump endpoints**, not as sites to HTML-mirror. For Marionet (phonology → `SignDesc` → VRM clips), the useful material is structured lexical/phonological records plus, later, a small set of isolated-sign videos. SpreadTheSign stays off the ingest list.

The Hub catalog being CC BY 4.0 does **not** license WLASL, Signbank videos, or Wikisigns clips. Verify the original page every time. The Hub’s own `LICENSE_ATTRIBUTION.md` is wrong in several places (WLASL is C-UDA, not CC BY; ASL Citizen is not CC BY; ASL-LEX website is NC).

## Do this first (blocks E2 video supervision)

**1. Request ASL-LEX reference-video permission.** The OSF CSVs are public. The citation-form videos are not. [asl-lex.org/download](https://asl-lex.org/download.html): the database/visualization (excluding videos) is CC BY-NC 4.0 on the website; the **sign reference videos are © ASL-LEX.org**, “provided solely for personal searches,” and “may not be saved, displayed, or otherwise used for any other purpose without explicit permission.” Caselli et al. 2017 (ASL-LEX 1.0) said downloads are “only available … with the authors’ permission.” OSF `osf.io/zpha4` has an “ASL examples” folder of paper clips — that is not the 2,723-sign set.

Write the authors before renting a GPU. If permission stalls, E2 has no aligned video: D falls back to synthetic-from-lexicon poses, and the paper must say so (`paper/REGIME.md`). Do not scrape the visualization, and do not treat the website BY-NC label as a video license.

The clips, if granted, are **one signer, fixed background**. They will not give a signer-held-out split. Plan multi-signer L2 (INCLUDE / AUTSL / Wikisigns, under their own licenses) for generalization.

**2. Check HaMeR / DWPose / MANO terms before publishing derived poses.** HaMeR code is MIT; it requires `MANO_RIGHT.pkl`, and MANO is **non-commercial scientific research only** (no distribution of the model, no commercial derivatives). Do not assume research weights permit redistributing extracted 21-joint pose JSON. Get a written reading: poses-without-mesh local-only vs publishable. Until that is yes, keep `marionet.pose/v0` dumps out of any public artifact; `SignDesc` and compiled VRM clips are the releasable layer.

**3. Tooling licenses that fail the gate (do not import).** These look like pose extractors and then fail redistribution:

| Skip | Why |
|---|---|
| **WiLoR** | Models CC-BY-NC-ND; depends on Ultralytics (**AGPL**). Faster than HaMeR is not worth the gate. |
| **OpenPose** | Non-commercial. Do not pull it in via `controlnet-aux` OpenPose configs. DWPose/rtmlib wholebody is the workhorse. |
| **Ultralytics YOLO** | AGPL. Two-person detection uses DWPose/rtmlib instance count (`pick_instance`), not YOLO+ByteTrack. |
| **`dtw-python`** | GPLv3. E1/E3 DTW uses `tslearn` / `dtaidistance` (BSD) or `pose-evaluation` when we get there. |

These two checks are order-0 in the paper regime. Corpus-scale pose extract waits on them and on the D-pilot.

Keep disk small: metadata, spreadsheets, and XML dumps only until a later step explicitly asks for motion or video. No 3D-LEX FBX/GLB packs, no WLASL mp4 cache, no Wikisigns crawl, no site mirrors.

Corpus QA (later, not the runtime): **FiftyOne** for visual inspection of extract failures (blur / occlusion / two people); **Label Studio** for nucleus windows and gloss/occlusion tags. Do not grow `index.html` into a labeling tool. External tools produce measurements and tags; Marionet still owns `SignDesc`.

## License gate (only ingest through this)

| Tier | You may | Sources |
|---|---|---|
| **A — CC BY / BY-SA dumps** | Download, derive `SignDesc`, retarget, redistribute derived artifacts with attribution (SA if the source is SA) | 3D-LEX v1.0 (LLF zips now; GLB/FBX deferred: mocap is large), Global Signbank **NGT public**, Wikisigns (LSM, Malagasy, West Bengal: BY-SA 4.0) **glosses only** (video is YouTube embeds = D), SignPuddle **SPML/FSW notation**, **ASL-LEX 2.0 CSVs** (CC BY 4.0 as the OSF deposit states; asl-lex.org says BY-NC; decided 2026-10-24, #33), BdSL47 (fingerspelling only), and the 2026-10 survey rows in `allowlist.jsonl` (ISL-LEX, NationalCSL-DP, IsharaKotha, StudioGalt CC0 mocap, …; full list in `candidates.jsonl`). Wikisign LSC (BY-SA 2.0 ES) is a dead site. |
| **B — NC / C-UDA / research** | Local research, pose extraction, **no commercial, no video redistrib** | WLASL (C-UDA; annotations only are theirs), How2Sign (BY-NC), OpenASL (BY-NC), ASL Signbank (BY-NC-SA, max 5–10% of the work) |
| **C — register / contract** | After they say yes | **ASL-LEX reference videos**, DGS Corpus, BSL Corpus / SignBank (open-access data is CC BY-SA 4.0, but the download agreement requires sharing annotations back), ASLLVD, BOBSL, most Signbank forks |
| **D — skip** | — | SpreadTheSign, YouTube-SL-25 videos (IDs are BY, footage is YouTube ToS), Internet Archive captures used as a licence, **WiLoR**, **OpenPose** (incl. controlnet-aux OpenPose), **Ultralytics YOLO**, anything with no stated license |

Marionet’s README already says training data is public isolated corpora and pose is not redistributed video. That maps onto **A for the lexicon IR, B only if we stay non-commercial**.

## Disk budget

Target: keep the repo and working tree in the **low tens of megabytes**, not gigabytes.

| Allowed now | Typical size | Notes |
|---|---|---|
| License allowlist + citations | < 50 KB | Metadata only |
| ASL-LEX 2.0 OSF CSV/xlsx | ~1–5 MB | Phonology spreadsheet; no clips |
| SignPuddle ASL SPML (`sgn4.spml`) | ~4 MB | Official XML dump (`Content-Length: 3985275`) |
| Derived `SignDesc` JSON | ~1–3 MB | Compact; this is what the compiler reads |
| **Do not fetch** | | |
| 3D-LEX FBX/GLB animation packs | hundreds of MB–GB | CC BY 4.0, but too heavy; fetch one sign later if needed |
| WLASL videos | ~5 GB+ with dead links | C-UDA; keep out of the tree |
| How2Sign / BOBSL / DGS media | tens–hundreds of GB | Continuous signing; not isolated `SignDesc` |
| Wikisigns / Signbank HTML+mp4 crawls | unbounded | No dump, so no crawl until a language has no spreadsheet |

Hard rules:

- Cap any single download at **20 MB** unless a later task raises it (the raise is tracked in #32).
- Prefer official dumps (`Content-Length` via `HEAD`) over recursive wget.
- Gitignore raw caches. Commit allowlist, converters, and derived JSON — not mp4/fbx/glb.
- Do not clone the Hub or Compendium as data; copy the few fields we need.

## What each source is for

**Sign Language Dataset Hub** (`rudra496/SignLanguage-Dataset-Hub`)  
Finder, not a corpus. The repo is CC BY 4.0; each listed dataset is not. Parse `DATASETS.md` and `docs/LICENSE_ATTRIBUTION.md` into a local allowlist, then **re-verify every license on the original page** before download. Do not treat Hub labels as ground truth.

**Sign Language Dataset Compendium** (Hamburg; catalog text CC BY 4.0)  
Best structured metadata: language, size, licence, access route. Ingest catalog rows (HTML or the CC BY PDF). Use it to fill gaps the Hub misses (Signbanks, SignWikis, national dictionaries). Following a Compendium URL is not a licence to take that dataset.

**Global Signbank** (`https://signbank.cls.ru.nl/`)  
Lexical database, not a public video dictionary. NGT public subset is **CC BY 4.0** (6,862 public of 7,469 glosses; example sentences are BY-NC-SA, so leave their media out). Register, request the NGT dataset, use **CSV / ECV export**. Do not scrape the HTML viewer. Other hosted languages are private until a dataset manager grants access.

**Wikisigns** (`http://www.wikisigns.org/`)  
Community video dictionaries, **CC BY-SA 4.0** on the ones Compendium lists (Mexican SL ~2.2k, Malagasy ~1.3k, West Bengal). The licence covers glosses and metadata only: the sign videos are YouTube embeds (Tier D), and there is no bulk export. Take gloss lists; ask ULPGC for source MP4s (#31). Phonology notes we write are ours. Deferred until a language has no Signbank/OSF dump.

**SignPuddle Online** (`https://www.signbank.org/signpuddle`)  
Do **not** scrape. Every puddle has an official dump:

```
https://www.signbank.org/signpuddle2.0/data/spml/sgn{ID}.spml
```

ASL dictionary is `sgn4.spml` (~4 MB XML). Steve Slevinski has told researchers to use those files. Notation (FSW/SWU) is the product; SignWriting symbols are CC BY-SA 3.0. Attached videos, if any, are contributor-specific — ingest notation first, media only with a per-entry licence.

## Ingest phases

### Phase 0 — allowlist

Build `data/sources/allowlist.jsonl` with one row per dataset:

```
id, language_iso, modality, license, spdx, commercial_ok, video_redistrib_ok,
access, canonical_url, citation, notes, disk
```

Populate from Hub + Compendium. Drop anything that is not A or B. Drop SpreadTheSign explicitly. Mark 3D-LEX and WLASL as `disk=deferred`.

### Phase 1 — dumps, not crawlers

Do these in order. All are official download paths.

| Priority | Dataset | How | What Marionet gets | Disk |
|---|---|---|---|---|
| 1 | **ASL-LEX 2.0 CSVs** | OSF: https://osf.io/zpha4/ (files on OSF, CC BY 4.0, decided 2026-10-24, #33; website database says BY-NC; **videos are ©, permission required** — see “Do this first”) | 2,723 EntryIDs / 2,663 LemmaIDs: onset-coded features (selected fingers, flexion, spread, thumb, Battison type, path movement, major/minor/second-minor location). `SignDesc` **feature** seed for ASL. Named `Handshape.2.0` is secondary. | fetch (CSVs done) |
| 1b | **ASL-LEX 2.0 videos** | Authors’ permission only. Do not scrape asl-lex.org. | Onset-aligned isolated clips for E2. One signer, fixed background. Without this, E2 is synthetic. | **blocked on email** |
| 2 | **SignPuddle ASL** | `sgn4.spml` | Gloss + FSW as a phonological/notation prior, not as video | fetch |
| 3 | **Global Signbank NGT** | The dataset's package (no login) and the public gloss pages, read once at 1 req/s (the user's decision, 2026-11-29: movement is on no export we can get) | Gloss, translations, phonetic fields; no videos | `scripts/ingest_signbank.py` |
| 4 | **3D-LEX v1.0** | OSF: https://osf.io/cv276/ (CC BY 4.0). FBX + GLB | 1,000 ASL + 1,000 NGT mocap signs; closest VRM-ready clips | **deferred** |
| 5 | **Wikisigns** | Polite crawl of `/list/{lang}/{dict}` only if no dump exists | Isolated citation-form videos for languages with no Signbank | **deferred** |

**WLASL** (tier B): clone is small; the videos are not. Use `WLASL_v0.3.json` annotations only. Do not run their YouTube downloader. Dead links are normal; do not scrape random ASL sites to fill holes.

Skip How2Sign / OpenASL / BOBSL / DGS until continuous signing is in scope. They do not help isolated `SignDesc`.

### Phase 2 — map into Marionet IR

```
ASL-LEX row          → SignDesc **features** (selected fingers, flexion, spread, thumb,
                       major/minor location, path movement, Battison type);
                       named handshape only via v0_library_map or unmapped
SignPuddle FSW       → optional notation features / coverage check
3D-LEX FBX/GLB       → MarionetClip (gold motion)     [deferred]
Wikisigns / WLASL    → MediaPipe pose → clip residual [deferred; WLASL research-only]
Global Signbank NGT  → same pipeline for NGT once ASL lexicon compiles
```

Join keys: ASL-LEX **EntryID** (phonological variant; E2 unit) ↔ **LemmaID** (lexicon/retrieval unit) ↔ ASL Signbank ID-gloss ↔ 3D-LEX alignment (they already aligned to existing benchmarks) ↔ WLASL gloss (lossy; many-to-many). Do not collapse EntryIDs when evaluating the decoder.

Compiler constraint: the v0 expertise library only solves fingerspelling handshapes and a few locations (`rest`, `fs-station`, `neutral-space`). ASL-LEX rows that map onto those primitives can compile today; the rest stay in the lexicon as `SignDesc` with `source` phonology attached until the location/handshape catalogs grow.

### Phase 3 — HTML only when there is no dump

- **Wikisigns** list pages (BY-SA, small).
- **SignWiki** instances (Iceland, Finland, Namibia, Tanzania, Georgia): MediaWiki API, not wget. Check each wiki’s licence footer first.
- Never: SpreadTheSign, Signbank HTML viewers, search boxes, infinite scroll. One exception, the user's decision of 2026-11-29: Global Signbank's public NGT gloss pages (CC BY 4.0), read once, one at a time, 1 s apart, for the movement no export without an account gives (`scripts/ingest_signbank.py fetch`, which stops on 403 or 429).

If a crawl is ever justified: 1 req/s, identifiable user-agent, honor robots.txt, stop on 429, store `source_url` + `license` + `retrieved_at` on every object. Cap total media at 20 MB until the budget is raised.

## What not to do

- Do not wget a whole dictionary site because the Hub listed it.
- Do not copy Hub’s CC BY label onto WLASL or ASL Citizen.
- Do not put WLASL / How2Sign mp4s in a public repo or CDN.
- Do not treat Internet Archive captures as a licence.
- Do not mix BY-SA Wikisigns video into a CC BY lexicon dump without keeping SA on those files.
- Do not pull 3D-LEX animation zips “just in case.”
- No SpreadTheSign scraper belongs in this repo.

## First month (disk-safe)

1. Check in `data/sources/allowlist.jsonl` + citations (catalog metadata only).
2. Import ASL-LEX OSF spreadsheet → `data/signs/ase/asllex_signdesc.json` (features only, no video).
3. Pull SignPuddle ASL SPML for gloss coverage, not motion. Keep the XML under `data/raw/` (gitignored) or parse-and-discard if it is only needed once.
4. Map ASL-LEX handshape/location codes onto the v0 library where they already exist; leave unmapped codes as data, not as fake solver IDs.
5. Leave Wikisigns, Signbank NGT video, 3D-LEX mocap, and WLASL clips for a later pass after the ASL compiler is real.

That yields a licensed isolated lexicon with phonology, which is what Marionet needs next. Video and mocap are last resorts, and only from dumps that already fit the license gate and the disk cap.

## Citations to keep with the data

- Sehyr, Caselli, Cohen-Goldberg, Emmorey. ASL-LEX 2.0. OSF `osf.io/zpha4`. Spreadsheet files: CC BY 4.0 on OSF, which Marionet follows (2026-10-24, #33). Website visualization: CC BY-NC 4.0. **Reference videos: © ASL-LEX.org; permission required** (https://asl-lex.org/download.html).
- Caselli, Sehyr, Cohen-Goldberg, Emmorey. ASL-LEX 1.0. *Behavior Research Methods* 2017. Inter-coder κ (use as E2 ceiling): movement 0.65, flexion 0.75, minor location 0.71, major location 0.83, selected fingers 0.90, sign type 0.82. Videos: authors’ permission.
- Pavlakos et al. HaMeR. Code: MIT. Requires MANO (`MANO_RIGHT.pkl`).
- MANO (Max Planck / MTC). Non-commercial scientific research; no redistribution of the model. Check before publishing derived poses.
- Slevinski / Sutton. SignPuddle Online SPML dumps. SignWriting: CC BY-SA 3.0. Use official `sgn{ID}.spml` URLs.
- Kopf, Schulder, Hanke. Sign Language Dataset Compendium. Catalog: CC BY 4.0. https://doi.org/10.25592/dgs.sldc
- Rudra Sarker. SignLanguage-Dataset-Hub. Catalog: CC BY 4.0. Underlying datasets: their own licenses.
- Crasborn et al. NGT dataset in Global Signbank. Public subset: CC BY 4.0.
- Ranum, Otterspeer, Andersen, Belleman, Roelofsen. 3D-LEX v1.0. CC BY 4.0. Deferred for size.
- Li et al. WLASL. C-UDA; academic/computational; no commercial; videos are third-party YouTube.
