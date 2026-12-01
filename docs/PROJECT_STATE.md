# PROJECT_STATE — Local Learning Studio → Personal Engineering OS

> Yeni bir oturum bu dosyadan devam etmelidir. Okuma sırası: bu dosya → `CLAUDE.md` → `docs/ENGINEERING_OS_ROADMAP.md` → `docs/ENGINEERING_OS_ARCHITECTURE.md`.
> Son güncelleme: 2026-12-01 (V2 yönergesi, otonom çalışma). **V1.1.0 tamamlandı**; sıradaki iş V1.2 Matematik laboratuvarı.

## Şu anki sürüm
- **Sürüm:** **1.1.0** (`VERSION`; manifest `version`/`version_name` 1.1.0). V1.0 kısmı hâlâ RC1 düzeyinde: gerçek platform doğrulamaları eksik.
- **Kullanıcının backend'i:** çalışan süreç eski koddur. Yeni sürüm için:
  1. `./stop.sh && ./start.sh`
  2. eklentiyi yenileyin
  3. token rotasyonu yapıldıysa yeniden eşleyin
- **Dokunulmayacaklar:** kullanıcının backend süreci, `~/aether_lab`, Farmerbot, diğer VS Code ve Claude oturumları.
- **Git:** yerel commit serbest (yönerge). Push yok. Geçmiş yeniden yazılmaz.
- **Yedekler:**
  - `./backup.sh --list`. Phase 0: `backups/20261201_110551_v2-phase0-baseline.tar.gz`
  - OS veritabanı: `./os_db.sh status|backup|rollback`

## V2 yönergesi (2026-12-01): Personal Engineering OS V1.1 → V2.0
- **Kapsam:** V1.1 Üniversite, V1.2 Matematik/Mühendislik lab, V1.3 Robotik ve simülasyon lab, V1.4 Bilgi grafiği, V1.5 Akademik araştırma, V1.6 Mentor, V1.7 Donanım ve proje, V1.8 Girişimcilik, V1.9 Kariyer ve portföy, V2.0 Birleşik OS.
  - V2.0 içeriği: Bugün, AI asistan, günlük görevler, raporlar, 22 bölümlü Studio.
- **Kurallar:**
  - Soru sorulmaz. Ölçülmeyen başarı yazılmaz. Manuel gereken işler MANUAL_REQUIRED.
  - Yasak: sudo, push, ücretli API, robotlara komut, büyük model indirme.
  - Gerçek doğrulama eksikse son sürüm **V2.0.0-RC1** olur.
- **Her sürümde güncellenecekler:**
  - `docs/releases/V1_x_0_RELEASE_REPORT.md`
  - `CHANGELOG.md`, `README.md`
  - `docs/ENGINEERING_OS_ROADMAP.md`, bu dosya
  - `ENGINEERING_OS_V2_FINAL_REPORT.md` (15 bölüm; çalışma boyunca güncel)

## Aşama durumları
| Aşama | Durum | Rapor |
|---|---|---|
| V0.1–V1.0 (Local Learning Studio) | 1.0.0-rc1; gerçek platform doğrulamaları MANUAL_REQUIRED | `releases/V1_0_0_RC1…`, `MORNING_REPORT.md` |
| Phase 0 (V2): baseline 381, yedek, mimari | DONE | `ENGINEERING_OS_ARCHITECTURE.md` |
| V1.1 University + OS çekirdeği | IMPLEMENTED | `releases/V1_1_0_RELEASE_REPORT.md` |
| V1.2–V2.0 | PLANNED | `ENGINEERING_OS_ROADMAP.md` |

## Mimari özet (V2)
- **Çekirdek** (`backend/core/`):
  - `db.py`: OsDb, modül başına migration (up/down/checksum), rollback, yedek
  - `entities.py`: genel CRUD, export/import, provenance
  - `platform.py`: audit, hata raporları, olay yolu, bildirim, FTS arama, ayar
  - `sandbox*.py`: yalıtılmış hesap işçisi ve kullanıcı kodu
  - `units.py`, `llm.py`, `models.py`
  - `registry.py`, `bootstrap.py`: `/api/os/*` platform yolları ve modül router'ları
- **Modüller:** `backend/modules/<ad>/` (spec, service ya da motorlar, router, module). Liste `backend/modules/catalog.py` içinde açıkça yazılı.
- **Studio:** `studio/app.js` içindeki `window.Studio` API'si (crud, entityForm, lineChart, tabsBar, register) ve `studio/modules/<ad>.js`.
  - Yeni betik `index.html`'e eklenir; sunucu dosya adlarını başlangıçta izin listesine alır.
- **Veri:** `data/engineering_os.sqlite3` (V1 `library.sqlite3` ayrı ve değişmez).

## Test sayıları (son doğrulanan, gerçek çalıştırma)
- **Phase 0 baseline:** backend 177, JS 79, canlı 16, E2E sahte 55/55, E2E gerçek 54/54 + 1 atlama = 381.
- **V1.1 sonrası:** backend **211**, JS 79. E2E seçili 5/5 (`studio_os_university` dahil). Tam E2E V2.0'da yeniden çalıştırılacak.

## Kritik kurallar (özet; ayrıntı CLAUDE.md)
- Push yok. Model indirme yok. Token yazdırılmaz.
- Mock testleri `VERIFIED` değildir.
- Testlerde `env -u PYTHONPATH` ve `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` kullanılır.
- Yayınlanmış migration değiştirilmez; yeni sürüm eklenir. Checksum: `tests/backend/eos/migration_checksums.json`.
- Sayısal sonuçlar deterministik koddan gelir. LLM çıktısı `provenance=model` olur. Resmi olmayan sonuçlar `scenario` olur.
- Kullanıcı kodu yalnızca açık eylemle ve tek kullanımlık sandbox'ta çalışır. LLM kodu otomatik çalıştırılmaz.

## Sıradaki adımlar
1. **V1.2 Matematik ve mühendislik laboratuvarı:**
   - güvenli ifade ayrıştırıcı (`mathlab/parser.py`; eval, sympify ve parse_expr yok) ve AST → SymPy (işçide)
   - ODE sınıflandırma ve çözüm, `checkodesol`, sayısal karşılaştırma
   - lineer cebir, kalkülüs, Laplace/Fourier, istatistik, optimizasyon
   - kontrol: TF, Bode, Nyquist, step, state-space, PID, Kalman/EKF; adım adım kullanıcı çözümü değerlendirme
2. **V1.3 Robotik:** `sim` motoru (numpy) ve senaryolar, metrikler; `sim_ws/` ROS 2 izole çalışma alanı (ayrı `ROS_DOMAIN_ID`, keşif yalnızca localhost).
3. Ardından V1.4 → V2.0.
