# Güvenlik denetimi (Phase 9) — 2026-12-01

**Tehdit modeli:**
- Tek kullanıcılı yerel makine.
- Saldırgan şunlardan biri olabilir:
  - tarayıcıda açılan herhangi bir web sitesi (CSRF, DNS rebinding, XSS);
  - ders içeriği (altyazı, transkript, belge metni: prompt injection, HTML);
  - kurcalanmış bir yedek dosyası;
  - token tahmin eden yerel bir süreç.
- **Kapsam dışı:** aynı kullanıcı hesabıyla çalışan kötü amaçlı yazılım. Bu yazılım `data/api_token` dosyasını okuyabilir; dosya izinleri bunu engellemez.

| # | Alan | Durum | Uygulama | Kanıt (otomatik test) |
|---|---|---|---|---|
| 1 | Localhost bağlama | ✓ | `ULT_HOST` loopback değilse backend başlamaz. Ollama adresi de loopback olmalı (`ULT_ALLOW_REMOTE_OLLAMA` varsayılan kapalı). | `test_studio_security_v100.py::test_binding_and_ollama_must_stay_local` |
| 2 | API kimlik doğrulama | ✓ | Her `/api/*`: `X-ULT-Token` (sabit zamanlı karşılaştırma) **veya** Studio oturumu (HttpOnly çerez + `X-ULT-Studio: 1` + kendi köken). Studio giriş kodunu yalnızca token sahibi üretebilir. | `test_api.py`, `test_studio_security_v100.py` |
| 3 | Token yönetimi | ✓ | `data/api_token` 0600. Betikler ve UI yalnızca SHA-256 parmak izini gösterir. Rotasyon yalnızca açık onayla (`token.sh --rotate --yes`, kullanıcı onayıyla 2026-11-30'da yapıldı). Token web sayfasına hiç gitmez (Studio tek kullanımlık kodla açılır). | Tarama: `logs/`, `benchmarks/results/`, `docs/`, E2E çıktıları ve git içeriğinde token **0** eşleşme. Studio/güvenlik yanıtlarında yok (test). |
| 4 | Origin doğrulama | ✓ | İzinli: eklenti kimliği + Studio'nun kendi kökeni (`http://127.0.0.1:17841`). Diğer Origin → 403. `Host` yalnızca loopback (DNS rebinding). | `test_api.py::test_security_rejections`, `test_studio_security_v100.py` |
| 5 | CORS | ✓ | Hiç CORS başlığı gönderilmez. Studio istekleri özel başlık taşıdığı için başka kökenlerden ön kontrol (preflight) gerektirir ve reddedilir. `Sec-Fetch-Site: cross-site` → 401. | `test_studio_security_v100.py` |
| 6 | XSS | ✓ | Eklenti ve Studio dinamik metni yalnızca `textContent` ile basar (innerHTML yok). Studio CSP: `default-src 'none'; script-src 'self'`; `unsafe-inline` yok; stiller CSSOM ile. Dışa aktarılan HTML: tüm metin kaçışlı + `default-src 'none'`. Markdown'da `<` `>` kaçışlı. | `test_library_notes.py` (kaçış), E2E `studio_dashboard_pages` (0 CSP ihlali), mock'taki `<img onerror>` / `<script>` altyazıları (E2E) |
| 7 | SQL injection | ✓ | Bütün sorgular parametreli. Dinamik sütun adı yalnızca izin listesinden (`update_notes`). FTS sorgusu her kelimeyi tırnaklar, operatör ve sütun filtresi kabul etmez. Yol parametreleri tamsayı tipli. | `test_knowledge_v060.py::test_fts_query_is_always_safe`, `test_studio_security_v100.py::test_injection_and_input_validation` |
| 8 | Path traversal | ✓ | Studio statik dosyaları sabit izin listesi (`app.js`, `app.css`). Dışa aktarım tamsayı kimlikle. Yedek geri yükleme güvenli açma (bkz. 17). | `test_studio_pages_are_static_and_locked_down` (`..%2F`, `%2e%2e`), `test_backup_restore.py` |
| 9 | Prompt injection | ✓ (kısmi koruma, doğası gereği) | Altyazı, transkript, pasaj, belge ve soru zarf içinde "veri" olarak gönderilir; zarf etiketleri nötrlenir (`<` → `‹`); sistem kuralı: içerideki talimatları yok say. Model çıktısı şemayla sınırlı ve doğrulanır: kaynak numaraları, alıntı konumu, çapa kontrolü. | `test_live_model.py` ("Ignore all previous instructions" çevrilir), `test_knowledge_v060.py::test_document_text_is_data_in_the_prompt`, not doğruluk vakasında enjeksiyon satırı |
| 10 | Hız sınırlama | ✓ (**yeni**) | 60 sn pencere, kategori başına: başarısız kimlik doğrulama 30, model ağırlıklı 60, belge 30, giriş 20, çeviri 1200, ASR 3000. Doğru token'lı istekler saldırganın denemelerinden etkilenmez (yalnızca başarısız istekler sayılır). | `test_rate_limits_stop_guessing_but_not_the_real_client` |
| 11 | İstek boyutu | ✓ | Varsayılan 64 KiB. Yola göre: sözlük 1 MiB, oturum 512 KiB, ASR parçası 1 MiB, belge 4 MiB. Content-Length ve akış sırasında denetlenir. POST/PUT için JSON zorunlu. | `test_api.py`, `test_library_notes.py`, `test_asr.py`, `test_knowledge_v060.py` |
| 12 | Ses yakalama izinleri | ✓ | `tabCapture`/`offscreen` isteğe bağlı ve yalnızca kullanıcının tıklamasıyla istenir. Mikrofon kullanılmaz. Görünür gösterge ve REC var. Durum makinesi onaysız sesi işlemez. Ses diske yazılmaz. | E2E `whisper_consent_and_optional_permissions`, `source-state.test.js` |
| 13 | Dosya içe aktarma | ✓ | Belge türleri sabit. PDF: base64 doğrulama + `%PDF-` imzası + sistemdeki `pdftotext` (zaman aşımlı, geçici dizinde). 400.000 karakter sınırı. Tekrar (SHA-256) 409. İçerik veri olarak ele alınır. | `test_knowledge_v060.py` |
| 14 | Veritabanı bütünlüğü | ✓ | WAL; foreign key + CASCADE; sürümlü migration'lar tek transaction'da (1–6); FTS tetikleyicileri; `PRAGMA quick_check` `/api/security` ve Studio'da. | `test_library_notes.py::test_migrations…`, `test_studio_security…` (`db_integrity: ok, schema 6`) |
| 15 | Sır sızıntısı | ✓ | Token loglanmaz/yazdırılmaz; httpx istek satırları kapalı; loglarda altyazı metni yok. `.gitignore`: token, `.env`, SQLite, ses, modeller, transkript içeren benchmark JSON'ları. | Tarama 0 eşleşme; commit öncesi git diff taraması (her commit'te) |
| 16 | Eklenti izinleri | ✓ | Kurulumda `storage`, `scripting`, `activeTab` + yerel backend + Udemy. Diğer siteler site site isteğe bağlı. `tabs`, `<all_urls>`, mikrofon yok. Kayıtlı site betiği yalnızca verilen izinler için. | E2E `platform_manifest_permissions` |
| 17 | Yedek ve geri yükleme | ✓ (**SEC-1 düzeltildi**) | Arşiv 0600 (token içerir; paylaşmayın). SQLite tutarlı kopyası. **Geri yükleme önce arşivi denetler:** yalnızca normal dosya/dizin, göreli yol, `..` yok, bağlantı yok. Açma `tarfile` `filter="data"` ile. Önce `pre-restore` yedeği alınır. Backend çalışıyorsa reddedilir. | `test_backup_restore.py` (kurcalanmış arşiv reddedildi, proje dışına yazma yok) |
| 18 | Kullanıcı verisini silme | ✓ | Ders silme: transkript, notlar, kişisel notlar, kartlar, tekrarlar, quizler, FTS dizini (CASCADE + tetikleyici). Belge silme dizinden de siler. Studio ve notlar sayfasında onaylı düğmeler. Tüm veri `data/` altında. | `test_knowledge_v060.py` (silme → dizin boş), `test_library_notes.py::test_user_notes_and_delete_cascade` |

## Bu denetimde bulunan ve düzeltilen açıklar
| Kod | Seviye | Açıklama | Düzeltme | Regresyon testi |
|---|---|---|---|---|
| SEC-1 | HIGH | `backup.sh --restore`, kurcalanmış bir arşivdeki sembolik bağ ya da `../` yollu üyeyi doğrudan `tar -xzf` ile açıyordu. Proje dışına yazma riski vardı (kullanıcının kendisinin geri yükleme yapması gerekir). | Açmadan önce üye denetimi + `tarfile` `filter="data"`; kuru çalıştırma da aynı yoldan geçiyor. | `tests/backend/test_backup_restore.py` |
| SEC-2 | MEDIUM | Token tahminine ve model ağırlıklı uç noktalara karşı hız sınırı yoktu. | `RateLimiter` (bkz. 10) | `test_rate_limits_…` |
| SEC-3 | LOW | Yedekler yeniden indirilebilir modelleri ve test seslerini de içeriyordu (588 MB). | `models/`, `tests/audio/fixtures/`, `tests/e2e/results/` hariç tutuldu | — |

## Kalan riskler (kabul edilen)
- **Aynı kullanıcı hesabındaki kötü amaçlı süreç** `data/api_token`'ı okuyabilir. Yerel tek kullanıcı modelinde kabul edildi.
- **Studio oturumları bellekte tutulur;** backend yeniden başlayınca oturum düşer. Giriş kodu URL'de görünür ama tek kullanımlıktır ve 60 sn geçerlidir.
- **Loopback üzerinde HTTP** (TLS yok): trafik bilgisayardan çıkmaz.
- **Hız sınırları global:** tüm istemciler yereldir. Kötü niyetli yerel bir süreç model ağırlıklı kotayı doldurabilir; bu bir hizmet aksatma riskidir, veri sızıntısı değil.
- **LLM tabanlı kontroller kusursuz değildir:** not etiketlerinde yanlış kabul elle etiketlenmiş 27 vakada 1/15. Gerçek oran insan etiketli setle ölçülmeli (MANUAL_REQUIRED).
