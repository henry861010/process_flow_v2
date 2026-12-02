from __future__ import annotations
from process_flow_geometry_generators import GeometryGeneratorRegistry
from .identifiers import generated_draft_id
from .models import FlowDraftCreate, FlowDraftUpdate, FlowDraftCommit
from .repository import SQLiteStore, utc_now
from .services import prepare_flow


def create_draft(store: SQLiteStore, body: FlowDraftCreate, actor: str | None = None):
    now = utc_now()
    return store.insert_flow_draft({**body.payload(), "id": generated_draft_id(), "revision": 1,
                                   "createdAt": now, "updatedAt": now}, actor=actor, recipe_data_edits=body.recipeDataEdits)


def update_draft(store: SQLiteStore, id_: str, body: FlowDraftUpdate):
    return store.update_flow_draft(id_, body.payload(), recipe_data_edits=body.recipeDataEdits)


def commit_draft(store: SQLiteStore, id_: str, body: FlowDraftCommit, generators: GeometryGeneratorRegistry,
                 owner: dict[str, str]):
    store._required_draft(id_, body.revision)
    resource = prepare_flow(store, body.flow, generators)
    return store.commit_flow_draft(id_, body.revision, {**resource, **owner}, recipe_data_edits=body.flow.recipeDataEdits)
