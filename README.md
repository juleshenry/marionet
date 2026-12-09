# Marionet

Marionet turns sign language signs into small animation files that play on any [VRM](https://vrm.dev/en/) avatar in the browser.

You describe a sign the way a linguist would: handshape, where the hand is, which way the palm faces and how it moves, plus head, body and face if they matter. A compiler turns that description into bone rotations, and a three.js player performs it on whichever VRM is loaded, including one you drop in yourself.

![ASL ILY](docs/demo-ily.gif)

![LENSEGUA GATO](docs/demo-gato.gif)

## What's here

- **28 finished signs**, baked to `clips/` and checked by eye on the sample avatar:
  - ASL fingerspelling A–Z, including the movement of J and Z.
  - ASL **ILY**. It's one sign. "I love you" is its English translation, not three signs and not three letters.
  - LENSEGUA **GATO** ("cat"). This is a sketch (F-hand, whisker stroke at the cheek), not an entry from a licensed LENSEGUA dictionary.
- **2,470 ASL-LEX entries that compile** but haven't been reviewed. They use a small set of generic movements, so many look alike.
- **A browser player** to search signs, play them and swap avatars.

## How it works

```
SignDesc (data/signs/*.json)        what the sign is: handshape, location, palm, movement, head/body/face
   │
   │  src/compile.js + src/library.js
   ▼
MarionetClip (clips/*.json)         keyframed rotations per VRM bone, plus face expression weights
   │
   │  src/vrm.js
   ▼
any VRM avatar in the browser
```

- **SignDesc** describes one sign: one entry per lemma. Schema: `schemas/signdesc.v0.schema.json`.
- **The library** (`src/library.js`) is the vocabulary: each named handshape, location, palm orientation and movement as bone rotations. The numbers are fitted on the sample avatar against targets on the body, then checked by eye:
  - each location puts the index fingertip on its point (forehead, eye, nose, cheek, mouth, chin, neck, temple, ear, shoulder) or holds the hand a set distance in front of the body (chest, belly, neutral space);
  - two-handed signs give each hand its own side, and the non-dominant hand waits in front of the body for the dominant hand to act on it;
  - each named palm orientation is fitted per location;
  - `linear`, `arc` and `circle` move the hand along real paths;
  - fingerspelling has its own station, thumbs and paths for J and Z.

  A sign with no orientation (ASL-LEX gives none) uses the location's natural hand.
- **MarionetClip** is the output: per-bone keyframes as rotations relative to an arms-down rest pose. It doesn't depend on any particular avatar. Schema: `schemas/clip.v0.schema.json`.
- **The player** loads a VRM, puts it in the rest pose and applies the clip on top. Clips are fitted on the sample avatar, so the player retargets each one to the avatar it's playing on:
  - **Arms** (`src/body.js`): the first time a sign plays, the player measures about 20 points on this avatar's face and body, the same points the location fits aimed at. For each keyframe it finds the hand point nearest the body on the sample (a fingertip on the chin, the palm in front of the chest) and carries it to the same place on this body, scaled to this face or torso. It then bends this arm to put the hand there, facing the same way, and lifts the hand off the skin wherever another point would sink in. The skin is searched only near a point, so a point deeper than that went unseen: an open hand's thumb 1.6 cm into a fuller chest (Argentine LEY), fingers 5 cm in (Brazilian CORAÇÃO). So every joint and tip of the thumb and fingers, as the arm holds the hand, is also tested against the body as a solid (below), and the hand brought out of it the nearest way, by up to 5 cm.
    The whole arm is kept out of the body too. The trunk, neck and head are measured as level 1 cm slices, each the outline of the skin around it, which clothes folded back on themselves do not fool. The arm's middle line keeps clear of that outline by the room an arm needs: none at the body's side, where an arm at rest hangs against it, 2.5 cm in front and behind. Where an arm goes in, at a keyframe or between two, the elbow turns out about the line from shoulder to wrist (never up past the shoulder). Where that is not enough, the hand comes off the body by what is left. The rise from rest to the sign's first pose, and the loop's way back, are followed as the player plays them and cleared the same way, and written into the clip as keyframes (`back` for the way back). The hand comes off the body in up to six rounds, each from where the arm is deepest: three left a hand held up before a fuller chest with the upper arm in it.
    An avatar fuller than the sample hangs its arms further out: at rest, each upper arm is turned out from the sample's rest, the least that keeps it clear of the body's side (`restOpening()`, up to 20°; none on a body like the sample's, a few degrees on the women signers, whose arms had hung 0.9 cm into their sides). A clip's keys are on top of the avatar's own rest, so a heavier signer signs with the elbows out by as much, as a heavier person does, and the hands are put back where the sign has them.
    It costs about 20 ms a sign on an M1 (the worst about 300 ms), once per sign and signer. Most of that is finding the skin nearest a point of the arm: the skin is kept in 1.5 cm cells per torso bone, a flat table over each bone's box, and a triangle whose bounding sphere is already further than the nearest found is passed without measuring. Until 2026-12-04 the cells were looked up by string key and every triangle measured: about 0.5 s a sign, 11 s at worst, with exactly the same answers.
    The two arms are kept out of each other: where they meet (a hand laid on the other forearm, two elbows brought to the middle), one elbow turns out, the same arm and way from one frame to the next, or the hand that went in moves off the other arm. Every arm track is then written as the euler nearest the key before, so the player never turns an arm the long way round between two keys.
  - **Thumbs** (`src/hands.js`): rigs build the thumb, and space the knuckles, differently. The clip's thumb joints are found among the sample's fingers, curled as the clip curls them, and placed at the same spots among this avatar's fingers, so a thumb on the index's middle joint stays on it.

  An avatar built like the sample gets the clip exactly as baked. Everything that plays a clip goes through the retargeting: the player, the dictionary videos and the embed (below).

  `scripts/check_arms.mjs` plays every sign of `dist/signs` on its signer as the player does, loop and all, and measures at each frame how far each part of each arm is into the body or the other arm, and whether an elbow flicks round or is held up like a wing; `--summary` counts the signs past each threshold. On a sample of 1,600 signs, an arm went 1 cm or more into the body or the other arm in 46% of them before these changes, and in 12.7% after (2.7% by 3 cm or more). Over all 112,713 signs drawn, 12.0%: most of them an upper arm 1 to 3 cm into the chest. `fingers` measures the thumb and fingers the same way, each joint past the knuckle and the tip: on the same sample (2026-12-04), a thumb or finger 1 cm or more into the body in 14.1% of the signs before the solid was tested for them (7.9% by 3 cm), 4.6% after (1.6%), with seven of the signers built fuller or heavy; the arms, 10.7% before and 9.1% after. `--as {signer}` plays every sign of the sample on that signer, to check a signer before it draws anything.

  `scripts/check_contact.mjs` (`npm run check:contact`) asks the question those leave out: does the hand get where its description puts it? It plays each sign of `dist/signs` on its signer as the player does, and for every place the description gives a hand on the face, head, neck, shoulder, chest, the other arm or elbow, or the other hand, takes the nearest that hand comes to it in any frame: its `site` (index, thumb, fingertips, palm, back, pinky-side; the hand's nearest part where none is named) to the point the location was fitted at on this signer (`src/body.js`'s anchors, off the skin as `fit_arm.mjs` held it, two hands aside, the hold's offset), or to the other arm's surface, or to the other hand's bones as it is shaped. It also reports `touch`, the nearest any part of the hand comes to the body's skin or the other arm or hand. Over 3 cm is flagged. `--self-test` plays four clips frozen as they were published: COCA-COLA (the L hand stops 14 cm from the other upper arm) and STOP (the edge of the hand on the other forearm, not its palm) are flagged, DON'T-KNOW and CAN'T pass. Of the 408 ASL-LEX signs drawn on 2026-12-06, 292 have such a place; 29 of those that ASL-LEX codes as touching never come within 3 cm of it, 23 of them a hand on the other hand. On a sample of 1,600 signs, no part of the hand comes within 3 cm in 6.4%. The site's distance means most where the description names a site: a converted sign names none and no contact, so a hand near the head may be meant to be near, and one on the temple is 6 cm from the head's fitted point and right.

  `scripts/check_reach.mjs` measures it on the sixteen signers in `avatars/out/`. Played as baked, fingertips sank up to 0.8 cm into their faces, and hands stopped up to 7 cm short of the ear, chest and belly. Retargeted, face and shoulder contacts land within about 0.6 cm of where they do on the sample, and the neck and ear within 1 cm. On the men, chest and belly contacts sit 1.1–1.4 cm further out, scaled to their bigger torsos. No contact ends up under the skin.

- **Joints** (`src/anatomy.js`): whether an arm is posed as a person's can be. It is measured from directions, so the same test holds on any VRM and on any source of a pose:
  - the wrist against the forearm: flexion toward the palm, extension, deviation toward the thumb or the little finger, inside an ellipse through the four limits;
  - the forearm's turn from the thumb up, where the elbow is bent enough to tell it from the shoulder's;
  - the elbow, how far it closes.

  The ranges are the American Academy of Orthopaedic Surgeons' normal active ones: wrist flexion 80°, extension 70°, radial 20°, ulnar 30°; pronation and supination 80°; elbow 150°. `scripts/fit_arm.mjs` holds every fit to them, ten degrees past being free (a supple signer), so that a palm and fingers the arm cannot reach at a place give way before the wrist does. Until 2026-12-04 the fits limited only what they added to the hand, and Libras COCAÍNA, palm up and fingers ipsi at the chest, was fitted with the hand laid back along its own forearm, 145° past the wrist's range. `fit_arm.mjs jobs --refit --keep-range 30` refits the rows more than 30° past, and what starts from them. The base tables were fitted the same way: the shoulder's own hand had been 89° past, the belly's two-handed 69°, the neck's and eye's about 40°; every location's own hand is now within 17°.

  `npm run check:joints` (`scripts/check_joints.mjs`) plays every baked clip on the normalized skeleton, without an avatar or a browser (half a minute for all of them), and counts the signs whose joints go 15° and 45° past their ranges. It unwraps the arms' keys as the player's retargeting does (each key the euler nearest the one before; `--as-baked` measures them as written): a hand keyed at [-1.68, 2.99, -1.9] rises from rest through half a turn that [1.46, 0.15, 1.24], the same hand, does not. `--ids … --frames` prints each frame's angles; `--self-test` (in `npm run check`) checks the measure on arms whose angles are known; `--gate FILE` fails if more signs go 15° past than in that run.

  Refitted 2026-12-04 (turns, sites, paths, one- and two-handed), over the 117,879 signs converted from dictionaries: 60.1% had a joint 15° or more past its range, 32.7% 45°, and 3,796 were folded, 90° or more; after, 33.1%, 1.3% and 13. The 13 are a change of orientation after a path, added onto where the path ended, which no row was fitted for. The signs measured from video had been left as they were: `scripts/solve_video.py` gives each frame the hand it sees, with no limit on the wrist, and of 10,829 such signs 77.9% had a joint 15° or more past its range, 46.8% 45° and 2,631 were folded 90° or more. `scripts/hold_in_range.mjs` holds them to the ranges as they are baked (2026-12-07). At each key the forearm's turn past pronation or supination is taken out by turning the forearm about its own length, which leaves the wrist where the video put it. The turn is followed from key to key, so a hand that goes on past 180° is held at its limit, not swung back to the other one. The wrist's bend past its ellipse is taken out by bending the hand back toward the forearm, the way it was bent. Each goes to 5° past and no further. Chinese and Indian signs are now 0.78% past at 15° and 0.19% at 45°. On 300 drawn at random, an arm into the body or the other arm went from 13.3% to 4.3% and a thumb or finger into the body from 10.0% to 1.7% (`check_arms.mjs`). The solves in `data/clips/recorded/` are unchanged.

  A stroke (a `linear` or `arc` path) was 7 cm on the sample until 2026-12-07, and the signs moved less than people sign them. `data/runs/probe/span.mjs` measures how far the moving hand ranges between arriving and leaving: the first and last frames the wrist is at 0.9 of its farthest from rest. The signers filmed for Chinese and Indian Sign Language range a median of 12.2 and 11.8 cm; ASL's converted signs ranged 8.4. Fitted at 10 cm everywhere, 38 more of the 1,600-sign sample had an arm in the body or the other arm, most of them two hands stroking toward the middle, and 66 converted signs had a joint folded 90° or more, against 10. So a stroke up, out or to the hand's own side is 10 cm (`PATH_CM`), and one with any part toward the body or the other hand (contra, in, down) stays 7 (`TOWARD_CM`). Most of the folds were a change of the hand added where a stroke ended (DGS WIESE, 94°), which no row is fitted for, so `bake_clips.mjs` also holds a sign compiled from a description to 30° past a joint's range (`holdInRange(clip, { limit: 30 })`). CURIOUS's hand had folded out of sight behind the shoulder at its hold, and now pinches in front of the throat. Against the 7 cm bake, ranges went from 8.4 to 9.3 cm in ASL and 9.2 to 11.5 in DGS. On the sample, arms in the body went from 7.3% to 7.4%, fingers in it from 4.0% to 4.1%, and elbow flips from 3.5% to 3.8%. Converted signs 45° past a joint's range went from 168 to 42, and folded 90° from 10 to 2. Of the ASL-LEX signs with a place, 25.2% have their hand over 3 cm off it, against 26.1%. The other rows are as they were, and a sign measured from video is held to 5° as before.

## Run the player

```sh
npm install
python3 -m http.server 8080
# open http://localhost:8080
```

- Type A–Z to fingerspell, or search the lexicon.
- Drop a `.vrm` file onto the page to change avatar.
- Drop a clip or SignDesc `.json` file to play it.
- Demo loops: `?demo=ily`, `?demo=gato`, or `?demo=1` for both.

## Add or fix a sign

1. Edit the sign in `data/signs/…`, or the vocabulary in `src/library.js`.
2. Bake: `npm run bake` writes `clips/`. `npm run check` fails if `clips/` is out of date.
3. Look at it:
   ```sh
   python3 -m http.server 8765        # in another terminal
   npm run render-clips
   open data/runs/renders/index.html
   ```
   The gallery shows three things:
   - a slow camera orbit around each held handshape, which shows depth such as whether the thumb is over or under the fingers;
   - a front-view video of each moving sign, with the fingertip's path drawn as it goes;
   - still frames.
4. Check for fingers passing through each other: `node scripts/hand_gaps.mjs`, or on other avatars with `--avatars avatars/out/w-white.vrm,…`. To render the gallery on another avatar, set `MARIONET_AVATAR=avatars/out/w-white.vrm`.
   To check that hands land where the location fits aimed on every signer, run `node scripts/check_reach.mjs`, adding `--shots data/runs/reach` for close-ups. If you change where `src/body.js` measures, run `node scripts/measure_body.mjs` to re-measure the sample.
5. If a thumb is in the wrong place, set its target in `scripts/fit_thumbs.mjs`, run it, and paste the row it prints into `THUMB_POSES` in `src/library.js`. For locations, palm orientations and movement paths, `scripts/fit_arm.mjs` does the same job: see its header for the order to run its modes.
6. To spot-check lexicon signs, bake chosen ones elsewhere and render them:
   ```sh
   node scripts/bake_clips.mjs --ids ase/asllex/please,ase/asllex/night --out data/runs/preview
   MARIONET_CLIPS=data/runs/preview node scripts/render_clips.mjs http://127.0.0.1:8765 data/runs/preview-renders
   ```

Rendering drives your installed Chrome through Playwright, needs `ffmpeg`, and downloads the sample avatar from GitHub.

## Fill out an ASL-LEX sign by hand

ASL-LEX says which handshape, where and roughly how a sign moves, but not which way, which way the palm faces, or what part of the hand touches. The everyday signs are filled out by hand in `data/signs/ase/core.json`, under the same ids as their ASL-LEX rows, so their videos and links stay put.

1. `python3 scripts/draft_core.py` drafts the signs of `data/sources/core_batch.json` that `core.json` lacks. The batch is the most-used ASL-LEX signs, with English meanings and parts of speech written by hand. Each draft carries a `todo` of what ASL-LEX leaves open. `--list` prints each sign's todo; `data/runs/core/round-N.txt` lists the rounds of 25.
2. Fill out the sign in `core.json`. A hand can name its palm and fingers (`palm`, `fingers`: out, in, up, down, contra, ipsi, from the signer, or between them, such as `in+up`; `fingers` is the way the hand points from the wrist to the knuckles, so a bent hand's fingertips, as in a flat O, bend on toward the palm) and the part of it that touches (`site`: index, thumb, fingertips, palm, back, pinky-side). Movements play in order:
   - `linear` and `arc` take a `direction` (`out+down`). `contact: "end"` (or a direction with `in`) arrives at the location instead of leaving it.
   - `tap`, `nod` and `twist` take `reps`.
   - `move` goes `to` another location, and `change` turns the hand into another handshape or palm where it is. Either can name the new handshape, `palm`, `fingers`, `site` and `offset` too; a move takes its own `offset` or none.
   - A hand held off its location names an `offset` in centimetres per direction (`{"out": 5}`), with its palm and fingers.
   - In a sign whose two hands act alike (`2h-symmetric`, `2h-alternating`), the other hand is the dominant one mirrored. `nondominant.offset` holds it apart, one above the other (`{"down": 12}`: ENJOY's hands on the chest, which had met and crossed in the middle). The dominant hand stays at its place. `fit_arm.mjs jobs` fits the other hand's turn and site there, and each path from its own start. The compiler holds it apart only where those fit about as well as the dominant hand's own: palm and fingers within 15°, the point within a centimetre (`apartOffset()` in `src/compile.js`). Low in front of the body some holds can't be reached, and replaying the dominant hand's path from another start swung a hand out to the shoulder. Elsewhere the sign plays as if there were no offset.
   - `weak-hand` holds the hand 5.5 cm above the waiting base hand's centre, so a hand that touches the base comes down 2–3 cm (`{"down": 3}`; HELP, SCHOOL, WEEK), and one that goes under it further. Without that, contacts float above the base.

   Take each item off `todo` as it is filled in.
3. Fit what the sign needs on the sample: `node scripts/fit_arm.mjs jobs --ids <ids>` writes the turns, sites and paths into `src/fitted.js`. It needs the server on port 8765.
4. Preview: `node scripts/bake_clips.mjs --ids <ids> --out data/runs/core-preview`, then `MARIONET_CLIPS=data/runs/core-preview node scripts/render_clips.mjs http://127.0.0.1:8765 data/runs/core-preview-renders <id> <id> …` (ids space-separated here). The gallery opens with the filled-out signs: the sign as played, its meanings, notes and todo, and its ASL-LEX entry to compare with. For many signs at once, `MARIONET_CLIPS=data/runs/core-preview node scripts/review_sheet.mjs data/runs/core-review <id> <id> …` draws contact sheets, six signs to a sheet: the start, middle and end from the front with the index fingertip's path, the end from the signer's right, and the hand up close.
5. When a person who knows the sign has checked it, set `review` to `{"status": "approved", "date", "reviewer"}` with an empty `todo`. Only approved signs are baked into `clips/` (and so drawn for glottosphere). `npm run check` refuses an approved sign with anything left to do or to fit.

## Dictionary videos and the embed

[glottosphere](https://glottosphere.com) shows each sign as a video, and in a 3D tab that runs this player.

- `blender -b --python avatars/build_avatars.py` builds the signers of `avatars/roster.json` into `avatars/out/`. VRoid draws everyone slim, and a signer may be built fuller or heavy (`build`, `BUILDS` in the script): the belly fullest, then the hips and chest, little at the shoulders, where a raised arm passes; the front rounder than the sides; the upper arms, thighs and neck by an even layer, so the sleeves stay as close as they were; and the face wider along the jaw. Seven of the sixteen are, spread over women and men and every population, so that across the dictionary's signs about the world's share of adults is overweight or obese (WHO, 2022: 43%, 16% obese).
- `node scripts/render_videos.mjs` draws each sign on the signer `src/assign.js` deals it, into `dist/signs/`. It redraws a sign when its clip, its signer, or any module the player loads changes (`scripts/page_modules.mjs` finds them).
- `node scripts/build_embed.mjs` builds the player, with three.js and three-vrm, into `dist/embed/`. glottosphere's `scripts/build/sync_marionet.sh` copies it in.
- The embed signs on a viewer's own look, made from the signers' parts (body, build, hairstyle, skin, hair, eyes and top): drawn from a random seed on their first visit, with hair of a colour people are born with (`randomRecipe(kit, seed, { natural: true })` in `src/maker.js`; `seed=` asks for one), then kept in their browser. A dice draws another, and a palette changes one part at a time. Under "Yours" they can save looks under names and add .vrm files of their own, all kept in their browser. `blender -b --python avatars/build_kit.py` builds those parts into `avatars/kit/`: each body without hair, and each hairstyle fitted to it, in neutral colours that `src/maker.js` tints; `avatars/kit.json` names them. Every part carries a "build" shape key, the body as full as a heavy signer's; a build (slim, fuller, heavy) is its weight, set before the player measures the body for signing (`shape()`, `player.loadAvatar(…, { shape })`), and a look drawn at random takes one about as often as the world's adults are each (`share`). A look saved before there were builds is slim. A made avatar is kept as a recipe of ids and colours. The player looks for the kit at `kit/kit.json` beside the roster it is given.
- `dist/` is not in git. A copy of it as of 2026-10-30 (the 15,684 rendered signs, the VRoid exports and the embed) is in the `2026-10-30` release of the private repository [juleshenry/marionet-backup](https://github.com/juleshenry/marionet-backup/releases/tag/2026-10-30), with each piece's SHA-256 in `manifest.tsv`. Restoring it is much faster than redrawing every video: download the `dist.tar.zst.*` pieces, then in the repository's root run `cat dist.tar.zst.* | zstd -d | tar -xf -`.

When the player changes, and not only a clip, redraw the videos and sync the embed, then publish them together with glottosphere's `scripts/pipeline/publish_signs.py`. Otherwise the video and the 3D tab show the hand in different places.

## Checks

`npm run check` validates the compiler and schemas, confirms `clips/` matches the current library, and runs the Python self-tests.

## Repository map

| Path | What it is |
|---|---|
| `index.html`, `src/main.js` | Player UI: search, alphabet, drop a VRM or JSON |
| `src/vrm.js` | Loads a VRM, sets the rest pose, applies clips |
| `src/body.js` | Retargets clip arms to each avatar's face and body |
| `src/hands.js` | Retargets clip thumbs to each avatar's hand |
| `src/sample_body.js` | The sample's skeleton and body points, which both retargeters work from (written by `scripts/measure_body.mjs`) |
| `src/compile.js` | SignDesc → MarionetClip |
| `src/library.js` | Handshapes, locations, orientations and movements as bone rotations |
| `src/ir.js`, `src/lexicon.js` | Validators; loading and searching sign packs |
| `data/signs/` | Sign packs: `ase/fingerspelling.json`, `ase/i-love-you.json`, `gsm/gato.json`, `ase/core.json` (ASL-LEX signs filled out by hand), `ase/described.json` (signs no dictionary has, described by hand from a written description), `ase/asllex_signdesc.json` |
| `src/fitted.js` | Turns, contact sites and paths fitted for the filled-out signs (written by `scripts/fit_arm.mjs jobs`) |
| `clips/` | Baked clips for the finished signs, plus `index.json` |
| `schemas/` | JSON Schemas for SignDesc, clips and pose files |
| `scripts/bake_clips.mjs` | Compile and bake the finished signs |
| `scripts/render_clips.mjs` | Review gallery (orbit, fingertip-path videos, stills) |
| `scripts/hand_gaps.mjs`, `scripts/fit_thumbs.mjs` | Finger collision report; thumb pose fitting |
| `scripts/fit_arm.mjs` | Fits locations, two-handed spacing, palm orientations and movement paths |
| `scripts/render_videos.mjs`, `scripts/build_embed.mjs`, `scripts/page_modules.mjs` | glottosphere's sign videos and embeddable player; the modules a page loads |
| `scripts/check_reach.mjs`, `scripts/measure_body.mjs` | Where hands land on each signer, before and after retargeting; the sample's measurements |
| `scripts/hold_in_range.mjs` | A clip held to the joints' ranges as it is baked: a sign measured from video to 5° past, one compiled from a description to 30°; alone, what it would change to the video signs (`--self-test` in `npm run check`) |
| `scripts/check_arms.mjs` | Every sign played on its signer: arms into the body or each other, elbows flicking round or held up like wings |
| `scripts/check_contact.mjs` | Every sign played on its signer: how near the hand comes to where its description puts it (face, body, other arm, other hand) |
| `scripts/check_compiler.mjs` | Compiler and schema checks |
| `scripts/capture_demo_gifs.mjs` | Regenerates the two GIFs above |
| `scripts/ingest_asllex.py`, `scripts/ingest_signpuddle.py` | Build the ASL-LEX and SignPuddle sign data |
| `scripts/hamnosys_signdesc.py` | Converts HamNoSys dictionaries (Vietnamese, Bangla) into sign data |
| `scripts/draft_core.py`, `data/sources/core_batch.json` | Draft the everyday signs to fill out by hand |
| `scripts/video_to_marionet.py`, `scripts/marionet_pose.py`, `scripts/phonology.py`, `python/marionet/` | Video → clip experiment (below) |
| `data/sources/` | Licence allowlist and citations |
| `dataingestplan.md` | Which data sources may be used, and how |
| `batchplan.md` | Plan for converting video in bulk |
| `paper/REGIME.md` | Research framing for the video experiment |

## Video → clip (experimental)

Most sign languages have no written dictionary, so the long-term research question is whether signs can be pulled from video of signers. `scripts/video_to_marionet.py` takes a video, tracks the body and hands, and writes a pose file plus a clip.

It isn't needed for anything above, and its output is a rough draft. The arm is placed in one of three preset positions rather than measured, and fingers are measured coarsely. `batchplan.md` covers what it would take to make it real.

```sh
python3 scripts/video_to_marionet.py --self-test
python3 scripts/video_to_marionet.py --backend dummy --lang eso --gloss KASS      # no video needed
python3 scripts/video_to_marionet.py clip.mp4 --backend mediapipe --lang eso --gloss KASS
```

Backends:
- `dummy`: synthetic data, no video needed.
- `mediapipe`: CPU. Needs `pip install mediapipe opencv-python`.
- `rtmlib` and `dwpose_hamer`: GPU.

HaMeR hands need the MANO model, which is licensed for non-commercial research only, so keep any pose data derived from it local.

### Dictionaries filmed sign by sign

Where a dictionary is a video of each sign under an open licence, its signs are measured, not described. Three scripts do it, on the CPU (`.venv-pose`: `pip install mediapipe opencv-python numpy`, with the Holistic, pose and hand `.task` models of MediaPipe in `data/runs/models/`):

1. `scripts/extract_pose.py` tracks each video, or each folder of stills, with MediaPipe's Holistic Landmarker into one `.npz` a sign: body, hands and a few face points per frame. A run resumes.
2. `scripts/solve_video.py` turns one sign's landmarks into a clip on the sample avatar. The wrist and elbow are placed relative to the nearest of the face, shoulders and hip, scaled to the sample's face and torso, so a hand at the signer's chin lands at the sample's. A two-bone solve then sets the arm. Each frame's hand is matched to the nearest of the library's 40 handshapes in the palm's own frame, and the fingers take that shape's angles (`node scripts/handshape_table.mjs` writes them). Depth is MediaPipe's, scaled by `DEPTH`. A frame where the body was not found takes the nearest found frame's wrist and elbow.
   - The sample's chest is deep for its height, so hands in front of the body are brought forward 8 cm (`FORWARD`, less toward the face).
   - A wrist inside the sample's body, or within 5 cm of its front, goes 5 cm in front of it (`out_of_body()`, from `data/sample_trunk.json`, which `node scripts/measure_trunk.mjs` writes).
   - Keys go in wherever the player's angle-by-angle blend would stray from the short way by more than 8°, and at most 0.1 s apart (`keyed_closely()`).
3. `scripts/ingest_video_signs.py` solves a whole dictionary and writes its pack. It writes each clip to `data/clips/recorded/{language}/{key}.json`, out of git. Each sign carries its clip's path as `recorded` and its words and English as a converted dictionary's are found (`fsw_signdesc.convert_puddle`). A take goes in only when its moving hands were found in half its frames or more.

`bake_clips.mjs` copies a sign with `recorded` into its pack's clips folder instead of compiling it, held to the joints' ranges (`hold_in_range.mjs`, above), and writes only the clips that changed. The rest is as for a converted dictionary: `render_videos.mjs`, then `check_arms.mjs --ids` on a sample of the language's signs (it reads their signers from the render's manifest).

```sh
.venv-pose/bin/python scripts/extract_pose.py --list FOLDERS --out data/runs/ncsl/p01/front --fps 5    # NationalCSL-DP's stills, 0.2 s apart
.venv-pose/bin/python scripts/ingest_video_signs.py nationalcsl --source DIR --landmarks data/runs/ncsl/p01/front --out data/signs/csl/video.json
.venv-pose/bin/python scripts/extract_pose.py --list VIDEOS --out data/runs/isl/front --fps 10
.venv-pose/bin/python scripts/ingest_video_signs.py bcs-isl --source DIR --landmarks data/runs/isl/front --out data/signs/ins/video.json
python3 -I scripts/extract_islrtc.py LISTING.json VIDEO_DIR    # ISLRTC's ISL dictionary: downloads and tracks as it goes
.venv-pose/bin/python scripts/ingest_video_signs.py islrtc --source data/runs/islrtc --landmarks data/runs/islrtc/front --out data/signs/ins/islrtc.json
```

A change to the words alone (the English, how a name is written) needs no solving: `--reuse` keeps the takes of the
pack at `--out`, and each unchanged sign's review and place, and takes seconds.

A dictionary's English is read for what it is. NationalCSL-DP's, in capitals, takes the capitals of the names the
tables give the word (`as_named()`, from glottosphere's `{iso}.cased.json`: AZERBAIJAN is Azerbaijan; NANSHA ISLANDS,
beside the Spratly Islands, the Nansha Islands), and the dictionaries' spelling of the same word where it is far
commoner (`spelt_otherwise()`: 馕, NANG, its pinyin and English slang, is naan); a surname's sign stays a draft
("A surname (Yán)", "Xi Men (a surname)"). ISLRTC names
each video by its English in title case: a word keeps its capitals only as a name or an abbreviation (`plain_case()`),
a name made of words that mean the same is a list of them (`synonym_list()`: "Cheap_Inexpensive"), and a phrase with
a word English does not have is a name and stays a draft (`a_name()`: "Shah_Rukh_Khan").

What it gets wrong:
- Hands at about 15 pixels across, as in NationalCSL-DP's 256-pixel stills, are matched to a handshape coarsely.
- Depth from one camera is a guess, so a hand that touches the other arm can stop short of it.
- The face and head are not moved.

Each sign is labelled as measured by a program and not checked by a signer.

## Data and licensing

Data comes in only through the licence gate in `dataingestplan.md`: official dumps, no scraping.

- **ASL-LEX 2.0** (OSF files, used under CC BY 4.0 as the OSF deposit states; asl-lex.org says CC BY-NC. Decided 2026-10-24, #33) gives 2,723 signs in `data/signs/ase/asllex_signdesc.json`. 2,470 of them compile with today's vocabulary; the rest stay as data with no invented motion.
- **SignPuddle** ASL notation (`sgn4.spml`) is used for gloss coverage.
- **HamNoSys** dictionaries, converted by `scripts/hamnosys_signdesc.py`: the Vietnamese Sign Language dictionary of research project B2013-16-31 (raianrido/VSL, GPL-3.0, kept under it in `data/signs/hos/hamnosys.json`) and IsharaKotha's Bangla Sign Language (CC BY 4.0, `data/signs/qbs/hamnosys.json`).
- **Video** dictionaries, measured by the three scripts above:
  - NationalCSL-DP (Jin et al. 2025, CC BY 4.0, its first signer's front view), for Chinese Sign Language (`data/signs/csl/video.json`).
  - The Indian Sign Language Bible Dictionary of Bridge Connectivity Solutions (CC BY-SA 4.0, kept under it), for Indian Sign Language (`data/signs/ins/video.json`).
- Citations are in `data/sources/CITATIONS.md` and the allowlist is in `data/sources/allowlist.jsonl`.

```sh
python3 scripts/ingest_asllex.py
python3 scripts/ingest_signpuddle.py
```

## Known gaps

- **Arms can still touch the body or each other on some signers.** Where neither turning the elbow nor moving the hand 10 cm clears it, the arm is left as near clear as it came (`check_arms.mjs` lists these signs). Hair isn't counted as body, so fingers on the forehead or temple go under fringes.
- **Hand-on-hand contact is approximate on other avatars.** Each hand is fitted to the body on its own; two-handed spacing stays within about 1 cm of the sample's.
- **ASL-LEX motion is generic where a sign has not been filled out.** The data says "straight", "arc" or "circle" but not which way, so in the lexicon pack every straight movement goes forward, every arc goes toward the midline and every circle runs in the body's plane. Signs in `core.json` say which way.
- **Some palm orientations can't be reached at some locations.** For example, palm-up with a fingertip on the face: the fit gets within about 50°.
- **The face is coarse**: brow raise and furrow map to the "surprised" and "angry" presets.
