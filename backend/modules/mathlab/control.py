"""Control-systems engine (V1.2). Runs inside the sandboxed worker ("control.*").
Inputs are numeric coefficient lists/matrices (validated by the router).

Verification: closed-form references where they exist (1st/2nd-order step
metrics, final-value theorem, DARE steady-state Kalman gain, ss<->tf round trip)
plus cross-checks between independent numeric routes."""
from __future__ import annotations

import math

import numpy as np
from scipy import linalg as sla
from scipy import signal

from .engine import Verify, num_close


def _arr(x, name, max_len=20):
    a = np.array([float(v) for v in x], dtype=float)
    if a.size == 0 or a.size > max_len or not np.all(np.isfinite(a)):
        raise ValueError(f"{name}: 1..{max_len} sonlu sayı gerekli")
    return a


def _trim(a):
    nz = np.flatnonzero(np.abs(a) > 0)
    return a[nz[0]:] if nz.size else np.array([0.0])


def _poly_str(c, var="s"):
    c = _trim(np.asarray(c, float))
    n = len(c) - 1
    parts = []
    for i, v in enumerate(c):
        p = n - i
        if abs(v) < 1e-15:
            continue
        coef = f"{v:.6g}"
        parts.append(coef if p == 0 else f"{'' if abs(v - 1) < 1e-15 else coef + '·'}{var}{'' if p == 1 else '^' + str(p)}")
    return " + ".join(parts).replace("+ -", "− ") or "0"


def _cplx(z):
    return [round(float(np.real(z)), 10), round(float(np.imag(z)), 10)]


def step_info(t, y, yss):
    t, y = np.asarray(t), np.asarray(y)
    if not math.isfinite(yss) or abs(yss) < 1e-12:
        return {"rise_time": None, "settling_time": None, "overshoot_pct": None, "peak": float(np.max(np.abs(y))), "peak_time": None}
    yn = y / yss
    try:
        t10 = t[np.argmax(yn >= 0.1)]
        t90 = t[np.argmax(yn >= 0.9)]
        rise = float(t90 - t10) if np.any(yn >= 0.9) else None
    except ValueError:
        rise = None
    outside = np.flatnonzero(np.abs(yn - 1) > 0.02)
    settle = float(t[outside[-1] + 1]) if outside.size and outside[-1] + 1 < len(t) else (0.0 if not outside.size else None)
    ipk = int(np.argmax(yn))
    return {"rise_time": rise, "settling_time": settle, "overshoot_pct": max(0.0, float((yn[ipk] - 1) * 100)),
            "peak": float(y[ipk]), "peak_time": float(t[ipk])}


def _margins(num, den):
    w = np.logspace(-3, 4, 4000)
    _, h = signal.freqs(num, den, worN=w)
    mag = np.abs(h)
    ph = np.unwrap(np.angle(h))
    gm = pm = wgc = wpc = None
    idx = np.flatnonzero(np.diff(np.sign(mag - 1)))
    if idx.size:
        i = idx[0]
        wgc = float(w[i])
        pm = float(180 + np.degrees(ph[i]))
    ph_deg = np.degrees(ph)
    idx2 = np.flatnonzero(np.diff(np.sign(ph_deg + 180)))
    if idx2.size:
        i = idx2[0]
        wpc = float(w[i])
        gm = float(-20 * np.log10(mag[i])) if mag[i] > 0 else None
    return {"gain_margin_db": gm, "phase_margin_deg": pm, "gain_crossover_rad_s": wgc, "phase_crossover_rad_s": wpc}


def t_tf(args):
    num, den = _trim(_arr(args["num"], "num")), _trim(_arr(args["den"], "den"))
    if len(num) > len(den):
        raise ValueError("uygun olmayan TF (pay derecesi > payda derecesi)")
    sys_ = signal.TransferFunction(num, den)
    poles, zeros = np.roots(den), np.roots(num) if len(num) > 1 else np.array([])
    stable = bool(np.all(np.real(poles) < -1e-12))
    v = Verify()
    tmax = float(args.get("t_max") or 0) or (min(60.0, 10.0 / max(1e-3, float(np.min(np.abs(np.real(poles)))))) if stable and len(poles) else 10.0)
    t = np.linspace(0, tmax, 600)
    _, y = signal.step(sys_, T=t)
    dc = float(num[-1] / den[-1]) if abs(den[-1]) > 1e-15 else math.inf
    res = {"tf": {"num": _poly_str(num), "den": _poly_str(den)}, "poles": [_cplx(p) for p in poles], "zeros": [_cplx(z) for z in zeros],
           "stable": stable, "dc_gain": dc if math.isfinite(dc) else None}
    if stable:
        info = step_info(t, y, dc)
        res["step_info"] = info
        v.set("numeric", "ok" if abs(y[-1] - dc) < 0.02 * max(1, abs(dc)) else "fail",
              f"son değer teoremi: lim s·G(s)/s = {dc:.6g}; simülasyon sonu {y[-1]:.6g}")
        order = len(den) - 1
        if order == 1 and len(num) == 1:
            tau = den[0] / den[1]
            ref_settle = 4 * tau  # ~2 % band: 3.91 tau
            ok = info["settling_time"] is not None and abs(info["settling_time"] - 3.912 * tau) < 0.05 * tau + tmax / 600 * 2
            v.set("symbolic", "ok" if ok else "fail", f"1. mertebe: τ={tau:.4g}, analitik %2 yerleşme 3,91τ={3.912 * tau:.4g} (≈4τ={ref_settle:.4g})")
        elif order == 2 and len(num) == 1:
            wn = math.sqrt(den[2] / den[0])
            zeta = den[1] / den[0] / (2 * wn)
            if 0 < zeta < 1:
                mp = 100 * math.exp(-zeta * math.pi / math.sqrt(1 - zeta ** 2))
                tp = math.pi / (wn * math.sqrt(1 - zeta ** 2))
                ok = abs(info["overshoot_pct"] - mp) < 0.5 and abs(info["peak_time"] - tp) < tmax / 600 * 2 + 1e-3
                v.set("symbolic", "ok" if ok else "fail", f"2. mertebe: ωn={wn:.4g}, ζ={zeta:.4g}; analitik aşım %{mp:.3g}, tepe zamanı {tp:.4g} s "
                                                       f"(simülasyon %{info['overshoot_pct']:.3g}, {info['peak_time']:.4g} s)")
                res["second_order"] = {"wn": wn, "zeta": zeta, "overshoot_pct_formula": mp, "peak_time_formula": tp}
    else:
        v.set("physical", "ok", "kararsız ya da sınırda kararlı sistem: kutup(lar) sağ yarı düzlemde veya eksen üzerinde")
    w = np.logspace(-2, 3, 300)
    _, h = signal.freqs(num, den, worN=w)
    res["step"] = {"t": t[::4].tolist(), "y": [float(x) for x in y[::4]]}
    res["bode"] = {"w": w.tolist(), "mag_db": [float(20 * np.log10(max(abs(x), 1e-300))) for x in h],
                   "phase_deg": [float(x) for x in np.degrees(np.unwrap(np.angle(h)))]}
    res["nyquist"] = {"re": [float(x) for x in np.real(h)], "im": [float(x) for x in np.imag(h)]}
    res["margins"] = _margins(num, den)
    # independent cross-check: impulse response integrates to the step response
    _, yi = signal.impulse(sys_, T=t)
    cum = np.concatenate([[0], np.cumsum((yi[1:] + yi[:-1]) / 2 * np.diff(t))])
    agree = float(np.max(np.abs(cum - y))) <= 0.02 * max(1.0, float(np.max(np.abs(y))))
    v.set("substitution", "ok" if agree else "fail", "∫ dürtü yanıtı = basamak yanıtı (iki bağımsız simülasyon)")
    res["verification"] = v.result()
    return res


def t_pid(args):
    num, den = _trim(_arr(args["num"], "num")), _trim(_arr(args["den"], "den"))
    kp, ki, kd = float(args.get("kp", 1)), float(args.get("ki", 0)), float(args.get("kd", 0))
    n_f = float(args.get("n", 100))  # derivative filter: Kd·s / (1 + s/N)
    # C(s) = kp + ki/s + kd*N*s/(s+N)  ->  common denominator s(s+N)
    c_num = np.polyadd(np.polyadd(kp * np.array([1, n_f, 0]), ki * np.array([1, n_f])), kd * n_f * np.array([1, 0, 0]))
    c_den = np.array([1, n_f, 0])
    if ki == 0 and kd == 0:
        c_num, c_den = np.array([kp]), np.array([1.0])
    L_num, L_den = np.polymul(c_num, num), np.polymul(c_den, den)
    cl_num, cl_den = L_num, np.polyadd(L_den, L_num)
    r = t_tf({"num": cl_num.tolist(), "den": cl_den.tolist(), "t_max": args.get("t_max")})
    r["controller"] = {"kp": kp, "ki": ki, "kd": kd, "derivative_filter_N": n_f, "num": _poly_str(c_num), "den": _poly_str(c_den)}
    r["open_loop_margins"] = _margins(_trim(L_num), _trim(L_den))
    sse = None
    if r["stable"]:
        sse = 1 - (r["dc_gain"] or 0)
        r["steady_state_error"] = sse
        if ki != 0:
            v_ok = abs(sse) < 1e-6
            phys = next(x for x in r["verification"]["steps"] if x["step"] == "physical")
            phys.update(status="ok" if v_ok else "fail",
                        detail="integral etkisi: basamak girişte kalıcı hata 0 olmalı" + ("" if v_ok else f" (bulunan {sse:.2e})"))
            st = [x["status"] for x in r["verification"]["steps"] if x["status"] != "n/a"]
            r["verification"]["overall"] = "failed" if "fail" in st else "verified" if all(x == "ok" for x in st) else "partially_verified"
    return r


def t_ss(args):
    A = np.array(args["A"], float)
    B = np.array(args["B"], float)
    C = np.array(args["C"], float)
    D = np.array(args.get("D") or [[0.0] * B.shape[1] for _ in range(C.shape[0])], float)
    n = A.shape[0]
    if A.shape != (n, n) or n > 8 or B.shape[0] != n or C.shape[1] != n or not np.all(np.isfinite(A)):
        raise ValueError("boyutlar uyumsuz (A n×n, B n×m, C p×n; n ≤ 8)")
    eig = np.linalg.eigvals(A)
    ctrb = np.hstack([np.linalg.matrix_power(A, k) @ B for k in range(n)])
    obsv = np.vstack([C @ np.linalg.matrix_power(A, k) for k in range(n)])
    rc, ro = int(np.linalg.matrix_rank(ctrb)), int(np.linalg.matrix_rank(obsv))
    v = Verify()
    res = {"eigenvalues": [_cplx(z) for z in eig], "stable": bool(np.all(np.real(eig) < -1e-12)),
           "controllable": rc == n, "observable": ro == n, "ctrb_rank": rc, "obsv_rank": ro, "n": n}
    if B.shape[1] == 1 and C.shape[0] == 1:
        num, den = signal.ss2tf(A, B, C, D)
        num = _trim(num[0])
        res["tf"] = {"num": _poly_str(num), "den": _poly_str(den)}
        A2, B2, C2, D2 = signal.tf2ss(num, den)
        num2, den2 = signal.ss2tf(A2, B2, C2, D2)
        ok = np.allclose(np.polyval(num, 1.7j) / np.polyval(den, 1.7j), np.polyval(_trim(num2[0]), 1.7j) / np.polyval(den2, 1.7j), rtol=1e-8)
        v.set("substitution", "ok" if ok else "fail", "ss → tf → ss → tf gidiş-dönüş aynı frekans yanıtını veriyor")
        poles = np.roots(den)
        same = len(poles) == len(eig) and np.allclose(np.sort_complex(poles), np.sort_complex(eig), atol=1e-6)
        v.set("numeric", "ok" if same else "fail", "TF kutupları = A'nın özdeğerleri")
        t = np.linspace(0, float(args.get("t_max") or 10), 400)
        _, y, _ = signal.lsim((A, B, C, D), np.ones_like(t), t)
        res["step"] = {"t": t[::4].tolist(), "y": [float(x) for x in np.atleast_1d(y)[::4]]}
    res["verification"] = v.result()
    return res


def t_kalman(args):
    """1-D constant-velocity tracking with position measurements (seeded)."""
    rng = np.random.default_rng(int(args.get("seed", 7)))
    dt, n = float(args.get("dt", 0.1)), int(args.get("steps", 200))
    q, r = float(args.get("q", 0.05)), float(args.get("r", 0.5))
    if not (0 < dt <= 1 and 10 <= n <= 5000 and q > 0 and r > 0):
        raise ValueError("dt ∈ (0,1], steps 10..5000, q,r > 0")
    F = np.array([[1, dt], [0, 1]])
    H = np.array([[1.0, 0.0]])
    G = np.array([[0.5 * dt * dt], [dt]])
    Q = q * (G @ G.T)
    R = np.array([[r]])
    x = np.array([0.0, 1.0])
    est, P = np.array([0.0, 0.0]), np.eye(2) * 10
    truth, meas, xs, ks = [], [], [], []
    for _ in range(n):
        x = F @ x + (G[:, 0] * rng.normal(0, math.sqrt(q)))
        z = x[0] + rng.normal(0, math.sqrt(r))
        est = F @ est
        P = F @ P @ F.T + Q
        S = H @ P @ H.T + R
        K = P @ H.T @ np.linalg.inv(S)
        est = est + (K @ (np.array([z]) - H @ est)).ravel()
        P = (np.eye(2) - K @ H) @ P
        truth.append(x[0])
        meas.append(z)
        xs.append(est[0])
        ks.append(K.ravel().tolist())
    truth, meas, xs = map(np.array, (truth, meas, xs))
    rmse_m = float(np.sqrt(np.mean((meas - truth) ** 2)))
    rmse_k = float(np.sqrt(np.mean((xs - truth) ** 2)))
    Pss = sla.solve_discrete_are(F.T, H.T, Q, R)
    Kss = Pss @ H.T @ np.linalg.inv(H @ Pss @ H.T + R)
    v = Verify()
    v.set("numeric", "ok" if rmse_k < rmse_m else "fail", f"RMSE kestirim {rmse_k:.4g} < ölçüm {rmse_m:.4g}")
    v.set("symbolic", "ok" if np.allclose(ks[-1], Kss.ravel(), rtol=1e-3, atol=1e-6) else "fail",
          f"kararlı durum kazancı DARE çözümüyle eşleşiyor: K={np.round(Kss.ravel(), 6).tolist()}")
    step = max(1, n // 150)
    return {"rmse_measurement": rmse_m, "rmse_estimate": rmse_k, "steady_gain_dare": Kss.ravel().tolist(), "final_gain": ks[-1],
            "t": [i * dt for i in range(0, n, step)], "truth": truth[::step].tolist(), "measured": meas[::step].tolist(),
            "estimate": xs[::step].tolist(), "verification": v.result()}


def t_ekf(args):
    """EKF: 2-D position/velocity target, range-bearing measurements from the origin (seeded)."""
    rng = np.random.default_rng(int(args.get("seed", 11)))
    dt, n = float(args.get("dt", 0.1)), int(args.get("steps", 300))
    sr, sb = float(args.get("sigma_range", 0.3)), math.radians(float(args.get("sigma_bearing_deg", 2.0)))
    q = float(args.get("q", 0.02))
    if not (10 <= n <= 5000 and 0 < dt <= 1 and sr > 0 and sb > 0 and q > 0):
        raise ValueError("geçersiz parametre")
    F = np.eye(4)
    F[0, 2] = F[1, 3] = dt
    Q = q * np.diag([dt ** 3 / 3, dt ** 3 / 3, dt, dt])
    R = np.diag([sr ** 2, sb ** 2])
    x = np.array([10.0, 5.0, -0.5, 0.8])
    est = np.array([9.0, 6.0, 0.0, 0.0])
    P = np.diag([4.0, 4.0, 1.0, 1.0])
    err_e, err_m, nees, track = [], [], [], []
    for i in range(n):
        x = F @ x + rng.multivariate_normal(np.zeros(4), Q)
        rr = math.hypot(x[0], x[1]) + rng.normal(0, sr)
        bb = math.atan2(x[1], x[0]) + rng.normal(0, sb)
        est = F @ est
        P = F @ P @ F.T + Q
        px, py = est[0], est[1]
        d2 = px * px + py * py
        d = math.sqrt(d2)
        Hj = np.array([[px / d, py / d, 0, 0], [-py / d2, px / d2, 0, 0]])
        innov = np.array([rr - d, math.atan2(math.sin(bb - math.atan2(py, px)), math.cos(bb - math.atan2(py, px)))])
        S = Hj @ P @ Hj.T + R
        K = P @ Hj.T @ np.linalg.inv(S)
        est = est + K @ innov
        P = (np.eye(4) - K @ Hj) @ P
        mx, my = rr * math.cos(bb), rr * math.sin(bb)
        e = est[:2] - x[:2]
        err_e.append(float(e @ e))
        err_m.append((mx - x[0]) ** 2 + (my - x[1]) ** 2)
        nees.append(float(e @ np.linalg.inv(P[:2, :2]) @ e))
        if i % max(1, n // 150) == 0:
            track.append([float(x[0]), float(x[1]), float(est[0]), float(est[1]), mx, my])
    rmse_e, rmse_m = math.sqrt(np.mean(err_e)), math.sqrt(np.mean(err_m))
    anees = float(np.mean(nees[n // 5:]))
    v = Verify()
    v.set("numeric", "ok" if rmse_e < rmse_m else "fail", f"konum RMSE: EKF {rmse_e:.4g} < ham ölçüm {rmse_m:.4g}")
    v.set("physical", "ok" if 0.5 < anees < 4.0 else "fail", f"ortalama NEES {anees:.3g} (2 boyut için beklenen ≈ 2: tutarlı kovaryans)")
    return {"rmse_ekf": rmse_e, "rmse_measurement": rmse_m, "anees": anees, "track": track, "verification": v.result()}


TASKS = {"tf": t_tf, "pid": t_pid, "ss": t_ss, "kalman": t_kalman, "ekf": t_ekf}
__all__ = ["TASKS", "num_close"]
