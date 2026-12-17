#!/usr/bin/env python3
"""
saydraw_bridge: the link between the FastAPI backend and ROS 2.

  FastAPI  <--WebSocket (JSON)-->  this node  <--DrawPath action-->  action server

This node is an action CLIENT, and a WebSocket CLIENT too
(the backend is the WebSocket server at ws://localhost:8000/ws/robot).

Message protocol (JSON text frames):
  FastAPI -> bridge:  {"type": "goal", "strokes": [[[x, y], [x, y], ...], ...],
                       "canvas_width": 0.3, "canvas_height": 0.2}
                      {"type": "cancel"}

  bridge -> FastAPI:  {"type": "accepted"}
                      {"type": "feedback", "stroke_index": 2, "point_index": 6, "progress": 0.4,
                       "pen_down": true, "actual_position": [x, y, theta]}
                      {"type": "result", "success": true,
                       "status": "succeeded" / "aborted" / "canceled" / "rejected" / "failed",
                       "message": "done", "strokes_completed": 7, "elapsed_s": 169.5}
                      {"type": "error", "text": "..."}
  Units: metres, radians, seconds. A point can also be [x, y, z], z is ignored.

Threads (the tricky part):
  - rclpy wants its own loop (spin) and websockets wants the asyncio loop.
  - rclpy.spin() runs in a background thread, so every ROS callback
    (goal response, feedback, result) runs there.
  - asyncio runs in the main thread, so receiving from the backend runs there.
  - ROS thread -> backend: asyncio.run_coroutine_threadsafe(ws.send(...), loop)
  - backend -> ROS: just call the action client, rclpy is fine with that.
"""

import asyncio
import json
import threading

import rclpy
import websockets
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import Point
from rclpy.action import ActionClient
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node

from saydraw_interfaces.action import DrawPath
from saydraw_interfaces.msg import Stroke

RECONNECT_DELAY = 2.0   # seconds before trying the backend again

STATUS_NAMES = {
    GoalStatus.STATUS_SUCCEEDED: 'succeeded',
    GoalStatus.STATUS_ABORTED: 'aborted',
    GoalStatus.STATUS_CANCELED: 'canceled',
}


class SayDrawBridge(Node):

    def __init__(self):
        super().__init__('saydraw_bridge')
        self.declare_parameter('backend_uri', 'ws://localhost:8000/ws/robot')
        self.client = ActionClient(self, DrawPath, 'draw_path')

        self.ws = None                 # WebSocket to the backend, None = not connected
        self.loop = None               # the asyncio loop (main thread)
        self.busy = False              # True from "goal" until the result arrives
        self.goal_handle = None        # set once the action server accepts the goal
        self.cancel_requested = False  # cancel came before the goal was accepted

    # ---------- talking to the backend ----------
    def send_to_backend(self, data):
        """Safe from any thread: hands the send over to the asyncio loop."""
        if self.ws is None or self.loop is None:
            self.get_logger().warning(f'backend not connected, dropping "{data["type"]}"')
            return
        try:
            asyncio.run_coroutine_threadsafe(self.ws.send(json.dumps(data)), self.loop)
        except RuntimeError:
            pass   # loop already closed, we are shutting down

    def send_result(self, success, status, message, strokes_completed=0, elapsed_s=0.0):
        self.send_to_backend({
            'type': 'result',
            'success': success,
            'status': status,
            'message': message,
            'strokes_completed': strokes_completed,
            'elapsed_s': elapsed_s,
        })

    def handle_backend_message(self, raw):
        """Main thread: called for every message from the backend."""
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            self.send_to_backend({'type': 'error', 'text': 'invalid JSON'})
            return

        kind = msg.get('type') if isinstance(msg, dict) else None
        if kind == 'goal':
            self.start_goal(msg)
        elif kind == 'cancel':
            self.cancel_goal()
        else:
            self.send_to_backend({'type': 'error', 'text': f'unknown message type: {kind}'})

    def on_backend_lost(self):
        """No backend = nobody can press stop. So stop the drawing to be safe."""
        if self.goal_handle is not None:
            self.get_logger().warning('lost the backend while drawing, canceling the goal')
            self.goal_handle.cancel_goal_async()
        elif self.busy:
            self.cancel_requested = True

    # ---------- action client ----------
    def start_goal(self, msg):
        if self.busy:
            self.send_to_backend({'type': 'error', 'text': 'already drawing, cancel first'})
            return
        if not self.client.server_is_ready():
            self.send_result(False, 'failed', 'action server is not running')
            return

        # JSON -> DrawPath.Goal
        try:
            goal = DrawPath.Goal()
            for points in msg['strokes']:
                stroke = Stroke()
                for p in points:
                    stroke.points.append(Point(x=float(p[0]), y=float(p[1]), z=0.0))
                goal.strokes.append(stroke)
            goal.canvas_width = float(msg['canvas_width'])
            goal.canvas_height = float(msg['canvas_height'])
        except (KeyError, IndexError, TypeError, ValueError) as e:
            self.send_result(False, 'failed', f'bad goal message: {e}')
            return

        self.busy = True
        self.cancel_requested = False
        n_points = sum(len(s.points) for s in goal.strokes)
        self.get_logger().info(f'sending goal: {len(goal.strokes)} strokes, {n_points} points')

        future = self.client.send_goal_async(goal, feedback_callback=self.on_feedback)
        future.add_done_callback(self.on_goal_response)

    def on_goal_response(self, future):
        """ROS thread: the action server said yes or no."""
        goal_handle = future.result()
        if not goal_handle.accepted:
            self.busy = False
            self.get_logger().warning('goal rejected')
            self.send_result(False, 'rejected', 'goal rejected by the action server')
            return

        self.goal_handle = goal_handle
        self.get_logger().info('goal accepted')
        self.send_to_backend({'type': 'accepted'})
        goal_handle.get_result_async().add_done_callback(self.on_result)

        if self.cancel_requested:   # stop was pressed while we waited for "accepted"
            goal_handle.cancel_goal_async()

    def on_feedback(self, feedback_msg):
        """ROS thread: called every time the action server publishes feedback."""
        fb = feedback_msg.feedback
        self.send_to_backend({
            'type': 'feedback',
            'stroke_index': fb.stroke_index,
            'point_index': fb.point_index,
            'progress': fb.progress,
            'pen_down': fb.pen_down,
            'actual_position': [fb.x, fb.y, fb.theta],
        })

    def on_result(self, future):
        """ROS thread: the drawing is over (finished, aborted or canceled)."""
        response = future.result()
        result = response.result
        status = STATUS_NAMES.get(response.status, 'unknown')

        self.busy = False
        self.goal_handle = None
        self.cancel_requested = False
        self.get_logger().info(f'drawing {status}: {result.message}')
        self.send_result(result.success, status, result.message,
                         result.strokes_completed, result.elapsed_s)

    def cancel_goal(self):
        if not self.busy:
            self.send_to_backend({'type': 'error', 'text': 'nothing to cancel'})
            return
        if self.goal_handle is None:
            self.cancel_requested = True   # on_goal_response() will cancel it
            return
        self.get_logger().info('canceling the drawing')
        self.goal_handle.cancel_goal_async()
        # no need to wait: on_result() fires with status "canceled"


async def backend_loop(node):
    """Main thread: stay connected to the backend, reconnect when it drops."""
    node.loop = asyncio.get_running_loop()
    uri = node.get_parameter('backend_uri').value

    while rclpy.ok():
        try:
            async with websockets.connect(uri) as ws:
                node.ws = ws
                node.get_logger().info(f'connected to the backend at {uri}')
                async for raw in ws:   # ends when the backend closes the connection
                    node.handle_backend_message(raw)
        except (OSError, websockets.exceptions.WebSocketException) as e:
            # throttle so we don't print this every 2 s while the backend is off
            node.get_logger().warning(f'backend not reachable ({e}), retrying...',
                                      throttle_duration_sec=10.0)

        if node.ws is not None:   # we were connected and lost it
            node.get_logger().warning('backend connection lost')
            node.ws = None
            node.on_backend_lost()

        await asyncio.sleep(RECONNECT_DELAY)


def spin_ros(node):
    """Background thread: runs all the ROS callbacks."""
    try:
        rclpy.spin(node)
    except ExternalShutdownException:
        pass   # rclpy was shut down (Ctrl+C), that's fine


def main(args=None):
    rclpy.init(args=args)
    node = SayDrawBridge()

    ros_thread = threading.Thread(target=spin_ros, args=(node,), daemon=True)
    ros_thread.start()

    try:
        asyncio.run(backend_loop(node))
    except KeyboardInterrupt:
        pass
    finally:
        if rclpy.ok():
            rclpy.shutdown()   # makes rclpy.spin() in the other thread return
        ros_thread.join(timeout=2.0)


if __name__ == '__main__':
    main()
