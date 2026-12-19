import { create } from 'zustand';

export type Tone = 'info' | 'ok' | 'warn' | 'error';
export type Toast = { id: number; text: string; tone: Tone };

type ToastState = {
  toasts: Toast[];
  push: (text: string, tone?: Tone) => void;
  dismiss: (id: number) => void;
};

let seq = 0;

export const useToast = create<ToastState>((set, get) => ({
  toasts: [],
  push: (text, tone = 'info') => {
    const id = ++seq;
    // newest on top, at most 3 at a time, no duplicates of the same text
    set({ toasts: [{ id, text, tone }, ...get().toasts.filter((t) => t.text !== text)].slice(0, 3) });
    setTimeout(() => get().dismiss(id), tone === 'error' ? 5200 : 3600);
  },
  dismiss: (id) => set({ toasts: get().toasts.filter((t) => t.id !== id) }),
}));

export const toast = (text: string, tone?: Tone) => useToast.getState().push(text, tone);
