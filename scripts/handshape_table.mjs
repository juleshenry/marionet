// Every library handshape solved for each hand, as JSON on stdout, for scripts that are not in JavaScript:
//   node scripts/handshape_table.mjs > data/runs/handshapes.json
// {"B": {"right": {"rightIndexProximal": [x, y, z], ...}, "left": {...}}, ...}
import { HANDSHAPES, solveHandshape } from "../src/library.js";

const table = {};
for (const id of Object.keys(HANDSHAPES)) {
  table[id] = {};
  for (const side of ["right", "left"]) {
    const pose = solveHandshape(id, side);
    table[id][side] = Object.fromEntries(Object.entries(pose).map(([bone, e]) => [bone, [e.x, e.y, e.z]]));
  }
}
process.stdout.write(JSON.stringify(table));
