// Panel state: shared values live outside React so the edge-swipe, the menu button and
// the panel itself all drive the same animation on the UI thread.

import { Easing, makeMutable, withDelay, withTiming } from 'react-native-reanimated';
import { create } from 'zustand';

import { MOTION } from '../theme';

export const panelBlur = makeMutable(0); // 0..1 how frosted the world behind is
export const panelContent = makeMutable(0); // 0..1 menu content presence

type UiState = { panelOpen: boolean; setPanelOpen: (v: boolean) => void };
export const useUi = create<UiState>((set) => ({ panelOpen: false, setPanelOpen: (v) => set({ panelOpen: v }) }));

export function openPanel() {
  'worklet';
  panelBlur.value = withTiming(1, { duration: MOTION.blurIn, easing: Easing.out(Easing.cubic) });
  panelContent.value = withDelay(MOTION.blurIn - 70, withTiming(1, { duration: MOTION.contentIn + 60, easing: Easing.out(Easing.quad) }));
}

export function closePanel() {
  'worklet';
  panelContent.value = withTiming(0, { duration: 180, easing: Easing.out(Easing.quad) });
  panelBlur.value = withTiming(0, { duration: MOTION.out, easing: Easing.out(Easing.exp) });
}

export const showPanel = () => {
  useUi.getState().setPanelOpen(true);
  openPanel();
};

export const hidePanel = () => {
  useUi.getState().setPanelOpen(false);
  closePanel();
};
