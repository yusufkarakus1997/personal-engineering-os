# V1.9.0 — Career and Engineering Portfolio

**Durum:** IMPLEMENTED, otomatik testli. Gerçek profil ve ilanlarla kullanım **MANUAL_REQUIRED**.
**Tarih:** 2026-12-01.
**Test verisi:** profil, proje ve ilan metinleri sentetiktir.

## 1. Tamamlanan özellikler
- **Yetkinlik modeli:** 14 alan.
  - Alanlar: Robotik, ROS 2, C++, Python, Embedded, Linux, Matematik, Kontrol teorisi, Computer vision, SLAM, Sensor fusion, System design, Testing, Safety engineering.
- **Kanıt toplama** (deterministik, salt okunur). Kaynaklar:
  - **Öğrenme:** notu üretilmiş V1 dersleri; izleme süresi sayılmaz.
  - **Quiz:** doğru cevaplar.
  - **Bağımsız çözüm:** Matematik laboratuvarı bağımsız denemeleri ve Mentor'un bağımsız doğru değerlendirmeleri.
  - **Uygulamalı görev:** Robotik alıştırmaları geçen ve AI destekli işaretlenmeyen çalıştırmalar.
  - **Simülasyon:** simülasyon ve ROS çalıştırmaları.
  - **Projeler:** testleri geçen projeler iki kat sayılır.
  - **Öz değerlendirme:** ayrı gösterilir, puana katılmaz.
- **Şeffaf puan formülü:**
  - Puan = Σ min(üst sınır, adet × ağırlık). Her puan kanıt kaydına bağlıdır.
  - AI destekli çalışmalar ayrı sayılır ve puana girmez.
  - Etiket: "tahmin; yeterlilik veya sertifika değildir".
- **Portföy:**
  - Her öğede problem, teknolojiler, mimari kararlar, testler, benchmark, simülasyon, görseller, raporlar bulunur.
  - **Kullanıcı katkısı zorunludur**, yapay zekâ katkısı ayrı yazılır.
  - Proje merkezinden taslak oluşturulabilir: kabul edilmiş ADR'ler ve test sonuçlarıyla. Katkı alanı kullanıcı doldurana kadar CV'ye girmez.
- **CV:**
  - ATS uyumlu Markdown: tek sütun, tablo ve görsel yok.
  - PDF: yerel Chrome ile, ağ yok.
  - **İçerik kaynağı:** yalnızca profil, deneyim, eğitim ve portföy girişleriniz ile kanıt puanı ≥ 25 olan yetkinlikler. Öz değerlendirme ayrıca "kanıtı sınırlı" olarak gösterilir.
  - **Uydurma yok:** profil yoksa CV üretilmez (422); girilmeyen deneyim bölümü hiç görünmez.
- **İş ilanı karşılaştırma:**
  - Gereksinimler taksonomi ve araç listesinden anahtar kelimeyle çıkarılır (sözcük sınırlı eşleşme).
  - **Model ile çıkarma (isteğe bağlı):** yalnızca ilanda harfiyen geçen ifadeler kabul edilir; uydurulanlar sayılarak atılır.
  - Kanıt puanına göre "güçlü / kısmen / eksik" sınıflandırması yapılır.
  - **Kişisel öğrenme planı:** her eksik için uygulamadaki somut adımlar ve bilgi grafiği öğrenme yolu bağlantısı.
  - **Paylaşım yok:** otomatik başvuru ya da dış paylaşım yapılmaz.

## 2. Mimari kararlar
- **Puan formülü:** LLM puan vermez; sabit ve görünür bir formül kullanılır.
- **Kanıt erişimi:** modüller arası kanıt okuması `entities.list` üzerinden yapılır. Modül yoksa o kategori boş kalır.

## 3. Dosyalar
- `backend/modules/career/` (competency, spec, router, module)
- `studio/modules/career.js`: Kariyer ve Portföy sayfaları
- `tests/backend/eos/test_career.py`

## 4. Veritabanı
`career` v1: `cr_profile`, `cr_experience`, `cr_education`, `cr_self`, `cr_portfolio`, `cr_postings`.

## 5. Testler
**`test_career.py`:** 6 test geçti.
- sözcük sınırlı eşleşme
- bağımsız ve destekli kanıt ayrımı; testli proje 2×; öz değerlendirmenin puana girmemesi
- CV yalnızca girişlerden; dahil edilmeyen öğe, ATS biçimi
- CV PDF
- ilan karşılaştırmada modelin uydurduğu gereksinimin atılması
- projeden portföy taslağı

**E2E `studio_os_work`:** kariyer ve portföy sekmeleri.

## 6. Ölçüm
Gerçek profil ve ilanlarla ölçüm yapılmadı: **MANUAL_REQUIRED**.

## 7. Güvenlik
- **Kişisel veri:** profil ve iletişim bilgileri yalnızca yerel OS veritabanında tutulur; hiçbir yere gönderilmez.
- **Model:** ilan metni modele veri olarak verilir.
- **Hız sınırı:** `/api/os/career/postings/*` POST istekleri `model_heavy` kategorisinde.

## 8. Bilinen sınırlamalar
- **Anahtar kelimeler:** eşleme eş anlamlıları kaçırabilir; ilan farklı terimler kullanıyorsa sonuç eksik olur.
- **Puanlama:** kanıt puanı kayıt yoğunluğunu ölçer, kaliteyi değil.

## 9. Kullanıcı müdahalesi
**MANUAL_REQUIRED:**
- Profil ve portföyünüzü doldurun; katkı alanlarını kendiniz yazın.
- Gerçek bir ilanla karşılaştırma yapın.
- CV çıktısını kontrol edin.

## 10. Geri dönüş
`./stop.sh && ./os_db.sh rollback career 0 --yes`.
