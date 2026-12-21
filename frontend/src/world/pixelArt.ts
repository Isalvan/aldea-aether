import Phaser from 'phaser';
import type { ConstructionProject, MapZone, VillagerAppearance } from '../types/world';

export const TILE_SIZE = 32;

export interface VillagerPalette {
  skin: string;
  hair: string;
  shirt: string;
  pants: string;
  accent: string;
  accessory?: string | null;
}

const DEFAULT_PALETTES: VillagerPalette[] = [
  { skin: '#f3c6a5', hair: '#4a2e1b', shirt: '#c94c4c', pants: '#34495e', accent: '#f0c95c' },
  { skin: '#e8b48a', hair: '#222228', shirt: '#3b82b8', pants: '#2d3748', accent: '#e2e8f0' },
  { skin: '#f7d5b8', hair: '#b86b2b', shirt: '#4f9d69', pants: '#4a3b2c', accent: '#f6d55c' },
  { skin: '#d89b72', hair: '#2c1e16', shirt: '#9b59b6', pants: '#2f3640', accent: '#f8c291' },
  { skin: '#f2c7a8', hair: '#d4a24c', shirt: '#d9822b', pants: '#3b4c5e', accent: '#fff2cc' },
  { skin: '#c6865c', hair: '#1d1d22', shirt: '#2e8b8b', pants: '#2c2c34', accent: '#f39c12' },
  { skin: '#f6cfb2', hair: '#6b3a2e', shirt: '#c25975', pants: '#3d405b', accent: '#f4f1de' },
  { skin: '#e2ab82', hair: '#5a5a66', shirt: '#5b7c99', pants: '#363b42', accent: '#e0a96d' },
  { skin: '#f0c29e', hair: '#3b2416', shirt: '#7b9e4b', pants: '#4b3f35', accent: '#e9c46a' },
  { skin: '#d5976d', hair: '#8b3a2b', shirt: '#c46d3b', pants: '#2c3e50', accent: '#f7ede2' },
];

const HOUSE_ROOFS = [
  { dark: '#b63d2f', mid: '#ed5730', light: '#ff9250', trim: '#752534' },
  { dark: '#7d3940', mid: '#bd4c39', light: '#ec7540', trim: '#522535' },
  { dark: '#bc672c', mid: '#ee8d35', light: '#ffc34c', trim: '#7e432f' },
  { dark: '#345179', mid: '#387499', light: '#60a7bd', trim: '#293455' },
  { dark: '#71324e', mid: '#a94466', light: '#d9747a', trim: '#512a46' },
];

function validHex(value: string | undefined, fallback: string): string {
  return value && /^#[0-9a-fA-F]{6}$/.test(value) ? value : fallback;
}

function hashStr(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i += 1) {
    h = (h * 31 + s.charCodeAt(i)) >>> 0;
  }
  return h;
}

export function paletteForVillager(
  id: string,
  index: number,
  appearance?: VillagerAppearance
): VillagerPalette {
  const hash = (hashStr(id) + index) >>> 0;
  const base = DEFAULT_PALETTES[hash % DEFAULT_PALETTES.length];
  if (!appearance) return base;
  return {
    skin: validHex(appearance.skin_tone, base.skin),
    hair: validHex(appearance.hair_color, base.hair),
    shirt: validHex(appearance.shirt_color, base.shirt),
    pants: validHex(appearance.pants_color, base.pants),
    accent: base.accent,
    accessory: appearance.accessory,
  };
}

export function createCanvas(scene: Phaser.Scene, key: string, w: number, h: number): CanvasRenderingContext2D | null {
  if (scene.textures.exists(key)) return null;
  const tex = scene.textures.createCanvas(key, w, h);
  if (!tex) return null;
  const ctx = tex.getContext();
  ctx.imageSmoothingEnabled = false;
  return ctx;
}

export function finalizeCanvas(scene: Phaser.Scene, key: string): void {
  const tex = scene.textures.get(key) as Phaser.Textures.CanvasTexture | undefined;
  if (tex && typeof tex.refresh === 'function') {
    tex.refresh();
    tex.setFilter(Phaser.Textures.FilterMode.NEAREST);
  }
}

export function px(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, color: string): void {
  ctx.fillStyle = color;
  ctx.fillRect(Math.floor(x), Math.floor(y), Math.floor(w), Math.floor(h));
}

function darken(hex: string, amount = 0.22): string {
  const n = parseInt(hex.slice(1), 16);
  const r = Math.max(0, Math.round(((n >> 16) & 255) * (1 - amount)));
  const g = Math.max(0, Math.round(((n >> 8) & 255) * (1 - amount)));
  const b = Math.max(0, Math.round((n & 255) * (1 - amount)));
  return `rgb(${r},${g},${b})`;
}

function lighten(hex: string, amount = 0.18): string {
  const n = parseInt(hex.slice(1), 16);
  const r = Math.min(255, Math.round(((n >> 16) & 255) + (255 - ((n >> 16) & 255)) * amount));
  const g = Math.min(255, Math.round(((n >> 8) & 255) + (255 - ((n >> 8) & 255)) * amount));
  const b = Math.min(255, Math.round((n & 255) + (255 - (n & 255)) * amount));
  return `rgb(${r},${g},${b})`;
}

/**
 * Generates cohesive, cozy pastoral 32x32 terrain tiles and decorative props.
 */
export function generateWorldTextures(scene: Phaser.Scene): void {
  // Transparent water sparkles let the painted shoreline stay continuous.
  for (const frame of [0, 1]) {
    const key = 'tile-water-' + frame;
    const ctx = createCanvas(scene, key, TILE_SIZE, TILE_SIZE);
    if (!ctx) continue;
    px(ctx, frame ? 10 : 14, 14, 6, 2, '#c2fff7');
    px(ctx, frame ? 12 : 20, 19, 3, 1, '#a4f6e8');
    finalizeCanvas(scene, key);
  }

  // Two-tier stone fountain with a scalloped rim and falling streams.
  const key = 'prop-fountain';
  const ctx = createCanvas(scene, key, 80, 80);
  if (ctx) {
    ctx.scale(2, 2);
    const basin = (y: number, rx: number, ry: number, c: string) => {
      for (let j = -ry; j <= ry; j++) {
        const d = Math.round(rx*Math.sqrt(1 - (j/(ry+.4))**2));
        px(ctx, 20-d, y+j, d*2, 1, c);
      }
    };
    basin(28, 19, 11, '#7b6c66');
    basin(26, 19, 11, '#9d9890');
    for (let x = 4; x < 39; x += 5) px(ctx,x,28,1,x < 8 || x > 32 ? 3 : 7,'#736d6b');
    basin(23, 19, 11, '#ffefc7');
    basin(23, 17, 9, '#8e8176');
    basin(24, 17, 8, '#2088b6');
    basin(25, 16, 7, '#30c5df');
    basin(25, 10, 4, '#a6f2e7');
    basin(25, 7, 3, '#79818c');
    basin(24, 7, 2, '#e1d4b8');
    px(ctx, 16, 14, 8, 10, '#7c8390');
    px(ctx, 17, 14, 4, 10, '#d6cbb2');
    basin(15, 8, 4, '#767883');
    basin(13, 9, 4, '#ccc4aa');
    basin(12, 9, 4, '#ffefcc');
    basin(12, 8, 3, '#46cfec');
    for (const side of [-1,1]) {
      for (let j = 0; j < 13; j++) {
        const x = 20 + side * (6 + Math.floor(Math.sqrt(j * 3)));
        px(ctx, x, 13+j, 2, 1, '#a7edff');
        if (j % 4) px(ctx, x, 13+j, 1, 1, '#fffce6');
      }
      px(ctx,18+side*12,25,5,1,'#e1fff6');
      px(ctx,16+side*9,28,4,1,'#bbffff');
      px(ctx,19+side*4,5,2,3,'#9cebff');
    }
    px(ctx,18,3,4,10,'#7be3f9');
    px(ctx,19,1,2,10,'#efffff');
    px(ctx,15,12,10,1,'#ddffff');
    finalizeCanvas(scene,key);
  }

  // 13. Street Lamppost
  {
    const key = 'prop-lamp';
    const ctx = createCanvas(scene, key, 16, 28);
    if (ctx) {
      px(ctx, 5, 24, 6, 3, 'rgba(0,0,0,0.32)');
      px(ctx, 7, 8, 2, 17, '#2f3640');
      px(ctx, 6, 22, 4, 3, '#3c4552');
      px(ctx, 5, 4, 6, 5, '#2f3640');
      px(ctx, 6, 5, 4, 3, '#ffd97d');
      px(ctx, 7, 6, 2, 1, '#fff5cc');
      px(ctx, 4, 3, 8, 1, '#222831');
      finalizeCanvas(scene, key);
    }
  }

  // 14. Warm evening glow radial sprite (smooth gradient, LINEAR filter)
  {
    const key = 'prop-glow';
    const ctx = createCanvas(scene, key, 112, 112);
    if (ctx) {
      const grad = ctx.createRadialGradient(56, 56, 4, 56, 56, 54);
      grad.addColorStop(0, 'rgba(255, 193, 81, 0.48)');
      grad.addColorStop(0.45, 'rgba(255, 155, 44, 0.23)');
      grad.addColorStop(1, 'rgba(255, 130, 35, 0)');
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, 112, 112);
      const tex = scene.textures.get(key) as Phaser.Textures.CanvasTexture | undefined;
      tex?.refresh();
      tex?.setFilter(Phaser.Textures.FilterMode.LINEAR);
    }
  }

  // 15. Selection ring (smooth anti-aliased)
  {
    const key = 'prop-select';
    const ctx = createCanvas(scene, key, 44, 44);
    if (ctx) {
      ctx.strokeStyle = '#f5c056';
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.ellipse(22, 26, 15, 8, 0, 0, Math.PI * 2);
      ctx.stroke();
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.7)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.ellipse(22, 26, 17.5, 10, 0, 0, Math.PI * 2);
      ctx.stroke();
      const tex = scene.textures.get(key) as Phaser.Textures.CanvasTexture | undefined;
      tex?.refresh();
      tex?.setFilter(Phaser.Textures.FilterMode.LINEAR);
    }
  }
}

/**
 * Generates ONE detailed multi-tile pixel-art building for a MapZone (house or workshop).
 */
export function ensureZoneBuildingTexture(scene: Phaser.Scene, zone: MapZone): string {
  const key = `building-${zone.id}-${zone.width}x${zone.height}`;
  if (scene.textures.exists(key)) return key;

  const w = zone.width * TILE_SIZE;
  const h = zone.height * TILE_SIZE;
  const ctx = createCanvas(scene, key, w, h + 8);
  if (!ctx) return key;
  ctx.translate(0, 8);

  if (zone.zone_type === 'house') {
    drawHouseBuilding(ctx, w, h, zone.id);
  } else if (zone.zone_type === 'town_hall') {
    drawTownHallBuilding(ctx, w, h);
  } else if (zone.zone_type === 'tavern') {
    drawTavernBuilding(ctx, w, h);
  } else if (zone.zone_type === 'granary') {
    drawGranaryBuilding(ctx, w, h);
  } else if (zone.zone_type === 'watchtower') {
    drawWatchtowerBuilding(ctx, w, h);
  } else {
    const lower = `${zone.id} ${zone.name}`.toLowerCase();
    if (lower.includes('forja') || lower.includes('cantera') || lower.includes('herrero')) {
      drawForgeBuilding(ctx, w, h);
    } else if (lower.includes('taberna') || lower.includes('mercado') || lower.includes('botica') || lower.includes('tienda')) {
      drawMarketBuilding(ctx, w, h);
    } else {
      drawCarpentryBuilding(ctx, w, h);
    }
  }

  finalizeCanvas(scene, key);
  return key;
}

/**
 * Generates warm wooden scaffolding & timber/stone supplies for an active construction project.
 */
export function ensureConstructionTexture(
  scene: Phaser.Scene,
  project: ConstructionProject
): string {
  const key = `construction-${project.width}x${project.height}`;
  if (scene.textures.exists(key)) return key;

  const w = project.width * TILE_SIZE;
  const h = project.height * TILE_SIZE;
  const ctx = createCanvas(scene, key, w, h);
  if (!ctx) return key;

  // Packed dirt construction lot
  px(ctx, 4, 6, w - 8, h - 10, 'rgba(130, 96, 58, 0.55)');
  px(ctx, 6, 8, w - 12, h - 14, '#c7a474');
  // Stone foundation outline
  px(ctx, 8, 12, w - 16, h - 20, '#828996');
  px(ctx, 11, 15, w - 22, h - 26, '#d9bb8c');

  // Wooden scaffolding poles & crossbeams
  const posts = [10, Math.floor(w / 2) - 2, w - 14];
  posts.forEach((x) => {
    px(ctx, x, 4, 4, h - 12, '#6e4228');
    px(ctx, x + 1, 4, 2, h - 12, '#b87842');
  });
  px(ctx, 8, 12, w - 16, 3, '#a66a38');
  px(ctx, 8, 12, w - 16, 1, '#e6b273');
  px(ctx, 8, Math.floor(h * 0.52), w - 16, 3, '#a66a38');
  px(ctx, 8, Math.floor(h * 0.52), w - 16, 1, '#e6b273');

  // Timber & stone material stacks
  px(ctx, 14, h - 18, 22, 8, '#734528');
  px(ctx, 15, h - 17, 20, 2, '#d49557');
  px(ctx, 15, h - 13, 20, 2, '#bf8045');
  px(ctx, w - 34, h - 18, 18, 8, '#6a7482');
  px(ctx, w - 32, h - 17, 14, 3, '#aeb8c7');

  finalizeCanvas(scene, key);
  return key;
}

function drawTownHallBuilding(ctx: CanvasRenderingContext2D, w: number, h: number): void {
  const padX = 4;
  const bodyW = w - padX * 2;
  const roofH = Math.round(h * 0.44);
  const wallY = roofH - 1;
  const wallH = h - wallY - 5;

  px(ctx, padX - 1, h - 7, bodyW + 4, 6, 'rgba(18, 24, 36, 0.36)');
  px(ctx, padX, wallY, bodyW, wallH, '#f2e6cf');
  px(ctx, padX, wallY, bodyW, 4, '#d9c6a3');
  px(ctx, padX, wallY + wallH - 5, bodyW, 5, '#7e8694');

  // Royal blue slate roof using Astra's roofTiles
  roofTiles(ctx, w, roofH, 3);

  // Golden flag & pediment clock
  const cx = Math.floor(w / 2);
  px(ctx, cx - 1, -7, 2, 12, '#69462f');
  px(ctx, cx + 1, -7, 10, 6, '#ffca62');
  px(ctx, cx + 1, -4, 10, 2, '#ed5730');
  px(ctx, cx - 6, wallY - 7, 12, 10, '#5a3f2d');
  px(ctx, cx - 5, wallY - 6, 10, 8, '#fff4cf');
  px(ctx, cx - 1, wallY - 4, 2, 4, '#2f3640');

  // Pillars & grand double doors
  [padX + 6, padX + 20, w - padX - 24, w - padX - 10].forEach((x) => {
    px(ctx, x, wallY + 3, 4, wallH - 7, '#d9ccb2');
    px(ctx, x, wallY + 3, 2, wallH - 7, '#fff7e6');
  });
  px(ctx, cx - 8, wallY + wallH - 19, 16, 17, '#5c3822');
  px(ctx, cx - 6, wallY + wallH - 17, 5, 15, '#8a5634');
  px(ctx, cx + 1, wallY + wallH - 17, 5, 15, '#8a5634');
}

function drawTavernBuilding(ctx: CanvasRenderingContext2D, w: number, h: number): void {
  const padX = 4;
  const bodyW = w - padX * 2;
  const roofH = Math.round(h * 0.44);
  const wallY = roofH - 1;
  const wallH = h - wallY - 5;

  px(ctx, padX - 1, h - 7, bodyW + 4, 6, 'rgba(18, 28, 18, 0.36)');
  px(ctx, padX, wallY, bodyW, wallH, '#e3c396');
  px(ctx, padX, wallY, 4, wallH, '#693f27');
  px(ctx, w - padX - 4, wallY, 4, wallH, '#693f27');
  px(ctx, padX, wallY + wallH - 4, bodyW, 4, '#6e737c');

  roofTiles(ctx, w, roofH, 0);

  // Warm glowing tavern windows + wooden hanging sign
  [padX + 10, w - padX - 26].forEach((wx) => {
    px(ctx, wx, wallY + 7, 16, 11, '#52301e');
    px(ctx, wx + 2, wallY + 9, 12, 7, '#ffbf47');
    px(ctx, wx + 3, wallY + 9, 4, 4, '#fff6bf');
  });
  const cx = Math.floor(w / 2);
  px(ctx, cx - 7, wallY + wallH - 18, 14, 16, '#59331e');
  px(ctx, cx - 5, wallY + wallH - 16, 10, 14, '#8c5230');
  // Hanging mug signboard
  px(ctx, cx + 10, wallY + 3, 10, 2, '#3d2a22');
  px(ctx, cx + 12, wallY + 5, 7, 7, '#ffca62');
  px(ctx, cx + 13, wallY + 6, 5, 2, '#fff8dc');
}

function drawGranaryBuilding(ctx: CanvasRenderingContext2D, w: number, h: number): void {
  const padX = 5;
  const bodyW = w - padX * 2;
  const roofH = Math.round(h * 0.46);
  const wallY = roofH - 1;
  const wallH = h - wallY - 5;

  px(ctx, padX - 1, h - 7, bodyW + 4, 6, 'rgba(18, 28, 18, 0.34)');
  px(ctx, padX, wallY, bodyW, wallH, '#c9975b');
  for (let x = padX + 5; x < w - padX; x += 6) {
    px(ctx, x, wallY, 1, wallH, '#9e703c');
  }
  px(ctx, padX, wallY + wallH - 5, bodyW, 5, '#7e8691');

  roofTiles(ctx, w, roofH, 2);

  // Wide barn loading door + grain sacks
  const cx = Math.floor(w / 2);
  px(ctx, cx - 10, wallY + 6, 20, wallH - 9, '#5e3921');
  px(ctx, cx - 8, wallY + 8, 16, wallH - 11, '#8c5a33');
  px(ctx, padX + 6, wallY + wallH - 11, 10, 8, '#e8d09e');
  px(ctx, padX + 14, wallY + wallH - 9, 9, 6, '#d9be89');
}

function drawWatchtowerBuilding(ctx: CanvasRenderingContext2D, w: number, h: number): void {
  const cx = Math.floor(w / 2);
  const tw = Math.min(w - 14, 42);
  const tx = cx - Math.floor(tw / 2);

  px(ctx, tx - 3, h - 7, tw + 6, 6, 'rgba(18, 24, 34, 0.4)');
  // Stone tower shaft
  px(ctx, tx, 8, tw, h - 13, '#7b8494');
  px(ctx, tx + 2, 8, Math.floor(tw * 0.4), h - 13, '#9ba4b5');
  for (let y = 14; y < h - 8; y += 7) {
    px(ctx, tx, y, tw, 1, '#5d6573');
  }
  // Crenellated battlements
  px(ctx, tx - 4, 2, tw + 8, 9, '#626b7a');
  px(ctx, tx - 4, 2, tw + 8, 2, '#b2bccd');
  for (let x = tx - 4; x < tx + tw + 2; x += 8) {
    px(ctx, x, -4, 5, 6, '#8791a3');
    px(ctx, x, -4, 5, 2, '#c8d0de');
  }
  // Beacon brazier flame on top
  px(ctx, cx - 4, -7, 8, 5, '#ed5730');
  px(ctx, cx - 2, -8, 4, 4, '#ffdf70');
  // Arched gate
  px(ctx, cx - 6, h - 22, 12, 17, '#3d2c24');
  px(ctx, cx - 4, h - 20, 8, 15, '#66432e');
}

// Stepped outlines, offset shingles and a central dormer make roofs readable at low zoom.
function roofTiles(ctx: CanvasRenderingContext2D, w: number, h: number, variant: number): void {
  const c = HOUSE_ROOFS[variant % HOUSE_ROOFS.length];
  const base = h - 2;
  for (let j = 0; j < 5; j++) {
    const x = 10 - j*2, y = base - 25 + j*5;
    px(ctx, x-2, y-2, w-x*2+4, 9, c.trim);
    px(ctx, x, y, w-x*2, 5, c.mid);
    px(ctx, x, y, w-x*2, 2, c.light);
    for (let i = x + j%2*4; i < w-x-3; i += 8) {
      px(ctx, i, y, 2, 5, c.dark);
      if ((i+j)%3 === 0) px(ctx, i+2, y+1, 3, 2, c.light);
    }
    px(ctx, w-x-3, y, 3, 5, c.dark);
  }
  px(ctx, 1, base, w-2, 3, c.trim);
  px(ctx, 9, base-27, w-18, 2, c.light);
  // Brick chimney
  const side = variant % 2 ? 10 : w - 19;
  px(ctx, side, base-31, 9, 14, '#693c35');
  px(ctx, side+1, base-30, 5, 12, '#bb7455');
  px(ctx, side-2, base-32, 13, 5, '#533336');
  px(ctx, side-1, base-32, 11, 2, '#eab073');
  px(ctx, side+1, base-24, 3, 2, '#f4b086');
  if (w < 80) {
    const x = Math.floor(w/2);
    px(ctx, x-8, base-11, 16, 12, '#663c31');
    px(ctx, x-6, base-11, 12, 10, '#ffe4aa');
    for (let j = 0; j < 6; j++) {
      const d = j*2;
      px(ctx, x-d-2, base-20+j*2, d*2+4, 3, c.trim);
      if (j >= 2) px(ctx, x-d+2, base-19+j*2, d*2-4, 3, '#f3c27b');
      px(ctx, x-d-1, base-21+j*2, 3, 2, c.light);
    }
    px(ctx,x-4,base-10,8,8,'#5d3731');
    px(ctx,x-3,base-9,6,6,'#ffb536');
    px(ctx,x-3,base-9,2,4,'#fff5b0');
    px(ctx,x-1,base-9,2,6,'#754332');
  }
}

function drawHouseBuilding(ctx: CanvasRenderingContext2D, w: number, h: number, id: string): void {
  const roof = hashStr(id) % HOUSE_ROOFS.length;
  const padX = 4;
  const bodyW = w - padX * 2;
  const roofH = Math.round(h * 0.46);
  const wallY = roofH - 2;
  const wallH = h - wallY - 5;

  // Cast shadow
  px(ctx, padX - 1, h - 7, bodyW + 4, 6, 'rgba(18, 30, 18, 0.34)');

  // Stone foundation
  px(ctx, padX, wallY + wallH - 5, bodyW, 6, '#7a8087');
  px(ctx, padX + 2, wallY + wallH - 4, bodyW - 4, 2, '#969da6');

  // Cream timber-framed walls
  px(ctx, padX + 1, wallY, bodyW - 2, wallH - 4, '#ede0c8');
  px(ctx, padX + 1, wallY, bodyW - 2, 4, '#d9c7a7'); // under-eave shadow
  // Timber beams
  px(ctx, padX + 1, wallY, 3, wallH - 4, '#704b2e');
  px(ctx, w - padX - 4, wallY, 3, wallH - 4, '#704b2e');
  px(ctx, padX + 1, wallY + Math.floor(wallH * 0.48), bodyW - 2, 2, '#855c3b');

  roofTiles(ctx, w, roofH + 1, roof);

  // Wooden door + doorstep
  const doorW = 12;
  const doorH = 17;
  const doorX = Math.floor(w / 2 - doorW / 2);
  const doorY = wallY + wallH - doorH - 1;
  px(ctx, doorX - 2, doorY + doorH - 1, doorW + 4, 3, '#9aa2ab');
  px(ctx, doorX - 1, doorY - 1, doorW + 2, doorH + 1, '#54351e');
  px(ctx, doorX, doorY, doorW, doorH, '#784c2c');
  px(ctx, doorX + 2, doorY + 2, doorW - 4, 5, '#ebb15d');
  px(ctx, doorX + 5, doorY + 2, 2, 5, '#653639');
  px(ctx, doorX - 2, doorY - 3, doorW + 4, 2, '#673437');
  px(ctx, doorX + 2, doorY + 8, 2, 8, '#9d6340');
  px(ctx, doorX + doorW - 3, doorY + 9, 2, 2, '#f5cc5c'); // brass knob

  // Cozy lit windows with flower boxes
  const winPositions = [padX + 7, w - padX - 17];
  const winY = wallY + 7;
  winPositions.forEach((wx) => {
    px(ctx, wx - 1, winY - 1, 12, 11, '#5c3c24');
    px(ctx, wx, winY, 10, 9, '#f7d56e');
    px(ctx, wx + 1, winY + 1, 3, 3, '#fff3b8');
    px(ctx, wx + 4, winY, 2, 9, '#5c3c24');
    px(ctx, wx, winY + 4, 10, 1, '#5c3c24');
    px(ctx, wx-3, winY, 2, 10, HOUSE_ROOFS[roof].dark);
    px(ctx, wx+11, winY, 2, 10, HOUSE_ROOFS[roof].dark);
    // Flower box
    px(ctx, wx - 1, winY + 9, 12, 3, '#7d4f2d');
    px(ctx, wx, winY + 8, 3, 2, '#4ea352');
    px(ctx, wx + 4, winY + 8, 2, 2, '#e8687a');
    px(ctx, wx + 7, winY + 8, 3, 2, '#4ea352');
  });
}

function drawCarpentryBuilding(ctx: CanvasRenderingContext2D, w: number, h: number): void {
  const padX = 4;
  const bodyW = w - padX * 2;
  const roofH = Math.round(h * 0.44);
  const wallY = roofH - 1;
  const wallH = h - wallY - 5;

  px(ctx, padX - 1, h - 7, bodyW + 4, 6, 'rgba(18, 30, 18, 0.34)');

  // Timber barn walls
  px(ctx, padX, wallY, bodyW, wallH, '#b88655');
  px(ctx, padX, wallY, bodyW, 4, '#94673e');
  for (let x = padX + 6; x < w - padX; x += 8) {
    px(ctx, x, wallY, 1, wallH, '#8f633b');
  }
  px(ctx, padX, wallY + wallH - 4, bodyW, 4, '#6e747c');

  roofTiles(ctx, w, roofH + 1, 1);

  // Wide barn double door
  const doorX = Math.floor(w * 0.22);
  px(ctx, doorX, wallY + 7, 22, wallH - 9, '#54351e');
  px(ctx, doorX + 2, wallY + 9, 8, wallH - 11, '#7a4f2d');
  px(ctx, doorX + 12, wallY + 9, 8, wallH - 11, '#7a4f2d');

  // Cross-bracing on the two barn doors
  for (let i = 0; i < 10; i++) {
    px(ctx, doorX+2+i*2, wallY+10+i*2, 2, 2, '#d7985a');
    px(ctx, doorX+2+i*2, wallY+28-i*2, 2, 2, '#d7985a');
  }

  // Stacked timber logs + workbench on right side
  const stackX = Math.floor(w * 0.56);
  px(ctx, stackX, wallY + wallH - 14, 24, 10, '#7c502e');
  px(ctx, stackX + 1, wallY + wallH - 13, 22, 3, '#b57e4e');
  px(ctx, stackX + 1, wallY + wallH - 9, 22, 3, '#9e6b40');
  px(ctx, stackX + 3, wallY + wallH - 17, 18, 4, '#c79361');

  // Lit workshop window
  px(ctx, stackX + 6, wallY + 5, 14, 9, '#4a2f1b');
  px(ctx, stackX + 7, wallY + 6, 12, 7, '#f7d56e');
  px(ctx, stackX + 12, wallY + 6, 2, 7, '#4a2f1b');
}

function drawForgeBuilding(ctx: CanvasRenderingContext2D, w: number, h: number): void {
  const padX = 4;
  const bodyW = w - padX * 2;
  const roofH = Math.round(h * 0.44);
  const wallY = roofH - 1;
  const wallH = h - wallY - 5;

  px(ctx, padX - 1, h - 7, bodyW + 4, 6, 'rgba(18, 24, 28, 0.38)');

  // Stone masonry walls
  px(ctx, padX, wallY, bodyW, wallH, '#889099');
  px(ctx, padX, wallY, bodyW, 4, '#6d757e');
  for (let row = 0; row < wallH; row += 6) {
    px(ctx, padX, wallY + row, bodyW, 1, '#6f7780');
    for (let i = padX + 5 + row % 12; i < w-padX; i += 13) {
      px(ctx, i, wallY + row, 1, 6, '#747988');
    }
  }

  // Tall stone furnace chimney
  px(ctx, padX + 8, 1, 12, 22, '#5c636b');
  px(ctx, padX + 9, 1, 4, 20, '#757d87');
  px(ctx, padX + 7, 0, 14, 3, '#454b52');
  // Subtle ember glow at chimney top
  px(ctx, padX + 11, 2, 6, 2, '#f08c3a');

  roofTiles(ctx, w, roofH + 1, 3);

  // Glowing forge hearth arch
  const archX = Math.floor(w * 0.24);
  px(ctx, archX, wallY + 7, 24, wallH - 8, '#2b2422');
  px(ctx, archX + 3, wallY + 12, 18, 10, '#c94c24');
  px(ctx, archX + 5, wallY + 14, 14, 7, '#f28c28');
  px(ctx, archX + 8, wallY + 16, 8, 4, '#ffe17d');
  px(ctx, archX + 9, wallY + 10, 4, 8, '#ffb338');
  px(ctx, archX + 7, wallY + 18, 9, 3, '#fff794');
  px(ctx, archX + 3, wallY + 23, 18, 2, '#924433');

  // Anvil + iron ingots outside right
  const anvX = Math.floor(w * 0.62);
  const anvY = wallY + wallH - 11;
  px(ctx, anvX, anvY, 14, 4, '#363d47');
  px(ctx, anvX + 3, anvY + 4, 8, 4, '#292e36');
  px(ctx, anvX + 1, anvY + 8, 12, 2, '#47505c');
  px(ctx, anvX + 1, anvY, 12, 1, '#687382');
}

function drawMarketBuilding(ctx: CanvasRenderingContext2D, w: number, h: number): void {
  const padX = 4;
  const bodyW = w - padX * 2;
  const roofH = Math.round(h * 0.44);
  const wallY = roofH - 1;
  const wallH = h - wallY - 5;

  px(ctx, padX - 1, h - 7, bodyW + 4, 6, 'rgba(18, 30, 18, 0.34)');

  // Warm stucco walls
  px(ctx, padX, wallY, bodyW, wallH, '#f0e2c6');
  px(ctx, padX, wallY, 3, wallH, '#7d5232');
  px(ctx, w - padX - 3, wallY, 3, wallH, '#7d5232');
  px(ctx, padX, wallY + wallH - 4, bodyW, 4, '#8c949c');

  roofTiles(ctx, w, roofH + 1, 2);

  // Festive striped market awning across front
  const awnY = wallY + 4;
  const stripeW = 8;
  for (let sx = padX + 4; sx < w - padX - 4; sx += stripeW) {
    const sw = Math.min(stripeW, w - padX - 4 - sx);
    const isRed = Math.floor((sx - padX) / stripeW) % 2 === 0;
    px(ctx, sx, awnY, sw, 9, isRed ? '#c9453e' : '#faf2e1');
    px(ctx, sx, awnY + 8, sw, 2, isRed ? '#99322c' : '#d9cfb8');
  }

  // Wooden counter + colorful goods crates (apples, herbs, bread, jars)
  const counterY = awnY + 11;
  px(ctx, padX + 6, counterY + 5, bodyW - 12, 9, '#8c5c38');
  px(ctx, padX + 6, counterY + 5, bodyW - 12, 2, '#b07b50');
  // Apples crate
  px(ctx, padX + 10, counterY, 12, 6, '#e04f4f');
  px(ctx, padX + 12, counterY + 1, 3, 2, '#ff9a9a');
  // Bread / crafts
  px(ctx, padX + 27, counterY, 14, 6, '#e0a54b');
  px(ctx, padX + 29, counterY + 1, 4, 2, '#fae09b');
  // Herbs / apothecary bottles
  px(ctx, padX + 46, counterY, 12, 6, '#4ba35e');
  px(ctx, padX + 62, counterY, 12, 6, '#5aa9e6');
}

/** Shared drawing for the in-world sprites and the cropped portraits in React. */
export function drawVillager(ctx: CanvasRenderingContext2D, palette: VillagerPalette, frame = 0): void {
  const { hair, skin, shirt, pants, accessory } = palette;
  const ink = '#302033';
  const shadow = darken(hair, 0.32);
  const gleam = lighten(hair, 0.22);
  const shade = darken(shirt, 0.28);
  const hat = accessory === 'sombrero';
  const longHair = ['delantal', 'bufanda', 'libreta', 'bolso', 'sombrero'].includes(accessory ?? '');
  const p = (x: number, y: number, w: number, h: number, c: string) => px(ctx, x, y, w, h, c);

  // Feet and walking cycle
  p(3, 24, 14, 2, '#1a233755');
  for (const [leg, offset] of [[6, 1], [11, 2]]) {
    const y = frame === offset ? 19 : 20;
    p(leg, y, 4, 5, ink);
    p(leg + 1, y, 2, 3, pants);
    p(leg + 1, y + 3, 2, 1, '#835036');
  }

  ctx.save();
  if (frame) ctx.translate(0, -1);
  if (longHair) {
    p(3, 8, 14, 10, ink);
    p(4, 9, 12, 8, shadow);
  }
  // Tunic, belt, sleeves and hands
  p(5, 14, 10, 8, ink);
  p(6, 15, 8, 6, shade);
  p(7, 15, 6, 5, shirt);
  p(7, 19, 6, 1, '#693939');
  p(9, 19, 2, 1, '#ffcc53');
  for (const [arm, offset] of [[3, 2], [14, 1]]) {
    const y = frame === offset ? 14 : 15;
    p(arm, y, 3, 6, ink);
    p(arm + 1, y + 1, 2, 3, arm === 3 ? shirt : shade);
    p(arm + 1, y + 4, 1, 1, skin);
  }
  if (accessory === 'delantal') {
    p(7, 15, 6, 6, '#fff0d4');
    p(8, 18, 4, 1, '#d4ab8d');
  } else if (accessory === 'bufanda' || accessory === 'pañuelo' || accessory === 'capa') {
    p(5, 14, 10, 2, accessory === 'capa' ? '#38c4bc' : '#f44442');
    p(12, 16, 2, 3, '#aa3246');
  } else if (accessory === 'bolso' || accessory === 'libreta') {
    for (let i = 0; i < 6; i++) p(12 - i, 15 + i, 2, 1, '#8a4c34');
    p(5, 18, 4, 3, '#e39947');
  } else if (accessory === 'chaleco' || accessory === 'martillo') {
    p(8, 15, 4, 4, '#fae5c4');
    p(10, 15, 1, 4, '#92604f');
  }
  // Face
  p(6, 2, 8, 13, ink);
  p(4, 4, 12, 10, ink);
  p(3, 6, 14, 6, ink);
  p(5, 6, 10, 7, darken(skin, 0.13));
  p(6, 7, 8, 7, skin);
  p(4, 10, 12, 2, skin);
  p(6, 11, 2, 1, '#e68b74');
  p(12, 11, 2, 1, '#e68b74');
  p(9, 12, 2, 1, '#b66658');
  for (const x of [7, 12]) {
    p(x, 9, 1, 2, '#2a1c2a');
    p(x - 1, 9, 1, 2, '#fff8dc');
  }
  // Different hair silhouettes, lighter on the sunlit side
  p(3, 4, 14, 4, ink);
  p(4, 3, 12, 4, ink);
  p(6, 2, 8, 5, hair);
  p(4, 5, 12, 3, shadow);
  p(5, 4, 10, 3, hair);
  p(6, 4, 4, 1, gleam);
  p(4, 7, 2, 3, hair);
  p(14, 7, 2, 3, shadow);
  if (longHair) {
    p(2, 6, 2, 9, ink);
    p(3, 6, 1, 8, hair);
    p(16, 6, 2, 9, ink);
    p(16, 7, 1, 7, shadow);
    p(6, 6, 3, 2, hair);
    p(9, 6, 3, 2, skin);
    p(10, 5, 1, 2, skin);
    if (accessory === 'delantal' || accessory === 'bolso') {
      p(6, 0, 7, 3, ink);
      p(7, 1, 5, 2, hair);
      p(7, 2, 5, 1, shirt);
      p(14, 6, 3, 2, '#fff4bd');
      p(15, 5, 1, 3, '#ffbb3c');
    } else if (accessory === 'libreta') {
      for (const x of [5, 11]) {
        p(x, 8, 5, 4, '#603e44');
        p(x + 1, 9, 3, 2, '#ffe4b9');
        p(x + 2, 9, 1, 2, ink);
      }
      p(10, 9, 1, 1, ink);
    }
  } else {
    p(6, 2, 8, 1, ink);
    p(5, 7, 10, 1, skin);
    p(6, 6, 2, 2, hair);
    p(11, 6, 2, 2, hair);
    if (accessory === 'martillo' || accessory === 'chaleco') {
      p(5, 11, 2, 2, hair);
      p(13, 11, 2, 2, hair);
      p(6, 13, 8, 2, shadow);
      p(8, 13, 4, 1, hair);
    }
    if (accessory === 'pañuelo') p(4, 5, 12, 2, '#e9423f');
    if (accessory === 'capa') {
      p(8, 1, 5, 3, hair);
      p(5, 2, 3, 2, hair);
      p(12, 3, 4, 2, hair);
    }
  }
  if (hat || accessory === 'gorra') {
    p(4, 2, 12, 5, ink);
    p(6, 1, 8, 2, ink);
    p(6, 2, 8, 3, hat ? '#ffdd71' : shirt);
    p(5, 3, 10, 2, hat ? '#f5bc4e' : shirt);
    p(5, 5, 10, 1, hat ? '#cf5939' : shade);
    p(hat ? 1 : 4, 6, hat ? 18 : 13, 2, ink);
    p(hat ? 2 : 5, 6, hat ? 16 : 11, 1, hat ? '#ffe38c' : lighten(shirt));
  }
  ctx.restore();
}

export function ensureVillagerTextures(
  scene: Phaser.Scene, villagerId: string, index: number, appearance?: VillagerAppearance
): string[] {
  const palette = paletteForVillager(villagerId, index, appearance);
  return [0, 1, 2].map((frame) => {
    const key = `villager-${villagerId}-${frame}`;
    const ctx = createCanvas(scene, key, 20, 26);
    if (ctx) {
      drawVillager(ctx, palette, frame);
      finalizeCanvas(scene, key);
    }
    return key;
  });
}
