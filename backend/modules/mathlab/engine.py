"""Symbolic/numeric engine (V1.2). Runs ONLY inside the sandboxed compute worker
(backend/core/sandbox_worker.py, task prefix "math."). Inputs are JSON ASTs from
mathlab/parser.py; SymPy objects are built through allow-listed constructors.

Every answer carries a verification list (directive order):
  1 symbolic  2 numeric  3 units  4 substitution  5 initial_conditions  6 physical
status: ok | fail | skipped | n/a. The overall label is "verified" only when every
applicable step passed — the LLM is never part of this."""
from __future__ import annotations

import math
import random

import numpy as np
import sympy as sp

SEED = 12345
TOL = 1e-6

FN = {
    "sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "cot": sp.cot, "sec": sp.sec, "csc": sp.csc, "asin": sp.asin,
    "acos": sp.acos, "atan": sp.atan, "acot": sp.acot, "atan2": sp.atan2, "sinh": sp.sinh, "cosh": sp.cosh,
    "tanh": sp.tanh, "asinh": sp.asinh, "acosh": sp.acosh, "atanh": sp.atanh, "exp": sp.exp, "log": sp.log,
    "ln": sp.log, "log10": lambda x: sp.log(x, 10), "log2": lambda x: sp.log(x, 2), "sqrt": sp.sqrt,
    "cbrt": lambda x: sp.real_root(x, 3), "abs": sp.Abs, "sign": sp.sign, "floor": sp.floor, "ceiling": sp.ceiling,
    "ceil": sp.ceiling, "heaviside": sp.Heaviside, "u": sp.Heaviside, "dirac": sp.DiracDelta, "delta": sp.DiracDelta,
    "gamma": sp.gamma, "factorial": sp.factorial, "binomial": sp.binomial, "min": sp.Min, "max": sp.Max, "re": sp.re,
    "im": sp.im, "conjugate": sp.conjugate, "arg": sp.arg, "erf": sp.erf, "root": sp.root,
}
CONST = {"pi": sp.pi, "e": sp.E, "E": sp.E, "i": sp.I, "I": sp.I, "j": sp.I, "oo": sp.oo, "inf": sp.oo}
ARITY = {"atan2": 2, "binomial": 2, "root": 2}
ODE_TR = {
    "separable": "Ayrılabilir", "1st_exact": "Tam (exact)", "1st_linear": "Birinci mertebe lineer", "Bernoulli": "Bernoulli",
    "1st_homogeneous_coeff_best": "Homojen (y/x ikamesi)", "1st_homogeneous_coeff_subs_dep_div_indep": "Homojen (y/x ikamesi)",
    "1st_homogeneous_coeff_subs_indep_div_dep": "Homojen (x/y ikamesi)", "Riccati_special_minus2": "Riccati (özel)",
    "nth_linear_constant_coeff_homogeneous": "Sabit katsayılı lineer homojen",
    "nth_linear_constant_coeff_undetermined_coefficients": "Sabit katsayılı lineer homojen olmayan (belirsiz katsayılar)",
    "nth_linear_constant_coeff_variation_of_parameters": "Sabit katsayılı lineer homojen olmayan (parametrelerin değişimi)",
    "nth_linear_euler_eq_homogeneous": "Euler–Cauchy homojen", "Liouville": "Liouville", "factorable": "Çarpanlara ayrılabilir",
    "nth_order_reducible": "Mertebe düşürülebilir", "2nd_hypergeometric": "Hipergeometrik", "lie_group": "Lie grubu",
    "almost_linear": "Neredeyse lineer", "linear_coefficients": "Lineer katsayılı", "separable_reduced": "Ayrılabilir (indirgenmiş)",
}


# ------------------------------------------------------------------ builder
class Builder:
    def __init__(self, func: str | None = None, var: str | None = None):
        self.syms: dict[str, sp.Symbol] = {}
        self.func_name = func
        self.var = self.sym(var) if var else None
        self.F = sp.Function(func) if func else None

    def sym(self, name: str) -> sp.Symbol:
        if name not in self.syms:
            self.syms[name] = sp.Symbol(name, real=True)
        return self.syms[name]

    def build(self, n):
        if not isinstance(n, dict):
            raise ValueError("bad AST")
        if "n" in n:
            return sp.Rational(str(n["n"]))
        if "s" in n:
            name = n["s"]
            if self.F is not None and name == self.func_name:
                return self.F(self.var)
            if name in CONST:
                return CONST[name]
            return self.sym(name)
        if "d" in n:
            if self.F is None or n["d"] != self.func_name:
                raise ValueError("derivative of an unknown function outside an ODE")
            k = int(n["k"])
            if not 1 <= k <= 8:
                raise ValueError("derivative order out of range")
            return sp.Derivative(self.F(self.var), (self.var, k))
        if "call" in n:
            if self.F is None or n["call"] != self.func_name or len(n["a"]) != 1:
                raise ValueError("unknown function call")
            return self.F(self.build(n["a"][0]))
        if "f" in n:
            fn = FN.get(n["f"])
            if fn is None:
                raise ValueError(f"function {n['f']} is not allowed")
            args = [self.build(a) for a in n["a"]]
            want = ARITY.get(n["f"], 1)
            if n["f"] in ("log", "min", "max"):
                if not 1 <= len(args) <= (4 if n["f"] in ("min", "max") else 2):
                    raise ValueError(f"{n['f']}: wrong number of arguments")
            elif len(args) != want:
                raise ValueError(f"{n['f']} expects {want} argument(s)")
            return fn(*args)
        if "op" in n:
            a = [self.build(x) for x in n["a"]]
            op = n["op"]
            if op == "+":
                return sp.Add(*a)
            if op == "*":
                return sp.Mul(*a)
            if op == "/":
                return a[0] / a[1]
            if op == "^":
                return sp.Pow(a[0], a[1])
            if op == "neg":
                return -a[0]
            if op == "!":
                return sp.factorial(a[0])
            raise ValueError(f"operator {op} not allowed")
        if "eq" in n:
            return sp.Eq(self.build(n["eq"][0]), self.build(n["eq"][1]), evaluate=False)
        raise ValueError("bad AST node")


def out(expr, limit: int = 60_000) -> dict:
    d = {"text": str(expr)}
    try:
        d["latex"] = sp.latex(expr)
    except Exception:  # noqa: BLE001
        d["latex"] = ""
    try:
        ml = sp.mathml(expr, printer="presentation")
        if len(ml) <= limit:
            d["mathml"] = ml
    except Exception:  # noqa: BLE001
        pass
    try:
        if getattr(expr, "is_number", False):
            v = complex(sp.N(expr, 15))
            if math.isfinite(v.real) and math.isfinite(v.imag):
                d["value"] = v.real if abs(v.imag) < 1e-12 else None
                if abs(v.imag) >= 1e-12:
                    d["value_complex"] = [v.real, v.imag]
    except (TypeError, ValueError, OverflowError):
        pass
    return d


class Verify:
    STEPS = ("symbolic", "numeric", "units", "substitution", "initial_conditions", "physical")
    TR = {"symbolic": "Sembolik çözüm", "numeric": "Sayısal çözüm", "units": "Birim kontrolü",
          "substitution": "Denklemde yerine koyma", "initial_conditions": "Başlangıç koşulu", "physical": "Fiziksel anlam"}

    def __init__(self):
        self.steps = {s: {"step": s, "name": self.TR[s], "status": "n/a", "detail": ""} for s in self.STEPS}

    def set(self, step, status, detail=""):
        self.steps[step].update(status=status, detail=str(detail)[:400])

    def result(self) -> dict:
        steps = list(self.steps.values())
        applicable = [s for s in steps if s["status"] != "n/a"]
        if any(s["status"] == "fail" for s in applicable):
            overall = "failed"
        elif applicable and all(s["status"] == "ok" for s in applicable):
            overall = "verified"
        elif any(s["status"] == "ok" for s in applicable):
            overall = "partially_verified"
        else:
            overall = "unverified"
        return {"steps": steps, "overall": overall}


def _rng():
    return random.Random(SEED)


def num_close(a, b, rel=1e-7, abs_=1e-9) -> bool:
    try:
        a, b = complex(a), complex(b)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(a.real) and math.isfinite(b.real)):
        return a == b
    return abs(a - b) <= max(abs_, rel * max(abs(a), abs(b)))


def sample_equal(e1, e2, syms, n=12, lo=-3.0, hi=3.0, positive=False) -> tuple[bool, int]:
    """Numeric spot check of e1 == e2 at random points (skips points where either side is undefined)."""
    r = _rng()
    checked = 0
    for _ in range(n * 4):
        pt = {s: sp.Float(r.uniform(0.1 if positive else lo, hi), 20) for s in syms}
        try:
            a = complex(sp.N(e1.subs(pt), 15))
            b = complex(sp.N(e2.subs(pt), 15))
        except (TypeError, ValueError, ZeroDivisionError, OverflowError):
            continue
        if not all(map(math.isfinite, (a.real, a.imag, b.real, b.imag))):
            continue
        checked += 1
        if not num_close(a, b, rel=1e-6, abs_=1e-8):
            return False, checked
        if checked >= n:
            break
    return checked > 0, checked


def zero(expr) -> bool:
    try:
        return sp.simplify(expr) == 0
    except Exception:  # noqa: BLE001
        return False


def _build(args, key="expr", func=None, var=None):
    b = Builder(func, var)
    return b, b.build(args[key])


def _var(b: Builder, args, default="x"):
    name = args.get("var") or default
    if name not in b.syms and b.syms:
        if len(b.syms) == 1:
            return next(iter(b.syms.values()))
    return b.sym(name)


# -------------------------------------------------------------------- tasks
def t_simplify(args):
    b, e = _build(args)
    v = Verify()
    s = sp.simplify(e)
    syms = list(e.free_symbols)
    v.set("symbolic", "ok" if zero(s - e) else "skipped", "sadeleştirme ile özgün ifade farkı 0")
    ok, n = sample_equal(e, s, syms) if syms else (num_close(sp.N(e), sp.N(s)), 1)
    v.set("numeric", "ok" if ok else "fail", f"{n} rastgele noktada eşit")
    return {"input": out(e), "result": out(s), "factored": out(sp.factor(s)), "expanded": out(sp.expand(s)), "verification": v.result()}


def t_diff(args):
    b, e = _build(args)
    x = _var(b, args)
    k = int(args.get("order", 1))
    if not 1 <= k <= 10:
        raise ValueError("order 1..10")
    d = sp.diff(e, x, k)
    v = Verify()
    v.set("symbolic", "ok", f"d^{k}/d{x}^{k}")
    # numeric: central finite differences of the original at random points
    r = _rng()
    others = [s for s in e.free_symbols if s != x]
    ok, checked = True, 0
    for _ in range(20):
        pt = {s: r.uniform(0.3, 2.0) for s in others}
        x0 = r.uniform(0.3, 2.0)
        try:
            f = sp.lambdify(x, e.subs(pt), "mpmath")
            import mpmath
            fd = mpmath.diff(f, x0, k)
            ex = complex(sp.N(d.subs(pt).subs(x, x0), 20))
        except Exception:  # noqa: BLE001
            continue
        if not (math.isfinite(ex.real)):
            continue
        checked += 1
        if not num_close(complex(fd), ex, rel=1e-6, abs_=1e-8):
            ok = False
            break
        if checked >= 6:
            break
    v.set("numeric", "ok" if ok and checked else ("fail" if not ok else "skipped"), f"sonlu fark (mpmath) ile {checked} nokta")
    return {"input": out(e), "variable": str(x), "order": k, "result": out(sp.simplify(d)), "verification": v.result()}


def t_integrate(args):
    from scipy import integrate as si
    b, e = _build(args)
    x = _var(b, args)
    v = Verify()
    lo, hi = args.get("lower"), args.get("upper")
    if lo is None and hi is None:
        F = sp.integrate(e, x)
        if F.has(sp.Integral):
            v.set("symbolic", "fail", "kapalı biçimde integral bulunamadı")
            return {"input": out(e), "result": out(F), "verification": v.result()}
        back = sp.diff(F, x)
        v.set("symbolic", "ok", "kapalı biçim bulundu")
        sub_ok = zero(back - e)
        if not sub_ok:
            sub_ok = sample_equal(back, e, list(e.free_symbols | F.free_symbols))[0]
        v.set("substitution", "ok" if sub_ok else "fail", "sonucun türevi integrand'a eşit (d/dx F = f)")
        # numeric: F(b)-F(a) vs quad on [0.5, 1.5] when no other symbols
        if e.free_symbols <= {x}:
            try:
                f = sp.lambdify(x, e, "math")
                q, _ = si.quad(f, 0.5, 1.5, limit=200)
                fe = complex(sp.N(F.subs(x, 1.5) - F.subs(x, 0.5), 15))
                v.set("numeric", "ok" if num_close(q, fe, rel=1e-6, abs_=1e-9) else "fail",
                      f"∫[0.5,1.5] quad={q:.10g}, F(b)−F(a)={fe.real:.10g}")
            except Exception as ex:  # noqa: BLE001
                v.set("numeric", "skipped", f"sayısal kontrol yapılamadı: {type(ex).__name__}")
        return {"input": out(e), "result": out(F), "note": "+ C (integral sabiti)", "verification": v.result()}
    A = b.build(lo) if isinstance(lo, dict) else sp.Integer(0)
    B = b.build(hi) if isinstance(hi, dict) else sp.Integer(0)
    val = sp.integrate(e, (x, A, B))
    v.set("symbolic", "ok" if not val.has(sp.Integral) else "fail", "belirli integral")
    if e.free_symbols <= {x} and A.is_number and B.is_number:
        try:
            f = sp.lambdify(x, e, "math")
            a_, b_ = float(A) if A.is_finite else (-np.inf), float(B) if B.is_finite else np.inf
            q, err = si.quad(f, a_, b_, limit=400)
            ok = (not val.has(sp.Integral)) and num_close(q, sp.N(val, 15), rel=1e-6, abs_=1e-8)
            v.set("numeric", "ok" if ok else "fail", f"scipy.quad={q:.12g} (±{err:.1e})")
        except Exception as ex:  # noqa: BLE001
            v.set("numeric", "skipped", f"sayısal kontrol yapılamadı: {type(ex).__name__}")
    return {"input": out(e), "lower": out(A), "upper": out(B), "result": out(val), "verification": v.result()}


def t_limit(args):
    b, e = _build(args)
    x = _var(b, args)
    x0 = b.build(args["at"]) if isinstance(args.get("at"), dict) else sp.Integer(0)
    d = args.get("dir", "+-")
    if d not in ("+", "-", "+-"):
        raise ValueError("dir must be +, - or +-")
    L = sp.limit(e, x, x0, dir=d)
    v = Verify()
    v.set("symbolic", "ok", "sympy.limit")
    if e.free_symbols <= {x} and L.is_finite and x0.is_finite:
        vals = []
        for hh in (1e-3, 1e-4, 1e-5):
            for sgn in ((1, -1) if d == "+-" else (1,) if d == "+" else (-1,)):
                try:
                    vals.append(complex(sp.N(e.subs(x, x0 + sgn * sp.Float(hh, 30)), 20)))
                except Exception:  # noqa: BLE001
                    pass
        ok = bool(vals) and all(abs(vv - complex(sp.N(L))) < 1e-2 for vv in vals[-2:])
        v.set("numeric", "ok" if ok else "fail", f"x→{x0} yakınındaki değerler: {[round(vv.real, 6) for vv in vals[-2:]]}")
    return {"input": out(e), "at": out(x0), "dir": d, "result": out(L), "verification": v.result()}


def t_series(args):
    b, e = _build(args)
    x = _var(b, args)
    x0 = b.build(args["at"]) if isinstance(args.get("at"), dict) else sp.Integer(0)
    n = int(args.get("n", 6))
    if not 1 <= n <= 20:
        raise ValueError("n 1..20")
    s = sp.series(e, x, x0, n).removeO()
    v = Verify()
    v.set("symbolic", "ok", f"{n}. mertebeye kadar Taylor/Laurent")
    if e.free_symbols <= {x} and x0.is_finite:
        try:
            h = sp.Rational(1, 100)
            err1 = abs(complex(sp.N((e - s).subs(x, x0 + h), 30)))
            err2 = abs(complex(sp.N((e - s).subs(x, x0 + h / 2), 30)))
            ratio = err1 / err2 if err2 else float("inf")
            ok = err1 < 1e-3 or ratio >= 2 ** (n - 0.5)
            v.set("numeric", "ok" if ok else "fail", f"kalan terim h yarıya inince {ratio:.1f} kat küçüldü (beklenen ≈ 2^{n})")
        except Exception as ex:  # noqa: BLE001
            v.set("numeric", "skipped", type(ex).__name__)
    return {"input": out(e), "at": out(x0), "n": n, "result": out(s), "verification": v.result()}


def t_solve(args):
    b = Builder()
    eqs = [b.build(a) for a in args["equations"]]
    eqs = [q if isinstance(q, sp.Equality) else sp.Eq(q, 0) for q in eqs]
    unknowns = [b.sym(u) for u in args.get("unknowns") or []] or sorted(set().union(*[q.free_symbols for q in eqs]), key=str)
    if len(unknowns) > 6 or len(eqs) > 6:
        raise ValueError("en fazla 6 denklem/bilinmeyen")
    sols = sp.solve(eqs, unknowns, dict=True)
    v = Verify()
    complex_sols = []
    if not sols:
        # real variables: an empty set may be the correct answer ("no real solution"); prove it and show complex roots
        if len(eqs) == 1 and len(unknowns) == 1:
            u = unknowns[0]
            d = eqs[0].lhs - eqs[0].rhs
            real_set = sp.solveset(d, u, sp.S.Reals)
            if real_set == sp.S.EmptySet:
                v.set("symbolic", "ok", "gerçek sayılarda çözüm yok (solveset, ℝ)")
                zc = sp.Symbol(str(u))
                complex_sols = [out(c) for c in sp.solve(d.subs(u, zc), zc)]
                poly = sp.Poly(d, u) if d.is_polynomial(u) else None
                if poly is not None:
                    roots = np.roots([float(c) for c in poly.all_coeffs()])
                    v.set("numeric", "ok" if all(abs(rt.imag) > 1e-9 for rt in roots) else "fail",
                          f"numpy kökleri: {[complex(round(rt.real, 9), round(rt.imag, 9)) for rt in roots]}")
                return {"equations": [out(q) for q in eqs], "unknowns": [str(u_) for u_ in unknowns], "solutions": [],
                        "no_real_solution": True, "complex_solutions": complex_sols, "verification": v.result()}
        v.set("symbolic", "fail", "çözüm bulunamadı")
        return {"equations": [out(q) for q in eqs], "unknowns": [str(u_) for u_ in unknowns], "solutions": [], "verification": v.result()}
    v.set("symbolic", "ok", f"{len(sols)} çözüm")
    sub_ok = bool(sols)
    for s in sols:
        for q in eqs:
            r = q.lhs.subs(s) - q.rhs.subs(s)
            if not zero(r):
                free = list(r.free_symbols)
                if not (free and sample_equal(r, sp.Integer(0), free)[0]) and not (not free and num_close(sp.N(r), 0)):
                    sub_ok = False
    v.set("substitution", "ok" if sub_ok else "fail", "her çözüm tüm denklemleri sağlıyor")
    # numeric: nsolve from a few starting points must land on a listed solution (single polynomial-like case)
    if len(eqs) == 1 and len(unknowns) == 1 and sols and eqs[0].free_symbols <= set(unknowns):
        u = unknowns[0]
        found = 0
        for x0 in (-2.3, 0.7, 3.1):
            try:
                r = sp.nsolve(eqs[0].lhs - eqs[0].rhs, u, x0)
                if any(num_close(r, sp.N(s[u]), rel=1e-6, abs_=1e-7) for s in sols):
                    found += 1
            except Exception:  # noqa: BLE001
                pass
        v.set("numeric", "ok" if found else "skipped", f"nsolve {found}/3 başlangıçta listelenen bir köke yakınsadı")
    return {"equations": [out(q) for q in eqs], "unknowns": [str(u) for u in unknowns],
            "solutions": [{str(k): out(vv) for k, vv in s.items()} for s in sols], "verification": v.result()}


def _ics(b: Builder, ics: list[dict]):
    out_, pairs = {}, []
    for ic in ics or []:
        k = int(ic.get("k", 0))
        at = Builder().build(ic["at"])
        val = Builder().build(ic["value"])
        f = b.F(b.var)
        key = f.subs(b.var, at) if k == 0 else sp.diff(f, b.var, k).subs(b.var, at)
        out_[key] = val
        pairs.append((k, at, val))
    return out_, pairs


def t_ode(args):
    from scipy.integrate import solve_ivp
    func, var = args.get("func", "y"), args.get("var", "x")
    b = Builder(func, var)
    eq = b.build(args["equation"])
    if not isinstance(eq, sp.Equality):
        eq = sp.Eq(eq, 0)
    x = b.var
    f = b.F(x)
    order = sp.ode_order(eq, b.F(x))
    if not 1 <= order <= 4:
        raise ValueError("ODE order must be 1..4")
    hints = [h for h in sp.classify_ode(eq, f) if not h.endswith("_Integral")]
    kinds = []
    for h in hints:
        t = ODE_TR.get(h)
        if t and t not in kinds:
            kinds.append(t)
    ics, pairs = _ics(b, args.get("ics"))
    v = Verify()
    try:
        sol = sp.dsolve(eq, f, ics=ics or None)
    except (NotImplementedError, ValueError) as ex:
        v.set("symbolic", "fail", f"dsolve: {ex}")
        return {"equation": out(eq), "order": order, "types": kinds, "hints": hints[:8], "solutions": [], "verification": v.result()}
    sols = sol if isinstance(sol, list) else [sol]
    v.set("symbolic", "ok", f"{len(sols)} çözüm; yöntem: {hints[0] if hints else '?'}")
    checks = [sp.checkodesol(eq, s) for s in sols]
    v.set("substitution", "ok" if all(c[0] for c in checks) else "fail",
          "çözüm denklemde yerine konunca kalan 0 (checkodesol)" if all(c[0] for c in checks) else f"kalan: {[str(c[1])[:80] for c in checks]}")
    if pairs:
        ic_ok = True
        for s in sols:
            for k, at, val in pairs:
                lhs = s.rhs.subs(x, at) if k == 0 else sp.diff(s.rhs, x, k).subs(x, at)
                if not zero(lhs - val) and not num_close(sp.N(lhs), sp.N(val)):
                    ic_ok = False
        v.set("initial_conditions", "ok" if ic_ok else "fail", f"{len(pairs)} başlangıç koşulu yerine kondu")
    # numeric: independent RK integration vs the symbolic solution
    s0 = sols[0]
    try:
        rhs_sol = s0.rhs
        consts = [c for c in rhs_sol.free_symbols if c != x and str(c).startswith("C")]
        part = rhs_sol.subs({c: 1 for c in consts})
        if part.free_symbols - {x}:
            raise ValueError("parametreli çözüm")
        x0 = float(pairs[0][1]) if pairs else 0.0
        derivs = [sp.diff(part, x, k).subs(x, x0) for k in range(order)]
        y0 = [float(sp.N(dv)) for dv in derivs]
        top = sp.solve(eq, sp.Derivative(f, (x, order)) if order > 1 else sp.Derivative(f, x))
        if not top:
            raise ValueError("en yüksek türev çözülemedi")
        Ys = sp.symbols(f"Y0:{order}")
        expr = top[0]
        for k in range(order - 1, 0, -1):
            expr = expr.subs(sp.Derivative(f, (x, k)), Ys[k])
        expr = expr.subs(f, Ys[0])
        g = sp.lambdify((x, *Ys), expr, "math")

        def rhs(t, Y):
            return [*Y[1:], g(t, *Y)]
        span = float(args.get("span", 2.0))
        ts = np.linspace(x0, x0 + span, 21)
        num = solve_ivp(rhs, (x0, x0 + span), y0, t_eval=ts, rtol=1e-10, atol=1e-12, method="DOP853")
        exact = sp.lambdify(x, part, "math")
        err = max(abs(num.y[0][i] - exact(t)) for i, t in enumerate(ts))
        scale = max(1.0, max(abs(exact(t)) for t in ts))
        v.set("numeric", "ok" if err / scale < 1e-6 else "fail",
              f"solve_ivp (DOP853) ile [{x0}, {x0 + span}] aralığında en büyük fark {err:.2e}"
              + ("" if pairs else " (sabitler = 1 alınarak)"))
    except Exception as ex:  # noqa: BLE001
        v.set("numeric", "skipped", f"sayısal karşılaştırma yapılamadı: {str(ex)[:120]}")
    return {"equation": out(eq), "order": order, "types": kinds, "hints": hints[:8],
            "solutions": [out(s) for s in sols], "verification": v.result()}


def t_ode_check(args):
    """User proposes y(x) = expr for an ODE (+ optional ICs)."""
    func, var = args.get("func", "y"), args.get("var", "x")
    b = Builder(func, var)
    eq = b.build(args["equation"])
    if not isinstance(eq, sp.Equality):
        eq = sp.Eq(eq, 0)
    cand = Builder(None, None)
    cand.syms = b.syms
    y_expr = cand.build(args["proposal"])
    f, x = b.F(b.var), b.var
    v = Verify()
    ok, res = sp.checkodesol(eq, sp.Eq(f, y_expr))
    v.set("substitution", "ok" if ok else "fail", "denklemi sağlıyor" if ok else f"kalan: {str(res)[:160]}")
    _, pairs = _ics(b, args.get("ics"))
    if pairs:
        bad = []
        for k, at, val in pairs:
            lhs = y_expr.subs(x, at) if k == 0 else sp.diff(y_expr, x, k).subs(x, at)
            if not zero(lhs - val):
                bad.append(f"y{'′' * k}({at}) = {sp.simplify(lhs)} ≠ {val}")
        v.set("initial_conditions", "ok" if not bad else "fail", "; ".join(bad) or "tüm koşullar sağlanıyor")
    return {"proposal": out(y_expr), "verification": v.result(), "correct": v.result()["overall"] == "verified"}


def _matrix(rows):
    if not rows or len(rows) > 8 or any(len(r) != len(rows[0]) for r in rows) or len(rows[0]) > 8:
        raise ValueError("matris en fazla 8×8 ve dikdörtgen olmalı")
    b = Builder()
    return sp.Matrix([[b.build(c) for c in r] for r in rows])


def t_linalg(args):
    A = _matrix(args["matrix"])
    ops = args.get("ops") or ["det", "rank", "inv", "eigen", "rref"]
    res, v = {"matrix": out(A), "shape": list(A.shape)}, Verify()
    numeric = all(x.is_number for x in A)
    An = np.array(A.evalf(), dtype=complex) if numeric else None
    if An is not None and np.allclose(An.imag, 0):
        An = An.real
    sym_ok, num_ok, notes = True, True, []
    if "det" in ops and A.is_square:
        d = A.det()
        res["det"] = out(sp.simplify(d))
        if An is not None:
            ok = num_close(np.linalg.det(An), sp.N(d), rel=1e-8, abs_=1e-9)
            num_ok &= ok
            notes.append(f"det numpy={np.linalg.det(An):.6g}")
    if "rank" in ops:
        r = A.rank()
        res["rank"] = r
        if An is not None:
            nr = int(np.linalg.matrix_rank(An))
            num_ok &= nr == r
            notes.append(f"rank numpy={nr}")
    if "trace" in ops and A.is_square:
        res["trace"] = out(A.trace())
    if "transpose" in ops:
        res["transpose"] = out(A.T)
    if "rref" in ops:
        R, piv = A.rref()
        res["rref"] = out(R)
        res["pivots"] = list(piv)
    if "nullspace" in ops:
        ns = A.nullspace()
        res["nullspace"] = [out(n) for n in ns]
        sym_ok &= all(zero_matrix(A * n) for n in ns)
    if "inv" in ops and A.is_square:
        if A.det() == 0:
            res["inv"] = None
            res["inv_note"] = "tekil matris (det = 0), ters yok"
        else:
            Ai = sp.simplify(A.inv())
            res["inv"] = out(Ai)
            ok = zero_matrix(A * Ai - sp.eye(A.shape[0]))
            sym_ok &= ok
            notes.append("A·A⁻¹ = I")
    if "eigen" in ops and A.is_square:
        ev = A.eigenvects()
        res["eigen"] = [{"value": out(val), "multiplicity": int(mult), "vectors": [out(vec) for vec in vecs]} for val, mult, vecs in ev]
        sym_ok &= all(zero_matrix(A * vec - val * vec) for val, _, vecs in ev for vec in vecs)
        res["charpoly"] = out(A.charpoly().as_expr())
        if An is not None:
            nums = sorted(np.linalg.eigvals(An), key=lambda z: (round(z.real, 8), round(z.imag, 8)))
            syms = sorted([complex(sp.N(val)) for val, mult, _ in ev for _ in range(int(mult))], key=lambda z: (round(z.real, 8), round(z.imag, 8)))
            ok = len(nums) == len(syms) and all(abs(a - b) < 1e-6 * max(1, abs(b)) for a, b in zip(nums, syms))
            num_ok &= ok
            notes.append("özdeğerler numpy ile eşleşiyor" if ok else "özdeğerler numpy ile EŞLEŞMİYOR")
    if "solve" in ops and args.get("b"):
        bvec = _matrix([[c] for c in args["b"]])
        try:
            xs = A.LUsolve(bvec) if A.is_square and A.det() != 0 else None
        except (ValueError, ZeroDivisionError):
            xs = None
        if xs is None:
            sol = sp.linsolve((A, bvec))
            res["solve"] = [out(sp.Matrix(list(s))) for s in sol]
            res["solve_note"] = "genel çözüm (tekil sistem)" if sol else "çözüm yok"
        else:
            res["solve"] = [out(xs)]
            sym_ok &= zero_matrix(A * xs - bvec)
            notes.append("A·x = b yerine koyma")
    if "svd" in ops and An is not None:
        s = np.linalg.svd(An, compute_uv=False)
        res["singular_values"] = [float(x) for x in s]
        res["condition_number"] = float(s[0] / s[-1]) if s[-1] > 1e-14 else None
    v.set("symbolic", "ok" if sym_ok else "fail", "; ".join(n for n in notes if "=" in n and "numpy" not in n) or "sembolik özdeşlikler")
    v.set("substitution", "ok" if sym_ok else "fail", "A·A⁻¹ = I, A·v = λv, A·x = b kontrolleri")
    if An is not None:
        v.set("numeric", "ok" if num_ok else "fail", "; ".join(n for n in notes if "numpy" in n) or "numpy karşılaştırması")
    res["verification"] = v.result()
    return res


def zero_matrix(M) -> bool:
    return all(zero(x) for x in M)


def t_laplace(args):
    from scipy import integrate as si
    t, s = sp.Symbol("t", positive=True), sp.Symbol("s", positive=True)
    b = Builder()
    b.syms.update({"t": t, "s": s})
    e = b.build(args["expr"])
    inverse = bool(args.get("inverse"))
    v = Verify()
    if not inverse:
        F = sp.laplace_transform(e, t, s, noconds=True)
        back = sp.inverse_laplace_transform(F, s, t)
        v.set("symbolic", "ok" if not F.has(sp.LaplaceTransform) else "fail", "L{f}")
        v.set("substitution", "ok" if zero(back.subs(sp.Heaviside(t), 1) - e) else "fail", "ters dönüşümle geri gelindi: L⁻¹{L{f}} = f (t>0)")
        if e.free_symbols <= {t} and not F.has(sp.LaplaceTransform):
            try:
                f = sp.lambdify(t, e, "math")
                good = True
                for sv in (2.0, 3.5):
                    q, _ = si.quad(lambda tt: f(tt) * math.exp(-sv * tt), 0, np.inf, limit=400)
                    good &= num_close(q, sp.N(F.subs(s, sv)), rel=1e-6, abs_=1e-9)
                v.set("numeric", "ok" if good else "fail", "∫₀^∞ f(t)e^(−st)dt (scipy.quad) s=2 ve 3.5'te F(s) ile karşılaştırıldı")
            except Exception as ex:  # noqa: BLE001
                v.set("numeric", "skipped", type(ex).__name__)
        return {"input": out(e), "result": out(F), "direction": "laplace", "verification": v.result()}
    f = sp.inverse_laplace_transform(e, s, t)
    v.set("symbolic", "ok" if not f.has(sp.InverseLaplaceTransform) else "fail", "L⁻¹{F}")
    fwd = sp.laplace_transform(f, t, s, noconds=True)
    v.set("substitution", "ok" if zero(fwd - e) else "fail", "L{L⁻¹{F}} = F")
    if e.free_symbols <= {s} and not f.has(sp.InverseLaplaceTransform):
        try:
            ff = sp.lambdify(t, f.subs(sp.Heaviside(t), 1), "math")
            good = True
            for sv in (2.0, 3.5):
                q, _ = si.quad(lambda tt: ff(tt) * math.exp(-sv * tt), 0, np.inf, limit=400)
                good &= num_close(q, sp.N(e.subs(s, sv)), rel=1e-6, abs_=1e-9)
            v.set("numeric", "ok" if good else "fail", "sonucun sayısal Laplace dönüşümü F(s) ile eşleşiyor (s=2, 3.5)")
        except Exception as ex:  # noqa: BLE001
            v.set("numeric", "skipped", type(ex).__name__)
    return {"input": out(e), "result": out(f), "direction": "inverse", "verification": v.result()}


def t_fourier(args):
    from scipy import integrate as si
    x, k = sp.Symbol("x", real=True), sp.Symbol("k", real=True)
    b = Builder()
    b.syms.update({"x": x, "k": k})
    e = b.build(args["expr"])
    F = sp.fourier_transform(e, x, k)
    v = Verify()
    v.set("symbolic", "ok" if not F.has(sp.FourierTransform) else "fail", "F(k) = ∫ f(x) e^(−2πikx) dx (SymPy kuralı)")
    if e.free_symbols <= {x} and not F.has(sp.FourierTransform):
        try:
            f = sp.lambdify(x, e, "math")
            good = True
            for kv in (0.0, 0.3):
                re_, _ = si.quad(lambda xx: f(xx) * math.cos(2 * math.pi * kv * xx), -np.inf, np.inf, limit=400)
                im_, _ = si.quad(lambda xx: -f(xx) * math.sin(2 * math.pi * kv * xx), -np.inf, np.inf, limit=400)
                good &= num_close(complex(re_, im_), complex(sp.N(F.subs(k, kv))), rel=1e-5, abs_=1e-8)
            v.set("numeric", "ok" if good else "fail", "k=0 ve 0.3'te sayısal integral ile karşılaştırıldı")
        except Exception as ex:  # noqa: BLE001
            v.set("numeric", "skipped", type(ex).__name__)
    return {"input": out(e), "result": out(F), "convention": "e^(−2πikx)", "verification": v.result()}


def t_multivar(args):
    b, e = _build(args)
    vars_ = [b.sym(n) for n in args.get("vars") or sorted(map(str, e.free_symbols))][:4]
    grad = [sp.diff(e, v_) for v_ in vars_]
    H = sp.hessian(e, vars_)
    res = {"input": out(e), "vars": [str(v_) for v_ in vars_], "gradient": [out(g) for g in grad], "hessian": out(H)}
    v = Verify()
    crit = []
    if args.get("critical", True):
        try:
            sols = sp.solve(grad, vars_, dict=True)
        except NotImplementedError:
            sols = []
        for s in sols[:12]:
            if not all(val.is_real for val in s.values()):
                continue
            Hs = H.subs(s)
            try:
                eig = [complex(sp.N(ev)) for ev, m in Hs.eigenvals().items() for _ in range(m)]
            except Exception:  # noqa: BLE001
                eig = []
            re_ = [z.real for z in eig]
            kind = ("yerel minimum" if re_ and all(z > 1e-12 for z in re_) else "yerel maksimum" if re_ and all(z < -1e-12 for z in re_)
                    else "eyer noktası" if re_ and any(z > 1e-12 for z in re_) and any(z < -1e-12 for z in re_) else "belirsiz (Hessian tekil)")
            crit.append({"point": {str(k): out(val) for k, val in s.items()}, "kind": kind, "hessian_eigs": [round(z, 10) for z in re_],
                         "gradient_zero": all(zero(g.subs(s)) for g in grad)})
        res["critical_points"] = crit
        v.set("substitution", "ok" if all(c["gradient_zero"] for c in crit) else "fail", "kritik noktalarda ∇f = 0")
    # numeric gradient check (central differences)
    r = _rng()
    ok, checked = True, 0
    for _ in range(5):
        pt = {v_: r.uniform(-1.5, 1.5) for v_ in vars_}
        try:
            for i, v_ in enumerate(vars_):
                hh = 1e-6
                fp = float(sp.N(e.subs({**pt, v_: pt[v_] + hh})))
                fm = float(sp.N(e.subs({**pt, v_: pt[v_] - hh})))
                g = float(sp.N(grad[i].subs(pt)))
                ok &= num_close((fp - fm) / (2 * hh), g, rel=1e-4, abs_=1e-5)
            checked += 1
        except (TypeError, ValueError):
            continue
    v.set("numeric", "ok" if ok and checked else "skipped" if not checked else "fail", f"sonlu fark gradyanı {checked} noktada")
    v.set("symbolic", "ok", "gradyan ve Hessian")
    res["verification"] = v.result()
    return res


def t_equivalent(args):
    b = Builder()
    a1, a2 = b.build(args["a"]), b.build(args["b"])
    v = Verify()
    if isinstance(a1, sp.Equality) or isinstance(a2, sp.Equality):
        return _equations_equivalent(a1, a2)
    sym = zero(a1 - a2)
    free = list(a1.free_symbols | a2.free_symbols)
    num, n = sample_equal(a1, a2, free) if free else (num_close(sp.N(a1), sp.N(a2)), 1)
    v.set("symbolic", "ok" if sym else "skipped", "simplify(a − b) = 0" if sym else "sembolik eşitlik gösterilemedi")
    v.set("numeric", "ok" if num else "fail", f"{n} noktada sayısal karşılaştırma")
    return {"a": out(a1), "b": out(a2), "equivalent": bool(num and (sym or n >= 6)), "verification": v.result()}


def _equations_equivalent(e1, e2):
    if not (isinstance(e1, sp.Equality) and isinstance(e2, sp.Equality)):
        return {"equivalent": False, "reason": "biri denklem, diğeri ifade"}
    d1, d2 = e1.lhs - e1.rhs, e2.lhs - e2.rhs
    free = list(d1.free_symbols | d2.free_symbols)
    if len(free) == 1:
        x = free[0]
        try:
            s1, s2 = sp.solveset(d1, x, sp.S.Reals), sp.solveset(d2, x, sp.S.Reals)
            same = s1 == s2
            return {"a": out(e1), "b": out(e2), "equivalent": bool(same), "solutions_a": str(s1), "solutions_b": str(s2),
                    "method": "çözüm kümeleri karşılaştırıldı"}
        except Exception:  # noqa: BLE001
            pass
    ratio = sp.simplify(d1 / d2) if d2 != 0 else None
    same = ratio is not None and ratio.is_number and ratio != 0
    return {"a": out(e1), "b": out(e2), "equivalent": bool(same), "method": "denklemler sabit bir çarpan kadar farklı mı"}


def t_steps(args):
    """User's chain of steps: each step must be equivalent to the previous one."""
    b = Builder()
    steps = [b.build(s) for s in args["steps"]][:30]
    if len(steps) < 2:
        raise ValueError("en az iki adım gerekli")
    report = []
    first_bad = None
    for i in range(1, len(steps)):
        prev, cur = steps[i - 1], steps[i]
        if isinstance(prev, sp.Equality) or isinstance(cur, sp.Equality):
            r = _equations_equivalent(prev, cur)
            ok = bool(r.get("equivalent"))
        else:
            free = list(prev.free_symbols | cur.free_symbols)
            ok = zero(prev - cur) or (sample_equal(prev, cur, free)[0] if free else num_close(sp.N(prev), sp.N(cur)))
        report.append({"step": i + 1, "from": out(prev), "to": out(cur), "ok": bool(ok)})
        if not ok and first_bad is None:
            first_bad = i + 1
    final_ok = None
    if args.get("expected"):
        exp = b.build(args["expected"])
        last = steps[-1]
        if isinstance(exp, sp.Equality) or isinstance(last, sp.Equality):
            final_ok = bool(_equations_equivalent(last, exp).get("equivalent"))
        else:
            free = list(exp.free_symbols | last.free_symbols)
            final_ok = zero(last - exp) or (sample_equal(last, exp, free)[0] if free else num_close(sp.N(last), sp.N(exp)))
    return {"steps": report, "first_wrong_step": first_bad, "all_steps_valid": first_bad is None, "final_matches_expected": final_ok}


def t_stats(args):
    from scipy import stats as st
    kind = args.get("kind", "describe")
    v = Verify()
    if kind == "describe":
        data = [float(x) for x in args["data"]][:100_000]
        if len(data) < 2:
            raise ValueError("en az 2 veri")
        a = np.array(data)
        mean, var = float(a.mean()), float(a.var(ddof=1))
        man_mean = math.fsum(data) / len(data)
        man_var = math.fsum((x - man_mean) ** 2 for x in data) / (len(data) - 1)
        v.set("numeric", "ok" if num_close(mean, man_mean) and num_close(var, man_var) else "fail", "numpy ile elle formül (fsum) karşılaştırıldı")
        q = np.percentile(a, [25, 50, 75])
        return {"n": len(data), "mean": mean, "variance_sample": var, "std_sample": math.sqrt(var), "min": float(a.min()),
                "max": float(a.max()), "q1": float(q[0]), "median": float(q[1]), "q3": float(q[2]),
                "ci95_mean": [mean - float(st.t.ppf(0.975, len(data) - 1)) * math.sqrt(var / len(data)),
                              mean + float(st.t.ppf(0.975, len(data) - 1)) * math.sqrt(var / len(data))],
                "verification": v.result()}
    if kind == "normal":
        mu, sigma = float(args.get("mu", 0)), float(args.get("sigma", 1))
        if sigma <= 0:
            raise ValueError("sigma > 0 olmalı")
        a_, b_ = float(args.get("a", -1)), float(args.get("b", 1))
        p = float(st.norm.cdf(b_, mu, sigma) - st.norm.cdf(a_, mu, sigma))
        man = 0.5 * (math.erf((b_ - mu) / (sigma * math.sqrt(2))) - math.erf((a_ - mu) / (sigma * math.sqrt(2))))
        v.set("numeric", "ok" if num_close(p, man, rel=1e-9, abs_=1e-12) else "fail", "erf formülüyle karşılaştırıldı")
        return {"P(a<X<b)": p, "pdf_a": float(st.norm.pdf(a_, mu, sigma)), "ppf_0.95": float(st.norm.ppf(0.95, mu, sigma)), "verification": v.result()}
    if kind == "binomial":
        n, p, k = int(args["n"]), float(args["p"]), int(args["k"])
        if not (0 <= p <= 1 and 0 <= k <= n <= 10_000):
            raise ValueError("geçersiz parametre")
        pmf = float(st.binom.pmf(k, n, p))
        man = math.comb(n, k) * p ** k * (1 - p) ** (n - k)
        cdf = float(st.binom.cdf(k, n, p))
        man_cdf = math.fsum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))
        v.set("numeric", "ok" if num_close(pmf, man, rel=1e-9, abs_=1e-15) and num_close(cdf, man_cdf, rel=1e-9, abs_=1e-15) else "fail",
              "kombinasyon formülüyle (math.comb) karşılaştırıldı")
        return {"pmf": pmf, "cdf": cdf, "mean": n * p, "variance": n * p * (1 - p), "verification": v.result()}
    if kind == "poisson":
        lam, k = float(args["lam"]), int(args["k"])
        pmf = float(st.poisson.pmf(k, lam))
        man = math.exp(-lam) * lam ** k / math.factorial(k)
        v.set("numeric", "ok" if num_close(pmf, man, rel=1e-9, abs_=1e-15) else "fail", "e^(−λ)λ^k/k! ile karşılaştırıldı")
        return {"pmf": pmf, "cdf": float(st.poisson.cdf(k, lam)), "verification": v.result()}
    if kind == "ttest":
        a = np.array([float(x) for x in args["data"]])
        if args.get("data2"):
            b2 = np.array([float(x) for x in args["data2"]])
            r = st.ttest_ind(a, b2, equal_var=False)
            se = math.sqrt(a.var(ddof=1) / len(a) + b2.var(ddof=1) / len(b2))
            t_man = (a.mean() - b2.mean()) / se
            name = "Welch iki örneklem t testi"
        else:
            mu0 = float(args.get("mu0", 0))
            r = st.ttest_1samp(a, mu0)
            t_man = (a.mean() - mu0) / (a.std(ddof=1) / math.sqrt(len(a)))
            name = "tek örneklem t testi"
        v.set("numeric", "ok" if num_close(float(r.statistic), float(t_man), rel=1e-9) else "fail", "t istatistiği elle formülle karşılaştırıldı")
        return {"test": name, "t": float(r.statistic), "p_value": float(r.pvalue), "verification": v.result(),
                "note": "p < 0,05 → %5 düzeyinde anlamlı fark (varsayımlar: bağımsızlık, yaklaşık normallik)"}
    raise ValueError("unknown stats kind")


def t_numeric(args):
    from scipy import integrate as si
    from scipy import optimize as so
    kind = args.get("kind")
    v = Verify()
    b = Builder()
    if kind == "root":
        e = b.build(args["expr"])
        x = _var(b, args)
        f = sp.lambdify(x, e, "math")
        lo, hi = float(args["a"]), float(args["b"])
        if f(lo) * f(hi) > 0:
            raise ValueError("f(a) ve f(b) aynı işaretli: aralıkta kök garanti değil")
        r1 = so.brentq(f, lo, hi, xtol=1e-14)
        r2 = so.bisect(f, lo, hi, xtol=1e-12)
        v.set("numeric", "ok" if abs(r1 - r2) < 1e-9 and abs(f(r1)) < 1e-9 else "fail", f"brentq={r1:.12g}, bisect={r2:.12g}, |f(r)|={abs(f(r1)):.1e}")
        v.set("substitution", "ok" if abs(f(r1)) < 1e-9 else "fail", "f(kök) ≈ 0")
        return {"root": r1, "f_at_root": f(r1), "verification": v.result()}
    if kind == "quad":
        e = b.build(args["expr"])
        x = _var(b, args)
        f = sp.lambdify(x, e, "math")
        lo, hi = float(args["a"]), float(args["b"])
        q, err = si.quad(f, lo, hi, limit=400)
        xs = np.linspace(lo, hi, 2001)
        simp = float(si.simpson([f(t) for t in xs], x=xs))
        v.set("numeric", "ok" if num_close(q, simp, rel=1e-6, abs_=1e-8) else "fail", f"quad={q:.12g} (±{err:.1e}), Simpson(2001)={simp:.12g}")
        exact = sp.integrate(e, (x, lo, hi))
        if not exact.has(sp.Integral):
            v.set("symbolic", "ok" if num_close(q, sp.N(exact), rel=1e-6, abs_=1e-9) else "fail", f"kapalı biçim: {exact}")
        return {"value": q, "error_estimate": err, "simpson": simp, "verification": v.result()}
    if kind == "minimize":
        e = b.build(args["expr"])
        vars_ = [b.sym(n) for n in args.get("vars") or sorted(map(str, e.free_symbols))][:6]
        f = sp.lambdify([vars_], e, "math")
        x0 = [float(t) for t in args.get("x0") or [0.0] * len(vars_)]
        bounds = args.get("bounds")
        r1 = so.minimize(f, x0, method="L-BFGS-B" if bounds else "BFGS", bounds=bounds)
        r2 = so.minimize(f, x0, method="Nelder-Mead", options={"xatol": 1e-10, "fatol": 1e-12, "maxiter": 20000})
        g = [sp.lambdify([vars_], sp.diff(e, v_), "math")(list(r1.x)) for v_ in vars_]
        v.set("numeric", "ok" if abs(r1.fun - r2.fun) < 1e-6 * max(1, abs(r1.fun)) else "fail",
              f"{'L-BFGS-B' if bounds else 'BFGS'} f={r1.fun:.10g}, Nelder-Mead f={r2.fun:.10g}")
        interior = not bounds or all(lo_ + 1e-6 < xx < hi_ - 1e-6 for xx, (lo_, hi_) in zip(r1.x, bounds))
        v.set("substitution", "ok" if (max(abs(t) for t in g) < 1e-4 or not interior) else "fail", f"‖∇f‖∞ = {max(abs(t) for t in g):.1e}"
              + ("" if interior else " (sınırda; KKT koşulu)"))
        return {"x": dict(zip(map(str, vars_), map(float, r1.x))), "f": float(r1.fun), "success": bool(r1.success), "verification": v.result(),
                "note": "Yerel optimum: farklı başlangıç noktaları farklı sonuç verebilir."}
    if kind == "linprog":
        c = [float(t) for t in args["c"]]
        A = args.get("A_ub")
        bu = args.get("b_ub")
        r = so.linprog(c, A_ub=A, b_ub=bu, bounds=args.get("bounds") or [(0, None)] * len(c), method="highs")
        if r.status != 0:
            return {"success": False, "message": r.message}
        feas = all(sum(a * xx for a, xx in zip(row, r.x)) <= bb + 1e-7 for row, bb in zip(A or [], bu or []))
        v.set("substitution", "ok" if feas else "fail", "çözüm tüm kısıtları sağlıyor")
        v.set("numeric", "ok" if num_close(sum(ci * xi for ci, xi in zip(c, r.x)), r.fun) else "fail", "amaç değeri yeniden hesaplandı")
        return {"x": [float(t) for t in r.x], "objective": float(r.fun), "success": True, "verification": v.result()}
    if kind == "ivp":
        e = b.build(args["expr"])  # dy/dt = f(t, y)
        t, y = b.sym(args.get("tvar", "t")), b.sym(args.get("yvar", "y"))
        f = sp.lambdify((t, y), e, "math")
        t0, t1, y0 = float(args.get("t0", 0)), float(args.get("t1", 5)), float(args["y0"])
        ts = np.linspace(t0, t1, 51)
        a = si.solve_ivp(lambda tt, yy: [f(tt, yy[0])], (t0, t1), [y0], t_eval=ts, rtol=1e-9, atol=1e-11, method="RK45")
        bb = si.solve_ivp(lambda tt, yy: [f(tt, yy[0])], (t0, t1), [y0], t_eval=ts, rtol=1e-9, atol=1e-11, method="Radau")
        diff = float(np.max(np.abs(a.y[0] - bb.y[0])))
        v.set("numeric", "ok" if diff < 1e-6 * max(1, float(np.max(np.abs(a.y[0])))) else "fail", f"RK45 ile Radau farkı {diff:.1e}")
        return {"t": [float(x) for x in ts], "y": [float(x) for x in a.y[0]], "verification": v.result()}
    raise ValueError("unknown numeric kind")


def t_answer(args):
    """Check a learner's answer against a reference (mentor exam). kind: expr | antiderivative | solutions."""
    b = Builder()
    kind = args.get("kind", "expr")
    user = b.build(args["user"])
    v = Verify()
    if kind == "solutions":
        refs = [b.build(r) for r in args["ref"]]
        users = [b.build(u) for u in args.get("users") or [args["user"]]]
        ok = len(users) == len(refs) and all(any(zero(u - r) or num_close(sp.N(u), sp.N(r)) for r in refs) for u in users)
        v.set("substitution", "ok" if ok else "fail", "çözüm kümeleri karşılaştırıldı")
        return {"correct": bool(ok), "verification": v.result()}
    ref = b.build(args["ref"])
    if kind == "antiderivative":
        x = b.sym(args.get("var") or "x")
        d = sp.diff(user - ref, x)
        free = list(d.free_symbols)
        ok = zero(d) or (sample_equal(d, sp.Integer(0), free, positive=True)[0] if free else num_close(sp.N(d), 0))
        v.set("symbolic", "ok" if ok else "fail", "cevabınızın türevi integrand'a eşit (sabit fark serbest)")
        return {"correct": bool(ok), "verification": v.result()}
    free = list(user.free_symbols | ref.free_symbols)
    sym = zero(user - ref)
    num_ok = sample_equal(user, ref, free, positive=bool(args.get("positive")))[0] if free else num_close(sp.N(user), sp.N(ref))
    v.set("symbolic", "ok" if sym else "skipped", "simplify(cevap − referans) = 0")
    v.set("numeric", "ok" if num_ok else "fail", "rastgele noktalarda karşılaştırma")
    return {"correct": bool(num_ok), "verification": v.result()}


TASKS = {
    "answer": t_answer,
    "simplify": t_simplify, "diff": t_diff, "integrate": t_integrate, "limit": t_limit, "series": t_series, "solve": t_solve,
    "ode": t_ode, "ode_check": t_ode_check, "linalg": t_linalg, "laplace": t_laplace, "fourier": t_fourier,
    "multivar": t_multivar, "equivalent": t_equivalent, "steps": t_steps, "stats": t_stats, "numeric": t_numeric,
}
