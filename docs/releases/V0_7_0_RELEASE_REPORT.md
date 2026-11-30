# V0.7.0 — Öğrenme zekâsı

**Durum: IMPLEMENTED.** Gerçek kullanımda öğrenme etkisi ölçülmedi; bunun için zaman ve kullanıcı verisi gerekir.

## Aralıklı tekrar: FSRS-4.5 (`backend/fsrs.py`)
- Açık algoritma (open-spaced-repetition, MIT). Saf Python ve yayımlanmış 17 varsayılan ağırlık kullanıldı.
- Formüller modül başında yazılı: R(t,S), başlangıç S/D, ortalamaya dönüş, başarı/unutma kararlılığı, aralık.
- Testler iki türlü:
  - Elle hesaplanmış değerler: R(S,S)=0,9; D0; %90 hedefte I=S; başarı kararlılığı formülü.
  - Özellikler: Again < Hard < Good < Easy; vadesinde R≈0,9; aralıklar büyür; Again kararlılığı düşürür; D ∈ [1,10].
- Parametre optimizasyonu (kişisel ağırlık eğitimi) yok. Yeterli tekrar geçmişi birikince ayrıca değerlendirilebilir.

## Kartlar ve quiz (`backend/study.py`)
- **Kartlar:** yalnızca `SOURCE_EXTRACTED` / `SOURCE_PARAPHRASED` not maddelerinden; `AI_EXPLANATION` ve `UNVERIFIED` asla. `UNIQUE(lesson, front)` ile tekrar yok.
- **Quiz:** qwen3, JSON şema; tek sınırlı çağrı (num_ctx değişmez, öncelik prefetch). Her soruda birebir İngilizce alıntı şartı aranır ve transkriptte bulunmalıdır.
  - Çoktan seçmeli: 4 farklı seçenek, geçerli doğru indeks. "Doğru" seçenek kaynak satırına karşı çapa kontrolünden geçer (yanlış sayı ya da ad varsa atılır).
  - Açık uçlu ve kod: örnek cevap gösterilir, **öğrenci kendini değerlendirir**. Model öğrenciyi notlamaz; sebebi: 8B bir modelin notlaması doğrulanmış değil.
  - Atılan soru sayısı kullanıcıya gösterilir.
- **Öğrenme durumu:** 0,5·quiz başarısı + 0,3·ortalama FSRS hatırlama + 0,2·öz değerlendirme. Yalnızca mevcut girdilerle ağırlıklandırılır.
  - İzleme süresi bu hesaba **hiç** girmez. Yalnızca izlenmiş bir ders "ölçüm yok" gösterir (test edildi).

## Testler
| Test | Sonuç |
|---|---|
| `tests/backend/test_study_v070.py` (6) | geçti: FSRS elle hesap + özellikler, kart kuralları, quiz doğrulaması (dayanaksız / tekrarlı seçenek / yanlış sayılı doğru seçenek / cevapsız → atılır, zaman alıntıdan), uçtan uca akış (kart → tekrar → quiz → öz değerlendirme → durum), izleme süresinin öğrenme sayılmaması |
| E2E `study_cards_review_and_quiz` | PASS (sahte ve gerçek model): kart → tekrar → quiz (gerçek modelde 4 soru, dayanaksız 1 soru atıldı) → öz değerlendirme → öğrenme durumu |
| 1.0-rc1 ekleri | `/api/study/plan` (saat dilimi: 23:30 / 00:30 İstanbul sınırı testli), geçmiş, yanlış cevaplar (seçilen şık, migration 6), öğrenilmiş terimler: `test_study_v070.py` toplam 8 test |
