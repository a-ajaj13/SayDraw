// Typed client for the SayDraw backend (FastAPI). Contract: backend/README.md.

export type Point = number[]; // [x, y] in metres, canvas frame (x right, y up)
export type Strokes = Point[][];

export type Proposal = {
  id: string;
  svg: string;
  strokes: Strokes;
  stroke_count: number;
  point_count: number;
  draw_length_m: number;
  travel_length_m: number;
  canvas_width: number;
  canvas_height: number;
  title?: string; // v2: short name, e.g. "Sleepy cat"
  est_minutes?: number; // v2: rough draw time
};

// "generating" only shows up on GET /chat/{id} while a POST /chat is still running
export type ChatStatus = 'chatting' | 'generating' | 'awaiting_approval' | 'sent' | 'rejected' | 'failed' | 'error';

export type ChatMessage = { role: 'user' | 'assistant'; text: string };

export type ChatView = {
  thread_id: string;
  status: ChatStatus;
  reply: string;
  proposal: Proposal | null;
  messages: ChatMessage[];
  suggestions?: string[]; // v2: 0–4 tappable chips for the latest assistant message
  brief?: string | null; // v2: one-line plan the model is drawing
};

export type Feedback = {
  stroke_index: number;
  point_index: number;
  progress: number;
  pen_down: boolean;
  actual_position: number[]; // [x, y, theta]
};

export type DrawResult = {
  success: boolean;
  status: string;
  message: string;
  strokes_completed: number;
  elapsed_s: number;
};

export type Job = { strokes: Strokes; canvas_width: number; canvas_height: number };

export type RobotStatus = {
  robot_connected: boolean;
  drawing: boolean;
  last_feedback: Feedback | null;
  last_result: DrawResult | null;
  current_job: Job | null;
};

// The public SayDraw server (an ngrok tunnel to the backend). Anyone with the app can use it while it runs.
export const DEFAULT_BACKEND = 'https://unfixable-broiling-stainable.ngrok-free.dev';

// ngrok's free tier serves an HTML warning page instead of the API unless this header is present.
export const TUNNEL_HEADERS: Record<string, string> = { 'ngrok-skip-browser-warning': 'true' };

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function normalizeBase(raw: string): string {
  let url = raw.trim();
  if (!url) return '';
  if (!/^https?:\/\//i.test(url)) url = `http://${url}`;
  return url.replace(/\/+$/, '');
}

export function socketUrl(base: string): string {
  return `${base.replace(/^http/i, 'ws')}/ws/app`;
}

function detailOf(data: unknown): string | null {
  if (!data || typeof data !== 'object') return null;
  const detail = (data as { detail?: unknown }).detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : String(d)))
      .join('; ');
  }
  return null;
}

async function request<T>(base: string, path: string, body?: unknown, timeoutMs = 12_000): Promise<T> {
  if (!base) throw new ApiError(0, 'Set the backend address in Settings first.');
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(base + path, {
      method: body === undefined ? 'GET' : 'POST',
      headers: body === undefined ? TUNNEL_HEADERS : { ...TUNNEL_HEADERS, 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: ctrl.signal,
    });
    const text = await res.text();
    let data: unknown = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }
    if (!res.ok) {
      // a tunnel/proxy error page (e.g. ngrok's ERR_NGROK_3200 "endpoint offline") is not the API's 404
      if (data === null && /ERR_NGROK|<html/i.test(text)) {
        throw new ApiError(0, 'The SayDraw server is offline right now. Try again once it’s running.');
      }
      throw new ApiError(res.status, detailOf(data) ?? `The backend answered ${res.status}.`);
    }
    return data as T;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    if (ctrl.signal.aborted) throw new ApiError(0, 'The backend took too long to answer.');
    throw new ApiError(0, "Can't reach the backend. Check the address in Settings and that the phone is on the same Wi‑Fi.");
  } finally {
    clearTimeout(timer);
  }
}

export type ChatBody = {
  thread_id: string | null;
  message: string;
  canvas_width: number;
  canvas_height: number;
  step_mm: number;
  margin_mm: number;
};

export const api = {
  status: (base: string) => request<RobotStatus>(base, '/status', undefined, 6_000),
  chat: (base: string, body: ChatBody) => request<ChatView>(base, '/chat', body, 180_000),
  getChat: (base: string, threadId: string) => request<ChatView>(base, `/chat/${encodeURIComponent(threadId)}`),
  approve: (base: string, threadId: string, proposalId?: string) =>
    request<ChatView>(base, '/chat/approve', { thread_id: threadId, proposal_id: proposalId }, 20_000),
  reject: (base: string, threadId: string) => request<ChatView>(base, '/chat/reject', { thread_id: threadId }),
  cancel: (base: string) => request<{ cancel_sent: boolean }>(base, '/cancel', {}),
  draw: (base: string, job: Job) =>
    request<{ sent: boolean }>(base, '/draw', { strokes: job.strokes, canvas_width: job.canvas_width, canvas_height: job.canvas_height }, 20_000),
};
