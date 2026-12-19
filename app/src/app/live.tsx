// Live: the paper, the robot gliding over it, one big number, one big button.

import { useRouter } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import Animated, { FadeIn, ZoomIn } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiError, api } from '../lib/api';
import { fmtClock } from '../lib/geometry';
import { haptic } from '../lib/haptics';
import { useRobot } from '../store/robot';
import { useSettings } from '../store/settings';
import { toast } from '../store/toast';
import { C, F } from '../theme';
import { StatusPill } from '../ui/chrome';
import { Button, IconButton } from '../ui/controls';
import { GlassIcon } from '../ui/Glass';
import { Paper } from '../ui/Paper';

function useClock(on: boolean) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!on) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [on]);
  return now;
}

export default function Live() {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { height } = useWindowDimensions();
  const { job, feedback: fb, result, trail, drawing, startedAt, robotConnected, link } = useRobot();
  const travel = useSettings((s) => s.showTravel);
  const now = useClock(drawing);
  const [confirm, setConfirm] = useState(false);
  const [stopping, setStopping] = useState(false);
  const celebrated = useRef<typeof result>(null);

  useEffect(() => {
    if (!confirm) return;
    const id = setTimeout(() => setConfirm(false), 2500);
    return () => clearTimeout(id);
  }, [confirm]);
  useEffect(() => {
    if (!drawing) setStopping(false);
  }, [drawing]);
  useEffect(() => {
    if (result?.success && celebrated.current !== result) {
      celebrated.current = result;
      haptic.success();
    }
  }, [result]);

  const stop = async () => {
    if (!confirm) {
      setConfirm(true);
      haptic.warn();
      return;
    }
    setConfirm(false);
    setStopping(true);
    try {
      await api.cancel(useSettings.getState().backendUrl);
    } catch (e) {
      setStopping(false);
      toast((e as ApiError).message, 'error');
    }
  };

  const total = job?.strokes.length ?? 0;
  const progress = result?.success ? 1 : (fb?.progress ?? 0);
  const elapsed = result && !drawing ? result.elapsed_s : startedAt ? (now - startedAt) / 1000 : 0;
  const left = drawing && progress > 0.03 ? (elapsed * (1 - progress)) / progress : null;
  const pos = fb?.actual_position;
  const pose = pos && pos.length >= 3 ? { x: pos[0], y: pos[1], theta: pos[2], penDown: fb!.pen_down } : null;
  const done = !!result?.success && !drawing;

  return (
    <View style={{ flex: 1, backgroundColor: C.bg }}>
      <ScrollView contentContainerStyle={{ paddingTop: insets.top + 70, paddingBottom: insets.bottom + 110, paddingHorizontal: 16, gap: 18, flexGrow: 1 }} showsVerticalScrollIndicator={false}>
        {job ? (
          <>
            <View>
              <Paper
                strokes={job.strokes}
                canvasW={job.canvas_width}
                canvasH={job.canvas_height}
                mode="live"
                maxHeight={height * 0.56}
                travel={travel}
                done={fb ? { strokeIndex: fb.stroke_index, pointIndex: fb.point_index } : done ? { strokeIndex: total, pointIndex: 0 } : null}
                trail={trail}
                pose={pose}
              />
              {done ? (
                <Animated.View entering={ZoomIn.springify().damping(12)} style={styles.badge}>
                  <GlassIcon name="check" size={72} tint={C.ok} glow={1} />
                </Animated.View>
              ) : null}
            </View>

            <View style={styles.numbers}>
              <Text style={styles.pct}>
                {Math.round(progress * 100)}
                <Text style={styles.pctUnit}>%</Text>
              </Text>
              <View style={{ alignItems: 'flex-end', gap: 3 }}>
                <Text style={styles.big}>{done ? fmtClock(elapsed) : left !== null ? `${fmtClock(left)} left` : fmtClock(elapsed)}</Text>
                <Text style={styles.small}>
                  {fb ? `stroke ${Math.min(fb.stroke_index + 1, total)} of ${total}` : result ? `${result.strokes_completed} of ${total} strokes` : `${total} strokes`}
                </Text>
              </View>
            </View>
            {result && !result.success && !drawing ? <Text style={styles.small}>{result.message || result.status}</Text> : null}
          </>
        ) : (
          <Animated.View entering={FadeIn} style={styles.empty}>
            <GlassIcon name="live" size={72} />
            <Text style={styles.emptyText}>Nothing on the paper yet</Text>
          </Animated.View>
        )}
      </ScrollView>

      <View style={[styles.top, { paddingTop: insets.top + 8 }]}>
        <IconButton name="back" onPress={() => router.back()} />
        <StatusPill />
      </View>

      <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, 14) }]}>
        {drawing ? (
          <Button
            label={stopping ? 'Stopping…' : confirm ? 'Tap again to stop' : 'Stop'}
            tone={confirm ? 'danger' : 'glass'}
            loading={stopping}
            disabled={!robotConnected || link !== 'online'}
            onPress={stop}
          />
        ) : (
          <Button label={job ? 'Draw another' : 'Back'} tone={job ? 'accent' : 'glass'} onPress={() => router.navigate('/')} />
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  top: { position: 'absolute', top: 0, left: 16, right: 16, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  bottom: { position: 'absolute', left: 18, right: 18, bottom: 0 },
  badge: { position: 'absolute', top: 0, bottom: 0, left: 0, right: 0, alignItems: 'center', justifyContent: 'center' },
  numbers: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', paddingHorizontal: 6 },
  pct: { color: C.text, fontFamily: F.semibold, fontSize: 56, lineHeight: 60, letterSpacing: -1.5 },
  pctUnit: { color: C.text3, fontSize: 24 },
  big: { color: C.text, fontFamily: F.medium, fontSize: 18 },
  small: { color: C.text2, fontFamily: F.regular, fontSize: 14 },
  empty: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 18 },
  emptyText: { color: C.text2, fontFamily: F.medium, fontSize: 16 },
});
