# V1.4.0 — Personal Knowledge Graph

**Durum:** IMPLEMENTED, otomatik testli. Gerçek ders notlarınızla kullanım ve ilişki doğruluğunun insan değerlendirmesi **MANUAL_REQUIRED**.
**Tarih:** 2026-12-01.
**Test verisi:** derslerin transkript ve not içerikleri sentetiktir.

## 1. Tamamlanan özellikler
- **Kavram kaydı.** Her kavram şunları taşır:
  - Türkçe ad, İngilizce karşılık, eş adlar, Türkçe açıklama, alan
  - formüller, algoritmalar, ilgili projeler (ada göre)
  - öğrenme durumu: bilmiyorum / öğreniyorum / biliyorum
  - **kaynak kanıtları:** ders, belge, makale, not; zaman damgası, sayfa, alıntı, V1 etiketi
- **İlişki türleri:** `prerequisite_of`, `related_to`, `derived_from`, `implements`, `used_in`, `alternative_to`, `depends_on`, `contradicts`, `example_of`.
  - Kendine bağlanma reddedilir. Aynı (kaynak, hedef, tür) üçlüsü iki kez eklenemez (benzersiz indeks).
- **Köken ve onay ayrı tutulur:**
  - **Köken:**
    - `source`: iki kavram aynı ders veya belge pasajında birlikte geçer; kanıt saklanır.
    - `model`: qwen3 tahmini.
    - `imported`: başlangıç paketi.
    - `user`: kullanıcı ekledi.
  - **Durum:** `proposed` → kullanıcı `confirmed` / `rejected`. Model ya da kaynak, ilişkiyi kendiliğinden onaylayamaz.
- **Ders notlarından çıkarım:**
  - Yalnızca V1 notlarının **SOURCE_EXTRACTED / SOURCE_PARAPHRASED** maddeleri kavram olur. AI_EXPLANATION ve UNVERIFIED maddeler alınmaz.
  - Kanıt bilgisi: ders kimliği, zaman, alıntı, etiket.
  - Formül, yalnızca alıntısı kavram adını içeriyorsa kavrama bağlanır.
  - Derste "ön koşul" olarak geçen ve mevcut bir kavram adını içeren madde, kanıtlı **önerilen** ilişki olur.
- **Ön koşul döngüleri:** Tarjan ile bulunur ve grafikte kırmızı gösterilir. Döngü varken öğrenme yolu çıkarılmaz; kullanıcı bir ilişkiyi reddederek döngüyü çözer.
- **Kişisel öğrenme yolu:**
  - Hedef kavramın tüm geçişli ön koşulları topolojik sırayla listelenir (Kahn).
  - "Biliyorum" işaretli kavramlar atlanır. Her adımda hangi kavram için gerektiği yazar.
  - Onaylanmamış ilişkiler uyarı olarak listelenir.
- **Model önerisi:**
  - qwen3 yalnızca verilen kavram listesi içinde ilişki önerir. Listede olmayan kavram ve geçersiz tür reddedilir.
  - Kavram adları prompt'a veri olarak girer.
- **Öğrenme kanıtı:** V1 kartları ve tekrar geçmişi (son tekrar tarihi), Matematik laboratuvarı problemleri ve sınav konuları ad eşleşmesiyle sayılır.
- **Başlangıç paketi:** yönergedeki zincir: lineer cebir, olasılık → Kalman → EKF → sensör füzyonu → lokalizasyon.
  - Hepsi "önerildi" durumundadır.
  - Farmerbot gibi projeleri kullanıcı ekler.
- **Studio (Bilgi grafiği):**
  - Yerel SVG ile katmanlı yerleşim: ön koşul derinliği sütun olur.
  - Kesikli çizgi onaysız ilişkiyi, kırmızı çerçeve döngüyü, renk öğrenme durumunu gösterir.
  - Kavram panelinde: kanıt tablosu (derse zaman bağlantısı), ilişkileri onaylama ve reddetme, öğrenme yolu, kavram arama.

## 2. Mimari kararlar
- **Depolama:** SQLite üzerinde iki tablo (`kg_concepts`, `kg_relations`, iki FK). Ayrı grafik veri tabanı kurulmadı. Kişisel ölçekte yeterli, ayrıca yedek ve geri alma aynı altyapıdan.
- **Kaynak etiketi:** deterministik kontroldür; iki adın da pasajda harfiyen geçmesi gerekir. İlişkinin *türü* yine de kullanıcı onayı ister, çünkü birlikte geçmek ön koşul olduğunu kanıtlamaz.

## 3. Dosyalar
- **Eklenen:** `backend/modules/graph/` (spec, service, router, module), `studio/modules/graph.js`, `tests/backend/eos/test_graph.py`.
- **Değişen:** `studio/app.css` (grafik stilleri), `index.html`, `catalog.py`, `migration_checksums.json`, `backend/core/bootstrap.py` (birleşik arama sonuç türü düzeltmesi).

## 4. Veritabanı
`graph` v1:
- `kg_concepts`: başlıkta küçük harfe duyarsız benzersiz indeks
- `kg_relations`: `source_id` ve `target_id` CASCADE; (kaynak, hedef, tür) benzersiz indeksi

## 5. Testler
**`test_graph.py`:** 4 test geçti.
- notlardan yalnızca doğrulanmış maddeler; idempotent çıkarım
- model önerilerinin etiketlenmesi ve onaylanmaması; listede olmayan kavramın reddi
- döngü tespiti, yolun engellenmesi ve ret ile çözülmesi
- öğrenme yolu sırası, bilinenlerin atlanması, kendine bağlanma reddi, komşuluk alt grafiği
- başlangıç paketi uyarıları, arama

**E2E `studio_os_labs`:** grafik sayfasında ≥ 6 SVG düğümü, düğüme tıklayınca kanıt paneli, 390 px'te yatay taşma yok.

## 6. Ölçüm
Bu sürümde performans açısından kritik iş yok; grafik yerleşimi istemcide çiziliyor. İlişki doğruluğunun insan etiketli ölçümü yapılmadı: **MANUAL_REQUIRED**.

## 7. Güvenlik
- Kavram ve ilişki metinleri `textContent` ile çizilir, SVG `createElementNS` ile kurulur; satır içi stil yok (CSP).
- Model çıktısındaki kavram adları yalnızca mevcut kayıtlarla eşleşirse kullanılır.

## 8. Bilinen sınırlamalar
- **Ad eşleşmesi:** Türkçe kavram adı ile İngilizce transkript arasında birlikte geçme kanıtı için kavramın `name_en` alanı dolu olmalıdır.
- **Grafik yerleşimi:** basit katmanlı yerleşim; çok büyük grafiklerde (yüzlerce düğüm) okunabilirlik düşer. Komşuluk görünümü kullanılmalıdır.

## 9. Kullanıcı müdahalesi
- **MANUAL_REQUIRED:**
  - Gerçek ders notlarınızla "Ders notlarından kavram çıkar" çalıştırın.
  - Önerilen ilişkileri gözden geçirip onaylayın veya reddedin.
  - Örnek bir hedef için öğrenme yolunu değerlendirin.

## 10. Geri dönüş
`./stop.sh && ./os_db.sh rollback graph 0 --yes`. Önce yedek alınır; diğer modüller etkilenmez.
