"""Finished block geometry and uniform cutting offsets, independent of the UI."""

import math
import json
import re
from decimal import Decimal, InvalidOperation
from itertools import combinations, permutations

from shapely import affinity, make_valid
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import nearest_points, polylabel, split, unary_union

from .model import (COLOR_VALUES, MAX_INCHES, Field, FieldError, UNITS_PER_INCH, display_measurement,
                    measurement, validate_fields)

SHAPES = ("Rectangle", "Square", "Parallelogram", "Rhomboid", "Trapezoid", "Custom Quadrilateral",
          "Right Triangle", "Isosceles Triangle", "Equilateral Triangle",
          "Circle", "Semicircle", "Quarter Circle", "Curved Corner", "Custom Triangle")
COLORS = ("Red", "Yellow", "Blue", "Green", "Orange", "Purple", "Black", "White", "Gray")


def part_display_color(name):
    """Use a safe shared drawing color for names outside the built-in palette."""
    return name.lower() if name in COLORS else "#b8b8b8"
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
    Field("SlantOffset", width=8),
)
PART_ENTRY_FIELDS = (
    *(next(field for field in PART_FIELDS if field.name == name) for name in (
        "PartName", "Shape", "NumberInBlock", "PartColor", "MinimumColorValue", "MaximumColorValue")),
    Field("DimensionEntry", "choice", choices=("Side Dimensions", "Bounding Box"), default="Side Dimensions"),
    *(next(field for field in PART_FIELDS if field.name == name) for name in ("PartWidth", "PartLength")),
    Field("BoundingWidth", width=8), Field("BoundingHeight", width=8),
    *(next(field for field in PART_FIELDS if field.name == name) for name in (
        "Diameter", "SideA", "SideB", "SideC", "Applique", "SlantOffset")),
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
    values = {"SlantOffset": "", **values, "Applique": values.get("Applique", "No")}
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
    required = (("PartWidth", "PartLength", "Diameter") if shape == "Curved Corner"
                else ("PartWidth", "PartLength", "SlantOffset") if shape in ("Parallelogram", "Rhomboid")
                else ("PartWidth", "PartLength") if shape in ("Rectangle", "Square", "Trapezoid", "Custom Quadrilateral")
                else ("SideA", "SideB", "SideC") if "Triangle" in shape else ("Diameter",))
    for name in ("PartWidth", "PartLength", "SideA", "SideB", "SideC", "Diameter", "SlantOffset"):
        if name in required:
            if name == "SlantOffset" and re.fullmatch(r"0+(?:\.0{1,6})?", clean[name]):
                raise FieldError("Choice", name, reason="parallelogram_zero_offset")
            clean[name] = measurement(clean[name], name)
        elif clean[name]:
            raise FieldError("Choice", name)
        else:
            clean[name] = None
    if shape == "Square" and clean["PartWidth"] != clean["PartLength"]:
        raise FieldError("Choice", "PartWidth")
    if shape == "Curved Corner" and (
            2 * clean["PartWidth"] < clean["Diameter"] or 2 * clean["PartLength"] < clean["Diameter"]):
        raise FieldError("Choice", "Diameter")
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
    if shape not in SHAPES or shape == "Custom Triangle":
        raise FieldError("Choice", "Shape")
    width = measurement(values.get("BoundingWidth", ""), "BoundingWidth")
    height_text = values.get("BoundingHeight", "")
    expected_height = equilateral_height(width) if shape == "Equilateral Triangle" else None
    if expected_height is not None and expected_height <= 0:
        raise FieldError("Measurement", "BoundingWidth")
    height = (expected_height if expected_height is not None and not height_text.strip() else
              width if shape == "Circle" and not height_text.strip() else
              measurement(height_text, "BoundingHeight"))
    dimensions = {name: "" for name in ("PartWidth", "PartLength", "SideA", "SideB", "SideC", "Diameter",
                                         "SlantOffset")}
    if shape in ("Rectangle", "Square", "Trapezoid", "Custom Quadrilateral"):
        if shape in ("Trapezoid", "Custom Quadrilateral"):
            raise FieldError("Choice", "Shape")
        if shape == "Square" and width != height:
            raise FieldError("Choice", "BoundingHeight")
        dimensions.update(PartWidth=display_measurement(width), PartLength=display_measurement(height))
    elif shape in ("Parallelogram", "Rhomboid"):
        offset_text = values.get("SlantOffset", "")
        if re.fullmatch(r"0+(?:\.0{1,6})?", offset_text.strip()):
            raise FieldError("Choice", "SlantOffset", reason="parallelogram_zero_offset")
        offset = measurement(offset_text, "SlantOffset")
        if offset >= width:
            raise FieldError("Choice", "SlantOffset", reason="parallelogram_box_offset")
        dimensions.update(PartWidth=display_measurement(width - offset),
                          PartLength=display_measurement(height), SlantOffset=display_measurement(offset))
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
    elif shape in ("Circle", "Semicircle", "Quarter Circle"):
        if ((shape in ("Circle", "Quarter Circle") and width != height)
                or (shape == "Semicircle" and width != 2 * height)):
            raise FieldError("Choice", "BoundingHeight")
        dimensions["Diameter"] = display_measurement(width * 2 if shape == "Quarter Circle" else width)
    elif shape == "Curved Corner":
        dimensions.update(PartWidth=display_measurement(width), PartLength=display_measurement(height),
                          Diameter=values.get("Diameter", ""))
    else:
        raise FieldError("Choice", "DimensionEntry")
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
    if shape in ("Trapezoid", "Custom Quadrilateral"):
        return Polygon([(x * unit, y * unit) for x, y in quadrilateral_vertices(part)])
    if shape in ("Rectangle", "Square"):
        if part.get("Vertices") is not None:
            return Polygon([(x * unit, y * unit) for x, y in rectangle_vertices(part)])
        return box(0, 0, part["PartWidth"] * unit, part["PartLength"] * unit)
    if shape in ("Parallelogram", "Rhomboid"):
        if part.get("Vertices") is not None:
            return Polygon([(x * unit, y * unit) for x, y in parallelogram_vertices(part)])
        base, height, offset = (part[name] * unit for name in ("PartWidth", "PartLength", "SlantOffset"))
        return Polygon(((0, 0), (base, 0), (base + offset, height), (offset, height)))
    if shape == "Custom Triangle":
        return Polygon([(x * unit, y * unit) for x, y in custom_triangle_vertices(part)])
    if "Triangle" in shape:
        a, b, c = (part[name] * unit for name in ("SideA", "SideB", "SideC"))
        x = (a * a + b * b - c * c) / (2 * a)
        return Polygon(((0, 0), (a, 0), (x, math.sqrt(max(0, b * b - x * x)))))
    radius = part["Diameter"] * unit / 2
    if shape == "Quarter Circle":
        return Point(0, 0).buffer(radius, quad_segs=64).intersection(box(0, 0, radius, radius))
    if shape == "Curved Corner":
        return box(0, 0, part["PartWidth"] * unit, part["PartLength"] * unit).difference(
            Point(0, 0).buffer(radius, quad_segs=64))
    circle = Point(radius, radius).buffer(radius, quad_segs=64)
    if shape == "Circle":
        return circle
    if shape == "Semicircle":
        return circle.intersection(box(0, radius, 2 * radius, 2 * radius))
    raise FieldError("Choice", "Shape")


def custom_triangle_vertices(part):
    try:
        vertices = json.loads(part["Vertices"])
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise FieldError("Database", "BlockPart", detail="Custom triangle vertices are missing or invalid.") from error
    if (not isinstance(vertices, list) or len(vertices) != 3 or
            any(not isinstance(point, list) or len(point) != 2 or
                any(type(value) is not int or not 0 <= value <= MAX_INCHES * UNITS_PER_INCH
                    for value in point) for point in vertices)):
        raise FieldError("Database", "BlockPart", detail="Custom triangle vertices are invalid.")
    if min(point[0] for point in vertices) != 0 or min(point[1] for point in vertices) != 0:
        raise FieldError("Database", "BlockPart", detail="Custom triangle vertices must have a zero-based origin.")
    polygon = Polygon(vertices)
    if not polygon.is_valid or polygon.area <= 0:
        raise FieldError("Database", "BlockPart", detail="Custom triangle vertices must form a triangle.")
    sides = [round(math.dist(vertices[a], vertices[b])) for a, b in ((0, 1), (0, 2), (1, 2))]
    if any(part.get(name) != side for name, side in zip(("SideA", "SideB", "SideC"), sides)):
        raise FieldError("Database", "BlockPart", detail="Custom triangle side lengths do not match its vertices.")
    return vertices


def custom_triangle(region, color, name="Seam triangle"):
    vertices = triangle_vertices(region)
    left = min(point[0] for point in vertices)
    top = min(point[1] for point in vertices)
    normalized = [[x - left, y - top] for x, y in vertices]
    distances = [round(math.dist(normalized[a], normalized[b])) for a, b in ((0, 1), (0, 2), (1, 2))]
    values = {field.name: "" for field in PART_FIELDS}
    values.update(PartName=name, PartColor=color, Shape="Custom Triangle", NumberInBlock="1", Applique="No",
                  **{field: display_measurement(size) for field, size in zip(("SideA", "SideB", "SideC"), distances)})
    part = parse_part(values, {"PartColor": (color,)})
    part["Vertices"] = json.dumps(normalized, separators=(",", ":"))
    custom_triangle_vertices(part)
    return part, {"X": left, "Y": top, "Rotation": 0, "Mirrored": False, "Instance": 1}


def rounded_length(squared):
    root = math.isqrt(squared)
    return root + (squared - root * root > root)


def rectangle_vertices(part):
    try:
        vertices = json.loads(part["Vertices"])
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise FieldError("Database", "BlockPart", detail="Rectangle vertices are missing or invalid.") from error
    if (not isinstance(vertices, list) or len(vertices) != 4 or
            any(not isinstance(point, list) or len(point) != 2 or
                any(type(value) is not int or not 0 <= value <= MAX_INCHES * UNITS_PER_INCH
                    for value in point) for point in vertices)):
        raise FieldError("Database", "BlockPart", detail="Rectangle vertices are invalid.")
    if min(point[0] for point in vertices) != 0 or min(point[1] for point in vertices) != 0:
        raise FieldError("Database", "BlockPart", detail="Rectangle vertices must have a zero-based origin.")
    edges = [(vertices[(i + 1) % 4][0] - vertices[i][0],
              vertices[(i + 1) % 4][1] - vertices[i][1]) for i in range(4)]
    if (not Polygon(vertices).is_valid or any(x == y == 0 for x, y in edges)
            or any(edges[i][0] + edges[(i + 2) % 4][0] or edges[i][1] + edges[(i + 2) % 4][1]
                   for i in (0, 1))
            or edges[0][0] * edges[1][0] + edges[0][1] * edges[1][1] != 0):
        raise FieldError("Database", "BlockPart", detail="The selected area is not a rectangle.")
    squared = [x * x + y * y for x, y in edges[:2]]
    expected_shape = "Square" if squared[0] == squared[1] else "Rectangle"
    if (part["Shape"] != expected_shape or part["PartWidth"] != rounded_length(squared[0])
            or part["PartLength"] != rounded_length(squared[1])):
        raise FieldError("Database", "BlockPart", detail="Rectangle dimensions do not match its vertices.")
    return vertices


def rectangular_part(region, color, name="Seam part"):
    vertices = region_vertices(region, 4)
    left, top = min(x for x, _ in vertices), min(y for _, y in vertices)
    normalized = [[x - left, y - top] for x, y in vertices]
    vectors = [(normalized[(i + 1) % 4][0] - normalized[i][0],
                normalized[(i + 1) % 4][1] - normalized[i][1]) for i in range(4)]
    squared = [x * x + y * y for x, y in vectors[:2]]
    values = {field.name: "" for field in PART_FIELDS}
    values.update(PartName=name, PartColor=color, Shape="Square" if squared[0] == squared[1] else "Rectangle",
                  NumberInBlock="1", Applique="No",
                  PartWidth=display_measurement(rounded_length(squared[0])),
                  PartLength=display_measurement(rounded_length(squared[1])))
    part = parse_part(values, {"PartColor": (color,)})
    part["Vertices"] = json.dumps(normalized, separators=(",", ":"))
    rectangle_vertices(part)
    if all(x == 0 or y == 0 for x, y in vectors):
        part["PartWidth"] = max(x for x, _ in normalized)
        part["PartLength"] = max(y for _, y in normalized)
        part["Vertices"] = None
    return part, {"X": left, "Y": top, "Rotation": 0, "Mirrored": False, "Instance": 1}


def parallelogram_metrics(vertices):
    edges = [(vertices[(i + 1) % 4][0] - vertices[i][0],
              vertices[(i + 1) % 4][1] - vertices[i][1]) for i in range(4)]
    if (any(x == y == 0 for x, y in edges)
            or any(edges[i][0] + edges[(i + 2) % 4][0] or edges[i][1] + edges[(i + 2) % 4][1]
                   for i in (0, 1))):
        raise FieldError("Database", "BlockPart", detail="The selected area is not a parallelogram.")
    squared = [x * x + y * y for x, y in edges[:2]]
    dot = edges[0][0] * edges[1][0] + edges[0][1] * edges[1][1]
    cross = edges[0][0] * edges[1][1] - edges[0][1] * edges[1][0]
    if cross == 0 or dot == 0:
        raise FieldError("Database", "BlockPart", detail="The selected area is not an oblique parallelogram.")
    base_squared = max(squared)
    base = rounded_length(base_squared)
    if squared[0] >= squared[1]:
        base_vector, side_vector = edges[0], edges[1]
    else:
        base_vector, side_vector = edges[1], edges[0]
    projection = abs(base_vector[0] * side_vector[0] + base_vector[1] * side_vector[1])
    height_cross = abs(base_vector[0] * side_vector[1] - base_vector[1] * side_vector[0])
    height = (height_cross + base // 2) // base
    offset = (projection + base // 2) // base
    shape = "Parallelogram" if squared[0] == squared[1] else "Rhomboid"
    return shape, base, height, offset


def parallelogram_vertices(part):
    try:
        vertices = json.loads(part["Vertices"])
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise FieldError("Database", "BlockPart", detail="Parallelogram vertices are missing or invalid.") from error
    if (not isinstance(vertices, list) or len(vertices) != 4 or
            any(not isinstance(point, list) or len(point) != 2 or
                any(type(value) is not int or not 0 <= value <= MAX_INCHES * UNITS_PER_INCH
                    for value in point) for point in vertices)):
        raise FieldError("Database", "BlockPart", detail="Parallelogram vertices are invalid.")
    if min(point[0] for point in vertices) != 0 or min(point[1] for point in vertices) != 0:
        raise FieldError("Database", "BlockPart", detail="Parallelogram vertices must have a zero-based origin.")
    polygon = Polygon(vertices)
    if not polygon.is_valid or polygon.area <= 0 or not polygon.equals(polygon.convex_hull):
        raise FieldError("Database", "BlockPart", detail="The selected area is not a parallelogram.")
    shape, base, height, offset = parallelogram_metrics(vertices)
    if (part["Shape"] != shape or part["PartWidth"] != base or part["PartLength"] != height
            or part["SlantOffset"] != offset):
        raise FieldError("Database", "BlockPart", detail="Parallelogram dimensions do not match its vertices.")
    return vertices


def parallelogram_part(region, color, name="Seam part"):
    vertices = region_vertices(region, 4)
    shape, base, height, offset = parallelogram_metrics(vertices)
    left, top = min(x for x, _ in vertices), min(y for _, y in vertices)
    normalized = [[x - left, y - top] for x, y in vertices]
    values = {field.name: "" for field in PART_FIELDS}
    values.update(PartName=name, PartColor=color, Shape=shape, NumberInBlock="1", Applique="No",
                  PartWidth=display_measurement(base), PartLength=display_measurement(height),
                  SlantOffset=display_measurement(offset))
    part = parse_part(values, {"PartColor": (color,)})
    part["Vertices"] = json.dumps(normalized, separators=(",", ":"))
    parallelogram_vertices(part)
    return part, {"X": left, "Y": top, "Rotation": 0, "Mirrored": False, "Instance": 1}


def quadrilateral_vertices(part):
    try:
        vertices = json.loads(part["Vertices"])
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise FieldError("Database", "BlockPart", detail="Quadrilateral vertices are missing or invalid.") from error
    if (not isinstance(vertices, list) or len(vertices) != 4 or
            any(not isinstance(point, list) or len(point) != 2 or
                any(type(value) is not int or not 0 <= value <= MAX_INCHES * UNITS_PER_INCH
                    for value in point) for point in vertices)):
        raise FieldError("Database", "BlockPart", detail="Quadrilateral vertices are invalid.")
    if min(x for x, _ in vertices) != 0 or min(y for _, y in vertices) != 0:
        raise FieldError("Database", "BlockPart", detail="Quadrilateral vertices must have a zero-based origin.")
    polygon = Polygon(vertices)
    edges = [(vertices[(i + 1) % 4][0] - vertices[i][0],
              vertices[(i + 1) % 4][1] - vertices[i][1]) for i in range(4)]
    parallel = [edges[i][0] * edges[i + 2][1] == edges[i][1] * edges[i + 2][0] for i in (0, 1)]
    if (not polygon.is_valid or polygon.area <= 0 or any(x == y == 0 for x, y in edges)
            or any(edges[i][0] * edges[(i + 1) % 4][1] == edges[i][1] * edges[(i + 1) % 4][0]
                   for i in range(4))):
        raise FieldError("Database", "BlockPart", detail="The selected area is not a valid quadrilateral.")
    trapezoid = polygon.equals(polygon.convex_hull) and sum(parallel) == 1
    if (part["Shape"] == "Trapezoid") != trapezoid:
        raise FieldError("Database", "BlockPart", detail="Quadrilateral shape does not match its vertices.")
    if (part["PartWidth"] != max(x for x, _ in vertices)
            or part["PartLength"] != max(y for _, y in vertices)):
        raise FieldError("Database", "BlockPart", detail="Quadrilateral dimensions do not match its vertices.")
    return vertices


def quadrilateral_part(region, color, name="Seam part"):
    vertices = region_vertices(region, 4)
    left, top = min(x for x, _ in vertices), min(y for _, y in vertices)
    normalized = [[x - left, y - top] for x, y in vertices]
    values = {field.name: "" for field in PART_FIELDS}
    edges = [(normalized[(i + 1) % 4][0] - normalized[i][0],
              normalized[(i + 1) % 4][1] - normalized[i][1]) for i in range(4)]
    parallel = sum(edges[i][0] * edges[i + 2][1] == edges[i][1] * edges[i + 2][0] for i in (0, 1))
    polygon = Polygon(vertices)
    shape = "Trapezoid" if parallel == 1 and polygon.equals(polygon.convex_hull) else "Custom Quadrilateral"
    values.update(PartName=name, PartColor=color, Shape=shape, NumberInBlock="1", Applique="No",
                  PartWidth=display_measurement(max(x for x, _ in normalized)),
                  PartLength=display_measurement(max(y for _, y in normalized)))
    part = parse_part(values, {"PartColor": (color,)})
    part["Vertices"] = json.dumps(normalized, separators=(",", ":"))
    quadrilateral_vertices(part)
    return part, {"X": left, "Y": top, "Rotation": 0, "Mirrored": False, "Instance": 1}


def gap_part(region, color, name="Seam part"):
    vertices = region_vertices(region)
    if len(vertices) == 3:
        return custom_triangle(region, color, name)
    if len(vertices) == 4:
        try:
            return rectangular_part(region, color, name)
        except FieldError:
            try:
                return parallelogram_part(region, color, name)
            except FieldError:
                return quadrilateral_part(region, color, name)
    raise FieldError("Choice", "Draw Seam", reason="seam_geometry", detail=(
        "Select a triangle or four-sided area."))


def placed_shape(part, placement, scale=1):
    geom = finished_shape(part, scale)
    if placement["Mirrored"]:
        geom = affinity.scale(geom, xfact=-1, yfact=1, origin=(0, 0))
    geom = affinity.rotate(geom, placement["Rotation"], origin=(0, 0))
    minx, miny, _, _ = geom.bounds
    return affinity.translate(geom, xoff=placement["X"] / UNITS_PER_INCH * scale - minx,
                              yoff=placement["Y"] / UNITS_PER_INCH * scale - miny)


def precision_sliver(region):
    """Identify sub-unit remnants left by rounding shared boundaries."""
    return region.area <= region.length * 0.5 and region.minimum_clearance < 1


def empty_regions(block, parts, placements):
    """Return empty base regions in unscaled millionths of an inch."""
    target = box(0, 0, block["FinishedWidth"], block["FinishedLength"])
    lookup = {part["ID"]: part for part in parts}
    positioned = [(lookup[p["BlockPartID"]], placed_shape(lookup[p["BlockPartID"]], p, UNITS_PER_INCH))
                  for p in placements if p["X"] < block["FinishedWidth"] + SKETCH_TRAY_GAP]
    bases = [geometry for part, geometry in positioned if not part["Applique"]]
    base_union = unary_union(bases)
    tolerance_area = max(100, target.length * 0.5)
    if (base_union.difference(target).area > tolerance_area
            or sum(g.area for g in bases) - base_union.area > tolerance_area):
        raise FieldError("Choice", "Draw Seam", reason="seam_geometry", detail=(
            "Existing base pieces must be inside the block and must not overlap."))
    filled = unary_union([geometry for _, geometry in positioned])
    empty = target.difference(filled)
    regions = [empty] if empty.geom_type == "Polygon" else list(empty.geoms)
    return [region for region in regions if not region.is_empty and region.geom_type == "Polygon"
            and not precision_sliver(region)]


def uncovered_gaps(block, parts, placements, minimum_diameter):
    """Find uncovered base areas wider than the finished-size diameter threshold."""
    scale = float(Decimal(block["Scale"]) / 100)
    target = box(0, 0, block["FinishedWidth"], block["FinishedLength"])
    lookup = {part["ID"]: part for part in parts}
    bases = [placed_shape(lookup[p["BlockPartID"]], p, UNITS_PER_INCH)
             for p in placements if not lookup[p["BlockPartID"]]["Applique"]
             and p["X"] < block["FinishedWidth"] + SKETCH_TRAY_GAP]
    uncovered = target.difference(unary_union(bases))
    regions = [uncovered] if uncovered.geom_type == "Polygon" else list(uncovered.geoms)
    radius = minimum_diameter / (2 * scale)
    result = []
    for region in regions:
        if region.geom_type != "Polygon" or region.is_empty:
            continue
        left, top, right, bottom = region.bounds
        if min(right - left, bottom - top) <= 2 * radius:
            continue
        inner = region.buffer(-radius, quad_segs=64)
        if inner.is_empty:
            continue
        components = [inner] if inner.geom_type == "Polygon" else inner.geoms
        boundary = region.boundary
        if any(component.representative_point().distance(boundary) > radius for component in components):
            result.append(region)
            continue
        # Offset curves are polygonal approximations near concave corners.
        # Confirm borderline cases against the actual boundary.
        point = polylabel(region, tolerance=0.001)
        if point.distance(boundary) > radius:
            result.append(region)
    return result


def seam_boundary_corners(regions):
    """Return real boundary corners, excluding the facets used to approximate arcs."""
    corners = set()
    for region in regions:
        for ring in (region.exterior, *region.interiors):
            coordinates = list(ring.coords)[:-1]
            for index, vertex in enumerate(coordinates):
                previous, following = coordinates[index - 1], coordinates[(index + 1) % len(coordinates)]
                incoming = (vertex[0] - previous[0], vertex[1] - previous[1])
                outgoing = (following[0] - vertex[0], following[1] - vertex[1])
                angle = abs(math.atan2(incoming[0] * outgoing[1] - incoming[1] * outgoing[0],
                                       incoming[0] * outgoing[0] + incoming[1] * outgoing[1]))
                if angle > math.radians(5):
                    corners.add(vertex)
    return sorted(corners)


def snap_seam_endpoint(block, parts, placements, point, grid_step, tolerance, *, corner_targets=None):
    """Snap a seam endpoint to a nearby empty-region boundary, otherwise to the grid."""
    point_geometry = Point(point)
    nearest = []
    regions = empty_regions(block, parts, placements)
    for region in regions:
        boundary_point = nearest_points(point_geometry, region.boundary)[1]
        nearest.append((point_geometry.distance(boundary_point), boundary_point.x, boundary_point.y))
    corners = [(point_geometry.distance(Point(vertex)), *vertex) for vertex in
               (seam_boundary_corners(regions) if corner_targets is None else corner_targets)]
    corner = min(corners, default=None)
    if corner is not None and corner[0] <= max(0, tolerance) + 1e-6:
        return corner[1], corner[2]
    if nearest:
        distance, x, y = min(nearest)
        if distance <= max(0, tolerance):
            return round(x), round(y)
    step = max(1, int(grid_step))
    return tuple(round(value / step) * step for value in point)


def split_seam_region(region, start, end, tolerance):
    """Return a valid split of this region, or None when the seam cannot divide it."""
    endpoints = [nearest_points(Point(point), region.boundary)[1] for point in (start, end)]
    distances = [Point(point).distance(endpoint) for point, endpoint in zip((start, end), endpoints)]
    if max(distances) > tolerance:
        return None
    line = LineString(endpoints)
    if line.length <= 1 or not region.buffer(0.01).covers(line):
        return None
    dx = (endpoints[1].x - endpoints[0].x) / line.length
    dy = (endpoints[1].y - endpoints[0].y) / line.length
    # Keep the exact boundary endpoints as vertices so extension cannot miss a corner.
    extended = LineString(((endpoints[0].x - dx * 0.1, endpoints[0].y - dy * 0.1),
                           endpoints[0], endpoints[1],
                           (endpoints[1].x + dx * 0.1, endpoints[1].y + dy * 0.1)))
    result = split(region, extended)
    if len(result.geoms) == 2 and not any(precision_sliver(piece) for piece in result.geoms):
        return sum(distances), endpoints, list(result.geoms)
    return None


def seam_corner_targets(block, parts, placements, start):
    """Return corners that can form a seam from start without crossing an existing part."""
    regions = empty_regions(block, parts, placements)
    return [corner for corner in seam_boundary_corners(regions)
            if any(split_seam_region(region, start, corner, 0.001) is not None for region in regions)]


def split_empty_region(block, parts, placements, start, end, tolerance):
    """Split one empty region with a seam, using unscaled millionths of an inch."""
    options = []
    for region in empty_regions(block, parts, placements):
        option = split_seam_region(region, start, end, tolerance)
        if option is not None:
            options.append(option)
    if not options:
        raise FieldError("Choice", "Draw Seam", reason="seam_geometry", detail=(
            "Draw the seam between two boundary points of the same empty area without crossing a part."))
    _, endpoints, regions = min(options, key=lambda option: option[0])
    return tuple((point.x, point.y) for point in endpoints), regions


def connected_seam_region(region, points, complete=False):
    """Validate a connected path inside one region and optionally split it."""
    if len(points) < 2:
        return None
    line = LineString(points)
    if (line.length <= 1 or not line.is_simple
            or any(math.dist(a, b) <= 1 for a, b in zip(points, points[1:]))
            or not line.relate_pattern(region, "TFF**F***")
            or Point(points[0]).distance(region.boundary) > 0.001
            or any(not region.contains(Point(point)) for point in points[1:-1])):
        return None
    if not complete:
        return [] if region.contains(Point(points[-1])) else None
    if Point(points[-1]).distance(region.boundary) > 0.001:
        return None
    start, second, before_end, end = points[0], points[1], points[-2], points[-1]
    start_length, end_length = math.dist(start, second), math.dist(before_end, end)
    extended = LineString([
        (start[0] + (start[0] - second[0]) / start_length * 0.1,
         start[1] + (start[1] - second[1]) / start_length * 0.1),
        *points,
        (end[0] + (end[0] - before_end[0]) / end_length * 0.1,
         end[1] + (end[1] - before_end[1]) / end_length * 0.1),
    ])
    result = split(region, extended)
    if len(result.geoms) != 2 or any(precision_sliver(piece) for piece in result.geoms):
        return None
    return list(result.geoms)


def connected_seam_targets(regions, points):
    """Find boundary corners that complete the current connected path."""
    return [corner for corner in seam_boundary_corners(regions)
            if any(connected_seam_region(region, [*points, corner], complete=True) is not None
                   for region in regions)]


def region_vertices(region, count=None):
    """Return representable integer vertices for a straight-sided region."""
    if region.geom_type != "Polygon" or region.is_empty or region.interiors:
        raise FieldError("Choice", "Draw Seam", reason="seam_geometry",
                         detail="Select a straight-sided empty area without holes.")
    simplified = region.simplify(0.001, preserve_topology=True)
    coordinates = list(simplified.exterior.coords)[:-1]
    rounded = [(round(x), round(y)) for x, y in coordinates]
    polygon = Polygon(rounded)
    if not polygon.is_valid:
        repaired = make_valid(polygon)
        polygons = ([repaired] if repaired.geom_type == "Polygon" else
                    [item for item in repaired.geoms if item.geom_type == "Polygon"]
                    if repaired.geom_type == "GeometryCollection" else [])
        if len(polygons) == 1:
            polygon = polygons[0]
    # Each coordinate moves at most half a stored unit; bound the resulting
    # area change by the perimeter swept by that displacement.
    displacement = math.sqrt(0.5) + 0.001
    if (not polygon.is_valid or polygon.area <= 0 or polygon.interiors
            or any(x != round(x) or y != round(y) for x, y in polygon.exterior.coords)
            or polygon.symmetric_difference(region).area > region.length * displacement + 2):
        raise FieldError("Choice", "Draw Seam", reason="seam_geometry",
                         detail="The selected area is too small or irregular to save as a part. "
                                "Try a different seam or select another area.")
    polygon = polygon.simplify(0, preserve_topology=True)
    vertices = [(round(x), round(y)) for x, y in list(polygon.exterior.coords)[:-1]]
    if count is not None and len(vertices) != count:
        raise FieldError("Choice", "Draw Seam", reason="seam_geometry",
                         detail=f"The selected area must have {count} sides.")
    return vertices


def triangle_vertices(region):
    """Return exact integer vertices for a triangular region."""
    return region_vertices(region, 3)


def circular_design(width, height, diameter, left, top, shape, circle_color, background_color):
    """Create sewable fixed pieces for a circular design box, in unscaled units."""
    if (shape not in ("Circle", "Semicircle") or any(type(v) is not int for v in
            (width, height, diameter, left, top)) or width <= 0 or height <= 0
            or diameter <= 0 or diameter % 2 or left < 0 or top < 0):
        raise FieldError("Database", "Block Sketch", detail=(
            "Enter positive dimensions and nonnegative positions. Diameter must have an exact half "
            "to the nearest millionth of an inch."))
    radius = diameter // 2
    curved_height = diameter if shape == "Circle" else radius
    if left + diameter > width or top + curved_height > height:
        raise FieldError("Database", "Block Sketch", detail="The curved shape must fit inside the design box.")
    cx, cy = left + radius, top + radius
    quadrants = (
        (0, 0, cx, cy, 180, True),
        (cx, 0, width - cx, cy, 270, True),
        (0, cy, cx, height - cy, 90, shape == "Circle"),
        (cx, cy, width - cx, height - cy, 0, shape == "Circle"),
    )
    parts, placements = [], []

    def add(part_shape, name, color, w, h, x, y, angle):
        values = {field.name: "" for field in PART_FIELDS}
        values.update(PartName=name, Shape=part_shape, PartColor=color, NumberInBlock="1", Applique="No")
        if part_shape in ("Rectangle", "Curved Corner"):
            values["PartWidth"] = display_measurement(w)
            values["PartLength"] = display_measurement(h)
        if part_shape in ("Quarter Circle", "Curved Corner"):
            values["Diameter"] = display_measurement(diameter)
        parsed = parse_part(values, {"PartColor": (color,)})
        parsed["ID"] = len(parts) + 1
        parts.append(parsed)
        placements.append({"ID": len(placements) + 1, "BlockPartID": parsed["ID"], "Instance": 1,
                           "X": x, "Y": y, "Rotation": angle, "Mirrored": False})

    for x, y, w, h, angle, has_arc in quadrants:
        if not w or not h:
            continue
        if not has_arc:
            add("Rectangle", "Background", background_color, w, h, x, y, 0)
            continue
        source_w, source_h = (h, w) if angle in (90, 270) else (w, h)
        add("Curved Corner", "Curved background", background_color, source_w, source_h, x, y, angle)
        arc_x = cx - radius if x == 0 else cx
        arc_y = cy - radius if y == 0 else cy
        add("Quarter Circle", "Circle segment", circle_color, 0, 0, arc_x, arc_y, angle)
    return parts, placements


SKETCH_GRID_STEP = UNITS_PER_INCH // 8
SKETCH_TRAY_GAP = UNITS_PER_INCH // 4


def automatic_grid_step(parts):
    step = UNITS_PER_INCH
    for part in parts:
        left, bottom, right, top = finished_shape(part).bounds
        for dimension in (right - left, top - bottom):
            rounded = max(1, round(dimension * 8)) * SKETCH_GRID_STEP
            step = math.gcd(step, rounded)
    return max(SKETCH_GRID_STEP, step)


def placement_fits(block, parts, placements, placement):
    """Check a placement's geometry without changing its saved coordinates."""
    lookup = {part["ID"]: part for part in parts}
    part = lookup[placement["BlockPartID"]]
    scale = float(Decimal(block["Scale"]) / 100)
    factor = scale / UNITS_PER_INCH
    target = box(0, 0, block["FinishedWidth"] * factor, block["FinishedLength"] * factor)
    tolerance_area = max(1e-10, target.length * 5e-7 * scale)
    geometry = placed_shape(part, placement, scale)
    if geometry.difference(target).area > tolerance_area:
        return False
    others = [item for item in placements if item["ID"] != placement["ID"]]
    bases = [placed_shape(lookup[item["BlockPartID"]], item, scale)
             for item in others if not lookup[item["BlockPartID"]]["Applique"]]
    if part["Applique"]:
        return geometry.difference(unary_union(bases)).area <= tolerance_area
    return all(geometry.intersection(other).area <= tolerance_area for other in bases)


def align_placement(block, parts, placements, placement, x, y, grid_step, tolerance):
    """Snap a placement to nearby corners, edges or the grid; return None if invalid."""
    lookup = {part["ID"]: part for part in parts}
    part = lookup[placement["BlockPartID"]]
    scale = float(Decimal(block["Scale"]) / 100)
    factor = scale / UNITS_PER_INCH
    step = max(1, int(grid_step))
    others = [item for item in placements if item["ID"] != placement["ID"]]
    proposed = {**placement, "X": max(0, round(x)), "Y": max(0, round(y))}
    base_x = ((proposed["X"] + step // 2) // step) * step
    base_y = ((proposed["Y"] + step // 2) // step) * step
    moving = placed_shape(part, proposed, scale)
    edge_candidates = set()
    corner_candidates = set()
    part_corners = {}
    constraints = []
    combined_candidates = set()

    def add_offset(dx, dy):
        if math.hypot(dx, dy) <= max(0, tolerance) + 1e-12:
            edge_candidates.add((round(proposed["X"] + dx / factor),
                                 round(proposed["Y"] + dy / factor)))

    def straight_edges(geometry, shape):
        if shape == "Circle":
            return []
        points = list(geometry.exterior.coords)
        edges = list(zip(points, points[1:]))
        if shape == "Semicircle":
            return [max(edges, key=lambda edge: math.dist(*edge))]
        return edges

    def corners(geometry, shape):
        if shape == "Circle":
            return []
        points = list(geometry.exterior.coords)[:-1]
        if shape not in ("Semicircle", "Quarter Circle", "Curved Corner"):
            return points
        result = []
        # Buffered arcs have 64 segments per quadrant; do not treat their facets as corners.
        for index, point in enumerate(points):
            previous, following = points[index - 1], points[(index + 1) % len(points)]
            a = (point[0] - previous[0], point[1] - previous[1])
            b = (following[0] - point[0], following[1] - point[1])
            if abs(math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1])) > math.radians(5):
                result.append(point)
        return result

    moving_corners = corners(moving, part["Shape"])
    left, bottom, right, top = moving.bounds
    x_offsets = [value for value in (-left, block["FinishedWidth"] * factor - right)
                 if abs(value) <= max(0, tolerance) + 1e-12]
    y_offsets = [value for value in (-bottom, block["FinishedLength"] * factor - top)
                 if abs(value) <= max(0, tolerance) + 1e-12]
    # Block edges join the neighbor constraints; infinite extents always overlap the moving edge.
    constraints.extend(("block-x", 1, 0, dx, 0, 1, -math.inf, math.inf, 0) for dx in x_offsets)
    constraints.extend(("block-y", 0, 1, dy, 1, 0, -math.inf, math.inf, 0) for dy in y_offsets)
    for dx in x_offsets:
        edge_candidates.add((round(proposed["X"] + dx / factor), base_y))
    for dy in y_offsets:
        edge_candidates.add((base_x, round(proposed["Y"] + dy / factor)))
    for dx in x_offsets:
        for dy in y_offsets:
            add_offset(dx, dy)
            if math.hypot(dx, dy) <= max(0, tolerance) + 1e-12:
                corner_candidates.add((round(proposed["X"] + dx / factor),
                                       round(proposed["Y"] + dy / factor)))

    for other in others:
        other_part = lookup[other["BlockPartID"]]
        if other_part["Applique"]:
            continue
        other_geometry = placed_shape(other_part, other, scale)
        part_distance = moving.distance(other_geometry)
        if part_distance > max(0, tolerance):
            continue
        for first in moving_corners:
            for second in corners(other_geometry, other_part["Shape"]):
                dx, dy = second[0] - first[0], second[1] - first[1]
                if math.hypot(dx, dy) <= max(0, tolerance) + 1e-12:
                    candidate = (round(proposed["X"] + dx / factor), round(proposed["Y"] + dy / factor))
                    rank = (part_distance, math.hypot(dx, dy), other["ID"])
                    if candidate not in part_corners or rank < part_corners[candidate]:
                        part_corners[candidate] = rank
        if not moving.intersects(other_geometry):
            first, second = nearest_points(moving, other_geometry)
            add_offset(second.x - first.x, second.y - first.y)
        elif part["Shape"] == other_part["Shape"] == "Circle":
            first, second = moving.centroid, other_geometry.centroid
            dx, dy = first.x - second.x, first.y - second.y
            distance = math.hypot(dx, dy)
            if distance:
                radii = (part["Diameter"] + other_part["Diameter"]) * factor / 2
                add_offset(dx * (radii - distance) / distance, dy * (radii - distance) / distance)
        elif "Circle" in (part["Shape"], other_part["Shape"]):
            circle, surface = ((moving, other_geometry) if part["Shape"] == "Circle"
                               else (other_geometry, moving))
            center = circle.centroid
            if not surface.contains(center):
                nearest = nearest_points(center, surface.boundary)[1]
                dx, dy = center.x - nearest.x, center.y - nearest.y
                distance = math.hypot(dx, dy)
                if distance:
                    radius = (part if part["Shape"] == "Circle" else other_part)["Diameter"] * factor / 2
                    sign = 1 if part["Shape"] == "Circle" else -1
                    add_offset(sign * dx * (radius - distance) / distance,
                               sign * dy * (radius - distance) / distance)
        for (a, b) in straight_edges(moving, lookup[placement["BlockPartID"]]["Shape"]):
            length = math.dist(a, b)
            if not length:
                continue
            ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            nx, ny = -uy, ux
            for c, d in straight_edges(other_geometry, other_part["Shape"]):
                other_length = math.dist(c, d)
                if not other_length or abs((d[0] - c[0]) * ny - (d[1] - c[1]) * nx) > other_length * 1e-7:
                    continue
                first, last = sorted(((c[0] - a[0]) * ux + (c[1] - a[1]) * uy,
                                      (d[0] - a[0]) * ux + (d[1] - a[1]) * uy))
                offset = (c[0] - a[0]) * nx + (c[1] - a[1]) * ny
                if abs(offset) <= max(0, tolerance) + 1e-12 and last >= -tolerance and first <= length + tolerance:
                    constraints.append((other["ID"], nx, ny, offset, ux, uy, first, last, length))
                if last >= 0 and first <= length:
                    add_offset(offset * nx, offset * ny)

    for first, second in combinations(constraints, 2):
        owner1, nx1, ny1, offset1, ux1, uy1, start1, end1, length1 = first
        owner2, nx2, ny2, offset2, ux2, uy2, start2, end2, length2 = second
        determinant = nx1 * ny2 - ny1 * nx2
        if owner1 == owner2 or abs(determinant) < 1e-7:
            continue
        dx = (offset1 * ny2 - ny1 * offset2) / determinant
        dy = (nx1 * offset2 - offset1 * nx2) / determinant
        if math.hypot(dx, dy) > max(0, tolerance) + 1e-12:
            continue
        shift1, shift2 = dx * ux1 + dy * uy1, dx * ux2 + dy * uy2
        if end1 < shift1 or start1 > length1 + shift1 or end2 < shift2 or start2 > length2 + shift2:
            continue
        combined_candidates.add((round(proposed["X"] + dx / factor), round(proposed["Y"] + dy / factor)))

    def distance(item):
        return (item[0] - x) ** 2 + (item[1] - y) ** 2

    candidates = sorted(combined_candidates, key=lambda item: (distance(item), item))
    candidates += sorted(part_corners, key=lambda item: (*part_corners[item], distance(item), item))
    candidates += sorted(edge_candidates, key=lambda item: (item not in corner_candidates, distance(item), item))
    candidates.append((base_x, base_y))
    for cx, cy in candidates:
        if cx < 0 or cy < 0:
            continue
        candidate = {**proposed, "X": cx, "Y": cy}
        if placement_fits(block, parts, placements, candidate):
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
                # Candidate comparison rejects diagonals and unsupported quadrilaterals.
                b = round(math.dist(second, ordered[2]) * UNITS_PER_INCH)
                data.update(Shape="Square" if a == b else "Rectangle",
                            PartWidth=display_measurement(a), PartLength=display_measurement(b))
                rectangle = dict(data)
                dx, dy = ordered[2][0] - second[0], ordered[2][1] - second[1]
                angle = math.radians(rotation)
                local_x = dx * math.cos(angle) + dy * math.sin(angle)
                local_y = -dx * math.sin(angle) + dy * math.cos(angle)
                if mirrored:
                    local_x = -local_x
                offset, height = round(local_x * UNITS_PER_INCH), round(local_y * UNITS_PER_INCH)
                parallelogram = None
                if offset > 0 and height > 0:
                    slanted_side = rounded_length(offset * offset + height * height)
                    parallelogram_shape = "Parallelogram" if slanted_side == a else "Rhomboid"
                    parallelogram = {**data, "Shape": parallelogram_shape,
                                     "PartLength": display_measurement(height),
                                     "SlantOffset": display_measurement(offset)}
                variants = (rectangle, parallelogram) if parallelogram else (rectangle,)
            else:
                b = round(math.dist(first, ordered[2]) * UNITS_PER_INCH)
                c = round(math.dist(second, ordered[2]) * UNITS_PER_INCH)
                data.update(SideA=display_measurement(a), SideB=display_measurement(b),
                            SideC=display_measurement(c))
                original_shape = values.get("Shape")
                shapes = tuple(dict.fromkeys((original_shape, "Right Triangle", "Isosceles Triangle")))
                variants = tuple({**data, "Shape": shape} for shape in shapes)
            for variant in variants:
                shape = variant["Shape"]
                if shape not in SHAPES:
                    continue
                try:
                    part = parse_part(variant, {"PartColor": (variant["PartColor"],)})
                except FieldError:
                    continue
                placement = {"X": x, "Y": y, "Rotation": rotation, "Mirrored": mirrored}
                actual = placed_shape(part, placement)
                tolerance = max(1e-10, polygon.length * 1e-6)
                if actual.symmetric_difference(polygon).area <= tolerance:
                    distance = min((rotation - preferred_rotation) % 360, (preferred_rotation - rotation) % 360)
                    candidates.append(((shape != values.get("Shape"), mirrored != preferred_mirror, distance),
                                       part, placement))
    if not candidates and len(points) == 4:
        scaled = Polygon([(round(x * UNITS_PER_INCH), round(y * UNITS_PER_INCH))
                         for x, y in polygon.exterior.coords[:-1]])
        try:
            part, position = gap_part(scaled, values.get("PartColor", ""), values.get("PartName", "Seam part"))
            placement = {"X": position["X"], "Y": position["Y"],
                         "Rotation": 0, "Mirrored": False}
            actual = placed_shape(part, placement)
            if actual.symmetric_difference(polygon).area <= max(1e-10, polygon.length * 1e-6):
                return part, placement
        except FieldError:
            pass
    if not candidates:
        raise FieldError("Database", "BlockPart", detail=(
            "The transformed part cannot be represented as a supported straight-sided shape. "
            "Use proportional resizing or edit the template."))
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
