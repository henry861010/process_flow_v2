from __future__ import annotations

import os
import re
import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from process_flow_geometry_generators import (
    GeometryGeneratorRegistry,
    register_builtin_generators,
)
from process_flow_kernel import ProcessGeometryState
from process_flow_mesh_control import MeshControlSetNotApplicable, MeshControlSetRegistry, validate_mesh_control
from process_flow_mesh_control.validation import _validate_generated_mesh_control

from .file_export_jobs import FileExportJobManager
from .wafer_arrangement import router as wafer_arrangement_router
from .analytics import AnalyticsRecorder
from .analytics_http import AnalyticsMiddleware, AnalyticsRoute
from .fixture_export import MAX_ARCHIVE_BYTES, build_fixture_archive, load_fixture_archive
from .identifiers import generated_geometry_id
from .geometry_validation import validate_catalog_structure
from .identity.provider import ApplicationIdentity, VerifiedIdentity
from .ownership import authenticated_user, personal_owner, flow_router, router as ownership_router
from .identity.http import IdentityMiddleware, identity_router
from .identity.service import DEV_HOSTS, IdentityService, IdentitySettings
from .models import (
    CdbFileExportCreateRequest,
    DashboardJobsResponse,
    ExecuteFlowResponse,
    FileExportCancelRequest,
    FileExportCreateRequest,
    FileExportJobListResponse,
    FileExportJobResponse,
    GeometryEntity,
    GeometryGeneratorDefinition,
    GeometryGeneratorPreviewRequest,
    GeometryGeneratorPreviewResponse,
    GeometryMaterializationRequest,
    GeometryMaterializationResponse,
    GeometryPreviewRequest,
    GeometryPreviewResponse,
    MeshControlSetApplyRequest,
    MeshControlSetApplyResponse,
    MeshControlSetDefinition,
    PreviewSectionResponse,
    PreviewSessionResponse,
    ProcessFlowCreate,
    ProcessFlowUpdate,
    ProcessStepTemplate,
    FlowDraftCreate,
    FlowDraftUpdate,
    FlowDraftCommit,
    FlowFamilyCreate,
    FlowFamilyUpdate,
)
from .preview_sessions import PreviewCapacityError, PreviewSessionManager, content_hash, etag_matches
from .repository import DuplicateItemError, NotFoundError, ResourceConflictError, SQLiteStore
from .seed import load_seed_fixtures
from .step_template_transfer import (
    MAX_STEP_TEMPLATE_JSON_BYTES,
    build_step_template_json,
    load_step_template_json,
)
from .services import (
    bootstrap_payload,
    create_flow,
    update_flow,
    execute_flow,
    preview_geometry,
    require_item,
    update_process_step_template,
    validate_process_step_template,
)
from .draft_service import create_draft, update_draft, commit_draft
from .data_fields import RecipeDataFieldsConflict, router as data_fields_router


def create_app(
    *,
    db_path: str | Path | None = None,
    analytics_db_path: str | Path | None = None,
    generator_registry: GeometryGeneratorRegistry | None = None,
) -> FastAPI:
    identity = IdentityService(IdentitySettings.from_environment())
    app = FastAPI(
        title="Process Flow API", version="0.0.0", lifespan=app_lifespan,
        docs_url="/api/docs", redoc_url="/api/redoc", openapi_url="/api/openapi.json",
        swagger_ui_oauth2_redirect_url="/api/docs/oauth2-redirect",
    )
    app.router.route_class = AnalyticsRoute
    app.include_router(wafer_arrangement_router)
    app.include_router(data_fields_router)
    app.include_router(identity_router(identity))
    app.include_router(ownership_router)
    app.include_router(flow_router)
    app.state.store = SQLiteStore(db_path or default_db_path())
    _configure_ownership(app.state.store, identity.settings)
    configured_analytics_path = analytics_db_path or os.environ.get("PROCESS_FLOW_API_ANALYTICS_DB_PATH")
    if configured_analytics_path is None:
        configured_analytics_path = (
            Path(":memory:") if app.state.store.db_path == Path(":memory:")
            else app.state.store.db_path.parent / "analytics.sqlite3"
        )
    if (Path(configured_analytics_path) != Path(":memory:") and
            Path(configured_analytics_path).resolve() == app.state.store.db_path.resolve()):
        raise ValueError("Analytics and business database paths must be different")
    backup_path = os.environ.get("PROCESS_FLOW_API_ANALYTICS_BACKUP_DIR")
    app.state.analytics = AnalyticsRecorder(
        configured_analytics_path, backup_directory=Path(backup_path) if backup_path else None,
    )
    app.state.file_export_jobs = FileExportJobManager(analytics=app.state.analytics)
    if generator_registry is None:
        generator_registry = GeometryGeneratorRegistry()
        register_builtin_generators(generator_registry)
    app.state.geometry_generators = generator_registry
    app.state.preview_sessions = PreviewSessionManager.from_environment(
        geometry_generators=app.state.geometry_generators
    )
    app.state.mesh_control_sets = MeshControlSetRegistry()

    allowed_origins = [identity.settings.viewer_origin]
    app.add_middleware(IdentityMiddleware, service=identity)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id"],
    )
    if identity.settings.mode == "oidc-dev":
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=sorted(DEV_HOSTS), www_redirect=False)
    app.add_middleware(AnalyticsMiddleware, recorder=app.state.analytics, store=app.state.store,
                       allowed_origins=allowed_origins)

    @app.exception_handler(DuplicateItemError)
    async def duplicate_handler(_: Request, error: DuplicateItemError):
        return JSONResponse({"message": str(error)}, status_code=status.HTTP_409_CONFLICT)

    @app.exception_handler(NotFoundError)
    async def not_found_handler(_: Request, error: NotFoundError):
        return JSONResponse({"message": f"Not found: {error.args[0]}"}, status_code=status.HTTP_404_NOT_FOUND)

    @app.exception_handler(ResourceConflictError)
    async def resource_conflict_handler(_: Request, error: ResourceConflictError):
        return JSONResponse({"message": str(error)}, status_code=status.HTTP_409_CONFLICT)

    @app.exception_handler(RecipeDataFieldsConflict)
    async def recipe_data_fields_conflict_handler(_: Request, error: RecipeDataFieldsConflict):
        return JSONResponse({"message": str(error), "code": "DATA_FIELDS_CHANGED"}, status_code=status.HTTP_409_CONFLICT)

    @app.exception_handler(PreviewCapacityError)
    async def preview_capacity_handler(_: Request, error: PreviewCapacityError):
        return JSONResponse(
            {"message": str(error)},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Retry-After": "1"},
        )

    @app.exception_handler(ValueError)
    async def value_error_handler(_: Request, error: ValueError):
        return JSONResponse({"message": str(error)}, status_code=status.HTTP_400_BAD_REQUEST)

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/bootstrap")
    async def bootstrap(request: Request):
        store = get_store(request)
        return _bootstrap_payload(request, store)

    @app.get("/api/fixture-export")
    async def export_fixtures(request: Request):
        store = get_store(request)
        with store._connection:
            store._connection.execute("BEGIN")
            store.access.require_manager(authenticated_user(request).user_id)
            payload = bootstrap_payload(store)
            payload["flowFamilies"] = store.list_flow_families()
            for flow in payload["processFlows"]:
                flow["accessGrants"] = store.access.grants(flow["id"])
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        return Response(
            content=build_fixture_archive(payload),
            media_type="application/zip",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": (
                    f'attachment; filename="process-flow-fixtures-{timestamp}.zip"'
                ),
            },
        )

    @app.post("/api/reset")
    async def reset(request: Request):
        store = get_store(request)
        manager_id = authenticated_user(request).user_id
        store.access.require_manager(manager_id)
        store.seed(load_seed_fixtures(), reset=True, manager_id=manager_id)
        await get_preview_sessions(request).clear()
        get_geometry_generators(request).clear()
        return _bootstrap_payload(request, store)

    @app.post("/api/reset-from-zip")
    async def reset_from_zip(request: Request):
        store = get_store(request)
        manager_id = authenticated_user(request).user_id
        store.access.require_manager(manager_id)
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/zip":
            raise HTTPException(status_code=415, detail="Upload a fixture ZIP as application/zip")
        if int(request.headers.get("content-length", "0")) > MAX_ARCHIVE_BYTES:
            raise HTTPException(status_code=413, detail="Fixture ZIP exceeds the 25 MB upload limit")
        content = await request.body()
        if len(content) > MAX_ARCHIVE_BYTES:
            raise HTTPException(status_code=413, detail="Fixture ZIP exceeds the 25 MB upload limit")
        fixtures = load_fixture_archive(content)
        store.seed(fixtures, reset=True, manager_id=manager_id)
        await get_preview_sessions(request).clear()
        get_geometry_generators(request).clear()
        return _bootstrap_payload(request, store)

    @app.get("/api/process-step-templates")
    async def list_process_step_templates(
        request: Request,
        search: str | None = None,
        category: str | None = None,
    ):
        return get_store(request).list_process_step_templates(search=search, category=category)

    @app.get("/api/process-step-templates/export")
    async def export_process_step_templates(request: Request):
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        return Response(
            content=build_step_template_json(get_store(request).list_process_step_templates()),
            media_type="application/json",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="process-step-templates-{timestamp}.json"',
            },
        )

    @app.post("/api/process-step-templates/import")
    async def import_process_step_templates(request: Request):
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
            raise HTTPException(status_code=415, detail="Upload step template JSON as application/json")
        limit_message = "Step template JSON exceeds the 25 MiB upload limit"
        if int(request.headers.get("content-length", "0")) > MAX_STEP_TEMPLATE_JSON_BYTES:
            raise HTTPException(status_code=413, detail=limit_message)
        content = bytearray()
        async for chunk in request.stream():
            if len(content) + len(chunk) > MAX_STEP_TEMPLATE_JSON_BYTES:
                raise HTTPException(status_code=413, detail=limit_message)
            content.extend(chunk)
        templates = load_step_template_json(bytes(content))
        return get_store(request).import_process_step_templates(templates, actor=authenticated_user(request).user_id)

    @app.get("/api/process-step-templates/{template_id}")
    async def get_process_step_template(request: Request, template_id: str):
        return require_item(get_store(request).get_process_step_template(template_id), template_id)

    @app.post("/api/process-step-templates", status_code=status.HTTP_201_CREATED)
    async def create_process_step_template(request: Request, body: ProcessStepTemplate):
        payload = body.payload()
        validate_process_step_template(payload)
        return get_store(request).insert_process_step_template(payload)

    @app.put("/api/process-step-templates/{template_id}")
    async def replace_process_step_template(
        request: Request,
        template_id: str,
        body: ProcessStepTemplate,
    ):
        return update_process_step_template(get_store(request), template_id, body)

    @app.get("/api/geometries")
    async def list_geometries(
        request: Request,
        search: str | None = None,
        category: str | None = None,
        entityType: str | None = None,
    ):
        return get_store(request).list_geometries(
            search=search,
            category=category,
            entity_type=entityType,
        )

    @app.get("/api/geometries/{geometry_id}")
    async def get_geometry(request: Request, geometry_id: str):
        return require_item(get_store(request).get_geometry(geometry_id), geometry_id)

    @app.delete("/api/geometries/{geometry_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_geometry(request: Request, geometry_id: str):
        get_store(request).delete_geometry(geometry_id, actor=authenticated_user(request).user_id)
        return None

    @app.post("/api/geometries", status_code=status.HTTP_201_CREATED)
    async def create_geometry(request: Request, body: GeometryEntity):
        payload = body.payload()
        payload["structure"] = validate_catalog_structure(payload)
        if payload.get("id") in (None, ""):
            payload["id"] = generated_geometry_id(payload)
        return get_store(request).insert_geometry(payload)

    @app.get(
        "/api/geometry-generators",
        response_model=list[GeometryGeneratorDefinition],
    )
    async def list_geometry_generators(request: Request):
        return get_geometry_generators(request).definitions()

    @app.get(
        "/api/geometry-generators/{generator_id}/versions/{generator_version}",
        response_model=GeometryGeneratorDefinition,
    )
    async def get_geometry_generator_version(
        request: Request, generator_id: str, generator_version: int
    ):
        try:
            return get_geometry_generators(request).definition(generator_id, generator_version)
        except KeyError:
            raise NotFoundError(f"{generator_id} v{generator_version}") from None

    @app.post(
        "/api/geometry-generators/{generator_id}/preview",
        response_model=GeometryGeneratorPreviewResponse,
    )
    async def preview_generated_geometry(
        request: Request,
        generator_id: str,
        body: GeometryGeneratorPreviewRequest,
    ):
        try:
            return get_geometry_generators(request).preview(
                generator_id,
                body.parameters,
                generator_version=body.generatorVersion,
            )
        except KeyError:
            raise NotFoundError(generator_id) from None

    @app.post(
        "/api/geometry-materializations",
        response_model=GeometryMaterializationResponse,
    )
    async def materialize_generated_geometry(
        request: Request,
        body: GeometryMaterializationRequest,
    ):
        try:
            preview = get_geometry_generators(request).materialize(body.previewToken)
        except KeyError:
            raise NotFoundError(body.previewToken) from None
        return {
            "geometryHash": preview["geometryHash"],
            "geometryEntityJson": preview["geometryEntityJson"],
        }

    @app.get("/api/flow-families")
    async def flow_families(request: Request) -> list[str]:
        authenticated_user(request)
        return get_store(request).list_flow_families()

    @app.post("/api/flow-families", status_code=201)
    async def add_flow_family(request: Request, body: FlowFamilyCreate):
        get_store(request).add_flow_family(body.name, authenticated_user(request).user_id)
        return {"name": body.name}

    @app.get("/api/process-flows")
    async def list_process_flows(request: Request):
        store = get_store(request)
        actor = authenticated_user(request).user_id
        return store.access.present_list(store.list_process_flows(actor=actor), actor)

    @app.get("/api/process-flows/{flow_id}")
    async def get_process_flow(request: Request, flow_id: str):
        store = get_store(request)
        store.access.require(flow_id, authenticated_user(request).user_id)
        return store.access.present(require_item(store.get_process_flow(flow_id), flow_id), authenticated_user(request).user_id)

    @app.post("/api/process-flows", status_code=201)
    async def create_process_flow(request: Request, body: ProcessFlowCreate):
        user = authenticated_user(request)
        store = get_store(request)
        if body.origin:
            store.access.require(body.origin.flowId, user.user_id)
        flow = create_flow(store, body, get_geometry_generators(request), personal_owner(user))
        return store.access.present(flow, user.user_id)

    @app.put("/api/process-flows/{flow_id}")
    async def replace_process_flow(request: Request, flow_id: str, body: ProcessFlowUpdate):
        user = authenticated_user(request)
        store = get_store(request)
        store.access.require(flow_id, user.user_id, "edit")
        flow = update_flow(store, flow_id, body, get_geometry_generators(request), actor=user.user_id)
        return store.access.present(flow, user.user_id)

    @app.patch("/api/process-flows/{flow_id}/family")
    async def update_process_flow_family(request: Request, flow_id: str, body: FlowFamilyUpdate):
        actor = authenticated_user(request).user_id
        store = get_store(request)
        flow = store.update_process_flow_family(flow_id, body.revision, body.family, actor=actor)
        return store.access.present(flow, actor)

    @app.delete("/api/process-flows/{flow_id}", status_code=204)
    async def delete_process_flow(request: Request, flow_id: str, revision: int = Query(ge=1)):
        get_store(request).delete_process_flow(flow_id, revision, authenticated_user(request).user_id)

    @app.post("/api/process-flows/{flow_id}/execute", response_model=ExecuteFlowResponse)
    async def execute_process_flow(request: Request, flow_id: str):
        get_store(request).access.require(flow_id, authenticated_user(request).user_id)
        return execute_flow(get_store(request), flow_id, get_geometry_generators(request))

    @app.get("/api/process-flow-drafts")
    async def list_flow_drafts(request: Request, user: str | None = None, search: str | None = None):
        return get_store(request).list_flow_drafts(user=user, search=search, actor=authenticated_user(request).user_id)

    @app.post("/api/process-flow-drafts", status_code=201)
    async def create_flow_draft(request: Request, body: FlowDraftCreate):
        actor = authenticated_user(request)
        if body.origin:
            get_store(request).access.require(body.origin.flowId, actor.user_id)
        body.user = actor.preferred_username or actor.user_id
        return create_draft(get_store(request), body, actor.user_id)

    @app.get("/api/process-flow-drafts/{draft_id}")
    async def get_flow_draft(request: Request, draft_id: str):
        get_store(request).access.require_draft(draft_id, authenticated_user(request).user_id)
        return require_item(get_store(request).get_flow_draft(draft_id), draft_id)

    @app.put("/api/process-flow-drafts/{draft_id}")
    async def update_flow_draft(request: Request, draft_id: str, body: FlowDraftUpdate):
        get_store(request).access.require_draft(draft_id, authenticated_user(request).user_id)
        actor = authenticated_user(request)
        body.user = actor.preferred_username or actor.user_id
        return update_draft(get_store(request), draft_id, body)

    @app.delete("/api/process-flow-drafts/{draft_id}", status_code=204)
    async def delete_flow_draft(request: Request, draft_id: str, revision: int = Query(ge=1)):
        get_store(request).access.require_draft(draft_id, authenticated_user(request).user_id)
        get_store(request).delete_flow_draft(draft_id, revision)

    @app.post("/api/process-flow-drafts/{draft_id}/commit")
    async def finish_flow_draft(request: Request, draft_id: str, body: FlowDraftCommit):
        user = authenticated_user(request)
        store = get_store(request)
        get_store(request).access.require_draft(draft_id, authenticated_user(request).user_id)
        flow = commit_draft(store, draft_id, body, get_geometry_generators(request), personal_owner(user))
        return store.access.present(flow, user.user_id)

    @app.post("/api/geometry-preview", response_model=GeometryPreviewResponse)
    async def geometry_preview(request: Request, body: GeometryPreviewRequest):
        preview_source(request, body)
        return await preview_geometry(get_store(request), body, get_geometry_generators(request))

    @app.post("/api/preview-sessions", response_model=PreviewSessionResponse)
    async def create_preview_session(request: Request, body: GeometryPreviewRequest):
        flow_id = preview_source(request, body)
        return await get_preview_sessions(request).create_session(get_store(request), body, actor=authenticated_user(request).user_id, flow_id=flow_id)

    @app.get(
        "/api/preview-sessions/{session_id}/snapshots/{snapshot_id}/mesh",
        response_class=Response,
    )
    async def get_preview_session_mesh(
        request: Request,
        session_id: str,
        snapshot_id: str,
    ):
        get_preview_sessions(request).authorize(session_id, authenticated_user(request).user_id, get_store(request))
        asset = await get_preview_sessions(request).mesh_asset(session_id, snapshot_id)
        headers = {"ETag": asset.etag, "Cache-Control": "private, no-store"}
        if etag_matches(request.headers.get("if-none-match"), asset.etag):
            return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
        return Response(
            content=asset.content,
            media_type=asset.media_type,
            headers=headers,
        )

    @app.get(
        "/api/preview-sessions/{session_id}/snapshots/{snapshot_id}/section",
        response_model=PreviewSectionResponse,
    )
    async def get_preview_session_section(
        request: Request,
        response: Response,
        session_id: str,
        snapshot_id: str,
        axis: Literal["x", "y"],
        position: float,
        tolerance: float = Query(default=0.1, gt=0),
    ):
        get_preview_sessions(request).authorize(session_id, authenticated_user(request).user_id, get_store(request))
        asset = await get_preview_sessions(request).section_asset(
            session_id,
            snapshot_id,
            axis=axis,
            position=position,
            tolerance=tolerance,
        )
        headers = {"ETag": asset.etag, "Cache-Control": "private, no-store"}
        if etag_matches(request.headers.get("if-none-match"), asset.etag):
            return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
        response.headers.update(headers)
        return asset.content

    @app.get("/api/mesh-control-sets", response_model=list[MeshControlSetDefinition])
    async def list_mesh_control_sets():
        return app.state.mesh_control_sets.definitions()

    @app.post(
        "/api/mesh-control-sets/{set_id}/apply",
        response_model=MeshControlSetApplyResponse,
    )
    async def apply_mesh_control_set(set_id: str, body: MeshControlSetApplyRequest):
        try:
            app.state.mesh_control_sets.definition(set_id)
        except KeyError:
            raise NotFoundError(set_id) from None
        try:
            state = ProcessGeometryState.from_structure(body.geometryStructure)
            definition, result = app.state.mesh_control_sets.apply(set_id, state)
            _validate_generated_mesh_control(result.mesh_control, state=state)
        except (MeshControlSetNotApplicable, ValueError, KeyError, TypeError, AttributeError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {
            "setId": definition["id"],
            "setVersion": definition["version"],
            "geometryHash": content_hash(body.geometryStructure),
            "meshControl": result.mesh_control,
            "details": result.details,
        }

    @app.post("/api/geometry-preview/cdb-jobs", response_model=FileExportJobResponse)
    async def create_geometry_preview_cdb_file_export(request: Request, body: CdbFileExportCreateRequest):
        scope = export_access(request, body)
        mesh_control = _validated_mesh_control(body.meshControl, body.geometryStructure)
        job = await app.state.file_export_jobs.create_cdb_file_export(
            **scope, client_id=body.clientId,
            geometry_structure=body.geometryStructure,
            mesh_control=mesh_control,
            output_path=body.outputPath,
            source_label=body.sourceLabel,
        )
        return {"job": job}

    @app.post("/api/geometry-preview/export-jobs", response_model=FileExportJobResponse)
    async def create_geometry_preview_file_export(request: Request, body: FileExportCreateRequest):
        scope = export_access(request, body)
        mesh_control = (
            _validated_mesh_control(body.meshControl, body.geometryStructure)
            if body.kind == "cdb" and body.meshControl is not None
            else None
        )
        job = await app.state.file_export_jobs.create_file_export_job(
            **scope, client_id=body.clientId,
            kind=body.kind,
            output_path=body.outputPath,
            source_label=body.sourceLabel,
            geometry_structure=body.geometryStructure,
            geometry_entity_json=body.geometryEntityJson,
            mesh_control=mesh_control,
        )
        return {"job": job}

    @app.get("/api/dashboard/jobs", response_model=DashboardJobsResponse)
    async def dashboard_jobs(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return await app.state.file_export_jobs.dashboard_snapshot(visible=job_visibility(request, dashboard=True))

    @app.get("/api/export-jobs", response_model=FileExportJobListResponse)
    async def list_file_export_jobs(request: Request, clientId: str):
        jobs = await app.state.file_export_jobs.list_jobs(client_id=clientId, visible=job_visibility(request))
        return {"jobs": jobs}

    @app.get("/api/export-jobs/{job_id}", response_model=FileExportJobResponse)
    async def get_file_export_job(request: Request, job_id: str, clientId: str | None = None):
        if clientId is None:
            get_store(request).access.require_manager(authenticated_user(request).user_id)
        job = await app.state.file_export_jobs.get_job(job_id=job_id, client_id=clientId,
                                                      visible=job_visibility(request, dashboard=clientId is None))
        if job is None:
            raise NotFoundError(job_id)
        return {"job": job}

    @app.post("/api/export-jobs/{job_id}/cancel", response_model=FileExportJobResponse)
    async def cancel_file_export_job(request: Request, job_id: str, body: FileExportCancelRequest):
        job = await app.state.file_export_jobs.cancel_job(job_id=job_id, client_id=body.clientId, visible=job_visibility(request))
        if job is None:
            raise NotFoundError(job_id)
        return {"job": job}

    return app


def export_access(request, body):
    actor = authenticated_user(request).user_id
    if body.previewSessionId:
        session = get_preview_sessions(request).authorize(body.previewSessionId, actor, get_store(request))
        flow_id = session.flow_id
        snapshot = session.snapshot(session.initial_snapshot_id)
        if body.kind == "cdb":
            body.geometryStructure = snapshot.geometry_structure
        else:
            body.geometryEntityJson = snapshot.geometry_entity_json
    else:
        flow_id = body.analyticsContext.flowId if body.analyticsContext else None
        if flow_id:
            get_store(request).access.require(flow_id, actor)
    if flow_id and body.kind != "cdb":
        get_store(request).access.require(flow_id, actor, "edit")
    return {"actor": actor, "flow_id": flow_id, "private": flow_id is None}


def job_visibility(request, *, dashboard=False):
    actor = authenticated_user(request).user_id
    access = get_store(request).access
    manager = dashboard and access.is_manager(actor)

    def visible(job):
        if job.actor != actor and not (manager and not job.private):
            return False
        if job.flow_id:
            try:
                access.require(job.flow_id, actor)
            except HTTPException:
                return False
        return True
    return visible


def preview_source(request: Request, body: GeometryPreviewRequest) -> str | None:
    if body.sourceDraftId:
        get_store(request).access.require_draft(body.sourceDraftId, authenticated_user(request).user_id)
    flow_id = body.flowId or body.sourceFlowId
    if flow_id:
        get_store(request).access.require(flow_id, authenticated_user(request).user_id)
    return flow_id


def _configure_ownership(store: SQLiteStore, settings: IdentitySettings) -> None:
    manager = os.environ.get("PROCESS_FLOW_INITIAL_SUPER_MANAGER_ID")
    if settings.mode == "oidc-dev":
        issuer = os.environ.get("PROCESS_FLOW_OIDC_ISSUER", "http://127.0.0.1:9000").rstrip("/")
        for username in ("alice", "bob", "casey"):
            account = ApplicationIdentity.from_verified(
                VerifiedIdentity(issuer, f"synthetic-{username}", preferred_username=username))
            store.access.remember(account, initial=True)
            if username == "alice" and manager is None:
                manager = account.user_id
    if manager is not None:
        if not re.fullmatch(r"usr_[0-9a-f]{64}", manager):
            raise ValueError("PROCESS_FLOW_INITIAL_SUPER_MANAGER_ID must be a stable application user ID")
        store.access.bootstrap_manager(manager)


def _validate_mesh_control(mesh_control: dict[str, Any], *, state=None) -> None:
    validate_mesh_control(mesh_control, state=state)


def _validated_mesh_control(mesh_control: dict[str, Any], geometry_structure=None) -> dict[str, Any]:
    try:
        has_regions = isinstance(mesh_control, dict) and isinstance(mesh_control.get("controls"), list) and any(
            isinstance(control, dict) and control.get("method") == "3D_REGION"
            for control in mesh_control["controls"]
        )
        state = ProcessGeometryState.from_structure(geometry_structure) if has_regions else None
        _validate_mesh_control(mesh_control, state=state)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid meshControl: {error}",
        ) from error
    return mesh_control


@asynccontextmanager
async def app_lifespan(app: FastAPI):
    app.state.store.seed(load_seed_fixtures(), reset=False)
    await asyncio.to_thread(app.state.analytics.start)
    try:
        yield
    finally:
        try:
            await app.state.file_export_jobs.shutdown()
        finally:
            try:
                await app.state.preview_sessions.shutdown()
            finally:
                await asyncio.to_thread(app.state.analytics.close)


def default_db_path() -> Path:
    env_path = os.environ.get("PROCESS_FLOW_API_DB_PATH")
    if env_path:
        return Path(env_path)
    return Path(__file__).resolve().parents[5] / ".data" / "process-flow.sqlite3"


def get_store(request: Request) -> SQLiteStore:
    return request.app.state.store


def get_preview_sessions(request: Request) -> PreviewSessionManager:
    return request.app.state.preview_sessions


def get_geometry_generators(request: Request) -> GeometryGeneratorRegistry:
    return request.app.state.geometry_generators


def _bootstrap_payload(request: Request, store: SQLiteStore):
    user_id = authenticated_user(request).user_id
    payload = bootstrap_payload(store, actor=user_id)
    payload["processFlows"] = store.access.present_list(payload["processFlows"], user_id)
    payload["geometryGenerators"] = get_geometry_generators(request).definitions()
    return payload


app = create_app()
