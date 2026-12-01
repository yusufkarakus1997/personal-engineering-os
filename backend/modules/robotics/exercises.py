"""Built-in learning → practice exercises (V1.3). Hand-written; starter code is
shown to the user, reference solutions are used only by the test-suite and are
never returned by the API. Code runs only when the user presses "Çalıştır"
(one-shot sandbox, see backend/core/sandbox_usercode.py)."""
from __future__ import annotations

EXERCISES = [
    {
        "key": "odometry", "harness": "odometry", "level": "başlangıç", "topic": "Diferansiyel sürüş kinematiği / odometri",
        "title": "Diferansiyel sürüş odometrisi",
        "learning_goal": "Tekerlek hızlarından gövde hızlarını ve yeni pozu hesaplamak; Euler ile tam (yay) entegrasyonu karşılaştırmak.",
        "prerequisites": ["trigonometri", "türev ve entegrasyon", "dönme açısı"],
        "math_basis": "v = (vR + vL)/2, ω = (vR − vL)/L; ẋ = v·cos θ, ẏ = v·sin θ, θ̇ = ω. Sabit (v, ω) için tam çözüm: "
                      "x' = x + (v/ω)(sin(θ+ωΔt) − sin θ), y' = y − (v/ω)(cos(θ+ωΔt) − cos θ).",
        "requirements": "odometry_step(x, y, theta, v_left, v_right, wheel_base, dt) → (x, y, theta). Yalnızca math/numpy.",
        "test_scenario": "L = 0,4 m, dt = 0,02 s; düz, sola yay, yerinde dönüş, sağa yay ve geri hareketten oluşan 11,5 s'lik komut dizisi.",
        "acceptance": ["son konum hatası ≤ 0,05 m", "en büyük konum hatası ≤ 0,08 m", "son yön hatası ≤ 0,02 rad"],
        "starter_code": '''import math


def odometry_step(x, y, theta, v_left, v_right, wheel_base, dt):
    """Tekerlek yüzey hızlarından (m/s) dt saniye sonraki pozu döndürün."""
    v = 0.0      # TODO: gövde doğrusal hızı
    w = 0.0      # TODO: açısal hız
    # TODO: pozu güncelleyin
    return x, y, theta
''',
    },
    {
        "key": "pid", "harness": "pid", "level": "başlangıç", "topic": "PID kontrol",
        "title": "PID ayarı: ikinci dereceden sistem",
        "learning_goal": "Ayrık PID adımını yazmak ve kazançları aşma/yerleşme/kalıcı hata ölçütlerine göre ayarlamak.",
        "prerequisites": ["geri besleme", "türev ve integral", "basamak cevabı"],
        "math_basis": "u = Kp·e + Ki·∫e dt + Kd·de/dt; tesis: ÿ + 2ζωn ẏ + ωn² y = K ωn² u (ωn = 4 rad/s, ζ = 0,3), |u| ≤ 10.",
        "requirements": "KP, KI, KD sabitleri ve pid_step(error, prev_error, integral, dt, kp, ki, kd) → (u, integral).",
        "test_scenario": "Birim basamak, dt = 0,01 s, 5 s simülasyon, çıkış doyumu 10 (basit anti-windup).",
        "acceptance": ["kararlı", "aşma ≤ %10", "yerleşme süresi (%2) ≤ 2,5 s", "kalıcı hata ≤ 0,02"],
        "starter_code": '''KP, KI, KD = 1.0, 0.0, 0.0


def pid_step(error, prev_error, integral, dt, kp, ki, kd):
    """Bir kontrol adımı: (u, yeni_integral) döndürün."""
    u = kp * error   # TODO: I ve D terimleri
    return u, integral
''',
    },
    {
        "key": "pure_pursuit", "harness": "pure_pursuit", "level": "orta", "topic": "Pure Pursuit / yörünge takibi",
        "title": "Pure Pursuit ile yol takibi",
        "learning_goal": "Önden bakış noktasını bulup eğriliği hesaplamak; yanal hatayı ölçmek.",
        "prerequisites": ["diferansiyel sürüş kinematiği", "vektörler", "açı farkı (wrap)"],
        "math_basis": "Önden bakış noktası robot çerçevesinde α açısında, Ld uzaklıkta: κ = 2·sin α / Ld, ω = v·κ.",
        "requirements": "pure_pursuit(x, y, theta, path, lookahead, v) → ω (rad/s). path: [(x, y), …].",
        "test_scenario": "s_curve ve lane_change yolları, v = 0,8 m/s, Ld = 1,0 m, düz zemin, 60 s sınır.",
        "acceptance": ["her iki yolda hedefe ulaşma", "ortalama yanal hata ≤ 0,15 m", "en büyük yanal hata ≤ 0,5 m"],
        "starter_code": '''import math


def pure_pursuit(x, y, theta, path, lookahead, v):
    """path üzerindeki önden bakış noktasına göre açısal hızı döndürün."""
    # TODO: robota en yakın yol noktasını, ondan sonra lookahead uzaklıktaki noktayı bulun
    # TODO: alpha = hedef yönü - theta (wrap edin), w = 2 * v * sin(alpha) / Ld
    return 0.0
''',
    },
    {
        "key": "astar", "harness": "astar", "level": "orta", "topic": "A* / Dijkstra",
        "title": "Izgara üzerinde A* (4 komşuluk)",
        "learning_goal": "Öncelik kuyruğu ve kabul edilebilir sezgisel ile en kısa yolu bulmak; ulaşılamaz hedefi bildirmek.",
        "prerequisites": ["graf arama", "öncelik kuyruğu (heapq)", "Manhattan uzaklığı"],
        "math_basis": "f(n) = g(n) + h(n); h kabul edilebilir (gerçek maliyeti aşmaz) ise A* en kısa yolu bulur.",
        "requirements": "plan(grid, start, goal) → [(satır, sütun), …] ya da None. grid: '#' engel, '.' boş; 4 komşu, birim maliyet.",
        "test_scenario": "Odalar, rastgele engeller ve labirent haritaları; ayrıca duvarla bölünmüş ulaşılamaz bir harita.",
        "acceptance": ["3/3 geçerli yol", "3/3 en kısa yol (BFS referansıyla)", "ulaşılamaz hedefte None/[]"],
        "starter_code": '''import heapq


def plan(grid, start, goal):
    """grid: satır listesi ('#' engel). start/goal: (satır, sütun). Yol ya da None döndürün."""
    # TODO: open listesi (heapq), g maliyetleri, ebeveynler; h = Manhattan
    return None
''',
    },
    {
        "key": "ekf", "harness": "ekf", "level": "ileri", "topic": "Kalman filtresi / EKF / lokalizasyon",
        "title": "Yer işaretleriyle EKF lokalizasyonu",
        "learning_goal": "Hareket modeli Jacobian'ı ve menzil-açı ölçüm modeliyle EKF tahmin/güncelleme adımlarını yazmak.",
        "prerequisites": ["lineer cebir (matris çarpımı, ters)", "olasılık (Gauss, kovaryans)", "Kalman filtresi"],
        "math_basis": "Tahmin: μ' = g(μ, u), Σ' = G Σ Gᵀ + Q. Güncelleme: K = Σ Hᵀ (H Σ Hᵀ + R)⁻¹, μ = μ + K (z − h(μ)), "
                      "Σ = (I − K H) Σ; h = [√q, atan2(dy, dx) − θ].",
        "requirements": "ekf_predict(mu, sigma, v, w, dt, Q) ve ekf_update(mu, sigma, z, landmark, R) → (mu, sigma). numpy kullanılabilir.",
        "test_scenario": "Daire çizen robot, gürültülü odometri (σv = 0,1, σω = 0,05), 6 yer işareti, 300 adım, sabit tohum.",
        "acceptance": ["EKF RMSE ≤ 0,2 m", "EKF RMSE ≤ 0,5 × ölü hesap RMSE", "son kovaryans simetrik ve PSD"],
        "starter_code": '''import math
import numpy as np


def ekf_predict(mu, sigma, v, w, dt, Q):
    th = mu[2]
    mu = mu + np.array([v * dt * math.cos(th), v * dt * math.sin(th), w * dt])
    G = np.eye(3)  # TODO: hareket modelinin Jacobian'ı
    return mu, G @ sigma @ G.T + Q


def ekf_update(mu, sigma, z, landmark, R):
    # TODO: beklenen ölçüm, H Jacobian'ı, Kalman kazancı, açı farkını wrap edin
    return mu, sigma
''',
    },
    {
        "key": "ik_2link", "harness": "ik_2link", "level": "orta", "topic": "İleri / ters kinematik",
        "title": "2 eklemli kol ters kinematiği",
        "learning_goal": "Kosinüs teoremiyle kapalı form ters kinematik; erişilemez hedefleri tespit etmek.",
        "prerequisites": ["trigonometri", "ileri kinematik", "atan2"],
        "math_basis": "c2 = (x² + y² − l1² − l2²) / (2 l1 l2); q2 = atan2(±√(1−c2²), c2); q1 = atan2(y, x) − atan2(l2 s2, l1 + l2 c2).",
        "requirements": "ik_2link(l1, l2, x, y) → (q1, q2) radyan ya da erişilemezse None.",
        "test_scenario": "l1 = 1,0, l2 = 0,7; 200 rastgele hedef (bir kısmı erişim dışında), sabit tohum.",
        "acceptance": ["tüm erişilebilir hedeflerde FK hatası ≤ 1e-4 m", "erişilemez hedeflerde None"],
        "starter_code": '''import math


def ik_2link(l1, l2, x, y):
    """Uç noktayı (x, y)'ye götüren (q1, q2); erişilemezse None."""
    # TODO
    return None
''',
    },
]

# Reference solutions: tests only (never sent to the client).
REFERENCE = {
    "odometry": '''import math
def odometry_step(x, y, theta, v_left, v_right, wheel_base, dt):
    v = (v_right + v_left) / 2
    w = (v_right - v_left) / wheel_base
    if abs(w) < 1e-9:
        return x + v * math.cos(theta) * dt, y + v * math.sin(theta) * dt, theta
    r = v / w
    t2 = theta + w * dt
    return x + r * (math.sin(t2) - math.sin(theta)), y - r * (math.cos(t2) - math.cos(theta)), t2
''',
    "pid": '''KP, KI, KD = 3.0, 4.0, 0.8
def pid_step(error, prev_error, integral, dt, kp, ki, kd):
    integral += error * dt
    return kp * error + ki * integral + kd * (error - prev_error) / dt, integral
''',
    "pure_pursuit": '''import math
def pure_pursuit(x, y, theta, path, lookahead, v):
    i = min(range(len(path)), key=lambda k: (path[k][0] - x) ** 2 + (path[k][1] - y) ** 2)
    j = i
    while j < len(path) - 1 and math.hypot(path[j][0] - x, path[j][1] - y) < lookahead:
        j += 1
    a = math.atan2(path[j][1] - y, path[j][0] - x) - theta
    a = (a + math.pi) % (2 * math.pi) - math.pi
    return 2 * v * math.sin(a) / max(1e-6, math.hypot(path[j][0] - x, path[j][1] - y))
''',
    "astar": '''import heapq
def plan(grid, start, goal):
    start, goal = tuple(start), tuple(goal)
    h = lambda p: abs(p[0] - goal[0]) + abs(p[1] - goal[1])
    openq, g, parent = [(h(start), 0, start)], {start: 0}, {}
    while openq:
        _, d, u = heapq.heappop(openq)
        if u == goal:
            path = [u]
            while u in parent:
                u = parent[u]; path.append(u)
            return path[::-1]
        if d > g[u]:
            continue
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            v = (u[0] + dr, u[1] + dc)
            if 0 <= v[0] < len(grid) and 0 <= v[1] < len(grid[0]) and grid[v[0]][v[1]] != '#' and d + 1 < g.get(v, 1e18):
                g[v] = d + 1; parent[v] = u
                heapq.heappush(openq, (d + 1 + h(v), d + 1, v))
    return None
''',
    "ekf": '''import math
import numpy as np
def ekf_predict(mu, sigma, v, w, dt, Q):
    th = mu[2]
    mu = mu + np.array([v * dt * math.cos(th), v * dt * math.sin(th), w * dt])
    G = np.array([[1, 0, -v * dt * math.sin(th)], [0, 1, v * dt * math.cos(th)], [0, 0, 1]])
    return mu, G @ sigma @ G.T + Q
def ekf_update(mu, sigma, z, landmark, R):
    dx, dy = landmark[0] - mu[0], landmark[1] - mu[1]
    q = dx * dx + dy * dy
    zhat = np.array([math.sqrt(q), math.atan2(dy, dx) - mu[2]])
    H = np.array([[-dx / math.sqrt(q), -dy / math.sqrt(q), 0], [dy / q, -dx / q, -1]])
    K = sigma @ H.T @ np.linalg.inv(H @ sigma @ H.T + R)
    y = z - zhat
    y[1] = (y[1] + math.pi) % (2 * math.pi) - math.pi
    mu = mu + K @ y
    sigma = (np.eye(3) - K @ H) @ sigma
    return mu, (sigma + sigma.T) / 2
''',
    "ik_2link": '''import math
def ik_2link(l1, l2, x, y):
    c2 = (x * x + y * y - l1 * l1 - l2 * l2) / (2 * l1 * l2)
    if abs(c2) > 1:
        return None
    s2 = math.sqrt(1 - c2 * c2)
    q2 = math.atan2(s2, c2)
    return math.atan2(y, x) - math.atan2(l2 * s2, l1 + l2 * c2), q2
''',
}

BY_KEY = {e["key"]: e for e in EXERCISES}


def public(e: dict) -> dict:
    return {k: v for k, v in e.items() if k != "reference"}
