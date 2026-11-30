#!/usr/bin/env bash
# start.sh ile başlatılan backend'i durdurur.
set -euo pipefail
cd "$(dirname "$0")"
PIDFILE=run/backend.pid
if [ ! -f "$PIDFILE" ]; then echo "Çalışan backend bulunamadı (run/backend.pid yok)."; exit 0; fi
PID="$(cat "$PIDFILE")"
if ! kill -0 "$PID" 2>/dev/null; then echo "Süreç zaten kapalı."; rm -f "$PIDFILE"; exit 0; fi
# PID yeniden kullanılmış olabilir: yalnızca bizim backend'imizse durdur.
if ! tr '\0' ' ' < "/proc/$PID/cmdline" 2>/dev/null | grep -q "backend.main"; then
  echo "PID $PID bu projenin backend'i değil; dokunulmadı." >&2; rm -f "$PIDFILE"; exit 1
fi
kill -TERM "$PID"
for _ in $(seq 1 20); do kill -0 "$PID" 2>/dev/null || break; sleep 0.5; done
if kill -0 "$PID" 2>/dev/null; then echo "Kapanmadı, zorla durduruluyor."; kill -KILL "$PID"; fi
rm -f "$PIDFILE"
echo "Backend durduruldu."
