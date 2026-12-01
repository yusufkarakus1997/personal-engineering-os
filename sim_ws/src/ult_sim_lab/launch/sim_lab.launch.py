"""Kinematic sim + pure pursuit + metrics recorder; shuts down after `duration` seconds."""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, Shutdown, TimerAction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    path_kind = LaunchConfiguration("path_kind")
    out_dir = LaunchConfiguration("out_dir")
    return LaunchDescription([
        DeclareLaunchArgument("path_kind", default_value="s_curve"),
        DeclareLaunchArgument("duration", default_value="20.0"),
        DeclareLaunchArgument("out_dir", default_value="/tmp"),
        DeclareLaunchArgument("speed", default_value="0.8"),
        DeclareLaunchArgument("lookahead", default_value="1.0"),
        DeclareLaunchArgument("odom_noise", default_value="0.01"),
        Node(package="ult_sim_lab", executable="kinematic_sim", name="ult_kinematic_sim", output="screen",
             parameters=[{"odom_noise": LaunchConfiguration("odom_noise")}]),
        Node(package="ult_sim_lab", executable="pure_pursuit", name="ult_pure_pursuit", output="screen",
             parameters=[{"path_kind": path_kind, "speed": LaunchConfiguration("speed"),
                          "lookahead": LaunchConfiguration("lookahead")}]),
        Node(package="ult_sim_lab", executable="metrics_recorder", name="ult_metrics_recorder", output="screen",
             parameters=[{"path_kind": path_kind, "out_dir": out_dir}]),
        TimerAction(period=LaunchConfiguration("duration"), actions=[Shutdown(reason="lab time limit")]),
    ])
