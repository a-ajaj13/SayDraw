// The sheet of paper, drawn with Skia.
//  reveal: ink appears stroke by stroke in the robot's real order, a glass robot rides the route
//  live:   plan dashed, finished ink solid, odometry trace, robot glides between feedback updates
//  thumb:  static ink

import {
  BlurMask,
  Canvas,
  Circle,
  DashPathEffect,
  Group,
  LinearGradient,
  Path,
  RoundedRect,
  Shadow,
  Skia,
  rect,
  rrect,
  vec,
} from '@shopify/react-native-skia';
import { memo, useEffect, useMemo, useState } from 'react';
import { type LayoutChangeEvent, View } from 'react-native';
import { Easing, useDerivedValue, useSharedValue, withTiming } from 'react-native-reanimated';

import type { Point, Strokes } from '../lib/api';
import { C, alpha } from '../theme';

type Pose = { x: number; y: number; theta: number; penDown: boolean };

type Props = {
  strokes: Strokes;
  canvasW: number;
  canvasH: number;
  mode: 'reveal' | 'live' | 'thumb';
  maxHeight?: number;
  playKey?: number;
  travel?: boolean;
  done?: { strokeIndex: number; pointIndex: number } | null;
  trail?: Point[][];
  pose?: Pose | null;
};

function buildRoute(strokes: Strokes, map: (p: Point) => [number, number]) {
  const xs: number[] = [];
  const ys: number[] = [];
  const cum: number[] = [];
  const inkCum: number[] = [];
  const isInk: number[] = []; // segment i -> i+1
  let L = 0;
  let I = 0;
  const push = (x: number, y: number, ink: boolean) => {
    if (xs.length) {
      const dx = x - xs[xs.length - 1];
      const dy = y - ys[ys.length - 1];
      const d = Math.hypot(dx, dy);
      L += d;
      if (ink) I += d;
      isInk.push(ink ? 1 : 0);
    }
    xs.push(x);
    ys.push(y);
    cum.push(L);
    inkCum.push(I);
  };
  const o = map([0, 0]);
  push(o[0], o[1], false);
  for (const s of strokes) {
    if (!s.length) continue;
    const a = map(s[0]);
    push(a[0], a[1], false);
    for (let i = 1; i < s.length; i++) {
      const p = map(s[i]);
      push(p[0], p[1], true);
    }
  }
  isInk.push(0);
  return { xs, ys, cum, inkCum, isInk, total: Math.max(L, 1e-6), inkTotal: Math.max(I, 1e-6) };
}

function PaperBase({ strokes, canvasW, canvasH, mode, maxHeight = 420, playKey = 0, travel = true, done, trail, pose }: Props) {
  const [boxW, setBoxW] = useState(0);
  const pad = mode === 'thumb' ? 2 : 14;
  const aspect = canvasH / canvasW;
  let w = Math.max(0, boxW - pad * 2);
  let h = w * aspect;
  if (h > maxHeight) {
    h = maxHeight;
    w = h / aspect;
  }
  const k = w / canvasW; // px per metre
  const sw = Math.max(1.1, Math.max(w, h) / 230);

  const geo = useMemo(() => {
    if (w <= 0) return null;
    const map = (p: Point): [number, number] => [pad + p[0] * k, pad + h - p[1] * k];
    const ink = Skia.PathBuilder.Make();
    for (const s of strokes) {
      s.forEach((p, i) => {
        const [x, y] = map(p);
        if (i === 0) ink.moveTo(x, y);
        else ink.lineTo(x, y);
      });
    }
    const trav = Skia.PathBuilder.Make();
    let prev: Point = [0, 0];
    for (const s of strokes) {
      if (!s.length) continue;
      const [x0, y0] = map(prev);
      const [x1, y1] = map(s[0]);
      trav.moveTo(x0, y0);
      trav.lineTo(x1, y1);
      prev = s[s.length - 1];
    }
    return { map, ink: ink.detach(), trav: trav.detach(), route: buildRoute(strokes, map) };
  }, [strokes, w, h, k, pad]);

  // ---------- reveal clock ----------
  const t = useSharedValue(mode === 'reveal' ? 0 : 1);
  useEffect(() => {
    if (mode !== 'reveal') return;
    t.value = 0;
    const d = Math.min(5200, 1600 + strokes.length * 110);
    t.value = withTiming(1, { duration: d, easing: Easing.inOut(Easing.quad) });
  }, [mode, playKey, strokes, t]);

  const route = geo?.route;
  const inkEnd = useDerivedValue(() => {
    if (!route) return 1;
    const s = t.value * route.total;
    const cum = route.cum;
    let lo = 0;
    let hi = cum.length - 1;
    while (lo < hi - 1) {
      const mid = (lo + hi) >> 1;
      if (cum[mid] <= s) lo = mid;
      else hi = mid;
    }
    const seg = cum[hi] - cum[lo];
    const f = seg > 0 ? (s - cum[lo]) / seg : 0;
    const inkDone = route.inkCum[lo] + (route.isInk[lo] ? f * seg : 0);
    return Math.min(1, inkDone / route.inkTotal);
  });
  const robot = useDerivedValue(() => {
    if (!route) return [{ translateX: -100 }, { translateY: -100 }, { rotate: 0 }];
    const s = t.value * route.total;
    const cum = route.cum;
    let lo = 0;
    let hi = cum.length - 1;
    while (lo < hi - 1) {
      const mid = (lo + hi) >> 1;
      if (cum[mid] <= s) lo = mid;
      else hi = mid;
    }
    const seg = cum[hi] - cum[lo];
    const f = seg > 0 ? (s - cum[lo]) / seg : 0;
    const x = route.xs[lo] + (route.xs[hi] - route.xs[lo]) * f;
    const y = route.ys[lo] + (route.ys[hi] - route.ys[lo]) * f;
    const a = Math.atan2(route.ys[hi] - route.ys[lo], route.xs[hi] - route.xs[lo]);
    return [{ translateX: x }, { translateY: y }, { rotate: a }];
  });
  const robotOpacity = useDerivedValue(() => Math.min(1, Math.max(0, (1 - t.value) / 0.04)));

  // ---------- live pose: glide between 5 Hz updates ----------
  const px = useSharedValue(-100);
  const py = useSharedValue(-100);
  const pa = useSharedValue(0);
  useEffect(() => {
    if (mode !== 'live' || !pose || !geo) return;
    const [x, y] = geo.map([pose.x, pose.y]);
    const target = -pose.theta; // screen y is flipped
    let delta = ((target - pa.value + Math.PI) % (2 * Math.PI)) - Math.PI;
    if (delta < -Math.PI) delta += 2 * Math.PI;
    const first = px.value < -50;
    const cfg = { duration: first ? 0 : 230, easing: Easing.out(Easing.quad) };
    px.value = withTiming(x, cfg);
    py.value = withTiming(y, cfg);
    pa.value = withTiming(pa.value + delta, cfg);
  }, [mode, pose, geo, px, py, pa]);
  const liveRobot = useDerivedValue(() => [{ translateX: px.value }, { translateY: py.value }, { rotate: pa.value }]);

  const donePath = useMemo(() => {
    if (mode !== 'live' || !done || !geo) return null;
    const p = Skia.PathBuilder.Make();
    strokes.forEach((s, si) => {
      if (si > done.strokeIndex) return;
      const n = si < done.strokeIndex ? s.length : Math.min(done.pointIndex + 1, s.length);
      for (let i = 0; i < n; i++) {
        const [x, y] = geo.map(s[i]);
        if (i === 0) p.moveTo(x, y);
        else p.lineTo(x, y);
      }
    });
    return p.detach();
  }, [mode, done, geo, strokes]);

  const trailPath = useMemo(() => {
    if (mode !== 'live' || !trail || !geo) return null;
    const p = Skia.PathBuilder.Make();
    for (const seg of trail) {
      seg.forEach((pt, i) => {
        const [x, y] = geo.map(pt);
        if (i === 0) p.moveTo(x, y);
        else p.lineTo(x, y);
      });
    }
    return p.detach();
  }, [mode, trail, geo]);

  const onLayout = (e: LayoutChangeEvent) => setBoxW(e.nativeEvent.layout.width);
  const cw = w + pad * 2;
  const ch = h + pad * 2;
  const sheet = rrect(rect(pad, pad, w, h), mode === 'thumb' ? 3 : 8, mode === 'thumb' ? 3 : 8);
  const mk = Math.max(7, Math.max(w, h) / 30); // robot marker size

  return (
    <View style={{ width: '100%', alignItems: 'center' }} onLayout={onLayout}>
      {geo && w > 0 ? (
        <Canvas style={{ width: cw, height: ch }}>
          {/* paper with a soft drop shadow */}
          <RoundedRect rect={sheet} color={C.paper}>
            {mode !== 'thumb' ? <Shadow dx={0} dy={8} blur={14} color="rgba(0,0,0,0.6)" shadowOnly={false} /> : null}
          </RoundedRect>
          <RoundedRect rect={sheet}>
            <LinearGradient start={vec(pad, pad)} end={vec(pad + w, pad + h)} colors={['rgba(255,255,255,0.5)', 'rgba(222,214,196,0.35)']} />
          </RoundedRect>

          {mode !== 'thumb' ? <Circle cx={pad} cy={pad + h} r={sw * 1.8} color={alpha(C.accent, 0.9)} /> : null}

          {travel && mode !== 'thumb' ? (
            <Path path={geo.trav} style="stroke" strokeWidth={sw * 0.7} strokeCap="round" color={alpha(C.accent, mode === 'live' ? 0.3 : 0.45)}>
              <DashPathEffect intervals={[sw * 0.1, sw * 2.6]} />
            </Path>
          ) : null}

          {mode === 'live' ? (
            <>
              <Path path={geo.ink} style="stroke" strokeWidth={sw * 0.8} strokeCap="round" strokeJoin="round" color="rgba(22,21,31,0.26)">
                <DashPathEffect intervals={[sw * 2.4, sw * 2]} />
              </Path>
              {donePath ? <Path path={donePath} style="stroke" strokeWidth={sw} strokeCap="round" strokeJoin="round" color={C.ink} /> : null}
              {trailPath ? <Path path={trailPath} style="stroke" strokeWidth={sw * 0.55} strokeCap="round" strokeJoin="round" color={alpha(C.accent, 0.9)} /> : null}
              {pose ? <Robot transform={liveRobot} size={mk} penDown={pose.penDown} /> : null}
            </>
          ) : (
            <Path
              path={geo.ink}
              style="stroke"
              strokeWidth={mode === 'thumb' ? Math.max(1, sw * 0.9) : sw}
              strokeCap="round"
              strokeJoin="round"
              color={C.ink}
              end={mode === 'reveal' ? inkEnd : 1}
            />
          )}

          {mode === 'reveal' ? (
            <Group opacity={robotOpacity}>
              <Robot transform={robot} size={mk} penDown />
            </Group>
          ) : null}
        </Canvas>
      ) : null}
    </View>
  );
}

/** A tiny glass robot seen from above: a luminous disc with a heading notch. */
function Robot({ transform, size, penDown }: { transform: any; size: number; penDown: boolean }) {
  const s = size;
  const notch = useMemo(() => {
    const p = Skia.PathBuilder.Make();
    p.moveTo(s * 0.95, 0);
    p.lineTo(s * 0.35, -s * 0.38);
    p.lineTo(s * 0.35, s * 0.38);
    p.close();
    return p.detach();
  }, [s]);
  return (
    <Group transform={transform}>
      <Circle cx={0} cy={0} r={s * 1.6} color={alpha(C.accent, 0.28)}>
        <BlurMask blur={s * 0.6} style="normal" />
      </Circle>
      <Circle cx={0} cy={0} r={s * 0.62}>
        <LinearGradient start={vec(-s, -s)} end={vec(s, s)} colors={[C.accentHi, C.accent, C.accentDeep]} />
      </Circle>
      <Circle cx={0} cy={0} r={s * 0.62} style="stroke" strokeWidth={1} color="rgba(255,255,255,0.75)" />
      <Path path={notch} color="#FFFFFF" />
      <Circle cx={-s * 0.2} cy={-s * 0.22} r={s * 0.16} color="rgba(255,255,255,0.8)">
        <BlurMask blur={s * 0.08} style="normal" />
      </Circle>
      <Circle cx={0} cy={0} r={s * 0.16} color={penDown ? C.ink : '#FFFFFF'} />
    </Group>
  );
}

export const Paper = memo(PaperBase);
