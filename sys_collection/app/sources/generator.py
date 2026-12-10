import random
import time


class SyntheticSource:
    def __init__(self, source_id: int, objects: list[dict], seed: int | None = None):
        self.source_id = source_id
        self.objects = objects
        self.random = random.Random(seed)
        self.current = {
            item["object_id"]: self._make_value(item)
            for item in objects
        }
        self.last_changed_ids = []

    def _make_value(self, item):
        value_type = item["type"]
        requirements = item.get("requirements", {})
        if value_type == "boolean":
            return bool(self.random.getrandbits(1))
        minimum = requirements.get("min", 0)
        maximum = requirements.get("max", 10000)
        if value_type == "integer":
            return self.random.randint(int(minimum), int(maximum))
        return round(self.random.uniform(float(minimum), float(maximum)), 3)

    def collect(self, timestamp: float | None = None):
        stamp = timestamp if timestamp is not None else time.time()
        count = self.random.randint(100, 600)
        changed = self.random.sample(self.objects, count)
        changed_ids = []
        for item in changed:
            object_id = item["object_id"]
            self.current[object_id] = self._make_value(item)
            changed_ids.append(object_id)
        self.last_changed_ids = sorted(changed_ids)
        result = []
        for item in self.objects:
            object_id = item["object_id"]
            value = self.current[object_id]
            if self.random.random() < 0.001:
                value = "invalid" if item["type"] != "boolean" else 1
            result.append({
                "object_id": object_id,
                "source_id": self.source_id,
                "value": value,
                "timestamp": stamp,
                "changed": object_id in changed_ids,
            })
        return result, self.last_changed_ids
