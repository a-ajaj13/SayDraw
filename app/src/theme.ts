// SayDraw "glass" theme: black canvas, white type, one luminous accent, real glass for icons and chrome.

export const C = {
  bg: '#000000',
  surface: 'rgba(255,255,255,0.06)',
  surfaceHi: 'rgba(255,255,255,0.10)',
  composer: 'rgba(30,30,34,0.96)',
  hair: 'rgba(255,255,255,0.09)',
  hairHi: 'rgba(255,255,255,0.18)',

  text: '#FFFFFF',
  text2: 'rgba(255,255,255,0.58)',
  text3: 'rgba(255,255,255,0.34)',

  accent: '#6F86FF',
  accentHi: '#A9B8FF',
  accentDeep: '#3A4BD8',

  ok: '#5BE49B',
  warn: '#FFC266',
  danger: '#FF5D73',

  paper: '#F4F1EA',
  ink: '#16151F',
} as const;

export const F = {
  regular: 'Inter_400Regular',
  medium: 'Inter_500Medium',
  semibold: 'Inter_600SemiBold',
  mono: 'JetBrainsMono_500Medium',
} as const;

/** rgba() from a #RRGGBB colour */
export function alpha(hex: string, a: number): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

// motion, measured from the reference app: blur in ~330 ms, settle with a strong ease-out
export const MOTION = { blurIn: 330, contentIn: 90, out: 300 } as const;
