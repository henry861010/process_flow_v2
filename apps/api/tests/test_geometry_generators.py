from __future__ import annotations

import copy
import unittest


from flow_requests import flow_create_payload, fixture_flow
from authenticated_api import AuthenticatedTestClient, create_authenticated_app
from process_flow_geometry_generators import GeometryGeneratorRegistry, register_builtin_generators
from process_flow_geometry_generators.hbm import HbmGenerator
from process_flow_kernel import GeometryArtifact
from process_flow_steps.pnp.adapters import adapt_geometry
from test_schematic_planning import context, entity, placement


class GeometryGeneratorApiTests(unittest.TestCase):
    def setUp(self):
        self.app = create_authenticated_app(db_path=":memory:")
        self.client = AuthenticatedTestClient(self.app)

    def tearDown(self):
        self.client.close()
        self.app.state.store.close()

    def test_generator_ui_placements_are_explicit_in_all_definition_endpoints(self):
        expected = {
            "hbm": ["home"],
            "dram": ["home"],
            "soc": ["templateGeometryLibrary", "flowInputPicker"],
            "vrm": ["templateGeometryLibrary", "flowInputPicker"],
            "lsi": ["management", "templateGeometryLibrary", "flowInputPicker"],
            "wafer-dmy": ["templateGeometryLibrary", "flowInputPicker"],
            "wafer-carrier": ["templateGeometryLibrary", "flowInputPicker"],
            "panel-carrier": ["templateGeometryLibrary", "flowInputPicker"],
            "frame": ["templateGeometryLibrary", "flowInputPicker"],
            "substrate": ["templateGeometryLibrary", "flowInputPicker"],
        }
        listed = self.client.get("/api/geometry-generators")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(
            {item["id"]: item["uiPlacements"] for item in listed.json()}, expected
        )
        self.assertTrue(all(item["schemaVersion"] == 2 for item in listed.json()))

        bootstrap = self.client.get("/api/bootstrap")
        self.assertEqual(bootstrap.status_code, 200, bootstrap.text)
        self.assertEqual(
            {
                item["id"]: (item["schemaVersion"], item["uiPlacements"])
                for item in bootstrap.json()["geometryGenerators"]
            },
            {item["id"]: (item["schemaVersion"], item["uiPlacements"]) for item in listed.json()},
        )
        for definition in listed.json():
            exact = self.client.get(
                f"/api/geometry-generators/{definition['id']}/versions/{definition['version']}"
            )
            self.assertEqual(exact.status_code, 200, exact.text)
            self.assertEqual(exact.json(), definition)

    def test_injected_registry_controls_catalog_and_compilation(self):
        registry = GeometryGeneratorRegistry()
        registry.register(HbmGenerator())
        app = create_authenticated_app(db_path=":memory:", generator_registry=registry)
        try:
            with AuthenticatedTestClient(app) as client:
                self.assertIs(app.state.geometry_generators, registry)
                listed = client.get("/api/geometry-generators")
                self.assertEqual([item["id"] for item in listed.json()], ["hbm"])
                bootstrap = client.get("/api/bootstrap").json()
                self.assertEqual(
                    [item["id"] for item in bootstrap["geometryGenerators"]], ["hbm"]
                )

                source = fixture_flow(bootstrap)
                request = copy.deepcopy(source)
                request["id"] = "flow_inst_registered_generator"
                request["name"] = "Registered generator instance"
                request["configuration"]["inputBindings"]["incoming_hbm"] = {
                    "kind": "generator",
                    "generatorId": "hbm",
                    "generatorVersion": 2,
                    "parameters": {},
                }
                enabled = client.post("/api/process-flows", json=flow_create_payload(request))
                self.assertEqual(enabled.status_code, 201, enabled.text)
                request["id"] = enabled.json()["id"]

                request["id"] = "flow_inst_unregistered_generator"
                request["configuration"]["inputBindings"]["incoming_hbm"] = {
                    "kind": "generator",
                    "generatorId": "soc",
                    "generatorVersion": 1,
                    "parameters": {},
                }
                disabled = client.post("/api/process-flows", json=flow_create_payload(request))
                self.assertEqual(disabled.status_code, 400, disabled.text)
                self.assertIn("Unknown geometry generator soc v1", disabled.json()["message"])
                self.assertEqual(
                    client.post(
                        "/api/geometry-generators/soc/preview",
                        json={"generatorVersion": 1, "parameters": {}},
                    ).status_code,
                    404,
                )
        finally:
            app.state.store.close()

    def test_registry_rejects_missing_unknown_or_duplicate_ui_placements(self):
        class InvalidPlacementGenerator(HbmGenerator):
            def __init__(self, placements):
                self.placements = placements

            def definition(self):
                definition = super().definition()
                if self.placements is None:
                    del definition["uiPlacements"]
                else:
                    definition["uiPlacements"] = self.placements
                return definition

        for placements in (None, ["unknown"], ["home", "home"]):
            with self.subTest(placements=placements), self.assertRaises(ValueError):
                GeometryGeneratorRegistry((InvalidPlacementGenerator(placements),))

    def test_generator_catalog_is_backend_driven(self):
        response = self.client.get("/api/geometry-generators")

        self.assertEqual(response.status_code, 200, response.text)
        definitions = response.json()
        self.assertEqual([item["id"] for item in definitions], [
            "hbm", "dram", "wafer-carrier", "panel-carrier", "lsi", "soc", "wafer-dmy", "vrm", "frame", "substrate",
        ])
        by_id = {item["id"]: item for item in definitions}
        hbm = by_id["hbm"]
        self.assertEqual(hbm["version"], 2)
        self.assertEqual(hbm["adaptationContract"]["adapterId"], "hbm-package")
        hbm_parameter_ids = [item["id"] for item in hbm["parameterDefinitions"]]
        self.assertIn("coreDieCount", hbm_parameter_ids)
        self.assertNotIn("hbmThickness", hbm_parameter_ids)
        self.assertIn("topCoreDieThickness", hbm_parameter_ids)
        self.assertNotIn("topMoldingThickness", hbm_parameter_ids)
        self.assertNotIn("hbmThickness", hbm["defaultParameters"])
        self.assertEqual(hbm["defaultParameters"]["topCoreDieThickness"], 50)
        self.assertEqual(
            hbm["parameterGroups"],
            [
                {
                    "id": "package-core-size",
                    "label": "Package & core die size",
                    "parameterIds": [
                        "packageX",
                        "packageY",
                        "coreDieX",
                        "coreDieY",
                    ],
                },
                {
                    "id": "core-die-count",
                    "label": "Core die count",
                    "parameterIds": ["coreDieCount"],
                },
                {
                    "id": "thickness-gap",
                    "label": "Thickness & gap",
                    "parameterIds": [
                        "baseDieThickness",
                        "coreBaseGap",
                        "coreDieThickness",
                        "coreCoreGap",
                        "topCoreDieThickness",
                    ],
                },
                {"id": "layer-pass2", "label": "Pass2", "parameterIds": ["pass2Thickness", "pass2Material"]},
                {"id": "layer-usg", "label": "usg", "parameterIds": ["usgThickness", "usgMaterial"]},
                {"id": "layer-elk", "label": "elk", "parameterIds": ["elkThickness", "elkMaterial"]},
                {
                    "id": "material",
                    "label": "Material",
                    "parameterIds": ["moldingMaterial", "dieMaterial"],
                },
            ],
        )
        dram = by_id["dram"]
        dram_parameter_ids = [item["id"] for item in dram["parameterDefinitions"]]
        self.assertEqual(dram["version"], 2)
        self.assertIn("dramThickness", dram_parameter_ids)
        self.assertIn("topCoreDieThickness", dram_parameter_ids)
        self.assertNotIn("topMoldingThickness", dram_parameter_ids)
        self.assertEqual(dram["defaultParameters"]["dramThickness"], 650)
        self.assertEqual(dram["defaultParameters"]["topCoreDieThickness"], 50)
        self.assertEqual(
            dram["parameterGroups"],
            [
                {
                    "id": "package-core-size",
                    "label": "Package & core die size",
                    "parameterIds": [
                        "packageX",
                        "packageY",
                        "coreDieX",
                        "coreDieY",
                    ],
                },
                {
                    "id": "core-die-count",
                    "label": "Core die count",
                    "parameterIds": ["coreDieCount"],
                },
                {
                    "id": "thickness-gap",
                    "label": "Thickness & gap",
                    "parameterIds": [
                        "dramThickness",
                        "dieGapThickness",
                        "coreDieThickness",
                        "topCoreDieThickness",
                    ],
                },
                {
                    "id": "substrate",
                    "label": "Substrate",
                    "parameterIds": [
                        "topSolderMaskThickness",
                        "bottomSolderMaskThickness",
                        "sbtCoreLayerThickness",
                        "topBuildupLayers",
                        "bottomBuildupLayers",
                    ],
                },
                {
                    "id": "material",
                    "label": "Material",
                    "parameterIds": [
                        "moldingMaterial",
                        "dieMaterial",
                        "solderMaskMaterial",
                        "sbtCoreMaterial",
                        "buildupDielectricMaterial",
                        "buildupConductiveMaterial",
                    ],
                },
            ],
        )
        for definition in definitions:
            self.assertNotIn(
                "vendor",
                [item["id"] for item in definition["parameterDefinitions"]],
            )
        self.assertEqual(hbm["previewViews"], ["top", "cross-section-x"])
        soc = by_id["soc"]
        self.assertEqual(soc["version"], 1)
        self.assertEqual(soc["entityType"], "die")
        self.assertEqual(soc["category"], "die.soc")
        self.assertEqual(
            soc["adaptationContract"],
            {"adapterId": "box-rescale", "adapterVersion": 1, "parameters": {}},
        )
        self.assertEqual(soc["defaultParameters"], {
            "pass2Thickness": 5.625, "pass2Material": "pass2",
            "usgThickness": 2.89, "usgMaterial": "usg",
            "elkThickness": 1.315, "elkMaterial": "elk",
            "siThickness": 200, "siMaterial": "si",
        })
        self.assertEqual(
            [item["id"] for item in soc["parameterDefinitions"]],
            [
                f"{layer}{suffix}"
                for layer in ("pass2", "usg", "elk", "si")
                for suffix in ("Thickness", "Material")
            ],
        )
        self.assertEqual(
            [group["label"] for group in soc["parameterGroups"]],
            ["Pass2", "usg", "elk", "si"],
        )
        for parameter in soc["parameterDefinitions"]:
            if parameter["id"].endswith("Thickness"):
                self.assertEqual(parameter["validation"]["min"], 0)
                self.assertFalse(parameter["validation"]["exclusiveMin"])
        self.assertEqual(soc["previewViews"], ["top", "cross-section-x"])

        vrm = by_id["vrm"]
        self.assertEqual(vrm["version"], 1)
        self.assertEqual(vrm["entityType"], "die")
        self.assertEqual(vrm["category"], "die.vrm")
        self.assertEqual(vrm["adaptationContract"], soc["adaptationContract"])
        self.assertEqual(vrm["defaultParameters"], {"thickness": 150, "material": "Si-VRM"})
        self.assertEqual(
            [parameter["id"] for parameter in vrm["parameterDefinitions"]],
            ["thickness", "material"],
        )
        self.assertEqual(vrm["parameterGroups"], [])
        self.assertEqual(vrm["previewViews"], soc["previewViews"])

        lsi = by_id["lsi"]
        self.assertEqual(lsi["version"], 1)
        self.assertEqual(lsi["category"], "die.lsi")
        self.assertEqual(lsi["adaptationContract"]["adapterId"], "box-rescale")
        self.assertEqual(lsi["previewViews"], ["top", "cross-section-x"])
        self.assertEqual(
            [(group["id"], group["label"]) for group in lsi["parameterGroups"]],
            [
                ("generation", "Generation"), ("bump-microBump", "Micro bump (reflowed)"), ("layer-daf", "DAF"),
                ("layer-bsPm0", "BsPm0"), ("via-bsVia0", "BsVia0"),
                ("layer-si", "Si"), ("layer-usg", "USG"),
                ("layer-prePm0", "PrePm0"), ("layer-fsPm0", "FsPm0"),
                ("via-fsVia0", "FsVia0"), ("layer-fow", "Fow"),
                ("layer-siCarrier", "Si carrier"),
            ],
        )
        fields = {item["id"]: item for item in lsi["parameterDefinitions"]}
        self.assertEqual(set(fields), set(lsi["defaultParameters"]))
        self.assertNotIn("bsmcMaterial", fields)
        self.assertNotIn("lsiTopMoldingMaterial", fields)
        bs_first_option = fields["generation"]["optionSource"]["options"][-1]
        self.assertEqual((bs_first_option["value"], bs_first_option["name"]),
                         ("gen2-bs-first", "gen2 (bs-first)"))
        for field_id, field in fields.items():
            expected_condition = (
                {"parameterId": "generation", "equals": "gen2-bs-first"}
                if field_id.startswith("microBump") else
                {"parameterId": "generation", "in": ["gen2", "gen2-bs-first"]}
                if field_id.startswith(("prePm0", "fow", "siCarrier")) else
                {"parameterId": "generation", "equals": "gen2"}
                if field_id.startswith(("daf", "bsPm0", "bsVia0")) else None
            )
            self.assertEqual(field.get("visibleWhen"), expected_condition)
        for via in ("fsVia0", "bsVia0", "microBump"):
            self.assertEqual(fields[f"{via}Thickness"]["name"], "Height")
            self.assertEqual(fields[f"{via}Density"]["unit"], "%")
            self.assertEqual(fields[f"{via}Density"]["validation"]["max"], 100)

    def test_lsi_bs_first_preview_materialize_save_and_regenerate(self):
        response = self.client.post("/api/geometry-generators/lsi/preview", json={
            "generatorVersion": 1,
            "parameters": {"generation": "gen2-bs-first", "microBumpMaterial": "  Custom solder  ",
                           "microBumpThickness": 12, "microBumpDensity": 80, "microBumpKoz": 3},
        })
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"], preview["errors"])
        self.assertEqual(preview["computedParameters"]["totalThickness"], 478.5)
        root = preview["geometryEntityJson"]["structure"]["root"]
        self.assertEqual(len(root["bodies"]), 6)
        self.assertEqual(len(root["vias"]), 1)
        self.assertEqual(len(root["bumps"]), 1)
        bump = root["bumps"][0]
        self.assertEqual((bump["material"], bump["density"], bump["koz"], bump["stage"], bump["direction"]),
                         ("Custom solder", 80, 3, "reflowed", "-z"))
        materialized = self.client.post("/api/geometry-materializations", json={"previewToken": preview["previewToken"]})
        self.assertEqual(materialized.status_code, 200, materialized.text)
        self.assertEqual(materialized.json()["geometryEntityJson"], preview["geometryEntityJson"])
        saved = self.client.post("/api/geometries", json={
            **materialized.json()["geometryEntityJson"], "name": "Gen 2 BS-first LSI", "owner": "test",
        })
        self.assertEqual(saved.status_code, 201, saved.text)
        entity = saved.json()
        self.assertEqual(entity["generation"]["parameters"], preview["normalizedParameters"])
        self.assertEqual(entity["structure"]["root"], root)
        fetched = self.client.get(f"/api/geometries/{entity['id']}")
        self.assertEqual(fetched.status_code, 200, fetched.text)
        self.assertEqual(fetched.json(), entity)
        regenerated = self.app.state.geometry_generators.generate("lsi", 1, entity["generation"]["parameters"])
        for field in ("structure", "generation", "dim", "adaptationContract"):
            self.assertEqual(regenerated[field], preview["geometryEntityJson"][field])

    def test_substrate_flow_binding_survives_save_and_supports_cow_placement(self):
        reset = self.client.post("/api/reset")
        self.assertEqual(reset.status_code, 200, reset.text)
        parameters = {
            "packageX": 200, "packageY": 170, "cowX": 100, "cowY": 100,
            "cowOffsetX": 15, "cowOffsetY": -10,
            "topCount": 0, "bottomCount": 0, "coreMaterial": "Core Test",
            "pthCowDensity": 24, "pthNonCowDensity": 12,
            "layers": [
                {"id": "top-sr", "thickness": 10},
                {"id": "top-l-1", "thickness": 20, "density": 0},
                {"id": "core-1", "thickness": 30},
                {"id": "bottom-l-1", "thickness": 15, "density": 50},
                {"id": "bottom-sr", "thickness": 8},
            ],
        }
        url = "/api/geometry-generators/substrate/preview"
        response = self.client.post(url, json={"generatorVersion": 1, "parameters": parameters})
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"], preview["errors"])
        self.assertEqual(preview["computedParameters"]["totalThickness"], 83)

        cow = self.client.post("/api/geometries", json={
            "name": "CoW Test", "entityType": "die", "category": "die.cow", "dim": "100 x 100 x 10 um",
            "owner": "test", "structure": entity("cow", "cow")["structure"],
        })
        self.assertEqual(cow.status_code, 201, cow.text)
        target = placement(-35)
        target["targetRegion"].update(bottomLeftY=-60, topRightX=65, topRightY=40)
        ctx = context(placements=[target])
        ctx.definition["flowInputs"][0]["geometryConstraints"] = {"categories": ["substrate"]}
        binding = {"kind": "generator", "generatorId": "substrate", "generatorVersion": 1,
                   "parameters": preview["normalizedParameters"]}
        ctx.configuration["inputBindings"] = {
            "base": binding, "die": {"kind": "catalog", "geometryId": cow.json()["id"]},
        }
        saved = self.client.post("/api/process-flows", json={
            "name": "Substrate and CoW", "version": "1", "definition": ctx.definition,
            "configuration": ctx.configuration,
        })
        self.assertEqual(saved.status_code, 201, saved.text)
        flow_url = f"/api/process-flows/{saved.json()['id']}"
        reopened = self.client.get(flow_url)
        self.assertEqual(reopened.status_code, 200, reopened.text)
        reopened_binding = reopened.json()["configuration"]["inputBindings"]["base"]
        self.assertEqual(reopened_binding, binding)
        reopened_preview = self.client.post(url, json={
            "generatorVersion": reopened_binding["generatorVersion"], "parameters": reopened_binding["parameters"],
        })
        self.assertEqual(reopened_preview.status_code, 200, reopened_preview.text)
        self.assertEqual(reopened_preview.json()["geometryHash"], preview["geometryHash"])

        executed = self.client.post(f"{flow_url}/execute")
        self.assertEqual(executed.status_code, 200, executed.text)
        root = executed.json()["geometryStructure"]["root"]
        self.assertEqual(len(root["bodies"]), 5)
        self.assertEqual(len(root["vias"]), 5)
        top = root["bodies"][0]["geometry"]
        child = root["children"][0]
        self.assertEqual(child["key"], "cow")
        self.assertEqual(child["bodies"][0]["geometry"]["bottom_left"], [-35, -60, 0])
        self.assertEqual(child["bodies"][0]["geometry"]["top_right"], [65, 40, 0])
        self.assertEqual(top["bottom_left"][2] + top["thk"], 0)

    def test_all_lsi_generations_preserve_keys_through_catalog_save_and_read(self):
        expected = {
            "gen1": ({"lsi.si", "lsi.usg", "lsi.fspm0"}, {"lsi.fsvia0"}),
            "gen2": ({"lsi.daf", "lsi.bspm0", "lsi.si", "lsi.usg", "lsi.prepm0",
                      "lsi.fspm0", "lsi.fow", "lsi.si_carrier"}, {"lsi.fsvia0", "lsi.bsvia0"}),
            "gen2-bs-first": ({"lsi.si", "lsi.usg", "lsi.prepm0", "lsi.fspm0", "lsi.fow",
                               "lsi.si_carrier"}, {"lsi.fsvia0"}),
        }
        for generation, (body_keys, via_keys) in expected.items():
            with self.subTest(generation=generation):
                response = self.client.post("/api/geometry-generators/lsi/preview", json={
                    "generatorVersion": 1, "parameters": {"generation": generation},
                })
                self.assertEqual(response.status_code, 200, response.text)
                preview = response.json()
                self.assertTrue(preview["valid"], preview["errors"])
                materialized = self.client.post("/api/geometry-materializations", json={"previewToken": preview["previewToken"]})
                self.assertEqual(materialized.status_code, 200, materialized.text)
                entity = materialized.json()["geometryEntityJson"]
                saved = self.client.post("/api/geometries", json={**entity, "name": generation, "owner": "test"})
                self.assertEqual(saved.status_code, 201, saved.text)
                fetched = self.client.get(f"/api/geometries/{saved.json()['id']}")
                self.assertEqual(fetched.status_code, 200, fetched.text)
                self.assertEqual(fetched.json()["structure"], entity["structure"])
                root = fetched.json()["structure"]["root"]
                self.assertEqual({body["key"] for body in root["bodies"]}, body_keys)
                self.assertEqual({via["key"] for via in root["vias"]}, via_keys)

    def test_lsi_defaults_preview_both_generations(self):
        initial = self.app.state.geometry_generators.preview("lsi", {}, generator_version=1)
        self.assertTrue(initial["valid"])
        self.assertEqual(initial["computedParameters"]["totalThickness"], 241.5)
        gen2_default = self.app.state.geometry_generators.preview(
            "lsi", {"generation": "gen2"}, generator_version=1
        )
        self.assertTrue(gen2_default["valid"])
        self.assertEqual(gen2_default["computedParameters"]["totalThickness"], 491.5)

    def test_lsi_gen1_stacks_named_layers_and_ignores_gen2_values(self):
        response = self.client.post(
            "/api/geometry-generators/lsi/preview",
            json={
                "generatorVersion": 1,
                "parameters": {
                    "generation": "gen1",
                    "siMaterial": "  Si  ",
                    "siThickness": 100,
                    "usgMaterial": "  USG  ",
                    "fsPm0Material": "  Mold  ",
                    "bsPm0Material": "",
                    "bsPm0Thickness": -10,
                    "prePm0Material": "",
                    "prePm0Thickness": -10,
                },
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"])
        self.assertEqual(
            preview["normalizedParameters"],
            {
                "generation": "gen1",
                "siMaterial": "Si",
                "siThickness": 100,
                "usgMaterial": "USG",
                "usgThickness": 15.5,
                "fsPm0Material": "Mold",
                "fsPm0Thickness": 26,
                "fsVia0Material": "Cu",
                "fsVia0Thickness": 26,
                "fsVia0Density": 50,
            },
        )
        self.assertEqual(
            preview["computedParameters"],
            {"packageX": 8000, "packageY": 10000, "totalThickness": 141.5},
        )
        entity = preview["geometryEntityJson"]
        self.assertEqual(entity["dim"], "8000 x 10000 x 141.5 um")
        self.assertEqual(entity["generation"]["parameters"], preview["normalizedParameters"])
        self.assertEqual(entity["structure"]["root"]["key"], "lsi")
        bodies = entity["structure"]["root"]["bodies"]
        self.assertEqual(
            [body["id"] for body in bodies],
            ["body:lsi-si", "body:lsi-usg", "body:lsi-fs-pm0"],
        )
        self.assertEqual([body["material"] for body in bodies], ["Si", "USG", "Mold"])
        self.assertEqual([body["geometry"]["thk"] for body in bodies], [100, 15.5, 26])
        self.assertEqual(
            [body["geometry"]["bottom_left"][2] for body in bodies],
            [-70.75, 29.25, 44.75],
        )

    def test_lsi_gen2_stacks_named_layers_and_materializes(self):
        parameters = {
            "generation": "gen2",
            "siMaterial": "  Si  ",
            "siThickness": 10,
            "usgMaterial": "USG",
        }
        response = self.client.post(
            "/api/geometry-generators/lsi/preview",
            json={"generatorVersion": 1, "parameters": parameters},
        )
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"])
        self.assertEqual(preview["normalizedParameters"]["siMaterial"], "Si")
        self.assertEqual(preview["computedParameters"]["totalThickness"], 301.5)
        self.assertEqual(preview["geometryEntityJson"]["dim"], "8000 x 10000 x 301.5 um")
        self.assertEqual(
            _dimension_values(preview["engineeringPreview"]["views"][1]),
            {"Total thickness": 301.5},
        )
        bodies = preview["geometryEntityJson"]["structure"]["root"]["bodies"]
        self.assertEqual(len(bodies), 8)
        self.assertEqual(
            [body["id"] for body in bodies],
            [
                "body:lsi-daf",
                "body:lsi-bs-pm0",
                "body:lsi-si",
                "body:lsi-usg",
                "body:lsi-pre-pm0",
                "body:lsi-fs-pm0",
                "body:lsi-fow",
                "body:lsi-si-carrier",
            ],
        )
        self.assertEqual(
            [body["material"] for body in bodies],
            ["DAF", "Mat_MCA7UUU0P1", "Si", "USG", "Mat_PIBL301UUU0P1", "lsi_top_molding", "Fow", "Si"],
        )
        self.assertEqual(
            [body["geometry"]["bottom_left"][2] for body in bodies],
            [-150.75, -140.75, -125.75, -115.75, -100.25, -85.25, -59.25, -49.25],
        )
        self.assertEqual(
            [body["geometry"]["thk"] for body in bodies],
            [10, 15, 10, 15.5, 15, 26, 10, 200],
        )
        self.assertEqual(
            [body["geometry"]["bottom_left"][:2] for body in bodies],
            [[-4000, -5000]] * 8,
        )

        materialized = self.client.post(
            "/api/geometry-materializations",
            json={"previewToken": preview["previewToken"]},
        )
        self.assertEqual(materialized.status_code, 200, materialized.text)
        self.assertEqual(materialized.json()["geometryEntityJson"], preview["geometryEntityJson"])
        saved = self.client.post(
            "/api/geometries",
            json={**materialized.json()["geometryEntityJson"], "name": "Gen 2 LSI", "owner": "test"},
        )
        self.assertEqual(saved.status_code, 201, saved.text)
        self.assertEqual(saved.json()["generation"]["parameters"], preview["normalizedParameters"])

        customized = self.app.state.geometry_generators.preview(
            "lsi",
            {
                **parameters,
                "bsPm0Material": "Custom-BSMC",
                "bsPm0Thickness": 12,
                "bsVia0Thickness": 12,
                "prePm0Material": "Custom-PrePm0",
                "prePm0Thickness": 17,
            },
            generator_version=1,
        )
        self.assertTrue(customized["valid"])
        customized_bodies = customized["geometryEntityJson"]["structure"]["root"]["bodies"]
        self.assertEqual(
            [customized_bodies[index]["material"] for index in (1, 4)],
            ["Custom-BSMC", "Custom-PrePm0"],
        )
        self.assertEqual(
            [customized_bodies[index]["geometry"]["thk"] for index in (1, 4)],
            [12, 17],
        )

    def test_lsi_rejects_invalid_generation_and_active_layers(self):
        registry = self.app.state.geometry_generators
        invalid_generation = registry.preview("lsi", {"generation": "gen3"}, generator_version=1)
        self.assertEqual(set(invalid_generation["errors"]), {"generation"})

        legacy_recipe = registry.preview(
            "lsi",
            {
                "generation": "gen1",
                "layer1Material": "Si-LSI",
                "layer1Thickness": 150,
            },
            generator_version=1,
        )
        self.assertEqual(
            set(legacy_recipe["errors"]),
            {"layer1Material", "layer1Thickness"},
        )

        invalid_gen2 = registry.preview(
            "lsi",
            {
                "generation": "gen2",
                "siMaterial": "Si",
                "siThickness": 10,
                "usgMaterial": " ",
                "usgThickness": 0,
                "bsPm0Thickness": True,
                "bsVia0Density": 101,
            },
            generator_version=1,
        )
        self.assertEqual(
            set(invalid_gen2["errors"]),
            {"bsPm0Thickness", "usgMaterial", "bsVia0Density"},
        )
        self.assertFalse(invalid_gen2["valid"])

    def test_lsi_density_features_follow_bodies_when_adapted_to_rectangle_and_polygon(self):
        regions = (
            {"type": "rectangle", "width": 2000, "height": 1600},
            {"type": "polygon", "points": [[0, 0], [2000, 0], [1500, 1600], [0, 1600]]},
        )
        for generation in ("gen1", "gen2", "gen2-bs-first"):
            preview = self.app.state.geometry_generators.preview("lsi", {"generation": generation})
            entity = preview["geometryEntityJson"]
            original = entity["structure"]["root"]
            for region in regions:
                with self.subTest(generation=generation, region=region["type"]):
                    adapted = adapt_geometry(GeometryArtifact.from_entity(entity), region)
                    root = adapted["root"]
                    features = [*root["bodies"], *root["vias"], *root["bumps"]]
                    reference = root["bodies"][0]["geometry"]
                    originals = [*original["bodies"], *original["vias"], *original["bumps"]]
                    self.assertEqual(len(features), len(originals))
                    for before, after in zip(originals, features):
                        geometry = after["geometry"]
                        self.assertEqual(geometry["thk"], before["geometry"]["thk"])
                        if region["type"] == "rectangle":
                            self.assertEqual(geometry["bottom_left"], [*reference["bottom_left"][:2], before["geometry"]["bottom_left"][2]])
                            self.assertEqual(geometry["top_right"][:2], reference["top_right"][:2])
                            self.assertEqual(geometry["top_right"][0] - geometry["bottom_left"][0], 2000)
                            self.assertEqual(geometry["top_right"][1] - geometry["bottom_left"][1], 1600)
                        else:
                            self.assertEqual(geometry["type"], "PolygonGeometry")
                            self.assertEqual([[point[:2] for point in loop] for loop in geometry["polys"]], [region["points"]])
                            self.assertEqual(geometry["polys"][0][0][2], before["geometry"]["bottom_left"][2])
                        for field in ("id", "material", "key", "density", "direction", "koz", "stage"):
                            self.assertEqual(after.get(field), before.get(field))

    def test_lsi_height_error_over_http_does_not_materialize(self):
        for generation, field, height in (("gen1", "fsVia0Thickness", 27), ("gen2", "fsVia0Thickness", 42), ("gen2", "bsVia0Thickness", 16), ("gen2-bs-first", "fsVia0Thickness", 42)):
            response = self.client.post("/api/geometry-generators/lsi/preview", json={"parameters": {"generation": generation, field: height}})
            self.assertEqual(response.status_code, 200, response.text)
            preview = response.json()
            self.assertFalse(preview["valid"])
            self.assertEqual(set(preview["errors"]), {field})
            self.assertIsNone(preview["previewToken"])
            self.assertIsNone(preview["geometryEntityJson"])

    def test_soc_preview_has_four_contiguous_layers(self):
        default = self.app.state.geometry_generators.preview(
            "soc", {}, generator_version=1
        )
        self.assertTrue(default["valid"])
        self.assertAlmostEqual(default["computedParameters"]["totalThickness"], 209.83)
        bodies = default["geometryEntityJson"]["structure"]["root"]["bodies"]
        self.assertEqual([body["key"] for body in bodies], ["soc.pass2", "soc.usg", "soc.elk", "soc.si"])
        self.assertEqual([body["material"] for body in bodies], ["pass2", "usg", "elk", "si"])
        self.assertEqual([body["geometry"]["thk"] for body in bodies], [5.625, 2.89, 1.315, 200])
        self.assertAlmostEqual(bodies[0]["geometry"]["bottom_left"][2], -104.915)
        for lower, upper in zip(bodies, bodies[1:]):
            self.assertAlmostEqual(
                lower["geometry"]["bottom_left"][2] + lower["geometry"]["thk"],
                upper["geometry"]["bottom_left"][2],
            )
        self.assertAlmostEqual(bodies[-1]["geometry"]["bottom_left"][2] + 200, 104.915)
        self.assertEqual(default["geometryEntityJson"]["dim"], "8000 x 10000 x 209.83 um")

        parameters = {
            "pass2Thickness": 10, "pass2Material": "  Pass2-Custom  ",
            "usgThickness": 20, "usgMaterial": "  usg-Custom  ",
            "elkThickness": 30, "elkMaterial": "  elk-Custom  ",
            "siThickness": 40, "siMaterial": "  si-Custom  ",
        }
        response = self.client.post(
            "/api/geometry-generators/soc/preview",
            json={"generatorVersion": 1, "parameters": parameters},
        )
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"])
        normalized = {key: value.strip() if isinstance(value, str) else value
                      for key, value in parameters.items()}
        self.assertEqual(preview["normalizedParameters"], normalized)
        self.assertEqual(preview["computedParameters"], {
            "packageX": 8000, "packageY": 10000, "totalThickness": 100,
        })
        top, section = preview["engineeringPreview"]["views"]
        self.assertEqual(_dimension_values(top), {"Overall X": 8000, "Overall Y": 10000})
        self.assertEqual(_dimension_values(section), {"Total thickness": 100})
        entity = preview["geometryEntityJson"]
        self.assertEqual(entity["generation"], {
            "generatorId": "soc", "schemaVersion": 1, "parameters": normalized,
        })
        self.assertEqual(entity["adaptationContract"], {
            "adapterId": "box-rescale", "adapterVersion": 1, "parameters": {},
        })
        self.assertEqual(entity["structure"]["root"]["children"], [])
        bodies = entity["structure"]["root"]["bodies"]
        for body, layer, bottom_z, thickness in zip(
            bodies, ("pass2", "usg", "elk", "si"), (-50, -40, -20, 10), (10, 20, 30, 40)
        ):
            self.assertEqual(body["id"], f"body:soc-{layer}")
            self.assertEqual(body["key"], f"soc.{layer}")
            self.assertEqual(body["material"], normalized[f"{layer}Material"])
            self.assertEqual(body["geometry"], {
                "type": "BoxGeometry", "bottom_left": [-4000, -5000, bottom_z],
                "top_right": [4000, 5000, bottom_z], "thk": thickness,
            })
        materialized = self.client.post(
            "/api/geometry-materializations", json={"previewToken": preview["previewToken"]}
        )
        self.assertEqual(materialized.status_code, 200, materialized.text)
        self.assertEqual(materialized.json()["geometryEntityJson"], entity)

    def test_soc_zero_thickness_omits_any_combination_of_layers(self):
        layers = ("pass2", "usg", "elk", "si")
        registry = self.app.state.geometry_generators
        for mask in range(16):
            with self.subTest(mask=mask):
                parameters = {f"{layer}Thickness": 10 if mask & (1 << index) else 0
                              for index, layer in enumerate(layers)}
                preview = registry.preview("soc", parameters, generator_version=1)
                self.assertTrue(preview["valid"], preview["errors"])
                entity = preview["geometryEntityJson"]
                bodies = entity["structure"]["root"]["bodies"]
                expected_layers = [layer for layer in layers if parameters[f"{layer}Thickness"] > 0]
                self.assertEqual([body["key"] for body in bodies], [f"soc.{layer}" for layer in expected_layers])
                total = 10 * len(expected_layers)
                self.assertEqual(preview["computedParameters"]["totalThickness"], total)
                for index, body in enumerate(bodies):
                    self.assertEqual(body["geometry"]["bottom_left"][2], -total / 2 + index * 10)
                    self.assertEqual(body["geometry"]["thk"], 10)
                for key, value in parameters.items():
                    self.assertEqual(entity["generation"]["parameters"][key], value)
                section = preview["engineeringPreview"]["views"][1]
                self.assertEqual(_dimension_values(section), {"Total thickness": total})
                self.assertEqual(registry.generate("soc", 1, parameters), entity)
                self.assertEqual(registry.materialize(preview["previewToken"])["geometryEntityJson"], entity)

    def test_soc_legacy_parameters_reset_to_four_layer_defaults(self):
        registry = self.app.state.geometry_generators
        defaults = registry.generate("soc", 1, {})
        legacy = registry.generate("soc", 1, {"thickness": 220, "material": "Si-Custom"})
        self.assertEqual(legacy, defaults)
        mixed = registry.generate("soc", 1, {
            "thickness": 220, "material": "Si-Custom", "elkThickness": 0,
            "siMaterial": "  si-New  ",
        })
        self.assertEqual(mixed["generation"]["parameters"]["elkThickness"], 0)
        self.assertEqual(mixed["generation"]["parameters"]["siMaterial"], "si-New")
        self.assertNotIn("thickness", mixed["generation"]["parameters"])
        self.assertNotIn("material", mixed["generation"]["parameters"])

    def test_soc_layers_adapt_to_rectangle_and_polygon_footprints(self):
        registry = self.app.state.geometry_generators
        for parameters in ({}, {"elkThickness": 0}):
            entity = registry.generate("soc", 1, parameters)
            original = copy.deepcopy(entity["structure"])
            for region in (
                {"type": "rectangle", "width": 100, "height": 80},
                {"type": "polygon", "points": [[0, 0], [100, 0], [80, 80], [0, 80]]},
            ):
                with self.subTest(parameters=parameters, region=region):
                    adapted = adapt_geometry(GeometryArtifact.from_entity(entity), region)
                    bodies = adapted["root"]["bodies"]
                    self.assertEqual(len(bodies), len(original["root"]["bodies"]))
                    for source, body in zip(original["root"]["bodies"], bodies):
                        self.assertEqual(body["key"], source["key"])
                        self.assertEqual(body["material"], source["material"])
                        self.assertEqual(body["geometry"]["thk"], source["geometry"]["thk"])
                        if region["type"] == "rectangle":
                            box = body["geometry"]
                            self.assertEqual(box["bottom_left"][2], source["geometry"]["bottom_left"][2])
                            self.assertEqual(box["top_right"][0] - box["bottom_left"][0], 100)
                            self.assertEqual(box["top_right"][1] - box["bottom_left"][1], 80)
                        else:
                            polygon = body["geometry"]
                            self.assertEqual(polygon["type"], "PolygonGeometry")
                            self.assertEqual([point[:2] for point in polygon["polys"][0]], region["points"])
                            self.assertTrue(all(
                                point[2] == source["geometry"]["bottom_left"][2]
                                for point in polygon["polys"][0]
                            ))
                    self.assertEqual(entity["structure"], original)

    def test_soc_rejects_invalid_thickness_material_and_overflow(self):
        registry = self.app.state.geometry_generators
        for layer in ("pass2", "usg", "elk", "si"):
            thickness_id = f"{layer}Thickness"
            for thickness in (-1, True, "150", None, float("nan"), float("inf")):
                with self.subTest(layer=layer, thickness=thickness):
                    preview = registry.preview("soc", {thickness_id: thickness}, generator_version=1)
                    self.assertFalse(preview["valid"])
                    self.assertIn(thickness_id, preview["errors"])
                    self.assertIsNone(preview["geometryEntityJson"])
                    self.assertIsNone(preview["previewToken"])
            material_id = f"{layer}Material"
            for material in ("", "  ", None):
                with self.subTest(layer=layer, material=material):
                    preview = registry.preview("soc", {material_id: material}, generator_version=1)
                    self.assertFalse(preview["valid"])
                    self.assertIn(material_id, preview["errors"])
        for parameters in (
            {"pass2Thickness": 1e308, "usgThickness": 1e308},
        ):
            preview = registry.preview("soc", parameters, generator_version=1)
            self.assertFalse(preview["valid"])
            self.assertIn("siThickness", preview["errors"])
            self.assertIsNone(preview["geometryEntityJson"])
            with self.assertRaises(ValueError):
                registry.generate("soc", 1, parameters)

    def test_vrm_preview_preserves_single_box_shape_and_identity(self):
        default = self.app.state.geometry_generators.preview(
            "vrm", {}, generator_version=1
        )
        self.assertEqual(
            default["normalizedParameters"],
            {"thickness": 150, "material": "Si-VRM"},
        )
        response = self.client.post(
            "/api/geometry-generators/vrm/preview",
            json={
                "generatorVersion": 1,
                "parameters": {"thickness": 220, "material": "  Si-Custom  "},
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"])
        self.assertEqual(
            preview["normalizedParameters"],
            {"thickness": 220, "material": "Si-Custom"},
        )
        self.assertEqual(
            preview["computedParameters"],
            {"packageX": 8000, "packageY": 10000, "totalThickness": 220},
        )
        entity = preview["geometryEntityJson"]
        self.assertEqual(entity["category"], "die.vrm")
        self.assertEqual(entity["generation"], {
            "generatorId": "vrm",
            "schemaVersion": 1,
            "parameters": {"thickness": 220, "material": "Si-Custom"},
        })
        root = entity["structure"]["root"]
        self.assertEqual(root["id"], "container:vrm-root")
        self.assertEqual(root["key"], "vrm")
        self.assertEqual(len(root["bodies"]), 1)
        self.assertEqual(root["bodies"][0]["id"], "body:vrm-envelope")
        self.assertEqual(root["bodies"][0]["key"], "envelope")
        self.assertEqual(root["bodies"][0]["geometry"], {
            "type": "BoxGeometry",
            "bottom_left": [-4000, -5000, -110],
            "top_right": [4000, 5000, -110],
            "thk": 220,
        })

        invalid = self.app.state.geometry_generators.preview(
            "vrm", {"thickness": -1, "material": " "}, generator_version=1
        )
        self.assertEqual(set(invalid["errors"]), {"thickness", "material"})

    def test_exact_definition_endpoint_and_versioned_registry(self):
        exact = self.client.get("/api/geometry-generators/hbm/versions/2")
        self.assertEqual(exact.status_code, 200, exact.text)
        self.assertEqual(exact.json()["version"], 2)
        missing = self.client.get("/api/geometry-generators/hbm/versions/1")
        self.assertEqual(missing.status_code, 404, missing.text)

        class HbmV3(HbmGenerator):
            def definition(self):
                definition = super().definition()
                definition["version"] = 3
                return definition

        registry = GeometryGeneratorRegistry((HbmGenerator(), HbmV3()))
        self.assertEqual(registry.definitions()[0]["version"], 3)
        self.assertEqual(registry.definition("hbm", 2)["version"], 2)
        self.assertEqual(registry.generate("hbm", 2, {})["generation"]["schemaVersion"], 2)
        self.assertEqual(registry.generate("hbm", 3, {})["generation"]["schemaVersion"], 3)

    def test_v2_default_structure_hashes_are_pinned(self):
        registry = GeometryGeneratorRegistry()
        register_builtin_generators(registry)
        self.assertEqual(
            registry.preview("hbm", {}, generator_version=2)["geometryHash"],
            "sha256:d7f34275b489c159ef38a7fe096d2ec791dc06a0097e00c9b0d2cf8cb82e47c4",
        )
        self.assertEqual(
            registry.preview("dram", {}, generator_version=2)["geometryHash"],
            "sha256:0638938a920195a3689cfb0aa42f7f4ff1c33de1a23169a0ada619087df17e09",
        )

    def test_hbm_preview_materializes_geometry_and_engineering_views(self):
        response = self.client.post(
            "/api/geometry-generators/hbm/preview",
            json={
                "generatorVersion": 2,
                "parameters": {
                    "packageX": 1400,
                    "packageY": 1000,
                    "hbmThickness": 999,
                    "coreDieX": 800,
                    "coreDieY": 600,
                    "coreDieThickness": 40,
                    "topCoreDieThickness": 70,
                    "coreDieCount": 3,
                    "topMoldingThickness": 999,
                },
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"])
        self.assertTrue(preview["geometryHash"].startswith("sha256:"))
        self.assertTrue(preview["previewToken"].startswith("generator_preview_"))
        self.assertEqual(
            [view["id"] for view in preview["engineeringPreview"]["views"]],
            ["top", "cross-section-x"],
        )
        top_view, section_view = preview["engineeringPreview"]["views"]
        self.assertEqual(
            _dimension_values(top_view),
            {
                "Overall X": 1400,
                "Overall Y": 1000,
                "Core die X": 800,
                "Core die Y": 600,
            },
        )
        self.assertEqual(
            _dimension_values(section_view)["Core die thickness"],
            40,
        )
        self.assertAlmostEqual(_dimension_values(section_view)["Total thickness"], 319.83)
        self.assertEqual(preview["computedParameters"]["totalThickness"], 319.83)
        self.assertNotIn("topMoldingThickness", preview["computedParameters"])
        self.assertNotIn("hbmThickness", preview["normalizedParameters"])
        self.assertNotIn("topMoldingThickness", preview["normalizedParameters"])
        entity = preview["geometryEntityJson"]
        self.assertEqual(entity["adaptationContract"]["adapterId"], "hbm-package")
        self.assertEqual(entity["dim"], "1400 x 1000 x 319.83 um")
        self.assertEqual(entity["generation"]["schemaVersion"], 2)
        self.assertNotIn(
            "topMoldingThickness", entity["generation"]["parameters"]
        )
        self.assertNotIn("hbmThickness", entity["generation"]["parameters"])
        self.assertNotIn("vendor", entity)
        root = entity["structure"]["root"]
        self.assertEqual(root["bodies"][0]["geometry"]["bottom_left"], [-700, -500, 9.83])
        self.assertEqual(root["bodies"][0]["geometry"]["top_right"], [700, 500, 9.83])
        self.assertEqual(root["bodies"][0]["geometry"]["thk"], 310)
        self.assertEqual(len(root["children"]), 4)
        self.assertEqual(
            [child["id"] for child in root["children"]],
            [
                "container:hbm-base-die",
                "container:hbm-core-die-01",
                "container:hbm-core-die-02",
                "container:hbm-top-core-die",
            ],
        )
        self.assertEqual(
            [child["bodies"][0]["key"] for child in root["children"]],
            [
                "hbm.base_die",
                "hbm.core_die_1",
                "hbm.core_die_2",
                "hbm.top_die",
            ],
        )
        self.assertEqual(
            root["children"][1]["bodies"][0]["geometry"]["bottom_left"][:2],
            [-400, -300],
        )
        core_geometries = [
            child["bodies"][0]["geometry"] for child in root["children"][1:]
        ]
        self.assertEqual(
            [geometry["bottom_left"][2] for geometry in core_geometries],
            [129.83, 189.83, 249.83],
        )
        self.assertEqual(
            [geometry["thk"] for geometry in core_geometries],
            [40, 40, 70],
        )
        self.assertEqual(
            root["children"][-1]["bodies"][0]["id"],
            "body:hbm-top-core-die",
        )
        self.assertAlmostEqual(
            core_geometries[-1]["bottom_left"][2] + core_geometries[-1]["thk"],
            root["bodies"][0]["geometry"]["bottom_left"][2] + root["bodies"][0]["geometry"]["thk"],
        )

        materialized = self.client.post(
            "/api/geometry-materializations",
            json={"previewToken": preview["previewToken"]},
        )
        self.assertEqual(materialized.status_code, 200, materialized.text)
        self.assertEqual(materialized.json()["geometryHash"], preview["geometryHash"])
        self.assertEqual(materialized.json()["geometryEntityJson"], entity)

    def test_hbm_single_core_uses_top_identity_and_derived_total_thickness(self):
        response = self.client.post(
            "/api/geometry-generators/hbm/preview",
            json={
                "generatorVersion": 2,
                "parameters": {
                    "hbmThickness": 999,
                    "baseDieThickness": 100,
                    "coreBaseGap": 20,
                    "coreDieThickness": 40,
                    "topCoreDieThickness": 80,
                    "coreDieCount": 1,
                },
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"])
        self.assertEqual(preview["computedParameters"]["totalThickness"], 209.83)
        self.assertNotIn("topMoldingThickness", preview["computedParameters"])
        self.assertNotIn("hbmThickness", preview["normalizedParameters"])
        root = preview["geometryEntityJson"]["structure"]["root"]
        self.assertEqual(len(root["children"]), 2)
        self.assertEqual(root["children"][1]["id"], "container:hbm-top-core-die")
        self.assertEqual(
            [child["bodies"][0]["key"] for child in root["children"]],
            ["hbm.base_die", "hbm.top_die"],
        )
        only_core = root["children"][1]["bodies"][0]["geometry"]
        self.assertEqual(only_core["bottom_left"][2], 129.83)
        self.assertEqual(only_core["thk"], 80)
        section_view = preview["engineeringPreview"]["views"][1]
        self.assertEqual(
            _dimension_values(section_view)["Core die thickness"],
            80,
        )

    def test_hbm_bottom_layers_share_soc_defaults_and_package_footprint(self):
        registry = self.app.state.geometry_generators
        preview = registry.preview("hbm", {}, generator_version=2)
        soc = registry.definition("soc")["defaultParameters"]
        definition = registry.definition("hbm", 2)
        definitions = {item["id"]: item for item in definition["parameterDefinitions"]}
        for layer in ("pass2", "usg", "elk"):
            self.assertEqual(definitions[f"{layer}Thickness"]["validation"], {"min": 0})
            self.assertEqual(definitions[f"{layer}Thickness"]["unit"], "um")
            self.assertEqual(definitions[f"{layer}Material"]["valueType"], "materialRef")
            for suffix in ("Thickness", "Material"):
                key = f"{layer}{suffix}"
                self.assertTrue(definitions[key]["required"])
                self.assertEqual(definition["defaultParameters"][key], soc[key])
        entity = preview["geometryEntityJson"]
        root = entity["structure"]["root"]
        self.assertEqual(preview["computedParameters"]["totalThickness"], 389.83)
        self.assertEqual(entity["dim"], "12000 x 8000 x 389.83 um")
        self.assertEqual(_dimension_values(preview["engineeringPreview"]["views"][1])["Total thickness"], 389.83)
        self.assertEqual(root["bodies"][0]["geometry"]["thk"], 380)
        cursor = 0
        for body, layer in zip(root["bodies"][1:], ("pass2", "usg", "elk"), strict=True):
            for suffix in ("Thickness", "Material"):
                key = f"{layer}{suffix}"
                self.assertEqual(preview["normalizedParameters"][key], soc[key])
            self.assertEqual(body["id"], f"body:hbm-{layer}")
            self.assertEqual(body["key"], f"hbm.{layer}")
            self.assertEqual(body["material"], soc[f"{layer}Material"])
            self.assertEqual(body["geometry"], {
                "type": "BoxGeometry", "bottom_left": [-6000, -4000, cursor],
                "top_right": [6000, 4000, cursor], "thk": soc[f"{layer}Thickness"],
            })
            cursor += soc[f"{layer}Thickness"]
        self.assertEqual(root["children"][0]["bodies"][0]["geometry"]["bottom_left"][2], cursor)
        section_ids = {item["sourceId"] for item in preview["engineeringPreview"]["views"][1]["entities"]}
        self.assertTrue({f"body:hbm-{layer}" for layer in ("pass2", "usg", "elk")} <= section_ids)

    def test_hbm_custom_bottom_layers_materialize_and_save(self):
        parameters = {
            "pass2Thickness": 10, "pass2Material": "  Custom-Pass2  ",
            "usgThickness": 20, "usgMaterial": "  Custom-USG  ",
            "elkThickness": 30, "elkMaterial": "  Custom-ELK  ",
        }
        response = self.client.post("/api/geometry-generators/hbm/preview", json={
            "generatorVersion": 2, "parameters": parameters,
        })
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"])
        entity = preview["geometryEntityJson"]
        self.assertEqual(preview["computedParameters"]["totalThickness"], 440)
        for key, value in parameters.items():
            self.assertEqual(preview["normalizedParameters"][key], value.strip() if isinstance(value, str) else value)
        self.assertEqual([body["material"] for body in entity["structure"]["root"]["bodies"][1:]],
                         ["Custom-Pass2", "Custom-USG", "Custom-ELK"])
        materialized = self.client.post("/api/geometry-materializations", json={"previewToken": preview["previewToken"]})
        self.assertEqual(materialized.status_code, 200, materialized.text)
        self.assertEqual(materialized.json()["geometryEntityJson"], entity)
        self.assertEqual(materialized.json()["geometryHash"], preview["geometryHash"])
        saved = self.client.post("/api/geometries", json={**entity, "name": "Layered HBM", "owner": "test"})
        self.assertEqual(saved.status_code, 201, saved.text)
        self.assertEqual(saved.json()["structure"], entity["structure"])
        self.assertEqual(saved.json()["generation"]["parameters"], preview["normalizedParameters"])
        loaded = self.client.get(f"/api/geometries/{saved.json()['id']}")
        self.assertEqual(loaded.status_code, 200, loaded.text)
        self.assertEqual(loaded.json()["structure"], entity["structure"])
        self.assertEqual(loaded.json()["generation"], entity["generation"])

    def test_hbm_zero_bottom_thickness_omits_any_combination(self):
        registry = self.app.state.geometry_generators
        layers = ("pass2", "usg", "elk")
        for mask in range(8):
            with self.subTest(mask=mask):
                parameters = {f"{layer}Thickness": 10 if mask & (1 << index) else 0
                              for index, layer in enumerate(layers)}
                preview = registry.preview("hbm", parameters, generator_version=2)
                self.assertTrue(preview["valid"], preview["errors"])
                root = preview["geometryEntityJson"]["structure"]["root"]
                expected_layers = [layer for layer in layers if parameters[f"{layer}Thickness"] > 0]
                self.assertEqual([body["key"] for body in root["bodies"][1:]], [f"hbm.{layer}" for layer in expected_layers])
                offset = 10 * len(expected_layers)
                self.assertEqual(preview["computedParameters"]["totalThickness"], 380 + offset)
                self.assertEqual(root["bodies"][0]["geometry"]["thk"], 380)
                self.assertEqual(root["bodies"][0]["geometry"]["bottom_left"][2], offset)
                self.assertEqual(root["children"][0]["bodies"][0]["geometry"]["bottom_left"][2], offset)
                self.assertEqual([body["geometry"]["bottom_left"][2] for body in root["bodies"][1:]],
                                 [10 * index for index in range(len(expected_layers))])
                if mask == 0:
                    self.assertEqual(preview["geometryHash"],
                                     "sha256:ac806d0526b8c7c6cf9eddad2fe6d505e266d2f5586aa6bec42ccf04524abd53")

    def test_hbm_bottom_layers_adapt_with_package_and_preserve_fixed_cores(self):
        registry = self.app.state.geometry_generators
        for parameters in ({}, {"usgThickness": 0}):
            entity = registry.generate("hbm", 2, parameters)
            original = copy.deepcopy(entity["structure"])
            for region in (
                {"type": "rectangle", "width": 10000, "height": 7000},
                {"type": "polygon", "points": [[0, 0], [10000, 0], [10000, 7000], [0, 7000]]},
            ):
                with self.subTest(parameters=parameters, region=region):
                    adapted = adapt_geometry(GeometryArtifact.from_entity(entity), region)
                    root = adapted["root"]
                    self.assertEqual(root["children"][1:], original["root"]["children"][1:])
                    base_geometry = root["children"][0]["bodies"][0]["geometry"]
                    for source, body in zip(original["root"]["bodies"], root["bodies"], strict=True):
                        self.assertEqual(body["id"], source["id"])
                        self.assertEqual(body["key"], source["key"])
                        self.assertEqual(body["material"], source["material"])
                        geometry = body["geometry"]
                        self.assertEqual(geometry["thk"], source["geometry"]["thk"])
                        if region["type"] == "rectangle":
                            self.assertEqual(geometry["bottom_left"][:2], [-5000, -3500])
                            self.assertEqual(geometry["top_right"][:2], [5000, 3500])
                            self.assertEqual(geometry["bottom_left"][2], source["geometry"]["bottom_left"][2])
                            self.assertEqual(geometry["bottom_left"][:2], base_geometry["bottom_left"][:2])
                        else:
                            self.assertEqual(geometry["type"], "PolygonGeometry")
                            self.assertEqual([p[:2] for p in geometry["polys"][0]],
                                             [[-5000, -3500], [5000, -3500], [5000, 3500], [-5000, 3500]])
                            self.assertTrue(all(p[2] == source["geometry"]["bottom_left"][2] for p in geometry["polys"][0]))
                            self.assertEqual([p[:2] for p in geometry["polys"][0]], [p[:2] for p in base_geometry["polys"][0]])
                    self.assertEqual(entity["structure"], original)
            for region in (
                {"type": "rectangle", "width": 7000, "height": 5000},
                {"type": "polygon", "points": [[0, 0], [7000, 0], [7000, 5000], [0, 5000]]},
            ):
                with self.subTest(region=region), self.assertRaisesRegex(ValueError, "fixed core geometry does not fit"):
                    adapt_geometry(GeometryArtifact.from_entity(entity), region)

    def test_hbm_rejects_invalid_bottom_layer_parameters(self):
        registry = self.app.state.geometry_generators
        for layer in ("pass2", "usg", "elk"):
            for suffix, values in (
                ("Thickness", (-1, float("inf"), float("nan"), True, "5", None)),
                ("Material", ("", "  ", None, 5)),
            ):
                key = f"{layer}{suffix}"
                for value in values:
                    with self.subTest(key=key, value=value):
                        preview = registry.preview("hbm", {key: value}, generator_version=2)
                        self.assertFalse(preview["valid"])
                        self.assertIn(key, preview["errors"])
                        self.assertIsNone(preview["previewToken"])
                        self.assertIsNone(preview["geometryEntityJson"])
        overflow = registry.preview("hbm", {"pass2Thickness": 1e308, "usgThickness": 1e308}, generator_version=2)
        self.assertFalse(overflow["valid"])
        self.assertIsNone(overflow["previewToken"])

    def test_hbm_rejects_invalid_top_core_die_thickness(self):
        response = self.client.post(
            "/api/geometry-generators/hbm/preview",
            json={"generatorVersion": 2, "parameters": {"topCoreDieThickness": -1}},
        )

        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertFalse(preview["valid"])
        self.assertIn("topCoreDieThickness", preview["errors"])
        self.assertEqual(preview["computedParameters"], {})
        self.assertIsNone(preview["previewToken"])
        self.assertIsNone(preview["geometryEntityJson"])

    def test_hbm_v1_preview_is_no_longer_available(self):
        response = self.client.post(
            "/api/geometry-generators/hbm/preview",
            json={"generatorVersion": 1, "parameters": {}},
        )

        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("version 1 is not available", response.json()["message"])

    def test_invalid_preview_returns_field_errors_without_token(self):
        response = self.client.post(
            "/api/geometry-generators/hbm/preview",
            json={"parameters": {"packageX": 0, "coreDieCount": 100}},
        )

        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertFalse(preview["valid"])
        self.assertIn("packageX", preview["errors"])
        self.assertIn("coreDieCount", preview["errors"])
        self.assertIsNone(preview["previewToken"])
        self.assertIsNone(preview["geometryEntityJson"])

    def test_dram_preview_preserves_buildup_and_core_stack(self):
        response = self.client.post(
            "/api/geometry-generators/dram/preview",
            json={
                "generatorVersion": 2,
                "parameters": {
                    "dramThickness": 670,
                    "topCoreDieThickness": 70,
                    "topMoldingThickness": 999,
                },
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"])
        root = preview["geometryEntityJson"]["structure"]["root"]
        self.assertEqual(root["key"], "dram")
        self.assertEqual(len(root["children"]), 3)
        self.assertEqual(len(root["circuits"]), 4)
        self.assertEqual(preview["computedParameters"]["sbtThickness"], 340)
        self.assertEqual(preview["computedParameters"]["moldedBodyThickness"], 330)
        self.assertEqual(preview["computedParameters"]["topMoldingThickness"], 100)
        self.assertEqual(preview["computedParameters"]["totalThickness"], 670)
        self.assertNotIn("topMoldingThickness", preview["normalizedParameters"])
        self.assertEqual(
            preview["geometryEntityJson"]["dim"],
            "12000 x 8000 x 670 um",
        )
        self.assertEqual(
            preview["geometryEntityJson"]["generation"]["schemaVersion"], 2
        )
        self.assertNotIn(
            "topMoldingThickness",
            preview["geometryEntityJson"]["generation"]["parameters"],
        )
        molding_geometry = root["bodies"][0]["geometry"]
        self.assertEqual(molding_geometry["bottom_left"][2], 340)
        self.assertEqual(molding_geometry["thk"], 330)
        core_geometries = [child["bodies"][0]["geometry"] for child in root["children"]]
        self.assertEqual(
            [geometry["bottom_left"][2] for geometry in core_geometries],
            [360, 430, 500],
        )
        self.assertEqual(
            [geometry["thk"] for geometry in core_geometries],
            [50, 50, 70],
        )
        top_view, section_view = preview["engineeringPreview"]["views"]
        self.assertEqual(_dimension_values(top_view)["Core die X"], 8000)
        self.assertEqual(_dimension_values(top_view)["Core die Y"], 6000)
        self.assertEqual(
            _dimension_values(section_view)["Core die thickness"],
            50,
        )
        self.assertEqual(_dimension_values(section_view)["Total thickness"], 670)

    def test_dram_single_core_uses_top_thickness_and_allows_zero_top_molding(self):
        response = self.client.post(
            "/api/geometry-generators/dram/preview",
            json={
                "generatorVersion": 2,
                "parameters": {
                    "dramThickness": 410,
                    "coreDieThickness": 40,
                    "topCoreDieThickness": 50,
                    "coreDieCount": 1,
                },
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertTrue(preview["valid"])
        self.assertEqual(preview["computedParameters"]["sbtThickness"], 340)
        self.assertEqual(preview["computedParameters"]["topMoldingThickness"], 0)
        root = preview["geometryEntityJson"]["structure"]["root"]
        self.assertEqual(len(root["children"]), 1)
        only_core = root["children"][0]["bodies"][0]["geometry"]
        self.assertEqual(only_core["bottom_left"][2], 360)
        self.assertEqual(only_core["thk"], 50)
        section_view = preview["engineeringPreview"]["views"][1]
        self.assertEqual(
            _dimension_values(section_view)["Core die thickness"],
            50,
        )

    def test_dram_rejects_thickness_smaller_than_substrate_and_die_stack(self):
        response = self.client.post(
            "/api/geometry-generators/dram/preview",
            json={"generatorVersion": 2, "parameters": {"dramThickness": 549}},
        )

        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertFalse(preview["valid"])
        self.assertIn("dramThickness", preview["errors"])
        self.assertEqual(preview["computedParameters"], {})
        self.assertIsNone(preview["previewToken"])
        self.assertIsNone(preview["geometryEntityJson"])

    def test_dram_v1_preview_is_no_longer_available(self):
        response = self.client.post(
            "/api/geometry-generators/dram/preview",
            json={"generatorVersion": 1, "parameters": {}},
        )

        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("version 1 is not available", response.json()["message"])

    def test_unknown_or_expired_generator_resources_return_not_found(self):
        unknown_generator = self.client.post(
            "/api/geometry-generators/not-installed/preview",
            json={"parameters": {}},
        )
        missing_preview = self.client.post(
            "/api/geometry-materializations",
            json={"previewToken": "generator_preview_missing"},
        )

        self.assertEqual(unknown_generator.status_code, 404)
        self.assertEqual(missing_preview.status_code, 404)

    def test_all_generators_preview_and_materialize_zero_thickness_over_http(self):
        cases = (
            ("hbm", 2, {"baseDieThickness": 0, "coreDieThickness": 0, "topCoreDieThickness": 0}),
            ("dram", 2, {
                "dramThickness": 0, "coreDieThickness": 0, "topCoreDieThickness": 0,
                "dieGapThickness": 0, "topSolderMaskThickness": 0,
                "bottomSolderMaskThickness": 0, "sbtCoreLayerThickness": 0,
                "topBuildupLayers": [{"thickness": 0}],
                "bottomBuildupLayers": [{"thickness": 0}],
            }),
            ("soc", 1, {f"{layer}Thickness": 0 for layer in ("pass2", "usg", "elk", "si")}),
            ("vrm", 1, {"thickness": 0}),
            ("wafer-dmy", 1, {"siThickness": 0}),
            ("lsi", 1, {"generation": "gen1", **{f"{layer}Thickness": 0 for layer in ("si", "usg", "fsPm0", "fsVia0")}}),
            ("lsi", 1, {"generation": "gen2", **{f"{layer}Thickness": 0 for layer in ("daf", "bsPm0", "si", "usg", "prePm0", "fsPm0", "fow", "siCarrier", "fsVia0", "bsVia0")}}),
            ("lsi", 1, {"generation": "gen2-bs-first", **{f"{layer}Thickness": 0 for layer in ("microBump", "si", "usg", "prePm0", "fsPm0", "fow", "siCarrier", "fsVia0")}}),
        )
        for generator_id, version, parameters in cases:
            with self.subTest(generator=generator_id, parameters=parameters):
                response = self.client.post(
                    f"/api/geometry-generators/{generator_id}/preview",
                    json={"generatorVersion": version, "parameters": parameters},
                )
                self.assertEqual(response.status_code, 200, response.text)
                preview = response.json()
                self.assertTrue(preview["valid"], preview["errors"])
                materialized = self.client.post(
                    "/api/geometry-materializations",
                    json={"previewToken": preview["previewToken"]},
                )
                self.assertEqual(materialized.status_code, 200, materialized.text)
                self.assertEqual(materialized.json()["geometryEntityJson"], preview["geometryEntityJson"])


def _dimension_values(view):
    return {
        dimension["label"]: dimension["value"]
        for dimension in view["dimensions"]
    }


if __name__ == "__main__":
    unittest.main()
