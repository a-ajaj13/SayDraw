// Live state pushed by the backend over /ws/app: link health, robot, current job, progress.

import { create } from 'zustand';

import type { DrawResult, Feedback, Job, Point, RobotStatus } from '../lib/api';

export type Link = 'idle' | 'connecting' | 'online' | 'offline';
export type AgentStage = { threadId: string; stage: string; text: string; brief: string | null; attempt: number; at: number };

type RobotState = {
  link: Link;
  robotConnected: boolean;
  drawing: boolean;
  job: Job | null;
  feedback: Feedback | null;
  result: DrawResult | null;
  trail: Point[][]; // odometry trace while the pen is down, split at pen lifts
  startedAt: number | null;
  agent: AgentStage | null;
  setLink: (link: Link) => void;
  handle: (msg: Record<string, unknown>) => void;
};

const MAX_TRAIL_POINTS = 20_000;
const MIN_STEP_M = 0.0005;

function extendTrail(trail: Point[][], fb: Feedback, penWasDown: boolean): Point[][] {
  const pos = fb.actual_position;
  if (!fb.pen_down || !pos || pos.length < 2) return trail;
  const p: Point = [pos[0], pos[1]];
  const total = trail.reduce((n, s) => n + s.length, 0);
  if (total > MAX_TRAIL_POINTS) return trail;
  if (!penWasDown || trail.length === 0) return [...trail, [p]];
  const last = trail[trail.length - 1];
  const q = last[last.length - 1];
  if (Math.hypot(p[0] - q[0], p[1] - q[1]) < MIN_STEP_M) return trail;
  return [...trail.slice(0, -1), [...last, p]];
}

export const useRobot = create<RobotState>((set, get) => ({
  link: 'idle',
  robotConnected: false,
  drawing: false,
  job: null,
  feedback: null,
  result: null,
  trail: [],
  startedAt: null,
  agent: null,

  setLink: (link) => set(link === 'online' ? { link } : { link, agent: null }),

  handle: (msg) => {
    const s = get();
    switch (msg.type) {
      case 'status': {
        const st = msg as unknown as RobotStatus;
        set({
          robotConnected: !!st.robot_connected,
          drawing: !!st.drawing,
          feedback: st.last_feedback ?? s.feedback,
          result: st.last_result ?? null,
          job: st.current_job ?? s.job,
          startedAt: st.drawing ? (s.startedAt ?? Date.now()) : s.startedAt,
        });
        break;
      }
      case 'robot_connected':
        set({ robotConnected: true });
        break;
      case 'robot_disconnected':
        set({ robotConnected: false, drawing: false });
        break;
      case 'goal_sent': {
        const job = msg as unknown as Job;
        set({
          job: { strokes: job.strokes, canvas_width: job.canvas_width, canvas_height: job.canvas_height },
          drawing: true,
          feedback: null,
          result: null,
          trail: [],
          startedAt: Date.now(),
        });
        break;
      }
      case 'feedback': {
        const fb = msg as unknown as Feedback;
        set({
          feedback: fb,
          drawing: true,
          trail: extendTrail(s.trail, fb, !!s.feedback?.pen_down),
          startedAt: s.startedAt ?? Date.now(),
        });
        break;
      }
      case 'result':
        set({ result: msg as unknown as DrawResult, drawing: false });
        break;
      case 'agent_status': {
        const stage = String(msg.stage ?? '');
        set({
          agent:
            stage === 'done'
              ? null
              : {
                  threadId: String(msg.thread_id ?? ''),
                  stage,
                  text: String(msg.text ?? ''),
                  brief: typeof msg.brief === 'string' ? msg.brief : (s.agent?.brief ?? null),
                  attempt: Number(msg.attempt ?? 1),
                  at: Date.now(),
                },
        });
        break;
      }
      default:
        break;
    }
  },
}));
