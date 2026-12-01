"""Deterministic financial engine for the entrepreneurship lab (V1.8).

Decimal arithmetic throughout (no floats inside the engine, no LLM). Every money
input belongs to ONE model currency; an input in another currency raises
DimensionError (HTTP 422) unless the user supplies an explicit exchange rate
with its date and source (listed among the assumptions).

Conventions (also returned in every result under "formulas"):
  * month 0 = upfront investment (negative cash flow), months 1..N = operations;
  * units in month m (ramp): min(1, s + (1 − s)·(m − 1)/R) × steady units, s = ramp start share, R = ramp months;
  * monthly net cash = units × unit contribution − fixed monthly cost (no taxes, no working capital, no financing);
  * NPV = Σ_t CF_t / (1 + r_m)^t with r_m = (1 + r_annual)^(1/12) − 1 (end-of-month flows);
  * IRR = monthly rate with NPV = 0 (bisection); annual IRR = (1 + IRR_m)^12 − 1;
  * ROI = cumulative net cash at the horizon / upfront investment;
  * payback = first month where cumulative cash ≥ 0, linear within the month.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field, replace
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation, localcontext

from ...core.units import DimensionError

D = Decimal
ZERO, ONE = D(0), D(1)
CURRENCIES = ("TRY", "USD", "EUR", "GBP")
LABELS = ("verified", "assumption", "model")
LABEL_TR = {"verified": "Doğrulanmış (kaynaklı)", "assumption": "Varsayım (kullanıcı girdisi)", "model": "Model önerisi (doğrulanmadı)"}
DISCLAIMER = ("Bu hesap girdiğiniz varsayımlara dayanır. Pazar ve fiyat verileri, kaynağı eklenip 'doğrulanmış' "
              "işaretlenmedikçe gerçek veri değildir; sonuçlar senaryodur, yatırım tavsiyesi değildir.")
MONEY_FIELDS = ("price", "cogs", "other_variable", "fixed_monthly", "upfront")
SENS_FIELDS = ("price", "cogs", "other_variable", "fixed_monthly", "units_per_month", "upfront")
FIELD_TR = {"price": "Satış fiyatı (birim)", "cogs": "Birim üretim maliyeti", "other_variable": "Diğer değişken maliyet (birim)",
            "fixed_monthly": "Aylık sabit gider", "upfront": "İlk yatırım", "units_per_month": "Aylık satış adedi (olgun)",
            "ramp_months": "Büyüme süresi (ay)", "ramp_start": "Başlangıç satış oranı", "months": "Ufuk (ay)",
            "discount_rate_annual": "Yıllık iskonto oranı"}
FORMULAS = [
    "Brüt kâr (birim) = fiyat − birim üretim maliyeti; brüt marj = brüt kâr / fiyat",
    "Birim katkı = fiyat − birim üretim maliyeti − diğer değişken maliyet; katkı payı oranı = birim katkı / fiyat",
    "Başabaş adedi (aylık) = aylık sabit gider / birim katkı (birim katkı ≤ 0 ise başabaş yok)",
    "Başabaş cirosu (aylık) = aylık sabit gider / katkı payı oranı",
    "Ay m satış adedi = min(1, s + (1 − s)·(m − 1)/R) × olgun adet (s: başlangıç oranı, R: büyüme süresi)",
    "Aylık net nakit = adet × birim katkı − aylık sabit gider; 0. ay = −ilk yatırım (vergi, işletme sermayesi, finansman yok)",
    "NPV = Σ CF_t / (1 + r_ay)^t, r_ay = (1 + r_yıl)^(1/12) − 1 (ay sonu nakit akışı)",
    "IRR: NPV(r) = 0 yapan aylık oran (ikiye bölme); yıllık IRR = (1 + IRR_ay)^12 − 1",
    "ROI = ufuk sonundaki kümülatif net nakit / ilk yatırım",
    "Geri ödeme = kümülatif nakdin ≥ 0 olduğu ilk ay (ay içinde doğrusal)",
]


class FinanceError(ValueError):
    code = "invalid_finance_input"


def dec(x, name: str = "değer") -> Decimal:
    if isinstance(x, bool) or x is None:
        raise FinanceError(f"{name}: sayı gerekli")
    if isinstance(x, Decimal):
        d = x
    else:
        try:
            d = D(str(x).replace(",", ".")) if isinstance(x, str) else D(str(x))
        except InvalidOperation:
            raise FinanceError(f"{name}: sayı gerekli") from None
    if not d.is_finite():
        raise FinanceError(f"{name}: sonlu sayı gerekli")
    return d


def check_fx(fx: dict | None, currency: str) -> dict | None:
    if not fx:
        return None
    try:
        frm, to, rate = str(fx["from"]).upper(), str(fx["to"]).upper(), dec(fx["rate"], "kur")
        date, source = str(fx.get("date") or ""), str(fx.get("source") or "").strip()
    except KeyError as e:
        raise FinanceError(f"kur bilgisi eksik: {e}") from None
    if frm not in CURRENCIES or to not in CURRENCIES or frm == to:
        raise FinanceError("kur: geçersiz para birimi çifti")
    if to != currency:
        raise FinanceError(f"kur hedefi model para birimi ({currency}) olmalı")
    if rate <= 0:
        raise FinanceError("kur pozitif olmalı")
    try:
        dt.date.fromisoformat(date)
    except ValueError:
        raise FinanceError("kur: tarih (YYYY-AA-GG) gerekli") from None
    if not source:
        raise FinanceError("kur: kaynak gerekli (ör. TCMB, tarih)")
    return {"from": frm, "to": to, "rate": rate, "date": date, "source": source[:200]}


def money(value, currency: str, name: str, fx: dict | None = None) -> Decimal:
    """number (model currency) or {"amount": .., "currency": ..}; other currencies need an explicit fx rate."""
    if isinstance(value, dict):
        amt, cur = value.get("amount"), str(value.get("currency") or currency).upper()
    else:
        amt, cur = value, currency
    if cur not in CURRENCIES:
        raise DimensionError(f"{name}: bilinmeyen para birimi {cur}")
    d = dec(amt, name)
    if cur != currency:
        if fx and fx["from"] == cur and fx["to"] == currency:
            return d * fx["rate"]
        raise DimensionError(f"para birimi uyuşmazlığı: {name} {cur}, model {currency}; kur (tarih ve kaynakla) girilmeden karıştırılamaz")
    return d


@dataclass(frozen=True)
class Inputs:
    currency: str
    price: Decimal
    cogs: Decimal
    other_variable: Decimal
    fixed_monthly: Decimal
    upfront: Decimal
    units_per_month: Decimal
    ramp_months: int = 0
    ramp_start: Decimal = ONE
    months: int = 36
    discount_rate_annual: Decimal = ZERO
    labels: dict = field(default_factory=dict, compare=False, hash=False)
    fx: dict | None = field(default=None, compare=False, hash=False)


def parse_inputs(raw: dict) -> Inputs:
    if not isinstance(raw, dict):
        raise FinanceError("girdiler bir nesne olmalı")
    cur = str(raw.get("currency") or "TRY").upper()
    if cur not in CURRENCIES:
        raise DimensionError(f"bilinmeyen para birimi {cur}")
    fx = check_fx(raw.get("fx"), cur)
    vals = {f: money(raw.get(f, 0), cur, FIELD_TR[f], fx) for f in MONEY_FIELDS}
    units = dec(raw.get("units_per_month", 0), FIELD_TR["units_per_month"])
    ramp = int(raw.get("ramp_months") or 0)
    start = dec(raw.get("ramp_start", 1), FIELD_TR["ramp_start"])
    months = int(raw.get("months") or 36)
    rate = dec(raw.get("discount_rate_annual", 0), FIELD_TR["discount_rate_annual"])
    if vals["price"] <= 0:
        raise FinanceError("satış fiyatı pozitif olmalı")
    for f in ("cogs", "other_variable", "fixed_monthly", "upfront"):
        if vals[f] < 0:
            raise FinanceError(f"{FIELD_TR[f]} negatif olamaz")
    if units < 0:
        raise FinanceError("satış adedi negatif olamaz")
    if not 0 <= ramp <= 120:
        raise FinanceError("büyüme süresi 0..120 ay")
    if not ZERO <= start <= ONE:
        raise FinanceError("başlangıç satış oranı 0..1 arasında olmalı")
    if not 1 <= months <= 240:
        raise FinanceError("ufuk 1..240 ay")
    if not D("-0.5") < rate <= D(5):
        raise FinanceError("yıllık iskonto oranı −0,5..5 (ör. 0,25 = %25)")
    labels = {k: (v if v in LABELS else "assumption") for k, v in (raw.get("labels") or {}).items() if k in FIELD_TR}
    return Inputs(cur, vals["price"], vals["cogs"], vals["other_variable"], vals["fixed_monthly"], vals["upfront"], units,
                  ramp, start, months, rate, labels, fx)


# ------------------------------------------------------------------ core math
def unit_economics(i: Inputs) -> dict:
    gp = i.price - i.cogs
    contrib = gp - i.other_variable
    return {"gross_profit_unit": gp, "gross_margin": gp / i.price, "contribution_unit": contrib,
            "contribution_margin": contrib / i.price, "variable_cost_unit": i.cogs + i.other_variable}


def break_even(i: Inputs) -> dict:
    ue = unit_economics(i)
    c = ue["contribution_unit"]
    if c <= 0:
        return {"never": True, "units": None, "units_ceil": None, "revenue": None,
                "reason": "birim katkı ≤ 0: her satış zarar ettirir, başabaş noktası yok"}
    units = i.fixed_monthly / c
    return {"never": False, "units": units, "units_ceil": units.to_integral_value(rounding=ROUND_CEILING),
            "revenue": i.fixed_monthly / ue["contribution_margin"], "reason": ""}


def ramp_factor(i: Inputs, m: int) -> Decimal:
    if i.ramp_months <= 0:
        return ONE
    return min(ONE, i.ramp_start + (ONE - i.ramp_start) * D(m - 1) / D(i.ramp_months))


def cash_flow(i: Inputs) -> list[dict]:
    c = unit_economics(i)["contribution_unit"]
    rows = [{"month": 0, "units": ZERO, "revenue": ZERO, "variable": ZERO, "fixed": ZERO, "net": -i.upfront, "cumulative": -i.upfront}]
    cum = -i.upfront
    for m in range(1, i.months + 1):
        u = i.units_per_month * ramp_factor(i, m)
        rev = u * i.price
        var = u * (i.cogs + i.other_variable)
        net = u * c - i.fixed_monthly
        cum += net
        rows.append({"month": m, "units": u, "revenue": rev, "variable": var, "fixed": i.fixed_monthly, "net": net, "cumulative": cum})
    return rows


def monthly_rate(annual: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 34
        return (ONE + annual) ** (ONE / D(12)) - ONE


def npv(flows: list[Decimal], r_month: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 34
        base = ONE + r_month
        total, disc = ZERO, ONE
        for cf in flows:
            total += cf / disc
            disc *= base
        return total


def irr(flows: list[Decimal]) -> dict:
    signs = [cf > 0 for cf in flows if cf != 0]
    if not signs or all(signs) or not any(signs):
        return {"monthly": None, "annual": None, "note": "nakit akışında işaret değişimi yok: IRR tanımsız"}
    changes = sum(1 for a, b in zip(signs, signs[1:]) if a != b)
    multi = "nakit akışında birden fazla işaret değişimi var; birden çok IRR olabilir (en düşük oranlı kök verildi)" if changes > 1 else ""
    # bracket the root on a grid (the lowest-rate sign change), then bisect
    grid = [D(x) for x in ("-0.9999", "-0.99", "-0.9", "-0.75", "-0.5", "-0.25", "-0.1", "-0.05", "-0.01", "0", "0.005", "0.01",
                           "0.02", "0.05", "0.1", "0.15", "0.2", "0.3", "0.5", "0.75", "1", "2", "5", "10", "100", "1000", "1e4",
                           "1e6", "1e9", "1e12")]
    vals = [npv(flows, g) for g in grid]
    bracket = None
    for k, (g, v) in enumerate(zip(grid, vals)):
        if v == 0:
            with localcontext() as ctx:
                ctx.prec = 34
                return {"monthly": g, "annual": (ONE + g) ** 12 - ONE, "note": multi}
        if k and (vals[k - 1] > 0) != (v > 0):
            bracket = (grid[k - 1], vals[k - 1], g)
            break
    if bracket is None:
        return {"monthly": None, "annual": None, "note": "IRR aylık −%99,99 … 10¹⁴ % aralığında bulunamadı"}
    lo, f_lo, hi = bracket
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(flows, mid)
        if f_mid == 0 or (hi - lo) < D("1e-18"):
            break
        if (f_mid > 0) == (f_lo > 0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    m = (lo + hi) / 2
    with localcontext() as ctx:
        ctx.prec = 34
        annual = (ONE + m) ** 12 - ONE
    return {"monthly": m, "annual": annual, "note": multi}


def payback(rows: list[dict]) -> Decimal | None:
    prev = rows[0]["cumulative"]
    if prev >= 0:
        return ZERO
    for r in rows[1:]:
        if r["cumulative"] >= 0:
            return D(r["month"] - 1) + (-prev) / r["net"] if r["net"] > 0 else D(r["month"])
        prev = r["cumulative"]
    return None


def metric(i: Inputs, name: str) -> Decimal | None:
    rows = cash_flow(i)
    if name == "npv":
        return npv([r["net"] for r in rows], monthly_rate(i.discount_rate_annual))
    if name == "profit":
        return rows[-1]["cumulative"]
    if name == "break_even_units":
        return break_even(i)["units"]
    raise FinanceError(f"bilinmeyen ölçüt {name}")


def sensitivity(i: Inputs, pct: Decimal, name: str = "npv") -> list[dict]:
    if not ZERO < pct < ONE:
        raise FinanceError("duyarlılık yüzdesi 0..1 arasında (ör. 0,2 = ±%20)")
    base = metric(i, name)
    out = []
    for f in SENS_FIELDS:
        v = getattr(i, f)
        lo_i, hi_i = replace(i, **{f: v * (ONE - pct)}), replace(i, **{f: v * (ONE + pct)})
        try:
            lo, hi = metric(lo_i, name), metric(hi_i, name)
        except FinanceError:
            lo = hi = None
        swing = abs(hi - lo) if lo is not None and hi is not None else None
        out.append({"field": f, "label": FIELD_TR[f], "base_value": v, "low_value": v * (ONE - pct), "high_value": v * (ONE + pct),
                    "metric_low": lo, "metric_high": hi, "swing": swing, "base_metric": base})
    out.sort(key=lambda r: -(r["swing"] if r["swing"] is not None else D(-1)))
    return out


DEFAULT_SCENARIOS = {
    "worst": {"price": D("0.9"), "units_per_month": D("0.7"), "cogs": D("1.1"), "other_variable": D("1.1"), "fixed_monthly": D("1.1"), "upfront": D("1.15")},
    "base": {},
    "best": {"price": D("1.05"), "units_per_month": D("1.2"), "cogs": D("0.95"), "other_variable": D("0.95"), "fixed_monthly": D("0.95"), "upfront": D("0.95")},
}


def apply_factors(i: Inputs, factors: dict) -> Inputs:
    ch = {}
    for f, k in factors.items():
        if f not in SENS_FIELDS:
            raise FinanceError(f"senaryo çarpanı yalnızca {', '.join(SENS_FIELDS)} için")
        k = dec(k, f"{f} çarpanı")
        if k < 0:
            raise FinanceError("senaryo çarpanı negatif olamaz")
        ch[f] = getattr(i, f) * k
    if "price" in ch and ch["price"] <= 0:
        raise FinanceError("senaryoda fiyat pozitif kalmalı")
    return replace(i, **ch)


def summarize(i: Inputs) -> dict:
    rows = cash_flow(i)
    flows = [r["net"] for r in rows]
    be = break_even(i)
    return {"npv": npv(flows, monthly_rate(i.discount_rate_annual)), "profit": rows[-1]["cumulative"], "payback_month": payback(rows),
            "break_even_units": be["units"], "never_breaks_even": be["never"], "irr": irr(flows),
            "roi": rows[-1]["cumulative"] / i.upfront if i.upfront > 0 else None}


def scenarios(i: Inputs, custom: dict | None = None) -> dict:
    specs = {k: dict(v) for k, v in DEFAULT_SCENARIOS.items()}
    for k, v in (custom or {}).items():
        if k not in specs or not isinstance(v, dict):
            raise FinanceError("senaryolar: worst / base / best")
        specs[k] = v
    return {k: {"factors": {f: x for f, x in v.items()}, **summarize(apply_factors(i, v))} for k, v in specs.items()}


def tco(purchase: Decimal, operation_year: Decimal, maintenance_year: Decimal, years: int, discount_rate: Decimal = ZERO,
        escalation: Decimal = ZERO) -> dict:
    if not 1 <= years <= 50:
        raise FinanceError("TCO süresi 1..50 yıl")
    for n, v in (("satın alma", purchase), ("işletme", operation_year), ("bakım", maintenance_year)):
        if v < 0:
            raise FinanceError(f"{n} gideri negatif olamaz")
    rows, nominal, discounted = [], purchase, purchase
    for y in range(1, years + 1):
        g = (ONE + escalation) ** (y - 1)
        cost = (operation_year + maintenance_year) * g
        disc = cost / (ONE + discount_rate) ** y
        nominal += cost
        discounted += disc
        rows.append({"year": y, "operation": operation_year * g, "maintenance": maintenance_year * g, "cost": cost, "discounted": disc})
    return {"purchase": purchase, "rows": rows, "nominal_total": nominal, "discounted_total": discounted, "per_year": nominal / D(years)}


def bom_total(items: list[dict], currency: str, fx: dict | None = None) -> dict:
    lines, total = [], ZERO
    for k, it in enumerate(items):
        qty = dec(it.get("qty", 1), f"satır {k + 1} adet")
        if qty < 0:
            raise FinanceError("adet negatif olamaz")
        unit = money({"amount": it.get("unit_cost", 0), "currency": it.get("currency") or currency}, currency, f"satır {k + 1} ({it.get('title', '')})", fx)
        line = qty * unit
        total += line
        lines.append({"title": str(it.get("title", ""))[:200], "qty": qty, "unit_cost": unit, "line_total": line,
                      "status": it.get("status", ""), "price_status": it.get("price_status", "assumption")})
    return {"currency": currency, "lines": lines, "total": total,
            "to_buy_total": sum((ln["line_total"] for ln in lines if ln["status"] == "to_buy"), ZERO),
            "unverified_price_lines": sum(1 for ln in lines if ln["price_status"] != "verified")}


# ------------------------------------------------------------------ serialisation
def q(x, places=2):
    if x is None:
        return None
    if isinstance(x, Decimal):
        return float(x.quantize(D(1).scaleb(-places), rounding=ROUND_HALF_UP))
    return x


def assumptions(i: Inputs) -> list[dict]:
    out = []
    for f in FIELD_TR:
        v = getattr(i, f)
        lab = i.labels.get(f, "assumption")
        out.append({"field": f, "label": FIELD_TR[f], "value": q(v, 4) if isinstance(v, Decimal) else v,
                    "status": lab, "status_tr": LABEL_TR[lab]})
    if i.fx:
        out.append({"field": "fx", "label": f"Kur {i.fx['from']}→{i.fx['to']}", "value": q(i.fx["rate"], 6), "status": "verified",
                    "status_tr": f"Kullanıcı kaynağı: {i.fx['source']} ({i.fx['date']})"})
    return out


def run_model(raw: dict) -> dict:
    i = parse_inputs(raw)
    ue, be, rows = unit_economics(i), break_even(i), cash_flow(i)
    flows = [r["net"] for r in rows]
    r_m = monthly_rate(i.discount_rate_annual)
    ir = irr(flows)
    pb = payback(rows)
    warnings = []
    if be["never"]:
        warnings.append(be["reason"])
    if sum(1 for f in FIELD_TR if i.labels.get(f, "assumption") != "verified") > 0:
        warnings.append("Girdilerin bir kısmı doğrulanmamış varsayım ya da model önerisi; sonuç senaryodur.")
    if ir["note"]:
        warnings.append(ir["note"])
    return {
        "currency": i.currency,
        "unit_economics": {k: q(v, 4 if "margin" in k else 2) for k, v in ue.items()},
        "break_even": {"never": be["never"], "units_per_month": q(be["units"], 2), "units_ceil": q(be["units_ceil"], 0),
                       "revenue_per_month": q(be["revenue"], 2), "reason": be["reason"]},
        "cash_flow": [{k: (q(v, 2) if isinstance(v, Decimal) else v) for k, v in r.items()} for r in rows],
        "totals": {"revenue": q(sum((r["revenue"] for r in rows), ZERO)), "variable": q(sum((r["variable"] for r in rows), ZERO)),
                   "fixed": q(sum((r["fixed"] for r in rows), ZERO)), "net_cumulative": q(rows[-1]["cumulative"])},
        "npv": q(npv(flows, r_m)), "monthly_discount_rate": q(r_m, 6),
        "irr_monthly": q(ir["monthly"], 6), "irr_annual": q(ir["annual"], 4),
        "roi": q(rows[-1]["cumulative"] / i.upfront, 4) if i.upfront > 0 else None,
        "payback_month": q(pb, 2) if pb is not None else None,
        "formulas": FORMULAS, "assumptions": assumptions(i), "warnings": warnings, "disclaimer": DISCLAIMER,
        "provenance": "computed",
    }


def run_sensitivity(raw: dict, pct, name: str = "npv") -> dict:
    i = parse_inputs(raw)
    rows = sensitivity(i, dec(pct, "yüzde"), name)
    return {"metric": name, "pct": q(dec(pct), 4), "currency": i.currency,
            "rows": [{k: (q(v, 2) if isinstance(v, Decimal) else v) for k, v in r.items()} for r in rows],
            "note": "Her girdi tek tek ±yüzde değiştirildi (diğerleri sabit). Çubuk uzunluğu = ölçütteki salınım.",
            "assumptions": assumptions(i), "disclaimer": DISCLAIMER, "provenance": "computed"}


def run_scenarios(raw: dict, custom: dict | None = None) -> dict:
    i = parse_inputs(raw)
    sc = scenarios(i, custom)
    out = {}
    for k, v in sc.items():
        out[k] = {"factors": {f: q(dec(x), 4) for f, x in v["factors"].items()}, "npv": q(v["npv"]), "profit": q(v["profit"]),
                  "payback_month": q(v["payback_month"], 2) if v["payback_month"] is not None else None,
                  "break_even_units": q(v["break_even_units"], 2), "never_breaks_even": v["never_breaks_even"],
                  "irr_annual": q(v["irr"]["annual"], 4), "roi": q(v["roi"], 4)}
    return {"currency": i.currency, "scenarios": out, "assumptions": assumptions(i), "disclaimer": DISCLAIMER,
            "note": "Kötü/temel/iyi senaryolar çarpanlarla üretilir; olasılık değildir.", "provenance": "scenario"}
