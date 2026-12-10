import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.processing.validator import Validator


router = APIRouter()


def get_system(request: Request):
    return request.app.state.system


class ValidationItem(BaseModel):
    object_id: int
    value: Any


class ValidationRequest(BaseModel):
    items: list[ValidationItem] = Field(min_length=1, max_length=4000)


@router.get("/health")
def health(system=Depends(get_system)):
    return {"status": "ok", "running": system.running}


@router.get("/configuration")
def configuration(system=Depends(get_system)):
    return {
        "object_count": len(system.objects),
        "source_count": len(system.sources),
        "trend_count": len(system.trend_ids),
        "objects": system.objects,
    }


@router.get("/sources")
def sources(system=Depends(get_system)):
    return {
        "sources": [
            {
                "source_id": source_id,
                "object_count": len(source.objects),
                "object_id_from": min(item["object_id"] for item in source.objects),
                "object_id_to": max(item["object_id"] for item in source.objects),
                "changed_count_last_cycle": len(system.last_changed_ids[source_id]),
                "changed_ids_last_cycle": system.last_changed_ids[source_id],
            }
            for source_id, source in system.sources.items()
        ]
    }


@router.get("/objects")
def objects(source_id: int | None = None, system=Depends(get_system)):
    if source_id is not None and source_id not in system.sources:
        raise HTTPException(404, "Источник не найден")
    selected = [
        item for item in system.objects
        if source_id is None or item["source_id"] == source_id
    ]
    return {"count": len(selected), "objects": selected}


@router.get("/requirements")
def requirements(system=Depends(get_system)):
    return {
        "objects": [
            {
                "object_id": item["object_id"],
                "source_id": item["source_id"],
                "name": item["name"],
                "type": item["type"],
                "requirements": item["requirements"],
            }
            for item in system.objects
        ]
    }


@router.get("/changes")
def changes(source_id: int | None = None, system=Depends(get_system)):
    if source_id is not None and source_id not in system.sources:
        raise HTTPException(404, "Источник не найден")
    result = []
    for sid, ids in system.last_changed_ids.items():
        if source_id is not None and sid != source_id:
            continue
        result.append({
            "source_id": sid,
            "changed_count": len(ids),
            "changed_ids": ids,
            "object_id_from": min(ids) if ids else None,
            "object_id_to": max(ids) if ids else None,
        })
    return {"timestamp": system.last_snapshot_timestamp, "sources": result}


@router.get("/trends")
def trends(system=Depends(get_system)):
    return {
        "count": len(system.trend_ids),
        "capacity_per_trend": 3600,
        "trend_object_ids": sorted(system.trend_ids),
    }


@router.get("/trends/{object_id}")
def trend(object_id: int, system=Depends(get_system)):
    if object_id not in system.trend_ids:
        raise HTTPException(404, "Объект не является настроенным трендом")
    values = system.store.get_trend(object_id, 3600)
    return {
        "object_id": object_id,
        "capacity": 3600,
        "count": len(values),
        "values": values,
    }


@router.post("/validate")
def validate(payload: ValidationRequest, system=Depends(get_system)):
    results = []
    for measurement in payload.items:
        item = system.objects_by_id.get(measurement.object_id)
        if item is None:
            results.append({
                "object_id": measurement.object_id,
                "valid": False,
                "reason": "объект отсутствует в конфигурации",
            })
            continue
        valid, reason = Validator.validate(measurement.value, item)
        results.append({
            "object_id": measurement.object_id,
            "valid": valid,
            "reason": reason,
        })
    return {
        "results": results,
        "valid_count": sum(result["valid"] for result in results),
        "invalid_count": sum(not result["valid"] for result in results),
    }


@router.get("/stats")
def stats(system=Depends(get_system)):
    result = dict(system.stats)
    result.update({
        "object_count": len(system.objects),
        "source_count": len(system.sources),
        "trend_count": len(system.trend_ids),
        "trend_capacity": 3600,
        "database_measurements": system.store.count_measurements(),
        "measurements_older_than_retention": system.store.count_older_than(
            time.time() - system.retention_seconds
        ),
        "last_snapshot_timestamp": system.last_snapshot_timestamp,
    })
    return result
