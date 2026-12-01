# V1.5.0 — Academic Research Studio

**Durum:** IMPLEMENTED, otomatik testli.
**MANUAL_REQUIRED:**
- gerçek makalelerinizle kullanım (20 makalelik kaynak doğruluğu değerlendirmesi)
- OpenAlex anahtarı

**Tarih:** 2026-12-01.
**Test verisi:**
- Testlerdeki makale, Chrome ile üretilmiş **sentetik** bir PDF'tir.
- Ağ adaptörü testleri sahte HTTP taşımacısıyla (MockTransport) yapıldı.
- Gerçek ağa yalnızca tek seferlik doğrulama çağrıları yapıldı (§6).

## 1. Tamamlanan özellikler
- **PDF içe aktarma** (yerelde `pdftotext` ve `pdfinfo`):
  - sayfa sayfa metin (sayfa numarası korunur)
  - metadata: başlık (dosya adı gibi görünen PDF başlıkları yok sayılır), yazar, yıl, DOI, arXiv kimliği, özet, anahtar kelimeler
  - bölümler: özet, giriş, ilgili çalışmalar, yöntem, deneyler, sonuçlar, tartışma, sınırlılıklar, sonuç, kaynakça; Türkçe başlıklar dahil
  - kaynakça girdileri ([n] ya da "n." biçimi; DOI ve yıl)
  - formüller (denklem numarası ya da matematik sembolü yoğunluğu), tablo ve şekil başlıkları
  - **Aynı makale iki kez eklenmez** (sha256 ve DOI). Taranmış PDF açıkça reddedilir (OCR yok).
- **Kaynaklı soru-cevap:**
  - BM25 ile ilgili sayfalar bulunur; model yalnızca numaralı pasajlardan cevap verir.
  - Listede olmayan kaynak numaraları atılır.
  - **Sayfa bulunamazsa model hiç çağrılmaz:** kaynak uydurulmaz.
- **Bölüm özeti (model):** her madde, verilen sayfalardan birine referans vermek zorundadır; referanssız ya da yanlış sayfalı maddeler atılır. Özet `model` etiketli not olarak saklanır.
- **Araştırma yönetimi:**
  - araştırma konusu, sorusu ve hipotezler
  - literatür notları, kanıt, açık problem, çelişki, deney planı, boşluk adayı
  - makale karşılaştırma tablosu (yöntem, veri, metrik, sonuç, sınırlılık, sayfa)
  - literatür arama günlüğü (tarih, veri tabanı, sorgu)
- **Boşluk iddiası kuralları:**
  - "Olası boşluk" etiketi ancak şu koşullarla verilir: ≥ 10 okunmuş makale, ≥ 3 kayıtlı arama, ≥ 2 farklı veri tabanı ve karşıt not olmaması.
  - Koşullar sağlansa bile "kesin değildir" yazar. Aksi halde "Kanıt yetersiz: literatürde boşluk var denemez".
- **Dışa aktarma:**
  - BibTeX: LaTeX özel karakterleri kaçışlı; Türkçe harfler anahtarda ASCII'ye çevrilir; arXiv `eprint`.
  - Markdown kaynakça.
- **Şablonlar:** iki Markdown taslak, proje verilerinden doldurulur.
  - TÜBİTAK tarzı başvuru taslağı: özet, özgün değer, yöntem, iş paketleri, riskler, yaygın etki.
  - Teknik rapor taslağı.
  - Her ikisi de "resmî form değildir, güncel çağrı belgesini kontrol edin" notu ve boşluk kanıt durumunu içerir.
- **İsteğe bağlı metadata adaptörleri** (Crossref, arXiv, OpenAlex). **Varsayılan kapalı.**
  - Önce önizleme gösterilir, ardından onay (`confirm`) gerekir.
  - Yalnızca yazılan DOI, arXiv kimliği ya da başlık gönderilir. E-posta, token ve kişisel veri gönderilmez; User-Agent geneldir.
  - Yönlendirme izlenmez, yanıt 1 MB ile sınırlı, yalnızca metadata alınır (tam metin indirilmez).
  - Her çağrı audit log'a yazılır. Ana anahtar: `ULT_OS_NETWORK_ADAPTERS=0` ile tamamen kapatılır.

## 2. API koşulları ve uygulanan sınırlar (uygulamadan önce kontrol edildi, 2026-12-01)
| Sağlayıcı | Sağlayıcı kuralı | Uygulamadaki sınır |
|---|---|---|
| Crossref REST | Herkese açık havuz iletişim bilgisi istemez. DOI sorgusu 5/sn, arama 1/sn, eşzamanlılık 1; aşımda 429 ([erişim belgesi](https://crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/), [oran sınırı duyurusu](https://crossref.org/blog/announcing-changes-to-rest-api-rate-limits/)) | DOI ≤ 4/sn, arama ≤ 0,9/sn, tek bağlantı, 429'da `Retry-After` kadar bekleme, günlük 500. Polite havuza katılınmaz (e-posta gerekir). |
| arXiv API | 3 saniyede 1 istek, tek bağlantı ([kullanım koşulları](https://info.arxiv.org/help/api/tou.html)) | 3,1 sn aralık, tek bağlantı, 429/503'te bekleme, günlük 300 |
| OpenAlex | 2026-02-13'ten beri API anahtarı zorunlu (ücretsiz) ([duyuru](https://groups.google.com/g/openalex-users/c/rI1GIAySpVQ), [kimlik doğrulama](https://developers.openalex.org/api-reference/authentication)) | Anahtar yoksa istek gönderilmez. Anahtar Studio'dan girilir ve hiçbir yanıtta geri gösterilmez. |

Kaynaklar arasında küçük farklar vardı (ör. polite havuzun eşzamanlılığı). Bu yüzden en tutucu değer seçildi; çalışma anında `X-Rate-Limit-*` başlıkları da kaydedilir.

## 3. Dosyalar
- **Eklenen:**
  - `backend/modules/research/` (pdfparse, adapters, spec, service, router, module)
  - `studio/modules/research.js`
  - `tests/backend/eos/test_research.py`

## 4. Veritabanı
`research` v1, 7 tablo:
- `rs_papers`
- `rs_pages` (makale → CASCADE; tam metin aranabilir)
- `rs_references`, `rs_extracts`
- `rs_projects`
- `rs_notes` (proje → CASCADE, makale → SET NULL)
- `rs_comparisons`

İçe aktarmadan önce otomatik OS DB yedeği alınır.

## 5. Testler
**`test_research.py`:** 5 test geçti.
- PDF: başlık, DOI, 3 sayfa, bölüm türleri ve sayfaları, 2 kaynakça girdisi (DOI ve yıl), formül/tablo/şekil; tekrar → 409, PDF olmayan dosya → 422
- soru-cevap: geçersiz kaynak numarası atılır; sayfa yoksa model çağrılmaz; "yetersiz" cevap boş kalır
- özet: sayfasız ve yanlış sayfalı maddeler atılır
- boşluk kuralları, BibTeX kaçışları ve Türkçe anahtar, Markdown, iki şablon
- ağ: varsayılan kapalıyken hiçbir istek çıkmaz; önizleme istek göndermez; onaysız istek reddedilir; Crossref ayrıştırma; e-posta ve token gönderilmez; 429 sonrası bekleme; arXiv 3 sn aralığı; OpenAlex kapalı; içe aktarma `imported`; audit kaydı

**E2E `studio_os_labs`:** Araştırma sekmeleri (makaleler, soru-cevap, projeler, ağ, dışa aktarma) hatasız.

## 6. Gerçek ölçüm (tek seferlik, kamuya açık kimliklerle)
| Çağrı | Sonuç |
|---|---|
| Crossref `10.1115/1.3662552` (Kalman, 1960) | 0,51 sn; başlık ve yıl doğru; sağlayıcı başlığı `x-rate-limit-limit: 5`, `interval: 1s` |
| arXiv `1706.03762` | 0,25 sn; "Attention Is All You Need", 2017 |
| OpenAlex (anahtarsız) | gönderilmedi: `api_key_required` |

## 7. Güvenlik
- **Gövde ve hız sınırları:**
  - PDF gövdesi en fazla 8 MiB (içe aktarma sınırı); `import` hız sınırı 20/dk
  - soru-cevap ve özet `model_heavy`, ağ çağrıları `network` (20/dk)
- **Prompt enjeksiyonu:** makale metni prompt'a veri olarak girer; `<` işaretleri nötrleştirilir.
- **arXiv Atom:** Python'un ElementTree'si ile okunur; dış varlık çözümlenmez, yanıt 1 MB ile sınırlı.
- **Erişim korumaları aşılmaz:** yalnızca kullanıcının elindeki PDF eklenir, yayıncı sitelerinden tam metin indirilmez.

## 8. Bilinen sınırlamalar
- **Metadata:** PDF'ten sezgiseldir; iki sütunlu düzenlerde başlık veya özet hatalı olabilir. Kullanıcı düzeltir.
- **Formül:** yalnızca satır düzeyinde algılanır; LaTeX'e dönüştürülmez.
- **OCR yok:** taranmış PDF eklenemez.
- **Arama:** Türkçe soru ile İngilizce makale arasında BM25 terim eşleşmesine bağlıdır; Türkçe sorularda İngilizce anahtar kelimeler kullanın.

## 9. Kullanıcı müdahalesi
- **OpenAlex:** ücretsiz anahtarı openalex.org/settings/api adresinden alıp Studio → Araştırma → Dış metadata bölümüne girin (MANUAL_REQUIRED).
- **MANUAL_REQUIRED:** 20 gerçek makale ile soru-cevap kaynak doğruluğunu insan değerlendirmesiyle ölçün.

## 10. Geri dönüş
`./stop.sh && ./os_db.sh rollback research 0 --yes`. Ağ adaptörlerini tamamen kapatmak için `.env` dosyasına `ULT_OS_NETWORK_ADAPTERS=0` ekleyin.
