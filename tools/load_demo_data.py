"""Load the SYNTHETIC templates (templates/import/) into a separate DEMO Engineering OS database.

Usage: env -u PYTHONPATH .venv/bin/python tools/load_demo_data.py data/engineering_os_demo.sqlite3
Refuses any target whose file name does not contain "demo", so demo data never lands in the real
database. Goes through the real API (same validation as the Studio)."""
import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import httpx  # noqa: E402

from backend.config import EXTENSION_ID, Settings  # noqa: E402
from backend.main import create_app  # noqa: E402

T = ROOT / "templates" / "import"
TOKEN = "demo-loader-token-0123456789abcdefghij"


async def load(target: Path) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="ult-demo-"))
    s = Settings(db_path=tmp / "cache.sqlite3", token_path=tmp / "tok", library_path=tmp / "library.sqlite3",
                 glossary_path=ROOT / "data" / "glossary.json", os_db_path=target, warmup_on_start=False)
    app = create_app(s, token=TOKEN)
    out = {}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:17841",
                                     headers={"X-ULT-Token": TOKEN, "Origin": f"chrome-extension://{EXTENSION_ID}"}, timeout=60) as c:
            async def post(path, body):
                r = await c.post(path, json=body)
                if r.status_code >= 400:
                    raise SystemExit(f"{path}: {r.status_code} {r.text[:400]}")
                return r.json()
            prog = await post("/api/os/university/e/program", {"title": "ÖRNEK Mekatronik Mühendisliği (demo)", "start_year": 2024,
                                                              "total_ects_required": 240})
            out["courses"] = (await post("/api/os/university/import-csv", {"kind": "course", "csv": (T / "universite_dersler.csv").read_text(),
                                                                         "parent": {"program_id": prog["id"]}}))["imported"]
            parsed = await post("/api/os/university/transcript/parse", {"text": (T / "transkript_ornek.txt").read_text()})
            rows = [{"code": r["code"], "title": r["title"], "ects": r["ects"], "credits": r["credits"], "letter": r["letter"], "status": r["status"],
                     "term_year": (r["term"] or {}).get("year"), "term_season": (r["term"] or {}).get("season")} for r in parsed["rows"]]
            out["transcript_rows"] = (await post("/api/os/university/transcript/commit", {"program_id": prog["id"], "rows": rows,
                                                                                         "source": "ÖRNEK transkript"}))["created"]["attempts"]
            out["hardware"] = (await post("/api/os/hardware/import.csv", {"csv": (T / "donanim_envanteri.csv").read_text()}))["imported"]
            proj = await post("/api/os/projects/e/project", {"title": "ÖRNEK Tarım robotu (demo)", "kind": "robot"})
            for kind, f in (("requirement", "proje_gereksinimleri.csv"), ("risk", "risk_kaydi.csv"), ("bom", "bom.csv")):
                out[kind] = (await post("/api/os/projects/import-csv", {"kind": kind, "csv": (T / f).read_text(), "parent": {"project_id": proj["id"]}}))["imported"]
            out["competencies"] = (await post("/api/os/career/import-csv", {"kind": "selfassessment", "csv": (T / "yetkinlikler.csv").read_text()}))["imported"]
            out["papers"] = (await post("/api/os/research/import-csv", {"kind": "paper", "csv": (T / "arastirma_makaleleri.csv").read_text()}))["imported"]
    return out


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    target = Path(sys.argv[1]).resolve()
    if "demo" not in target.name.lower():
        raise SystemExit("Hedef veritabanı adında 'demo' geçmeli (gerçek veritabanına demo verisi yazılmaz).")
    if target.exists():
        raise SystemExit(f"{target} zaten var; yeniden yüklemek için önce silin (yalnızca demo dosyası).")
    print(asyncio.run(load(target)))
    print(f"Demo veritabanı hazır: {target}\nGöz atmak için: ./stop.sh && ULT_OS_DB_PATH={target} ./start.sh")


if __name__ == "__main__":
    main()
