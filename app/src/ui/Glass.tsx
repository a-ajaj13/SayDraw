// Real glass, drawn on the GPU with Skia: translucent body, coloured inner light,
// a blurred specular highlight, a light-catching rim and a glowing glyph.

import {
  BlurMask,
  Canvas,
  Circle,
  Group,
  LinearGradient,
  Oval,
  Path,
  RadialGradient,
  RoundedRect,
  Shadow,
  Skia,
  rrect,
  rect,
  vec,
} from '@shopify/react-native-skia';
import { memo, useEffect, useMemo } from 'react';
import { type StyleProp, View, type ViewStyle } from 'react-native';
import {
  Easing,
  type SharedValue,
  useDerivedValue,
  useSharedValue,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';

import { alpha, C } from '../theme';
import { GLYPHS, type GlyphName } from './glyphs';

const pathCache = new Map<string, ReturnType<typeof Skia.Path.MakeFromSVGString>>();
function glyphPath(name: GlyphName) {
  if (!pathCache.has(name)) pathCache.set(name, Skia.Path.MakeFromSVGString(GLYPHS[name].d));
  return pathCache.get(name)!;
}

type GlassIconProps = {
  name: GlyphName;
  size?: number;
  tint?: string; // #RRGGBB
  shape?: 'circle' | 'squircle';
  glyphColor?: string;
  glow?: number; // 0..1 inner light strength
  style?: StyleProp<ViewStyle>;
};

/** A glass bead/tile with a glyph inside. Static, so it costs one GPU draw. */
export const GlassIcon = memo(function GlassIcon({
  name,
  size = 40,
  tint = C.accent,
  shape = 'circle',
  glyphColor = '#FFFFFF',
  glow = 0.55,
  style,
}: GlassIconProps) {
  const r = shape === 'circle' ? size / 2 : size * 0.32;
  const g = GLYPHS[name];
  const gs = size * 0.5;
  const k = gs / 24;
  const off = (size - gs) / 2;
  const box = rrect(rect(0.5, 0.5, size - 1, size - 1), r, r);

  return (
    <View style={[{ width: size, height: size }, style]} pointerEvents="none">
      <Canvas style={{ width: size, height: size }}>
        {/* body: clear glass, a little brighter at the top */}
        <RoundedRect rect={box}>
          <LinearGradient start={vec(0, 0)} end={vec(0, size)} colors={['rgba(255,255,255,0.15)', 'rgba(255,255,255,0.035)']} />
        </RoundedRect>
        <Group clip={box}>
          {/* coloured light pooling at the bottom, like light through tinted glass */}
          <Circle cx={size / 2} cy={size * 1.08} r={size * 0.78}>
            <RadialGradient c={vec(size / 2, size * 1.08)} r={size * 0.78} colors={[alpha(tint, 0.75 * glow), alpha(tint, 0)]} />
          </Circle>
          {/* specular highlight */}
          <Oval rect={rect(size * 0.14, -size * 0.22, size * 0.72, size * 0.52)} color="rgba(255,255,255,0.30)">
            <BlurMask blur={size * 0.09} style="normal" />
          </Oval>
        </Group>
        {/* rim: catches light top-left, fades, picks up a little at the bottom */}
        <RoundedRect rect={box} style="stroke" strokeWidth={1}>
          <LinearGradient
            start={vec(0, 0)}
            end={vec(size, size)}
            colors={['rgba(255,255,255,0.65)', 'rgba(255,255,255,0.10)', alpha(tint, 0.45)]}
          />
        </RoundedRect>
        {/* glyph with a soft coloured glow */}
        <Group transform={[{ translateX: off }, { translateY: off }, { scale: k }]}>
          <Path
            path={glyphPath(name)!}
            style={g.fill ? 'fill' : 'stroke'}
            strokeWidth={1.9}
            strokeCap="round"
            strokeJoin="round"
            color={glyphColor}
          >
            <Shadow dx={0} dy={0} blur={2.2} color={alpha(tint, 0.9)} />
          </Path>
        </Group>
      </Canvas>
    </View>
  );
});

type OrbProps = { size?: number; level?: SharedValue<number>; tint?: string };

/** The voice orb: a luminous glass sphere that breathes and swells with your voice. */
export function GlassOrb({ size = 150, level, tint = C.accent }: OrbProps) {
  const idle = useSharedValue(0);
  useEffect(() => {
    idle.value = withRepeat(withTiming(1, { duration: 2600, easing: Easing.inOut(Easing.sin) }), -1, true);
  }, [idle]);

  const c = size / 2;
  const R = size * 0.34;
  const transform = useDerivedValue(() => {
    const v = level ? level.value : 0;
    const s = 1 + idle.value * 0.04 + v * 0.16;
    return [{ translateX: c }, { translateY: c }, { scale: s }, { translateX: -c }, { translateY: -c }];
  });
  const hx = useDerivedValue(() => c - R * 0.32 + idle.value * R * 0.12);
  const hy = useDerivedValue(() => c - R * 0.42 + idle.value * R * 0.06);
  const haloR = useDerivedValue(() => R * (1.55 + (level ? level.value : 0) * 0.35));

  return (
    <Canvas style={{ width: size, height: size }}>
      <Group transform={transform}>
        {/* halo */}
        <Circle cx={c} cy={c} r={haloR}>
          <RadialGradient c={vec(c, c)} r={R * 1.9} colors={[alpha(tint, 0.55), alpha(tint, 0)]} />
        </Circle>
        {/* sphere */}
        <Circle cx={c} cy={c} r={R}>
          <RadialGradient
            c={vec(c - R * 0.3, c - R * 0.35)}
            r={R * 1.5}
            colors={[alpha(C.accentHi, 1), alpha(tint, 1), alpha(C.accentDeep, 1)]}
            positions={[0, 0.45, 1]}
          />
        </Circle>
        {/* inner caustic at the bottom */}
        <Oval rect={rect(c - R * 0.55, c + R * 0.25, R * 1.1, R * 0.55)} color="rgba(190,205,255,0.35)">
          <BlurMask blur={R * 0.22} style="normal" />
        </Oval>
        {/* specular */}
        <Circle cx={hx} cy={hy} r={R * 0.22} color="rgba(255,255,255,0.95)">
          <BlurMask blur={R * 0.12} style="normal" />
        </Circle>
        {/* rim light */}
        <Circle cx={c} cy={c} r={R - 0.5} style="stroke" strokeWidth={1.2}>
          <LinearGradient start={vec(c - R, c - R)} end={vec(c + R, c + R)} colors={['rgba(255,255,255,0.7)', 'rgba(255,255,255,0.05)', 'rgba(255,255,255,0.3)']} />
        </Circle>
      </Group>
    </Canvas>
  );
}

type PillProps = { width: number; height: number; tint?: string; strong?: boolean };

/** A glass slab used behind buttons and cards (drawn, so the edge light is real). */
export const GlassSlab = memo(function GlassSlab({ width, height, tint, strong }: PillProps) {
  const r = Math.min(height / 2, 28);
  const box = useMemo(() => rrect(rect(0.5, 0.5, width - 1, height - 1), r, r), [width, height, r]);
  if (width <= 0 || height <= 0) return null;
  return (
    <Canvas style={{ position: 'absolute', left: 0, top: 0, width, height }} pointerEvents="none">
      <RoundedRect rect={box}>
        <LinearGradient
          start={vec(0, 0)}
          end={vec(0, height)}
          colors={
            tint
              ? [alpha(tint, strong ? 0.95 : 0.4), alpha(tint, strong ? 0.75 : 0.18)]
              : ['rgba(255,255,255,0.11)', 'rgba(255,255,255,0.04)']
          }
        />
      </RoundedRect>
      <Group clip={box}>
        <Oval rect={rect(width * 0.08, -height * 0.7, width * 0.84, height * 1.05)} color={`rgba(255,255,255,${strong ? 0.28 : 0.14})`}>
          <BlurMask blur={height * 0.35} style="normal" />
        </Oval>
      </Group>
      <RoundedRect rect={box} style="stroke" strokeWidth={1}>
        <LinearGradient
          start={vec(0, 0)}
          end={vec(width * 0.4, height)}
          colors={['rgba(255,255,255,0.55)', 'rgba(255,255,255,0.08)', tint ? alpha(tint, 0.5) : 'rgba(255,255,255,0.14)']}
        />
      </RoundedRect>
    </Canvas>
  );
});
