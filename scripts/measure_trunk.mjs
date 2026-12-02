/**
 * The front of the sample VRM's trunk, neck and head, for scripts/solve_video.py: a hand measured
 * on video is placed relative to the signer's shoulders and face, and where one camera's depth
 * puts it inside the sample's chest it is brought out to the front (src/body.js keeps the
 * player's arms out of the body too, but lifts a hand off the skin only from just under it).
 *
 * For every 1 cm of height and 1 cm across, how far forward (z, metres) the body reaches there,
 * from src/body.js's solid (bodySolid: the convex hull of each 1 cm slice), with the arms at rest
 * as posed() puts them. Writes data/sample_trunk.json: {y0, x0, step, front: [[z or null, ...], ...]}
 * (rows by height from y0, columns across from x0; null where the body is not).
 *
 * Usage: python3 -m http.server 8765 &
 *        node scripts/measure_trunk.mjs
 */
import { chromium } from "playwright";
import { writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const baseUrl = process.env.MARIONET_URL || "http://127.0.0.1:8765";

const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ viewport: { width: 300, height: 300 } });
try {
  // jsdelivr's /gh/ route for the sample VRM is flaky; the same file is on raw.githubusercontent.
  await page.route("https://cdn.jsdelivr.net/gh/pixiv/three-vrm@release/**", async (route) => {
    const url = route.request().url().replace("https://cdn.jsdelivr.net/gh/pixiv/three-vrm@release/", "https://raw.githubusercontent.com/pixiv/three-vrm/release/");
    await route.fulfill({ response: await route.fetch({ url }) });
  });
  await page.goto(`${baseUrl}/`, { waitUntil: "networkidle", timeout: 90000 });
  await page.waitForFunction(() => window.marionet?.vrm, null, { timeout: 90000 });
  const out = await page.evaluate(async () => {
    const THREE = await import("three");
    const vrmMod = await import("./src/vrm.js");
    const body = await import("./src/body.js");
    const vrm = await vrmMod.loadVrm(vrmMod.sampleUrl());
    const skel = { bones: body.readSkeleton(vrm) };
    const { solid } = body.measureBody(vrm, skel, { skin: true });
    const P = body.posed(skel, {});
    const step = 0.01;
    const [y0, y1, x0, x1] = [0.85, 1.75, -0.3, 0.3];
    const p = new THREE.Vector3();
    const inside = (x, y, z) => solid.signed(p.set(x, y, z), P).d < 0;
    const front = [];
    for (let y = y0; y <= y1 + 1e-9; y += step) {
      const row = [];
      for (let x = x0; x <= x1 + 1e-9; x += step) {
        // from in front, the first point inside, then halved down to a millimetre
        let z = null;
        for (let s = 0.35; s >= -0.25; s -= step) {
          if (inside(x, y, s)) {
            let [lo, hi] = [s, s + step];
            while (hi - lo > 0.001) {
              const m = (lo + hi) / 2;
              if (inside(x, y, m)) lo = m;
              else hi = m;
            }
            z = +lo.toFixed(3);
            break;
          }
        }
        row.push(z);
      }
      front.push(row);
    }
    return { y0, x0, step, front };
  });
  out.note = "scripts/measure_trunk.mjs: the sample VRM's front (z, metres) by height (rows from y0) and across (columns from x0)";
  writeFileSync(path.join(root, "data/sample_trunk.json"), JSON.stringify(out) + "\n");
  const cells = out.front.flat().filter((z) => z !== null);
  console.log(`data/sample_trunk.json: ${out.front.length} rows, ${cells.length} cells in the body, front up to z ${Math.max(...cells)}`);
} finally {
  await browser.close();
}
