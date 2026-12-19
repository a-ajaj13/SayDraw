// One long-lived WebSocket to /ws/app. Reconnects with backoff and when the app comes back to the
// foreground. Everything it hears goes into the robot store.

import { useEffect } from 'react';
import { AppState } from 'react-native';

import { socketUrl, TUNNEL_HEADERS } from '../lib/api';
import { haptic } from '../lib/haptics';
import { useRobot } from '../store/robot';
import { useSettings } from '../store/settings';
import { toast } from '../store/toast';

export function BackendLink() {
  const base = useSettings((s) => s.backendUrl);
  const hydrated = useSettings((s) => s.hydrated);

  useEffect(() => {
    const { setLink, handle } = useRobot.getState();
    if (!hydrated) return;
    if (!base) {
      setLink('idle');
      return;
    }

    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;
    let closed = false;

    const connect = () => {
      if (closed) return;
      if (timer) clearTimeout(timer);
      timer = null;
      if (attempt === 0) setLink('connecting'); // while retrying, keep showing "offline"
      // React Native's WebSocket takes a third "options" arg with handshake headers (the DOM typing doesn't know it)
      const RNWebSocket = WebSocket as unknown as new (url: string, protocols: null, options: { headers: Record<string, string> }) => WebSocket;
      const sock = new RNWebSocket(socketUrl(base), null, { headers: TUNNEL_HEADERS });
      ws = sock;

      sock.onopen = () => {
        attempt = 0;
        setLink('online');
      };
      sock.onmessage = (ev) => {
        let msg: Record<string, unknown>;
        try {
          msg = JSON.parse(String(ev.data));
        } catch {
          return;
        }
        handle(msg);
        if (msg.type === 'result') {
          const ok = !!msg.success;
          if (ok) haptic.success();
          else haptic.warn();
          toast(ok ? 'Drawing finished.' : `Drawing stopped: ${String(msg.message || msg.status || 'unknown reason')}`, ok ? 'ok' : 'warn');
        } else if (msg.type === 'error' && msg.text) {
          toast(`Robot: ${String(msg.text)}`, 'error');
        } else if (msg.type === 'robot_disconnected') {
          toast('The robot disconnected.', 'warn');
        }
      };
      sock.onerror = () => {};
      sock.onclose = () => {
        if (ws !== sock || closed) return;
        ws = null;
        setLink('offline');
        attempt += 1;
        timer = setTimeout(connect, Math.min(8000, 600 * 2 ** Math.min(attempt, 4)));
      };
    };

    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'active' && !ws) {
        attempt = 0;
        connect();
      }
    });

    connect();
    return () => {
      closed = true;
      sub.remove();
      if (timer) clearTimeout(timer);
      ws?.close();
      ws = null;
    };
  }, [base, hydrated]);

  return null;
}
