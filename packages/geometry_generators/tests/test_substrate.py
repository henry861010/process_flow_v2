from __future__ import annotations

from itertools import combinations
import unittest

from process_flow_geometry_generators import GeometryGeneratorRegistry, register_builtin_generators


TOP = ["top-sr", "top-l-1"]
BOTTOM = ["bottom-l-1", "bottom-sr"]
DUAL = [
    "upper-prepreg-1", "uc-1", "core-1", "uc-2", "middle-prepreg", "lc-1",
    "core-2", "lc-2", "lower-prepreg-1",
]


def recipe(ids, **changes):
    return {
        "topCount": 0, "bottomCount": 0, "packageX": 100, "packageY": 80,
        "cowX": 40, "cowY": 30, "cowOffsetX": 15, "cowOffsetY": -20,
        "pthCowDensity": 100, "pthNonCowDensity": 25,
        "solderMaskMaterial": " Green SR ", "buildupDielectricMaterial": "ABF-X",
        "coreMaterial": "Core-X", "prepregMaterial": "Prepreg-X",
        "layers": [
            {
                "id": id_, "thickness": index + 1,
                **({"density": 40} if id_.startswith(("top-l-", "bottom-l-", "uc-", "lc-")) else {}),
            }
            for index, id_ in enumerate(ids)
        ],
        **changes,
    }


class SubstrateTests(unittest.TestCase):
    def setUp(self):
        self.registry = GeometryGeneratorRegistry()
        register_builtin_generators(self.registry)

    def build(self, parameters):
        preview = self.registry.preview("substrate", parameters, generator_version=1)
        self.assertTrue(preview["valid"], preview["errors"])
        return preview, preview["geometryEntityJson"]["structure"]["root"]

    def test_asymmetric_slc_builds_ordered_bodies_and_materials(self):
        ids = [*TOP, "top-d-1", "top-l-2", "top-d-2", "top-l-3", "core-1", *BOTTOM]
        parameters = recipe(ids, topCount=2)
        parameters["layers"][1]["density"] = 0
        parameters["layers"].reverse()
        preview, root = self.build(parameters)
        self.assertEqual([item["id"] for item in preview["normalizedParameters"]["layers"]], ids)
        self.assertEqual([body["id"] for body in root["bodies"]], [f"body:substrate-{id_}" for id_ in ids])
        self.assertEqual([body["material"] for body in root["bodies"]],
                         ["Green SR", *["ABF-X"] * 5, "Core-X", "ABF-X", "Green SR"])
        self.assertEqual([item["id"] for item in root["circuits"]],
                         [f"circuit:substrate-{id_}" for id_ in ("top-l-2", "top-l-3", "bottom-l-1")])
        z_top = 0
        for index, body in enumerate(root["bodies"], start=1):
            geometry = body["geometry"]
            self.assertEqual(geometry["thk"], index)
            self.assertEqual(geometry["bottom_left"][2] + geometry["thk"], z_top)
            z_top = geometry["bottom_left"][2]
        self.assertEqual(preview["computedParameters"], {
            "totalThickness": 45, "coreLayerCount": 2, "pthSpan": {"zMin": -28, "zMax": -21},
        })
        self.assertEqual(self.registry.generate("substrate", 1, preview["normalizedParameters"]),
                         preview["geometryEntityJson"])

    def test_mlc_single_even_middle_counts_and_copper_positions(self):
        for middle in (4, 6, 8, 10, 12):
            with self.subTest(middle=middle):
                half = range(1, middle // 2)
                ids = [*TOP,
                       *(part for i in half for part in (f"upper-prepreg-{i}", f"uc-{i}")),
                       "core-1",
                       *(part for i in half for part in (f"lc-{i}", f"lower-prepreg-{i}")),
                       *BOTTOM]
                preview, root = self.build(recipe(ids, family="mlc-single", coreLayerCount=middle))
                self.assertEqual([body["id"] for body in root["bodies"]], [f"body:substrate-{id_}" for id_ in ids])
                self.assertEqual(len(root["circuits"]), middle)
                self.assertEqual(preview["computedParameters"]["coreLayerCount"], middle)
                self.assertEqual(preview["computedParameters"]["pthSpan"], {"zMin": -sum(range(1, len(ids) + 1)), "zMax": 0})
                preview, _ = self.build(recipe(ids, family="mlc-single", coreLayerCount=middle, pthMode="core-only"))
                index = ids.index("core-1")
                self.assertEqual(preview["computedParameters"]["pthSpan"],
                                 {"zMin": -sum(range(1, index + 2)), "zMax": -sum(range(1, index + 1))})

    def test_dual_core_only_is_continuous_and_preserves_bodies(self):
        parameters = recipe([*TOP, *DUAL, *BOTTOM], family="mlc-dual")
        stack, stack_root = self.build(parameters)
        core, root = self.build({**parameters, "pthMode": "core-only"})
        self.assertEqual([body["id"] for body in root["bodies"]], [f"body:substrate-{id_}" for id_ in [*TOP, *DUAL, *BOTTOM]])
        self.assertEqual(root["bodies"], stack_root["bodies"])
        self.assertEqual(root["circuits"], stack_root["circuits"])
        self.assertEqual(core["computedParameters"]["totalThickness"], stack["computedParameters"]["totalThickness"])
        self.assertEqual(core["computedParameters"]["pthSpan"], {"zMin": -45, "zMax": -10})
        self.assertEqual(stack["computedParameters"]["pthSpan"], {"zMin": -91, "zMax": 0})
        self.assertTrue(all(via["geometry"]["thk"] == 35 for via in root["vias"]))

    def test_pth_regions_partition_offset_footprint_and_slice_through_cow(self):
        preview, root = self.build(recipe([*TOP, "core-1", *BOTTOM]))
        vias = root["vias"]
        self.assertEqual([via["density"] for via in vias], [100, 25, 25, 25, 25])
        boxes = [via["geometry"] for via in vias]
        self.assertEqual(boxes[0]["bottom_left"][:2], [-5, -35])
        self.assertEqual(boxes[0]["top_right"][:2], [35, -5])
        self.assertEqual(sum((box["top_right"][0] - box["bottom_left"][0]) *
                             (box["top_right"][1] - box["bottom_left"][1]) for box in boxes), 100 * 80)
        for a, b in combinations(boxes, 2):
            self.assertTrue(any(min(a["top_right"][axis], b["top_right"][axis]) <=
                                max(a["bottom_left"][axis], b["bottom_left"][axis]) for axis in (0, 1)))
        top, section = preview["engineeringPreview"]["views"]
        self.assertEqual([item["role"] for item in top["entities"]], ["Non-CoW area", "CoW area"])
        self.assertEqual([item["sourceId"] for item in section["entities"] if item["role"].endswith("PTH")],
                         ["via:substrate-pth-cow", "via:substrate-pth-non-cow-left", "via:substrate-pth-non-cow-right"])

    def test_pth_zero_densities_and_touching_edges(self):
        ids = [*TOP, "core-1", *BOTTOM]
        preview, root = self.build(recipe(ids, cowX=100, cowY=80, cowOffsetX=0, cowOffsetY=0))
        self.assertEqual(len(root["vias"]), 1)
        self.assertEqual(len(preview["engineeringPreview"]["views"][0]["entities"]), 1)
        _, root = self.build(recipe(ids, packageX=0.3, cowX=0.1, cowOffsetX=0.1, pthCowDensity=0))
        self.assertEqual([item["id"] for item in root["vias"]], [
            f"via:substrate-pth-non-cow-{side}" for side in ("left", "front", "back")
        ])
        preview, root = self.build(recipe(ids, pthCowDensity=0, pthNonCowDensity=0))
        self.assertEqual(root["vias"], [])
        self.assertEqual(preview["engineeringPreview"]["views"][1]["dimensions"][-1]["value"], 3)

    def test_invalid_recipes_report_the_responsible_field(self):
        parameters = recipe([*TOP, "core-1", *BOTTOM])
        zero = [{**row, "thickness": 0} if row["id"] == "core-1" else row for row in parameters["layers"]]
        wrong_id = [{**row, "id": "unknown"} if row["id"] == "core-1" else row for row in parameters["layers"]]
        density_missing = [{**row, "density": None} if row["id"] == "top-l-1" else row for row in parameters["layers"]]
        cases = [
            ({"packageX": 0}, "packageX"), ({"cowOffsetX": 31}, "cowOffsetX"),
            ({"cowOffsetY": -26}, "cowOffsetY"), ({"pthNonCowDensity": 101}, "pthNonCowDensity"),
            ({"topCount": 0.5}, "topCount"), ({"bottomCount": -1}, "bottomCount"),
            ({"topCount": 2**52}, "layers"),
            ({"family": "mlc-single", "coreLayerCount": 5}, "coreLayerCount"),
            ({"family": "mlc-dual", "pthMode": "other"}, "pthMode"),
            ({"layers": []}, "layers"), ({"layers": wrong_id}, "layers"),
            ({"layers": zero}, "layers.core-1.thickness"), ({"layers": density_missing}, "layers.top-l-1.density"),
        ]
        for patch, field in cases:
            with self.subTest(patch=patch):
                result = self.registry.preview("substrate", {**parameters, **patch})
                self.assertFalse(result["valid"])
                self.assertIn(field, result["errors"])
                self.assertIsNone(result["previewToken"])
