"""Hand-written rubrics, interview questions and parametrised engineering challenges (V1.6).
Challenge answer keys are computed by the deterministic calculators, never by the model."""
from __future__ import annotations

import random

from ..hardware import robotcalc
from ..mathlab import eng

LEVELS = "0 = yok, 1 = zayıf, 2 = kısmen, 3 = iyi, 4 = çok iyi"
RUBRICS = {
    "math": ("Matematiksel problem çözme", [("Doğru yöntem seçimi", 3), ("İşlem doğruluğu", 3), ("Sonucun kontrolü", 2), ("Açık gösterim", 2)]),
    "algorithm": ("Algoritma tasarımı", [("Doğruluk", 3), ("Karmaşıklık analizi", 2), ("Uç durumlar", 2), ("Açıklık", 1)]),
    "architecture": ("Sistem mimarisi", [("Gereksinim karşılama", 3), ("Bileşen ayrımı ve arayüzler", 3), ("Hata ve güvenlik düşünülmüş mü", 2), ("Ölçeklenebilirlik ve bakım", 2)]),
    "code_reading": ("Kod okuma", [("Akışı doğru anlama", 3), ("Hata ve risk tespiti", 3), ("Açıklama netliği", 2)]),
    "debugging": ("Hata ayıklama", [("Hipotez kurma", 3), ("Sistematik daraltma", 3), ("Kök neden", 3), ("Doğrulama", 1)]),
    "control": ("Kontrol sistemi tasarımı", [("Model ve varsayımlar", 2), ("Kararlılık analizi", 3), ("Performans ölçütleri", 3), ("Doyma ve gerçek sınırlar", 2)]),
    "kinematics": ("Robot kinematiği", [("Doğru model", 3), ("Türetme", 3), ("Tekillik ve sınırlar", 2), ("Birim tutarlılığı", 2)]),
    "power": ("Elektronik ve güç hesabı", [("Doğru formüller", 3), ("Birim ve büyüklük", 3), ("Güvenlik payı", 2), ("Isı ve akım sınırları", 2)]),
    "sensors": ("Sensör seçimi", [("Gereksinime uygunluk", 3), ("Gürültü, doğruluk ve hız", 3), ("Arayüz ve güç uyumu", 2), ("Maliyet ve erişilebilirlik", 2)]),
    "safety": ("Güvenlik analizi", [("Tehlike tanımlama", 3), ("Risk değerlendirme", 3), ("Önlemler", 3), ("Doğrulama planı", 1)]),
    "experiment": ("Deney tasarımı", [("Hipotez ve değişkenler", 3), ("Kontrol ve tekrar", 3), ("Ölçüm ve metrik", 2), ("Geçerlilik tehditleri", 2)]),
    "reporting": ("Teknik raporlama", [("Yapı", 2), ("Ölçülmüş sonuçlar ile iddiaların ayrımı", 3), ("Sınırlılıklar", 2), ("Kaynak gösterme", 2)]),
    "interview": ("Mülakat cevabı", [("Teknik doğruluk", 3), ("Derinlik", 2), ("Yapı ve iletişim", 2), ("Pratik deneyim kanıtı", 2)]),
}

ROLES = {
    "junior_robotics": ("Junior robotics engineer", [
        "Diferansiyel sürüşlü bir robotun teker hızlarından doğrusal ve açısal hızı nasıl hesaplarsınız?",
        "Odometri neden zamanla kayar ve bunu hangi sensörlerle düzeltirsiniz?",
        "PID kazançlarını sahada nasıl ayarlarsınız; hangi işaretlere bakarsınız?",
        "Bir LiDAR ile kamera arasında sensör seçimi yaparken hangi ölçütleri karşılaştırırsınız?",
        "Bir robot projesinde karşılaştığınız bir hatayı ve kök nedenini nasıl bulduğunuzu anlatın."]),
    "embedded": ("Embedded systems engineer", [
        "Kesme (interrupt) servis rutininde neleri yapmamalısınız ve neden?",
        "I2C ile SPI arasındaki farklar nelerdir; hangi durumda hangisini seçersiniz?",
        "Paylaşılan bir değişkene ISR ve ana döngüden erişirken yarış koşulunu nasıl önlersiniz?",
        "Bir motor sürücüsü kartında güç ve topraklama tasarımında nelere dikkat edersiniz?",
        "Bellek sızıntısı ya da yığın taşması şüphesini gömülü sistemde nasıl doğrularsınız?"]),
    "ros2": ("ROS 2 developer", [
        "ROS 2'de QoS profilleri nedir; sensör verisi ve komutlar için hangi ayarları seçersiniz?",
        "Bir düğümün yaşam döngüsünü (lifecycle node) ne zaman kullanırsınız?",
        "tf2 dönüşüm ağacında 'extrapolation into the future' hatasını nasıl çözersiniz?",
        "Çok düğümlü bir sistemi launch dosyasıyla parametreli başlatmayı anlatın.",
        "ROS 2 düğümlerinizi nasıl test edersiniz (birim, launch_testing, simülasyon)?"]),
    "autonomy": ("Autonomous systems engineer", [
        "Lokalizasyon, haritalama ve planlama arasındaki veri akışını anlatın.",
        "Global ve yerel planlayıcı arasındaki farkı ve tipik algoritmaları açıklayın.",
        "Dinamik engellerden kaçınmada güvenlik ve performans dengesini nasıl kurarsınız?",
        "Sensör arızasında (ör. LiDAR kaybı) sistem nasıl güvenli davranmalı?",
        "Simülasyonda başarılı bir algoritmayı sahaya taşırken hangi riskleri yönetirsiniz?"]),
    "control": ("Control systems engineer", [
        "Kazanç payı ve faz payı ne anlatır; tasarımda hedef değerleriniz nelerdir?",
        "Integral windup nedir ve nasıl önlenir?",
        "Durum geri beslemesi ile PID arasında ne zaman tercih yaparsınız?",
        "Kalman filtresinde Q ve R matrislerini nasıl ayarlarsınız?",
        "Bir sistemin transfer fonksiyonunu deneysel olarak nasıl elde edersiniz?"]),
    "vision": ("Computer vision engineer", [
        "Kamera kalibrasyonu neden gerekir ve iç/dış parametreler nelerdir?",
        "Bir nesne tespit modelinin sahadaki başarımını nasıl ölçersiniz (metrikler, veri seti)?",
        "Gerçek zamanlı çalışması gereken bir görü hattında gecikmeyi nasıl azaltırsınız?",
        "Işık koşulları değişen tarım ortamında segmentasyon için neler yaparsınız?",
        "Stereo derinlik ile monoküler derinlik kestirimi arasındaki ödünleşimler nelerdir?"]),
}

CHALLENGES = {
    "motor_sizing": {
        "title": "Eğimli bahçede çalışan robot için motor torku",
        "rubric": "power",
        "ask": "Motor başına gereken tork (güvenlik katsayısı dahil), N·m",
        "unit": "N*m", "tolerance": 0.05,
    },
    "battery_sizing": {
        "title": "Batarya ile çalışma süresi",
        "rubric": "power",
        "ask": "Bu yükte çalışma süresi, saat",
        "unit": "h", "tolerance": 0.03,
    },
    "tipping": {
        "title": "Yanal devrilme açısı",
        "rubric": "safety",
        "ask": "Statik yanal devrilme açısı, derece",
        "unit": "deg", "tolerance": 0.02,
    },
    "bandwidth": {
        "title": "Uzaktan izleme için bant genişliği",
        "rubric": "architecture",
        "ask": "Toplam veri hızı, Mbit/s",
        "unit": "Mbit/s", "tolerance": 0.03,
    },
}


def make_challenge(kind: str, seed: int) -> dict:
    """Parametrised task; the answer key comes from the deterministic calculators."""
    rnd = random.Random(seed)
    c = CHALLENGES[kind]
    if kind == "motor_sizing":
        p = {"mass": rnd.choice([30, 45, 60, 80]), "wheel_radius": rnd.choice([0.08, 0.1, 0.125, 0.15]), "slope": rnd.choice([8, 12, 15, 20]),
             "driven_wheels": rnd.choice([2, 4]), "efficiency": 0.85, "rolling_resistance": rnd.choice([0.03, 0.05, 0.1]),
             "acceleration": 0.2, "safety_factor": 1.5}
        res = robotcalc.drive_torque(p)
        answer = res["results"]["torque_per_motor_sf"]["value"]
        text = (f"{p['mass']} kg kütleli, {p['driven_wheels']} tahrikli tekerli bir tarım robotu {p['slope']}° eğimli "
                f"bir yamaçta 0,2 m/s² ivmeyle tırmanacak. Teker yarıçapı {p['wheel_radius']} m, yuvarlanma katsayısı {p['rolling_resistance']}, "
                f"aktarma verimi 0,85, güvenlik katsayısı 1,5. Motor başına gereken torku hesaplayın.")
    elif kind == "battery_sizing":
        p = {"voltage": rnd.choice([12, 24, 48]), "capacity": rnd.choice([10, 20, 30, 50]), "load": rnd.choice([60, 90, 150, 240]),
             "dod": 0.8, "efficiency": 0.9}
        res = eng.battery(p)
        answer = res["results"]["runtime"]["value"]
        text = (f"{p['voltage']} V {p['capacity']} Ah bir batarya ortalama {p['load']} W çeken bir robotu besliyor. "
                f"Kullanılabilir deşarj oranı 0,8, dönüşüm verimi 0,9. Çalışma süresini saat olarak bulun.")
    elif kind == "tipping":
        p = {"cg_height": rnd.choice([0.3, 0.4, 0.5, 0.6]), "track_width": rnd.choice([0.4, 0.5, 0.6, 0.7]), "wheelbase": 0.6, "slope": 0}
        res = robotcalc.tipping(p)
        answer = res["results"]["lateral_limit"]["value"]
        text = (f"Ağırlık merkezi yüksekliği {p['cg_height']} m, iz genişliği {p['track_width']} m olan robotun statik yanal devrilme "
                f"açısını derece cinsinden bulun.")
    else:
        fps = rnd.choice([10, 15, 30])
        comp = rnd.choice([0.05, 0.1, 0.2])
        p = {"streams": [{"name": "kamera", "rate_hz": fps, "size_bytes": 921600, "compression": comp, "overhead": 0},
                         {"name": "lidar", "rate_hz": 10, "size_bytes": 14400, "compression": 1, "overhead": 0}], "link_capacity": 50}
        res = robotcalc.bandwidth(p)
        answer = res["results"]["total"]["value"]
        text = (f"640×480 RGB (921 600 bayt) kamera {fps} Hz ve {comp} sıkıştırma oranıyla, 14 400 baytlık LiDAR taraması 10 Hz ile "
                f"gönderiliyor (ek yük yok). Toplam veri hızını Mbit/s olarak hesaplayın.")
    return {"kind": kind, "title": c["title"], "text": text, "ask": c["ask"], "unit": c["unit"], "params": p, "seed": seed,
            "answer": round(answer, 6), "tolerance": c["tolerance"], "rubric": c["rubric"]}


def weighted_total(scores: list[dict], rubric_key: str) -> float:
    crit = dict(RUBRICS[rubric_key][1])
    tot_w = sum(crit.values())
    got = sum(crit.get(s["criterion"], 0) * max(0, min(4, int(s["score"]))) for s in scores)
    return round(100 * got / (4 * tot_w), 1) if tot_w else 0.0
