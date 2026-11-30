# Not doğruluğu: insan etiketli referans veri seti

Not hattının kendi etiketleri (Qwen3'ün anlam kontrolü dahil) **doğruluk kaynağı değildir**. Doğruluk kaynağı, her maddeyi transkriptle yan yana okuyup karar veren bir insandır. Bu klasör, bu kararlar için dosya biçimini ve örneği içerir.

- `datasets/`: gerçek ders transkriptlerinden üretilen dosyalar. **Depoya girmez** (`.gitignore`).
- `example_labeled.json`: biçim örneği. Mock ders metninden elle yazıldı. Testlerde kullanılır. **İnsan referans ölçümü değildir.**

## Akış
```bash
.venv/bin/python tools/notes_eval.py generate --fixture control_feedback --out tests/notes_eval/datasets/control_feedback.json
.venv/bin/python tools/notes_eval.py label tests/notes_eval/datasets/control_feedback.json   # kör etiketleme
.venv/bin/python tools/notes_eval.py score tests/notes_eval/datasets/*.json
```
- `generate`: yerel qwen3:8b ile notları üretir (gerçek model, birkaç dakika sürer). `--fixture`, `tests/audio/fixtures/<id>.json` dosyasındaki insan yapımı MIT OCW altyazılarını transkript olarak kullanır. `--lesson-id`, kendi kütüphanenizdeki bir dersi kullanır.
- `label`: Hattın etiketi gizlenir. Her madde için ±12 sn transkript gösterilir.
  - Cevaplar: `s` destekleniyor · `p` kısmen · `u` desteklenmiyor · `k` transkriptte yok ama doğru genel bilgi
  - Destekleniyor ve kısmen cevaplarında destekleyen saniye sorulur.
  - `f <kelime>` transkriptte arar, `?` maddeyi atlar, `q` kaydedip çıkar.

## Biçim (`ult-notes-eval/1`)
```json
{
  "format": "ult-notes-eval/1",
  "source": {"kind": "fixture|library", "id": "...", "title": "...", "license": "...", "attribution": "..."},
  "pipeline": {"stats": {}, "seconds": 0},
  "transcript": [{"t": 12.3, "en": "..."}],
  "labeller": "initials",
  "items": [{
    "id": 0, "category": "key_points|concepts|objectives|prerequisites|formulas|algorithms|terms|code|summary|ai_explanation",
    "text": "Türkçe iddia (terim/kod için İngilizce)", "t": 12.3,
    "pipeline_label": "SOURCE_EXTRACTED|SOURCE_PARAPHRASED|AI_EXPLANATION|UNVERIFIED", "pipeline_reason": null,
    "evidence": "hattın gösterdiği kaynak satırı",
    "human": "supported|partial|unsupported|ai_ok|null", "human_t": 12.3
  }]
}
```

## Metrikler (`score`)
Pozitif tahmin: hat maddeyi doğrulanmış ders içeriği olarak gösteriyor (`SOURCE_EXTRACTED` veya `SOURCE_PARAPHRASED`). Pozitif gerçek: insan "supported" dedi.

| Metrik | Tanım |
|---|---|
| precision / recall / F1 | standart |
| **false_verification_rate** | doğrulanmış gösterilen ama insanın desteklemediği maddeler ÷ insanın desteklemediği tüm maddeler. **Öncelikli hata.** |
| unsupported_claim_rate | insanın "kısmen" ya da "desteklenmiyor" dediği maddeler ÷ etiketlenen tüm maddeler. Filtre öncesi model çıktısının uydurma oranıdır. |
| shown_unsupported_rate | kullanıcının doğrulanmış olarak gördüğü maddelerde desteklenmeyen oranı (= 1 − precision) |
| timestamp_accuracy | doğrulanmış maddelerden, zamanı insanın işaretlediği destek zamanına ±5 sn yakın olanların oranı |

`ai_explanation` maddeleri doğruluk metriklerine girmez. Zaten ayrı bölümde ve "doğrulanmadı" etiketiyle gösterilirler.
