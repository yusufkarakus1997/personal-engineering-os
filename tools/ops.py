#!/usr/bin/env python3
"""Operational helpers behind status.sh, doctor.sh and token.sh.

Never prints the API token. Talks only to 127.0.0.1. Read-only except for
`token rotate --yes`, which rewrites data/api_token.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OK, WARN, FAIL, INFO = "OK", "UYARI", "HATA", "BİLGİ"
COLORS = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m", INFO: "\033[36m"}


def line(level: str, msg: str) -> None:
    c = COLORS.get(level, "") if sys.stdout.isatty() else ""
    r = "\033[0m" if c else ""
    print(f"  {c}[{level:5}]{r} {msg}")


def settings():
    from backend.config import load_settings
    return load_settings()


def token_path() -> Path:
    return settings().token_path


def read_token() -> str | None:
    p = token_path()
    try:
        return p.read_text().strip() or None
    except OSError:
        return None


def fingerprint(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()[:10]


def http_json(url: str, token: str | None = None, timeout: float = 4.0):
    req = urllib.request.Request(url, headers={"X-ULT-Token": token} if token else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - loopback only
        return json.loads(r.read())


def nvidia() -> dict | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu,power.draw",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout.strip().splitlines()[0]
        n, t, u, f, util, temp, pw = [x.strip() for x in out.split(",")]
        return {"name": n, "total": int(t), "used": int(u), "free": int(f), "util": int(util), "temp": int(temp), "power": pw}
    except Exception:  # noqa: BLE001
        return None


# ----------------------------------------------------------------- status
def cmd_status() -> int:
    s = settings()
    base = f"http://127.0.0.1:{s.port}"
    print(f"Udemy Local Translator — durum ({time.strftime('%H:%M:%S')})")
    try:
        h = http_json(base + "/health", timeout=2)
        line(OK, f"Backend {base} çalışıyor (v{h.get('version')})")
    except Exception as e:  # noqa: BLE001
        line(FAIL, f"Backend {base} yanıt vermiyor ({type(e).__name__}) → ./start.sh")
        h = None
    tok = read_token()
    if h and tok:
        try:
            st = http_json(base + "/api/status", tok, timeout=8)
            o, m, tr, c, q = st["ollama"], st["model"], st["translation"], st["cache"], st["queue"]
            line(OK if o["reachable"] else FAIL, f"Ollama {o.get('version', '?')} {'erişilebilir' if o['reachable'] else 'erişilemiyor'}")
            if m.get("loaded"):
                line(OK, f"Model {m['name']} GPU'da: {m.get('size_vram_mib')} MiB VRAM, ctx {m.get('context_length')}")
            else:
                line(WARN, f"Model {m['name']} şu an yüklü değil (ilk istekte yüklenir) · ısınma: {m.get('warmup', {}).get('state')}")
            line(INFO, f"Çeviri: {tr['requests']} istek, {tr['model_calls']} model çağrısı, p50 {tr['uncached_p50_ms']} ms, "
                       f"p95 {tr['uncached_p95_ms']} ms, hata {tr['failures']}")
            line(INFO, f"Cache: {c['entries']} kayıt, isabet {c['hit_rate']}, {c['db_bytes'] // 1024} KiB")
            line(INFO, f"Kuyruk: meşgul {q['busy_slots']}/{q['slots']}, bekleyen canlı {q['waiting_live']} / ön çeviri {q['waiting_prefetch']}")
        except urllib.error.HTTPError as e:
            line(FAIL, f"/api/status HTTP {e.code} (token uyuşmuyor olabilir)")
        except Exception as e:  # noqa: BLE001
            line(WARN, f"/api/status okunamadı: {type(e).__name__}")
    g = nvidia()
    if g:
        line(INFO, f"GPU {g['name']}: {g['used']}/{g['total']} MiB (boş {g['free']}), %{g['util']} yük, {g['temp']} °C, {g['power']} W")
    return 0


# ----------------------------------------------------------------- doctor
def derive_extension_id(manifest: dict) -> str | None:
    key = manifest.get("key")
    if not key:
        return None
    der = base64.b64decode(key)
    return "".join(chr(ord("a") + int(c, 16)) for c in hashlib.sha256(der).hexdigest()[:32])


def cmd_doctor() -> int:
    failures = 0
    warnings = 0

    def check(cond: bool, ok_msg: str, bad_msg: str, level_bad: str = FAIL) -> None:
        nonlocal failures, warnings
        if cond:
            line(OK, ok_msg)
        else:
            line(level_bad, bad_msg)
            if level_bad == FAIL:
                failures += 1
            else:
                warnings += 1

    print("Udemy Local Translator — doctor")
    print("Ortam")
    check(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]}", "Python 3.10+ gerekli")
    venv = ROOT / ".venv/bin/python"
    check(venv.exists(), ".venv mevcut", ".venv yok → ./install.sh")
    try:
        import fastapi, httpx, pydantic, uvicorn  # noqa: F401,E401
        check(True, f"bağımlılıklar: fastapi {fastapi.__version__}, pydantic {pydantic.__version__}", "")
    except ImportError as e:
        check(False, "", f"bağımlılık eksik: {e.name} → ./install.sh")
    pp = os.environ.get("PYTHONPATH", "")
    check(not pp, "PYTHONPATH temiz", "PYTHONPATH dolu (ROS?) — betikler bunu zaten temizliyor", WARN)

    print("Yapılandırma ve veri")
    from backend.config import EXTENSION_ID
    s = settings()
    tp = s.token_path
    if tp.exists():
        mode = tp.stat().st_mode & 0o777
        tok = read_token() or ""
        check(mode == 0o600, f"token dosyası 0600 (parmak izi {fingerprint(tok)})", f"token izinleri {oct(mode)} → chmod 600 {tp}")
        check(len(tok) >= 24, "token uzunluğu yeterli", "token çok kısa → ./token.sh --rotate --yes")
    else:
        check(False, "", "token yok → ./install.sh")
    try:
        from backend.glossary import Glossary
        g = Glossary(s.glossary_path)
        check(g.term_count > 0, f"sözlük geçerli: {g.term_count} etkin terim", "sözlük boş")
    except Exception as e:  # noqa: BLE001
        check(False, "", f"sözlük geçersiz: {e}")
    for db in sorted((ROOT / "data").glob("*.sqlite3")):
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            res = con.execute("PRAGMA quick_check").fetchone()[0]
            con.close()
            check(res == "ok", f"{db.name}: bütünlük ok", f"{db.name}: {res}")
        except sqlite3.Error as e:
            check(False, "", f"{db.name}: {e}")

    print("Eklenti")
    mpath = ROOT / "extension/manifest.json"
    try:
        mf = json.loads(mpath.read_text())
        ext_id = derive_extension_id(mf)
        check(ext_id == EXTENSION_ID, f"eklenti kimliği {ext_id} (sürüm {mf.get('version')})",
              f"manifest anahtarı kimliği ({ext_id}) backend'in beklediğiyle ({EXTENSION_ID}) uyuşmuyor")
        hp = mf.get("host_permissions", [])
        check(any(f":{s.port}/" in h for h in hp), f"host izni backend portuyla uyumlu ({s.port})",
              f"host_permissions {hp} portu {s.port} içermiyor")
        defaults = (ROOT / "extension/lib/defaults.js").read_text()
        check(f"127.0.0.1:{s.port}" in defaults, "defaults.js backend adresi uyumlu", "defaults.js BACKEND_URL portu farklı")
        for js in mf["content_scripts"][0]["js"]:
            if not (ROOT / "extension" / js).exists():
                check(False, "", f"manifest'teki dosya yok: {js}")
    except Exception as e:  # noqa: BLE001
        check(False, "", f"manifest okunamadı: {e}")

    print("Servisler")
    base = f"http://127.0.0.1:{s.port}"
    try:
        http_json(base + "/health", timeout=2)
        check(True, f"backend {base} çalışıyor", "")
    except Exception:  # noqa: BLE001
        line(WARN, f"backend {base} kapalı (./start.sh)")
        warnings += 1
    try:
        tags = http_json(s.ollama_url + "/api/tags", timeout=3)["models"]
        names = [m["name"] for m in tags]
        check(s.model in names, f"Ollama erişilebilir, {s.model} kurulu", f"{s.model} kurulu değil (bu araç model indirmez)")
    except Exception:  # noqa: BLE001
        check(False, "", f"Ollama {s.ollama_url} erişilemiyor → systemctl status ollama")
    g = nvidia()
    if g:
        check(g["free"] >= 512, f"GPU: {g['free']} MiB boş VRAM, {g['temp']} °C", f"GPU VRAM çok az: {g['free']} MiB boş", WARN)
        check(g["temp"] < 85, "GPU sıcaklığı normal", f"GPU sıcaklığı yüksek: {g['temp']} °C", WARN)
    else:
        line(WARN, "nvidia-smi yok: GPU izlenemiyor")
        warnings += 1
    du = shutil.disk_usage(ROOT)
    check(du.free > 5 * 2**30, f"disk: {du.free // 2**30} GiB boş", f"disk az: {du.free // 2**30} GiB boş", WARN)

    print("Test araçları (isteğe bağlı)")
    check(bool(shutil.which("node")), "node mevcut", "node yok (JS/E2E testleri çalışmaz)", WARN)
    check(Path("/usr/bin/google-chrome").exists(), "google-chrome mevcut", "google-chrome yok (E2E çalışmaz)", WARN)
    check((ROOT / "tests/e2e/node_modules/puppeteer-core").exists(), "puppeteer-core kurulu",
          "puppeteer-core yok → ./install.sh --e2e", WARN)
    backups = sorted((ROOT / "backups").glob("*.tar.gz"))
    check(bool(backups), f"yedek sayısı: {len(backups)} (son: {backups[-1].name if backups else '-'})",
          "hiç yedek yok → ./backup.sh", WARN)

    print(f"\nSonuç: {failures} hata, {warnings} uyarı")
    return 1 if failures else 0


# ------------------------------------------------------------------ token
def cmd_token(args: list[str]) -> int:
    tp = token_path()
    tok = read_token()
    if "--rotate" in args:
        if "--yes" not in args:
            print("Token rotasyonu: yeni bir token üretir; eski token geçersiz olur.\n"
                  "Sonra backend'i yeniden başlatmanız (./stop.sh && ./start.sh) ve yeni token'ı\n"
                  "eklenti popup'ına yapıştırmanız gerekir (./token.sh --copy).\n"
                  "Onaylıyorsanız: ./token.sh --rotate --yes")
            return 0
        new = secrets.token_urlsafe(32)
        tp.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=tp.parent, prefix=".token-")
        with os.fdopen(fd, "w") as fh:
            fh.write(new + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, tp)
        print(f"Yeni token yazıldı (parmak izi {fingerprint(new)}). Eski token artık geçersiz olacak.")
        print("Şimdi: ./stop.sh && ./start.sh  →  ./token.sh --copy  →  popup'a yapıştırın.")
        return 0
    if not tok:
        print("Token yok → ./install.sh")
        return 1
    if "--copy" in args:
        for tool in (["xsel", "--clipboard", "--input"], ["xclip", "-selection", "clipboard"], ["wl-copy"]):
            if shutil.which(tool[0]):
                subprocess.run(tool, input=tok.encode(), check=True, timeout=5)
                print(f"Token panoya kopyalandı ({tool[0]}). Popup → Bağlantı anahtarı → yapıştır → Kaydet.")
                return 0
        print(f"Pano aracı bulunamadı (xsel/xclip/wl-copy). Token dosyası: {tp}")
        return 1
    mode = tp.stat().st_mode & 0o777
    age_h = (time.time() - tp.stat().st_mtime) / 3600
    print(f"Token dosyası: {tp}\n  parmak izi: {fingerprint(tok)}\n  izinler: {oct(mode)}\n  yaş: {age_h:.1f} saat")
    print("Seçenekler: --copy (panoya kopyala) · --rotate (yeni token, onay ister)")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "status":
        sys.exit(cmd_status())
    if cmd == "doctor":
        sys.exit(cmd_doctor())
    if cmd == "token":
        sys.exit(cmd_token(sys.argv[2:]))
    print("kullanım: ops.py status|doctor|token [--copy|--rotate [--yes]]")
    sys.exit(2)
