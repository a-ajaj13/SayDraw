// Home: one question, one input. Interview → thinking card → reveal → Draw it.

import { LinearGradient } from 'expo-linear-gradient';
import { useRouter } from 'expo-router';
import { type ComponentRef, useEffect, useRef, useState } from 'react';
import { KeyboardAvoidingView, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import Animated, { FadeIn } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useChat } from '../store/chat';
import { useRobot } from '../store/robot';
import { useSettings } from '../store/settings';
import { showPanel } from '../store/ui';
import { C, F } from '../theme';
import { Bubble, Chips, GEN_STAGES, PastRow, RevealCard, ThinkingCard, Typing } from '../ui/chat';
import { Composer } from '../ui/Composer';
import { Chip, IconButton, Press } from '../ui/controls';
import { GlassIcon } from '../ui/Glass';
import { LiveBar, StatusPill } from '../ui/chrome';

export default function Home() {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const input = useRef<ComponentRef<typeof TextInput>>(null);
  const [draft, setDraft] = useState('');
  const [bottomH, setBottomH] = useState(90);
  const genSince = useRef<number>(Date.now());

  const { threadId, messages, status, proposal, sketches, sending, sentAt, failed, busy, suggestions, brief } = useChat();
  const { send, retry, approve, reject, restore } = useChat.getState();
  const hydrated = useSettings((s) => s.hydrated);
  const link = useRobot((s) => s.link);
  const agent = useRobot((s) => s.agent);

  useEffect(() => {
    if (hydrated && link === 'online') restore();
  }, [hydrated, link, restore]);

  const mine = agent && agent.threadId === threadId ? agent : null;
  const generating = (!!sending && !!mine && GEN_STAGES.has(mine.stage)) || status === 'generating';
  useEffect(() => {
    if (generating && sentAt) genSince.current = sentAt;
    else if (generating && !sending) genSince.current = Date.now();
  }, [generating, sending, sentAt]);

  const empty = messages.length === 0 && !sending;
  const awaiting = status === 'awaiting_approval' && !!proposal;
  const lastIsAssistant = messages.length > 0 && messages[messages.length - 1].role === 'assistant';

  const toEnd = () => requestAnimationFrame(() => scroll.current?.scrollToEnd({ animated: true }));
  const submit = (text: string) => {
    if (!text.trim() || sending) return;
    setDraft('');
    send(text);
    toEnd();
  };
  const onApprove = async () => {
    if (await approve()) router.navigate('/live');
  };

  return (
    <KeyboardAvoidingView behavior="padding" style={{ flex: 1, backgroundColor: C.bg }}>
      <View style={{ flex: 1 }}>
        <ScrollView
          ref={scroll}
          style={StyleSheet.absoluteFill}
          contentContainerStyle={[
            { paddingTop: insets.top + 70, paddingBottom: bottomH + 20, paddingHorizontal: 18 },
            empty && { flexGrow: 1, justifyContent: 'center' },
          ]}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="interactive"
          showsVerticalScrollIndicator={false}
          onContentSizeChange={() => {
            if (!empty) toEnd();
          }}
        >
          {empty ? (
            <Animated.View entering={FadeIn.duration(400)} style={styles.empty}>
              <Text style={styles.hello}>What should I draw?</Text>
              <Press onPress={() => submit('Surprise me!')} style={styles.surprise}>
                <GlassIcon name="sparkle" size={34} tint={C.accent} glow={0.9} />
                <Text style={styles.surpriseText}>Surprise me</Text>
              </Press>
            </Animated.View>
          ) : (
            messages.map((m, i) => {
              const sk = sketches[String(i)];
              const isLast = i === messages.length - 1;
              return (
                <View key={i}>
                  <Bubble role={m.role} text={m.text} />
                  {sk && sk.outcome === 'pending' && awaiting && sk.proposal.id === proposal?.id ? (
                    <RevealCard
                      proposal={sk.proposal}
                      suggestions={suggestions}
                      busy={busy}
                      onApprove={onApprove}
                      onPick={submit}
                      onChange={() => input.current?.focus()}
                      onDiscard={reject}
                    />
                  ) : sk && sk.outcome !== 'pending' ? (
                    <PastRow proposal={sk.proposal} outcome={sk.outcome} />
                  ) : null}
                  {isLast && lastIsAssistant && !awaiting && !sending && status === 'chatting' ? <Chips items={suggestions} onPick={submit} /> : null}
                </View>
              );
            })
          )}

          {sending ? <Bubble role="user" text={sending} pending /> : null}
          {generating ? (
            <ThinkingCard brief={mine?.brief ?? brief} stage={mine?.stage ?? 'sketching'} since={genSince.current} />
          ) : sending ? (
            <Typing />
          ) : null}

          {failed && !sending ? (
            <Animated.View entering={FadeIn} style={styles.failed}>
              <Text style={styles.failedText}>{failed.error}</Text>
              <Chip label="Try again" icon="redo" onPress={retry} />
            </Animated.View>
          ) : null}
        </ScrollView>

        {/* top: fade + two controls, like the content just slides under the glass */}
        <LinearGradient colors={['#000', 'rgba(0,0,0,0.85)', 'rgba(0,0,0,0)']} style={[styles.topFade, { height: insets.top + 84 }]} pointerEvents="none" />
        <View style={[styles.top, { paddingTop: insets.top + 8 }]}>
          <IconButton name="menu" onPress={showPanel} />
          <StatusPill />
        </View>

        {/* bottom */}
        <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, 10) }]} onLayout={(e) => setBottomH(e.nativeEvent.layout.height)}>
          <LinearGradient colors={['rgba(0,0,0,0)', '#000']} style={styles.bottomFade} pointerEvents="none" />
          <LiveBar />
          <Composer
            inputRef={input}
            value={draft}
            onChange={setDraft}
            onSend={submit}
            busy={!!sending}
            placeholder={awaiting ? 'What should change?' : 'Describe a drawing'}
          />
        </View>
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  top: { position: 'absolute', top: 0, left: 16, right: 16, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  topFade: { position: 'absolute', top: 0, left: 0, right: 0 },
  bottom: { position: 'absolute', left: 12, right: 12, bottom: 0 },
  bottomFade: { position: 'absolute', left: -12, right: -12, top: -24, bottom: 0 },
  empty: { alignItems: 'center', gap: 22, paddingBottom: 60 },
  hello: { color: C.text, fontFamily: F.semibold, fontSize: 26, letterSpacing: -0.4 },
  surprise: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    height: 52,
    paddingLeft: 9,
    paddingRight: 20,
    borderRadius: 26,
    backgroundColor: C.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.hairHi,
  },
  surpriseText: { color: C.text, fontFamily: F.medium, fontSize: 15.5 },
  failed: { gap: 10, alignItems: 'flex-start', marginVertical: 10 },
  failedText: { color: C.text2, fontFamily: F.regular, fontSize: 14.5, lineHeight: 20 },
});
