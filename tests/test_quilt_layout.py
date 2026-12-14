import unittest
from fractions import Fraction

from quilting.quilt_layout import generate_layouts, layout_issues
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
