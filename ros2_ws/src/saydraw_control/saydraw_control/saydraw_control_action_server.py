#!/usr/bin/env python3
"""
SayDraw control action server (turtlesim version).

The bridge sends a DrawPath goal: a list of strokes (each a list of points in
canvas coordinates) plus the canvas size. This node draws them in turtlesim.

How it is built:
  - execute_callback owns the goal's lifetime: it prepares the drawing, waits on
    a Future, then turns the reported outcome into the action result.
  - control_loop (a 50 Hz timer) is the whole state machine. Every state and every
    transition is in that one function; the other methods are small helpers.

State machine:

    idle --goal--> pen_up --> travel --> pen_down --> draw --+
                     ^                                       |
                     +------------- stroke done -------------+
                     |
                     +--> (no strokes left) --> idle   [SUCCEEDED]

    cancel / error  -->  stopping (stop, lift pen)  -->  idle   [CANCELED / ABORTED]
"""

import math
import time
from enum import Enum

import rclpy
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.action.server import ServerGoalHandle
from rclpy.node import Node
from rclpy.task import Future

from geometry_msgs.msg import Twist
from turtlesim.msg import Pose
from turtlesim.srv import SetPen

from saydraw_interfaces.action import DrawPath


# ---------- timing ----------
CONTROL_PERIOD = 0.02        # s, 50 Hz (turtlesim publishes pose at ~62 Hz)
FEEDBACK_PERIOD = 0.1        # s, 10 Hz
PEN_TIMEOUT = 5.0            # s, max wait for set_pen (service missing OR no answer)

# ---------- canvas -> turtlesim ----------
ARENA_MIN, ARENA_MAX = 1.0, 10.0   # turtlesim window is ~0..11, keep a margin from the walls
FLIP_Y = False                      # True if the bridge sends SVG-style coords (y pointing DOWN)
CANVAS_TOL = 1e-4                   # m; canvas size arrives as float32, points as float64

# ---------- corner detection ----------
CORNER_ANGLE = 0.5           # rad (~29 deg); a sharper turn than this = corner
SAME_POINT = 1e-3            # points closer than this have no meaningful direction between them

# ---------- precise mode: turn in place, then drive dead straight ----------
ARRIVED = 0.02               # already this close = reached, don't even turn
ALIGN_TOL = 0.002            # rad (~0.1 deg); how exactly to face the target before driving
K_TURN, MAX_TURN, MIN_TURN = 6.0, 4.0, 0.05
K_DRIVE, MAX_DRIVE = 3.0, 2.0
STOP_AHEAD = 0.01            # stop when the target is less than this far in front of us

# ---------- smooth mode: steer while driving (points along a curve) ----------
SMOOTH_REACHED = 0.2         # roll past a point once within this radius
K_STEER, MAX_STEER = 5.0, 6.0
CRUISE = 1.5
FACE_TOL = 0.3               # rad; only drive forward when roughly facing the point


class Status(Enum):
    SUCCEEDED = "succeeded"
    CANCELED = "canceled"
    ABORTED = "aborted"


class PenError(Exception):
    """The set_pen service failed or never answered."""


# ============ pure geometry (no ROS, easy to test) ============

def wrap_angle(a):
    """Fold any angle into [-pi, pi]."""
    return math.atan2(math.sin(a), math.cos(a))


def path_length(path):
    return sum(math.dist(path[i - 1], path[i]) for i in range(1, len(path)))


def is_corner(path, i):
    """True if the path turns sharply at point i (so the turtle must stop exactly there).

    The first and last points always count as corners: we start from a standstill
    and the pen lifts right after the last one.
    """
    if i == 0 or i == len(path) - 1:
        return True

    p = path[i]
    # Use the nearest neighbours that are actually somewhere else:
    # a (near-)duplicate point has no direction, which would hide a real corner.
    j = i - 1
    while j > 0 and math.dist(path[j], p) < SAME_POINT:
        j -= 1
    k = i + 1
    while k < len(path) - 1 and math.dist(path[k], p) < SAME_POINT:
        k += 1

    ax, ay = p[0] - path[j][0], p[1] - path[j][1]          # incoming segment
    bx, by = path[k][0] - p[0], path[k][1] - p[1]          # outgoing segment
    if math.hypot(ax, ay) < SAME_POINT or math.hypot(bx, by) < SAME_POINT:
        return True                                         # can't tell -> be careful

    turn = math.atan2(ax * by - ay * bx, ax * bx + ay * by)  # signed angle between them
    return abs(turn) > CORNER_ANGLE


def progress_along(a, b, c):
    """How far point c has got along segment a->b, in length units (0 .. |ab|)."""
    abx, aby = b[0] - a[0], b[1] - a[1]
    seg_sq = abx * abx + aby * aby
    if seg_sq == 0.0:
        return 0.0
    t = ((c[0] - a[0]) * abx + (c[1] - a[1]) * aby) / seg_sq
    t = max(0.0, min(1.0, t))
    return t * math.sqrt(seg_sq)


class SayDrawControlActionServer(Node):

    def __init__(self):
        super().__init__("saydraw_control_action_server")

        # robot I/O
        self.current_pose_: Pose | None = None
        self.cmd_vel_pub_ = self.create_publisher(Twist, "/turtle1/cmd_vel", 10)
        self.pose_sub_ = self.create_subscription(Pose, "/turtle1/pose", self.callback_pose, 10)
        self.set_pen_client_ = self.create_client(SetPen, "/turtle1/set_pen")

        # goal bookkeeping
        self.state_ = "idle"
        self.busy_ = False                       # set in goal_callback, the moment we accept
        self.active_goal_handle_: ServerGoalHandle | None = None
        self.execution_future_: Future | None = None
        self.pending_outcome_: tuple[Status, str] | None = None   # used while "stopping"

        # the drawing (turtlesim coordinates)
        self.paths_: list[list[tuple[float, float]]] = []
        self.corners_: list[list[bool]] = []
        self.stroke_index_ = 0
        self.point_index_ = 0
        self.scale_, self.offset_x_, self.offset_y_, self.canvas_h_ = 1.0, 0.0, 0.0, 0.0

        # progress
        self.total_length_ = 0.0
        self.completed_length_ = 0.0
        self.last_feedback_time_ = 0.0

        # pen
        self.pen_future_: Future | None = None
        self.pen_wait_start_: float | None = None
        self.pen_is_down_ = False                # last state turtlesim CONFIRMED

        # motion
        self.heading_locked_ = False

        self.timer_ = self.create_timer(CONTROL_PERIOD, self.on_timer)
        self.action_server_ = ActionServer(
            self, DrawPath, "draw_path",
            self.execute_callback,
            goal_callback=self.goal_callback,
            cancel_callback=self.cancel_callback,
        )
        self.get_logger().info("SayDraw action server ready on 'draw_path'")

    # ============ action callbacks ============

    def goal_callback(self, goal: DrawPath.Goal) -> GoalResponse:
        if self.busy_:
            self.get_logger().warn("Rejected goal: already drawing")
            return GoalResponse.REJECT
        if goal.canvas_width <= 0 or goal.canvas_height <= 0:
            self.get_logger().warn("Rejected goal: canvas size must be positive")
            return GoalResponse.REJECT
        if not goal.strokes:
            self.get_logger().warn("Rejected goal: no strokes")
            return GoalResponse.REJECT
        if any(len(stroke.points) < 2 for stroke in goal.strokes):
            self.get_logger().warn("Rejected goal: every stroke needs at least 2 points")
            return GoalResponse.REJECT

        # every point must be on the canvas (a goal sent from the CLI skips the backend's check)
        # NaN / inf fail these comparisons too, so they get rejected here as well
        max_x = goal.canvas_width + CANVAS_TOL
        max_y = goal.canvas_height + CANVAS_TOL
        for s, stroke in enumerate(goal.strokes):
            for p in stroke.points:
                if not (-CANVAS_TOL <= p.x <= max_x and -CANVAS_TOL <= p.y <= max_y):
                    self.get_logger().warn(
                        f"Rejected goal: stroke {s} has point ({p.x:.3f}, {p.y:.3f}) outside the "
                        f"{goal.canvas_width:.3f} x {goal.canvas_height:.3f} canvas")
                    return GoalResponse.REJECT

        self.busy_ = True        # claim the server NOW, before execute_callback runs
        return GoalResponse.ACCEPT

    def cancel_callback(self, goal_handle: ServerGoalHandle) -> CancelResponse:
        return CancelResponse.ACCEPT     # control_loop notices and stops safely

    async def execute_callback(self, goal_handle: ServerGoalHandle):
        start_time = time.monotonic()
        try:
            self.start_drawing(goal_handle)
            status, message = await self.execution_future_     # control_loop resolves this

            result = DrawPath.Result()
            result.success = status is Status.SUCCEEDED
            result.message = message
            result.strokes_completed = self.stroke_index_
            result.elapsed_s = time.monotonic() - start_time

            if status is Status.SUCCEEDED:
                goal_handle.succeed()
            elif status is Status.CANCELED:
                goal_handle.canceled()
            else:
                goal_handle.abort()
            self.get_logger().info(f"Drawing {status.value}: {message}")
            return result
        finally:
            # Runs on success AND if anything above raised (rclpy then aborts the goal).
            self.stop()
            self.state_ = "idle"
            self.reset_pen_request()
            self.active_goal_handle_ = None
            self.execution_future_ = None
            self.pending_outcome_ = None
            self.busy_ = False

    def start_drawing(self, goal_handle: ServerGoalHandle):
        request = goal_handle.request
        self.set_canvas(request.canvas_width, request.canvas_height)

        self.paths_ = [[self.to_turtle(p.x, p.y) for p in stroke.points] for stroke in request.strokes]
        self.corners_ = [[is_corner(path, i) for i in range(len(path))] for path in self.paths_]
        self.total_length_ = sum(path_length(path) for path in self.paths_)
        self.completed_length_ = 0.0

        self.stroke_index_ = 0
        self.point_index_ = 0
        self.heading_locked_ = False
        self.reset_pen_request()
        self.pending_outcome_ = None
        self.last_feedback_time_ = 0.0

        self.execution_future_ = Future()
        self.active_goal_handle_ = goal_handle
        n_points = sum(len(path) for path in self.paths_)
        self.get_logger().info(f"New drawing: {len(self.paths_)} strokes, {n_points} points")
        self.state_ = "pen_up"   # LAST: the timer only starts acting once everything is ready

    # ============ main loop: the whole state machine ============

    def on_timer(self):
        """Safety net around control_loop: a bug must not kill the node or hang the goal."""
        try:
            self.control_loop()
        except Exception as e:
            self.get_logger().error(f"control_loop crashed: {e!r}")
            if self.state_ == "stopping":
                self.finish_execution(Status.ABORTED, f"internal error while stopping: {e}")
            elif self.state_ != "idle":
                self.begin_stop(Status.ABORTED, f"internal error: {e}")

    def control_loop(self):
        # ---------- idle: no goal, nothing to do ----------
        if self.state_ == "idle":
            return

        # ---------- stopping: after cancel / error, lift the pen, THEN report ----------
        if self.state_ == "stopping":
            self.stop()
            try:
                if not self.pen_step(up=True):
                    return                                    # still waiting for the pen
            except PenError as e:
                _, reason = self.pending_outcome_
                self.finish_execution(Status.ABORTED, f"{reason}; then failed to lift the pen: {e}")
                return                                        # -> idle
            self.finish_execution(*self.pending_outcome_)
            return                                            # -> idle

        # ---------- cancel requested: stop safely ----------
        if self.active_goal_handle_.is_cancel_requested:
            self.begin_stop(Status.CANCELED, "canceled by client")
            return                                            # -> stopping

        self.publish_feedback()                               # rate-limited to 10 Hz

        # ---------- pen_up / pen_down: wait until turtlesim confirms ----------
        # (no pose needed: the turtle is standing still)
        if self.state_ in ("pen_up", "pen_down"):
            try:
                if not self.pen_step(up=(self.state_ == "pen_up")):
                    return                                    # still waiting for the pen
            except PenError as e:
                # the pen service itself is broken, so don't try to lift it again
                self.finish_execution(Status.ABORTED, str(e))
                return                                        # -> idle

            if self.state_ == "pen_down":
                self.state_ = "draw"                          # pen is down -> draw the stroke
            elif self.stroke_index_ >= len(self.paths_):
                self.finish_execution(Status.SUCCEEDED, "drawing finished")
            else:
                self.state_ = "travel"                        # pen is up -> go to next stroke
            return

        # ---------- moving states need a pose ----------
        if self.current_pose_ is None:
            return

        # ---------- travel: pen up, drive to the first point of the stroke ----------
        if self.state_ == "travel":
            start = self.paths_[self.stroke_index_][0]
            # precise: the pen goes down right here, so we must be exactly on the start point
            if self.go_to(start, precise=True):
                self.point_index_ = 1
                self.state_ = "pen_down"
            return

        # ---------- draw: pen down, follow the stroke point by point ----------
        if self.state_ == "draw":
            path = self.paths_[self.stroke_index_]
            corners = self.corners_[self.stroke_index_]
            i = self.point_index_

            # precise if heading INTO a corner or leaving FROM one
            # (otherwise smooth mode would round the corner off on the way out)
            precise = corners[i] or corners[i - 1]
            if not self.go_to(path[i], precise):
                return                                        # not there yet

            self.completed_length_ += math.dist(path[i - 1], path[i])
            if i + 1 < len(path):
                self.point_index_ += 1                        # next point of this stroke
                return

            # stroke done: always lift the pen; the pen_up state decides what comes next
            self.stroke_index_ += 1
            self.point_index_ = 0
            self.state_ = "pen_up"
            return

    # ============ ending a goal ============

    def begin_stop(self, status: Status, message: str):
        """Cancel or failure: stop moving and go to "stopping" (which lifts the pen)."""
        self.stop()
        self.heading_locked_ = False
        self.reset_pen_request()     # forget any in-flight request; our pen-up is queued after it
        self.pending_outcome_ = (status, message)
        self.state_ = "stopping"

    def finish_execution(self, status: Status, message: str):
        """Go idle and report the outcome to execute_callback. Safe to call more than once."""
        self.stop()
        if self.execution_future_ is not None and not self.execution_future_.done():
            # The 10 Hz feedback never sees the final pen-up, so send one last feedback now:
            # the app then sees the real end state (pen up, final progress) and not a stale one.
            try:
                self.publish_feedback(force=True)
            except Exception as e:
                self.get_logger().warn(f"final feedback failed: {e!r}")   # never block the result
        self.state_ = "idle"
        self.heading_locked_ = False
        self.reset_pen_request()
        if self.execution_future_ is not None and not self.execution_future_.done():
            self.execution_future_.set_result((status, message))

    # ============ pen ============

    def request_pen(self, up: bool):
        """Only builds and sends the request. Waiting and timeouts live in pen_step."""
        if not self.set_pen_client_.service_is_ready():
            return
        request = SetPen.Request()
        request.r, request.g, request.b = 255, 255, 255
        request.width = 3
        request.off = 1 if up else 0
        self.pen_future_ = self.set_pen_client_.call_async(request)

    def reset_pen_request(self):
        self.pen_future_ = None
        self.pen_wait_start_ = None

    def pen_step(self, up: bool) -> bool:
        """Push one pen change forward by one tick.

        Returns True once turtlesim confirmed it, False while still waiting.
        Raises PenError if the service fails or doesn't answer within PEN_TIMEOUT.
        """
        now = time.monotonic()
        if self.pen_wait_start_ is None:
            self.pen_wait_start_ = now
        if now - self.pen_wait_start_ > PEN_TIMEOUT:
            self.reset_pen_request()
            raise PenError(f"set_pen: no response within {PEN_TIMEOUT:.0f}s")

        if self.pen_future_ is None:
            self.request_pen(up)          # no-op until the service is available
            return False
        if not self.pen_future_.done():
            return False

        try:
            self.pen_future_.result()
        except Exception as e:
            self.reset_pen_request()
            raise PenError(f"set_pen failed: {e}") from e

        self.reset_pen_request()
        self.pen_is_down_ = not up
        return True

    # ============ motion ============

    def stop(self):
        self.cmd_vel_pub_.publish(Twist())

    def go_to(self, target, precise: bool) -> bool:
        """One control step toward target. Returns True when it is reached.

        precise=True  -> turn IN PLACE until facing the target very exactly, then LOCK the
                         heading and drive with zero steering: a perfectly straight line.
                         Stops when the target is no longer in front of us.
        precise=False -> steer while driving at a constant speed and roll past the point
                         once close enough (for the many small steps along a curve).
        """
        pose = self.current_pose_
        dx, dy = target[0] - pose.x, target[1] - pose.y
        distance = math.hypot(dx, dy)
        heading_error = wrap_angle(math.atan2(dy, dx) - pose.theta)

        cmd = Twist()
        if precise:
            if not self.heading_locked_:
                if distance < ARRIVED:
                    self.stop()
                    return True
                if abs(heading_error) > ALIGN_TOL:
                    # Phase 1: rotate in place. The minimum speed stops it crawling forever.
                    turn = K_TURN * heading_error
                    turn = math.copysign(max(abs(turn), MIN_TURN), turn)
                    cmd.angular.z = max(-MAX_TURN, min(MAX_TURN, turn))
                    self.cmd_vel_pub_.publish(cmd)
                    return False
                self.heading_locked_ = True

            # Phase 2: heading locked, angular = 0. Only look at how far the target is AHEAD;
            # a tiny sideways error no longer makes us turn (and dance around the point).
            ahead = dx * math.cos(pose.theta) + dy * math.sin(pose.theta)
            if ahead < STOP_AHEAD:
                self.heading_locked_ = False
                self.stop()
                return True
            cmd.linear.x = min(MAX_DRIVE, K_DRIVE * ahead)
        else:
            if distance < SMOOTH_REACHED:
                return True               # keep rolling: no stop between curve points
            cmd.angular.z = max(-MAX_STEER, min(MAX_STEER, K_STEER * heading_error))
            if abs(heading_error) < FACE_TOL:
                cmd.linear.x = CRUISE

        self.cmd_vel_pub_.publish(cmd)
        return False

    def callback_pose(self, pose: Pose):
        self.current_pose_ = pose

    # ============ coordinates ============

    def set_canvas(self, width, height):
        """Fit the canvas into the turtlesim arena, centred, keeping the aspect ratio."""
        span = ARENA_MAX - ARENA_MIN
        self.scale_ = span / max(width, height)
        self.offset_x_ = ARENA_MIN + (span - width * self.scale_) / 2
        self.offset_y_ = ARENA_MIN + (span - height * self.scale_) / 2
        self.canvas_h_ = height

    def to_turtle(self, x, y):
        if FLIP_Y:
            y = self.canvas_h_ - y
        return (self.offset_x_ + x * self.scale_, self.offset_y_ + y * self.scale_)

    def from_turtle(self, x, y):
        cx = (x - self.offset_x_) / self.scale_
        cy = (y - self.offset_y_) / self.scale_
        if FLIP_Y:
            cy = self.canvas_h_ - cy
        return cx, cy

    # ============ feedback ============

    def progress(self) -> float:
        if self.total_length_ <= 0.0:
            return 1.0 if self.stroke_index_ >= len(self.paths_) else 0.0
        done = self.completed_length_
        if self.state_ == "draw" and self.current_pose_ is not None:
            path = self.paths_[self.stroke_index_]
            a, b = path[self.point_index_ - 1], path[self.point_index_]
            done += progress_along(a, b, (self.current_pose_.x, self.current_pose_.y))
        return max(0.0, min(1.0, done / self.total_length_))

    def publish_feedback(self, force: bool = False):
        """Rate-limited to FEEDBACK_PERIOD; force=True skips the limit (used once, at the end)."""
        now = time.monotonic()
        if self.active_goal_handle_ is None or self.current_pose_ is None:
            return
        if not force and now - self.last_feedback_time_ < FEEDBACK_PERIOD:
            return
        self.last_feedback_time_ = now

        pose = self.current_pose_
        x, y = self.from_turtle(pose.x, pose.y)        # report in the bridge's (canvas) frame
        theta = -pose.theta if FLIP_Y else pose.theta

        feedback = DrawPath.Feedback()
        feedback.stroke_index = min(self.stroke_index_, len(self.paths_) - 1)
        feedback.point_index = self.point_index_
        feedback.pen_down = self.pen_is_down_
        feedback.progress = float(self.progress())
        feedback.x, feedback.y, feedback.theta = float(x), float(y), float(theta)
        self.active_goal_handle_.publish_feedback(feedback)


def main(args=None):
    rclpy.init(args=args)
    node = SayDrawControlActionServer()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if rclpy.ok():
            node.stop()      # don't leave the turtle driving on its last command
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()