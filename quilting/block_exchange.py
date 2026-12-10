"""Versioned, validated interchange for editable block templates."""

import json
import re
from pathlib import Path

from .blocks import (BLOCK_FIELDS, PART_FIELDS, custom_triangle_vertices, parse_block, parse_part,
                     parallelogram_vertices, quadrilateral_vertices, rectangle_vertices, validate_layout)
from .model import FieldError, display_measurement, measurement


FORMAT = "QuiltingTools Block"
VERSION = 8
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_PLACEMENTS = 10000
BLOCK_NAMES = tuple(field.name for field in BLOCK_FIELDS)
PART_NAMES = tuple(field.name for field in PART_FIELDS)
DIMENSIONS = ("PartWidth", "PartLength", "SideA", "SideB", "SideC", "Diameter", "SlantOffset")


def _invalid(detail):
    raise FieldError("Database", "Block Template", detail=detail)


def _object(value, keys, label):
    if not isinstance(value, dict) or set(value) != set(keys):
        _invalid(f"{label} must contain exactly: {', '.join(keys)}.")
    return value


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _invalid(f"Duplicate JSON field: {key}.")
        result[key] = value
    return result


def read_file(path):
    path = Path(path)
    with path.open("rb") as stream:
        content = stream.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        _invalid("Block files must not exceed 5 MiB.")
    return content


def decode_exchange(content, choices=None):
    if len(content) > MAX_FILE_BYTES:
        _invalid("Block files must not exceed 5 MiB.")
    try:
        document = json.loads(content.decode("utf-8-sig"), object_pairs_hook=_unique_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise FieldError("Database", "Block Template", detail="The exchange file is not valid UTF-8 JSON.") from error
    validate_exchange(document, choices)
    return document


def validate_exchange(document, choices=None):
    _object(document, ("format", "version", "units", "block", "rule", "parts"), "Exchange file")
    if document["format"] != FORMAT or type(document["version"]) is not int or document["version"] not in (
            2, 3, 4, 5, 6, 7, VERSION):
        _invalid("Unsupported block exchange format or version.")
    if document["units"] != "inch" or document["rule"] not in ("Legacy", "Distinct", "Grouped"):
        _invalid("The file must use inches and a supported fabric rule.")
    block_values = _object(document["block"], BLOCK_NAMES, "Block")
    if any(not isinstance(value, str) for value in block_values.values()):
        _invalid("Block fields must be text values.")
    block = parse_block(block_values)
    if not isinstance(document["parts"], list) or not document["parts"]:
        _invalid("A block must contain at least one part.")
    parts, placements, groups = [], [], {}
    for index, item in enumerate(document["parts"], 1):
        _object(item, ("values", "placements", "vertices") if document["version"] >= 5
                else ("values", "placements"), f"Part {index}")
        names = tuple(name for name in PART_NAMES if name != "SlantOffset") if document["version"] == 2 else PART_NAMES
        values = _object(item["values"], names, f"Part {index} values")
        if document["version"] == 2:
            values = {**values, "SlantOffset": ""}
        if document["version"] < 4 and values["Shape"] in ("Quarter Circle", "Curved Corner"):
            _invalid(f"Part {index} uses a shape introduced in version 4.")
        if document["version"] < 5 and values["Shape"] == "Custom Triangle":
            _invalid(f"Part {index} uses a shape introduced in version 5.")
        if document["version"] < 7 and values["Shape"] == "Rhomboid":
            _invalid(f"Part {index} uses a shape introduced in version 7.")
        if document["version"] < 8 and values["Shape"] in ("Trapezoid", "Custom Quadrilateral"):
            _invalid(f"Part {index} uses a shape introduced in version 8.")
        if any(not isinstance(value, str) for value in values.values()):
            _invalid(f"Part {index} fields must be text values.")
        part = parse_part(values, choices)
        if document["version"] >= 5:
            vertices = item["vertices"]
            if part["Shape"] in ("Custom Triangle", "Trapezoid", "Custom Quadrilateral") or (
                    document["version"] >= 6 and part["Shape"] in ("Rectangle", "Square") and vertices is not None) or (
                    document["version"] >= 7 and
                    part["Shape"] in ("Parallelogram", "Rhomboid") and vertices is not None):
                count = 3 if part["Shape"] == "Custom Triangle" else 4
                if (not isinstance(vertices, list) or len(vertices) != count or
                        any(not isinstance(point, list) or len(point) != 2 or
                            any(not isinstance(value, str) for value in point) for point in vertices)):
                    _invalid(f"Part {index} has invalid vertices.")
                def coordinate(value):
                    return 0 if re.fullmatch(r"0(?:\.0{1,6})?", value.strip()) else measurement(value, "Vertices")
                part["Vertices"] = json.dumps([[coordinate(value) for value in point] for point in vertices],
                                              separators=(",", ":"))
                validator = (custom_triangle_vertices if count == 3 else
                             quadrilateral_vertices if part["Shape"] in ("Trapezoid", "Custom Quadrilateral") else
                             parallelogram_vertices if part["Shape"] in ("Parallelogram", "Rhomboid") else
                             rectangle_vertices)
                validator(part)
            elif vertices is not None:
                _invalid(f"Part {index} does not support stored vertices.")
        if not isinstance(item["placements"], list) or len(item["placements"]) != part["NumberInBlock"]:
            _invalid(f"Part {index} must have one placement for each instance.")
        part["ID"] = index
        parts.append(part)
        for instance, placement in enumerate(item["placements"], 1):
            _object(placement, ("x", "y", "rotation", "mirrored", "group"), f"Part {index} placement")
            coordinates = {}
            for name in ("x", "y"):
                value = placement[name]
                if not isinstance(value, str):
                    _invalid(f"Part {index} placement {name} must be a measurement.")
                if re.fullmatch(r"0(?:\.0{1,6})?", value.strip()):
                    position = 0
                else:
                    position = measurement(value, "BlockPartPlacement")
                coordinates[name] = position
            if (type(placement["rotation"]) is not int or not 0 <= placement["rotation"] < 360
                    or type(placement["mirrored"]) is not bool):
                _invalid(f"Part {index} has an invalid rotation or mirror value.")
            group = placement["group"]
            if not isinstance(group, str) or len(group.strip()) > 120 or group != group.strip():
                _invalid(f"Part {index} has an invalid fabric group.")
            placement_id = len(placements) + 1
            placements.append({"ID": placement_id, "BlockPartID": index, "Instance": instance,
                               "X": coordinates["x"], "Y": coordinates["y"], "Rotation": placement["rotation"],
                               "Mirrored": placement["mirrored"]})
            if group:
                groups[placement_id] = group
            if len(placements) > MAX_PLACEMENTS:
                _invalid("A block may contain at most 10,000 placements.")
    issues = validate_layout(block, parts, placements)
    if issues:
        _invalid(" ".join(issues))
    return {"block": block, "parts": parts, "placements": placements,
            "rule": document["rule"], "groups": groups}


def encode_template(block, parts, placements, rule):
    block_values = {name: str(block[name]) for name in BLOCK_NAMES}
    for name in ("FinishedWidth", "FinishedLength", "SeamAllowance"):
        block_values[name] = display_measurement(block[name])
    version = (VERSION if any(part["Shape"] in ("Trapezoid", "Custom Quadrilateral") for part in parts) else
               7 if any(part["Shape"] == "Rhomboid" or
                              (part["Shape"] in ("Parallelogram", "Rhomboid")
                               and part.get("Vertices") is not None) for part in parts) else
               6 if any(part["Shape"] in ("Rectangle", "Square") and part.get("Vertices") is not None
                        for part in parts) else
               5 if any(part["Shape"] == "Custom Triangle" for part in parts) else 4)
    document = {"format": FORMAT, "version": version, "units": "inch",
                "block": block_values, "rule": rule["mode"], "parts": []}
    for part in parts:
        values = {name: "" if part[name] is None else str(part[name]) for name in PART_NAMES}
        values["Applique"] = "Yes" if part["Applique"] else "No"
        for name in DIMENSIONS:
            values[name] = "" if part[name] is None else display_measurement(part[name])
        rows = []
        for placement in placements:
            if placement["BlockPartID"] == part["ID"]:
                rows.append({"x": display_measurement(placement["X"]), "y": display_measurement(placement["Y"]),
                             "rotation": placement["Rotation"], "mirrored": bool(placement["Mirrored"]),
                             "group": rule["groups"].get(placement["ID"], "")})
        item = {"values": values, "placements": rows}
        if version >= 5:
            vertices = (custom_triangle_vertices(part) if part["Shape"] == "Custom Triangle" else
                        quadrilateral_vertices(part) if part["Shape"] in ("Trapezoid", "Custom Quadrilateral") else
                        parallelogram_vertices(part) if part["Shape"] in ("Parallelogram", "Rhomboid")
                        and part.get("Vertices") is not None else
                        rectangle_vertices(part) if part["Shape"] in ("Rectangle", "Square")
                        and part.get("Vertices") is not None else None)
            item["vertices"] = ([[display_measurement(value) for value in point] for point in vertices]
                                if vertices is not None else None)
        document["parts"].append(item)
    return document
