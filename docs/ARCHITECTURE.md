# Mimari

## Bileşenler ve veri akışı

1. **Adapter** (content script): Altyazı değişimini `cue` olayı olarak yayar. Liste kaynakları (transkript, text track) `list` ve `active` olayları üretir.
1b. **DomCaptionAdapter (v0.1.1)**: İlk eşleşen selector'da durmaz. Her okumada tüm stratejileri değerlendirir ve her biri için bir "gözlem" üretir: güven seviyesi, metin, videoya göre konum (over / under / far / outside-fullscreen) ve görünürlük. Hangisinin okunacağına `lib/caption-select.js` (CaptionSelector, Node'da test edilir) karar verir.
   - Yalnızca **metni olan** kaynaklar yarışır.
   - Etkin kaynak metni olduğu sürece yapışkandır. Böylece aynı altyazıyı gösteren iki kapsayıcı çift çeviriye yol açmaz.
   - Etkin kaynak boşalırsa, görünmez olursa ya da eski metinde takılı kalırken başka bir kaynak değişmeye devam ederse geçiş yapılır.
   - Sınıf/id kalıplı kaynaklar canlı olduklarını kanıtlamalıdır (≥2 değişim). Video yakınında olmayan veya daha önce orada görülmemiş öğeler hiç okunmaz. Bu sayede aynı sınıfı kullanan statik kutular elenir.
   - MutationObserver tüm `body`'yi izler. Altyazı metnini değiştiremeyecek mutasyonlar okuma tetiklemez. Okuma, mutasyonla aynı karede mikro görevde yapılır; sık mutasyonda en fazla 40 ms'de bir tetiklenir.
   - Sezgisel izleyici: oynatma sırasında videonun yakınında metni ≥3 kez değişen öğe (yalnızca rakam değişimleri sayılmaz) en düşük güvenle aday olur. Bu kaynak asla gizlenmez.
   - Gizleme: Okunan Udemy kaynağı `data-ult-hidden` ile işaretlenir; CSS `html.ult-hide-native` varken `opacity:0` uygular. Metin okunabilir kalır, Udemy ayarları değişmez, devre dışı bırakınca işaretler kaldırılır.
2. **AdapterHub**: Aynı anda çalışan adapter'lar arasında hakemlik yapar. Son 8 sn içinde cue üretmiş en yüksek öncelikli kaynak kazanır (texttrack 30 > dom 20 > transcript 5). Böylece tek bir selector'a bağımlılık olmaz.
3. **SubtitleController** (`lib/controller.js`, DOM'suz, Node'da test edilir):
   - Cue metnini normalleştirir. Aynı metin tekrar gelirse hiçbir şey yapmaz.
   - Liste varsa cue'nun listedeki konumunu bulur. Öncelik sırası: text track indeksi → transkript aktif satırı → son konumdan sonraki ilk eşleşme.
   - Çeviri birimini (unit) belirler: cümle birleştirme açıksa cümle grubu, değilse cue'nun kendisi.
   - Birim için yerel store'a bakar. Yoksa canlı istek gönderir (bağlam: önceki 3 satır).
   - **Bayat yanıt koruması:** Yanıt yalnızca birim o an ekrandaysa ve `epoch` değişmediyse çizilir. Seek ve ders değişimi `epoch`'u artırır, ekranı temizler ve tüm istekleri iptal eder. Sözlük ayarı ya da ders değişince `gen` artar ve eski üretimden gelen yanıtlar store'a hiç yazılmaz.
   - Model konuşmadan yavaşsa iki cue gerideki istekler iptal edilir. Böylece kuyruk "en yeni önce" çalışır ve gecikme birikmez.
   - Ön çeviri: liste biliniyorsa sonraki 20 birim 6'lık parçalar hâlinde `prefetch` önceliğiyle istenir. Ekrana gelen ama hâlâ kuyruktaki birim için ayrıca canlı istek atılır; backend aynı işe katılıp önceliğini yükseltir.
4. **Overlay** (`lib/overlay.js`): Katman `<video>` elemanının yanına (tam ekranda `document.fullscreenElement` içine) eklenir ve `getBoundingClientRect` ile hizalanır. `pointer-events: none` kullanır, metni yalnızca `textContent` ile yazar ve 1 sn'lik bir bekçi (watchdog) ile yeniden bağlanır.
5. **Bridge → background.js**: Her sekme kalıcı bir Port açar. İstek iptali Port mesajıyla `fetch` isteğine `AbortController` üzerinden iletilir. Port kapanırsa (sekme kapatıldı) o sekmenin bütün istekleri iptal edilir. Token yalnızca service worker'da tutulur. Ayrıca bir LRU cache (3000) vardır.
6. **Backend** (`backend/`):
   - `security.py`: Host → Origin → token → Content-Type → gövde boyutu kontrolleri, saf ASGI olarak. Gövde okunup yeniden oynatıldığı için istemci bağlantı kopması hâlâ algılanabilir.
   - `main.py`: `_cancel_on_disconnect`. HTTP istemcisi giderse çeviri görevi iptal edilir.
   - `translator.py`: Akış normalleştirme → atlama (boş, harfsiz) → cache → `InflightRegistry` (aynı anahtar için tek iş; son bekleyen ayrılınca iş iptal edilir) → `PriorityGate` (canlı > ön çeviri; tek GPU slotu) → Ollama → temizleme → doğrulama → gerekirse bir düzeltme denemesi → cache. Doğrulama üç şeye bakar: korunan kod/komut token'ları, çıktının gerçekten Türkçe olması ve aşırı uzunluk.
   - `ollama_client.py`: `/api/chat` çağrısı `think:false`, `stream:false`, sabit `num_ctx` (değişirse model yeniden yüklenir) ve `seed` ile yapılır. Bağlantı/zaman aşımı/5xx hatalarında jitter'lı üstel geri çekilme uygulanır. Her deneme için kesin duvar saati sınırı (`asyncio.wait_for`) ve toplam bir süre bütçesi vardır.

## Prompt tasarımı
- Sabit sistem prompt'u ve 5 few-shot örneği, tek ve batch modunda ortaktır. Ollama prefix KV cache'ini yeniden kullanır; 525 token'lık prompt ~31 ms'de değerlendirilir.
- İsteğe özgü kısım kullanıcı mesajındadır. Sırasıyla:
  - `<glossary>`: yalnızca eşleşen terimler
  - `<keep>`: korunacak kod/komut parçaları
  - `<context>`: önceki satırlar
  - `<subtitle>`: çevrilecek metin
- Qwen3 şablonu `think:false` olduğunda son kullanıcı mesajının sonuna ` /no_think` ekler. Yarım cümlede model bu eki metnin parçası sanıyordu (Phase 0'da gözlemlendi). Zarf etiketleri ve çıktı temizliği bunu çözer.
- "Okay…" ile başlayan satırlar few-shot örneği olmadan çevrilmeden kopyalanıyordu (ölçüldü). Bunun için ayrı bir örnek eklendi.
- `PROMPT_VERSION` cache anahtarının parçasıdır. Prompt değişince eski çeviriler kullanılmaz.

## Cache anahtarı
`sha256(prompt_version | model | eşleşen sözlük terimlerinin imzası | normalleştirilmiş metin)`
- Bağlam (önceki satırlar) anahtara dahil değildir. Aynı satır başka bir yerde tekrar ederse cache'ten gelir.
- Uyarılı (kusurlu) çıktılar yalnızca bellek cache'ine yazılır, SQLite'a yazılmaz.

## Neden JSON batch varsayılan değil?
Ölçüm (12 satır, qwen3:8b): sıralı mod 825 ms/satır, JSON şemalı tek çağrı 842 ms/satır. Phase 1 denemelerinde JSON modu yarım cümleleri birleştirip **satır kimliklerini kaydırdı** (6 satırdan 5, 12 satırdan 10 sonuç geldi). Hız kazancı olmadığı ve yanlış satıra yanlış çeviri riski taşıdığı için batch endpoint varsayılan olarak sıralı çalışır. Ön ek cache'i her satırda kullanılır. `mode: "json"` isteğe bağlıdır ve hizalama doğrulamasından geçemeyen parçalar sıralı moda düşer.

## Dosya yapısı değişiklikleri (spesifikasyona göre)
| Ek | Gerekçe |
|---|---|
| `extension/lib/` (defaults, util, sentence, controller, overlay) | MV3 content script'leri ES modülü olamaz. Mantık Node'da test edilebilen ayrı dosyalara bölündü. |
| `backend/security.py` | Host/Origin/token/boyut kontrolleri tek yerde |
| `backend/scheduler.py` | Öncelik kuyruğu ve in-flight dedup, ayrı birim testleriyle |
| `backend/prompts.py`, `backend/textutil.py` | Prompt sürümleme; normalleştirme ve kod koruma |
| `backend/gpu.py` | nvidia-smi VRAM izleme |
| `tests/e2e/` | Gerçek Chrome + eklenti + mock oynatıcı E2E |
| `deploy/` | İsteğe bağlı systemd kullanıcı servisi |
| `tools/make_icons.py` | İkonları bağımlılıksız üretir |

## Mesajlaşma yapısı (Phase 0 denetimi)

| Kanal | Yön | Mesajlar | Güvenlik |
|---|---|---|---|
| `chrome.runtime.connect({name:'ult-content'})` (Port) | content → worker | `{id, type:'translate', text, context[], priority}` · `{id, type:'batch', items[{id,text}], context[], priority}` · `{id, type:'cancel'}` · `{id, type:'warmup'}` · `{id, type:'diag', nonEnglish}` | Worker `port.sender.id === chrome.runtime.id` kontrol eder; metin 1000, bağlam 6×400, batch 48 ile sınırlanır |
| Port yanıtı | worker → content | `{id, ok:true, data}` · `{id, ok:false, error:<code>}` | Port kapanınca (sekme kapandı) o sekmenin tüm `fetch` istekleri iptal edilir |
| `chrome.runtime.sendMessage` | popup → worker | `getStatus` · `clearCache` · `warmup` | Yalnızca `sender.origin === chrome-extension://<id>` (content script'ler reddedilir) |
| `chrome.storage.local` | popup ↔ content/worker | `settings` (doğrulanır: `sanitizeSettings`) · `apiToken` | Google hesabıyla senkronize edilmez; token yalnızca worker'da kullanılır |
| HTTP | worker → backend | `/health` · `/api/*` + `X-ULT-Token` | Host/Origin/token/boyut kontrolleri (`backend/security.py`) |
| `chrome.runtime.sendMessage` (v0.4.1) | popup → worker | `asrStart {tabId, model, device}` · `asrStop` (durum `getStatus.asr` içinde) | Yalnızca eklenti sayfaları; `asrStart` öncesi popup, kullanıcının tıklamasıyla `tabCapture`/`offscreen` iznini ister |
| `chrome.runtime.sendMessage` (v0.4.1) | worker ↔ offscreen | `{target:'offscreen', type:'asr-start', streamId}` · `asr-stop` · offscreen → worker `{type:'asr-chunk', seq, pcm16_b64, captureEnd, rms}` (2 sn, 16 kHz) | `asr-chunk` yalnızca `offscreen.html` URL'sinden kabul edilir; ses diske yazılmaz |
| Port komutu (v0.4.1) | worker → content | `{cmd:'mediaClock'}` → `{t, rate, paused, at}` · `{cmd:'asrCues', cues[]}` · `{cmd:'asrState', active, model, device}` | Whisper cue'ları `WhisperAdapter` (en düşük öncelik) üzerinden aynı çeviri hattına girer; gösterge `#ult-overlay-root[data-asr]` |
| HTTP (v0.4.1) | worker → backend | `POST /api/asr/sessions` · `POST /api/asr/sessions/{id}/chunk` (≤1 MiB, base64 PCM16) · `DELETE /api/asr/sessions/{id}` · `GET /api/asr/status` | Aynı token/Origin kontrolleri; parça yolu için ayrı boyut sınırı |

## Ses tanıma (Whisper) akışı (v0.4.1)
1. Popup → kullanıcı tıklar → `chrome.permissions.request(tabCapture, offscreen)` → worker `asrStart`.
2. Worker: `POST /api/asr/sessions` (model yüklenir; cihaz kararı `decide_device`: boş VRAM − ihtiyaç ≥ marj ve sıcaklık < eşik ise GPU, değilse CPU int8) → `tabCapture.getMediaStreamId` → offscreen belge.
3. Offscreen: sekme sesi → `AudioContext` (ses hoparlöre de gider) → `AudioWorklet` → 16 kHz PCM16 → 2 sn'de bir worker'a.
4. Worker: içerik betiğinden `mediaClock` (zaman, hız, duraklatma, seeking) ve gerçek altyazı durumunu (`realCaptionShown`, `realCaptionAgeMs`) alır.
   - Bunları parçanın konuşma oranıyla birlikte `SourceStateMachine`'e (`lib/source-state.js`) verir.
   - Yalnızca `processAudio` olan durumlarda parça backend'e gider.
   - `SOURCE_UNCERTAIN` sırasında üretilen cue'lar bekletilir; Whisper devralırsa son 6 sn'lik olanlar gösterilir.
   - Video zamanı = parçanın bitişi (yakalama gecikmesi × oynatma hızı).
5. Backend `AsrSession`: ara bellek + VAD (silero; yoksa enerji) → sessizlikle biten ya da 8 sn'yi aşan konuşma bölgeleri → faster-whisper (tek tek, iş parçacığında, zaman aşımı, CUDA OOM'da CPU'ya dönüş) → video zamanına eşlenmiş cue'lar. Atlama (seek) tespit edilirse ara bellek sıfırlanır.
6. Cue'lar içerik betiğine → `WhisperAdapter` → controller → Qwen3 çevirisi (canlı öncelik) → overlay + transkript kaydı.

## Not doğruluk etiketleri (v0.4.1)
`backend/notes.py`: çıkarım (2 çağrı/parça, her iddia için birebir İngilizce `quote`; her çağrıdan sonra checkpoint) → `ground_chunk` (+ `anchor_check`: sayılar, tanımlayıcılar, adlar, karşıt kavramlar; modelden bağımsız) (alıntı transkriptte bulanık kelime eşleşmesiyle aranır; bulunamazsa zaman damgasındaki ±2 satır) → `build_entail_messages` ile 6'lık gruplar halinde anlam kontrolü (`supported/partial/unsupported`) → `apply_verdict` → `collect` (etikete göre bölümler) → özet yalnızca `SOURCE_PARAPHRASED` maddelerden, sonra özet de kontrol edilir. Terim ve kod birebir eşleşmeyle `SOURCE_EXTRACTED` olur. Tüm çağrılar `PRIORITY_BACKGROUND` + önalımlı.

Hata kodları backend → worker → content zinciri boyunca korunur: `backend_unreachable`, `unauthorized`, `ollama_unavailable`, `model_timeout`, `model_not_found`, `translation_failed`, `client_timeout`, `aborted`.
