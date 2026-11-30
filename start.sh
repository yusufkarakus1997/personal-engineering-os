#!/usr/bin/env bash
# Backend'i 127.0.0.1 üzerinde başlatır.
#   ./start.sh               arka planda (logs/backend.log, run/backend.pid)
#   ./start.sh --foreground  ön planda (systemd için)
set -euo pipefail
cd "$(dirname "$0")"
unset PYTHONPATH
[ -x .venv/bin/python ] || { echo "Önce ./install.sh çalıştırın." >&2; exit 1; }
mkdir -p logs run data

# İsteğe bağlı .env: yalnızca ULT_* değişkenleri okunur.
if [ -f .env ]; then
  while IFS='=' read -r k v; do
    [[ "$k" =~ ^ULT_[A-Z_]+$ ]] && export "$k=$v"
  done < <(grep -E '^ULT_[A-Z_]+=' .env)
fi
PORT="${ULT_PORT:-17841}"
URL="http://127.0.0.1:${PORT}"
PIDFILE=run/backend.pid

if [ "${1:-}" = "--foreground" ]; then
  exec .venv/bin/python -m backend.main
fi

if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  if curl -fsS -m 2 "$URL/health" >/dev/null 2>&1; then
    echo "Backend zaten çalışıyor (PID $(cat "$PIDFILE")) → $URL"
    exit 0
  fi
fi
if curl -fsS -m 2 "$URL/health" >/dev/null 2>&1 || (command -v ss >/dev/null && ss -ltn | grep -q "127.0.0.1:${PORT}\b"); then
  echo "Port ${PORT} başka bir süreç tarafından kullanılıyor. ULT_PORT ile farklı port seçin (manifest'teki host_permissions'ı da güncelleyin)." >&2
  exit 1
fi

export ULT_LOG_FILE="${ULT_LOG_FILE:-logs/backend.log}"   # rotated by the backend (5 MB × 3)
nohup .venv/bin/python -m backend.main >> logs/backend.stdout.log 2>&1 &
echo $! > "$PIDFILE"
printf "Backend başlatılıyor (PID %s)" "$(cat "$PIDFILE")"
for _ in $(seq 1 60); do
  if curl -fsS -m 1 "$URL/health" >/dev/null 2>&1; then
    echo " ✔"
    echo "  Adres : $URL  (yalnızca bu bilgisayar)"
    echo "  Log   : logs/backend.log"
    echo "  Token : ekrana yazılmaz — popup'a eklemek için: ./token.sh --copy"
    echo "  Model ısınıyor (ilk yüklemede ~3-9 sn). Durum: ./status.sh  ·  Teşhis: ./doctor.sh"
    exit 0
  fi
  if ! kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo " ✘"; echo "Backend başlarken kapandı. Son log satırları:" >&2; tail -n 20 logs/backend.stdout.log logs/backend.log 2>/dev/null >&2; rm -f "$PIDFILE"; exit 1
  fi
  printf "."; sleep 0.5
done
echo " ✘ (zaman aşımı)"; tail -n 20 logs/backend.log >&2; exit 1
