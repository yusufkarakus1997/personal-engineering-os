# V0.4.0 — Otomatik Ders Notları

Tarih: 2026-11-30 · Durum: **IMPLEMENTED** (mock E2E + gerçek model benchmark). Gerçek Udemy'de kayıt, başlık ve `?start=` davranışı **MANUAL_REQUIRED**. Not: V0.3.0 (Whisper) onay bekliyor; bu sürüm ondan bağımsız.

## 1. Tamamlanan özellikler
| Spesifikasyon | Durum | Ayrıntı |
|---|---|---|
| Ders başlığı, platform, kurs | ✅ (başlık en iyi çaba) | URL'den kurs slug'ı ve ders kimliği. Başlık: Udemy müfredat öğesi, yoksa sayfa başlığı (Udemy işaretlemesi doğrulanmadı) |
| İzleme süresi | ✅ | Oynatılırken duvar saatiyle birikir (gönderim başına ≤1 saat) |
| Zaman damgalı transkript | ✅ | v0.2.0 günlüğü → 15 sn'de bir, ders değişiminde ve sekme gizlendiğinde backend'e yazılır. EN + TR, başlangıç ve bitiş. |
| Türkçe özet, kavramlar, terimler, formüller (LaTeX), algoritmalar, kod, hedefler, önemli noktalar, ön koşullar | ✅ | Qwen3 + JSON şeması. Parça başına iki sınırlı çağrı ve (çok parçalıysa) bir özet çağrısı. |
| Uydurmayı engelleme | ✅ (kısmen, bkz. sınırlar) | Her öğe bir transkript zaman damgasına bağlanmalı. Terim transkriptte geçmeli. Kod ≥%80 birebir olmalı. Atılan öğe sayısı notta yazar. |
| Markdown ve PDF | ✅ | MD: zaman damgaları `?start=` bağlantısı. PDF: sistem Chrome'u headless, yeni bağımlılık yok. |
| LaTeX formüller | ✅ | `$$…$$` blokları ve notlar sayfasında kod bloğu |
| Kod orijinal biçimiyle | ✅ | Kod blokları kaçışsız saklanır, çizimde `textContent` kullanılır |
| Ders sırasında zaman damgalı kişisel not | ✅ | Popup → videodaki ana not (zaman, içerik betiğinden alınır) |
| Notlardan videoya dönüş | ✅ (mock) | Zaman damgası düğmesi → service worker → ders sekmesi `currentTime`. Sekme yoksa `?start=` ile açılır (gerçek Udemy'de doğrulanmadı). |
| Canlı çeviriyi bozmama | ✅ ölçüldü | Boşta bekleme (20 sn) + önalım + sıcaklık eşiği (bkz. §5) |

Ek: kütüphane veritabanı (`data/library.sqlite3`, şema sürümlü migration), ders silme (kalıcı), yeniden başlatmada yarım kalan işlerin "failed" işaretlenmesi, Notlar sayfası (`notes.html`), API uç noktaları `/api/library/*`.

## 2. Mimari kararlar
1. **Ayrı kütüphane veritabanı ve migration çalıştırıcısı.** Çeviri cache'inden bağımsız; Phase 6–8 aynı şemayı geliştirecek.
2. **Parçalama `num_ctx` 4096'ya göre yapılıyor.** Model hiç yeniden yüklenmiyor (~1500 giriş + ~400 sistem + 1000 çıkış token).
3. **Parça başına iki sınırlı çağrı** (anlama / teknik), `maxItems` + `maxLength` ile. Tek çağrı denemesi gerçek modelde 512 ve 1200 token sınırlarına takılıp kesiliyordu (ölçüldü). Kesilen JSON onarılarak kurtarılıyor.
4. **GPU önalımı.** Arka plan işi `preemptible`. Canlı istek gelince HTTP çağrısı kapatılıyor (Ollama üretimi durduruyor) ve parça sonra yeniden deneniyor. Neden gerekli: önalım olmadan ölçülen en kötü durumda canlı altyazı 12,6 sn bekledi.
5. **Atıf.** Transkript, ders değişiminden önce o dersin meta verisiyle gönderiliyor (URL yeni derse geçmiş olsa bile). Ders değişiminden sonra önceki dersin son altyazısı 2 sn boyunca kayda alınmıyor (DOM gecikmesi). Video öğesi değişimi kayıt sınırı sayılıyor.
6. **Güvenli çizim:**
   - Notlar sayfası yalnızca `textContent` kullanır.
   - HTML/PDF dışa aktarımı her şeyi kaçışlar ve `default-src 'none'` CSP taşır.
   - Markdown'da `<` ve `>` ters eğik çizgiyle kaçışlanır.

## 3. Değiştirilen dosyalar
- Backend:
  - yeni: `library.py`, `notes.py`
  - değişen: `main.py` (uç noktalar), `scheduler.py` (önalım), `ollama_client.py` (çağrı başına sınır ve zaman aşımı), `translator.py` (canlı etkinlik), `security.py` (oturum gövde sınırı 512 KiB), `schemas.py`, `config.py`
- Eklenti:
  - yeni: `notes.html`, `notes.js`, `notes.css`
  - değişen: `content.js` (kaydedici, komutlar, atıf), `background.js` (oturum, komutlar, kütüphane), `popup.{html,js}`, `lib/controller.js` (kayıt koruması), `lib/defaults.js`, `lib/util.js`
- Testler:
  - `tests/backend/test_library_notes.py` (yeni)
  - `tests/js/controller.test.js`, `tests/js/phase2.test.js`
  - `tests/e2e/run_e2e.js` (+4 senaryo), `tests/e2e/fake_ollama.py`
- Benchmark: `benchmarks/notes_benchmark.py`

## 4. Test sonuçları
Son koşu: `./test.sh --real-e2e` → **çıkış 0**.

| Paket | v0.2.0 | v0.4.0 |
|---|---|---|
| Backend (sahte Ollama) | 90 | **117** |
| JS birim | 61 | **63** |
| Canlı qwen3:8b | 14 | **14** |
| E2E, sahte model | 39 | **43**: `e2e_2026-11-30T18-57-30.json` |
| E2E, gerçek model | 38 (+1 atlandı) | **42 (+1 atlandı)**: `e2e_real_2026-11-30T19-04-34.json` |
| **Toplam** | 242 | **279** |

Yeni E2E senaryoları:
- `lesson_recording_to_library`: iki ders, SPA ders değişimi. Atıf, çift kayıt ve "önceki dersin son altyazısı" kontrolleri yapılıyor.
- `record_lessons_off`
- `user_note_at_current_time`
- `notes_generation_and_jump_to_time`: notlar sayfasında üretim, zaman damgasına tıklayınca ders videosu o ana sarılıyor. Gerçek qwen3:8b ile de geçti.

Beklentisi değiştirilen eski test: `lesson change does not hold back identical text` → iki teste ayrıldı. Ders değişiminde de seek koruması geçerli; aynı ilk altyazı 250 ms sonra gösteriliyor. Gerekçe: §4, hata 5.

**Testlerin bulduğu hatalar (düzeltildi):**
1. **Not çağrısı 512 token'da kesiliyordu:** çeviri tavanı not çağrılarına da uygulanıyordu, sonuç boş not. Sahte model testleri bunu göremedi; gerçek model benchmark'ı yakaladı.
2. **Model transkripti İngilizce kopyalıyordu:** bütçe tükeniyordu. Çözüm: şema sınırları, alan sırası ve açık Türkçe kuralı.
3. **Uzun çağrılar 30 sn'lik istek zaman aşımına takılıyordu:** çağrı başına zaman aşımı eklendi.
4. **Canlı altyazı 12,6 sn bloklanıyordu:** zorla not üretimi sırasında. GPU önalımı eklendi.
5. **Ders değişiminde atıf hatası:** önceki dersin DOM'da kalan son altyazısı yeni dersin transkriptine yazılıyordu. Seek koruması ders değişiminde de etkin kaldı ve 2 sn'lik kayıt koruması eklendi. Ayrıca aynı satırın milisaniyeler arayla iki kez yazılması backend'de birleştiriliyor.
6. **PDF hiç oluşmuyordu:** `--blink-settings=scriptEnabled=false` bayrağı yüzünden. Bayrak kaldırıldı, CSP meta etiketi eklendi.
7. **Markdown dışa aktarımı transkriptteki `<script>` etiketini ham bırakıyordu:** kaçışlandı.

## 5. Benchmark sonuçları (gerçek qwen3:8b, `benchmarks/results/notes_20261130_214750.*`)
| Ölçüm | Değer |
|---|---|
| 40 satırlık (~2 dk) ders, boşta not üretimi | **30,1 sn**, 1 parça, 2 çağrı, kesilen çağrı 0 |
| Üretilen öğeler | 6 önemli nokta, 3 kavram, 8 terim, 1 algoritma, 3 kod, 3 hedef, 3 ön koşul |
| Dayanaksız diye atılan | 0 (bu transkriptte) |
| Canlı gecikme, normal | p50 731 / p95 1027 ms |
| Canlı gecikme, **zorla** not üretimi sırasında (40 sn, 2 sn'de bir altyazı) | p50 1075 / p95 1265 / maks 1321 ms; 14 önalım |
| Önalımsız ölçülen en kötü durum (aynı gün) | **12 618 ms** |

Ek gecikme ~340 ms: iptal süresi ve çeviri prompt'unun önbelleğinin yeniden değerlendirilmesi. Gerçek kullanımda not üretimi izleme sırasında başlamadığı için bu senaryo nadirdir.

Örnek çıktı (gerçek model):
- Özet: "ROS 2'nin ilk düğümü Python ve rclpy kütüphanesi ile yazıldı. Düğümde bir timer kullanılarak her saniye bir mesaj yazdırıldı…"
- Kod (transkriptten birebir): `ros2 pkg create my_robot_controller --build-type ament_python`, `colcon build --symlink-install`

## 6. Güvenlik durumu
- Tüm veriler yerel (`data/library.sqlite3`). Dışarı gönderim yok.
- Girdi doğrulaması:
  - slug, ders kimliği, URL yolu için regex
  - segment başına ve gövde boyutu sınırları
- Transkript prompt'ta veri zarfında. Model talimatları uygulamaz. Model çıktısı da güvenilmez kabul edilir ve kaçışlanır.
- Kalıcı silme var. Yedek: `./backup.sh` kütüphane veritabanını da tutarlı biçimde kopyalar.

## 7. Bilinen sorunlar / sınırlar
- **Anlamsal ekleme:** Kavram açıklamaları zaman zaman modelin genel bilgisini içerir (ör. "ROS 2'de düğümler bağımsız birimlerdir"). Zaman damgası doğrulaması bunu ayırt edemez. Notlar "transkriptten üretilmiştir" diye etiketlidir, ama kelimesi kelimesine doğrulanmış değildir.
- Ders başlığı ve kurs başlığı en iyi çaba ile alınıyor; Udemy işaretlemesi doğrulanmadı.
- Sekme kapatılırken son ≤15 sn'lik kayıt kaybolabilir (görünürlük ve sayfa çıkış yüklemesi en iyi çaba).
- Notlar sayfası sade bir arayüz; Phase 8'deki panelle birleştirilecek.
- Uzun dersler parçalara bölünür; parçalar arası bağlam yalnızca özet birleştirme çağrısında kurulur.

## 8. Manuel doğrulama (gerçek Udemy)
1. Bir dersi 1–2 dk izleyin.
   - Popup → Teşhis → "Transkript kaydı … son kayıt X sn önce" artmalı.
   - Notlar sayfasında ders, doğru başlık ve kursla görünmeli.
2. Videoda bir anda popup → kişisel not ekleyin. Notlar sayfasında doğru zamanla görünmeli.
3. Bir sonraki derse geçin. Önceki dersin satırları yeni dersin altında görünmemeli.
4. Videoyu duraklatın → **Notları üret** → ~30 sn/2 dk ders. Durum "Bekliyor" ise video oynuyordur.
5. Not içindeki `[mm:ss]` düğmesine tıklayın → Udemy sekmesi o ana sarmalı. Sekmeyi kapatıp tekrar deneyin: `?start=` ile açılmalı (doğrulanmadı).
6. Markdown ve PDF indirin; formüller ve kod bloklarını kontrol edin.

## 9. Geri dönüş
1. `./stop.sh`
2. `./backup.sh --restore backups/<…_v0.2.0-complete.tar.gz>` (kuru çalıştırma), ardından `--yes`
3. Eklentiyi yenileyin.

`data/library.sqlite3` v0.2.0'da kullanılmaz. Silmek isterseniz önce yedek alın.
