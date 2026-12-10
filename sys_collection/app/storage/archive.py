import json
import os
import time
import uuid
from pathlib import Path


class ArchiveService:
    def __init__(self, store, archive_dir: Path, wal_path: Path):
        self.store = store
        self.archive_dir = Path(archive_dir)
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        self.wal_path = Path(wal_path)
        self.wal_path.parent.mkdir(parents=True, exist_ok=True)
        self.wal_path.touch(exist_ok=True)

    def _append_wal(self, record):
        with self.wal_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def run_once(self, cutoff: float):
        rows = self.store.fetch_older_than(cutoff)
        if not rows:
            return {"selected": 0, "archived": 0, "deleted": 0}

        operation_id = uuid.uuid4().hex
        archive_path = self.archive_dir / f"measurements_{int(time.time())}_{operation_id[:8]}.jsonl"
        self._append_wal({
            "kind": "BEGIN",
            "operation_id": operation_id,
            "archive_file": archive_path.name,
            "row_ids": [row["id"] for row in rows],
        })

        with archive_path.open("w", encoding="utf-8") as stream:
            for row in rows:
                row["value"] = json.loads(row.pop("value_json"))
                row["changed"] = bool(row["changed"])
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

        deleted = self.store.delete_measurements([row["id"] for row in rows])
        self._append_wal({
            "kind": "COMMIT",
            "operation_id": operation_id,
            "deleted": deleted,
        })
        return {"selected": len(rows), "archived": len(rows), "deleted": deleted}
