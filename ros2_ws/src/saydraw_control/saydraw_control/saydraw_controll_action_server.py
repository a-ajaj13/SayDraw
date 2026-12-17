import time
import math
from enum import Enum
import rclpy
from rclpy.task import Future
from rclpy.node import Node
from rclpy.action import ActionServer, GoalResponse, CancelResponse
from rclpy.action.server import  ServerGoalHandle
from turtlesim.msg import Pose
from turtlesim.srv import SetPen
from geometry_msgs.msg import Twist
# from nav_msgs.msg import Odometry

from saydraw_interfaces.action import DrawPath
from geometry_msgs.msg import Point



CONTROL_PERIOD=0.02
PEN_TIMEOUT = 5.0
FEEDBACK_PERIOD = 0.1

class Status(Enum):
    SUCCEEDED = "succeeded"
    CANCELED = "canceled"
    ABORTED = "aborted"




class SayDrawControlActionServer(Node):

    def __init__(self):
        super().__init__("saydraw_control_action_server")

        self._action_server = ActionServer(self, DrawPath, "draw_path",
                     self.execute_callback,
                     goal_callback=self.goal_callback,
                     cancel_callback=self.cancel_callback
        )

        self.current_pose_: Pose | None = None
        self.state_ = "idle"
        self.busy_ = False

        self.strokes = []
        self.stroke_index = 0
        self.point_index = 0
        self.canvas_height = None
        self.canvas_width = None
        self.execution_future_ = None
        self.active_goal_handle = None

        self.pen_future_: Future | None = None
        self.pen_wait_start_ = None
        self.last_feedback_time_ = 0.0

        self.timer = self.create_timer(CONTROL_PERIOD, self.control_loop)

        self.cmd_vel_pub_ = self.create_publisher(Twist, "/turtle1/cmd_vel", 10)
        self.pose_sub_ = self.create_subscription(Pose, "/turtle1/pose", self.callback_pose, 10)
        self.set_pen_client_ = self.create_client(SetPen, "/turtle1/set_pen")


    # ============ action callbacks ============
    async def execute_callback(self, goal_handle: ServerGoalHandle):
        try:
            start_time = time.monotonic()

            # initialize new drawing variables
            self.strokes = goal_handle.request.strokes
            self.stroke_index = 0
            self.point_index = 0
            self.canvas_height = goal_handle.request.canvas_height
            self.canvas_width = goal_handle.request.canvas_width
            self.state_ = "pen_up"
            self.execution_future_ = Future()
            self.active_goal_handle = goal_handle

            # await the execution future 
            status, msg = await self.execution_future_

            # result logic based on (status, msg)
            result = DrawPath.Result()
            result.success = (status == Status.SUCCEEDED)
            result.message = msg
            result.strokes_completed = self.stroke_index
            result.elapsed_s = time.monotonic() - start_time
            
            # clear up prev drawing variables
            self.execution_future_ = None
            self.active_goal_handle = None

            if status == Status.SUCCEEDED:
                goal_handle.succeed()
            elif status == Status.CANCELED:
                goal_handle.canceled()
            elif status == Status.ABORTED:
                goal_handle.abort()
            else:
                goal_handle.abort() # idk, is there any other cases!?
            return result
        finally:
            self.busy_ = False

    def goal_callback(self, goal: DrawPath.Goal) -> GoalResponse:
        # must return GoalResponse.ACCEPT or GoalResponse.REJECT
        if self.busy_:
            return GoalResponse.REJECT

        if not goal.strokes:
            return GoalResponse.REJECT
        
        for stroke in goal.strokes:
            if len(stroke.points) < 2:
                return GoalResponse.REJECT
        
        self.busy_ = True            
        return GoalResponse.ACCEPT        

    def cancel_callback(self, goal_handle: ServerGoalHandle):
        # must return CancelResponse.ACCEPT or CancelResponse.REJECT
        return CancelResponse.ACCEPT


    def callback_pose(self, pose):
        self.current_pose_ = pose

    def publish_feedback(self):
        if not self.active_goal_handle:
            return
        
        now = time.monotonic()
        if now - self.last_feedback_time_ < FEEDBACK_PERIOD:
            return

        feedback = DrawPath.Feedback()
        feedback.pen_down = self.state_ == "draw"
        feedback.point_index = self.point_index
        feedback.stroke_index = self.stroke_index
        feedback.progress = None
        feedback.x = None
        feedback.y = None
        feedback.theta = None
        
        self.last_feedback_time_ = time.monotonic()
        self.active_goal_handle.publish_feedback(feedback)





    def stop(self):
        self.cmd_vel_pub_.publish(Twist())

    def finish_execution(self, status, message):
        self.stop()
        self.state_="idle"
        self.pen_future_=None
        self.pen_wait_start_=None
        if self.execution_future_ is not None and not self.execution_future_.done():
            self.execution_future_.set_result((status, message))


    def request_pen(self, up: bool):
        if not self.set_pen_client_.service_is_ready():
            return

        request = SetPen.Request()
        request.r = 255
        request.g = 255
        request.b = 255
        request.width = 3
        request.off = 1 if up else 0

        self.pen_future_ = self.set_pen_client_.call_async(request)

    def is_corner(self, points, i) -> bool:
        pass


    def go_to(self, target: Point, precise: bool):
        dx = target.x - self.current_pose_.x
        dy = target.y - self.current_pose_.y
        theta = math.atan2(dy, dx)
        
        distance = math.hypot(dx, dy)
        dtheta = math.atan2(math.sin(theta - self.current_pose_.theta), math.cos(theta - self.current_pose_.theta))

        if distance < 0.001:
            self.stop()
            return True

        if precise:
            k_linear = 0.0 if abs(dtheta) > 0.0001 else 1.5 
        else:
            k_linear = 1.5
            
        k_angular = 6.0

        linear_vel = k_linear * distance
        angular_vel = k_angular * dtheta

        vel = Twist()
        vel.linear.x = linear_vel
        vel.angular.z = angular_vel

        self.cmd_vel_pub_.publish(vel)
        return False






    def control_loop(self):
        if self.state_=="idle":
            return

        if self.state_ == "finished":
            self.finish_execution(Status.SUCCEEDED, "successfully finished the drawing")
            return

        if self.active_goal_handle.is_cancel_requested:
            self.finish_execution(Status.CANCELED, "cancel requested")
            return
        
        self.publish_feedback()

        if self.state_ in ("pen_up", "pen_down"):
            now = time.monotonic()
            if self.pen_wait_start_ is None:
                self.pen_wait_start_ = now
            if now - self.pen_wait_start_ > PEN_TIMEOUT:
                self.finish_execution(Status.ABORTED, f"set_pen: no response within {PEN_TIMEOUT}s")  
                return 
            if self.pen_future_ is None:
                self.request_pen(self.state_=="pen_up")
                return

            if not self.pen_future_.done():
                return

            try:
                self.pen_future_.result()
            except Exception as e:
                self.finish_execution(Status.ABORTED, str(e))
                return
            self.pen_future_ = None
            self.pen_wait_start_ = None
            self.state_ = "travel" if self.state_=="pen_up" else "draw"
            return

        # Completion and pen operation shouldn't depend on sensor availability.
        if self.current_pose_ is None:
            return

        if self.state_ == "travel":
            target_point = self.strokes[self.stroke_index].points[0]
            if self.go_to(target_point, False):
                self.point_index = 1
                self.state_="pen_down"
            return

        if self.state_ == "draw":
            current_point = self.strokes[self.stroke_index].points[self.point_index]
            if self.go_to(current_point, True):
                # idk if making it always curvy true behevour but I don't have any attribute to determine whether smth is curve or straight line!?
                if len(self.strokes[self.stroke_index].points) == self.point_index + 1:
                    self.point_index = 0
                    self.stroke_index += 1
                    if len(self.strokes) == self.stroke_index:
                        self.state_="finished"
                        return
                    self.state_="pen_up"
                    return
                self.point_index += 1
                return

