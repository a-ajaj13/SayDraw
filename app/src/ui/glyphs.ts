// Line glyphs on a 24×24 grid, as single SVG path strings (Skia parses them once).

export type GlyphName =
  | 'menu'
  | 'mic'
  | 'send'
  | 'stop'
  | 'back'
  | 'close'
  | 'plus'
  | 'home'
  | 'live'
  | 'settings'
  | 'sparkle'
  | 'check'
  | 'pen'
  | 'paper'
  | 'globe'
  | 'haptic'
  | 'server'
  | 'margin'
  | 'curve'
  | 'redo';

export const GLYPHS: Record<GlyphName, { d: string; fill?: boolean }> = {
  menu: { d: 'M5 9h14M5 15h9' },
  mic: { d: 'M9 6.5a3 3 0 0 1 6 0v4.5a3 3 0 0 1-6 0zM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V20.5' },
  send: { d: 'M12 19V5.5M6 11.5l6-6 6 6' },
  stop: { d: 'M7.5 7.5h9v9h-9z', fill: true },
  back: { d: 'M14.5 5.5 8 12l6.5 6.5' },
  close: { d: 'M7 7l10 10M17 7 7 17' },
  plus: { d: 'M12 5.5v13M5.5 12h13' },
  home: { d: 'M4.5 10.5 12 4.5l7.5 6V19a1 1 0 0 1-1 1H14v-5.5h-4V20H5.5a1 1 0 0 1-1-1z' },
  live: { d: 'M4 5h16v11H4zM8.5 20.5 10.5 16M15.5 20.5 13.5 16M7.5 12.5c1.7-3.2 3.4-3.2 4.6-1.1s2.6 1.6 4.4-1.4' },
  settings: { d: 'M4 7.5h9M18 7.5h2M4 16.5h3M12 16.5h8M15.5 5.2a2.3 2.3 0 1 1 0 4.6 2.3 2.3 0 0 1 0-4.6zM9.5 14.2a2.3 2.3 0 1 1 0 4.6 2.3 2.3 0 0 1 0-4.6z' },
  sparkle: { d: 'M12 3.5c.6 4 2.5 5.9 6.5 6.5-4 .6-5.9 2.5-6.5 6.5-.6-4-2.5-5.9-6.5-6.5 4-.6 5.9-2.5 6.5-6.5z', fill: true },
  check: { d: 'M5.5 12.5 10 17l8.5-9.5' },
  pen: { d: 'M5 19l1-4.5L16 4.5a2.1 2.1 0 0 1 3 3L9 17.5zM14 6.5l3 3' },
  paper: { d: 'M7 3.5h7l4 4V20a.5.5 0 0 1-.5.5h-10.5a.5.5 0 0 1-.5-.5V4a.5.5 0 0 1 .5-.5zM14 3.5V8h4' },
  globe: { d: 'M12 3.5a8.5 8.5 0 1 1 0 17 8.5 8.5 0 0 1 0-17zM3.5 12h17M12 3.5c2.4 2.4 3.5 5.2 3.5 8.5s-1.1 6.1-3.5 8.5c-2.4-2.4-3.5-5.2-3.5-8.5s1.1-6.1 3.5-8.5z' },
  haptic: { d: 'M8.5 4.5h7a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-7a1 1 0 0 1-1-1v-13a1 1 0 0 1 1-1zM4.5 9v6M19.5 9v6' },
  server: { d: 'M3.5 9.5a12 12 0 0 1 17 0M6.5 12.8a7.6 7.6 0 0 1 11 0M9.6 16a3.2 3.2 0 0 1 4.8 0M12 19.3v.2' },
  margin: { d: 'M4 4h16v16H4zM8 8h8v8H8z' },
  curve: { d: 'M4 18c3-9 6-12 8-12s3 4 4 7 2 5 4 5' },
  redo: { d: 'M19.5 12a7.5 7.5 0 1 1-2.3-5.4M19.5 4.5v4h-4' },
};
