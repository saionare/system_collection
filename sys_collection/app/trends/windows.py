from collections import deque


class TrendWindows:
    def __init__(self, trend_ids: set[int], capacity: int = 3600):
        self.capacity = capacity
        self.values = {object_id: deque(maxlen=capacity) for object_id in trend_ids}

    def add_many(self, measurements):
        for item in measurements:
            window = self.values.get(item["object_id"])
            if window is not None:
                window.append({
                    "value": item["value"],
                    "timestamp": item["timestamp"],
                })

    def get(self, object_id: int):
        return list(self.values.get(object_id, ()))
