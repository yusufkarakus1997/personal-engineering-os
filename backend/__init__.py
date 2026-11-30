"""Udemy Local Translator backend (FastAPI + Ollama)."""
from pathlib import Path as _Path

# Single source of truth for the version: ./VERSION (the extension manifest
# must match it; tests/backend/test_version.py checks this).
try:
    __version__ = (_Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()
except OSError:  # pragma: no cover
    __version__ = "0.0.0"
