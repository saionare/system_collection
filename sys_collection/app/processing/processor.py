import logging
from app.processing.validator import Validator


logger = logging.getLogger("system_collection.processor")


class Processor:
    def __init__(self, objects_by_id: dict):
        self.objects_by_id = objects_by_id

    def process(self, measurements: list[dict]):
        accepted = []
        rejected = []
        for measurement in measurements:
            object_id = measurement["object_id"]
            item = self.objects_by_id.get(object_id)
            if item is None:
                reason = "объект отсутствует в конфигурации"
            else:
                valid, reason = Validator.validate(measurement["value"], item)
                if valid:
                    accepted.append(measurement)
                    continue
            rejected.append({
                **measurement,
                "reason": reason,
            })
            logger.warning(
                "Отклонено измерение: source_id=%s object_id=%s name=%s value=%r reason=%s",
                measurement.get("source_id"),
                object_id,
                item.get("name") if item else "unknown",
                measurement.get("value"),
                reason,
            )
        return accepted, rejected
