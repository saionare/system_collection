import json
import os
import threading
import uuid
from pathlib import Path


class CustomWAL:
    def __init__(self, path: Path, compact_after: int = 100):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)
        self.lock = threading.RLock()
        self.compact_after = compact_after
        self.completed_since_compaction = 0

    def _append(self, record):
        payload = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        with self.path.open("ab") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())

    def begin(self, measurements: list[dict]):
        operation_id = uuid.uuid4().hex
        with self.lock:
            self._append({
                "kind": "BEGIN",
                "operation_id": operation_id,
                "measurements": measurements,
            })
        return operation_id

    def commit(self, operation_id: str):
        with self.lock:
            self._append({"kind": "COMMIT", "operation_id": operation_id})
            self.completed_since_compaction += 1
            if self.completed_since_compaction >= self.compact_after:
                self.compact()

    def pending(self):
        with self.lock:
            states = {}
            with self.path.open("r", encoding="utf-8") as stream:
                for line in stream:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    operation_id = record.get("operation_id")
                    if not operation_id:
                        continue
                    if record.get("kind") == "BEGIN":
                        states[operation_id] = record
                    elif record.get("kind") == "COMMIT":
                        states.pop(operation_id, None)
            return list(states.values())

    def compact(self):
        with self.lock:
            pending = self.pending()
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            with temporary.open("w", encoding="utf-8") as stream:
                for record in pending:
                    stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            self.completed_since_compaction = 0
