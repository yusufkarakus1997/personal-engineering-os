# Phase 3 — Yerel Konuşma Tanıma (Whisper): Sürüm Raporu

**Yayın sürümü: 0.4.1.** Bu aşama yol haritasında 0.3.0 olarak geçiyordu. 0.4.0 daha önce yayımlandığı için Whisper 0.4.1 ile teslim edildi.
**Durum: IMPLEMENTED.** Gerçek `chrome.tabCapture` ile udemy.com üzerinde çalışma **MANUAL_REQUIRED** durumunda (aşağıda §7).

Bütün sayılar bu makinede ölçüldü: RTX 4060 Laptop 8 GB, qwen3:8b GPU'da yüklü, 8C/16T CPU. Ölçüm zamanı 2026-11-30. Ham çıktılar `benchmarks/results/` altında.

## 1. Kurulum (kullanıcı onayıyla, yalnızca `.venv`)
| Bileşen | Sürüm / boyut | Not |
|---|---|---|
| faster-whisper | 1.2.1 | `requirements-asr.txt` |
| CTranslate2 | 4.9.0 | GPU için **cuDNN gerekmedi**. CUDA runtime statik bağlı; sistemdeki `libcublas.so.12` kullanılıyor. `nvidia-cudnn-cu12` kurulmadı. |
| PyAV | 16.0.1 | 19.x `metadata_errors` hatası verdiği için sabitlendi |
| onnxruntime | (faster-whisper bağımlılığı) | silero VAD |
| Modeller | base.en + small.en, `models/whisper` toplam ≈600 MB | Yalnızca proje klasörüne; `.gitignore`'da |

Sistem paketi, sürücü, CUDA veya Ollama ayarı değiştirilmedi. espeak kurulmadı.

## 2. Test sesi (açık lisanslı, depoya girmez)
- `tools/fetch_test_audio.py`, `tests/audio/manifest.json` dosyasındaki 9 MIT OpenCourseWare kesitini indirir. Lisans: **CC BY-NC-SA 4.0**; atıf her kayıtta tutulur.
  - Videonun yalnızca kesit bayt aralığı okunur (ffmpeg).
  - Altyazı dosyasının SHA-256'sı manifestte doğrulanır.
  - Kesit tam altyazı satırlarına hizalanır.
  - Çıktı: 16 kHz WAV + referans transkript (`tests/audio/fixtures/`, gitignore).
- Referans: yayıncının **insan yapımı** altyazıları. Not: dolgu kelimeleri hafifçe temizlenmiştir; WER bu yüzden biraz yüksek çıkabilir.

| Kesit | Konu | Konuşmacı | Süre |
|---|---|---|---|
| robotics_underactuated | robotik (eksik tahrik, dinamik) | Tedrake, ABD | 147,6 s |
| python_oop | Python (`self`, `__init__`) | Ana Bell, ABD | 112,2 s |
| control_feedback | kontrol (geri besleme, kazanç, kutup) | Freeman, ABD | 149,6 s |
| electronics_lumped | elektronik (Ohm, toplu eleman) | Agarwal, **Hint İngilizcesi** | 150,0 s |
| math_linear_algebra | lineer cebir | Strang, ABD | 118,6 s |
| math_differential_equations | diferansiyel denklemler | Strang, ABD | 125,8 s |
| localization_particle_filter | SLAM'e en yakın: parçacık filtresi lokalizasyonu | öğrenci sunucular | 134,2 s |
| ai_neural_nets | yapay zekâ (nöron modeli) | Winston, ABD | 130,4 s |
| ml_intro | makine öğrenmesi | Grimson, **Kanada** | 127,9 s |

**Boşluklar:** ROS 2, C++ ve kinematik (ileri/ters) için zaman damgalı insan transkriptli açık lisanslı kaynak bulunamadı.
- FOSDEM ROS 2 altyazıları makine üretimi; onlarla Whisper'ı ölçmek döngüsel olur.
- Stanford CS106B/CS223A transkriptlerinde zaman damgası yok.
- SLAM için doğrudan kaynak yok; en yakını parçacık filtresi kesiti.

## 3. A/B/C karşılaştırması (`benchmarks/asr_benchmark.py`, 2026-11-30 22:28, load avg 1,9)
- **Offline:** her kesitin tamamı, RTF ve WER.
- **Canlı akış:** her kesitin ilk 75 sn'si **gerçek zamanlı**, eklentideki gibi 2 sn'lik parçalar. Türkçe çeviri (qwen3:8b, canlı öncelik) eşzamanlı.
- **Gecikme:** konuşma bölütünün **bitişinden** altyazının görünmesine kadar geçen süre.

| | A: base.en CPU int8 | B: small.en CPU int8 | C: base.en GPU int8_float16 |
|---|---|---|---|
| RTF (hedef <1, tercihen <0,5) | **0,026** | 0,071 | **0,009** |
| WER offline | 0,077 | **0,061** | 0,065 |
| WER canlı akış | 0,133 | 0,139 | **0,122** |
| Teknik terim yakalama | 66/67 (%99) | 66/67 (%99) | **67/67 (%100)** |
| İlk altyazı (p50, akış başından) | 4,5 s | 5,3 s | **4,1 s** |
| İngilizce altyazı gecikmesi p50/p95/p99 | 1,93 / 2,96 / 5,24 s | 2,87 / 5,14 / 7,92 s | **1,57 / 2,51 / 2,68 s** |
| **Türkçe uçtan uca gecikme p50/p95/p99** | 2,69 / **3,96** / 6,83 s | 3,54 / **6,93** / 8,18 s | 1,74 / **3,03** / 3,52 s |
| Süreç RSS (ort / maks) | 493 / 635 MiB | 1007 / 1383 MiB | 1293 / 1299 MiB |
| VRAM (sistem, maks) | 5992 MiB | 6255 MiB | 6466 MiB (qwen3'e ek **≈+470 MiB**) |
| GPU sıcaklığı maks | 61 °C | 60 °C | 66 °C |
| OOM / zaman aşımı / CPU'ya dönüş | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| Sistem CPU % (ort / p95) | 12,5 / 35 | 15,8 / 35 | 60 / 97 ⚠ |

- **CPU (⚠):** Ölçüm sistem genelidir. C ölçülürken makinede başka bir iş yükü başladı; hemen sonra load average 14–18 ölçüldü. Bu yüzden C satırındaki CPU Whisper'a atfedilemez. Süreç düzeyindeki CPU, uzun çalışmada ayrıca ölçüldü (§4).
- **Canlı akış WER'i offline'dan yüksek:** Akışta konuşma 8 sn'lik bölütlere kesiliyor. Bölüt sınırında kelime kaybı ve tekrar temizliği hatası oluşuyor; Whisper'ın 30 sn bağlamı da kullanılamıyor.
- **Hedefe göre:**
  - RTF her üç yapılandırmada da hedefin çok altında.
  - Türkçe p95 3 sn hedefini **hiçbiri tam karşılamıyor**; C 3,03 sn ile sınırda.
  - 5 sn kabul üst sınırını A (3,96 sn) ve C karşılıyor. **B karşılamıyor** (6,93 sn).

## 4. Uzun süreli çalışma (`benchmarks/asr_long.py`)
**Ölçüm koşulları:**
- 9 kesit arka arkaya çalındı: 20,1 dk ses, **gerçek zamanlı**, 2 sn'lik parçalar.
- Türkçe çeviri eşzamanlı.
- Load average başlangıçta **13,6**: başka bir proje CPU'yu yoğun kullanıyordu. Gerçekçi bir paylaşımlı makine durumu.

**İki gecikme ölçüsü:**
- **Bölüt sonundan:** konuşmacı cümleyi (ya da 8 sn'lik dilimi) bitirdikten sonra ne kadar beklenir.
- **Bölüt başından:** dilimin ilk kelimesi söylendikten sonra ne kadar beklenir. İzleyicinin gerçekte hissettiği gecikme budur.

**C (base.en GPU), varsayılan bölütleme (≤8 sn, 500 ms sessizlik), 20 dk:**

| gecikme p50 / p95 / p99 | bölüt sonundan | bölüt başından |
|---|---|---|
| İngilizce altyazı | 1,69 / 2,53 / 2,62 s | 5,36 / 9,86 / 10,02 s |
| Türkçe altyazı (uçtan uca) | 2,49 / **3,63** / 3,98 s | 6,13 / **11,21** / 11,69 s |

- **Doğruluk:** RTF 0,027 (CPU yükü altında). Akış WER **0,091**, terim 68/70. OOM 0, zaman aşımı 0, CPU'ya dönüş 0.
- **Kayma:** yok. Türkçe p95 (bölüt sonundan) 5'er dakikalık dilimlerde 3,72 → 3,68 → 3,42 → 3,40 sn.
- **Bellek:** süreç RSS ilk dakikalarda 450 → 906 MiB (model + CUDA bağlamı), sonra **sabit** (ortalama 902, p95 910).
- **CPU:** süreç ortalaması 0,23 çekirdek, p95 1,2 çekirdek. Sistem CPU ortalaması %32 (başka proje dahil).
- **VRAM ve sıcaklık:** VRAM maksimum 6467 MiB (qwen3 dahil), GPU 69 °C.

**Hedeflere göre:**
- Bölüt sonundan ölçülen p95 (3,63 sn), 3 sn hedefini **karşılamıyor**; 5 sn kabul sınırı içinde.
- Bölüt başından ölçülen p95 (11,2 sn), her iki hedefin de **çok üstünde**. Kesintisiz konuşmada 8 sn'lik dilim bitmeden hiçbir şey gösterilemiyor.

**Kısa bölüt denemesi** (aynı 20,1 dk ses, C, ≤4 sn bölüt, 300 ms sessizlik, load avg 15,3):

| | ≤8 sn / 500 ms (varsayılan, "Dengeli") | ≤4 sn / 300 ms ("Düşük gecikme") |
|---|---|---|
| Akış WER | **0,091** | 0,131 |
| Terim | 68/70 | 67/67 (dosya başına sayım) |
| Türkçe p95, bölüt sonundan | 3,63 s | **3,10 s** |
| Türkçe p95, bölüt başından | 11,21 s | **6,78 s** |
| Türkçe p50, bölüt başından | 6,13 s | **4,73 s** |
| Kayma (5 dk dilimleri, p95 sondan) | 3,72 → 3,40 s | 3,20 → 2,94 s |
| Süreç RSS sonu | 906 MiB | 903 MiB |
| OOM / zaman aşımı | 0 / 0 | 0 / 0 |

- İlk 10 dakikalık bir deneme hatalı referansla ölçüldü (ses kısaltılmış, referans tam) ve atıldı. Dosyalar `_INVALID_WER` ekiyle duruyor.
- Kısa bölütte gecikme belirgin düştü, ancak WER 4 puan arttı. Cümleler bölündüğü için çeviri yarım cümlelerden yapılıyor.

## 5. Seçim
Sıra: teknik doğruluk, sonra gecikme, sonra kaynak. Hedefler: RTF < 1 (tercihen < 0,5); Türkçe p95 ≤ 3 sn (kabul ≤ 5 sn).

1. **Model base.en; cihaz "Otomatik":**
   - GPU (C) yalnızca boş VRAM − 300 MiB ≥ 1 GiB ve sıcaklık < 85 °C ise; aksi hâlde CPU int8 (A). Varsayılan değişmedi.
   - C, A'ya göre her ölçütte daha iyi:
     - WER 0,122 / 0,133;
     - terim %100 / %99;
     - Türkçe p95 3,03 / 3,96 sn.
   - Bedeli ≈470 MiB VRAM. 8 GB kartta qwen3 ile birlikte 1,7 GB boş kalıyor.
   - CUDA OOM olursa A'ya kendiliğinden dönülür. Bu yol birim testli; gerçek OOM ölçümlerde **hiç** oluşmadı.
2. **small.en (B) önerilmez:**
   - Türkçe p95 6,93 sn, 5 sn kabul sınırının üstünde.
   - Canlı akışta WER kazancı yok (0,139).
   - Popup'ta seçilebilir olarak kaldı.
3. **Bölütleme:**
   - Varsayılan "Dengeli" (≤8 sn), çünkü doğruluk önceliği.
   - Popup → Ses tanıma → **Gecikme: Düşük** ile ≤4 sn seçilebilir (oturum başına, `AsrStart.latency`).
4. **Hedef durumu (dürüst):**

| Hedef | Dengeli | Düşük |
|---|---|---|
| RTF < 0,5 | ✓ (0,009–0,057) | ✓ |
| Türkçe p95 ≤ 3 sn, bölüt sonundan | ✗ 3,63 | ✗ 3,10 (sınırda) |
| Türkçe p95 ≤ 5 sn, bölüt sonundan | ✓ | ✓ |
| Türkçe p95 ≤ 5 sn, ilk kelimeden | ✗ 11,2 | ✗ 6,8 |

   - Konuşmanın ilk kelimesinden ölçülen hedefe bu mimari ulaşamıyor: bölüt bitmeden yazıya dökülemez.
   - Daha düşük gecikme için ara (kısmi) sonuç gösterimi gerekir. Bu, Whisper işini yaklaşık ikiye katlar ve yarım cümle çevirisi demektir. Gelecek iş olarak not edildi; bu sürümde uygulanmadı.

## 6. Ürün davranışı
- **Başlatma yalnızca kullanıcıdan:**
  - Popup → **Ses tanımayı başlat**.
  - `tabCapture` ve `offscreen` isteğe bağlı izinlerdir; kullanıcının tıklaması içinde istenir.
  - Mikrofon kullanılmaz.
  - Video sesi kesilmez: ses `AudioContext` üzerinden hoparlöre de gider.
- **Görünür gösterge:** Video üstünde kırmızı "● Whisper base.en · cpu · <durum>", simgede REC.
- **Kaynak durum makinesi** (`extension/lib/source-state.js`, ayrıntı: `docs/releases/V0_4_1_RELEASE_REPORT.md` §2): gerçek altyazı her zaman önce gelir.
  - Sessizlik altyazı kaybı sayılmaz.
  - Whisper ancak 6 sn konuşma altyazısız kalırsa devralır; histerezis var.
- **Backend (`backend/asr.py`):**
  - VAD: silero; yoksa enerji tabanlı.
  - Bölütleme: en fazla 8 sn, cümle sonu için 0,5 sn sessizlik.
  - Video zamanı; seek, duraklatma ve oynatma hızına göre eşlenir.
  - Bölüt sınırı tekrarı temizlenir.
  - CUDA OOM olursa CPU'ya dönülür.
  - GPU kabulü: boş VRAM − ihtiyaç ≥ 1 GiB ve sıcaklık < 85 °C.
  - Teknik kelime ipucu: `ULT_ASR_PROMPT`.
- **Gecikme uyarısı:** **Canlı ses tanıma, normal altyazı çevirisinden belirgin şekilde daha yüksek gecikmeye sahiptir.** Konuşma bölütü bitmeden (sessizlik ya da 8 sn sınırı) yazıya dökülemez. Normal altyazı çevirisinde p50 ≈0,5–0,8 sn; Whisper'da ilk kelimeden itibaren birkaç saniye (§3, §4).
- **Dil:** `.en` modelleri yalnızca İngilizce tanır; dil tespiti yapılmaz.

## 7. Testler ve doğrulama
| Test | Sonuç | Tür |
|---|---|---|
| `tests/backend/test_asr.py` (12) | geçti | bölütleme, zaman eşleme, seek, hız, GPU kabulü, API, sınırlar, model yeniden yükleme regresyonu |
| `tests/js/lib.test.js` WhisperAdapter | geçti | birim |
| `tests/js/source-state.test.js` (11) | geçti | durum makinesi birim |
| E2E `whisper_consent_and_optional_permissions` | PASS | Altyazısız derste 6 sn: oturum yok, offscreen yok, REC yok, `tabCapture` verilmemiş. Gönderilen manifestte izinler isteğe bağlı. |
| E2E `whisper_transcribes_captionless_lecture` | PASS | Gerçek faster-whisper base.en CPU: 40 sn'de 8 altyazı çevrildi, ilk altyazı 8,1 sn. Referansla 31 kelime eşleşti. Durdurunca gösterge/oturum/offscreen temizlendi. |
| E2E `whisper_idle_while_real_captions_exist` | PASS | `NATIVE_ACTIVE`, backend'e 0 parça gitti |
| E2E `whisper_takes_over_when_captions_vanish_and_hands_back` | PASS | devralma 6,0 sn, geri bırakma 4,0 sn, 2 kaynak geçişi |

E2E'ler **yerel mock oynatıcıda** çalıştı. Test kopyasında `chrome.tabCapture` yerine `<audio>` kullanıldı ve `offscreen` izni kurulumda verildi (headless Chrome izin penceresine tıklayamaz).

**MANUAL_REQUIRED** (gerçek udemy.com):
1. Popup → Ses tanıma → Başlat → Chrome izin penceresi → İzin ver.
2. Altyazısı kapalı bir derste: kırmızı gösterge ve REC görünür, Türkçe altyazı birkaç saniye gecikmeyle gelir, video sesi kesilmez.
3. Altyazı açık bir derste popup "normal altyazı var, Whisper beklemede" der.
4. DRM korumalı içerikte ses sessiz gelirse popup "ses alınamıyor" der. Koruma aşılmaz.
