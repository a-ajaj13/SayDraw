// Touch primitives. Press feedback runs on the UI thread (Reanimated), so it never stutters.

import { type ReactNode, useState } from 'react';
import { ActivityIndicator, Pressable, type StyleProp, StyleSheet, Text, View, type ViewStyle } from 'react-native';
import Animated, { useAnimatedStyle, useSharedValue, withSpring, withTiming } from 'react-native-reanimated';

import { haptic } from '../lib/haptics';
import { C, F } from '../theme';
import { GlassIcon, GlassSlab } from './Glass';
import type { GlyphName } from './glyphs';

type PressProps = {
  onPress?: () => void;
  onLongPress?: () => void;
  disabled?: boolean;
  feel?: keyof typeof haptic | null;
  style?: StyleProp<ViewStyle>;
  children: ReactNode;
  hitSlop?: number;
};

export function Press({ onPress, onLongPress, disabled, feel = 'tap', style, children, hitSlop = 6 }: PressProps) {
  const s = useSharedValue(1);
  const a = useAnimatedStyle(() => ({ transform: [{ scale: s.value }] }));
  return (
    <Pressable
      hitSlop={hitSlop}
      disabled={disabled}
      onPressIn={() => {
        s.value = withTiming(0.94, { duration: 90 });
      }}
      onPressOut={() => {
        s.value = withSpring(1, { damping: 14, stiffness: 260 });
      }}
      onPress={() => {
        if (feel) haptic[feel]();
        onPress?.();
      }}
      onLongPress={onLongPress}
    >
      <Animated.View style={[style, a, disabled && { opacity: 0.4 }]}>{children}</Animated.View>
    </Pressable>
  );
}

export function IconButton({ name, onPress, size = 42, tint, disabled }: { name: GlyphName; onPress?: () => void; size?: number; tint?: string; disabled?: boolean }) {
  return (
    <Press onPress={onPress} disabled={disabled}>
      <GlassIcon name={name} size={size} tint={tint} />
    </Press>
  );
}

type ButtonProps = {
  label: string;
  onPress?: () => void;
  tone?: 'accent' | 'glass' | 'danger';
  loading?: boolean;
  disabled?: boolean;
  height?: number;
  style?: StyleProp<ViewStyle>;
};

export function Button({ label, onPress, tone = 'glass', loading, disabled, height = 54, style }: ButtonProps) {
  const [w, setW] = useState(0);
  const tint = tone === 'accent' ? C.accent : tone === 'danger' ? C.danger : undefined;
  return (
    <Press onPress={onPress} disabled={disabled || loading} feel={tone === 'glass' ? 'tap' : 'press'} style={style}>
      <View
        onLayout={(e) => setW(e.nativeEvent.layout.width)}
        style={[styles.btn, { height, borderRadius: height / 2 }, tint && { shadowColor: tint, shadowOpacity: 0.6, shadowRadius: 18, elevation: 10 }]}
      >
        <GlassSlab width={w} height={height} tint={tint} strong={!!tint} />
        {loading ? <ActivityIndicator color="#fff" /> : <Text style={styles.btnText}>{label}</Text>}
      </View>
    </Press>
  );
}

export function Chip({ label, onPress, active, icon }: { label: string; onPress?: () => void; active?: boolean; icon?: GlyphName }) {
  return (
    <Press onPress={onPress} feel="select">
      <View style={[styles.chip, active && styles.chipActive]}>
        {icon ? <GlassIcon name={icon} size={20} glow={0.2} /> : null}
        <Text style={[styles.chipText, active && { color: C.text }]} numberOfLines={1}>
          {label}
        </Text>
      </View>
    </Press>
  );
}

const styles = StyleSheet.create({
  btn: { alignItems: 'center', justifyContent: 'center', overflow: 'visible' },
  btnText: { color: C.text, fontFamily: F.semibold, fontSize: 16, letterSpacing: 0.1 },
  chip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    height: 38,
    paddingHorizontal: 15,
    borderRadius: 19,
    backgroundColor: C.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.hairHi,
  },
  chipActive: { backgroundColor: 'rgba(111,134,255,0.28)', borderColor: 'rgba(169,184,255,0.7)' },
  chipText: { color: 'rgba(255,255,255,0.82)', fontFamily: F.medium, fontSize: 14 },
});
