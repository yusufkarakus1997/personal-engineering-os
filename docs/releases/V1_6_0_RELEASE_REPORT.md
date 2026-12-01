# V1.6.0 — Engineering Mentor

**Durum:** IMPLEMENTED, otomatik testli. Gerçek qwen3 ile mentor ve mülakat kalitesi **MANUAL_REQUIRED**.
**Tarih:** 2026-12-01.
**Test verisi:** model cevapları testlerde sahte modelden gelir. Kod analizi testi geçici, sentetik bir klasörde yapıldı.

## 1. Tamamlanan özellikler
- **Dört mod:**
  - **Asistan:** açıklama ve çözüm verir.
  - **Mentor:** yalnızca ipucu ve yönlendirici soru verir; sistem prompt'u nihai cevabı yasaklar.
  - **Sınav:** model hiç çağrılmaz; yardım yoktur, çözüm değerlendirmeden sonra gösterilir.
  - **Mühendislik görevi:** gerçekçi parametrelerle üretilir.
- **Deterministik cevap anahtarı:**
  - **Görevler:** motor torku, batarya süresi, devrilme açısı ve bant genişliği. Anahtar Donanım ve Matematik laboratuvarı hesaplayıcılarından gelir, model kullanılmaz.
  - **Matematik sınavı:** soru, elle referanslı problem bankasından gelir; cevap SymPy eşdeğerlik kontrolüyle değerlendirilir (sandbox).
  - **Anahtarın saklanması:** cevap anahtarı oturum kaydında tutulmaz. Genel CRUD ve export yanıtlarında bulunmaz; test edildi.
- **AI yardımı ile bağımsız başarı ayrımı:** her oturumda ipucu sayısı, asistan mesajı ve gösterilen çözüm kaydedilir.
  - **Bağımsız başarı:** doğru cevap ve bu üçünün sıfır olması. İstatistikte ayrı sayılır.
- **Rubrikli değerlendirme:**
  - 12 teknik alan ve mülakat rubriği: matematik, algoritma, mimari, kod okuma, hata ayıklama, kontrol, kinematik, güç, sensör, güvenlik, deney tasarımı, raporlama.
  - Model yalnızca ölçüt puanı (0–4) ve gerekçe verir. Bilinmeyen ölçütler atılır, puanlar sınırlanır.
  - **Toplamı model değil formül hesaplar:** 100 × Σ(ağırlık × puan) / (4 × Σ ağırlık).
  - Her değerlendirmede "LLM değerlendirmesi hatalı olabilir" uyarısı bulunur.
- **Mülakat sistemi:** 6 rol × 5 elle yazılmış soru: junior robotics, embedded, ROS 2, otonom sistemler, kontrol, bilgisayarlı görü. Her cevap rubrikle değerlendirilir; boş cevap 0 alır.
- **Salt okunur kod analizi:** yalnızca kullanıcının yazdığı yol okunur.
  - **Kapsam sınırları:**
    - yol ev dizininin altında olmalı; ev dizininin tamamı reddedilir
    - sembolik bağlantı kaçışları atlanır
    - gizli dosyalar açılmaz (`.env`, anahtar, token, credentials)
    - gizli değerler raporda gösterilmez
    - dosya sayısı ve boyutu sınırlı; hiçbir dosyaya yazılmaz
  - **Python (AST):** döngüsel karmaşıklık, uzun fonksiyon, büyük sınıf, çıplak veya yutulan `except`, `with` dışındaki `open()`.
  - **C/C++:** desen tabanlı risk arama.
  - **Güvenlik desenleri:** `eval`, `shell=True`, `pickle`, `yaml.load`, `verify=False`.
  - **ROS 2 desenleri:** düğüm, yayıncı, abone, QoS, parametre; test dosyası oranı.
  - **Model özeti (isteğe bağlı):** yalnızca metrik ve bulgu listesi üzerinden yazılır, `model` etiketlidir.

## 2. Mimari kararlar
- **Cevap anahtarları:** `os_config`'te saklanır; API ile görünmez.
- **Puan otoritesi:** deterministik kontrol yapılabilen her yerde model puanlamaz.
- **Kod analizi:** kod çalıştırmaz; Python'un `ast` modülü ve desen eşleştirme kullanılır.

## 3. Dosyalar
- `backend/modules/mentor/`: spec, banks, codeanalysis, service, router, module
- `studio/modules/mentor.js`
- `tests/backend/eos/test_mentor.py`
- `backend/modules/mathlab/engine.py`: `t_answer` sınav kontrolü
- Problem bankası `backend/modules/mathlab/problems.json`'a taşındı.

## 4. Veritabanı
`mentor` v1: `mn_sessions`, `mn_evaluations` (oturum → SET NULL), `mn_interviews`, `mn_code_reviews`.

## 5. Testler
**`test_mentor.py`:** 5 test geçti.
- anahtar gizliliği (kayıt ve export)
- bağımsız ve destekli başarı (ipucu, çözüm gösterme)
- sınavda model çağrılmaması; doğru ve yanlış matematik cevapları
- rubrik toplamının formülle hesaplanması ve sınırlanması
- mülakat akışı
- kod analizi: bulgular, gizli değerlerin görünmemesi, dosyaların değişmemesi; `/etc`, `/tmp` ve ev dizini reddi

**E2E `studio_os_work`:** mentor sekmeleri ve görev başlatma.

## 6. Ölçüm
Gerçek qwen3 ile mentor ve rubrik kalitesi ölçülmedi: **MANUAL_REQUIRED** (sahte modelle akış testleri yapıldı).

## 7. Güvenlik
- **Hız sınırı:** `/api/os/mentor/*` POST istekleri `model_heavy` kategorisinde.
- **Prompt enjeksiyonu:** kullanıcı metni ve kod raporu veri olarak etiketlenir.
- **Kod analizi:** dosya erişimi salt okunur; audit log'a yalnızca dosya sayısı yazılır.

## 8. Bilinen sınırlamalar
- **Mentor modu:** modelin cevap vermemesi prompt'a dayanır; model yine de fazla ipucu verebilir.
- **C++ analizi:** sözdizimi ağacı değil, desen eşleştirmedir.

## 9. Kullanıcı müdahalesi
**MANUAL_REQUIRED:**
- birkaç gerçek mentor ve mülakat oturumu
- kendi bir ROS 2 paketinizin kod analizini değerlendirin

## 10. Geri dönüş
`./stop.sh && ./os_db.sh rollback mentor 0 --yes`.
