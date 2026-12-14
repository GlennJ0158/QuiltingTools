"""Exact rectangular quilt-block layouts, independent of fabric cutting plans."""

from fractions import Fraction
from time import monotonic

MAX_LAYOUT_BLOCKS = 180


def block_sizes(uses):
    sizes = {}
    for use in uses:
        block = use["block"]
        scale = Fraction(block["Scale"]) / 100
        sizes[block["ID"]] = (block["FinishedWidth"] * scale, block["FinishedLength"] * scale)
    return sizes


def snap_block(uses, width, length, placements, index, x, y, tolerance):
    """Find a nearby non-overlapping placement, favoring compatible adjoining seams."""
    sizes = block_sizes(uses)
    item = placements[index]
    w, h = sizes[item["block_id"]]
    if item["rotation"] == 90:
        w, h = h, w
    x, y, tolerance = Fraction(x), Fraction(y), max(Fraction(0), Fraction(tolerance))
    others = []
    for i, other in enumerate(placements):
        if i == index or other.get("in_tray", False):
            continue
        ow, oh = sizes[other["block_id"]]
        if other["rotation"] == 90:
            ow, oh = oh, ow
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
    rects = []
    outside = overlap = False
    for placement in placements:
        if placement.get("in_tray", False):
            continue
        w, h = sizes[placement["block_id"]]
        if placement["rotation"] == 90:
            w, h = h, w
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
