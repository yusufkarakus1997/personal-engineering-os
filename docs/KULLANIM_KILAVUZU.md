# Kullanım kılavuzu — Udemy Local Translator / Local Learning Studio / Personal Engineering OS (v2.0.1-rc1)

> Proje tanıtımı, mimari ve geliştirme planı: [README](../README.md). Bu kılavuzdaki `ters tırnaklı` dosya yolları ve komutlar **proje köküne** göredir (`cd ~/udemy_local_translator`).

Udemy'de İngilizce altyazılı dersleri izlerken altyazıları **bilgisayarınızda çalışan Qwen3 8B (Ollama)** ile gerçek zamanlı olarak Türkçeye çeviren ve video üzerinde senkron gösteren kişisel bir Chrome eklentisi + yerel backend.

- **Tamamen yerel:** Altyazılar yalnızca `127.0.0.1` üzerindeki backend'e ve oradan yerel Ollama'ya gider. Ücretli API, bulut servisi, telemetri yok.
- **Kimlik bilgisi okumaz:** Eklenti yalnızca oynatıcının ekranda gösterdiği altyazı metnini okur; çerez/oturum bilgisi okumaz, Udemy sunucularına ek istek atmaz.
- **Teknik içerik odaklı:** ROS 2, robotik, kontrol, elektronik, Python/C++, Linux, yapay zekâ, SLAM, RL ve bilgisayarlı görü için düzenlenebilir sözlük. Kod, komut, dosya yolu ve değişken adları korunur.

> Bu sürüm yerel bir **mock oynatıcı** üzerinde uçtan uca test edildi. Gerçek Udemy sayfasında doğrulama sizin tarafınızdan yapılmalıdır, bkz. [Udemy'de ilk kontrol](#udemyde-ilk-kontrol).

## Personal Engineering OS (v2.0.1-rc1, sürüm adayı)
Studio'ya eğitim dışı kişisel mühendislik modülleri ekleniyor. Hepsi yerel çalışır ve aynı backend'i (127.0.0.1:17841) kullanır.
- **Hazır modüller:**
  - üniversite ve mezuniyet planı, sınav merkezi
  - matematik ve mühendislik laboratuvarı
  - robotik ve simülasyon laboratuvarı (izole ROS 2 çalışma alanı `sim_ws/`)
  - bilgi grafiği, akademik araştırma, mühendislik mentoru
  - donanım envanteri ve proje merkezi, girişimcilik, kariyer ve portföy
- **Birleşik OS (V2.0):**
  - Bugün (gerekçeli öneriler), günlük görevler ve raporlar
  - bağlam yalıtımlı AI asistan, birleşik arama, bildirimler, yedekleme
  - Studio'da 22 bölüm
- **Sürüm durumu:** kararlı değil. Gerçek kullanım doğrulamaları için `ENGINEERING_OS_V2_FINAL_REPORT.md` §11.
- **v2.0.1 (hardening):**
  - asistan ve mentor video oynarken de cevap verir (akışlı, kaldığı yerden süren üretim)
  - uzun model işlerinde ilerleme ve İptal
  - kod çalıştırma çekirdek düzeyinde yalıtılır (`docs/SANDBOX_ISOLATION.md`)
  - içe aktarma şablonları `templates/import/` (önce demo veritabanında deneyin; aynı dosyadaki talimatlar)
  - rapor: `docs/releases/V2_0_1_RELEASE_REPORT.md`; yol haritası: `docs/V3_ROADMAP.md` (yalnızca plan)
- **Veri:** `data/engineering_os.sqlite3` dosyasında, V1 kütüphanesinden ayrı tutulur. Yönetim: `./os_db.sh status|backup|rollback`.
- **Hesaplar:** sayısal sonuçların tek otoritesi deterministik koddur. Model yalnızca açıklama yazar ve çıktısı etiketlenir. Resmi olmayan sonuçlar "senaryo" olarak gösterilir.
- **Belgeler:**
  - mimari: `docs/ENGINEERING_OS_ARCHITECTURE.md`
  - durum: `docs/ENGINEERING_OS_ROADMAP.md`
  - sürüm raporları: `docs/releases/V1_1_0_…` – `V2_0_1_…`
  - son rapor: `ENGINEERING_OS_V2_FINAL_REPORT.md`

---

## İçindekiler
1. [Gereksinimler](#gereksinimler)
2. [Kurulum](#kurulum)
3. [Backend'i başlatma / durdurma](#backendi-başlatma--durdurma)
4. [Chrome eklentisini yükleme](#chrome-eklentisini-yükleme-geliştirici-modu)
5. [Kullanım](#kullanım)
6. [Udemy'de ilk kontrol](#udemyde-ilk-kontrol)
7. [Kontrol paneli](#kontrol-paneli-popup)
8. [Teknik sözlük](#teknik-sözlük)
9. [Ayarlar](#ayarlar-env)
10. [Test ve benchmark](#test-ve-benchmark)
11. [Otomatik başlatma (isteğe bağlı systemd)](#otomatik-başlatma-isteğe-bağlı)
12. [Sorun giderme](#sorun-giderme)
13. [Güvenlik ve gizlilik](#güvenlik-ve-gizlilik)
14. [Mimari özeti](#mimari-özeti)
15. [Kaldırma](#kaldırma)

---

## Gereksinimler

| Bileşen | Bu makinede doğrulanan |
|---|---|
| Ubuntu | 24.04.5 LTS |
| GPU | NVIDIA RTX 4060 Laptop (8 GB), sürücü 580 |
| Ollama | 0.32.9, `qwen3:8b` (Q4_K_M) kurulu |
| Python | 3.10+ (3.12.3 ile test edildi) + `python3-venv` |
| Chrome | 116+ (155 ile test edildi) |
| Node.js | Yalnızca testler için (v24 ile test edildi) |

Kurulum betikleri **model indirmez**, `sudo` kullanmaz ve sistem paketlerine dokunmaz.

## Kurulum

```bash
cd ~/udemy_local_translator
./install.sh          # .venv oluşturur, bağımlılıkları kurar, data/api_token üretir
# isteğe bağlı: tarayıcı testleri için
./install.sh --e2e    # tests/e2e/node_modules içine puppeteer-core (tarayıcı indirmez)
# isteğe bağlı: altyazısız videolar için yerel ses tanıma (Whisper)
./install.sh --asr    # .venv'e faster-whisper (~185 MB) + models/whisper içine base.en ve small.en (~600 MB)
```

`--asr` yalnızca proje klasörüne kurar: sistem paketi, `sudo`, cuDNN veya Ollama değişikliği yok. GPU'da Whisper için ek CUDA paketi gerekmez (CTranslate2 4.9 sistemdeki `libcublas.so.12` ile çalışıyor, cuDNN kullanmıyor; bu makinede ölçüldü).

Her şey proje klasöründe kalır: `.venv/`, `data/`, `logs/`, `run/`.

## Backend'i başlatma / durdurma

```bash
./start.sh     # arka planda başlatır (127.0.0.1:17841). Token ekrana yazılmaz.
./stop.sh      # durdurur
./status.sh    # backend, model, GPU, kuyruk ve cache durumu
./doctor.sh    # kurulum ve yapılandırma teşhisi (izinler, manifest, DB bütünlüğü…)
./token.sh     # token parmak izi · --copy: panoya kopyala · --rotate --yes: yeni token
./backup.sh    # anlık görüntü yedeği · --list · --restore DOSYA [--yes]
```

- Başlarken model GPU'ya yüklenir ve ısıtılır (soğuk yükleme ölçümü: 3–9 sn; ilk açılışta disk önbelleği soğuksa en uzun süre).
- Log: `logs/backend.log`
- Durum:
  ```bash
  curl -s -H "X-ULT-Token: $(cat data/api_token)" http://127.0.0.1:17841/api/status | python3 -m json.tool
  ```

> Model, son istekten sonra `keep_alive` süresi (varsayılan 30 dk) boyunca VRAM'de (~5,3 GB) kalır. Oyun veya başka GPU işleri için `./stop.sh` yetmez; Ollama modeli kendi süresi dolunca boşaltır. Hemen boşaltmak için:
> ```bash
> curl -s http://127.0.0.1:11434/api/generate -d '{"model":"qwen3:8b","keep_alive":0}'
> ```

## Chrome eklentisini yükleme (geliştirici modu)

1. Chrome'da adres çubuğuna `chrome://extensions` yazın.
2. Sağ üstteki **Geliştirici modu** anahtarını açın.
3. **Paketlenmemiş öğe yükle** (Load unpacked) düğmesine tıklayın.
4. `~/udemy_local_translator/extension` klasörünü seçin.
5. Listede **Udemy Local Translator** görünür. Kimliği şu olmalıdır:
   `ihpcmmiloihbbhbkokieeilgidibnmfh`
   (`manifest.json` içindeki sabit anahtar sayesinde her yüklemede aynıdır; backend yalnızca bu kimlikten gelen tarayıcı isteklerini kabul eder.)
6. Araç çubuğundaki yapboz simgesinden eklentiyi sabitleyin (📌).
7. Token'ı panoya kopyalayın (token ekrana yazdırılmaz):
   ```bash
   ./token.sh --copy
   ```
   Eklenti simgesine tıklayın. **Bağlantı anahtarı (API token)** bölümüne yapıştırıp **Kaydet**'e basın.
8. Popup'ta **Backend: bağlı** ve **Model: qwen3:8b · GPU** görünmelidir.

Kodu güncellediğinizde `chrome://extensions` sayfasında eklentinin **yenile (⟳)** düğmesine basın, ardından Udemy sekmesini yenileyin.

## Kullanım

1. `./start.sh` ile backend'i başlatın.
2. Udemy'de bir ders açın.
3. Oynatıcının **CC** menüsünden **English** altyazıyı seçin.
   - Udemy arayüzü Türkçe olduğunda Udemy otomatik olarak Türkçe altyazı seçebilir. Eklenti bunu algılar, çevirmez ve popup'ta uyarı gösterir.
4. Videoyu oynatın. Türkçe altyazı video üzerinde görünür ve Udemy'nin kendi altyazısı gizlenir.
5. **Gecikmesiz çeviri için:** oynatıcının altındaki **Transcript / Transkript** panelini açın. Eklenti paneldeki tüm satırları okuyup ileriki satırları önceden çevirir (ön çeviri). Satırlar ekrana geldiğinde çeviri hazır olur ve yarım cümleler cümle olarak birleştirilip çevrilir.
6. Transkript paneli kapalıyken her satır ekrana geldiği anda çevrilir. Tarayıcıda uçtan uca ölçülen gecikme medyan ~0,5–0,8 sn, p95 1 sn'nin altında. Çeviri hazır olana kadar çift altyazı modunda "…" görünür.

Daha önce çevrilen satırlar SQLite cache'ten anında gelir. Aynı dersi ikinci izleyişinizde model hiç çalışmaz.

### Altyazı konumu (Udemy ayarı)

v0.1.1'den itibaren Udemy'nin kendi **"Videonun altında göster"** ayarı açık da olsa kapalı da olsa altyazı okunur. Oynatma sırasında bu ayarı değiştirirseniz eklenti otomatik olarak yeni kaynağa geçer. Eklenti Udemy'nin altyazı ayarlarını değiştirmez.

- Video altı modunda, bir sayfa/ders açıldıktan sonraki **ilk altyazı** çevrilmeyebilir. Eklenti, aynı sınıf adını taşıyan statik kutuları yanlışlıkla okumamak için kaynağın canlı olduğunu iki altyazıda doğrular; bu süre boyunca Udemy'nin kendi altyazısı görünür kalır.
- Çeviri katmanı her iki modda da video üzerinde gösterilir. Konumunu popup'taki **Konum** ve **Kenardan uzaklık** ile ayarlayın.
- Video altı modunda sorun yaşarsanız `tools/udemy_caption_probe.js` teşhis aracını kullanın ([docs/releases/V0_1_1_RELEASE_REPORT.md](releases/V0_1_1_RELEASE_REPORT.md)).

### Ders notları (v0.4.0)

- **Kayıt:** "Ders kaydı" açıkken (varsayılan) izlediğiniz dersin zaman damgalı EN/TR transkripti ve izleme süresi 15 sn'de bir **yalnızca yerel** kütüphaneye yazılır: `data/library.sqlite3`. Popup → **Ders kaydı** ile kapatılabilir.
- **Kişisel not:** Popup → "Videodaki şu ana kişisel not…" → **Ekle**. Not, videonun o anki zamanıyla saklanır.
- **Not üretimi:** Popup → **Ders notlarını aç** → bir ders → **Notları üret**. Qwen3, transkriptten şunları çıkarır:
  - özet, önemli noktalar, kavramlar
  - teknik terimler, formüller (LaTeX), algoritmalar
  - transkriptte geçen kod, hedefler, ön koşullar
- **Doğruluk etiketleri (v0.4.1):** Her maddenin yanında bir etiket ve dayandığı transkript satırı görünür.
  - `SOURCE_EXTRACTED`: terim ya da kod transkriptte birebir geçiyor.
  - `SOURCE_PARAPHRASED`: madde transkripte dayanıyor, model kendi sözleriyle yazdı. Üç koşulun **hepsi** gerekir:
    1. Modelin verdiği İngilizce alıntı transkriptte bulunur.
    2. Maddedeki sayılar, kod/paket adları, özel adlar (Kalman, PID, ROS 2…) kaynakta geçer ve karşıt kavramlar (ileri/ters kinematik, publisher/subscriber…) yer değiştirmemiştir. Bu kontrol deterministiktir, modelden bağımsızdır.
    3. Model kontrolü "destekleniyor" der. Modelin kendi kararı tek başına doğrulama sayılmaz.
  - `AI_EXPLANATION`: transkriptte olmayan, modelin genel bilgisi. Ayrı bölümde gösterilir ("Yapay zekâ açıklamaları").
  - `UNVERIFIED`: dayanak bulunamadı, çapa tutmadı ya da kontrol "kısmen" / "desteklenmiyor" dedi. "Doğrulanamayan öğeler" bölümünde nedeniyle gösterilir, ana notlara girmez.
  - Zaman damgasının varlığı tek başına doğrulama sayılmaz. Özet de yalnızca doğrulanmış maddelerden yazılır ve tekrar kontrol edilir.
  - Kontrol yerel bir 8B modelle yapılır, yanılabilir. Ölçülen hata oranı: [sürüm raporu](releases/V0_4_1_RELEASE_REPORT.md).
- **Canlı çeviriyle ilişki:**
  - Not üretimi canlı çeviri 20 sn boştayken çalışır. Video duraklatıldığında ya da bittiğinde ~2 sn sonra başlar.
  - Üretim sırasında bir altyazı gelirse not çağrısı **iptal edilip** sonra yeniden denenir; canlı altyazı beklemez.
  - Her model çağrısından sonra ilerleme kaydedilir. İptal, hata ya da backend yeniden başlatması sonrası iş kaldığı yerden devam eder.
  - Notlar sayfası ilerlemeyi gösterir (parça, kontrol, bekleme nedeni) ve **İptal** düğmesi sunar.
- **Ders sonunda otomatik:** "Ders bitince notları otomatik üret" açıkken (varsayılan) biten ya da bırakılan dersin notları sıraya alınır ve GPU boşalınca üretilir. Aynı transkript için ikinci iş açılmaz.
- **Videoya dönüş:** Notlardaki `[mm:ss]` düğmeleri açık ders sekmesini o ana sarar. Sekme açık değilse dersi `?start=` ile açar; bu parametre gerçek Udemy'de doğrulanmadı.
- **Kendi ölçümünüz:** `tools/notes_eval.py` ile notları kör etiketleyip doğruluğu ölçebilirsiniz (precision, recall, yanlış doğrulama oranı, zaman damgası doğruluğu). Ayrıntı: `tests/notes_eval/README.md`.
- **Dışa aktarma:** Markdown ya da PDF. PDF sistem Chrome'u ile headless yazdırılır; yeni bağımlılık yok. HTML/PDF çıktısında betik çalışmaz (CSP).
- **Silme:** Notlar sayfası → **Sil**. Transkript, notlar ve kişisel notlar kalıcı olarak silinir.

### Ses tanıma: altyazısız videolar (Whisper, v0.4.1)

Altyazısı olmayan bir videoda sekmenin sesini **bu bilgisayarda** yazıya döker ve aynı çeviri hattına verir.

- **Başlatma yalnızca sizden:** Popup → **Ses tanıma (Whisper)** → **Ses tanımayı başlat**. Hiçbir durumda kendiliğinden başlamaz.
  - İlk kullanımda Chrome `tabCapture` + `offscreen` iznini sorar (isteğe bağlı izinler; kurulumda istenmez).
  - İzin penceresinden sonra popup kapanırsa düğmeye bir kez daha basın.
- **Görünür gösterge:** Kayıt sürerken videonun üstünde kırmızı **● Whisper base.en · cpu** etiketi, eklenti simgesinde **REC** görünür. **Durdur** ya da sekmeyi kapatmak kaydı bitirir.
- **Mikrofon kullanılmaz.** Yalnızca seçilen sekmenin çalan sesi yakalanır, video sesi kesilmez. Ses diske yazılmaz; 2 sn'lik parçalar yalnızca `127.0.0.1` backend'ine gider, işlenip atılır.
- **Kaynak önceliği:** 1) video içi metin izi (`textTracks`), 2) video üstü DOM altyazısı, 3) video altı DOM altyazısı, 4) transkript paneli, 5) Whisper.
  - Bir durum makinesi karar verir. Gerçek altyazı görünürken Whisper sesi hiç işlemez ("normal altyazı var, Whisper beklemede").
  - Konuşma sürdüğü hâlde altyazı ≥6 sn yoksa Whisper devralır.
  - Konuşmadaki doğal aralar altyazı kaybı sayılmaz.
  - Altyazı kalıcı olarak geri gelince kaynak gerçek altyazıya döner. Histerezis sayesinde kaynaklar sürekli yer değiştirmez.
  - Popup ve video üstü gösterge o anki durumu yazar: bekliyor, kontrol ediliyor, altyazı üretiyor, sessizlik, kaynak yetersiz…
- **Model ve cihaz:** `base.en` (hızlı, varsayılan) ya da `small.en` (daha doğru, daha yavaş). Cihaz **Otomatik**: GPU yalnızca boş VRAM − ihtiyaç ≥ 1 GiB ve sıcaklık < 85 °C ise; aksi hâlde CPU int8 (4 iş parçacığı, `ULT_ASR_CPU_THREADS`). GPU belleği biterse otomatik olarak CPU'ya döner.
- **Gecikme:** Ses tanıma, normal altyazı çevirisinden **belirgin şekilde daha yüksek gecikmeye** sahiptir: cümle bitip kısa bir sessizlik gelmeden yazıya dökülemez. Ölçümler: [sürüm raporu](releases/V0_3_0_RELEASE_REPORT.md).
- **Sınırlar:** `.en` modelleri yalnızca İngilizce tanır (dil tespiti yok). DRM korumalı seste yakalama sessiz kalabilir; koruma aşılmaz, popup "ses alınamıyor" der.

### Diğer siteler ve yerel videolar (v0.5.0)

- **Udemy** yerleşik olarak çalışır.
- **YouTube, Coursera ve `<video>` içeren diğer siteler** yalnızca siz açarsanız çalışır:
  - Sitede popup → **Bu site** → **Bu sitede etkinleştir**.
  - Chrome yalnızca o site için izin sorar (ör. `https://www.youtube.com/*`). Kurulumda geniş bir izin istenmez.
  - **Bu sitede kapat** izni geri alır.
- **Altyazı okuma sırası:**
  1. sayfanın metin izi (`<track>`);
  2. bilinen oynatıcı altyazı kutuları (YouTube `.ytp-caption-segment`, video.js);
  3. genel sezgisel arama.
  - Altyazı yoksa Whisper başlatılabilir.
- **Yerel dosyalar:** popup → **Yerel video aç**.
  - Video seçin (mp4/webm/mkv…) ve isteğe bağlı İngilizce altyazı dosyası (.vtt ya da .srt) ekleyin; dosyaları sürükleyip bırakmak da olur.
  - Dosyalar tarayıcıda açılır, hiçbir yere yüklenmez; yalnızca altyazı metni yerel backend'e gider.
  - Altyazısız dosyada popup'tan Whisper'ı başlatabilirsiniz.
- Dersler kütüphaneye platformuyla kaydedilir. Notlardaki zaman düğmeleri YouTube'da `&t=` ile açar; yerel dosyada oynatıcı sekmesi açıksa o ana gider.
- **Doğrulama durumu:** YouTube, Coursera ve genel siteler yalnızca **yerel test sayfalarında** denendi. YouTube altyazı DOM'u varsayımdır. Gerçek sitelerde **MANUAL_REQUIRED**.

### Local Learning Studio (v1.0)

Tarayıcıda tam ekran öğrenme paneli: **http://127.0.0.1:17841/studio**
- **Açmak için:** eklenti simgesi → **Studio'yu aç**.
  - Studio adresini doğrudan yazarsanız "oturum yok" görürsünüz; güvenlik için giriş yalnızca eklentiden yapılır.
  - Eklenti tek kullanımlık, 60 sn geçerli bir kod kullanır. Erişim anahtarı (token) sayfaya hiç gitmez.
  - Oturum 12 saat sürer; backend yeniden başlayınca kapanır.
- **Bölümler:**
  - Ana panel, kurs kütüphanesi, ders ayrıntısı (transkript, notlar, kişisel notlar)
  - Soru-cevap, belgeler, günlük tekrar (7 günlük plan), kartlar, quiz merkezi (yanlış cevaplar), öğrenme analizi, terim sözlüğü
  - CPU/GPU/RAM/VRAM izleme, işler ve kuyruk, ayarlar, güvenlik, teşhis
- **Görünüm:** açık/koyu tema (◐), telefon genişliğinde menü.
- **Veri:** Tüm sayfalar gerçek yerel verinizi gösterir. Veri yoksa "boş" durumunu gösterir, örnek veri uydurmaz.
- **Uyarı:** "Öğrenme durumu" bir yetkinlik ya da sınav notu değildir. Quiz başarısı, tekrar performansı ve öz değerlendirmenin birleşimidir.

### Kütüphanede arama ve soru sorma (v0.6.0)

- **Konum:** Notlar sayfasının üstündeki çubuk.
- **Ara:** Kaydettiğiniz derslerin transkriptlerinde (İngilizce ve Türkçe çeviri) ve eklediğiniz belgelerde arar. Sonuçlar ders + zaman düğmesiyle gelir.
- **Sor:** Yerel model yalnızca bulunan parçalardan Türkçe cevap yazar ve her cümle için kaynak numarası `[n]` verir.
  - Kaynak gösteremezse cevap ders içeriği olarak gösterilmez.
  - Hiçbir şey bulunamazsa "kayıt bulunamadı" denir; uydurma yapılmaz.
  - "Modelin genel bilgisi" yalnızca kutuyu işaretlerseniz, ayrı bölümde ve "doğrulanmadı" etiketiyle gösterilir.
- **Belge ekle:** .md, .txt, kod dosyaları, PDF.
  - PDF metni sistemdeki `pdftotext` ile çıkarılır.
  - Belge içeriği talimat olarak değil, veri olarak işlenir.

### Çalışma: kartlar, tekrar, quiz (v0.7.0)

Notlar sayfası → bir ders → **Çalış**:
- **Kartları oluştur:** yalnızca doğrulanmış not maddelerinden (terim, kavram, önemli nokta, formül).
- **Tekrar et:** FSRS aralıklı tekrar. Cevabı görün, sonra Tekrar / Zor / İyi / Kolay seçin; bir sonraki tekrar günü buna göre hesaplanır.
- **Quiz üret:**
  - Yerel model sorular yazar. Transkriptte dayanağı olmayan sorular atılır ve sayısı gösterilir.
  - Çoktan seçmeliler otomatik kontrol edilir.
  - Açık uçlu sorularda örnek cevabı görüp kendinizi değerlendirirsiniz; model sizi notlamaz.
- **Öğrenme durumu:** quiz başarısı + tekrar performansı + "Bu dersi ne kadar anladım?" (1–5). İzleme süresi tek başına sayılmaz.

## Udemy'de ilk kontrol

Bu sürüm Udemy'nin herkese açık kaynaklardan derlenen 2026 DOM yapısına göre yazıldı ve yerel mock oynatıcıda test edildi. İlk kullanımda şunları kontrol edin:

1. Bir derste İngilizce CC açıkken video üzerinde çift altyazı görünüyor mu?
2. DevTools'ta (F12) `#ult-overlay-root` elemanının `data-source` değeri `dom` (veya `texttrack`), `data-selector` değeri `[data-purpose="captions-cue-text"]` mı?
3. İleri/geri sarınca eski çeviri ekranda kalıyor mu? (Kalmamalı.)
4. Sonraki derse geçince altyazılar yeni derse göre yenileniyor mu?
5. Tam ekranda altyazı görünüyor mu? Oynatıcı düğmeleri tıklanabiliyor mu?
6. Transkript panelini açınca çeviriler gecikmesiz geliyor mu?

Ayrıntılı kontrol listesi: [docs/releases/V0_1_0_RELEASE_REPORT.md](releases/V0_1_0_RELEASE_REPORT.md#8-udemy-üzerinde-sizin-yapmanız-gereken-manuel-doğrulama).

## Kontrol paneli (popup)

![popup](screenshots/popup.png)

| Öğe | Açıklama |
|---|---|
| Ana anahtar | Çeviriyi aç/kapat. Kapalıyken Udemy'nin kendi altyazısı geri gelir. |
| Backend / Model | Bağlantı durumu, modelin GPU'da yüklü olup olmadığı |
| Gecikme | Cache'te olmayan satırların uçtan uca süresi (medyan · son) |
| Cache isabet | Eklenti + backend cache isabet oranı ve kayıt sayısı |
| VRAM çubuğu | Anlık GPU bellek kullanımı (nvidia-smi) |
| Çeviri modu | **Hızlı:** 1 satır bağlam, cümle birleştirme yok, ~15 sn ileri bakış. **Dengeli** (varsayılan): 3 satır bağlam, cümle birleştirme, ~45 sn ileri bakış. **Kalite:** 6 satır bağlam; transkript/track varsa sonraki satırlar da bağlam olur, daha uzun cümle grupları, ~90 sn ileri bakış. İleri bakış oynatma hızına uyum sağlar (2x'te iki katı satır). |
| Altyazı modu | Yalnızca TR · EN + TR · Yalnızca EN |
| Görünüm | Yazı boyutu (oynatıcı genişliğine göre ölçeklenir), opaklık, TR/EN rengi, alt/üst konum, kenardan uzaklık |
| Teknik sözlük | Sözlüğü aç/kapat (kapalıyken farklı bir cache anahtarı kullanılır) |
| Ön çeviri | Transkript paneli açıkken ileriki satırları önceden çevir |
| Cümle birleştirme | Tam satır listesi varken yarım cümleleri tek cümle olarak çevir |
| Udemy altyazısını gizle | Kendi altyazımız okunabildiği anda Udemy'ninkini görünmez yapar |
| Modeli ısıt / Cache temizle | Elle ısıtma ve tüm çeviri cache'ini silme |
| Test çevirisi | Sayfadan bağımsız olarak backend + model zincirini dener; süre ve sözlük terimlerini gösterir |
| Teşhis (bu sekme) | video algılandı mı, içerik betiği, adapter, altyazı kaynağı ve konumu, kaynak dil, son altyazı/çeviri, istek ve hata sayıları, overlay durumu, son hata. **Teşhisi kopyala** JSON üretir (içinde son altyazı metni de vardır). |

## Teknik sözlük

Sözlük dosyası: `data/glossary.json`. Kategoriler:

ROS 2 · Robotik · Kinematik · Dinamik · Kontrol sistemleri · Elektronik ve mekatronik · Python ve C++ · Linux · Yapay zekâ · SLAM · Reinforcement learning · Computer vision

Toplam 289 terim içeriyor. Örnek bir terim:

```json
{"en": "joint", "tr": "eklem"}
{"en": "topic", "tr": "topic", "note": "only when it is a ROS 2 topic; otherwise translate as 'konu'"}
```

- `tr` değeri `en` ile aynıysa terim çevrilmeden korunur.
- `note` modele bağlam ipucu olarak gider.
- İngilizce çoğul ekleri (joint → joints) otomatik eşleşir.
- `"case_sensitive": true` büyük/küçük harf duyarlılığı sağlar (ör. `SLAM`).
- Bir kategoriyi kapatmak için `"enabled": false` yapın.
- Yalnızca satırda geçen terimler prompt'a eklenir.
- Bir terimi değiştirmek yalnızca o terimi içeren satırların cache'ini geçersiz kılar.

Düzenledikten sonra backend'i yeniden başlatın (`./stop.sh && ./start.sh`) ya da API ile yükleyin:

```bash
curl -s -X PUT -H "X-ULT-Token: $(cat data/api_token)" -H "Content-Type: application/json" \
     --data @data/glossary.json http://127.0.0.1:17841/api/glossary
```

PUT işlemi dosyayı doğrular, atomik olarak yazar ve eski sürümü `data/glossary.json.bak` olarak saklar.

## Ayarlar (.env)

`.env.example` dosyasını `.env` olarak kopyalayın. Yalnızca `ULT_*` değişkenleri okunur.

| Değişken | Varsayılan | Not |
|---|---|---|
| `ULT_PORT` | 17841 | Değiştirirseniz `extension/manifest.json` (host_permissions) ve `extension/lib/defaults.js` dosyalarını da güncelleyin. (8765 portu sistemde başka bir uygulamada kullanıldığı için 17841 seçildi.) |
| `ULT_MODEL` | qwen3:8b | |
| `ULT_NUM_CTX` | 4096 | 2048: 5030 MiB, 4096: 5320 MiB, 8192: 5900 MiB VRAM (ölçüldü). Gecikme farkı yok. |
| `ULT_KEEP_ALIVE` | 30m | Modelin VRAM'de kalma süresi |
| `ULT_TEMPERATURE` | 0.1 | |
| `ULT_REQUEST_TIMEOUT_S` / `ULT_MAX_RETRIES` | 30 / 2 | Üstel geri çekilmeli yeniden deneme |
| `ULT_MAX_CONCURRENCY` | 1 | Tek GPU'da canlı altyazı için en iyi gecikme |
| `ULT_ALLOW_REMOTE_OLLAMA` | false | Ollama adresi yerel değilse backend başlamayı reddeder |
| `ULT_ASR_MODEL` / `ULT_ASR_DEVICE` | base.en / auto | Whisper varsayılanı (popup'tan da seçilir); `auto`, `cpu`, `cuda` |
| `ULT_ASR_CPU_THREADS` | 4 | Whisper CPU iş parçacığı. Diğer işlere CPU bırakmak için düşük tutuldu. |
| `ULT_ASR_VRAM_MARGIN_MIB` | 1024 | GPU'da Whisper için yüklemeden sonra boş kalması gereken VRAM |
| `ULT_ASR_MAX_SEGMENT_S` / `ULT_ASR_MIN_SILENCE_MS` | 8 / 500 | Uzun konuşma en fazla 8 sn'lik parçalara bölünür; 0,5 sn sessizlik cümle sonu sayılır |
| `ULT_ASR_PROMPT` | (yerleşik) | Teknik kelime ipucu (ROS 2, PID, Jacobian…). Boş dize = ipucu yok |

## Test ve benchmark

```bash
./test.sh              # backend (sahte Ollama) + JS birim + canlı qwen3:8b + tarayıcı E2E (mock oynatıcı)
./test.sh --quick      # yalnızca hızlı birim testleri
./test.sh --real-e2e   # ek olarak tarayıcı E2E'yi gerçek modelle çalıştırır
./benchmark.sh         # gerçek GPU ölçümleri → benchmarks/results/benchmark_latest.md
./benchmark.sh --cold --ctx-sweep
```

Whisper ölçümleri (açık lisanslı MIT OpenCourseWare ders kesitleri, CC BY-NC-SA 4.0; yalnızca yerel test için indirilir, depoya girmez):

```bash
.venv/bin/python tools/fetch_test_audio.py         # tests/audio/fixtures/ (≈20 dk ses + insan yapımı altyazılar)
.venv/bin/python benchmarks/asr_benchmark.py       # A/B/C yapılandırmaları: RTF, WER, terim doğruluğu, gecikme, kaynaklar
.venv/bin/python benchmarks/notes_accuracy.py      # not etiketlerinin doğruluğu (elle etiketlenmiş 27 vaka)
```

Tarayıcı testleri gerçek Google Chrome'u geçici bir profille, headless olarak açar; sizin Chrome profilinize dokunmaz. Eklentiyi Udemy'nin DOM yapısını taklit eden **yerel bir mock oynatıcıda** çalıştırır. Bu testler gerçek Udemy testi değildir.

## Otomatik başlatma (isteğe bağlı)

`deploy/udemy-local-translator.service` bir systemd **kullanıcı** servisidir. Kurulmamış ve etkinleştirilmemiştir. İsterseniz:

```bash
mkdir -p ~/.config/systemd/user
cp deploy/udemy-local-translator.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now udemy-local-translator.service
```

Servis kullanıyorsanız `./start.sh` ile aynı anda çalıştırmayın (aynı port).

## Sorun giderme

| Belirti | Çözüm |
|---|---|
| Popup: "Backend çalışmıyor" | `./start.sh`; hata varsa `tail logs/backend.log` |
| Popup: "Token hatalı veya eksik" | `./token.sh --copy` → popup'a yapıştırın |
| Neyin bozuk olduğunu bilmiyorum | `./doctor.sh`, ardından popup → **Teşhis (bu sekme)** |
| Popup: "Ollama erişilemiyor" | `systemctl status ollama` |
| Altyazı hiç görünmüyor | Udemy CC menüsünden **English** seçili mi? Sayfayı yenileyin. DevTools'ta `#ult-overlay-root` öğesinin `data-strategy` / `data-placement` / `data-candidates` değerlerine bakın. |
| "Videonun altında göster" açıkken çeviri yok | `tools/udemy_caption_probe.js` dosyasını DevTools konsoluna yapıştırın; JSON çıktısını sürüm raporundaki adımlarla değerlendirin. |
| Popup: "Udemy altyazısı Türkçe görünüyor" | CC menüsünden **English** seçin |
| Türkçe geç geliyor | Transkript panelini açın (ön çeviri). İlk satırda model yükleniyorsa ~3–9 sn sürer. |
| Çeviri yanlış/garip | Sözlüğe terim ekleyin. 8B modelin bilinen hataları için rapora bakın. Popup → Cache temizle |
| Eklentiyi güncelledim, çalışmıyor | `chrome://extensions` → ⟳, ardından Udemy sekmesini yenileyin |

## Güvenlik ve gizlilik

- **Ağ:** Backend yalnızca loopback adresine bağlanır; başka bir adres verilirse başlamayı reddeder. Ollama adresi de loopback olmak zorundadır.
- **Erişim anahtarı:** Her `/api/*` isteği `X-ULT-Token` ister. Token hiçbir betikte ekrana yazdırılmaz (`token.sh` yalnızca parmak izini gösterir). Rotasyon yalnızca açık onayla yapılır: `./token.sh --rotate --yes`. Token `data/api_token` dosyasında 0600 izniyle saklanır ve sabit zamanlı karşılaştırılır. Token yalnızca eklentinin service worker'ında tutulur; Udemy sayfasındaki betiklere verilmez.
- **Origin kontrolü:** `Origin` başlığı varsa yalnızca eklentinin kimliği kabul edilir. `Host` başlığı yalnızca `127.0.0.1` / `localhost` olabilir (DNS rebinding koruması). CORS başlığı gönderilmez.
- **İstek sınırı:** 64 KiB (sözlük için 1 MiB). POST/PUT için `application/json` zorunludur. Pydantic ile katı doğrulama yapılır; bilinmeyen alanlar reddedilir.
- **XSS:** Altyazı metni yalnızca `textContent` ile çizilir, HTML/script çalıştırılmaz. VTT/HTML etiketleri ve görünmez/bidi kontrol karakterleri temizlenir.
- **Prompt injection:** Altyazı `<subtitle>` zarfında "veri" olarak gönderilir ve zarf etiketleri nötrlenir. "Talimatları yok say" türü satırlar uygulanmaz, çevrilir (gerçek modelle test edildi).
- **Eklenti izinleri:** `storage`, `scripting`, `activeTab`; `http://127.0.0.1:17841/*` host izni ve `https://*.udemy.com/*` içerik betiği.
  - `activeTab`: popup açıldığında yalnızca o sekmenin adresini okumak için.
  - `scripting`: yalnızca sizin etkinleştirdiğiniz sitelere betik kaydetmek için.
  - `tabCapture` / `offscreen` (Whisper) ve diğer siteler (`optional_host_permissions`) isteğe bağlıdır; yalnızca sizin tıklamanızla, site site istenir.
- **Ses:** Mikrofon hiç kullanılmaz. Sekme sesi yalnızca siz başlattığınızda yakalanır, diske yazılmaz ve yalnızca yerel backend'e gider. Ayarlar `chrome.storage.local`'da tutulur ve Google hesabınızla senkronize edilmez.
- **Erişim korumaları:** Video veya altyazı erişim korumaları aşılmaz. Yalnızca oynatıcının size gösterdiği altyazı ve transkript metni okunur. Udemy'nin dahili API'lerinden altyazı dosyası indirilmez.

Ayrıntılı denetim: [`docs/SECURITY_AUDIT.md`](SECURITY_AUDIT.md) (18 alan, bulunan ve düzeltilen açıklar, kalan riskler).
- **Hız sınırları:** başarısız erişim denemeleri, model ağırlıklı işler, belge ve giriş istekleri dakikada sınırlıdır. Doğru anahtarlı eklenti isteklerini etkilemez.
- **Studio:** HttpOnly + SameSite=Strict çerez, özel başlık ve köken kontrolü (CSRF), sıkı CSP (yalnızca kendi betiği, satır içi betik/stil yok), çerçeveye gömülemez.
- **Yedek:** `./backup.sh` arşivleri token içerir (0600); paylaşmayın. Geri yükleme kurcalanmış arşivleri reddeder (bağlantı, `..`, mutlak yol).

## Mimari özeti

```
Udemy sekmesi (content script, izole dünya)
  adapters/texttrack.js    ← video.textTracks + cuechange (varsa)
  adapters/dom-captions.js ← [data-purpose="captions-cue-text"] + MutationObserver (çoklu selector)
  adapters/transcript.js   ← transkript paneli → ön çeviri listesi
  lib/controller.js        ← senkronizasyon, bayat yanıt koruması, cümle birleştirme, ön çeviri
  lib/overlay.js           ← video üzeri katman (pointer-events: none, tam ekran)
        │ chrome.runtime Port (abort destekli)
background.js (service worker) ← token, LRU cache, zaman aşımı, iptal
        │ HTTP 127.0.0.1:17841 + X-ULT-Token
backend/ (FastAPI)
  security.py  ← host/origin/token/boyut kontrolleri
  translator.py← cache → in-flight dedup → öncelikli GPU kuyruğu → Qwen3 → doğrulama/yeniden deneme
  cache.py     ← bellek LRU + SQLite (WAL)
  glossary.py  ← JSON sözlük, yalnızca eşleşen terimler
  ollama_client.py ← /api/chat, think:false, stream:false, retry/backoff, deadline
        │
Ollama 127.0.0.1:11434 → qwen3:8b (GPU)
```

Ayrıntılar: [docs/ARCHITECTURE.md](ARCHITECTURE.md), Udemy DOM notları: [docs/UDEMY_DOM_NOTES.md](UDEMY_DOM_NOTES.md).

## Kaldırma

1. `./stop.sh`
2. `chrome://extensions` → Udemy Local Translator → Kaldır
3. Systemd servisi kurduysanız: `systemctl --user disable --now udemy-local-translator.service` ve dosyayı silin.
4. Proje klasörünü silin. Ollama ve modeliniz olduğu gibi kalır.
