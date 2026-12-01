"""Robot / hardware engineering calculators (V1.7). Unit-checked via core.units,
same result structure as mathlab/eng.py (formulas, assumptions, cross-checks,
physical-sense checks). Calculation results are NOT safety certification."""
from __future__ import annotations

import math

from ...core.units import Q
from ..mathlab.eng import CalcError, R, close, qin

SAFETY = "Hesap sonucudur; emniyet kritik tasarımlar fiziksel test ve doğrulama olmadan güvenli kabul edilemez."


def _done(r: R) -> dict:
    r.d["note"] = SAFETY
    return r.done()


def drive_torque(i):
    r = R("drive_torque", "Tahrik torku ve eğim çıkma kuvveti")
    m = qin(i, "mass", "kg", min_=0.01)
    rw = qin(i, "wheel_radius", "m", min_=0.001)
    th = qin(i, "slope", "deg", 0, min_=0, max_=60)
    crr = float(qin(i, "rolling_resistance", "1", 0.03, min_=0, max_=1))
    a = qin(i, "acceleration", "m/s^2", 0.2, min_=0)
    v = qin(i, "speed", "m/s", 1.0, min_=0)
    n = int(float(qin(i, "driven_wheels", "1", 2, min_=1, max_=16)))
    eta = float(qin(i, "efficiency", "1", 0.85, min_=0.05, max_=1))
    sf = float(qin(i, "safety_factor", "1", 1.5, min_=1, max_=10))
    g = Q.of(9.80665, "m/s^2")
    f_grade = m * g * Q.of(math.sin(th.si))
    f_roll = m * g * Q.of(math.cos(th.si) * crr)
    f_acc = m * a
    F = f_grade + f_roll + f_acc
    tau_total = F * rw
    tau_motor = tau_total / Q.of(n * eta)
    p_wheel = F * v
    r.res("f_grade", f_grade, "N", "Eğim kuvveti")
    r.res("f_roll", f_roll, "N", "Yuvarlanma direnci")
    r.res("f_acc", f_acc, "N", "İvmelenme kuvveti")
    r.res("force", F, "N", "Toplam çekiş kuvveti")
    r.res("torque_per_motor", tau_motor, "N*m", "Motor başına tork (verim dahil)")
    r.res("torque_per_motor_sf", tau_motor * Q.of(sf), "N*m", f"Güvenlik katsayılı tork (×{sf})")
    r.res("wheel_speed", Q.of(v.si / rw.si, "rad/s"), "rpm", "Tekerlek devri")
    r.res("power_total", p_wheel / Q.of(eta), "W", "Toplam mekanik güç (motor çıkışı)")
    r.f("F = m·g·(sin θ + C_rr·cos θ) + m·a", "τ_motor = F·r / (n·η)", "P = F·v / η")
    alt = m.si * 9.80665 * (math.sin(th.si) + crr * math.cos(th.si)) + m.si * a.si
    r.check("bağımsız toplam", close(alt, F.si, rel=1e-9, abs_=1e-9), "kuvvet bileşenleri skaler olarak yeniden toplandı")
    if i.get("motor_rated_torque") is not None:
        rated = qin(i, "motor_rated_torque", "N*m", min_=0)
        ok = rated.si >= tau_motor.si * sf
        r.check("motor yeterliliği", ok, f"anma torku {rated.to('N*m'):.3g} N·m, gereken (güvenlik katsayılı) {tau_motor.to('N*m') * sf:.3g} N·m",
                kind="risk")
    r.a(f"Düz eğimde sabit ivme; yuvarlanma katsayısı {crr} (zemine göre 0,01–0,3); {n} tahrikli teker yükü eşit paylaşır; hava direnci yok.")
    return _done(r)


def slip_risk(i):
    r = R("slip_risk", "Kayma riski (çekiş yeterliliği)")
    m = qin(i, "mass", "kg", min_=0.01)
    th = qin(i, "slope", "deg", 0, min_=0, max_=60)
    mu = float(qin(i, "friction", "1", 0.6, min_=0.01, max_=2))
    share = float(qin(i, "driven_load_share", "1", 1.0, min_=0.05, max_=1))
    a = qin(i, "acceleration", "m/s^2", 0.2, min_=0)
    g = 9.80665
    normal = m.si * g * math.cos(th.si) * share
    available = mu * normal
    required = m.si * g * math.sin(th.si) + m.si * a.si
    margin = available / required if required > 0 else math.inf
    r.res("available", Q.of(available, "N"), "N", "Kullanılabilir sürtünme kuvveti")
    r.res("required", Q.of(required, "N"), "N", "Gereken çekiş")
    r.d["results"]["margin"] = {"value": round(margin, 4) if math.isfinite(margin) else None, "unit": "×", "dimension": "1",
                                "label": "Çekiş payı (≥ 1,3 önerilir)"}
    th_max = math.degrees(math.atan(mu * share)) if share >= 1 else math.degrees(math.atan(mu * share))
    r.d["results"]["max_slope_static"] = {"value": round(th_max, 3), "unit": "deg", "dimension": "1",
                                          "label": "İvmesiz kaymadan çıkılabilen en büyük eğim (≈ atan(μ·pay))"}
    r.f("F_kullanılabilir = μ·m·g·cos θ·pay", "F_gerekli = m·g·sin θ + m·a")
    r.check("kayma", margin >= 1.0, "gereken çekiş ≤ kullanılabilir sürtünme" if margin >= 1 else "TEKERLEKLER KAYAR", kind="risk")
    if 1.0 <= margin < 1.3:
        r.warn("Çekiş payı 1,3'ün altında: ıslak/çamurlu zeminde kayma beklenir.")
    r.a(f"Coulomb sürtünmesi, μ = {mu} (kuru asfalt ~0,7, çim ~0,35, çamur ~0,2); tahrikli tekerlerdeki yük payı {share}.")
    return _done(r)


def tipping(i):
    r = R("tipping", "Statik devrilme riski")
    h = qin(i, "cg_height", "m", min_=0.001)
    track = qin(i, "track_width", "m", min_=0.01)
    base = qin(i, "wheelbase", "m", min_=0.01)
    xcg = qin(i, "cg_from_rear", "m", None, required=False)
    slope = qin(i, "slope", "deg", 0, min_=0, max_=80)
    lat = math.degrees(math.atan((track.si / 2) / h.si))
    rear = math.degrees(math.atan((xcg.si if xcg is not None else base.si / 2) / h.si))
    front = math.degrees(math.atan(((base.si - xcg.si) if xcg is not None else base.si / 2) / h.si))
    for key, val, lab in (("lateral_limit", lat, "Yanal devrilme açısı"), ("uphill_limit", rear, "Yokuş yukarı (geriye) devrilme açısı"),
                          ("downhill_limit", front, "Yokuş aşağı (öne) devrilme açısı")):
        r.d["results"][key] = {"value": round(val, 3), "unit": "deg", "dimension": "1", "label": lab}
    worst = min(lat, rear, front)
    margin = worst - math.degrees(slope.si)
    r.d["results"]["margin_deg"] = {"value": round(margin, 3), "unit": "deg", "dimension": "1", "label": "En kötü yön için açı payı"}
    r.f("θ_yanal = atan((iz genişliği/2) / h_ağırlık merkezi)", "θ_boyuna = atan(x / h)")
    ssf = (track.si / 2) / h.si
    r.check("SSF tutarlılığı", close(math.degrees(math.atan(ssf)), lat), f"statik kararlılık faktörü T/(2h) = {ssf:.3f}")
    r.check("eğim payı", margin > 0, f"{math.degrees(slope.si):.1f}° eğimde {margin:.1f}° pay", kind="risk")
    if 0 < margin < 10:
        r.warn("Payı 10°'nin altında: dinamik etkiler (dönüş, çarpma, yük kayması) devrilmeye yol açabilir.")
    r.a("Yalnızca STATİK durum; dönüş, ivmelenme, süspansiyon ve yük kayması dikkate alınmadı.")
    return _done(r)


def bandwidth(i):
    r = R("bandwidth", "Haberleşme bant genişliği")
    streams = i.get("streams") or []
    if not 1 <= len(streams) <= 50:
        raise CalcError("1..50 veri akışı girin: [{name, rate_hz, size_bytes, compression, overhead}]")
    total = Q.of(0, "bit/s")
    rows = []
    for s in streams:
        hz = qin(s, "rate_hz", "Hz", min_=0)
        size = qin(s, "size_bytes", "B", min_=0)
        comp = float(qin(s, "compression", "1", 1.0, min_=0.001, max_=1))
        over = float(qin(s, "overhead", "1", 0.1, min_=0, max_=2))
        rate = hz * size * Q.of(comp * (1 + over))
        total = total + rate
        rows.append({"name": str(s.get("name", ""))[:60], "mbit_s": round(rate.to("Mbit/s"), 4)})
    link = qin(i, "link_capacity", "Mbit/s", 50, min_=0.001)
    util = total.si / link.si
    r.d["rows"] = rows
    r.res("total", total, "Mbit/s", "Toplam veri hızı")
    r.d["results"]["utilization"] = {"value": round(util, 4), "unit": "", "dimension": "1", "label": "Bağlantı kullanımı (≤ 0,7 önerilir)"}
    r.f("hız = frekans × boyut × sıkıştırma × (1 + ek yük)")
    r.check("toplam", close(sum(x["mbit_s"] for x in rows), total.to("Mbit/s"), rel=1e-3, abs_=1e-4), "satır toplamı")
    r.check("kapasite", util <= 0.7, f"kullanım %{util * 100:.0f} (bağlantının gerçek verimi anma değerinin altındadır)", kind="risk")
    r.a("Bağlantı kapasitesi gerçek (ölçülmüş) veri hızı olmalı; Wi-Fi'de anma değerinin yarısı bile olmayabilir.")
    return _done(r)


def storage(i):
    r = R("storage", "Veri depolama kapasitesi")
    rate = qin(i, "data_rate", "MB/s", min_=0)
    hours = qin(i, "duration", "h", min_=0)
    disk = qin(i, "disk", "GB", None, required=False)
    total = rate * hours
    r.res("total", total, "GB", "Toplam veri")
    r.f("kapasite = veri hızı × süre")
    if disk is not None:
        free_ratio = 1 - total.si / disk.si if disk.si else 0
        r.res("hours_until_full", Q.of(disk.si / rate.si, "s") if rate.si else Q.of(0, "s"), "h", "Disk dolana kadar süre")
        r.check("disk yeterli", total.si <= 0.8 * disk.si, f"diskin %{(1 - free_ratio) * 100:.0f}'ü kullanılır (≤ %80 önerilir)", kind="risk")
    r.check("birim", close(total.to("MB"), rate.to("MB/s") * hours.to("s"), rel=1e-9), "MB/s × s = MB")
    r.a("Sıkıştırılmamış sürekli kayıt; dosya sistemi ek yükü yok sayıldı.")
    return _done(r)


def cpu_load(i):
    r = R("cpu_load", "İşlemci yükü tahmini")
    procs = i.get("processes") or []
    if not 1 <= len(procs) <= 60:
        raise CalcError("1..60 süreç girin: [{name, cores}] (cores: tek çekirdeğin oranı, ör. 0,35)")
    cores = float(qin(i, "available_cores", "1", 4, min_=1, max_=512))
    total = 0.0
    for p in procs:
        total += float(qin(p, "cores", "1", min_=0, max_=512))
    util = total / cores
    r.d["results"]["total_cores"] = {"value": round(total, 4), "unit": "çekirdek", "dimension": "1", "label": "Toplam yük"}
    r.d["results"]["utilization"] = {"value": round(util, 4), "unit": "", "dimension": "1", "label": "Kullanım oranı (≤ 0,7 önerilir)"}
    r.f("kullanım = Σ çekirdek / mevcut çekirdek")
    r.check("gerçek zamanlılık payı", util <= 0.7, f"%{util * 100:.0f}", kind="risk")
    r.a("Değerler tahmindir; gerçek yük `top`/`htop` ile ölçülmelidir. Bellek bant genişliği ve GPU yükü dahil değil.")
    return _done(r)


def compatibility(i):
    r = R("compatibility", "Sensör ve kart uyumluluğu")
    host = i.get("host") or {}
    devices = i.get("devices") or []
    if not devices:
        raise CalcError("devices listesi gerekli")
    logic = qin(host, "logic_v", "V", 3.3).to("V")
    ifaces = {str(x).upper() for x in host.get("interfaces") or []}
    rail_a = qin(host, "rail_current", "A", None, required=False)
    issues, total_a = [], 0.0
    for d in devices:
        name = str(d.get("name", "?"))[:60]
        dv = d.get("logic_v")
        if dv is not None and abs(float(dv) - logic) > 0.3:
            issues.append({"device": name, "issue": f"mantık seviyesi {dv} V ≠ kart {logic} V: seviye dönüştürücü gerekir", "severity": "high"})
        need = {str(x).upper() for x in d.get("interfaces") or []}
        if need and not (need & ifaces):
            issues.append({"device": name, "issue": f"arayüz {sorted(need)} kartta yok (kart: {sorted(ifaces) or '—'})", "severity": "high"})
        if d.get("current_a") is not None:
            total_a += float(d["current_a"])
    if rail_a is not None and total_a > rail_a.si:
        issues.append({"device": "güç hattı", "issue": f"toplam {total_a:.2f} A > hat sınırı {rail_a.si:.2f} A", "severity": "high"})
    r.d["issues"] = issues
    r.d["results"]["issues"] = {"value": len(issues), "unit": "", "dimension": "", "label": "Uyumsuzluk sayısı"}
    r.d["results"]["rail_current"] = {"value": round(total_a, 4), "unit": "A", "dimension": "A", "label": "Cihazların toplam akımı"}
    r.check("uyumluluk", not issues, "; ".join(x["issue"] for x in issues) or "mantık seviyesi, arayüz ve akım uyumlu", kind="risk")
    r.a("Yalnızca girilen özelliklere göre kontrol; zamanlama, sürücü (driver) desteği ve EMC kontrol edilmez.")
    return _done(r)


CALCULATORS = {"drive_torque": drive_torque, "slip_risk": slip_risk, "tipping": tipping, "bandwidth": bandwidth, "storage": storage,
               "cpu_load": cpu_load, "compatibility": compatibility}
TITLES = {"drive_torque": "Motor torku ve eğim çıkma kuvveti", "slip_risk": "Kayma riski", "tipping": "Statik devrilme riski",
          "bandwidth": "Haberleşme bant genişliği", "storage": "Veri depolama kapasitesi", "cpu_load": "İşlemci yükü",
          "compatibility": "Sensör uyumluluğu", "battery": "Batarya çalışma süresi", "power_budget": "Güç bütçesi"}
