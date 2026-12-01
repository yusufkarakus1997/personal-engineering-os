# V1.7.0 — Hardware and Project Management

**Durum:** IMPLEMENTED, otomatik testli. Gerçek envanter ve projelerle kullanım **MANUAL_REQUIRED**.
**Tarih:** 2026-12-01.
**Test verisi:** sentetiktir (Farmerbot ve EnergyGuard adları yalnızca örnektir).

## 1. Tamamlanan özellikler
- **Donanım envanteri** (`hardware`):
  - **Kayıt alanları:**
    - 16 kategori: SBC, mikrodenetleyici, GPU, LiDAR, kamera, IMU, GPS, motor, sürücü, batarya, güç kaynağı, haberleşme, mekanik ve diğerleri
    - üretici, model, adet, özellikler
    - gerilim aralığı, mantık seviyesi, akım, arayüzler, boyut, ağırlık
    - maliyet (para birimi), durum, konum, veri sayfası, projeler, bilinen sorunlar
  - **Envanter değeri:** para birimi başına ayrı toplanır, kur dönüşümü yapılmaz.
  - **CSV:** dışa ve içe aktarma. İçe aktarmada tüm satırlar önce doğrulanır; tek hata varsa hiçbir satır eklenmez.
  - **Veri sayfası PDF'i:** V1 bilgi kütüphanesine eklenir; aranabilir ve soru-cevapta kullanılabilir.
  - **Donanıma hiçbir komut gönderilmez:** yalnızca envanterdir.
- **Robot mühendislik hesaplayıcıları** (birim kontrollü):
  - **Hesaplayıcılar:**
    - motor torku ve eğim çıkma (güvenlik katsayısı, motor yeterliliği)
    - kayma riski (çekiş payı, en büyük eğim)
    - statik devrilme (yanal ve boyuna açılar, açı payı)
    - haberleşme bant genişliği, veri depolama, işlemci yükü
    - sensör ve kart uyumluluğu (mantık seviyesi, arayüz, hat akımı)
    - batarya süresi ve güç bütçesi (V1.2'den)
  - **Sonuç yapısı:** her sonuçta formül, varsayım ve sınırlama, bağımsız çapraz kontrol bulunur.
  - **Tasarım riski kontrolleri** doğrulamadan ayrıdır: bulunan risk bir tasarım bulgusudur, hesap hatası değildir. Hepsinde "fiziksel doğrulama olmadan güvenli kabul edilemez" notu var.
- **Proje merkezi** (`projects`):
  - **Kayıt türleri:**
    - proje: hedefler; `repo_path` yalnızca metin, dosyalar taranmaz
    - gereksinim (kod, tür, öncelik, doğrulama yöntemi), mimari, BOM (envanter bağlantısı)
    - kilometre taşı, test planı ve sonuç (simülasyon / tezgâh / saha)
    - risk kaydı, FMEA, karar kaydı (ADR), teknik borç, haftalık ilerleme (kendi ve AI destekli saat ayrı), sürüm
  - **Gösterge paneli** (deterministik):
    - **Gereksinim izlenebilirliği:** son sonucu "geçti" olan teste bağlı gereksinim. Yalnızca simülasyonla doğrulananlar ayrıca işaretlenir.
    - **Risk:** ısı haritası (yalnızca açık riskler, olasılık × etki).
    - **FMEA:** RPN = S×O×D; şiddeti ≥ 9 olanlar ayrıca listelenir.
    - **BOM:** toplam ve alınacaklar para birimine göre; envanterle adet ve arıza uyumsuzlukları.
    - **Takvim:** gecikmiş kilometre taşları.
    - **Uyarı:** "Simülasyon sonuçları donanım güvenlik sertifikası değildir."

## 2. Mimari kararlar
- **İki modül:** `hardware` ve `projects`. BOM, envantere yumuşak referansla bağlanır.
- **Hesaplayıcı altyapısı:** V1.2 hesaplayıcılarıyla aynı (`R`, `qin`). `kind="risk"` tasarım bulgularını doğrulamadan ayırır.

## 3. Dosyalar
- `backend/modules/hardware/` (spec, robotcalc, router, module)
- `backend/modules/projects/` (spec, router, module)
- `studio/modules/hardware.js`: Donanım envanteri ve Proje merkezi sayfaları
- `tests/backend/eos/test_hardware_projects.py`
- `backend/modules/mathlab/eng.py`: risk kontrolleri

## 4. Veritabanı
- `hardware` v1: `hw_items`
- `projects` v1: `pm_projects` ve 12 alt tablo (proje → CASCADE)

## 5. Testler
**`test_hardware_projects.py`:** 7 test geçti.
- tork el hesabı ve motor yeterliliği riski
- kayma, devrilme ve uyumluluk bulguları
- özellik tabanlı tork monotonluğu (eğim ↑ → tork ↑, kütle ×2 → tork ×2)
- bant genişliği ve depolama birimleri
- CSV gidiş-dönüş ve hatalı dosyanın tamamen reddi; para birimine göre envanter değeri
- veri sayfasının aranabilir olması (Chrome ile üretilen sentetik PDF)
- proje paneli: izlenebilirlik, ısı haritası, FMEA RPN, BOM ve envanter uyumsuzluğu, gecikme, CASCADE

**E2E `studio_os_work`:** donanım ve proje sekmeleri, hesaplama.

## 6. Ölçüm
Hesaplar milisaniyenin altında; performans açısından kritik iş yok. Gerçek kullanım ölçümü: **MANUAL_REQUIRED**.

## 7. Güvenlik
- **CSV ve veri sayfası:** gövde ve hız sınırları (`import` kategorisi, 8 MiB).
- **Para birimleri:** asla karıştırılmaz.
- **Dosya sistemi:** proje klasörlerine dokunulmaz.

## 8. Bilinen sınırlamalar
- **Hesaplayıcılar:** statik ve basitleştirilmiş modeller kullanır (devrilmede dinamik etkiler, kaymada zemin değişkenliği yok).
- **Bağımlılık:** BOM ve envanter eşleşmesi kullanıcının `item_id` girmesine bağlıdır.

## 9. Kullanıcı müdahalesi
**MANUAL_REQUIRED:**
- envanterinizi CSV ile aktarın
- bir gerçek proje (ör. Farmerbot) için gereksinim, test, risk ve FMEA kaydı tutun
- hesapları gerçek ölçümlerle karşılaştırın

## 10. Geri dönüş
`./stop.sh && ./os_db.sh rollback projects 0 --yes && ./os_db.sh rollback hardware 0 --yes`.
