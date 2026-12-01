"""V1.3 robotics lab engines: analytic kinematics, planning optimality, estimation quality,
control metrics, scenarios and the ROS isolation helpers. Seeded, deterministic."""
from __future__ import annotations

import json
import math
import random

import numpy as np
import pytest
from hypothesis import given, settings as hsettings, strategies as st

from backend.modules.robotics import control, estimation, kinematics, planning, rl, ros_ws, scenarios, sim


# ---------------------------------------------------------------- kinematics
def test_diff_drive_circle_radius_matches_analytic():
    L, vl, vr, dt = 0.4, 0.4, 0.6, 0.01
    R = kinematics.diff_drive_radius(vl, vr, L)
    assert R == pytest.approx(0.2 * 1.0 / 0.2)  # L/2 * (vr+vl)/(vr-vl) = 1.0 m
    x = y = th = 0.0
    pts = []
    for _ in range(int(2 * math.pi / ((vr - vl) / L) / dt)):  # one full turn
        x, y, th = kinematics.diff_drive_step(x, y, th, vl, vr, L, dt)
        pts.append((x, y))
    # circle centred at (0, R): every point is R away from the centre
    assert max(abs(math.hypot(px, py - R) - R) for px, py in pts) < 1e-9
    assert math.hypot(x, y) < 0.02  # back near the start after 2π


def test_straight_line_and_ackermann_radius():
    x, y, th = 0.0, 0.0, 0.3
    for _ in range(100):
        x, y, th = kinematics.diff_drive_step(x, y, th, 0.5, 0.5, 0.4, 0.02)
    assert (x, y, th) == pytest.approx((math.cos(0.3), math.sin(0.3), 0.3))
    assert kinematics.ackermann_radius(2.5, math.atan(0.5)) == pytest.approx(5.0)
    traj = kinematics.integrate("ackermann", [{"duration": 2 * math.pi * 5 / 1.0, "v": 1.0, "steer": math.atan(0.5)}], 0.01, {"wheelbase": 2.5})
    assert max(abs(math.hypot(p[0], p[1] - 5.0) - 5.0) for p in traj) < 1e-6


@hsettings(max_examples=300, deadline=None)
@given(st.floats(0.2, 2.0), st.floats(0.2, 2.0), st.floats(0.0, 1.0), st.floats(-math.pi, math.pi), st.sampled_from(["down", "up"]))
def test_ik_fk_round_trip(l1, l2, frac, ang, elbow):
    rmin, rmax = abs(l1 - l2), l1 + l2
    r = rmin + (rmax - rmin) * (0.001 + 0.998 * frac)
    x, y = r * math.cos(ang), r * math.sin(ang)
    q1, q2 = kinematics.ik_2link(l1, l2, x, y, elbow)
    fk = kinematics.fk_2link(l1, l2, q1, q2)
    assert math.hypot(fk["x"] - x, fk["y"] - y) < 1e-9


def test_ik_unreachable():
    with pytest.raises(ValueError):
        kinematics.ik_2link(1.0, 0.7, 2.0, 0.0)
    with pytest.raises(ValueError):
        kinematics.ik_2link(1.0, 0.7, 0.1, 0.0)


# ------------------------------------------------------------------ planning
@hsettings(max_examples=60, deadline=None)
@given(st.integers(0, 10_000), st.sampled_from(["random", "rooms", "maze"]))
def test_astar_cost_equals_dijkstra(seed, kind):
    g = planning.make_map(kind, 24, 16, seed, 0.25)
    s, gl = (13, 2), (2, 21)
    planning.clear_cells(g, s, gl)
    a, d = planning.astar(g, s, gl), planning.dijkstra(g, s, gl)
    assert (a["cost"] is None) == (d["cost"] is None)
    if a["cost"] is not None:
        assert a["cost"] == pytest.approx(d["cost"])
        assert a["expanded"] <= d["expanded"]  # the heuristic never expands more
        for (r0, c0), (r1, c1) in zip(a["path"], a["path"][1:]):
            assert max(abs(r0 - r1), abs(c0 - c1)) == 1 and not g[r1, c1]


def test_rrt_finds_path_in_open_map_and_respects_obstacles():
    g = planning.make_map("open", 30, 20)
    r = planning.rrt(g, (17, 2), (2, 27), seed=1)
    assert r["path"] is not None
    straight = math.hypot(27 - 2, 17 - 2)
    assert r["length"] >= straight - 1e-6  # can't beat the straight line
    g2 = planning.make_map("rooms", 30, 20, 0)
    planning.clear_cells(g2, (17, 2), (2, 27))
    r2 = planning.rrt(g2, (17, 2), (2, 27), seed=0, max_iter=5000)
    assert r2["path"] is not None
    for a, b in zip(r2["path"], r2["path"][1:]):
        assert planning.segment_free(g2, a, b)


def test_unreachable_goal_and_frontier_exploration():
    g = planning.make_map("open", 12, 10)
    g[:, 6] = 1
    assert planning.astar(g, (5, 2), (5, 9))["path"] is None
    assert planning.bfs_length(g, (5, 2), (5, 9)) is None
    gr = planning.make_map("rooms", 30, 20, 0)
    planning.clear_cells(gr, (17, 2))
    ex = planning.frontier_exploration(gr, (17, 2), 6, 80)
    assert ex["final_coverage"] > 0.95
    assert all(b >= a - 1e-9 for a, b in zip(ex["coverage"], ex["coverage"][1:]))  # coverage never shrinks


# ---------------------------------------------------------------- estimation
def test_kalman_filter_beats_raw_measurements():
    r = estimation.kf_constant_velocity(seed=3)
    assert r["rmse_kf"] < 0.5 * r["rmse_measured"]


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_ekf_beats_dead_reckoning(seed):
    r = estimation.ekf_localization(seed=seed)
    assert r["rmse_ekf"] < 0.2 and r["rmse_ekf"] < 0.3 * r["rmse_dead_reckoning"]
    cov = np.asarray(r["final_cov"])
    assert np.allclose(cov, cov.T) and np.all(np.linalg.eigvalsh(cov) > 0)


def test_ekf_dropout_grows_uncertainty_then_recovers():
    r = estimation.ekf_localization(seed=0, dropout=(100, 200))
    tr = r["cov_trace"]
    assert tr[199] > 3 * tr[99]  # no measurements -> covariance grows
    assert tr[260] < tr[199]  # measurements back -> shrinks


def test_heading_fusion_and_bias_estimation():
    r = estimation.heading_fusion(seed=0)
    e = r["rmse"]
    assert e["kalman"] < e["compass"] and e["kalman"] < e["gyro_only"]
    assert e["complementary"] < e["compass"]
    assert r["estimated_bias"] == pytest.approx(r["true_bias"], abs=0.01)


def test_lidar_and_mapping():
    g = planning.make_map("open", 20, 20)  # 5 m x 5 m with walls
    ranges, _ = estimation.lidar_scan(g, (2.5, 2.5, 0.0), n_beams=4, max_range=8, resolution=0.25)
    # walls occupy the outer cells: free interior spans 0.25..4.75 m
    assert ranges[0] == pytest.approx(2.25, abs=0.07) and ranges[2] == pytest.approx(2.25, abs=0.07)
    gm = planning.make_map("rooms", 40, 30, 0)
    out = sim.TASKS["mapping"]({"map": "rooms", "width": 40, "height": 30})
    assert out["accuracy_observed"] > 0.9 and out["observed_ratio"] > 0.3
    assert "SLAM değildir" in out["note"]
    assert gm.shape == (30, 40)


# ------------------------------------------------------------------- control
def test_pid_settles_and_p_only_has_offset():
    good = control.pid_sim(3.0, 4.0, 0.8, "second_order", 1.0, 0.01, 5.0, 10.0, {"wn": 4.0, "zeta": 0.3})["metrics"]
    assert good["stable"] and good["overshoot_pct"] < 10 and good["settling_time_s"] < 2.5 and abs(good["steady_state_error"]) < 0.01
    p_only = control.pid_sim(1.0, 0.0, 0.0, "second_order", 1.0, 0.01, 5.0, None, {"wn": 4.0, "zeta": 0.3})["metrics"]
    assert p_only["steady_state_error"] == pytest.approx(0.5, abs=0.02)  # K·Kp/(1+K·Kp) = 0.5
    fo = control.pid_sim(0.0, 2.0, 0.0, "first_order", 1.0, 0.01, 10.0, None, {"tau": 0.5})["metrics"]
    assert abs(fo["steady_state_error"]) < 0.02  # integral action removes the offset


def test_pure_pursuit_tracks_paths():
    for kind in ("line", "circle", "s_curve", "lane_change", "figure8"):
        r = scenarios.run_trial(kind, "flat", seed=0)
        m = r["metrics"]
        assert m["reached_goal"], kind
        assert m["cte_mean_m"] < 0.1 and m["cte_max_m"] < 0.6, (kind, m)


def test_scenario_metrics_are_sane():
    flat = scenarios.run_scenario("s_curve", "flat", trials=2)["summary"]
    odo = scenarios.run_scenario("s_curve", "odom_error", trials=2)["summary"]
    noise = scenarios.run_scenario("s_curve", "sensor_noise", trials=2)["summary"]
    slope = scenarios.run_scenario("s_curve", "slope", trials=1)["summary"]
    obst = scenarios.run_scenario("s_curve", "moving_obstacles", trials=3)["summary"]
    drop = scenarios.run_scenario("s_curve", "sensor_dropout", trials=2)["summary"]
    assert drop["position_rmse_m"] > flat["position_rmse_m"]  # dead reckoning drifts while the sensor is gone
    assert flat["goal_success_rate"] == 1.0 and flat["collisions"] == 0
    assert odo["cte_mean_m"] > 5 * flat["cte_mean_m"]  # uncorrected odometry drifts
    assert noise["position_rmse_m"] > 2 * flat["position_rmse_m"]
    assert slope["energy_wh"] > flat["energy_wh"] and slope["time_to_goal_s"] > flat["time_to_goal_s"]
    assert 0 <= obst["goal_success_rate"] <= 1 and obst["cte_mean_m"] > flat["cte_mean_m"]
    for s in (flat, odo, noise, slope, obst):
        assert s["latency_mean_us"] > 0 and s["cpu_time_s"] >= 0 and s["path_length_m"] > 0


def test_all_sim_tasks_are_json_safe_and_bounded():
    for name, fn in sim.TASKS.items():
        args = {"trials": 1, "scenarios": ["flat", "slope"]} if name in ("suite", "track") else {}
        out = fn(args)
        json.dumps(out, allow_nan=False)
        assert out["compute"]["wall_ms"] < 15_000, name
    with pytest.raises(ValueError):  # unbounded integration is refused
        sim.TASKS["kinematics"]({"dt": 0.005, "commands": [{"duration": 60}] * 20})


def test_q_learning_finds_shortest_path():
    r = rl.q_learning(episodes=500, seed=0)
    assert r["greedy_reaches_goal"] and r["greedy_steps"] == r["shortest_steps"]
    assert r["success_rate_last"] > 0.8


# ------------------------------------------------------------- ROS isolation
def test_domain_picking_skips_used_dds_ports(tmp_path):
    (tmp_path / "udp").write_text("  sl  local_address rem_address\n"
                                  "   0: 00000000:1CE8 00000000:0000 07\n"   # 7400 -> domain 0
                                  f"   1: 0100007F:{7400 + 250 * 42 + 10:04X} 00000000:0000 07\n")  # domain 42
    ports = ros_ws.bound_udp_ports(str(tmp_path))
    used = ros_ws.domains_in_use(ports)
    assert used == {0, 42}
    assert ros_ws.pick_domain(used) == 43
    assert ros_ws.pick_domain(set(range(0, 102)) - {7}) == 7
    with pytest.raises(RuntimeError):
        ros_ws.pick_domain(set(range(0, 102)))


def test_ros_env_is_clean_and_localhost_only(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/opt/ros/humble/lib/python3.10/site-packages")
    monkeypatch.setenv("ROS_DOMAIN_ID", "0")
    env = ros_ws.ros_env(57, tmp_path)
    assert "PYTHONPATH" not in env and "VIRTUAL_ENV" not in env and ".venv" not in env["PATH"]
    assert env["ROS_DOMAIN_ID"] == "57" and env["ROS_AUTOMATIC_DISCOVERY_RANGE"] == "LOCALHOST"
    assert env["ROS_LOCALHOST_ONLY"] == "1" and env["GZ_IP"] == "127.0.0.1"


def test_reference_paths_match_ros_package_paths():
    """The ROS package keeps its own copy of the paths (no backend import); they must agree."""
    import importlib.util
    from pathlib import Path
    p = Path(__file__).resolve().parents[3] / "sim_ws/src/ult_sim_lab/ult_sim_lab/paths.py"
    spec = importlib.util.spec_from_file_location("ult_paths", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for kind in ("line", "circle", "figure8", "s_curve", "lane_change"):
        assert np.allclose(np.asarray(mod.make_path(kind)), control.make_path(kind)), kind
    random.seed(0)
