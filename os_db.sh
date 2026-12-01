#!/usr/bin/env bash
# Engineering OS veritabanı (data/engineering_os.sqlite3) yönetimi.
#   ./os_db.sh status                     şema sürümleri, bütünlük, yedekler
#   ./os_db.sh backup [etiket]            tutarlı yedek → data/os_backups/
#   ./os_db.sh rollback MODÜL SÜRÜM       kuru çalıştırma: neyin geri alınacağını göster
#   ./os_db.sh rollback MODÜL SÜRÜM --yes önce yedek alır, sonra MODÜL migration'larını SÜRÜM'e geri alır
# Geri alma, modülün o sürümden sonraki tablolarını (ve verisini) siler; backend çalışırken yapılmaz.
# V1 kütüphanesi (data/library.sqlite3) bu betikten etkilenmez.
set -euo pipefail
cd "$(dirname "$0")"
unset PYTHONPATH
PY=.venv/bin/python
[ -x "$PY" ] || { echo "Önce ./install.sh çalıştırın." >&2; exit 1; }
cmd="${1:-status}"
if [ "$cmd" = "rollback" ] && [ "${4:-}" = "--yes" ]; then
  if curl -fsS -m 2 http://127.0.0.1:17841/health >/dev/null 2>&1; then
    echo "Backend çalışıyor. Önce ./stop.sh ile durdurun." >&2; exit 3
  fi
fi
exec "$PY" - "$@" <<'PY'
import sys
from backend.config import load_settings
from backend.core.bootstrap import migration_plan, os_db_path
from backend.core.db import OsDb
from backend.modules.catalog import MODULES

args = sys.argv[1:] or ["status"]
db = OsDb(os_db_path(load_settings()))
mods = {m.name: m for m in MODULES}
if args[0] == "status":
    print("veritabanı:", db.path)
    print("sürümler:", db.versions())
    print("bütünlük:", db.integrity())
    print("kodda bekleyen migration:", [f"{m}:{x.version}" for m, x in db.pending(migration_plan(MODULES))] or "yok")
    for b in db.backups()[:10]:
        print("  yedek:", b["name"], b["bytes"], "bayt")
elif args[0] == "backup":
    print("yedek:", db.backup(args[1] if len(args) > 1 else "manual"))
elif args[0] == "rollback":
    if len(args) < 3 or args[1] not in mods:
        sys.exit(f"kullanım: ./os_db.sh rollback MODÜL SÜRÜM [--yes]; modüller: {', '.join(mods)}")
    m, to = mods[args[1]], int(args[2])
    cur = db.versions().get(m.name, 0)
    undo = [x for x in m.migrations if to < x.version <= cur]
    print(f"{m.name}: {cur} → {to}; geri alınacak: {[f'{x.version} {x.name}' for x in reversed(undo)] or 'yok'}")
    tables = sorted({e.table for e in m.entities})
    print("etkilenebilecek tablolar:", ", ".join(tables))
    if "--yes" not in args:
        print("Kuru çalıştırma. Uygulamak için sona --yes ekleyin (önce yedek alınır).")
    else:
        print("geri alındı:", db.rollback(m.name, m.migrations, to), "yedek:", db.last_backup)
        print("Not: backend yeniden başlatıldığında eksik migration'lar yeniden uygulanır (boş tablolarla).")
else:
    sys.exit("bilinmeyen komut")
PY
