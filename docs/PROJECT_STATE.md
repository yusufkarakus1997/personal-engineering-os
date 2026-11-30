# PROJECT_STATE — Local Learning Studio

> Yeni bir oturum bu dosyadan devam etmelidir. Önce bunu, sonra `CLAUDE.md` ve `docs/ROADMAP.md` dosyalarını okuyun.
> Son güncelleme: 2026-12-01 (v0.7.0: Phase 3–7 tamam; sırada Phase 8)

## Şu anki sürüm
- Sürüm: **0.7.0** (`VERSION` + `extension/manifest.json`).
- Kullanıcının çalışan backend'i eski koddur. Yeni sürüm için:
  1. `./stop.sh && ./start.sh`
  2. Eklentiyi yenileyin (chrome://extensions).
  3. Token rotasyonu yapıldığı için eklentiyi yeniden eşleştirin: `docs/TOKEN_ROTATION.md`.
- Çalışan backend: kullanıcının kendi `./start.sh` süreci, 127.0.0.1:17841. **Dokunmayın.**
- Git: ilk commit `f9a1058` (kullanıcı onayıyla). Sonrası **commit edilmedi**: her commit için ayrı onay gerekir. Push yok.
- Yedekler: `./backup.sh --list` (en yenisi: v0.7.0).

## Aşama durumları
| Aşama | Sürüm | Durum | Rapor |
|---|---|---|---|
| Phase 0: Baseline | — | IMPLEMENTED | `releases/PHASE_0_BASELINE_AUDIT.md` |
| Phase 1: Udemy uyumluluğu | 0.1.1 | IMPLEMENTED; video altı DOM **MANUAL_REQUIRED** | `V0_1_1` |
| Phase 2: Çeviri motoru | 0.2.0 | IMPLEMENTED (gerçek Udemy MANUAL_REQUIRED) | `V0_2_0` |
| Phase 3: Whisper | 0.3.0 → 0.4.1 | IMPLEMENTED; gerçek tabCapture **MANUAL_REQUIRED** | `V0_3_0` |
| Phase 4: Ders notları | 0.4.0, 0.4.1 | IMPLEMENTED: etiketler, iş yönetimi, kararlılık. İnsan etiketli doğruluk ölçümü **MANUAL_REQUIRED** | `V0_4_0`, `V0_4_1` |
| Phase 5: Çoklu platform | 0.5.0 | IMPLEMENTED (yerel test sayfaları); gerçek YouTube/Coursera **MANUAL_REQUIRED** | `V0_5_0` |
| Phase 6: Bilgi motoru | 0.6.0 | IMPLEMENTED (FTS5/BM25, kaynaklı cevap) | `V0_6_0` |
| Phase 7: Öğrenme zekâsı | 0.7.0 | IMPLEMENTED (FSRS, kart, quiz, öğrenme durumu) | `V0_7_0` |
| Phase 8: Studio (V1.0) | — | **PLANNED, sıradaki** | |
| Phase 9: Güvenlik denetimi | — | kısmen (token rotasyonu yapıldı, sınırlar var); hız sınırlama yok | |
| Phase 10: Final | — | PLANNED | |

## Önemli tasarım kararları (ölçüme dayalı)
- **Whisper:**
  - Model base.en, cihaz "Otomatik": GPU (int8_float16, ≈+470 MiB VRAM), yetmezse CPU int8.
  - Bölütleme varsayılanı ≤8 sn; popup'ta "Düşük gecikme" ≤4 sn.
  - Gecikme hedefi ilk kelimeden ölçüldüğünde karşılanmıyor (p95 11,2 / 6,8 sn); bölüt sonundan p95 3,6 / 3,1 sn.
  - small.en önerilmez.
- **Kaynak seçimi:** `extension/lib/source-state.js`, 8 durumlu, histerezisli. Whisper yalnızca kullanıcı başlatınca ve gerçek altyazı yokken çalışır.
- **Not etiketleri:** `SOURCE_PARAPHRASED` = alıntı konumu + deterministik çapa + Qwen3 "supported". Modelin kendi kararı yetmez.
- **Not işleri:** checkpoint, retry, duraklatmada üretim, ders sonunda otomatik, tek iş/ders, yeniden başlatmada devam.
- **Diğer siteler:** yalnızca site site isteğe bağlı izin. Kurulumda geniş izin yok.
- **Bilgi motoru:** FTS5/BM25, embedding yok. Kaynak doğrulanır; bulunamazsa model çağrılmaz.
- **Çalışma:** kartlar yalnızca doğrulanmış maddelerden. Açık uçlu sorular öz değerlendirmeli. İzleme süresi öğrenme sayılmaz.

## Test sayıları (son doğrulanan)
- Backend (sahte model): 163 · JS: 79 · canlı qwen3:8b: 16 · E2E sahte: 54 · E2E gerçek model: 53 (+1 atlandı)
- Sayılar `docs/releases/V0_4_1_RELEASE_REPORT.md` §6'da güncel tutulur.

## Kritik kurallar (özet; ayrıntı CLAUDE.md)
- Push yok. Commit yalnızca onayla.
- Model indirme yok (onaysız). qwen3:8b'yi silmeyin veya değiştirmeyin.
- Token'ı asla yazdırmayın.
- Mock testleri `VERIFIED` değildir. Gerçek platform doğrulaması eksik olan `MANUAL_REQUIRED`'dır.
- Kullanıcının backend'ini ve diğer GPU/CPU süreçlerini (ör. AETHER) durdurmayın.
- Testlerde `env -u PYTHONPATH` kullanın (ROS).
- Ölçüm sürerken test çalıştırmayın: ölçümleri bozar.
- Test sesi (MIT OCW, CC BY-NC-SA 4.0) depoya girmez: `tests/audio/fixtures/` gitignore'da; manifest ve atıflar depoda.

## Sıradaki adımlar
1. **Phase 8 (V1.0 Studio):**
   - `http://127.0.0.1:17841/studio`
   - Oturum: eklenti tek kullanımlık giriş kodu alır → HttpOnly + SameSite=Strict çerez. POST'larda özel başlık + Origin kontrolü (CSRF). Host kontrolü zaten var.
   - Sayfalar: dersler, notlar, arama/soru, belgeler, tekrar, quiz, istatistik, sistem.
   - Mevcut API'ler yeniden kullanılır.
2. **Phase 9:** hız sınırlama, içe aktarma güvenliği, veri silme akışları, izin denetimi.
3. **Phase 10:** final testler, 60 dk kararlılık (gerçek model) tekrarı, V1.0 raporu.
4. **Kullanıcıdan beklenenler (MANUAL_REQUIRED):**
   - Udemy video altı DOM'u: `tools/udemy_caption_probe.js`.
   - Whisper'ı gerçek Udemy'de denemek.
   - YouTube/Coursera'yı denemek.
   - 3+ dersi `tools/notes_eval.py` ile etiketlemek.

## Test ipuçları
- Tam paket: `./test.sh --real-e2e` (~25 dk). Alt küme: `node tests/e2e/run_e2e.js --only=a,b`.
- Kararlılık: `node tests/e2e/stability.js --minutes=60 --real-model`.
- Whisper: `python tools/fetch_test_audio.py`, `benchmarks/asr_benchmark.py`, `benchmarks/asr_long.py`.
- Notlar: `benchmarks/notes_accuracy.py`, `benchmarks/notes_benchmark.py`, `tools/notes_eval.py`.
