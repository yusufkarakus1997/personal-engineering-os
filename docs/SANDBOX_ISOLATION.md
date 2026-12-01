# Sandbox yalıtımı (v2.0.1)

Bu belge, kod ve hesap çalıştıran süreçlerin nasıl yalıtıldığını ve bunun nasıl doğrulandığını anlatır. Ölçümler bu makinede yapıldı: Ubuntu 24.04, çekirdek 6.8.0-151, x86_64.

## İncelenen seçenekler (sudo kullanılmadı, sistem kurulumu yapılmadı)
| Seçenek | Sonuç | Neden |
|---|---|---|
| Ayrıcalıksız ağ ad alanı (`unshare -rn`) | **Kullanılamaz** | `kernel.apparmor_restrict_unprivileged_userns=1` → "write failed /proc/self/uid_map: Operation not permitted" |
| bubblewrap 0.9.0 (`/usr/bin/bwrap`, setuid değil) | **Kullanılamaz** | `bwrap --unshare-net …` → "loopback: Failed RTM_NEWADDR: Operation not permitted" (AppArmor, ad alanında CAP_NET_ADMIN vermiyor) |
| firejail | **Kurulu değil** | Kurulum sudo ister; kullanıcı kararı |
| **seccomp-bpf** (`PR_SET_NO_NEW_PRIVS` + `SECCOMP_SET_MODE_FILTER`, TSYNC) | **Kullanılıyor** | Ayrıcalık gerektirmez |
| **Landlock** (çekirdekte ABI 4) | **Kullanılıyor** | Ayrıcalık gerektirmez; dosya sistemi ve TCP kısıtı |

## Uygulanan kontroller
| Kontrol | Kullanıcı kodu (robotik alıştırmaları) | Hesap işçisi (matematik, kontrol, simülasyon) |
|---|---|---|
| Ağ | seccomp: tüm soket çağrıları EPERM (socket, socketpair, connect, bind, listen, accept, sendto, sendmsg); Landlock ABI 4: TCP bind/connect yasak | Aynı |
| Dosya sistemi | Landlock:<br>• yalnızca okunabilir: `/usr`, `/lib*`, Python ve `.venv`, `backend/`<br>• yazılabilir: yalnızca geçici dizin ve `/dev/null`<br>• ev dizini, `/etc/passwd` ve proje kökü okunamaz/yazılamaz | Aynı (sayısal kütüphaneler kısıtlamadan önce yüklenir) |
| Süreç | seccomp: execve/execveat, fork/vfork engelli; clone yalnızca iş parçacığı (CLONE_THREAD); ptrace, mount, unshare/setns, bpf, io_uring, keyctl, modül/kexec engelli | Aynı |
| CPU | `RLIMIT_CPU` (zaman aşımı + 2 sn), `nice 10`, duvar saati zaman aşımı ile süreç grubu SIGKILL | `nice 10`, görev başına zaman aşımı (vars. 20 sn, en fazla 120 sn), aşımda süreç grubu öldürülür ve işçi yeniden başlar |
| RAM | `RLIMIT_AS` 1 GiB | `RLIMIT_AS` 2 GiB (ayar: `ULT_COMPUTE_MEM_MIB`) |
| Dosya ve fd | `RLIMIT_FSIZE` 8 MiB, 64 fd | 64 MiB, 256 fd |
| Ek katman | Python audit hook: soket, alt süreç, exec, ctypes, dosya erişimi. Savunma katmanıdır; asıl sınır çekirdektir. | — |
| ROS 2 | — | Ayrı `ROS_DOMAIN_ID` (DDS portlarından kullanılmayan seçilir), `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, `ROS_LOCALHOST_ONLY=1`, `GZ_IP=127.0.0.1`; yalnızca kullanıcı başlatır, ≤ 60 sn, kendi süreç grubu |

## Doğrulama
- **Çekirdek sondası:** `backend/core/isolation_probe.py` kısıtlamaları uygular ve yasak işlemleri **audit hook olmadan** dener. Böylece her "engellendi" sonucu çekirdekten gelir. Sonuç `GET /api/os/sandbox/isolation` ile görülür; Studio'da Güvenlik sayfasındadır.

  | Deneme | Sonuç |
  |---|---|
  | `socket()` (inet, unix) | EPERM |
  | `~/.bashrc` okuma | EACCES |
  | `/etc/passwd` okuma | EACCES |
  | ev dizinine ve proje köküne yazma | EACCES |
  | `exec`, `fork`, `subprocess` | EPERM |
  | geçici dizine yazma | izinli |
  | standart kütüphane importu | izinli |
  | iş parçacığı | izinli |
  | numpy | izinli |

- **Testler** (`tests/backend/eos/test_isolation.py`):
  - çekirdek sondası (yukarıdaki tablo)
  - yalıtılmış işçide soket EPERM, ODE çözümü doğrulanıyor
  - kullanıcı kodu yalıtım altında çalışıyor ve sonuçta yalıtım bilgisi dönüyor
  - 2 GiB bellek isteği reddediliyor, sonsuz döngü zaman aşımıyla duruyor
  - gönderim politikası

## Politika
1. **Kapalı başarısızlık:**
   - Kullanıcı kodu, yalıtım sondası "doğrulandı" demeden **çalıştırılmaz**: API 503 `isolation_unavailable` döner.
   - Kullanıcı kodu çalıştırıcısı da seccomp ya da Landlock uygulanamazsa kodu çalıştırmaz.
   - Bunu aşmanın tek yolu kullanıcının bilinçli ayarıdır: `ULT_ALLOW_UNISOLATED_USER_CODE=1`. Önerilmez.
2. **LLM'nin ürettiği kod:** hiçbir zaman otomatik çalıştırılmaz.
3. **AI tarafından üretilen ya da değiştirilen kod** (kullanıcı "AI destekli" işaretlerse): yalnızca açık onayla (`confirm_untrusted=true`; Studio onay penceresi) ve aynı yalıtımla çalışır.

## Kalan sınırlar
- **seccomp filtresi** yalnızca x86_64 için tanımlı; başka mimaride yalıtım uygulanamaz ve kod çalışmaz (kapalı başarısızlık).
- **UDP:** Landlock ABI 4 UDP'yi kapsamaz; UDP de soket gerektirdiği için seccomp tarafından engellenir.
- **Çekirdek açıkları:** yalıtım çekirdeğin doğruluğuna dayanır. Sistem güncellemelerini kullanıcı yapar (sudo).
- **Daha güçlü yalıtım** (ayrı kullanıcı, ağ ad alanı, cgroup bellek sınırı) için bwrap'e AppArmor profili ya da firejail kurulumu gerekir. **BLOCKED:** sudo ve kullanıcı onayı.
