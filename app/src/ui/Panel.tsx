// The frosted full-screen menu. The app behind blurs in place first, then the menu appears on it;
// closing slides the menu away while the world comes back into focus. Swipe from the left edge to open.

import { BlurView } from 'expo-blur';
import { useRouter } from 'expo-router';
import { type ComponentRef, type RefObject, useEffect } from 'react';
import { Alert, BackHandler, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { GestureDetector, usePanGesture } from 'react-native-gesture-handler';
import Animated, { interpolate, useAnimatedStyle } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { scheduleOnRN } from 'react-native-worklets';

import { ApiError, api } from '../lib/api';
import { useChat } from '../store/chat';
import { type Drawing, useGallery } from '../store/gallery';
import { useSettings } from '../store/settings';
import { toast } from '../store/toast';
import { closePanel, hidePanel, openPanel, panelBlur, panelContent, useUi } from '../store/ui';
import { C, F } from '../theme';
import { Press } from './controls';
import { GlassIcon, GlassSlab } from './Glass';
import type { GlyphName } from './glyphs';
import { Paper } from './Paper';

const DRAG = 280;

function ago(t: number) {
  const m = Math.round((Date.now() - t) / 60000);
  if (m < 1) return 'now';
  if (m < 60) return `${m} min`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h`;
  return `${Math.round(h / 24)} d`;
}

function NavRow({ icon, label, onPress }: { icon: GlyphName; label: string; onPress: () => void }) {
  return (
    <Press onPress={onPress} style={styles.nav}>
      <GlassIcon name={icon} size={40} />
      <Text style={styles.navText}>{label}</Text>
    </Press>
  );
}

function DrawingRow({ d }: { d: Drawing }) {
  const again = () =>
    Alert.alert(d.title, 'Draw it again?', [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Draw',
        onPress: async () => {
          try {
            await api.draw(useSettings.getState().backendUrl, d);
            hidePanel();
          } catch (e) {
            toast((e as ApiError).message, 'error');
          }
        },
      },
    ]);
  return (
    <Press onPress={again} onLongPress={() => useGallery.getState().remove(d.id)} feel="select" style={styles.drawing}>
      <View style={{ width: 38 }}>
        <Paper strokes={d.strokes} canvasW={d.canvas_width} canvasH={d.canvas_height} mode="thumb" maxHeight={46} />
      </View>
      <Text style={styles.drawingTitle} numberOfLines={1}>
        {d.title}
      </Text>
      <Text style={styles.drawingAgo}>{ago(d.at)}</Text>
    </Press>
  );
}

export function Panel({ target }: { target: RefObject<ComponentRef<typeof View> | null> }) {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const open = useUi((s) => s.panelOpen);
  const items = useGallery((s) => s.items);

  useEffect(() => {
    if (!open) return;
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      hidePanel();
      return true;
    });
    return () => sub.remove();
  }, [open]);

  const frost = useAnimatedStyle(() => ({ opacity: panelBlur.value }));
  const content = useAnimatedStyle(() => ({
    opacity: panelContent.value,
    transform: [{ translateX: interpolate(panelContent.value, [0, 1], [-28, 0]) }],
  }));

  const go = (path: '/' | '/live' | '/settings') => {
    hidePanel();
    router.navigate(path);
  };

  const drag = usePanGesture({
    activeOffsetX: [-12, 12],
    failOffsetY: [-14, 14],
    onUpdate: (e) => {
      'worklet';
      const p = Math.min(1, Math.max(0, 1 + e.translationX / DRAG));
      panelContent.value = p;
      panelBlur.value = p;
    },
    onDeactivate: (e) => {
      'worklet';
      if (e.translationX < -70 || e.velocityX < -500) {
        closePanel();
        scheduleOnRN(useUi.getState().setPanelOpen, false);
      } else openPanel();
    },
  });

  return (
    <View pointerEvents={open ? 'auto' : 'none'} style={StyleSheet.absoluteFill}>
      <Animated.View style={[StyleSheet.absoluteFill, frost]}>
        <BlurView blurTarget={target} blurMethod="dimezisBlurViewSdk31Plus" intensity={70} tint="dark" style={StyleSheet.absoluteFill} />
        <View style={[StyleSheet.absoluteFill, { backgroundColor: 'rgba(0,0,0,0.45)' }]} />
      </Animated.View>

      <GestureDetector gesture={drag}>
        <Animated.View style={[StyleSheet.absoluteFill, content]}>
          <Pressable style={StyleSheet.absoluteFill} onPress={hidePanel} />
          <ScrollView contentContainerStyle={{ paddingTop: insets.top + 28, paddingHorizontal: 22, paddingBottom: 140 }} showsVerticalScrollIndicator={false}>
            <NavRow icon="home" label="Home" onPress={() => go('/')} />
            <NavRow icon="live" label="Live" onPress={() => go('/live')} />
            <NavRow icon="settings" label="Settings" onPress={() => go('/settings')} />

            {items.length ? <Text style={styles.section}>Drawings</Text> : null}
            {items.map((d) => (
              <DrawingRow key={d.id} d={d} />
            ))}
          </ScrollView>

          <View style={[styles.bottom, { paddingBottom: insets.bottom + 16 }]}>
            <Press
              feel="press"
              onPress={() => {
                useChat.getState().reset();
                go('/');
              }}
            >
              <View style={styles.newBtn}>
                <GlassSlab width={118} height={48} tint={C.accent} strong />
                <GlassIcon name="pen" size={26} glow={0} tint={C.accentHi} style={{ marginLeft: -2 }} />
                <Text style={styles.newText}>New</Text>
              </View>
            </Press>
          </View>
        </Animated.View>
      </GestureDetector>
    </View>
  );
}

/** A thin strip on the left edge: drag right to pull the menu open. */
export function EdgeSwipe() {
  const open = useUi((s) => s.panelOpen);
  const pull = usePanGesture({
    activeOffsetX: 10,
    failOffsetY: [-16, 16],
    onUpdate: (e) => {
      'worklet';
      const p = Math.min(1, Math.max(0, e.translationX / DRAG));
      panelBlur.value = p;
      panelContent.value = Math.max(0, (p - 0.55) / 0.45);
    },
    onDeactivate: (e) => {
      'worklet';
      if (e.translationX > 90 || e.velocityX > 500) {
        openPanel();
        scheduleOnRN(useUi.getState().setPanelOpen, true);
      } else closePanel();
    },
  });
  if (open) return null;
  return (
    <GestureDetector gesture={pull}>
      <View style={{ position: 'absolute', left: 0, top: 90, bottom: 120, width: 22 }} />
    </GestureDetector>
  );
}

const styles = StyleSheet.create({
  nav: { flexDirection: 'row', alignItems: 'center', gap: 16, paddingVertical: 9 },
  navText: { color: C.text, fontFamily: F.medium, fontSize: 21, letterSpacing: -0.2 },
  section: { color: C.text2, fontFamily: F.semibold, fontSize: 13.5, marginTop: 30, marginBottom: 8 },
  drawing: { flexDirection: 'row', alignItems: 'center', gap: 14, paddingVertical: 8 },
  drawingTitle: { flex: 1, color: C.text, fontFamily: F.medium, fontSize: 15.5 },
  drawingAgo: { color: C.text3, fontFamily: F.regular, fontSize: 13 },
  bottom: { position: 'absolute', left: 22, right: 22, bottom: 0, flexDirection: 'row', alignItems: 'center' },
  newBtn: { width: 118, height: 48, borderRadius: 24, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6 },
  newText: { color: C.text, fontFamily: F.semibold, fontSize: 16 },
});
