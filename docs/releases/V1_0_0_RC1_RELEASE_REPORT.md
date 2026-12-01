# V1.0.0-RC1 — Local Learning Studio (sürüm adayı)

**Sınıflandırma: RELEASE CANDIDATE.** Kararlı final sürüm olarak **ilan edilmedi**. Otomatik testlerin tamamı yerel mock ortamında ve gerçek yerel modellerle (qwen3:8b, faster-whisper) geçiyor. Ancak gerçek platformlarda (udemy.com, youtube.com, coursera.org) ve gerçek `tabCapture` ile manuel doğrulama yapılmadı, insan etiketli not doğruluğu da ölçülmedi.

## Durum etiketleri
- **VERIFIED-LOCAL:** otomatik test, yerel mock oynatıcı ve gerçek yerel modellerle doğrulandı. Gerçek platform doğrulaması değildir.
- **MEASURED:** ölçüldü; sayılar raporda.
- **MANUAL_REQUIRED:** gerçek ortamda kullanıcının denemesi gerekir.

## Kabul kriterleri
| Alan | Kriter | Durum | Kanıt |
|---|---|---|---|
| Çeviri | Altyazı yerel qwen3 ile Türkçeye çevrilip senkron gösterilir; eski/yanlış altyazı gösterilmez | VERIFIED-LOCAL, MEASURED | E2E (sahte + gerçek model); 60 dk kararlılıkta 0/152.197 yanlış kare |
| Udemy | Video üstü altyazı | VERIFIED-LOCAL + kullanıcı gerçek Udemy'de kullandı (v0.1) | V0_1_0/V0_1_1 raporları |
| Udemy | Video altı altyazı DOM'u | **MANUAL_REQUIRED** | `tools/udemy_caption_probe.js` |
| Whisper | Altyazısız derste yerel ses tanıma, yalnızca kullanıcı başlatınca | VERIFIED-LOCAL (`<audio>` ile; `tabCapture` yerine) | E2E 4 senaryo |
| Whisper | RTF < 1 (tercihen < 0,5) | MEASURED ✓ | 0,009–0,071 |
| Whisper | Türkçe p95 ≤ 3 sn / ≤ 5 sn | MEASURED: bölüt sonundan ✗/✓ (3,03–3,96); ilk kelimeden ✗/✗ (6,8–11,2) | V0_3_0 §3–5 |
| Whisper | Ses/video senkronu | MEASURED ✓ | medyan 0,20 sn, maksimum 1,93 sn |
| Whisper | Gerçek `tabCapture` (udemy.com) | **MANUAL_REQUIRED** | |
| Kaynak seçimi | Gerçek altyazı varken Whisper çalışmaz; kayıp ile ara ayrılır; histerezis | VERIFIED-LOCAL | `source-state.test.js` (11) + 2 E2E |
| Notlar | Etiketler; doğrulanmamış içerik ders bilgisi gibi gösterilmez | VERIFIED-LOCAL, MEASURED | yanlış kabul 1/15 (geliştirici seti; iyimser) |
| Notlar | İnsan etiketli doğruluk (P/R/F1, yanlış doğrulama oranı) | **MANUAL_REQUIRED** | `tools/notes_eval.py` hazır |
| Notlar | Canlı altyazı önceliği; iş tamamlanır; checkpoint/devam | VERIFIED-LOCAL, MEASURED | canlı p50 +200 ms, 13 önalım, iş bitti |
| Platformlar | YouTube / Coursera / genel HTML5 / yerel dosya | VERIFIED-LOCAL (mock sayfalar) | 5 E2E |
| Platformlar | Gerçek YouTube / Coursera | **MANUAL_REQUIRED** | V0_5_0 |
| Bilgi motoru | Kaynaklı cevap; kaynak yoksa uydurma yok | VERIFIED-LOCAL + gerçek model | canlı 2 test, E2E |
| Bilgi motoru | Retrieval kalitesi | MEASURED | MRR 0,883; Türkçe 0,861; doğru ders ilk 5'te %100 |
| Öğrenme | FSRS, kartlar (yalnızca doğrulanmış), quiz (dayanaklı), öğrenme durumu (izleme süresi sayılmaz) | VERIFIED-LOCAL | 8 birim/API testi + E2E |
| Studio | 18 bölüm, açık/koyu, mobil, gerçek API, yükleniyor/boş/hata durumları | VERIFIED-LOCAL | E2E `studio_dashboard_pages` (18 sayfa, 0 hata, 0 CSP ihlali) |
| Güvenlik | 18 alan denetimi; kritik açık yok | VERIFIED-LOCAL | `docs/SECURITY_AUDIT.md`, 1 HIGH açık (SEC-1) düzeltildi |
| Kararlılık | ≥60 dk; bellek, VRAM, kuyruk, karışma | MEASURED ✓ | V0_4_1 §5 (PASS) |
| Kurtarma | Yeniden başlatmada not işleri devam eder; yedek/geri yükleme | VERIFIED-LOCAL | `test_backend_restart_resumes…`, `test_backup_restore.py` |
| Migration | Sürümlü, idempotent (1–6) | VERIFIED-LOCAL | `test_migrations_are_versioned_and_idempotent` |

## Testler (son tam çalıştırma, 2026-12-01)
| Grup | Sonuç |
|---|---|
| Backend (sahte model) | 177 geçti |
| JS birim | 79 geçti |
| Canlı qwen3:8b | 16 geçti |
| E2E sahte model | 55/55 |
| E2E gerçek model | 54/54 + 1 bilinçli atlama (`ollama_down_and_recovery`: Ollama durdurulamaz) |
| Kararlılık 60 dk (gerçek model) | PASS |

Ara sonuçlar ve düzeltmeler: `MORNING_REPORT.md` §5–6, §9.

## Bilinen sınırlamalar
- **Whisper gecikmesi:** bölüt tabanlı. İlk kelimeden Türkçe p95 6,8 sn (düşük gecikme modu) ile 11,2 sn (varsayılan) arasında.
- **Not etiketleri:** yerel 8B modelin anlam kontrolüne ve deterministik çapaya dayanır. Kusursuz değildir; gerçek hata oranı insan etiketli setle ölçülmeli.
- **Studio oturumu:** bellekte tutulur, yeniden başlatmada kapanır.
- **Ollama belleği:** 60 dk kararlılıkta `llama-server` RSS'i +2,4 GB büyüdü (bizim sürecimiz değil; izlenmeli).

## Final sürüm için kalanlar (MANUAL_REQUIRED)
1. udemy.com'da video altı altyazı ve Whisper (`tabCapture`) denemesi.
2. youtube.com ve coursera.org'da site izni → altyazı.
3. En az 3 ders için `tools/notes_eval.py` ile insan etiketli not doğruluğu.
4. Gerçek kullanımda 1 hafta: Studio, tekrar planı ve otomatik notlar.
