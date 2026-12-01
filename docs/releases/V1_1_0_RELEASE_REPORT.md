# V1.1.0 — University Intelligence (+ Engineering OS çekirdeği)

**Durum:** IMPLEMENTED, otomatik testli. Gerçek dönem verisiyle kullanım **MANUAL_REQUIRED**.
**Tarih:** 2026-12-01.
**Test verisi:** tüm testlerdeki transkript, not tablosu ve program verisi **sentetiktir**. Gerçek bir transkript veya yönetmelik kullanılmadı.

## 1. Tamamlanan özellikler
### Ortak çekirdek (`backend/core/`): tüm V2 modüllerinin altyapısı
- **Ayrı veritabanı:** `data/engineering_os.sqlite3`.
  - Modül başına sürümlü migration (up/down, checksum).
  - Migration öncesi otomatik yedek (`data/os_backups/`).
  - Modül bazında rollback; `PRAGMA foreign_keys=ON`; bütünlük kontrolü.
- **Varlık motoru:**
  - Doğrulamalı CRUD (Pydantic, ek alan reddi), referans hataları (FK).
  - Export/import (`ult-os-export/1`): kimlikler yeniden eşlenir, ya hepsi ya hiçbiri, içe aktarmadan önce yedek.
  - Kaynak etiketi (`provenance`): API'den `computed` veya `model` iddia edilemez.
- **Platform servisleri:** audit log (kim/ne; içerik ve token yazılmaz), hata raporları (parmak izi ile gruplama), olay yolu, bildirim merkezi (yalnızca uygulama içi bağlantılar), birleşik arama (OS FTS5 + V1 transkript/belge), modül ayarları.
- **Yalıtılmış hesap işçisi (sandbox):**
  - Ayrı süreç (`python -I`), bellek/dosya/fd rlimit, `nice 10`, oturum grubu, zaman aşımında süreç grubu öldürülür, izin listeli görevler.
  - Kullanıcı kodu için tek kullanımlık işçi ve audit hook. V1.3'te kullanılacak.
- **Birim/boyut kütüphanesi:** SI, bit, para birimi. W + Wh veya TRY + USD gibi işlemler hata verir.
- **LLM yardımcısı:** mevcut öncelik kapısı (canlı altyazı önde); veri etiketleme ile prompt enjeksiyonu azaltımı.
- **Studio:** `window.Studio` modül API'si, şemadan form üreten genel CRUD, SVG grafik. Modül betikleri izin listesiyle servis edilir.

### V1.1 Üniversite (`backend/modules/university/`, Studio: Üniversite, Sınav merkezi)
- **Akademik kayıt:** program, dönem, ders (AKTS/kredi, kategori, seçmeli grup, ön/eş koşul, ders saatleri), ders kaydı/not (vize, final ve diğer bileşenler, alttan alma, muafiyet, yatay geçiş), not sistemi (harf tablosu), yönetmelik kuralı (kaynak belge, madde, tarih), mezuniyet koşulu, belge, senaryo.
- **Kurallar gömülü değil:** harf tablosu, geçme puanı, final alt sınırı, koşullu harfler (DC/DD; dönem ya da genel ortalama ölçütü), tekrar politikası (son/en iyi), kredi sınırları ve azami süre kullanıcı kaydıdır. Kaynağı olmayan kural "kaynağı yok" olarak gösterilir.
- **Not simülasyonu** (deterministik Decimal, LLM yok): ders puanı, gerekli final (yukarı yuvarlama, bağlayıcı kural gösterimi), dönem ortalaması, GNO, what-if.
- **Mezuniyet planlayıcı:**
  - ön koşul grafiği (Tarjan ile döngü tespiti, seviyeler), eksik koşul analizi
  - dönem planı: ön koşul önceki dönemde, eş koşul aynı dönemde, açılan dönem, kredi sınırı, ders saati çakışması
  - senaryolar: yaz okulu, yüksek/hafif yük, muafiyet ve yatay geçiş varsayımı
  - azami süre kontrolü
  - Tümü **SENARYO** etiketli, resmi karar değil.
- **Transkript içe aktarma:**
  - PDF yerelde `pdftotext` ile okunur, sonuç bir taslaktır (güven puanı, uyarılar, ham satır).
  - Onaylanan satırlar `imported` ve `verified=false` olarak kaydedilir; kullanıcı tek tek onaylar.
- **Sınav çalışma sistemi:** takvim, kalan gün, hazırlık oranı (konu durumu × ağırlık), 14 günlük plan (gerekçeleriyle), zayıf konular, çalışma geçmişi (kendi ya da AI destekli).
  - **FSRS ve quiz entegrasyonu:** konuya bağlanan V1 derslerinin bekleyen kartları ve yanlış cevapları plana etki eder.

## 2. Mimari kararlar
- **Modüler monolit:** aynı FastAPI, port 17841 ve Studio. Bkz. `docs/ENGINEERING_OS_ARCHITECTURE.md`.
- **V1 verisi ayrı tutuldu:** V1 kütüphanesi değişmedi. OS verisi ayrı dosyada olduğu için geri alma V1'i etkilemez; test: `test_v1_library_is_not_touched`.
- **Varlık motoru:** uzun kuyruktaki kayıtlar JSON `data` sütununda, referanslar gerçek FK sütunlarında tutuluyor.
- **Migration koruması:** yayımlanmış migration'ların checksum'ları `tests/backend/eos/migration_checksums.json` ile sabit.

## 3. Değişen ve eklenen dosyalar
- **Eklenen:**
  - `backend/core/` (db, entities, platform, registry, bootstrap, sandbox, sandbox_worker, sandbox_usercode, llm, units, models)
  - `backend/modules/` (catalog, university/*)
  - `studio/modules/university.js`
  - `os_db.sh`, `requirements-lab.txt`
  - `docs/ENGINEERING_OS_ARCHITECTURE.md`, `docs/ENGINEERING_OS_ROADMAP.md`
- **Değişen:**
  - `backend/main.py`: OS çekirdeğinin bağlanması, modül betiği servisi, hata raporu
  - `backend/config.py`: OS ayarları
  - `backend/security.py`: içe aktarma gövde sınırı
  - `backend/studio.py`: yeni hız sınırı kategorileri
  - `studio/app.js`, `app.css`, `index.html`
  - `install.sh`, `.gitignore`
  - `tests/e2e/run_e2e.js`: `studio_os_university`

## 4. Veritabanı değişiklikleri
- **Yeni dosya:** `data/engineering_os.sqlite3`.
  - `core` v1: `audit_log`, `error_reports`, `events`, `notifications`, `search_fts`, `os_config`
  - `university` v1: 12 tablo (`uni_*`)
- **Gerçek veri kopyası denendi:** kullanıcının `data/` kopyasında (V1 şema 6) OS DB oluşturuldu. `quick_check` ok, yabancı anahtar ihlali 0.

## 5. Test sonuçları (2026-12-01, gerçek çalıştırma)
| Grup | Sonuç |
|---|---|
| Phase 0 baseline (değişiklikten önce) | backend 177, JS 79, canlı 16, E2E sahte 55/55, E2E gerçek 54/54 + 1 atlama = **381** |
| Backend (sahte model), V1.1 sonrası | **211 geçti** (+34: çekirdek 13, üniversite 17, migration 4) |
| JS birim | 79 geçti |
| E2E (seçili) | `lesson_recording_to_library`, `notes_generation_and_jump_to_time`, `knowledge_search_and_ask`, `studio_dashboard_pages`, `studio_os_university`: 5/5 |

**Kapsanan test türleri:**
- **Özellik tabanlı (hypothesis):**
  - gerekli finalin hem yeterli hem minimal olması (300 örnek)
  - GNO'nun sıra ve ağırlık ölçeğinden bağımsız olması ve sınırlar içinde kalması (150)
  - rastgele ders kataloglarında planın ön koşul, sezon ve kredi değişmezleri (120)
  - birim toplama ve enerji tutarlılığı (300)
- **Kesin sayısal kontroller:** dönem ortalaması 1,60 / 2,45; GNO 2,87; gerekli final 53,34.
- **Sandbox:** zaman aşımında süreç öldürülür ve havuz kurtarılır, bellek sınırı uygulanır, izin dışı görev reddedilir.
- **Migration:** checksum sabitliği, modül bazında rollback ve yeniden migration, şema ile spec uyumu (FK'ler dahil).
- **PDF:** Chrome ile üretilen sentetik PDF transkriptin `pdftotext` ile ayrıştırılması.

## 6. Gerçek benchmark
Bu sürümde performans ölçümü gerekmedi; hesaplar milisaniye düzeyinde. Tam E2E ve kaynak ölçümleri V2.0 final adımında yapılır (`ENGINEERING_OS_V2_FINAL_REPORT.md`).

## 7. Güvenlik
- **Erişim:** tüm `/api/os/*` yolları mevcut token veya Studio oturumu ister. Test: `test_os_routes_require_auth`.
- **Hız sınırları:**
  - yeni kategoriler: `compute` (240/dk), `network` (20/dk), `import` (20/dk)
  - mentor/asistan: `model_heavy`
- **Gövde sınırı:** içe aktarma ve transkript yolları için 8 MiB; diğer yollarda 64 KiB aynen kalır.
- **Studio modül betikleri:** başlangıçta oluşturulan dosya adı izin listesinden servis edilir; dizin geçişi 404 verir (test edildi).
- **Bildirimler:** yalnızca `#/…` uygulama içi bağlantı kabul edilir (`javascript:` reddedilir).
- **FTS sorguları:** her terim tırnaklanır; enjeksiyon girdileri test edildi.

## 8. Bilinen sınırlamalar
- **Transkript ayrıştırıcı:** yaygın düzenler için yazıldı. Rakamla biten ders adlarında ("Calculus 2") sütunlar karışabilir; bu yüzden sonuç taslak olarak gösterilir ve onay ister.
- **Planlayıcı:** açgözlü bir yaklaşımdır (en uzun bağımlılık zinciri önce). Optimum garanti etmez; senaryoları karşılaştırmak içindir.
- **Muafiyet ve yatay geçiş:** sonuçlar yalnızca varsayımdır.
- **Ders saati çakışması:** yalnızca ders saatleri girildiyse kontrol edilir.

## 9. Kullanıcı müdahalesi gerektirenler
1. Backend'i yeniden başlatın: `./stop.sh && ./start.sh`. OS veritabanı ilk açılışta oluşur.
2. SymPy ve SciPy `.venv`'e kuruldu. Başka bir makinede `./install.sh` ile kurulur.
3. **MANUAL_REQUIRED:**
   - kendi programınızı, not tablonuzu (yönetmelik maddesiyle) ve transkriptinizi girin
   - içe aktarılan satırları onaylayın
   - bir dönem boyunca sınav planını kullanın

## 10. Geri dönüş
- **Yalnızca bu modül:** `./stop.sh && ./os_db.sh rollback university 0 --yes`. Önce yedek alınır; V1 etkilenmez.
- **Tam geri dönüş:** `./backup.sh --restore backups/20261201_110551_v2-phase0-baseline.tar.gz --yes`.
- **Kod:** `git checkout 22c0215 -- .` (V1.0.0-rc1 durumu; git geçmişi değiştirilmez).
