"""Small dimensional-analysis library used by engineering and finance calculators.

Dimensions: length, mass, time, current, temperature, amount, luminosity,
information (bit) and money (with a currency code). Adding quantities with
different dimensions or different currencies raises DimensionError, so a
calculator cannot silently mix e.g. W and Wh, or TRY and USD.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

DIMS = ("m", "kg", "s", "A", "K", "mol", "cd", "bit", "cur")
_Z = (0,) * len(DIMS)


class DimensionError(ValueError):
    code = "dimension_mismatch"


def _d(**kw) -> tuple[int, ...]:
    return tuple(kw.get(k, 0) for k in DIMS)


# name -> (factor to SI, dims)
_BASE: dict[str, tuple[float, tuple[int, ...]]] = {
    "1": (1.0, _Z), "%": (0.01, _Z), "rad": (1.0, _Z), "deg": (math.pi / 180, _Z), "rev": (2 * math.pi, _Z),
    "m": (1.0, _d(m=1)), "cm": (0.01, _d(m=1)), "mm": (1e-3, _d(m=1)), "km": (1e3, _d(m=1)), "um": (1e-6, _d(m=1)),
    "in": (0.0254, _d(m=1)), "ft": (0.3048, _d(m=1)),
    "kg": (1.0, _d(kg=1)), "g": (1e-3, _d(kg=1)), "t": (1e3, _d(kg=1)),
    "s": (1.0, _d(s=1)), "ms": (1e-3, _d(s=1)), "us": (1e-6, _d(s=1)), "min": (60.0, _d(s=1)), "h": (3600.0, _d(s=1)),
    "day": (86400.0, _d(s=1)), "month": (86400.0 * 365.25 / 12, _d(s=1)), "year": (86400.0 * 365.25, _d(s=1)),
    "Hz": (1.0, _d(s=-1)), "kHz": (1e3, _d(s=-1)), "MHz": (1e6, _d(s=-1)), "rpm": (2 * math.pi / 60, _d(s=-1)),
    "A": (1.0, _d(A=1)), "mA": (1e-3, _d(A=1)),
    "K": (1.0, _d(K=1)),
    "mol": (1.0, _d(mol=1)), "cd": (1.0, _d(cd=1)),
    "N": (1.0, _d(kg=1, m=1, s=-2)), "kN": (1e3, _d(kg=1, m=1, s=-2)), "kgf": (9.80665, _d(kg=1, m=1, s=-2)),
    "J": (1.0, _d(kg=1, m=2, s=-2)), "kJ": (1e3, _d(kg=1, m=2, s=-2)),
    "Wh": (3600.0, _d(kg=1, m=2, s=-2)), "kWh": (3.6e6, _d(kg=1, m=2, s=-2)),
    "W": (1.0, _d(kg=1, m=2, s=-3)), "kW": (1e3, _d(kg=1, m=2, s=-3)), "mW": (1e-3, _d(kg=1, m=2, s=-3)),
    "V": (1.0, _d(kg=1, m=2, s=-3, A=-1)), "mV": (1e-3, _d(kg=1, m=2, s=-3, A=-1)),
    "Ohm": (1.0, _d(kg=1, m=2, s=-3, A=-2)), "ohm": (1.0, _d(kg=1, m=2, s=-3, A=-2)),
    "C": (1.0, _d(A=1, s=1)), "Ah": (3600.0, _d(A=1, s=1)), "mAh": (3.6, _d(A=1, s=1)),
    "Pa": (1.0, _d(kg=1, m=-1, s=-2)), "kPa": (1e3, _d(kg=1, m=-1, s=-2)), "bar": (1e5, _d(kg=1, m=-1, s=-2)),
    "F": (1.0, _d(kg=-1, m=-2, s=4, A=2)), "H": (1.0, _d(kg=1, m=2, s=-2, A=-2)),
    "bit": (1.0, _d(bit=1)), "B": (8.0, _d(bit=1)), "kB": (8e3, _d(bit=1)), "MB": (8e6, _d(bit=1)),
    "GB": (8e9, _d(bit=1)), "TB": (8e12, _d(bit=1)), "kbit": (1e3, _d(bit=1)), "Mbit": (1e6, _d(bit=1)),
    "Gbit": (1e9, _d(bit=1)),
}
CURRENCIES = {"TRY", "USD", "EUR", "GBP"}
ALIASES = {"Nm": "N*m", "N·m": "N*m", "kmh": "km/h", "km/h": "km/h", "m/s2": "m/s^2", "Ω": "Ohm", "°": "deg",
           "bps": "bit/s", "Mbps": "Mbit/s", "kbps": "kbit/s", "Gbps": "Gbit/s", "MB/s": "MB/s"}


@dataclass(frozen=True)
class Unit:
    factor: float
    dims: tuple[int, ...]
    currency: str | None = None


_UNIT_RE = re.compile(r"^([A-Za-zµΩ%°]+|1)(?:\^(-?\d+))?$")


def parse_unit(text: str) -> Unit:
    """'kg*m/s^2', 'N*m', 'km/h', 'TRY/month', 'Wh/kg' … (no parentheses)."""
    s = (text or "1").strip().replace(" ", "")
    s = ALIASES.get(s, s).replace("·", "*")
    factor, dims, cur = 1.0, list(_Z), None
    sign = 1
    for tok in re.split(r"([*/])", s):
        if tok == "*":
            sign = 1
            continue
        if tok == "/":
            sign = -1
            continue
        if not tok:
            raise DimensionError(f"invalid unit: {text!r}")
        m = _UNIT_RE.match(tok)
        if not m:
            raise DimensionError(f"invalid unit: {text!r}")
        name, exp = m.group(1), int(m.group(2) or 1)
        e = exp * sign
        if name in CURRENCIES:
            if cur and cur != name:
                raise DimensionError("one unit cannot contain two currencies")
            cur = name
            dims[DIMS.index("cur")] += e
            continue
        if name not in _BASE:
            raise DimensionError(f"unknown unit {name!r}")
        f, d = _BASE[name]
        factor *= f ** e
        dims = [a + b * e for a, b in zip(dims, d)]
    return Unit(factor, tuple(dims), cur)


@dataclass(frozen=True)
class Q:
    """A quantity in SI base units (money in its own currency)."""
    si: float
    dims: tuple[int, ...] = _Z
    currency: str | None = None

    # construction / conversion
    @staticmethod
    def of(value: float, unit: str = "1") -> "Q":
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
            raise DimensionError(f"not a finite number: {value!r}")
        u = parse_unit(unit)
        return Q(float(value) * u.factor, u.dims, u.currency)

    def to(self, unit: str) -> float:
        u = parse_unit(unit)
        if u.dims != self.dims:
            raise DimensionError(f"birim uyuşmazlığı: {dim_str(self.dims, self.currency)} boyutundaki değer {unit} "
                                 f"({dim_str(u.dims, u.currency)}) birimine çevrilemez")
        if (u.currency or self.currency) and u.currency != self.currency and self.dims[-1] != 0:
            raise DimensionError(f"para birimi uyuşmazlığı: {self.currency} / {u.currency}")
        return self.si / u.factor

    def require(self, unit: str, what: str = "value") -> "Q":
        self.to(unit)  # raises on mismatch
        return self

    # arithmetic
    def _same(self, o: "Q", op: str) -> None:
        if self.dims != o.dims:
            raise DimensionError(f"boyut uyuşmazlığı ({op}): {dim_str(self.dims, self.currency)} ile {dim_str(o.dims, o.currency)}")
        if self.dims[-1] != 0 and self.currency != o.currency:
            raise DimensionError(f"para birimi uyuşmazlığı ({op}): {self.currency} ile {o.currency}")

    def __add__(self, o):
        o = _q(o)
        self._same(o, "add")
        return Q(self.si + o.si, self.dims, self.currency or o.currency)

    __radd__ = __add__

    def __sub__(self, o):
        o = _q(o)
        self._same(o, "subtract")
        return Q(self.si - o.si, self.dims, self.currency or o.currency)

    def __rsub__(self, o):
        return _q(o) - self

    def __mul__(self, o):
        o = _q(o)
        cur = _merge_cur(self, o)
        return Q(self.si * o.si, tuple(a + b for a, b in zip(self.dims, o.dims)), cur)

    __rmul__ = __mul__

    def __truediv__(self, o):
        o = _q(o)
        if o.si == 0:
            raise ZeroDivisionError("division by zero quantity")
        dims = tuple(a - b for a, b in zip(self.dims, o.dims))
        cur = _merge_cur(self, o) if dims[-1] != 0 else None
        return Q(self.si / o.si, dims, cur)

    def __rtruediv__(self, o):
        return _q(o) / self

    def __pow__(self, n: int):
        if not isinstance(n, int):
            raise DimensionError("only integer powers of quantities")
        return Q(self.si ** n, tuple(a * n for a in self.dims), self.currency if self.dims[-1] * n else None)

    def __neg__(self):
        return Q(-self.si, self.dims, self.currency)

    def sqrt(self) -> "Q":
        if any(a % 2 for a in self.dims):
            raise DimensionError(f"sqrt of {dim_str(self.dims)} is not a whole dimension")
        return Q(math.sqrt(self.si), tuple(a // 2 for a in self.dims), self.currency)

    def _cmp(self, o):
        o = _q(o)
        self._same(o, "compare")
        return o

    def __lt__(self, o):
        return self.si < self._cmp(o).si

    def __le__(self, o):
        return self.si <= self._cmp(o).si

    def __gt__(self, o):
        return self.si > self._cmp(o).si

    def __ge__(self, o):
        return self.si >= self._cmp(o).si

    @property
    def dimensionless(self) -> bool:
        return self.dims == _Z

    def __float__(self):
        if not self.dimensionless:
            raise DimensionError(f"{dim_str(self.dims, self.currency)} is not dimensionless")
        return self.si


def _q(x) -> Q:
    if isinstance(x, Q):
        return x
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return Q(float(x))
    raise DimensionError(f"not a quantity: {x!r}")


def _merge_cur(a: Q, b: Q) -> str | None:
    if a.currency and b.currency and a.currency != b.currency:
        raise DimensionError(f"cannot combine {a.currency} and {b.currency}")
    return a.currency or b.currency


def dim_str(dims: tuple[int, ...], currency: str | None = None) -> str:
    parts = []
    for name, e in zip(DIMS, dims):
        if not e:
            continue
        label = (currency or "money") if name == "cur" else name
        parts.append(label if e == 1 else f"{label}^{e}")
    return "·".join(parts) or "1"


def out(q: Q, unit: str, digits: int = 6) -> dict:
    """Serializable value in the requested unit, with its dimension."""
    v = q.to(unit)
    return {"value": float(f"{v:.{digits}g}"), "unit": unit, "dimension": dim_str(q.dims, q.currency)}
