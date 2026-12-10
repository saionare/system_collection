import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path


class SQLiteStore:
    def __init__(self, path: Path, objects: list[dict]):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self._initialize(objects)

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    @contextmanager
    def session(self):
        connection = self.connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self, objects):
        with self.session() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=FULL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS measurements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    object_id INTEGER NOT NULL,
                    source_id INTEGER NOT NULL,
                    value_json TEXT NOT NULL,
                    timestamp REAL NOT NULL,
                    changed INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_measurements_time
                    ON measurements(timestamp, id);
                CREATE INDEX IF NOT EXISTS idx_measurements_object_time
                    ON measurements(object_id, timestamp DESC, id DESC);
                CREATE TABLE IF NOT EXISTS trend_values (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    object_id INTEGER NOT NULL,
                    value_json TEXT NOT NULL,
                    timestamp REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_trends_object_time
                    ON trend_values(object_id, timestamp DESC, id DESC);
                CREATE TABLE IF NOT EXISTS applied_batches (
                    operation_id TEXT PRIMARY KEY,
                    applied_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS object_configuration (
                    object_id INTEGER PRIMARY KEY,
                    source_id INTEGER NOT NULL,
                    configuration_json TEXT NOT NULL
                );
            """)
            connection.executemany(
                """
                INSERT INTO object_configuration(object_id, source_id, configuration_json)
                VALUES (?, ?, ?)
                ON CONFLICT(object_id) DO UPDATE SET
                    source_id=excluded.source_id,
                    configuration_json=excluded.configuration_json
                """,
                [
                    (item["object_id"], item["source_id"], json.dumps(item, ensure_ascii=False))
                    for item in objects
                ],
            )

    def insert_batch(self, measurements: list[dict], operation_id: str, trend_ids: set[int]):
        with self.lock, self.session() as connection:
            exists = connection.execute(
                "SELECT 1 FROM applied_batches WHERE operation_id=?",
                (operation_id,),
            ).fetchone()
            if exists:
                return False

            connection.executemany(
                """
                INSERT INTO measurements(object_id, source_id, value_json, timestamp, changed)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        item["object_id"],
                        item["source_id"],
                        json.dumps(item["value"], ensure_ascii=False),
                        item["timestamp"],
                        int(item["changed"]),
                    )
                    for item in measurements
                ],
            )

            trend_rows = [item for item in measurements if item["object_id"] in trend_ids]
            connection.executemany(
                """
                INSERT INTO trend_values(object_id, value_json, timestamp)
                VALUES (?, ?, ?)
                """,
                [
                    (
                        item["object_id"],
                        json.dumps(item["value"], ensure_ascii=False),
                        item["timestamp"],
                    )
                    for item in trend_rows
                ],
            )

            for object_id in trend_ids:
                connection.execute(
                    """
                    DELETE FROM trend_values
                    WHERE object_id=?
                      AND id NOT IN (
                        SELECT id FROM trend_values
                        WHERE object_id=?
                        ORDER BY timestamp DESC, id DESC
                        LIMIT 3600
                      )
                    """,
                    (object_id, object_id),
                )

            connection.execute(
                "INSERT INTO applied_batches(operation_id, applied_at) VALUES (?, ?)",
                (operation_id, time.time()),
            )
            return True

    def count_measurements(self):
        with self.session() as connection:
            return connection.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]

    def count_older_than(self, cutoff):
        with self.session() as connection:
            return connection.execute(
                "SELECT COUNT(*) FROM measurements WHERE timestamp < ?",
                (cutoff,),
            ).fetchone()[0]

    def fetch_older_than(self, cutoff, limit=50000):
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT id, object_id, source_id, value_json, timestamp, changed
                FROM measurements
                WHERE timestamp < ?
                ORDER BY timestamp, id
                LIMIT ?
                """,
                (cutoff, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_measurements(self, ids):
        if not ids:
            return 0
        deleted = 0
        with self.lock, self.session() as connection:
            for start in range(0, len(ids), 500):
                batch = ids[start:start + 500]
                placeholders = ",".join("?" for _ in batch)
                cursor = connection.execute(
                    f"DELETE FROM measurements WHERE id IN ({placeholders})",
                    batch,
                )
                deleted += cursor.rowcount
        return deleted

    def get_trend(self, object_id: int, limit: int = 3600):
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT value_json, timestamp FROM trend_values
                WHERE object_id=?
                ORDER BY timestamp DESC, id DESC
                LIMIT ?
                """,
                (object_id, limit),
            ).fetchall()
        return [
            {"value": json.loads(row["value_json"]), "timestamp": row["timestamp"]}
            for row in reversed(rows)
        ]

    def latest_measurement_timestamp(self):
        with self.session() as connection:
            row = connection.execute("SELECT MAX(timestamp) FROM measurements").fetchone()
            return row[0]
