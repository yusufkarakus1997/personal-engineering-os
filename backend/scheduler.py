"""Request scheduling for the single local GPU.

PriorityGate
    Limits concurrent Ollama calls (default 1) and always hands a free slot to
    the most urgent waiter: live subtitles (priority 0) jump ahead of
    prefetch work (priority 10). A waiter's priority can be raised while it
    waits (a live request joining an in-flight prefetch of the same text).

InflightRegistry
    De-duplicates identical concurrent work. Every caller awaiting the same key
    shares one task; when the *last* waiter goes away (all browser requests for
    it became stale and were cancelled) the shared task is cancelled too, which
    aborts the Ollama generation.
"""
from __future__ import annotations

import asyncio
import itertools
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

PRIORITY_LIVE = 0
PRIORITY_PREFETCH = 10
PRIORITY_BACKGROUND = 20  # lecture notes / summaries: never ahead of subtitles


@dataclass
class Ticket:
    """Mutable priority holder shared by everyone interested in one job.

    ``preemptible`` (background work): while it holds the GPU slot, a waiting
    live request cancels it (the HTTP call to Ollama is closed, so generation
    stops) and ``preempted`` is set so the owner can retry later.
    """
    priority: int
    preemptible: bool = False
    preempted: bool = False

    def raise_to(self, priority: int) -> None:
        self.priority = min(self.priority, priority)


@dataclass
class _Waiter:
    ticket: Ticket
    seq: int
    fut: asyncio.Future = field(repr=False)


class PriorityGate:
    def __init__(self, slots: int = 1):
        self.slots = slots
        self.busy = 0
        self._waiters: list[_Waiter] = []
        self._seq = itertools.count()
        self._holders: dict[int, tuple[Ticket, asyncio.Task]] = {}
        self.preemptions = 0

    def _preempt_for(self, ticket: Ticket) -> None:
        if ticket.priority > PRIORITY_LIVE:
            return
        for t, task in list(self._holders.values()):
            if t.preemptible and not t.preempted and not task.done():
                t.preempted = True
                self.preemptions += 1
                task.cancel()
                return

    @property
    def waiting(self) -> int:
        return sum(1 for w in self._waiters if not w.fut.done())

    def waiting_by_priority(self) -> dict[str, int]:
        live = sum(1 for w in self._waiters if not w.fut.done() and w.ticket.priority <= PRIORITY_LIVE)
        return {"live": live, "prefetch": self.waiting - live}

    async def acquire(self, ticket: Ticket) -> None:
        if self.busy < self.slots and not self.waiting:
            self.busy += 1
            return
        fut = asyncio.get_running_loop().create_future()
        w = _Waiter(ticket, next(self._seq), fut)
        self._waiters.append(w)
        self._preempt_for(ticket)
        try:
            await fut
        except asyncio.CancelledError:
            if fut.done() and not fut.cancelled():
                # The slot was handed to us just as we were cancelled.
                self.release()
            raise
        finally:
            if w in self._waiters:
                self._waiters.remove(w)

    def release(self) -> None:
        live = [w for w in self._waiters if not w.fut.done()]
        if live:
            best = min(live, key=lambda w: (w.ticket.priority, w.seq))
            self._waiters.remove(best)
            best.fut.set_result(None)  # slot transfers directly; busy unchanged
            return
        self.busy = max(0, self.busy - 1)

    async def run(self, ticket: Ticket, fn: Callable[[], Awaitable[Any]]) -> Any:
        await self.acquire(ticket)
        key = id(ticket)
        task = asyncio.current_task()
        if ticket.preemptible and task is not None:
            self._holders[key] = (ticket, task)
            # a live request may already be waiting
            if any(w.ticket.priority <= PRIORITY_LIVE for w in self._waiters if not w.fut.done()):
                ticket.preempted = True
                self.preemptions += 1
                self._holders.pop(key, None)
                self.release()
                raise asyncio.CancelledError("preempted before start")
        try:
            return await fn()
        finally:
            self._holders.pop(key, None)
            self.release()


@dataclass
class _Inflight:
    task: asyncio.Task
    ticket: Ticket
    waiters: int = 0


class InflightRegistry:
    def __init__(self) -> None:
        self._jobs: dict[str, _Inflight] = {}
        self.joined = 0  # how many requests were served by an already-running job
        self.cancelled = 0

    def __len__(self) -> int:
        return len(self._jobs)

    async def run(self, key: str, priority: int,
                  factory: Callable[[Ticket], Awaitable[Any]]) -> Any:
        job = self._jobs.get(key)
        if job is None:
            ticket = Ticket(priority)
            task = asyncio.create_task(factory(ticket))
            job = _Inflight(task, ticket)
            self._jobs[key] = job
            task.add_done_callback(lambda _t, k=key, j=job: self._forget(k, j))
        else:
            self.joined += 1
            job.ticket.raise_to(priority)
        job.waiters += 1
        try:
            return await asyncio.shield(job.task)
        except asyncio.CancelledError:
            if job.task.done():
                raise
            job.waiters -= 1
            if job.waiters <= 0:
                # Detach first so a request arriving right now starts fresh
                # instead of joining a job that is being cancelled.
                self._forget(key, job)
                job.task.cancel()
                self.cancelled += 1
            raise

    def _forget(self, key: str, job: _Inflight) -> None:
        if self._jobs.get(key) is job:
            del self._jobs[key]
