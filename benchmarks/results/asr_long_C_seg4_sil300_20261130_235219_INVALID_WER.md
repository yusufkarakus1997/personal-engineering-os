# Whisper uzun çalışma — C (base.en, cuda int8_float16) — 2026-11-30T23:52:17

- 10.0 dk ses, gerçek zamanlı (10.0 dk duvar saati) · bölüt ≤4.0 s · sessizlik 300 ms · 4 iş parçacığı · load avg başlangıç 15.77
- RTF **0.057** · WER (akış) **0.551** · terim 39/70 · OOM 0 · zaman aşımı 0

| gecikme (ms) p50 / p95 / p99 | bölüt sonundan | bölüt başından |
|---|---|---|
| İngilizce altyazı | 1464.7 / 2374.9 / 2650.1 | 3822.1 / 5850.5 / 6173.6 |
| Türkçe altyazı (uçtan uca) | 2216.1 / 3238.6 / 4058.3 | 4518.6 / 6739.5 / 7269.8 |

- zamana göre p95 (TR, bölüt sonundan): [{'from_min': 0.0, 'p95_tr_end_ms': 3194.8, 'n': 49}, {'from_min': 2.5, 'p95_tr_end_ms': 3375.2, 'n': 50}, {'from_min': 5.0, 'p95_tr_end_ms': 3077.6, 'n': 47}, {'from_min': 7.5, 'p95_tr_end_ms': 3066.2, 'n': 53}]
- süreç RSS MiB: {'start': 446, 'end': 898, 'peak': 896} · CPU % ort/maks 94.2/100.0 · VRAM maks 6402 MiB · GPU °C maks 67 · llama-server RSS 3107 MiB
