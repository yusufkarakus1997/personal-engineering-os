#!/usr/bin/env bash
# Gerçek GPU benchmark'ı (yerel Ollama + qwen3:8b). Sonuçlar: benchmarks/results/
#   ./benchmark.sh             ısınmış model: gecikme, cache, batch, eşzamanlılık, GPU
#   ./benchmark.sh --cold      önce modeli VRAM'den boşaltıp soğuk başlangıcı ölç
#   ./benchmark.sh --ctx-sweep num_ctx 2048/4096/8192 VRAM karşılaştırması (model yeniden yüklenir)
#   ./benchmark.sh --probe     yalnızca Phase 0 ham model ölçümü
set -euo pipefail
cd "$(dirname "$0")"
unset PYTHONPATH
[ -x .venv/bin/python ] || { echo "Önce ./install.sh çalıştırın." >&2; exit 1; }
curl -fsS -m 3 http://127.0.0.1:11434/api/tags | grep -q '"qwen3:8b"' || { echo "Ollama/qwen3:8b erişilemiyor." >&2; exit 1; }
if [ "${1:-}" = "--probe" ]; then exec .venv/bin/python benchmarks/phase0_model_probe.py; fi
.venv/bin/python benchmarks/run_benchmark.py "$@"
echo
cat benchmarks/results/benchmark_latest.md | sed -n '1,60p'
