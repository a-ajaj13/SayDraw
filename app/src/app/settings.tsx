// Settings: grouped glass rows, no explanations.

import Constants from 'expo-constants';
import { useRouter } from 'expo-router';
import { type ReactNode, useEffect, useState } from 'react';
import { ActivityIndicator, KeyboardAvoidingView, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import Animated, { interpolateColor, useAnimatedStyle, useSharedValue, withSpring } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiError, api, DEFAULT_BACKEND, normalizeBase } from '../lib/api';
import { PRESETS, useSettings, VOICE_LANGS } from '../store/settings';
import { C, F } from '../theme';
import { Chip, IconButton, Press } from '../ui/controls';
import { GlassIcon } from '../ui/Glass';
import type { GlyphName } from '../ui/glyphs';

function Group({ children }: { children: ReactNode }) {
  return <View style={styles.group}>{children}</View>;
}

function Row({ icon, label, right, below, last }: { icon: GlyphName; label: string; right?: ReactNode; below?: ReactNode; last?: boolean }) {
  return (
    <View style={[styles.row, !last && styles.rowLine]}>
      <View style={styles.rowTop}>
        <GlassIcon name={icon} size={32} glow={0.35} />
        <Text style={styles.label}>{label}</Text>
        {right}
      </View>
      {below ? <View style={{ marginTop: 12 }}>{below}</View> : null}
    </View>
  );
}

function Toggle({ value, onChange }: { value: boolean; onChange: (v: boolean) => void }) {
  const t = useSharedValue(value ? 1 : 0);
  useEffect(() => {
    t.value = withSpring(value ? 1 : 0, { damping: 16, stiffness: 240 });
  }, [value, t]);
  const track = useAnimatedStyle(() => ({ backgroundColor: interpolateColor(t.value, [0, 1], ['rgba(255,255,255,0.14)', C.accent]) }));
  const knob = useAnimatedStyle(() => ({ transform: [{ translateX: t.value * 20 }] }));
  return (
    <Press onPress={() => onChange(!value)} feel="select">
      <Animated.View style={[styles.track, track]}>
        <Animated.View style={[styles.knob, knob]} />
      </Animated.View>
    </Press>
  );
}

function Stepper({ value, unit, min, max, step, onChange }: { value: number; unit: string; min: number; max: number; step: number; onChange: (v: number) => void }) {
  const set = (v: number) => onChange(Math.min(max, Math.max(min, Math.round(v / step) * step)));
  return (
    <View style={styles.stepper}>
      <Press onPress={() => set(value - step)} disabled={value <= min} feel="select" style={styles.stepBtn}>
        <Text style={styles.stepSign}>−</Text>
      </Press>
      <Text style={styles.stepValue}>
        {Number.isInteger(value) ? value : value.toFixed(1)}
        <Text style={styles.stepUnit}> {unit}</Text>
      </Text>
      <Press onPress={() => set(value + step)} disabled={value >= max} feel="select" style={styles.stepBtn}>
        <Text style={styles.stepSign}>+</Text>
      </Press>
    </View>
  );
}

export default function Settings() {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const s = useSettings();
  const [url, setUrl] = useState(s.backendUrl);
  const [test, setTest] = useState<{ state: 'idle' | 'busy' | 'ok' | 'fail'; text: string }>({ state: 'idle', text: '' });
  const portrait = s.canvasH >= s.canvasW;

  const save = () => {
    const next = normalizeBase(url) || DEFAULT_BACKEND;
    if (next !== s.backendUrl) s.update({ backendUrl: next });
    setUrl(next);
    return next;
  };
  const check = async () => {
    const base = save();
    setTest({ state: 'busy', text: '' });
    try {
      const st = await api.status(base);
      setTest({ state: 'ok', text: st.robot_connected ? 'Connected · robot ready' : 'Connected · no robot' });
    } catch (e) {
      setTest({ state: 'fail', text: (e as ApiError).message });
    }
  };
  const pick = (id: string) => {
    const p = PRESETS.find((x) => x.id === id)!;
    s.update({ presetId: id, canvasW: portrait ? p.w : p.h, canvasH: portrait ? p.h : p.w });
  };
  const orient = (wantPortrait: boolean) => {
    if (wantPortrait !== portrait) s.update({ canvasW: s.canvasH, canvasH: s.canvasW });
  };

  return (
    <KeyboardAvoidingView behavior="padding" style={{ flex: 1, backgroundColor: C.bg }}>
      <ScrollView contentContainerStyle={{ paddingTop: insets.top + 72, paddingBottom: insets.bottom + 40, paddingHorizontal: 16, gap: 14 }} keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}>
        <Group>
          <Row
            icon="server"
            label="Server"
            last
            right={
              test.state === 'busy' ? (
                <ActivityIndicator color={C.accent} />
              ) : (
                <Press onPress={check} feel="select">
                  <GlassIcon name={test.state === 'fail' ? 'close' : 'check'} size={32} tint={test.state === 'ok' ? C.ok : test.state === 'fail' ? C.danger : C.accent} glow={test.state === 'idle' ? 0.3 : 0.9} />
                </Press>
              )
            }
            below={
              <View style={{ gap: 8 }}>
                <TextInput
                  value={url}
                  onChangeText={(t) => {
                    setUrl(t);
                    setTest({ state: 'idle', text: '' });
                  }}
                  onBlur={save}
                  onSubmitEditing={check}
                  autoCapitalize="none"
                  autoCorrect={false}
                  keyboardType="url"
                  style={styles.url}
                  selectionColor="rgba(111,134,255,0.45)"
                />
                {test.text ? <Text style={[styles.note, { color: test.state === 'ok' ? C.ok : C.danger }]}>{test.text}</Text> : null}
                {normalizeBase(url) !== DEFAULT_BACKEND ? (
                  <View style={{ alignSelf: 'flex-start' }}>
                    <Chip
                      label="Use public server"
                      onPress={() => {
                        setUrl(DEFAULT_BACKEND);
                        s.update({ backendUrl: DEFAULT_BACKEND });
                        setTest({ state: 'idle', text: '' });
                      }}
                    />
                  </View>
                ) : null}
              </View>
            }
          />
        </Group>

        <Group>
          <Row
            icon="paper"
            label="Paper"
            right={<Text style={styles.value}>{`${+(s.canvasW * 100).toFixed(1)} × ${+(s.canvasH * 100).toFixed(1)} cm`}</Text>}
            below={
              <View style={styles.chips}>
                {PRESETS.map((p) => (
                  <Chip key={p.id} label={p.label} active={s.presetId === p.id} onPress={() => pick(p.id)} />
                ))}
              </View>
            }
          />
          <Row
            icon="paper"
            label="Orientation"
            right={
              <View style={styles.seg}>
                <Chip label="Portrait" active={portrait} onPress={() => orient(true)} />
                <Chip label="Landscape" active={!portrait} onPress={() => orient(false)} />
              </View>
            }
          />
          <Row icon="margin" label="Margin" right={<Stepper value={s.marginMm} unit="mm" min={0} max={100} step={5} onChange={(v) => s.update({ marginMm: v })} />} />
          <Row icon="curve" label="Detail" last right={<Stepper value={s.stepMm} unit="mm" min={1} max={10} step={0.5} onChange={(v) => s.update({ stepMm: v })} />} />
        </Group>

        <Group>
          <Row
            icon="globe"
            label="Voice"
            below={
              <View style={styles.chips}>
                {VOICE_LANGS.map((l) => (
                  <Chip key={l.id} label={l.label} active={s.voiceLang === l.id} onPress={() => s.update({ voiceLang: l.id })} />
                ))}
              </View>
            }
          />
          <Row icon="mic" label="Send when I stop talking" last right={<Toggle value={s.autoSendVoice} onChange={(v) => s.update({ autoSendVoice: v })} />} />
        </Group>

        <Group>
          <Row icon="haptic" label="Haptics" right={<Toggle value={s.haptics} onChange={(v) => s.update({ haptics: v })} />} />
          <Row icon="curve" label="Show pen-up moves" last right={<Toggle value={s.showTravel} onChange={(v) => s.update({ showTravel: v })} />} />
        </Group>

        <Text style={styles.version}>SayDraw {Constants.expoConfig?.version ?? ''}</Text>
      </ScrollView>

      <View style={[styles.top, { paddingTop: insets.top + 8 }]}>
        <IconButton name="back" onPress={() => router.back()} />
        <Text style={styles.title}>Settings</Text>
        <View style={{ width: 42 }} />
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  top: { position: 'absolute', top: 0, left: 16, right: 16, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', backgroundColor: C.bg },
  title: { color: C.text, fontFamily: F.semibold, fontSize: 17 },
  group: { borderRadius: 24, backgroundColor: 'rgba(255,255,255,0.055)', borderWidth: StyleSheet.hairlineWidth, borderColor: C.hair, overflow: 'hidden' },
  row: { paddingVertical: 12, paddingHorizontal: 14 },
  rowLine: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: C.hair },
  rowTop: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 36 },
  label: { flex: 1, color: C.text, fontFamily: F.medium, fontSize: 15.5 },
  value: { color: C.text2, fontFamily: F.mono, fontSize: 13 },
  note: { fontFamily: F.medium, fontSize: 13 },
  url: { height: 46, paddingHorizontal: 14, borderRadius: 14, backgroundColor: 'rgba(0,0,0,0.45)', color: C.text, fontFamily: F.mono, fontSize: 13.5 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  seg: { flexDirection: 'row', gap: 6 },
  track: { width: 50, height: 30, borderRadius: 15, padding: 4, justifyContent: 'center' },
  knob: { width: 22, height: 22, borderRadius: 11, backgroundColor: '#fff' },
  stepper: { flexDirection: 'row', alignItems: 'center', gap: 2, padding: 3, borderRadius: 20, backgroundColor: 'rgba(0,0,0,0.4)' },
  stepBtn: { width: 32, height: 32, borderRadius: 16, alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(255,255,255,0.08)' },
  stepSign: { color: C.text, fontFamily: F.medium, fontSize: 18, lineHeight: 20 },
  stepValue: { color: C.text, fontFamily: F.mono, fontSize: 14, minWidth: 56, textAlign: 'center' },
  stepUnit: { color: C.text3, fontSize: 11 },
  version: { color: C.text3, fontFamily: F.regular, fontSize: 12.5, textAlign: 'center', marginTop: 8 },
});
