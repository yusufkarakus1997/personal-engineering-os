# V1.2.0 — Mathematics and Engineering Lab

**Durum:** IMPLEMENTED, otomatik testli. Gerçek ders/ödev problemleriyle kullanım **MANUAL_REQUIRED**.
**Tarih:** 2026-12-01.
**Test verisi:** problem seti elle yazılmış ders kitabı sonuçlarıdır. Kalman/EKF örnekleri tohumlu sentetik simülasyondur.

## 1. Tamamlanan özellikler
- **Güvenli ifade ayrıştırıcı** (`backend/modules/mathlab/parser.py`):
  - Kendi yazdığımız recursive-descent dilbilgisi. `eval`, `exec`, `sympify` ve `parse_expr` kullanılmaz.
  - **Desteklenen yazım:** örtük çarpım (`2x`, `3(x+1)`), Türkçe ondalık virgül, Unicode operatörler, ODE türev gösterimi (`y''`).
  - **Reddedilenler:** Python anahtar kelimeleri, `_` ile başlayan adlar ve bilinmeyen çok harfli fonksiyon çağrıları.
  - **Sınırlar:** uzunluk 2000, derinlik 60, düğüm 3000, sabit üs ≤ 10000.
- **Yalıtılmış hesap:** ayrıştırıcının ürettiği AST, izin listeli kurucularla SymPy nesnesine çevrilir. Hesaplar sandbox işçisinde çalışır: ayrı süreç, 2 GiB bellek sınırı, zaman aşımı, `nice 10`.
- **Matematik:**
  - sadeleştirme, türev, belirli ve belirsiz integral, limit, seri, denklem ve denklem sistemleri
  - çok değişkenli: gradyan, Hessian, kritik noktaların sınıflandırılması
  - Laplace (ileri ve ters), Fourier
  - lineer cebir: det, rank, ters, özdeğer ve özvektör, RREF, sıfır uzayı, SVD ve koşul sayısı, Ax = b
  - istatistik: tanımlayıcı istatistik, normal/binom/Poisson dağılımları, t testleri
  - sayısal: kök, integral, başlangıç değer problemi (IVP), minimizasyon, lineer programlama
- **Diferansiyel denklemler:**
  - **Sınıflandırma:** ayrılabilir, homojen, Bernoulli, tam (exact), birinci mertebe lineer, sabit katsayılı (homojen ve homojen olmayan), Euler–Cauchy.
  - Başlangıç değer problemleri desteklenir.
- **Doğrulama zinciri:** yönergedeki 6 aşama, her hesapta uygulanabilir olanlar:
  1. sembolik çözüm
  2. sayısal çözüm (bağımsız yol)
  3. birim kontrolü
  4. yerine koyma
  5. başlangıç koşulu
  6. fiziksel anlam

  Örnekler:
  - ODE: `checkodesol`, başlangıç koşulu ve `solve_ivp` (DOP853) karşılaştırması
  - integral: türevin integrand'a eşit olması ve `scipy.quad`
  - Laplace: ters dönüşüm gidiş-dönüşü ve sayısal $\int_0^\infty$
  - lineer cebir: A·A⁻¹ = I, Av = λv ve numpy karşılaştırması
- **Kontrol sistemleri:**
  - TF analizi: kutuplar, sıfırlar, basamak metrikleri, Bode, Nyquist, kazanç ve faz payları
  - kapalı çevrim PID (türev filtresiyle), durum uzayı (kontrol edilebilirlik ve gözlenebilirlik, ss↔tf gidiş-dönüş)
  - Kalman: kararlı durum kazancı DARE ile doğrulanır; EKF (mesafe-açı, NEES tutarlılığı)
  - 2. mertebe aşım ve tepe zamanı kapalı biçim formülle karşılaştırılır.
- **Mühendislik hesapları (birim kontrollü):**
  - statik (bileşke, moment), kinematik, eğik atış (sayısal integrasyon ve enerji korunumu kontrolü)
  - tork, enerji, motor gücü ve torku, dişli oranı (güç dengesi), batarya süresi (C-oranı uyarısı)
  - güç bütçesi, devreler (Ohm, seri/paralel, gerilim bölücü, RC)

  Her sonuç formül, varsayım, bağımsız çapraz kontrol ve fiziksel anlam kontrolü içerir; "güvenlik doğrulaması değildir" notu taşır.
- **Kullanıcının kendi çözümü:**
  - adım adım eşdeğerlik kontrolü (ilk hatalı adım bulunur)
  - ODE çözüm önerisi kontrolü (yerine koyma ve başlangıç koşulu)
  - Denemeler mod bilgisiyle kaydedilir: bağımsız, ipuçlu, çözümden sonra. V1.6 ve V1.9 bunu kanıt olarak kullanır.
- **LLM açıklaması (isteğe bağlı):**
  - Model yalnızca açıklama veya ipucu yazar, `provenance=model` etiketlidir.
  - Sonucu değiştiremez. Problem metni prompt'a veri olarak girer.
- **Studio:** Matematik laboratuvarı, 8 sekme.
  - Sekmeler: Hesap, Diferansiyel denklem, Lineer cebir, İstatistik ve sayısal, Kontrol sistemleri, Mühendislik hesapları, Çözümümü kontrol et, Kayıtlı problemler.
  - MathML gösterimi: sunucu çıktısı izin listesiyle DOM'a çevrilir. LaTeX kopyalanabilir.
  - SVG grafikler: step, Bode, Nyquist, Kalman ve EKF.

## 2. Mimari kararlar
- **Tek doğruluk kaynağı:** SymPy 1.14.0 ve SciPy 1.18.1 (`.venv`'e, sürüm sabit). LLM hiçbir sayıyı belirlemez.
- **Doğrulama etiketi:** "verified" yalnızca uygulanabilen tüm aşamalar geçtiyse verilir. Biri başarısızsa "failed", bir kısmı yapılamadıysa "partially_verified".
- **Değişkenler gerçel sayı kabul edilir:** `x²+1=0` için sonuç "gerçek çözüm yok" olur (ℝ'de `solveset` ile kanıtlanır); karmaşık kökler ayrıca gösterilir.
- **Hesaplayıcıların yeri:** mühendislik hesapları API sürecinde çalışır (hafif). V1.7 donanım hesapları aynı altyapıyı kullanır.

## 3. Değişen ve eklenen dosyalar
- **Eklenen:**
  - `backend/modules/mathlab/` (parser, engine, control, eng, evalcheck, spec, router, module)
  - `studio/modules/mathlab.js`
  - `tests/backend/eos/test_mathlab.py`, `backend/modules/mathlab/problems.json`
  - `benchmarks/math_eval.py`
- **Değişen:**
  - `backend/core/units.py`: Türkçe hata mesajları
  - `studio/app.js`: `Studio.fill/add` (koşullu parçalarda null güvenliği)
  - `studio/index.html`, `backend/modules/catalog.py`, `tests/backend/eos/migration_checksums.json`

## 4. Veritabanı değişiklikleri
`mathlab` v1: `math_problems` (kayıtlı problem ve doğrulama etiketi), `math_attempts` (problem → SET NULL, mod, doğruluk, ilk hatalı adım).

## 5. Test sonuçları (gerçek çalıştırma)
- **`tests/backend/eos/test_mathlab.py`:** 36 test geçti.
  - ayrıştırıcı: 25 kötü girdi reddi, 600 örnekli bulanık test
  - 62 problemlik referans seti API ve sandbox üzerinden
  - ODE türleri, yanlış kullanıcı çözümünün yakalanması
  - lineer cebir, istatistik, kontrol
  - API hata ve zaman aşımı sınırları, birim hatası, model açıklaması (sahte model)
- Tüm backend ve E2E sayıları V1.3 birleştirmesinden sonra çalıştırıldı (`V1_3_0_RELEASE_REPORT.md`).

## 6. Gerçek benchmark (`benchmarks/math_eval.py`, 2026-12-01, sistem yükü ≈1,6–2,9)
| Ölçüt | Sonuç |
|---|---|
| Problem | 62 (11 konu) |
| Çözülen | 62 |
| Elle yazılmış referansla eşleşen | **62/62** |
| "verified" etiketi | **62/62** |
| Süre (medyan / p95 / en kötü) | 15,5 ms / 260 ms / 349 ms |
| Toplam | 4,9 s |

Çıktı: `benchmarks/results/math_eval_20261201_114658.json`.
**Sınırlama:** set küçük ve ders kitabı düzeyindedir. Gerçek ödev ve sınav problemlerindeki başarı ayrıca ölçülmelidir (MANUAL_REQUIRED).

## 7. Güvenlik
- **Hiçbir kullanıcı metni kod olarak çalıştırılmaz.** Testte reddedilen örnekler: `__import__`, öznitelik erişimi, `lambda`, `eval` ve `exec`, köşeli ve süslü parantez, ters tırnak.
- **Ağır ama dilbilgisine uygun ifadeler** (`factorial(factorial(20))`, `e^(10^7)!`) sandbox zaman aşımı veya bellek sınırıyla sonlanır. İşçi yeniden başlar; test edildi.
- **Hız sınırı:** `/api/os/mathlab/*` POST istekleri `compute` kategorisinde, dakikada 240.
- **MathML:** Studio'da izin listeli etiket ve öznitelik ile yeniden kurulur; `innerHTML` kullanılmaz.

## 8. Bilinen sınırlamalar
- **Ayrıştırıcı yazımı:** örtük çarpım tek harfli adlarda geçerlidir. `xy` tek bir değişken olarak okunur; çarpım için `x*y` ya da `x y` yazılmalıdır.
- **SymPy sınırları:** bazı integral ve ODE'ler kapalı biçimde çözülemez ve "doğrulanamadı" olarak döner. Sayısal yöntemler yine kullanılabilir.
- **Fourier:** SymPy kuralı (e^(−2πikx)); ders kitabınız farklı kural kullanıyor olabilir.
- **Sandbox ağ yalıtımı:** yok (AppArmor). Bu modül kod çalıştırmadığı için risk düşüktür.

## 9. Kullanıcı müdahalesi
- Backend'i yeniden başlatın.
- **MANUAL_REQUIRED:** kendi derslerinizden 10–20 problem çözdürüp sonuçları karşılaştırın.

## 10. Geri dönüş
- **Modül tabloları:** `./stop.sh && ./os_db.sh rollback mathlab 0 --yes`.
- **Kod:** V1.1 commit'i `59df4b9`.
