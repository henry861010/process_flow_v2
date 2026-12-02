import io
import json
import sqlite3
import zipfile
from dataclasses import replace

import pytest

from authenticated_api import (
    AuthenticatedTestClient, SECOND_TEST_AUTHORIZATION, SECOND_TEST_USER_ID, TEST_AUTHORIZATION,
    TEST_USER_ID, _IDENTITIES, create_authenticated_app,
)
from process_flow_api.repository import SQLiteStore
from process_flow_api.seed import load_seed_fixtures

BOB = {"Authorization": SECOND_TEST_AUTHORIZATION}


@pytest.fixture
def client(tmp_path):
    app = create_authenticated_app(db_path=tmp_path / "flows.sqlite3")
    try:
        with AuthenticatedTestClient(app) as client:
            yield client
    finally:
        app.state.store.close()


def create_body(flow, name):
    return {key: flow[key] for key in ("definition", "configuration", "version")} | {"name": name}


def test_individual_ownership_survives_edits_rename_and_account_reuse(client, monkeypatch):
    shared = client.get("/api/process-flows").json()[0]
    body = create_body(shared, "Personal")
    created = client.post("/api/process-flows", json={**body, "owner": "bob", "ownerUserId": SECOND_TEST_USER_ID})
    assert created.status_code == 201
    flow = created.json()
    assert (flow["owner"], flow["ownerKind"], flow["ownerUserId"], flow["canDelete"]) == ("alice", "user", TEST_USER_ID, True)
    path = "/api/process-flows/" + flow["id"]
    assert client.get(path, headers=BOB).status_code == 404
    grant = path + "/members/user/" + SECOND_TEST_USER_ID
    assert client.put(grant, json={"role": "viewer"}).status_code == 204
    assert client.get(path, headers=BOB).json()["canEdit"] is False
    assert client.put(path, headers=BOB, json={**body, "revision": 1}).status_code == 403
    assert client.put(grant, headers=BOB, json={"role": "editor"}).status_code == 403
    assert client.put(grant, json={"role": "editor"}).status_code == 204
    edited = client.put(path, headers=BOB, json={**body, "revision": 1, "ownerKind": "super_managers", "owner": "bob"})
    assert edited.status_code == 200
    assert edited.json()["ownerUserId"] == TEST_USER_ID
    assert client.delete(path + "?revision=1", headers=BOB).status_code == 403
    assert client.delete(path + "?revision=1").status_code == 409

    for credential, username in [(TEST_AUTHORIZATION, "new-alice"), (SECOND_TEST_AUTHORIZATION, "alice")]:
        monkeypatch.setitem(_IDENTITIES, credential, replace(_IDENTITIES[credential], preferred_username=username))
        assert client.get("/api/auth/me", headers={"Authorization": credential}).json()["preferredUsername"] == username
    assert client.get(path, headers=BOB).json()["owner"] == "new-alice"
    assert client.delete(path + "?revision=2", headers=BOB).status_code == 403
    branch = client.post("/api/process-flows", headers=BOB, json={
        **body, "name": "Branch", "origin": {"flowId": flow["id"], "revision": 2}})
    assert branch.json()["ownerUserId"] == SECOND_TEST_USER_ID
    copy_path = "/api/process-flows/" + branch.json()["id"]
    assert client.get(copy_path + "/members", headers=BOB).json()["members"] == []
    assert client.delete(grant).status_code == 204
    assert client.get(path, headers=BOB).status_code == 404
    assert client.get(copy_path, headers=BOB).status_code == 200
    assert client.delete(copy_path + "?revision=1").status_code == 204
    assert client.delete(path + "?revision=2").status_code == 204


def test_draft_publisher_and_missing_claim(client, monkeypatch):
    shared = client.get("/api/process-flows").json()[0]
    body = create_body(shared, "Published")
    state = {"metadata": {"name": "Draft", "version": "1", "owner": "hand-entered", "description": ""},
             "configuration": body["configuration"], "nodes": [], "edges": [], "viewport": {"x": 0, "y": 0, "zoom": 1}}
    draft = client.post("/api/process-flow-drafts", json={"user": "alice", "name": "Draft", "state": state}).json()
    path = f"/api/process-flow-drafts/{draft['id']}/commit"
    verified = _IDENTITIES[SECOND_TEST_AUTHORIZATION]
    monkeypatch.setitem(_IDENTITIES, SECOND_TEST_AUTHORIZATION, replace(verified, preferred_username=None))
    assert client.post("/api/process-flows", headers=BOB, json=body).status_code == 422
    commit = {"revision": draft["revision"], "flow": {**body, "owner": "alice"}}
    assert client.post(path, headers=BOB, json=commit).status_code == 404
    monkeypatch.setitem(_IDENTITIES, SECOND_TEST_AUTHORIZATION, verified)
    assert client.get("/api/process-flow-drafts", headers=BOB).json() == []
    result = client.post(path, json=commit)
    assert result.json()["ownerUserId"] == TEST_USER_ID
    assert result.json()["owner"] == "alice"


def test_membership_and_restore_authorization(client):
    flows = client.get("/api/process-flows", headers=BOB).json()
    assert flows == []
    shared = client.get("/api/process-flows").json()[0]
    path = f"/api/process-flows/{shared['id']}?revision={shared['revision']}"
    member = "/api/super-managers/" + SECOND_TEST_USER_ID
    assert shared["owner"] == "Super Managers" and shared["canDelete"]
    assert client.get("/api/super-managers", headers=BOB).status_code == 403
    assert client.put(member, headers=BOB).status_code == 403
    assert client.delete("/api/super-managers/" + TEST_USER_ID).status_code == 409
    assert client.get("/api/super-managers?prefix=b").json()["candidates"][0]["userId"] == SECOND_TEST_USER_ID
    assert client.put(member).status_code == 204
    assert client.delete(path, headers=BOB).status_code == 204
    assert client.post("/api/reset", headers=BOB).status_code == 200
    snapshot = client.get("/api/fixture-export").content
    headers = {**BOB, "Content-Type": "application/zip"}
    assert client.post("/api/reset-from-zip", headers=headers, content=snapshot).status_code == 200
    assert client.delete(member).status_code == 204
    assert client.delete(path, headers=BOB).status_code == 404
    assert client.post("/api/reset-from-zip", headers=headers, content=snapshot).status_code == 403
    assert client.post("/api/reset", headers=BOB).status_code == 403
    assert client.delete(path).status_code == 204


def test_restore_formats_and_atomic_rejection(client):
    body = create_body(client.get("/api/process-flows").json()[0], "Personal backup")
    personal = client.post("/api/process-flows", headers=BOB, json=body).json()
    path = "/api/process-flows/" + personal["id"]
    archive = client.get("/api/fixture-export").content
    headers = {"Content-Type": "application/zip"}
    assert client.post("/api/reset-from-zip", content=archive, headers=headers).status_code == 200
    assert client.get(path, headers=BOB).json() == personal
    for legacy in (False, True):
        output = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(archive)) as source, zipfile.ZipFile(output, "w") as target:
            for filename in source.namelist():
                items = json.loads(source.read(filename))
                if filename == "process-flows.json":
                    for flow in items:
                        if legacy:
                            flow["schemaVersion"] = 3
                            flow.pop("ownerKind")
                            flow.pop("accessGrants")
                        flow.pop("ownerUserId", None)
                target.writestr(filename, json.dumps(items))
        result = client.post("/api/reset-from-zip", content=output.getvalue(), headers=headers)
        if legacy:
            assert result.status_code == 200
            assert client.get(path, headers=BOB).status_code == 404
            assert client.get(path).json()["ownerKind"] == "super_managers"
        else:
            assert result.status_code == 400
            assert client.get(path, headers=BOB).json() == personal


def test_v17_migrates_once_and_backs_up(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    db = SQLiteStore(path)
    db.seed(load_seed_fixtures())
    flow = db.list_process_flows()[0]
    db.close()
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE schema_metadata SET value='17' WHERE key='databaseSchemaVersion'")
        conn.execute("UPDATE process_flows SET owner='alice', payload=json_set(json_remove(payload, '$.ownerKind'), '$.owner','alice')")
        conn.execute("DROP TABLE super_managers")
        conn.execute("DROP TABLE application_users")
    app = create_authenticated_app(db_path=path)
    try:
        with AuthenticatedTestClient(app) as client:
            migrated = client.get("/api/process-flows/" + flow["id"]).json()
            assert (migrated["ownerKind"], migrated["revision"]) == ("super_managers", flow["revision"])
            personal = client.post("/api/process-flows", json=create_body(flow, "After migration")).json()
        with sqlite3.connect(app.state.store.migration_backup_path) as backup:
            assert backup.execute("SELECT DISTINCT owner FROM process_flows").fetchall() == [("alice",)]
    finally:
        app.state.store.close()
    reopened = SQLiteStore(path)
    try:
        assert reopened.get_process_flow(personal["id"])["ownerUserId"] == TEST_USER_ID
    finally:
        reopened.close()


def test_preview_export_revocation_and_archive_grants(client, tmp_path):
    flow_id = "flow_inst_aaa_demo_hbm4_alpha"
    path = f"/api/process-flows/{flow_id}"
    grant = path + "/members/user/" + SECOND_TEST_USER_ID
    client.get("/api/auth/me", headers=BOB)
    assert client.get("/api/fixture-export", headers=BOB).status_code == 403
    assert client.put(grant, json={"role": "viewer"}).status_code == 204
    assert [f["id"] for f in client.get("/api/bootstrap", headers=BOB).json()["processFlows"]] == [flow_id]
    flow = client.get(path, headers=BOB).json()
    branch = client.post("/api/process-flows", headers=BOB, json={
        **create_body(flow, "Viewer copy"), "origin": {"flowId": flow_id, "revision": flow["revision"]}})
    assert branch.status_code == 201
    assert branch.json()["ownerUserId"] == SECOND_TEST_USER_ID
    archive = client.get("/api/fixture-export").content
    assert client.delete(grant).status_code == 204
    assert client.post("/api/reset-from-zip", content=archive, headers={"Content-Type": "application/zip"}).status_code == 200
    assert client.get(path, headers=BOB).json()["canEdit"] is False

    preview = client.post("/api/preview-sessions", headers=BOB, json={
        "flowId": flow_id, "target": {"type": "flowInput", "flowInputId": "incoming_panel"}})
    assert preview.status_code == 200, preview.text
    session = preview.json()
    snapshot = session["snapshots"][0]
    assert client.get(snapshot["meshUrl"]).status_code == 404
    client.app.state.file_export_jobs.max_concurrent_jobs = 0
    export = {"previewSessionId": session["sessionId"], "kind": "cdb", "clientId": "browser",
              "outputPath": str(tmp_path / "preview.cdb"), "geometryStructure": snapshot["geometryEntityJson"]["structure"],
              "meshControl": {"schemaVersion": "1.0.0", "unitSystem": "um", "mesher": "process_flow_2_5d",
                              "globalElementSize": 5, "symmetry": "full", "controls": []}}
    response = client.post("/api/geometry-preview/cdb-jobs", headers=BOB, json=export)
    assert response.status_code == 200, response.text
    job = response.json()["job"]["jobId"]
    assert client.get("/api/dashboard/jobs").json()["jobs"][0]["jobId"] == job
    assert client.post(f"/api/export-jobs/{job}/cancel", json={"clientId": "browser"}).status_code == 404
    assert client.delete(grant).status_code == 204
    assert client.get(snapshot["meshUrl"], headers=BOB).status_code == 404
    assert client.post("/api/geometry-preview/cdb-jobs", headers=BOB, json=export).status_code == 404
    dashboard = client.get("/api/dashboard/jobs", headers=BOB).json()
    assert dashboard["queuedCount"] == 1 and not dashboard["jobs"]
    assert client.get("/api/export-jobs?clientId=browser", headers=BOB).json() == {"jobs": []}


def test_group_grant_rejected_before_restore(client):
    archive = client.get("/api/fixture-export").content
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive)) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            entries = json.loads(source.read(name))
            if name == "process-flows.json":
                entries[0]["accessGrants"] = [{"subjectType": "group", "subjectId": "department-a", "role": "viewer"}]
            target.writestr(name, json.dumps(entries))
    dataset = client.app.state.store.dataset_id
    result = client.post("/api/reset-from-zip", content=out.getvalue(), headers={"Content-Type": "application/zip"})
    assert result.status_code == 400
    assert "Unsupported grant subject type" in result.text
    assert client.app.state.store.dataset_id == dataset


def test_upgrade_v18_keeps_owner_and_archives_unverified_drafts(tmp_path):
    db_path = tmp_path / "v18.sqlite3"
    store = SQLiteStore(db_path)
    store.seed(load_seed_fixtures())
    flow = store.list_process_flows()[0]
    actor = {"owner": "alice", "ownerKind": "user", "ownerUserId": TEST_USER_ID}
    personal = store.insert_process_flow({**flow, **actor, "id": "personal", "name": "Personal before upgrade"})
    store.insert_flow_draft({"id": "old", "name": "Old", "user": TEST_USER_ID, "state": {},
                             "revision": 1, "createdAt": "before", "updatedAt": "before"})
    store.close()
    with sqlite3.connect(db_path) as db:
        db.execute("DROP TABLE draft_owners")
        db.execute("DROP TABLE flow_access_grants")
        db.execute("UPDATE schema_metadata SET value='18' WHERE key='databaseSchemaVersion'")
    upgraded = SQLiteStore(db_path)
    try:
        assert upgraded.migration_backup_path.is_file()
        assert upgraded.get_process_flow(personal["id"]) == personal
        assert upgraded.list_flow_drafts(actor=TEST_USER_ID) == []
        assert upgraded.get_flow_draft("old")["user"] == TEST_USER_ID
        assert upgraded.access.grants(personal["id"]) == []
    finally:
        upgraded.close()


def test_directory_pregrant_and_field_proposal_permissions(client):
    # The synthetic directory can know the stable identity before its first request.
    from process_flow_api.identity.provider import ApplicationIdentity

    store = client.app.state.store
    store.access.remember(ApplicationIdentity.from_verified(_IDENTITIES[SECOND_TEST_AUTHORIZATION]), initial=True)
    flow = client.get("/api/process-flows").json()[0]
    path = "/api/process-flows/" + flow["id"]
    person = client.get(path + "/members?prefix=b").json()["candidates"][0]
    assert person == {"subjectId": SECOND_TEST_USER_ID, "subjectType": "user", "username": "bob"}
    grant = f"{path}/members/user/{person['subjectId']}"
    assert client.put(grant, json={"role": "viewer"}).status_code == 204
    assert client.get(path, headers=BOB).status_code == 200
    template_id = flow["definition"]["stepRefs"][0]["processStepTemplateId"]
    field_path = f"/api/process-step-templates/{template_id}/data-fields?flowId={flow['id']}"
    proposal = {"name": "Needle model", "valueType": "string", "reason": "Recipe traceability", "revision": 1}
    assert client.post(field_path, headers=BOB, json=proposal).status_code == 403
    assert client.put(grant, json={"role": "editor"}).status_code == 204
    created = client.post(field_path, headers=BOB, json={**proposal, "actor": "forged"})
    assert created.status_code == 201, created.text
    assert created.json()["dataFieldDefinitions"][-1]["createdBy"] == "bob"
    assert client.get("/api/data-field-reviews", headers=BOB).status_code == 403
    assert client.delete(grant).status_code == 204
    assert client.post(field_path, headers=BOB, json=proposal).status_code == 404


def test_family_catalog_and_flow_selection(client):
    catalog = "/api/flow-families"
    assert client.get(catalog, headers={"Authorization": ""}).status_code == 401
    assert client.get(catalog, headers=BOB).json() == []
    assert client.post(catalog, json={"name": " Sample-B "}).json() == {"name": "sample-b"}
    assert client.post(catalog, json={"name": "sample-a"}).status_code == 201
    assert client.post(catalog, json={"name": " Sample-A "}).status_code == 409
    assert client.post(catalog, json={"name": "  "}).status_code == 422
    assert client.get(catalog, headers=BOB).json() == ["sample-a", "sample-b"]

    body = create_body(client.get("/api/process-flows").json()[0], "Family test")
    created = client.post("/api/process-flows", json={**body, "family": "sample-a"}).json()
    path = "/api/process-flows/" + created["id"]
    assert created["family"] == "sample-a"
    assert client.put(path + "/members/user/" + SECOND_TEST_USER_ID, json={"role": "editor"}).status_code == 204
    assert client.post(catalog, headers=BOB, json={"name": "custom"}).status_code == 403
    update = {**body, "revision": 1}
    assert client.put(path, headers=BOB, json={**update, "family": "custom"}).status_code == 400
    assert client.put(path, headers=BOB, json=update).json()["family"] == "sample-a"
    assert client.put(path, headers=BOB, json={**update, "family": "sample-b", "revision": 2}).json()["family"] == "sample-b"
    cleared = client.put(path, headers=BOB, json={**update, "family": "  ", "revision": 3})
    assert cleared.status_code == 200 and cleared.json().get("family") is None


def test_family_patch_checks_current_access_and_revision_and_changes_only_family(client, monkeypatch):
    casey_auth = "Bearer synthetic-casey-credential"
    casey = replace(_IDENTITIES[TEST_AUTHORIZATION], subject="casey-test-subject", preferred_username="casey")
    monkeypatch.setitem(_IDENTITIES, casey_auth, casey)
    casey_headers = {"Authorization": casey_auth}
    casey_id = client.get("/api/auth/me", headers=casey_headers).json()["userId"]
    assert client.get("/api/auth/me", headers=BOB).status_code == 200

    assert client.post("/api/flow-families", json={"name": "sample-a"}).status_code == 201
    source = client.get("/api/process-flows").json()[0]
    body = create_body(source, "Family patch") | {
        "description": "Keep this description",
        "origin": {"flowId": source["id"], "revision": source["revision"]},
    }
    assert client.put(f"/api/process-flows/{source['id']}/members/user/{SECOND_TEST_USER_ID}",
                      json={"role": "viewer"}).status_code == 204
    result = client.post("/api/process-flows", headers=BOB, json=body)
    assert result.status_code == 201
    before = result.json()
    flow_path = "/api/process-flows/" + before["id"]
    path = flow_path + "/family"
    members = flow_path + "/members"
    grant = f"{members}/user/{casey_id}"
    update = {"family": "sample-a", "revision": 1}

    assert client.patch(path, json=update, headers={"Authorization": ""}).status_code == 401
    assert client.patch(path, json=update, headers=casey_headers).status_code == 404
    assert client.put(grant, json={"role": "viewer"}, headers=BOB).status_code == 204
    assert client.patch(path, json=update, headers=casey_headers).status_code == 403
    assert client.patch(path, json={"revision": 1}, headers=BOB).status_code == 422
    assert client.patch(path, json=update | {"family": "unknown"}, headers=BOB).status_code == 400
    assert client.get(flow_path, headers=BOB).json() == before

    changed = client.patch(path, json=update | {"family": " Sample-A "}, headers=BOB)
    assert changed.status_code == 200
    assert changed.json() == before | {"family": "sample-a", "revision": 2}
    assert client.patch(path, json=update).status_code == 409
    assert client.put(flow_path, json=body | {"revision": 1}).status_code == 409
    assert client.patch(path, json=update | {"revision": 2}).json() == changed.json()
    assert client.get(members).json()["members"][0]["role"] == "viewer"

    assert client.put(grant, json={"role": "editor"}).status_code == 204
    cleared = client.patch(path, json={"family": None, "revision": 2}, headers=casey_headers)
    assert cleared.status_code == 200
    assert cleared.json() == before | {
        "family": None, "revision": 3, "canDelete": False, "canManageMembers": False,
    }
    assert client.get(members).json()["members"][0]["role"] == "editor"
    assert client.patch(path, json={"family": "sample-a", "revision": 3}).json() == before | {
        "family": "sample-a", "revision": 4,
    }
    assert client.delete(grant).status_code == 204
    assert client.patch(path, json={"family": None, "revision": 4}, headers=casey_headers).status_code == 404


@pytest.mark.parametrize("override,expected", [({}, "sample-a"), ({"family": None}, None)])
def test_draft_family_updates_and_commit(client, override, expected):
    client.post("/api/flow-families", json={"name": "sample-a"})
    flow = create_body(client.get("/api/process-flows").json()[0], "Published draft")
    metadata = {"name": "Draft", "version": "1", "owner": "alice", "description": ""}
    state = {"metadata": metadata, "configuration": flow["configuration"], "nodes": [], "edges": [],
             "viewport": {"x": 0, "y": 0, "zoom": 1}}
    body = {"name": "Draft", "user": "alice", "state": state}
    route = "/api/process-flow-drafts"
    metadata["family"] = "unknown"
    assert client.post(route, json=body).status_code == 400
    metadata["family"] = "sample-a"
    draft = client.post(route, json=body).json()
    path = route + "/" + draft["id"]
    del metadata["family"]
    assert client.put(path, json={**body, "revision": 1}).json()["state"]["metadata"]["family"] == "sample-a"
    metadata["family"] = None
    cleared = client.put(path, json={**body, "revision": 2})
    assert cleared.status_code == 200 and cleared.json()["state"]["metadata"].get("family") is None
    metadata["family"] = "sample-a"
    assert client.put(path, json={**body, "revision": 3}).status_code == 200
    commit = {"revision": 4, "flow": {**flow, "family": "unknown"}}
    assert client.post(path + "/commit", json=commit).status_code == 400
    assert client.get(path).json()["state"]["metadata"]["family"] == "sample-a"
    published = client.post(path + "/commit", json={**commit, "flow": {**flow, **override}})
    assert published.status_code == 200 and published.json().get("family") == expected


def test_family_archives_restore_used_unused_and_legacy(client):
    catalog = "/api/flow-families"
    headers = {"Content-Type": "application/zip"}
    legacy = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(client.get("/api/fixture-export").content)) as source, zipfile.ZipFile(legacy, "w") as target:
        for name in source.namelist():
            if name != "flow-families.json":
                target.writestr(name, source.read(name))
    for name in ["sample-a", "sample-b"]:
        client.post(catalog, json={"name": name})
    body = create_body(client.get("/api/process-flows").json()[0], "Archive family")
    flow = client.post("/api/process-flows", json={**body, "family": "sample-b"}).json()
    archive = client.get("/api/fixture-export").content
    assert client.post("/api/reset-from-zip", headers=headers, content=legacy.getvalue()).status_code == 200
    assert client.get(catalog).json() == []
    assert client.post("/api/reset-from-zip", headers=headers, content=archive).status_code == 200
    assert client.get("/api/process-flows/" + flow["id"]).json()["family"] == "sample-b"
    assert client.get(catalog).json() == ["sample-a", "sample-b"]


def test_v19_family_migration_preserves_flows(tmp_path):
    path = tmp_path / "v19.sqlite3"
    store = SQLiteStore(path)
    store.seed(load_seed_fixtures())
    before = store.list_process_flows()
    store.close()
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE schema_metadata SET value='19' WHERE key='databaseSchemaVersion'")
        conn.execute("DROP TABLE flow_families")
    store = SQLiteStore(path)
    try:
        assert store.list_flow_families() == []
        assert store.list_process_flows() == before
        assert store.migration_backup_path.is_file()
    finally:
        store.close()
