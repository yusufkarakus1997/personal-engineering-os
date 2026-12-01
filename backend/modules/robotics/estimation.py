"""State estimation (V1.3): linear Kalman filter, EKF landmark localization,
heading sensor fusion, synthetic LiDAR and occupancy-grid mapping with KNOWN poses
(a mapping exercise, honestly not full SLAM). Seeded and deterministic."""
from __future__ import annotations

import math

import numpy as np

from .kinematics import unicycle_step, wrap


# --------------------------------------------------------------- linear KF
def kf_constant_velocity(steps=200, dt=0.1, q=0.05, r=0.5, seed=0, true_accel_std=0.05) -> dict:
    """1-D constant-velocity tracking from noisy position measurements."""
    rng = np.random.default_rng(seed)
    F = np.array([[1, dt], [0, 1]])
    H = np.array([[1.0, 0.0]])
    Q = q * np.array([[dt ** 4 / 4, dt ** 3 / 2], [dt ** 3 / 2, dt ** 2]])
    R = np.array([[r ** 2]])
    x_true = np.array([0.0, 1.0])
    x = np.array([0.0, 0.0])
    P = np.eye(2) * 10
    truth, meas, est, std = [], [], [], []
    for _ in range(steps):
        x_true = F @ x_true + np.array([0.5 * dt ** 2, dt]) * rng.normal(0, true_accel_std)
        z = x_true[0] + rng.normal(0, r)
        x = F @ x
        P = F @ P @ F.T + Q
        S = H @ P @ H.T + R
        K = P @ H.T @ np.linalg.inv(S)
        x = x + (K @ (np.array([z]) - H @ x)).ravel()
        P = (np.eye(2) - K @ H) @ P
        truth.append(x_true[0])
        meas.append(z)
        est.append(x[0])
        std.append(math.sqrt(P[0, 0]))
    truth, meas, est = map(np.asarray, (truth, meas, est))
    return {"t": [round(i * dt, 3) for i in range(steps)], "truth": truth.tolist(), "measured": meas.tolist(),
            "estimate": est.tolist(), "std": std,
            "rmse_measured": float(np.sqrt(np.mean((meas - truth) ** 2))),
            "rmse_kf": float(np.sqrt(np.mean((est - truth) ** 2)))}


# ------------------------------------------------------------ EKF localization
def ekf_predict(mu, sigma, v, w, dt, Q):
    th = mu[2]
    x, y, th2 = unicycle_step(mu[0], mu[1], th, v, w, dt)
    G = np.array([[1, 0, -v * dt * math.sin(th)], [0, 1, v * dt * math.cos(th)], [0, 0, 1]])
    return np.array([x, y, th2]), G @ sigma @ G.T + Q


def ekf_update(mu, sigma, z, landmark, R):
    """Range-bearing measurement z = [r, b] of a known landmark (lx, ly)."""
    dx, dy = landmark[0] - mu[0], landmark[1] - mu[1]
    q = dx * dx + dy * dy
    sq = math.sqrt(q)
    zhat = np.array([sq, wrap(math.atan2(dy, dx) - mu[2])])
    H = np.array([[-dx / sq, -dy / sq, 0], [dy / q, -dx / q, -1]])
    S = H @ sigma @ H.T + R
    K = sigma @ H.T @ np.linalg.inv(S)
    innov = np.array([z[0] - zhat[0], wrap(z[1] - zhat[1])])
    mu = mu + K @ innov
    mu[2] = wrap(mu[2])
    sigma = (np.eye(3) - K @ H) @ sigma
    return mu, 0.5 * (sigma + sigma.T)


def default_landmarks():
    return [(5.0, 5.0), (-5.0, 5.0), (5.0, -5.0), (-5.0, -5.0), (0.0, 8.0), (8.0, 0.0)]


def ekf_localization(steps=300, dt=0.1, v=1.0, w=0.2, odo_noise=(0.1, 0.05), meas_noise=(0.2, 0.03), max_range=12.0,
                     landmarks=None, seed=0, dropout=(0, 0), predict=None, update=None) -> dict:
    """Robot drives a circle; odometry (v, w) is noisy. EKF fuses odometry with range-bearing
    landmark measurements. Dead reckoning uses the same noisy odometry without correction.
    ``dropout`` = (start_step, end_step) with no measurements. predict/update can be user functions."""
    rng = np.random.default_rng(seed)
    predict = predict or ekf_predict
    update = update or ekf_update
    lms = landmarks or default_landmarks()
    sv, sw = odo_noise
    Q = np.diag([(sv * dt) ** 2, (sv * dt) ** 2, (sw * dt) ** 2]) + np.eye(3) * 1e-6
    R = np.diag([meas_noise[0] ** 2, meas_noise[1] ** 2])
    truth = np.array([0.0, -5.0, 0.0])
    mu = truth.copy()
    sigma = np.eye(3) * 0.01
    dr = truth.copy()
    T, E, D, trace = [], [], [], []
    used = 0
    for k in range(steps):
        truth = np.array(unicycle_step(*truth, v, w, dt))
        vm, wm = v + rng.normal(0, sv), w + rng.normal(0, sw)
        dr = np.array(unicycle_step(*dr, vm, wm, dt))
        mu, sigma = predict(np.asarray(mu, dtype=float), np.asarray(sigma, dtype=float), vm, wm, dt, Q)
        mu, sigma = np.asarray(mu, dtype=float), np.asarray(sigma, dtype=float)
        if not (dropout[0] <= k < dropout[1]):
            for lm in lms:
                dx, dy = lm[0] - truth[0], lm[1] - truth[1]
                r = math.hypot(dx, dy)
                if r > max_range:
                    continue
                z = np.array([r + rng.normal(0, meas_noise[0]), wrap(math.atan2(dy, dx) - truth[2] + rng.normal(0, meas_noise[1]))])
                mu, sigma = update(mu, sigma, z, lm, R)
                mu, sigma = np.asarray(mu, dtype=float), np.asarray(sigma, dtype=float)
                used += 1
        T.append(truth.copy())
        E.append(mu.copy())
        D.append(dr.copy())
        trace.append(float(np.trace(sigma[:2, :2])))
    T, E, D = map(np.asarray, (T, E, D))

    def rmse(a):
        return float(np.sqrt(np.mean(np.sum((a[:, :2] - T[:, :2]) ** 2, axis=1))))

    def heading(a):
        return float(np.mean(np.abs([wrap(x) for x in a[:, 2] - T[:, 2]])))
    return {"truth": T[:, :2].tolist(), "ekf": E[:, :2].tolist(), "dead_reckoning": D[:, :2].tolist(),
            "rmse_ekf": rmse(E), "rmse_dead_reckoning": rmse(D), "heading_err_ekf": heading(E),
            "heading_err_dead_reckoning": heading(D), "measurements_used": used, "cov_trace": trace,
            "final_cov": sigma.tolist(), "landmarks": [list(l) for l in lms]}


# ------------------------------------------------------------ sensor fusion
def heading_fusion(steps=600, dt=0.05, gyro_bias=0.02, gyro_noise=0.01, compass_noise=0.15, alpha=0.98, seed=0) -> dict:
    """Gyro (smooth, drifts) + compass (noisy, unbiased) -> complementary filter and a 2-state KF
    (heading + gyro bias). Errors in rad."""
    rng = np.random.default_rng(seed)
    th = 0.0
    th_gyro = th_comp = 0.0
    x = np.array([0.0, 0.0])  # heading, bias
    P = np.diag([0.1, 0.01])
    F = np.array([[1, -dt], [0, 1]])
    Qk = np.diag([(gyro_noise * dt) ** 2, (1e-4) ** 2])
    Rk = compass_noise ** 2
    out = {"truth": [], "gyro_only": [], "compass": [], "complementary": [], "kalman": []}
    for k in range(steps):
        rate = 0.5 * math.sin(0.02 * k)
        th = wrap(th + rate * dt)
        gm = rate + gyro_bias + rng.normal(0, gyro_noise)
        cm = wrap(th + rng.normal(0, compass_noise))
        th_gyro = wrap(th_gyro + gm * dt)
        th_comp = wrap(th_comp + gm * dt)  # integrate gyro, then pull toward the compass
        th_comp = wrap(th_comp + (1 - alpha) * wrap(cm - th_comp))
        x = np.array([wrap(x[0] + (gm - x[1]) * dt), x[1]])
        P = F @ P @ F.T + Qk
        S = P[0, 0] + Rk
        K = P[:, 0] / S
        innov = wrap(cm - x[0])
        x = x + K * innov
        x[0] = wrap(x[0])
        P = P - np.outer(K, P[0, :])
        for key, val in (("truth", th), ("gyro_only", th_gyro), ("compass", cm), ("complementary", th_comp), ("kalman", x[0])):
            out[key].append(val)
    tr = np.asarray(out["truth"])

    def err(key):
        return float(np.sqrt(np.mean(np.asarray([wrap(a - b) for a, b in zip(out[key], tr)]) ** 2)))
    return {**{k: v[::3] for k, v in out.items()}, "dt": dt * 3,
            "rmse": {k: err(k) for k in ("gyro_only", "compass", "complementary", "kalman")},
            "estimated_bias": float(x[1]), "true_bias": gyro_bias}


# ------------------------------------------------------------------- LiDAR
def lidar_scan(g: np.ndarray, pose, n_beams=36, max_range=8.0, resolution=0.25, noise=0.0, rng=None, fov=2 * math.pi):
    """Ray-march in world metres over grid cells of size ``resolution``. pose=(x, y, th) metres.
    Returns ranges (max_range if nothing hit) and beam angles (robot frame)."""
    x0, y0, th = pose
    step = resolution / 4.0
    angles = [(-fov / 2 + fov * (k + 0.5) / n_beams) if fov < 2 * math.pi else 2 * math.pi * k / n_beams for k in range(n_beams)]
    ranges = []
    for a in angles:
        ca, sa = math.cos(th + a), math.sin(th + a)
        t = 0.0
        hit = max_range
        while t < max_range:
            c, r = int(math.floor((x0 + ca * t) / resolution)), int(math.floor((y0 + sa * t) / resolution))
            if not (0 <= r < g.shape[0] and 0 <= c < g.shape[1]) or g[r, c]:
                hit = t
                break
            t += step
        if noise and rng is not None and hit < max_range:
            hit = max(0.0, hit + rng.normal(0, noise))
        ranges.append(hit)
    return ranges, angles


def occupancy_mapping(g: np.ndarray, poses, resolution=0.25, n_beams=72, max_range=6.0, noise=0.02, seed=0,
                      l_occ=0.85, l_free=-0.4, clamp=5.0) -> dict:
    """Log-odds occupancy mapping with KNOWN poses (mapping only; not SLAM)."""
    rng = np.random.default_rng(seed)
    L = np.zeros(g.shape, dtype=float)
    for pose in poses:
        ranges, angles = lidar_scan(g, pose, n_beams, max_range, resolution, noise, rng)
        for rr, a in zip(ranges, angles):
            ca, sa = math.cos(pose[2] + a), math.sin(pose[2] + a)
            t = 0.0
            while t < min(rr, max_range) - resolution / 2:
                c, r = int(math.floor((pose[0] + ca * t) / resolution)), int(math.floor((pose[1] + sa * t) / resolution))
                if 0 <= r < g.shape[0] and 0 <= c < g.shape[1]:
                    L[r, c] = max(-clamp, L[r, c] + l_free * (resolution / 2) / resolution)
                t += resolution / 2
            if rr < max_range:
                c, r = int(math.floor((pose[0] + ca * rr) / resolution)), int(math.floor((pose[1] + sa * rr) / resolution))
                if 0 <= r < g.shape[0] and 0 <= c < g.shape[1]:
                    L[r, c] = min(clamp, L[r, c] + l_occ)
    observed = np.abs(L) > 1e-9
    pred = (L > 0).astype(np.uint8)
    correct = int(((pred == g) & observed).sum())
    return {"logodds": np.round(L, 2).tolist(), "observed_ratio": float(observed.mean()),
            "accuracy_observed": correct / max(1, int(observed.sum())),
            "occupied_found": int(((pred == 1) & (g == 1) & observed).sum()), "occupied_total": int(g.sum())}
