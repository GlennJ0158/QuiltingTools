import unittest
from fractions import Fraction

from quilting.quilt_layout import generate_layouts, layout_issues, snap_block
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
