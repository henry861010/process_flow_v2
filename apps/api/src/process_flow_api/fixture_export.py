from __future__ import annotations

import io
import re
import json
import zlib
import zipfile
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import ValidationError
from process_flow_kernel import validate_geometry_semantic_keys

from .models import (
    GeometryEntity,
    ProcessFlow,
    ProcessStepTemplate,
)
from .ownership import SHARED_OWNER
from .seed import FIXTURE_FILES, validate_fixtures

MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024


def _export_flow(flow: dict[str, Any]) -> dict[str, Any]:
    item = {**flow, "schemaVersion": 4}
    for field in ("canDelete", "canEdit", "canManageMembers"):
        item.pop(field, None)
    if "accessGrants" in flow:
        item["schemaVersion"] = 5
    if "ownerKind" not in flow and "ownerUserId" not in flow:
        item.update(SHARED_OWNER)
    return item


def build_fixture_archive(payload: Mapping[str, Sequence[dict[str, Any]]]) -> bytes:
    """Build a fixture-compatible ZIP snapshot from the current database payload."""

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for payload_key, filename in FIXTURE_FILES.items():
            items = payload[payload_key]
            if payload_key == "processFlows":
                items = [_export_flow(flow) for flow in items]
            fixture_json = json.dumps(
                items,
                ensure_ascii=False,
                indent=2,
            )
            archive.writestr(filename, f"{fixture_json}\n")
    return buffer.getvalue()


def load_fixture_archive(content: bytes) -> dict[str, list[dict[str, Any]]]:
    """Validate a fixture ZIP before it is used to replace database contents."""

    if len(content) > MAX_ARCHIVE_BYTES:
        raise ValueError("Fixture ZIP exceeds the 25 MB upload limit")

    models = {
        "processStepTemplates": ProcessStepTemplate,
        "processFlows": ProcessFlow,
        "geometries": GeometryEntity,
    }
    result: dict[str, list[dict[str, Any]]] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) != len(FIXTURE_FILES) or {
                entry.filename for entry in entries
            } != set(FIXTURE_FILES.values()):
                raise ValueError("Fixture ZIP must contain exactly the three exported JSON files")
            if sum(entry.file_size for entry in entries) > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("Fixture ZIP exceeds the 100 MB expanded size limit")
            for key, filename in FIXTURE_FILES.items():
                try:
                    items = json.loads(archive.read(filename).decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    raise ValueError(f"{filename} must contain valid UTF-8 JSON") from error
                if not isinstance(items, list):
                    raise ValueError(f"{filename} must contain a JSON array")
                ids: set[str] = set()
                identities: set[tuple[str, str]] = set()
                for index, item in enumerate(items):
                    if key == "processFlows" and isinstance(item, dict):
                        if item.get("schemaVersion") == 5:
                            grants = item.pop("accessGrants", None)
                            if not isinstance(grants, list):
                                raise ValueError("Expected flow access grants")
                            seen = set()
                            for grant in grants:
                                if not isinstance(grant, dict) or set(grant) != {"subjectType","subjectId","role"}:
                                    raise ValueError("Invalid flow access grant")
                                if grant["subjectType"] != "user":
                                    raise ValueError("Unsupported grant subject type in this archive version")
                                subject = grant["subjectId"]
                                if (not isinstance(subject, str) or not re.fullmatch(r"usr_[0-9a-f]{64}", subject)
                                        or grant["role"] not in ("viewer","editor") or subject in seen
                                        or subject == item.get("ownerUserId")):
                                    raise ValueError("Invalid or duplicate flow access grant")
                                seen.add(subject)
                                result.setdefault("flowAccessGrants", []).append({**grant, "flowId": item.get("id")})
                            item["schemaVersion"] = 4
                        if item.get("schemaVersion") == 4:
                            if item.get("ownerKind") not in ("user", "super_managers"):
                                raise ValueError(f"{filename}[{index}]: missing or invalid ownerKind")
                            item = {**item, "schemaVersion": 3}
                        elif "ownerKind" in item or "ownerUserId" in item:
                            raise ValueError(f"{filename}[{index}]: invalid ownership format for legacy flow")
                    try:
                        validated = models[key].model_validate(item)
                    except ValidationError as error:
                        raise ValueError(f"{filename}[{index}]: {error}") from error
                    item_id = item.get("id")
                    if not item_id:
                        raise ValueError(f"{filename}[{index}] must have an id")
                    if item_id in ids:
                        raise ValueError(f"{filename} contains duplicate id: {item_id}")
                    ids.add(item_id)
                    if key == "processFlows":
                        item = validated.payload()
                        items[index] = item
                        identity = (item["name"], item["version"])
                        if identity in identities:
                            raise ValueError(f"{filename} contains duplicate name and version: {identity!r}")
                        identities.add(identity)
                    if key == "processStepTemplates":
                        item["status"] = validated.status
                    if key == "geometries":
                        validate_geometry_semantic_keys(item["structure"])
                result[key] = items
    except (zipfile.BadZipFile, EOFError, RuntimeError, zlib.error) as error:
        raise ValueError("Invalid fixture ZIP") from error
    validate_fixtures(result)
    return result
