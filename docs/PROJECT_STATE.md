# PROJECT_STATE — Local Learning Studio

> Yeni bir oturum bu dosyadan devam etmelidir. Önce bunu, sonra `CLAUDE.md` ve `docs/ROADMAP.md` dosyalarını okuyun.
> Son güncelleme: 2026-12-01 sabah (gece otonom çalışma: **v1.0.0-rc1**, Phase 3–10 uygulandı; final için manuel doğrulamalar bekleniyor). Önce `MORNING_REPORT.md`.

## Şu anki sürüm
- Sürüm: **1.0.0-rc1** (`VERSION`; manifest `version` 1.0.0 + `version_name` 1.0.0-rc1).
- Kullanıcının çalışan backend'i eski koddur. Yeni sürüm için:
  1. `./stop.sh && ./start.sh`
  2. Eklentiyi yenileyin (chrome://extensions).
  3. Token rotasyonu yapıldığı için eklentiyi yeniden eşleştirin: `docs/TOKEN_ROTATION.md`.
- Çalışan backend: kullanıcının kendi `./start.sh` süreci, 127.0.0.1:17841. **Dokunmayın.**
- Git: kullanıcı gece modunda yerel commit'e izin verdi. Gece commit'leri: `git log --oneline f9a1058..HEAD`. Push yok.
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
| Phase 8: Studio (V1.0) | 1.0.0-rc1 | IMPLEMENTED (E2E: 18 sayfa, CSP, tema, mobil) | `V1_0_0_RC1` |
| Phase 9: Güvenlik denetimi | 1.0.0-rc1 | IMPLEMENTED (`docs/SECURITY_AUDIT.md`; SEC-1 HIGH düzeltildi, hız sınırlama) | `SECURITY_AUDIT` |
| Phase 10: Final | 1.0.0-rc1 | **RC1**: otomatik testler tamam; gerçek platform doğrulamaları MANUAL_REQUIRED | `V1_0_0_RC1` |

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
- Ölçülen (2026-12-01 ~04:50):
  - backend (sahte model) 177, JS 79, canlı qwen3:8b 16
  - E2E sahte 55/55, E2E gerçek 54/54 + 1 atlama
  - 60 dk kararlılık PASS
- Ara sonuçlar ve düzeltmeler: `MORNING_REPORT.md` §5–6, §9.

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
1. **Kullanıcı:** `MORNING_REPORT.md` §17–18'deki manuel doğrulamalar (Udemy video altı, Whisper tabCapture, YouTube/Coursera, insan etiketli notlar, Studio).
2. Manuel bulgulara göre düzeltmeler → **v1.0.0 final**.
3. Whisper ara (kısmi) sonuç gösterimi (ilk kelimeden gecikme).
4. V1.1+: yalnızca `docs/V1_1_PLUS_ARCHITECTURE.md` taslağı. Kod geliştirmesine başlanmadı.

## Test ipuçları
- Tam paket: `./test.sh --real-e2e` (~25 dk). Alt küme: `node tests/e2e/run_e2e.js --only=a,b`.
- Kararlılık: `node tests/e2e/stability.js --minutes=60 --real-model`.
- Whisper: `python tools/fetch_test_audio.py`, `benchmarks/asr_benchmark.py`, `benchmarks/asr_long.py`.
- Notlar: `benchmarks/notes_accuracy.py`, `benchmarks/notes_benchmark.py`, `tools/notes_eval.py`.
