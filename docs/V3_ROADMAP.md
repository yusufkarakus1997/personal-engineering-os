# V2.1 → V3.0 yol haritası (yalnızca plan)

> **Durum: PLANNED.** Bu sürümlerin hiçbirinin kod geliştirmesine başlanmadı (V2.0.1 yönergesi: "henüz bu sürümlerin kod geliştirmesine başlama").
> Kaynak: V2.0.1 ölçümleri (`docs/releases/V2_0_1_RELEASE_REPORT.md`), açık MANUAL_REQUIRED / BLOCKED maddeleri ve günlük kullanımda beklenen sürtünmeler.

**Takip:** her sürüm GitHub'da bir milestone ve bir `roadmap` etiketli issue olarak açıldı: https://github.com/yusufkarakus1997/personal-engineering-os/milestones. Önerilen geliştirme sırası ve kurallar: `README.md` → "Yol haritası" ve "Geliştirme kuralları".

## İlkeler (bütün sürümler)
- **Yerellik:** tamamen yerel; bulut, telemetri ya da ücretli API yok. Kişisel veri makineden çıkmaz.
- **Sayılar:** her sayısal sonuç deterministik koddan ya da ölçümden gelir; model çıktısı `provenance=model` etiketlidir.
- **Öncelik:** canlı altyazı her zaman önce gelir. Her yeni model yolu `ctx.llm.json` üzerinden geçer (akışlı, önalımlı, iptal edilebilir).
- **Veri güvenliği:**
  - yayımlanmış migration değişmez
  - her sürümden önce yedek alınır
  - demo verisi gerçek veriyle karışmaz
- **Onay gerektirenler** (aşağıda **[ONAY]** ile işaretli; sorulmadan yapılmaz):
  - sudo ya da sistem değişikliği
  - yeni model indirme
  - Ollama servis ayarı

## Sürümler
| Sürüm | Tema | Kapsam (plan) | Çıkış ölçütü |
|---|---|---|---|
| **V2.1** | Gerçek kullanım geri bildirimi | 1 hafta günlük kullanımın bulgularını toplama (yerel geri bildirim günlüğü, isteğe bağlı); V1.0'dan kalan MANUAL_REQUIRED doğrulamaları için yönlendirmeli kontrol listeleri (Udemy video altı DOM, `tabCapture`, not doğruluğu); şablonlarla gerçek veri içe aktarma deneyimindeki hataların düzeltilmesi | Kullanıcının bildirdiği engelleyici hata kalmaması; MANUAL_REQUIRED listesinin kullanıcı tarafından işaretlenmesi |
| **V2.2** | Zamanlayıcı ikinci adım | Ders notu çağrılarını da akışlı ve kaldığı yerden devam eden yapıya taşıma (bugün önalımda kısmi çıktı kayboluyor); etkileşimli isteklerin arka plan not çağrısını önalabilmesi (bugün asistan en fazla bir not çağrısı kadar bekliyor); altyazı aralığı tahminine göre dilim boyutu (deadline-aware); prefetch kapsama metriği (canlı çağrıların ne kadarının önbellekten karşılandığı) | Gerçek modelle: 2 sn altyazı aralığında canlı p95 < 1,5 sn korunurken not ve asistan işleri ilerliyor; ölçüm raporu |
| **V2.3** | Ollama istek maliyeti | Ölçülen istek başı ~0,3 sn sabit gider (Ollama 0.32.9; çalıştırıcı 0,07 sn, Go katmanı ~0,25 sn). Sürüm ve ayar seçenekleri yalnızca ölçüm ve rapor olarak sunulur; **[ONAY]** Ollama sürümü ya da servis ayarı değişikliği | Kullanıcı kararı + karşılaştırmalı ölçüm |
| **V2.4** | Model yönlendirme (isteğe bağlı) | Canlı altyazı için küçük bir model (ör. 1,7–4B), asistan için qwen3:8b. 8 GB VRAM'de ikisinin birlikte sığması ölçülmeli. **[ONAY]** yeni model indirme | Canlı p95 ve çeviri kalitesi ölçümü (mevcut terim ve kalite testleri) qwen3:8b ile karşılaştırmalı |
| **V2.5** | Studio kullanılabilirliği | Klavye kısayolları; silmede geri alma; tutarlı boş durum yardımları; ekran okuyucuyla gerçek erişilebilirlik denetimi (MANUAL_REQUIRED); uzun işlemler için birleşik iş paneli (LLM, hesap, içe aktarma) | E2E erişilebilirlik ve mobil senaryoları; kullanıcı denetimi |
| **V2.6** | Veri yaşam döngüsü | Zamanlanmış yerel yedek ve döndürme; tüm OS verisinin dışa ve içe aktarımı (sürüm uyumlu); isteğe bağlı yerel anahtarla şifreli yedek | Geri yükleme provası gerçek veri kopyasıyla; bütünlük testleri |
| **V2.7** | Sandbox sertleştirme | Bugün seccomp + Landlock (ayrıcalıksız, doğrulandı). **[ONAY]** bwrap için AppArmor profili ya da firejail ile ağ ad alanı ve ayrı kullanıcı; cgroup bellek sınırı | Yalıtım sondasının genişletilmiş hali tüm kontrollerden geçer |
| **V2.8** | Asistan ve mentor araçları | Deterministik araç çağrıları (birim çevirme, mathlab, simülasyon) asistan cevabına kaynaklı olarak eklenir; konuşma bağlamı yönetimi (özetleme, sınır) | Gerçek modelle canlı testler; sayılar araçtan geliyor (test) |
| **V2.9** | Kararlılık sürümü | 24 saatlik uzun koşu (bellek, sızıntı, DB büyümesi); performans bütçeleri (sayfa açılışı, API p95); migration provası gerçek veri kopyasında | Uzun koşu raporu; bütçeler testte |
| **V3.0** | Kararlı sürüm | Tüm MANUAL_REQUIRED maddelerinin kullanıcı tarafından kapatılması; güvenlik denetiminin yenilenmesi; kullanıcı belgeleri; RC → final | Tam test paketi + gerçek kullanım onayı |

## Bilinçli olarak kapsam dışı
- **Bulut:** bulut senkronizasyonu, çok kullanıcı ve hesap sistemi.
- **Udemy:** özel `/api-2.0` uç noktaları ve gerçek oturumun otomasyonu (V1 kararı).
- **Robotlar:** gerçek robot ya da donanıma komut gönderme. ROS 2 yalnızca izole simülasyon.

## Başlarken (gelecek oturum)
- **Okuma sırası:** `docs/PROJECT_STATE.md` → bu dosya → `docs/releases/V2_0_1_RELEASE_REPORT.md`.
- **Kural:** her sürüm kendi rapor dosyasıyla kapanır (`docs/releases/V2_x_0_RELEASE_REPORT.md`).
