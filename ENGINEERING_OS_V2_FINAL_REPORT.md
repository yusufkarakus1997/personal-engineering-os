# Personal Engineering OS — V2.0 son raporu

> **Güncelleme (2026-12-01): V2.0.1 hardening uygulandı** → `docs/releases/V2_0_1_RELEASE_REPORT.md`. Bu rapordaki "OS çağrıları en fazla 90 sn bekler" davranışı, "sandbox ağ yalıtımı BLOCKED" ve kararsız not testi maddeleri orada güncellendi.

> **Durum:** V2.0.0-RC1 (sürüm adayı). Son güncelleme: 2026-12-01.
> Bu rapordaki sayılar yalnızca gerçek çalıştırmalardan alınmıştır. Gerçek, mock ve sentetik veri ayrı belirtilmiştir.

## 1. Yönetici özeti
- **Ne yapıldı:** Local Learning Studio (v1.0.0-rc1) tek bir yerel sisteme dönüştürüldü: **Personal Engineering OS v2.0.0-rc1**.
  - Yönergedeki V1.1–V2.0 sürümlerinin hepsi kodlandı, test edildi ve belgelendi.
  - 12 modül + ortak çekirdek.
  - Studio'da 22 bölüm.
- **Mimari:** modüler monolit. Mevcut FastAPI süreci (127.0.0.1:17841) ve Studio adresi korundu.
  - V1 verisi (`data/library.sqlite3`) değişmedi.
  - Yeni veriler ayrı bir veritabanında: `data/engineering_os.sqlite3`. Modül başına sürümlü migration ve geri alma var.
- **Doğruluk ilkesi:** sayısal sonuçların tek otoritesi deterministik koddur: Decimal not ve finans, SymPy/SciPy, birim kontrollü hesaplayıcılar.
  - Model çıktısı her yerde `model` etiketlidir. Resmi olmayan sonuçlar "senaryo", tahminler "tahmin" olarak gösterilir.
- **Ölçülen sonuçlar:**
  - **Matematik:** 62 problemlik elle referanslı sette 62/62 eşleşme ve doğrulama.
  - **Altyazı önceliği:** yoğun OS yükü altında canlı altyazı p95 gecikmesi 1010 → 1193 ms.
  - **ROS 2 ve Gazebo:** izole çalışma alanında gerçek derleme, çalıştırma ve başsız Gazebo duman testi.
- **Neden kararlı sürüm değil:** sınıflandırma **RC1**. Gerçek platform doğrulamaları ve modüllerin gerçek verilerle kullanımı **MANUAL_REQUIRED**. Sandbox'ta ağ ad alanı yalıtımı sudo gerektirdiği için **BLOCKED**.

## 2. Tamamlanan sürümler
| Sürüm | Modül | Durum | Rapor |
|---|---|---|---|
| Phase 0 | Baseline 381 test, yedek, V2 mimarisi | DONE | `docs/ENGINEERING_OS_ARCHITECTURE.md` |
| V1.1.0 | University Intelligence + OS çekirdeği | IMPLEMENTED | `docs/releases/V1_1_0_RELEASE_REPORT.md` |
| V1.2.0 | Mathematics and Engineering Lab | IMPLEMENTED | `V1_2_0_RELEASE_REPORT.md` |
| V1.3.0 | Robotics and Simulation Lab | IMPLEMENTED | `V1_3_0_RELEASE_REPORT.md` |
| V1.4.0 | Personal Knowledge Graph | IMPLEMENTED | `V1_4_0_RELEASE_REPORT.md` |
| V1.5.0 | Academic Research Studio | IMPLEMENTED | `V1_5_0_RELEASE_REPORT.md` |
| V1.6.0 | Engineering Mentor | IMPLEMENTED | `V1_6_0_RELEASE_REPORT.md` |
| V1.7.0 | Hardware and Project Management | IMPLEMENTED | `V1_7_0_RELEASE_REPORT.md` |
| V1.8.0 | Engineering Entrepreneurship Lab | IMPLEMENTED | `V1_8_0_RELEASE_REPORT.md` |
| V1.9.0 | Career and Engineering Portfolio | IMPLEMENTED | `V1_9_0_RELEASE_REPORT.md` |
| V2.0.0-RC1 | Unified Personal Engineering OS | **RC1** | `V2_0_0_RELEASE_REPORT.md` |

**Geliştirme yöntemi:** V1.3 (robotik) ve V1.8 (girişimcilik), sınırları dosya düzeyinde belirlenmiş iki paralel alt ajan (fork) tarafından yazıldı. Kodları gözden geçirildi ve tüm testlerle birlikte çalıştırıldı. Diğer sürümler doğrudan yazıldı.

## 3. Sistem mimarisi
- **Tek süreç:** FastAPI ve SecurityMiddleware (Host/Origin/token veya Studio oturumu, hız ve gövde sınırları, CSP).
  - V1 servisleri: çeviri, Whisper, notlar, bilgi motoru, öğrenme.
  - Engineering OS çekirdeği: `backend/core/`.
  - 12 modül: `backend/modules/<ad>/`; açık liste `catalog.py`'de.
- **Çekirdek:**
  - OsDb: modül migration'ları (up/down/checksum), otomatik yedek, geri alma, bütünlük
  - varlık motoru: CRUD, export/import, kaynak etiketi, FTS indeksi, audit
  - olay yolu ve bildirimler, hata raporları, ayarlar
  - yalıtılmış hesap işçisi (sandbox) ve kullanıcı kodu çalıştırıcı
  - birim/boyut kütüphanesi
  - LLM yardımcısı: öncelik kapısı ve önalım
- **Öncelik:** canlı altyazı (0) > etkileşimli OS çağrıları (10, önalımlı) > arka plan (20, önalımlı). Deterministik ağır hesaplar ayrı süreçte (`nice 10`).
- **Studio:**
  - `app.js` çekirdeği: `window.Studio` modül API'si, şemadan form üreten CRUD, SVG grafik, istek iptali.
  - Modül sayfaları `studio/modules/*.js` dosyalarında; sunucu izin listesiyle servis eder.

## 4. Tüm modüller
| Modül | Başlıca yetenekler | Deterministik çekirdek | Model kullanımı (etiketli) |
|---|---|---|---|
| university | Program, ders, deneme, not sistemi, yönetmelik (kaynaklı); mezuniyet planı; transkript taslağı; sınav planı | Not, GNO, gerekli final, plan ve senaryolar, döngü tespiti | — |
| mathlab | Güvenli ayrıştırıcı; kalkülüs, ODE, lineer cebir, Laplace/Fourier, istatistik, sayısal yöntemler; kontrol; mühendislik hesapları; çözüm kontrolü | SymPy/SciPy ve 6 aşamalı doğrulama | Açıklama ve ipucu |
| robotics | Kinematik, kestirim, planlama, kontrol, 9 senaryo, metrikler, 6 alıştırma, izole ROS 2 / Gazebo | numpy simülasyonları, sandbox'ta kullanıcı kodu | Dersten alıştırma taslağı |
| graph | Kavram ve ilişki (9 tür), kaynak kanıtı, onay akışı, döngü tespiti, öğrenme yolu | Topolojik sıra, birlikte geçme kanıtı | İlişki önerisi (onaysız) |
| research | Sayfa referanslı PDF, bölümler, kaynakça, soru-cevap, özet, projeler, boşluk kuralları, BibTeX, şablonlar, metadata adaptörleri | Ayrıştırma, kanıt kuralları, dışa aktarma | Cevap ve özet (atıf ve sayfa doğrulamalı) |
| mentor | 4 mod, rubrik, mülakat, kod analizi | Cevap anahtarları, rubrik toplamı, statik analiz | İpucu, açıklama, rubrik puanı |
| hardware | Envanter, CSV, veri sayfası, robot hesaplayıcıları | Birim kontrollü hesaplar, risk kontrolleri | — |
| projects | Gereksinim, BOM, test, risk, FMEA, ADR, borç, ilerleme, sürüm | İzlenebilirlik paneli, RPN, ısı haritası | — |
| venture | Problem ve kanıt, ürün, BOM, finans modeli | Decimal finans motoru, para birimi güvenliği | Soru önerisi |
| career | Kanıtlı yetkinlik, portföy, CV, ilan karşılaştırma | Şeffaf puan formülü | Gereksinim çıkarma (ilanda harfiyen geçmeli) |
| today | Öneriler, görevler, raporlar, bildirimler | Kural tabanlı öncelik | — |
| assistant | 8 bağlam, izinli araçlar | Araçlar | Metin |

## 5. Test sonuçları
### Phase 0 baseline (değişiklikten önce, gerçek çalıştırma)
- backend 177, JS 79, canlı 16
- E2E sahte 55/55; E2E gerçek 54/54 + 1 bilinçli atlama
- **Toplam 381.**

### V2.0.0-RC1 son tam çalıştırma
2026-12-01, 12:44–13:07 (`./test.sh` eşdeğeri, sırayla). Sistem yükü ≈ 13–16; aynı anda kullanıcının AETHER projesi çok çekirdekli iş çalıştırıyordu, durdurulmadı.

| Grup | Sonuç |
|---|---|
| Backend (sahte model) | **329 geçti, 1 atlandı.** Atlanan, ROS 2 testidir ve aşağıda ayrıca çalıştırıldı. |
| JS birim (eklenti) | **79 geçti** |
| Canlı qwen3:8b | **20 geçti** (V1'den 16 + OS'tan 4) |
| Gerçek ROS 2 (`ULT_ROS_TESTS=1`: colcon build + 10 sn ROS 2 çalıştırması) | **1/1 geçti** |
| E2E sahte model | **59/59 geçti** (V1'in 55 senaryosu + 4 Studio OS senaryosu) |
| E2E gerçek model | **57/58 geçti + 1 bilinçli atlama** |

**E2E gerçek modeldeki başarısızlık:** `notes_generation_and_jump_to_time` senaryosu 60 sn bekleme sınırını aştı (61,4 sn).
- **Kök neden:** zamanlama. Bu senaryo gerçek qwen3 ile ders notu üretir ve süresi değişkendir. Ölçülen süreler: 00:14'te 59,8 sn (yük ≈ 14), 08:24'te 36,9 sn (düşük yük), 13:07'de 61,4 sn başarısız (yük 16).
- **Yeniden çalıştırma:** aynı yükte, ölçüt değiştirilmeden ön koşuluyla çalıştırıldığında **geçti (26,8 sn)**: `e2e_real_2026-12-01T10-08-45.json`.
- **Notlar kodu bu çalışmada değişmedi.** Sınır gevşetilmedi; senaryo raporda "yük altında sınıra yakın" olarak işaretlendi.

**Toplam** (son tam çalıştırma): 329 + 79 + 20 + 1 + 59 + 57 = **545 geçen test/senaryo**, 1 zamanlama kaynaklı başarısızlık (tekrar çalıştırmada geçti), 1 bilinçli atlama.

- **Phase 0 baseline'ındaki testler korunuyor:** backend 177 → 329, JS 79, canlı 16 → 20, E2E 55 → 59 ve 54 → 58. Hiçbir test silinmedi ya da gevşetilmedi.
- **Değiştirilen 2 V1 doğrulaması:** amaçları korunarak yeniden ifade edildi.
  - Studio başlık metni: "Local Learning Studio" adı alt bilgide korunuyor, test değiştirilmedi.
  - `studio_os_university` testindeki yarışlı bekleme düzeltildi.

### Test türleri
- **Birim ve entegrasyon:** API testleri.
- **Özellik tabanlı (hypothesis):** gerekli final, GNO, planlayıcı, birimler, tork monotonluğu, finans; ayrıştırıcı bulanık testi.
- **Matematiksel doğruluk:** 62 elle referanslı problem; kapalı biçim ve sayısal karşılaştırmalar.
- **Güvenlik:** yetki, CORS, enjeksiyon, dizin geçişi, sızıntı, XSS (E2E).
- **Migration ve geri alma:** tüm modüller.
- **Kurtarma:** sandbox zaman aşımı ve çökme sonrası.
- **Gerçek model (`-m live`)** ve **gerçek ROS 2 derleme ve çalıştırma** (`ULT_ROS_TESTS=1`).
- **Studio E2E:** 4 senaryo: 22 bölüm, CSP, XSS, hızlı geçiş.

## 6. Benchmark sonuçları (gerçek ölçümler)
| Ölçüm | Sonuç | Kaynak |
|---|---|---|
| Matematik seti | 62/62 eşleşme ve doğrulama; medyan 15,5 ms, p95 260 ms, toplam 4,9 sn | `benchmarks/results/math_eval_20261201_114658.json` |
| Altyazı önceliği (gerçek qwen3) | p50/p95: yüksüz 921/1010 ms → yüklü 1017/1193 ms; 10 önalım; altyazı akarken OS model çağrısı 0, bitince ilk cevap 21,9 sn | `os_priority_20261201_124138.json` |
| Kaynak (yük altında) | backend RSS 104 MiB; hesap işçisi 117 MiB; GPU 6407 MiB, 69 °C; yük ≤ 7,4 | aynı dosya |
| Robotik süreleri | planlama 11 ms, EKF 53 ms, 9 senaryo × 2 deneme 4,3 sn; colcon build 2,2–2,7 sn; Gazebo başsız 2000 iterasyon 4,3–4,4 sn; ROS 2 20 sn çalıştırma yanal hata ort. 0,022 m | `V1_3_0_RELEASE_REPORT.md` |
| Finans motoru | 36 ay 2,8 ms, 240 ay 16,8 ms (medyan) | `V1_8_0_RELEASE_REPORT.md` |
| Metadata adaptörleri (tek seferlik) | Crossref 0,51 sn, arXiv 0,25 sn | `V1_5_0_RELEASE_REPORT.md` |

## 7. Bilinen hatalar
- Açık kritik ya da yüksek hata yok.
- **Bilinen sınırlamalar** (modül raporlarında ayrıntılı):
  - altyazı akarken etkileşimli model çağrılarının beklemesi
  - transkript ayrıştırıcının düzen bağımlılığı
  - PDF metadata sezgiselliği
  - hesaplayıcıların statik modelleri
  - planlayıcının açgözlü olması
  - RRT'nin optimum olmaması
  - hareketli engelde 3 denemeden 2 başarı

## 8. Düzeltilen hatalar (V2 çalışması sırasında; hepsinin regresyon testi var)
- **Platform ve güvenlik:**
  - Studio hızlı geçişte bayat sayfa ve hata çizimi (V1'den). Sayfa değişince istekler iptal edilir; yarıda kesilen JSON gövdesi ve eski sayfanın hatası artık çizilmez.
  - Genel liste filtresinde 500 hatası (SEC-V2-1).
  - Önalımsız OS model çağrıları (SEC-V2-2).
  - Hız sınırı dışında kalan model yolları (SEC-V2-3).
  - Model bekleme sınırı aşıldığında 500 yerine 503.
- **Matematik:**
  - SymPy'nin MathML adlı varlıkları (`&InvisibleTimes;`) XML'de hataya yol açıp formülleri düz metne düşürüyordu.
  - Boş gerçek çözüm kümesi "başarısız" sayılıyordu; artık ℝ'de kanıtlanıyor.
  - Bilinmeyen çok harfli fonksiyon adları ve Python anahtar kelimeleri ayrıştırıcıda reddedilir.
- **Modül hataları:**
  - "C++17" yetkinlik eşleşmesi (canlı testle bulundu); "can" kelimesinin CAN bus sanılması.
  - Türkçe harfli BibTeX anahtarları ("Yılmaz" → "ylmaz").
  - Dosya adı gibi görünen PDF başlıkları ("notes.html").
  - Tasarım riski bulgularının "doğrulama başarısız" olarak etiketlenmesi.
- **Fork'ların düzelttikleri:** `package.xml` e-posta sorunu (colcon kancası), numpy ön yükleme sırası, IRR kök aralığı, finans formu genişliği.

## 9. Açık riskler
1. **Sandbox ağ yalıtımı (MEDIUM):** ayrıcalıksız ağ ad alanı yok; audit hook savunma katmanıdır.
2. **Model doğruluğu (MEDIUM):** yerel 8B model yanlış açıklama ya da rubrik puanı verebilir. Hepsi etiketli; sayılar koddan gelir.
3. **Gerçek veri doğrulanmadı:** modüllerin gerçek dönem, makale, envanter ve proje verisiyle kullanımı yapılmadı.
4. **Ollama belleği:** V1.0 60 dakikalık testinde `llama-server` RSS'i 2,4 GB büyümüştü (bizim süreç değil; izlenmeli).

## 10. Güvenlik değerlendirmesi
`docs/SECURITY_AUDIT_V2.md`: 19 alan denetlendi.
- Kritik veya yüksek açık yok. 4 bulgu (2 MEDIUM, 2 LOW) düzeltildi ve testlendi.
- **Kalan orta riskler:** sandbox ağ yalıtımı, model çıktısı, poppler ayrıştırıcısı.
- **Token:** hiçbir `/api/os` yanıtında, log'da veya raporda yok (test ile tarandı).

## 11. Kullanıcı müdahalesi gereken işler
1. **Yeni sürüme geçiş:** `./stop.sh && ./start.sh`. Eklentiyi yenileyin; sürüm 2.0.0-rc1. Studio'yu eklenti simgesi → **Studio'yu aç** ile açın.
2. **V1.0'dan kalan MANUAL_REQUIRED:** Udemy video altı DOM, gerçek `tabCapture`, YouTube/Coursera, 3 derslik insan etiketli not doğruluğu (`MORNING_REPORT.md` §17–18).
3. **Modül başına MANUAL_REQUIRED** (rapor §9 bölümleri):
   - Üniversite: gerçek not tablonuz ve transkriptiniz.
   - Matematik: kendi sınav problemleriniz.
   - Robotik: Gazebo dünyalarının görsel kontrolü.
   - Bilgi grafiği: ilişki onayları.
   - Araştırma: 20 makale ile kaynak doğruluğu; OpenAlex anahtarı (isteğe bağlı).
   - Mentor ve asistan: gerçek oturumlar.
   - Donanım ve proje: envanter CSV'niz, bir proje kaydı.
   - Girişimcilik: gerçek BOM ve fiyat kaynakları.
   - Kariyer: profil ve portföy.
4. **BLOCKED (sudo gerekir; kullanıcı kararı):** sandbox için bwrap/firejail ya da AppArmor profili.

## 12. Başlatma komutları
```bash
cd ~/udemy_local_translator
./install.sh                 # ilk kurulum (.venv; SymPy/SciPy dahil)
./start.sh                   # backend 127.0.0.1:17841
./stop.sh
./test.sh --quick            # backend + JS
./test.sh --real-e2e         # tam paket (canlı model + tarayıcı)
./os_db.sh status            # OS veritabanı sürümleri ve bütünlük
env -u PYTHONPATH .venv/bin/python benchmarks/math_eval.py
env -u PYTHONPATH .venv/bin/python benchmarks/os_priority_benchmark.py
```
Studio: eklenti → **Studio'yu aç** (`http://127.0.0.1:17841/studio`).

## 13. Yedekleme ve geri dönüş
- **Yedekler:**
  - Phase 0: `backups/20261201_110551_v2-phase0-baseline.tar.gz`
  - Son yedek: `backups/20261201_130853_v2.0.0-rc1.tar.gz` (11 MB; 0600; `data/os_backups` ve `sim_ws` derleme çıktıları hariç)
- **OS veritabanı:**
  - `./os_db.sh backup`
  - `./os_db.sh rollback <modül> <sürüm> [--yes]`: önce otomatik yedek alınır; backend durdurulmuş olmalıdır.
  - Migration, içe aktarma ve geri alma öncesi otomatik yedekler `data/os_backups/` altında tutulur.
- **Tam geri dönüş:** `./backup.sh --restore <arşiv>` (kuru çalıştırma), ardından `--yes`.
- **Kod:** `git checkout 22c0215 -- .` (V1.0.0-rc1). Git geçmişi yeniden yazılmadı.

## 14. Git geçmişi (yerel; push yok)
| Commit | İçerik |
|---|---|
| `22c0215` ve öncesi | V0.4 → V1.0.0-rc1 (Local Learning Studio) |
| `59df4b9` | v1.1.0: Engineering OS çekirdeği + Üniversite |
| `e9d44f5` | v1.2.0–v1.5.0: Matematik lab, Robotik lab, Bilgi grafiği, Araştırma |
| `92b0fe7` | v1.6.0–v1.9.0: Mentor, Donanım ve proje, Girişimcilik, Kariyer |
| `5c40c7c` | v2.0.0-rc1: Bugün, görevler, asistan, 22 bölüm, güvenlik denetimi, ölçümler |

Push yapılmadı; geçmiş yeniden yazılmadı (`git log --oneline 22c0215..HEAD`).

## 15. Nihai release readiness
| Kriter (yönerge §21) | Durum |
|---|---|
| V1.0 özelliklerinde regresyon yok | ✓ V1'in tüm testleri geçiyor (1 zamanlama kaynaklı E2E zaman aşımı tekrar çalıştırmada geçti; §5) |
| Üniversite modülü çalışıyor | ✓ (otomatik testli; gerçek veri MANUAL_REQUIRED) |
| Matematik hesapları deterministik doğrulanıyor | ✓ 62/62 |
| Robotik lab izole simülasyonda çalışıyor | ✓ (kinematik sim + ROS 2 `sim_ws`, ayrı domain; Gazebo görsel kontrol MANUAL_REQUIRED) |
| Bilgi grafiği kaynaklarla ilişkili | ✓ (kanıt ve onay akışı) |
| Araştırma modülü kaynak uydurmuyor | ✓ (sayfa yoksa model çağrılmaz; atıf ve sayfa doğrulaması) |
| Mentor dört modu destekliyor | ✓ |
| Donanım ve proje yönetimi çalışıyor | ✓ |
| Finansal senaryolar doğrulanıyor | ✓ (Decimal, özellik testleri) |
| Kariyer ve portföy gerçek kanıtlara dayanıyor | ✓ |
| Birleşik dashboard'da tüm modüller | ✓ (22 bölüm, E2E) |
| Migration ve rollback testleri | ✓ |
| Güvenlik denetimi | ✓ (`SECURITY_AUDIT_V2.md`) |
| Gerçek kaynak kullanımı ölçüldü | ✓ (§6) |
| Açık hatalar ve manuel testler raporlandı | ✓ (§7, §11) |

**Karar: V2.0.0-RC1.** Gerçek ortam doğrulamaları eksik olduğu için kararlı V2.0.0 ilan **edilmedi** (yönerge §21).
