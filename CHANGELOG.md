# Değişiklik günlüğü

Biçim: [Keep a Changelog](https://keepachangelog.com/tr-TR/1.1.0/). Sürüm raporları: `docs/releases/`.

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
