"""Stable account identifiers and flow ownership in the application database."""
from __future__ import annotations

import sqlite3
from typing import Literal
from pydantic import BaseModel, ConfigDict

from fastapi import APIRouter, HTTPException, Request

from .identity.provider import ApplicationIdentity, get_current_user

SHARED_OWNER = {"owner": "Super Managers", "ownerKind": "super_managers"}


def authenticated_user(request: Request) -> ApplicationIdentity:
    identity = get_current_user(request)
    if identity is None:
        raise HTTPException(401, "Authentication required")
    return identity


def personal_owner(identity: ApplicationIdentity) -> dict[str, str]:
    if not identity.preferred_username:
        raise HTTPException(422, "Your identity provider must supply a company account to create a flow.")
    return {"ownerKind": "user", "ownerUserId": identity.user_id, "owner": identity.preferred_username}


class FlowAccess:
    def __init__(self, connection: sqlite3.Connection):
        self.db = connection

    def create_tables(self) -> None:
        self.db.execute("CREATE TABLE IF NOT EXISTS application_users (user_id TEXT PRIMARY KEY, username TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS super_managers (user_id TEXT PRIMARY KEY)")

        self.db.execute("""CREATE TABLE IF NOT EXISTS flow_access_grants (
            flow_id TEXT NOT NULL REFERENCES process_flows(id) ON DELETE CASCADE,
            subject_type TEXT NOT NULL CHECK(subject_type IN ('user','group')),
            subject_id TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('viewer','editor')),
            PRIMARY KEY(flow_id, subject_type, subject_id))""")
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_flow_subject ON flow_access_grants(subject_type,subject_id,flow_id)")
        self.db.execute("""CREATE TABLE IF NOT EXISTS draft_owners (
            draft_id TEXT PRIMARY KEY REFERENCES process_flow_drafts(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL)""")

    def require_draft(self, draft_id: str, actor: str) -> None:
        if not self.db.execute("SELECT 1 FROM draft_owners WHERE draft_id=? AND user_id=?", (draft_id, actor)).fetchone():
            raise HTTPException(404, "Draft not found")

    def reference_label(self, kind: str, identifier: str, actor: str | None) -> str:
        if actor is not None:
            try:
                if kind == "flow draft":
                    self.require_draft(identifier, actor)
                else:
                    self.require(identifier, actor)
            except HTTPException:
                return f"a {kind}"
        return f"{kind} {identifier}"

    def grants(self, flow_id: str):
        return [dict(row) for row in self.db.execute(
            "SELECT subject_type AS subjectType, subject_id AS subjectId, role FROM flow_access_grants WHERE flow_id=? ORDER BY subject_type, subject_id",
            (flow_id,))]

    def require(self, flow_id: str, actor: str, action: Literal["read", "edit", "manage"] = "read") -> str:
        row = self.db.execute("""
            SELECT json_extract(f.payload,'$.ownerUserId') AS owner_id, g.role
            FROM process_flows f LEFT JOIN flow_access_grants g
            ON g.flow_id=f.id AND g.subject_type='user' AND g.subject_id=? WHERE f.id=?
        """, (actor, flow_id)).fetchone()
        if row and (self.is_manager(actor) or row["owner_id"] == actor):
            return "owner"
        if not row or not row["role"]:
            raise HTTPException(404, "Flow not found")
        if action == "manage" or (action == "edit" and row["role"] != "editor"):
            raise HTTPException(403, "Insufficient flow permissions")
        return row["role"]

    def remember(self, identity: ApplicationIdentity, *, initial: bool = False) -> None:
        if not identity.preferred_username:
            return
        known = self.db.execute("SELECT username FROM application_users WHERE user_id=?", (identity.user_id,)).fetchone()
        if known and (initial or known["username"] == identity.preferred_username):
            return
        conflict = "DO NOTHING" if initial else (
            "DO UPDATE SET username=excluded.username WHERE username IS NOT excluded.username"
        )
        with self.db:
            self.db.execute("INSERT INTO application_users VALUES (?, ?) ON CONFLICT(user_id) " + conflict,
                            (identity.user_id, identity.preferred_username))

    def bootstrap_manager(self, user_id: str) -> None:
        with self.db:
            self.db.execute("INSERT INTO super_managers SELECT ? WHERE NOT EXISTS (SELECT 1 FROM super_managers)",
                            (user_id,))

    def is_manager(self, user_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM super_managers WHERE user_id=?", (user_id,)).fetchone() is not None

    def require_manager(self, user_id: str) -> None:
        if not self.is_manager(user_id):
            raise HTTPException(403, "Super manager access required")

    def present(self, flow: dict, user_id: str) -> dict:
        role = self.require(flow["id"], user_id)
        return {**flow, "canDelete": role == "owner", "canManageMembers": role == "owner", "canEdit": role != "viewer"}

    def present_list(self, flows: list[dict], user_id: str) -> list[dict]:
        manager = self.is_manager(user_id)
        grants = dict(self.db.execute("SELECT flow_id, role FROM flow_access_grants WHERE subject_type='user' AND subject_id=?", (user_id,)))
        result = []
        for flow in flows:
            owner = manager or flow.get("ownerUserId") == user_id
            role = grants.get(flow["id"])
            if owner or role:
                result.append({**flow, "canManageMembers": owner, "canDelete": owner, "canEdit": owner or role == "editor"})
        return result

    def update_member(self, actor: str, target: str, *, grant: bool) -> None:
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.require_manager(actor)
            if grant:
                if not self.db.execute("SELECT 1 FROM application_users WHERE user_id=?", (target,)).fetchone():
                    raise HTTPException(404, "Unknown account")
                self.db.execute("INSERT OR IGNORE INTO super_managers VALUES (?)", (target,))
            elif self.is_manager(target):
                if self.db.execute("SELECT COUNT(*) FROM super_managers").fetchone()[0] == 1:
                    raise HTTPException(409, "Keep at least one super manager")
                self.db.execute("DELETE FROM super_managers WHERE user_id=?", (target,))

    def directory(self, prefix: str) -> dict:
        members = self.db.execute(
            "SELECT m.user_id AS userId, u.username FROM super_managers m "
            "LEFT JOIN application_users u ON u.user_id=m.user_id ORDER BY u.username, m.user_id")
        candidates = self.db.execute(
            "SELECT user_id AS userId, username FROM application_users WHERE ? != '' "
            "AND lower(substr(username,1,length(?)))=lower(?) "
            "AND user_id NOT IN (SELECT user_id FROM super_managers) ORDER BY username,user_id LIMIT 30",
            (prefix, prefix, prefix))
        return {"members": list(map(dict, members)), "candidates": list(map(dict, candidates))}


router = APIRouter(prefix="/api/super-managers")


@router.get("")
async def directory(request: Request, prefix: str = ""):
    access = request.app.state.store.access
    access.require_manager(authenticated_user(request).user_id)
    return access.directory(prefix.strip())


@router.put("/{user_id}", status_code=204)
async def grant_manager(request: Request, user_id: str):
    request.app.state.store.access.update_member(authenticated_user(request).user_id, user_id, grant=True)


@router.delete("/{user_id}", status_code=204)
async def revoke_manager(request: Request, user_id: str):
    request.app.state.store.access.update_member(authenticated_user(request).user_id, user_id, grant=False)

flow_router = APIRouter(prefix="/api/process-flows/{flow_id}/members")


class GrantRole(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["editor", "viewer"]


@flow_router.get("")
async def flow_members(request: Request, flow_id: str, prefix: str = ""):
    store = request.app.state.store
    access = store.access
    access.require(flow_id, authenticated_user(request).user_id, "manage")
    owner = store.get_process_flow(flow_id).get("ownerUserId") or ""
    members = access.db.execute("""
        SELECT g.subject_type AS subjectType, g.subject_id AS subjectId, g.role, u.username
        FROM flow_access_grants g LEFT JOIN application_users u ON u.user_id=g.subject_id
        WHERE g.flow_id=? ORDER BY u.username, g.subject_id""", (flow_id,))
    prefix = prefix.strip()
    candidates = access.db.execute("""
        SELECT 'user' AS subjectType, u.user_id AS subjectId, u.username FROM application_users u
        WHERE ? != '' AND lower(substr(u.username,1,length(?)))=lower(?) AND u.user_id != ?
        AND NOT EXISTS (SELECT 1 FROM flow_access_grants g WHERE g.flow_id=? AND g.subject_type='user' AND g.subject_id=u.user_id)
        AND NOT EXISTS (SELECT 1 FROM super_managers m WHERE m.user_id=u.user_id)
        ORDER BY u.username,u.user_id LIMIT 30""", (prefix, prefix, prefix, owner, flow_id))
    return {"members": list(map(dict, members)), "candidates": list(map(dict, candidates))}


def change_grant(request: Request, flow_id: str, subject_id: str, role: Literal["editor", "viewer"] | None) -> None:
    access = request.app.state.store.access
    with access.db:
        access.db.execute("BEGIN IMMEDIATE")
        access.require(flow_id, authenticated_user(request).user_id, "manage")
        if role is None:
            access.db.execute("DELETE FROM flow_access_grants WHERE flow_id=? AND subject_type='user' AND subject_id=?", (flow_id, subject_id))
            return
        if not access.db.execute("SELECT 1 FROM application_users WHERE user_id=?", (subject_id,)).fetchone():
            raise HTTPException(404, "Unknown account")
        if request.app.state.store.get_process_flow(flow_id).get("ownerUserId") == subject_id or access.is_manager(subject_id):
            raise HTTPException(409, "Account already manages this flow")
        access.db.execute("""INSERT INTO flow_access_grants VALUES (?,'user',?,?)
            ON CONFLICT(flow_id,subject_type,subject_id) DO UPDATE SET role=excluded.role""", (flow_id, subject_id, role))


@flow_router.put("/user/{subject_id}", status_code=204)
async def set_grant(request: Request, flow_id: str, subject_id: str, body: GrantRole):
    change_grant(request, flow_id, subject_id, body.role)


@flow_router.delete("/user/{subject_id}", status_code=204)
async def revoke_grant(request: Request, flow_id: str, subject_id: str):
    change_grant(request, flow_id, subject_id, None)
