"""Generic entity engine: validated CRUD, export/import, search index and audit
for the long tail of module records (risks, milestones, inventory items…).

Table convention (written as literal SQL in each module's migrations):
    id INTEGER PRIMARY KEY,
    <ref columns> INTEGER REFERENCES <table>(id) ON DELETE CASCADE|SET NULL,
    title TEXT NOT NULL,
    data TEXT NOT NULL CHECK(json_valid(data)),
    provenance TEXT NOT NULL DEFAULT 'user',
    created_at REAL NOT NULL, updated_at REAL NOT NULL
The Pydantic ``model`` validates the whole record (title, refs and data fields).
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from .db import OsDb

PROVENANCE = ("user", "source", "imported", "model", "computed", "scenario")
PROVENANCE_TR = {
    "user": "Kullanıcı girdisi", "source": "Kaynak belgeli", "imported": "İçe aktarıldı (kontrol edin)",
    "model": "Model önerisi (doğrulanmadı)", "computed": "Deterministik hesap", "scenario": "Senaryo / tahmin (resmi değil)",
}
EXPORT_FORMAT = "ult-os-export/1"


class EntityError(ValueError):
    def __init__(self, code: str, message: str, details: Any = None, status: int = 422):
        super().__init__(message)
        self.code, self.details, self.status = code, details, status


@dataclass
class EntitySpec:
    module: str
    kind: str
    table: str
    model: type[BaseModel]
    refs: dict[str, str] = field(default_factory=dict)  # field -> referenced table (FK column of same name)
    label: str = ""  # Turkish, for the UI
    search_fields: tuple[str, ...] = ()
    order_by: str = "id DESC"
    list_columns: tuple[str, ...] = ()  # data fields shown in Studio tables

    @property
    def ref_fields(self) -> list[str]:
        return list(self.refs)

    def json_schema(self) -> dict:
        return self.model.model_json_schema()


def _clean_errors(e: ValidationError) -> list[dict]:
    return [{"loc": [str(p) for p in err.get("loc", [])], "msg": err.get("msg", "")} for err in e.errors()][:20]


class Entities:
    def __init__(self, db: OsDb, audit=None, events=None, search=None):
        self.db = db
        self.audit = audit
        self.events = events
        self.search = search
        self.specs: dict[tuple[str, str], EntitySpec] = {}

    def register(self, spec: EntitySpec) -> None:
        self.specs[(spec.module, spec.kind)] = spec

    def spec(self, module: str, kind: str) -> EntitySpec:
        s = self.specs.get((module, kind))
        if s is None:
            raise EntityError("unknown_kind", f"unknown entity {module}/{kind}", status=404)
        return s

    def kinds(self, module: str) -> list[EntitySpec]:
        return [s for (m, _), s in self.specs.items() if m == module]

    # ------------------------------------------------------------ helpers
    def _validate(self, spec: EntitySpec, payload: dict) -> BaseModel:
        try:
            return spec.model.model_validate(payload)
        except ValidationError as e:
            raise EntityError("invalid_entity", f"{spec.kind}: validation failed", _clean_errors(e)) from None

    def _split(self, spec: EntitySpec, obj: BaseModel) -> tuple[str, dict, dict]:
        d = obj.model_dump(mode="json")
        title = str(d.pop("title", "") or "").strip()
        if not title:
            raise EntityError("invalid_entity", f"{spec.kind}: title is required")
        refs = {f: d.pop(f, None) for f in spec.ref_fields}
        return title, refs, d

    def _row(self, spec: EntitySpec, r: dict) -> dict:
        data = json.loads(r["data"])
        out = {"id": r["id"], "title": r["title"], **{f: r[f] for f in spec.ref_fields}, **data,
               "provenance": r["provenance"], "created_at": r["created_at"], "updated_at": r["updated_at"]}
        return out

    def _search_body(self, spec: EntitySpec, data: dict) -> str:
        parts = []
        for f in spec.search_fields:
            v = data.get(f)
            if isinstance(v, list):
                parts.extend(str(x) for x in v)
            elif v is not None:
                parts.append(str(v))
        return " \n".join(parts)

    def _fk_error(self, e: sqlite3.IntegrityError, spec: EntitySpec) -> EntityError:
        if "FOREIGN KEY" in str(e):
            return EntityError("invalid_reference", f"{spec.kind}: a referenced record does not exist "
                                                    f"({', '.join(spec.ref_fields) or '-'})")
        return EntityError("integrity_error", f"{spec.kind}: {e}")

    # --------------------------------------------------------------- CRUD
    def create(self, module: str, kind: str, payload: dict, *, actor: str = "system", provenance: str | None = None,
               con=None) -> dict:
        spec = self.spec(module, kind)
        prov = provenance or payload.get("provenance") or "user"
        obj = self._validate(spec, {k: v for k, v in payload.items() if k != "provenance"})
        title, refs, data = self._split(spec, obj)
        if prov not in PROVENANCE:
            raise EntityError("invalid_provenance", f"provenance must be one of {PROVENANCE}")
        now = time.time()
        cols = ["title", "data", "provenance", "created_at", "updated_at", *refs]
        vals = [title, json.dumps(data, ensure_ascii=False), prov, now, now, *refs.values()]

        def write(c):
            cur = c.execute(f"INSERT INTO {spec.table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
            eid = cur.lastrowid
            if self.search is not None:
                self.search.put(c, module, kind, eid, title, self._search_body(spec, data))
            return eid
        try:
            if con is not None:
                eid = write(con)
            else:
                with self.db.tx() as c:
                    eid = write(c)
        except sqlite3.IntegrityError as e:
            raise self._fk_error(e, spec) from None
        if self.audit is not None:
            self.audit.record(actor, module, "create", kind, eid, title)
        if self.events is not None and con is None:
            self.events.publish(f"{module}.{kind}.created", {"id": eid, "title": title[:120]}, module=module)
        return self.get(module, kind, eid) if con is None else {"id": eid}

    def get(self, module: str, kind: str, eid: int) -> dict:
        spec = self.spec(module, kind)
        r = self.db.q1(f"SELECT * FROM {spec.table} WHERE id=?", (eid,))
        if r is None:
            raise EntityError("not_found", f"{kind} {eid} not found", status=404)
        return self._row(spec, r)

    def list(self, module: str, kind: str, *, filters: dict | None = None, limit: int = 500, offset: int = 0) -> list[dict]:
        spec = self.spec(module, kind)
        sql, args = f"SELECT * FROM {spec.table} WHERE 1=1", []
        for f, v in (filters or {}).items():
            if f in spec.ref_fields:
                if v is None:
                    sql += f" AND {f} IS NULL"
                else:
                    sql += f" AND {f}=?"
                    args.append(v)
            elif f == "provenance":
                sql += " AND provenance=?"
                args.append(v)
            else:
                raise EntityError("invalid_filter", f"cannot filter {kind} by {f}")
        sql += f" ORDER BY {spec.order_by} LIMIT ? OFFSET ?"
        return [self._row(spec, r) for r in self.db.q(sql, (*args, max(1, min(limit, 5000)), max(0, offset)))]

    def count(self, module: str, kind: str) -> int:
        return self.db.scalar(f"SELECT COUNT(*) FROM {self.spec(module, kind).table}") or 0

    def update(self, module: str, kind: str, eid: int, patch: dict, *, actor: str = "system") -> dict:
        spec = self.spec(module, kind)
        current = self.get(module, kind, eid)
        skip = ("id", "created_at", "updated_at", "provenance")
        merged = {k: v for k, v in current.items() if k not in skip}
        merged.update({k: v for k, v in patch.items() if k not in skip})
        obj = self._validate(spec, merged)
        title, refs, data = self._split(spec, obj)
        prov = patch.get("provenance") or current.get("provenance") or "user"
        if prov not in PROVENANCE:
            raise EntityError("invalid_provenance", f"provenance must be one of {PROVENANCE}")
        sets = ["title=?", "data=?", "provenance=?", "updated_at=?", *[f"{f}=?" for f in refs]]
        vals = [title, json.dumps(data, ensure_ascii=False), prov, time.time(), *refs.values(), eid]
        try:
            with self.db.tx() as c:
                c.execute(f"UPDATE {spec.table} SET {','.join(sets)} WHERE id=?", vals)
                if self.search is not None:
                    self.search.put(c, module, kind, eid, title, self._search_body(spec, data))
        except sqlite3.IntegrityError as e:
            raise self._fk_error(e, spec) from None
        if self.audit is not None:
            self.audit.record(actor, module, "update", kind, eid, title)
        if self.events is not None:
            self.events.publish(f"{module}.{kind}.updated", {"id": eid, "title": title[:120]}, module=module)
        return self.get(module, kind, eid)

    def delete(self, module: str, kind: str, eid: int, *, actor: str = "system") -> bool:
        spec = self.spec(module, kind)
        cur = self.get(module, kind, eid)
        with self.db.tx() as c:
            c.execute(f"DELETE FROM {spec.table} WHERE id=?", (eid,))
            if self.search is not None:
                self.search.remove(c, module, kind, eid)
                # children removed by ON DELETE CASCADE lose their index rows too
                for child in self.specs.values():
                    if child.module == module and spec.table in child.refs.values():
                        c.execute(f"DELETE FROM search_fts WHERE module=? AND kind=? AND entity_id NOT IN "
                                  f"(SELECT id FROM {child.table})", (module, child.kind))
        if self.audit is not None:
            self.audit.record(actor, module, "delete", kind, eid, cur["title"])
        if self.events is not None:
            self.events.publish(f"{module}.{kind}.deleted", {"id": eid}, module=module)
        return True

    # ------------------------------------------------------ export/import
    def export(self, module: str, schema_version: int | None = None) -> dict:
        out = {"format": EXPORT_FORMAT, "module": module, "schema_version": schema_version,
               "exported_at": time.time(), "entities": {}}
        for spec in self.kinds(module):
            rows = self.db.q(f"SELECT * FROM {spec.table} ORDER BY id")
            out["entities"][spec.kind] = [self._row(spec, r) for r in rows]
        return out

    def import_(self, module: str, doc: dict, *, actor: str = "system") -> dict:
        """Add the records of an export (ids are remapped; nothing is overwritten).
        Everything is validated first; one transaction, all or nothing."""
        if not isinstance(doc, dict) or doc.get("format") != EXPORT_FORMAT or doc.get("module") != module:
            raise EntityError("invalid_import", f"expected a {EXPORT_FORMAT} export of module {module}")
        ents = doc.get("entities") or {}
        if not isinstance(ents, dict):
            raise EntityError("invalid_import", "entities must be an object")
        specs = {s.kind: s for s in self.kinds(module)}
        unknown = [k for k in ents if k not in specs]
        if unknown:
            raise EntityError("invalid_import", f"unknown kinds: {unknown}")
        # dependency order: parents (no refs inside the module) first
        order, seen = [], set()
        tables = {s.table: s.kind for s in specs.values()}

        def visit(kind, stack=()):
            if kind in seen:
                return
            if kind in stack:
                raise EntityError("invalid_import", f"reference cycle at {kind}")
            for t in specs[kind].refs.values():
                if t in tables and tables[t] != kind:
                    visit(tables[t], (*stack, kind))
            seen.add(kind)
            order.append(kind)
        for k in specs:
            visit(k)
        total = sum(len(v) for v in ents.values() if isinstance(v, list))
        if total > 20000:
            raise EntityError("invalid_import", "too many records (max 20000)")
        # validate everything before writing
        for kind in order:
            for rec in ents.get(kind) or []:
                if not isinstance(rec, dict):
                    raise EntityError("invalid_import", f"{kind}: records must be objects")
                probe = {k: v for k, v in rec.items() if k not in ("id", "created_at", "updated_at", "provenance")}
                for f in specs[kind].ref_fields:
                    probe[f] = None if probe.get(f) is None else 1  # refs are remapped below
                self._validate(specs[kind], probe)
        idmap: dict[str, dict[int, int]] = {}
        counts = {}
        try:
            with self.db.tx() as c:
                for kind in order:
                    spec = specs[kind]
                    idmap[spec.table] = {}
                    for rec in ents.get(kind) or []:
                        payload = {k: v for k, v in rec.items() if k not in ("id", "created_at", "updated_at")}
                        for f, table in spec.refs.items():
                            old = payload.get(f)
                            if old is None:
                                continue
                            if table in idmap and old in idmap[table]:
                                payload[f] = idmap[table][old]
                            elif table in tables:
                                raise EntityError("invalid_import", f"{kind}.{f}={old} refers to a record missing from the file")
                        prov = payload.pop("provenance", None) or "imported"
                        new = self.create(module, kind, payload, actor=actor, provenance=prov, con=c)
                        if isinstance(rec.get("id"), int):
                            idmap[spec.table][rec["id"]] = new["id"]
                        counts[kind] = counts.get(kind, 0) + 1
        except sqlite3.IntegrityError as e:
            raise EntityError("invalid_import", f"integrity error: {e}") from None
        if self.events is not None:
            self.events.publish(f"{module}.imported", {"counts": counts}, module=module)
        return {"imported": counts}
