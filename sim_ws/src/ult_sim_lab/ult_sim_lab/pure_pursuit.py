"""Pure-pursuit path follower for the kinematic simulator (simulation only)."""
import math

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node

from .paths import cross_track, make_path, yaw_of


class PurePursuit(Node):
    def __init__(self):
        super().__init__("ult_pure_pursuit")
        self.declare_parameter("path_kind", "s_curve")
        self.declare_parameter("lookahead", 1.0)
        self.declare_parameter("speed", 0.8)
        self.path = make_path(str(self.get_parameter("path_kind").value))
        self.ld = float(self.get_parameter("lookahead").value)
        self.speed = float(self.get_parameter("speed").value)
        self.pose = None
        self.hint = 0
        self.done = False
        self.create_subscription(Odometry, "odom", self.on_odom, 10)
        self.pub = self.create_publisher(Twist, "cmd_vel", 10)
        self.create_timer(0.05, self.tick)

    def on_odom(self, m):
        p = m.pose.pose
        self.pose = (p.position.x, p.position.y, yaw_of(p.orientation))

    def tick(self):
        cmd = Twist()
        if self.pose is None or self.done:
            self.pub.publish(cmd)
            return
        x, y, th = self.pose
        _, self.hint = cross_track(self.path, x, y, self.hint)
        gx, gy = self.path[-1]
        if self.hint >= len(self.path) - 10 and math.hypot(gx - x, gy - y) < 0.3:
            self.done = True
            self.get_logger().info("goal reached")
            self.pub.publish(cmd)
            return
        j = self.hint
        while j < len(self.path) - 1 and math.hypot(self.path[j][0] - x, self.path[j][1] - y) < self.ld:
            j += 1
        tx, ty = self.path[j]
        a = (math.atan2(ty - y, tx - x) - th + math.pi) % (2 * math.pi) - math.pi
        cmd.linear.x = self.speed
        cmd.angular.z = max(-2.5, min(2.5, 2 * self.speed * math.sin(a) / max(1e-6, math.hypot(tx - x, ty - y))))
        self.pub.publish(cmd)


def main():
    rclpy.init()
    node = PurePursuit()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
