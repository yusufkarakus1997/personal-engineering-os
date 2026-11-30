# V1.1+ modülleri — mimari taslak ve geliştirme planı (kod YOK)

**Durum: PLANNED.** V1.0 final olmadan geliştirilmeyecek (kullanıcı talimatı). Kısa liste: `docs/FUTURE_ROADMAP.md`.

## Ortak ilkeler (V1.0'dan devralınır)
- **Yerellik:** tamamen yerel; ağ yalnızca kullanıcı açıkça isterse (ör. makale PDF'i indirme). Ücretli API yok.
- **Altyapı:** tek backend (FastAPI, 127.0.0.1), tek kütüphane DB (`data/library.sqlite3`, sürümlü migration), Studio'da yeni bölümler. Kimlik doğrulama, CSP ve hız sınırları aynı kalır.
- **Model çıktısı:**
  - Etiketli: kaynaktan / AI açıklaması / doğrulanmadı.
  - Kaynak gösterilemeyen içerik "bilgi" olarak sunulmaz.
- **GPU paylaşımı:** her modül `PriorityGate` üzerinden. Canlı altyazı > etkileşimli > arka plan; arka plan önalımlı ve checkpoint'li.
- **Ölçüm:** her modülün ölçülebilir kabul kriteri ve gerçek ortamda MANUAL_REQUIRED listesi olur.

## V1.1 Üniversite ve mezuniyet asistanı
- **Veri:** `courses_uni` (dönem, kredi), `assessments` (sınav/ödev, tarih, ağırlık), `study_plan_items`. Takvim içe aktarma: `.ics` dosyası (yerel), ağ yok.
- **Mantık:** sınav tarihlerinden geriye doğru çalışma planı. FSRS kart yükü ve ders notları ile birleşik günlük plan (mevcut `/api/study/plan` genişletilir).
- **Kabul:**
  - Planın kart ve konularla bağlantısı test edilmiş olmalı.
  - Saat dilimi ve tarih geçişi testleri.
  - Gerçek dönem verisiyle 2 hafta kullanım (MANUAL).

## V1.2 Matematik laboratuvarı
- **Bileşenler:** SymPy (`.venv`'e, onayla) ile sembolik çözüm + NumPy ile sayısal doğrulama; LaTeX çıktı. LLM yalnızca adım açıklaması yazar.
- **Kural:** doğruluk sembolik ve sayısal kontrolle sağlanır. Model sonucu "doğrulanmış" etiketi alamaz.
- **Kabul:** diferansiyel denklem, lineer cebir ve kinematik türetmelerinden oluşan 100 problemlik set; sembolik ve sayısal eşleşme oranı ölçülür.

## V1.3 ROS 2 ve Gazebo uygulama laboratuvarı
- **Bileşenler:**
  - Ders notlarından paket iskeleti (ament_python/cmake), launch dosyaları, görev listesi üretimi.
  - Çalıştırma yalnızca kullanıcının çalışma alanında ve **kullanıcı onayıyla**: `colcon build` ve `ros2 launch`, süre sınırlı, ayrı süreç grubu.
- **Güvenlik:**
  - Üretilen kod gösterilir ve diff ile onaylanır.
  - Gerçek robot ya da donanıma komut **gönderilmez**; yalnızca simülasyon (Gazebo).
  - Ağ kapalı ortam önerilir.
- **Kabul:** 10 örnek dersten üretilen iskeletlerin `colcon build` başarı oranı; launch testi (MANUAL).

## V1.4 Kişisel mühendislik bilgi grafiği
- **Veri:**
  - Düğümler: kavram (terim sözlüğünden), ders, belge, proje.
  - Kenarlar: "geçer", "önkoşul", "kullanılır".
  - Kaynak: notlardaki SOURCE_* öğeler ve FTS eşleşmeleri.
- **Arayüz:** Studio'da grafik görünümü (yerel çizim, harici CDN yok).
- **Kabul:** her kenarın kaynak satırı tıklanabilir olmalı; uydurma kenar oranı insan etiketli örnekle ölçülür.

## V1.5 Akademik araştırma asistanı
- **Bileşenler:** yerel PDF makale kütüphanesi (mevcut belge içe aktarma + bölüm/kaynakça ayrıştırma), BibTeX, karşılaştırma tablosu.
- **Kural:** her iddia sayfa ve paragraf kaynağıyla verilir; kaynak yoksa "bulunamadı". Ağ yalnızca kullanıcı isterse.
- **Kabul:** 20 makalelik set üzerinde soru-cevap kaynak doğruluğu (insan etiketli).

## V1.6 Mühendislik mentoru
- **Girdi:** öğrenme durumu (quiz, FSRS, öz değerlendirme), yanlış cevap analizi, proje geçmişi.
- **Çıktı:** zayıf konu listesi ve öneriler, her biri ölçüme dayalı gerekçeyle ("bu konuda 5 yanlış, hatırlama %40").
- **Kural:** yetkinlik iddiası yok. Öneriler AI_EXPLANATION olarak etiketlenir.

## V1.7 Donanım ve proje envanteri
- **Veri:** parça (kart, sensör, motor), adet, konum, veri sayfası (yerel PDF), proje bağlantısı.
- **Kural:** donanıma komut yok; yalnızca envanter.
- **Kabul:** CSV içe ve dışa aktarma; veri sayfası arama (mevcut FTS).

## V1.8 Girişimcilik ve iş modeli laboratuvarı
- **Bileşenler:** iş modeli kanvası, maliyet tablosu, varsayım listesi şablonları.
- **Kural:** pazar verisi uydurulmaz. Sayılar kullanıcı girdisidir; model yalnızca soru sorar ve yapılandırır.

## V1.9 Kariyer ve teknik portföy
- **Kaynak:** tamamlanan dersler, quiz ve FSRS kanıtları, projeler.
- **Çıktı:** portföy ve CV taslağı (Markdown/PDF).
- **Kural:** her beceri iddiası bir kanıta bağlanır (ders, proje, sonuç). Kanıtsız beceri listelenmez.

## V2.0 Personal Engineering OS
- Yukarıdaki modüller tek Studio içinde ortak arama, takvim ve bilgi grafiği.
- Eklenti ve backend mimarisi değişmez.

## Sıra ve tahmini efor (V1.0 final sonrası)
1. V1.1 (orta)
2. V1.4 (orta; V1.0 verisini kullanır)
3. V1.2 (orta, SymPy onayı)
4. V1.3 (yüksek; güvenlik tasarımı önce)
5. V1.5 (yüksek)
6. V1.6–V1.9 (düşük–orta)
7. V2.0 (entegrasyon)
