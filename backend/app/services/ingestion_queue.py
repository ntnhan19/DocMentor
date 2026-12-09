import asyncio
import logging
from typing import Optional, Set
from sqlalchemy import text

from ..database import SessionLocal
from ..models.document import Document
from .document_processor import DocumentProcessor

logger = logging.getLogger(__name__)

MAX_CONCURRENT_INGESTIONS = 2
MAX_RETRIES = 3


class IngestionQueue:
    """
    Zero-Redis resilient background ingestion queue backed by PostgreSQL state.
    Features:
    - Bounded concurrency (Semaphore) to prevent OOM on 512MB Render instances.
    - Deduplication of in-flight document IDs.
    - Exponential backoff retries (up to 3 attempts) on transient API/network errors.
    - Startup crash recovery for jobs interrupted mid-flight ('queued' / 'processing').
    """

    def __init__(self, concurrency: int = MAX_CONCURRENT_INGESTIONS, base_backoff: float = 2.0):
        self._concurrency = concurrency
        self._base_backoff = base_backoff
        self._queue: Optional[asyncio.Queue] = None
        self._sem: Optional[asyncio.Semaphore] = None
        self._in_flight: Set[int] = set()
        self._active_tasks: Set[asyncio.Task] = set()
        self._worker_task: Optional[asyncio.Task] = None
        self._running = False

    async def start(self):
        if self._running:
            return
        self._queue = asyncio.Queue()
        self._sem = asyncio.Semaphore(self._concurrency)
        self._running = True
        self._worker_task = asyncio.create_task(self._worker_loop(), name="docmentor-ingestion-worker")
        recovered = await asyncio.to_thread(self._recover_interrupted_jobs)
        for doc_id, file_path in recovered:
            if self.enqueue(doc_id, file_path):
                logger.info(f"Recovered interrupted ingestion job for doc {doc_id}")
        logger.info(f"IngestionQueue started (max_concurrency={self._concurrency})")

    async def stop(self):
        self._running = False
        for t in list(self._active_tasks):
            t.cancel()
        if self._worker_task and not self._worker_task.done():
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
        if self._active_tasks:
            await asyncio.gather(*self._active_tasks, return_exceptions=True)
        self._active_tasks.clear()
        self._in_flight.clear()

    def _recover_interrupted_jobs(self):
        """Return documents interrupted mid-ingestion by a server deploy/restart."""
        db = SessionLocal()
        try:
            stuck_docs = (
                db.query(Document)
                .filter(
                    Document.processed.is_(False),
                    text("doc_metadata->>'processing_status' IN ('queued', 'processing')"),
                )
                .all()
            )
            return [(doc.id, doc.file_path) for doc in stuck_docs]
        except Exception as e:
            logger.warning(f"Startup job recovery skipped: {e}")
            return []
        finally:
            db.close()

    def enqueue(self, doc_id: int, file_path: str) -> bool:
        """Enqueue a document for background processing (deduplicated)."""
        if doc_id in self._in_flight:
            return False

        # Fallback if worker loop isn't active (e.g. standalone script)
        if not self._running or self._queue is None:
            try:
                loop = asyncio.get_running_loop()
                self._in_flight.add(doc_id)
                loop.create_task(self._process_with_retries(doc_id, file_path))
                return True
            except RuntimeError:
                return False

        self._in_flight.add(doc_id)
        self._queue.put_nowait((doc_id, file_path))
        return True

    async def _worker_loop(self):
        try:
            while self._running:
                doc_id, file_path = await self._queue.get()
                task = asyncio.create_task(self._guarded_run(doc_id, file_path))
                self._active_tasks.add(task)
                task.add_done_callback(self._active_tasks.discard)
                self._queue.task_done()
        except asyncio.CancelledError:
            for t in list(self._active_tasks):
                t.cancel()
            raise

    async def _guarded_run(self, doc_id: int, file_path: str):
        try:
            async with self._sem:
                await self._process_with_retries(doc_id, file_path)
        finally:
            self._in_flight.discard(doc_id)

    async def _process_with_retries(self, doc_id: int, file_path: str):
        processor = DocumentProcessor()
        for attempt in range(1, MAX_RETRIES + 1):
            db = SessionLocal()
            try:
                await processor.process_document(db, doc_id, file_path, attempt=attempt)
                return
            except Exception as e:
                is_permanent = any(
                    msg in str(e)
                    for msg in ("Unsupported file type", "too empty to process", "not found")
                )
                if is_permanent or attempt == MAX_RETRIES:
                    logger.error(f"Ingestion failed permanently for doc {doc_id} (attempt {attempt}): {e}")
                    return
                backoff = self._base_backoff * (2 ** (attempt - 1))
                logger.warning(
                    f"Ingestion transient error on doc {doc_id} (attempt {attempt}/{MAX_RETRIES}): {e}. Retrying in {backoff}s..."
                )
                await asyncio.sleep(backoff)
            finally:
                db.close()


ingestion_queue = IngestionQueue()
