from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Measurement:
    object_id: int
    source_id: int
    value: Any
    timestamp: float
    changed: bool


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    reason: str | None = None
