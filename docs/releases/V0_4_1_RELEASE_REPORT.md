# V0.4.1 — Whisper, uyarlanabilir kaynak seçimi, doğrulanabilir notlar, iş yönetimi, kararlılık

Bu sürüm üç işi bir arada içerir:
- Phase 3 (Whisper) teslimi, ayrıntılar: [`V0_3_0_RELEASE_REPORT.md`](V0_3_0_RELEASE_REPORT.md);
- not doğruluğu ve arka plan iş yönetimi;
- uzun süreli kararlılık testi.

Bütün sayılar bu makinede ölçüldü (2026-11-30). Mock testleri gerçek Udemy testi olarak sayılmadı.

## 1. Whisper yapılandırma seçimi
Ayrıntılı tablo: `V0_3_0_RELEASE_REPORT.md` §3–5. Özet:
- B (small.en CPU) eleniyor. Türkçe p95 6,9 sn ile 5 sn kabul sınırının üstünde. WER kazancı offline'da küçük, canlı akışta yok (0,139 > A 0,133).
- C (base.en GPU) en düşük gecikme ve en iyi WER/terim sonucunu verdi. Bedeli ≈470 MiB ek VRAM; 8 GB kartta qwen3 ile birlikte sığıyor.
- A (base.en CPU) VRAM gerektirmeyen yedek; Türkçe p95 3,96 sn ile kabul sınırı içinde.
- Seçim ve uzun çalışma sonucu: `V0_3_0_RELEASE_REPORT.md` §5.

## 2. Uyarlanabilir altyazı kaynağı durum makinesi
**Önceki kural (0.4.1 taslağı):** "son 30 sn'de gerçek altyazı görüldüyse Whisper çalışmaz".
- Sorun 1: altyazı kaybolsa bile 30 sn boyunca hiçbir şey göstermez.
- Sorun 2: konuşmada uzun bir ara ile altyazı kaybını ayırt edemez.
- Bu kural kaldırıldı.

**Yeni:** `extension/lib/source-state.js`. Saf mantık, Node'da test edilir, service worker'da her 2 sn'lik ses parçasında çalışır.

| Durum | Anlamı | Ses işlenir mi | Whisper altyazısı gösterilir mi |
|---|---|---|---|
| `NATIVE_ACTIVE` | gerçek altyazı (text track / DOM / transkript) görünüyor ya da son 3,5 sn'de değişti | hayır | hayır |
| `SOURCE_UNCERTAIN` | konuşma var, altyazı ≥3 sn yok | evet (bekletilir) | hayır; Whisper devralırsa son 6 sn'lik bekleyenler gösterilir |
| `WHISPER_ACTIVE` | ≥6 sn konuşma altyazısız | evet | evet |
| `PAUSED` | video duraklatıldı/bitti | hayır | — |
| `SEEKING` | konum atladı (saat sıçraması ya da `seeking`) | hayır, 1,5 sn | bekleyenler atılır |
| `SILENCE` | konuşma yok: normal ara, **altyazı kaybı sayılmaz** | Whisper sahibi ise yalnızca VAD (zaman çizgisi sürekliliği), değilse hayır | — |
| `RESOURCE_LIMITED` | backend 3 parça üst üste gerçek zamanın 2 katından yavaş | hayır, 20 sn | — |
| `ERROR` | 3 ardışık backend hatası | 10 sn'de bir deneme | — |

- **Altyazı kaybı ile konuşma arası:** kayıp sayacı yalnızca *konuşma* varken artar. Sessizlik sayacı ne artırır ne sıfırlar.
  - Konuşma tespiti: offscreen belgede 30 ms karelerin uyarlanabilir gürültü tabanının 3 katını aşma oranı ≥ %20.
  - Bu sezgisel bir sinyaldir; neyin yazıya döküleceğine backend'deki silero VAD karar verir.
- **Histerezis:** Whisper → gerçek altyazıya dönüş için iki koşuldan biri gerekir:
  - 8 sn içinde 2 farklı altyazı değişikliği;
  - ya da 2,5 sn kesintisiz görünen altyazı.
  - Ayrıca en az 8 sn sahiplik şartı var; 3 değişiklik bu şartı aşar.
  - Ölçülen davranış: 4 dk boyunca "4 sn altyazı / 8 sn yok" deseninde naif kural ~40 geçiş yapar, durum makinesi ≤4 (birim testi).
- **Onay:** onay (`consent`) yoksa `processAudio` her durumda `false`. Ses yakalama yalnızca kullanıcının başlattığı oturumda var.
- **Ölçülen (E2E, mock oynatıcı, gerçek Whisper CPU):**
  - Altyazılar kapatıldıktan sonra Whisper **6,0 sn**'de devraldı.
  - Altyazılar açılınca **4,0 sn**'de geri bıraktı; toplam 2 sahiplik değişimi.
  - Altyazı varken backend'e **0** ses parçası gitti.

## 3. Ders notu doğruluğu
Dört etiket korundu: `SOURCE_EXTRACTED`, `SOURCE_PARAPHRASED`, `AI_EXPLANATION`, `UNVERIFIED`.

**Bağımsızlık:** Qwen3'ün kendi çıktısını kontrol etmesi doğrulama sayılmaz. `SOURCE_PARAPHRASED` için üç koşulun **hepsi** gerekir:
1. **Alıntı konumu (deterministik):** Modelin verdiği İngilizce alıntı transkriptte bulunmalı (kelime düzeyinde, benzerlik ≥0,8). Alıntı bulunamadıysa madde en fazla `UNVERIFIED` olabilir (neden: `model_check_only`). Zaman damgası tek başına kanıt değildir.
2. **Çapa kontrolü (deterministik, modelden bağımsız):** `backend/notes.py::anchor_check`. Kaynakta karşılığı yoksa neden `anchor_mismatch` olur.
   - İddiadaki sayılar kaynak satırlarında geçmeli.
   - Kod tanımlayıcıları, `/yol`lar, paket adları (rclpy, colcon…) ve özel adlar (Kalman, PID, ROS 2…) dersin bu bölümünde ya da başlığında geçmeli.
   - Karşıt kavramlar yer değiştirmemeli: ileri/ters kinematik, publisher/subscriber, açık/kapalı çevrim.
3. **Anlam kontrolü (Qwen3):** Yalnızca bir **filtredir**: "partial/unsupported" diyorsa madde `UNVERIFIED` olur. "supported" demesi tek başına yetmez.

**Ölçüm 1: elle etiketlenmiş 27 vaka** (`benchmarks/notes_accuracy.py`; geliştirici etiketledi, insan referans seti **değil**)

| karar | doğruluk | yanlış kabul (desteklenmeyen → doğrulanmış) | yanlış ret |
|---|---|---|---|
| yalnızca Qwen3 | 0,889 | 3/15 | 0/12 |
| Qwen3 + çapa (hat) | 0,963 | **1/15** | 0/12 |

- **İyimserlik uyarısı:** Karşıt kavram listesi bu vakalardaki hatalar görüldükten sonra eklendi. 1/15 bu yüzden iyimserdir. Bağımsız ölçüm ancak insan etiketli setle yapılabilir.
- Kalan hata: "Kalman filtresi … yalnızca doğrusal Gauss sistemlerde optimaldir". Kaynakta olmayan bir genellemeyi yalnızca anlam düzeyinde bir kontrol yakalayabilir.

**Ölçüm 2: gerçek not üretimi** (`benchmarks/notes_benchmark.py`, 40 satırlık robotik transkript, load avg 18 — başka proje çalışıyordu)
- 13 iddianın **13'ünde** alıntı transkriptte bulundu.
- Etiketler: 11 `SOURCE_EXTRACTED`, 9 `SOURCE_PARAPHRASED`, 2 `AI_EXPLANATION`, 3 `UNVERIFIED`. Anlam kontrolü: 10 destekleniyor, 1 kısmen, 2 desteklenmiyor.
- Süre: 54,4 sn, 7 model çağrısı. v0.4.0'da 30,1 sn ve 2 çağrıydı; artışın nedeni doğrulama çağrıları.
- Bu ölçüm iki hatayı ortaya çıkardı; ikisi de düzeltildi ve testlendi:
  - İlk sürümde "ROS 2" çapası transkriptteki `ros2` yazımını tanımıyordu. 9 doğru madde reddediliyordu.
  - Model, kod ve adım metinlerine transkriptteki `[s=…]` işaretlerini kopyalıyordu.

**İnsan etiketli referans seti (araç ve biçim hazır; etiketleme MANUAL_REQUIRED):**
- `tools/notes_eval.py`:
  - `generate`: notları gerçek modelle üretir;
  - `label`: kör etiketleme; hattın etiketi gizlenir;
  - `score`: metrikleri hesaplar.
- Biçim `ult-notes-eval/1`: `tests/notes_eval/README.md`.
- Metrikler: precision, recall, F1, **false_verification_rate** (öncelikli hata), unsupported_claim_rate, shown_unsupported_rate, timestamp_accuracy (±5 sn).
- `tests/notes_eval/example_labeled.json` yalnızca biçim örneğidir; metrik hesabı bu dosyayla birim testinde doğrulandı.
- Gerçek metrik için kullanıcının ≥3 dersi etiketlemesi gerekir:
  ```bash
  .venv/bin/python tools/notes_eval.py generate --fixture control_feedback --out tests/notes_eval/datasets/control.json
  .venv/bin/python tools/notes_eval.py label tests/notes_eval/datasets/control.json
  .venv/bin/python tools/notes_eval.py score tests/notes_eval/datasets/*.json
  ```

## 4. Arka plan işlerinin aç kalması (starvation)
| İstek | Uygulama | Test |
|---|---|---|
| Job checkpointing | Her model çağrısından sonra ilerleme kaydedilir (`lecture_notes.progress_json`, migration 2): parça başına ham çıktı, doğrulama kararları, özet | `test_cancel_keeps_the_checkpoint…` |
| Kontrollü yeniden deneme | Model hatasında 5/15/45 sn geri çekilme, 3 deneme (`ULT_NOTES_RETRIES`). Sonra iş `failed` olur ama checkpoint kalır; sonraki başlatma kaldığı yerden sürer. Önalımdan sonra beklenen boşta kalma süresi ×1,5 … ×3 artar (açılıp kapanan izlemede boşa GPU harcanmaz). | `test_model_errors_are_retried…`, `test_failed_job_keeps_checkpoint…` |
| Pause sırasında üretim | Eklenti oynat/duraklat/bitti olaylarını bildirir (`POST /api/activity`). Video duraklatılınca not 20 sn beklemeden ~2 sn sonra başlar. | `test_paused_video_lets_notes_run…` |
| Ders sonunda üretim | Video bitince ya da ders değişince (ayar: "Ders bitince notları otomatik üret", varsayılan açık) `POST /api/library/notes/auto`. ≥8 transkript satırı gerekir; iş GPU boşalınca çalışır. | `test_lesson_end_auto_notes` |
| Kullanıcı iptali | Notlar sayfasında **İptal**. Durum `cancelled`; checkpoint kalır, "Notları üret" kaldığı yerden devam eder. | `test_cancel_keeps…` |
| Job progress | Durumda `progress`: aşama, parça x/y, kontrol x/y, çağrı sayısı, önalım, devam sayısı, bekleme nedeni (canlı / GPU sıcak / yeniden deneme). Notlar sayfası gösterir. | E2E notlar |
| Duplicate prevention | Ders başına tek etkin iş. Aynı transkript ve prompt için bitmiş not varsa yeni iş açılmaz ("Yeniden üret" hariç). Ders sonu ile ders değişimi tek iş üretir. | `test_duplicate_jobs_are_prevented`, `test_lesson_end_auto_notes` |
| Yeniden başlatma | Backend durunca işler `queued` kalır, açılışta checkpoint'ten sürer | `test_backend_restart_resumes…` |
| Canlı altyazı korunur | Sürekli canlı altyazı varken not çağrısı **hiç** başlamadı, canlı p95 < 0,5 sn (sahte model) | `test_continuous_live_captions_pause_notes…` |

Gerçek modelle ölçüm (`notes_benchmark.py`), canlı altyazı 40 sn boyunca sürerken zorla başlatılan not işiyle:

| | p50 | p95 | maks |
|---|---|---|---|
| Canlı gecikme, temel | 920 ms | 1194 ms | — |
| Canlı gecikme, not işi sürerken | 1127 ms | 1313 ms | 1361 ms |

- Not çağrısı **13 kez** canlıya yol verdi ve iş yine de tamamlandı (başlangıçtan 95 sn sonra).
- Load average 18: makinede başka bir proje çalışıyordu.

## 5. Uzun süreli kararlılık (≥60 dk)
**Koşullar:**
- `node tests/e2e/stability.js --minutes=60 --real-model`
- Yerel mock oynatıcı, gerçek Chrome + eklenti + backend + **gerçek qwen3:8b**.
- 2026-11-30 21:46 UTC, **60,3 dk, 89 döngü**. Makinede başka bir proje çalışıyordu (load average ≈15–17).

**Bir döngüde yapılanlar:**
- SPA ile ders değişimi (1001 ⇄ 2002), oynatma hızı (0,75–2×), iki rastgele atlama.
- Altyazı konumu değişimi (video üstü ↔ video altı).
- Her 4 döngüde 25 sn duraklatma: otomatik notlar GPU'yu kullanabilir, sonra canlı altyazı önceliğe döner.
- Her 6 döngüde altyazısız derste kullanıcı tarafından başlatılan Whisper (30 sn) ve durdurma.

**Sonuç: PASS**

| Kontrol | Sonuç |
|---|---|
| Yanlış/eski Türkçe altyazı karesi | **0 / 152.197** (EN uyuşmazlığı 0) |
| Dersler arası veri karışması | **0** yabancı satır (1001: 45 satır, 2002: 35 satır) |
| Kuyruk boşta mı (sonda) | evet: busy 0, bekleyen 0, inflight 0 |
| Whisper döngüleri | 15/15 temiz: her biri 5–6 cue, `WHISPER_ACTIVE`, kalan oturum 0, offscreen kapandı |
| Backend RSS büyümesi | **+1,3 MiB/saat** (288 → 280 MiB) — sınır 30 |
| Chrome (17 süreç) RSS büyümesi | +23 MiB/saat (2197 → 2172 MiB) — sınır 150 |
| Sayfa JS heap büyümesi | −0,1 MiB/saat — sınır 20 |
| VRAM | −133 MiB/saat (6060 → 6007 MiB) — sınır 50 |
| Service worker | önbellek 37→40 girdi, bekleyen komut 0, port 1 |

**Dürüst notlar:**
- **Ollama belleği:** `llama-server` RSS'i 4,6 → 6,6 GB büyüdü (+2,4 GB/saat). Bu bizim sürecimiz değil.
  - Aynı sürede VRAM azaldı. Ollama modeli yeniden yerleştirmiş ya da bellek eşlemeli ağırlıkları RAM'e almış olabilir.
  - Bu test bunu ayırt edemiyor; izlenmesi gereken bir gözlem olarak kayda geçti.
- **Gecikme:** "çeviri p50 16 ms" değeri, aynı mock derslerin tekrar tekrar oynatılması yüzünden önbellek isabetini ölçüyor; model gecikmesi değildir.
- **Kaçan cue:** 1423 cue'dan 83'ü (%5,8) bir sonraki altyazıya kadar çevrilmiş hâliyle görünmedi. Bunlar çoğunlukla atlama ve 2× hızdaki çok kısa cue'lar. Hiçbirinde yanlış metin gösterilmedi.
- **Duraklatmalarda:** not işi çalıştı (meşgul slot 1, `notes_jobs` 2); sonda kuyruk tamamen boşaldı.

## 6. Testler (ölçülen)
| Çalıştırma | Backend | JS | Canlı qwen3 | E2E sahte | E2E gerçek |
|---|---|---|---|---|---|
| 0.7.0 kodu (2026-12-01 ~00:50) | 163 ✓ | 79 ✓ | 16 ✓ | 54/54 | 53/53 (+1 atlama) |
| 1.0.0-rc1 (2026-12-01 ~04:50) | 176 ✓ | 79 ✓ | 16 ✓ | 55/55 | 53/54 (+1 atlama); düzeltme ve yeniden çalıştırma için V1_0_0_RC1 raporuna bakın |

## 7. MANUAL_REQUIRED
- Gerçek udemy.com'da video altı altyazı DOM'u: **doğrulanmadı** (değişmedi). Araç: `tools/udemy_caption_probe.js`.
- Gerçek `tabCapture` ile Whisper: `V0_3_0_RELEASE_REPORT.md` §7.
- İnsan etiketli not doğruluğu ölçümü: §3.
- Otomatik ders sonu notlarının gerçek Udemy'de tetiklenmesi (video `ended` olayı ve SPA ders değişimi).
