# Local Learning Studio — Yol Haritası (V0.1.1 → V1.0.0)

Bu belge Phase 0 denetiminde (30 Kasım 2026) yazıldı. Her aşamanın durumu `docs/PROJECT_STATE.md` dosyasında tutulur.

**Durum etiketleri:**
- `PLANNED`: planlandı
- `IN_PROGRESS`: geliştiriliyor
- `IMPLEMENTED`: kod ve otomatik testler tamam
- `MANUAL_REQUIRED`: gerçek platformda kullanıcı doğrulaması bekliyor
- `VERIFIED`: kullanıcı gerçek ortamda doğruladı
- `BLOCKED`: onay ya da kaynak bekliyor

Mock testleri asla `VERIFIED` sayılmaz.

## 0. Kaynak bütçesi (ölçülmüş, Phase 0)

| Kaynak | Değer | Not |
|---|---|---|
| VRAM toplam | 8188 MiB | RTX 4060 Laptop |
| Masaüstü + Chrome + VS Code | ~700–900 MiB | süreçlere göre değişir |
| qwen3:8b (ctx 4096) | 5320 MiB (`llama-server` süreci 5454 MiB) | `keep_alive` 30 dk |
| Boş VRAM (model yüklüyken) | **1607–1742 MiB** | Phase 0 ölçümleri |
| RAM | 31 GiB, ~16 GiB kullanılabilir | |
| CPU | Ryzen 7 7735HS, 8 çekirdek / 16 iş parçacığı | |
| Disk | 58 GiB boş (%88 dolu) | büyük indirmeler dikkat ister |

Sonuç: Qwen3 GPU'dayken ikinci bir GPU modeli için en fazla ~1,2 GiB güvenli bütçe var. Whisper için varsayılan **CPU int8** olacak. GPU kullanımı ancak ölçüm ve yetki kontrolüyle açılacak (Phase 3).

## 1. Aşamalar

### Phase 0: Baseline denetimi (`IMPLEMENTED`)
Denetim, baseline testleri, kaynak ölçümü, teknik borç listesi, geri dönüş mekanizması (`backup.sh`), operasyon betikleri (`status.sh`, `doctor.sh`, `token.sh`), bu belge.

### Phase 1: V0.1.1 Udemy altyazı uyumluluğu (`IMPLEMENTED` → `MANUAL_REQUIRED`)
- Video üstü/altı kaynak seçimi, seek koruması, teşhis aracı (tamamlandı).
- Eklenecek: popup debug paneli (11 alan), bağımsız test çevirisi düğmesi, overlay yokken yerel altyazıyı gizlememe güvencesi.
- **Kabul:** otomatik testler yeşil. Gerçek Udemy'de video altı modu kullanıcı tarafından doğrulanırsa `VERIFIED`.

### Phase 2: V0.2.0 Akıllı çeviri motoru (`IMPLEMENTED`)
- Çalışma modları:
  - **Fast:** canlı, kısa bağlam, ön çeviri dar.
  - **Balanced:** cümle birleştirme + adaptif ileri bakış.
  - **Quality:** transkript üzerinden geniş bağlam, satır grupları.
- Diğer özellikler:
  - Oynatma hızına duyarlı ileri bakış (saniye cinsinden pencere × hız)
  - Zaman damgalı çeviri birimleri (text track / zamanlı kaynaklar)
  - Dil tespiti (backend)
  - Kalite profilleri (prompt/parametre setleri, cache anahtarına dahil)
  - Cache yaşı/boyutu yönetimi
  - Öncelik sınıfları: canlı > ön çeviri > özet/arka plan
- **Kabul:** v0.1.1 benchmark'ıyla karşılaştırmalı rapor. Canlı p50 gerilemesi ≤ %10. Tüm testler yeşil.

### Phase 3: V0.3.0 Yerel konuşma tanıma (`IMPLEMENTED`, 0.4.1 ile teslim; gerçek tabCapture `MANUAL_REQUIRED`)
- Mimari: sekme sesi (`chrome.tabCapture` + offscreen document, yalnızca kullanıcı jestiyle) → PCM parçaları → backend (WebSocket, loopback) → VAD + kayan pencere → faster-whisper → İngilizce transkript → Qwen3 → overlay.
- **Onay gerekenler:**
  - `faster-whisper` + `ctranslate2` kurulumu (.venv içine). CUDA için `nvidia-cublas-cu12`/`cudnn` wheel'leri ~1–3 GB disk.
  - Model indirmeleri: tiny ~75 MB, base ~145 MB, small ~484 MB, medium ~1,5 GB, large-v3 ~3 GB.
- GPU Kaynak Yöneticisi:
  - VRAM izleme, yetki kontrolü (güvenlik payı)
  - compute_type seçimi (int8 / int8_float16)
  - CPU'ya düşme, model yaşam döngüsü, iş önceliği
  - Sıcaklık izleme, OOM kurtarma
- Benchmark matrisi: Qwen3 GPU + Whisper CPU · Qwen3 GPU + Whisper GPU (düşük bellek) · kontrollü geçiş.
- Önce yerel test sesleriyle (ffmpeg TTS yok → sentetik konuşma için `espeak-ng` var mı kontrol edilecek; yoksa onaylı küçük bir örnek ses).
- DRM korumalı içerikte ses yakalanamazsa açık hata. Mikrofon kullanılmaz.

### Phase 4: V0.4.0 Otomatik ders notları (`IMPLEMENTED`; 0.4.1: doğruluk etiketleri, iş yönetimi)
- Ders oturumu kaydı:
  - zaman damgalı EN/TR transkript (tamamen yerel, SQLite)
  - kullanıcı notları (zaman damgalı)
- Not üretimi (Qwen3, öncelik: arka plan):
  - Özet, kavramlar, terimler, formüller (LaTeX), algoritmalar, kod (orijinal hâliyle)
  - Öğrenme hedefleri, ön koşullar
- Her iddia transkript parçasına referans verir (kaynak dışı bilgi ayrı etiketlenir).
- Dışa aktarma: Markdown. PDF için sistem Chrome'u headless `--print-to-pdf` ile kullanılır (yeni bağımlılık gerektirmez).
- Notlardan video zamanına dönüş: eklenti mesajı ile `video.currentTime`.

### Phase 5: V0.5.0 Çoklu platform (`IMPLEMENTED` yerel test sayfalarında; gerçek siteler `MANUAL_REQUIRED`)
- `PlatformAdapter` arayüzü: video/altyazı/transkript keşfi, meta veri, SPA, tam ekran.
- Platformlar: Udemy, YouTube, Coursera, genel HTML5, yerel dosyalar.
  - Yerel dosyalar dashboard oynatıcısında açılır (`<input type=file>`, dosya sunucuya yüklenmez).
- İzinler: `optional_host_permissions` + popup'tan kullanıcı onayıyla `chrome.permissions.request`. Geniş `<all_urls>` yok.
- Gerçek platform testleri: `MANUAL_REQUIRED`.

### Phase 6: V0.6.0 Kişisel bilgi motoru
- SQLite FTS5 (BM25) ile başlanır; ölçüm gerekirse yerel embedding.
  - Gömme modeli indirmesi (ör. Ollama `nomic-embed-text` ~274 MB) **onay gerektirir**.
- Soru-cevap:
  - Bağlam yalnızca bulunan parçalardan oluşur.
  - Her cevapta kaynak ders + zaman damgası verilir.
  - "Derste geçen" ve "modelin genel bilgisi" bölümleri ayrılır.
  - Retrieval boşsa kaynak uydurulmaz, açıkça söylenir.
- Kullanıcı belgeleri (Markdown, PDF, kod) isteğe bağlı eklenir. İçerik güvenilmeyen veri olarak ele alınır: prompt zarfı + talimat yok sayma.

### Phase 7: V0.7.0 Öğrenme zekâsı
- Quiz üretimi (çoktan seçmeli, açık uçlu, kod okuma, matematik). Sorular JSON şemayla üretilir ve doğrulanır.
- Flashcard'lar + aralıklı tekrar: **FSRS** (açık algoritma, saf Python, birim testli). Yedek olarak SM-2.
- Öğrenme durumu = quiz başarısı + tekrar performansı + öz değerlendirme (izleme süresi tek başına sayılmaz).

### Phase 8: V1.0.0 Local Learning Studio
- `http://127.0.0.1:17841/studio`: aynı backend, yalnızca loopback. Açık/koyu tema, 14 sayfa.
- Kimlik doğrulama: dashboard aynı token'la oturum açar (HttpOnly, SameSite=Strict çerez). Popup hafif kalır.
- Şema sürümleme + otomatik migration. `backup.sh` ile yedek/geri yükleme.

### Phase 9: Güvenlik ve gizlilik denetimi
- Hız sınırlama, token rotasyonu (`token.sh`, yalnızca onayla), içe aktarma güvenliği, gizli bilgi temizleme, veri silme, ses yakalama izinleri.
- **Not:** Mevcut token v0.1 oturumunda terminale yazdırılmıştı. Rotasyon önerilir ve `./token.sh --rotate --yes` ile **kullanıcı** tarafından yapılmalıdır.

### Phase 10: Test ve final sürüm
- Tüm test katmanları + ≥60 dk kararlılık senaryosu. Raporlanacaklar:
  - CPU, RAM, VRAM, sıcaklık
  - p50/p95/p99 gecikme
  - Whisper RTF
  - cache isabet oranı, kuyruk boyu
- Gerçek platform erişimi gerektiren testler `MANUAL_REQUIRED`.

## 2. Onay gerektiren adımlar (beklemede)
1. `git init` + ilk commit (geri dönüş için önerilir; commit onay ister).
2. Token rotasyonu (kullanıcı çalıştırır).
3. faster-whisper/ctranslate2 kurulumu ve Whisper model indirmeleri (Phase 3).
4. Embedding modeli indirmesi (Phase 6, yalnızca FTS5 yetersiz kalırsa).
5. systemd kullanıcı servisinin etkinleştirilmesi (isteğe bağlı).

## 3. Teknik borç (Phase 0 tespiti)

| # | Borç | Etki | Plan |
|---|---|---|---|
| 1 | Proje git deposu değil | Geçmiş yok | `backup.sh` anlık görüntüleri; `git init` onayı beklenir |
| 2 | Sürüm numaraları dağınık (backend 0.1.0, eklenti 0.1.1) | Kafa karışıklığı | Tek `VERSION` kaynağı (Phase 1) |
| 3 | SQLite çeviri cache'i sınırsız büyüyor, şema sürümü yok | Disk, migration riski | Şema sürümleme + boyut/yaş politikası (Phase 2/8) |
| 4 | API hız sınırı yok | Yerel kötüye kullanım | Phase 9 |
| 5 | Token v0.1'de terminale yazdırıldı | Gizlilik | `start.sh` düzeltildi; rotasyon kullanıcıda |
| 6 | `logs/backend.log` döndürülmüyor | Disk | Log rotasyonu (Phase 2) |
| 7 | Gerçek Udemy video altı DOM'u doğrulanmadı | Uyumluluk | Teşhis aracı; kullanıcı doğrulaması |
| 8 | Body genelinde MutationObserver'ın gerçek Udemy CPU maliyeti ölçülmedi | Performans | Debug paneline okuma sayacı (Phase 1) |
| 9 | Backend portu 3 yerde tanımlı | Bakım | `doctor.sh` tutarlılığı kontrol ediyor |
| 10 | E2E zamanlamaya bağlı | Ara sıra kırılganlık | Sonuç dosyaları + tekrar çalıştırma |
| 11 | `tests/e2e/results/` birikiyor | Disk | Son N sonuç tutulur (Phase 10) |
| 12 | JSON batch modu varsayılan değil, nadiren kullanılıyor | Ölü kod riski | Phase 2'de Quality modunda yeniden değerlendirme |
| 13 | 8B model çeviri hataları (çift olumsuz vb.) | Kalite | Kalite profilleri + sözlük (Phase 2) |
