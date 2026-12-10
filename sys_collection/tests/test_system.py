import json
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import CollectionSystem
from app.processing.validator import Validator
from app.storage.wal import CustomWAL
from main import create_app


ROOT = Path(__file__).resolve().parents[1]


def make_system(tmp_path):
    shutil.copytree(ROOT / "config", tmp_path / "config")
    return CollectionSystem(tmp_path, retention_seconds=3600)


def test_configuration_has_four_sources_and_twenty_trends(tmp_path):
    system = make_system(tmp_path)
    assert len(system.objects) == 4000
    assert len(system.sources) == 4
    assert all(len(source.objects) == 1000 for source in system.sources.values())
    assert len(system.trend_ids) == 20


def test_validator_checks_types_and_business_requirements(tmp_path):
    system = make_system(tmp_path)
    item = system.objects_by_id[1]
    assert item["requirements"]["min"] == 500
    assert Validator.validate(500, item) == (True, None)
    assert Validator.validate(499, item)[0] is False
    assert Validator.validate("500", item)[0] is False
    assert Validator.validate(True, item)[0] is False


def test_each_source_changes_between_100_and_600_objects(tmp_path):
    system = make_system(tmp_path)
    for source in system.sources.values():
        rows, changed = source.collect()
        assert len(rows) == 1000
        assert 100 <= len(changed) <= 600
        assert len(set(changed)) == len(changed)


def test_snapshot_saves_valid_measurements_and_trends(tmp_path):
    system = make_system(tmp_path)
    result = system.collect_snapshot()
    assert result["received"] == 4000
    assert result["valid"] + result["invalid"] == 4000
    assert system.store.count_measurements() == result["valid"]
    assert sum(len(system.store.get_trend(i)) for i in system.trend_ids) == 20


def test_trend_window_is_limited_to_3600(tmp_path):
    system = make_system(tmp_path)
    object_id = min(system.trend_ids)
    now = time.time()
    for number in range(3700):
        system.trends.add_many([{
            "object_id": object_id,
            "value": number,
            "timestamp": now + number,
        }])
    assert len(system.trends.get(object_id)) == 3600
    assert system.trends.get(object_id)[0]["value"] == 100


def test_api_endpoints(tmp_path):
    system = make_system(tmp_path)
    client = TestClient(create_app(system))
    assert client.get("/health").status_code == 200
    assert client.get("/configuration").json()["object_count"] == 4000
    assert client.get("/sources").json()["sources"][0]["object_count"] == 1000
    assert client.get("/requirements").status_code == 200
    assert client.get("/trends").json()["count"] == 20
    assert client.get(f"/trends/{min(system.trend_ids)}").status_code == 200
    assert client.get("/trends/99999").status_code == 404


def test_api_validation(tmp_path):
    system = make_system(tmp_path)
    client = TestClient(create_app(system))
    response = client.post("/validate", json={
        "items": [
            {"object_id": 1, "value": 500},
            {"object_id": 1, "value": 2},
            {"object_id": 99999, "value": 1},
        ]
    })
    assert response.status_code == 200
    data = response.json()
    assert data["valid_count"] == 1
    assert data["invalid_count"] == 2


def test_wal_recovery_replays_pending_batch(tmp_path):
    system = make_system(tmp_path)
    rows = [{
        "object_id": 1,
        "source_id": 1,
        "value": 600,
        "timestamp": time.time(),
        "changed": True,
    }]
    operation_id = system.wal.begin(rows)
    recovered = system.wal.pending()
    assert len(recovered) == 1
    assert recovered[0]["operation_id"] == operation_id
    system._recover_pending_batches()
    assert system.store.count_measurements() == 1
    assert system.wal.pending() == []


def test_wal_recovery_is_idempotent(tmp_path):
    system = make_system(tmp_path)
    rows = [{
        "object_id": 1,
        "source_id": 1,
        "value": 600,
        "timestamp": time.time(),
        "changed": True,
    }]
    operation_id = system.wal.begin(rows)
    system.store.insert_batch(rows, operation_id, system.trend_ids)
    system._recover_pending_batches()
    assert system.store.count_measurements() == 1


def test_archive_moves_expired_rows_to_jsonl(tmp_path):
    system = make_system(tmp_path)
    system.collect_snapshot()
    with system.store.connect() as connection:
        connection.execute(
            "UPDATE measurements SET timestamp=?",
            (time.time() - 7200,),
        )
    result = system.archive.run_once(time.time() - 3600)
    assert result["selected"] > 0
    assert result["archived"] == result["deleted"]
    assert system.store.count_older_than(time.time() - 3600) == 0
    archive_files = list((tmp_path / "archive").glob("measurements_*.jsonl"))
    assert archive_files
    first = json.loads(archive_files[0].read_text(encoding="utf-8").splitlines()[0])
    assert "value" in first
