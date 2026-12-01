"""Optional public academic-metadata adapters (V1.5): Crossref, arXiv, OpenAlex.

Rules (checked 2026-12-01 against the providers' published terms; see
docs/releases/V1_5_0_RELEASE_REPORT.md for sources):
  * Crossref REST public pool: no contact details required; ≤ 5 req/s for DOI
    lookups and ≤ 1 req/s for queries, concurrency 1; back off on HTTP 429.
    We do NOT join the polite pool because that needs the user's e-mail.
  * arXiv API: one request every 3 s, a single connection; back off on 429/503.
  * OpenAlex: an API key is required since 2026-02-13 (free key from the user).
OFF by default. Each call is user-initiated, shows the exact URL first
(preview), sends only the identifier/query the user typed (no personal data, no
token), never follows redirects to other hosts, caps response size, and paid /
access-controlled full texts are never fetched — metadata only."""
from __future__ import annotations

import asyncio
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote, urlencode

import httpx

USER_AGENT = "LocalLearningStudio/2.0 (personal non-commercial research tool; local)"
MAX_BYTES = 1_000_000
POLICY = {  # min seconds between requests, daily cap (own safety margin below provider limits)
    "crossref": {"host": "api.crossref.org", "min_interval_doi": 0.25, "min_interval_query": 1.1, "daily": 500},
    "arxiv": {"host": "export.arxiv.org", "min_interval_doi": 3.1, "min_interval_query": 3.1, "daily": 300},
    "openalex": {"host": "api.openalex.org", "min_interval_doi": 0.2, "min_interval_query": 0.2, "daily": 500},
}
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


class AdapterError(RuntimeError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.status = code, status


class Throttle:
    def __init__(self):
        self.locks = {k: asyncio.Lock() for k in POLICY}
        self.last = {k: 0.0 for k in POLICY}
        self.day = {k: (time.strftime("%Y-%m-%d"), 0) for k in POLICY}
        self.backoff_until = {k: 0.0 for k in POLICY}

    def count(self, name: str) -> int:
        d, n = self.day[name]
        return n if d == time.strftime("%Y-%m-%d") else 0


def build_url(adapter: str, kind: str, value: str, api_key: str | None = None) -> str:
    value = (value or "").strip()
    if not value or len(value) > 300:
        raise AdapterError("invalid_query", "boş ya da çok uzun sorgu")
    if adapter == "crossref":
        if kind == "doi":
            return f"https://api.crossref.org/works/{quote(value, safe='/')}"
        return "https://api.crossref.org/works?" + urlencode({"query.bibliographic": value, "rows": 5,
                                                             "select": "DOI,title,author,issued,container-title,type"})
    if adapter == "arxiv":
        if kind == "doi":  # arXiv id
            return "https://export.arxiv.org/api/query?" + urlencode({"id_list": value, "max_results": 1})
        return "https://export.arxiv.org/api/query?" + urlencode({"search_query": f"all:{value}", "start": 0, "max_results": 5})
    if adapter == "openalex":
        params = {"api_key": api_key} if api_key else {}
        if kind == "doi":
            return f"https://api.openalex.org/works/doi:{quote(value, safe='/')}" + ("?" + urlencode(params) if params else "")
        return "https://api.openalex.org/works?" + urlencode({"search": value, "per-page": 5, **params})
    raise AdapterError("unknown_adapter", adapter)


def redact(url: str) -> str:
    return url.split("api_key=")[0] + "api_key=***" if "api_key=" in url else url


def parse_crossref(data: dict) -> list[dict]:
    items = data.get("message", {}).get("items") if isinstance(data.get("message"), dict) and "items" in data["message"] else [data.get("message", {})]
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        issued = (it.get("issued") or {}).get("date-parts") or [[None]]
        out.append({"title": " ".join(it.get("title") or [])[:200], "authors": [" ".join(x for x in (a.get("given"), a.get("family")) if x)
                                                                             for a in it.get("author") or []][:60],
                    "year": issued[0][0] if issued and issued[0] else None, "venue": " ".join(it.get("container-title") or [])[:200],
                    "doi": it.get("DOI") or "", "type": it.get("type") or "", "source": "crossref"})
    return [x for x in out if x["title"]]


def parse_arxiv(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)  # Atom feed from arXiv (no DTD / entities processed by ElementTree's default parser)
    out = []
    for e in root.findall("a:entry", ATOM):
        idurl = (e.findtext("a:id", "", ATOM) or "").strip()
        aid = idurl.rsplit("/abs/", 1)[-1] if "/abs/" in idurl else ""
        out.append({"title": " ".join((e.findtext("a:title", "", ATOM) or "").split())[:200],
                    "authors": [(a.findtext("a:name", "", ATOM) or "").strip() for a in e.findall("a:author", ATOM)][:60],
                    "year": int((e.findtext("a:published", "", ATOM) or "0000")[:4] or 0) or None,
                    "abstract": " ".join((e.findtext("a:summary", "", ATOM) or "").split())[:3000],
                    "arxiv_id": aid.split("v")[0] if aid else "", "doi": e.findtext("arxiv:doi", "", ATOM) or "", "venue": "arXiv",
                    "source": "arxiv"})
    return [x for x in out if x["title"] and x["title"].lower() != "error"]


def parse_openalex(data: dict) -> list[dict]:
    items = data.get("results") if "results" in data else [data]
    out = []
    for it in items or []:
        out.append({"title": (it.get("display_name") or "")[:200],
                    "authors": [(a.get("author") or {}).get("display_name", "") for a in it.get("authorships") or []][:60],
                    "year": it.get("publication_year"), "doi": (it.get("doi") or "").replace("https://doi.org/", ""),
                    "venue": (((it.get("primary_location") or {}).get("source") or {}).get("display_name") or "")[:200],
                    "source": "openalex"})
    return [x for x in out if x["title"]]


async def fetch(adapter: str, kind: str, value: str, throttle: Throttle, *, api_key: str | None = None,
                transport: httpx.AsyncBaseTransport | None = None) -> dict:
    pol = POLICY[adapter]
    if adapter == "openalex" and not api_key:
        raise AdapterError("api_key_required", "OpenAlex 13 Şubat 2026'dan beri API anahtarı istiyor (ücretsiz, openalex.org/settings/api). "
                           "Anahtarı Ayarlar'dan girin.", 400)
    url = build_url(adapter, kind, value, api_key)
    async with throttle.locks[adapter]:  # single connection per provider
        now = time.monotonic()
        if now < throttle.backoff_until[adapter]:
            raise AdapterError("backoff", f"{adapter} geçici olarak sınırladı; {int(throttle.backoff_until[adapter] - now)} sn sonra deneyin", 429)
        day, n = throttle.day[adapter]
        today = time.strftime("%Y-%m-%d")
        if day != today:
            day, n = today, 0
        if n >= pol["daily"]:
            raise AdapterError("daily_cap", f"{adapter} için günlük {pol['daily']} istek sınırı doldu", 429)
        wait = pol["min_interval_doi" if kind == "doi" else "min_interval_query"] - (now - throttle.last[adapter])
        if wait > 0:
            await asyncio.sleep(wait)
        throttle.last[adapter] = time.monotonic()
        throttle.day[adapter] = (day, n + 1)
        async with httpx.AsyncClient(transport=transport, timeout=15.0, follow_redirects=False,
                                     headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/atom+xml"}) as c:
            try:
                r = await c.get(url)
            except httpx.HTTPError as e:
                raise AdapterError("network_error", f"{adapter}: bağlantı hatası ({type(e).__name__})", 502) from None
        if r.status_code in (429, 503):
            retry = float(r.headers.get("retry-after", "30") or 30) if r.headers.get("retry-after", "").isdigit() else 60.0
            throttle.backoff_until[adapter] = time.monotonic() + min(retry, 600)
            raise AdapterError("rate_limited", f"{adapter} oran sınırı (HTTP {r.status_code}); bekleniyor", 429)
        if r.status_code == 404:
            return {"adapter": adapter, "url": redact(url), "items": []}
        if r.status_code >= 300:
            raise AdapterError("provider_error", f"{adapter}: HTTP {r.status_code}", 502)
        if len(r.content) > MAX_BYTES:
            raise AdapterError("too_large", "yanıt çok büyük", 502)
        if adapter == "arxiv":
            items = parse_arxiv(r.text)
        else:
            data = r.json()
            items = parse_crossref(data) if adapter == "crossref" else parse_openalex(data)
    return {"adapter": adapter, "url": redact(url), "items": items[:5], "retrieved_at": time.strftime("%Y-%m-%d %H:%M"),
            "rate_limit": {k: v for k, v in r.headers.items() if k.lower().startswith("x-rate-limit")}}
