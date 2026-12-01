# V2.0.1 sürüm raporu — Hardening (2.0.1-rc1)

**Tarih:** 2026-12-01.
**Sürüm:** `VERSION` 2.0.1-rc1. Manifest: `version` 2.0.1, `version_name` 2.0.1-rc1.
**Önceki sürüm:** 2.0.0-rc1 (commit 661837e).

**Sınıflandırma: RC.** Gerçek ortam doğrulamaları (Udemy, bir hafta gerçek kullanım) MANUAL_REQUIRED olarak kalıyor. Sahte (mock) testler VERIFIED sayılmadı. Aşağıdaki bütün sayılar bu makinede ölçüldü.

**Ölçüm ortamı:**
- **Makine:** Ubuntu 24.04, çekirdek 6.8.0-151, 16 çekirdek, 31 GiB RAM, 8 GB VRAM.
- **Model:** Ollama 0.32.9 ve qwen3:8b Q4_K_M, `num_ctx` 4096.
- **Başka yük:** makinede başka bir proje çalışıyordu. Ölçümler boyunca load1 ≈ 17–24 ve CPU ≈ %97 doluydu. Bu yük değiştirilmedi, yalnızca kaydedildi.

## 1. Özet
| Görev | Sonuç | Kanıt |
|---|---|---|
| **1. Baseline** | **Doğrulandı.**<br>• 2.0.0-rc1 yeniden çalıştırıldı: **546 geçti, 1 atlandı, 0 başarısız**.<br>• Not senaryosu 60 sn sınırının yalnızca **18 ms** altında kaldı (59 982 ms).<br>• Başlangıç yedeği alındı; kullanıcı verisine ve çalışan backend'e dokunulmadı. | §2 |
| **2. AI görev açlığı** | **Çözüldü** (2 sn altyazı aralığında hedefler karşılandı).<br>• Çağrılar akışlı ve kaldığı yerden sürüyor.<br>• Yaşlandırma ilerlemeye göre çalışıyor.<br>• İlerleme ve iptal eklendi.<br>• 1 sn aralıkta canlı p95 hedefi **karşılanmadı**; nedeni ölçüldü (§3.5). | §3 |
| **3. Güvenli kod çalıştırma** | **Uygulandı.**<br>• Çekirdek yalıtımı sudo'suz: seccomp + Landlock.<br>• Yalıtım doğrulanmadan kod çalışmaz.<br>• AI destekli kod açık onay ister.<br>• bwrap ve firejail değerlendirildi: kullanılamıyor (AppArmor) ya da kurulu değil. | §4, `docs/SANDBOX_ISOLATION.md` |
| **4. Kararsız test** | **Kök neden bulundu ve düzeltildi.**<br>• Testte autoNotes yan etkisi kaldırıldı ve iş yalıtımı eklendi.<br>• Zaman aşımı değiştirilmedi. | §5 |
| **5. Kullanılabilirlik** | **10 kontrol uygulandı.**<br>• Yeni E2E senaryosu 22 bölümü 390 px'te tarıyor.<br>• Senaryo 8 bölümde adsız denetim buldu; hepsi düzeltildi. | §6 |
| **6. Gerçek kullanım hazırlığı** | **Hazır.**<br>• 8 şablon, genel CSV içe aktarma.<br>• Demo verisi ayrı veritabanında. | §7 |
| **7. Final** | Tam paket, bu rapor, `docs/V3_ROADMAP.md` (yalnızca plan). | §8 |

## 2. Görev 1 — Baseline
- **Okundu:** `ENGINEERING_OS_V2_FINAL_REPORT.md`. Raporlanan değerler:
  - 545 geçen test
  - 1 zamanlama kaynaklı başarısızlık (`notes_generation_and_jump_to_time`, 61,4 sn)
  - 1 atlama
- **Başlangıç yedeği:** `backups/20261201_134456_v2.0.1-start.tar.gz` (0600). **Son yedek:** `backups/20261201_160312_v2.0.1-rc1.tar.gz`.
- **Kullanıcı verisi:**
  - `data/` dosyaları bu oturumda değişmedi (son değişiklik zamanları oturum öncesinden).
  - Kullanıcının çalışan backend'i (pid 825228) hiç durdurulmadı.
  - Bütün geliştirme ve ölçümler geçici veri dizinleriyle yapıldı.
- **2.0.0-rc1'in yeniden çalıştırılması:** ayrı git worktree'de (`.worktrees/baseline`, commit 661837e) yapıldı.

| Paket | Sonuç |
|---|---|
| Backend (`-m "not live"`) | 329 geçti, 1 atlandı (ROS testi; ayrıca çalıştırıldı) |
| JS (`node --test`) | 79/79 |
| Canlı qwen3 (`-m live`) | 20/20 |
| ROS 2 (`ULT_ROS_TESTS=1`) | 1/1 |
| E2E sahte model | 59/59 |
| E2E gerçek model | 58/58 + 1 atlama |
| **Toplam** | **546 geçti, 1 atlandı, 0 başarısız** |

- **Not senaryosu bu sefer geçti:** 59 982 ms (sınır 60 000 ms).
- **İlk koşudaki başarısızlık doğrulandı:** aynı senaryo sınıra 18 ms yaklaştı. Kararsızlık gerçek (§5).

## 3. Görev 2 — Canlı altyazı sırasında AI görev açlığı
### 3.1 Kök neden (ölçüldü)
- **Seri sunum:** Ollama aynı anda tek istek işliyor (`NUM_PARALLEL` = 1; 2 eşzamanlı üretim 4,8 sn ve 9,2 sn'de bitti).
- **Atılan iş:** V2.0.0-RC1'de canlı altyazı bir OS çağrısını kestiğinde üretilen metin atılıyor ve çağrı baştan başlıyordu. Altyazılar 1–3 sn arayla geldiği için çağrı hiç bitmiyordu.
- **RC1 ölçümü (aynı makine yükü):**
  - 2 sn aralıkta altyazı sürerken **0** OS çağrısı bitti.
  - Asistan 62,6 sn sonra **503** döndü.

### 3.2 Değerlendirilen yaklaşımlar
| Yaklaşım | Karar | Gerekçe ve ölçüm |
|---|---|---|
| **Job checkpointing** | **Uygulandı** | Önalımda üretilen metin korunur ve kaybolmaz. |
| **Cooperative cancellation** | **Uygulandı** | Akış kapatılınca Ollama durur. Kullanıcı iptali `POST /api/os/llm/jobs/{id}/cancel` ile yapılır (409 `cancelled`). |
| **Context reuse** | **Uygulandı** (Ollama'nın önbelleği) | Sürdürülen dilimde ~600 token prompt'un değerlendirmesi ölçümde **23–30 ms**. Ollama 0.32.9'un önbelleği araya giren isteklerden sonra da korunuyor: 3532 token 1,73 sn → 0,03 sn. |
| **Kısa üretim bölütleri** | **Uygulandı** | Önalınabilir dilimler. Korumalı dilim en fazla 24 token (≈ 1 sn). |
| **Priority aging** | **Uygulandı** (ilerlemeye göre) | İlk sürüm her önalımı sayıyordu; 2 sn aralıkta canlı p95 2117 ms oldu. İlerleme yapan dilim artık sayılmıyor, korumalı dilim yalnızca gerçekten aç kalan işe veriliyor: p95 **1205 ms** (§3.4). |
| **Deadline-aware scheduling** | **Kısmen** | Canlı altyazının mutlak önceliği korundu; OS işi altyazılar arasındaki boşluklarda ilerliyor. Altyazı aralığı tahminine göre dilim boyutu V2.2'ye bırakıldı (`docs/V3_ROADMAP.md`). |
| **Weighted fair scheduling** | **Uygulanmadı** | Tek GPU yuvasında canlıya ağırlıklı pay vermek altyazıyı geciktirir. Canlı her zaman önce gelir; OS işleri kendi aralarında öncelik + sıra. |
| **Translation prefetch** | **Mevcut** (V0.2) | Transkript önceden biliniyorsa sıradaki altyazılar prefetch önceliğinde çevrilir ve canlı çağrı önbellekten karşılanır. Benchmark'lar en kötü durumu ölçer: prefetch yok, her altyazı model çağrısı. |
| **Model routing** | **Yapılmadı** | Kurulu diğer modeller (qwen2.5-coder:7b, llama3 8B) aynı boyutta ve 8 GB VRAM'de qwen3:8b ile birlikte sığmıyor. Küçük bir model indirmek onay gerektirir (V2.4 önerisi). |

### 3.3 Tasarım (`backend/core/llm.py`, `OllamaClient.stream_chat`)
1. **Akışlı çağrı:** her OS çağrısı akışlıdır ve önalınabilir bir bilet tutar. Canlı altyazı gelince akış kapanır; üretilen metin saklanır.
2. **Sürdürme:** çağrı hemen sıraya döner ve assistant prefill ile kaldığı yerden sürer.
   - İlk dilim JSON şeması grammar'ını kullanır.
   - Sürdürülen dilimler grammar'sız devam eder (grammar yarım nesneden başlayamaz).
   - Üst düzey JSON nesnesi kapanınca üretim durur.
3. **Yaşlandırma (ilerlemeye göre):**
   - Korumalı (kesilemez, ≤ `llm_protected_tokens` = 24 token) dilim yalnızca şu durumlarda verilir:
     - art arda `llm_aging_preemptions` (3) dilim hiç token üretemeden kesildiyse
     - ya da `llm_aging_s` (8) sn token gelmediyse
   - Bir kez koruma gerekmişse, bir sonraki aç kalan dilim hemen korunur.
4. **Görünürlük:** `GET /api/os/llm/jobs` şunları gösterir:
   - durum
   - token sayısı
   - önalım, dilim ve korumalı dilim sayısı
   - bekleme ve üretim süresi
   - ilk token süresi
5. **Studio:** 0,8 sn'den uzun süren model işlerinde ilerleme paneli ve İptal düğmesi gösterilir.
6. **Üst sınır:** 300 sn sonra 503 `model_busy` (`llm_max_total_s`).

### 3.4 Gerçek model ölçümü (`benchmarks/llm_starvation_benchmark.py`)
**Senaryo:**
- **Altyazılar:** canlı altyazılar 75 sn boyunca sabit aralıkla geliyor. Her cümlede benzersiz bir adım numarası var; yanlış ya da eski altyazı kontrolü bu numarayla yapılıyor.
- **OS istekleri:** aynı anda arka arkaya asistan, mentor ve matematik açıklaması istekleri.
- **Koşullar:**
  - aynı makine yükü
  - ilk 12 altyazı tek başına ölçüldü (baseline): canlı p50 1022–1054 ms
  - tek başına OS istekleri 4,8–7,7 sn

**2 sn altyazı aralığı (tipik ders):**

| Ölçüt | V2.0.0-RC1 | v2.0.1 ilk sürüm (her önalım sayılıyor) | **v2.0.1 (ilerlemeye göre)** |
|---|---|---|---|
| Canlı p50 / p95 / p99 (ms) | 1109 / 1171 / 1255 | 1271 / 2117 / 14 582 | **1120 / 1205 / 1257** |
| Yanlış ya da eski altyazı | 0 / 38 | 0 / 31 | **0 / 38** |
| Altyazı sürerken biten OS isteği | **0** (asistan 503, 62,6 sn) | 3 / 4 | **3 / 4** (4.'sü altyazılar bittikten hemen sonra) |
| OS uçtan uca (sn) | — | 8,9 – 27,4 | **9,3 – 32,3** (asistan 9,3–12,8; mentor 21,8; açıklama 32,3) |
| Korumalı dilim | — | 22 | **0** (iş, altyazı boşluklarında ilerledi) |

**1 sn altyazı aralığı (yoğun):**

| Ölçüt | V2.0.0-RC1 | **v2.0.1** |
|---|---|---|
| Canlı p50 / p95 / p99 (ms) | 1044 / 1115 / 1134 | **1137 / 2220 / 2241** |
| Yanlış ya da eski altyazı | 0 / 72 | **0 / 49** |
| Altyazı sürerken biten OS isteği | **0** (asistan 78,6 sn'de, altyazılar bittikten sonra) | **2 / 3** (17,6 ve 18,1 sn; açıklama 41,1 sn) |

**Kaynaklar:**
- GPU belleği en fazla 6211 MiB, sıcaklık en fazla 70 °C.
- load1 17,5–18,5.

**Sonuç dosyaları:** `benchmarks/results/`
- `llm_starvation_v200rc1_20261201_142745.json` (RC1)
- `llm_starvation_v201_20261201_141335.json` ve `llm_starvation_v201diag_20261201_141746.json` (ilk sürüm)
- `llm_starvation_v201progress_20261201_142404.json` (son sürüm)

### 3.5 Hedefler
| Hedef | Sonuç |
|---|---|
| **Canlı altyazı p95 < 1,5 sn** | **2 sn aralıkta karşılandı:** 1205 ms.<br>**1 sn aralıkta karşılanmadı:** 2220 ms. Neden (ölçüldü):<br>• Bir canlı çeviri bu makinede tek başına ~1,1 sn sürüyor (zaman çizelgesi: Ollama istek gideri 0,30–0,37 sn + prefill 0,03 sn + ~30 token üretim 0,66 sn).<br>• 1 sn arayla gelen altyazı GPU'yu tek başına doyuruyor.<br>• İşin aç kalmaması için verilen korumalı dilim (≈ 1 sn) altyazıya eklenebiliyor.<br>• Bu, açlık ile canlı gecikme arasında bilinçli bir seçim. RC1'de canlı p95 1115 ms idi, ama OS işi hiç bitmiyordu. |
| **Asistan görevleri sonsuza kadar ertelenmemeli** | **Karşılandı.**<br>• Her iki aralıkta da bütün istekler 200 ile bitti (RC1'de 503 vardı).<br>• Üst sınır 300 sn; sonra 503 ve kullanıcıya açık mesaj. |
| **Görev ilerlemesi gösterilmeli** | **Karşılandı.**<br>• `/api/os/llm/jobs` ve Studio ilerleme paneli (token, önalım, bekleme).<br>• İptal düğmesi var. |
| **Video oynarken makul sürede asistan yanıtı** | **Karşılandı (2 sn aralıkta).** Asistan 9,3–12,8 sn, mentor 21,8 sn, uzun açıklama 32,3 sn (tek başına 4,8–7,7 sn). |
| **Eski ya da yanlış altyazı gösterilmemeli** | **Karşılandı.** Tüm koşullarda 0 yanlış altyazı. E2E'de V1 senkron ve bayatlık senaryoları geçti (§8). |

### 3.6 Ölçümle bulunan, kodumuz dışındaki etkenler
- **Ollama istek başı sabit gideri:** Ollama 0.32.9 model yüklü ve ayarlar aynıyken bile her istekte `load_duration` ≈ 0,30 sn harcıyor.
  - **Phase 0 (30 Kasım):** p50 0,21 sn.
  - **Doğrudan ölçüm:** 3 token'lık istekte toplam 0,37 sn'nin 0,31 sn'si.
  - **Ollama günlüğü:** çalıştırıcı isteği 0,07 sn'de bitiriyor; ~0,25 sn Go katmanında, isteği çalıştırıcıya iletmeden önce geçiyor.
  - **Etki:** her canlı altyazı bu kadar gecikir.
  - **Bizim tarafta çözümü yok.** Ollama sürümü ya da servis ayarı değişikliği **kullanıcı kararı** (sudo ve sistem değişikliği).
- **Ara sıra takılmalar:**
  - İki not çağrısında `load_duration` 1,7 ve 3,3 sn ölçüldü.
  - İlk benchmark'ta bir canlı altyazı bir kez ~15 sn takıldı. İz eklenmiş tekrarlarda yinelenmedi.
  - GPU'yu yalnızca Ollama kullanıyordu; llama-server swap kullanmıyordu.
  - Nedeni Ollama içinde. Teşhis için `OLLAMA_DEBUG` (servis ayarı) gerekir: kullanıcı kararı.

## 4. Görev 3 — Güvenli kod çalıştırma
**Ayrıntı:** `docs/SANDBOX_ISOLATION.md`.

**İncelenen seçenekler** (sudo kullanılmadı, kurulum yapılmadı):
- **Ayrıcalıksız user namespace:** AppArmor ile kısıtlı (`kernel.apparmor_restrict_unprivileged_userns=1`).
- **bwrap 0.9.0:** `--unshare-net` loopback kuramıyor ("RTM_NEWADDR: Operation not permitted").
- **firejail:** kurulu değil.

**Uygulanan** (`backend/core/isolation.py`; hesap işçisine ve kullanıcı kodu işçisine):
- **seccomp-bpf:**
  - bütün soket çağrıları EPERM
  - exec ve fork yok; clone yalnızca iş parçacığı
  - ptrace, mount, unshare, bpf, io_uring ve benzerleri yok
- **Landlock ABI 4:**
  - Python, `/usr`, `/lib` ve `backend/` yalnızca okunur
  - yalnızca geçici dizine yazılır
  - TCP bind ve connect yasak

**Doğrulama:**
- `isolation_probe.py`, audit hook olmadan yasak işlemleri dener:
  - soket: EPERM
  - `~/.bashrc` ve `/etc/passwd` okuma: EACCES
  - ev dizinine ve projeye yazma: EACCES
  - exec, fork, subprocess: EPERM
  - geçici dizin, stdlib, iş parçacığı ve numpy: çalışıyor
- `tests/backend/eos/test_isolation.py`: 4 test.

**Politika:**
- Sonda doğrulamazsa kod **çalışmaz** (503 `isolation_unavailable`).
- "AI destekli" kod `confirm_untrusted` olmadan 422 döner; Studio onay penceresi gösterir.
- LLM'nin ürettiği kod hiçbir zaman otomatik çalışmaz.

**Kontrol tablosu:**

| Kontrol | Durum |
|---|---|
| Dosya sistemi sınırları | Landlock (çekirdek): sonda ile doğrulandı |
| Ağ sınırları | seccomp (soket yok) + Landlock TCP: sonda ile doğrulandı |
| CPU | `RLIMIT_CPU` + duvar saati zaman aşımı + süreç grubu SIGKILL: test (sonsuz döngü durduruldu) |
| RAM | `RLIMIT_AS` 1 GiB (kullanıcı kodu), 2 GiB (hesap): test (2 GiB isteği reddedildi) |
| Zaman aşımı | Test edildi |
| Süreç yalıtımı | Ayrı süreç ve oturum, `python -I`, en küçük ortam; exec ve fork yok |
| ROS domain yalıtımı | Ayrı `ROS_DOMAIN_ID`, keşif yalnızca localhost: ROS testi 1/1 |

**BLOCKED (sudo, kullanıcı kararı):** ağ ad alanı ve ayrı kullanıcı (bwrap için AppArmor profili ya da firejail); cgroup bellek sınırı.

## 5. Görev 4 — Kararsız test analizi (`notes_generation_and_jump_to_time`)
### 5.1 Kontrollü tekrar (`benchmarks/notes_latency_benchmark.py`)
**Kurulum:**
- E2E dersinin aynısı (mock ders 1001'in 23 satırı) ve aynı not hattı.
- Video duraklatılmış (E2E'deki gibi).
- Gerçek qwen3, 11 koşu.

| Koşul | n | p50 (sn) | p95 (sn) | p99 (sn) | Zaman aşımı oranı (> 60 sn) | Kuyruk bekleme p50 (sn) | Model süresi p50 (sn) | Üretim hızı | Önalım | load1 |
|---|---|---|---|---|---|---|---|---|---|---|
| Duraklatılmış | 5 | 40,2 | 47,5 | 47,5 | 0 / 5 | 0,2 | 39,8 | 42,0 tok/sn | 0 | 17,7 (16,9–19,8) |
| + 8 yapay CPU yükü | 4 | 40,3 | 40,5 | 40,5 | 0 / 4 | 0,3 | 39,9 | 42,2 tok/sn | 0 | 23,1 (18–24) |
| Video oynuyor (30 sn altyazı), sonra durdurma | 2 | 55,2 / 72,4 | — | — | — | 15,4 / 30,7 | 39,6 | 42,3 tok/sn | 1 | 20–23 |

**Bulgular:**
- **İşin bileşimi:** 7 model çağrısı, ~1531 token. Bunun 36,3 sn'si üretim; çağrı başına 0,32 sn Ollama gideri; prompt değerlendirme toplam 0,3 sn.
- **CPU yükü etkisi:** yapay CPU yükü süreyi **değiştirmedi** (GPU'ya bağlı iş).
- **47,5 sn'lik aykırı koşu:** iki çağrıda Ollama'nın `load_duration` takılması (1,7 sn ve 3,3 sn), bir çağrıda 16,5 tok/sn.
- **Kaynaklar:**
  - VRAM en fazla 6240 MiB (boş en az 1559 MiB)
  - GPU en fazla 73 °C
  - makine CPU'su ortalama %97 dolu (dış yük)
  - backend RSS 54 MiB
- **Video oynarken:** kuyruk beklemesi tasarım gereği (canlı önce gelir).
  - Not işi, video durunca 2 sn içinde başladı.
  - İkinci "oynuyor" koşusunda altyazılar önbellekten geldi ve bekleme 15,4 sn ölçüldü (benchmark yan etkisi; E2E'yi etkilemiyor).
- **Tek başına backend:** 60 sn sınırını **hiç aşmadı**. Kararsızlık başka yerden geliyordu.

### 5.2 E2E içinde iz (`benchmarks/results/e2e_notes_traces_20261201.json`)
Senaryoya tanı izi eklendi; her saniye şunlar kaydedildi:
- iş durumu ve canlı boşluk süresi
- gate dolulukları
- çeviri çağrı sayacı
- not aşaması ve çağrı sayısı

| Koşu | Ders segmenti | İşin yaşı (sn) | İşin önalım sayısı | Testin ölçtüğü (sn) |
|---|---|---|---|---|
| Yalnızca 2 senaryo | 5 | 21 | 0 | 21,1 / 22,5 |
| Tam paket bağlamı (ilk 38 senaryo), **düzeltme öncesi** | 20 | **346,1** | **5** | 43,5 |
| Aynı bağlam, **düzeltme sonrası** | 21 | 43,3 | 0 | 43,6 |

**Kök neden:**
1. Eklentide `autoNotes` varsayılan açık. Ders 1001'den çıkan her senaryo (30'dan fazla senaryo bu dersi oynatıyor) ≥ 8 segment olunca arka planda **otomatik not işi** başlatıyordu.
2. Bu iş sonraki senaryoların canlı altyazılarıyla dakikalarca önalınıyordu: ölçümde 346 sn yaşında ve 5 önalım.
3. "Notları üret" düğmesi doğru şekilde (çift iş önleme) bu yarım işe **katılıyordu**.
4. Testin ölçtüğü süre o yarım işin **kalan** kısmıydı. Bu da paketin geçmişine bağlıydı:
   - kaç çağrı bitmişti
   - transkript kaç segmentle başlamıştı
   - o sırada prefetch ne kadar sürüyordu
5. Ölçülen aralık: 21–61,4 sn.

**Düzeltme (zaman aşımı 60 sn olarak kaldı):**
- **Varsayılan kapalı:** `resetSettings()` E2E'de `autoNotes`'u kapatıyor; bir senaryo açıkça açabilir. Otomatik not işlevi bir E2E senaryosunda doğrulanmıyordu, yalnızca yan etki yaratıyordu.
- **Senaryo kontrolleri:** senaryo artık şunları doğruluyor:
  - üretimden önce başka etkin not işi yok
  - ölçülen iş düğmenin başlattığı **taze** iş (`origin=user`, yeni kimlik)
- **Yeni senaryo `auto_notes_on_lesson_leave`** (paketin sonunda):
  - eklentinin otomatik not tetiklemesini kapsıyor
  - ders 2002'yi 2x hızda oynatıp çıkınca `origin=auto` iş oluştuğunu doğruluyor
  - işi iptal ediyor
- **Sonuç:** düzeltme sonrası iş 43,3 sn ve 0 önalım. Kontrollü tekrarda (§5.1) p95 47,5 sn, 11 koşuda 0 aşım.

**Kalan risk:** Ollama'nın ara sıra takılmaları (§3.6) tek bir çağrıyı birkaç saniye uzatabilir. Ölçülen en kötü koşu 47,5 sn; sınıra 12,5 sn pay var.

## 6. Görev 5 — Kullanılabilirlik (22 Studio bölümü)
| Kontrol | Yapılan | Kanıt |
|---|---|---|
| **Tutarlı navigasyon** | 22 ana ve 12 alt bağlantı; etkin bağlantıda `aria-current`; varsayılan sayfa "Bugün" | E2E `studio_dashboard_pages`, `studio_usability` |
| **Arama** | Üst çubukta genel arama: Enter → Bilgi sayfası, sorgu dolu ve sonuçlar gelmiş | E2E `studio_usability` (sonuç başlığı bekleniyor) |
| **Hata mesajları** | HTTP durumlarına anlaşılır Türkçe metin (401, 403, 404, 409, 413, 422, 429, 503); alan hataları alanın yanında | `studio/app.js` FRIENDLY; E2E |
| **Boş veri durumları** | Her listede açıklayıcı boş durum metni (`emptyText`); yükleniyor ve hata durumları ayrı | 22 bölümün hepsi açılıyor, hata durumu yok (E2E) |
| **Mobil görünüm** | 390 px'te 22 bölümde yatay taşma yok; tablolar kendi kutusunda kayar | E2E `studio_usability` (taşan öğe raporlanıyor) |
| **Form doğrulama** | Şemadan zorunlu alan (`aria-required`); 422 ayrıntıları alan düzeyinde (`.field-err`, `role=alert`, `aria-invalid`) | E2E: boş program formunda alan hatası |
| **Veri kaybı önleme** | Değişmiş formdan ayrılırken onay; sayfa kapatılırken `beforeunload`; Vazgeç onayı | E2E: kaydedilmemiş formda gezinme durdu, hash korundu |
| **İşlem ilerlemesi** | 0,8 sn'den uzun isteklerde ilerleme paneli; model işinde token, önalım ve bekleme | `#llmprog`, `/api/os/llm/jobs` |
| **Kullanıcı iptali** | Model işinde İptal düğmesi (409 `cancelled`); sayfa değişince bekleyen istekler iptal | `test_priority.py::test_progress_and_user_cancel`; E2E `studio_os_work` |
| **Erişilebilirlik** | "İçeriğe geç" bağlantısı, `main` için `aria-live`, görünür odak; placeholder'dan otomatik ad; **8 bölümde bulunan ~50 adsız denetime** açık ad (select, dosya girişi, sayısal alanlar) | E2E `studio_usability`: 22 bölümde adsız denetim ve adsız düğme 0 |

**Not:** E2E ilk çalıştırmada bir kez "career: yatay taşma" bildirdi; 6 tekrarda yinelenmedi. Senaryo artık taşan öğeyi raporluyor. Tam paket sonucu §8'de.

## 7. Görev 6 — Gerçek kullanım hazırlığı
**Şablonlar** (`templates/import/`; tüm satırlar "ÖRNEK", sentetik):

| Şablon | İçe aktarma yolu |
|---|---|
| `universite_dersler.csv` (8 ders, ön koşullar `;` ile) | Studio: Üniversite → Program ve dersler → CSV içe aktar / `POST /api/os/university/import-csv` |
| `transkript_ornek.txt` | Üniversite → Transkript (önizleme + satır seçimi + onay) |
| `donanim_envanteri.csv` | Donanım → Envanter → CSV içe aktar |
| `proje_gereksinimleri.csv`, `risk_kaydi.csv`, `bom.csv` | Projeler → ilgili sekme → CSV içe aktar (proje kimliği otomatik) |
| `yetkinlikler.csv` | Kariyer → öz değerlendirme |
| `arastirma_makaleleri.csv` | Araştırma → CSV içe aktar |

**Genel CSV içe aktarma:**
- Sütun türleri modülün JSON şemasından alınır: sayı (virgüllü ondalık), mantıksal (evet, x, 1), liste (`;`).
- Bilinmeyen sütun 422 döner ve izinli sütunları listeler.
- Önce bütün satırlar doğrulanır; satır numaralı hata listesi döner.
- Ardından yedek alınır ve tek işlemde yazılır; kaynak etiketi `imported` olur.

**Demo ayrımı:**
- `tools/load_demo_data.py` yalnızca adında "demo" geçen, **var olmayan** bir dosyaya yazar. Gerçek veritabanını reddeder (test).
- Studio başlığında "DEMO VERİTABANI" rozeti.

**Testler:** `tests/backend/eos/test_templates.py` (4 test).
- Her şablon yükleniyor (8 ders, 5 transkript satırı, 6 donanım, 4 gereksinim, 3 risk, 4 BOM, 3 yetkinlik, 2 makale).
- Ya hepsi ya hiçbiri kuralı.
- Kimlik doğrulama, hız kategorisi ve gövde sınırı.

## 8. Görev 7 — Tam test paketi (v2.0.1-rc1)
**Tam çalıştırma:** 2026-12-01 15:12–15:37; sonuçlar `tests/e2e/results/`.

| Paket | Sonuç | Baseline (2.0.0-rc1) |
|---|---|---|
| Backend (`-m "not live"`) | **340 geçti, 1 atlandı** | 329 + 1 atlandı |
| JS | **79/79** | 79 |
| Canlı qwen3 (`-m live`) | **20/20** | 20 |
| ROS 2 (`ULT_ROS_TESTS=1`) | **1/1** | 1 |
| E2E sahte model | **61/61** | 59/59 |
| E2E gerçek model (qwen3) | **60/60 + 1 atlandı** | 58/58 + 1 |
| **Toplam** | **561 geçti, 0 başarısız** | 546 |

**Atlananlar (açıkça):**
1. `tests/backend/eos/test_robotics_api.py:115`: ROS 2 çalışma alanını derleyip çalıştırır; yalnızca `ULT_ROS_TESTS=1` ile çalışır. Aynı pakette ayrıca çalıştırıldı ve **geçti** (tablodaki ROS satırı).
2. E2E gerçek modda `ollama_down_and_recovery`: sahte Ollama'yı kapatıp açar. Gerçek Ollama servisine dokunulmaması için bilinçli olarak atlanır. Sahte modda **geçti**.

**E2E ayrıntıları:**
- **`notes_generation_and_jump_to_time` (gerçek):** 39,1 sn. İş taze ve kendi işi: 20 segment, 6 çağrı, 0 önalım. Sınır 60 sn, değiştirilmedi.
- **`studio_usability`:** 22 bölümde sorun 0. İzin verilen 2 kayıt, senaryonun bilerek ürettiği doğrulama 422'si.
- **`auto_notes_on_lesson_leave`:** ders 2002 (18 segment) bırakılınca `origin=auto` iş oluştu ve iptal edildi.

**Tam çalıştırmadan sonra bulunan ve düzeltilen 2 test yarışı** (ürün kodu değişmedi):
- **`test_progress_and_user_cancel`:** backend'in yeniden çalıştırılmasında 1 kez başarısız oldu. Test, akışın ilk token'ını sabit 0,4 sn beklemeden sonra arıyordu; tam paket CPU yükünde bu süre yetmedi.
  - **Düzeltme:** aynı koşul (iş görünür, token ≥ 1) 5 sn'ye kadar yoklanıyor.
- **`test_no_starvation_while_captions_keep_coming`:** tekrarda 1 kez 1,21 sn > 1,2 sn.
  - **Neden:** sahte Ollama, sürdürülen istekte sabit gecikmeyi yalnızca kalan parçalara bölüyordu. Kalan kısım kısaysa parça başına 0,3 sn'ye çıkıyordu (gerçek model sabit hızla üretir).
  - **Düzeltme:** sahte model artık tüm cevap üzerinden sabit hızla akıyor. Testteki 1,2 sn sınırı ve "~0,04 sn/parça" varsayımı değişmedi.
  - Düzeltmeden sonra `test_priority.py` 6/6 tekrarda geçti.

**Son kodla backend tekrarı (iki düzeltmeden sonra, art arda 2 kez):** her ikisinde **340 geçti, 1 atlandı** (aynı ROS testi), 0 başarısız.

Bu düzeltmeler yalnızca `tests/` dosyalarını değiştirdi:
- E2E ve JS sonuçlarını etkilemez.
- Canlı testler gerçek model kullanır; sahte akış onları da etkilemez.

## 9. Değişen ve eklenen dosyalar (özet)
- **Çekirdek:**
  - `backend/core/llm.py` (yeniden yazıldı)
  - `backend/ollama_client.py` (`stream_chat`)
  - `backend/core/bootstrap.py` (iş listesi, iptal, yalıtım durumu ve CSV içe aktarma yolları; 409 ve 503 işleyicileri)
  - `backend/config.py`
- **Yalıtım:**
  - yeni: `backend/core/isolation.py`, `backend/core/isolation_probe.py`
  - değişen: `sandbox.py`, `sandbox_worker.py`, `sandbox_usercode.py`, `modules/robotics/router.py`
- **Studio:**
  - `studio/app.js`, `app.css`, `index.html`
  - 10 modül sayfasında erişilebilir adlar
  - robotik onay penceresi
- **Şablonlar ve araç:** `templates/import/` (9 dosya), `tools/load_demo_data.py`.
- **Testler:**
  - yeni: `test_isolation.py`, `test_templates.py`
  - yeniden yazıldı: `test_priority.py` (4 test)
  - güncellendi: `test_robotics_api.py`, `conftest.py` (sahte Ollama akış desteği)
  - E2E: `studio_usability`, `auto_notes_on_lesson_leave`, not senaryosu yalıtımı ve izi, `resetSettings` autoNotes kapalı
- **Benchmark'lar:** `llm_starvation_benchmark.py`, `notes_latency_benchmark.py`; sonuçlar `benchmarks/results/`.
- **Belgeler:**
  - yeni: bu rapor, `docs/SANDBOX_ISOLATION.md`, `docs/V3_ROADMAP.md`
  - güncellendi: `CHANGELOG.md`, `README.md`, `CLAUDE.md`, `docs/PROJECT_STATE.md`, `docs/SECURITY_AUDIT_V2.md`

## 10. Kalan riskler, MANUAL_REQUIRED, BLOCKED
- **MANUAL_REQUIRED:**
  - 1 hafta gerçek kullanım
  - Udemy'de canlı altyazı ile asistanı birlikte deneme (bu raporun sayıları mock ve sentetik cümlelerle)
  - kendi verinizi şablonlarla demo veritabanında deneyip sonra gerçek veritabanına aktarma
  - V1.0'dan kalanlar (`MORNING_REPORT.md` §17–18)
- **BLOCKED (sudo, kullanıcı kararı):**
  - sandbox için ağ ad alanı ve cgroup
  - Ollama sürümü ya da ayarı (istek başı ~0,3 sn gider ve takılmaların teşhisi)
- **Bilinen sınır:** 1 sn arayla sürekli altyazıda (prefetch yokken) canlı p95 ~2,2 sn. Prefetch açık ve transkript biliniyorsa canlı çağrılar önbellekten karşılanır.

## 11. Geçiş
Kullanıcının çalışan backend'i eski kodla çalışıyor ve dokunulmadı. Yeni sürüme geçmek için:
1. `./stop.sh && ./start.sh`
2. Eklentiyi `chrome://extensions` sayfasında yenileyin.
3. Studio'yu açın: Güvenlik sayfasında yalıtım durumu "doğrulandı" görünmeli.
