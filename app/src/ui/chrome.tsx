// Small chrome: robot status pill, "now drawing" bar, toasts, progress ring.

import { useRouter } from 'expo-router';
import { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Animated, {
  FadeInDown,
  FadeInUp,
  FadeOut,
  FadeOutDown,
  useAnimatedStyle,
  useSharedValue,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Svg, { Circle } from 'react-native-svg';

import { useRobot } from '../store/robot';
import { useSettings } from '../store/settings';
import { useToast } from '../store/toast';
import { C, F } from '../theme';
import { Press } from './controls';
import { GlassIcon } from './Glass';

export function useStatus() {
  const link = useRobot((s) => s.link);
  const robot = useRobot((s) => s.robotConnected);
  const drawing = useRobot((s) => s.drawing);
  const progress = useRobot((s) => s.feedback?.progress ?? 0);
  const url = useSettings((s) => s.backendUrl);
  if (!url || link === 'idle' || link === 'connecting') return { label: 'Connecting', color: C.warn, pulse: true };
  if (link === 'offline') return { label: 'Offline', color: C.danger, pulse: false };
  if (!robot) return { label: 'No robot', color: C.warn, pulse: false };
  if (drawing) return { label: `${Math.round(progress * 100)}%`, color: C.accent, pulse: true };
  return { label: 'Ready', color: C.ok, pulse: false };
}

function Pulse({ color, on }: { color: string; on: boolean }) {
  const t = useSharedValue(0);
  useEffect(() => {
    t.value = on ? withRepeat(withTiming(1, { duration: 1400 }), -1, false) : 0;
  }, [on, t]);
  const ring = useAnimatedStyle(() => ({ opacity: on ? 0.6 * (1 - t.value) : 0, transform: [{ scale: 1 + t.value * 1.8 }] }));
  return (
    <View style={{ width: 16, height: 16, alignItems: 'center', justifyContent: 'center' }}>
      <Animated.View style={[styles.dot, { backgroundColor: color }, ring, { position: 'absolute' }]} />
      <View style={[styles.dot, { backgroundColor: color, shadowColor: color, shadowOpacity: 1, shadowRadius: 6, elevation: 3 }]} />
    </View>
  );
}

export function StatusPill() {
  const router = useRouter();
  const s = useStatus();
  return (
    <Press onPress={() => router.navigate(s.label === 'Offline' ? '/settings' : '/live')} style={styles.pill}>
      <Pulse color={s.color} on={s.pulse} />
      <Text style={styles.pillText}>{s.label}</Text>
    </Press>
  );
}

export function Ring({ progress, size = 30, stroke = 3, color = C.accent }: { progress: number; size?: number; stroke?: number; color?: string }) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const p = Math.min(1, Math.max(0, progress));
  return (
    <Svg width={size} height={size}>
      <Circle cx={size / 2} cy={size / 2} r={r} stroke="rgba(255,255,255,0.12)" strokeWidth={stroke} fill="none" />
      <Circle
        cx={size / 2}
        cy={size / 2}
        r={r}
        stroke={color}
        strokeWidth={stroke}
        fill="none"
        strokeLinecap="round"
        strokeDasharray={`${c} ${c}`}
        strokeDashoffset={c * (1 - p)}
        transform={`rotate(-90 ${size / 2} ${size / 2})`}
      />
    </Svg>
  );
}

export function LiveBar() {
  const router = useRouter();
  const drawing = useRobot((s) => s.drawing);
  const progress = useRobot((s) => s.feedback?.progress ?? 0);
  if (!drawing) return null;
  return (
    <Animated.View entering={FadeInDown.duration(260)} exiting={FadeOutDown.duration(200)} style={{ marginBottom: 8 }}>
      <Press onPress={() => router.navigate('/live')} style={styles.live}>
        <Ring progress={progress} />
        <Text style={styles.liveText}>Drawing</Text>
        <Text style={styles.livePct}>{Math.round(progress * 100)}%</Text>
        <GlassIcon name="live" size={30} glow={0.4} />
      </Press>
    </Animated.View>
  );
}

const TONE = { info: C.accent, ok: C.ok, warn: C.warn, error: C.danger } as const;

export function Toaster() {
  const toasts = useToast((s) => s.toasts);
  const dismiss = useToast((s) => s.dismiss);
  const insets = useSafeAreaInsets();
  return (
    <View pointerEvents="box-none" style={[styles.toasts, { top: insets.top + 60 }]}>
      {toasts.map((t) => (
        <Animated.View key={t.id} entering={FadeInUp.springify().damping(16)} exiting={FadeOut.duration(180)}>
          <Press onPress={() => dismiss(t.id)} feel={null} style={styles.toast}>
            <View style={[styles.dot, { backgroundColor: TONE[t.tone] }]} />
            <Text style={styles.toastText}>{t.text}</Text>
          </Press>
        </Animated.View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  dot: { width: 8, height: 8, borderRadius: 4 },
  pill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    height: 36,
    paddingLeft: 8,
    paddingRight: 13,
    borderRadius: 18,
    backgroundColor: C.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.hairHi,
  },
  pillText: { color: C.text2, fontFamily: F.medium, fontSize: 13 },
  live: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    height: 48,
    paddingLeft: 10,
    paddingRight: 8,
    borderRadius: 24,
    backgroundColor: 'rgba(111,134,255,0.16)',
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: 'rgba(169,184,255,0.5)',
  },
  liveText: { flex: 1, color: C.text, fontFamily: F.medium, fontSize: 15 },
  livePct: { color: C.accentHi, fontFamily: F.mono, fontSize: 14 },
  toasts: { position: 'absolute', left: 16, right: 16, gap: 8 },
  toast: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 13,
    paddingHorizontal: 16,
    borderRadius: 20,
    backgroundColor: 'rgba(36,36,40,0.97)',
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.hairHi,
  },
  toastText: { flex: 1, color: C.text, fontFamily: F.medium, fontSize: 14, lineHeight: 19 },
});
