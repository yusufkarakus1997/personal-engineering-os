# Personal Engineering OS

**Udemy Local Translator → Local Learning Studio → Personal Engineering OS** · sürüm `2.0.1-rc1` (sürüm adayı) · lisans [MIT](LICENSE)

Tamamen **yerel** çalışan kişisel bir mühendislik çalışma ortamı. İki parçadan oluşur:

1. **Canlı altyazı çevirmeni (Chrome eklentisi):** Udemy'de (ve izin verdiğiniz diğer sitelerde) İngilizce ders altyazılarını, bilgisayarınızda çalışan **Qwen3 8B (Ollama)** ile gerçek zamanlı olarak Türkçeye çevirir ve videonun üzerinde senkron gösterir.
2. **Studio (Personal Engineering OS):** tarayıcıda açılan 22 bölümlü bir panel. Ders notları, kütüphanede soru-cevap, tekrar kartları, üniversite planı, matematik ve robotik laboratuvarı, donanım envanteri, araştırma, mentor, kariyer ve bağlam yalıtımlı bir AI asistan içerir.

Hepsi aynı yerel backend'i (`127.0.0.1:17841`) ve aynı yerel modeli kullanır. Bulut, ücretli API ve telemetri yoktur; veriniz makineden çıkmaz.

![Studio: kütüphanede soru-cevap (mock ders verisiyle)](docs/screenshots/studio_overview.png)

> **Durum:** sürüm adayı (RC). Otomatik testler sahte (mock) bir Udemy oynatıcısında ve gerçek modelle geçiyor. **Gerçek Udemy sayfasında** doğrulama ve bir haftalık gerçek kullanım henüz yapılmadı (`MANUAL_REQUIRED`). Ayrıntı: [docs/PROJECT_STATE.md](docs/PROJECT_STATE.md).

---

## İçindekiler
- [Ne yapar?](#ne-yapar)
- [Tasarım ilkeleri](#tasarım-ilkeleri)
- [Mimari](#mimari)
- [Depo yapısı](#depo-yapısı)
- [Kurulum ve ilk çalıştırma](#kurulum-ve-ilk-çalıştırma)
- [Testler](#testler)
- [Ölçülen performans](#ölçülen-performans)
- [Bilinen sınırlar](#bilinen-sınırlar)
- [Yol haritası: nasıl geliştirilmeli?](#yol-haritası-nasıl-geliştirilmeli)
- [Geliştirme kuralları](#geliştirme-kuralları)
- [Belgeler](#belgeler)

---

## Ne yapar?

### Canlı altyazı çevirisi (eklenti)
- **Altyazı:** oynatıcının ekranda gösterdiği altyazıyı okur, yerel modele çevirtir ve videonun üzerinde Türkçe (ya da EN + TR) gösterir.
- **Ön çeviri:** transkript paneli açıkken ileriki satırlar önceden çevrilir. Yarım cümleler birleştirilip cümle olarak çevrilir.
- **Teknik sözlük:** ROS 2, robotik, kontrol, elektronik, Python/C++, Linux, yapay zekâ ve bilgisayarlı görü terimleri için düzenlenebilir (`data/glossary.json`). Kod, komut ve dosya yolları çevrilmez.
- **Önbellek:** çevrilen satırlar SQLite'ta tutulur. Aynı ders ikinci kez izlenirken model çalışmaz.
- **Ses tanıma (isteğe bağlı):** altyazısız videolar için yerel Whisper.
- **Diğer kaynaklar:** YouTube, Coursera, başka web siteleri ve yerel video dosyaları. Her site sizin tıklamanızla tek tek izin alır.

### Öğrenme (Local Learning Studio)
- **Ders notları:** transkriptten üretilir. Her madde kaynağıyla etiketlenir: `SOURCE_EXTRACTED`, `SOURCE_PARAPHRASED`, `AI_EXPLANATION`, `UNVERIFIED`. "Kaynağa dayanıyor" etiketi için alıntının transkriptte bulunması ve anlam kontrolünden geçmesi gerekir; modelin kendi beyanı yetmez.
- **Kütüphane ve çalışma:** derslerde ve belgelerde arama ve kaynaklı soru-cevap. FSRS ile aralıklı tekrar kartları, quiz ve öğrenme analizi.

### Personal Engineering OS modülleri
| Alan | Modüller |
|---|---|
| Günlük | Bugün (gerekçeli öneriler), günlük görevler, raporlar, bildirimler, birleşik arama |
| Akademik | Üniversite ve mezuniyet planı, sınav merkezi, akademik araştırma |
| Hesap ve laboratuvar | Matematik ve mühendislik laboratuvarı (deterministik hesap), robotik ve simülasyon laboratuvarı (izole ROS 2 çalışma alanı `sim_ws/`) |
| Bilgi | Bilgi grafiği, mühendislik mentoru, AI asistan (bağlam yalıtımlı) |
| Proje ve kariyer | Donanım envanteri ve proje merkezi, girişimcilik, kariyer ve portföy |
| Sistem | Yedekleme, güvenlik sayfası (yalıtım sondası), model işleri paneli (ilerleme, iptal) |

**Gerçek veriyi içe aktarma:** `templates/import/` altında 8 şablon var: dersler, transkript, donanım envanteri, gereksinimler, risk kaydı, BOM, yetkinlikler ve araştırma kayıtları. CSV içe aktarma önce bütün satırları doğrular, yedek alır ve tek seferde yazar. Demo verisi yalnızca adında `demo` geçen ayrı bir veritabanına yüklenir.

## Tasarım ilkeleri
- **Tamamen yerel:**
  - Backend yalnızca loopback'e bağlanır, Ollama da yerel olmak zorundadır.
  - Kişisel veri (`data/`) depoya girmez.
- **Erişim korumalarına saygı:**
  - Yalnızca oynatıcının size gösterdiği altyazı ve transkript okunur.
  - Udemy'nin dahili API'leri çağrılmaz.
  - Gerçek Udemy oturumu otomasyonla sürülmez.
- **Sayılar koddan gelir:** hesaplar deterministik koddan gelir. Model yalnızca açıklama yazar ve çıktısı `provenance=model` olarak etiketlenir. Kullanıcı ifadeleri `eval` ile değil, kendi ayrıştırıcımızla işlenir.
- **Canlı altyazı önce:** her model çağrısı tek bir öncelik kapısından geçer.
  - Altyazı, asistan ve not işlerini kesebilir.
  - Kesilen işin yazdığı kısım korunur, iş kaldığı yerden sürer.
  - Hiç ilerleyemeyen işe kısa, kesilmeyen bir pay verilir.
- **Güvenli kod çalıştırma:**
  - Kullanıcı kodu yalnızca açık eylemle çalışır.
  - Sudo gerektirmeyen çekirdek yalıtımı (seccomp + Landlock) kullanılır; ağ yoktur, ev dizini okunamaz, proje dizinine yazılamaz.
  - Yalıtım doğrulanmazsa kod hiç çalışmaz.
- **Dürüst raporlama:** sahte (mock) testler "doğrulandı" sayılmaz. Ölçülmeyen başarı yazılmaz. Doğrulanamayanlar `MANUAL_REQUIRED` olarak kalır.

## Mimari

```mermaid
flowchart LR
  subgraph Chrome
    CS["İçerik betiği<br/>altyazı okuma, senkron, overlay"]
    SW["Service worker<br/>token, LRU önbellek, iptal"]
    ST["Studio<br/>127.0.0.1:17841/studio"]
  end
  subgraph Backend["FastAPI backend · 127.0.0.1:17841"]
    SEC["Güvenlik katmanı<br/>host, origin, token, hız sınırı, CSP"]
    TR["Çeviri<br/>önbellek, sözlük, doğrulama"]
    MOD["OS modülleri<br/>backend/modules/*"]
    GATE["Öncelik kapısı<br/>canlı 0 · etkileşimli 10 · arka plan 20"]
    SB["Sandbox<br/>seccomp + Landlock"]
    DB[("SQLite<br/>cache · library · engineering_os")]
  end
  OL["Ollama 127.0.0.1:11434<br/>qwen3:8b (GPU)"]
  CS --> SW --> SEC
  ST --> SEC
  SEC --> TR --> GATE
  SEC --> MOD --> GATE
  MOD --> SB
  TR --> DB
  MOD --> DB
  GATE -->|akışlı, önalımlı| OL
```

- **Eklenti:** Chrome MV3, derleme adımı yok. Altyazı kaynağı seçimi ve senkron mantığı saf JS (`extension/lib/`), Node ile birim testli.
- **Backend:** `backend/main.py` içindeki `create_app()`. Çekirdek `backend/core/` (LLM zamanlayıcı, sandbox, yalıtım, migration'lı DB, kayıt defteri), modüller `backend/modules/<ad>/`.
- **Studio:** `studio/` (saf JS, sıkı CSP, `textContent` ile çizim). Giriş yalnızca eklentiden tek kullanımlık kodla yapılır.
- **Ayrıntılar:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/ENGINEERING_OS_ARCHITECTURE.md](docs/ENGINEERING_OS_ARCHITECTURE.md).

## Depo yapısı
| Yol | İçerik |
|---|---|
| `backend/` | FastAPI uygulaması: çeviri, notlar, kütüphane, çekirdek (`core/`) ve OS modülleri (`modules/`) |
| `extension/` | Chrome MV3 eklentisi: içerik betikleri, adaptörler, popup, yerel video oynatıcı |
| `studio/` | Studio arayüzü (`app.js` + `modules/*.js`) |
| `sim_ws/` | İzole ROS 2 simülasyon çalışma alanı (ayrı domain, yalnızca localhost) |
| `tests/` | `backend/` pytest (sahte Ollama), `js/` node --test, `e2e/` puppeteer + mock Udemy oynatıcı |
| `benchmarks/` | Gerçek GPU ölçüm betikleri ve sonuçları (`benchmarks/results/`) |
| `templates/import/` | İçe aktarma şablonları (sentetik örnek veri) |
| `tools/` | Yardımcılar: Udemy DOM sondası, demo veri yükleyici, not değerlendirme |
| `docs/` | Mimari, güvenlik denetimleri, sürüm raporları, yol haritaları, kullanım kılavuzu |
| `deploy/` | İsteğe bağlı systemd kullanıcı servisi (kurulu değil) |
| `*.sh` | `install`, `start`, `stop`, `status`, `doctor`, `token`, `backup`, `test`, `benchmark`, `os_db` |

## Kurulum ve ilk çalıştırma

**Gereksinimler** (bu makinede doğrulandı):

| Bileşen | Sürüm |
|---|---|
| İşletim sistemi | Ubuntu 24.04 LTS |
| GPU | NVIDIA, 8 GB VRAM (RTX 4060 Laptop ile ölçüldü) |
| Ollama | 0.32.9 ve `qwen3:8b` modeli kurulu olmalı. Betikler model indirmez. |
| Python | 3.10+ (`python3-venv`) |
| Chrome | 116+ |
| Node.js | Yalnızca testler için |

Kurulum `sudo` kullanmaz ve sistem paketlerine dokunmaz; her şey proje klasöründe kalır.

```bash
git clone https://github.com/yusufkarakus1997/personal-engineering-os.git ~/udemy_local_translator
cd ~/udemy_local_translator
./install.sh            # .venv, bağımlılıklar, data/api_token (0600)
./start.sh              # backend → 127.0.0.1:17841 (token ekrana yazılmaz)
./status.sh             # backend, model, GPU, kuyruk durumu
```

**Eklentiyi yükleme:**
1. `chrome://extensions` → **Geliştirici modu** → **Paketlenmemiş öğe yükle** → `extension/` klasörü.
2. Eklenti kimliği `ihpcmmiloihbbhbkokieeilgidibnmfh` olmalı. Bu kimlik `manifest.json` içindeki anahtarla sabittir ve backend yalnızca bu kimliği kabul eder.
3. `./token.sh --copy` ile token'ı kopyalayın, eklenti popup'ında **Bağlantı anahtarı** alanına yapıştırın.
4. Udemy'de bir ders açın, CC menüsünden **English** seçin ve oynatın. Studio için popup'ta **Studio'yu aç**'a basın.

İsteğe bağlı kurulumlar: `./install.sh --e2e` (tarayıcı testleri), `./install.sh --asr` (Whisper, ~800 MB, yalnızca proje klasörüne).

Kullanımın tamamı, ayarlar, sorun giderme ve güvenlik ayrıntıları: **[docs/KULLANIM_KILAVUZU.md](docs/KULLANIM_KILAVUZU.md)**.

## Testler

```bash
./test.sh               # backend + JS + canlı qwen3 + tarayıcı E2E (mock oynatıcı)
./test.sh --quick       # yalnızca hızlı birim testleri
./test.sh --real-e2e    # E2E'yi gerçek modelle de çalıştırır
ULT_ROS_TESTS=1 .venv/bin/python -m pytest -p anyio -m ros   # gerçek colcon build + ROS 2
```

v2.0.1-rc1 tam paket sonucu (2026-12-01): **561 geçti, 0 başarısız.**

| Paket | Sonuç |
|---|---|
| Backend (sahte Ollama) | 340 geçti, 1 atlandı (ROS testi; ayrıca çalıştırıldı) |
| JS birim | 79 geçti |
| Canlı qwen3:8b | 20 geçti |
| ROS 2 | 1 geçti |
| E2E, sahte model | 61 geçti |
| E2E, gerçek model | 60 geçti, 1 atlandı (`ollama_down_and_recovery`; gerçek Ollama servisi durdurulmaz) |

> E2E testleri gerçek Chrome'u geçici bir profille, Udemy DOM'unu taklit eden **yerel bir mock oynatıcıda** çalıştırır. Bunlar gerçek Udemy testi değildir. Gerçek DOM kontrolü için `tools/udemy_caption_probe.js` kullanılır.

## Ölçülen performans
RTX 4060 Laptop, qwen3:8b Q4_K_M, `num_ctx` 4096. Makinede başka bir yük varken ölçüldü (load1 ≈ 17–24).

| Ölçüm | Sonuç |
|---|---|
| Canlı altyazı, 2 sn aralık, asistan ve mentor işleriyle birlikte | p50 1120 ms · p95 **1205 ms** · p99 1257 ms · yanlış ya da eski altyazı 0 |
| Altyazı sürerken biten asistan ve mentor işleri | 4 işin 3'ü (2.0.0-rc1'de 0) |
| Ders notu üretimi, video duraklatılmış (60 sn bütçe) | p50 40 sn · p95 47,5 sn · 9 koşuda 60 sn aşımı 0 (ek CPU yüküyle de aynı) |
| Ders notu üretimi, video oynarken | 55,2 sn ve 72,4 sn (2 koşu). Altyazı önce geldiği için 15–31 sn kuyruk beklemesi var. |
| Model üretim hızı | ~42–46 token/sn |

Ham sonuçlar `benchmarks/results/`, yöntem ve analiz [docs/releases/V2_0_1_RELEASE_REPORT.md](docs/releases/V2_0_1_RELEASE_REPORT.md) içinde.

## Bilinen sınırlar
- **Gerçek Udemy doğrulaması yapılmadı (`MANUAL_REQUIRED`):** "videonun altında göster" modu, `tabCapture` ve gerçek derslerde not doğruluğu kullanıcı tarafından kontrol edilmeli.
- **Yoğun altyazı:** altyazılar 1 sn arayla gelirse canlı p95 2,2 sn olur. Tek bir çeviri bu GPU'da ~1,1 sn sürdüğü için GPU tek başına doludur.
- **Ollama sabit gideri:** Ollama 0.32.9 her istekte, model yüklü olsa bile, ~0,3 sn harcıyor (ölçüldü).
- **Sandbox (`BLOCKED`):** ağ ad alanı, ayrı kullanıcı ve cgroup bellek sınırı sudo gerektirir. AppArmor kısıtı yüzünden bwrap kullanılamıyor.
- Tam liste ve güvenlik denetimi: [docs/SECURITY_AUDIT_V2.md](docs/SECURITY_AUDIT_V2.md), [docs/SANDBOX_ISOLATION.md](docs/SANDBOX_ISOLATION.md).

---

## Yol haritası: nasıl geliştirilmeli?

Ayrıntılı plan: **[docs/V3_ROADMAP.md](docs/V3_ROADMAP.md)**. Her sürüm GitHub'da bir **milestone** ve bir takip **issue**'su olarak açıldı: [Milestones](https://github.com/yusufkarakus1997/personal-engineering-os/milestones) · [Issues](https://github.com/yusufkarakus1997/personal-engineering-os/issues?q=label%3Aroadmap).

| Sürüm | Tema | Çıkış ölçütü |
|---|---|---|
| **V2.1** | Gerçek kullanım geri bildirimi | Bildirilen engelleyici hata kalmaması; `MANUAL_REQUIRED` listesinin kullanıcı tarafından işaretlenmesi |
| **V2.2** | Zamanlayıcı ikinci adım: notlar da akışlı ve sürdürülebilir, deadline-aware dilim | 2 sn aralıkta canlı p95 < 1,5 sn korunurken not ve asistan işleri ilerliyor |
| **V2.3** | Ollama istek maliyeti (~0,3 sn) **[ONAY]** | Kullanıcı kararı ve karşılaştırmalı ölçüm |
| **V2.4** | Model yönlendirme: canlı için küçük model **[ONAY]** | Canlı p95 ve çeviri kalitesi qwen3:8b ile karşılaştırmalı |
| **V2.5** | Studio kullanılabilirliği | E2E erişilebilirlik ve mobil senaryoları; kullanıcı denetimi |
| **V2.6** | Veri yaşam döngüsü: zamanlanmış yedek, dışa ve içe aktarma | Gerçek veri kopyasıyla geri yükleme provası |
| **V2.7** | Sandbox sertleştirme: ağ ad alanı, cgroup **[ONAY]** | Genişletilmiş yalıtım sondası tüm kontrollerden geçer |
| **V2.8** | Asistan araçları: deterministik araç çağrıları | Sayıların araçtan geldiği testle doğrulanır |
| **V2.9** | Kararlılık: 24 saatlik uzun koşu, performans bütçeleri | Uzun koşu raporu; bütçeler testte |
| **V3.0** | Kararlı sürüm | Tam test paketi ve gerçek kullanım onayı |

**[ONAY]** işaretli sürümler sistem değişikliği ya da model indirme gerektirir; sorulmadan yapılmaz.

### Önerilen geliştirme sırası
1. **Önce V2.1: gerçek kullanım.** Bir hafta günlük kullanım, sonraki önceliklerin hepsini belirler. Gerçek Udemy'de `tools/udemy_caption_probe.js` ile DOM kontrolü yapılmalı, şablonlarla gerçek veri içe aktarılmalı. Bulunan hatalar burada kapanır.
2. **Sonra V2.2: ölçülmüş darboğaz.** Asistan artık video sırasında cevap veriyor. Ders notu çağrıları ise kesildiğinde hâlâ baştan başlıyor; aynı akışlı ve kaldığı yerden süren yapıya taşınmalı.
3. **V2.3 ve V2.4'ü birlikte kararlaştırın.** İkisi de canlı gecikmenin kalan kısmını hedefliyor (Ollama sabit gideri ve modelin kendisi). Önce ölçüm raporu hazırlanır, sonra sizin onayınızla sürüm, ayar ya da model değişikliği yapılır.
4. **V2.5 ve V2.6 bağımsızdır.** V2.1'den gelen kullanılabilirlik ve veri bulgularına göre paralel ilerleyebilir. V2.6 (yedek ve dışa aktarma), gerçek veri biriktikçe önem kazanır.
5. **V2.7 isteğe bağlı.** Sandbox bugün de güvenli varsayılanla (doğrulanmazsa çalıştırmama) çalışıyor. Sudo kararı sizindir.
6. **V2.8 → V2.9 → V3.0:** önce yetenek, sonra kararlılık, en son kararlı sürüm.

## Geliştirme kuralları
Bu projede her değişiklik aşağıdaki kurallarla yapılır (`CLAUDE.md` içinde de yazılıdır):

1. **Önce yedek, sonra değişiklik:** her sürüm `./backup.sh <etiket>` ile başlar ve biter. Yayınlanmış bir migration değiştirilmez; yeni sürüm eklenir ve `tests/backend/eos/migration_checksums.json`'a yazılır.
2. **Test olmadan değişiklik yok:** `./test.sh` tam paketi. Başarısız bir test silinmez, gizlenmez ya da gevşetilmez; zaman aşımı yalnızca artırılarak "düzeltilmez".
3. **Ölçmeden iddia yok:** performans iddiaları `benchmarks/` betikleriyle gerçek modelde ölçülür ve sonuç `benchmarks/results/` altına yazılır.
4. **Model çağrıları tek kapıdan:** yeni bir model yolu `ctx.llm.json(..., title=...)` üzerinden geçer ve `RATE_RULES`'a `model_heavy` olarak eklenir. `num_ctx` her çağrıda aynı kalır. Prompt metni değişirse `PROMPT_VERSION` artırılır.
5. **Güvenlik kontrolleri gevşetilmez:** token, origin, CSP, `textContent` ile çizim, sandbox yalıtımı. Kaynak dosyalara görünmez karakter yazılmaz; `\uXXXX` kullanılır.
6. **Her sürüm bir raporla kapanır:** `docs/releases/V2_x_0_RELEASE_REPORT.md`. Raporda hedefler, ölçümler, başarısız ve atlanan testler ve `MANUAL_REQUIRED` maddeleri açıkça yazılır. Ayrıca `CHANGELOG.md`, `VERSION` ve `docs/PROJECT_STATE.md` güncellenir.
7. **Onay gerektirenler:** sudo ya da sistem değişikliği, yeni model indirme, Ollama servis ayarı, systemd servisini etkinleştirme.

Yeni bir oturuma başlarken okuma sırası: `docs/PROJECT_STATE.md` → `docs/V3_ROADMAP.md` → son sürüm raporu.

## Belgeler
| Belge | İçerik |
|---|---|
| [docs/KULLANIM_KILAVUZU.md](docs/KULLANIM_KILAVUZU.md) | Ayrıntılı kurulum, kullanım, ayarlar, sorun giderme, güvenlik ve gizlilik |
| [docs/PROJECT_STATE.md](docs/PROJECT_STATE.md) | Güncel durum, `MANUAL_REQUIRED` ve `BLOCKED` listeleri |
| [docs/V3_ROADMAP.md](docs/V3_ROADMAP.md) | V2.1 → V3.0 planı |
| [CHANGELOG.md](CHANGELOG.md) | Sürüm geçmişi |
| [docs/releases/](docs/releases/) | Her sürümün ölçümlü raporu (V0.1.0 → V2.0.1) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/ENGINEERING_OS_ARCHITECTURE.md](docs/ENGINEERING_OS_ARCHITECTURE.md) | Mimari |
| [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md), [docs/SECURITY_AUDIT_V2.md](docs/SECURITY_AUDIT_V2.md) | Güvenlik denetimleri |
| [docs/SANDBOX_ISOLATION.md](docs/SANDBOX_ISOLATION.md) | Kod çalıştırma yalıtımı ve sonda sonuçları |
| [docs/UDEMY_DOM_NOTES.md](docs/UDEMY_DOM_NOTES.md) | Udemy oynatıcı DOM notları ve doğrulanmamış varsayımlar |
| [templates/import/README.md](templates/import/README.md) | İçe aktarma şablonları |

## Lisans
[MIT](LICENSE) © 2026 Yusuf Karakuş

- **Bağımsızlık:** bu proje Udemy, Alibaba (Qwen) ya da Ollama ile bağlantılı değildir ve onlar tarafından desteklenmez. "Udemy" sahibinin ticari markasıdır.
- **Model:** depo model ağırlığı içermez. `qwen3:8b` ve Ollama kendi lisanslarına tabidir.
- **Kullanım koşulları:** araç yalnızca oynatıcının size gösterdiği altyazıyı okur ve erişim korumalarını aşmaz. Kullandığınız platformun koşullarına uymak sizin sorumluluğunuzdadır.
