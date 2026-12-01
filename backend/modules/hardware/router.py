"""Hardware inventory API: /api/os/hardware/... (inventory only — never sends commands to hardware)."""
from __future__ import annotations

import base64
import binascii
import csv
import io

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from pydantic import Field

from ...core.bootstrap import actor
from ...core.entities import EntityError
from ...core.models import Base
from ...knowledge import pdf_to_text
from ..mathlab import eng
from . import robotcalc
from .spec import CATEGORY_TR, M

CSV_FIELDS = ["title", "category", "manufacturer", "model", "quantity", "voltage_min_v", "voltage_max_v", "logic_v", "current_a",
              "interfaces", "weight_g", "unit_cost", "currency", "status", "location", "datasheet", "projects", "known_issues"]


class CalcIn(Base):
    inputs: dict = Field(default_factory=dict)


class DatasheetIn(Base):
    item_id: int
    file_name: str = Field("datasheet.pdf", max_length=200)
    pdf_base64: str = Field(max_length=8 * 1024 * 1024)


class CsvIn(Base):
    csv: str = Field(max_length=2_000_000)


def router(ctx) -> APIRouter:
    r = APIRouter()

    @r.get("/overview")
    async def overview():
        items = ctx.entities.list(M, "item", limit=10000)
        by_cat, value = {}, {}
        for it in items:
            c = by_cat.setdefault(it["category"], {"label": CATEGORY_TR.get(it["category"], it["category"]), "items": 0, "units": 0})
            c["items"] += 1
            c["units"] += it.get("quantity") or 0
            if it.get("unit_cost") is not None:
                value[it["currency"]] = round(value.get(it["currency"], 0) + it["unit_cost"] * (it.get("quantity") or 0), 2)
        return {"items": len(items), "by_category": by_cat, "inventory_value": value,
                "broken": [i["title"] for i in items if i["status"] == "broken"], "categories": CATEGORY_TR,
                "note": "Para birimleri ayrı toplanır (kur dönüşümü yapılmaz)."}

    @r.get("/calc")
    async def calc_list():
        return {"calculators": robotcalc.TITLES, "note": robotcalc.SAFETY}

    @r.post("/calc/{name}")
    async def calc(name: str, body: CalcIn):
        fn = robotcalc.CALCULATORS.get(name)
        try:
            res = fn(body.inputs) if fn else eng.run(name, body.inputs) if name in ("battery", "power_budget") else None
        except eng.CalcError as e:
            raise EntityError("invalid_calc_input", str(e)) from None
        if res is None:
            raise EntityError("unknown_calculator", f"bilinmeyen hesaplayıcı: {name}", status=404)
        res["note"] = robotcalc.SAFETY
        res["provenance"] = "computed"
        return res

    @r.post("/datasheets")
    async def datasheet(body: DatasheetIn, request: Request):
        """PDF datasheet → V1 knowledge base (FTS-searchable, cited Q&A), linked to the item."""
        item = ctx.entities.get(M, "item", body.item_id)
        try:
            data = base64.b64decode(body.pdf_base64, validate=True)
        except (binascii.Error, ValueError):
            raise EntityError("invalid_pdf", "pdf_base64 geçersiz") from None
        if not data.startswith(b"%PDF-"):
            raise EntityError("invalid_pdf", "PDF değil")
        kn = getattr(ctx.app_state, "knowledge", None)
        if kn is None:
            raise EntityError("no_knowledge", "bilgi motoru yok")
        try:
            text = pdf_to_text(data)
            doc = kn.add_document(f"Veri sayfası: {item['title']} ({body.file_name})"[:200], "pdf", text)
        except FileExistsError as e:
            raise EntityError("duplicate", str(e), status=409) from None
        except (RuntimeError, ValueError) as e:
            raise EntityError("invalid_pdf", str(e)) from None
        upd = ctx.entities.update(M, "item", item["id"], {"datasheet": body.file_name, "datasheet_doc_id": doc["id"]}, actor=actor(request))
        return {"item": upd, "document": doc, "note": "Veri sayfası Bilgi kütüphanesine eklendi; Soru-cevap ve aramada kullanılabilir."}

    @r.get("/export.csv", response_class=PlainTextResponse)
    async def export_csv():
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for it in ctx.entities.list(M, "item", limit=100000):
            w.writerow({**it, "interfaces": ";".join(it.get("interfaces") or []), "projects": ";".join(it.get("projects") or [])})
        return PlainTextResponse(buf.getvalue(), media_type="text/csv; charset=utf-8")

    @r.post("/import.csv")
    async def import_csv(body: CsvIn, request: Request):
        """All rows validated first; then added in one transaction (nothing is overwritten)."""
        rows = list(csv.DictReader(io.StringIO(body.csv)))
        if not rows or len(rows) > 5000:
            raise EntityError("invalid_csv", "1..5000 satır gerekli (başlık satırı: " + ",".join(CSV_FIELDS) + ")")
        payloads, errors = [], []
        num = {"quantity": int, "voltage_min_v": float, "voltage_max_v": float, "logic_v": float, "current_a": float, "weight_g": float,
               "unit_cost": float}
        for n, row in enumerate(rows, start=2):
            p = {}
            for k, v in row.items():
                if k not in CSV_FIELDS or v is None or str(v).strip() == "":
                    continue
                v = str(v).strip()
                try:
                    p[k] = num[k](v.replace(",", ".")) if k in num else [x.strip() for x in v.split(";") if x.strip()] if k in ("interfaces", "projects") else v
                except ValueError:
                    errors.append(f"satır {n}: {k} sayı değil")
            payloads.append((n, p))
        spec = ctx.entities.spec(M, "item")
        for n, p in payloads:
            try:
                spec.model.model_validate(p)
            except Exception as e:  # noqa: BLE001
                errors.append(f"satır {n}: {str(e).splitlines()[0][:160]}")
        if errors:
            raise EntityError("invalid_csv", "CSV doğrulanamadı; hiçbir satır eklenmedi", errors[:20])
        ctx.db.backup("pre-hardware-csv")
        with ctx.db.tx() as con:
            for _, p in payloads:
                ctx.entities.create(M, "item", p, actor=actor(request), provenance="imported", con=con)
        return {"imported": len(payloads)}

    return r
