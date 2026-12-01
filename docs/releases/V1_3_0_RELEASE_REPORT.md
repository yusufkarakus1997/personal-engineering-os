# V1.3.0 — Robotics and Simulation Lab

**Durum:** IMPLEMENTED, otomatik testli. Gerçek ders içeriğinden üretilen alıştırma taslağı (gerçek qwen3) ve Gazebo'nun görsel ya da fiziksel doğrulaması **MANUAL_REQUIRED**.
**Tarih:** 2026-12-01.

**Veri:** tüm simülasyonlar sentetik ve tohumludur. Gerçek robot, sensör kaydı veya robot çalışma alanı kullanılmadı.

**Uyarı:** sonuçlar basitleştirilmiş kinematik modellere dayanır. Öğrenme ve karşılaştırma içindir; gerçek bir robotun güvenlik doğrulaması ya da donanım sertifikası **değildir**.

## 1. Tamamlanan özellikler
### Konu laboratuvarları (`backend/modules/robotics/`; numpy, deterministik)
Tüm hesaplar yalıtılmış işçide çalışır (`sim.TASKS`).
- **Kinematik:**
  - diferansiyel sürüş ve Ackermann (bisiklet modeli), sabit (v, ω) için tam yay entegrasyonu, dönüş yarıçapı formülleri
  - 2 eklemli kolda ileri ve ters kinematik: kapalı form, iki dirsek çözümü, erişim halkası
- **Planlama:**
  - A* ve Dijkstra (8 komşuluk, köşe kesme yok, oktil sezgisel)
  - RRT (sürekli uzay, çarpışma kontrollü)
  - sınır (frontier) keşfi; ulaşılamaz hedef tespiti
  - harita türleri: açık, rastgele, odalar, labirent, koridor
- **Kestirim:**
  - 1-B sabit hız Kalman filtresi
  - EKF lokalizasyon: menzil-açı ile yer işaretleri, ölü hesapla karşılaştırma, ölçüm kaybı penceresi
  - yön için sensör füzyonu: jiroskop + pusula ile tamamlayıcı filtre ve sapma kestiren 2 durumlu KF
  - sentetik LiDAR (ızgarada ışın izleme)
  - doluluk ızgarası haritalama (log-odds): **bilinen konumlarla, tam SLAM değil**; arayüzde bu şekilde etiketli
- **Kontrol:**
  - PID: 1. derece, 2. derece ve integratör tesislerinde doyum ve basit anti-windup; ölçütler aşma, yükselme, %2 yerleşme, kalıcı hata ve IAE
  - Pure Pursuit yol takibi (doğru, daire, sekiz, S eğrisi, şerit değiştirme)
  - hareketli engellere karşı reaktif kaçınma (itici alan)
- **RL temelleri:** ızgara dünyasında tablo tabanlı Q-öğrenme. Açgözlü politikanın BFS en kısa yolla karşılaştırması ve öğrenme eğrisi.

### Senaryolar ve metrikler
- **9 senaryo:** düz zemin, engebeli zemin, eğim (%10), sensör gürültüsü, tekerlek kayması, hareketli engeller, sensör kaybı, iletişim (komut) gecikmesi, odometri hatası.
- **Metrikler:**
  - konum RMSE ve ortalama yön hatası (kestirim ile gerçek aynı anda)
  - yanal hata (ortalama, RMS, en büyük), zamana göre takip hatası
  - yol uzunluğu, çarpışma sayısı, hedef başarı oranı (çarpışmasız varış), hedefe süre
  - kontrol hesabı gecikmesi (ortalama ve p95, ölçülen), CPU süresi
  - tahmini enerji. Kaba model: `P = max(m·a·v + Crr·m·g·v + m·g·v·sin(eğim), 0)/η + P_boşta`, m = 20 kg, Crr = 0,03, η = 0,7, P_boşta = 15 W.

### Öğrenmeden uygulamaya
- **6 elle yazılmış alıştırma:** odometri, PID ayarı, Pure Pursuit, A*, EKF tahmin ve güncelleme, 2 eklemli ters kinematik.
- **Her alıştırmada:** öğrenme amacı, ön koşullar, matematiksel temel, gereksinimler, başlangıç kodu, test senaryosu ve kabul kriterleri.
- **Değerlendirme:**
  - Kullanıcının kodu yalnızca **"Çalıştır ve değerlendir"** düğmesiyle çalışır: tek kullanımlık sandbox'ta, bizim simülasyonumuzun içinde.
  - Sonuç ölçüt ölçüt puanlanır. Çalıştırma kaydı (`run`) kodun özetini ve AI yardım beyanını saklar.
  - Genel bakış bağımsız çözümleri ve AI destekli çözümleri ayrı sayar.
  - Referans çözümler yalnızca testlerde kullanılır; API'den gönderilmez (test edildi).
- **Dersten taslak** (`POST /exercises/draft`):
  - Yerel qwen3, V1 ders notlarından (yoksa transkriptten) taslak üretir. Kayıt `provenance=model` olur.
  - Önerilen kod **hiçbir zaman otomatik çalıştırılmaz** (test: taslak sonrası çalıştırma kaydı yok).

### ROS 2 izole çalışma alanı (`sim_ws/`)
- **Paket `ult_sim_lab` (ament_python):**
  - Gazebo gerektirmeyen kinematik simülatör düğümü: `/cmd_vel` → `/odom` (gürültülü), `/ground_truth`, sentetik `/scan`
  - Pure Pursuit düğümü ve metrik kaydedici (`metrics.json`)
  - süre sınırlı launch dosyası
  - Gazebo SDF dünyaları: `flat`, `slope`, `rough`
- **Yalıtım** (`ros_ws.py`):
  - Ortam temiz başlar; arka uçtaki ROS kaynaklı PYTHONPATH ve `.venv` aktarılmaz. `setup.bash` alt süreçte kaynaklanır.
  - `ROS_DOMAIN_ID`, `/proc/net/udp{,6}` içinde DDS portu bağlı olmayan ilk domain olarak seçilir (42'den başlar).
  - `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, `ROS_LOCALHOST_ONLY=1`; Gazebo için `GZ_IP=127.0.0.1` ve ayrı `GZ_PARTITION`.
  - Ayrı süreç grubu ve `nice 10`; aynı anda tek iş.
  - Zaman aşımında SIGINT → SIGTERM → SIGKILL; backend kapanırken çalışan iş durdurulur.
- **Dokunulmayanlar:** başka hiçbir çalışma alanı (AETHER, Farmerbot, robot çalışma alanları), gerçek ROS ağı veya donanım.

### Studio (`studio/modules/robotics.js`)
- **9 sekme:** Genel bakış, Kinematik, Planlama, Kestirim, Kontrol ve takip, Senaryolar, Alıştırmalar, RL temelleri, ROS 2.
- **Grafikler:** eşit ölçekli SVG yörünge çizimleri, ızgara haritaları, zaman serileri.
- **Kayıt:** simülasyonlar isteğe bağlı olarak `run` kaydı olarak saklanır.

## 2. Mimari kararlar
- **Ayrı işçi:** simülasyon motorları saf Python/numpy'dir ve yalıtılmış hesap işçisinde çalışır (çekirdekte `ALLOWED["sim"]`).
  - Parametreler router'da Pydantic aralıklarıyla doğrulanır, `sim.py` içinde yeniden sınırlanır. En fazla adım, ızgara boyutu ve deneme sayısı bellidir.
  - Çıktıda NaN veya inf olmaz.
- **ROS 2 düğümleri arka uca bağımlı değil:** yol tanımlarının kendi kopyası `paths.py` içindedir ve test, backend ile aynı olduğunu doğrular.
- **Gazebo isteğe bağlı:** ROS düğümleri Gazebo olmadan çalışır. Gazebo yalnızca başsız (`-s`) bir duman testi olarak sunulur.
- **Alıştırma değerlendirmesi:** harness'ler bizim kodumuzdur ve audit hook kurulmadan önce yüklenir. Kullanıcı yalnızca bir fonksiyon sağlar.

## 3. Eklenen ve değişen dosyalar
- **Eklenen:**
  - `backend/modules/robotics/`: `kinematics.py`, `planning.py`, `estimation.py`, `control.py`, `scenarios.py`, `rl.py`, `sim.py`, `harness.py`, `exercises.py`, `ros_ws.py`, `spec.py`, `router.py`, `module.py`
  - `studio/modules/robotics.js`
  - `sim_ws/src/ult_sim_lab/**`: `package.xml`, `setup.py`, `setup.cfg`, düğümler, launch, 3 SDF dünyası
  - `tests/backend/eos/test_robotics.py`, `tests/backend/eos/test_robotics_api.py`
- **Değişen (en küçük düzenlemeler):**
  - `backend/modules/catalog.py`: ROBOTICS
  - `studio/index.html`: menü bağlantısı ve betik
  - `tests/backend/eos/migration_checksums.json`: `robotics`
  - `pytest.ini`: `ros` işareti

## 4. Veritabanı değişiklikleri
- **`robotics` v1:**
  - `rob_exercises`: kullanıcı veya model alıştırmaları
  - `rob_runs`: simülasyon, alıştırma ve ROS çalıştırmaları; `exercise_id` → `rob_exercises`, `ON DELETE SET NULL`
- **Geri alınabilir:** down SQL var; golden testte migration → rollback → migration doğrulandı.

## 5. Test sonuçları (2026-12-01, gerçek çalıştırma)
| Grup | Sonuç |
|---|---|
| `test_robotics.py` (motorlar, ROS yardımcıları) | 22/22 geçti |
| `test_robotics_api.py` (API, sandbox, alıştırmalar) | 13 geçti + 1 atlandı (ROS derleme/çalıştırma; yalnızca `ULT_ROS_TESTS=1`) |
| Aynı dosya, `ULT_ROS_TESTS=1` ile | 14/14 geçti: gerçek `colcon build` + 10 s ROS 2 çalıştırması |
| Studio duman testi (ayrı port 17899, başsız Chrome) | 10 sekme ve alt sayfa; 0 konsol hatası, 0 CSP ihlali, 0 HTTP ≥ 400; PID alıştırması tarayıcıdan "GEÇTİ (puan 100)"; 390 px'te yatay taşma yok |

**Doğrulanan özellikler:**
- **Kinematik:**
  - diferansiyel sürüşte daire yarıçapı analitikle aynı (hata < 1e-9)
  - Ackermann yarıçapı L/tan δ
  - IK → FK gidiş-dönüş, 300 hypothesis örneği (hata < 1e-9); erişim dışı hedef hata verir
- **Planlama:**
  - A* maliyeti = Dijkstra maliyeti ve A* daha az düğüm genişletir (60 rastgele harita)
  - RRT açık haritada ve odalarda yol bulur, her parça engelsizdir
  - keşif kapsaması > %95 ve azalmaz
- **Kestirim:**
  - KF RMSE < 0,5 × ölçüm RMSE
  - EKF RMSE < 0,2 m ve < 0,3 × ölü hesap (3 tohum); kovaryans simetrik ve pozitif tanımlı
  - ölçüm kaybında kovaryans büyür, ölçüm dönünce küçülür
  - füzyonda Kalman < pusula ve jiroskop; sapma kestirimi ±0,01
- **Kontrol:**
  - PID (Kp 3, Ki 4, Kd 0,8): aşma < %10, yerleşme < 2,5 s
  - yalnız P ile kalıcı hata analitik değer olan 0,5'e eşit
  - Pure Pursuit 5 yolda hedefe varır; ortalama yanal hata < 0,1 m
- **Senaryolar:**
  - odometri hatası yanal hatayı > 5 kat artırır
  - gürültü konum RMSE'sini > 2 kat artırır
  - eğim enerjiyi ve süreyi artırır
  - sensör kaybı RMSE'yi artırır
- **Sandbox ve alıştırmalar:**
  - 6 referans çözüm geçer, 6 başlangıç kodu geçmez
  - `socket`, `subprocess`, `os.system` ve `/etc` okuma engellenir (`compute_blocked`); sözdizimi hatası raporlanır
  - sonsuz döngü 3 s'de durdurulur; 4 GiB bellek denemesi `memory_limit` ile biter

## 6. Gerçek ölçümler (bu makine, yük ortalaması 1,2–2,7)
- **Simülasyon görevleri:** yalıtılmış işçide, ısınmış, varsayılan parametrelerle.

| Görev | Süre (ms) |
|---|---|
| kinematik | 0,6 |
| kol | 0,2 |
| plan (A* + Dijkstra + RRT, 30×20) | 11,4 |
| keşif | 36,9 |
| LiDAR | 2,2 |
| haritalama | 45,9 |
| KF | 7,0 |
| EKF | 52,7 |
| füzyon | 8,7 |
| PID | 2,1 |
| takip (3 deneme) | 647 |
| 9 senaryo × 2 deneme | 4 284 |
| RL (400 bölüm) | 25,4 |

- **Kontrol hesabı gecikmesi** (Pure Pursuit adımı, Python): ortalama ≈ 165–250 µs.
- **Kullanıcı kodu sandbox'ı:** başlatma dahil 0,09–0,6 s (Pure Pursuit alıştırması en uzun).
- **Senaryo özeti** (S eğrisi, 3 deneme):

| Senaryo | Konum RMSE (m) | Yanal hata ort. (m) | Not |
|---|---|---|---|
| düz | 0,028 | 0,004 | |
| sensör gürültüsü | 0,212 | 0,021 | |
| sensör kaybı | 0,032 | 0,016 | |
| hareketli engel | 0,029 | 0,062 | başarı 2/3, ortalama 0,33 çarpışma |
| odometri hatası | 2,49 | 3,38 | hedefe varılamadı |

  - Eğim: hedefe süre 26,8 s → 34,7 s, enerji 0,167 Wh → 0,35 Wh.
- **ROS 2 (gerçek):**
  - `colcon build` 2,2–2,7 s.
  - 20 s launch: 586 örnek; S eğrisinde yanal hata ortalama 0,022 m, en büyük 0,179 m; 15,6 m yol; odometri RMSE 0,030 m; 3 düğüm de temiz kapandı.
  - 10 s doğru (test): yanal hata ortalama 0,0013 m.
  - ROS_DOMAIN_ID = 42; çalışma sırasında kullanımda başka domain yoktu.
- **Gazebo Harmonic (8.15):** başsız, 2000 iterasyon; `flat` 4,4 s, `slope` 4,3 s, çıkış kodu 0.
  - Yalnızca sunucunun dünyayı yükleyip iterasyonları tamamladığı doğrulandı. Fizik sonucu ya da görsel kontrol **MANUAL_REQUIRED**.

## 7. Güvenlik
- **Erişim:** tüm yollar `/api/os/robotics/*` altında; token veya Studio oturumu gerekir (401 test edildi). POST yolları `compute` hız sınırındadır.
- **Sınırlar:** simülasyon girdileri aralık doğrulamalıdır (ör. 5000 genişlik → 422). Bilinmeyen görev 404 verir; görev adları izin listesindedir.
- **Kullanıcı kodu:**
  - Yalnızca açık kullanıcı eylemiyle çalışır: tek kullanımlık `python -I` süreci, CPU, bellek, dosya ve fd rlimit'leri, 20 s, geçici dizin.
  - Audit hook soket, alt süreç, exec, fork, ctypes, kill ve proje dışı dosya erişimini engeller.
  - **Sınır:** bu bir savunma katmanıdır, kesin bir sınır değildir. Ayrıcalıksız ağ ad alanı bu makinede kapalı.
  - numpy'nin `threading` gibi tembel içe aktarımları hook'tan önce yüklendiği için kullanıcı da `threading`'i içe aktarabilir. Süreç yine de rlimit'lerle sınırlıdır.
- **LLM taslakları:** `provenance=model`; kod çalıştırılmaz. Ders metni prompt'a veri olarak, `<`/`>` etkisizleştirilmiş şekilde girer.
- **ROS:**
  - Yalnızca proje içi `sim_ws`; boş domain ve yalnızca localhost keşfi.
  - Süreç grubu öldürülür; backend kapanınca iş durdurulur.
  - Gerçek robota, motor sürücüsüne veya ağdaki ROS düğümlerine bağlantı yok.

## 8. Bilinen sınırlamalar
- **Fizik yok:** simülasyonlar kinematiktir. Eğim, kayma ve engebe basit bozucularla modellenir. Enerji kaba bir tahmindir.
- **SLAM:** yalnızca bilinen konumlu haritalama var. Parçacık filtresi ve tam SLAM yok.
- **Hareketli engellerden kaçınma:** reaktif ve basittir; tohuma göre çarpışma olabilir (ölçülen başarı 2/3).
- **RRT:** optimum değildir.
- **ROS çalıştırmaları:** varsayılan süreler (≤ 60 s) uzun yolları bitirmeye yetmeyebilir. 20 s'de S eğrisinde hedefe varılmadı; bu bir hata değil, süre sınırıdır.
- **ROS uyarısı:** `ROS_LOCALHOST_ONLY` Jazzy'de "deprecated" uyarısı verir ama uygulanır. `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` de ayarlıdır.
- **Studio E2E:** Robotik sayfası tam E2E paketinde henüz yok. Yalnızca ayrı portta başsız duman testi yapıldı.

## 9. Kullanıcı müdahalesi gerektirenler (MANUAL_REQUIRED)
1. Backend'i yeniden başlatın. Robotik laboratuvarı → ROS 2 → **Derle** → **Simülasyonu çalıştır**. İsterseniz `ros2 topic echo` ile kendi terminalinizde aynı `ROS_DOMAIN_ID`'yi kullanarak inceleyin.
2. Gazebo dünyalarını GUI ile görsel olarak kontrol edin: `sim_ws/src/ult_sim_lab/worlds/*.sdf`.
3. Gerçek bir ders notundan **Dersten alıştırma taslağı** üretin. Gerçek qwen3 ile denenmedi; testlerde sahte model kullanıldı.
4. Alıştırmaları kendiniz çözün. Bağımsız ve AI destekli çözümler ayrı sayılır.

## 10. Geri dönüş
- **Yalnızca modül verisi:** `./stop.sh && ./os_db.sh rollback robotics 0 --yes`. Önce yedek alınır; diğer modüller etkilenmez.
- **ROS çalışma alanı çıktıları:** `rm -rf sim_ws/build sim_ws/install sim_ws/log sim_ws/runs`. Hepsi gitignore'da; kaynak `sim_ws/src` kalır.
- **Kodu kaldırma:**
  1. `backend/modules/catalog.py` içinden `ROBOTICS` satırlarını silin.
  2. `studio/index.html` içinden bağlantıyı ve betiği silin.
  3. `migration_checksums.json` içindeki `robotics` anahtarını kaldırın.
