# Udemy Local Translator — v0.1.1 Sürüm Raporu
## Udemy altyazı konumu uyumluluk düzeltmesi

Tarih: 30 Kasım 2026 · Kapsam: yalnızca eklentinin altyazı algılama katmanı. **Backend, token, Ollama ve Qwen3 yapılandırması değiştirilmedi** (`backend/`, `data/`, `.env`, Ollama dosyalarına dokunulmadı).

> **Doğrulama durumu**
> - "Videonun altında göster" modunun **gerçek** DOM işaretlemesi **doğrulanmadı.** Elimdeki gerçek bilgi yalnızca sizin gözlemleriniz: `textTracks.length = 0`; `#lecture-76162011-captions-display-container` var ama boş.
> - Bu sürüm, video altı yapısı için üç **varsayımsal** mock varyantı ve bilinmeyen işaretlemeyi bulan bir sezgisel yedekle test edildi.
> - Gerçek doğrulama sizde: [Bölüm 6](#6-gerçek-udemy-doğrulaması-devtools-teşhis-komutları).

---

## 1. Kök neden

`extension/adapters/dom-captions.js` (v0.1) iki hata içeriyordu:

1. **Boş kapsayıcıda erken çıkış.** `findCueElements()`, selector listesinde ilk eşleşen öğe bulunduğu anda dönüyordu (`if (list.length) return …`). Metnin boş olup olmadığına bakmıyordu.
   - Video altı modunda `[data-purpose="captions-cue-text"]` video üzerinde yok.
   - Sıradaki `[id$="-captions-display-container"]` **boş da olsa** eşleşiyor ve arama orada bitiyordu.
   - Sonuç: metin her zaman `''` okunuyor, hiçbir şey çevrilmiyordu. Bu, sizin gözleminizle birebir örtüşüyor.
2. **Dar gözlem kapsamı.** MutationObserver yalnızca `[data-purpose="shaka-video-player"]` alt ağacını izliyordu. Videonun altına çizilen bir kapsayıcı bu ağacın dışında kalıyorsa değişiklikleri hiç görülmüyordu. Belge geneline yapılan yedek arama da 1. hata yüzünden hiç çalışmıyordu.

## 2. Yapılan düzeltmeler (görev maddelerine göre)

| # | Gereksinim | Uygulama |
|---|---|---|
| 1 | `dom-captions.js` incelemesi | Yukarıdaki iki kök neden kodda doğrulandı. |
| 2 | Video içi + video altı kapsayıcılar | 10 strateji tek tabloda: `captions-cue-text`, display-container, `captions-display*`, Udemy 2023 kaynağındaki `well--text/--container`, vjs/shaka, genel `caption`/`subtitle`. En sonda **sezgisel izleyici**: oynatma sırasında videonun hemen üstünde/altında metni ≥3 kez değişen öğe (rakam-only değişimler sayılmaz). |
| 3 | Boş kapsayıcıda aramayı bitirmeme | Her okumada **tüm** stratejiler değerlendirilir. Yalnızca metni olan kaynaklar yarışır (`lib/caption-select.js`). |
| 4 | İlk eşleşen yerine metni olan kaynak | Seçimi yeni saf modül `CaptionSelector` yapar. Sıralama: görünürlük → güven (data-purpose > sınıf/id kalıbı > genel > sezgisel) → videoya yakınlık → son değişim. |
| 5 | Konum değişince otomatik geçiş | Etkin kaynak boşalınca metni olan kaynağa geçilir. Etkin kaynak görünmez olursa görünür olana geçilir. Etkin kaynak eski metinde takılı kalırken başka kaynak ≥2 kez değişirse ona geçilir (yalnızca oynatma sırasında). |
| 6 | Yeni kapsayıcıları algılama | Observer artık `document.body` alt ağacını izler. Yalnızca altyazı metnini değiştirebilecek mutasyonlar okuma tetikler; `0:42` gibi sayaçlar tetiklemez. Okuma mutasyonla **aynı karede** (mikro görev) yapılır; sık mutasyonda en fazla 40 ms'de bir. Ayrıca 1 sn'lik güvenlik yoklaması vardır. |
| 7 | Aynı altyazının iki kez çevrilmemesi | Yapışkan tek kaynak, aynı metnin tekrar yayılmaması (adapter + controller), cache. E2E'de sahte modelin metin başına çağrı sayacıyla doğrulandı: hiçbir metin modele iki kez gitmedi. |
| 8a | Seek sonrası eski altyazı (bu turda bulunan ek hata) | Seek'ten sonraki 250 ms içinde gelen ve seek **öncesi** metinle aynı olan cue gösterilmez (`SubtitleController` seek koruması). Yeni bir metin gelirse anında gösterilir. Aynı altyazı 250 ms sonra hâlâ ekrandaysa gerçek kabul edilip gösterilir. `seeked` sonrası resync okuması hız sınırına sayılmaz. |
| 8 | Video konumu / fullscreen senkronu | Overlay, video + kapsayıcısı + `body` için ResizeObserver kullanır; kaynak/konum değişince yeniden hizalanır. Tam ekranda, tam ekran öğesi dışındaki öğeler geometrik olarak "yakın" sayılmaz; yalnızca daha önce videonun yanında görülen kapsayıcı üzerinden okunur. |
| 9 | Udemy ayarlarını değiştirmeme | Eklenti hiçbir ayarı, track modunu ya da Udemy durumunu değiştirmez. Gizleme yalnızca, okunan öğeye görsel bir işaret (`data-ult-hidden`) ekleyip CSS ile `opacity:0` vermekten ibarettir. "Udemy altyazısını gizle" kapanınca ya da eklenti devre dışı kalınca işaretler kaldırılır. |
| 10 | Overlay ile kaynağın birbirini etkilememesi | Overlay (`[data-ult]`) hiçbir zaman kaynak olarak okunmaz ve mutasyonları okuma tetiklemez. Gizleme `opacity` ile yapıldığı için metin okunabilir kalır. Sezgisel kaynaklar asla gizlenmez. E2E'de "geri besleme" denetimi: modele `[TR]` içeren hiçbir metin gitmedi. |

**Ek güvenlik önlemi:** Udemy'nin genel "well" bileşenini kullanan statik bir kutu (ör. duyuru) asla altyazı olarak okunmaz.
- Sınıf/id kalıplı kaynakların canlı olduğunu kanıtlaması (≥2 değişim) gerekir.
- Videodan uzak öğeler, yalnızca daha önce videonun yanında görülmüş bir kapsayıcının içindeyse okunur.
- **Bedeli:** Yalnızca sınıf tabanlı bir kaynakla çalışan video altı modunda, sayfa açıldıktan sonraki **ilk altyazı** çevrilmez; Udemy'nin kendi altyazısı o sırada görünür kalır. Ders değişiminde etkin kaynak türü hatırlandığı için bu kayıp yalnızca sayfa açılışında olur. `[data-purpose="captions-cue-text"]` video altında kullanılıyorsa gecikme yoktur.

**Teşhis:** `#ult-overlay-root` üzerinde `data-strategy`, `data-placement`, `data-selector` ve `data-candidates` öznitelikleri bulunur. Bunlarda altyazı metni yoktur, yalnızca strateji, konum ve "dolu/boş" bilgisi yer alır.

### Değişen / eklenen dosyalar
- `extension/adapters/dom-captions.js`: yeniden yazıldı
- `extension/lib/caption-select.js`: yeni, saf seçim mantığı
- `extension/adapters/base.js`: `reset()` kancası
- `extension/content.js`: ders değişiminde `hub.reset()`; teşhis öznitelikleri
- `extension/lib/controller.js`: seek koruması (250 ms)
- `extension/lib/overlay.js`: ek ResizeObserver hedefleri
- `extension/overlay.css`: `[data-ult-hidden]` kuralı
- `extension/manifest.json`: sürüm 0.1.1 ve yeni betik
- `tools/udemy_caption_probe.js`: yeni teşhis aracı
- Testler:
  - `tests/js/caption-select.test.js`
  - `tests/e2e/mock_site/*` (konum modları)
  - `tests/e2e/fake_ollama.py` (metin başına sayaç)
  - `tests/e2e/run_e2e.js` (11 yeni senaryo)
- Belgeler: `README.md`, `docs/UDEMY_DOM_NOTES.md`, `docs/ARCHITECTURE.md`, `CLAUDE.md`

## 3. Mock oynatıcıdaki konum modları (varsayımlar)

| Mod | İşaretleme | Dayanak |
|---|---|---|
| `over` | `#lecture-N-captions-display-container > [data-purpose="captions-cue-text"]` | sizin ortamınızda çalıştığı doğrulandı |
| `under-well` | `.well--container--… > .well--text--…` (video altında) | **varsayım**: Udemy 2023 kaynağı |
| `under-purpose` | video altında `[data-purpose="captions-cue-text"]` | **varsayım**: topluluk eklentisi notu |
| `under-unknown` | altyazı ipucu taşımayan hash'li sınıflar (`.css-9fj2k1 > span`) | **en kötü durum** varsayımı |
| `both` | aynı cue iki kapsayıcıda | eşzamanlı iki kapsayıcı testi |

Tüm `under-*` modlarda, sizin gözleminize uygun olarak video üstü kapsayıcı DOM'da **boş** bırakılır. Video alanı 56 px küçülür (yerleşim kayması testi). Sayfada aynı "well" sınıflarını kullanan statik bir duyuru kutusu da vardır; okunmaması gerekir.

## 4. Test sonuçları

Son koşu: `./test.sh --real-e2e` → **çıkış kodu 0**.

| Paket | v0.1 | v0.1.1 | Not |
|---|---|---|---|
| Backend birim + API (sahte Ollama) | 74 | **74/74** | backend değişmedi |
| Eklenti JS birim | 27 | **47/47** | +18 kaynak seçimi, +2 seek koruması |
| Canlı qwen3:8b | 14 | **14/14** | |
| Tarayıcı E2E, sahte model | 19 | **30/30** | +11 senaryo: `e2e_2026-11-30T16-20-43.json` |
| Tarayıcı E2E, gerçek qwen3:8b | 18 (+1 atlandı) | **29/29 (+1 atlandı)** | `e2e_real_2026-11-30T16-25-41.json` |
| **Toplam** | **152** | **194 geçti** | |

**Mevcut 152 testin korunması.** v0.1'in tüm testleri hâlâ çalışıyor ve geçiyor. Şeffaflık için, bilinçli bir davranış değişikliği nedeniyle **2 eski JS testinin beklentisi güncellendi**:
- `same text after a seek is shown again…`: Seek öncesiyle aynı metin artık hemen değil, 250 ms'lik seek korumasından sonra gösteriliyor. Test bunu doğrulayacak şekilde güncellendi ve adı değişti.
- `seek aborts prefetch…`: Aynı nedenle, seek sonrası aynı metin için koruma süresi kadar ilerletme eklendi.

E2E'de eski senaryolar iki altyapı değişikliğiyle çalışıyor; doğrulama mantıkları aynı:
- Referans artık mock'un gösterdiği metin (`shownText`); video üstü modda önceki DOM okumasıyla aynı.
- Her ders açılışından önce `about:blank` yükleniyor.

**Gerçek qwen3:8b ile video altı ölçümleri (mock oynatıcı):**

| Senaryo | Seçilen strateji | Cue | Çevrilen | Yanlış kare | p50 |
|---|---|---|---|---|---|
| Video altı, `well` varsayımı | `well-text` | 6 | 5 | **0** | 515 ms |
| Video altı, `data-purpose` varsayımı | `cue-text` | 6 | 5 | **0** | 499 ms |
| Video altı, bilinmeyen işaretleme | `heuristic` | 7 | 4 | **0** | 499 ms |
| İki kapsayıcı aynı anda | `cue-text` (tek) | 6 | 4 | **0** | 532 ms |
| Oynatırken konum değişimi (üst → alt → üst) | `cue-text` → `well-text` → `cue-text` | 7 | 7 (2+3+3, fazlar örtüşüyor) | **0** | 582 ms |
| Video altı + tam ekran | `well-text` | 4 | 3 | **0** | 16 ms (cache) |
| Video altı + ders değişimi (SPA) | `well-text` | 3 | 2 | **0** | 566 ms |
| Video altı + 10 seek | `well-text` | 12 | 10 | **0** | 532 ms |
| Video üstü (regresyon) | `cue-text` | 7 | 7 | **0** | 546 ms |

"Çevrilen < Cue" farkı iki nedenden geliyor:
- Sınıf tabanlı ve sezgisel kaynakların bilinçli "canlılık" bekleme süresi (sırasıyla 1 ve ~3 altyazı).
- Seek'ler arası 700 ms'de çevirisi yetişmeyen satırlar.

Bunlar yanlış çeviri değil; o süre boyunca çeviri gösterilmiyor.

### Yeni regresyon senaryoları (spesifikasyondaki liste)

| Gereksinim | Test |
|---|---|
| Video üzerinde altyazı | E2E `dual_mode_sync`, `display_modes` … (v0.1 senaryolarının tamamı) |
| Video altında altyazı | E2E `under_video_well`, `under_video_purpose`, `under_video_unknown_markup` |
| Oynatma sırasında konum değiştirme | E2E `placement_switch_during_playback` (üst → alt → üst; her fazda çeviri, kaynak geçişi, hizalama, çift çeviri yok) + JS birim |
| Boş kapsayıcı + dolu alternatif | E2E `under_video_*` (üst kapsayıcının var ve boş olduğu doğrulanır) + JS birim |
| Aynı anda iki kapsayıcı | E2E `both_containers_same_text` (tek kaynak, kaynak değiştirme yok, çift çeviri yok) + JS birim |
| Fullscreen geçişi | E2E `fullscreen`, `fullscreen_under_video` (altyazı kutusu tam ekran öğesinin dışında kalırken) |
| Ders değişikliği / SPA navigation | E2E `lesson_change_spa`, `lesson_change_under_video` (pushState + oynatıcı yeniden oluşturma) |
| Tekrarlanan altyazı | E2E `repeated_caption_under_video` ("Okay." üç kez görünür, modele bir kez gider) |
| Eski çevirinin yanlış zamanda gösterilmemesi | E2E: tüm senaryolarda kare kare kontrol; `seek_stress_under_video` (900 ms model, 10 seek) |
| Kaynak ↔ overlay etkileşimi | E2E `hide_toggle_and_disable_cleanup` + tüm `under_*` senaryolarında geri besleme ve statik kutu kontrolleri |
| Teşhis aracı | E2E `probe_tool_reports_under_video` (bilinmeyen işaretlemeyi bulur, metin sızdırmaz) |

### Geliştirme sırasında testlerin yakaladığı hatalar
1. Hız sınırlayıcı `setTimeout` kullandığı için overlay her cue değişiminde **1 kare** geride kalıyordu. Okuma artık aynı karede mikro görevde yapılıyor; 1 sn'lik yoklama da hız sınırına sayılmıyor.
2. Konum tekrar "üst"e alınınca yapışkan `well-text` stratejisi uzaktaki **statik duyuru kutusunu** okudu. Artık yalnızca videonun yanındaki ya da önceden orada görülen kapsayıcıdaki öğeler okunuyor.
3. Tam ekranda video tüm ekranı kapladığı için, tam ekran öğesi dışındaki her şey geometrik olarak "üstte" görünüyordu ve altyazı ile duyuru birleşti. Artık tam ekran dışındaki öğeler yalnızca bilinen kapsayıcı üzerinden okunuyor.
4. **Seek sonrası eski altyazı (yalnızca gerçek modelli koşuda yakalandı).** Tamponlu bir seek'te `seeked` olayı, oynatıcı yeni altyazıyı çizmeden önce gelebiliyor. Bu durumda `resync()` **seek öncesi** altyazıyı yeniden yaydı; ardından gelen doğru okuma hız sınırı yüzünden ertelendi. Sonuç: 2–3 kare boyunca eski altyazı ve çevirisi göründü (9 kare / 10 seek). Seek koruması ve resync muafiyetiyle düzeltildi. Düzeltmeden sonra gerçek modelle 2×3 stres koşusunda 0 yanlış kare. Bu mekanizma v0.1'de de gizli olarak vardı; altyazıyı gecikmeli güncelleyen bir oynatıcıda eski satır kısa süreliğine geri gelebilirdi. Seek koruması bunu da kapatıyor.
5. Test altyapısı (ürün hatası değil):
   - Backend'in ısınma cümlesi mock dersin ilk satırıyla aynı olduğu için "çift çeviri" sayılıyordu. Sahte model artık ısınma çağrılarını saymıyor.
   - Önceki senaryonun sayfasından uçuştaki bir istek sonraki senaryonun sayacına sızıyordu. Her ders açılışı artık `about:blank` ile başlıyor.

## 5. Bilinen sınırlamalar
- **Gerçek video altı DOM'u doğrulanmadı** (bkz. Bölüm 6).
- Sınıf tabanlı video altı kaynağında sayfa açılışındaki ilk altyazı çevrilmez. Yalnızca sezgisel yedek devredeyse ilk ~3 altyazı çevrilmez.
- Seek koruması nedeniyle, küçük bir seek'ten sonra aynı altyazı ekranda kalıyorsa yeniden görünmesi 250 ms gecikir.
- Sezgisel kaynak hiçbir zaman gizlenmez (yanlış öğeyi gizleme riskine karşı). Bu durumda Udemy'nin İngilizce altyazısı videonun altında, çeviri video üzerinde görünür.
- Çeviri katmanı video altı modunda da video **üzerinde** çizilir; Udemy'nin video altı bandına yerleştirilmez. Bu olası bir v0.2 iyileştirmesi.
- Body genelinde gözlem, çok yoğun DOM güncellemesi olan sayfalarda biraz CPU kullanabilir. Altyazıyla ilgisiz mutasyonlar okuma tetiklemiyor, ama gerçek Udemy'de profil çıkarılmadı.

## 6. Gerçek Udemy doğrulaması: DevTools teşhis komutları

Bir ders açın, CC → **English**, Udemy ayarlarından **"Videonun altında göster"**i açın, videoyu **oynatın**, sonra F12 → **Console**.

**Adım 1. Eklenti ne görüyor?**
```js
document.getElementById('ult-overlay-root')?.dataset
```
Beklenen (düzeltme çalışıyorsa):
- `strategy`: `cue-text`, `well-text`, `well-container`, `caption-*` veya `heuristic`
- `placement`: `"under"`
- `candidates`: en az bir `…:under:text` girdisi

`candidates` yalnızca `display-container:over:empty` gösteriyorsa video altı kapsayıcı tanınmıyordur; Adım 2'ye geçin.

**Adım 2. Gerçek işaretlemeyi bulun (20 sn, salt okunur, altyazı metni yazdırmaz):**
`~/udemy_local_translator/tools/udemy_caption_probe.js` dosyasının tamamını konsola yapıştırıp Enter'a basın; video oynamaya devam etsin. Rapor JSON olarak yazdırılır ve panoya kopyalanır. Bakılacak alanlar:
- `dynamicTextNearPlayer`: oynatma sırasında metni değişen öğeler. Altyazı öğesinin `placement` değeri `under(+Npx)`, `changes` değeri birkaç olmalı. `path`, gerçek işaretlemedir (data-purpose ve sınıf adları).
- `extension`: eklentinin seçtiği strateji ve konum.
- `selectorSnapshot`: bilinen selector'ların eşleşmeleri ve konumları.

**Adım 3. Tek satırlık hızlı kontroller:**
```js
// Video üstü kapsayıcı boş mu? (beklenen: '' ve true)
(e => [e?.textContent, !!e])(document.querySelector('[id$="-captions-display-container"]'))
// Eklentinin gizlediği Udemy öğeleri (görsel gizleme; metin okunmaya devam eder)
[...document.querySelectorAll('[data-ult-hidden]')].map(e => e.className || e.tagName)
// Video altındaki olası altyazı kapsayıcıları
[...document.querySelectorAll('[class*="well--"],[data-purpose*="caption" i],[class*="caption" i]')].map(e => [e.tagName, e.getAttribute('data-purpose'), (e.className||'').toString().slice(0,80), (e.innerText||'').length])
```

`dynamicTextNearPlayer[0].path` ve `extension` çıktısını bana iletirseniz (metin içermez), gerçek selector'ı yüksek güvenli stratejiye ekleyip ilk altyazı gecikmesini de kaldırabilirim.

**Manuel kontrol listesi (video altı modu):**
1. Çift altyazı video üzerinde görünüyor; Udemy'nin video altındaki İngilizce altyazısı (tanınan kaynakta) görünmez oluyor.
2. Oynatırken "Videonun altında göster"i aç/kapat: çeviri birkaç saniye içinde devam etmeli; eski satır görünmemeli.
3. Tam ekran (düğme ve `F` tuşu): çeviri sürmeli, kontroller tıklanabilmeli.
4. Sonraki derse geç: eski dersin altyazısı görünmemeli.
5. İleri/geri sar: yanlış zamanlı çeviri görünmemeli.
6. Popup → "Udemy'nin kendi altyazısını gizle" kapat: video altındaki İngilizce altyazı geri gelmeli.

---

## 7. Ek: Master plan Phase 1 tamamlama (2026-11-30, aynı gün ikinci tur)

**Durum: IMPLEMENTED, MANUAL_REQUIRED.** Video altı modunun gerçek Udemy işaretlemesi hâlâ doğrulanmadı. Bu yüzden aşama tamamlanmış sayılmıyor.

### Eklenen özellikler
| Özellik | Ayrıntı |
|---|---|
| Popup **Teşhis (bu sekme)** paneli | İçerik betiği, video algılandı, etkin adapter, altyazı kaynağı + konum, kaynak dil (en/tr/bilinmiyor), son altyazı, son çeviri, çeviri istekleri (canlı/ön çeviri), hatalar, overlay durumu, Udemy altyazısı gizli mi, son hata. Ayrıntı satırında cue sayısı, **DOM okuma sayısı** (gerçek sayfadaki gözlem maliyetini görmek için), eski yanıt ve seek koruması sayaçları var. "Teşhisi kopyala (JSON)" düğmesi. |
| **Test çevirisi** düğmesi | Sayfadan bağımsız. Backend + model zincirini dener; çeviri, uçtan uca süre, model süresi ve sözlük terimlerini gösterir. |
| Yerel altyazı güvencesi | Udemy altyazısı yalnızca bizim overlay'imiz sayfada **bağlıyken** gizlenir. Overlay kaybolursa (oynatıcı düğümü silerse) ≤1 sn içinde gizleme kalkar ya da overlay geri bağlanır. Çeviri hazır değilse İngilizce gösterilir (mevcut davranış korundu). |
| Tek sürüm kaynağı | `VERSION` dosyası. Backend buradan okur; manifest uyumu testle denetlenir. |
| Güvenlik | `start.sh` artık token yazdırmıyor. `token.sh` parmak izi, `--copy` (panoya) ve onaylı `--rotate --yes` sunuyor. |

Sekme teşhisi yalnızca service worker belleğinde tutulur, sekme kapanınca silinir ve hiçbir yere gönderilmez. Popup, etkin sekmeyi `chrome.tabs.query` ile bulur; yeni izin gerekmez.

### Değiştirilen dosyalar (bu tur)
- `extension/content.js`: teşhis toplama, gönderme (≤700 ms'de bir, değişince; 5 sn'de bir nabız), yerel altyazı güvencesi
- `extension/background.js`: sekme başına teşhis deposu, `getStatus(tabId)`, `testTranslate`
- `extension/popup.{html,js,css}`: debug paneli, test çevirisi
- `extension/lib/controller.js`: son hata, ön çeviri paket sayacı
- `extension/lib/util.js`: `guessLanguage`
- `extension/adapters/dom-captions.js`: okuma sayacı
- `VERSION`, `backend/__init__.py`, `tests/backend/test_version.py`
- `tests/js/lib.test.js` (+1), `tests/e2e/run_e2e.js` (+4 senaryo)
- Operasyon: `start.sh`, `install.sh`, yeni `status.sh`, `doctor.sh`, `token.sh`, `backup.sh`, `tools/ops.py`

### Test sonuçları (`./test.sh --real-e2e`, çıkış 0)
| Paket | Önceki | Şimdi |
|---|---|---|
| Backend | 74 | **75** (+sürüm tutarlılığı) |
| JS birim | 47 | **48** (+dil tahmini) |
| Canlı qwen3:8b | 14 | **14** |
| E2E, sahte model | 30 | **34**: `e2e_2026-11-30T16-50-00.json` |
| E2E, gerçek model | 29 (+1 atlandı) | **33 (+1 atlandı)**: `e2e_real_2026-11-30T16-55-28.json` |
| **Toplam** | 194 | **204** |

Yeni E2E senaryoları:
- `popup_debug_panel`: 11 alanın tamamı doğrulandı. Ekran görüntüsü: `docs/screenshots/popup_debug.png`.
- `popup_debug_without_content_script`
- `popup_test_translation`
- `native_caption_safety`: overlay silinince Udemy altyazısı en fazla 1,2 sn gizli kalabilir; overlay geri bağlanır.

### Benchmark
Bu turda çeviri yolu değişmedi. Phase 0 ölçümü geçerli (`docs/releases/PHASE_0_BASELINE_AUDIT.md`): CPU doymuşken p50 920 ms, sakin makinede 802 ms.

### Güvenlik durumu
- Token yazdırma kaldırıldı.
- v0.1'de terminale yazdırılmış olan mevcut token hâlâ geçerli. **Rotasyon önerilir:** `./token.sh --rotate --yes`, ardından `./stop.sh && ./start.sh` ve `./token.sh --copy` ile popup'a yapıştırma. Onayınız olmadan yapılmadı.
- Debug paneli altyazı metni gösterir; yalnızca yereldir.

### Manuel doğrulama gereksinimleri
1. Bölüm 6'daki video altı adımları (en kritik).
2. Popup → Teşhis paneli gerçek Udemy'de şunları göstermeli:
   - "Video algılandı: Evet"
   - "Altyazı kaynağı: … · under"
   - "Kaynak dil: İngilizce"
   - DOM okuma sayısı makul: dakikada yüzler mertebesinde, binlerce değil.
3. Test çevirisi düğmesi Türkçe sonuç ve süre göstermeli.

### Geri dönüş adımları
1. `./stop.sh`
2. `./backup.sh --list` ile `…_v0.1.1-baseline.tar.gz` dosyasını (bu turdan önceki hâl) seçin.
3. `./backup.sh --restore backups/<dosya>` (kuru çalıştırma, farkları gösterir), ardından aynı komut `--yes` ile.
4. `chrome://extensions` → ⟳ yenile; `./start.sh`.
