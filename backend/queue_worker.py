import asyncio
import logging
import time
from typing import Any

from aggregator import (
    determine_degree,
    determine_regulation,
    get_class_prefixes,
    iter_class_roll_numbers,
)
from config import (
    CLASS_SWEEP_COOLDOWN_SECONDS,
    CLASS_SWEEP_DELAY_SECONDS,
    CLASS_SWEEP_MAX_CONSECUTIVE_MISSES,
    EMPTY_EXAM_TTL_SECONDS,
    INLINE_FETCH_TIMEOUT_SECONDS,
    RESULT_CACHE_TTL_SECONDS,
)
from db import (
    get_class_last_swept,
    get_exam_targets,
    get_skippable_exam_keys,
    mark_class_swept,
    save_empty_exam_checks,
    upsert_student_and_marks,
)
from scraper import scrape_student_targets

logger = logging.getLogger("jntuh_portal.worker")


class TTLCache:
    """Fast in-memory TTL cache (drop-in single-server equivalent of Redis)."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        item = self._store.get(key)
        if not item:
            return None
        expires_at, value = item
        if time.monotonic() > expires_at:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: str, value: Any, ttl_seconds: int = RESULT_CACHE_TTL_SECONDS) -> None:
        self._store[key] = (time.monotonic() + ttl_seconds, value)

    def invalidate_roll(self, roll_number: str) -> None:
        roll = roll_number.strip().upper()
        for suffix in ("Results", "ALL", "Backlogs", "Credits"):
            self._store.pop(f"{roll}:{suffix}", None)
        prefix = roll[:8]
        for key in list(self._store.keys()):
            if key.startswith(f"class:{prefix}:"):
                self._store.pop(key, None)

    def clear(self) -> None:
        self._store.clear()


class BackgroundScrapeQueue:
    """Singleflight inline fetcher + background queue worker (replaces RabbitMQ for MVP)."""

    def __init__(self, cache: TTLCache) -> None:
        self.cache = cache
        self.student_queue: asyncio.Queue[str] = asyncio.Queue(maxsize=1000)
        self.class_queue: asyncio.Queue[str] = asyncio.Queue(maxsize=3)
        self._inflight_students: dict[str, asyncio.Task[bool]] = {}
        self._inflight_classes: set[str] = set()
        self._tasks: list[asyncio.Task[Any]] = []

    def start(self) -> None:
        if not self._tasks:
            self._tasks = [
                asyncio.create_task(self._student_worker(), name="student-scrape-worker"),
                asyncio.create_task(self._class_worker(), name="class-sweep-worker"),
            ]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
        self._tasks.clear()

    def _start_or_get_task(self, roll_number: str) -> asyncio.Task[bool]:
        """Singleflight: duplicate searches for the same roll share one live scrape."""
        roll = roll_number.strip().upper()
        existing = self._inflight_students.get(roll)
        if existing and not existing.done():
            return existing

        task = asyncio.create_task(self._run_and_cleanup(roll), name=f"scrape-{roll}")
        self._inflight_students[roll] = task
        return task

    async def _run_and_cleanup(self, roll: str) -> bool:
        try:
            return await self.process_one_student(roll)
        finally:
            self._inflight_students.pop(roll, None)

    async def fetch_student_with_inline_wait(
        self,
        roll_number: str,
        timeout: float = INLINE_FETCH_TIMEOUT_SECONDS,
    ) -> str:
        """Wait inline up to `timeout` seconds so most first-time searches return 200 immediately.

        Returns: 'done' (marks saved or checked), 'pending' (still running in bg), or 'empty'.
        """
        task = self._start_or_get_task(roll_number)
        try:
            ok = await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
            return "done" if ok else "empty"
        except asyncio.TimeoutError:
            return "pending"

    def enqueue_student(self, roll_number: str) -> bool:
        roll = roll_number.strip().upper()
        existing = self._inflight_students.get(roll)
        if existing and not existing.done():
            return True
        if self.student_queue.full():
            return False
        self.student_queue.put_nowait(roll)
        return True

    def enqueue_class(self, roll_number: str) -> bool:
        prefix = roll_number.strip().upper()[:8]
        if prefix in self._inflight_classes or self.class_queue.full():
            return False
        self._inflight_classes.add(prefix)
        self.class_queue.put_nowait(roll_number.strip().upper())
        return True

    async def has_pending_targets(self, roll_number: str) -> bool:
        roll = roll_number.strip().upper()
        degree = determine_degree(roll)
        if not degree or not roll[:2].isdigit():
            return False
        reg = determine_regulation(roll)
        admission_year = 2000 + int(roll[:2])
        is_lateral = roll[4] == "5"
        targets = await get_exam_targets(degree, reg, admission_year, is_lateral)
        if not targets:
            return False
        skip = await get_skippable_exam_keys(roll, EMPTY_EXAM_TTL_SECONDS, time.time())
        return any((ec, rc) not in skip for ec, _, rc, _ in targets)

    async def process_one_student(self, roll_number: str) -> bool:
        t0 = time.perf_counter()
        roll = roll_number.strip().upper()
        degree = determine_degree(roll)
        if not degree or not roll[:2].isdigit():
            return False

        regulation = determine_regulation(roll)
        admission_year = 2000 + int(roll[:2])
        is_lateral = roll[4] == "5"

        all_targets = await get_exam_targets(degree, regulation, admission_year, is_lateral)
        if not all_targets:
            logger.info("No exam targets found for %s (%s/%s)", roll, degree, regulation)
            return False

        now = time.time()
        skip_keys = await get_skippable_exam_keys(roll, EMPTY_EXAM_TTL_SECONDS, now)
        targets = [t for t in all_targets if (t[0], t[2]) not in skip_keys]
        if not targets:
            return True  # Nothing new to scrape!

        scraped, empty_checks = await scrape_student_targets(roll, targets)
        if empty_checks:
            await save_empty_exam_checks(roll, empty_checks, now)

        if not scraped:
            logger.info(
                "Checked %d target(s) for %s in %.2fs (no marks found; %d empty cached)",
                len(targets),
                roll,
                time.perf_counter() - t0,
                len(empty_checks),
            )
            return False

        inserted = await upsert_student_and_marks(scraped)
        self.cache.invalidate_roll(roll)
        logger.info(
            "Fetched %s in %.2fs (%d targets sent, %d skipped, %d new marks, %d empty cached)",
            roll,
            time.perf_counter() - t0,
            len(targets),
            len(all_targets) - len(targets),
            inserted,
            len(empty_checks),
        )
        return True

    async def _student_worker(self) -> None:
        while True:
            roll = await self.student_queue.get()
            try:
                task = self._start_or_get_task(roll)
                await task
            except Exception as exc:
                logger.exception("Student worker failed for %s: %s", roll, exc)
            finally:
                self.student_queue.task_done()

    async def _class_worker(self) -> None:
        while True:
            roll = await self.class_queue.get()
            prefix = roll[:8]
            try:
                prefixes = get_class_prefixes(roll)
                now = time.time()
                if any(
                    (last := await get_class_last_swept(p)) and (now - last) < CLASS_SWEEP_COOLDOWN_SECONDS
                    for p in prefixes
                ):
                    logger.info("Skipping class sweep for %s (cooldown active)", prefix)
                    continue

                consecutive_misses = 0
                for candidate in iter_class_roll_numbers(roll):
                    ok = await self.process_one_student(candidate)
                    if ok:
                        consecutive_misses = 0
                    else:
                        consecutive_misses += 1
                        if consecutive_misses >= CLASS_SWEEP_MAX_CONSECUTIVE_MISSES:
                            break
                    await asyncio.sleep(CLASS_SWEEP_DELAY_SECONDS)

                await mark_class_swept(prefixes, time.time())
            except Exception as exc:
                logger.exception("Class worker failed for %s: %s", prefix, exc)
            finally:
                self._inflight_classes.discard(prefix)
                self.class_queue.task_done()
