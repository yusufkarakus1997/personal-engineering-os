# İçe aktarma şablonları (ÖRNEK, sentetik veri)

Bu klasördeki dosyalar **örnek** veridir. Gerçek bir kişiye, derse ya da projeye ait değildir; satırların başında "ÖRNEK" yazar.

**Kullanım:** şablonu kopyalayın, satırları kendi verinizle değiştirin, sonra Studio'dan içe aktarın.

**Demo verilerini gerçek verinizle karıştırmamak için:**
- Önce şablonlarla ayrı bir **demo veritabanında** deneyin:
  ```bash
  env -u PYTHONPATH .venv/bin/python tools/load_demo_data.py data/engineering_os_demo.sqlite3
  ./stop.sh && ULT_OS_DB_PATH=data/engineering_os_demo.sqlite3 ./start.sh   # Studio başlığında "DEMO VERİTABANI" görünür
  ./stop.sh && ./start.sh                                                    # gerçek veritabanına dönüş
  ```
- Demo yükleyicisi, adında `demo` geçmeyen bir veritabanına yazmayı reddeder.

## Kurallar (tüm CSV'ler)
- **Yapı:** ilk satır sütun adlarıdır, UTF-8 kodlanır, virgülle ayrılır. Boş hücre "değer yok" demektir.
- **Liste alanları:** öğeler `;` ile ayrılır (ör. `offered_in = fall;spring`, `prerequisites = MAT101;FIZ101`).
- **Doğrulama:** önce tüm satırlar doğrulanır; tek satır hatalıysa **hiçbir satır eklenmez** ve hatalar satır numarasıyla listelenir.
- **Kaynak etiketi:** eklenen kayıtlar "içe aktarıldı" olarak işaretlenir. İçe aktarmadan önce OS veritabanının yedeği otomatik alınır.

| Dosya | Modül → kayıt türü | Nereden içe aktarılır | Gerekli üst kayıt |
|---|---|---|---|
| `universite_dersler.csv` | university → course | Üniversite → Program ve dersler → Dersler → **CSV içe aktar** | program (sayfada seçili) |
| `transkript_ornek.txt` | university (transkript taslağı) | Üniversite → Transkript içe aktar (metni yapıştırın ya da PDF seçin) | program |
| `donanim_envanteri.csv` | hardware → item | Donanım envanteri → CSV içe aktar | — |
| `proje_gereksinimleri.csv` | projects → requirement | Proje merkezi → proje → Gereksinimler → **CSV içe aktar** | proje |
| `risk_kaydi.csv` | projects → risk | Proje merkezi → proje → Riskler → **CSV içe aktar** | proje |
| `bom.csv` | projects → bom | Proje merkezi → proje → BOM → **CSV içe aktar** | proje |
| `yetkinlikler.csv` | career → selfassessment | Kariyer → Öz değerlendirme → **CSV içe aktar** | — |
| `arastirma_makaleleri.csv` | research → paper | Akademik araştırma → Makaleler → **CSV içe aktar** | — |

**API karşılığı:** `POST /api/os/<modül>/import-csv` ile gövde `{"kind": "<tür>", "csv": "<metin>", "parent": {"program_id": 1}}`. Donanım envanteri için `POST /api/os/hardware/import.csv` ve gövde `{"csv": "<metin>"}`.

**Değer listeleri:** geçerli değerler (kategori, durum, öncelik…) Studio formlarında listelenir. Ayrıca `GET /api/os/<modül>/schema` yanıtında `enum` alanlarında bulunur.
