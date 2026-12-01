# CLAUDE.md — Udemy Local Translator

Personal, fully local EN→TR subtitle translator for Udemy: Chrome MV3 extension + FastAPI backend + Ollama `qwen3:8b`. The user writes in Turkish; user-facing docs/UI are Turkish, code/comments English.

## Hard constraints (from the user)
- Everything local. Never add paid APIs, cloud services, telemetry or remote Ollama.
- Use the existing `qwen3:8b`. Never `ollama pull`, never delete models.
- No `sudo`, no system package changes, no system config changes (Ollama service config included).
- Never enable the systemd unit in `deploy/` without explicit approval.
- No git push / publishing unless the user asks for it. Remote `origin` = PUBLIC GitHub repo `yusufkarakus1997/personal-engineering-os`, MIT licensed (made public on the user's request, 2026-12-01). Everything committed is public: never commit personal data (`data/`, backups, logs, real transcripts or course content, other projects' details). Roadmap is tracked there as milestones + `roadmap` issues (V2.1–V3.0).
- Do not bypass video/caption access protections. Only read captions the player shows (DOM, text tracks, transcript panel). Calling Udemy's private `/api-2.0` caption endpoints was deliberately rejected.
- Do not drive the user's real Udemy session with browser automation (it would send course content off-machine).
- Mock tests must never be reported as real Udemy tests.

## Layout
- `README.md` = project overview + development plan; the full user guide is `docs/KULLANIM_KILAVUZU.md`.
- `backend/` FastAPI app (`main.py` = `create_app()` factory). `config.py` (env `ULT_*`), `security.py`, `translator.py`, `scheduler.py`, `prompts.py`, `textutil.py`, `cache.py`, `glossary.py`, `ollama_client.py`, `gpu.py`.
- `extension/` MV3, no build step. Content scripts are classic scripts sharing `globalThis.ULT`; load order is in `manifest.json`. `lib/controller.js` holds sync/stale logic (pure, Node-testable).
  - `lib/platforms.js` (v0.5): Udemy/YouTube/Coursera/web/local descriptors. Only Udemy is declared in the manifest; other sites are optional host permissions granted per site from the popup and registered with `chrome.scripting.registerContentScripts` (`background.js::syncSiteScripts`). `player.html` = local file player that loads the same scripts. Never add install-time host permissions.
  - `lib/source-state.js` (v0.4.1): Whisper source state machine in the worker. `background.js` asrChunk only sends audio when it says `processAudio`.
- Notes (`backend/notes.py`): `SOURCE_PARAPHRASED` needs located quote + `anchor_check` + model "supported"; the model's own verdict is never enough. Jobs are checkpointed in `lecture_notes.progress_json` (library migration 2).
- `data/glossary.json` editable glossary; `data/api_token` (0600) + `data/cache.sqlite3` are generated, never commit.
- `tests/backend` pytest (fake Ollama via `httpx.MockTransport`; `-m live` = real model), `tests/js` (`node --test`), `tests/e2e` (puppeteer-core + system Chrome + mock player + fake Ollama).
- `benchmarks/` real GPU measurements → `benchmarks/results/`.

## Engineering OS (v1.1–v2.0)
- **Konum ve kayıt:** çekirdek `backend/core/`. Modüller `backend/modules/<ad>/` (spec, service/engines, router, module) ve `catalog.py`'deki açık liste. Studio sayfaları `studio/modules/*.js` (`window.Studio` API'si; null güvenliği için `S.fill/S.add`).
- **Veri:** ayrı DB `data/engineering_os.sqlite3`; V1 `library.sqlite3` buna bağlı değildir.
  - Yayınlanmış migration değiştirilmez; yeni sürüm ekleyin ve `tests/backend/eos/migration_checksums.json`'a yazın.
  - Yönetim: `./os_db.sh`.
- **Hesap ve kod çalıştırma:**
  - Sayısal sonuçlar deterministik koddan gelir. Ağır hesaplar `ctx.sandbox.run("math.*|control.*|sim.*")` ile yapılır.
  - Kullanıcı ifadeleri yalnızca `mathlab/parser.py` ile işlenir; `eval`, `sympify` ve `parse_expr` yasaktır.
  - Kullanıcı kodu yalnızca açık eylemle `run_user_code` ile çalışır.
  - v2.0.1 yalıtımı `core/isolation.py` (seccomp + Landlock, sudo'suz): doğrulanmazsa kod çalışmaz; AI destekli kod `confirm_untrusted` ister. Bu kontrolleri gevşetmeyin; ayrıntı `docs/SANDBOX_ISOLATION.md`.
- **Model çağrıları:**
  - Hepsi `ctx.llm.json` üzerinden: önalımlı, altyazı önce.
  - v2.0.1: akışlı; önalımda kısmi çıktı korunur ve prefill ile sürer; yaşlandırma ilerlemeye göre (yalnızca token üretemeyen iş korumalı dilim alır). İşler `/api/os/llm/jobs` (ilerleme, iptal). `title=` verin.
  - Çıktı `provenance=model` etiketlidir; kullanıcı metni `as_data` ile sarılır.
  - Yeni model yolu `RATE_RULES`'a `model_heavy` olarak eklenir.
- **ROS 2:** yalnızca `sim_ws/` (ayrı domain, keşif yalnızca localhost). Gerçek robot ve donanım komutu yoktur.

## Commands
```bash
./install.sh [--e2e]     # .venv + token (+ puppeteer-core)
./start.sh / ./stop.sh   # backend on 127.0.0.1:17841 (8765 is taken by another app)
./test.sh [--quick|--no-live|--no-e2e|--real-e2e]
./os_db.sh status|backup|rollback MODULE VERSION [--yes]
ULT_ROS_TESTS=1 .venv/bin/python -m pytest -p anyio -m ros   # gerçek colcon build + ROS 2 çalıştırması
./benchmark.sh [--cold] [--ctx-sweep] [--probe]
```
- Always `unset PYTHONPATH` (the shell sources ROS 2 Jazzy, whose pytest plugins break pytest). Scripts already do this; for ad-hoc runs use `env -u PYTHONPATH .venv/bin/python ...` and `-p anyio` with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`.
- E2E ports: site 17842, backend 17843, fake Ollama 17844.

## Conventions / gotchas
- Bump `PROMPT_VERSION` in `backend/prompts.py` whenever prompt wording changes (part of the cache key).
- Keep `num_ctx` identical for every Ollama call (incl. warm-up), otherwise Ollama reloads the model.
- Warm-up must use the real system prompt (first-line latency 4.4 s → 0.77 s, measured).
- Never render caption text with `innerHTML`; overlay uses `textContent` only.
- Never write literal invisible/bidi characters into source files; use `\uXXXX` escapes.
- Extension ID is fixed by `key` in `manifest.json`: `ihpcmmiloihbbhbkokieeilgidibnmfh` (backend origin allow-list depends on it).
- Changing the backend port requires editing `manifest.json` host_permissions and `extension/lib/defaults.js`.
- Caption source choice lives in `extension/lib/caption-select.js` (pure, unit-tested); `adapters/dom-captions.js` only produces observations. Never return early on an empty container; never read elements far from the video unless they are in a container previously seen near it.
- Udemy "display under video" markup is NOT verified (only: over-video container stays present but empty). Mock variants in `tests/e2e/mock_site/player.js` are assumptions; real-DOM check = `tools/udemy_caption_probe.js` run by the user.
- New npm deps: pin exact versions at least two weeks old.
- E2E `resetSettings()` turns `autoNotes` OFF unless a scenario passes it (v2.0.1): leftover auto notes jobs made `notes_generation_and_jump_to_time` depend on suite history. Scenarios that measure time must measure their own job.
- Ollama 0.32.9 adds ~0.3 s per request (`load_duration` with the model loaded; measured). Benchmarks: `llm_starvation_benchmark.py` (gate/model timeline), `notes_latency_benchmark.py`.
