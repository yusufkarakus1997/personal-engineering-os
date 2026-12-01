#!/usr/bin/env bash
# Udemy Local Translator — kurulum (yalnızca proje dizini içinde, sudo gerektirmez).
#   ./install.sh            backend (.venv) + token
#   ./install.sh --e2e      + tarayıcı testleri için puppeteer-core (tests/e2e/node_modules)
#   ./install.sh --asr      + yerel ses tanıma: faster-whisper (.venv) ve Whisper base.en/small.en (models/whisper)
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
unset PYTHONPATH   # ROS vb. ortamların paketlerini .venv'e sızdırma

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[uyarı]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[hata]\033[0m %s\n' "$*" >&2; exit 1; }

WITH_E2E=0; WITH_ASR=0
for a in "$@"; do case "$a" in --e2e) WITH_E2E=1 ;; --asr) WITH_ASR=1 ;; -h|--help) sed -n '2,6p' "$0"; exit 0 ;; *) die "bilinmeyen seçenek: $a" ;; esac; done

say "Python kontrolü"
command -v python3 >/dev/null || die "python3 bulunamadı"
python3 - <<'PY' || die "Python 3.10+ gerekli"
import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)
PY
python3 -c "import venv, ensurepip" 2>/dev/null || die "python3-venv eksik (sudo apt install python3-venv — bunu siz çalıştırmalısınız)"

if [ ! -x .venv/bin/python ]; then
  say ".venv oluşturuluyor"
  python3 -m venv .venv
fi
say "Python bağımlılıkları kuruluyor (.venv içine)"
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -r requirements.txt
say "Engineering OS hesap kütüphaneleri (SymPy, SciPy; .venv içine)"
.venv/bin/python -m pip install --quiet -r requirements-lab.txt

mkdir -p data logs run
say "API token"
.venv/bin/python -c "from backend.config import load_or_create_token, load_settings; s=load_settings(); load_or_create_token(s.token_path); print('  ', s.token_path)"

say "Ollama kontrolü (model indirilmez)"
if command -v ollama >/dev/null; then
  echo "   $(ollama --version 2>/dev/null | head -1)"
else
  warn "ollama komutu bulunamadı"
fi
if curl -fsS -m 3 http://127.0.0.1:11434/api/tags -o run/.tags.json 2>/dev/null; then
  if .venv/bin/python -c "import json,sys; m=[x['name'] for x in json.load(open('run/.tags.json'))['models']]; sys.exit(0 if 'qwen3:8b' in m else 1)"; then
    echo "   qwen3:8b kurulu ✔"
  else
    warn "qwen3:8b Ollama'da yok. Bu betik model indirmez; isterseniz: ollama pull qwen3:8b"
  fi
  rm -f run/.tags.json
else
  warn "Ollama API'ye (127.0.0.1:11434) ulaşılamadı. Servis: systemctl status ollama"
fi

if [ "$WITH_E2E" = 1 ]; then
  command -v npm >/dev/null || die "--e2e için Node.js/npm gerekli"
  say "E2E test bağımlılıkları (tests/e2e/node_modules, tarayıcı indirmez)"
  (cd tests/e2e && npm install --ignore-scripts --no-audit --no-fund --silent)
fi

if [ "$WITH_ASR" = 1 ]; then
  say "Ses tanıma: faster-whisper (.venv içine, sürümler sabit)"
  .venv/bin/python -m pip install --quiet -r requirements-asr.txt
  say "Whisper modelleri (models/whisper, ~605 MB; ~/.cache kullanılmaz)"
  mkdir -p models/whisper models/.hf
  HF_HOME="$ROOT/models/.hf" HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_PROGRESS_BARS=1 .venv/bin/python - <<'PY'
import os
from faster_whisper.utils import download_model
for name in ("base.en", "small.en"):
    print("  ", name, "->", download_model(name, cache_dir=os.path.abspath("models/whisper")))
PY
fi

chmod +x start.sh stop.sh status.sh test.sh benchmark.sh doctor.sh backup.sh token.sh 2>/dev/null || true
say "Kurulum tamam."
cat <<TXT

  1) Backend'i başlatın:          ./start.sh
  2) Chrome'da eklentiyi yükleyin: chrome://extensions → Geliştirici modu → "Paketlenmemiş öğe yükle" → $ROOT/extension
  3) Eklenti popup'ında "Bağlantı anahtarı" alanına token'ı yapıştırın (./start.sh çıktısında yazar).
  Ayrıntılar: README.md ve docs/KULLANIM_KILAVUZU.md
TXT
