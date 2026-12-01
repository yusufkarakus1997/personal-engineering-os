# Personal Engineering OS — V1.1 → V2.0 yol haritası ve durum

> Mimari: `docs/ENGINEERING_OS_ARCHITECTURE.md`. Son rapor: `ENGINEERING_OS_V2_FINAL_REPORT.md` (proje kökü).
> Durum etiketleri:
> - **IMPLEMENTED:** kod ve otomatik testler var, gerçek kullanım doğrulaması yok.
> - **MANUAL_REQUIRED:** kullanıcının gerçek ortamda yapması gereken doğrulama.
> - **BLOCKED:** izin ya da kaynak nedeniyle yapılamadı.
> - **PLANNED:** henüz başlanmadı.

| Sürüm | Modül | Durum | Rapor | Manuel doğrulama |
|---|---|---|---|---|
| Phase 0 | Baseline (381 test), yedek, V2 mimarisi | DONE | `V1_1_0` §5 | — |
| V1.1 | University Intelligence + OS çekirdeği | IMPLEMENTED | `V1_1_0_RELEASE_REPORT.md` | Gerçek program, not tablosu ve transkript |
| V1.2 | Mathematics and Engineering Lab | IMPLEMENTED | `V1_2_0_RELEASE_REPORT.md` | Kendi ödev ve sınav problemleriniz |
| V1.3 | Robotics and Simulation Lab | IMPLEMENTED | `V1_3_0_RELEASE_REPORT.md` | Gazebo görsel ve fiziksel kontrol; gerçek qwen3 ile alıştırma taslağı |
| V1.4 | Personal Knowledge Graph | IMPLEMENTED | `V1_4_0_RELEASE_REPORT.md` | Gerçek notlarla çıkarım ve ilişki onayı |
| V1.5 | Academic Research Studio | IMPLEMENTED | `V1_5_0_RELEASE_REPORT.md` | 20 gerçek makale; OpenAlex anahtarı |
| V1.6 | Engineering Mentor | IMPLEMENTED | `V1_6_0_RELEASE_REPORT.md` | Gerçek qwen3 ile mentor ve mülakat oturumları; kendi kodunuzun analizi |
| V1.7 | Hardware and Project Management | IMPLEMENTED | `V1_7_0_RELEASE_REPORT.md` | Gerçek envanter (CSV) ve bir proje kaydı; hesapların ölçümle karşılaştırılması |
| V1.8 | Engineering Entrepreneurship Lab | IMPLEMENTED | `V1_8_0_RELEASE_REPORT.md` | Gerçek problem ve BOM verisi; bağımsız tabloyla karşılaştırma |
| V1.9 | Career and Engineering Portfolio | IMPLEMENTED | `V1_9_0_RELEASE_REPORT.md` | Profil, portföy, gerçek ilan karşılaştırması |
| V2.0 | Unified Personal Engineering OS | **RC1** | `V2_0_0_RELEASE_REPORT.md` | 1 hafta gerçek kullanım; V1.0 platform doğrulamaları; sandbox ağ yalıtımı kararı (BLOCKED, sudo) |
| V2.0.1 | Hardening: asistan açlığı, çekirdek yalıtımı, kararsız test, kullanılabilirlik, şablonlar | **RC1** | `V2_0_1_RELEASE_REPORT.md` | Udemy'de canlı altyazı + asistan birlikte; şablonlarla kendi veriniz (önce demo DB) |
| V2.1 → V3.0 | Yol haritası | **PLANNED** | `docs/V3_ROADMAP.md` | — |

## Devam etmek için (yeni oturum)
1. `docs/PROJECT_STATE.md` → bu dosya → ilgili sürüm raporu.
2. **Testler:** `./test.sh --quick` (backend + JS); tam paket için `./test.sh --real-e2e`.
3. **Yeni modül şablonu:** `backend/modules/university/` dizinini örnek alın:
   - `spec.py`: Pydantic modeller, `EntitySpec` ve migration'lar (`entity_table_sql`)
   - `service.py` / saf motorlar
   - `router.py`, `module.py`
   - `catalog.py`'ye ekleyin
   - `studio/modules/<ad>.js` ve `index.html`'e betik ve menü bağlantısı ekleyin
   - migration checksum'ını `tests/backend/eos/migration_checksums.json`'a ekleyin
