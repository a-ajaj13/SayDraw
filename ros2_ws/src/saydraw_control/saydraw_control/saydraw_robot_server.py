#!/usr/bin/env python3
"""
SayDraw action server for the REAL robot (the turtlesim one is saydraw_control_action_server.py).

Same action ('draw_path', DrawPath) and the same state machine as the turtlesim version, but it talks
to the ESP32 firmware:
    /cmd_vel  geometry_msgs/Twist     sent every control tick while moving (the firmware stops the
                                      wheels after 500 ms without a command)
    /pen      std_msgs/Bool           true = pen down. Nothing confirms it, so we wait PEN_SETTLE
    /odom     nav_msgs/Odometry       wheel odometry from the ESP32 (or /odometry/filtered, see params)

Where the drawing goes on the paper:
    Put the PEN on the bottom-left corner of the drawing area, robot facing RIGHT along the bottom edge.
    That pose (read from /odom when the goal starts) becomes canvas (0, 0) with canvas +x = robot forward
    and canvas +y = robot's left. The backend sends canvas coordinates in metres, y up, origin bottom-left.

State machine:

    idle --goal--> pen_up --> travel --> pen_down --> draw --+
                     ^                                       |
                     +------------- stroke done -------------+
                     |
                     +--> (no strokes left) --> idle   [SUCCEEDED]

    cancel / error  -->  stopping (stop, lift pen)  -->  idle   [CANCELED / ABORTED]

Parameters (ros2 run ... --ros-args -p name:=value):
    odom_topic    "/odom"   use "/odometry/filtered" once the EKF runs
    draw_speed    0.04      m/s with the pen down
    travel_speed  0.08      m/s with the pen up
    turn_speed    0.8       rad/s, max turning in place
    pen_settle    0.8       s to wait after every pen change (firmware ramp + retries take ~0.7 s)
    pen_offset    0.0       m, pen tip AHEAD (+) / behind (-) the line through both wheel centres
    pen_left      0.0       m, pen tip LEFT (+) / right (-) of the middle point between the wheels
    pen_fixed     false     the pen can't lift (no servo): skip the pen waits, and the drawing starts
                            where the pen is now (its first point), so there is no drawn line to get there

Pen not on the axle middle:
    Turning in place swings an off-centre pen round in an arc (a hook at every corner). So the server
    always tracks the PEN TIP, not the robot centre:
      |pen_offset| <  5 mm: turn about the pen tip (forward speed = turn rate * pen_left), then drive
      |pen_offset| >= 5 mm: steer the pen tip straight along the path. A pen ahead of/behind the axle
                            can be moved in any direction, so corners need no turning in place: the
                            pen keeps drawing the line and the body swings round behind it.
"""

import math
import time
from enum import Enum

import rclpy
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.action.server import ServerGoalHandle
from rclpy.node import Node
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.task import Future

from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from std_msgs.msg import Bool

from saydraw_interfaces.action import DrawPath


# ---------- timing ----------
CONTROL_PERIOD = 0.02        # s, 50 Hz
FEEDBACK_PERIOD = 0.1        # s, 10 Hz
ODOM_STALE = 0.5             # s without /odom -> stand still and wait
ODOM_LOST = 5.0              # s without /odom -> give up (robot off / Wi-Fi gone)
PEN_TIMEOUT = 5.0            # s with nobody subscribed to /pen -> give up
CANVAS_TOL = 1e-4            # m; canvas size arrives as float32, points as float64

# ---------- path clean-up / corners ----------
MIN_POINT_GAP = 0.001        # m; drop points closer than this to the previous one
CORNER_ANGLE = 0.5           # rad (~29 deg); a sharper turn than this = corner (stop and turn in place)
SAME_POINT = 1e-3

# ---------- precise mode: turn in place, then drive straight ----------
ARRIVED = 0.003              # m; already this close = reached, don't even turn
ALIGN_TOL = 0.03             # rad (~2 deg); facing the target this well -> start driving (HOLD fixes the rest)
K_TURN, MIN_TURN = 3.0, 0.15 # rad/s per rad; minimum so it doesn't stall in the motor dead zone
K_DRIVE, MIN_DRIVE = 1.5, 0.015
STOP_AHEAD = 0.002           # m; stop when the target is less than this far in front
HOLD_FROM = 0.02             # m; while the target is further ahead than this, keep steering at it
K_HOLD, MAX_HOLD = 2.0, 0.4  # gentle steering on the straight (fixes small drift, no dancing)

# ---------- pen-tip steering (|pen_offset| >= PEN_TRACK_MIN) ----------
PEN_TRACK_MIN = 0.005        # m; pen at least this far ahead/behind the axle -> steer the pen tip directly
K_LINE = 4.0                 # 1/s; pull the pen back onto the segment's line (precise mode)

# ---------- smooth mode: steer while driving (points along a curve) ----------
SMOOTH_REACHED = 0.01        # m; roll past a curve point once this close (curve points are ~3 mm apart)
K_STEER, MAX_STEER = 4.0, 1.5
FACE_TOL = 0.6               # rad; only drive forward when roughly facing the point


class Status(Enum):
    SUCCEEDED = "succeeded"
    CANCELED = "canceled"
    ABORTED = "aborted"


class PenError(Exception):
    """Nobody is listening on /pen (the robot is not connected)."""


# ============ pure geometry (no ROS) ============

def wrap_angle(a):
    return math.atan2(math.sin(a), math.cos(a))


def path_length(path):
    return sum(math.dist(path[i - 1], path[i]) for i in range(1, len(path)))


def thin_path(path):
    """Drop points that are (almost) on top of the previous one; always keep the last point."""
    out = [path[0]]
    for p in path[1:]:
        if math.dist(out[-1], p) >= MIN_POINT_GAP:
            out.append(p)
    if len(out) == 1:
        out.append(path[-1])     # a stroke shorter than 1 mm: keep it as a dot
    elif out[-1] != path[-1]:
        out[-1] = path[-1]
    return out


def is_corner(path, i):
    """True if the path turns sharply at point i (the robot must stop exactly there)."""
    if i == 0 or i == len(path) - 1:
        return True
    p = path[i]
    j = i - 1
    while j > 0 and math.dist(path[j], p) < SAME_POINT:
        j -= 1
    k = i + 1
    while k < len(path) - 1 and math.dist(path[k], p) < SAME_POINT:
        k += 1
    ax, ay = p[0] - path[j][0], p[1] - path[j][1]
    bx, by = path[k][0] - p[0], path[k][1] - p[1]
    if math.hypot(ax, ay) < SAME_POINT or math.hypot(bx, by) < SAME_POINT:
        return True
    turn = math.atan2(ax * by - ay * bx, ax * bx + ay * by)
    return abs(turn) > CORNER_ANGLE


def progress_along(a, b, c):
    abx, aby = b[0] - a[0], b[1] - a[1]
    seg_sq = abx * abx + aby * aby
    if seg_sq == 0.0:
        return 0.0
    t = ((c[0] - a[0]) * abx + (c[1] - a[1]) * aby) / seg_sq
    return max(0.0, min(1.0, t)) * math.sqrt(seg_sq)


def yaw_from_quaternion(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class Pose2D:
    def __init__(self, x, y, theta):
        self.x, self.y, self.theta = x, y, theta


class SayDrawRobotServer(Node):

    def __init__(self):
        super().__init__("saydraw_robot_server")

        self.odom_topic_ = self.declare_parameter("odom_topic", "/odom").value
        self.draw_speed_ = self.declare_parameter("draw_speed", 0.04).value
        self.travel_speed_ = self.declare_parameter("travel_speed", 0.08).value
        self.turn_speed_ = self.declare_parameter("turn_speed", 0.8).value
        self.pen_settle_ = self.declare_parameter("pen_settle", 0.8).value
        any_number = ParameterDescriptor(dynamic_typing=True)          # so "pen_left:=0" works too
        self.pen_offset_ = float(self.declare_parameter("pen_offset", 0.0, any_number).value)
        self.pen_left_ = float(self.declare_parameter("pen_left", 0.0, any_number).value)
        self.pen_fixed_ = self.declare_parameter("pen_fixed", False).value
        self.track_pen_ = abs(self.pen_offset_) >= PEN_TRACK_MIN

        # robot I/O
        self.pose_: Pose2D | None = None          # PEN position + robot heading, in the odom frame
        self.last_odom_time_ = 0.0
        self.cmd_vel_pub_ = self.create_publisher(Twist, "/cmd_vel", 10)
        self.pen_pub_ = self.create_publisher(Bool, "/pen", 10)
        self.odom_sub_ = self.create_subscription(Odometry, self.odom_topic_, self.callback_odom, 10)

        # goal bookkeeping
        self.state_ = "idle"
        self.busy_ = False
        self.active_goal_handle_: ServerGoalHandle | None = None
        self.execution_future_: Future | None = None
        self.pending_outcome_: tuple[Status, str] | None = None

        # the drawing, already moved into the odom frame
        self.paths_: list[list[tuple[float, float]]] = []
        self.corners_: list[list[bool]] = []
        self.stroke_index_ = 0
        self.point_index_ = 0
        self.origin_ = (0.0, 0.0, 0.0)            # odom pose of canvas (0, 0): x, y, heading

        # progress
        self.total_length_ = 0.0
        self.completed_length_ = 0.0
        self.last_feedback_time_ = 0.0

        # pen
        self.pen_wait_start_: float | None = None
        self.pen_last_send_ = 0.0
        self.pen_is_down_ = False

        # motion
        self.heading_locked_ = False
        self.segment_dir_: tuple[float, float] | None = None   # pen-tip steering: direction of this segment

        self.timer_ = self.create_timer(CONTROL_PERIOD, self.on_timer)
        self.action_server_ = ActionServer(
            self, DrawPath, "draw_path",
            self.execute_callback,
            goal_callback=self.goal_callback,
            cancel_callback=self.cancel_callback,
        )
        self.get_logger().info(
            f"SayDraw ROBOT server ready on 'draw_path' (odom: {self.odom_topic_}, "
            f"draw {self.draw_speed_} m/s, travel {self.travel_speed_} m/s, pen {self.pen_offset_:+.3f} m ahead "
            f"{self.pen_left_:+.3f} m left -> {'steer the pen tip' if self.track_pen_ else 'turn about the pen tip'}"
            f"{', PEN FIXED (always down)' if self.pen_fixed_ else ''})")

    # ============ action callbacks ============

    def odom_age(self) -> float:
        return time.monotonic() - self.last_odom_time_

    def goal_callback(self, goal: DrawPath.Goal) -> GoalResponse:
        if self.busy_:
            self.get_logger().warn("Rejected goal: already drawing")
            return GoalResponse.REJECT
        if self.pose_ is None or self.odom_age() > ODOM_STALE:
            self.get_logger().warn(f"Rejected goal: no {self.odom_topic_} from the robot (is it connected?)")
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
        max_x = goal.canvas_width + CANVAS_TOL
        max_y = goal.canvas_height + CANVAS_TOL
        for s, stroke in enumerate(goal.strokes):
            for p in stroke.points:
                if not (-CANVAS_TOL <= p.x <= max_x and -CANVAS_TOL <= p.y <= max_y):
                    self.get_logger().warn(
                        f"Rejected goal: stroke {s} has point ({p.x:.3f}, {p.y:.3f}) outside the "
                        f"{goal.canvas_width:.3f} x {goal.canvas_height:.3f} canvas")
                    return GoalResponse.REJECT
        self.busy_ = True
        return GoalResponse.ACCEPT

    def cancel_callback(self, goal_handle: ServerGoalHandle) -> CancelResponse:
        return CancelResponse.ACCEPT

    async def execute_callback(self, goal_handle: ServerGoalHandle):
        start_time = time.monotonic()
        try:
            self.start_drawing(goal_handle)
            status, message = await self.execution_future_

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
            self.stop()
            self.state_ = "idle"
            self.reset_pen_request()
            self.active_goal_handle_ = None
            self.execution_future_ = None
            self.pending_outcome_ = None
            self.busy_ = False

    def start_drawing(self, goal_handle: ServerGoalHandle):
        request = goal_handle.request
        canvas_paths = [thin_path([(p.x, p.y) for p in stroke.points]) for stroke in request.strokes]

        # canvas (0,0) = where the pen is now. Pen fixed: the pen is on the FIRST POINT instead, so
        # nothing gets drawn on the way there (canvas still points +x = robot forward).
        th = self.pose_.theta
        fx, fy = canvas_paths[0][0] if self.pen_fixed_ else (0.0, 0.0)
        self.origin_ = (self.pose_.x - fx * math.cos(th) + fy * math.sin(th),
                        self.pose_.y - fx * math.sin(th) - fy * math.cos(th), th)

        self.paths_ = [[self.to_odom(x, y) for x, y in path] for path in canvas_paths]
        self.corners_ = [[is_corner(path, i) for i in range(len(path))] for path in self.paths_]
        self.total_length_ = sum(path_length(path) for path in self.paths_)
        self.completed_length_ = 0.0

        self.stroke_index_ = 0
        self.point_index_ = 0
        self.heading_locked_ = False
        self.segment_dir_ = None
        self.reset_pen_request()
        self.pending_outcome_ = None
        self.last_feedback_time_ = 0.0

        self.execution_future_ = Future()
        self.active_goal_handle_ = goal_handle
        n_points = sum(len(path) for path in self.paths_)
        self.get_logger().info(
            f"New drawing: {len(self.paths_)} strokes, {n_points} points, "
            f"{self.total_length_:.2f} m of pen-down path, canvas "
            f"{request.canvas_width:.3f} x {request.canvas_height:.3f} m, the pen is now at canvas "
            f"({fx * 100:.1f}, {fy * 100:.1f}) cm")
        self.state_ = "pen_up"

    # ============ main loop: the whole state machine ============

    def on_timer(self):
        try:
            self.control_loop()
        except Exception as e:
            self.get_logger().error(f"control_loop crashed: {e!r}")
            if self.state_ == "stopping":
                self.finish_execution(Status.ABORTED, f"internal error while stopping: {e}")
            elif self.state_ != "idle":
                self.begin_stop(Status.ABORTED, f"internal error: {e}")

    def control_loop(self):
        if self.state_ == "idle":
            return

        # ---------- stopping: after cancel / error, lift the pen, THEN report ----------
        if self.state_ == "stopping":
            self.stop()
            try:
                if not self.pen_step(up=True):
                    return
            except PenError as e:
                _, reason = self.pending_outcome_
                self.finish_execution(Status.ABORTED, f"{reason}; then failed to lift the pen: {e}")
                return
            self.finish_execution(*self.pending_outcome_)
            return

        if self.active_goal_handle_.is_cancel_requested:
            self.begin_stop(Status.CANCELED, "canceled by client")
            return

        # ---------- lost the robot: wait a little, then give up ----------
        age = self.odom_age()
        if age > ODOM_LOST:
            self.begin_stop(Status.ABORTED, f"no {self.odom_topic_} for {ODOM_LOST:.0f} s (robot disconnected?)")
            return
        if age > ODOM_STALE:
            self.stop()
            return

        self.publish_feedback()

        # ---------- pen_up / pen_down: send it, then give the servo time ----------
        if self.state_ in ("pen_up", "pen_down"):
            self.stop()
            try:
                if not self.pen_step(up=(self.state_ == "pen_up")):
                    return
            except PenError as e:
                self.finish_execution(Status.ABORTED, str(e))
                return

            if self.state_ == "pen_down":
                self.state_ = "draw"
            elif self.stroke_index_ >= len(self.paths_):
                self.finish_execution(Status.SUCCEEDED, "drawing finished")
            else:
                self.state_ = "travel"
            return

        # ---------- travel: pen up, drive to the first point of the stroke ----------
        if self.state_ == "travel":
            start = self.paths_[self.stroke_index_][0]
            if self.go_to(start, precise=True, speed=self.travel_speed_):
                self.point_index_ = 1
                self.state_ = "pen_down"
            return

        # ---------- draw: pen down, follow the stroke point by point ----------
        if self.state_ == "draw":
            path = self.paths_[self.stroke_index_]
            corners = self.corners_[self.stroke_index_]
            i = self.point_index_
            precise = corners[i] or corners[i - 1]
            if not self.go_to(path[i], precise, speed=self.draw_speed_):
                return

            self.completed_length_ += math.dist(path[i - 1], path[i])
            if i + 1 < len(path):
                self.point_index_ += 1
                return

            self.stroke_index_ += 1
            self.point_index_ = 0
            self.state_ = "pen_up"
            return

    # ============ ending a goal ============

    def begin_stop(self, status: Status, message: str):
        self.stop()
        self.heading_locked_ = False
        self.segment_dir_ = None
        self.reset_pen_request()
        self.pending_outcome_ = (status, message)
        self.state_ = "stopping"

    def finish_execution(self, status: Status, message: str):
        self.stop()
        if self.execution_future_ is not None and not self.execution_future_.done():
            try:
                self.publish_feedback(force=True)
            except Exception as e:
                self.get_logger().warn(f"final feedback failed: {e!r}")
        self.state_ = "idle"
        self.heading_locked_ = False
        self.segment_dir_ = None
        self.reset_pen_request()
        if self.execution_future_ is not None and not self.execution_future_.done():
            self.execution_future_.set_result((status, message))

    # ============ pen ============

    def reset_pen_request(self):
        self.pen_wait_start_ = None
        self.pen_last_send_ = 0.0

    def pen_step(self, up: bool) -> bool:
        """Send the pen command (repeated every 0.1 s in case one is lost) and wait pen_settle.

        Returns True once the servo has had time to move. Raises PenError if nobody listens on /pen.
        Pen fixed: nothing to move, so it returns True straight away.
        """
        if self.pen_fixed_:
            self.pen_is_down_ = True
            return True
        now = time.monotonic()
        if self.pen_wait_start_ is None:
            self.pen_wait_start_ = now
        if self.pen_pub_.get_subscription_count() == 0:
            if now - self.pen_wait_start_ > PEN_TIMEOUT:
                self.reset_pen_request()
                raise PenError(f"nobody subscribed to /pen for {PEN_TIMEOUT:.0f} s (robot not connected?)")
            return False
        if now - self.pen_last_send_ >= 0.1:
            self.pen_pub_.publish(Bool(data=not up))   # same value again doesn't move the servo
            self.pen_last_send_ = now
        if now - self.pen_wait_start_ < self.pen_settle_:
            return False
        self.reset_pen_request()
        self.pen_is_down_ = not up
        return True

    # ============ motion ============

    def stop(self):
        self.cmd_vel_pub_.publish(Twist())

    def go_to(self, target, precise: bool, speed: float) -> bool:
        """One control step toward target (odom frame). Returns True when it is reached.

        precise=True  -> turn IN PLACE until facing the target, then drive straight at it
                         (gentle steering only while it is still far ahead). Stops on the point.
        precise=False -> steer while driving and roll past the point once close (curves).
        The pose is the PEN TIP, so "facing the target" means driving straight takes the pen there.
        """
        if self.track_pen_:
            return self.steer_pen(target, precise, speed)
        pose = self.pose_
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
                    turn = K_TURN * heading_error
                    turn = math.copysign(max(abs(turn), MIN_TURN), turn)
                    cmd.angular.z = max(-self.turn_speed_, min(self.turn_speed_, turn))
                    cmd.linear.x = cmd.angular.z * self.pen_left_   # spin about the pen tip, not the axle
                    self.cmd_vel_pub_.publish(cmd)
                    return False
                self.heading_locked_ = True

            ahead = dx * math.cos(pose.theta) + dy * math.sin(pose.theta)
            if ahead < STOP_AHEAD:
                self.heading_locked_ = False
                self.stop()
                return True
            cmd.linear.x = max(MIN_DRIVE, min(speed, K_DRIVE * ahead))
            if ahead > HOLD_FROM:
                cmd.angular.z = max(-MAX_HOLD, min(MAX_HOLD, K_HOLD * heading_error))
        else:
            if distance < SMOOTH_REACHED:
                return True
            cmd.angular.z = max(-MAX_STEER, min(MAX_STEER, K_STEER * heading_error))
            if abs(heading_error) < FACE_TOL:
                cmd.linear.x = speed

        self.cmd_vel_pub_.publish(cmd)
        return False

    def steer_pen(self, target, precise: bool, speed: float) -> bool:
        """Move the PEN TIP straight at target (used when the pen is ahead of/behind the axle).

        Pen tip velocity in the robot frame = (v - w * pen_left, w * pen_offset): any direction can be
        made, so we pick the pen velocity we want and solve for (v, w). At a corner the pen just changes
        direction; the body swings round (fastest turn_speed, the pen slows down meanwhile).
        """
        pose = self.pose_
        dx, dy = target[0] - pose.x, target[1] - pose.y
        distance = math.hypot(dx, dy)

        if precise:
            if self.segment_dir_ is None:
                if distance < ARRIVED:
                    self.stop()
                    return True
                self.segment_dir_ = (dx / distance, dy / distance)
            ahead = dx * self.segment_dir_[0] + dy * self.segment_dir_[1]
            if ahead < STOP_AHEAD:
                self.segment_dir_ = None
                self.stop()
                return True
            pen_speed = max(MIN_DRIVE, min(speed, K_DRIVE * distance))
            # along the segment, plus a pull back onto its line (the target is on that line)
            sx, sy = self.segment_dir_
            off_line = -dx * sy + dy * sx                 # how far the line is to the pen's left
            pull = max(-pen_speed, min(pen_speed, K_LINE * off_line))
            ux, uy = pen_speed * sx - pull * sy, pen_speed * sy + pull * sx
        else:
            if distance < SMOOTH_REACHED:
                return True
            ux, uy = speed * dx / distance, speed * dy / distance

        # wanted pen velocity, world frame -> robot frame
        c, s = math.cos(pose.theta), math.sin(pose.theta)
        forward, left = c * ux + s * uy, -s * ux + c * uy
        w = left / self.pen_offset_
        v = forward + w * self.pen_left_
        scale = min(1.0, self.turn_speed_ / max(abs(w), 1e-9), max(speed, 0.05) / max(abs(v), 1e-9))

        cmd = Twist()
        cmd.linear.x = v * scale
        cmd.angular.z = w * scale
        self.cmd_vel_pub_.publish(cmd)
        return False

    def callback_odom(self, msg: Odometry):
        theta = yaw_from_quaternion(msg.pose.pose.orientation)
        c, s = math.cos(theta), math.sin(theta)
        x = msg.pose.pose.position.x + self.pen_offset_ * c - self.pen_left_ * s
        y = msg.pose.pose.position.y + self.pen_offset_ * s + self.pen_left_ * c
        self.pose_ = Pose2D(x, y, theta)
        self.last_odom_time_ = time.monotonic()

    # ============ coordinates: canvas (m, y up) <-> odom ============

    def to_odom(self, cx, cy):
        ox, oy, oth = self.origin_
        c, s = math.cos(oth), math.sin(oth)
        return (ox + cx * c - cy * s, oy + cx * s + cy * c)

    def to_canvas(self, x, y):
        ox, oy, oth = self.origin_
        c, s = math.cos(oth), math.sin(oth)
        dx, dy = x - ox, y - oy
        return (dx * c + dy * s, -dx * s + dy * c)

    # ============ feedback ============

    def progress(self) -> float:
        if self.total_length_ <= 0.0:
            return 1.0 if self.stroke_index_ >= len(self.paths_) else 0.0
        done = self.completed_length_
        if self.state_ == "draw" and self.pose_ is not None:
            path = self.paths_[self.stroke_index_]
            a, b = path[self.point_index_ - 1], path[self.point_index_]
            done += progress_along(a, b, (self.pose_.x, self.pose_.y))
        return max(0.0, min(1.0, done / self.total_length_))

    def publish_feedback(self, force: bool = False):
        now = time.monotonic()
        if self.active_goal_handle_ is None or self.pose_ is None:
            return
        if not force and now - self.last_feedback_time_ < FEEDBACK_PERIOD:
            return
        self.last_feedback_time_ = now

        x, y = self.to_canvas(self.pose_.x, self.pose_.y)
        feedback = DrawPath.Feedback()
        feedback.stroke_index = min(self.stroke_index_, len(self.paths_) - 1)
        feedback.point_index = self.point_index_
        feedback.pen_down = self.pen_is_down_
        feedback.progress = float(self.progress())
        feedback.x, feedback.y = float(x), float(y)
        feedback.theta = float(wrap_angle(self.pose_.theta - self.origin_[2]))
        self.active_goal_handle_.publish_feedback(feedback)


def main(args=None):
    rclpy.init(args=args)
    node = SayDrawRobotServer()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if rclpy.ok():
            node.stop()                              # don't leave the robot driving
            node.pen_pub_.publish(Bool(data=False))  # and lift the pen
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
