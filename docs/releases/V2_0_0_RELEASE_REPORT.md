# V2.0.0-RC1 — Unified Personal Engineering OS

**Sınıflandırma: RELEASE CANDIDATE (V2.0.0-RC1).** Kararlı final sürüm olarak ilan **edilmedi**. Gerekçeler:
- V1.0'dan devralınan gerçek platform doğrulamaları hâlâ yapılmadı: Udemy video altı, gerçek `tabCapture`, YouTube/Coursera, insan etiketli not doğruluğu.
- V1.1–V2.0 modüllerinin gerçek kullanıcı verisiyle doğrulanması **MANUAL_REQUIRED**.
- Sandbox'ta ağ ad alanı yalıtımı yok (bkz. `docs/SECURITY_AUDIT_V2.md`).

**Tarih:** 2026-12-01.

## 1. Tamamlanan özellikler (V2.0)
- **Bugün** (`today`):
  - **Öneri kaynakları:** yaklaşan sınavlar (zayıf konularla), FSRS kart tekrarları, proje kilometre taşları (gecikenler), yüksek riskler, yüksek etkili teknik borç, kariyer açığı (son ilan karşılaştırması), "öğreniyorum" durumundaki kavramlar, bağımsız pratik eksikliği.
  - **Önceliklendirme:** her önerinin gerekçesi listelenir. Öncelik = kategori ağırlığı × aciliyet; ağırlıklar ve günlük süre bütçesi kullanıcı tarafından düzenlenir.
  - **Bildirimler:** sınava ≤ 3 gün kalması, gecikmiş kilometre taşı ve yüksek risk için günde bir kez.
- **Günlük görevler:**
  - Durumlar: planlandı, başladı, tamamlandı, ertelendi, engellendi. Öneri tek tıkla göreve dönüşür; gerekçe görevde saklanır.
  - Günlük, haftalık ve aylık raporlarda **kullanıcı işi** ile **AI işi** ayrıdır:
    - **Kullanıcı işi:** kendi görev dakikaları, bağımsız matematik denemeleri, kendi kodunuzla çözülen alıştırmalar, kendi çalışma dakikaları.
    - **AI işi:** `work_by=ai` görevler, model tarafından üretilen kayıtlar, AI destekli denemeler ve çalışmalar.
- **Birleşik AI asistan** (`assistant`):
  - 8 bağlam: eğitim, üniversite, matematik, robotik, araştırma, proje, donanım, kariyer.
  - **Bağlam yalıtımı:**
    - Her oturum tek bağlamdadır.
    - Arama ve araçlar yalnızca o bağlamın modülleriyle sınırlıdır (test: başka modüldeki aynı kelimeli kayıt görünmez).
  - **Şeffaflık:** her cevapta modelin gördüğü kayıtlar ve çalıştırılan araçlar (girdi, sonuç, durum) listelenir.
  - **Araçlar:** izin listeli, şeması doğrulanan ve deterministik (gerekli final, GNO, sınav planı, SymPy hesabı, mühendislik hesabı, öğrenme yolu, proje durumu). En fazla 2 araç adımı.
  - **Reddedilenler:** tanımsız araç (ör. `shell`), başka bağlamın aracı ve şemaya uymayan argümanlar. Kabuk, dosya, ağ ve robot komutu aracı **yoktur**.
- **Studio, 22 bölüm:**
  - **Bölümler:** Bugün, Günlük görevler, AI asistan, Eğitim merkezi, Bilgi kütüphanesi (birleşik arama), Bilgi grafiği, Üniversite, Sınav merkezi, Matematik laboratuvarı, Robotik laboratuvarı, Akademik araştırma, Mühendislik mentoru, Donanım envanteri, Proje merkezi, Girişimcilik, Kariyer, Portföy, Sistem kaynakları, İş kuyruğu, Güvenlik, Ayarlar, Yedekleme.
  - V1 alt sayfaları alt bağlantı olarak korunur. Başlıkta bildirim sayacı var.
- **Ortak bileşenler, platform:**
  - birleşik arama (OS kayıtları + V1 transkript ve belgeler)
  - kaynak izleme (CPU, bellek, GPU, hesap işçileri, model kapısı)
  - iş kuyruğu (not işleri, olaylar)
  - güvenlik ve denetim sayfası (şema sürümleri, bütünlük, audit log, hata raporları, ağ adaptörleri)
  - yedekleme sayfası (OS DB yedeği, tam yedek; geri yükleme yalnızca CLI)
- **Altyazı önceliği:**
  - Tüm OS model çağrıları önalımlı. Canlı altyazı gelince kesilir ve canlı boşluk oluşunca yeniden dener.
  - En fazla 90 sn bekler; sonra anlaşılır bir 503 ("model canlı altyazıya ayrılmış").

## 2. Mimari kararlar
- **Modüler monolit:** 12 OS modülü + ortak çekirdek; tek süreç, port 17841 korunur. Ayrıntı: `docs/ENGINEERING_OS_ARCHITECTURE.md`.
- **Altyazı mutlak öncelikli.** Altyazı sürekli akarken etkileşimli OS model çağrıları bekler; ölçüm aşağıda.
- **Asistan:** model yalnızca araç seçer ve metin yazar; sayılar araçlardan gelir.

## 3. Dosyalar (V2.0)
- `backend/modules/today/`, `backend/modules/assistant/`
- `studio/modules/os.js`, `studio/index.html` (22 bölüm), `studio/app.js` (istek iptali, güncel sayfa koruması)
- `backend/core/llm.py`: önalım ve yeniden deneme
- `backend/core/bootstrap.py`: tam yedek uç noktası, 503 eşlemesi, filtre doğrulaması
- `backend/studio.py`: hız kuralları; `backup.sh`: hariç tutmalar
- `benchmarks/os_priority_benchmark.py`
- **Testler:** `tests/backend/eos/test_today_assistant.py`, `test_security_v2.py`, `test_priority.py`, `test_live_os.py`; E2E `studio_os_v2`
- `docs/SECURITY_AUDIT_V2.md`

## 4. Veritabanı
- `today` v1: `td_tasks`
- `assistant` v1: `as_sessions`
- Toplam 13 migration kaydı (core + 12 modül). Hepsinin checksum'ı sabit; her modül 0'a geri alınıp yeniden uygulanabilir (test).

## 5. Test sonuçları
Son tam çalıştırma (2026-12-01 12:44–13:07, yük 13–16):
- **backend** 329 geçti, 1 atlandı (ROS testi; ayrıca çalıştırıldı, 1/1)
- **JS** 79, **canlı qwen3** 20
- **E2E sahte** 59/59
- **E2E gerçek** 57/58 + 1 atlama: `notes_generation_and_jump_to_time` 60 sn sınırını yük altında aştı; tekrar çalıştırmada 26,8 sn ile geçti.

Ayrıntı: `ENGINEERING_OS_V2_FINAL_REPORT.md` §5.

## 6. Gerçek benchmark: altyazı önceliği (`benchmarks/os_priority_benchmark.py`, 2026-12-01 12:41)
| Ölçüt | Yalnız altyazı | Altyazı + OS yükü |
|---|---|---|
| Canlı çeviri p50 / p95 / maks (ms) | 921 / 1010 / 1010 | 1017 / 1193 / 1193 |
| Aynı anda çalışan iş | — | 32 ODE hesabı (sandbox), 8 senaryo seti, sürekli asistan/mentor/açıklama denemesi |
| Önalım (OS çağrısı kesildi) | — | 10 |
| Altyazı akarken tamamlanan OS model çağrısı | — | **0** (beklediler; tasarım gereği) |
| Altyazı bittikten sonra ilk OS cevabı | — | 21,9 sn; sonraki 20 sn'de 5 çağrı |
| Backend RSS / hesap işçisi RSS | 103 MiB / — | 104 MiB / 117 MiB |
| GPU belleği (qwen3 yüklü, masaüstü dahil) | 6323 MiB | 6407 MiB, 69 °C |
| Sistem yükü (1 dk) | ≤ 3,1 | ≤ 7,4 |

Ham veri: `benchmarks/results/os_priority_20261201_124138.json`. Sentetik cümleler, geçici veri dizini, gerçek qwen3:8b.

## 7. Güvenlik
`docs/SECURITY_AUDIT_V2.md`: 19 alan. Kritik ya da yüksek açık yok. 4 bulgu düzeltildi (SEC-V2-1…4); kalan orta risk sandbox ağ yalıtımı.

## 8. Bilinen sınırlamalar
- **Bekleyen çağrılar:** altyazı sürekli akarken asistan, mentor ve araştırma çağrıları bekler; 90 sn sonra 503 döner.
- **Öneri motoru:** kurallara dayanır, öğrenme yoktur. Ağırlıkları kullanıcı ayarlar.
- **"AI işi" sayımı:** model etiketli kayıtlar ve işaretlenen çalışmalardan oluşur; işaretlenmeyen dış AI kullanımı bilinemez.
- **Asistanın araç seçimi:** yerel 8B modele bağlıdır; model aracı seçmeyip metinle cevap verebilir. Cevap "model" etiketlidir.

## 9. Kullanıcı müdahalesi (MANUAL_REQUIRED)
1. `./stop.sh && ./start.sh` (yeni sürüm), eklentiyi yenileyin, Studio'yu eklentiden açın.
2. Bir hafta gerçek kullanım: Bugün önerileri, görevler ve raporlar; asistanın her bağlamda en az bir sorusu.
3. V1.0'dan kalan doğrulamalar (`MORNING_REPORT.md` §17–18) ve her modül raporundaki MANUAL_REQUIRED maddeleri.
4. Sandbox ağ yalıtımı kararı (bwrap/firejail kurulumu sudo ister): **BLOCKED**, kullanıcı kararı.

## 10. Geri dönüş
- **V2.0 modülleri:** `./stop.sh && ./os_db.sh rollback assistant 0 --yes && ./os_db.sh rollback today 0 --yes`.
- **Tüm OS:**
  - `data/engineering_os.sqlite3` dosyasını yedekten geri alın ya da her modülü sırayla 0'a geri alın.
  - V1 kütüphanesi bundan etkilenmez.
- **Kod:**
  - `git checkout 22c0215 -- .` (V1.0.0-rc1)
  - ya da Phase 0 yedeği: `./backup.sh --restore backups/20261201_110551_v2-phase0-baseline.tar.gz --yes`
