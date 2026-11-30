# Phase 0 — Baseline Denetimi

Tarih: 2026-11-30 · Sürüm: 0.1.1 · Durum: **IMPLEMENTED**

## 1. Ortam (doğrulandı)
| Öğe | Değer |
|---|---|
| OS / çekirdek | Ubuntu 24.04.5, Linux 6.8 |
| GPU | RTX 4060 Laptop, 8188 MiB, sürücü 580.178.04 |
| Ollama | 0.32.9 (runner süreci artık `llama-server`) |
| Model | qwen3:8b Q4_K_M, 5320 MiB VRAM, ctx 4096 (değişmedi) |
| Backend | kullanıcının `./start.sh` süreci, 127.0.0.1:17841 (backend kodu v0.1.0) |
| Eklenti | 0.1.1, kimlik `ihpcmmiloihbbhbkokieeilgidibnmfh` |
| Git | **depo değil**: geçmiş yok, commit oluşturulmadı |
| Diğer süreçler | VS Code (Claude Code + Codex ajanları), Chrome, `~/aether_lab` deneyi (CPU'yu %100 kullanıyor). Hiçbirine dokunulmadı. |

## 2. Testler (yeniden çalıştırıldı)
`./test.sh --real-e2e` → çıkış 0:
- backend 74
- JS 47
- canlı qwen3:8b 14
- E2E sahte 30
- E2E gerçek 29 (+1 atlandı)

**Toplam 194.** Görev metnindeki "152", v0.1.0 sayısıdır.

## 3. Kaynak ölçümü (`benchmarks/results/benchmark_20261130_194056.*`)
Koşul: başka bir projenin çok süreçli deneyi CPU'yu **%100** doyuruyordu (load average 25). Bu yüzden ölçüm "gürültülü makine" senaryosudur.

| Ölçüm | Boşta | Canlı çeviri sırasında |
|---|---|---|
| Sistem CPU | %100 (yabancı yük) | %99,8 |
| RAM kullanımı | 15,5 GiB / 31 GiB | 15,7 GiB |
| VRAM | 6110 MiB (en düşük boş 1688 MiB) | 6108 MiB |
| GPU kullanımı | %2,6 | ort. %77, en yüksek %97 |
| GPU sıcaklığı | maks 59 °C | maks 69 °C |
| GPU gücü | 18 W | 58 W |
| `llama-server` CPU / RSS | %0,2 / 1067 MiB | %58,5 / 1067 MiB |

Canlı çeviri (38 satır, cache yok):

| Koşul | p50 | p95 | <1,5 sn | Üretim hızı |
|---|---|---|---|---|
| CPU doymuşken | 920 ms | 1119 ms | %100 | 46,2 tok/s |
| Önceki koşu (CPU sakin, 18:06) | 802 ms | 1124 ms | %100 | 44,1 tok/s |

- p50'deki ~%15'lik artış `llama-server`'ın CPU payından kaynaklanıyor.
- Cache isabeti 1,6 ms.
- Batch: sıralı 872 ms/satır, JSON 823 ms/satır.
- Ön çeviri sürerken canlı satır 1494 ms.

Soğuk başlangıç bu turda yeniden ölçülmedi: model kullanıcının çalışan backend'iyle paylaşılıyor. Son ölçüm 5345 ms (yükleme 4706 ms).

## 4. Geri dönüş
- `backup.sh`: tutarlı SQLite kopyalı anlık görüntü (0600). Geri yükleme kuru çalıştırmayla başlar; `--yes` ile uygulanır ve önce mevcut durumun yedeği alınır.
- Baseline anlık görüntüsü: `backups/20261130_192834_v0.1.1-baseline.tar.gz` (kuru çalıştırma: fark yok).

## 5. Eklenenler
- `status.sh`, `doctor.sh`, `token.sh` (`tools/ops.py`). Token hiçbir yerde yazdırılmıyor.
- `start.sh` artık token yazdırmıyor (güvenlik düzeltmesi).
- `benchmarks/resources.py`: CPU, RAM, VRAM, sıcaklık, güç ve süreç başına CPU/RSS örnekleyici. Benchmark'a bağlandı; kararlılık testinde de kullanılacak.
- `docs/ROADMAP.md` (aşamalar, kaynak bütçesi, onaylar, teknik borç), `docs/PROJECT_STATE.md`, `CHANGELOG.md`.
- Mesajlaşma yapısı: `docs/ARCHITECTURE.md`.

## 6. Doğurgular
- **VRAM bütçesi dar:** qwen3 yüklüyken ~1,6–1,7 GiB boş. İkinci bir GPU modeli için güvenlik payıyla ~1,2 GiB kalır.
- **CPU paylaşımlı ve zaman zaman doygun:** Whisper'ı varsayılan CPU'da çalıştırma planı, CPU yükü ölçümüyle birlikte değerlendirilmeli. Kaynak yöneticisi CPU doygunluğunu da hesaba katmalı.
- Teknik borç listesi: `docs/ROADMAP.md` §3.
