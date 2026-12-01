"""V1.2 Mathematics & Engineering Lab: safe parser, verified symbolic/numeric results
against hand-written references, control systems, units-checked calculators, API."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from hypothesis import given, settings as hsettings, strategies as st

from backend.modules.mathlab import engine as E
from backend.modules.mathlab.evalcheck import check
from backend.modules.mathlab.parser import FUNCTIONS, ParseError, parse

pytestmark = pytest.mark.anyio
PROBLEMS = json.loads((Path(__file__).resolve().parents[3] / "backend" / "modules" / "mathlab" / "problems.json").read_text())["problems"]


# ------------------------------------------------------------------- parser
def test_parser_accepts_math_and_builds_expected_trees():
    assert parse("2x") == {"op": "*", "a": [{"n": "2"}, {"s": "x"}]}
    assert parse("x^2^3")["a"][1]["op"] == "^"  # right associative
    assert parse("-x^2") == {"op": "neg", "a": [{"op": "^", "a": [{"s": "x"}, {"n": "2"}]}]}
    assert parse("y'' + 3y' = sin(x)", {"y"})["eq"][0]["a"][0] == {"d": "y", "k": 2}
    assert parse("3,5 * x")["a"][0] == {"n": "3.5"}  # Turkish decimal comma
    assert parse("2·x − 1")  # unicode operators
    assert parse("sin(x)cos(x)")["op"] == "*"
    assert parse("x(x+1)")["op"] == "*" and parse("theta(1+t)")["op"] == "*"  # single letters / Greek: multiplication


@pytest.mark.parametrize("bad", [
    "__import__('os').system('id')", "x.__class__", "open('/etc/passwd')", "lambda: 1", "eval(1)", "exec('x')",
    "x; y", "[1,2]", "`id`", "x if y else z", "a.b", "{1: 2}", "x @ y", "sin x", "y'", "x" + "^9" * 3 + "99999",
    "(" * 200 + "x" + ")" * 200, "1" * 50, "x" * 17, "foo(x)", "getattr(x, 'y')", "x==1", "2**99999",
])
def test_parser_rejects_code_and_abuse(bad):
    with pytest.raises(ParseError):
        parse(bad)


def test_parser_length_limit():
    with pytest.raises(ParseError, match="uzun"):
        parse("x+" * 1200 + "x")


def _fn_names(ast):
    out = set()
    if isinstance(ast, dict):
        if "f" in ast:
            out.add(ast["f"])
        for v in ast.values():
            for x in (v if isinstance(v, list) else [v]):
                out |= _fn_names(x)
    return out


@hsettings(max_examples=600, deadline=None)
@given(st.lists(st.sampled_from(list("xyz0123456789+-*/^()=,.'! _abcdefghijklmnopqrstuvw") + ["sin(", "exp(", "__", "y'", "**"]),
                max_size=40).map("".join))
def test_parser_fuzz_never_escapes_the_grammar(text):
    try:
        ast = parse(text, {"y"})
    except ParseError:
        return
    assert _fn_names(ast) <= FUNCTIONS  # only allow-listed function names reach the worker
    assert "__" not in json.dumps(ast) or all("__" not in n for n in _fn_names(ast))


# ---------------------------------------------- reference problem set (API)
async def test_reference_problem_set_through_the_sandbox(api):
    """62 hand-written problems: every answer must match the reference AND be verified."""
    failures, unverified = [], []
    for p in PROBLEMS:
        r = await api.post("/api/os/mathlab/compute", json=p["req"])
        assert r.status_code == 200, (p["id"], r.text)
        res = r.json()
        ok, got = check(p, res)
        if not ok:
            failures.append((p["id"], got))
        if res.get("verification", {}).get("overall") != "verified":
            unverified.append((p["id"], res.get("verification", {}).get("overall"),
                               [(s["step"], s["status"], s["detail"][:80]) for s in res.get("verification", {}).get("steps", []) if s["status"] in ("fail", "skipped")]))
    assert not failures, failures
    assert not unverified, unverified


# ---------------------------------------------------------------- engine
def test_ode_classification_covers_the_requested_types():
    cases = {
        "Ayrılabilir": "y' = x*y", "Homojen (y/x ikamesi)": "y' = (x+y)/x", "Bernoulli": "y' + y = x*y^3",
        "Tam (exact)": "2*x*y + (x^2+1)*y' = 0", "Birinci mertebe lineer": "y' + 2y = x",
        "Sabit katsayılı lineer homojen": "y'' + 4y = 0",
    }
    for kind, eq in cases.items():
        r = E.t_ode({"equation": parse(eq, {"y"})})
        assert kind in r["types"], (eq, r["types"])
        assert r["verification"]["overall"] in ("verified", "partially_verified"), (eq, r["verification"])


def test_wrong_user_solutions_are_caught():
    bad = E.t_ode_check({"equation": parse("y'' + y = 0", {"y"}), "proposal": parse("exp(x)")})
    assert bad["correct"] is False
    ic = E.t_ode_check({"equation": parse("y'' + y = 0", {"y"}), "proposal": parse("cos(x)"),
                        "ics": [{"k": 0, "at": parse("0"), "value": parse("2")}]})
    assert ic["correct"] is False and any(s["step"] == "initial_conditions" and s["status"] == "fail" for s in ic["verification"]["steps"])
    steps = E.t_steps({"steps": [parse("(x+1)^2"), parse("x^2+2x+1"), parse("x^2+1")], "expected": parse("x^2+2x+1")})
    assert steps["first_wrong_step"] == 3 and steps["final_matches_expected"] is False
    eq_steps = E.t_steps({"steps": [parse("2x+4=10"), parse("2x=6"), parse("x=3")]})
    assert eq_steps["all_steps_valid"]
    assert E.t_steps({"steps": [parse("2x+4=10"), parse("x=4")]})["first_wrong_step"] == 2


def test_linear_algebra_identities_and_numeric_agreement():
    r = E.t_linalg({"matrix": [[parse("4"), parse("1"), parse("2")], [parse("1"), parse("3"), parse("0")], [parse("2"), parse("0"), parse("5")]],
                    "ops": ["det", "inv", "eigen", "rank", "nullspace", "svd"]})
    assert r["verification"]["overall"] == "verified" and r["rank"] == 3
    sing = E.t_linalg({"matrix": [[parse("1"), parse("2")], [parse("2"), parse("4")]], "ops": ["inv", "nullspace"]})
    assert sing["inv"] is None and "tekil" in sing["inv_note"] and len(sing["nullspace"]) == 1


def test_stats_and_numeric_methods_cross_checked():
    d = E.t_stats({"kind": "describe", "data": [2, 4, 4, 4, 5, 5, 7, 9]})
    assert d["mean"] == 5 and math.isclose(d["variance_sample"], 32 / 7) and d["verification"]["overall"] == "verified"
    tt = E.t_stats({"kind": "ttest", "data": [5.1, 4.9, 5.3, 5.0, 5.2], "mu0": 5})
    assert tt["verification"]["overall"] == "verified" and 0 < tt["p_value"] < 1
    root = E.t_numeric({"kind": "root", "expr": parse("cos(x) - x"), "a": 0, "b": 1})
    assert math.isclose(root["root"], 0.7390851332151607, rel_tol=1e-12)
    mn = E.t_numeric({"kind": "minimize", "expr": parse("(x-1)^2 + (y+2)^2 + 3"), "x0": [0, 0]})
    assert math.isclose(mn["f"], 3, abs_tol=1e-8) and mn["verification"]["overall"] == "verified"
    lp = E.t_numeric({"kind": "linprog", "c": [-1, -2], "A_ub": [[1, 1], [1, 3]], "b_ub": [4, 6]})
    assert math.isclose(lp["objective"], -5) and lp["verification"]["overall"] == "verified"


# ---------------------------------------------------------------- control
def test_control_second_order_matches_closed_form():
    from backend.modules.mathlab import control as C
    r = C.t_tf({"num": [9], "den": [1, 1.8, 9]})  # wn=3, zeta=0.3
    so = r["second_order"]
    assert math.isclose(so["wn"], 3) and math.isclose(so["zeta"], 0.3)
    assert abs(r["step_info"]["overshoot_pct"] - so["overshoot_pct_formula"]) < 0.5
    assert r["verification"]["overall"] == "verified"
    pid = C.t_pid({"num": [1], "den": [1, 3, 2], "kp": 8, "ki": 4, "kd": 0.5})
    assert pid["stable"] and abs(pid["steady_state_error"]) < 1e-9
    kf = C.t_kalman({"seed": 3})
    assert kf["rmse_estimate"] < kf["rmse_measurement"] and kf["verification"]["overall"] == "verified"
    ekf = C.t_ekf({"seed": 5})
    assert ekf["rmse_ekf"] < ekf["rmse_measurement"]
    ss = C.t_ss({"A": [[0, 1], [-6, -5]], "B": [[0], [1]], "C": [[1, 0]]})
    assert ss["controllable"] and ss["observable"] and ss["verification"]["overall"] == "verified"


# ------------------------------------------------------------------------ API
async def test_api_errors_are_controlled(api):
    r = await api.post("/api/os/mathlab/compute", json={"op": "diff", "expr": "__import__('os')"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "parse_error"
    r = await api.post("/api/os/mathlab/compute", json={"op": "diff", "expr": "x", "unexpected": 1})
    assert r.status_code == 422
    # huge-but-grammatical inputs are not the parser's job: the sandbox bounds them (time/memory)
    for heavy in ("factorial(factorial(20))", "e^(10^7)!"):
        r = await api.post("/api/os/mathlab/compute", json={"op": "simplify", "expr": heavy, "timeout_s": 2})
        assert r.status_code in (200, 422, 504), r.text  # bounded: result, controlled error or timeout; never a hang
    ok = await api.post("/api/os/mathlab/compute", json={"op": "simplify", "expr": "sin(x)^2+cos(x)^2"})
    assert ok.status_code == 200 and ok.json()["result"]["text"] == "1"  # the worker recovered


async def test_engineering_calculators_and_dimension_errors(api):
    r = (await api.post("/api/os/mathlab/eng/battery", json={"inputs": {"voltage": 24, "capacity": {"value": 20, "unit": "Ah"}, "load": 120}})).json()
    assert r["results"]["runtime"]["value"] == 2.88 and r["verification"]["overall"] == "verified" and r["provenance"] == "computed"
    bad = await api.post("/api/os/mathlab/eng/battery", json={"inputs": {"voltage": 24, "capacity": {"value": 480, "unit": "Wh"}, "load": 100}})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "dimension_mismatch"
    bad2 = await api.post("/api/os/mathlab/eng/gear", json={"inputs": {"speed_in": 1000, "torque_in": 1, "ratio": 5, "efficiency": 1.5}})
    assert bad2.status_code == 422
    g = (await api.post("/api/os/mathlab/eng/gear", json={"inputs": {"speed_in": 3000, "torque_in": 1.2, "ratio": 20, "efficiency": 0.9}})).json()
    assert g["results"]["speed_out"]["value"] == 150 and math.isclose(g["results"]["torque_out"]["value"], 21.6)
    lst = (await api.get("/api/os/mathlab/eng")).json()
    assert "battery" in lst["calculators"]


async def test_practice_attempts_and_model_explanation(api, fake):
    r = (await api.post("/api/os/mathlab/practice/check?mode=hints", json={"op": "steps", "steps": ["(x+1)^2", "x^2+2x+1"]})).json()
    assert r["correct"] and r["attempt_id"]
    r2 = (await api.post("/api/os/mathlab/practice/check", json={"op": "ode_check", "equation": "y' = y", "proposal": "x^2"})).json()
    assert r2["correct"] is False
    stats = (await api.get("/api/os/mathlab/stats")).json()["attempts"]
    assert stats["hints"] == {"total": 1, "correct": 1} and stats["independent"] == {"total": 1, "correct": 0}
    fake.responder = lambda payload: json.dumps({"steps": ["Kuvvet kuralı uygulanır.", "Sonuç 2x olur."], "concerns": []})
    ex = (await api.post("/api/os/mathlab/explain", json={"op": "diff", "problem": "d/dx x^2", "result": "2*x", "verification": "verified"})).json()
    assert ex["provenance"] == "model" and ex["steps"][0].startswith("Kuvvet") and "değiştirmez" in ex["disclaimer"]
    sent = fake.calls[-1]["messages"][-1]["content"]
    assert "<problem>" in sent and "‹" not in "d/dx x^2"  # user text wrapped as data


async def test_control_api(api):
    r = (await api.post("/api/os/mathlab/control/tf", json={"num": [4], "den": [1, 1.2, 4]})).json()
    assert r["stable"] and len(r["bode"]["w"]) == 300 and r["verification"]["overall"] == "verified"
    bad = await api.post("/api/os/mathlab/control/tf", json={"num": [1, 2, 3], "den": [1, 1]})
    assert bad.status_code == 422
