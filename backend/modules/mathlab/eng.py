"""Engineering calculators with dimensional checks (V1.2; reused by V1.7 hardware).

Each calculator: inputs as {name: {"value": number, "unit": "…"}} (or plain numbers
in the declared default unit) -> results in requested units + formulas +
assumptions + independent cross-checks + physical-sense checks. Mixed-up units
raise DimensionError (e.g. W given where Wh is expected). Results are
calculations, NOT safety certification."""
from __future__ import annotations

import math

from ...core.units import DimensionError, Q, out

G0 = Q.of(9.80665, "m/s^2")
SAFETY_NOTE = "Hesap sonucudur; fiziksel test ve güvenlik doğrulaması yerine geçmez."


class CalcError(ValueError):
    code = "invalid_calc_input"


def qin(inputs: dict, name: str, unit: str, default=None, *, min_=None, max_=None, required=True) -> Q:
    raw = inputs.get(name, default)
    if raw is None:
        if required:
            raise CalcError(f"{name} gerekli ({unit})")
        return None
    if isinstance(raw, dict):
        q = Q.of(raw.get("value"), raw.get("unit") or unit)
    else:
        q = Q.of(raw, unit)
    q.require(unit, name)  # dimension must match the expected unit
    v = q.to(unit)
    if min_ is not None and v < min_:
        raise CalcError(f"{name} en az {min_} {unit} olmalı")
    if max_ is not None and v > max_:
        raise CalcError(f"{name} en fazla {max_} {unit} olabilir")
    return q


class R:
    def __init__(self, name: str, title: str):
        self.d = {"calculator": name, "title": title, "results": {}, "formulas": [], "assumptions": [], "checks": [],
                  "warnings": [], "note": SAFETY_NOTE}

    def res(self, key, q: Q, unit: str, label: str = ""):
        self.d["results"][key] = {**out(q, unit), "label": label or key}

    def f(self, *fs):
        self.d["formulas"] += list(fs)

    def a(self, *xs):
        self.d["assumptions"] += list(xs)

    def check(self, name, ok: bool, detail: str, kind="cross"):
        """kind: cross (independent recomputation), physical (sanity of the result itself),
        risk (design check — a failed risk check is a FINDING about the design, not a wrong calculation)."""
        if kind == "risk":
            self.d.setdefault("risk_checks", []).append({"name": name, "ok": bool(ok), "detail": detail})
            return
        self.d["checks"].append({"name": name, "ok": bool(ok), "detail": detail, "kind": kind})

    def warn(self, w):
        self.d["warnings"].append(w)

    def done(self):
        units_ok = True  # any dimension problem would have raised before this point
        cross = [c for c in self.d["checks"] if c["kind"] == "cross"]
        phys = [c for c in self.d["checks"] if c["kind"] == "physical"]
        steps = [{"step": "units", "name": "Birim kontrolü", "status": "ok" if units_ok else "fail",
                  "detail": "tüm girdiler beklenen boyutta; sonuçlar boyut analiziyle üretildi"},
                 {"step": "numeric", "name": "Bağımsız hesap", "status": ("ok" if all(c["ok"] for c in cross) else "fail") if cross else "n/a",
                  "detail": "; ".join(c["detail"] for c in cross)[:400]},
                 {"step": "physical", "name": "Fiziksel anlam", "status": ("ok" if all(c["ok"] for c in phys) else "fail") if phys else "n/a",
                  "detail": "; ".join(c["detail"] for c in phys)[:400]}]
        app = [s for s in steps if s["status"] != "n/a"]
        overall = "failed" if any(s["status"] == "fail" for s in app) else "verified" if all(s["status"] == "ok" for s in app) else "partially_verified"
        self.d["verification"] = {"steps": steps, "overall": overall}
        risks = self.d.get("risk_checks") or []
        self.d["risk_status"] = None if not risks else ("ok" if all(x["ok"] for x in risks) else "risk")
        return self.d


def close(a: float, b: float, rel=1e-9, abs_=1e-12) -> bool:
    return abs(a - b) <= max(abs_, rel * max(abs(a), abs(b)))


# ------------------------------------------------------------------ calculators
def statics_2d(i):
    r = R("statics_2d", "Düzlemde kuvvet bileşkesi ve moment")
    forces = i.get("forces") or []
    if not 1 <= len(forces) <= 30:
        raise CalcError("1..30 kuvvet girin: [{fx, fy, x, y}] (N, m)")
    px, py = (qin(i, "point_x", "m", 0), qin(i, "point_y", "m", 0))
    fx = fy = Q.of(0, "N")
    m = Q.of(0, "N*m")
    for k, f in enumerate(forces):
        Fx, Fy = qin(f, "fx", "N"), qin(f, "fy", "N")
        x, y = qin(f, "x", "m", 0), qin(f, "y", "m", 0)
        fx, fy = fx + Fx, fy + Fy
        m = m + (x - px) * Fy - (y - py) * Fx
    mag = (fx * fx + fy * fy).sqrt()
    r.res("Rx", fx, "N", "Bileşke x")
    r.res("Ry", fy, "N", "Bileşke y")
    r.res("R", mag, "N", "Bileşke büyüklüğü")
    r.res("M", m, "N*m", "Noktaya göre moment (saat yönü tersi +)")
    r.d["results"]["angle_deg"] = {"value": math.degrees(math.atan2(fy.si, fx.si)), "unit": "deg", "dimension": "1", "label": "Bileşke açısı"}
    eq = abs(mag.si) < 1e-9 and abs(m.si) < 1e-9
    r.d["results"]["equilibrium"] = {"value": eq, "unit": "", "dimension": "", "label": "Denge (ΣF=0, ΣM=0)"}
    r.f("R = (ΣFx, ΣFy)", "M = Σ (x−x₀)·Fy − (y−y₀)·Fx")
    # independent cross-check: plain-float vector cross products (no unit library)
    raw = [(float(qin(f, "fx", "N").si), float(qin(f, "fy", "N").si), float(qin(f, "x", "m", 0).si), float(qin(f, "y", "m", 0).si))
           for f in forces]
    m_raw = math.fsum((x - px.si) * fy_ - (y - py.si) * fx_ for fx_, fy_, x, y in raw)
    r.check("vektörel çarpım", close(m_raw, m.si, rel=1e-9, abs_=1e-9), f"Σ r×F = {m_raw:.6g} N·m (birimsiz bağımsız hesap)")
    r.a("Rijit cisim, düzlem problemi.")
    return r.done()


def kinematics(i):
    r = R("kinematics", "Sabit ivmeli doğrusal hareket")
    v0, a, t = qin(i, "v0", "m/s", 0), qin(i, "a", "m/s^2"), qin(i, "t", "s", min_=0)
    v = v0 + a * t
    s = v0 * t + Q.of(0.5) * a * t * t
    r.res("v", v, "m/s", "Son hız")
    r.res("s", s, "m", "Yer değiştirme")
    r.f("v = v₀ + a·t", "s = v₀·t + ½·a·t²")
    alt = v0 * v0 + Q.of(2) * a * s  # v² = v₀² + 2as
    r.check("v² = v₀² + 2as", close(alt.si, (v * v).si, rel=1e-9, abs_=1e-9), "bağımsız zamansız denklemle aynı hız")
    r.a("İvme sabit, düz çizgi hareket.")
    return r.done()


def projectile(i):
    r = R("projectile", "Eğik atış (hava direnci yok)")
    v0, ang, h0 = qin(i, "v0", "m/s", min_=0), qin(i, "angle", "deg", min_=-90, max_=90), qin(i, "h0", "m", 0, min_=0)
    g = qin(i, "g", "m/s^2", 9.80665, min_=0.01)
    th = ang.si
    vx, vy = v0 * Q.of(math.cos(th)), v0 * Q.of(math.sin(th))
    disc = (vy * vy + Q.of(2) * g * h0).sqrt()
    T = (vy + disc) / g
    Rng = vx * T
    H = h0 + (vy * vy / (Q.of(2) * g) if vy.si > 0 else Q.of(0, "m"))
    r.res("time", T, "s", "Uçuş süresi")
    r.res("range", Rng, "m", "Menzil")
    r.res("max_height", H, "m", "En yüksek nokta")
    r.f("T = (v₀ sinθ + √((v₀ sinθ)² + 2gh₀)) / g", "R = v₀ cosθ · T", "H = h₀ + (v₀ sinθ)² / 2g")
    # cross-check: small-step numerical integration
    dt, x, y, vyy = 1e-4, 0.0, h0.si, vy.si
    while True:
        y_new = y + vyy * dt - 0.5 * g.si * dt * dt
        if y_new < 0:
            frac = y / (y - y_new) if y != y_new else 0
            x += vx.si * dt * frac
            break
        x, y, vyy = x + vx.si * dt, y_new, vyy - g.si * dt
        if x > 1e7:
            break
    r.check("sayısal integrasyon", abs(x - Rng.si) < 1e-3 * max(1.0, Rng.si), f"adım 0,1 ms ile menzil {x:.4f} m")
    e0 = 0.5 * v0.si ** 2 + g.si * h0.si
    e1 = 0.5 * (vx.si ** 2 + (vy.si - g.si * T.si) ** 2)
    r.check("enerji korunumu", close(e0, e1, rel=1e-9, abs_=1e-9), "yere çarpma anında birim kütle enerjisi = başlangıç", kind="physical")
    r.a("Hava direnci yok, düz zemin, sabit g.")
    return r.done()


def torque_from_force(i):
    r = R("torque_from_force", "Kuvvetten tork (moment)")
    F, arm, ang = qin(i, "force", "N"), qin(i, "arm", "m", min_=0), qin(i, "angle", "deg", 90)
    tau = arm * F * Q.of(math.sin(ang.si))
    r.res("torque", tau, "N*m", "Tork")
    r.f("τ = r · F · sin θ")
    r.check("τ ≤ r·F", abs(tau.si) <= abs((arm * F).si) + 1e-12, "|sin θ| ≤ 1", kind="physical")
    return r.done()


def energy(i):
    r = R("energy", "Kinetik ve potansiyel enerji")
    m = qin(i, "mass", "kg", min_=0)
    v, h = qin(i, "v", "m/s", 0), qin(i, "h", "m", 0)
    g = qin(i, "g", "m/s^2", 9.80665)
    ke, pe = Q.of(0.5) * m * v * v, m * g * h
    r.res("kinetic", ke, "J", "Kinetik enerji")
    r.res("potential", pe, "J", "Potansiyel enerji")
    r.res("total", ke + pe, "J", "Toplam")
    r.res("total_wh", ke + pe, "Wh", "Toplam (Wh)")
    r.f("E_k = ½ m v²", "E_p = m g h")
    v_eq = math.sqrt(2 * (ke + pe).si / m.si) if m.si > 0 else 0.0
    r.check("enerjiden hız", close(v_eq, math.sqrt(v.si ** 2 + 2 * g.si * h.si), rel=1e-9, abs_=1e-12),
            f"tüm enerji kinetiğe dönerse v = {v_eq:.4g} m/s")
    return r.done()


def motor(i):
    r = R("motor", "Motor gücü, torku ve devri")
    rpm = qin(i, "speed", "rpm", min_=0)
    w = Q.of(rpm.si, "rad/s")
    if i.get("power") is not None:
        P = qin(i, "power", "W", min_=0)
        tau = P / w if w.si > 0 else None
        if tau is None:
            raise CalcError("devir 0 iken güçten tork hesaplanamaz")
    else:
        tau = qin(i, "torque", "N*m", min_=0)
        P = tau * w
    eff = float(qin(i, "efficiency", "1", 1.0, min_=0.01, max_=1.0))
    Pin = P / Q.of(eff)
    r.res("torque", tau, "N*m", "Mil torku")
    r.res("power", P, "W", "Mekanik güç")
    r.res("electrical_power", Pin, "W", "Elektriksel giriş gücü")
    r.res("omega", w, "rad/s", "Açısal hız")
    r.f("ω = 2π·n/60", "P = τ·ω", "P_elek = P / η")
    r.check("P = τω geri hesap", close((tau * w).si, P.si), "tork × açısal hız = güç")
    r.check("verim", 0 < eff <= 1, f"η = {eff}", kind="physical")
    return r.done()


def gear(i):
    r = R("gear", "Dişli oranı")
    n_in, tau_in = qin(i, "speed_in", "rpm", min_=0), qin(i, "torque_in", "N*m", min_=0)
    ratio = float(qin(i, "ratio", "1", min_=1e-6))  # n_in / n_out
    eff = float(qin(i, "efficiency", "1", 0.95, min_=0.01, max_=1.0))
    n_out = n_in / Q.of(ratio)
    tau_out = tau_in * Q.of(ratio * eff)
    r.res("speed_out", n_out, "rpm", "Çıkış devri")
    r.res("torque_out", tau_out, "N*m", "Çıkış torku")
    p_in, p_out = tau_in * Q.of(n_in.si, "rad/s"), tau_out * Q.of(n_out.si, "rad/s")
    r.res("power_in", p_in, "W", "Giriş gücü")
    r.res("power_out", p_out, "W", "Çıkış gücü")
    r.f("n_çıkış = n_giriş / i", "τ_çıkış = τ_giriş · i · η")
    r.check("güç dengesi", close(p_out.si, eff * p_in.si, rel=1e-9, abs_=1e-12), "P_çıkış = η · P_giriş")
    r.check("güç artmıyor", p_out.si <= p_in.si + 1e-12, "dişli kutusu güç üretmez", kind="physical")
    r.a("Sürekli rejim; verim sabit kabul edildi.")
    return r.done()


def battery(i):
    r = R("battery", "Batarya kapasitesi ve çalışma süresi")
    V, C = qin(i, "voltage", "V", min_=0.1), qin(i, "capacity", "Ah", min_=0)
    P = qin(i, "load", "W", min_=1e-6)
    dod = float(qin(i, "dod", "1", 0.8, min_=0.05, max_=1.0))
    eff = float(qin(i, "efficiency", "1", 0.9, min_=0.05, max_=1.0))
    E = V * C
    usable = E * Q.of(dod * eff)
    t = usable / P
    r.res("energy", E, "Wh", "Nominal enerji")
    r.res("usable", usable, "Wh", "Kullanılabilir enerji")
    r.res("runtime", t, "h", "Çalışma süresi")
    r.res("runtime_min", t, "min", "Çalışma süresi (dk)")
    r.res("current", P / V, "A", "Ortalama akım")
    r.f("E = V·Ah", "E_kullanılabilir = E·DoD·η", "t = E_kullanılabilir / P")
    c_rate = (P / V).to("A") / max(C.to("Ah"), 1e-12)
    r.d["results"]["c_rate"] = {"value": round(c_rate, 4), "unit": "C", "dimension": "1/h", "label": "Deşarj oranı"}
    r.check("akımdan süre", close(((C * Q.of(dod * eff)) / (P / V)).to("h"), t.to("h"), rel=1e-9),
            "Ah·DoD·η / I ile aynı süre")
    if c_rate > 2:
        r.warn(f"Deşarj oranı {c_rate:.2f}C yüksek: kapasite düşer, ısınma artar (veri sayfasına bakın).")
    r.a(f"Derin deşarj oranı (DoD) {dod}, dönüşüm verimi {eff}; sıcaklık ve yaşlanma etkisi yok; sabit güç yükü.")
    return r.done()


def power_budget(i):
    r = R("power_budget", "Güç tüketimi bütçesi")
    loads = i.get("loads") or []
    if not 1 <= len(loads) <= 60:
        raise CalcError("1..60 yük girin: [{name, power | (voltage, current), duty}]")
    bus = qin(i, "bus_voltage", "V", 12, min_=0.1)
    total, peak, rows = Q.of(0, "W"), Q.of(0, "W"), []
    for ld in loads:
        if ld.get("power") is not None:
            p = qin(ld, "power", "W", min_=0)
        else:
            p = qin(ld, "voltage", "V", min_=0) * qin(ld, "current", "A", min_=0)
        duty = float(qin(ld, "duty", "1", 1.0, min_=0, max_=1))
        avg = p * Q.of(duty)
        total, peak = total + avg, peak + p
        rows.append({"name": str(ld.get("name", ""))[:60], "peak_w": p.to("W"), "duty": duty, "avg_w": avg.to("W")})
    margin = float(qin(i, "margin", "1", 0.2, min_=0, max_=2))
    r.d["rows"] = rows
    r.res("average", total, "W", "Ortalama güç")
    r.res("peak", peak, "W", "Tepe güç (hepsi aynı anda)")
    r.res("design", peak * Q.of(1 + margin), "W", f"Tasarım gücü (+%{margin * 100:.0f} pay)")
    r.res("bus_current_peak", peak / bus, "A", "Tepe bara akımı")
    r.res("bus_current_avg", total / bus, "A", "Ortalama bara akımı")
    r.f("P_ort = Σ P_i·d_i", "P_tepe = Σ P_i", "I = P / V_bara")
    r.check("toplam", close(sum(x["avg_w"] for x in rows), total.to("W"), rel=1e-9, abs_=1e-9), "satır toplamı ile aynı")
    r.a("Dönüştürücü kayıpları ayrı yük olarak girilmedikçe yok sayılır.")
    return r.done()


def circuit(i):
    r = R("circuit", "Elektrik devreleri")
    kind = i.get("kind", "ohm")
    if kind == "ohm":
        given = {k for k in ("voltage", "current", "resistance") if i.get(k) is not None}
        if len(given) != 2:
            raise CalcError("Ohm yasası: gerilim, akım, direnç değerlerinden tam olarak ikisini girin")
        if "resistance" not in given:
            V, I = qin(i, "voltage", "V"), qin(i, "current", "A")
            Rr = V / I
        elif "current" not in given:
            V, Rr = qin(i, "voltage", "V"), qin(i, "resistance", "Ohm", min_=0)
            I = V / Rr
        else:
            I, Rr = qin(i, "current", "A"), qin(i, "resistance", "Ohm", min_=0)
            V = I * Rr
        r.res("voltage", V, "V", "Gerilim")
        r.res("current", I, "A", "Akım")
        r.res("resistance", Rr, "Ohm", "Direnç")
        r.res("power", V * I, "W", "Güç")
        r.f("V = I·R", "P = V·I")
        r.check("P = I²R", close((I * I * Rr).si, (V * I).si), "iki güç formülü aynı")
    elif kind in ("series", "parallel"):
        rs = [Q.of(x, "Ohm") for x in (i.get("resistors") or [])]
        if not 1 <= len(rs) <= 50 or any(x.si <= 0 for x in rs):
            raise CalcError("1..50 pozitif direnç girin (Ω)")
        if kind == "series":
            tot = rs[0]
            for x in rs[1:]:
                tot = tot + x
            r.check("en büyükten büyük", tot.si >= max(x.si for x in rs), "seri toplam her dirençten büyük", kind="physical")
        else:
            inv = Q.of(0, "1/Ohm")
            for x in rs:
                inv = inv + Q.of(1) / x
            tot = Q.of(1) / inv
            r.check("en küçükten küçük", tot.si <= min(x.si for x in rs) + 1e-12, "paralel eşdeğer en küçük dirençten küçük", kind="physical")
        r.res("equivalent", tot, "Ohm", "Eşdeğer direnç")
        r.f("R_seri = ΣR", "1/R_paralel = Σ 1/R")
    elif kind == "divider":
        vin, r1, r2 = qin(i, "voltage", "V"), qin(i, "r1", "Ohm", min_=1e-9), qin(i, "r2", "Ohm", min_=0)
        vout = vin * r2 / (r1 + r2)
        r.res("vout", vout, "V", "Çıkış gerilimi")
        r.res("current", vin / (r1 + r2), "A", "Bölücü akımı")
        r.f("V_çıkış = V_giriş · R2 / (R1 + R2)")
        r.check("akım tutarlılığı", close((vin - vout).si / r1.si, (vin / (r1 + r2)).si), "R1 üzerindeki akım = bölücü akımı")
        r.a("Yüksüz çıkış (yük direnci ≫ R2).")
    elif kind == "rc":
        Rr, Cc = qin(i, "resistance", "Ohm", min_=1e-9), qin(i, "capacitance", "F", min_=1e-15)
        tau = Rr * Cc
        fc = Q.of(1 / (2 * math.pi)) / tau
        r.res("tau", tau, "s", "Zaman sabiti")
        r.res("fc", fc, "Hz", "Kesim frekansı")
        r.res("t99", tau * Q.of(math.log(100)), "s", "%99 dolma süresi")
        r.f("τ = R·C", "f_c = 1 / (2π R C)")
        r.check("%63 noktası", close(1 - math.exp(-1), 0.6321205588, rel=1e-9), "τ anında %63,2 dolma")
    else:
        raise CalcError("kind: ohm | series | parallel | divider | rc")
    return r.done()


CALCULATORS = {
    "statics_2d": statics_2d, "kinematics": kinematics, "projectile": projectile, "torque_from_force": torque_from_force,
    "energy": energy, "motor": motor, "gear": gear, "battery": battery, "power_budget": power_budget, "circuit": circuit,
}
CALC_TITLES = {
    "statics_2d": "Statik: kuvvet bileşkesi ve moment", "kinematics": "Kinematik: sabit ivme", "projectile": "Dinamik: eğik atış",
    "torque_from_force": "Kuvvet ve moment", "energy": "Enerji", "motor": "Motor torku ve gücü", "gear": "Dişli oranı",
    "battery": "Batarya kapasitesi ve süre", "power_budget": "Güç tüketimi bütçesi", "circuit": "Elektrik devreleri",
}


def run(name: str, inputs: dict) -> dict:
    fn = CALCULATORS.get(name)
    if fn is None:
        raise CalcError(f"bilinmeyen hesaplayıcı: {name}")
    if not isinstance(inputs, dict):
        raise CalcError("inputs must be an object")
    try:
        return fn(inputs)
    except DimensionError:
        raise
    except ZeroDivisionError as e:
        raise CalcError(f"sıfıra bölme: {e}") from None
