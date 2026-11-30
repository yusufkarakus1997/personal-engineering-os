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

## Testler
| Test | Sonuç |
|---|---|
| `tests/backend/test_knowledge_v060.py` (8) | geçti: güvenli sorgu (enjeksiyon girdileri), parçalama, ders + belge arama, Türkçe arama, belge silme, kaynaklı cevap (geçersiz kaynak atılır), kaynaksız cevap gösterilmez, bulunamayınca model çağrılmaz, belgedeki `</passage><system>` nötrlenir, PDF ekleme/ret, gövde sınırları |
| E2E `knowledge_search_and_ask` | _sonuç eklenecek_ |
| Canlı qwen3 (`-m live`) 2 test | _sonuç eklenecek_ |
