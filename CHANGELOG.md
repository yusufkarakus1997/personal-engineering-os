# Değişiklik günlüğü

Biçim: [Keep a Changelog](https://keepachangelog.com/tr-TR/1.1.0/). Sürüm raporları: `docs/releases/`.

## [2.0.1-rc1] — 2026-12-01 — Hardening (kararlılık, güvenlik, kullanılabilirlik)
Yeni büyük özellik yok. Rapor: `docs/releases/V2_0_1_RELEASE_REPORT.md`. Final değil: gerçek ortam doğrulamaları MANUAL_REQUIRED.
### Değişti
- **Asistan ve mentor canlı altyazı sırasında da cevap veriyor** (`backend/core/llm.py`):
  - OS model çağrıları akışlı. Canlı altyazı çağrıyı keser ama üretilen metin korunur; çağrı kaldığı yerden sürer (prefill, JSON nesnesi kapanınca durur).
  - İlerleme yapamayan iş kısa korumalı dilim alır (yaşlandırma, ≤ 24 token).
  - İş ilerlemesi ve iptal: `GET /api/os/llm/jobs`, `POST /api/os/llm/jobs/{id}/cancel`.
  - Gerçek qwen3 ölçümü, 2 sn altyazı aralığı, aynı makine yükü:
    - asistan, mentor ve açıklama işlerinin tamamı bitti (V2.0.0-RC1: altyazı sürerken 0)
    - canlı p95 1205 ms (RC1: 1171 ms)
- **Kod çalıştırma çekirdek düzeyinde yalıtıldı** (sudo gerekmez):
  - seccomp-bpf + Landlock ABI 4: soket, exec ve fork yok; yalnızca geçici dizine yazılır.
  - Yalıtım doğrulanmazsa kod çalışmaz (503 `isolation_unavailable`).
  - "AI destekli" kod açık onay ister.
  - Belge: `docs/SANDBOX_ISOLATION.md`.
- **OS çağrısı süresi:** sonsuz bekleme yok; 300 sn sonra 503 `model_busy` (önceden 90 sn bekleyip vazgeçiyordu).
### Eklendi
- **İçe aktarma şablonları:** `templates/import/` (ÖRNEK verilerle).
  - üniversite dersleri, transkript, donanım envanteri
  - proje gereksinimleri, risk kaydı, BOM
  - yetkinlikler, araştırma kayıtları
- **Genel CSV içe aktarma** `POST /api/os/{modül}/import-csv`: şemadan tür dönüşümü, önce tüm satırlar doğrulanır, yedek, tek işlem.
- **Demo verisi gerçek veriyle karışmaz:** `tools/load_demo_data.py` yalnızca adında "demo" geçen ayrı veritabanına yazar; Studio'da DEMO rozeti.
- **Studio:**
  - üst çubukta genel arama
  - uzun model işleri için ilerleme paneli ve İptal düğmesi
  - alan düzeyinde hata mesajları (`aria-invalid`)
  - kaydedilmemiş form uyarısı
  - anlaşılır HTTP hata metinleri
  - "İçeriğe geç" bağlantısı
  - tüm form denetimlerine erişilebilir ad
  - mobil düzen düzeltmeleri
- **Benchmark'lar:**
  - `benchmarks/llm_starvation_benchmark.py`: canlı altyazı ile asistan; gate ve model çağrısı zaman çizelgesi
  - `benchmarks/notes_latency_benchmark.py`: E2E dersiyle not süresi, farklı yükler
- **E2E:**
  - `studio_usability`: 22 bölüm, 390 px, adsız denetim, taşma, form doğrulama, veri kaybı uyarısı, arama
  - `auto_notes_on_lesson_leave`
### Düzeltildi
- **Kararsız E2E `notes_generation_and_jump_to_time`** (21–61 sn).
  - **Kök neden:** önceki senaryoların ders 1001'den çıkarken başlattığı otomatik not işi arka planda dakikalarca önalınıyordu; düğme bu yarım işe katılıyordu.
  - **Düzeltme:** testte autoNotes varsayılan kapalı; test ölçtüğü işin kendi başlattığı taze iş olduğunu ve başka iş olmadığını doğruluyor.
  - **Zaman aşımı değiştirilmedi** (60 sn).
### Bilinen
- **Ollama 0.32.9 istek başı ~0,3 sn sabit gider** (model yüklüyken bile `load_duration`). Her canlı altyazı bu kadar gecikir; zaman zaman 1,7–15 sn takılma da görüldü. Ollama sürümü ya da ayarı değişikliği kullanıcı kararıdır.

## [2.0.0-rc1] — 2026-12-01 — Unified Personal Engineering OS (sürüm adayı)
Final değil: gerçek ortam doğrulamaları MANUAL_REQUIRED. Raporlar: `docs/releases/V2_0_0_RELEASE_REPORT.md`, `ENGINEERING_OS_V2_FINAL_REPORT.md`.
### Eklendi
- **Bugün:** gerekçeli günlük öneriler (düzenlenebilir öncelik ağırlıkları, süre bütçesi), bildirimler.
- **Günlük görevler:** 5 durum, günlük/haftalık/aylık raporlar; kullanıcı işi ve AI işi ayrı.
- **AI asistan:**
  - 8 bağlam; bağlam yalıtımı
  - erişilen verilerin ve araç çağrılarının listesi
  - izinli, şema doğrulamalı deterministik araçlar (kabuk, dosya, ağ ve robot aracı yok)
- **Studio, 22 bölüm:** birleşik arama, sistem kaynakları, iş kuyruğu, güvenlik ve denetim, bildirimler, yedekleme (tam yedek ve OS DB yedeği).
- **Belgeler ve ölçüm:** `docs/SECURITY_AUDIT_V2.md` (19 alan); `benchmarks/os_priority_benchmark.py` (gerçek qwen3 ile altyazı önceliği ölçümü).
### Değişti
- **OS model çağrıları önalımlı:** canlı altyazı onları keser; çağrılar yeniden dener, en fazla 90 sn bekler ve sonra 503 döner.
- **Yedekleme:** `backup.sh`, `data/os_backups` ve `sim_ws` derleme çıktılarını yedeğe almaz.
### Düzeltildi
- Genel liste filtresinde 500 hatası (SEC-V2-1).
- Hız sınırı dışında kalan model yolları (SEC-V2-3).
- Yarıda kesilen yanıtın Studio'da eski sayfanın hatasını çizmesi.
- Kariyer anahtar kelime eşleşmesi: "C++17" eşleşmiyordu; "can" kelimesi CAN bus sanılıyordu.

## [1.9.0] — 2026-12-01 — Career and Engineering Portfolio
Rapor: `docs/releases/V1_9_0_RELEASE_REPORT.md`.
### Eklendi
- **Yetkinlik kanıtı:** 14 yetkinlik için şeffaf kanıt puanı; AI destekli çalışma ve öz değerlendirme ayrı.
- **Portföy:** kullanıcı katkısı zorunlu, AI katkısı ayrı.
- **CV:** ATS uyumlu Markdown ve PDF; yalnızca kullanıcı girişleri.
- **İş ilanı:** karşılaştırma (modelin uydurduğu gereksinimler atılır) ve öğrenme planı.

## [1.8.0] — 2026-12-01 — Engineering Entrepreneurship Lab
Rapor: `docs/releases/V1_8_0_RELEASE_REPORT.md`.
### Eklendi
- **Problem ve kanıt:** problem, kaynak ve veri noktası kayıtları (doğrulanmış / varsayım / model ayrımı).
- **Ürün geliştirme:** ürün, BOM ve risk.
- **Decimal finans motoru:**
  - birim ekonomisi, başa baş noktası, nakit akışı
  - ROI, geri ödeme, NPV, IRR, TCO
  - duyarlılık (tornado), iyi / temel / kötü senaryolar
- **Para birimi:** karıştırma hatası.
- **Model:** yalnızca soru önerir.

## [1.7.0] — 2026-12-01 — Hardware and Project Management
Rapor: `docs/releases/V1_7_0_RELEASE_REPORT.md`.
### Eklendi
- **Donanım envanteri:** CSV içe ve dışa aktarma, aranabilir veri sayfaları.
- **Robot hesaplayıcıları:** tork ve eğim, kayma, devrilme, bant genişliği, depolama, CPU, uyumluluk. Tasarım riski doğrulamadan ayrı raporlanır.
- **Proje merkezi:**
  - kayıtlar: gereksinim, mimari, BOM, kilometre taşı, test, risk, FMEA, ADR, teknik borç, ilerleme, sürüm
  - izlenebilirlik paneli
### Düzeltildi
- **Studio:** hızlı sayfa geçişinde önceki sayfanın geç yanıtı yeni sayfanın üzerine çizebiliyordu (V1'den). Artık sayfa değişince bekleyen istekler iptal ediliyor.

## [1.6.0] — 2026-12-01 — Engineering Mentor
Rapor: `docs/releases/V1_6_0_RELEASE_REPORT.md`.
### Eklendi
- **Dört mod:** asistan, mentor, sınav, görev.
- **Deterministik cevap anahtarları:** görevler ve matematik sınavı.
- **Rubrik:** 12 rubrik; toplamı model değil formül hesaplar.
- **Mülakat:** 6 rol.
- **Kod analizi:** salt okunur, kapsamı sınırlı; gizli değerler gösterilmez.
- **Başarı ayrımı:** bağımsız ve AI destekli başarı ayrımı.

## [1.5.0] — 2026-12-01 — Academic Research Studio
Rapor: `docs/releases/V1_5_0_RELEASE_REPORT.md`.
### Eklendi
- **Makale içe aktarma:** sayfa referanslı PDF; metadata, bölümler, kaynakça, formül/tablo/şekil; tekrar kontrolü.
- **Soru-cevap ve özet:** kaynaklı soru-cevap (sayfa bulunamazsa model çağrılmaz); sayfa referanslı bölüm özeti (model).
- **Araştırma yönetimi:** projeler, notlar, karşılaştırma tablosu, arama günlüğü; boşluk iddiası kanıt kuralları.
- **Dışa aktarma:** BibTeX ve Markdown kaynakça; TÜBİTAK tarzı başvuru ve teknik rapor taslakları ("resmî form değildir" notuyla).
- **Metadata adaptörleri** (Crossref, arXiv, OpenAlex): varsayılan kapalı; önizleme ve onay; sağlayıcı oran sınırlarının altında; e-posta ve kişisel veri gönderilmez.

## [1.4.0] — 2026-12-01 — Personal Knowledge Graph
Rapor: `docs/releases/V1_4_0_RELEASE_REPORT.md`.
### Eklendi
- **Kavramlar ve ilişkiler:** kanıtlı kavramlar; 9 ilişki türü; köken (`source`/`model`/`imported`/`user`) ve onay durumu (`proposed`/`confirmed`/`rejected`) ayrı tutulur.
- **Çıkarım:** V1 notlarının yalnızca doğrulanmış maddelerinden kavram çıkarımı.
- **Analiz:** ön koşul döngüsü tespiti, kişisel öğrenme yolu.
- **Model ve başlangıç paketi:** model ilişki önerileri (onay bekler), başlangıç paketi.
- **Studio:** SVG grafik görünümü.

## [1.3.0] — 2026-12-01 — Robotics and Simulation Lab
Rapor: `docs/releases/V1_3_0_RELEASE_REPORT.md`.
### Eklendi
- **Simülasyon motoru (numpy, tohumlu):**
  - kinematik (diferansiyel sürüş, Ackermann, 2 eklemli kol FK/IK), odometri
  - KF/EKF, füzyon, LiDAR, haritalama
  - A*, Dijkstra, RRT, Pure Pursuit, PID, keşif, Q-learning
- **Senaryolar ve metrikler:** 9 senaryo; RMSE, yanal hata, çarpışma ve diğer metrikler.
- **Alıştırmalar:** 6 alıştırma; kullanıcının kodu tek kullanımlık, kısıtlı sandbox'ta çalışır.
- **İzole ROS 2 çalışma alanı** (`sim_ws/`):
  - ayrı `ROS_DOMAIN_ID`, keşif yalnızca localhost
  - kullanıcı başlatınca derleme, çalıştırma ve Gazebo duman testi

## [1.2.0] — 2026-12-01 — Mathematics and Engineering Lab
Rapor: `docs/releases/V1_2_0_RELEASE_REPORT.md`.
### Eklendi
- **Güvenli ifade ayrıştırıcı:** eval, sympify ve parse_expr yok.
- **Hesaplar** (SymPy/SciPy, yalıtılmış işçide, 6 aşamalı doğrulama):
  - türev, integral, limit, seri, denklem
  - ODE türleri ve başlangıç değer problemleri
  - lineer cebir, Laplace, Fourier, istatistik, sayısal yöntemler, optimizasyon
- **Kontrol sistemleri:** TF, Bode, Nyquist, PID, durum uzayı, Kalman, EKF.
- **Mühendislik hesapları:** birim ve boyut kontrollü.
- **Çözüm kontrolü:** kullanıcı çözümünün adım adım kontrolü; deneme modu kaydı.
- **Ölçüm:** 62 problemlik elle referanslı set: 62/62 eşleşme ve doğrulama.

## [1.1.0] — 2026-12-01 — University Intelligence + Engineering OS çekirdeği
Otomatik testli; gerçek dönem verisiyle kullanım MANUAL_REQUIRED (`docs/releases/V1_1_0_RELEASE_REPORT.md`).
### Eklendi
- **Engineering OS çekirdeği** (`backend/core/`):
  - ayrı OS veritabanı; modül başına sürümlü migration (up/down, checksum), rollback, migration öncesi yedek
  - varlık motoru (CRUD, export/import, kaynak etiketi)
  - audit log, hata raporları, olay yolu, bildirimler, birleşik arama
  - yalıtılmış hesap işçisi (rlimit, zaman aşımı), birim/boyut kütüphanesi, LLM yardımcısı
- **Üniversite modülü:**
  - akademik kayıt; kullanıcı tanımlı not sistemi ve yönetmelik kuralları (kaynaklı)
  - deterministik not/GNO/gerekli final/what-if
  - ön koşul grafiği, eksik analizi, dönem planı ve senaryolar (yaz okulu, yük, muafiyet)
  - PDF transkript taslağı (onaylı içe aktarma)
- **Sınav merkezi:** takvim, hazırlık, gerekçeli 14 günlük plan, FSRS ve quiz sinyalleri, çalışma geçmişi.
- **Studio:** modül API'si, şemadan CRUD formları, SVG grafik; Üniversite ve Sınav merkezi sayfaları.
- **Araçlar:** `os_db.sh`, `requirements-lab.txt` (SymPy 1.14.0, SciPy 1.18.1, hypothesis 6.170.15; yalnızca `.venv`).
### Değişmedi
- V1 kütüphanesi, çeviri, Whisper, notlar ve eklenti davranışı.

## [1.0.0-rc1] — 2026-12-01 — Local Learning Studio (sürüm adayı)
Final değil: gerçek platform doğrulamaları **MANUAL_REQUIRED** (bkz. `docs/releases/V1_0_0_RC1_RELEASE_REPORT.md`).
### Eklendi
- **Studio** (`/studio`): 18 bölüm, açık/koyu tema, mobil uyum, gerçek API'ler. Her sayfada yükleniyor/boş/hata durumları.
- **Studio girişi:** eklentiden tek kullanımlık kod → HttpOnly SameSite=Strict oturum çerezi; `X-ULT-Studio` başlığı + köken kontrolü.
- **Öğrenme:**
  - saat dilimine duyarlı günlük plan (`/api/study/plan`), tekrar geçmişi, yanlış cevap analizi
  - derslerden öğrenilmiş terim sözlüğü, ders kartları listesi
- **Sistem:** `/api/system`, `/api/security`, `/api/library/notes-jobs`, `/api/settings/public`.
- **Hız sınırlama** (`backend/studio.py::RateLimiter`).
- **Bilgi motoru:** retrieval ölçümü (`benchmarks/retrieval_eval.py`, P@5/R@5/MRR), tekrar belge kontrolü (migration 5).
- **Doğrulama:** Whisper ses/video senkron ölçümü (E2E), CUDA OOM → CPU testi, veritabanı `quick_check`.
- **Belgeler:** `docs/SECURITY_AUDIT.md`, `MORNING_REPORT.md`, `docs/OVERNIGHT_PROGRESS.md`.
### Düzeltildi
- **SEC-1 (HIGH):** `backup.sh --restore` arşiv üyelerini denetlemeden açıyordu. Artık önce denetleniyor ve `filter="data"` ile açılıyor.
- Türkçe karakter içermeyen Türkçe sorular İngilizce sanılıyor, sorgu çevrilmiyordu.
- Anahtar kelime çağrısında JSON 80 token'da kesiliyordu.
### Değişti
- Yedekler yeniden indirilebilir modelleri ve test seslerini içermiyor.
- Sürüm: `VERSION` 1.0.0-rc1; manifest `version` 1.0.0 + `version_name` 1.0.0-rc1.

## [0.7.0] — 2026-12-01 — Öğrenme zekâsı
### Eklendi
- FSRS-4.5 aralıklı tekrar (`backend/fsrs.py`): saf Python, yayımlanmış varsayılan ağırlıklar, formül ve özellik testleri.
- Kartlar yalnızca doğrulanmış not maddelerinden (`SOURCE_EXTRACTED` / `SOURCE_PARAPHRASED`); terim, kavram, nokta, formül. Ders başına tekrar yok.
- Quiz:
  - qwen3 JSON şemasıyla üretilir; çoktan seçmeli, açık uçlu ve kod okuma soruları.
  - Her soru transkriptte bulunan birebir alıntıya dayanmalı.
  - Çoktan seçmelide 4 farklı seçenek gerekir ve doğru seçenek çapa kontrolünden geçer.
  - Açık uçlu cevaplar öğrenci tarafından değerlendirilir; model öğrenciyi notlamaz.
- Öğrenme durumu = quiz başarısı + FSRS hatırlama + öz değerlendirme. İzleme süresi tek başına sayılmaz.
- Kütüphane migration 4 (cards, reviews, quizzes, quiz_answers, self_assessments).
- `/api/study/*` uç noktaları; notlar sayfasında **Çalış** bölümü.

## [0.6.0] — 2026-12-01 — Kişisel bilgi motoru
### Eklendi
- SQLite FTS5 / BM25 arama:
  - transkriptler (İngilizce + Türkçe çeviri) ve kullanıcı belgeleri (Markdown, metin, kod, PDF; PDF metni sistemdeki `pdftotext` ile çıkarılır)
  - migration 3; tetikleyicilerle senkron dizin; ders silinince dizinden de silinir
- Güvenli FTS sorgusu: her kelime tırnaklı, operatör ve sütun filtresi yok.
- Kaynaklı soru-cevap (`POST /api/knowledge/ask`):
  - Türkçe soru için önce İngilizce anahtar kelimeler alınır.
  - Bağlam yalnızca bulunan parçalardır ve her biri ders + zaman ile numaralanır.
  - Kaynak numaraları doğrulanır; geçerli kaynağı olmayan cevap ders içeriği olarak gösterilmez.
  - "Derslerinizden" ve "Modelin genel bilgisi" ayrı tutulur.
  - Hiçbir şey bulunamazsa ders cevabı üretilmez, model çağrılmaz.
- Belgeler güvenilmeyen veri olarak ele alınır (zarf içinde, `<` nötrlenir). Belge yükleme için ayrı gövde sınırı (4 MiB).
- Notlar sayfasında arama/soru çubuğu, belge ekleme, kaynaktan videoya dönüş.

## [0.5.0] — 2026-12-01 — Çoklu platform
### Eklendi
- `extension/lib/platforms.js`: Udemy, YouTube, Coursera, genel HTML5, yerel dosya.
- İsteğe bağlı host izinleri (site site, popup'tan, kullanıcı tıklamasıyla) ve `chrome.scripting` ile dinamik içerik betiği kaydı. Kurulum izinleri dar kaldı.
- Popup **Bu site** bölümü; **Yerel video aç** (`player.html`, .vtt/.srt, dosya yüklenmez).
- YouTube altyazı DOM stratejisi (`.ytp-caption-segment`; gerçek sitede doğrulanmadı).
- Platforma göre ders bağlantıları ve "videoda bu ana git".
### Düzeltildi
- Sayfadan ayrılırken son transkriptin kaybolması: `pagehide` mesajları worker'a ulaşmıyordu. Yeni satırlar artık ~3 sn içinde yükleniyor.

## [0.4.1] — 2026-11-30
Phase 3 (yol haritasında 0.3.0) bu sürümle teslim edildi; 0.4.0 önce yayımlandığı için sürüm numarası 0.4.1.
### Eklendi
- Yerel ses tanıma (faster-whisper, `base.en` / `small.en`), altyazısız videolar için:
  - yalnızca kullanıcı başlatır; `tabCapture`/`offscreen` isteğe bağlı izinler
  - mikrofon yok; ses diske yazılmaz, yalnızca yerel backend'e gider
  - görünür gösterge: video üstünde "● Whisper", simgede REC
  - kaynak önceliği: gerçek altyazı son 30 sn içinde görüldüyse Whisper sesi işlemez
  - CPU int8 varsayılan; GPU yalnızca VRAM/sıcaklık izin verirse, OOM'da CPU'ya dönüş
  - seek, duraklatma ve oynatma hızına göre video zamanına eşleme
- `/api/asr/*` uç noktaları (oturum, 2 sn PCM parçaları, durum), ayrı gövde sınırı (1 MiB).
- `./install.sh --asr` (yalnızca `.venv` + `models/whisper`).
- Açık lisanslı test sesi: `tools/fetch_test_audio.py` + `tests/audio/manifest.json` (9 MIT OCW kesiti, CC BY-NC-SA 4.0; depoya girmez).
- `benchmarks/asr_benchmark.py` (A/B/C yapılandırmaları: RTF, WER, terim doğruluğu, ilk altyazı, gecikme p50/p95/p99, kaynaklar, OOM/zaman aşımı).
- Not doğruluk etiketleri: `SOURCE_EXTRACTED`, `SOURCE_PARAPHRASED`, `AI_EXPLANATION`, `UNVERIFIED`.
  - her iddia için birebir İngilizce alıntı, transkriptte bulanık eşleşme
  - model ile anlam kontrolü (önalımlı arka plan)
  - kaynak satırı her maddenin altında
  - "Yapay zekâ açıklamaları" ve "Doğrulanamayan öğeler" ayrı bölümler
  - özet yalnızca doğrulanmış maddelerden
- `benchmarks/notes_accuracy.py`: etiket kontrolünün elle etiketlenmiş vakalarla ölçümü.
- Mock oynatıcıda altyazısız ders modu (`?captions=none`).
- Uyarlanabilir altyazı kaynağı durum makinesi (`extension/lib/source-state.js`):
  - durumlar: NATIVE_ACTIVE / SOURCE_UNCERTAIN / WHISPER_ACTIVE / PAUSED / SEEKING / SILENCE / RESOURCE_LIMITED / ERROR
  - altyazı kaybı ile konuşma arası ayrımı, histerezis
  - onay yoksa ses işlenmez
  - taslaktaki "son 30 sn" kuralının yerini aldı
- Not etiketleri için modelden bağımsız çapa kontrolü:
  - sayılar, tanımlayıcılar, paket ve özel adlar, karşıt kavramlar
  - `SOURCE_PARAPHRASED` için alıntı konumu + çapa + model kontrolü birlikte gerekir
- `tools/notes_eval.py` + `ult-notes-eval/1` biçimi: insan etiketli referans seti; precision, recall, F1, yanlış doğrulama oranı, zaman damgası doğruluğu.
- Not işi yönetimi:
  - checkpoint (migration 2)
  - geri çekilmeli yeniden deneme
  - duraklatmada üretim (`/api/activity`)
  - ders sonunda otomatik not (`/api/library/notes/auto`, ayar `autoNotes`)
  - iptal, ilerleme, tek iş/ders
  - yeniden başlatmada devam
- `benchmarks/asr_long.py`: sürekli Whisper akışı. Gecikme bölüt başı ve sonundan ölçülür; zamana göre kayma ve kaynaklar da ölçülür.
- `tests/e2e/stability.js`: ≥60 dk kararlılık testi. Bellek, VRAM, kuyruk, eski altyazı ve dersler arası karışma kontrol edilir.
### Değişti
- Not prompt sürümü `n2` (alıntı alanları, `explanations`). Eski notlar etiketsiz gösterilmeye devam eder.
### Düzeltildi
- Whisper motoru, oturumda seçilen modeli her bölümde varsayılana geri yüklüyordu; CPU'ya düşen bir `cuda` isteği her çağrıda yeniden yükleniyordu.
- Bulanık alıntı eşleşmesi tekrarlı kelimelerde ön filtreye takılıyordu.
- Model, kod ve adım metinlerine `[s=…]` satır işaretlerini kopyalıyordu; bu işaretler artık temizleniyor.
- Backend durdurulurken çalışan not işi `cancelled` oluyordu; artık `queued` kalıyor ve açılışta devam ediyor.

## [0.4.0] — 2026-11-30
### Eklendi
- Yerel ders kütüphanesi (`data/library.sqlite3`, şema sürümlü migration).
- Zaman damgalı EN/TR transkript kaydı ve izleme süresi ("Ders kaydı" ayarı).
- Kişisel zaman damgalı notlar (popup).
- Qwen3 ile otomatik ders notları:
  - özet, önemli noktalar, kavramlar, terimler, LaTeX formüller, algoritmalar, kod, hedefler, ön koşullar
  - kanıt doğrulaması (zaman damgası, terim, birebir kod)
- Notlar sayfası (`notes.html`): videoya dönüş, Markdown ve PDF dışa aktarma, silme.
- GPU önalımı: canlı altyazı, arka plan model çağrısını iptal ederek öne geçer.
### Düzeltildi
- Ders değişiminde önceki dersin son altyazısının yeni dersin transkriptine yazılması (seek koruması + 2 sn kayıt koruması).
### Notlar
- 0.3.0 (Whisper) onay beklediği için atlandı; bkz. `docs/releases/V0_3_0_RELEASE_REPORT.md`.

## [0.2.0] — 2026-11-30
### Eklendi
- Çeviri modları:
  - Backend: `profile` alanı; Hızlı ve Kalite ayrı cache anahtarlarına sahip, Dengeli eski anahtarla uyumlu.
  - Kalite modunda sonraki satırlar (`following`) bağlam olarak gönderiliyor.
- Adaptif ileri bakış (cue aralığı EMA'sı × mod ufku) ve oynatma hızına duyarlı ölçekleme.
- Zaman damgalı EN/TR transkript günlüğü: track kaynağında cue zamanları, DOM kaynağında medya zamanı.
- Backend dil tespiti: Türkçe satırlar modele gönderilmiyor; yanıtta `language`.
- `background` önceliği (canlı > ön çeviri > arka plan).
- Cache boyut politikası (`ULT_CACHE_MAX_ENTRIES`, varsayılan 200.000; LRU budama).
- Log rotasyonu (5 MB × 3); httpx istek satırları kaldırıldı.
- `benchmarks/compare_profiles.py` (iç içe ölçüm), `benchmarks/resources.py`.
### Düzeltildi
- Sonraki satır bağlamının yanlış uçtan kesilmesi (geliştirmede birim testle yakalandı).

## [Yayımlanmadı → 0.1.1 tamamlama]
### Eklendi
- Popup **Teşhis (bu sekme)** paneli (11 alan + DOM okuma sayacı) ve **Test çevirisi** düğmesi.
- Yerel altyazı güvencesi: Udemy altyazısı yalnızca overlay sayfaya bağlıyken gizlenir.
- Tek sürüm kaynağı (`VERSION`) + tutarlılık testi.
- Phase 0 denetimi:
  - `docs/ROADMAP.md`, `docs/PROJECT_STATE.md`
  - `backup.sh` (tutarlı SQLite kopyalı anlık görüntü + kuru çalıştırmalı geri yükleme)
  - `status.sh`, `doctor.sh`, `token.sh` (`tools/ops.py`)
- Sürüm raporları `docs/releases/` altına taşındı.

### Güvenlik
- `start.sh` artık API token'ını terminale yazdırmıyor. Yerine `./token.sh --copy` (panoya) ve parmak izi kullanılıyor.
- Token rotasyonu yalnızca açık onayla (`./token.sh --rotate --yes`).

## [0.1.1] — 2026-11-30
### Düzeltildi
- Udemy "Videonun altında göster" modunda altyazı algılanmıyordu:
  - Boş kapsayıcıda erken çıkış giderildi.
  - Gözlem kapsamı belge geneline genişletildi.
- Seek sonrası 2–3 kare boyunca eski altyazı/çeviri görünmesi giderildi (seek koruması).
### Eklendi
- `lib/caption-select.js` (kaynak seçimi), sezgisel kaynak, `tools/udemy_caption_probe.js`, 11 yeni E2E senaryosu.

## [0.1.0] — 2026-11-30
### Eklendi
- İlk sürüm:
  - FastAPI backend (Qwen3 8B, cache, sözlük, öncelikli kuyruk)
  - MV3 eklentisi (DOM/textTrack/transkript adapter'ları, overlay, popup)
  - Kurulum betikleri, testler, benchmark.
