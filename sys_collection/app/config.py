import json
from pathlib import Path


class ProjectConfig:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.objects_path = self.root / "config" / "objects.json"
        self.objects = json.loads(self.objects_path.read_text(encoding="utf-8"))
        self.objects_by_id = {item["object_id"]: item for item in self.objects}
        self.sources = {
            source_id: [
                item for item in self.objects
                if item["source_id"] == source_id
            ]
            for source_id in range(1, 5)
        }
        self.trend_ids = {
            item["object_id"] for item in self.objects
            if item.get("trend") is True
        }
        self.validate()

    def validate(self):
        if len(self.objects) != 4000:
            raise ValueError("Configuration must contain exactly 4000 objects")
        if set(self.sources) != {1, 2, 3, 4}:
            raise ValueError("Configuration must contain four sources")
        if any(len(items) != 1000 for items in self.sources.values()):
            raise ValueError("Each source must contain exactly 1000 objects")
        if len(self.trend_ids) != 20:
            raise ValueError("Configuration must contain exactly 20 trends")
        if len(self.objects_by_id) != len(self.objects):
            raise ValueError("Object identifiers must be unique")
        for item in self.objects:
            if item["type"] not in {"integer", "float", "boolean"}:
                raise ValueError(f"Unsupported type for object {item['object_id']}")
