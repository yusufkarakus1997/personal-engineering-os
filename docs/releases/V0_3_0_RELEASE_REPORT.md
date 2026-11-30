# V0.3.0 — Yerel Konuşma Tanıma (Whisper): DURUM RAPORU

Durum: **BLOCKED: kurulum ve model indirme onayı bekleniyor.** Bu sürümün çekirdeği (faster-whisper ile transkripsiyon) uygulanmadı. Talimat gereği onaysız kurulum ve indirme yapılmadı.

## 1. Doğrulanan ortam (salt okunur kontroller, 2026-11-30)
| Bileşen | Durum |
|---|---|
| `faster_whisper` / `ctranslate2` | **kurulu değil** (.venv ve sistem Python'unda) |
| Önbellekte Whisper modeli (`~/.cache/huggingface/hub`) | **yok** |
| CUDA cuBLAS | sistemde var (`libcublas.so.12`, CUDA 12.6/13.0) |
| cuDNN | **bulunamadı** (`ldconfig`). CTranslate2 GPU için `nvidia-cudnn-cu12` wheel'i (~700 MB) gerekir. |
| Test sesi için TTS (espeak-ng, pico2wave) | **yok**. Kurulum `sudo apt` gerektirir; yapılmadı. |
| Boş VRAM (qwen3 yüklüyken) | 1607–1742 MiB (Phase 0) |
| CPU | 8C/16T, ancak ölçüm sırasında başka bir proje CPU'yu %100 kullanıyordu |

## 2. Onay istenen adımlar
| # | Adım | Boyut | Not |
|---|---|---|---|
| 1 | `.venv` içine `faster-whisper` (ctranslate2, onnxruntime/VAD, av) | ~150–250 MB disk | Sistem paketlerine dokunmaz |
| 2 | Whisper modeli `base.en` | ~145 MB | İlk ölçüm için önerilen |
| 3 | Whisper modeli `small.en` | ~484 MB | Kalite/hız karşılaştırması |
| 4 | (İsteğe bağlı) GPU için `nvidia-cudnn-cu12` (+ gerekirse `nvidia-cublas-cu12`) | ~0,7–1,5 GB | Yalnızca GPU Whisper denemesi için |
| 5 | Test sesi | küçük | Seçenek A: `sudo apt install espeak-ng` (siz çalıştırırsınız). Seçenek B: kamu malı kısa bir İngilizce ses (ör. LibriSpeech örneği) indirmeme izin vermeniz. |

`medium` (~1,5 GB) ve `large-v3` (~3 GB) önerilmiyor: VRAM bütçesi dar ve CPU paylaşımlı.

## 3. Onaysız yapılan hazırlık (bu sürümde)
- **GPU iş önceliği ve önalım**: v0.4.0'da uygulandı ve test edildi (`backend/scheduler.py`, `Ticket.preemptible`). Canlı altyazı, arka plan GPU işini iptal ederek öne geçer. Whisper işleri de aynı kapıdan geçecek.
- **Sıcaklık izleme ve yetki kontrolü** (arka plan işleri için): GPU ≥85 °C iken arka plan işi bekler (`notes_max_gpu_temp`). Canlı kullanım izlenir.
- **Kaynak örnekleyici** (`benchmarks/resources.py`): CPU, RAM, VRAM, sıcaklık, güç ve süreç başına ölçüm. Whisper RTF ve kararlılık testleri için hazır.

## 4. Planlanan mimari (onaydan sonra)
1. `chrome.tabCapture` + offscreen document. İzinler `optional_permissions` ile ve yalnızca kullanıcı jestiyle istenir. Mikrofon kullanılmaz. Ses yakalanırken sekme sesi `AudioContext` üzerinden yeniden çalınır, böylece video sesi kesilmez.
2. 16 kHz mono PCM parçaları → loopback WebSocket (token ile) → backend.
3. VAD + kayan pencere (örtüşme yinelemesi giderilir) → faster-whisper (varsayılan **CPU int8**). GPU yalnızca ≥1,2 GiB boşsa ve sıcaklık normalse açılır.
4. Segment zaman damgaları video zamanına bağlanır → mevcut controller → Qwen3 çevirisi → overlay ve transkript kaydı (v0.4 notları da çalışır).
5. DRM korumalı içerikte `tabCapture` sessiz kalırsa açık hata mesajı gösterilir; koruma aşılmaz.

## 5. Kabul durumu
Bu sürümün kabul kriterleri karşılanmadı (`BLOCKED`). v0.4.0 bu sürümden bağımsız olduğu için ondan önce tamamlandı.
