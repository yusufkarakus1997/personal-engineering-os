"""Records tracking metrics from /ground_truth against the reference path and writes
<out_dir>/metrics.json every second and at shutdown."""
import json
import math
import os
import time

import rclpy
from nav_msgs.msg import Odometry
from rclpy.node import Node

from .paths import cross_track, make_path


class MetricsRecorder(Node):
    def __init__(self):
        super().__init__("ult_metrics_recorder")
        self.declare_parameter("path_kind", "s_curve")
        self.declare_parameter("out_dir", "/tmp")
        self.path = make_path(str(self.get_parameter("path_kind").value))
        self.out = os.path.join(str(self.get_parameter("out_dir").value), "metrics.json")
        self.ctes, self.hint, self.length, self.last = [], 0, 0.0, None
        self.odom_err = []
        self.t0 = time.monotonic()
        self.samples = 0
        self.odom = None
        self.traj = []
        self.create_subscription(Odometry, "ground_truth", self.on_gt, 50)
        self.create_subscription(Odometry, "odom", self.on_odom, 50)
        self.create_timer(1.0, self.write)

    def on_odom(self, m):
        self.odom = (m.pose.pose.position.x, m.pose.pose.position.y)

    def on_gt(self, m):
        x, y = m.pose.pose.position.x, m.pose.pose.position.y
        cte, self.hint = cross_track(self.path, x, y, self.hint, 120)
        self.ctes.append(cte)
        if self.last is not None:
            self.length += math.hypot(x - self.last[0], y - self.last[1])
        if self.odom is not None:
            self.odom_err.append(math.hypot(x - self.odom[0], y - self.odom[1]))
        self.last = (x, y)
        self.samples += 1
        if self.samples % 10 == 0:
            self.traj.append([round(x, 3), round(y, 3)])

    def write(self):
        gx, gy = self.path[-1]
        reached = self.last is not None and self.hint >= len(self.path) - 10 and math.hypot(gx - self.last[0], gy - self.last[1]) < 0.35
        data = {"samples": self.samples, "elapsed_s": round(time.monotonic() - self.t0, 2),
                "cte_mean_m": sum(self.ctes) / len(self.ctes) if self.ctes else None,
                "cte_max_m": max(self.ctes) if self.ctes else None, "path_length_m": self.length,
                "odom_rmse_m": math.sqrt(sum(e * e for e in self.odom_err) / len(self.odom_err)) if self.odom_err else None,
                "reached_goal": reached, "trajectory": self.traj[-400:]}
        tmp = self.out + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, self.out)


def main():
    rclpy.init()
    node = MetricsRecorder()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.write()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
