"""Compare lab answers with hand-written reference answers (backend/modules/mathlab/problems.json).

Used by tests and benchmarks/math_eval.py only (trusted, repository-owned data):
the SYSTEM's own output text is read back with sympify; references are parsed
with the safe parser. Never wire this into an API endpoint."""
from __future__ import annotations

import sympy as sp

from .engine import Builder, sample_equal, zero
from .parser import parse


def _ref(text: str, positive=False, extra_pos: tuple[str, ...] = ()):
    b = Builder()
    e = b.build(parse(text))
    if positive or extra_pos:
        e = e.subs({s: sp.Symbol(s.name, positive=True) for s in e.free_symbols if positive or s.name in extra_pos})
    return e


def _sys(text: str, positive=False, extra_pos: tuple[str, ...] = ()):
    e = sp.sympify(text)  # repository/system output only
    rep = {}
    for s in e.free_symbols:
        if isinstance(s, sp.Symbol):
            rep[s] = sp.Symbol(s.name, positive=True) if (positive or s.name in extra_pos) else sp.Symbol(s.name, real=True)
    return e.subs(rep)


def _eq(a, b, positive=False) -> bool:
    if zero(a - b):
        return True
    free = list(a.free_symbols | b.free_symbols)
    if not free:
        try:
            return abs(complex(sp.N(a - b))) < 1e-9
        except TypeError:
            return False
    return sample_equal(a, b, free, positive=positive)[0]


def check(problem: dict, result: dict) -> tuple[bool, str]:
    ex = problem["expect"]
    kind = ex["kind"]
    pos = bool(ex.get("positive"))
    try:
        if kind == "expr":
            sym = ex.get("sym")
            got = _sys(result["result"]["text"], pos, (sym,) if sym else ())
            return _eq(got, _ref(ex["value"], pos, (sym,) if sym else ()), pos), result["result"]["text"]
        if kind == "expr_t":
            got = _sys(result["result"]["text"], extra_pos=("t",)).subs(sp.Heaviside(sp.Symbol("t", positive=True)), 1)
            return _eq(got, _ref(ex["value"], extra_pos=("t",)), True), result["result"]["text"]
        if kind == "antiderivative":
            got = _sys(result["result"]["text"], pos)
            ref = _ref(ex["value"], pos)
            var = next(iter(ref.free_symbols))
            d = sp.diff(got - ref, var)
            return _eq(d, sp.Integer(0), pos), result["result"]["text"]
        if kind == "solutions":
            got = sorted(float(sp.N(_sys(s[ex["var"]]["text"]))) for s in result["solutions"])
            want = sorted(float(sp.N(_ref(v))) for v in ex["value"])
            return len(got) == len(want) and all(abs(a - b) < 1e-9 for a, b in zip(got, want)), str(got)
        if kind == "system":
            s = result["solutions"][0] if result["solutions"] else {}
            ok = all(k in s and _eq(_sys(s[k]["text"]), _ref(v)) for k, v in ex["value"].items())
            return ok and len(result["solutions"]) == 1, str({k: v["text"] for k, v in s.items()})
        if kind == "ode":
            sol = _sys(result["solutions"][0]["text"]) if result["solutions"] else None
            if sol is None:
                return False, "çözüm yok"
            rhs = sol.rhs if isinstance(sol, sp.Equality) else sol
            x = sp.Symbol("x", real=True)
            rhs = rhs.subs({s: x for s in rhs.free_symbols if s.name == "x"})
            ref = _ref(ex["value"])
            lo, hi = ex.get("lo"), ex.get("hi")
            if lo is not None:
                import random
                r = random.Random(1)
                pts = [r.uniform(lo, hi) for _ in range(10)]
                ok = all(abs(complex(sp.N(rhs.subs(x, p))) - complex(sp.N(ref.subs(x, p)))) < 1e-8 for p in pts)
                return ok, str(rhs)
            return _eq(rhs, ref), str(rhs)
        if kind == "field":
            return _eq(_sys(result[ex["field"]]["text"]), _ref(ex["value"])), result[ex["field"]]["text"]
        if kind == "int":
            return result[ex["field"]] == ex["value"], str(result[ex["field"]])
        if kind == "matrix":
            got = sp.Matrix(_sys(result[ex["field"]]["text"]))
            want = sp.Matrix([[_ref(c) for c in row] for row in ex["value"]])
            return got.shape == want.shape and all(_eq(a, b) for a, b in zip(got, want)), result[ex["field"]]["text"]
        if kind == "vector":
            got = sp.Matrix(_sys(result["solve"][0]["text"]))
            want = [_ref(c) for c in ex["value"]]
            return len(got) == len(want) and all(_eq(a, b) for a, b in zip(got, want)), result["solve"][0]["text"]
        if kind == "eigen":
            got = sorted(float(sp.N(_sys(e["value"]["text"]))) for e in result["eigen"] for _ in range(e["multiplicity"]))
            want = sorted(float(sp.N(_ref(v))) for v in ex["value"])
            return got == want, str(got)
        if kind == "critical":
            for c in result.get("critical_points", []):
                pt = {k: _sys(v["text"]) for k, v in c["point"].items()}
                if all(k in pt and _eq(pt[k], _ref(v)) for k, v in ex["value"].items()) and c["kind"] == ex["type"]:
                    return True, str({k: str(v) for k, v in pt.items()})
            return False, str(result.get("critical_points"))[:200]
    except Exception as e:  # noqa: BLE001
        return False, f"karşılaştırma hatası: {type(e).__name__}: {e}"
    return False, f"bilinmeyen beklenti türü {kind}"
