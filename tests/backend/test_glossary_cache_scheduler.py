import asyncio
import json

import pytest

from backend.cache import TranslationCache, make_key
from backend.glossary import Glossary, GlossaryDoc
from backend.scheduler import PRIORITY_LIVE, PRIORITY_PREFETCH, InflightRegistry, PriorityGate, Ticket

pytestmark = pytest.mark.anyio


# ----------------------------------------------------------------- glossary
def test_glossary_matches_plural_multiword_longest_first(settings):
    g = Glossary(settings.glossary_path)
    found = {t["en"]: t["tr"] for t in g.find("The inverse kinematics solves for the joints of the robot arm.")}
    assert found["inverse kinematics"] == "ters kinematik"
    assert "kinematics" not in found  # covered by the longer term
    assert found["joint"] == "eklem"
    assert found["robot arm"] == "robot kolu"


def test_glossary_case_sensitive_terms(settings):
    g = Glossary(settings.glossary_path)
    assert any(t["en"] == "SLAM" for t in g.find("We run SLAM now"))
    assert not any(t["en"] == "SLAM" for t in g.find("don't slam the door"))


def test_glossary_signature_changes_with_term(settings):
    g = Glossary(settings.glossary_path)
    terms = g.find("the joint angle")
    sig1 = Glossary.signature(terms)
    terms[0] = {**terms[0], "tr": "mafsal"}
    assert Glossary.signature(terms) != sig1
    assert Glossary.signature([]) == "none"


def test_glossary_replace_is_atomic_and_validated(settings):
    g = Glossary(settings.glossary_path)
    doc = GlossaryDoc.model_validate({"version": 1, "categories": [
        {"id": "x", "label": "X", "terms": [{"en": "joint", "tr": "mafsal"}]},
        {"id": "y", "label": "Y", "enabled": False, "terms": [{"en": "robot", "tr": "ROBOT"}]},
    ]})
    g.replace(doc)
    assert settings.glossary_path.with_suffix(".json.bak").exists()
    on_disk = json.loads(settings.glossary_path.read_text())
    assert on_disk["categories"][0]["terms"][0]["tr"] == "mafsal"
    assert [t["tr"] for t in g.find("a joint on a robot")] == ["mafsal"]  # disabled category ignored
    with pytest.raises(ValueError):
        GlossaryDoc.model_validate({"categories": [{"id": "x", "label": "X",
                                                    "terms": [{"en": "<b>", "tr": "x"}]}]})
    with pytest.raises(ValueError):
        GlossaryDoc.model_validate({"categories": [{"id": "x", "label": "X"}, {"id": "x", "label": "Y"}]})


# -------------------------------------------------------------------- cache
def test_cache_layers_persistence_and_clear(tmp_path):
    db = tmp_path / "c.sqlite3"
    key = make_key(prompt_version="p", model="m", glossary_sig="none", text="Hello")
    c = TranslationCache(db, memory_size=10)
    assert c.get(key) is None
    c.put(key, source="Hello", translation="Merhaba", model="m", prompt_version="p")
    assert c.get(key).layer == "memory"
    c.close()

    c2 = TranslationCache(db, memory_size=10)  # new process: memory empty, SQLite warm
    hit = c2.get(key)
    assert hit.translation == "Merhaba" and hit.layer == "sqlite"
    assert c2.get(key).layer == "memory"
    s = c2.stats()
    assert s["entries"] == 1 and s["hits_sqlite"] == 1 and s["hits_memory"] == 1 and s["hit_rate"] == 1.0
    assert c2.clear() == 1
    assert c2.get(key) is None and c2.stats()["entries"] == 0


def test_cache_key_depends_on_all_parts():
    base = dict(prompt_version="p", model="m", glossary_sig="g", text="t")
    k = make_key(**base)
    for field, value in [("prompt_version", "p2"), ("model", "m2"), ("glossary_sig", "g2"), ("text", "t2")]:
        assert make_key(**{**base, field: value}) != k


def test_memory_lru_eviction(tmp_path):
    c = TranslationCache(tmp_path / "c.sqlite3", memory_size=2)
    for i in range(3):
        c.put(f"k{i}", source=str(i), translation=str(i), model="m", prompt_version="p")
    assert c.stats()["memory_entries"] == 2
    assert c.get("k0").layer == "sqlite"  # evicted from memory, still in SQLite


# ---------------------------------------------------------------- scheduler
async def test_gate_serves_live_before_prefetch():
    gate = PriorityGate(1)
    order: list[str] = []
    release_first = asyncio.Event()

    async def job(name, prio, wait=None):
        async def body():
            order.append(name)
            if wait:
                await wait.wait()
        await gate.run(Ticket(prio), body)

    first = asyncio.create_task(job("busy", PRIORITY_PREFETCH, release_first))
    await asyncio.sleep(0)
    tasks = [asyncio.create_task(job(f"pre{i}", PRIORITY_PREFETCH)) for i in range(3)]
    await asyncio.sleep(0)
    tasks.append(asyncio.create_task(job("live", PRIORITY_LIVE)))
    await asyncio.sleep(0)
    release_first.set()
    await asyncio.gather(first, *tasks)
    assert order[0] == "busy" and order[1] == "live"
    assert gate.busy == 0


async def test_gate_cancelled_waiter_does_not_leak_slot():
    gate = PriorityGate(1)
    hold = asyncio.Event()
    t1 = asyncio.create_task(gate.run(Ticket(0), hold.wait))
    await asyncio.sleep(0)
    t2 = asyncio.create_task(gate.run(Ticket(0), asyncio.sleep, ))  # will wait
    await asyncio.sleep(0)
    t2.cancel()
    hold.set()
    await t1
    with pytest.raises(asyncio.CancelledError):
        await t2
    assert gate.busy == 0
    await asyncio.wait_for(gate.run(Ticket(0), lambda: asyncio.sleep(0)), 1)


async def test_inflight_dedup_and_cancel_last_waiter():
    reg = InflightRegistry()
    started = 0
    cancelled = asyncio.Event()

    async def factory(ticket):
        nonlocal started
        started += 1
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    a = asyncio.create_task(reg.run("k", PRIORITY_PREFETCH, factory))
    b = asyncio.create_task(reg.run("k", PRIORITY_LIVE, factory))
    await asyncio.sleep(0.01)
    assert started == 1 and reg.joined == 1 and len(reg) == 1
    a.cancel()
    await asyncio.sleep(0.01)
    assert not cancelled.is_set()  # b still waiting
    b.cancel()
    await asyncio.wait_for(cancelled.wait(), 1)
    assert reg.cancelled == 1 and len(reg) == 0


async def test_inflight_shares_result_and_raises_priority():
    reg = InflightRegistry()
    seen = {}

    async def factory(ticket):
        await asyncio.sleep(0.02)
        seen["prio"] = ticket.priority
        return "ok"

    r = await asyncio.gather(reg.run("k", PRIORITY_PREFETCH, factory), reg.run("k", PRIORITY_LIVE, factory))
    assert r == ["ok", "ok"] and seen["prio"] == PRIORITY_LIVE
