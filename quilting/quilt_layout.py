"""Exact rectangular quilt-block layouts, independent of fabric cutting plans."""

from fractions import Fraction
from math import cos, hypot, radians, sin, ulp
from time import monotonic

from shapely import affinity
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

MAX_LAYOUT_BLOCKS = 180


def _check_rotation(rotation):
    if type(rotation) is not int or rotation not in range(0, 360, 45):
        raise ValueError("rotation must be one of 0, 45, ..., 315 degrees")
    return rotation


def rotated_size(width, height, rotation):
    """Return the rotated bounding-box size in the input units.

    Rotations are clockwise in screen coordinates. For the axis-aligned angles,
    exact arithmetic and the input numeric type are preserved.
    """
    rotation = _check_rotation(rotation)
    if rotation in (0, 180):
        return width, height
    if rotation in (90, 270):
        return height, width
    angle = radians(rotation)
    c, s = abs(cos(angle)), abs(sin(angle))
    return width * c + height * s, width * s + height * c


def rotate_point(x, y, width, height, rotation):
    """Transform a point to the rotated footprint's upper-left-origin frame.

    Coordinates and dimensions use the same units. The returned (x, y) is
    relative to the upper-left of the rotated bounding box; clockwise 90° maps
    (x, y) to (height - y, x). Numeric inputs, including ``Fraction``, are
    accepted.
    """
    rotation = _check_rotation(rotation)
    if rotation == 0:
        return x, y
    if rotation == 90:
        return height - y, x
    if rotation == 180:
        return width - x, height - y
    if rotation == 270:
        return y, width - x
    angle = radians(rotation)
    c, s = cos(angle), sin(angle)
    corners = ((0, 0), (width, 0), (width, height), (0, height))
    rotated_x = [cx * c - cy * s for cx, cy in corners]
    rotated_y = [cx * s + cy * c for cx, cy in corners]
    return x * c - y * s - min(rotated_x), x * s + y * c - min(rotated_y)


def rotated_footprint(width, height, rotation):
    """Return four bbox-local polygon corners in input units, clockwise."""
    return tuple(rotate_point(x, y, width, height, rotation)
                 for x, y in ((0, 0), (width, 0), (width, height), (0, height)))


def block_sizes(uses):
    sizes = {}
    for use in uses:
        block = use["block"]
        scale = Fraction(block["Scale"]) / 100
        sizes[block["ID"]] = (block["FinishedWidth"] * scale, block["FinishedLength"] * scale)
    return sizes


def _footprint(width, height, rotation):
    return Polygon(rotated_footprint(float(width), float(height), rotation))


def _area_epsilon(width, length):
    scale = max(1.0, abs(float(width)), abs(float(length)))
    return max(1e-12, scale * scale * 1e-14)


def _within_snap_tolerance(dx, dy, tolerance):
    distance = hypot(dx, dy)
    return distance <= tolerance + 8 * ulp(max(tolerance, distance))


def _snap_diagonal(uses, width, length, placements, index, x, y, tolerance):
    sizes = block_sizes(uses)
    item = placements[index]
    w, h = sizes[item["block_id"]]
    rotation = _check_rotation(item["rotation"])
    footprint = _footprint(w, h, rotation)
    quilt = box(0, 0, float(width), float(length))
    exact_origin_x, exact_origin_y = Fraction(x), Fraction(y)
    origin_x, origin_y = float(x), float(y)
    tolerance = max(0.0, float(tolerance))
    epsilon = _area_epsilon(width, length)
    neighbors = []
    for i, other in enumerate(placements):
        if i == index or other.get("in_tray", False):
            continue
        ow, oh = sizes[other["block_id"]]
        neighbors.append(affinity.translate(
            _footprint(ow, oh, _check_rotation(other["rotation"])),
            xoff=float(Fraction(other["x"])), yoff=float(Fraction(other["y"]))))
    neighbor_bounds = [(other, other.bounds) for other in neighbors]

    # Exclude distant neighbors before constructing contact candidates. Their
    # footprint cannot touch the moving block within the configured tolerance.
    moving = affinity.translate(footprint, xoff=origin_x, yoff=origin_y)
    search_bounds = (moving.bounds[0] - tolerance, moving.bounds[1] - tolerance,
                     moving.bounds[2] + tolerance, moving.bounds[3] + tolerance)
    nearby_neighbors = [(other, bounds) for other, bounds in neighbor_bounds
                        if not (bounds[2] < search_bounds[0]
                                or bounds[0] > search_bounds[2]
                                or bounds[3] < search_bounds[1]
                                or bounds[1] > search_bounds[3])]

    # Candidate translations come from real vertex/edge contacts, not the
    # potentially much larger rotated bounding boxes. A contact is a line in
    # translation space; intersections of lines resolve simultaneous seams.
    candidates = {(origin_x, origin_y)}
    vertices = tuple(footprint.exterior.coords)[:-1]
    lines = {}

    def add_delta(dx, dy):
        if _within_snap_tolerance(dx, dy, tolerance):
            candidates.add((round(origin_x + dx, 12), round(origin_y + dy, 12)))

    def add_contact_line(start, end, point, *, moving_point):
        dx, dy = end[0] - start[0], end[1] - start[1]
        length_squared = dx * dx + dy * dy
        if not length_squared:
            return
        projection = max(0.0, min(1.0, ((point[0] - start[0]) * dx
                                       + (point[1] - start[1]) * dy) / length_squared))
        closest = (start[0] + projection * dx, start[1] + projection * dy)
        if not _within_snap_tolerance(point[0] - closest[0], point[1] - closest[1], tolerance):
            return
        nx, ny = -dy / length_squared ** 0.5, dx / length_squared ** 0.5
        if nx < -1e-12 or (abs(nx) <= 1e-12 and ny < 0):
            nx, ny = -nx, -ny
        if moving_point:
            constant = nx * (start[0] - point[0]) + ny * (start[1] - point[1])
        else:
            constant = nx * (point[0] - start[0]) + ny * (point[1] - start[1])
        key = (round(nx, 12), round(ny, 12))
        lines.setdefault(key, set()).add(round(constant, 12))
        # The nearest point on the finite segment is a useful one-contact
        # candidate; line intersections below add compatible combinations.
        if moving_point:
            add_delta(closest[0] - point[0], closest[1] - point[1])
        else:
            add_delta(point[0] - closest[0], point[1] - closest[1])

    quilt_edges = tuple(zip(tuple(quilt.exterior.coords)[:-1], tuple(quilt.exterior.coords)[1:]))
    quilt_corners = tuple(quilt.exterior.coords)[:-1]
    moving_vertices = tuple((origin_x + vx, origin_y + vy) for vx, vy in vertices)
    moving_edges = tuple(((origin_x + a[0], origin_y + a[1]),
                          (origin_x + b[0], origin_y + b[1]))
                         for a, b in zip(vertices, vertices[1:] + vertices[:1]))

    for point in moving_vertices:
        for start, end in quilt_edges:
            add_contact_line(start, end, point, moving_point=True)
    for point in quilt_corners:
        for start, end in moving_edges:
            add_contact_line(start, end, point, moving_point=False)

    for neighbor, _ in nearby_neighbors:
        neighbor_vertices = tuple(neighbor.exterior.coords)[:-1]
        neighbor_edges = tuple(zip(neighbor_vertices, neighbor_vertices[1:] + neighbor_vertices[:1]))
        for point in moving_vertices:
            for start, end in neighbor_edges:
                add_contact_line(start, end, point, moving_point=True)
        for point in neighbor_vertices:
            for start, end in moving_edges:
                add_contact_line(start, end, point, moving_point=False)

    orientations = list(lines.items())
    for i, ((nx1, ny1), constants1) in enumerate(orientations):
        for (nx2, ny2), constants2 in orientations[i + 1:]:
            determinant = nx1 * ny2 - ny1 * nx2
            if abs(determinant) < 1e-10:
                continue
            for c1 in constants1:
                for c2 in constants2:
                    add_delta((c1 * ny2 - ny1 * c2) / determinant,
                              (nx1 * c2 - c1 * nx2) / determinant)

    valid = []
    contact_epsilon = max(1e-9, max(abs(origin_x), abs(origin_y), float(width), float(length)) * 1e-12)
    for px, py in candidates:
        placed = affinity.translate(footprint, xoff=px, yoff=py)
        if placed.difference(quilt).area > epsilon:
            continue
        bounds = placed.bounds
        collision_neighbors = [other for other, other_bounds in nearby_neighbors
                               if not (other_bounds[2] < bounds[0]
                                       or other_bounds[0] > bounds[2]
                                       or other_bounds[3] < bounds[1]
                                       or other_bounds[1] > bounds[3])]
        if any(placed.intersection(other).area > epsilon for other in collision_neighbors):
            continue
        contacts, seam = 0, 0.0
        edge_contact = placed.boundary.intersection(quilt.boundary)
        if not edge_contact.is_empty or placed.boundary.distance(quilt.boundary) <= contact_epsilon:
            contacts += 1
            seam += edge_contact.length if not edge_contact.is_empty else 0
        for other in collision_neighbors:
            contact = placed.boundary.intersection(other.boundary)
            if not contact.is_empty or placed.boundary.distance(other.boundary) <= contact_epsilon:
                contacts += 1
                seam += contact.length if not contact.is_empty else 0
        if (px, py) != (origin_x, origin_y) and not contacts:
            continue
        distance = (px - origin_x) ** 2 + (py - origin_y) ** 2
        valid.append((-contacts, -seam, distance, px, py))
    if not valid:
        return None
    _, _, _, px, py = min(valid)
    if (px, py) == (origin_x, origin_y):
        return exact_origin_x, exact_origin_y
    return Fraction(str(px)), Fraction(str(py))


def snap_block(uses, width, length, placements, index, x, y, tolerance):
    """Find a nearby non-overlapping placement, favoring compatible adjoining seams."""
    if (_check_rotation(placements[index]["rotation"]) not in (0, 90, 180, 270)
            or any(_check_rotation(item["rotation"]) not in (0, 90, 180, 270)
                   for i, item in enumerate(placements)
                   if i != index and not item.get("in_tray", False))):
        return _snap_diagonal(uses, width, length, placements, index, x, y, tolerance)
    sizes = block_sizes(uses)
    item = placements[index]
    w, h = sizes[item["block_id"]]
    w, h = rotated_size(w, h, item["rotation"])
    x, y, tolerance = Fraction(x), Fraction(y), max(Fraction(0), Fraction(tolerance))
    others = []
    for i, other in enumerate(placements):
        if i == index or other.get("in_tray", False):
            continue
        ow, oh = sizes[other["block_id"]]
        ow, oh = rotated_size(ow, oh, other["rotation"])
        ox, oy = Fraction(other["x"]), Fraction(other["y"])
        others.append((ox, oy, ox + ow, oy + oh))

    xs = {x}
    ys = {y}

    def nearby(values, coordinate):
        return {value for value in values if abs(value - coordinate) <= tolerance}

    xs.update(nearby((Fraction(0), Fraction(width) - w), x))
    ys.update(nearby((Fraction(0), Fraction(length) - h), y))
    for left, top, right, bottom in others:
        if y - tolerance < bottom and y + h + tolerance > top:
            xs.update(nearby((right, left - w, left, right - w), x))
        if x - tolerance < right and x + w + tolerance > left:
            ys.update(nearby((bottom, top - h, top, bottom - h), y))

    candidates = []
    for px in xs:
        for py in ys:
            if px < 0 or py < 0 or px + w > width or py + h > length:
                continue
            if any(px < right and left < px + w and py < bottom and top < py + h
                   for left, top, right, bottom in others):
                continue
            contacts = int(px == 0) + int(py == 0) + int(px + w == width) + int(py + h == length)
            seam = (int(px == 0) + int(px + w == width)) * h
            seam += (int(py == 0) + int(py + h == length)) * w
            for left, top, right, bottom in others:
                if (px == right or px + w == left) and py < bottom and top < py + h:
                    contacts += 1
                    seam += min(py + h, bottom) - max(py, top)
                if (py == bottom or py + h == top) and px < right and left < px + w:
                    contacts += 1
                    seam += min(px + w, right) - max(px, left)
            distance = (px - x) ** 2 + (py - y) ** 2
            candidates.append((-contacts, -seam, distance, px, py))
    if not candidates:
        return None
    _, _, _, px, py = min(candidates)
    return px, py


def generate_layouts(uses, width, length, *, limit=10, seconds=3):
    """Search bottom-left anchored tilings; return plans and whether the search stopped early."""
    sizes = block_sizes(uses)
    counts = {use["block"]["ID"]: use["quantity"] for use in uses}
    if not counts or sum(w * h * counts[key] for key, (w, h) in sizes.items()) != width * length:
        return [], False
    # Keep both the recursive search and rendering bounded for extremely large quilts.
    if sum(counts.values()) > MAX_LAYOUT_BLOCKS:
        return [], True
    deadline = monotonic() + seconds
    plans, placed = [], []
    stopped = False

    def search():
        nonlocal stopped
        if monotonic() >= deadline:
            stopped = True
            return
        if not any(counts.values()):
            plans.append([{"block_id": item[0], "x": str(item[1]), "y": str(item[2]),
                           "rotation": item[5]} for item in placed])
            if len(plans) >= limit:
                stopped = True
            return
        xs = sorted({Fraction(0), *(x + w for _, x, _, w, _, _ in placed if x + w < width)})
        ys = sorted({Fraction(0), *(y + h for _, _, y, _, h, _ in placed if y + h < length)})
        anchor = next(((x, y) for y in ys for x in xs
                       if not any(px <= x < px + pw and py <= y < py + ph
                                  for _, px, py, pw, ph, _ in placed)), None)
        if anchor is None:
            return
        x, y = anchor
        for key in sorted(counts, key=lambda item: (-sizes[item][0] * sizes[item][1], item)):
            if not counts[key]:
                continue
            w, h = sizes[key]
            for bw, bh, rotation in ((w, h, 0), (h, w, 90)) if w != h else ((w, h, 0),):
                if x + bw > width or y + bh > length:
                    continue
                if any(x < px + pw and px < x + bw and y < py + ph and py < y + bh
                       for _, px, py, pw, ph, _ in placed):
                    continue
                counts[key] -= 1
                placed.append((key, x, y, bw, bh, rotation))
                search()
                placed.pop()
                counts[key] += 1
                if stopped:
                    return

    search()
    return plans, stopped


def layout_issues(uses, width, length, placements):
    """Report boundary, overlap and coverage issues with exact rational arithmetic."""
    sizes = block_sizes(uses)
    if any(_check_rotation(item["rotation"]) not in (0, 90, 180, 270)
           for item in placements if not item.get("in_tray", False)):
        quilt = box(0, 0, float(width), float(length))
        epsilon = _area_epsilon(width, length)
        polygons = []
        outside = overlap = False
        for placement in placements:
            if placement.get("in_tray", False):
                continue
            w, h = sizes[placement["block_id"]]
            polygon = affinity.translate(
                _footprint(w, h, _check_rotation(placement["rotation"])),
                xoff=float(Fraction(placement["x"])), yoff=float(Fraction(placement["y"])))
            outside |= polygon.difference(quilt).area > epsilon
            overlap |= any(polygon.intersection(other).area > epsilon for other in polygons)
            polygons.append(polygon)
        covered = 0 if not polygons else quilt.intersection(unary_union(polygons)).area
        return {"outside": bool(outside), "overlap": bool(overlap),
                "gaps": quilt.area - covered > epsilon}

    rects = []
    outside = overlap = False
    for placement in placements:
        if placement.get("in_tray", False):
            continue
        w, h = sizes[placement["block_id"]]
        w, h = rotated_size(w, h, placement["rotation"])
        x, y = Fraction(placement["x"]), Fraction(placement["y"])
        outside |= x < 0 or y < 0 or x + w > width or y + h > length
        overlap |= any(x < right and left < x + w and y < bottom and top < y + h
                       for left, top, right, bottom in rects)
        rects.append((x, y, x + w, y + h))
    xs = sorted({Fraction(0), Fraction(width), *(
        max(Fraction(0), min(Fraction(width), edge))
        for rect in rects for edge in (rect[0], rect[2]))})
    covered = Fraction(0)
    for left, right in zip(xs, xs[1:]):
        intervals = sorted((max(Fraction(0), top), min(Fraction(length), bottom))
                           for x1, top, x2, bottom in rects
                           if x1 < right and x2 > left and bottom > 0 and top < length)
        end = Fraction(0)
        for top, bottom in intervals:
            covered += (right - left) * max(Fraction(0), bottom - max(top, end))
            end = max(end, bottom)
    return {"outside": bool(outside), "overlap": bool(overlap), "gaps": covered < width * length}
