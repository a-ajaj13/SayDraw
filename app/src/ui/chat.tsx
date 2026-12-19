// Chat pieces: bubbles, chips, the live "thinking" card and the reveal card.

import { Canvas, Path, Skia } from '@shopify/react-native-skia';
import { Fragment, memo, useEffect, useMemo, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { useMarkdown } from 'react-native-marked';
import Animated, {
  Easing,
  FadeIn,
  FadeInDown,
  LinearTransition,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withTiming,
} from 'react-native-reanimated';

import type { Proposal } from '../lib/api';
import { fmtLen } from '../lib/geometry';
import type { Outcome } from '../store/chat';
import { useRobot } from '../store/robot';
import { useSettings } from '../store/settings';
import { alpha, C, F } from '../theme';
import { Button, Chip, Press } from './controls';
import { GlassIcon } from './Glass';
import { Paper } from './Paper';

const ARABIC = /[\u0600-\u06FF\u0750-\u077F]/;
const rtl = (t: string) => ARABIC.test(t);

// ---------- bubbles ----------

function Markdown({ text }: { text: string }) {
  const r = rtl(text);
  const base = { color: 'rgba(255,255,255,0.92)', fontFamily: F.regular, fontSize: 16, lineHeight: 24, ...(r ? { textAlign: 'right' as const, writingDirection: 'rtl' as const } : null) };
  const nodes = useMarkdown(text, {
    colorScheme: 'dark',
    styles: {
      text: base,
      li: base,
      paragraph: { paddingVertical: 2, backgroundColor: 'transparent' },
      strong: { fontFamily: F.semibold, color: C.text },
      em: { fontStyle: 'italic' },
      link: { color: C.accentHi },
      codespan: { fontFamily: F.mono, fontSize: 14, color: C.accentHi, backgroundColor: 'transparent' },
      code: { backgroundColor: C.surface, borderRadius: 14, padding: 12 },
      h1: { color: C.text, fontFamily: F.semibold, fontSize: 20 },
      h2: { color: C.text, fontFamily: F.semibold, fontSize: 18 },
      h3: { color: C.text, fontFamily: F.semibold, fontSize: 16 },
      blockquote: { borderLeftColor: C.accent, borderLeftWidth: 2, paddingLeft: 10, backgroundColor: 'transparent' },
    },
    theme: { colors: { text: C.text, link: C.accentHi, code: C.surface, border: C.hair } },
  });
  return (
    <View>
      {nodes.map((n, i) => (
        <Fragment key={i}>{n}</Fragment>
      ))}
    </View>
  );
}

export const Bubble = memo(function Bubble({ role, text, pending }: { role: 'user' | 'assistant'; text: string; pending?: boolean }) {
  if (role === 'user') {
    const r = rtl(text);
    return (
      <Animated.View entering={FadeInDown.duration(260).easing(Easing.out(Easing.cubic))} style={[styles.userRow, pending && { opacity: 0.65 }]}>
        <View style={styles.userBubble}>
          <Text style={[styles.userText, r && { writingDirection: 'rtl', textAlign: 'right' }]}>{text}</Text>
        </View>
      </Animated.View>
    );
  }
  return (
    <Animated.View entering={FadeIn.duration(320)} style={styles.botRow}>
      <Markdown text={text} />
    </Animated.View>
  );
});

export function Chips({ items, onPick, extra }: { items: string[]; onPick: (t: string) => void; extra?: { label: string; onPress: () => void } }) {
  if (!items.length && !extra) return null;
  return (
    <Animated.View entering={FadeInDown.delay(120).duration(280)}>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips}>
        {items.map((s) => (
          <Chip key={s} label={s} onPress={() => onPick(s)} />
        ))}
        {extra ? <Chip label={extra.label} icon="pen" onPress={extra.onPress} /> : null}
      </ScrollView>
    </Animated.View>
  );
}

// ---------- typing dots (fast interview replies) ----------

function Dot({ delay }: { delay: number }) {
  const o = useSharedValue(0.25);
  useEffect(() => {
    o.value = withDelay(delay, withRepeat(withSequence(withTiming(1, { duration: 380 }), withTiming(0.25, { duration: 380 })), -1));
  }, [o, delay]);
  const a = useAnimatedStyle(() => ({ opacity: o.value, transform: [{ scale: 0.8 + o.value * 0.25 }] }));
  return <Animated.View style={[styles.dot, a]} />;
}

export function Typing() {
  return (
    <Animated.View entering={FadeIn.duration(200)} style={styles.typing}>
      <Dot delay={0} />
      <Dot delay={140} />
      <Dot delay={280} />
    </Animated.View>
  );
}

// ---------- thinking card ----------

const PENCIL = Skia.Path.MakeFromSVGString('M4 30 C 10 10, 18 10, 22 22 S 34 34, 40 12')!;

function PencilScribble() {
  const e = useSharedValue(0);
  useEffect(() => {
    e.value = withRepeat(withTiming(1, { duration: 1500, easing: Easing.inOut(Easing.cubic) }), -1, false);
  }, [e]);
  return (
    <Canvas style={{ width: 44, height: 40 }}>
      <Path path={PENCIL} style="stroke" strokeWidth={2.4} strokeCap="round" color={alpha(C.accentHi, 0.25)} />
      <Path path={PENCIL} style="stroke" strokeWidth={2.4} strokeCap="round" color={C.accentHi} end={e} />
    </Canvas>
  );
}

const STEPS = ['Planning', 'Sketching', 'Checking it fits your paper'];
const STAGE_INDEX: Record<string, number> = { planning: 0, sketching: 1, fixing: 1, checking: 2 };

export const GEN_STAGES = new Set(['planning', 'sketching', 'checking', 'fixing']);

export function ThinkingCard({ brief, stage, since }: { brief: string | null; stage: string; since: number }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  const at = STAGE_INDEX[stage] ?? 0;
  const secs = Math.max(0, Math.floor((now - since) / 1000));

  return (
    <Animated.View entering={FadeInDown.duration(320).easing(Easing.out(Easing.cubic))} layout={LinearTransition.duration(260)} style={styles.card}>
      <View style={styles.thinkHead}>
        <PencilScribble />
        <Text style={styles.brief} numberOfLines={3}>
          {brief ?? 'Planning your drawing'}
        </Text>
        <Text style={styles.timer}>{`${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}`}</Text>
      </View>
      <View style={{ gap: 10, marginTop: 4 }}>
        {STEPS.map((label, i) => {
          const state = i < at ? 'done' : i === at ? 'now' : 'todo';
          const text = i === 1 && stage === 'fixing' ? 'Fixing a detail' : label;
          return (
            <View key={label} style={styles.step}>
              {state === 'done' ? (
                <GlassIcon name="check" size={22} tint={C.ok} glow={0.6} />
              ) : (
                <View style={[styles.stepDot, state === 'now' && { backgroundColor: C.accent, shadowColor: C.accent, shadowOpacity: 1, shadowRadius: 8, elevation: 4 }]} />
              )}
              <Text style={[styles.stepText, state === 'todo' && { color: C.text3 }, state === 'done' && { color: C.text2 }]}>
                {text}
                {state === 'now' ? '…' : ''}
              </Text>
            </View>
          );
        })}
      </View>
    </Animated.View>
  );
}

// ---------- reveal card ----------

type RevealProps = {
  proposal: Proposal;
  suggestions: string[];
  busy: 'approve' | 'reject' | null;
  onApprove: () => void;
  onPick: (t: string) => void;
  onChange: () => void;
  onDiscard: () => void;
};

export function RevealCard({ proposal: p, suggestions, busy, onApprove, onPick, onChange, onDiscard }: RevealProps) {
  const [play, setPlay] = useState(0);
  const travel = useSettings((s) => s.showTravel);
  const robotOn = useRobot((s) => s.robotConnected && s.link === 'online');
  const stats = useMemo(() => {
    const parts = [];
    if (p.est_minutes) parts.push(`~${p.est_minutes} min`);
    parts.push(`${p.stroke_count} strokes`);
    parts.push(fmtLen(p.draw_length_m));
    return parts.join('  ·  ');
  }, [p]);

  return (
    <Animated.View entering={FadeInDown.duration(380).easing(Easing.out(Easing.cubic))} layout={LinearTransition.duration(280)} style={[styles.card, { paddingHorizontal: 10 }]}>
      <Paper strokes={p.strokes} canvasW={p.canvas_width} canvasH={p.canvas_height} mode="reveal" playKey={play} travel={travel} maxHeight={380} />
      <View style={styles.revealHead}>
        <View style={{ flex: 1 }}>
          <Text style={styles.title} numberOfLines={1}>
            {p.title || 'Your drawing'}
          </Text>
          <Text style={styles.stats}>{stats}</Text>
        </View>
        <Press onPress={() => setPlay((v) => v + 1)}>
          <GlassIcon name="redo" size={36} />
        </Press>
        <Press onPress={onDiscard} disabled={!!busy}>
          <GlassIcon name="close" size={36} tint={C.danger} glow={0.25} />
        </Press>
      </View>
      <View style={{ paddingHorizontal: 4 }}>
        <Button label={robotOn ? 'Draw it' : 'Draw it (robot offline)'} tone="accent" onPress={onApprove} loading={busy === 'approve'} disabled={busy === 'reject'} />
      </View>
      <Chips items={suggestions} onPick={onPick} extra={{ label: 'Change…', onPress: onChange }} />
    </Animated.View>
  );
}

const OUTCOME: Record<Exclude<Outcome, 'pending'>, { label: string; color: string }> = {
  sent: { label: 'Sent to the robot', color: C.ok },
  rejected: { label: 'Discarded', color: C.text3 },
  replaced: { label: 'Revised', color: C.accentHi },
};

export function PastRow({ proposal: p, outcome }: { proposal: Proposal; outcome: Exclude<Outcome, 'pending'> }) {
  const o = OUTCOME[outcome];
  return (
    <Animated.View entering={FadeIn.duration(250)} style={styles.past}>
      <View style={{ width: 34 }}>
        <Paper strokes={p.strokes} canvasW={p.canvas_width} canvasH={p.canvas_height} mode="thumb" maxHeight={42} />
      </View>
      <Text style={styles.pastTitle} numberOfLines={1}>
        {p.title || 'Drawing'}
      </Text>
      <Text style={[styles.pastState, { color: o.color }]}>{o.label}</Text>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  userRow: { alignItems: 'flex-end', marginVertical: 8, paddingLeft: 56 },
  userBubble: { backgroundColor: 'rgba(255,255,255,0.09)', borderRadius: 22, paddingHorizontal: 16, paddingVertical: 11 },
  userText: { color: C.text, fontFamily: F.regular, fontSize: 16, lineHeight: 22 },
  botRow: { marginVertical: 8, paddingRight: 8 },
  chips: { gap: 8, paddingVertical: 6, paddingRight: 16 },
  typing: { flexDirection: 'row', gap: 6, paddingVertical: 14 },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: C.text },
  card: {
    marginVertical: 10,
    padding: 16,
    gap: 14,
    borderRadius: 26,
    backgroundColor: 'rgba(255,255,255,0.05)',
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.hairHi,
  },
  thinkHead: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  brief: { flex: 1, color: C.text, fontFamily: F.medium, fontSize: 15.5, lineHeight: 21 },
  timer: { color: C.text3, fontFamily: F.mono, fontSize: 13 },
  step: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 22 },
  stepDot: { width: 10, height: 10, borderRadius: 5, marginHorizontal: 6, backgroundColor: 'rgba(255,255,255,0.18)' },
  stepText: { color: C.text, fontFamily: F.regular, fontSize: 14.5 },
  revealHead: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 6 },
  title: { color: C.text, fontFamily: F.semibold, fontSize: 19 },
  stats: { color: C.text2, fontFamily: F.regular, fontSize: 13.5, marginTop: 3 },
  past: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 6 },
  pastTitle: { flex: 1, color: C.text2, fontFamily: F.medium, fontSize: 14 },
  pastState: { fontFamily: F.medium, fontSize: 13 },
});
