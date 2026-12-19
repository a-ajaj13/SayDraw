// Composer: paper chip · text · mic/send. Voice mode raises a glass orb that swells with your voice;
// what you say appears live above it. The phone's own recognizer does the listening.

import { ExpoSpeechRecognitionModule, useSpeechRecognitionEvent } from 'expo-speech-recognition';
import { useRouter } from 'expo-router';
import { type ComponentRef, type RefObject, useRef, useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';
import Animated, { Easing, FadeIn, FadeOut, useSharedValue, withTiming, ZoomIn, ZoomOut } from 'react-native-reanimated';

import { haptic } from '../lib/haptics';
import { PRESETS, useSettings } from '../store/settings';
import { toast } from '../store/toast';
import { C, F } from '../theme';
import { Press } from './controls';
import { GlassIcon, GlassOrb } from './Glass';

const QUIET = new Set(['no-speech', 'aborted', 'speech-timeout']);

type Props = {
  inputRef: RefObject<ComponentRef<typeof TextInput> | null>;
  value: string;
  onChange: (t: string) => void;
  onSend: (t: string) => void;
  busy: boolean;
  placeholder: string;
};

export function Composer({ inputRef, value, onChange, onSend, busy, placeholder }: Props) {
  const router = useRouter();
  const [listening, setListening] = useState(false);
  const finalText = useRef('');
  const level = useSharedValue(0);
  const { voiceLang, autoSendVoice, presetId, canvasW, canvasH } = useSettings();
  const preset = PRESETS.find((p) => p.id === presetId)?.label ?? `${Math.round(canvasW * 100)}×${Math.round(canvasH * 100)}`;

  useSpeechRecognitionEvent('start', () => {
    setListening(true);
    haptic.tap();
  });
  useSpeechRecognitionEvent('end', () => {
    setListening(false);
    level.value = withTiming(0, { duration: 200 });
    const t = finalText.current.trim();
    finalText.current = '';
    if (t && autoSendVoice && !busy) {
      haptic.press();
      onSend(t);
    }
  });
  useSpeechRecognitionEvent('result', (e) => {
    const t = e.results[0]?.transcript ?? '';
    onChange(t);
    if (e.isFinal) finalText.current = t;
  });
  useSpeechRecognitionEvent('error', (e) => {
    setListening(false);
    if (!QUIET.has(e.error)) toast(e.message || e.error, 'warn');
  });
  useSpeechRecognitionEvent('volumechange', (e) => {
    level.value = withTiming(Math.min(1, Math.max(0, (e.value + 2) / 12)), { duration: 90, easing: Easing.out(Easing.quad) });
  });

  const toggleVoice = async () => {
    if (listening) {
      ExpoSpeechRecognitionModule.stop();
      return;
    }
    const perm = await ExpoSpeechRecognitionModule.requestPermissionsAsync();
    if (!perm.granted) {
      toast('Microphone access is off for SayDraw.', 'warn');
      return;
    }
    finalText.current = '';
    onChange('');
    ExpoSpeechRecognitionModule.start({
      lang: voiceLang,
      interimResults: true,
      continuous: false,
      addsPunctuation: true,
      volumeChangeEventOptions: { enabled: true, intervalMillis: 80 },
    });
  };

  const hasText = value.trim().length > 0;

  return (
    <View>
      {listening ? (
        <Animated.View entering={FadeIn.duration(220)} exiting={FadeOut.duration(180)} style={styles.voice}>
          <Text style={styles.transcript} numberOfLines={3}>
            {value || 'Listening'}
          </Text>
          <Animated.View entering={ZoomIn.springify().damping(14)} exiting={ZoomOut.duration(180)}>
            <Press onPress={toggleVoice} feel="press">
              <GlassOrb size={170} level={level} />
            </Press>
          </Animated.View>
        </Animated.View>
      ) : null}

      <View style={styles.bar}>
        <Press onPress={() => router.push('/settings')} style={styles.paper} feel="select">
          <GlassIcon name="paper" size={30} glow={0.25} />
          <Text style={styles.paperText}>{preset}</Text>
        </Press>
        <TextInput
          ref={inputRef}
          value={listening ? '' : value}
          onChangeText={onChange}
          placeholder={listening ? '' : placeholder}
          placeholderTextColor={C.text3}
          style={styles.input}
          multiline
          maxLength={4000}
          cursorColor={C.accent}
          selectionColor={'rgba(111,134,255,0.45)'}
          editable={!listening}
        />
        {listening ? (
          <Press onPress={toggleVoice} feel="press">
            <GlassIcon name="stop" size={42} tint={C.accent} />
          </Press>
        ) : hasText ? (
          <Animated.View entering={ZoomIn.duration(160)}>
            <Press onPress={() => onSend(value)} disabled={busy} feel="press">
              <GlassIcon name="send" size={42} tint={C.accent} glow={1} />
            </Press>
          </Animated.View>
        ) : (
          <Press onPress={toggleVoice} disabled={busy}>
            <GlassIcon name="mic" size={42} tint={C.accent} />
          </Press>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 8,
    padding: 6,
    paddingLeft: 8,
    borderRadius: 30,
    backgroundColor: C.composer,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.hairHi,
  },
  paper: { flexDirection: 'row', alignItems: 'center', gap: 4, height: 42, paddingRight: 4 },
  paperText: { color: C.text2, fontFamily: F.medium, fontSize: 13 },
  input: {
    flex: 1,
    color: C.text,
    fontFamily: F.regular,
    fontSize: 16,
    lineHeight: 22,
    minHeight: 42,
    maxHeight: 130,
    paddingTop: 10,
    paddingBottom: 10,
  },
  voice: { alignItems: 'center', gap: 6, paddingBottom: 10 },
  transcript: { color: C.text, fontFamily: F.medium, fontSize: 21, lineHeight: 28, textAlign: 'center', paddingHorizontal: 20 },
});
