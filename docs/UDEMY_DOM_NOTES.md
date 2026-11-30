# Udemy oynatıcı DOM notları (Kasım 2026)

Bu notlar **yalnızca herkese açık kaynaklardan** derlendi. Udemy hesabına giriş yapılmadı, ders sayfası indirilmedi. Gerçek sayfada doğrulama manuel adımlarda size bırakıldı.

## Altyazı metni
- `[data-purpose="captions-cue-text"]` — o an görünen cue. Yalnızca bir cue aktifken var olur.
  - Kaynaklar: read-frog PR #2447 (2026-11-05), Firefox PiP `udemy.js` wrapper (2026-07), çok sayıda topluluk eklentisi.
- Konteyner: `[id$="-captions-display-container"]` (`#lecture-<N>-captions-display-container`), `<video>` elemanının kardeşi.
- CSS sınıfları hash'li CSS modülleri ve sürümler arasında değişiyor:
  - Mayıs 2026: `captions-display--captions-container--PqdGQ`
  - Eylül–Kasım 2026: `captions-display-module--captions-container--AezHx`

  Bu yüzden eklenti önce `data-purpose` ve id son ekini, ardından kısmi sınıf adlarını, en son genel oynatıcı kalıplarını dener (`adapters/dom-captions.js` → `CUE_SELECTORS`).

## Altyazı konumu: "Videonun altında göster" (v0.1.1)

**Gerçek Udemy'de kullanıcı tarafından doğrulanan (30 Kasım 2026):**
- `video.textTracks.length === 0`
- "Videonun altında göster" **kapalı**: altyazı `#lecture-<N>-captions-display-container` içinde; eklenti çalışıyor.
- "Videonun altında göster" **açık**: `#lecture-76162011-captions-display-container` **DOM'da var ama boş**; v0.1 eklentisi çeviri yapmıyordu.

**Doğrulanmamış (varsayım):** Video altı modundaki gerçek kapsayıcının işaretlemesi. v0.1.1 bu nedenle tek bir tahmine dayanmaz:
1. Udemy'nin 2023 kaynağındaki "well" bileşeni: `[class*="well--text"]`, `[class*="well--container"]`
2. Video altında `[data-purpose="captions-cue-text"]` (calm-captions'ın "cue'nun videonun altında olup olmadığını kontrol etme" notuna dayanıyor)
3. Genel `caption` / `subtitle` adlandırmaları
4. Bunların hiçbiri tutmazsa: oynatma sırasında videonun hemen altında/üstünde metni tekrar tekrar değişen öğeyi bulan sezgisel izleyici

Gerçek yapıyı doğrulamak için: `tools/udemy_caption_probe.js` (bkz. docs/releases/V0_1_1_RELEASE_REPORT.md).

## textTracks
- Kaynaklara göre masaüstü oynatıcıda `video.textTracks` **boş**; Udemy VTT'yi kendisi çekip kendi DOM'una çiziyor. (read-frog: "Udemy's lecture player has no text tracks"; S·IA çalışma zamanı incelemesi, 2026-08.)
- `TextTrackAdapter` yine de ilk sırada tutuluyor. Mobil/yerel kontroller modunda veya gelecekte track kullanılırsa otomatik devreye girer.

## Transkript paneli
- Yapı: `[data-purpose="transcript-panel"]` → `p[data-purpose="transcript-cue"]` → `span[data-purpose="cue-text"]`
- Aktif satır: `data-purpose="transcript-cue-active"`
- Zamanlama bilgisi yok. Panel yalnızca açıkken DOM'da bulunur.
- Eklenti bunu ön çeviri listesi ve aktif satır ipucu olarak kullanır.

## Oynatıcı / kontroller / tam ekran
- Yapı: `[data-purpose="shaka-video-player"]` → `#shaka-video-container-<N>` → `video#lecture-<N>` ve altyazı konteyneri.
- `<N>` URL'deki ders kimliği değildir.
- Kontroller: `[data-purpose="video-control-bar"]`, `[data-purpose="video-controls"]`, `fullscreen-button`, `captions-dropdown-button`.
- Tam ekran elemanı kaynaklarda çelişkili (dış oynatıcı konteyneri veya video sarmalayıcısı). Eklenti `fullscreenchange` olayında katmanı her durumda `document.fullscreenElement` içine taşır.

## URL ve ders değişimi
- Desen: `/course/<slug>/learn/lecture/<id>`. Quiz dersleri `/learn/quiz/...` altındadır.
- Ders değişimi SPA navigasyonuyla olur ve URL yeni video yüklenirken değişir. Oynatıcı düğümü yeniden oluşturulabilir.
- Eklentinin ders değişimini algılama yolları: URL yoklama (1 sn), `navigation`/`popstate`, video `loadstart` (src değişimi) ve sayfa MutationObserver'ı. Elemanlar önbelleğe alınmaz, her seferinde yeniden bulunur.

## Bilinen tuzaklar
- Altyazı yalnızca CC açıkken çizilir.
- Türkçe arayüz kullanıcılarına Udemy otomatik olarak Türkçe iz seçebilir. Eklenti Türkçe satırları algılar, çevirmez ve popup'ta uyarır.
- "Altyazıyı videonun altında göster" ayarı farklı bir DOM kullanıyor (kullanıcı doğruladı). v0.1.1'de desteklendi; işaretlemenin kendisi henüz doğrulanmadı (yukarıya bakın).
- Udemy Business: `<şirket>.udemy.com`. Manifest `https://*.udemy.com/*` ile eşleşir.

## Kasıtlı olarak kullanılmayanlar
- `/api-2.0/.../lectures/<id>/?fields[asset]=captions` ile tam VTT indirme: teknik olarak mümkün (bazı eklentiler yapıyor), ama oynatıcının normal arayüzü değil, Udemy'nin dahili API'si. "Yalnızca normal oynatıcı erişimi" ilkesine uymadığı için uygulanmadı. Karar kullanıcıya bırakıldı (bkz. rapor).

## Kaynaklar
- https://github.com/mengxi-ream/read-frog/pull/2447
- https://github.com/mozilla-firefox/firefox/blob/main/browser/extensions/pictureinpicture/video-wrappers/udemy.js
- https://github.com/Christian-Yugen/S.IA_Audio-learning/tree/main/docs/reports
- https://github.com/kesanchezgo/udemy-subtitle-bridge/blob/main/scripts/e2e-harness.mjs
- https://github.com/VALTEL6342/udemy-subtitle-bridge/blob/main/docs/06-UDEMY-HTML-INTEGRACION.md
- https://github.com/hunghg255/blog-hunghg/blob/master/posts/blogs/udemy-captions-auto-select-editor.md
- https://github.com/wendy0005/udemyextension/blob/main/exampleall.html
- https://github.com/thatanjan/system-design-transcript
