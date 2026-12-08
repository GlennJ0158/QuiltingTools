"""Finished block geometry and uniform cutting offsets, independent of the UI."""

import math
import re
from decimal import Decimal, InvalidOperation
from functools import reduce
from itertools import permutations

from shapely import affinity
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from .model import COLOR_VALUES, Field, FieldError, UNITS_PER_INCH, display_measurement, measurement, validate_fields

SHAPES = ("Rectangle", "Square", "Right Triangle", "Isosceles Triangle", "Equilateral Triangle",
          "Circle", "Semicircle")
COLORS = ("Red", "Yellow", "Blue", "Green", "Orange", "Purple", "Black", "White", "Gray")
BLOCK_FIELDS = (
    Field("BlockName", required=True), Field("Description", limit=4000),
    Field("FinishedWidth", "length", required=True, width=8),
    Field("FinishedLength", "length", required=True, width=8),
    Field("Scale", required=True, default="100", width=8),
    Field("SeamAllowance", required=True, default="1/4", width=8),
)
PART_FIELDS = (
    Field("PartName", required=True), Field("Shape", "choice", required=True, choices=SHAPES),
    Field("PartColor", "choice", required=True, choices=COLORS),
    Field("NumberInBlock", required=True, default="1", width=8),
    Field("PartWidth", width=8), Field("PartLength", width=8),
    Field("SideA", width=8), Field("SideB", width=8), Field("SideC", width=8),
    Field("Diameter", width=8),
    Field("MinimumColorValue", "choice", choices=("", *COLOR_VALUES), width=4),
    Field("MaximumColorValue", "choice", choices=("", *COLOR_VALUES), width=4),
    Field("Applique", "choice", choices=("No", "Yes"), default="No", width=6),
)
PART_ENTRY_FIELDS = (
    *PART_FIELDS,
    Field("DimensionEntry", "choice", choices=("Side Dimensions", "Bounding Box"), default="Side Dimensions"),
    Field("BoundingWidth", width=8), Field("BoundingHeight", width=8),
)
BLOCK_COLUMNS = ("ID", "BlockName", "FinishedWidth", "FinishedLength", "Scale", "Status", "Revision")
BLOCK_FILTER_FIELDS = (Field("BlockName"), Field("Status", "choice", choices=("", "Draft", "Approved")))


def parse_block(values):
    clean = validate_fields(BLOCK_FIELDS, values)
    try:
        scale = Decimal(clean["Scale"])
        if not scale.is_finite() or not (Decimal("0") < scale <= Decimal("10000")):
            raise InvalidOperation
        if min(clean["FinishedWidth"], clean["FinishedLength"]) * scale / 100 < 1:
            raise InvalidOperation
    except InvalidOperation as error:
        raise FieldError("Measurement", "Scale") from error
    clean["Scale"] = str(scale.normalize())
    clean["SeamAllowance"] = (
        0 if re.fullmatch(r"0(?:\.0{1,6})?", clean["SeamAllowance"])
        else measurement(clean["SeamAllowance"], "SeamAllowance")
    )
    return clean


def parse_part(values, choices=None):
    values = {**values, "Applique": values.get("Applique", "No")}
    clean = validate_fields(PART_FIELDS, values, choices)
    if not clean["Applique"]:
        clean["Applique"] = "No"
    if clean["Applique"] not in ("No", "Yes"):
        raise FieldError("Choice", "Applique")
    clean["Applique"] = clean["Applique"] == "Yes"
    for name in ("MinimumColorValue", "MaximumColorValue"):
        clean[name] = int(clean[name]) if clean[name] else None
    if (clean["MinimumColorValue"] is None) != (clean["MaximumColorValue"] is None):
        raise FieldError("Required", "MinimumColorValue" if clean["MinimumColorValue"] is None
                         else "MaximumColorValue")
    if clean["MinimumColorValue"] is not None and clean["MinimumColorValue"] > clean["MaximumColorValue"]:
        raise FieldError("Choice", "MinimumColorValue", reason="range_order")
    try:
        count = int(clean["NumberInBlock"])
        if str(count) != clean["NumberInBlock"] or not 1 <= count <= 1000:
            raise ValueError
    except ValueError as error:
        raise FieldError("Choice", "NumberInBlock") from error
    clean["NumberInBlock"] = count
    shape = clean["Shape"]
    required = (("PartWidth", "PartLength") if shape in ("Rectangle", "Square")
                else ("SideA", "SideB", "SideC") if "Triangle" in shape else ("Diameter",))
    for name in ("PartWidth", "PartLength", "SideA", "SideB", "SideC", "Diameter"):
        if name in required:
            clean[name] = measurement(clean[name], name)
        elif clean[name]:
            raise FieldError("Choice", name)
        else:
            clean[name] = None
    if shape == "Square" and clean["PartWidth"] != clean["PartLength"]:
        raise FieldError("Choice", "PartWidth")
    if "Triangle" in shape:
        a, b, c = clean["SideA"], clean["SideB"], clean["SideC"]
        if min(a, b, c) <= 0 or a + b <= c or a + c <= b or b + c <= a:
            raise FieldError("Choice", "SideA", reason="triangle_impossible")
        if shape == "Isosceles Triangle" and len({a, b, c}) == 3:
            raise FieldError("Choice", "SideA", reason="triangle_isosceles")
        if shape == "Equilateral Triangle" and len({a, b, c}) != 1:
            raise FieldError("Choice", "SideA", reason="triangle_equilateral")
        if shape == "Right Triangle":
            sides = sorted((a, b, c))
            # A computed hypotenuse is rounded to the nearest millionth of an inch.
            if not math.isclose(sides[0] ** 2 + sides[1] ** 2, sides[2] ** 2,
                                rel_tol=1e-6, abs_tol=sides[2] + 1):
                raise FieldError("Choice", "SideC", reason="triangle_right")
    return clean


def equilateral_height(width):
    return round(width * math.sqrt(3) / 2)


def part_from_bounding_box(values):
    """Convert finished, unscaled box dimensions to the existing part representation."""
    shape = values["Shape"]
    if shape not in SHAPES:
        raise FieldError("Choice", "Shape")
    width = measurement(values.get("BoundingWidth", ""), "BoundingWidth")
    height_text = values.get("BoundingHeight", "")
    expected_height = equilateral_height(width) if shape == "Equilateral Triangle" else None
    if expected_height is not None and expected_height <= 0:
        raise FieldError("Measurement", "BoundingWidth")
    height = (expected_height if expected_height is not None and not height_text.strip() else
              width if shape == "Circle" and not height_text.strip() else
              measurement(height_text, "BoundingHeight"))
    dimensions = {name: "" for name in ("PartWidth", "PartLength", "SideA", "SideB", "SideC", "Diameter")}
    if shape in ("Rectangle", "Square"):
        if shape == "Square" and width != height:
            raise FieldError("Choice", "BoundingHeight")
        dimensions.update(PartWidth=display_measurement(width), PartLength=display_measurement(height))
    elif shape == "Right Triangle":
        dimensions.update(SideA=display_measurement(width), SideB=display_measurement(height),
                          SideC=display_measurement(round(math.hypot(width, height))))
    elif shape == "Isosceles Triangle":
        side = display_measurement(round(math.hypot(width / 2, height)))
        dimensions.update(SideA=display_measurement(width), SideB=side, SideC=side)
    elif shape == "Equilateral Triangle":
        if height != expected_height:
            raise FieldError("Choice", "BoundingHeight", reason="triangle_equilateral_box")
        side = display_measurement(width)
        dimensions.update(SideA=side, SideB=side, SideC=side)
    else:
        if (shape == "Circle" and width != height) or (shape == "Semicircle" and width != 2 * height):
            raise FieldError("Choice", "BoundingHeight")
        dimensions["Diameter"] = display_measurement(width)
    return {field.name: dimensions.get(field.name, values.get(field.name, field.default)) for field in PART_FIELDS}


def part_bounding_box(part):
    """Return the unrotated finished bounds without changing saved geometry."""
    left, bottom, right, top = finished_shape(part).bounds
    return (display_measurement(round((right - left) * UNITS_PER_INCH)),
            display_measurement(round((top - bottom) * UNITS_PER_INCH)))


def finished_shape(part, scale=1):
    """Triangle a is the horizontal base; b and c meet its left and right ends."""
    shape = part["Shape"]
    unit = scale / UNITS_PER_INCH
    if shape in ("Rectangle", "Square"):
        return box(0, 0, part["PartWidth"] * unit, part["PartLength"] * unit)
    if "Triangle" in shape:
        a, b, c = (part[name] * unit for name in ("SideA", "SideB", "SideC"))
        x = (a * a + b * b - c * c) / (2 * a)
        return Polygon(((0, 0), (a, 0), (x, math.sqrt(max(0, b * b - x * x)))))
    radius = part["Diameter"] * unit / 2
    circle = Point(radius, radius).buffer(radius, quad_segs=64)
    if shape == "Circle":
        return circle
    if shape == "Semicircle":
        return circle.intersection(box(0, radius, 2 * radius, 2 * radius))
    raise FieldError("Choice", "Shape")


def placed_shape(part, placement, scale=1):
    geom = finished_shape(part, scale)
    if placement["Mirrored"]:
        geom = affinity.scale(geom, xfact=-1, yfact=1, origin=(0, 0))
    geom = affinity.rotate(geom, placement["Rotation"], origin=(0, 0))
    minx, miny, _, _ = geom.bounds
    return affinity.translate(geom, xoff=placement["X"] / UNITS_PER_INCH * scale - minx,
                              yoff=placement["Y"] / UNITS_PER_INCH * scale - miny)


def block_grid_step(parts):
    """Return the common measurement increment for non-applique parts."""
    dimensions = []
    for part in parts:
        if part["Applique"]:
            continue
        if part["Shape"] in ("Rectangle", "Square", "Circle", "Semicircle"):
            dimensions.extend((part.get("PartWidth"), part.get("PartLength"), part.get("Diameter")))
        elif part["Shape"] == "Right Triangle":
            dimensions.extend(sorted((part["SideA"], part["SideB"], part["SideC"]))[:2])
        elif part["Shape"] in ("Isosceles Triangle", "Equilateral Triangle"):
            base, side = part["SideA"], part["SideB"]
            squared_height = max(0, 4 * side * side - base * base)
            root = math.isqrt(squared_height)
            root += squared_height - root * root > root
            height = (root + 1) // 2
            dimensions.extend((base, height))
    dimensions = [int(value) for value in dimensions if value]
    return reduce(math.gcd, dimensions) if dimensions else UNITS_PER_INCH


def align_placement(block, parts, placements, placement, x, y, grid_step, tolerance):
    """Snap a dragged placement to the grid and nearby part edges; return None if invalid."""
    lookup = {part["ID"]: part for part in parts}
    part = lookup[placement["BlockPartID"]]
    scale = float(Decimal(block["Scale"]) / 100)
    factor = scale / UNITS_PER_INCH
    step = max(1, int(grid_step))
    tolerance_units = max(0, int(tolerance / factor))
    others = [item for item in placements if item["ID"] != placement["ID"]]
    target = box(0, 0, block["FinishedWidth"] * factor, block["FinishedLength"] * factor)
    proposed = {**placement, "X": max(0, round(x)), "Y": max(0, round(y))}
    if part["Applique"]:
        geometry = placed_shape(part, proposed, scale)
        support = unary_union([
            placed_shape(lookup[item["BlockPartID"]], item, scale)
            for item in others if not lookup[item["BlockPartID"]]["Applique"]
        ])
        tolerance_area = max(1e-10, target.length * 5e-7 * scale)
        return proposed if (geometry.difference(target).area <= tolerance_area
                           and geometry.difference(support).area <= tolerance_area) else None

    base_x = ((proposed["X"] + step // 2) // step) * step
    base_y = ((proposed["Y"] + step // 2) // step) * step
    x_options, y_options = {base_x}, {base_y}
    moving = placed_shape(part, proposed, scale)
    moving_width = moving.bounds[2] - moving.bounds[0]
    moving_height = moving.bounds[3] - moving.bounds[1]
    pitch = step * factor

    def nearby_grid_offsets(coordinate):
        relative = coordinate / pitch
        low = math.floor(relative)
        return (round((index * pitch - coordinate) / factor) + proposed["X"]
                for index in (low, low + 1))

    if part["Shape"] in ("Rectangle", "Square") and placement["Rotation"] % 90:
        for vertex_x, vertex_y in list(moving.exterior.coords)[:-1]:
            x_options.update(nearby_grid_offsets(vertex_x))
            y_options.update(
                round((index * pitch - vertex_y) / factor) + proposed["Y"]
                for index in (math.floor(vertex_y / pitch), math.floor(vertex_y / pitch) + 1)
            )
    for other in others:
        other_part = lookup[other["BlockPartID"]]
        if other_part["Applique"]:
            continue
        bounds = placed_shape(other_part, other, scale).bounds
        for value in (bounds[0], bounds[2], bounds[0] - moving_width, bounds[2] - moving_width):
            candidate = round(value / factor)
            if abs(candidate - base_x) <= tolerance_units:
                x_options.add(candidate)
        for value in (bounds[1], bounds[3], bounds[1] - moving_height, bounds[3] - moving_height):
            candidate = round(value / factor)
            if abs(candidate - base_y) <= tolerance_units:
                y_options.add(candidate)

    candidates = sorted(((cx, cy) for cx in x_options for cy in y_options),
                        key=lambda item: ((item[0] - x) ** 2 + (item[1] - y) ** 2,
                                          item[0], item[1]))
    tolerance_area = max(1e-10, target.length * 5e-7 * scale)

    def on_grid(value):
        remainder = value / (step * factor)
        return abs(remainder - round(remainder)) <= 1e-6

    def aligned(geometry):
        vertices = list(geometry.exterior.coords)[:-1]
        if part["Shape"] in ("Rectangle", "Square"):
            if placement["Rotation"] % 90 == 0:
                return all(on_grid(px) and on_grid(py) for px, py in vertices)
            intersections = [on_grid(px) and on_grid(py) for px, py in vertices]
            lines = [on_grid(px) or on_grid(py) for px, py in vertices]
            return (all(lines) and not any(intersections)) or (
                sum(intersections) == 2 and not any(lines[index] for index, value in enumerate(intersections)
                                                    if not value))
        if "Triangle" in part["Shape"]:
            first, second = vertices[0], vertices[1]
            horizontal = abs(first[1] - second[1]) <= 1e-6
            vertical = abs(first[0] - second[0]) <= 1e-6
            base_aligned = (
                horizontal or vertical
            ) and all(on_grid(value) for point in (first, second) for value in point)
            if not base_aligned:
                return False
            if part["Shape"] == "Right Triangle":
                return all(on_grid(px) and on_grid(py) for px, py in vertices)
            return True
        return on_grid(geometry.bounds[0]) and on_grid(geometry.bounds[1])

    for cx, cy in candidates:
        if cx < 0 or cy < 0:
            continue
        candidate = {**proposed, "X": cx, "Y": cy}
        geometry = placed_shape(part, candidate, scale)
        if (geometry.difference(target).area > tolerance_area or not aligned(geometry)
                or any(geometry.intersection(placed_shape(lookup[item["BlockPartID"]], item, scale)).area
                       > tolerance_area for item in others)):
            continue
        return candidate
    return None


def fit_linear_polygon(polygon, values, reference=None):
    """Represent a polygon exactly enough using the existing straight-sided part types."""
    polygon = polygon.simplify(1e-10, preserve_topology=True)
    if not isinstance(polygon, Polygon) or not polygon.is_valid or polygon.interiors:
        raise FieldError("Database", "BlockPart", detail="The transformed part is not a supported polygon.")
    points = list(polygon.exterior.coords)[:-1]
    if len(points) not in (3, 4):
        raise FieldError("Database", "BlockPart", detail="The transformed part has an unsupported number of sides.")
    minx, miny, _, _ = polygon.bounds
    if minx < -1e-6 or miny < -1e-6:
        raise FieldError("Database", "BlockPart", detail="The transformed part has a negative position.")
    x, y = max(0, round(minx * UNITS_PER_INCH)), max(0, round(miny * UNITS_PER_INCH))
    reference = reference or {}
    preferred_rotation = int(reference.get("Rotation", 0))
    preferred_mirror = bool(reference.get("Mirrored", False))
    candidates = []
    for ordered in permutations(points):
        first, second = ordered[:2]
        a = round(math.dist(first, second) * UNITS_PER_INCH)
        if a <= 0:
            continue
        edge_angle = math.degrees(math.atan2(second[1] - first[1], second[0] - first[0]))
        for mirrored in (preferred_mirror, not preferred_mirror):
            rotation = round(edge_angle - (180 if mirrored else 0)) % 360
            data = {field.name: "" for field in PART_FIELDS}
            data["Applique"] = "No"
            data.update({name: str(values.get(name, "") or "") for name in
                         ("PartName", "PartColor", "MinimumColorValue", "MaximumColorValue")})
            data["NumberInBlock"] = "1"
            if len(points) == 4:
                # The second edge must be adjacent; candidate comparison rejects diagonals and parallelograms.
                b = round(math.dist(second, ordered[2]) * UNITS_PER_INCH)
                data.update(Shape="Square" if a == b else "Rectangle",
                            PartWidth=display_measurement(a), PartLength=display_measurement(b))
                shapes = (data["Shape"],)
            else:
                b = round(math.dist(first, ordered[2]) * UNITS_PER_INCH)
                c = round(math.dist(second, ordered[2]) * UNITS_PER_INCH)
                data.update(SideA=display_measurement(a), SideB=display_measurement(b),
                            SideC=display_measurement(c))
                original_shape = values.get("Shape")
                shapes = tuple(dict.fromkeys((original_shape, "Right Triangle", "Isosceles Triangle")))
            for shape in shapes:
                if shape not in SHAPES:
                    continue
                data["Shape"] = shape
                try:
                    part = parse_part(data, {"PartColor": (data["PartColor"],)})
                except FieldError:
                    continue
                placement = {"X": x, "Y": y, "Rotation": rotation, "Mirrored": mirrored}
                actual = placed_shape(part, placement)
                tolerance = max(1e-10, polygon.length * 1e-6)
                if actual.symmetric_difference(polygon).area <= tolerance:
                    distance = min((rotation - preferred_rotation) % 360, (preferred_rotation - rotation) % 360)
                    candidates.append(((shape != values.get("Shape"), mirrored != preferred_mirror, distance),
                                       part, placement))
    if not candidates:
        raise FieldError("Database", "BlockPart", detail=(
            "The transformed part cannot be represented as a supported rectangle or triangle "
            "with whole-degree rotation. Use proportional resizing or edit the template."))
    _, part, placement = min(candidates, key=lambda candidate: candidate[0])
    return part, placement


def cutting_shape(part, scale, allowance):
    """Mitred corners provide the intersection of parallel seam-offset edges."""
    return finished_shape(part, scale).buffer(
        allowance / UNITS_PER_INCH, join_style="mitre", mitre_limit=1e6, quad_segs=64)


def validate_layout(block, parts, placements):
    scale = float(Decimal(block["Scale"]) / 100)
    width = block["FinishedWidth"] / UNITS_PER_INCH * scale
    length = block["FinishedLength"] / UNITS_PER_INCH * scale
    target = box(0, 0, width, length)
    expected = {(part["ID"], index) for part in parts for index in range(1, part["NumberInBlock"] + 1)}
    actual = {(item["BlockPartID"], item["Instance"]) for item in placements}
    if not expected or actual != expected or len(actual) != len(placements):
        return ["Each required part instance must have exactly one placement."]
    lookup = {part["ID"]: part for part in parts}
    base_geometries = [
        placed_shape(lookup[p["BlockPartID"]], p, scale)
        for p in placements if not lookup[p["BlockPartID"]]["Applique"]
    ]
    applique_geometries = [
        placed_shape(lookup[p["BlockPartID"]], p, scale)
        for p in placements if lookup[p["BlockPartID"]]["Applique"]
    ]
    union = unary_union(base_geometries) if base_geometries else Polygon()
    # Triangle-side rounding is in unscaled inches, so scale its area tolerance too.
    tolerance = max(1e-10, target.length * 5e-7 * scale)
    issues = []
    if sum(g.area for g in base_geometries) - union.area > tolerance:
        issues.append("Parts overlap.")
    if union.difference(target).area > tolerance:
        issues.append("Parts extend outside the block.")
    if target.difference(union).area > tolerance:
        issues.append("Parts do not completely cover the block.")
    if any(geometry.difference(union).area > tolerance for geometry in applique_geometries):
        issues.append("Applique parts must be completely supported by base parts.")
    return issues
