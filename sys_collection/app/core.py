import logging
import os
import threading
import time
from pathlib import Path

from app.config import ProjectConfig
from app.processing.processor import Processor
from app.sources.generator import SyntheticSource
from app.storage.archive import ArchiveService
from app.storage.sqlite_store import SQLiteStore
from app.storage.wal import CustomWAL
from app.trends.windows import TrendWindows


logger = logging.getLogger("system_collection")


class CollectionSystem:
    def __init__(self, root: Path, retention_seconds: float | None = None):
        self.root = Path(root)
        self.config = ProjectConfig(self.root)
        self.objects = self.config.objects
        self.objects_by_id = self.config.objects_by_id
        self.trend_ids = self.config.trend_ids
        self.retention_seconds = float(
            retention_seconds
            if retention_seconds is not None
            else os.getenv("ARCHIVE_RETENTION_SECONDS", "3600")
        )
        self.sources = {
            source_id: SyntheticSource(source_id, objects, seed=source_id * 1009)
            for source_id, objects in self.config.sources.items()
        }
        self.processor = Processor(self.objects_by_id)
        self.store = SQLiteStore(self.root / "database" / "measurements.sqlite3", self.objects)
        self.wal = CustomWAL(self.root / "logs" / "measurements_wal.jsonl")
        self.archive = ArchiveService(
            self.store,
            self.root / "archive",
            self.root / "logs" / "archive_wal.jsonl",
        )
        self.trends = TrendWindows(self.trend_ids, 3600)
        self.running = False
        self.stop_event = threading.Event()
        self.lock = threading.RLock()
        self.last_changed_ids = {source_id: [] for source_id in range(1, 5)}
        self.last_snapshot_timestamp = None
        self.stats = {
            "cycles": 0,
            "received": 0,
            "valid": 0,
            "invalid": 0,
            "written": 0,
            "errors": 0,
            "last_cycle_ms": 0.0,
            "last_archive_timestamp": None,
            "last_archive_error": None,
            "retention_seconds": self.retention_seconds,
        }
        self._recover_pending_batches()
        self._restore_trends()

    def _recover_pending_batches(self):
        pending = self.wal.pending()
        for operation in pending:
            operation_id = operation["operation_id"]
            try:
                self.store.insert_batch(
                    operation["measurements"],
                    operation_id,
                    self.trend_ids,
                )
                self.wal.commit(operation_id)
                logger.info("Восстановлена незавершённая операция WAL: %s", operation_id)
            except Exception:
                self.stats["errors"] += 1
                logger.exception("Не удалось восстановить операцию WAL: %s", operation_id)

    def _restore_trends(self):
        for object_id in self.trend_ids:
            self.trends.values[object_id].extend(self.store.get_trend(object_id, 3600))

    def collect_snapshot(self):
        started = time.perf_counter()
        timestamp = time.time()
        measurements = []
        changed_by_source = {}

        for source_id, source in self.sources.items():
            source_rows, changed_ids = source.collect(timestamp)
            measurements.extend(source_rows)
            changed_by_source[source_id] = changed_ids

        accepted, rejected = self.processor.process(measurements)
        operation_id = self.wal.begin(accepted)
        try:
            self.store.insert_batch(accepted, operation_id, self.trend_ids)
            self.wal.commit(operation_id)
        except Exception:
            self.stats["errors"] += 1
            logger.exception(
                "Пакет оставлен в собственном WAL для повторной записи: %s",
                operation_id,
            )
            raise

        self.trends.add_many(accepted)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        with self.lock:
            self.last_changed_ids = changed_by_source
            self.last_snapshot_timestamp = timestamp
            self.stats["cycles"] += 1
            self.stats["received"] += len(measurements)
            self.stats["valid"] += len(accepted)
            self.stats["invalid"] += len(rejected)
            self.stats["written"] += len(accepted)
            self.stats["last_cycle_ms"] = elapsed_ms

        return {
            "timestamp": timestamp,
            "received": len(measurements),
            "valid": len(accepted),
            "invalid": len(rejected),
            "changed_by_source": changed_by_source,
            "duration_ms": elapsed_ms,
        }

    def archive_old_measurements(self):
        try:
            result = self.archive.run_once(time.time() - self.retention_seconds)
            self.stats["last_archive_timestamp"] = time.time()
            self.stats["last_archive_error"] = None
            if result["selected"]:
                logger.info(
                    "Архивирование: выбрано=%s записано=%s удалено=%s",
                    result["selected"],
                    result["archived"],
                    result["deleted"],
                )
            return result
        except Exception as error:
            self.stats["errors"] += 1
            self.stats["last_archive_error"] = str(error)
            logger.exception("Ошибка архивирования")
            return {"error": str(error)}

    def run_forever(self):
        self.running = True
        next_tick = time.monotonic()
        last_archive = 0.0
        while not self.stop_event.is_set():
            try:
                self.collect_snapshot()
            except Exception:
                self._recover_pending_batches()
            now = time.monotonic()
            if now - last_archive >= 10:
                self.archive_old_measurements()
                last_archive = now
            next_tick += 1.0
            delay = next_tick - time.monotonic()
            if delay > 0:
                self.stop_event.wait(delay)
            else:
                logger.warning("Цикл сбора превысил интервал на %.3f сек.", -delay)
                next_tick = time.monotonic()
        self.running = False

    def stop(self):
        self.stop_event.set()
