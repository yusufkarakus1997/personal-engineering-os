# V0.5.0 — Çoklu platform

**Durum: IMPLEMENTED (yerel test sayfalarında). Gerçek YouTube / Coursera / diğer siteler: MANUAL_REQUIRED.**

## Ne değişti
| Bileşen | Açıklama |
|---|---|
| `extension/lib/platforms.js` | Platform tanımları: Udemy (yerleşik), YouTube, Coursera, genel HTML5, yerel dosya. Her biri: eşleşme, ders kimliği/başlığı, "zamana git" bağlantısı. Saf mantık, Node'da test edilir. |
| İzinler | Kurulumda yalnızca `storage`, `scripting`, `activeTab` + yerel backend host izni + Udemy içerik betiği. YouTube/Coursera/diğer siteler `optional_host_permissions`; popup'tan, kullanıcının tıklamasıyla, **site site** istenir (ör. `https://lms.example.edu/*`). `<all_urls>` hiçbir zaman verilmez. |
| Dinamik betik kaydı | İzin verilen sitelere aynı içerik betikleri `chrome.scripting.registerContentScripts` ile kaydedilir. İzin değişince güncellenir; açık sekmeye hemen enjekte edilir. Çift enjeksiyon korumalı. |
| Popup "Bu site" | Platform ve durum (yerleşik / kapalı / etkin), **Bu sitede etkinleştir / kapat**, **Yerel video aç** |
| Altyazı okuma | Platformdan bağımsız: metin izi → DOM stratejileri (YouTube `.ytp-caption-segment` eklendi; video.js vardı) → sezgisel arama. Altyazı yoksa Whisper. |
| Yerel oynatıcı | `player.html`: video + .vtt/.srt (SRT→VTT dönüştürülür), sürükle-bırak. Dosyalar tarayıcıda açılır, hiçbir yere yüklenmez; yalnızca altyazı metni yerel backend'e gider. Ders kimliği = ad+boyut+tarih özeti. |
| Kütüphane | Dersler platformuyla kaydedilir. Not ve transkript bağlantıları platforma göre: Udemy `?start=`, YouTube `&t=Ns`, Coursera ders adresi, genel site adresi. HTML/PDF dışa aktarmada yalnızca udemy/youtube/coursera bağlantıları tıklanabilir. |
| "Videoda bu ana git" | Açık sekme ders anahtarıyla bulunur (yerel dosya dahil). Yoksa platform adresi açılır; yerel dosyada "oynatıcıda yeniden açın" denir. |

## Bulunan ve düzeltilen hata
- **Sayfadan ayrılırken son transkriptin kaybolması** (tüm platformlarda, Udemy dahil):
  - Sayfa kapanırken (`pagehide`) gönderilen son yükleme worker'a hiç ulaşmıyordu (E2E'de ölçüldü). Kayıp, 15 sn'lik periyodik yüklemeyle sınırlıydı.
  - Artık yeni transkript satırları ~3 sn içinde yükleniyor; kayıp en fazla ~3 sn.
  - Oturum, etkinlik ve otomatik not istekleri port kapanınca da iptal edilmiyor.

## Testler (hepsi yerel, mock)
| Test | Sonuç |
|---|---|
| `tests/js/platforms.test.js` (4) | geçti: platform tespiti (alt alan adı, benzer alan adı tuzağı), kimlikler, bağlantılar, izin deseni |
| `tests/backend/test_platforms_v050.py` (3) | geçti: platform bağlantıları, HTML'de yalnızca bilinen alan adlarına bağlantı, oturum kayıtları, `javascript:` yolu reddi |
| E2E `platform_manifest_permissions` | PASS: kurulum izinleri dar; isteğe bağlı siteler kendiliğinden verilmemiş; kayıtlı site betiği yok |
| E2E `platform_popup_site_section` | PASS: YouTube "kapalı + yalnızca https://www.youtube.com/*", Udemy "yerleşik", genel site yalnızca kendi kökeni, eklenti sayfası "çalışmaz" |
| E2E `platform_generic_html5_texttrack` | PASS (sahte ve gerçek model): `<track>` altyazısı çevrildi, 0 yanlış kare, ders `web` olarak kaydedildi |
| E2E `platform_youtube_like_dom_mock` | PASS (sahte ve gerçek model): **varsayılan** YouTube altyazı DOM'u (`ytp` stratejisi, iki satırlı altyazı), 0 yanlış kare |
| E2E `platform_local_file_player` | PASS (sahte ve gerçek model): .srt yüklendi, iz `hidden`, çeviri doğru, ders `local` / dosya adıyla kaydedildi |

## MANUAL_REQUIRED
1. youtube.com'da: popup → **Bu sitede etkinleştir** → Chrome izni → İngilizce altyazıyı (CC) açın → Türkçe altyazı görünmeli. YouTube altyazı DOM'u bu makinede doğrulanmadı.
2. coursera.org'da aynı adımlar. Coursera'nın `<track>` / video.js kullandığı varsayılıyor.
3. İzni geri alma: popup → **Bu sitede kapat** → sayfayı yenileyin → eklenti çalışmamalı.
4. Yerel oynatıcı: kendi .mp4 + .srt dosyanız.
