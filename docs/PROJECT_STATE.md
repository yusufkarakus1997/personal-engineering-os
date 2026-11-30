# PROJECT_STATE — Local Learning Studio

> Yeni bir oturum bu dosyadan devam etmelidir. Önce bunu, sonra `CLAUDE.md` ve `docs/ROADMAP.md` dosyalarını okuyun.
> Son güncelleme: 2026-11-30 (v0.4.0 tamamlandı; v0.3.0 onay bekliyor)

## Şu anki sürüm
- Sürüm: **0.4.0** (`VERSION`; manifest ile backend aynı kaynaktan). Kullanıcının çalışan backend'i eski koddur; yeni sürüm için kullanıcı `./stop.sh && ./start.sh` yapmalı ve eklentiyi yenilemeli.
- Çalışan backend: kullanıcının kendi `./start.sh` süreci, 127.0.0.1:17841. **Dokunmayın**; kullanıcı yeniden başlatır.
- Geri dönüş noktaları:
  - `backups/20261130_192834_v0.1.1-baseline.tar.gz` (Phase 0 öncesi)
  - `backups/20261130_195553_v0.1.1-phase1-complete.tar.gz`
  - `backups/20261130_210835_v0.2.0-complete.tar.gz`
  - `backups/<zaman>_v0.4.0-complete.tar.gz` (bkz. `./backup.sh --list`)
  - Kuru çalıştırma: `./backup.sh --restore <dosya>`
  - Uygulama: `--yes` (önce `./stop.sh`)

## Aşama durumları
| Aşama | Sürüm | Durum | Not |
|---|---|---|---|
| Phase 0: Baseline | — | IMPLEMENTED | denetim, betikler, yol haritası |
| Phase 1: Udemy uyumluluğu | 0.1.1 | IMPLEMENTED, **MANUAL_REQUIRED** | Debug paneli, test çevirisi, yerel altyazı güvencesi, VERSION tamam. Video altı DOM'u gerçek Udemy'de doğrulanmadı (teşhis: `tools/udemy_caption_probe.js` + popup Teşhis paneli). |
| Phase 2: Çeviri motoru | 0.2.0 | IMPLEMENTED (gerçek Udemy'de MANUAL_REQUIRED) | modlar, adaptif ileri bakış, transkript günlüğü, dil tespiti, arka plan önceliği, log rotasyonu, cache politikası. Rapor: `docs/releases/V0_2_0_RELEASE_REPORT.md` |
| Phase 3: Whisper | 0.3.0 | BLOCKED (onay) | faster-whisper kurulumu + model indirme onayı. Hazırlık (önalım, sıcaklık eşiği, örnekleyici) tamam. Rapor: `docs/releases/V0_3_0_RELEASE_REPORT.md` |
| Phase 4: Ders notları | 0.4.0 | IMPLEMENTED (gerçek Udemy'de MANUAL_REQUIRED) | kütüphane DB, kayıt, kişisel not, not üretimi, MD/PDF, videoya dönüş, GPU önalımı. Rapor: `docs/releases/V0_4_0_RELEASE_REPORT.md` |
| Phase 5–8 | 0.5–1.0 | PLANNED | |
| Phase 9: Güvenlik | — | kısmen | `start.sh` token yazdırmıyor; `token.sh` hazır; rotasyon kullanıcıda |
| Phase 10: Final | — | PLANNED | |

## Test sayıları (son doğrulanan)
- Backend 117 · JS 63 · canlı qwen3:8b 14 · E2E sahte 43 · E2E gerçek 42 (+1 atlandı) → **279 geçti** (v0.4.0)
- Not: Kullanıcının referans aldığı "152", v0.1.0'daki sayıdır. v0.1.1 ile 194 oldu.

## Ölçülmüş referanslar (Phase 0)
- Boş VRAM (qwen3 yüklü, masaüstü + VS Code + Chrome açık): 1607–1742 MiB / 8188
- qwen3:8b: 5320 MiB (`llama-server` 5454 MiB)
- Gerçek modelle mock E2E canlı çeviri p50: ~0,5–0,58 sn
- Gerçek Udemy kullanımı (kullanıcının backend'i): 15 istek, p50 720 ms, p95 864 ms

## Kritik kurallar (özet; ayrıntı CLAUDE.md)
- Commit/push yok (proje git deposu değil; `git init` onay bekliyor).
- Model indirme yok (onaysız). qwen3:8b'yi silmeyin veya değiştirmeyin.
- Token'ı asla yazdırmayın; `token.sh` parmak izi gösterir.
- Mock testleri `VERIFIED` değildir.
- Kullanıcının backend'ini ve diğer GPU süreçlerini durdurmayın.
- Testlerde `env -u PYTHONPATH` kullanın (ROS).

## Devam eden iş / sıradaki adımlar
1. Onay gelirse Phase 3 (Whisper): plan `docs/releases/V0_3_0_RELEASE_REPORT.md` §4.
2. Aksi hâlde Phase 5 (çoklu platform): `PlatformAdapter` arayüzü, YouTube/Coursera/HTML5 için `optional_host_permissions` + `chrome.permissions.request`, yerel video oynatıcı (dashboard). Mevcut Udemy mantığı `content.js` + `adapters/` içinde.
3. Phase 6 (bilgi motoru) `data/library.sqlite3` üzerine kurulacak: migration 2 = FTS5 tabloları.
4. Önemli tasarım noktaları:
   - arka plan işi = `Ticket(PRIORITY_BACKGROUND, preemptible=True)`
   - `num_ctx` asla değişmez
   - not çağrıları `num_predict_cap` ile sınırlı
5. Test ipuçları:
   - Tam paket: `./test.sh --real-e2e` (~15 dk). Alt küme: `node tests/e2e/run_e2e.js --only=a,b`.
   - E2E backend'i `ULT_NOTES_IDLE_S=2` ile çalışır.

## Onay bekleyenler
- `git init` + ilk commit
- Token rotasyonu (kullanıcı: `./token.sh --rotate --yes`)
- faster-whisper + Whisper modelleri (Phase 3)
