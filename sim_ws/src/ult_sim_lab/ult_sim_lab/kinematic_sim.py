"""Lightweight kinematic simulator: unicycle robot in a walled 2-D world with round obstacles.
Subscribes /cmd_vel, publishes /odom (noisy), /ground_truth and a synthetic /scan.
Simulation only: no hardware drivers, no real robot topics."""
import math
import random

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from sensor_msgs.msg import LaserScan


class KinematicSim(Node):
    def __init__(self):
        super().__init__("ult_kinematic_sim")
        self.declare_parameter("rate_hz", 30.0)
        self.declare_parameter("odom_noise", 0.01)
        self.declare_parameter("beams", 72)
        self.declare_parameter("max_range", 8.0)
        self.declare_parameter("seed", 0)
        self.rate = float(self.get_parameter("rate_hz").value)
        self.noise = float(self.get_parameter("odom_noise").value)
        self.beams = int(self.get_parameter("beams").value)
        self.max_range = float(self.get_parameter("max_range").value)
        self.rng = random.Random(int(self.get_parameter("seed").value))
        self.x, self.y, self.th = 0.0, 0.0, 0.0
        self.v = self.w = 0.0
        self.box = (-2.0, -6.0, 22.0, 6.0)  # xmin, ymin, xmax, ymax walls
        self.obstacles = [(6.0, 3.5, 0.4), (12.0, -3.5, 0.5), (17.0, 3.0, 0.4)]
        self.create_subscription(Twist, "cmd_vel", self.on_cmd, 10)
        self.odom_pub = self.create_publisher(Odometry, "odom", 10)
        self.gt_pub = self.create_publisher(Odometry, "ground_truth", 10)
        self.scan_pub = self.create_publisher(LaserScan, "scan", 5)
        self.create_timer(1.0 / self.rate, self.tick)
        self.k = 0

    def on_cmd(self, msg):
        self.v = max(-2.0, min(2.0, msg.linear.x))
        self.w = max(-3.0, min(3.0, msg.angular.z))

    def odom_msg(self, x, y, th, frame):
        m = Odometry()
        m.header.stamp = self.get_clock().now().to_msg()
        m.header.frame_id = "odom"
        m.child_frame_id = frame
        m.pose.pose.position.x, m.pose.pose.position.y = x, y
        m.pose.pose.orientation.z, m.pose.pose.orientation.w = math.sin(th / 2), math.cos(th / 2)
        m.twist.twist.linear.x, m.twist.twist.angular.z = self.v, self.w
        return m

    def tick(self):
        dt = 1.0 / self.rate
        if abs(self.w) < 1e-9:
            self.x += self.v * math.cos(self.th) * dt
            self.y += self.v * math.sin(self.th) * dt
        else:
            r = self.v / self.w
            th2 = self.th + self.w * dt
            self.x += r * (math.sin(th2) - math.sin(self.th))
            self.y -= r * (math.cos(th2) - math.cos(self.th))
            self.th = th2
        self.th = (self.th + math.pi) % (2 * math.pi) - math.pi
        n = self.noise
        self.gt_pub.publish(self.odom_msg(self.x, self.y, self.th, "base_link_truth"))
        self.odom_pub.publish(self.odom_msg(self.x + self.rng.gauss(0, n), self.y + self.rng.gauss(0, n),
                                            self.th + self.rng.gauss(0, n / 4), "base_link"))
        self.k += 1
        if self.k % 3 == 0:
            self.publish_scan()

    def ray(self, a):
        ca, sa = math.cos(a), math.sin(a)
        best = self.max_range
        xmin, ymin, xmax, ymax = self.box
        for t in ((xmax - self.x) / ca if ca > 1e-9 else None, (xmin - self.x) / ca if ca < -1e-9 else None,
                  (ymax - self.y) / sa if sa > 1e-9 else None, (ymin - self.y) / sa if sa < -1e-9 else None):
            if t is not None and 0 < t < best:
                best = t
        for ox, oy, r in self.obstacles:
            dx, dy = self.x - ox, self.y - oy
            b = dx * ca + dy * sa
            c = dx * dx + dy * dy - r * r
            disc = b * b - c
            if disc >= 0:
                t = -b - math.sqrt(disc)
                if 0 < t < best:
                    best = t
        return best

    def publish_scan(self):
        s = LaserScan()
        s.header.stamp = self.get_clock().now().to_msg()
        s.header.frame_id = "base_link"
        s.angle_min, s.angle_max = -math.pi, math.pi - 2 * math.pi / self.beams
        s.angle_increment = 2 * math.pi / self.beams
        s.range_min, s.range_max = 0.05, self.max_range
        s.ranges = [float(self.ray(self.th + s.angle_min + i * s.angle_increment)) for i in range(self.beams)]
        self.scan_pub.publish(s)


def main():
    rclpy.init()
    node = KinematicSim()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
