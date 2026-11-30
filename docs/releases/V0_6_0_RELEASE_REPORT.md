# V0.6.0 — Kişisel bilgi motoru

**Durum: IMPLEMENTED.** Yerel, ağ yok, yeni model indirmesi yok. Gömme (embedding) modeli kullanılmadı, çünkü indirme onay gerektirir. BM25 yeterli olmazsa bu ayrıca değerlendirilecek.

## Mimari
- **Dizin (migration 3):**
  - `segments_fts`: transkript satırları, `en` + `tr` sütunları.
  - `chunks_fts`: kullanıcı belgeleri, ~900 karakterlik parçalar.
  - İkisi de harici içerikli FTS5 tablosu, `unicode61 remove_diacritics 2`. Tetikleyicilerle senkron; mevcut veri `rebuild` ile dizinlendi.
  - Ders silinince satırları dizinden de silinir (test edildi).
- **Sorgu güvenliği:** `fts_query`. Kullanıcı metni kelimelere bölünür; her kelime tırnak içine alınır ve OR ile birleştirilir. FTS operatörü, sütun filtresi ya da sözdizimi hatası oluşamaz.
- **Arama:** BM25 sıralaması. Ders isabetleri ±8 sn içindeki komşu satırlarla bağlam kazanır. Aynı ders anı tek sonuç olur.
- **Soru-cevap** (`backend/knowledge.py`):
  1. Türkçe soru → qwen3 ile 3–8 İngilizce anahtar kelime (transkriptler İngilizce). Türkçe kelimeler de TR sütununda aranır.
  2. En iyi 6 parça → `<passage n=… source=… t=…>` zarfında (`<` nötrlenir) → JSON şemalı cevap:
     - `course_answer`
     - `citations`
     - `insufficient`
     - `general_knowledge`
  3. Doğrulama: var olmayan kaynak numaraları atılır. Geçerli kaynağı olmayan ya da "yetersiz" denen cevap ders içeriği olarak **gösterilmez**.
  4. Hiçbir şey bulunamazsa ders cevabı üretilmez ve model çağrılmaz. Genel bilgi yalnızca istenirse, ayrı bölümde döner.
  - Öncelik: `prefetch`. Canlı altyazı yine önce gelir.
- **Belgeler:** Markdown, metin, kod ve PDF.
  - PDF metni sistemdeki `/usr/bin/pdftotext` ile çıkarılır; yeni Python bağımlılığı yok.
  - En fazla 400.000 karakter; yükleme yolu için ayrı gövde sınırı 4 MiB.
  - İçerik güvenilmeyen veridir.

## Retrieval ölçümü (`benchmarks/retrieval_eval.py`, gerçek qwen3, 2026-12-01)
**Kurulum:**
- 9 MIT OCW kesiti (yalnızca İngilizce transkript; Türkçe çeviri yok, en zor durum) ders olarak yüklendi.
- 22 sorgu: 10 İngilizce, 9 Türkçe, 3 terim/kod (`tests/knowledge_eval/queries.json`; geliştirici yazdı).
- "İlgili" tanımı: doğru ders ve sorgunun anahtar ifadesinin geçtiği satıra ±10 sn.

| grup | yöntem | P@5 | R@5 | MRR | doğru ders ilk 5'te |
|---|---|---|---|---|---|
| tümü | ham BM25 | 0,455 | 0,685 | 0,754 | 0,818 |
| tümü | **BM25 + qwen3 İngilizce anahtar kelime** | **0,555** | **0,846** | **0,883** | **1,000** |
| İngilizce | ham | 0,640 | 0,906 | 0,933 | 1,000 |
| İngilizce | anahtar kelime | 0,620 | 0,906 | 0,933 | 1,000 |
| Türkçe | ham | 0,244 | 0,356 | 0,472 | 0,556 |
| Türkçe | **anahtar kelime** | **0,511** | **0,750** | **0,861** | **1,000** |
| terim/kod | ham | 0,467 | 0,933 | 1,000 | 1,000 |
| terim/kod | anahtar kelime | 0,467 | 0,933 | 0,778 | 1,000 |

- **Türkçe↔İngilizce:** Türkçe soru, İngilizce transkriptte ham BM25 ile zayıf (MRR 0,47). qwen3 ile çıkarılan İngilizce anahtar kelimeler bunu 0,86'ya çıkarıyor. Transkriptin Türkçe çevirisi kayıtlıysa (canlı izlemede kaydedilir) Türkçe kelimeler doğrudan da eşleşir.
- **Kural:**
  - Anahtar kelime şu durumlarda istenir: dil tespiti İngilizce demiyorsa **veya** ham arama 3'ten az sonuç veriyorsa.
  - Neden: Türkçe karakter içermeyen Türkçe sorular ("birinci mertebe diferansiyel denklem") İngilizce sanılıyordu; ilk ölçümde 2 Türkçe soru bu yüzden çevrilmemişti.
  - Bedeli: tek kelimelik terim sorgularında genişletme sıralamayı bir miktar bulandırıyor (MRR 1,0 → 0,78). Doğru ders yine ilk 5'te.
- **Embedding kararı:** Bu ölçümle BM25 + sorgu çevirisi yeterli görüldü (doğru ders ilk 5'te %100, MRR 0,88). Gömme modeli indirmek (onay gerektirir) şu an gerekli değil. Gerçek kullanıcı kütüphanesinde ölçüm yapılınca yeniden değerlendirilmeli.
- **Ek düzeltme:** Anahtar kelime çağrısında 80 token sınırı JSON'u kesiyordu; canlı testte boş anahtar kelime görülmüştü. Sınır 160'a çıkarıldı ve kesik JSON onarılıyor.
- **Tekrar belge kontrolü:** boşlukları normalleştirilmiş metnin SHA-256'sı (migration 5). Aynı içerik 409 `duplicate_document` döner; belge silinince yeniden eklenebilir.

## Testler
| Test | Sonuç |
|---|---|
| `tests/backend/test_knowledge_v060.py` (9) | geçti: güvenli sorgu (enjeksiyon girdileri), parçalama, ders + belge arama, Türkçe arama, belge silme, kaynaklı cevap (geçersiz kaynak atılır), kaynaksız cevap gösterilmez, bulunamayınca model çağrılmaz, belgedeki `</passage><system>` nötrlenir, PDF ekleme/ret, gövde sınırları |
| E2E `knowledge_search_and_ask` | PASS (sahte ve gerçek model): arama → kaynaklı cevap ("Kaynak: [1]") → kaynak zaman düğmesi videoyu 5,0 sn'ye sardı |
| Canlı qwen3 (`-m live`) 2 test | geçti: Türkçe soru "PID denetleyicide integral terimi ne işe yarar?" → doğru satırlar [1][2] ile Türkçe cevap (2,5 sn); ilgisiz soru (quaternion slerp) → cevap üretilmedi |
