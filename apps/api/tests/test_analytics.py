from __future__ import annotations

import asyncio
import copy
import json
import sqlite3
import time
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest
from starlette.requests import ClientDisconnect

from authenticated_api import (
    AuthenticatedTestClient,
    SECOND_TEST_AUTHORIZATION,
    SECOND_TEST_USER_ID,
    TEST_AUTHORIZATION,
    TEST_USER_ID,
    TEST_VIEWER_ORIGIN,
    create_authenticated_app,
)
from flow_requests import flow_create_payload, fixture_flow
from process_flow_api.analytics import AnalyticsRecorder, consistent_backup, request_context
from process_flow_api.analytics_cli import main as maintenance
from process_flow_api.analytics_http import AnalyticsMiddleware
from process_flow_api.repository import SQLiteStore
from process_flow_api.seed import load_seed_fixtures


@pytest.fixture
def service(tmp_path):
    app = create_authenticated_app(db_path=tmp_path / "business.sqlite3")
    with AuthenticatedTestClient(app, raise_server_exceptions=False) as client:
        yield app, client
    app.state.store.close()


def rows(app, table, where="1", parameters=()):
    assert app.state.analytics.flush()
    with sqlite3.connect(app.state.analytics.db_path) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute(f"SELECT * FROM {table} WHERE {where} ORDER BY rowid", parameters)]


def request_record(recorder, request_id="request-test"):
    return {**recorder.common("dataset-test"), "request_id": request_id,
            "started_at": "2026-10-06T00:00:00.000Z", "method": "GET", "route": "/api/health",
            "status_code": 200, "duration_ms": 1, "traffic_kind": "system",
            "completion_state": "completed"}


def instance_source(client):
    bootstrap = client.get("/api/bootstrap").json()
    flow = fixture_flow(bootstrap)
    return flow, copy.deepcopy(flow)


def test_request_routes_owner_cors_and_privacy(service):
    app, client = service
    response = client.get("/api/bootstrap?secret=do-not-store", headers={
        "Origin": TEST_VIEWER_ORIGIN,
        "Cookie": "secret=do-not-store", "X-Request-Owner": "forged-user",
        "X-Request-Id": "forged-id",
    })
    assert response.status_code == 200
    assert response.headers["X-Request-Id"] != "forged-id"
    assert response.headers["Access-Control-Allow-Origin"] == TEST_VIEWER_ORIGIN
    assert "X-Request-Id" in response.headers["Access-Control-Expose-Headers"]
    client.get("/secret-do-not-store?secret=do-not-store")
    client.get("/api/process-flows/missing")
    client.get("/api/export-jobs?clientId=secret-do-not-store")
    rejected = client.get("/api/bootstrap", headers={
        "Authorization": "Bearer do-not-store", "X-Request-Owner": "forged-user",
    })
    assert rejected.status_code == 401
    records = rows(app, "api_requests")
    assert len(records) == 5
    assert [row["request_owner"] for row in records] == [TEST_USER_ID] * 4 + ["unknown"]
    assert records[-1]["request_id"] == rejected.headers["X-Request-Id"]
    assert all(row["occurred_at"].endswith("Z") and row["duration_ms"] >= 0 for row in records)
    assert any(row["route"] == "__unmatched__" and row["status_code"] == 404 for row in records)
    assert any(row["route"] == "/api/process-flows/{flow_id}" for row in records)
    assert any(row["traffic_kind"] == "polling" for row in records)
    serialized = json.dumps(records)
    assert "do-not-store" not in serialized and TEST_AUTHORIZATION not in serialized and "forged-user" not in serialized
    assert not rows(app, "usage_events")


def test_success_conflict_and_validation_events_do_not_save_body_owner(service):
    app, client = service
    template, source = instance_source(client)
    payload = {**source, "id": "analytics-copy", "name": "Analytics copy", "owner": "resource-owner-not-actor"}
    created = client.post("/api/process-flows", json=flow_create_payload(payload))
    assert created.status_code == 201
    payload["id"] = created.json()["id"]
    with mock.patch("process_flow_api.services.generated_flow_id", return_value=created.json()["id"]):
        assert client.post("/api/process-flows", json=flow_create_payload(payload)).status_code == 409
    assert client.post("/api/process-flows", json={"owner": "injected-owner"}).status_code == 422
    events = rows(app, "usage_events", "event_name='flow.create'")
    assert len(events) == 3
    assert [event["outcome"] for event in events] == ["success", "failure", "failure"]
    assert events[0]["flow_revision"] == 1
    assert events[0]["flow_id"] == created.json()["id"]
    properties = json.loads(events[0]["properties_json"])
    assert properties["step_count"] == len(template["definition"]["stepRefs"])
    assert properties["flow_name"] == payload["name"]
    assert all(event["request_owner"] == TEST_USER_ID for event in events)
    serialized = json.dumps(events)
    assert "resource-owner-not-actor" not in serialized
    assert "injected-owner" not in serialized
    assert "parameterValues" not in serialized
    assert events[1]["error_code"] == "RESOURCE_CONFLICT"
    assert events[2]["error_code"] == "VALIDATION_ERROR"


def test_500_is_correlated_and_does_not_store_error_message(service):
    app, client = service
    @app.get("/analytics-test-error")
    async def broken():
        raise RuntimeError("secret diagnostic do-not-store")
    response = client.get("/analytics-test-error", headers={"Origin": TEST_VIEWER_ORIGIN})
    assert response.status_code == 500
    assert response.headers["X-Request-Id"]
    assert response.headers["Access-Control-Allow-Origin"] == TEST_VIEWER_ORIGIN
    assert response.headers["Access-Control-Expose-Headers"] == "X-Request-Id"
    records = rows(app, "api_requests", "status_code=500")
    assert len(records) == 1
    assert records[0]["completion_state"] == "exception"
    assert records[0]["error_code"] == "INTERNAL_ERROR"
    assert "do-not-store" not in json.dumps(records)


def test_operation_400_and_500(service):
    app, client = service
    template, source = instance_source(client)
    payload = {**source, "id": "analytics-error"}
    with mock.patch("process_flow_api.main.create_flow", side_effect=ValueError("secret-body")):
        assert client.post("/api/process-flows", json=flow_create_payload(payload)).status_code == 400
    with mock.patch("process_flow_api.main.create_flow", side_effect=RuntimeError("secret-body")):
        assert client.post("/api/process-flows", json=flow_create_payload(payload)).status_code == 500
    events = rows(app, "usage_events")
    assert [event["error_code"] for event in events] == ["INVALID_INPUT", "INTERNAL_ERROR"]
    assert "secret-body" not in json.dumps(events)


def test_dataset_rotation_is_transactional_and_survives_reopen(tmp_path):
    path = tmp_path / "business.sqlite3"
    store = SQLiteStore(path)
    fixtures = load_seed_fixtures()
    store.seed(fixtures)
    dataset = store.dataset_id
    broken = copy.deepcopy(fixtures)
    broken["processFlows"].append(broken["processFlows"][0])
    with pytest.raises(sqlite3.IntegrityError):
        store.seed(broken, reset=True)
    assert store.dataset_id == dataset
    store.close()
    reopened = SQLiteStore(path)
    assert reopened.dataset_id == dataset
    assert len(reopened.list_process_flows()) == len(fixtures["processFlows"])
    reopened.close()


def test_preview_context_and_inline_draft_attribution(service):
    app, client = service
    template, source = instance_source(client)
    target = {"type": "flowInput", "flowInputId": template["definition"]["flowInputs"][0]["flowInputId"]}
    for context in ({"flowId": source["id"], "flowRevision": 1}, {"flowId": "missing", "flowRevision": 1}):
        response = client.post("/api/preview-sessions", json={"flowId": source["id"], "target": target, "analyticsContext": context})
        assert response.status_code == 200, response.text
    inline = {"flow": {"definition": template["definition"], "configuration": source["configuration"]}, "target": target,
              "analyticsContext": {"sourceKind": "inline_draft", "flowId": source["id"], "flowRevision": 1}}
    assert client.post("/api/preview-sessions", json=inline).status_code == 200
    events = rows(app, "usage_events", "event_name='flow.preview'")
    assert len(events) == 3
    assert events[0]["flow_id"] == source["id"] and events[0]["flow_revision"] == 1
    assert json.loads(events[0]["properties_json"])["context_confirmed"] is True
    assert json.loads(events[1]["properties_json"])["context_confirmed"] is False
    assert json.loads(events[1]["properties_json"])["cache_hit"] is True
    assert events[1]["flow_id"] == source["id"]  # The actual request still references this saved flow.
    assert events[2]["source_kind"] == "inline_draft" and events[2]["flow_id"] is None
    assert json.loads(events[2]["properties_json"])["base_flow_id"] == source["id"]


def wait_job(client, job_id):
    for _ in range(100):
        result = client.get(f"/api/export-jobs/{job_id}?clientId=not-an-actor").json()["job"]
        if result["status"] in ("success", "failed", "canceled"):
            return result
        time.sleep(0.01)
    raise AssertionError("Export timed out")


def test_exports_lifecycle_results_and_polling(service, tmp_path):
    app, client = service
    template, source = instance_source(client)
    payload = {"kind": "json", "clientId": "not-an-actor", "outputPath": str(tmp_path / "export.json"),
               "geometryEntityJson": {"secret": "do-not-store"},
               "analyticsContext": {"flowId": source["id"], "flowRevision": source["revision"]}}
    accepted = client.post("/api/geometry-preview/export-jobs", json=payload)
    assert accepted.status_code == 200
    job_id = accepted.json()["job"]["jobId"]
    assert wait_job(client, job_id)["status"] == "success"
    for _ in range(3):
        client.get("/api/export-jobs?clientId=not-an-actor")
    events = rows(app, "usage_events", "operation_id=?", (job_id,))
    assert [event["phase"] for event in events] == ["accepted", "started", "finished"]
    assert events[-1]["outcome"] == "success" and events[-1]["duration_ms"] >= 0
    assert all(event["request_id"] == accepted.headers["X-Request-Id"] for event in events)
    assert all(event["flow_id"] == source["id"] for event in events)
    assert all(event["request_owner"] == TEST_USER_ID for event in events)
    assert json.loads(events[-1]["properties_json"])["output_bytes"] > 0
    serialized = json.dumps(events)
    assert str(tmp_path) not in serialized and "not-an-actor" not in serialized and "do-not-store" not in serialized

    app.state.file_export_jobs.max_concurrent_jobs = 0
    queued = client.post("/api/geometry-preview/export-jobs", json={**payload, "outputPath": str(tmp_path / "cancel.json")}).json()["job"]
    assert client.post(f"/api/export-jobs/{queued['jobId']}/cancel", json={"clientId": "not-an-actor"}).status_code == 200
    cancelled = rows(app, "usage_events", "operation_id=? AND event_name='export'", (queued["jobId"],))
    assert [event["phase"] for event in cancelled] == ["accepted", "finished"]
    assert cancelled[-1]["outcome"] == "cancelled"

    app.state.file_export_jobs.max_concurrent_jobs = 1
    with mock.patch("process_flow_api.file_export_jobs._write_json_export", side_effect=RuntimeError("private-path")):
        failed = client.post("/api/geometry-preview/export-jobs", json={**payload, "outputPath": str(tmp_path / "fail.json")}).json()["job"]
        assert wait_job(client, failed["jobId"])["status"] == "failed"
    terminal = rows(app, "usage_events", "operation_id=? AND phase='finished'", (failed["jobId"],))
    assert len(terminal) == 1 and terminal[0]["outcome"] == "failure"
    assert terminal[0]["error_code"] == "EXPORT_FAILED"
    assert "private-path" not in json.dumps(terminal)


def test_authenticated_owner_and_export_original_owner(tmp_path):
    app = create_authenticated_app(db_path=tmp_path / "business.sqlite3")
    with AuthenticatedTestClient(app) as client:
        app.state.file_export_jobs.max_concurrent_jobs = 0
        response = client.post("/api/geometry-preview/export-jobs", json={
            "kind": "json", "clientId": "not-an-actor", "outputPath": str(tmp_path / "owner.json"),
            "geometryEntityJson": {"test": True},
        })
        job_id = response.json()["job"]["jobId"]
        cancelled = client.post(
            f"/api/export-jobs/{job_id}/cancel", json={"clientId": "not-an-actor"},
            headers={"Authorization": SECOND_TEST_AUTHORIZATION},
        )
        assert cancelled.status_code == 404
        assert client.post(f"/api/export-jobs/{job_id}/cancel", json={"clientId": "not-an-actor"}).status_code == 200
        events = rows(app, "usage_events", "event_name='export'")
        assert all(row["request_owner"] == TEST_USER_ID for row in events)
        requests = rows(app, "api_requests")
        assert [row["request_owner"] for row in requests] == [TEST_USER_ID, SECOND_TEST_USER_ID, TEST_USER_ID]
    app.state.store.close()


def test_writer_dedup_restart_and_schema_preservation(tmp_path):
    path = tmp_path / "analytics.sqlite3"
    recorder = AnalyticsRecorder(path)
    recorder.start()
    origin = {**recorder.common("dataset-test"), "request_id": "submit", "source_kind": "geometry"}
    recorder.event(origin, event_name="export", phase="accepted", operation_id="unfinished-job")
    recorder.event(origin, event_name="export", phase="accepted", operation_id="unfinished-job")
    assert recorder.flush()
    recorder.close()
    for _ in range(2):
        reopened = AnalyticsRecorder(path)
        reopened.start()
        reopened.close()
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT count(*) FROM usage_events").fetchone()[0] == 2
        assert connection.execute("SELECT outcome,error_code FROM usage_events WHERE phase='finished'").fetchone() == ("unknown", "SERVER_RESTART")
        connection.execute("UPDATE analytics_metadata SET value='99' WHERE key='schema_version'")
    unsupported = AnalyticsRecorder(path)
    unsupported.start()
    unsupported.record_request(request_record(unsupported))
    assert unsupported.flush()
    assert unsupported.dropped_records == 1
    unsupported.close()
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT count(*) FROM usage_events").fetchone()[0] == 2
        assert connection.execute("SELECT value FROM analytics_metadata WHERE key='schema_version'").fetchone()[0] == "99"


def test_database_unavailable_does_not_block_service(tmp_path):
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("block")
    app = create_authenticated_app(db_path=tmp_path / "business.sqlite3", analytics_db_path=blocked / "analytics.sqlite3")
    with AuthenticatedTestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.post("/api/reset").status_code == 200
        assert app.state.analytics.flush()
        assert app.state.analytics.dropped_records >= 3
    app.state.store.close()


def test_queue_overflow_and_write_failure_leave_recovery_gap(tmp_path):
    recorder = AnalyticsRecorder(tmp_path / "analytics.sqlite3", queue_size=1)
    recorder.record_request(request_record(recorder, "kept"))
    recorder.record_request(request_record(recorder, "dropped"))
    assert recorder.dropped_records == 1
    recorder.start()
    assert recorder.flush()
    # Simulate a failed batch transaction (including SQLITE_FULL/SQLITE_BUSY).
    original = recorder._write_batch
    called = threading.Event()
    def fail_once(connection, batch):
        if batch and not called.is_set():
            called.set()
            raise sqlite3.OperationalError("disk full; private path")
        return original(connection, batch)
    with mock.patch.object(recorder, "_write_batch", side_effect=fail_once):
        recorder.record_request(request_record(recorder, "write-failed"))
        assert recorder.flush()
        assert called.is_set()
    recorder.record_request(request_record(recorder, "recovered"))
    assert recorder.flush()
    recorder.close()
    with sqlite3.connect(recorder.db_path) as connection:
        assert connection.execute("SELECT request_id FROM api_requests ORDER BY request_id").fetchall() == [("kept",), ("recovered",)]
        gaps = connection.execute("SELECT properties_json FROM usage_events WHERE event_name='analytics.gap'").fetchall()
        assert sum(json.loads(row[0])["lost_record_count"] for row in gaps) == 2


def test_backup_restore_inspection_and_queries(service, tmp_path, capsys):
    app, client = service
    client.get("/api/health")
    assert app.state.analytics.flush()
    db = app.state.analytics.db_path
    backup = tmp_path / "snapshot.sqlite3"
    maintenance(["--db", str(db), "backup", "--output", str(backup)])
    restored = tmp_path / "restored.sqlite3"
    maintenance(["--db", str(restored), "restore", "--source", str(backup), "--offline"])
    maintenance(["--db", str(restored), "inspect"])
    report = json.loads(capsys.readouterr().out)
    assert report["api_requests"]["rows"] == 1
    assert report["integrity"] == "ok"
    queries = Path(__file__).resolve().parents[3] / "docs/reference/analytics-queries.sql"
    with sqlite3.connect(restored) as connection:
        connection.executescript(queries.read_text())
    with pytest.raises(SystemExit):
        maintenance(["--db", str(restored), "restore", "--source", str(backup), "--offline"])
    Path(str(restored) + "-wal").touch()
    with pytest.raises(SystemExit):
        maintenance(["--db", str(restored), "restore", "--source", str(backup), "--offline", "--replace"])


def test_disconnect_and_cancellation_are_recorded_without_payload(tmp_path):
    recorder = AnalyticsRecorder(tmp_path / "analytics.sqlite3")
    recorder.start()
    class Store:
        dataset_id = "dataset-test"
    async def disconnected(scope, receive, send):
        message = await receive()
        assert message["type"] == "http.disconnect"
        raise ClientDisconnect()
    async def receive():
        return {"type": "http.disconnect"}
    async def send(message):
        raise AssertionError("Do not respond on a disconnected connection")
    middleware = AnalyticsMiddleware(disconnected, recorder=recorder, store=Store())
    with pytest.raises(ClientDisconnect):
        asyncio.run(middleware({"type": "http", "method": "POST", "headers": []}, receive, send))
    async def cancelled(scope, receive, send):
        raise asyncio.CancelledError()
    middleware = AnalyticsMiddleware(cancelled, recorder=recorder, store=Store())
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(middleware({"type": "http", "method": "POST", "headers": []}, receive, send))
    assert recorder.flush()
    recorder.close()
    with sqlite3.connect(recorder.db_path) as connection:
        records = connection.execute("SELECT completion_state,status_code,error_code FROM api_requests").fetchall()
        assert records == [("disconnected", None, "REQUEST_INTERRUPTED")] * 2
    assert request_context.get() is None


def test_daily_backups_are_consistent_retained_and_not_overwritten(tmp_path):
    recorder = AnalyticsRecorder(tmp_path / "analytics.sqlite3")
    connection = recorder._connect()
    try:
        recorder._insert(connection, "api_requests", request_record(recorder, "before-backup"))
        connection.commit()
        seed = tmp_path / "seed.sqlite3"
        consistent_backup(connection, seed)
        recorder.backup_directory.mkdir()
        today = datetime.now(UTC)
        for days_ago in range(1, 36):
            day = (today - timedelta(days=days_ago)).strftime("%Y-%m-%d")
            (recorder.backup_directory / f"analytics-{day}.sqlite3").write_bytes(seed.read_bytes())
        recorder._backup_if_due(connection)
        backups = sorted(recorder.backup_directory.glob("*.sqlite3"))
        assert len(backups) == 30
        current = recorder.backup_directory / f"analytics-{today.strftime('%Y-%m-%d')}.sqlite3"
        original_bytes = current.read_bytes()
        recorder._insert(connection, "api_requests", request_record(recorder, "after-backup"))
        connection.commit()
        recorder._last_backup_date = None
        recorder._backup_if_due(connection)
        assert current.read_bytes() == original_bytes
        with sqlite3.connect(current) as backup:
            assert backup.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            assert backup.execute("SELECT count(*) FROM api_requests").fetchone()[0] == 1
        assert not list(recorder.backup_directory.glob("*.tmp*"))
    finally:
        connection.close()


def test_app_restart_preserves_records_dataset_and_unknown_owners(tmp_path):
    db = tmp_path / "business.sqlite3"
    first = create_authenticated_app(db_path=db)
    with AuthenticatedTestClient(first) as client:
        client.get("/api/health")
        first_dataset = first.state.store.dataset_id
    first.state.store.close()
    second = create_authenticated_app(db_path=db)
    with AuthenticatedTestClient(second) as client:
        client.get("/api/health")
        records = rows(second, "api_requests")
        assert len(records) == 2
        assert {row["dataset_id"] for row in records} == {first_dataset}
        assert {row["request_owner"] for row in records} == {"unknown"}
        assert len({row["server_instance_id"] for row in records}) == 2
    second.state.store.close()

@pytest.mark.parametrize('version', [1, 2])
def test_analytics_upgrade_preserves_legacy_events_and_does_not_invent_flow_revision(tmp_path, version):
    from contextlib import closing
    from process_flow_api.analytics import SCHEMA
    path = tmp_path / 'history.sqlite3'
    legacy_schema = SCHEMA.split('CREATE INDEX')[0].replace('flow_id TEXT, flow_revision INTEGER, ', '')
    if version == 1:
        legacy_schema = legacy_schema.replace('flow_instance_id TEXT, ', 'flow_instance_id TEXT, workspace_id TEXT, ')
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(legacy_schema)
        db.execute('INSERT INTO analytics_metadata VALUES (?, ?)', ('schema_version', str(version)))
        record = dict(request_owner='unknown', occurred_at='2026-01-01T00:00:00.000Z', environment='test',
                      app_version='old', server_instance_id='old', dataset_id='dataset-kept', record_version=1,
                      event_id='legacy', operation_id='legacy-operation', event_name='flow_instance.create',
                      phase='finished', outcome='success', flow_template_id='template', flow_instance_id='instance',
                      source_kind='instance', properties_json='{"kept":true}')
        if version == 1: record['workspace_id'] = 'workspace-kept'
        db.execute(f"INSERT INTO usage_events ({','.join(record)}) VALUES ({','.join('?' for _ in record)})", tuple(record.values()))
    recorder = AnalyticsRecorder(path)
    with closing(recorder._connect()) as db:
        db.row_factory = sqlite3.Row
        row = dict(db.execute('SELECT * FROM usage_events').fetchone())
        assert db.execute("SELECT value FROM analytics_metadata WHERE key='schema_version'").fetchone()[0] == '3'
        assert row['event_name'] == 'flow_instance.create'
        assert row['flow_template_id'] == 'template' and row['flow_instance_id'] == 'instance'
        assert row['dataset_id'] == 'dataset-kept' and row['record_version'] == 1
        assert row['flow_id'] is None and row['flow_revision'] is None
        assert json.loads(row['properties_json']) == ({'kept': True, 'legacy_workspace_id': 'workspace-kept'} if version == 1 else {'kept': True})
