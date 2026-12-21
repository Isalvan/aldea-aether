import type { MapZone, WorldMap } from '../types/world';

// Art is painted at half the logical resolution, then scaled with nearest sampling.
export const FOREST_MARGIN = 9;
const T = 16;
type Brush = CanvasRenderingContext2D;

function randomSource(seed: number) {
  let n = seed >>> 0;
  return (max: number) => {
    n = (Math.imul(n, 1664525) + 1013904223) >>> 0;
    return Math.floor(n / 4294967296 * max);
  };
}

const greens = ['#76b957', '#85c559', '#90cb5d', '#a0d164'];
const leaves = [
  ['#205749', '#22734b', '#399553', '#6ab54e', '#a6d54c'],
  ['#214e46', '#236c50', '#368951', '#57aa51', '#88c851'],
  ['#315942', '#4b813c', '#74a839', '#a6c638', '#d2dc5b'],
  ['#704036', '#b75535', '#d77436', '#f59339', '#ffbf54'],
];

/** A tree the scene draws as its own sprite, so people can walk behind it. */
export interface TreePlacement {
  kind: string;
  /** Foot of the trunk, in landscape pixels from the map origin. */
  x: number;
  y: number;
  /** Casilla "x,y" de los árboles que se pueden talar. */
  tile?: string;
}

export const STUMP_SIZE = 16;

export function paintStump(ctx: Brush): void {
  const { box, oval } = brushes(ctx, randomSource(1));
  oval(9, 12, 6, 2, '#2e553d5c');
  box(5, 8, 7, 4, '#6a432f');
  box(3, 11, 3, 1, '#604035');
  box(11, 11, 3, 1, '#604035');
  oval(8, 8, 3, 2, '#d49557');
  box(7, 8, 3, 1, '#924321');
}

export const TREE_SIZE = 40;
export const TREE_FOOT = { x: 18, y: 33 };

/** Paints one tree kind, such as "pine:2" or "oak:1:0", on a TREE_SIZE canvas. */
export function paintTree(ctx: Brush, kind: string): void {
  const [type, a, b] = kind.split(':');
  const { oak, pine } = brushes(ctx, randomSource(Number(a) * 7919 + Number(b ?? 0) * 104729 + 17));
  if (type === 'pine') pine(TREE_FOOT.x, TREE_FOOT.y);
  else oak(TREE_FOOT.x, TREE_FOOT.y, leaves[Number(a)], type === 'fruit');
}

function brushes(ctx: Brush, rand: (max: number) => number) {
  const box = (x: number, y: number, w: number, h: number, color: string) => {
    ctx.fillStyle = color;
    ctx.fillRect(Math.floor(x), Math.floor(y), w, h);
  };
  const oval = (x: number, y: number, rx: number, ry: number, color: string) => {
    for (let dy = -ry; dy <= ry; dy++) {
      const dx = Math.round(rx * Math.sqrt(1 - (dy / (ry + 0.4)) ** 2));
      box(x - dx, y + dy, dx * 2 + 1, 1, color);
    }
  };
  const oak = (x: number, y: number, c: string[], fruit = false) => {
    oval(x + 3, y, 11, 4, '#244c454d');
    oval(x, y, 6, 2, '#2a61418a');
    box(x - 2, y - 9, 5, 10, '#503832');
    box(x - 1, y - 7, 2, 7, '#ac6132');
    box(x - 3, y, 2, 1, '#604035');
    box(x + 2, y - 1, 2, 2, '#604035');
    // Layered clusters cast shadows on the lower boughs.
    oval(x, y - 13, 10, 9, c[0]);
    for (const [dx, dy, radius] of [
      [0,-9,5], [6,-11,5], [-6,-11,5], [-1,-14,6],
      [5,-16,5], [-5,-16,5], [0,-20,5],
    ]) {
      const a = x + dx, b = y + dy + rand(2);
      oval(a, b, radius, 4, c[0]);
      oval(a, b - 1, radius - 1, 4, c[1]);
      oval(a - 1, b - 2, radius - 2, 3, c[2]);
      if (dy < -10) {
        oval(a - 2, b - 3, 2, 2, c[3]);
        box(a - 3, b - 5, 3, 1, c[4]);
      }
      for (let i = 0; i < 8; i++) {
        const k = rand(7);
        box(a + rand(9) - 5, b + k - 4, 1 + rand(2), 1, c[Math.max(1, 4 - Math.floor(k / 2))]);
      }
    }
    if (fruit) {
      for (const [dx, dy] of [[-2,-20],[4,-16],[-6,-14],[0,-11],[7,-10]]) {
        box(x + dx, y + dy, 3, 3, '#ad3e33');
        box(x + dx, y + dy, 2, 2, '#ff5741');
        box(x + dx, y + dy, 1, 1, '#ffbf69');
      }
    }
  };
  const pine = (x: number, y: number) => {
    oval(x + 3, y, 10, 3, '#27583f66');
    box(x - 2, y - 7, 4, 8, '#5e3b2e');
    box(x - 1, y - 6, 1, 7, '#b87544');
    for (let tier = 0; tier < 3; tier++) {
      const b = y - 4 - tier * 6;
      for (let j = 0; j < 11; j++) {
        const r = Math.floor((10 - j) * (0.95 - tier * 0.18));
        box(x - r, b - j, r * 2 + 1, 1, '#204840');
        if (j > 0) box(x - r, b - j, r * 2, 1, '#1e6850');
        if (j > 2) box(x - r, b - j, r + rand(3), 1, '#348659');
        if (j > 2 && j % 3 !== 0) box(x - r, b - j, rand(3) + 1, 1, '#72b751');
      }
    }
  };
  return { box, oval, oak, pine };
}

export function paintLandscape(ctx: Brush, map: WorldMap): TreePlacement[] {
  let source = randomSource(map.seed);
  const rand = (max: number) => source(max);
  // Cada casilla y cada zona tienen su azar: al repintar tras un derribo nada se mueve.
  const reseed = (x: number, y: number) => {
    source = randomSource((map.seed ^ Math.imul(x * 1009 + y + 1, 2654435761)) >>> 0);
    source(2);
  };
  const felled = new Set((map.cleared ?? []).map(([x, y]) => `${x},${y}`));
  const W = map.width * T, H = map.height * T;
  const margin = FOREST_MARGIN * T;
  const { box, oval, oak, pine } = brushes(ctx, rand);
  const trees: TreePlacement[] = [];
  const plantOak = (x: number, y: number, palette: number, type = 'oak') =>
    trees.push({ kind: `${type}:${palette}:${rand(2)}`, x, y });
  const plantPine = (x: number, y: number) => trees.push({ kind: `pine:${rand(3)}`, x, y });
  const tuft = (x: number, y: number) => {
    box(x - 2, y, 4, 1, '#66a747');
    box(x, y - 2, 1, 2, '#579a4e');
    box(x - 2, y - 1, 1, 1, '#69ab43');
    box(x + 2, y - 1, 1, 1, '#c2da60');
    box(x - 1, y - 2, 1, 2, '#b8de5e');
  };
  const flowers = (x: number, y: number, color: string) => {
    for (let i = 0; i < 4; i++) {
      const a = x + rand(10) - 5, b = y + rand(7) - 3;
      box(a, b + 1, 1, 2, '#448542');
      box(a - 1, b + 2, 3, 1, '#5d9c40');
      box(a - 1, b, 3, 1, color);
      box(a, b - 1, 1, 1, '#fffaad');
      box(a, b + 1, 1, 1, '#f7a73e');
    }
  };
  const shrub = (x: number, y: number, c: string[]) => {
    oval(x + 1, y + 1, 7, 2, '#447d46');
    oval(x, y - 1, 6, 3, c[0]);
    for (const [a, b] of [[-3,-2],[2,-3],[0,-4],[-1,-1],[4,-1]]) {
      oval(x + a, y + b, 2, 2, c[2]);
      box(x + a - 1, y + b - 2, 3, 1, c[3]);
      box(x + a - 1, y + b - 1, 1, 1, c[4]);
    }
  };
  const boulder = (x: number, y: number, r: number) => {
    oval(x + 1, y, r + 2, 2, '#36543f66');
    oval(x, y - 2, r, Math.floor(r * .7), '#53556a');
    oval(x - 1, y - 3, r - 1, Math.floor(r * .55), '#82869a');
    box(x - r + 1, y - 4, r, 3, '#a7acb3');
    box(x - r + 2, y - 5, r, 1, '#d7d2c8');
    box(x + 1, y - 2, 1, 1, '#666880');
  };
  const fence = (x: number, y: number, length: number) => {
    box(x, y - 4, length, 4, '#8a5132');
    box(x, y - 4, length, 1, '#ffc16b');
    box(x, y - 3, length, 1, '#d68944');
    for (let j = 0; j <= length; j += 9) {
      box(x + j - 1, y - 6, 4, 8, '#75442c');
      box(x + j, y - 6, 2, 7, '#bf783e');
      box(x + j - 1, y - 6, 4, 1, '#ffcd80');
      box(x + j + 1, y - 3, 1, 1, '#74472e');
    }
  };

  ctx.save();
  ctx.translate(margin, margin);
  box(-margin, -margin, W + margin * 2, H + margin * 2, '#246349');
  // Coherent patches instead of repeating grass tiles.
  for (let y = -24; y < H + 24; y += 2) {
    for (let x = -24; x < W + 24; x += 2) {
      const field = Math.sin(x / 23 + y / 12) + Math.cos(y / 16 - x / 11)
        + Math.sin(x / 7 + Math.sin(y / 5)) * .45 + rand(10) / 17;
      box(x, y, 2, 2, greens[field > 1.8 ? 3 : field > .3 ? 2 : field > -.85 ? 1 : 0]);
    }
  }
  for (let i = 0; i < W * H / 72; i++) {
    const x = rand(W), y = rand(H);
    if (!rand(5)) tuft(x, y);
    else box(x, y, 1 + rand(3), 1, rand(2) ? '#afdb64' : '#77b44d');
    if (!rand(26)) flowers(x, y, ['#fff8cd', '#fff8cd', '#ffd448', '#ff867a'][rand(4)]);
  }

  const tile = (x: number, y: number) => map.tiles[y]?.[x];
  // Paint connected banks and worn roads. Internal edges share a common fill.
  for (let y = 0; y < map.height; y++) {
    for (let x = 0; x < map.width; x++) {
      const kind = tile(x, y);
      if (kind !== 'path' && kind !== 'water') continue;
      const water = kind === 'water';
      const open = (a: number, b: number) => tile(a, b) === kind || (!water && tile(a, b) === 'plaza');
      const n = open(x, y-1), s = open(x, y+1), w = open(x-1, y), e = open(x+1, y);
      for (let j = 0; j < T; j++) {
        for (let i = 0; i < T; i++) {
          const ax = x * T + i, ay = y * T + j;
          const dx = Math.min(w ? T : i, e ? T : T-1-i);
          const dy = Math.min(n ? T : j, s ? T : T-1-j);
          const r = water ? 13 : 7;
          const curve = r - Math.hypot(Math.max(0, r-dx), Math.max(0, r-dy));
          const d = curve + Math.sin((ax + ay) / 3) * .6 + rand(3) / 2;
          if (d < 0) continue;
          const road = d < 1 ? '#b1b94c' : d < 2 ? '#dca351' : d < 3 ? '#f0be68' : '#f4ce81';
          const pond = d < 1 ? '#4d993f' : d < 2 ? '#996434' : d < 4 ? '#f4c572' :
            d < 5 ? '#b8f3cb' : d < 7 ? '#53cbbd' : d < 10 ? '#34b2c2' : '#3299bd';
          box(ax, ay, 1, 1, water ? pond : road);
          if (!water && d > 2 && !rand(30)) {
            box(ax, ay, rand(3)+1, 1, rand(2) ? '#e5b46d' : '#ffe295');
          }
        }
      }
      if (water) {
        for (let k = 0; k < 3; k++) {
          box(x*T+5+rand(7), y*T+6+rand(7), 2+rand(4), 1, '#77ded7');
        }
        if (!rand(5)) {
          oval(x*T+9, y*T+10, 3, 1, '#247865');
          oval(x*T+9, y*T+9, 3, 1, '#8bc84c');
          box(x*T+9, y*T+7, 2, 2, '#ff9db3');
        }
      }
    }
  }

  // Outlying woodland also fills the area beyond the playable edge when zoomed out.
  for (let y = -margin; y < H + margin + 30; y += 11) {
    for (let x = -margin; x < W + margin + 15; x += 16) {
      const ax = x + rand(12), ay = y + rand(8);
      const edge = Math.min(ax, ay, W-ax, H-ay);
      if (edge > 0) continue;
      const shade = edge < -45 ? 1 : rand(3);
      if (rand(3)) oak(ax, ay, leaves[shade]);
      else pine(ax, ay);
    }
  }

  for (let y = 0; y < map.height; y++) {
    for (let x = 0; x < map.width; x++) {
      const a = x*T + 8, b = y*T + 12;
      const kind = tile(x, y);
      reseed(x, y);
      if (kind === 'tree') {
        if (rand(4)) plantOak(a, b, rand(10) ? rand(3) : 3);
        else plantPine(a, b);
        trees[trees.length - 1].tile = `${x},${y}`;
      } else if (kind === 'rock') {
        boulder(a, b, 5);
        boulder(a + 5, b + 1, 3);
        tuft(a-5, b+1);
      } else if (kind === 'grass' && !felled.has(`${x},${y}`)) {
        // Trees come from the server: only what people can step on is added here.
        if (!rand(7)) {
          shrub(a, b, leaves[rand(3)]);
          if (rand(2)) flowers(a + 4, b+2, '#fff3bb');
        }
      }
    }
  }

  const plaza = (x: number, y: number, w: number, h: number) => {
    for (let j = 0; j < h; j++) {
      for (let i = 0; i < w; i++) {
        const a = Math.min(i, w-1-i), b = Math.min(j, h-1-j);
        if (a+b < 14) continue;
        const dist = Math.min(a, b, a+b-14);
        const row = Math.floor(j/5);
        const seam = (i + row*4) % 9 === 0 || j % 5 === 4;
        const color = dist === 0 ? '#987969' : dist < 3 ? '#ffebad' : dist === 3 ? '#bd9063' :
          seam ? '#b9a68c' : j % 5 === 0 ? '#f5e5c4' : '#ddccb0';
        box(x+i, y+j, 1, 1, color);
      }
    }
    const a = x + w/2, b = y + h/2;
    oval(a, b + 6, 25, 16, '#ae9b87');
    oval(a, b + 5, 24, 16, '#efe2cd');
    oval(a, b + 5, 22, 14, '#bdac9c');
    // Pennants on either side of the northern path.
    for (const left of [x + 5, x + w - 34]) {
      for (let j = 0; j <= 29; j++) {
        const d = Math.round(Math.sin(Math.PI * j / 29) * 3);
        box(left+j, y+d-4, 1, 1, '#75502e');
        if (j % 6 === 2) {
          const color = ['#e94d3b','#fff5ba','#2e9da6','#ffae28','#eb6048'][Math.floor(j/6)];
          box(left+j-1, y+d-3, 4, 3, color);
          box(left+j, y+d, 2, 2, color);
        }
      }
      box(left+29, y-6, 2, 14, '#774022');
      box(left+29, y-6, 1, 12, '#ffc35d');
    }
    // Stone benches and planters around the plaza
    for (const ax of [x+14, x+w-28]) {
      for (const ay of [y+13,y+h-11]) {
        box(ax, ay, 15, 5, '#85543a');
        box(ax, ay, 15, 1, '#f3a75c');
        box(ax, ay+2, 15, 1, '#d58847');
        box(ax+1, ay+5, 2, 2, '#584137');
        box(ax+12, ay+5, 2, 2, '#584137');
      }
    }
    for (const a of [x + 5, x + w - 6]) {
      for (const b of [y+20, y+h-18]) {
        shrub(a, b, leaves[0]);
        flowers(a, b-2, '#f94550');
      }
    }
  };

  function resourcePlot(z: MapZone, x: number, y: number, w: number, h: number) {
    const resource = map.resource_nodes.find(n => n.position.x >= z.x && n.position.y >= z.y &&
      n.position.x < z.x + z.width && n.position.y < z.y + z.height)?.resource_type;
    if (resource === 'stone') {
      oval(x + w/2, y + h/2, w/2, h/2, '#b8af80');
      for (let i = 0; i < 80; i++) {
        box(x+rand(w-4),y+rand(h),3,1,rand(2) ? '#d9c394' : '#b49973');
      }
      for (let j = 9; j < h; j += 12) {
        for (let i = 7; i < w - 2; i += 13) {
          if (rand(4)) boulder(x+i+rand(4), y+j+rand(5), 4+rand(5));
        }
      }
    } else if (resource === 'wood') {
      for (let j = 12; j < h - 9; j += 17) {
        for (let i = 7; i < w; i += 15) {
          const ax = x + i + rand(6), ay = y + j + rand(6);
          if (!rand(4)) plantOak(ax, ay, 1);
          else plantPine(ax, ay);
        }
      }
      for (let i = 0; i < 3; i++) {
        const ay = y+h-2-i*4;
        box(x+6, ay-3, 21, 4, '#744027');
        box(x+6, ay-3, 21, 1, '#cf8543');
        oval(x+26, ay-2, 2, 2, '#f4bc6c');
        box(x+26, ay-2, 1, 1, '#924321');
      }
    } else if (z.id.includes('orchard') || z.name.toLowerCase().includes('manzan')) {
      for (let j = 12; j <= h; j += 18) {
        for (let i = 9; i < w; i += 20) plantOak(x+i, y+j, 0, 'fruit');
      }
    } else {
      const herbs = resource === 'herbs';
      for (let j = 2; j < h - 6; j += 11) {
        box(x+1, y+j, w-2, 10, '#9d5a39');
        box(x+1, y+j, w-2, 2, '#d19752');
        box(x+2, y+j+4, w-4, 5, '#764132');
        for (let i = 5; i < w - 3; i += 8) {
          const a = x+i, b = y+j+5;
          oval(a, b, 3, 2, '#30623f');
          box(a-3, b-2, 6, 2, '#529043');
          box(a-1, b-3, 2, 4, '#8fc337');
          if (herbs) flowers(a, b-4, j % 2 ? '#dfabfa' : '#fff1be');
          else if (j % 2) {
            oval(a, b, 2, 2, '#f68525');
            box(a-1,b-1,1,3,'#ffcb43');
            box(a,b-3,1,2,'#569239');
          } else {
            box(a-1, b-4, 1, 5, '#b9e458');
            box(a-2, b-3, 1, 2, '#80c84c');
          }
        }
      }
    }
    fence(x, y+h, 18);
    fence(x+w-18, y+h, 18);
  }

  map.zones.forEach(z => {
    const x = z.x*T, y = z.y*T, w = z.width*T, h = z.height*T;
    reseed(z.x, z.y);
    if (z.zone_type === 'plaza') plaza(x, y, w, h);
    else if (z.zone_type === 'resource_source' || z.zone_type === 'food_source') {
      resourcePlot(z, x, y, w, h);
    } else {
      oval(x+w/2+3, y+h-1, w/2+4, 6, '#2e553d5c');
      for (let j = 0; j < 3; j++) {
        const a = x+w/2 + (j % 2 ? 3 : -2), b = y+h+1+j*4;
        oval(a, b, 4, 1, '#ab9466');
        box(a-3, b-1, 6, 1, '#eee2ad');
      }
      if (tile(z.x-1, z.y+z.height-1) === 'grass') {
        fence(x-11, y+h-2, 9);
        shrub(x-7, y+h, leaves[rand(3)]);
        flowers(x-6, y+h-3, rand(2) ? '#f85551' : '#fff4bf');
      }
      if (tile(z.x+z.width, z.y+z.height-1) === 'grass') {
        shrub(x+w+4, y+h-2, leaves[0]);
        flowers(x+w+4, y+h, '#ffb733');
      }
    }
  });
  ctx.restore();
  return trees;
}
