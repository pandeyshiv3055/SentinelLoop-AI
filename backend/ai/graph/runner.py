"""Async triage job runner: queue + workers + LangGraph execution + resume."""
import asyncio
import logging
from typing import Any, Dict, Optional

from langgraph.types import Command

from backend.ai.graph.build import build_graph
from backend.ai.graph.nodes import set_notifier
from backend.database import SessionLocal
from backend.models import AiTriage
from backend.observability import span

logger = logging.getLogger("guardvision.runner")


def _thread_cfg(alert_id: int) -> dict:
    return {"configurable": {"thread_id": f"alert-{alert_id}"}}


def _triage_exists(alert_id: int) -> bool:
    db = SessionLocal()
    try:
        return db.query(AiTriage).filter(AiTriage.alert_id == alert_id).first() is not None
    finally:
        db.close()


class TriageRunner:
    def __init__(self, queue_size: int = 100, workers: int = 2):
        self.queue_size = queue_size
        self.n_workers = workers
        self.queue: Optional[asyncio.Queue] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.graph = None
        self.checkpointer = None
        self._tasks: list = []
        self._conn = None
        self.stats: Dict[str, int] = {"processed": 0, "dropped": 0, "failed": 0, "skipped": 0}
        self.started = False

    @property
    def queue_depth(self) -> int:
        return self.queue.qsize() if self.queue is not None else 0

    async def start(self, checkpointer=None, notifier=None, db_path: Optional[str] = None) -> None:
        if self.started:
            return
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue(maxsize=self.queue_size)
        if checkpointer is None:
            import os

            import aiosqlite
            from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

            from backend.config import get_settings

            path = db_path or get_settings().LANGGRAPH_DB
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            self._conn = await aiosqlite.connect(path)
            checkpointer = AsyncSqliteSaver(self._conn)
        self.checkpointer = checkpointer
        self.graph = build_graph(checkpointer)
        set_notifier(notifier)
        self._tasks = [asyncio.create_task(self._worker(i)) for i in range(self.n_workers)]
        self.started = True
        logger.info("Triage runner started (%d workers)", self.n_workers)

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        self._tasks = []
        if self._conn is not None:
            try:
                await self._conn.close()
            except Exception:
                pass
            self._conn = None
        set_notifier(None)
        self.started = False

    # -- enqueue (thread-safe, never raises) --------------------------------
    def enqueue_alert(self, alert: dict, force: bool = False) -> bool:
        try:
            loop = self.loop
            if not self.started or loop is None or loop.is_closed():
                return False
            loop.call_soon_threadsafe(self._put, {"alert": alert, "force": force})
            return True
        except Exception as exc:
            logger.warning("enqueue_alert failed: %s", exc)
            return False

    def _put(self, job: dict) -> None:
        try:
            self.queue.put_nowait(job)
        except asyncio.QueueFull:
            self.stats["dropped"] += 1
            logger.warning("Triage queue full; dropped alert %s", job["alert"].get("id"))

    async def _worker(self, idx: int) -> None:
        while True:
            job = await self.queue.get()
            try:
                await self.process(job["alert"], force=job.get("force", False))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.stats["failed"] += 1
                logger.exception("Triage job failed: %s", exc)
            finally:
                self.queue.task_done()

    async def process(self, alert: dict, force: bool = False) -> None:
        alert_id = int(alert["id"])
        if not force and await asyncio.to_thread(_triage_exists, alert_id):
            self.stats["skipped"] += 1
            return
        cfg = _thread_cfg(alert_id)
        if force:
            try:
                await self.checkpointer.adelete_thread(cfg["configurable"]["thread_id"])
            except Exception:
                pass
        with span(
            "alert.triage",
            **{
                "alert.id": alert_id,
                "alert.rule_type": alert.get("rule_type"),
                "alert.severity": alert.get("severity"),
            },
        ):
            await self.graph.ainvoke({"alert": alert, "degraded": False, "overrides": []}, cfg)
        self.stats["processed"] += 1

    async def is_awaiting_review(self, alert_id: int) -> bool:
        if self.graph is None:
            return False
        state = await self.graph.aget_state(_thread_cfg(alert_id))
        return bool(state and state.next)

    async def resume_alert(self, alert_id: int, decision: Dict[str, Any]) -> bool:
        """Resume a paused graph with the human decision. Never raises."""
        try:
            if not self.started:
                return False
            if not await self.is_awaiting_review(alert_id):
                # Race: triage notification is sent just before the graph checkpoints its
                # interrupt. If a triage exists, wait briefly for the pause to be persisted.
                if not await asyncio.to_thread(_triage_exists, alert_id):
                    return False
                for _ in range(20):
                    await asyncio.sleep(0.25)
                    if await self.is_awaiting_review(alert_id):
                        break
                else:
                    return False
            with span("alert.review_resume", **{"alert.id": alert_id, "review.decision": decision.get("decision")}):
                await self.graph.ainvoke(Command(resume=decision), _thread_cfg(alert_id))
            return True
        except Exception as exc:
            logger.exception("resume_alert failed for %s: %s", alert_id, exc)
            return False

    async def drain(self) -> None:
        """Wait until queue is empty (tests)."""
        if self.queue is not None:
            await self.queue.join()


runner = TriageRunner()
