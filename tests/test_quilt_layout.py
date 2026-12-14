import unittest
from fractions import Fraction

from quilting.quilt_layout import (generate_layouts, layout_issues, rotate_point, rotated_footprint,
                                   rotated_size, snap_block)
from quilting.quilt_layout_ui import parse_position, position_text
from quilting.model import FieldError


def use(block_id, width, length, quantity=1, scale="100"):
    return {"block": {"ID": block_id, "FinishedWidth": width, "FinishedLength": length, "Scale": scale},
            "quantity": quantity}


class QuiltLayoutTests(unittest.TestCase):
    def test_mixed_sizes_and_rotations_fit_exactly(self):
        uses = [use(1, 3, 2, 2), use(2, 1, 3)]
        plans, _ = generate_layouts(uses, 5, 3)
        self.assertTrue(plans)
        for plan in plans:
            self.assertEqual(len(plan), 3)
            self.assertFalse(any(layout_issues(uses, 5, 3, plan).values()))
            self.assertTrue(any(item["rotation"] == 90 for item in plan if item["block_id"] == 1))

    def test_scale_is_exact_and_search_reports_limits(self):
        uses = [use(1, 1, 2, 2, scale="50")]
        plans, stopped = generate_layouts(uses, 1, 1, limit=1)
        self.assertTrue(stopped)
        self.assertFalse(any(layout_issues(uses, 1, 1, plans[0]).values()))
        self.assertEqual(generate_layouts(uses, 2, 1), ([], False))
        plans, stopped = generate_layouts([use(1, 1, 1, 181)], 181, 1)
        self.assertEqual(plans, [])
        self.assertTrue(stopped)
        self.assertEqual(generate_layouts(uses, 1, 1, seconds=0), ([], True))

    def test_draft_reports_gaps_overlap_and_outside(self):
        uses = [use(1, 2, 2, 2)]
        layout = [{"block_id": 1, "x": "0", "y": "0", "rotation": 0},
                  {"block_id": 1, "x": "1", "y": "-1", "rotation": 0}]
        self.assertEqual(layout_issues(uses, 4, 2, layout),
                         {"outside": True, "overlap": True, "gaps": True})

    def test_positions_round_trip_exactly(self):
        value = Fraction(123456789, 250000)
        self.assertEqual(Fraction(parse_position(position_text(value), "PositionX")), value)
        self.assertEqual(parse_position("-1/2", "PositionX"), "-500000")
        for invalid in ("", "1/0", "nan", "10801"):
            with self.subTest(invalid=invalid), self.assertRaises(FieldError):
                parse_position(invalid, "PositionX")

    def test_snap_joins_up_to_four_neighbors_and_quilt_edges(self):
        uses = [use(1, 10, 10, 5)]
        neighbors = [(0, 10), (20, 10), (10, 0), (10, 20)]
        for count in range(1, 5):
            with self.subTest(neighbors=count):
                placed = [{"block_id": 1, "x": str(x), "y": str(y), "rotation": 0}
                          for x, y in neighbors[:count]]
                placed.append({"block_id": 1, "x": "0", "y": "0", "rotation": 0, "in_tray": True})
                self.assertEqual(snap_block(uses, 30, 30, placed, count,
                                            Fraction(51, 5), Fraction(51, 5), 1), (10, 10))
        item = [{"block_id": 1, "x": "0", "y": "0", "rotation": 0, "in_tray": True}]
        self.assertEqual(snap_block(uses, 30, 30, item, 0, Fraction(1, 5), Fraction(99, 5), 1), (0, 20))

    def test_snap_rejects_overlaps_and_supports_rotated_fractional_blocks(self):
        uses = [use(1, 10, 20, 2, "50")]
        placements = [{"block_id": 1, "x": "0", "y": "0", "rotation": 90},
                      {"block_id": 1, "x": "0", "y": "0", "rotation": 0, "in_tray": True}]
        self.assertEqual(snap_block(uses, 15, 10, placements, 1, Fraction(101, 10), 0, 1), (10, 0))
        self.assertIsNone(snap_block(uses, 15, 10, placements, 1, 2, 1, 0))
        self.assertIsNone(snap_block(uses, 15, 10, placements, 1, -2, 6, 0))

    def test_snap_distance_is_an_inclusive_physical_threshold(self):
        uses = [use(1, 10_000_000, 10_000_000)]
        placements = [{"block_id": 1, "x": "0", "y": "0", "rotation": 0, "in_tray": True}]
        for distance in (250_000, 1_000_000, 4_000_000):
            with self.subTest(distance=distance):
                inside = snap_block(uses, 30_000_000, 30_000_000, placements, 0,
                                    distance, 10_000_000, distance)
                outside = snap_block(uses, 30_000_000, 30_000_000, placements, 0,
                                     distance + 1, 10_000_000, distance)
                self.assertEqual(inside[0], 0)
                self.assertEqual(outside[0], distance + 1)

    def test_tray_blocks_are_unplaced_and_do_not_overlap(self):
        uses = [use(1, 10, 10, 2)]
        placements = [{"block_id": 1, "x": "0", "y": "0", "rotation": 0},
                      {"block_id": 1, "x": "0", "y": "0", "rotation": 0, "in_tray": True}]
        self.assertEqual(layout_issues(uses, 20, 10, placements),
                         {"outside": False, "overlap": False, "gaps": True})

    def test_rotated_geometry_api_uses_bounding_box_origin(self):
        self.assertEqual(rotated_size(Fraction(3), Fraction(2), 90), (Fraction(2), Fraction(3)))
        self.assertEqual(rotated_size(3, 2, 180), (3, 2))
        self.assertEqual(rotated_size(3, 2, 270), (2, 3))
        self.assertEqual(rotate_point(Fraction(1), Fraction(1, 2), 3, 2, 90),
                         (Fraction(3, 2), Fraction(1)))
        self.assertEqual(rotate_point(1, 1, 3, 2, 180), (2, 1))
        self.assertEqual(rotate_point(1, 1, 3, 2, 270), (1, 2))
        uses = [use(1, 3, 2)]
        for rotation in (180, 270):
            with self.subTest(rotation=rotation):
                width, height = rotated_size(3, 2, rotation)
                placement = [{"block_id": 1, "x": "0", "y": "0", "rotation": rotation}]
                self.assertEqual(layout_issues(uses, width, height, placement),
                                 {"outside": False, "overlap": False, "gaps": False})
        size = rotated_size(2, 2, 45)
        self.assertAlmostEqual(size[0], 2 ** 0.5 * 2)
        for rotation in range(0, 360, 45):
            with self.subTest(rotation=rotation):
                rotated_width, rotated_height = rotated_size(3, 2, rotation)
                footprint = rotated_footprint(3, 2, rotation)
                self.assertEqual(len(footprint), 4)
                self.assertAlmostEqual(min(x for x, _ in footprint), 0)
                self.assertAlmostEqual(min(y for _, y in footprint), 0)
                self.assertAlmostEqual(max(x for x, _ in footprint), rotated_width)
                self.assertAlmostEqual(max(y for _, y in footprint), rotated_height)

    def test_diagonal_footprints_use_real_polygons_for_overlap_and_gaps(self):
        uses = [use(1, 2, 2, 2)]
        layout = [{"block_id": 1, "x": "1", "y": "1", "rotation": 45},
                  {"block_id": 1, "x": "3", "y": "3", "rotation": 45}]
        # Their rotated bounding boxes intersect, but the diamond footprints do not.
        self.assertEqual(layout_issues(uses, 6, 6, layout),
                         {"outside": False, "overlap": False, "gaps": True})
        touching_quilt = [{"block_id": 1, "x": "0", "y": "0", "rotation": 45}]
        self.assertEqual(layout_issues(uses, rotated_size(2, 2, 45)[0],
                                       rotated_size(2, 2, 45)[1], touching_quilt),
                         {"outside": False, "overlap": False, "gaps": True})
        outside = [{"block_id": 1, "x": "-1/10", "y": "0", "rotation": 45}]
        self.assertTrue(layout_issues(uses, 4, 4, outside)["outside"])

    def test_diagonal_snapping_aligns_real_polygon_contacts(self):
        uses = [use(1, 2, 2, 2)]
        edge = rotated_size(2, 2, 45)[0]
        placements = [{"block_id": 1, "x": "0", "y": "0", "rotation": 45},
                      {"block_id": 1, "x": str(edge + Fraction(1, 100)), "y": "0", "rotation": 45}]
        snapped = snap_block(uses, 10, 5, placements, 1, edge + Fraction(1, 100), 0,
                             Fraction(1, 10))
        self.assertAlmostEqual(float(snapped[0]), edge, places=10)
        self.assertEqual(snapped[1], 0)
        placements[1].update(x="0", y="0")
        self.assertIsNone(snap_block(uses, 10, 5, placements, 1, 0, 0, 0))

    def test_diagonal_snap_resolves_simultaneous_seams_and_quilt_edges(self):
        uses = [use(1, 2, 2, 3)]
        edge = rotated_size(2, 2, 45)[0]
        placements = [
            {"block_id": 1, "x": "0.04", "y": "0.03", "rotation": 45},
            {"block_id": 1, "x": str(edge), "y": "0", "rotation": 45},
            {"block_id": 1, "x": "0", "y": str(edge), "rotation": 45},
        ]
        snapped = snap_block(uses, 10, 10, placements, 0,
                             Fraction(4, 100), Fraction(3, 100), Fraction(1, 10))
        self.assertEqual(snapped, (Fraction(0), Fraction(0)))
        placements[0].update(x=str(snapped[0]), y=str(snapped[1]))
        self.assertEqual(layout_issues(uses, 10, 10, placements),
                         {"outside": False, "overlap": False, "gaps": True})

    def test_diagonal_snap_honors_tolerance_without_inventing_contacts(self):
        uses = [use(1, 2, 2, 2)]
        edge = rotated_size(2, 2, 45)[0]
        placements = [{"block_id": 1, "x": "0", "y": "0", "rotation": 45},
                      {"block_id": 1, "x": "0", "y": "0", "rotation": 45, "in_tray": True}]
        request = edge + Fraction(1000001, 10000000)
        snapped = snap_block(uses, 10, 10, placements, 1, request, 0, Fraction(1, 10))
        self.assertAlmostEqual(float(snapped[0]), float(request), places=11)
        placements[0].update(x=str(edge), y="0")
        self.assertIsNone(snap_block(uses, 10, 10, placements, 1,
                                     edge + Fraction(1000001, 10000000), 0, Fraction(1, 10)))

    def test_diagonal_snap_tolerance_is_inclusive_for_quilt_edges(self):
        uses = [use(1, 2, 2)]
        placements = [{"block_id": 1, "x": "1/20", "y": "1", "rotation": 45, "in_tray": True}]
        self.assertEqual(snap_block(uses, 10, 10, placements, 0,
                                    Fraction(1, 20), 1, Fraction(1, 20)),
                         (Fraction(0), Fraction(1)))
        placements[0]["x"] = "50001/1000000"
        result = snap_block(uses, 10, 10, placements, 0,
                            Fraction(50001, 1000000), 1, Fraction(1, 20))
        self.assertAlmostEqual(float(result[0]), .050001, places=12)

    def test_diagonal_snap_filters_distant_neighbors_at_layout_limit(self):
        uses = [use(1, 2, 2, 180)]
        placements = [{"block_id": 1, "x": "10", "y": "10", "rotation": 45}]
        placements.extend({"block_id": 1, "x": str(100 + index * 5), "y": "100", "rotation": 45}
                          for index in range(179))
        placements[0]["in_tray"] = True
        self.assertEqual(snap_block(uses, 2000, 2000, placements, 0, 10, 10, 1), (Fraction(10), Fraction(10)))
