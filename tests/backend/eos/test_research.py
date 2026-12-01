"""V1.5 Academic Research Studio. The paper below is a SYNTHETIC PDF generated for the test;
network adapters are exercised with httpx.MockTransport (no real network)."""
from __future__ import annotations

import base64
import json
import shutil
import time

import httpx
import pytest

pytestmark = pytest.mark.anyio
needs_chrome = pytest.mark.skipif(not shutil.which("google-chrome") or not shutil.which("pdftotext"), reason="needs Chrome + pdftotext")

PAPER_HTML = """<!doctype html><meta charset=utf-8><style>body{font:12px serif} .pb{page-break-before:always}</style>
<p>Adaptive Kalman Filtering for Wheel Odometry Fusion</p>
<p>Ayse Yilmaz, Mehmet Demir</p>
<p>doi: 10.1234/sentetik.2025.001</p>
<p>Abstract</p><p>We propose an adaptive Kalman filter that fuses wheel odometry and IMU data for agricultural robots. The method reduces position RMSE by 32 percent on rough terrain.</p>
<p>Keywords: Kalman filter, sensor fusion, odometry</p>
<p>1 Introduction</p><p>Wheel slip corrupts odometry on rough terrain. Prior work uses fixed noise covariances.</p>
<div class=pb></div>
<p>2 Method</p><p>The process noise covariance Q is adapted from the innovation sequence.</p>
<p>x_k = F x_{k-1} + B u_k + w_k        (1)</p>
<p>Table 1: Position RMSE on three terrains.</p>
<p>3 Results</p><p>On rough terrain the adaptive filter reached 0.21 m RMSE versus 0.31 m for the fixed filter.</p>
<p>Figure 2. Trajectories on the slope scenario.</p>
<div class=pb></div>
<p>4 Limitations</p><p>Experiments used a single robot platform and only 3 terrain types.</p>
<p>5 Conclusion</p><p>Adaptive covariance estimation improves odometry fusion.</p>
<p>References</p>
<p>[1] R. E. Kalman, A new approach to linear filtering and prediction problems, 1960. doi: 10.1115/1.3662552</p>
<p>[2] S. Thrun, W. Burgard, D. Fox, Probabilistic Robotics, MIT Press, 2005.</p>
"""


def _pdf():
    from backend.notes import html_to_pdf
    return html_to_pdf(PAPER_HTML)


async def _add(api):
    r = await api.post("/api/os/research/papers", json={"file_name": "adaptive_kf.pdf", "pdf_base64": base64.b64encode(_pdf()).decode()})
    assert r.status_code == 200, r.text
    return r.json()


@needs_chrome
async def test_pdf_import_keeps_pages_sections_references_and_extracts(api):
    res = await _add(api)
    p = res["paper"]
    assert p["title"].startswith("Adaptive Kalman Filtering") and p["doi"] == "10.1234/sentetik.2025.001"
    assert p["provenance"] == "imported" and p["page_count"] == res["pages"] == 3
    kinds = [s["kind"] for s in p["sections"]]
    assert kinds[:2] == ["abstract", "introduction"] and {"method", "results", "limitations", "conclusion", "references"} <= set(kinds)
    assert {s["kind"]: s["page"] for s in p["sections"]}["limitations"] == 3
    refs = (await api.get(f"/api/os/research/e/reference?paper_id={p['id']}")).json()["items"]
    assert len(refs) == 2 and any(r["doi"] == "10.1115/1.3662552" for r in refs) and {r["year"] for r in refs} == {1960, 2005}
    ex = (await api.get(f"/api/os/research/e/extract?paper_id={p['id']}")).json()["items"]
    assert {e["kind"] for e in ex} == {"formula", "table", "figure"}
    assert [e["page"] for e in ex if e["kind"] == "table"] == [2]
    dup = await api.post("/api/os/research/papers", json={"file_name": "again.pdf", "pdf_base64": base64.b64encode(_pdf()).decode()})
    assert dup.status_code == 409
    bad = await api.post("/api/os/research/papers", json={"file_name": "x.pdf", "pdf_base64": base64.b64encode(b"not a pdf").decode()})
    assert bad.status_code == 422


@needs_chrome
async def test_ask_cites_only_retrieved_pages_and_never_invents(api, fake):
    await _add(api)
    fake.responder = lambda payload: json.dumps({"answer": "Uyarlamalı filtre engebeli zeminde 0,21 m RMSE elde etti.", "citations": [1, 9],
                                                 "insufficient": False})
    r = (await api.post("/api/os/research/ask", json={"question": "rough terrain RMSE adaptive filter"})).json()
    assert r["citations"] == [1] and r["dropped_citations"] == 1 and r["provenance"] == "model"
    assert any(x["page"] == 2 and "0.21" in x["text"] for x in r["sources"])  # the results page is retrieved with its page number
    calls = fake.chat_calls
    none = (await api.post("/api/os/research/ask", json={"question": "quantum chromodynamics lattice"})).json()
    assert none["insufficient"] and not none["answer"] and fake.chat_calls == calls  # nothing retrieved: no model call
    fake.responder = lambda payload: json.dumps({"answer": "", "citations": [], "insufficient": True})
    ins = (await api.post("/api/os/research/ask", json={"question": "terrain types limitations"})).json()
    assert ins["insufficient"] and ins["answer"] == ""


@needs_chrome
async def test_section_summary_requires_page_references(api, fake):
    res = await _add(api)
    fake.responder = lambda payload: json.dumps({"bullets": [{"text": "Q yenilik dizisinden uyarlanır.", "pages": [2]},
                                                             {"text": "Sayfasız iddia.", "pages": []},
                                                             {"text": "Yanlış sayfa.", "pages": [7]}]})
    s = (await api.post(f"/api/os/research/papers/{res['paper']['id']}/summarize", json={"section": "method"})).json()
    assert [b["text"] for b in s["bullets"]] == ["Q yenilik dizisinden uyarlanır."] and s["dropped_without_page"] == 2
    note = (await api.get(f"/api/os/research/e/note/{s['note_id']}")).json()
    assert note["provenance"] == "model" and "(s. 2)" in note["text"]


async def test_gap_rules_export_and_templates(api):
    async def post(kind, body):
        r = await api.post(f"/api/os/research/e/{kind}", json=body)
        assert r.status_code == 200, r.text
        return r.json()
    p1 = await post("paper", {"title": "Odometry {fusion} & 100% slip_test", "authors": ["Ayşe Yılmaz", "Can Öz"], "year": 2024,
                              "venue": "Sentetik Dergi", "doi": "10.1234/x.1", "status": "read"})
    p2 = await post("paper", {"title": "Attention-like filters", "authors": ["B. Kaya"], "year": 2023, "arxiv_id": "2301.00001"})
    proj = await post("project", {"title": "Tarım robotu lokalizasyonu", "question": "Kayma altında EKF nasıl uyarlanır?",
                                  "hypotheses": ["Uyarlamalı Q hatayı azaltır"], "paper_ids": [p1["id"], p2["id"]],
                                  "search_log": [{"date": "2026-11-20", "database": "Google Scholar", "query": "adaptive EKF slip"}]})
    await post("note", {"title": "Boşluk?", "project_id": proj["id"], "kind": "gap_candidate", "text": "Eğimli arazide uyarlamalı EKF çalışılmamış olabilir."})
    gap = (await api.get(f"/api/os/research/projects/{proj['id']}/gap")).json()
    assert not gap["sufficient"] and "yetersiz" in gap["label"]
    assert [c["ok"] for c in gap["checks"]] == [False, False, False, True]
    bib = (await api.get("/api/os/research/export/bibtex")).text
    assert "@article{yilmaz2024odometry," in bib and r"\{fusion\} \& 100\% slip\_test" in bib and "archivePrefix = {arXiv}" in bib
    md = (await api.get(f"/api/os/research/export/markdown?project_id={proj['id']}")).text
    assert "Ayşe Yılmaz, Can Öz (2024)" in md and "https://doi.org/10.1234/x.1" in md
    t = (await api.get(f"/api/os/research/projects/{proj['id']}/template/tubitak")).text
    assert "Resmî bir form değildir" in t and "Kanıt yetersiz" in t and "H1: Uyarlamalı Q" in t
    assert "## 6. Kaynaklar" in t and "Teknik rapor" in (await api.get(f"/api/os/research/projects/{proj['id']}/template/technical")).text


CROSSREF = {"status": "ok", "message": {"DOI": "10.1115/1.3662552", "title": ["A New Approach to Linear Filtering and Prediction Problems"],
                                        "author": [{"given": "R. E.", "family": "Kalman"}], "issued": {"date-parts": [[1960, 3, 1]]},
                                        "container-title": ["Journal of Basic Engineering"], "type": "journal-article"}}
ARXIV = """<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
<entry><id>http://arxiv.org/abs/1706.03762v7</id><published>2017-06-12T17:57:34Z</published><title>Attention Is All
 You Need</title><summary>The dominant sequence transduction models...</summary><author><name>Ashish Vaswani</name></author></entry></feed>"""


async def test_network_adapters_off_by_default_preview_confirm_and_rate_limits(api):
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        if request.url.host == "api.crossref.org":
            if "query.bibliographic" in str(request.url):
                return httpx.Response(429, headers={"retry-after": "5"})
            return httpx.Response(200, json=CROSSREF, headers={"x-rate-limit-limit": "5", "x-rate-limit-interval": "1s"})
        if request.url.host == "export.arxiv.org":
            return httpx.Response(200, text=ARXIV, headers={"content-type": "application/atom+xml"})
        return httpx.Response(404)
    api.app.state.os.net_transport = httpx.MockTransport(handler)
    body = {"adapter": "crossref", "kind": "doi", "value": "10.1115/1.3662552", "confirm": True}
    r = await api.post("/api/os/research/net/fetch", json=body)
    assert r.status_code == 403 and not seen  # disabled by default: nothing leaves the machine
    cfg = (await api.post("/api/os/research/net/config", json={"enabled": True, "crossref": True, "arxiv": True})).json()
    assert cfg["enabled"] and cfg["crossref"] and not cfg["openalex"]
    pv = (await api.post("/api/os/research/net/preview", json={**body, "confirm": False})).json()
    assert pv["url"] == "https://api.crossref.org/works/10.1115/1.3662552" and pv["allowed"] and not seen
    nc = await api.post("/api/os/research/net/fetch", json={**body, "confirm": False})
    assert nc.status_code == 422 and not seen
    res = (await api.post("/api/os/research/net/fetch", json=body)).json()
    assert res["items"][0]["title"].startswith("A New Approach") and res["items"][0]["year"] == 1960
    req = seen[-1]
    assert req.headers["user-agent"].startswith("LocalLearningStudio") and "mailto" not in str(req.url)
    assert "x-ult-token" not in {k.lower() for k in req.headers}
    q = await api.post("/api/os/research/net/fetch", json={**body, "kind": "query", "value": "kalman filter"})
    assert q.status_code == 429  # provider limit -> back off
    again = await api.post("/api/os/research/net/fetch", json=body)
    msg = again.json()["error"]["message"]
    assert again.status_code == 429 and ("bekle" in msg or "sınırladı" in msg)  # still inside the provider's back-off window
    n_before = len(seen)
    t0 = time.monotonic()
    a1 = (await api.post("/api/os/research/net/fetch", json={"adapter": "arxiv", "kind": "doi", "value": "1706.03762", "confirm": True})).json()
    a2 = (await api.post("/api/os/research/net/fetch", json={"adapter": "arxiv", "kind": "doi", "value": "1706.03762", "confirm": True})).json()
    assert time.monotonic() - t0 >= 3.0  # one request every 3 s
    assert a1["items"][0]["title"] == "Attention Is All You Need" and a1["items"][0]["arxiv_id"] == "1706.03762" and len(seen) == n_before + 2
    oa = await api.post("/api/os/research/net/fetch", json={"adapter": "openalex", "kind": "query", "value": "kalman", "confirm": True})
    assert oa.status_code == 403  # not enabled
    imp = (await api.post("/api/os/research/net/import", json={"item": {**a2["items"][0], "retrieved_at": a2["retrieved_at"]}})).json()
    assert imp["provenance"] == "imported" and imp["metadata_source"] == "arxiv"
    audit = (await api.get("/api/os/audit?module=research")).json()["items"]
    assert sum(1 for a in audit if a["action"] == "network_fetch") >= 3
