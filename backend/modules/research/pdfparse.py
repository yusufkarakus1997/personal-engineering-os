"""Paper PDF → pages, metadata, sections, references, formulas, captions (V1.5).

Local only (poppler's pdftotext/pdfinfo, no network). Every extracted item keeps
its page number so answers and notes can cite "s. N". Heuristics are labelled
as such; the user can correct the metadata."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

MAX_PAGES = 300
MAX_PAGE_CHARS = 20_000
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+[^\s\"<>.,;)\]])", re.I)
ARXIV_RE = re.compile(r"arXiv:\s*(\d{4}\.\d{4,5})(v\d+)?", re.I)
YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")
SECTION_KINDS = [
    ("abstract", r"abstract|özet"), ("introduction", r"introduction|giriş"),
    ("related", r"related work|background|literature review|literatür( taraması)?|ilgili çalışmalar"),
    ("method", r"method(s|ology)?|approach|proposed method|system (design|overview)|yöntem|metot|materyal ve yöntem"),
    ("experiments", r"experiments?|experimental (setup|results)|evaluation|deneyler?|deneysel (çalışma|sonuçlar)"),
    ("results", r"results?( and discussion)?|bulgular|sonuçlar ve tartışma"), ("discussion", r"discussion|tartışma"),
    ("limitations", r"limitations?|threats to validity|sınırlılıklar|kısıtlar"),
    ("conclusion", r"conclusions?( and future work)?|future work|sonuç(lar)?|sonuç ve öneriler"),
    ("references", r"references|bibliography|kaynakça|kaynaklar"), ("acknowledgements", r"acknowledg(e)?ments?|teşekkür"),
]
HEAD_RE = re.compile(r"^\s*(?:(?:\d+|[IVX]+)(?:\.\d+)*\.?\s+)?(" + "|".join(p for _, p in SECTION_KINDS) + r")\s*:?\s*$", re.I)
CAPTION_RE = re.compile(r"^\s*(Table|Tablo|Fig\.|Figure|Şekil)\s*(\d+)\s*[.:]\s*(.{3,300})", re.I)
EQ_NUM_RE = re.compile(r"\(\s*\d{1,3}\s*\)\s*$")
MATHY = set("=∑∫∂√≤≥≈±×·αβγδεθλμσφωΔΣΩ^_\\")


class PdfError(ValueError):
    code = "invalid_pdf"


def run_poppler(data: bytes, timeout: float = 60.0) -> tuple[list[str], dict]:
    if not data.startswith(b"%PDF-"):
        raise PdfError("PDF değil")
    exe, info_exe = shutil.which("pdftotext"), shutil.which("pdfinfo")
    if not exe:
        raise PdfError("pdftotext yok (poppler-utils)")
    with tempfile.TemporaryDirectory(prefix="ult-paper-") as d:
        src = Path(d) / "in.pdf"
        src.write_bytes(data)
        r = subprocess.run([exe, "-layout", "-enc", "UTF-8", "-l", str(MAX_PAGES), str(src), "-"], capture_output=True,
                           timeout=timeout, check=False)
        if r.returncode != 0:
            raise PdfError("PDF okunamadı (şifreli ya da bozuk olabilir)")
        pages = r.stdout.decode("utf-8", "replace").split("\f")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        info = {}
        if info_exe:
            ri = subprocess.run([info_exe, "-enc", "UTF-8", str(src)], capture_output=True, timeout=30, check=False)
            for ln in ri.stdout.decode("utf-8", "replace").splitlines():
                k, _, v = ln.partition(":")
                if k.strip() in ("Title", "Author", "Pages", "CreationDate", "Subject", "Keywords"):
                    info[k.strip()] = v.strip()[:500]
    return [p[:MAX_PAGE_CHARS] for p in pages[:MAX_PAGES]], info


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def metadata(pages: list[str], info: dict) -> dict:
    first = pages[0] if pages else ""
    lines = [_clean(x) for x in first.splitlines() if _clean(x)]
    title = info.get("Title") or ""
    looks_like_file = re.search(r"\.(pdf|dvi|tex|html?|docx?|odt|rtf)$", title, re.I) or title.lower().startswith(("microsoft", "untitled"))
    if not title or len(title) < 8 or looks_like_file:
        cand = [ln for ln in lines[:12] if 8 <= len(ln) <= 200 and not DOI_RE.search(ln) and not ln.lower().startswith(("arxiv", "http", "vol", "journal"))]
        title = cand[0] if cand else ""
    authors = [a.strip() for a in re.split(r",| and |;", info.get("Author") or "") if a.strip()][:30]
    text_head = "\n".join(pages[:2])
    doi = DOI_RE.search(text_head)
    arx = ARXIV_RE.search(text_head)
    year = None
    m = re.search(r"(19|20)\d\d", info.get("CreationDate") or "")
    years = [int(y) for y in YEAR_RE.findall(first)]
    if years:
        year = max(set(years), key=years.count)
    elif m:
        year = int(m.group(0))
    abstract = ""
    for i, ln in enumerate(lines[:80]):
        if re.match(r"^(abstract|özet)\b", ln, re.I):
            rest = re.sub(r"^(abstract|özet)\s*[—:.-]?\s*", "", ln, flags=re.I)
            body = [rest] if rest else []
            for nxt in lines[i + 1:i + 40]:
                if HEAD_RE.match(nxt) or re.match(r"^(keywords|index terms|anahtar kelimeler)", nxt, re.I):
                    break
                body.append(nxt)
            abstract = _clean(" ".join(body))[:3000]
            break
    kw = []
    kwm = re.search(r"(keywords|index terms|anahtar kelimeler)\s*[—:.-]\s*(.+)", text_head, re.I)
    if kwm:
        kw = [k.strip(" .") for k in re.split(r"[,;·]", kwm.group(2).splitlines()[0]) if 1 < len(k.strip()) < 60][:15]
    return {"title": title[:200], "authors": authors, "year": year, "doi": doi.group(1).rstrip(".") if doi else "",
            "arxiv_id": arx.group(1) if arx else "", "abstract": abstract, "keywords": kw,
            "heuristic": "Başlık/yazar/yıl PDF metninden sezgisel çıkarıldı; kontrol edip düzeltin."}


def sections(pages: list[str]) -> list[dict]:
    out = []
    for pi, page in enumerate(pages, start=1):
        for ln in page.splitlines():
            s = _clean(ln)
            if not s or len(s) > 60:
                continue
            m = HEAD_RE.match(s)
            if m:
                word = m.group(1).lower()
                kind = next((k for k, p in SECTION_KINDS if re.fullmatch(p, word, re.I)), "other")
                if not out or out[-1]["kind"] != kind:
                    out.append({"name": s[:80], "kind": kind, "page": pi})
    return out


def references(pages: list[str], secs: list[dict], limit: int = 400) -> list[dict]:
    ref_sec = [s for s in secs if s["kind"] == "references"]
    if not ref_sec:
        return []
    start = ref_sec[-1]["page"]
    text = "\n".join(pages[start - 1:])
    idx = re.search(r"^\s*(?:\d+\.?\s+)?(references|bibliography|kaynakça|kaynaklar)\s*$", text, re.I | re.M)
    if idx:
        text = text[idx.end():]
    entries: list[str] = []
    if re.search(r"^\s*\[\d+\]", text, re.M):
        parts = re.split(r"^\s*\[(\d+)\]\s*", text, flags=re.M)
        for i in range(1, len(parts) - 1, 2):
            entries.append(_clean(parts[i + 1]))
    elif re.search(r"^\s*\d{1,3}\.\s+[A-Z]", text, re.M):
        parts = re.split(r"^\s*(\d{1,3})\.\s+", text, flags=re.M)
        for i in range(1, len(parts) - 1, 2):
            entries.append(_clean(parts[i + 1]))
    else:
        entries = [_clean(b) for b in re.split(r"\n\s*\n", text) if len(_clean(b)) > 30]
    out = []
    for n, e in enumerate(entries[:limit], start=1):
        if len(e) < 15:
            continue
        doi = DOI_RE.search(e)
        yr = YEAR_RE.findall(e)
        out.append({"number": n, "raw": e[:1500], "doi": doi.group(1).rstrip(".") if doi else "", "year": int(yr[0]) if yr else None,
                    "page": start})
    return out


def extracts(pages: list[str]) -> list[dict]:
    out = []
    for pi, page in enumerate(pages, start=1):
        for ln in page.splitlines():
            s = ln.strip()
            if not s:
                continue
            cm = CAPTION_RE.match(s)
            if cm:
                kind = "table" if cm.group(1).lower().startswith("tab") else "figure"
                out.append({"kind": kind, "page": pi, "label": f"{cm.group(1)} {cm.group(2)}", "text": _clean(cm.group(3))[:400]})
                continue
            mathy = sum(ch in MATHY for ch in s)
            if len(s) <= 160 and (EQ_NUM_RE.search(s) and mathy >= 1 or mathy >= 4):
                out.append({"kind": "formula", "page": pi, "label": "", "text": _clean(s)[:300]})
    return out[:500]


def parse_pdf(data: bytes) -> dict:
    pages, info = run_poppler(data)
    if not any(p.strip() for p in pages):
        raise PdfError("PDF'te metin yok (taranmış görüntü olabilir; OCR bu sürümde yok)")
    secs = sections(pages)
    return {"pages": pages, "meta": metadata(pages, info), "sections": secs, "references": references(pages, secs),
            "extracts": extracts(pages), "pdfinfo": info}
