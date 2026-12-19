// Drawings the robot was sent, kept on the phone (the backend forgets threads on restart).

import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

import type { Proposal, Strokes } from '../lib/api';

export type Drawing = { id: string; title: string; strokes: Strokes; canvas_width: number; canvas_height: number; at: number };

type GalleryState = { items: Drawing[]; add: (p: Proposal) => void; remove: (id: string) => void };

const MAX = 12;

export const useGallery = create<GalleryState>()(
  persist(
    (set, get) => ({
      items: [],
      add: (p) =>
        set({
          items: [
            { id: p.id, title: p.title || 'Drawing', strokes: p.strokes, canvas_width: p.canvas_width, canvas_height: p.canvas_height, at: Date.now() },
            ...get().items.filter((d) => d.id !== p.id),
          ].slice(0, MAX),
        }),
      remove: (id) => set({ items: get().items.filter((d) => d.id !== id) }),
    }),
    { name: 'saydraw.gallery', storage: createJSONStorage(() => AsyncStorage) },
  ),
);
