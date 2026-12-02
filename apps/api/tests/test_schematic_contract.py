from __future__ import annotations

import copy
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pydantic import ValidationError

from flow_requests import fixture_flow
from authenticated_api import AuthenticatedTestClient, create_authenticated_app
from process_flow_api.models import PreviewSnapshot, SchematicDocument
from process_flow_schematic import CONDUCTOR_FILL, SOLDER_FILL


def document_payload():
    style = {"itemId": "layer", "fill": "#abcdef", "stroke": "none", "strokeWidth": 0}
    return {
        "schemaVersion": 1,
        "unit": "custom-unit",
        "viewBox": [-20, -10, 100, 80],
        "shapes": [
            {**style, "id": "rect", "kind": "rect", "x": -2, "y": 0, "width": 0, "height": 10,
             "clip": {"x": -2, "y": 0, "width": 20, "height": 10,
                      "exclusions": [{"x": 1, "y": 0, "width": 0, "height": 10}]}},
            {**style, "id": "circle", "kind": "circle", "cx": 2, "cy": -3, "r": 0},
            {**style, "id": "path", "kind": "path", "points": [[0, 0], [0, 0], [-2, 3]], "closed": False},
        ],
        "items": [{"id": "layer", "label": "Layer", "material": "Si", "groupLabel": "Component",
                   "sourceIds": ["body-1", "body-2"], "zMin": -3, "zMax": -3, "thickness": 0}],
        "components": [{"id": "component", "label": "Component", "sourceIds": ["container"],
                        "x": -2, "y": -1, "width": 20, "height": 0}],
        "totalThickness": 0,
        "notes": ["Not to scale"],
        "warnings": [],
    }


def snapshot_payload(document):
    return {
        "snapshotId": "snapshot-id", "sourceKind": "flowInput", "label": "Input", "order": 0,
        "geometryHash": "geometry-hash", "geometryEntityJson": {"structure": {"root": {}}},
        "meshUrl": "/mesh", "sectionUrl": "/section", "schematic": document,
        "schematicWarnings": ["Existing notice"],
    }


class SchematicContractTests(unittest.TestCase):
    def test_process_measurements_round_trip_without_physical_source_ids(self):
        payload = document_payload()
        payload["items"][0].update(sourceIds=[], measurementSource="process", sourceStepRefId="uf")
        self.assertEqual(SchematicDocument.model_validate(payload).payload(), payload)
        payload["items"][0]["measurementSource"] = "unknown"
        with self.assertRaises(ValidationError):
            SchematicDocument.model_validate(payload)

    def test_neutral_shapes_round_trip_with_signed_coordinates_and_coincident_points(self):
        payload = document_payload()
        parsed = SchematicDocument.model_validate(payload)
        self.assertEqual(parsed.payload(), payload)
        self.assertEqual(parsed.unit, "custom-unit")

    def test_empty_path_and_zero_dimensions_are_valid(self):
        payload = document_payload()
        payload["shapes"][2]["points"] = []
        payload["shapes"][2].pop("closed")
        payload["viewBox"][2:] = [0, 0]
        path = SchematicDocument.model_validate(payload).shapes[2]
        self.assertEqual(path.points, [])
        self.assertFalse(path.closed)

    def test_density_values_round_trip_percentages_and_unknown_sources(self):
        payload = document_payload()
        payload["items"][0]["densityValues"] = [0, 12.5, 100, None]
        parsed = SchematicDocument.model_validate(payload)
        self.assertEqual(parsed.payload(), payload)
        self.assertEqual(parsed.model_dump(mode="json")["items"][0]["densityValues"], [0, 12.5, 100, None])

    def test_legacy_items_omit_density_in_default_response_serialization(self):
        parsed = SchematicDocument.model_validate(document_payload())
        self.assertNotIn("densityValues", parsed.model_dump(mode="json")["items"][0])

    def test_optional_diagram_labels_round_trip_and_legacy_documents_omit_them(self):
        payload = document_payload()
        legacy = SchematicDocument.model_validate(payload).model_dump(mode="json")
        self.assertNotIn("diagramLabel", legacy["items"][0])
        self.assertNotIn("diagramLabel", legacy["components"][0])
        payload["items"][0]["diagramLabel"] = "Carrier"
        payload["components"][0]["diagramLabel"] = "LSI"
        self.assertEqual(SchematicDocument.model_validate(payload).payload(), payload)

    def test_invalid_density_values_are_rejected_without_coercion(self):
        for value in (-1, 101, math.nan, math.inf, "50", True):
            with self.subTest(value=value):
                payload = document_payload()
                payload["items"][0]["densityValues"] = [value]
                with self.assertRaises(ValidationError):
                    SchematicDocument.model_validate(payload)
        payload = document_payload()
        payload["items"][0]["densityValues"] = (25, 75)
        with self.assertRaises(ValidationError):
            SchematicDocument.model_validate(payload)

    def test_invalid_shape_contracts_are_rejected(self):
        cases = [
            ("unknown primitive", lambda d: d["shapes"][0].update(kind="oval")),
            ("missing rect coordinate", lambda d: d["shapes"][0].pop("x")),
            ("cross-kind field", lambda d: d["shapes"][0].update(r=3)),
            ("non-finite x", lambda d: d["shapes"][0].update(x=math.nan)),
            ("coerced coordinate", lambda d: d["shapes"][0].update(x="2")),
            ("boolean coordinate", lambda d: d["shapes"][0].update(x=True)),
            ("negative width", lambda d: d["shapes"][0].update(width=-1)),
            ("negative stroke", lambda d: d["shapes"][0].update(strokeWidth=-1)),
            ("infinite center", lambda d: d["shapes"][1].update(cx=math.inf)),
            ("negative radius", lambda d: d["shapes"][1].update(r=-1)),
            ("invalid path point", lambda d: d["shapes"][2].update(points=[[0, 1, 2]])),
            ("non-finite path point", lambda d: d["shapes"][2].update(points=[[0, math.inf]])),
            ("negative clip size", lambda d: d["shapes"][0]["clip"]["exclusions"][0].update(height=-1)),
        ]
        for label, change in cases:
            with self.subTest(label=label):
                payload = document_payload()
                change(payload)
                with self.assertRaises(ValidationError):
                    SchematicDocument.model_validate(payload)

    def test_measurement_and_document_contracts_are_rejected_when_invalid(self):
        cases = [
            ("unknown version", lambda d: d.update(schemaVersion=2)),
            ("wrong viewBox size", lambda d: d.update(viewBox=[0, 0, 10])),
            ("negative viewBox size", lambda d: d.update(viewBox=[0, 0, -1, 10])),
            ("infinite thickness", lambda d: d.update(totalThickness=math.inf)),
            ("negative thickness", lambda d: d["items"][0].update(thickness=-1)),
            ("non-finite Z", lambda d: d["items"][0].update(zMin=math.nan)),
            ("reversed Z", lambda d: d["items"][0].update(zMin=1, zMax=0)),
            ("empty source ID", lambda d: d["items"][0].update(sourceIds=[""])),
            ("negative component size", lambda d: d["components"][0].update(height=-1)),
            ("process-specific field", lambda d: d.update(process="rdl")),
        ]
        for label, change in cases:
            with self.subTest(label=label):
                payload = document_payload()
                change(payload)
                with self.assertRaises(ValidationError):
                    SchematicDocument.model_validate(payload)

    def test_invalid_document_is_quarantined_without_mutating_source_or_geometry(self):
        document = document_payload()
        document["shapes"][0]["width"] = -1
        source = snapshot_payload(document)
        before = copy.deepcopy(source)
        snapshot = PreviewSnapshot.model_validate(source)
        self.assertIsNone(snapshot.schematic)
        self.assertEqual(snapshot.geometryEntityJson, before["geometryEntityJson"])
        self.assertEqual(snapshot.geometryHash, before["geometryHash"])
        self.assertEqual(snapshot.schematicWarnings[0], "Existing notice")
        self.assertIn("exports are still available", snapshot.schematicWarnings[-1])
        self.assertEqual(source, before)

    def test_missing_and_null_schematic_remain_compatible(self):
        source = snapshot_payload(None)
        self.assertIsNone(PreviewSnapshot.model_validate(source).schematic)
        source.pop("schematic")
        self.assertIsNone(PreviewSnapshot.model_validate(source).schematic)

    def test_invalid_builder_document_does_not_turn_session_into_http_500(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_authenticated_app(db_path=Path(directory) / "test.sqlite3")
            try:
                with AuthenticatedTestClient(app) as client:
                    bootstrap = client.post("/api/reset").json()
                    flow = fixture_flow(bootstrap)
                    with mock.patch("process_flow_api.preview_sessions.build_schematic", return_value={"schemaVersion": 1}):
                        response = client.post("/api/preview-sessions", json={
                            "flowId": flow["id"],
                            "target": {"type": "flowInput", "flowInputId": "incoming_panel"},
                        })
                    self.assertEqual(response.status_code, 200, response.text)
                    snapshot = response.json()["snapshots"][0]
                    self.assertIsNone(snapshot["schematic"])
                    self.assertTrue(snapshot["schematicWarnings"])
                    self.assertTrue(snapshot["geometryEntityJson"]["structure"])
            finally:
                app.state.store.close()

    def test_dual_bump_flow_previews_formation_pnp_and_joint_with_existing_wire_shapes(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_authenticated_app(db_path=Path(directory) / "test.sqlite3")
            try:
                with AuthenticatedTestClient(app) as client:
                    documents = {}
                    for step in ("main_bump", "pnp", "joint"):
                        response = client.post("/api/preview-sessions", json={
                            "flowId": "flow_inst_dual_bump_demo",
                            "target": {"type": "stepOutput", "stepRefId": step, "outputPortId": "result_geometry"},
                        })
                        self.assertEqual(response.status_code, 200, response.text)
                        payload = response.json()
                        snapshot = next(s for s in payload["snapshots"] if s["snapshotId"] == payload["initialSnapshotId"])
                        document = snapshot["schematic"]
                        self.assertIsNotNone(document, snapshot["schematicWarnings"])
                        self.assertEqual(document["schemaVersion"], 1)
                        self.assertEqual(document["warnings"], [])
                        self.assertEqual(SchematicDocument.model_validate(document).payload(), document)
                        documents[step] = document
                        root = snapshot["geometryEntityJson"]["structure"]["root"]
                        def assert_source_densities(container):
                            for body in container.get("bodies", []):
                                for item in document["items"]:
                                    if body["id"] in item["sourceIds"]:
                                        self.assertNotIn("densityValues", item)
                            for collection in ("bumps", "vias", "circuits"):
                                for feature in container.get(collection, []):
                                    for item in document["items"]:
                                        if feature["id"] in item["sourceIds"]:
                                            self.assertIn(feature["density"], item["densityValues"])
                            for child in container.get("children", []):
                                assert_source_densities(child)
                        assert_source_densities(root)
                        if step == "pnp":
                            lower = root["bumps"][0]
                            row = next(item for item in document["items"] if lower["id"] in item["sourceIds"])
                            self.assertEqual(row["thickness"], lower["geometry"]["thk"])
                            self.assertEqual(row["densityValues"], [lower["density"]])
                            self.assertTrue(all(child["bumps"][0]["stage"] == "reflowed" for child in root["children"]))
                        if step == "joint":
                            self.assertFalse(any(root["bumps"][0]["id"] in item["sourceIds"] for item in document["items"]))
                    self.assertEqual({shape["kind"] for shape in documents["main_bump"]["shapes"]}, {"rect"})
                    self.assertIn("path", {shape["kind"] for shape in documents["pnp"]["shapes"]})
                    self.assertNotIn("circle", {shape["kind"] for shape in documents["pnp"]["shapes"]})
                    self.assertNotIn("circle", {shape["kind"] for shape in documents["joint"]["shapes"]})
                    for step in ("pnp", "joint"):
                        symbols = [shape for shape in documents[step]["shapes"] if shape["kind"] == "path"]
                        self.assertEqual({shape["fill"] for shape in symbols}, {SOLDER_FILL, CONDUCTOR_FILL})
                    solder = [shape for shape in documents["joint"]["shapes"] if shape["fill"] == SOLDER_FILL]
                    self.assertTrue(solder)
                    for body in solder:
                        self.assertAlmostEqual(max(p[1] for p in body["points"]) - min(p[1] for p in body["points"]),
                                               body["clip"]["height"] * 4 / 6)
            finally:
                app.state.store.close()


if __name__ == "__main__":
    unittest.main()
