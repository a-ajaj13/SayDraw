// The conversation with the backend's LangGraph agent. The server's ChatView is the source of truth;
// locally we only remember each proposal ("sketch") and what happened to it, for the history.

import AsyncStorage from '@react-native-async-storage/async-storage';
import { randomUUID } from 'expo-crypto';
import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

import { ApiError, api, type ChatMessage, type ChatStatus, type ChatView, type Proposal } from '../lib/api';
import { haptic } from '../lib/haptics';
import { useGallery } from './gallery';
import { useSettings } from './settings';
import { toast } from './toast';

export type Outcome = 'pending' | 'sent' | 'rejected' | 'replaced';
export type Sketch = { proposal: Proposal; outcome: Outcome };

type ChatState = {
  threadId: string | null;
  messages: ChatMessage[];
  status: ChatStatus | 'idle';
  proposal: Proposal | null;
  sketches: Record<string, Sketch>; // key: index of the assistant message that brought it
  suggestions: string[]; // chips for the latest assistant message
  brief: string | null; // what the model is drawing
  sending: string | null; // text being sent (shown optimistically)
  sentAt: number | null;
  failed: { text: string; error: string } | null;
  busy: 'approve' | 'reject' | null;
  send: (text: string) => Promise<void>;
  retry: () => Promise<void>;
  approve: () => Promise<boolean>;
  reject: () => Promise<void>;
  restore: () => Promise<void>;
  reset: () => void;
};

function lastAssistantIndex(messages: ChatMessage[]): number {
  for (let i = messages.length - 1; i >= 0; i--) if (messages[i].role === 'assistant') return i;
  return messages.length - 1;
}

function mergeSketches(prev: Record<string, Sketch>, view: ChatView): Record<string, Sketch> {
  const next: Record<string, Sketch> = {};
  for (const [k, s] of Object.entries(prev)) {
    if (s.outcome !== 'pending' || s.proposal.id === view.proposal?.id) {
      next[k] = s;
      continue;
    }
    // a pending sketch that is no longer the live proposal
    const outcome: Outcome = view.status === 'sent' ? 'sent' : view.status === 'rejected' ? 'rejected' : 'replaced';
    next[k] = { ...s, outcome };
  }
  if (view.proposal && !Object.values(next).some((s) => s.proposal.id === view.proposal!.id)) {
    next[String(lastAssistantIndex(view.messages))] = { proposal: view.proposal, outcome: 'pending' };
  }
  return next;
}

const blank = {
  threadId: null,
  messages: [] as ChatMessage[],
  status: 'idle' as const,
  proposal: null,
  sketches: {} as Record<string, Sketch>,
  suggestions: [] as string[],
  brief: null,
  sending: null,
  sentAt: null,
  failed: null,
  busy: null,
};

export const useChat = create<ChatState>()(
  persist(
    (set, get) => {
      const apply = (view: ChatView) =>
        set({
          threadId: view.thread_id,
          messages: view.messages,
          status: view.status,
          proposal: view.proposal,
          sketches: mergeSketches(get().sketches, view),
          suggestions: view.suggestions ?? [],
          brief: view.brief ?? null,
        });

      const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

      // A generation can outlive the HTTP request (timeout, app backgrounded). Poll until it settles.
      let polling = false;
      const pollGenerating = async (threadId: string): Promise<ChatView | null> => {
        if (polling) return null;
        polling = true;
        try {
          for (let i = 0; i < 60; i++) {
            if (get().threadId !== threadId) return null;
            try {
              const view = await api.getChat(useSettings.getState().backendUrl, threadId);
              if (view.status !== 'generating') {
                apply(view);
                if (view.status === 'awaiting_approval') haptic.success();
                return view;
              }
              set({ status: 'generating', brief: view.brief ?? get().brief });
            } catch (e) {
              if ((e as ApiError).status === 404) return null;
            }
            await sleep(3000);
          }
          return null;
        } finally {
          polling = false;
        }
      };

      const lostThread = () => {
        set({ ...blank });
        toast('The backend restarted, so this conversation is gone. Starting fresh.', 'warn');
      };

      return {
        ...blank,

        send: async (raw) => {
          const text = raw.trim();
          if (!text || get().sending) return;
          const st = useSettings.getState();
          const threadId = get().threadId ?? randomUUID();
          set({ threadId, sending: text, sentAt: Date.now(), failed: null });
          try {
            const view = await api.chat(st.backendUrl, {
              thread_id: threadId,
              message: text,
              canvas_width: st.canvasW,
              canvas_height: st.canvasH,
              step_mm: st.stepMm,
              margin_mm: st.marginMm,
            });
            apply(view);
            if (view.status === 'awaiting_approval') haptic.success();
            else if (view.status === 'failed' || view.status === 'error') haptic.warn();
          } catch (e) {
            // the request died, but the server may still be working on it: try to pick the result up
            const recovered = (e as ApiError).status === 0 ? await pollGenerating(threadId) : null;
            const lastUser = recovered?.messages.filter((m) => m.role === 'user').pop()?.text;
            if (!recovered || lastUser !== text) {
              const error = e instanceof ApiError ? e.message : 'Something went wrong.';
              set({ failed: { text, error } });
              haptic.error();
            }
          } finally {
            set({ sending: null, sentAt: null });
          }
        },

        retry: async () => {
          const f = get().failed;
          if (f) await get().send(f.text);
        },

        approve: async () => {
          const { threadId, proposal, busy } = get();
          if (!threadId || !proposal || busy) return false;
          set({ busy: 'approve' });
          try {
            apply(await api.approve(useSettings.getState().backendUrl, threadId, proposal.id));
            useGallery.getState().add(proposal);
            haptic.success();
            return true;
          } catch (e) {
            const err = e as ApiError;
            haptic.error();
            if (err.status === 503) toast('The robot is offline. Your sketch is still waiting, so approve it again once the robot is connected.', 'warn');
            else if (err.status === 404) lostThread();
            else if (err.status === 409) {
              toast(err.message, 'warn');
              get().restore();
            } else toast(err.message, 'error');
            return false;
          } finally {
            set({ busy: null });
          }
        },

        reject: async () => {
          const { threadId, busy } = get();
          if (!threadId || busy) return;
          set({ busy: 'reject' });
          try {
            apply(await api.reject(useSettings.getState().backendUrl, threadId));
            haptic.tap();
          } catch (e) {
            const err = e as ApiError;
            if (err.status === 404) lostThread();
            else if (err.status === 409) get().restore();
            else toast(err.message, 'error');
          } finally {
            set({ busy: null });
          }
        },

        restore: async () => {
          const { threadId, sending } = get();
          if (!threadId || sending) return;
          try {
            const view = await api.getChat(useSettings.getState().backendUrl, threadId);
            if (view.status === 'generating') {
              set({ status: 'generating', brief: view.brief ?? null, messages: view.messages });
              await pollGenerating(threadId);
            } else apply(view);
          } catch (e) {
            if ((e as ApiError).status === 404 && get().messages.length) lostThread();
          }
        },

        reset: () => set({ ...blank }),
      };
    },
    {
      name: 'saydraw.chat',
      storage: createJSONStorage(() => AsyncStorage),
      partialize: (s) => ({
        threadId: s.threadId,
        messages: s.messages,
        status: s.status,
        proposal: s.proposal,
        sketches: s.sketches,
        suggestions: s.suggestions,
        brief: s.brief,
      }),
    },
  ),
);
