export interface Light {
  r: number;
  g: number;
  b: number;
  /** Opacidad del tinte sobre el mapa. */
  alpha: number;
  /** Intensidad de farolas y ventanas. */
  glow: number;
}

// Puntos clave [hora, color, opacidad, farolas], a juego con las fases del motor
// (amanecer 5-7, atardecer 18-21, noche desde las 21).
const KEYS: [number, number, number, number][] = [
  [0, 0x101c3a, .44, .92],
  [4.5, 0x101c3a, .44, .92],
  [5.25, 0x4a3566, .34, .76],
  [6, 0xf08a90, .20, .46],
  [6.6, 0xf4a261, .14, .24],
  [7.3, 0xffe2b8, .05, 0],
  [8.5, 0xffffff, 0, 0],
  [12, 0xffffff, 0, 0],
  [14, 0xffe8b6, .04, 0],
  [17.5, 0xffe8b6, .04, 0],
  [18.5, 0xf2a04c, .14, .18],
  [19.25, 0xd96b27, .23, .52],
  [20, 0xa04c6c, .30, .74],
  [21, 0x2a2858, .40, .88],
  [21.5, 0x101c3a, .44, .92],
  [24, 0x101c3a, .44, .92],
];

export const DAY_MINUTES = 24 * 60;

/** Luz continua para un minuto del día; medianoche enlaza sin salto. */
export function lightAt(minutes: number): Light {
  const hour = (((minutes % DAY_MINUTES) + DAY_MINUTES) % DAY_MINUTES) / 60;
  const next = KEYS.findIndex(([at]) => at > hour);
  const [fromHour, from, fromAlpha, fromGlow] = KEYS[next - 1];
  const [toHour, to, toAlpha, toGlow] = KEYS[next];
  const t = (hour - fromHour) / (toHour - fromHour);
  const mix = (a: number, b: number) => a + (b - a) * t;
  return {
    r: mix(from >> 16, to >> 16),
    g: mix((from >> 8) & 255, (to >> 8) & 255),
    b: mix(from & 255, to & 255),
    alpha: mix(fromAlpha, toAlpha),
    glow: mix(fromGlow, toGlow),
  };
}
