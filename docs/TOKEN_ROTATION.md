# API token rotasyonu ve eklentiyi yeniden eşleştirme

Token hiçbir betikte, logda ya da raporda yazdırılmaz. `token.sh` yalnızca **parmak izini** (SHA-256'nın ilk 10 karakteri) gösterir.

## Rotasyon (2026-11-30, kullanıcı onayıyla yapıldı)
```bash
./token.sh --rotate --yes      # yeni token data/api_token dosyasına yazılır (0600)
```
Çalışan backend eski token'ı bellekte tutar. Yeni token yeniden başlatınca geçerli olur.

## Eklentiyi yeniden eşleştirme (3 adım)
1. Backend'i yeniden başlatın (yeni token yüklenir):
   ```bash
   ./stop.sh && ./start.sh
   ```
   Bu andan itibaren eklenti 401 alır. Popup'ta "Token hatalı veya eksik" görünür; bu beklenen bir durumdur.
2. Yeni token'ı panoya kopyalayın (ekrana yazılmaz):
   ```bash
   ./token.sh --copy
   ```
3. Eklenti simgesi → **Bağlantı anahtarı (API token)** → yapıştırın → **Kaydet**.

## Doğrulama
- Popup: **Backend: bağlı**, **Model: qwen3:8b · GPU**.
- Terminal:
  - `./status.sh` → `/api/status` satırları OK
  - `./token.sh` → yeni parmak izi

## Geri alma
Eski token geri getirilemez (bilinçli olarak saklanmaz). Sorun olursa yeniden rotasyon yapıp aynı 3 adımı izleyin.
