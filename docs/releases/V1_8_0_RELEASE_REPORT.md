# V1.8.0 — Engineering Entrepreneurship Lab

**Durum:** IMPLEMENTED, otomatik testli. Gerçek bir problem ve ürün fikriyle kullanım **MANUAL_REQUIRED**.
**Tarih:** 2026-12-01.
**Test verisi:** testlerdeki problem, ürün, BOM, fiyat ve kur değerleri **sentetiktir**. Gerçek pazar verisi değildir ve hiçbir yerden çekilmedi.

## 1. Tamamlanan özellikler
- **Problem yönetimi** (`problem`):
  - sektör, problem tanımı, müşteri, mevcut çözüm
  - problemin maliyeti (tutar, para birimi, dönem, durum etiketi), sıklık
  - operasyonel gereksinimler, teknik kısıtlar, güvenlik gereksinimleri, ölçülebilir başarı ölçütleri (metrik, hedef, birim)
- **Kanıt ve kaynaklar** (`source`): referans (URL ya da künye; yalnızca metin olarak saklanır, hiç açılmaz), tür (görüşme, rapor, makale, istatistik…), tarih, doğrulama durumu.
- **Pazar ve araştırma verileri** (`datapoint`): değer, birim, tarih, kaynak; durum `verified` / `assumption` / `model`.
  - **`verified` yalnızca kaynakla kaydedilebilir.** Doğrulama kuralı Pydantic'te; kaynaksız istek 422 alır.
  - Problem görünümü durum sayılarını ve "doğrulanmamış veri gerçek pazar verisi değildir" uyarısını gösterir.
- **Ürün geliştirme** (`product`):
  - problem-çözüm uyumu, teknik fizibilite, alternatif çözüm karşılaştırması
  - mevcut donanımla prototip ve eksik donanım (envanterle ada göre yumuşak bağ)
  - MVP gereksinimleri, simülasyon planı, saha doğrulama planı
  - geliştirme ve yıllık bakım maliyeti (durum etiketli)
- **BOM** (`bom`): adet × birim fiyat, para birimi, tedarikçi, sahip olunan / alınacak, fiyat durumu (doğrulanmış fiyat için kaynak zorunlu).
  - BOM toplamı: farklı para birimleri kur girilmeden toplanmaz.
- **Risk analizi** (`risk`): kategori, olasılık ve etki (1–5).
  - Skor = olasılık × etki. Düzey: ≥ 15 yüksek, 8–14 orta, < 8 düşük.
- **Deterministik finans motoru** (`backend/modules/venture/finance.py`, tamamen `Decimal`, LLM yok):
  - birim ekonomisi: brüt kâr ve marj, birim katkı, katkı payı oranı
  - başabaş: aylık adet ve ciro; birim katkı ≤ 0 ise "başabaş yok"
  - sabit ve değişken maliyet ayrımı
  - aylık nakit akışı: ilk yatırım (0. ay) ve doğrusal büyüme (ramp-up)
  - ROI, geri ödeme süresi (ay içi doğrusal), NPV (aylık iskonto)
  - IRR: ızgarayla kök aralığı ve ikiye bölme; birden fazla işaret değişiminde uyarı
  - TCO: satın alma + işletme + bakım; yıllık artış ve iskonto isteğe bağlı
  - duyarlılık (tornado): her girdi tek tek ±%X
  - kötü, temel ve iyi senaryolar (çarpanlarla; kullanıcı özelleştirebilir)
- **Para birimi güvenliği:**
  - Her model tek para birimindedir. Başka para birimindeki girdi `DimensionError` → HTTP 422 `dimension_mismatch` alır.
  - Dönüşüm yalnızca kullanıcının girdiği kurla yapılır. Kur **tarih ve kaynakla** verilmelidir ve varsayımlar listesinde görünür.
- **Her sonuç şunları içerir:**
  - formüller
  - varsayımlar ve durum etiketleri (doğrulanmış / varsayım / model önerisi)
  - uyarılar
  - "senaryodur, yatırım tavsiyesi değildir" notu
- **Model yardımcısı** (`POST /questions`, isteğe bağlı):
  - qwen3 yalnızca müşteriye veya uzmana sorulacak soruları ve doğrulanması gereken varsayımları önerir; çıktı `model` etiketlidir.
  - **Sayı üretmez ve finansal modele değer yazmaz.** Problem metni veri olarak sarılır.
  - Ağ, satış ve müşteri iletişimi yoktur.
- **Studio (Girişimcilik)**, 5 sekme:
  - **Problemler:** kayıt, veri noktaları (durum etiketleri), kaynaklar, model soruları
  - **Ürün geliştirme:** ayrıntılar, BOM toplamı (kur), risk matrisi
  - **Finansal model:** her girdi için durum seçimi; NPV, IRR, ROI ve geri ödeme kartları; nakit akışı SVG grafiği; aylık tablo, formüller, varsayımlar
  - **Senaryolar:** kötü/temel/iyi tablosu, tornado çubukları, TCO
  - **Kayıtlar:** kayıtlı modeller (yeniden çalıştırma ve özet), tüm veri ve kaynaklar

## 2. Mimari kararlar
- **Finans motoru saf modüldür:** HTTP ve veritabanı bilmez; doğrudan özellik tabanlı testlerle sınanır. Hesaplar hafif olduğu için API sürecinde çalışır (sandbox gerekmez).
- **Para birimi kontrolü:** çekirdek `units.py` içindeki `DimensionError` kullanılır, böylece mevcut 422 eşlemesi aynen işler. Otomatik kur çekme yok, çünkü ağ ve veri kaynağı doğrulanamaz.
- **Varsayım etiketleri:** kayıtlı verilerde Pydantic doğrulamasıyla, finans girdilerinde `labels` alanıyla taşınır. Etiket verilmeyen girdi "varsayım" sayılır.
- **NPV sözleşmesi:** ay sonu nakit akışı; aylık oran = (1 + yıllık)^(1/12) − 1. Vergi, işletme sermayesi ve finansman modellenmez; formül listesinde yazar.

## 3. Eklenen ve değişen dosyalar
- **Eklenen:**
  - `backend/modules/venture/` (`finance.py`, `spec.py`, `router.py`, `module.py`)
  - `studio/modules/venture.js`
  - `tests/backend/eos/test_venture.py`
  - bu rapor
- **Değişen (ortak, küçük):**
  - `backend/modules/catalog.py` (VENTURE)
  - `studio/index.html` ("Proje ve kariyer" grubunda menü ve betik)
  - `tests/backend/eos/migration_checksums.json` (`venture` anahtarı)

## 4. Veritabanı değişiklikleri
`venture` v1, 7 tablo:
- `vc_problems`
- `vc_sources` (problem → CASCADE)
- `vc_datapoints` (problem → CASCADE, kaynak → SET NULL)
- `vc_products` (problem → SET NULL)
- `vc_bom`, `vc_risks` (ürün → CASCADE)
- `vc_models` (ürün → SET NULL)

Geri alma (down) SQL'i tanımlı. Migration ve geri alma döngüsü `test_migration_golden.py` ile sınanır.

## 5. Test sonuçları (2026-12-01, gerçek çalıştırma)
| Grup | Sonuç |
|---|---|
| `tests/backend/eos/test_venture.py` | **11/11 geçti** |
| `test_venture.py` + `test_migration_golden.py` | 15/15 geçti |
| Tüm backend paketi (o anda depodaki diğer modüllerle birlikte) | 309 geçti, 1 atlandı (ROS; yalnızca `ULT_ROS_TESTS=1` ile) |
| Studio duman testi (geçici backend :17898, geçici veri dizini, başsız Chrome) | 8 rota; 0 konsol hatası, 0 CSP ihlali, 0 HTTP ≥ 400; hesap → nakit akışı grafiği (2 seri), tornado (6 çubuk), TCO; 390 px'te yatay taşma yok |

**Kapsanan doğrulamalar:**
- **Elle hesaplanmış referanslar:**
  - birim katkı 500, başabaş 40 adet ve 40.000 ciro
  - büyümeli 36 ay: 3355 adet, ciro 3.355.000, kümülatif 657.500
  - geri ödeme 2,5 ay, ROI 3,8
  - NPV, elle yazılmış iskonto formülüyle karşılaştırıldı
  - IRR(−1000, +1100) = aylık %10
  - TCO 14.500 ve artışlı 14.965
  - BOM 2×150 TRY + 10 USD×40 = 700 TRY
- **Özellik tabanlı (hypothesis):**
  - başabaş cirosu = sabit gider / katkı oranı = adet × fiyat; kümülatif nakit = −yatırım + Σ net (tam Decimal eşitliği)
  - NPV(0) = Σ akış (Decimal hassasiyeti içinde), 250 örnek
  - IRR'de NPV ≈ 0 (120 örnek)
  - kâr için duyarlılık salınımı simetrik (120 örnek)
  - girdiler monoton olduğunda kötü ≤ temel ≤ iyi (150 örnek)
- **API:** etiketler, formüller ve not; para birimi uyuşmazlığı → 422 `dimension_mismatch`; kaynaksız kur, negatif gider ve kaynaksız "doğrulanmış" veri → 422; risk matrisi sırası; kayıtlı model çalıştırma ve özet; modül export/import.
- **Model yardımcısı (sahte model):** çıktı `model` etiketli; finansal model kayıtları değişmedi; kullanıcı metni `<problem>` içinde, `<` nötrleştirilmiş.

**Testte bulunup düzeltilen hata:**
- **IRR kök aralığı:** ikiye bölme önce sabit uç noktalarla kuruluyordu. İki IRR'li akışta ([−100, 230, −132]; kökler aylık %10 ve %20) ve çok yüksek getirili akışta kök bulunamıyordu. Kök aralığı artık geniş bir ızgarada aranıyor.
- **Studio:** sayı kutuları durum seçicisi yüzünden sıfır genişliğe sıkışıyordu. Esnek genişlik verildi ve ekran görüntüsüyle doğrulandı.

## 6. Gerçek ölçüm (bu makine, yük ortalaması ≈ 15, başka iş yükleri çalışırken)
| İşlem | Medyan / en kötü (ms) |
|---|---|
| Tam model, 36 ay (NPV + IRR dahil) | 2,8 / 3,8 |
| Tam model, 240 ay | 16,8 / 20,0 |
| Duyarlılık (6 girdi × 2), 36 ay | 3,0 / 3,2 |
| Kötü/temel/iyi senaryolar, 36 ay | 7,3 / 7,8 |

Gerçek pazar verisiyle doğruluk ölçülemez: bu modül veri üretmez.

## 7. Güvenlik
- **Hız sınırı ve gövde:**
  - `POST /api/os/venture/calc/*` → `compute` kategorisi (240/dk)
  - Varlık uçları ortak CRUD altyapısını kullanır; gövde sınırı 64 KiB.
- **İçerik ve dış etkileşim:**
  - Model çıktısı ve kullanıcı metni Studio'da yalnızca `textContent` ile gösterilir.
  - Kaynak referansları hiçbir zaman açılmaz ya da indirilmez.
  - Ağ çağrısı yok; satış, e-posta veya müşteri iletişimi yok.
- **Etiket koruması:** API çağrıcısı `computed` ya da `model` kökeni iddia edemez (çekirdek kuralı). "Doğrulanmış" etiketi kaynak olmadan reddedilir.
- **Açık nokta:** `POST /api/os/venture/questions` (model) şu an hiçbir hız sınırı kategorisinde değil (§8).

## 8. Bilinen sınırlamalar
- **Kapsam dışı:** vergi, enflasyon (TCO'daki artış oranı dışında), işletme sermayesi, finansman ve kur riski modellenmez.
- **Modelin yapısı:** nakit akışı tek ürün ve tek fiyatlıdır; büyüme doğrusaldır.
- **IRR:** birden fazla işaret değişiminde birden çok IRR olabilir. En düşük oranlı kök verilir ve uyarı gösterilir.
- **Senaryolar:** varsayılan kötü/iyi çarpanları kural tabanlı örnektir; olasılık değildir.
- **Çekirdek ihtiyacı:** `/questions` uç noktasının `model_heavy` hız sınırına eklenmesi gerekir (`backend/studio.py::RATE_RULES`).
- **Studio:** sayfa yüklenmeden hızlıca hash değiştirilirse önceki sayfanın geç biten isteği yeni sayfanın üzerine çizilebiliyor. Bu V1'den beri var olan genel bir yönlendirici yarışıdır, bu modüle özgü değildir.

## 9. Kullanıcı müdahalesi gerektirenler (MANUAL_REQUIRED)
1. Gerçek bir problemi (ör. Farmerbot için tarla senaryosu) kaynaklarıyla girip verileri doğrulanmış ve varsayım olarak ayırın.
2. Gerçek BOM fiyatlarını teklif kaynağıyla girin. Kur kullanacaksanız tarih ve kaynağını yazın.
3. Model soru önerisini gerçek qwen3 ile deneyin (testlerde sahte model kullanıldı).
4. Finansal sonuçları bağımsız bir tabloyla (ör. elle hesap) en az bir kez karşılaştırın.

## 10. Geri dönüş
- **Modül tabloları:** `./stop.sh && ./os_db.sh rollback venture 0 --yes`. Önce OS veritabanı yedeği alınır; diğer modüller ve V1 etkilenmez.
- **Kod:** `catalog.py` içinden `VENTURE` satırları ve `index.html` içinden menü ve betik satırı çıkarılarak modül devre dışı bırakılır.
