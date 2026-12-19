// Canvas maths. Backend strokes are metres with y up; the SVG view is millimetres with y down.

import type { Point, Strokes } from './api';

export type View = { w: number; h: number }; // canvas size in mm

export function viewOf(canvasW: number, canvasH: number): View {
  return { w: canvasW * 1000, h: canvasH * 1000 };
}

export function toView(p: Point, v: View): [number, number] {
  return [p[0] * 1000, v.h - p[1] * 1000];
}

export function pathOf(points: Point[], v: View): string {
  let d = '';
  for (let i = 0; i < points.length; i++) {
    const [x, y] = toView(points[i], v);
    d += `${i === 0 ? 'M' : 'L'}${x.toFixed(2)} ${y.toFixed(2)}`;
  }
  return d;
}

export function lengthOf(points: Point[]): number {
  let len = 0;
  for (let i = 1; i < points.length; i++) {
    len += Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]);
  }
  return len * 1000; // mm
}

/** Pen-up moves: origin → first stroke, then end of each stroke → start of the next. */
export function travelPath(strokes: Strokes, v: View): string {
  let d = '';
  let prev: Point = [0, 0];
  for (const s of strokes) {
    if (!s.length) continue;
    const [x0, y0] = toView(prev, v);
    const [x1, y1] = toView(s[0], v);
    d += `M${x0.toFixed(2)} ${y0.toFixed(2)}L${x1.toFixed(2)} ${y1.toFixed(2)}`;
    prev = s[s.length - 1];
  }
  return d;
}

/** The part of the plan that is already done, given live feedback indexes. */
export function donePaths(strokes: Strokes, strokeIndex: number, pointIndex: number, v: View): string[] {
  const out: string[] = [];
  for (let i = 0; i < Math.min(strokeIndex, strokes.length); i++) out.push(pathOf(strokes[i], v));
  const cur = strokes[strokeIndex];
  if (cur && pointIndex > 0) out.push(pathOf(cur.slice(0, Math.min(pointIndex + 1, cur.length)), v));
  return out;
}

export function fmtLen(m: number): string {
  if (m >= 1) return `${m.toFixed(2)} m`;
  return `${(m * 100).toFixed(m < 0.1 ? 1 : 0)} cm`;
}

export function fmtCm(m: number): string {
  const cm = m * 100;
  return Number.isInteger(Math.round(cm * 10) / 10) ? `${Math.round(cm)}` : cm.toFixed(1);
}

export function fmtClock(s: number): string {
  const t = Math.max(0, Math.round(s));
  const m = Math.floor(t / 60);
  return `${String(m).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`;
}
