import type Phaser from 'phaser';
import type { AnimalSpecies } from '../types/world';
import { createCanvas, finalizeCanvas, px } from './pixelArt';

/** x, y, ancho, alto, color */
type Part = [number, number, number, number, string];

interface AnimalArt {
  w: number;
  h: number;
  /** Silueta: se perfila como un solo cuerpo. */
  body: Part[];
  /** Detalles por encima, sin contorno. */
  detail: Part[];
  /** Columnas de las patas (lejanas y cercanas), desde dónde bajan y su grosor. */
  legs: { far: number[]; near: number[]; top: number; width: number; color: string; farColor: string };
}

const INK = '#302033';
const EYE = '#20131f';

/** Todos miran a la derecha; la escena los voltea al ir hacia la izquierda. */
const ART: Record<AnimalSpecies, AnimalArt> = {
  rabbit: {
    w: 15, h: 14,
    body: [
      [3, 7, 7, 4, '#c9b8a6'], [2, 8, 3, 3, '#c9b8a6'],
      [8, 5, 5, 4, '#d6c6b4'], [13, 7, 1, 1, '#d6c6b4'],
      [8, 1, 1, 4, '#c9b8a6'], [11, 2, 1, 3, '#b7a491'],
    ],
    detail: [[1, 8, 2, 2, '#fffaf0'], [4, 7, 4, 1, '#ded0c0'], [11, 6, 1, 1, EYE], [13, 7, 1, 1, '#e68b74']],
    legs: { far: [5], near: [3, 10], top: 11, width: 2, color: '#b7a491', farColor: '#98877a' },
  },
  pheasant: {
    w: 22, h: 15,
    body: [
      [1, 4, 4, 1, '#c98a4b'], [3, 5, 4, 1, '#c98a4b'], [5, 6, 4, 2, '#b0602f'],
      [8, 6, 8, 5, '#a8432c'], [14, 4, 3, 4, '#2f7a5c'], [15, 2, 4, 3, '#2f7a5c'],
      [19, 4, 2, 1, '#ffcf5a'],
    ],
    detail: [
      [14, 6, 3, 1, '#fff6e6'], [17, 3, 2, 2, '#e0433a'], [17, 3, 1, 1, EYE],
      [10, 7, 4, 2, '#7a3b2b'], [10, 7, 3, 1, '#d59a55'], [2, 4, 1, 1, '#6b4128'], [5, 6, 1, 1, '#6b4128'],
    ],
    legs: { far: [13], near: [10], top: 11, width: 1, color: '#d9a15a', farColor: '#a3743f' },
  },
  fox: {
    w: 25, h: 17,
    body: [
      [1, 6, 6, 4, '#e2702d'], [3, 9, 6, 2, '#e2702d'], [7, 8, 11, 5, '#e8782f'],
      [15, 5, 6, 6, '#e8782f'], [20, 8, 3, 3, '#e8782f'],
      [16, 2, 2, 4, '#e8782f'], [20, 3, 2, 3, '#e8782f'],
    ],
    detail: [
      [1, 6, 3, 4, '#fff6e6'], [16, 10, 4, 3, '#fff6e6'], [20, 10, 3, 1, '#fff6e6'],
      [19, 7, 1, 2, EYE], [22, 8, 1, 2, EYE], [16, 2, 2, 1, '#4a2b23'], [20, 3, 2, 1, '#4a2b23'],
      [8, 8, 8, 1, '#f59447'],
    ],
    legs: { far: [10, 17], near: [8, 15], top: 12, width: 2, color: '#4a2b23', farColor: '#36201b' },
  },
  goat: {
    w: 24, h: 21,
    body: [
      [4, 9, 12, 6, '#d8d2c4'], [3, 8, 2, 3, '#d8d2c4'], [14, 7, 4, 5, '#d8d2c4'],
      [16, 4, 5, 6, '#e4dfd2'], [20, 7, 2, 3, '#e4dfd2'],
      [15, 1, 4, 2, '#8d7a5e'], [13, 2, 2, 3, '#8d7a5e'], [12, 4, 2, 2, '#8d7a5e'],
    ],
    detail: [
      [19, 6, 1, 1, EYE], [20, 10, 1, 3, '#a39a8b'], [19, 10, 1, 1, '#a39a8b'], [5, 9, 9, 1, '#f1ede3'],
      [6, 13, 8, 2, '#b9b1a2'], [21, 8, 1, 1, '#6c5a55'], [16, 1, 1, 2, '#b8a380'],
    ],
    legs: { far: [7, 15], near: [5, 13], top: 14, width: 2, color: '#8f877a', farColor: '#6f685e' },
  },
  deer: {
    w: 28, h: 29,
    body: [
      [4, 14, 14, 6, '#c08552'], [3, 13, 3, 4, '#c08552'], [16, 10, 4, 8, '#c08552'],
      [18, 7, 5, 6, '#c08552'], [22, 10, 4, 3, '#c08552'], [16, 7, 2, 2, '#c08552'],
      [19, 2, 1, 6, '#e8d3a8'], [16, 3, 3, 1, '#e8d3a8'], [16, 1, 1, 2, '#e8d3a8'],
      [22, 2, 1, 5, '#e8d3a8'], [23, 3, 3, 1, '#e8d3a8'], [25, 1, 1, 2, '#e8d3a8'],
    ],
    detail: [
      [3, 13, 3, 4, '#fff2dc'], [7, 18, 9, 2, '#e3b98a'], [21, 9, 1, 2, EYE], [25, 10, 1, 2, EYE],
      [8, 15, 1, 1, '#f6deb4'], [11, 16, 1, 1, '#f6deb4'], [13, 14, 1, 1, '#f6deb4'],
    ],
    legs: { far: [8, 17], near: [5, 14], top: 19, width: 2, color: '#8a5a38', farColor: '#6b442b' },
  },
  boar: {
    w: 29, h: 20,
    body: [
      [3, 8, 17, 9, '#6b4a38'], [5, 6, 12, 3, '#6b4a38'], [18, 8, 6, 8, '#6b4a38'],
      [23, 11, 4, 5, '#6b4a38'], [18, 5, 2, 3, '#5a3d2f'], [1, 9, 3, 1, '#5a3d2f'],
    ],
    detail: [
      [6, 6, 2, 2, '#35231f'], [9, 5, 2, 2, '#35231f'], [12, 6, 2, 2, '#35231f'], [15, 7, 2, 2, '#35231f'],
      [26, 11, 1, 5, '#c98d85'], [21, 10, 1, 2, EYE], [23, 14, 1, 2, '#fff6dc'], [24, 13, 1, 1, '#fff6dc'],
      [5, 15, 13, 2, '#553a2d'],
    ],
    legs: { far: [8, 19], near: [5, 16], top: 16, width: 3, color: '#412c25', farColor: '#2f201c' },
  },
  wolf: {
    w: 31, h: 21,
    body: [
      [1, 11, 4, 5, '#6f7786'], [3, 9, 4, 4, '#6f7786'], [6, 9, 14, 7, '#8b93a3'],
      [17, 7, 6, 8, '#8b93a3'], [20, 5, 6, 8, '#9aa2b1'], [25, 8, 4, 4, '#9aa2b1'],
      [20, 2, 2, 4, '#6f7786'], [24, 3, 2, 3, '#6f7786'],
    ],
    detail: [
      [7, 9, 11, 2, '#5a6170'], [17, 7, 3, 2, '#5a6170'], [10, 14, 9, 2, '#d3d7de'],
      [23, 11, 5, 2, '#e8eaee'], [23, 7, 2, 1, '#ffd23f'], [24, 7, 1, 1, EYE], [28, 8, 1, 2, EYE],
      [1, 14, 2, 2, '#4b515e'],
    ],
    legs: { far: [10, 20], near: [7, 17], top: 15, width: 2, color: '#646c7b', farColor: '#4b515e' },
  },
  bear: {
    w: 39, h: 31,
    body: [
      [4, 11, 24, 14, '#70452f'], [2, 14, 3, 9, '#70452f'], [7, 8, 15, 4, '#70452f'],
      [20, 9, 8, 6, '#70452f'], [25, 8, 11, 13, '#7d4e35'], [34, 14, 4, 6, '#7d4e35'],
      [25, 4, 4, 5, '#70452f'], [32, 4, 4, 5, '#70452f'],
    ],
    detail: [
      [26, 6, 2, 2, '#c58c68'], [33, 6, 2, 2, '#c58c68'], [33, 15, 5, 5, '#c99a72'],
      [36, 15, 2, 2, EYE], [34, 19, 3, 1, '#8b5a45'], [31, 12, 2, 2, EYE], [31, 12, 1, 1, '#fff6dc'],
      [9, 9, 10, 1, '#8d5c41'], [6, 12, 6, 1, '#8d5c41'], [5, 22, 22, 3, '#5a3626'], [22, 12, 1, 9, '#5a3626'],
    ],
    legs: { far: [13, 27], near: [5, 20], top: 23, width: 6, color: '#5a3626', farColor: '#43281d' },
  },
};

export const ANIMAL_SPECIES = Object.keys(ART) as AnimalSpecies[];

export function animalSize(species: AnimalSpecies): { w: number; h: number } {
  const { w, h } = ART[species] ?? ART.rabbit;
  return { w, h };
}

function outlined(ctx: CanvasRenderingContext2D, parts: Part[]): void {
  for (const [x, y, w, h] of parts) {
    px(ctx, x - 1, y, w + 2, h, INK);
    px(ctx, x, y - 1, w, h + 2, INK);
  }
  for (const [x, y, w, h, color] of parts) px(ctx, x, y, w, h, color);
}

/** Dibujo compartido por los sprites del mapa y los iconos de React. Fotogramas: 0 quieto, 1 y 2 marcha. */
export function drawAnimal(ctx: CanvasRenderingContext2D, species: AnimalSpecies, frame = 0): void {
  const art = ART[species] ?? ART.rabbit;
  const { legs, h } = art;
  const bottom = h - 2;
  px(ctx, art.w * .15, h - 2, art.w * .7, 2, '#1a233755');
  const leg = (x: number, color: string, step: number): Part =>
    [x + step, legs.top, legs.width, bottom - legs.top + 1 - Math.abs(step), color];
  const stride = frame === 1 ? 1 : frame === 2 ? -1 : 0;
  outlined(ctx, legs.far.map(x => leg(x, legs.farColor, -stride)));
  outlined(ctx, art.body);
  outlined(ctx, legs.near.map(x => leg(x, legs.color, stride)));
  for (const [x, y, w, height, color] of art.detail) px(ctx, x, y, w, height, color);
}

export function ensureAnimalTextures(scene: Phaser.Scene, species: AnimalSpecies): string[] {
  return [0, 1, 2].map((frame) => {
    const key = `animal-${species}-${frame}`;
    const { w, h } = animalSize(species);
    const ctx = createCanvas(scene, key, w, h);
    if (ctx) {
      drawAnimal(ctx, species, frame);
      finalizeCanvas(scene, key);
    }
    return key;
  });
}

/** Arma en la mano y marca de peligro de las fieras que persiguen. */
export function ensureCombatTextures(scene: Phaser.Scene): void {
  const sword = createCanvas(scene, 'prop-weapon', 7, 13);
  if (sword) {
    outlined(sword, [[3, 1, 1, 8, '#e8eef5'], [1, 9, 5, 1, '#ffca62'], [3, 10, 1, 2, '#8a4c34']]);
    px(sword, 3, 2, 1, 6, '#ffffff');
    finalizeCanvas(scene, 'prop-weapon');
  }
  // Triángulo con «!»: se reconoce por la forma, no solo por el rojo.
  const danger = createCanvas(scene, 'prop-danger', 13, 12);
  if (danger) {
    const rows: Part[] = [1, 1, 3, 3, 5, 5, 7, 7, 9, 9].map(
      (width, y): Part => [6 - (width - 1) / 2, y + 1, width, 1, '#ff6b5e']);
    outlined(danger, rows);
    px(danger, 6, 4, 1, 4, '#ffffff');
    px(danger, 6, 9, 1, 1, '#ffffff');
    finalizeCanvas(scene, 'prop-danger');
  }
}
