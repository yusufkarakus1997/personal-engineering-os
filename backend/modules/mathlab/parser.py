"""Safe math expression parser (V1.2).

User text is NEVER passed to eval/exec/sympify/parse_expr. This recursive-descent
parser accepts a small, explicit grammar and produces a JSON AST that the
sandboxed worker turns into SymPy objects through an allow-list:

    statement := expr ('=' expr)?
    expr      := term (('+' | '-') term)*
    term      := unary (('*' | '/' | implicit) unary)*
    unary     := ('+' | '-') unary | power
    power     := postfix (('^' | '**') unary)?          (right associative)
    postfix   := atom ("'")* ('!')?
    atom      := number | name | name '(' args ')' | '(' expr ')'

AST nodes: {"n": "2.5"} number, {"s": "x"} symbol, {"f": "sin", "a": [...]} function,
{"op": "+|*|/|^|neg|!", "a": [...]}, {"d": "y", "k": 2} k-th derivative of function y,
{"call": "y", "a": [...]} applied unknown function, {"eq": [lhs, rhs]}.
"""
from __future__ import annotations

import keyword
import re

MAX_LEN = 2000
MAX_DEPTH = 60
MAX_NODES = 3000
MAX_DIGITS = 40
MAX_LITERAL_EXPONENT = 10_000

FUNCTIONS = {
    "sin", "cos", "tan", "cot", "sec", "csc", "asin", "acos", "atan", "atan2", "acot", "sinh", "cosh", "tanh", "asinh",
    "acosh", "atanh", "exp", "log", "ln", "log10", "log2", "sqrt", "cbrt", "abs", "sign", "floor", "ceiling", "ceil",
    "heaviside", "u", "dirac", "delta", "gamma", "factorial", "binomial", "min", "max", "re", "im", "conjugate", "arg",
    "erf", "root",
}
CONSTANTS = {"pi", "e", "i", "j", "oo", "inf", "E", "I"}
GREEK = {"alpha", "beta", "gamma_", "delta_", "epsilon", "zeta", "eta", "theta", "iota", "kappa", "lambda_", "lam", "mu",
         "nu", "xi", "rho", "sigma", "tau", "phi", "chi", "psi", "omega", "Omega", "Theta", "Phi", "Psi"}
NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,15}")
NUM_RE = re.compile(r"\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?|[.,]\d+(?:[eE][+-]?\d+)?")


class ParseError(ValueError):
    code = "parse_error"

    def __init__(self, message: str, pos: int | None = None):
        super().__init__(message if pos is None else f"{message} (konum {pos + 1})")
        self.pos = pos


def tokenize(text: str) -> list[tuple[str, str, int]]:
    if len(text) > MAX_LEN:
        raise ParseError(f"ifade çok uzun (en fazla {MAX_LEN} karakter)")
    out, i = [], 0
    text = text.replace("−", "-").replace("×", "*").replace("·", "*").replace("÷", "/").replace("²", "^2").replace("³", "^3")
    while i < len(text):
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c.isdigit() or (c in ".," and i + 1 < len(text) and text[i + 1].isdigit()):
            m = NUM_RE.match(text, i)
            tok = m.group(0).replace(",", ".")
            if len(tok.replace(".", "").split("e")[0].split("E")[0]) > MAX_DIGITS:
                raise ParseError("sayı çok uzun", i)
            out.append(("num", tok, i))
            i = m.end()
            continue
        if c.isalpha() or c == "_":
            m = NAME_RE.match(text, i)
            if m is None or m.end() < len(text) and (text[m.end()].isalnum() or text[m.end()] == "_"):
                raise ParseError("ad çok uzun ya da geçersiz", i)
            if m.group(0).startswith("_") or keyword.iskeyword(m.group(0)) or m.group(0) in ("eval", "exec", "getattr", "setattr"):
                raise ParseError(f"izin verilmeyen ad {m.group(0)!r}", i)
            out.append(("name", m.group(0), i))
            i = m.end()
            continue
        if text.startswith("**", i):
            out.append(("op", "^", i))
            i += 2
            continue
        if c in "+-*/^()=,'!":
            out.append(("op", c, i))
            i += 1
            continue
        raise ParseError(f"izin verilmeyen karakter {c!r}", i)
    return out


class Parser:
    def __init__(self, text: str, functions: set[str] | None = None):
        self.toks = tokenize(text)
        self.i = 0
        self.depth = 0
        self.nodes = 0
        self.functions = functions or set()  # unknown functions such as y in ODEs

    # helpers
    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else ("end", "", -1)

    def take(self, kind=None, value=None):
        t = self.peek()
        if (kind and t[0] != kind) or (value and t[1] != value):
            raise ParseError(f"beklenen {value or kind}, bulunan {t[1] or 'son'}", t[2] if t[2] >= 0 else None)
        self.i += 1
        return t

    def node(self, n: dict) -> dict:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ParseError("ifade çok büyük")
        return n

    def enter(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ParseError("ifade çok derin iç içe")

    def leave(self):
        self.depth -= 1

    # grammar
    def statement(self) -> dict:
        if not self.toks:
            raise ParseError("boş ifade")
        lhs = self.expr()
        if self.peek()[1] == "=":
            self.take()
            rhs = self.expr()
            out = self.node({"eq": [lhs, rhs]})
        else:
            out = lhs
        if self.peek()[0] != "end":
            t = self.peek()
            raise ParseError(f"beklenmeyen {t[1]!r}", t[2])
        return out

    def expr(self) -> dict:
        self.enter()
        left = self.term()
        while self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            right = self.term()
            left = self.node({"op": "+", "a": [left, right if op == "+" else self.node({"op": "neg", "a": [right]})]})
        self.leave()
        return left

    def _starts_atom(self, t) -> bool:
        return t[0] in ("num", "name") or t[1] == "("

    def term(self) -> dict:
        left = self.unary()
        while True:
            t = self.peek()
            if t[1] in ("*", "/"):
                self.take()
                right = self.unary()
                left = self.node({"op": "*" if t[1] == "*" else "/", "a": [left, right]})
            elif self._starts_atom(t):  # implicit multiplication: 2x, 3(x+1), (a)(b), x y
                right = self.unary()
                left = self.node({"op": "*", "a": [left, right]})
            else:
                return left

    def unary(self) -> dict:
        t = self.peek()
        if t[1] in ("+", "-"):
            self.take()
            self.enter()
            inner = self.unary()
            self.leave()
            return inner if t[1] == "+" else self.node({"op": "neg", "a": [inner]})
        return self.power()

    def power(self) -> dict:
        base = self.postfix()
        if self.peek()[1] == "^":
            pos = self.take()[2]
            self.enter()
            exp = self.unary()
            self.leave()
            if "n" in exp and abs(float(exp["n"])) > MAX_LITERAL_EXPONENT:
                raise ParseError("üs çok büyük", pos)
            if exp.get("op") == "neg" and "n" in exp["a"][0] and abs(float(exp["a"][0]["n"])) > MAX_LITERAL_EXPONENT:
                raise ParseError("üs çok büyük", pos)
            return self.node({"op": "^", "a": [base, exp]})
        return base

    def postfix(self) -> dict:
        start = self.peek()
        a = self.atom()
        primes = 0
        while self.peek()[1] == "'":
            self.take()
            primes += 1
        if primes:
            name = a.get("s") or a.get("call")
            if not name or name not in self.functions:
                raise ParseError("türev işareti (') yalnızca bilinmeyen fonksiyonlarda kullanılır (ör. y')", start[2])
            if primes > 8:
                raise ParseError("türev mertebesi çok yüksek", start[2])
            a = self.node({"d": name, "k": primes})
        if self.peek()[1] == "!":
            self.take()
            a = self.node({"op": "!", "a": [a]})
        return a

    def atom(self) -> dict:
        t = self.peek()
        if t[0] == "num":
            self.take()
            return self.node({"n": t[1]})
        if t[1] == "(":
            self.take()
            inner = self.expr()
            self.take("op", ")")
            return inner
        if t[0] == "name":
            self.take()
            name = t[1]
            if self.peek()[1] == "(" and (name in FUNCTIONS or name in self.functions):
                self.take()
                args = [self.expr()]
                while self.peek()[1] == ",":
                    self.take()
                    args.append(self.expr())
                    if len(args) > 4:
                        raise ParseError("çok fazla argüman", t[2])
                self.take("op", ")")
                if name in self.functions:
                    return self.node({"call": name, "a": args})
                return self.node({"f": name, "a": args})
            if self.peek()[1] == "(" and len(name) > 1 and name not in GREEK and name not in CONSTANTS:
                raise ParseError(f"bilinmeyen fonksiyon {name!r} (izinli fonksiyonlar: sin, cos, exp, ln, sqrt …)", t[2])
            if name in FUNCTIONS and name not in ("gamma", "delta", "u", "e"):
                raise ParseError(f"{name} bir fonksiyon; parantez gerekli: {name}(...)", t[2])
            if name in self.functions:
                return self.node({"s": name})
            return self.node({"s": name})
        raise ParseError(f"beklenmeyen {t[1] or 'ifade sonu'!r}", t[2] if t[2] >= 0 else None)


def parse(text: str, functions: set[str] | tuple[str, ...] | None = None) -> dict:
    """Parse ``text`` into a JSON AST. ``functions`` names unknown functions (ODE: {"y"})."""
    p = Parser(str(text or ""), set(functions or ()))
    return p.statement()


def symbols_in(ast) -> set[str]:
    out: set[str] = set()
    if isinstance(ast, dict):
        if "s" in ast:
            out.add(ast["s"])
        for v in ast.values():
            if isinstance(v, list):
                for x in v:
                    out |= symbols_in(x)
            elif isinstance(v, dict):
                out |= symbols_in(v)
    return out
