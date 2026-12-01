# Personal Engineering OS — V2 mimarisi

> Durum: V2.0.0-RC1 ile uygulandı (2026-12-01). Modüller: university, mathlab, robotics, graph, research, hardware, projects, mentor, venture, career, today, assistant. Sürüm planı ve durumlar: `docs/ENGINEERING_OS_ROADMAP.md`.

## 1. İlke: modüler monolit
- **Tek süreç:** tek FastAPI backend (`127.0.0.1:17841`) ve tek Studio (`/studio`).
  - Mikroservis yok: kişisel, tek kullanıcılı, yerel bir sistem için gereksiz karmaşıklık olur.
  - Port, kimlik doğrulama, CSP ve hız sınırları tek yerde kalır.
- **Modül yapısı:** her modül `backend/modules/<ad>/` altında kendi parçalarına sahiptir:
  - `spec.py`: varlık şemaları (Pydantic) ve migration'lar
  - `service.py` / saf hesap dosyaları: deterministik mantık, HTTP bilmez
  - `router.py`: `APIRouter`, yollar `/api/os/<ad>/…`
  - testler: `tests/backend/os/test_<ad>*.py`
  - arayüz: `studio/modules/<ad>.js`, Studio'ya sayfa kaydeder
- **Kayıt (registry):** modüller `backend/modules/__init__.py` içindeki açık listede tanımlıdır (`MODULES`).
  - Otomatik keşif (dizin tarama, dinamik import) bilinçli olarak yoktur.
- **V1.0 dokunulmazlığı:**
  - Çeviri, Whisper, notlar, bilgi motoru ve öğrenme (`backend/*.py`, `data/library.sqlite3`) aynen kalır.
  - Yeni modüller V1 verisini yalnızca servis arayüzlerinden **okur**.

## 2. Veri katmanı
- **Ayrı veritabanı:** `data/engineering_os.sqlite3`. V1 kütüphanesi (`library.sqlite3`) değişmez.
  - Neden: V2'nin herhangi bir modülü geri alınsa bile V1 verisi etkilenmez. Rollback = modül migration'larını geri almak veya dosyayı yedekten dönmek.
- **Migration:** modül başına sürümlü (`module_migrations(module, version, name, checksum, applied_at)`).
  - Her migration'ın `up` ve `down` SQL listesi vardır. Kayıtlı checksum koddakiyle uyuşmazsa başlatma durur; değişmiş migration sessizce geçmez.
  - Bekleyen migration varsa ve DB boş değilse, önce `data/os_backups/` altına SQLite backup API ile tutarlı kopya alınır.
- **Referans bütünlüğü:**
  - `PRAGMA foreign_keys=ON`; modül içi ilişkiler gerçek `FOREIGN KEY` (`ON DELETE CASCADE` / `SET NULL`).
  - Modüller arası ve V1'e bağlar yumuşak referanstır (ör. `lesson_id`); servis katmanında doğrulanır.
  - `integrity()` = `PRAGMA quick_check` + `PRAGMA foreign_key_check`.
- **Varlık motoru (`backend/core/entities.py`):** uzun kuyruktaki varlıklar (risk, FMEA, karar kaydı, kilometre taşı, envanter parçası…) için ortak CRUD, export/import, audit ve arama.
  - Tablo düzeni: `id`, referans sütunları (FK), `title`, `data` (JSON, `json_valid` CHECK), `provenance`, `created_at`, `updated_at`.
  - Doğrulama Pydantic modeliyle yapılır. Studio formları aynı modelin JSON şemasından üretilir.
  - Hesaplamanın üzerinde çalıştığı veriler (ders denemeleri ve notlar, kavram ilişkileri, makale sayfaları) kendi ilişkisel tablolarındadır.
- **Kaynak etiketi (`provenance`):** her kayıtta bulunur.
  - Değerler: `user` (kullanıcı girdi), `source` (kaynak belgeyle desteklenen), `imported` (içe aktarıldı, kullanıcı onayı bekleyebilir), `model` (LLM önerisi, doğrulanmadı), `computed` (deterministik hesap), `scenario` (tahmin ve senaryo; resmi değil).
  - Arayüz bu etiketi her yerde gösterir.

## 3. Ortak bileşenler (`backend/core/`)
| Bileşen | Dosya | Görev |
|---|---|---|
| OS veritabanı ve migration | `db.py` | Bağlantı, kilit, migration, rollback, bütünlük, migration öncesi yedek |
| Varlık motoru | `entities.py` | CRUD, export/import (`ult-os-export/1`), arama indeksi, audit |
| Modül kaydı | `registry.py` | `ModuleSpec`: ad, sürüm, migration'lar, varlıklar, router, Studio betiği |
| Olay yolu | `events.py` | Süreç içi yayınla/abone ol; olaylar `events` tablosunda (sınırlı saklama) |
| Bildirim merkezi | `events.py` | `notifications` (seviye, modül, bağlantı, okundu) |
| Audit log | `audit.py` | Kim (token/studio), hangi modül, işlem, varlık. İçerik ve token yazılmaz |
| Hata raporlama | `audit.py` | Beklenmeyen hatalar parmak iziyle gruplanır (yol, tür, kısa mesaj) |
| Birleşik arama | `search.py` | OS FTS5 indeksi ve V1 transkript/belge FTS sonuçları |
| Kaynak yöneticisi | `resources.py` | Hesap yuvaları (CPU), Ollama kapısı (mevcut `PriorityGate`), GPU durumu, anlık görünüm |
| Yalıtılmış hesap | `sandbox.py`, `sandbox_worker.py` | Ayrı süreç, `python -I`, rlimit (bellek/CPU/dosya), zaman aşımı, `nice`, oturum grubu, izin listeli görevler |
| LLM yardımcısı | `llm.py` | JSON şemalı qwen3 çağrısı, öncelik (etkileşimli < canlı altyazı), işaretli çıktı |
| Birimler | `units.py` | Boyut analizi (SI + bit + para birimi), dönüşüm ve uyuşmazlık hatası |

### Kaynak ve öncelik
- **Canlı altyazı her zaman önde:**
  - Ollama çağrıları mevcut `PriorityGate` üzerinden gider. Öncelik sırası: canlı (0), etkileşimli (10), arka plan (20).
  - Arka plan önalımlıdır.
- **Deterministik ağır hesaplar** (SymPy, SciPy, simülasyon) GPU kullanmaz ve ayrı işçi süreçte (`nice 10`) çalışır.
  - Varsayılan tek hesap yuvası: kontrolsüz paralellik yok.
  - Her görevin zaman aşımı ve bellek sınırı vardır.
- **ROS 2 ve Gazebo** yalnızca kullanıcı başlatınca, ayrı süreç grubunda ve süre sınırıyla çalışır.
  - Ayrı `ROS_DOMAIN_ID`; keşif yalnızca localhost (`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`).

## 4. Güvenlik modeli (V1.0'dan devralınan + yeni)
- **Kimlik doğrulama değişmedi:** tüm `/api/os/*` yolları `SecurityMiddleware` arkasında. Erişim token'la (eklenti) veya Studio oturumuyla (çerez + `X-ULT-Studio` + kendi origin).
- **Hız sınırları:** yeni kategoriler:
  - `compute`: hesap ve simülasyon
  - `model_heavy`: mentor, asistan, araştırma özetleri
  - `network`: isteğe bağlı akademik metadata adaptörleri
  - `import`: içe aktarma
- **Güvenli ifade işleme:**
  - Kullanıcı ifadeleri kendi yazdığımız ayrıştırıcıyla (`mathlab/parser.py`) izin listeli bir AST'ye çevrilir.
  - `eval`, `exec`, `sympify` ve `parse_expr` **kullanılmaz**. İşçi süreç yalnızca bu JSON AST'yi alır.
- **Kod çalıştırma:**
  - LLM'nin ürettiği kod otomatik çalıştırılmaz.
  - Kullanıcının kendi kodu ancak açık eylemle, tek kullanımlık işçide çalışır. Koşullar: rlimit, zaman aşımı, geçici dizin, audit hook (soket, alt süreç, `exec`, `ctypes` engelli).
  - **Bilinen sınır:** bu makinede ayrıcalıksız ağ ad alanı (userns) AppArmor tarafından kapalı (`unshare -rn` başarısız). Audit hook bir güvenlik sınırı değil, savunma katmanıdır. Raporlarda böyle yazılır.
- **Dosya okuma (mentor kod analizi, içe aktarma):**
  - Yalnızca kullanıcının açıkça verdiği yol okunur; sembolik bağlantı kaçışı yok, boyut ve dosya sayısı sınırlı.
  - Gizli dosyalar (`.env`, anahtarlar, token) okunmaz.
  - İçerik güvenilmeyen veridir: prompt'larda veri olarak işaretlenir.
- **Dış ağ:**
  - Akademik metadata adaptörleri (Crossref, OpenAlex, arXiv) varsayılan olarak kapalıdır.
  - Kullanıcı açarsa gönderilecek sorgu önce gösterilir. Kişisel veri ve token gönderilmez; oran sınırlarına uyulur.

## 5. Studio (V2)
- **Dosyalar:** `studio/app.js` ortak çekirdek (V1 sayfaları dahil) ve `window.Studio` API'si. `studio/modules/*.js` modül sayfaları.
- **Sunum:** `/studio/modules/<ad>.js` dosyaları başlangıçta oluşturulan izin listesinden servis edilir (dizin geçişi yok). CSP aynı (`script-src 'self'`, satır içi betik ve stil yok).
- **Formlar:** şemadan üretilen genel CRUD formları. Hesap sayfaları modüle özeldir.
- **Gösterim:**
  - Grafikler yerel SVG ile çizilir.
  - Matematik MathML ile gösterilir; SymPy MathML çıktısı izin listesiyle DOM'a çevrilir. LaTeX metni kopyalanabilir.
- **22 bölüm** (V2.0):
  - Bugün, Eğitim merkezi, Üniversite, Sınav merkezi, Matematik laboratuvarı, Robotik laboratuvarı
  - Bilgi kütüphanesi, Bilgi grafiği, Akademik araştırma, Mühendislik mentoru, Donanım envanteri, Proje merkezi
  - Girişimcilik, Kariyer, Portföy, AI asistan, Günlük görevler
  - Sistem kaynakları, İş kuyruğu, Güvenlik, Ayarlar, Yedekleme

## 6. Doğruluk ilkeleri
- **Sayısal doğruluk:** tek otorite deterministik koddur: not hesabı, GPA, finans, mühendislik hesapları, SymPy/SciPy. LLM yalnızca açıklama yazar ve çıktısı `model` etiketlidir.
- **Bağımsız doğrulama:** mümkün olan her hesapta zorunludur:
  - sembolik çözümün yerine koyma kontrolü
  - sayısal çözümle karşılaştırma
  - başlangıç koşulu ve birim/boyut kontrolü
- **Resmi olmayan sonuçlar:** üniversite yönetmeliği, muafiyet ve yatay geçiş sonuçları "senaryo" olarak etiketlenir. Kaynak belgesi olmayan kural "kaynağı yok" olarak işaretlenir.
- **Kariyer ve yetkinlik:** puanlar kanıta dayalı "tahmin" olarak gösterilir. Sertifika veya yeterlilik iddiası yoktur.

## 7. Test katmanları
- **Birim ve özellik tabanlı (hypothesis):**
  - not, GPA ve finans hesapları
  - birimler
  - ayrıştırıcı (bulanık girdi testleri)
  - planlayıcı (ön koşul ve kredi sınırı değişmezleri)
- **Matematik:** bilinen analitik çözümler ve SciPy sayısal referansları.
- **Entegrasyon:** API, migration, rollback ve yedek; güvenlik testleri (yetkisiz erişim, XSS ve enjeksiyon girdileri, dizin geçişi, kaynak tükenmesi).
- **Simülasyon:** deterministik tohumla senaryo metrikleri. ROS 2 çalışma alanı derleme ve başlatma testleri ayrı işaretlidir.
- **Tarayıcı E2E:** Studio V2 sayfaları; CSP ihlali ve konsol hatası olmamalı.
- **Gerçek model (`-m live`):** mentor, asistan ve araştırma çağrıları.
- **Raporlama:** gerçek, mock ve sentetik veri raporlarda ayrı gösterilir.
