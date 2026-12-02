"""Layered substrate inputs and their CoW-relative PTH density regions."""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal

from .contracts import GeneratorEvaluation, JsonObject
from .engineering_preview import build_engineering_preview


_FAMILIES = {
    "slc-single": "SLC-Single",
    "mlc-single": "MLC-Single",
    "mlc-dual": "MLC-Dual",
}
_MLC = ("mlc-single", "mlc-dual")
_MATERIALS = {
    "solderMaskMaterial": "Solder Mask",
    "buildupDielectricMaterial": "Buildup Dielectric",
    "prepregMaterial": "Prepreg",
    "coreMaterial": "Core",
}
_SIZES = {
    "packageX": "Substrate X",
    "packageY": "Substrate Y",
    "cowX": "CoW X",
    "cowY": "CoW Y",
}
_OFFSETS = {"cowOffsetX": "CoW center offset X", "cowOffsetY": "CoW center offset Y"}
_DENSITIES = {
    "pthCowDensity": "PTH CoW Area Density",
    "pthNonCowDensity": "PTH Non-CoW Area Density",
}
_MAX_SAFE_INTEGER = (1 << 53) - 1

Bounds = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class _Layer:
    id: str
    material: str
    copper: bool = False


class SubstrateGenerator:
    def definition(self) -> JsonObject:
        groups = [
            ("stack", "Stack configuration", ["family", "topCount", "coreLayerCount", "bottomCount", "pthMode"]),
            ("footprint", "Substrate and CoW footprint", [*_SIZES, *_OFFSETS]),
            ("pth", "PTH density", list(_DENSITIES)),
            ("materials", "Materials", list(_MATERIALS)),
            ("layers", "Layer stack", ["layers"]),
        ]
        return {
            "schemaVersion": 2,
            "id": "substrate",
            "version": 1,
            "label": "Substrate",
            "description": "Build a layered substrate with CoW-relative PTH density.",
            "uiPlacements": ["templateGeometryLibrary", "flowInputPicker"],
            "entityType": "substrate",
            "category": "substrate",
            "icon": "substrate",
            "adaptationContract": {"adapterId": "rigid", "adapterVersion": 1, "parameters": {}},
            "defaultParameters": {
                "family": "slc-single", "topCount": 1, "bottomCount": 1,
                "coreLayerCount": 4, "pthMode": "stack",
                "cowOffsetX": 0, "cowOffsetY": 0, "layers": [],
                "solderMaskMaterial": "Solder Mask", "buildupDielectricMaterial": "ABF",
            },
            "parameterDefinitions": [
                _select("family", "Substrate type", _FAMILIES),
                _number("topCount", "Top dielectric layers (x)", integer_min=0),
                {
                    **_number("coreLayerCount", "Middle copper layers (n)", integer_min=4),
                    "description": "Enter an even number.",
                    "visibleWhen": {"parameterId": "family", "equals": "mlc-single"},
                },
                _number("bottomCount", "Bottom dielectric layers (y)", integer_min=0),
                {
                    **_select("pthMode", "PTH span", {"stack": "Stack", "core-only": "Core-only"}),
                    "visibleWhen": {"parameterId": "family", "in": list(_MLC)},
                },
                *(_number(field, label, positive=True) for field, label in _SIZES.items()),
                *(_number(field, label) for field, label in _OFFSETS.items()),
                *(_number(field, label, density=True) for field, label in _DENSITIES.items()),
                *(
                    {
                        "id": field, "name": label, "valueType": "materialRef", "controlType": "text",
                        "required": field != "prepregMaterial", "validation": {"minLength": 1},
                        "description": "Required for MLC." if field == "prepregMaterial" else "",
                    }
                    for field, label in _MATERIALS.items()
                ),
                {
                    "id": "layers", "name": "Layers", "valueType": "fieldGroupArray",
                    "controlType": "repeater", "required": True, "editorLayout": "substrateLayerTable",
                    "repeatDefinition": {
                        "indexBase": 1, "itemNameTemplate": "Layer {{index}}",
                        "itemParameterDefinitions": [
                            _number("thickness", "Thickness", positive=True),
                            {**_number("density", "Cu Density", density=True), "required": False},
                        ],
                    },
                },
            ],
            "parameterGroups": [
                {"id": key, "label": label, "parameterIds": fields} for key, label, fields in groups
            ],
            "previewViews": ["top", "cross-section-x"],
        }

    def validate(self, parameters: JsonObject) -> JsonObject:
        _, _, errors = _read_parameters(parameters)
        return errors

    def evaluate(self, parameters: JsonObject) -> GeneratorEvaluation:
        normalized, layout, errors = _read_parameters(parameters)
        if errors:
            raise ValueError(f"Invalid Substrate parameters: {errors}")

        substrate, cow = _footprints(normalized)
        bodies = []
        circuits = []
        core_ranges = []
        z_top = 0.0
        for layer, values in zip(layout, normalized["layers"], strict=True):
            z_bottom = z_top - values["thickness"]
            bodies.append({
                "id": f"body:substrate-{layer.id}",
                "material": normalized[layer.material],
                "geometry": _box(substrate, z_bottom, z_top),
            })
            if layer.copper and values["density"] > 0:
                circuits.append({
                    "id": f"circuit:substrate-{layer.id}",
                    "material": "Cu", "density": values["density"], "koz": 0,
                    "geometry": _box(substrate, z_bottom, z_top),
                })
            if layer.material == "coreMaterial":
                core_ranges.append((z_bottom, z_top))
            z_top = z_bottom

        z_min, z_max = (
            (z_top, 0.0) if normalized.get("pthMode") == "stack"
            else (core_ranges[-1][0], core_ranges[0][1])
        )
        structure = {
            "schemaVersion": "1.0.0", "unitSystem": "um",
            "root": {
                "id": "container:substrate-root", "bodies": bodies, "circuits": circuits,
                "vias": _vias(normalized, substrate, cow, z_min, z_max),
                "children": [], "bumps": [],
            },
        }
        middle = {"slc-single": 2, "mlc-dual": 6}.get(normalized["family"], normalized.get("coreLayerCount"))
        return GeneratorEvaluation(
            normalized_parameters=normalized,
            computed_parameters={
                "totalThickness": -z_top, "coreLayerCount": middle, "pthSpan": {"zMin": z_min, "zMax": z_max},
            },
            geometry_structure=structure,
            engineering_preview=_preview(structure, substrate, cow, normalized["cowOffsetY"], z_min, z_max),
        )


def _number(field: str, label: str, *, positive: bool = False, density: bool = False,
            integer_min: int | None = None) -> JsonObject:
    definition: JsonObject = {
        "id": field, "name": label, "valueType": "float" if integer_min is None else "integer",
        "controlType": "number", "required": True,
    }
    if integer_min is None:
        definition["unit"] = "%" if density else "um"
    if positive:
        definition["validation"] = {"min": 0, "exclusiveMin": True}
    if density:
        definition["validation"] = {"min": 0, "max": 100}
    if integer_min is not None:
        definition["validation"] = {"min": integer_min, "max": _MAX_SAFE_INTEGER}
    return definition


def _select(field: str, label: str, options: dict[str, str]) -> JsonObject:
    return {
        "id": field, "name": label, "valueType": "string", "controlType": "select", "required": True,
        "optionSource": {
            "type": "static", "options": [{"value": value, "name": name} for value, name in options.items()],
        },
    }


def _layout(family: str, top: int, bottom: int, middle: int) -> list[_Layer]:
    buildup = "buildupDielectricMaterial"
    prepreg = "prepregMaterial"
    layers = [_Layer("top-sr", "solderMaskMaterial")]
    for index in range(1, top + 2):
        layers.append(_Layer(f"top-l-{index}", buildup, copper=True))
        if index <= top:
            layers.append(_Layer(f"top-d-{index}", buildup))

    core = _Layer("core-1", "coreMaterial")
    if family == "mlc-single":
        for index in range(1, middle // 2):
            layers += [_Layer(f"upper-prepreg-{index}", prepreg), _Layer(f"uc-{index}", prepreg, copper=True)]
        layers.append(core)
        for index in range(1, middle // 2):
            layers += [_Layer(f"lc-{index}", prepreg, copper=True), _Layer(f"lower-prepreg-{index}", prepreg)]
    elif family == "mlc-dual":
        layers += [
            _Layer("upper-prepreg-1", prepreg), _Layer("uc-1", prepreg, copper=True), core,
            _Layer("uc-2", prepreg, copper=True), _Layer("middle-prepreg", prepreg),
            _Layer("lc-1", prepreg, copper=True), _Layer("core-2", "coreMaterial"),
            _Layer("lc-2", prepreg, copper=True), _Layer("lower-prepreg-1", prepreg),
        ]
    else:
        layers.append(core)

    for index in range(bottom + 1, 0, -1):
        layers.append(_Layer(f"bottom-l-{index}", buildup, copper=True))
        if index > 1:
            layers.append(_Layer(f"bottom-d-{index - 1}", buildup))
    return [*layers, _Layer("bottom-sr", "solderMaskMaterial")]


def _read_parameters(parameters: JsonObject) -> tuple[JsonObject, list[_Layer], JsonObject]:
    values: JsonObject = {}
    errors: JsonObject = {}
    family = parameters.get("family")
    if not isinstance(family, str) or family not in _FAMILIES:
        errors["family"] = "Select a substrate type."
        family = ""
    else:
        values["family"] = family

    for field in ("topCount", "bottomCount"):
        count = parameters.get(field)
        if type(count) is int and 0 <= count <= _MAX_SAFE_INTEGER:
            values[field] = count
        else:
            errors[field] = "Enter a non-negative integer."

    middle = 6 if family == "mlc-dual" else 2
    if family == "mlc-single":
        count = parameters.get("coreLayerCount")
        if type(count) is int and 4 <= count <= _MAX_SAFE_INTEGER and count % 2 == 0:
            middle = values["coreLayerCount"] = count
        else:
            errors["coreLayerCount"] = "Enter an even integer of at least 4."
    if family in _MLC:
        mode = parameters.get("pthMode")
        if mode in ("stack", "core-only"):
            values["pthMode"] = mode
        else:
            errors["pthMode"] = "Select Stack or Core-only."

    for field in (*_SIZES, *_OFFSETS, *_DENSITIES):
        value = _finite(parameters.get(field))
        if field in _SIZES and (value is None or value / 2 <= 0):
            errors[field] = "Enter a positive size in um."
        elif field in _DENSITIES and (value is None or not 0 <= value <= 100):
            errors[field] = "Enter a density from 0 to 100%."
        elif value is None:
            errors[field] = "Enter a finite offset in um."
        else:
            values[field] = value

    for field in _MATERIALS:
        name = parameters.get(field)
        if isinstance(name, str) and name.strip():
            values[field] = name.strip()
        elif (field != "prepregMaterial" or family in _MLC
              or (name is not None and not isinstance(name, str))):
            errors[field] = "Enter a material."

    if all(field in values for field in (*_SIZES, *_OFFSETS)):
        substrate, cow = _footprints(values)
        if not substrate[0] <= cow[0] < cow[2] <= substrate[2]:
            errors["cowOffsetX"] = "CoW must fit within the substrate along X."
        if not substrate[1] <= cow[1] < cow[3] <= substrate[3]:
            errors["cowOffsetY"] = "CoW must fit within the substrate along Y."

    if any(field in errors for field in ("family", "topCount", "bottomCount", "coreLayerCount")):
        return values, [], errors

    top = values["topCount"]
    bottom = values["bottomCount"]
    middle_rows = 9 if family == "mlc-dual" else 2 * middle - 3
    count = 2 * (top + bottom) + 4 + middle_rows
    rows = parameters.get("layers")
    if count > _MAX_SAFE_INTEGER:
        errors["layers"] = "The combined layer count exceeds the supported integer range."
        return values, [], errors
    if not isinstance(rows, list) or len(rows) != count:
        errors["layers"] = f"Complete all {count} layer rows."
        return values, [], errors
    by_id = {}
    for row in rows:
        layer_id = row.get("id") if isinstance(row, dict) else None
        if not isinstance(layer_id, str) or layer_id in by_id:
            errors["layers"] = "Each layer must have a unique layer ID."
            return values, [], errors
        by_id[layer_id] = row

    layout = _layout(family, top, bottom, middle)
    values["layers"] = []
    current_z = 0.0
    for layer in layout:
        original = by_id.get(layer.id)
        if original is None:
            errors["layers"] = "The layer IDs must match the selected stack."
            break
        row = {"id": layer.id}
        thickness = _finite(original.get("thickness"))
        if thickness is None or thickness <= 0:
            errors[f"layers.{layer.id}.thickness"] = "Enter a positive thickness in um."
        else:
            bottom_z = current_z - thickness
            if not math.isfinite(bottom_z) or bottom_z == current_z:
                errors[f"layers.{layer.id}.thickness"] = "This thickness cannot be resolved at the current stack height."
            else:
                current_z = bottom_z
            row["thickness"] = thickness
        if layer.copper:
            density = _finite(original.get("density"))
            if density is None or not 0 <= density <= 100:
                errors[f"layers.{layer.id}.density"] = "Enter a density from 0 to 100%."
            else:
                row["density"] = density
        values["layers"].append(row)
    return values, layout, errors


def _finite(value: object) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _footprints(values: JsonObject) -> tuple[Bounds, Bounds]:
    x = values["packageX"] / 2
    y = values["packageY"] / 2
    cow_left, cow_right = _offset_axis(values["cowX"], values["cowOffsetX"])
    cow_front, cow_back = _offset_axis(values["cowY"], values["cowOffsetY"])
    return (-x, -y, x, y), (cow_left, cow_front, cow_right, cow_back)


def _offset_axis(size: float, offset: float) -> tuple[float, float]:
    # Keep a decimal footprint that touches a substrate edge from rounding past it.
    radius = Decimal(str(size)) / 2
    center = Decimal(str(offset))
    return float(center - radius), float(center + radius)


def _box(bounds: Bounds, z_min: float, z_max: float) -> JsonObject:
    x_min, y_min, x_max, y_max = bounds
    return {
        "type": "BoxGeometry", "bottom_left": [x_min, y_min, z_min],
        "top_right": [x_max, y_max, z_min], "thk": z_max - z_min,
    }


def _vias(values: JsonObject, substrate: Bounds, cow: Bounds, z_min: float, z_max: float) -> list[JsonObject]:
    x0, y0, x1, y1 = substrate
    cx0, cy0, cx1, cy1 = cow
    outside_density = values["pthNonCowDensity"]
    regions = [
        ("cow", cow, values["pthCowDensity"]),
        ("non-cow-left", (x0, y0, cx0, y1), outside_density),
        ("non-cow-right", (cx1, y0, x1, y1), outside_density),
        ("non-cow-front", (cx0, y0, cx1, cy0), outside_density),
        ("non-cow-back", (cx0, cy1, cx1, y1), outside_density),
    ]
    return [
        {
            "id": f"via:substrate-pth-{name}", "geometry": _box(bounds, z_min, z_max),
            "material": "Cu", "density": density, "direction": "+z", "koz": 0,
        }
        for name, bounds, density in regions
        if density > 0 and bounds[0] < bounds[2] and bounds[1] < bounds[3]
    ]


def _preview(
    structure: JsonObject, substrate: Bounds, cow: Bounds, section_y: float, z_min: float, z_max: float
) -> JsonObject:
    document = build_engineering_preview(structure, box_section_y=section_y)
    top, section = document["views"]
    top["label"] = "CoW footprint"
    top["entities"] = [
        {
            "id": name, "sourceId": label, "role": label, "kind": "rectangle",
            "uMin": bounds[0], "uMax": bounds[2], "vMin": bounds[1], "vMax": bounds[3],
        }
        for name, label, bounds in (
            ("non-cow-area", "Non-CoW area", substrate), ("cow-area", "CoW area", cow),
        )
        if name != "non-cow-area" or substrate != cow
    ]
    section["label"] = "XZ section through CoW center"
    section["dimensions"].append({
        "id": "pth-z", "axis": "v", "from": [substrate[2], z_min], "to": [substrate[2], z_max],
        "value": z_max - z_min, "label": "PTH span",
    })
    for item in section["entities"]:
        source = item["sourceId"]
        if source == "via:substrate-pth-cow":
            item["role"] = "CoW PTH"
        elif source.startswith("via:substrate-pth-non-cow-"):
            item["role"] = "Non-CoW PTH"
        elif source.startswith("body:substrate-core-"):
            item["role"] = "Core"
        elif source.endswith("-sr"):
            item["role"] = "solderMask"
        elif source.startswith("body:substrate-") and "-prepreg" in source:
            item["role"] = "Prepreg"
    return document
