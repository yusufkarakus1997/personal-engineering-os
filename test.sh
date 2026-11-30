#!/usr/bin/env bash
# Tüm testler.
#   ./test.sh              backend (sahte Ollama) + JS birim + canlı model (varsa) + tarayıcı E2E (sahte Ollama)
#   ./test.sh --quick      yalnızca backend + JS birim testleri
#   ./test.sh --no-live    canlı qwen3:8b testlerini atla
#   ./test.sh --no-e2e     tarayıcı testlerini atla
#   ./test.sh --real-e2e   ek olarak tarayıcı E2E'yi gerçek qwen3:8b ile çalıştır
set -uo pipefail
cd "$(dirname "$0")"
unset PYTHONPATH
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
[ -x .venv/bin/python ] || { echo "Önce ./install.sh çalıştırın." >&2; exit 1; }

QUICK=0; LIVE=1; E2E=1; REAL_E2E=0
for a in "$@"; do case "$a" in
  --quick) QUICK=1 ;; --no-live) LIVE=0 ;; --no-e2e) E2E=0 ;; --real-e2e) REAL_E2E=1 ;;
  -h|--help) sed -n '2,7p' "$0"; exit 0 ;; *) echo "bilinmeyen seçenek: $a" >&2; exit 2 ;; esac; done
[ "$QUICK" = 1 ] && { LIVE=0; E2E=0; REAL_E2E=0; }

declare -A RESULT
run() { local name="$1"; shift; echo; echo "━━━ $name ━━━"; if "$@"; then RESULT[$name]="GEÇTİ"; else RESULT[$name]="BAŞARISIZ"; fi; }
skip() { RESULT[$1]="atlandı ($2)"; }

PYTEST=(.venv/bin/python -m pytest -p anyio)
run "backend (sahte Ollama)" "${PYTEST[@]}" -m "not live"
if command -v node >/dev/null; then run "eklenti JS birim" node --test tests/js/*.test.js; else skip "eklenti JS birim" "node yok"; fi

if [ "$LIVE" = 1 ]; then
  if curl -fsS -m 3 http://127.0.0.1:11434/api/tags 2>/dev/null | grep -q '"qwen3:8b"'; then
    run "canlı qwen3:8b" "${PYTEST[@]}" -m live -v
  else skip "canlı qwen3:8b" "Ollama/qwen3:8b erişilemiyor"; fi
fi

ensure_e2e() {
  command -v node >/dev/null && [ -x /usr/bin/google-chrome ] || return 1
  [ -d tests/e2e/node_modules/puppeteer-core ] || (cd tests/e2e && npm install --ignore-scripts --no-audit --no-fund --silent)
}
if [ "$E2E" = 1 ]; then
  if ensure_e2e; then run "tarayıcı E2E (mock oynatıcı, sahte Ollama)" node tests/e2e/run_e2e.js
  else skip "tarayıcı E2E (mock oynatıcı, sahte Ollama)" "node veya google-chrome yok"; fi
fi
if [ "$REAL_E2E" = 1 ]; then
  if ensure_e2e; then run "tarayıcı E2E (mock oynatıcı, gerçek qwen3:8b)" node tests/e2e/run_e2e.js --real-model
  else skip "tarayıcı E2E (mock oynatıcı, gerçek qwen3:8b)" "node veya google-chrome yok"; fi
fi

echo; echo "━━━ ÖZET ━━━"
FAIL=0
for k in "${!RESULT[@]}"; do printf '  %-48s %s\n' "$k" "${RESULT[$k]}"; [[ "${RESULT[$k]}" == "BAŞARISIZ" ]] && FAIL=1; done
echo "  Not: E2E testleri yerel MOCK oynatıcıda çalışır; gerçek udemy.com testi değildir."
exit $FAIL
