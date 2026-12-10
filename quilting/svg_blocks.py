"""Import a deliberately limited, assembled SVG block drawing."""

import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from shapely.geometry import Polygon, box

from .block_exchange import FORMAT, VERSION, MAX_FILE_BYTES, DIMENSIONS, validate_exchange
from .blocks import PART_FIELDS, fit_linear_polygon
from .model import FieldError, UNITS_PER_INCH, display_measurement


SVG = "{http://www.w3.org/2000/svg}"
NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
TOKEN = re.compile(rf"[A-Za-z]|{NUMBER}")
COLORS = {"red": "Red", "yellow": "Yellow", "blue": "Blue", "green": "Green",
          "orange": "Orange", "purple": "Purple", "black": "Black", "white": "White",
          "gray": "Gray", "grey": "Gray", "#ff0000": "Red", "#ffff00": "Yellow",
          "#0000ff": "Blue", "#008000": "Green", "#ffa500": "Orange", "#800080": "Purple",
          "#000000": "Black", "#ffffff": "White", "#808080": "Gray"}


def _error(detail):
    raise FieldError("Database", "SVG", detail=detail)


def _number(text, label):
    if not isinstance(text, str) or not re.fullmatch(NUMBER, text.strip()):
        _error(f"SVG {label} must be a number without a percentage or unit.")
    value = float(text)
    if not math.isfinite(value) or abs(value) > 1e9:
        _error(f"SVG {label} is outside the supported range.")
    return value


def _length(text, label):
    if not isinstance(text, str):
        _error(f"SVG needs an explicit {label} with units.")
    match = re.fullmatch(rf"\s*({NUMBER})\s*(in|cm|mm|pt|pc|px)?\s*", text)
    if not match:
        _error(f"SVG {label} must be in inches, cm, mm, pt, pc, or pixels.")
    value = _number(match.group(1), label)
    multiplier = {None: 1 / 96, "px": 1 / 96, "in": 1, "cm": 1 / 2.54,
                  "mm": 1 / 25.4, "pt": 1 / 72, "pc": 1 / 6}[match.group(2)]
    if value <= 0 or value * multiplier > 10000:
        _error(f"SVG {label} is outside the supported range.")
    return value * multiplier


def _list(text, label):
    tokens = re.findall(NUMBER, text or "")
    if re.sub(NUMBER, "", text or "").strip(" ,\t\r\n"):
        _error(f"SVG {label} contains unsupported values.")
    return [_number(token, label) for token in tokens]


def _path(text):
    tokens = TOKEN.findall(text or "")
    if TOKEN.sub("", text or "").strip(" ,\t\r\n"):
        _error("SVG path contains unsupported syntax.")
    points, command, index, current, closed = [], None, 0, (0.0, 0.0), False
    while index < len(tokens):
        token = tokens[index]
        if token.isalpha():
            command = token
            index += 1
            if not points and command not in "Mm":
                _error("An SVG path must begin with M.")
            if command in "Zz":
                closed = True
                if index != len(tokens):
                    _error("SVG paths may contain only one closed outline.")
                break
            if command not in "MmLlHhVv" or (command in "Mm" and points):
                _error("Only single closed SVG paths using M, L, H and V are supported.")
        if command is None or index >= len(tokens) or tokens[index].isalpha():
            _error("SVG path has missing coordinates.")
        relative = command.islower()
        if command in "Hh":
            x = _number(tokens[index], "path"); index += 1
            current = (current[0] + x if relative else x, current[1])
        elif command in "Vv":
            y = _number(tokens[index], "path"); index += 1
            current = (current[0], current[1] + y if relative else y)
        else:
            if index + 1 >= len(tokens) or tokens[index + 1].isalpha():
                _error("SVG path has missing coordinates.")
            x, y = _number(tokens[index], "path"), _number(tokens[index + 1], "path")
            index += 2
            current = (current[0] + x, current[1] + y) if relative else (x, y)
        points.append(current)
        if command == "M":
            command = "L"
        elif command == "m":
            command = "l"
    if not closed or len(points) < 3:
        _error("SVG paths must be closed and have at least three corners.")
    return points


def import_svg(content, filename, choices=None):
    if len(content) > MAX_FILE_BYTES:
        _error("SVG files must not exceed 5 MiB.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise FieldError("Database", "SVG", detail="SVG must be UTF-8 encoded.") from error
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        _error("SVG document type and entity declarations are not allowed.")
    if re.search(r"<\?(?!xml\s)", text, re.IGNORECASE):
        _error("SVG processing instructions are not supported.")
    try:
        root = ET.fromstring(text)
    except (ET.ParseError, ValueError, RecursionError) as error:
        raise FieldError("Database", "SVG", detail="The SVG is not well-formed XML.") from error
    if root.tag not in ("svg", SVG + "svg"):
        _error("The file must contain an SVG root element.")
    allowed_root = {"width", "height", "viewBox", "preserveAspectRatio", "version", "id"}
    if set(root.attrib) - allowed_root:
        _error(f"Unsupported SVG root attributes: {', '.join(sorted(set(root.attrib) - allowed_root))}.")
    width, height = _length(root.get("width"), "width"), _length(root.get("height"), "height")
    if root.get("viewBox"):
        view = _list(root.get("viewBox"), "viewBox")
        if len(view) != 4 or view[2] <= 0 or view[3] <= 0:
            _error("SVG viewBox must contain x, y, positive width and positive height.")
        minx, miny, vw, vh = view
    else:
        minx = miny = 0
        vw, vh = width * 96, height * 96
    sx, sy = width / vw, height / vh
    aspect = root.get("preserveAspectRatio", "xMidYMid meet")
    if aspect not in ("none", "xMidYMid meet") or (aspect != "none" and not math.isclose(sx, sy, rel_tol=1e-8)):
        _error("SVG viewport and viewBox must have the same aspect ratio, or specify preserveAspectRatio='none'.")

    block_name = Path(filename).stem[:120] or "Imported SVG"
    doc = {"format": FORMAT, "version": VERSION, "units": "inch",
           "block": {"BlockName": block_name, "Description": "Imported from SVG; review part colors and fabric rules.",
                     "FinishedWidth": display_measurement(round(width * UNITS_PER_INCH)),
                     "FinishedLength": display_measurement(round(height * UNITS_PER_INCH)),
                     "Scale": "100", "SeamAllowance": "1/4"},
           "rule": "Legacy", "parts": []}

    def visit(element, inherited="black", depth=0):
        if depth > 64:
            _error("SVG groups are nested too deeply.")
        tag = element.tag.removeprefix(SVG) if isinstance(element.tag, str) else ""
        if tag in ("title", "desc"):
            if list(element) or element.attrib:
                _error(f"SVG {tag} must contain only text.")
            return
        common = {"id", "fill", "stroke", "stroke-width"}
        attributes = {"g": set(), "rect": {"x", "y", "width", "height"},
                      "polygon": {"points"}, "path": {"d"}}
        if tag not in attributes:
            _error(f"Unsupported SVG element: {tag}. Only groups, rectangles, polygons and straight paths are supported.")
        extra = set(element.attrib) - common - attributes[tag]
        if extra:
            _error(f"Unsupported SVG {tag} attributes: {', '.join(sorted(extra))}.")
        stroke = element.get("stroke", "none").strip().lower()
        if stroke != "none" and stroke not in COLORS:
            _error(f"Unsupported SVG stroke color '{stroke}'.")
        if "stroke-width" in element.attrib:
            _number(element.get("stroke-width"), "stroke width")
        color = element.get("fill", inherited).strip().lower()
        if color not in COLORS:
            _error(f"Unsupported SVG fill color '{color}'; use a basic named color or supported hex color.")
        if tag == "g":
            for child in element:
                visit(child, color, depth + 1)
            return
        if list(element):
            _error(f"SVG {tag} cannot contain child elements.")
        if tag == "rect":
            x = _number(element.get("x", "0"), "rect x")
            y = _number(element.get("y", "0"), "rect y")
            w, h = _number(element.get("width"), "rect width"), _number(element.get("height"), "rect height")
            if w <= 0 or h <= 0:
                _error("SVG rectangles must have positive dimensions.")
            shape = box((x - minx) * sx, (y - miny) * sy, (x + w - minx) * sx, (y + h - miny) * sy)
        else:
            if tag == "polygon":
                numbers = _list(element.get("points"), "polygon points")
                if len(numbers) < 6 or len(numbers) % 2:
                    _error("SVG polygons must have at least three coordinate pairs.")
                points = list(zip(numbers[::2], numbers[1::2]))
            else:
                points = _path(element.get("d"))
            shape = Polygon([((x - minx) * sx, (y - miny) * sy) for x, y in points])
        index = len(doc["parts"]) + 1
        if index > 10000:
            _error("SVG blocks may contain at most 10,000 parts.")
        base = {"PartName": f"Part {index}", "PartColor": COLORS[color], "Applique": "No"}
        part, placement = fit_linear_polygon(shape, base)
        values = {field.name: "" if part[field.name] is None else str(part[field.name]) for field in PART_FIELDS}
        values["Applique"] = "No"
        for name in DIMENSIONS:
            values[name] = "" if part[name] is None else display_measurement(part[name])
        doc["parts"].append({"values": values, "vertices": None, "placements": [{
            "x": display_measurement(placement["X"]), "y": display_measurement(placement["Y"]),
            "rotation": placement["Rotation"], "mirrored": placement["Mirrored"], "group": ""}]})

    for child in root:
        visit(child)
    validate_exchange(doc, choices)
    return doc
