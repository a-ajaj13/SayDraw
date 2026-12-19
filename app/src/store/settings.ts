import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

import { DEFAULT_BACKEND, normalizeBase } from '../lib/api';

export type Preset = { id: string; label: string; w: number; h: number }; // metres, portrait

export const PRESETS: Preset[] = [
  { id: 'a5', label: 'A5', w: 0.148, h: 0.21 },
  { id: 'a4', label: 'A4', w: 0.21, h: 0.297 },
  { id: 'a3', label: 'A3', w: 0.297, h: 0.42 },
  { id: 'letter', label: 'Letter', w: 0.2159, h: 0.2794 },
  { id: 'square', label: 'Square', w: 0.3, h: 0.3 },
  { id: 'poster', label: 'Poster', w: 0.5, h: 0.7 },
];

export const VOICE_LANGS = [
  { id: 'en-US', label: 'English' },
  { id: 'en-GB', label: 'English (UK)' },
  { id: 'ar-SA', label: 'العربية' },
  { id: 'fr-FR', label: 'Français' },
  { id: 'de-DE', label: 'Deutsch' },
  { id: 'es-ES', label: 'Español' },
];

type SettingsState = {
  backendUrl: string;
  canvasW: number; // metres
  canvasH: number;
  presetId: string; // preset id or 'custom'
  stepMm: number;
  marginMm: number;
  voiceLang: string;
  autoSendVoice: boolean;
  haptics: boolean;
  showTravel: boolean;
  hydrated: boolean;
  update: (patch: Partial<Omit<SettingsState, 'update' | 'hydrated'>>) => void;
};

export const useSettings = create<SettingsState>()(
  persist(
    (set) => ({
      backendUrl: DEFAULT_BACKEND,
      canvasW: 0.21,
      canvasH: 0.297,
      presetId: 'a4',
      stepMm: 3,
      marginMm: 10,
      voiceLang: 'en-US',
      autoSendVoice: true,
      haptics: true,
      showTravel: true,
      hydrated: false,
      update: (patch) =>
        set(patch.backendUrl !== undefined ? { ...patch, backendUrl: normalizeBase(patch.backendUrl) || DEFAULT_BACKEND } : patch),
    }),
    {
      name: 'saydraw.settings',
      storage: createJSONStorage(() => AsyncStorage),
      partialize: ({ hydrated, update, ...rest }) => rest,
      // older installs may have saved an empty address: fall back to the public server
      onRehydrateStorage: () => (state?: SettingsState) => {
        useSettings.setState(state && !state.backendUrl ? { hydrated: true, backendUrl: DEFAULT_BACKEND } : { hydrated: true });
      },
    },
  ),
);

export const baseUrl = () => useSettings.getState().backendUrl;
