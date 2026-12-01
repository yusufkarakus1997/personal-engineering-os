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

# Re-creatable / re-downloadable content is not backed up: .venv, node_modules, Whisper models
# (./install.sh --asr), test audio (tools/fetch_test_audio.py).
EXCLUDES=(--exclude=./.venv --exclude=./tests/e2e/node_modules --exclude=./backups --exclude=./logs --exclude=./run
          --exclude='*/__pycache__' --exclude=./.pytest_cache --exclude='./data/*.sqlite3' --exclude='./data/*.sqlite3-*'
          --exclude=./models --exclude=./tests/audio/fixtures --exclude=./tests/e2e/results
          --exclude=./data/os_backups --exclude=./sim_ws/build --exclude=./sim_ws/install --exclude=./sim_ws/log --exclude=./sim_ws/runs
          --exclude='./tests/backend/eos/_tmp_*')

# v1.0 security: an archive is checked BEFORE anything is extracted (only regular files and
# directories, relative paths, no "..", no links/devices) and extracted with tarfile's "data"
# filter, so a tampered backup cannot write outside the target directory.
safe_extract() {  # safe_extract ARCHIVE TARGET_DIR
  "$PY" - "$1" "$2" <<'PY'
import sys, tarfile
src, dst = sys.argv[1], sys.argv[2]
bad = []
with tarfile.open(src) as t:
    for m in t.getmembers():
        parts = m.name.split("/")
        if m.name.startswith("/") or ".." in parts or not (m.isfile() or m.isdir()):
            bad.append(m.name)
    if bad:
        print("Güvensiz arşiv: şu üyeler reddedildi (hiçbir şey açılmadı):", *bad[:10], sep="\n  ", file=sys.stderr)
        sys.exit(2)
    t.extractall(dst, filter="data")
PY
}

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
    tar -tzf "$FILE" >/dev/null 2>&1 || { echo "Arşiv okunamadı" >&2; exit 1; }
    if [ "$CONFIRM" != "--yes" ]; then
      echo "KURU ÇALIŞTIRMA — değişmeyecek. Arşivdeki ve mevcut sürümden farklı dosyalar:"
      tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
      safe_extract "$FILE" "$tmp" || exit 1
      (cd "$tmp" && find . -type f ! -path './data/*.sqlite3' | sort) | while read -r f; do
        if [ ! -f "$f" ]; then echo "  + $f (geri gelecek)"; elif ! cmp -s "$tmp/$f" "$f"; then echo "  ~ $f"; fi
      done
      echo "Uygulamak için: ./backup.sh --restore $FILE --yes  (backend açıksa önce ./stop.sh)"
      exit 0
    fi
    if [ -f run/backend.pid ] && kill -0 "$(cat run/backend.pid)" 2>/dev/null; then
      echo "Backend çalışıyor. Önce ./stop.sh çalıştırın." >&2; exit 1
    fi
    chk="$(mktemp -d)"; safe_extract "$FILE" "$chk" || { rm -rf "$chk"; exit 1; }; rm -rf "$chk"
    snapshot "pre-restore"
    safe_extract "$FILE" "$ROOT" || exit 1
    echo "Geri yüklendi: $FILE  (önceki durum backups/ altında 'pre-restore' olarak saklandı)"
    ;;
  -h|--help)
    sed -n '2,13p' "$0"
    ;;
  *)
    snapshot "${1:-manual}"
    ;;
esac
