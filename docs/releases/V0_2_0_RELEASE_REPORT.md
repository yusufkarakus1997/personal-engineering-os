# V0.2.0 — Akıllı Çeviri Motoru

Tarih: 2026-11-30 · Durum: **IMPLEMENTED** (mock + gerçek model testleri). Gerçek Udemy'de mod davranışı **MANUAL_REQUIRED**.

## 1. Tamamlanan özellikler

| Spesifikasyon maddesi | Durum | Uygulama |
|---|---|---|
| Context-aware translation | ✅ (v0.1) + mod bazlı | Önceki satır sayısı: Hızlı 1 / Dengeli 3 / Kalite 6 |
| Sentence grouping | ✅ + mod bazlı | Hızlı: kapalı. Dengeli: ≤3 cue / 220 karakter. Kalite: ≤4 cue / 300 karakter |
| Batch translation | ✅ | Profil ve öncelik alanları batch'e de eklendi; Kalite modunda batch içindeki sonraki öğeler bağlam olur |
| Prefetch | ✅ | Transkript paneli ya da text track varken |
| Priority queue | ✅ + yeni sınıf | canlı (0) > ön çeviri (10) > **arka plan (20)**: ders notları ve özetler için |
| Adaptive lookahead | ✅ yeni | İleri bakış = mod ufku (15/45/90 oynatma saniyesi) ÷ ölçülen cue aralığı (EMA). Sınırlar 4–48 cue. Duraklamalar (>15 sn) ölçüme girmez. |
| Playback speed-aware scheduling | ✅ yeni | Hız değişince aralık anında ölçeklenir; karışık hızlı ilk aralık atlanır. Ölçüm: 1x'te 19 cue → 2x'te 39 cue. |
| Cache invalidation | ✅ | prompt sürümü, model, sözlük imzası, **profil** (Dengeli = eski anahtar; mevcut çeviriler geçerli kaldı) + LRU boyut politikası (200.000 kayıt) |
| Stale result cancellation | ✅ (v0.1.1) | değişmedi |
| Duplicate detection | ✅ | değişmedi |
| Translation quality profiles | ✅ yeni | backend `profile`: `fast`/`balanced`/`quality` (bağlam, sonraki satır, üretim bütçesi) |
| Technical glossary | ✅ | değişmedi (289 terim) |
| Language detection | ✅ yeni | Backend `detect_language`. Türkçe satır modele gitmez; yanıtta `language` alanı. Eklentide aynı sezgisel kural. |
| Zaman damgalarına bağlama | ✅ yeni | Transkript günlüğü: track kaynağında **cue başlangıç/bitiş zamanları**, DOM kaynağında görünme anındaki medya zamanı. Seek açık satırı kapatır; ders değişimi günlüğü sıfırlar. Phase 4 notlarının temeli. |
| Seek / pause / resume / ders değişimi senkronu | ✅ | Mevcut koruma + transkript günlüğü uyumu |

Ek iyileştirmeler:
- Log rotasyonu (5 MB × 3). httpx'in her istekte yazdığı satır kaldırıldı.
- Popup'a çeviri modu seçimi eklendi. Teşhis paneline mod, ileri bakış, cue aralığı, hız, satır listesi ve transkript kaydı sayıları eklendi.
- Popup yerleşim kayması giderildi (aşağıya bakın).
- Service worker kapanırsa popup'ın sonsuza kadar "Çevriliyor…" göstermesi giderildi.

## 2. Mimari kararlar
1. **Sistem prompt'u değişmedi.** Profil ekleri (sonraki satır notu ve bloğu) kullanıcı mesajına konuyor. Böylece Ollama prefix KV cache'i, ölçülmüş kalite ve kullanıcının mevcut cache'i korunuyor.
2. **Dengeli profilin cache anahtarı v0.1 ile aynı.** Hızlı ve Kalite ayrı anahtar kullanıyor; farklı prompt'la üretilmiş çeviriler karışmıyor.
3. **İleri bakış satır sayısıyla değil, zamanla tanımlandı.** Duvar saatiyle ölçülen cue aralığı oynatma hızını zaten içeriyor. Hız değişince anında ölçekleme yapılıyor.
4. **Sonraki satırlar yalnızca liste bilindiğinde gönderiliyor** (transkript paneli veya text track). Canlı DOM modunda gelecek bilinmediği için Kalite = Dengeli + daha geniş geçmiş bağlam.

## 3. Değiştirilen dosyalar
- Backend:
  - `translator.py` (profiller, sonraki satırlar, dil, arka plan önceliği)
  - `prompts.py` (`<following>` bloğu)
  - `textutil.py` (`detect_language`, zarf etiketleri)
  - `cache.py` (profil anahtarı, budama)
  - `scheduler.py`, `schemas.py`, `main.py` (log), `config.py`, `__init__.py` (VERSION)
- Eklenti:
  - `lib/controller.js` (modlar, adaptif ileri bakış, hız, transkript günlüğü)
  - `lib/defaults.js`, `lib/util.js`, `adapters/texttrack.js` (zamanlar)
  - `content.js`, `background.js`, `popup.{html,js}`
- Betik: `start.sh` (döndürülen log + stdout ayrımı)
- Testler: `tests/backend/test_phase2_engine.py` (+15), `tests/js/phase2.test.js` (+13), `tests/e2e/run_e2e.js` (+5 senaryo, izolasyon düzeltmeleri), `tests/e2e/fake_ollama.py`
- Benchmark: `benchmarks/compare_profiles.py`, `benchmarks/resources.py`
- `VERSION` = 0.2.0, manifest 0.2.0

## 4. Test sonuçları
Son koşu: `./test.sh --real-e2e` → **çıkış 0**.

| Paket | v0.1.1 | v0.2.0 |
|---|---|---|
| Backend (sahte Ollama) | 75 | **90** |
| JS birim | 48 | **61** |
| Canlı qwen3:8b | 14 | **14** |
| E2E, sahte model | 34 | **39**: `e2e_2026-11-30T18-01-37.json` |
| E2E, gerçek model | 33 (+1 atlandı) | **38 (+1 atlandı)**: `e2e_real_2026-11-30T18-08-09.json` |
| **Toplam** | 204 | **242** |

Yeni E2E senaryoları:
- `mode_quality_uses_following_context`: modele sonraki satırlar gidiyor, yanlış kare 0
- `mode_fast_no_merge`: birleştirme yok, sonraki satır yok, ileri bakış ≤8
- `playback_rate_scales_lookahead`: 19 → 39 cue
- `transcript_log_binds_source_times`: track cue zamanları birebir
- `transcript_log_dom_media_time`: DOM'da ±0,35 sn

v0.1.x'in tüm testleri aynen geçiyor. Beklentisi değiştirilen eski test yok.

**Geliştirme sırasında testlerin bulduğu hatalar:**
1. Sonraki satır bağlamı listenin **son** N öğesinden alınıyordu (önceki bağlam fonksiyonu yeniden kullanılmıştı). Model en yakın sonraki satır yerine uzaktakileri görüyordu. Birim test yakaladı, düzeltildi.
2. Hız değişimini kapsayan cue aralığı, iki hızı karıştırarak ortalamayı yükseltiyordu. 2x'te ileri bakış 2 katı yerine 1,6 katı çıkıyordu. E2E yakaladı, düzeltildi.
3. Popup'ta yerleşim kayması: ilk durum yenilemesi uyarı ve VRAM çubuğu ekleyince içerik kayıyordu. Koordinatla tıklama (gerçek kullanıcı da) düğmeyi ıskalayabiliyordu. E2E tam koşuda deterministik biçimde tekrarlandı, teşhis dökümüyle bulundu. Çözüm: VRAM çubuğu için yer ayrıldı, test DOM tıklamasına geçti.
4. Bir E2E senaryosu başarısız olunca popup sekmesi açık kalıyordu. Ders sekmesi arka plana düşünce video durup rAF da durduğu için sonraki 9 senaryo zincirleme çöküyordu. Artık her senaryodan sonra başıboş sekmeler kapatılıyor ve ders sekmesi öne getiriliyor.

## 5. Benchmark sonuçları (gerçek qwen3:8b)

**Ölçüm koşulu:** Başka bir projenin (`~/aether_lab`) çok süreçli deneyi CPU'yu %99 doyuruyordu (load average 14–19). Bu süreçlere dokunulmadı.

### 5.1 Profil karşılaştırması: iç içe ölçüm (`benchmarks/results/profiles_20261130_200703.*`)
Her satır üç profille, dönüşümlü sırayla çevrildi. Böylece yük dalgalanması her profili eşit etkiledi. 40 satır, önceki 6 ve sonraki 3 satır gönderildi; backend profile göre kırptı.

| Profil | p50 | p90 | p95 | p99 | ort. | <1 sn |
|---|---|---|---|---|---|---|
| Hızlı | 901 ms | 1084 | 1157 | 1204 | 881 | %76 |
| Dengeli | 925 ms | 1128 | 1154 | 1208 | 901 | %66 |
| Kalite | 952 ms | 1194 | 1206 | 4536* | 1022 | %63 |

\*Tek bir aykırı satır.

**Sıralı ölçüm neden kullanılmadı:** İlk deneme (`profiles_20261130_200455`) profilleri sırayla ölçtü ve Hızlı 686 / Dengeli 850 / Kalite 959 ms verdi. Ancak load average ölçüm sırasında 2,4'ten 12'ye çıktı (CPU %19 → %98). Aradaki farkın çoğu profilden değil, yükten geliyordu. Bu yüzden karşılaştırma iç içe ölçümle yeniden yapıldı.

**Sonuç:** Model tarafında profiller arasındaki gecikme farkı küçük: Kalite, Hızlı'dan ~%6 yavaş. Modların gerçek kullanıcı farkı istemcide:
- ileri bakış ufku
- cümle birleştirme (daha uzun birimler ve daha uzun çıktı)
- sonraki satır bilgisi

### 5.2 v0.1.1 ile karşılaştırma (aynı CPU doygunluğu)
| | v0.1.1 (Phase 0, `benchmark_20261130_194056`) | v0.2.0 Dengeli |
|---|---|---|
| p50 | 920 ms | 925 ms |
| p95 | 1119 ms | 1154 ms |

Fark gürültü düzeyinde (+%0,5 p50). Kabul kriteri (p50 gerilemesi ≤ %10) **sağlandı**.

### 5.3 Kalite örnekleri (aynı satırlar)
- "The end effector position depends on the joint angles theta1 and theta2."
  - Hızlı: "Uç efektör pozisyonu eklemlerinin açıları theta1 ve theta2'ye bağlıdır."
  - **Kalite:** "Uç efektör pozisyonu, eklem açıları theta1 ve theta2'ye bağlıdır." (doğal ve doğru)
- "and a package.xml file that contains the dependencies."
  - Hızlı ve Dengeli: "ve bir package.xml dosyası içeriyor ki bu da bağımlılıkları içeriyor."
  - Kalite: "…package.xml dosyası da içeriyor ki bu dosya bağımlılıkları içeriyor." (hâlâ ağır)
- Birçok satırda üç profil aynı çıktıyı verdi. Kalite kazancı ölçülebilir ama küçük; 8B modelin sınırı belirleyici.

## 6. Güvenlik durumu
- Yeni girdiler doğrulanıyor:
  - `following` en fazla 5 öğe × 400 karakter, zarf etiketleri nötrleniyor (test edildi)
  - `profile` ve `priority` için Literal doğrulama
- Bilinen bir yerel prompt-injection yüzeyi eklenmedi: sonraki satırlar da `<subtitle>` gibi veri olarak işleniyor.
- Log artık istek satırı yazmıyor; içerik zaten yazılmıyordu.

## 7. Bilinen sorunlar
- Kalite modunun ek faydası canlı DOM modunda sınırlı, çünkü gelecek satırlar bilinmiyor. Tam faydası için transkript paneli açık olmalı.
- Adaptif ileri bakış ilk birkaç cue'da varsayılan 3 sn aralıkla başlıyor.
- Profil karşılaştırması yoğun CPU yükü altında yapıldı. Sakin makinede mutlak değerler daha düşük olur (Phase 0'da 802 ms).

## 8. Manuel doğrulama gereksinimleri (gerçek Udemy)
1. Popup → Çeviri modu → Hızlı / Dengeli / Kalite: Teşhis panelindeki "Çeviri modu" satırı değişmeli; ileri bakış Hızlı'da küçük, Kalite'de büyük olmalı.
2. Transkript paneli açıkken Kalite modunda yarım cümleler daha bütünlüklü çevrilmeli (öznel kontrol).
3. 1,5x ya da 2x hızda Teşhis → "ileri bakış" büyümeli.
4. Teşhis → "Transkript kaydı" izledikçe artmalı (Phase 4 notlarının kaynağı).

## 9. Geri dönüş adımları
1. `./stop.sh`
2. `./backup.sh --list` → `…_v0.1.1-phase1-complete.tar.gz`
3. `./backup.sh --restore backups/<dosya>` (kuru çalıştırma), ardından `--yes`
4. `chrome://extensions` → ⟳, sonra `./start.sh`

Cache uyumluluğu: v0.2.0'ın yazdığı Hızlı/Kalite kayıtları v0.1.1'de kullanılmaz ama zarar vermez. Dengeli kayıtlar iki sürümde de geçerlidir.
