#!/usr/bin/env bash
# Yerel anlık görüntü (snapshot) yedekleme ve geri dönüş.
#   ./backup.sh [etiket]                 kod + data/ yedeği → backups/<zaman>_<etiket>.tar.gz
#   ./backup.sh --list                   yedekleri listele
#   ./backup.sh --restore DOSYA          neyin değişeceğini göster (kuru çalıştırma)
#   ./backup.sh --restore DOSYA --yes    önce mevcut durumu yedekle, sonra geri yükle
#
# - .venv/, node_modules/, backups/, logs/, run/ yedeklenmez (yeniden üretilebilir).
# - SQLite veritabanları çalışan backend'i durdurmadan tutarlı biçimde kopyalanır
#   (sqlite3 backup API).
# - Arşivler 0600 izniyle yazılır: data/api_token içerir, paylaşmayın.
# - Hiçbir şey projenin dışına yazılmaz; hiçbir yere gönderilmez.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
unset PYTHONPATH
umask 077
mkdir -p backups

PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python

EXCLUDES=(--exclude=./.venv --exclude=./tests/e2e/node_modules --exclude=./backups --exclude=./logs --exclude=./run
          --exclude='*/__pycache__' --exclude=./.pytest_cache --exclude='./data/*.sqlite3' --exclude='./data/*.sqlite3-*')

snapshot() {
  local label="${1:-manual}"
  label="$(printf '%s' "$label" | tr -c 'A-Za-z0-9._-' '_' | cut -c1-40)"
  local stamp; stamp="$(date +%Y%m%d_%H%M%S)"
  local out="backups/${stamp}_${label}.tar.gz"
  local stage; stage="$(mktemp -d "${ROOT}/backups/.stage.XXXXXX")"
  trap 'rm -rf "$stage"' RETURN
  # Consistent copies of every SQLite DB under data/
  "$PY" - "$stage" <<'PY'
import sqlite3, sys, pathlib
stage = pathlib.Path(sys.argv[1]) / "data"
stage.mkdir(parents=True, exist_ok=True)
for db in pathlib.Path("data").glob("*.sqlite3"):
    src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    dst = sqlite3.connect(stage / db.name)
    with dst:
        src.backup(dst)
    src.close(); dst.close()
    print(f"  db: {db} ({(stage / db.name).stat().st_size} bytes)")
PY
  tar -czf "$out" "${EXCLUDES[@]}" . -C "$stage" data
  chmod 600 "$out"
  echo "Yedek: $out ($(du -h "$out" | cut -f1))"
}

case "${1:-}" in
  --list)
    ls -1t backups/*.tar.gz 2>/dev/null | while read -r f; do printf '%s  %s\n' "$(du -h "$f" | cut -f1)" "$f"; done || true
    ;;
  --restore)
    FILE="${2:-}"; CONFIRM="${3:-}"
    [ -f "$FILE" ] || { echo "Yedek bulunamadı: $FILE" >&2; exit 1; }
    tar -tzf "$FILE" >/dev/null || { echo "Arşiv okunamadı" >&2; exit 1; }
    if [ "$CONFIRM" != "--yes" ]; then
      echo "KURU ÇALIŞTIRMA — değişmeyecek. Arşivdeki ve mevcut sürümden farklı dosyalar:"
      tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
      tar -xzf "$FILE" -C "$tmp"
      (cd "$tmp" && find . -type f ! -path './data/*.sqlite3' | sort) | while read -r f; do
        if [ ! -f "$f" ]; then echo "  + $f (geri gelecek)"; elif ! cmp -s "$tmp/$f" "$f"; then echo "  ~ $f"; fi
      done
      echo "Uygulamak için: ./backup.sh --restore $FILE --yes  (backend açıksa önce ./stop.sh)"
      exit 0
    fi
    if [ -f run/backend.pid ] && kill -0 "$(cat run/backend.pid)" 2>/dev/null; then
      echo "Backend çalışıyor. Önce ./stop.sh çalıştırın." >&2; exit 1
    fi
    snapshot "pre-restore"
    tar -xzf "$FILE" -C "$ROOT"
    echo "Geri yüklendi: $FILE  (önceki durum backups/ altında 'pre-restore' olarak saklandı)"
    ;;
  -h|--help)
    sed -n '2,13p' "$0"
    ;;
  *)
    snapshot "${1:-manual}"
    ;;
esac
