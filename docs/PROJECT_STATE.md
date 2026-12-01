# PROJECT_STATE — Personal Engineering OS

> Yeni bir oturum bu dosyadan devam etmelidir. Okuma sırası: bu dosya → `CLAUDE.md` → `ENGINEERING_OS_V2_FINAL_REPORT.md` → `docs/ENGINEERING_OS_ROADMAP.md`.
> Son güncelleme: 2026-12-01 13:00. V2 yönergesinin tüm aşamaları uygulandı. **Sürüm: 2.0.0-rc1 (sürüm adayı; final değil).**

## Şu anki sürüm
- **Sürüm:** `VERSION` = 2.0.0-rc1. Manifest: `version` 2.0.0, `version_name` 2.0.0-rc1.
- **Kullanıcının çalışan backend'i:** eski kod (pid 825228, 127.0.0.1:17841); dokunulmadı. Yeni sürüme geçiş:
  1. `./stop.sh && ./start.sh`
  2. Eklentiyi yenileyin.
  3. Studio'yu eklentiden açın.
- **Dokunulmayacaklar:** kullanıcının backend süreci, `~/aether_lab`, Farmerbot, diğer VS Code ve Claude oturumları, gerçek robotlar.
- **Git:** yerel commit'ler (push yok). Geçmiş: `git log --oneline 22c0215..HEAD`.
- **Yedekler:**
  - Phase 0: `backups/20261201_110551_v2-phase0-baseline.tar.gz`
  - Son yedek: `backups/20261201_130853_v2.0.0-rc1.tar.gz`
  - OS DB: `./os_db.sh status`

## Aşama durumları
| Aşama | Durum | Rapor |
|---|---|---|
| V0.1–V1.0 (Local Learning Studio) | 1.0.0-rc1; gerçek platform doğrulamaları MANUAL_REQUIRED | `MORNING_REPORT.md`, `releases/V1_0_0_RC1…` |
| Phase 0 (V2): baseline 381, yedek, mimari | DONE | `ENGINEERING_OS_ARCHITECTURE.md` |
| V1.1 Üniversite + OS çekirdeği | IMPLEMENTED | `releases/V1_1_0_RELEASE_REPORT.md` |
| V1.2 Matematik ve mühendislik lab | IMPLEMENTED | `V1_2_0` |
| V1.3 Robotik ve simülasyon (fork) | IMPLEMENTED | `V1_3_0` |
| V1.4 Bilgi grafiği | IMPLEMENTED | `V1_4_0` |
| V1.5 Akademik araştırma | IMPLEMENTED | `V1_5_0` |
| V1.6 Mentor | IMPLEMENTED | `V1_6_0` |
| V1.7 Donanım ve proje merkezi | IMPLEMENTED | `V1_7_0` |
| V1.8 Girişimcilik (fork) | IMPLEMENTED | `V1_8_0` |
| V1.9 Kariyer ve portföy | IMPLEMENTED | `V1_9_0` |
| V2.0 Birleşik OS | **RC1** | `V2_0_0`, `ENGINEERING_OS_V2_FINAL_REPORT.md` |

## Mimari (kısa)
- **Çekirdek ve modüller:**
  - Çekirdek `backend/core/`: db/migration, entities, platform, sandbox, units, llm (önalımlı), bootstrap (`/api/os/*`).
  - 12 modül, `backend/modules/catalog.py`'deki açık listede.
- **Studio:** `studio/app.js` (`window.Studio`, istek iptali), `studio/modules/*.js`, `studio/index.html` (22 bölüm).
- **Veri:** `data/engineering_os.sqlite3` (13 migration kaydı, checksum'lar sabit). V1 `library.sqlite3` ayrı ve değişmez.
- **ROS 2:** `sim_ws/` (izole; ayrı `ROS_DOMAIN_ID`; keşif yalnızca localhost).

## Test sayıları (son doğrulanan, gerçek çalıştırma)
- **Phase 0 baseline:** backend 177, JS 79, canlı 16, E2E sahte 55/55, E2E gerçek 54/54 + 1 atlama = 381.
- **V2.0.0-RC1 son tam çalıştırma** (2026-12-01 12:44– ; E2E sonuçları `ENGINEERING_OS_V2_FINAL_REPORT.md` §5):
  - backend **329 geçti + 1 atlandı** (atlanan ROS testi ayrıca çalıştırıldı: 1/1)
  - JS 79, canlı qwen3 **20**
  - E2E sahte **59/59**; E2E gerçek **57/58 + 1 atlama**
  - Başarısız senaryo `notes_generation_and_jump_to_time` 60 sn sınırını yük 16 altında aştı; aynı yükte tekrar çalıştırmada 26,8 sn'de geçti (zamanlama kaynaklı).
- **Gerçek veri kopyası migration testi:** 13 migration kaydı uygulandı, bütünlük sağlam; V1 kütüphanesi bayt düzeyinde değişmedi.

## Kritik kurallar (özet; ayrıntı CLAUDE.md)
- **Yasaklar:** push, sudo, model indirme. Token yazdırılmaz.
- **Raporlama:** mock testler `VERIFIED` değildir.
- **Migration:** yayımlanmış migration değiştirilmez.
- **Hesap ve kod:** sayılar deterministik koddan gelir. Kullanıcı kodu yalnızca açık eylemle sandbox'ta çalışır; LLM kodu otomatik çalışmaz.
- **Ölçüm:** benchmark çalışırken başka test çalıştırılmaz. E2E portları 17842–17844'tür.

## Açık işler (kullanıcı)
1. **Geçiş:** yeni sürüme geçin (yukarıda).
2. **MANUAL_REQUIRED:**
   - V1.0'dan kalanlar: `MORNING_REPORT.md` §17–18
   - modül raporlarının §9 bölümleri
   - 1 hafta gerçek kullanım
3. **BLOCKED (sudo):** sandbox ağ yalıtımı (bwrap/firejail ya da AppArmor profili).

## Sonraki geliştirme önerileri (onay gerektirir)
- **V1 kalanı:** Whisper ara sonuç gösterimi (ilk kelimeden gecikme).
- **Asistan:** konuşma bağlamlarının yönetimi; daha fazla deterministik araç.
- **Geri bildirime göre:** gerçek kullanım bulgularıyla öneri ağırlıklarının ayarlanması.
