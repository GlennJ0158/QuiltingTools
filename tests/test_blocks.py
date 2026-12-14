import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from quilting.blocks import (
    SKETCH_GRID_STEP, align_placement, automatic_grid_step, circular_design, connected_seam_region,
    connected_seam_targets, custom_triangle, cutting_shape, finished_shape, fit_linear_polygon,
    parse_part, part_bounding_box,
    empty_regions, gap_part, part_from_bounding_box, placed_shape, seam_corner_targets, snap_seam_endpoint,
    split_empty_region, triangle_vertices, uncovered_gaps, validate_layout,
)
from quilting.block_templates import BLOCK_TEMPLATES
from quilting.database import Database, UpgradeRequired
from quilting.model import FieldError
from tests.test_inventory import downgrade_color_value_schema, downgrade_dropdown_schema


def block(**overrides):
    return {"BlockName": "Test", "Description": "", "FinishedWidth": "10",
            "FinishedLength": "10", "Scale": "100", "SeamAllowance": "1/4", **overrides}


def part(**overrides):
    return {"PartName": "Panel", "Shape": "Rectangle", "PartColor": "Red", "NumberInBlock": "2",
            "PartWidth": "5", "PartLength": "10", "SideA": "", "SideB": "", "SideC": "",
            "Diameter": "", "MinimumColorValue": "", "MaximumColorValue": "", "Applique": "No",
            "SlantOffset": "", **overrides}


class BlockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "blocks.db"
        self.db = Database(self.path)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_seam_splits_one_empty_region_into_exact_triangles(self):
        block_id = self.db.add_block(block())
        current = self.db.get_block(block_id)
        endpoints, _ = split_empty_region(current, [], [], (100, 50), (10_000_050, 9_999_900), 300)
        self.assertAlmostEqual(endpoints[0][0], 100)
        self.assertEqual(endpoints[0][1], 0)
        self.assertEqual(endpoints[1][0], 10_000_000)
        self.assertAlmostEqual(endpoints[1][1], 9_999_900)
        _, regions = split_empty_region(current, [], [], (0, 0), (10_000_000, 10_000_000), 300)
        self.assertEqual(len(regions), 2)
        for region in regions:
            vertices = triangle_vertices(region)
            self.assertEqual(len(vertices), 3)
            self.assertTrue(all(isinstance(coordinate, int) for point in vertices for coordinate in point))

    def test_connected_seam_creates_area_against_existing_neighbor(self):
        area = box(2_000_000, 0, 10_000_000, 10_000_000)
        path = [(2_000_000, 0), (5_000_000, 3_000_000), (2_000_000, 6_000_000)]
        self.assertEqual(connected_seam_region(area, path[:2]), [])
        result = connected_seam_region(area, path, complete=True)
        self.assertEqual(len(result), 2)
        triangle = min(result, key=lambda region: region.area)
        seam_part, position = gap_part(triangle, "Red")
        self.assertEqual(seam_part["Shape"], "Custom Triangle")
        self.assertEqual(placed_shape(seam_part, position, 1_000_000).symmetric_difference(triangle).area, 0)

    def test_connected_seam_multiple_bends_forms_quadrilateral(self):
        area = box(0, 0, 10_000_000, 10_000_000)
        path = [(0, 0), (4_000_000, 2_000_000), (4_000_000, 6_000_000), (0, 8_000_000)]
        result = connected_seam_region(area, path, complete=True)
        self.assertEqual(len(result), 2)
        selected = min(result, key=lambda region: region.area)
        seam_part, position = gap_part(selected, "Red")
        self.assertIn(seam_part["Shape"], ("Trapezoid", "Custom Quadrilateral", "Rhomboid", "Parallelogram"))
        self.assertEqual(placed_shape(seam_part, position, 1_000_000).symmetric_difference(selected).area, 0)

    def test_connected_seam_accepts_nonintegral_neighbor_corner(self):
        target = self.db.get_block(self.db.add_block(block()))
        triangle = {**parse_part(part(Shape="Right Triangle", PartWidth="", PartLength="",
                                      SideA="4", SideB="4", SideC="5.656854", NumberInBlock="1")), "ID": 1}
        position = {"ID": 1, "BlockPartID": 1, "X": 0, "Y": 0, "Rotation": 0, "Mirrored": False}
        corner = list(placed_shape(triangle, position, 1_000_000).exterior.coords)[2]
        area = empty_regions(target, [triangle], [position])[0]
        path = [corner, (6_000_000, 5_000_000), (10_000_000, 10_000_000)]
        self.assertIn(path[-1], connected_seam_targets([area], path[:-1]))
        self.assertEqual(len(connected_seam_region(area, path, complete=True)), 2)

    def test_connected_seam_rejects_crossings_boundary_runs_and_false_targets(self):
        area = box(0, 0, 10_000_000, 10_000_000)
        path = [(0, 0), (6_000_000, 6_000_000), (2_000_000, 6_000_000)]
        self.assertEqual(connected_seam_region(area, path), [])
        self.assertIsNone(connected_seam_region(area, [*path, (8_000_000, 0)], complete=True))
        self.assertIsNone(connected_seam_region(area, [(0, 0), (10_000_000, 0)], complete=True))
        self.assertIsNone(connected_seam_region(area, [(0, 0), (12_000_000, 4_000_000)]))
        self.assertNotIn((10_000_000, 0), connected_seam_targets([area], path))

    def test_gap_check_uses_inscribed_circle_diameter_and_inclusive_threshold(self):
        current = self.db.get_block(self.db.add_block(block(FinishedWidth="1", FinishedLength="1")))
        triangle = Polygon(((0, 0), (1_000_000, 125_000), (1_000_000, 1_000_000), (0, 1_000_000)))
        occupied, placement = gap_part(triangle, "Red")
        occupied["ID"] = -1
        placement.update(ID=-1, BlockPartID=-1)
        # The triangular opening has diameter 1 + 1/8 - sqrt(1 + (1/8)^2) inches.
        self.assertEqual(len(uncovered_gaps(current, [occupied], [placement], 117_217)), 1)
        self.assertEqual(uncovered_gaps(current, [occupied], [placement], 117_218), [])
        self.assertEqual(uncovered_gaps(current, [occupied], [placement], 125_000), [])

    def test_gap_check_handles_threshold_scale_edges_applique_and_tray(self):
        current = self.db.get_block(self.db.add_block(block(Scale="200")))
        occupied = {**parse_part(part(PartWidth="9.9375", PartLength="10", NumberInBlock="1")), "ID": 1}
        applique = {**parse_part(part(PartWidth="1", PartLength="10", NumberInBlock="1",
                                      Applique="Yes")), "ID": 2}
        positions = [
            {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 0, "Y": 0, "Rotation": 0, "Mirrored": False},
            {"ID": 2, "BlockPartID": 2, "Instance": 1, "X": 9_000_000, "Y": 0,
             "Rotation": 0, "Mirrored": False},
        ]
        self.assertEqual(uncovered_gaps(current, [occupied, applique], positions, 125_000), [])
        self.assertEqual(len(uncovered_gaps(current, [occupied, applique], positions, 124_999)), 1)
        self.assertEqual(uncovered_gaps(current, [occupied, applique], positions, 125_001), [])
        positions[0]["X"] = current["FinishedWidth"] + 1_000_000
        self.assertEqual(len(uncovered_gaps(current, [occupied, applique], positions, 125_000)), 1)

    def test_gap_check_verifies_threshold_around_interior_part(self):
        current = self.db.get_block(self.db.add_block(block()))
        occupied = {**parse_part(part(PartWidth="3.1", PartLength="3.1", NumberInBlock="1")), "ID": 1}
        position = {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 3_000_000, "Y": 4_200_000,
                    "Rotation": 0, "Mirrored": False}
        self.assertEqual(len(uncovered_gaps(current, [occupied], [position], 4_752_729)), 1)
        self.assertEqual(uncovered_gaps(current, [occupied], [position], 4_752_730), [])

    def test_gap_check_reports_each_separate_uncovered_area(self):
        current = self.db.get_block(self.db.add_block(block()))
        occupied = {**parse_part(part(PartWidth="2", PartLength="10", NumberInBlock="1")), "ID": 1}
        position = {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 4_000_000, "Y": 0,
                    "Rotation": 0, "Mirrored": False}
        gaps = uncovered_gaps(current, [occupied], [position], 62_500)
        self.assertEqual(len(gaps), 2)
        self.assertEqual(sorted(region.bounds for region in gaps),
                         [(0, 0, 4_000_000, 10_000_000), (6_000_000, 0, 10_000_000, 10_000_000)])

    def test_seam_endpoint_snaps_to_nearest_edge_or_corner_then_grid(self):
        target = self.db.get_block(self.db.add_block(block()))
        self.assertEqual(snap_seam_endpoint(target, [], [], (400_000, 30_000), 125_000, 50_000),
                         (400_000.0, 0.0))
        self.assertEqual(snap_seam_endpoint(target, [], [], (-30_000, -40_000), 125_000, 50_000),
                         (0.0, 0.0))
        self.assertEqual(snap_seam_endpoint(target, [], [], (450_000, 450_000), 125_000, 50_000),
                         (500_000, 500_000))

    def test_seam_targets_exclude_edges_crossings_and_start(self):
        target = self.db.get_block(self.db.add_block(block()))
        self.assertEqual(seam_corner_targets(target, [], [], (0, 0)), [(10_000_000, 10_000_000)])
        self.db.save_block_part(target["ID"], 1, part(PartWidth="2", PartLength="10", NumberInBlock="1"))
        parts, positions = self.db.block_parts(target["ID"]), self.db.block_placements(target["ID"])
        targets = seam_corner_targets(target, parts, positions, (2_000_000, 0))
        self.assertEqual(targets, [(10_000_000, 10_000_000)])

    def test_seam_preserves_nonintegral_triangle_corner_and_splits_from_it(self):
        target = self.db.get_block(self.db.add_block(block()))
        triangle = {**parse_part(part(Shape="Right Triangle", PartWidth="", PartLength="",
                                      SideA="4", SideB="4", SideC="5.656854", NumberInBlock="1")), "ID": 1}
        position = {"ID": 1, "BlockPartID": 1, "X": 0, "Y": 0, "Rotation": 0, "Mirrored": False}
        corner = list(placed_shape(triangle, position, 1_000_000).exterior.coords)[2]
        start = snap_seam_endpoint(target, [triangle], [position], corner, 125_000, 1000)
        self.assertEqual(start, corner)
        self.assertIn((10_000_000, 10_000_000),
                      seam_corner_targets(target, [triangle], [position], start))
        endpoints, regions = split_empty_region(
            target, [triangle], [position], start, (10_000_000, 10_000_000), 1000)
        self.assertEqual(endpoints[0], corner)
        self.assertEqual(len(regions), 2)

    def test_seam_target_circle_boundary_is_inclusive(self):
        target = self.db.get_block(self.db.add_block(block()))
        end = (10_000_000, 10_000_000)
        for offset, expected in ((50_000, end), (50_001, (9_949_999, 10_000_000))):
            point = (end[0] - offset, end[1])
            self.assertEqual(snap_seam_endpoint(target, [], [], point, 1, 50_000, corner_targets=[end]),
                             expected)

    def test_seam_rejects_crossing_parts_and_non_triangles(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="2", PartLength="10", NumberInBlock="1"))
        current = self.db.get_block(block_id)
        parts, placements = self.db.block_parts(block_id), self.db.block_placements(block_id)
        with self.assertRaises(FieldError):
            split_empty_region(current, parts, placements, (0, 0), (10_000_000, 10_000_000), 100)
        _, regions = split_empty_region(current, parts, placements,
                                        (2_000_000, 5_000_000), (10_000_000, 5_000_000), 100)
        with self.assertRaises(FieldError):
            triangle_vertices(regions[0])

    def test_seam_separates_triangle_and_leaves_rectangle(self):
        block_id = self.db.add_block(block())
        current = self.db.get_block(block_id)
        occupied = Polygon(((4_000_000, 0), (10_000_000, 0), (10_000_000, 10_000_000)))
        part, position = custom_triangle(occupied, "Red")
        part["ID"] = -1
        position.update(ID=-1, BlockPartID=-1)
        _, regions = split_empty_region(current, [part], [position],
                                        (4_000_000, 0), (4_000_000, 10_000_000), 1)
        triangles = [region for region in regions if len(region.exterior.coords) == 4]
        rectangles = [region for region in regions if len(region.exterior.coords) == 5]
        self.assertEqual(len(triangles), 1)
        self.assertEqual(len(rectangles), 1)
        self.assertEqual(rectangles[0].symmetric_difference(box(0, 0, 4_000_000, 10_000_000)).area, 0)

    def test_custom_triangle_preserves_nonintegral_angle_vertices(self):
        area = Polygon(((1_000_000, 1_000_000), (8_000_000, 3_000_000), (4_000_000, 9_000_000)))
        part, position = custom_triangle(area, "Red")
        self.assertEqual(placed_shape(part, position, 1_000_000).symmetric_difference(area).area, 0)
        self.assertEqual(len({part["SideA"], part["SideB"], part["SideC"]}), 3)
        fractional = Polygon(((0, 0), (5_000_000.4, 0), (0, 3_000_000)))
        rounded, position = custom_triangle(fractional, "Red")
        self.assertEqual(placed_shape(rounded, position, 1_000_000).bounds, (0, 0, 5_000_000, 3_000_000))
        with self.assertRaises(FieldError) as error:
            custom_triangle(Polygon(((0, 0), (0.4, 0), (0, 0.4))), "Red")
        self.assertIn("too small or irregular", error.exception.details["detail"])

    def test_fractional_corner_seam_survives_save_reopen_and_later_seam(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(
            Shape="Right Triangle", PartWidth="", PartLength="", SideA="4", SideB="4",
            SideC="5.656854", NumberInBlock="1"))
        current = self.db.get_block(block_id)
        parts, positions = self.db.block_parts(block_id), self.db.block_placements(block_id)
        corner = list(placed_shape(parts[0], positions[0], 1_000_000).exterior.coords)[2]
        _, regions = split_empty_region(current, parts, positions, corner, (10_000_000, 10_000_000), 1000)
        first, position = gap_part(regions[0], "Red")
        first["ID"] = -1
        position.update(ID=-1, BlockPartID=-1)
        self.db.save_block_placements(block_id, 2, [], {}, [(first, position)])
        self.db.close()
        self.db = Database(self.path)
        current = self.db.get_block(block_id)
        parts, positions = self.db.block_parts(block_id), self.db.block_placements(block_id)
        self.assertNotIn((10_000_000, 10_000_000),
                         seam_corner_targets(current, parts, positions, corner))
        _, later = split_empty_region(current, parts, positions, (4_000_000, 0),
                                      (10_000_000, 10_000_000), 0.001)
        pending = []
        for index, region in enumerate(later, 1):
            new_part, new_position = gap_part(region, "Red")
            new_part["ID"] = -index
            new_position.update(ID=-index, BlockPartID=-index)
            pending.append((new_part, new_position))
        self.db.save_block_placements(block_id, 3, [], {}, pending)
        parts, positions = self.db.block_parts(block_id), self.db.block_placements(block_id)
        self.assertEqual(validate_layout(self.db.get_block(block_id), parts, positions), [])
        self.assertEqual(empty_regions(current, parts, positions), [])

    def test_fractional_corner_other_area_can_be_saved_and_completed(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(
            Shape="Right Triangle", PartWidth="", PartLength="", SideA="4", SideB="4",
            SideC="5.656854", NumberInBlock="1"))
        current = self.db.get_block(block_id)
        parts, positions = self.db.block_parts(block_id), self.db.block_placements(block_id)
        corner = list(placed_shape(parts[0], positions[0], 1_000_000).exterior.coords)[2]
        _, regions = split_empty_region(current, parts, positions, corner, (10_000_000, 10_000_000), 1000)
        new_part, position = gap_part(regions[1], "Red")
        new_part["ID"] = -1
        position.update(ID=-1, BlockPartID=-1)
        self.db.save_block_placements(block_id, 2, [], {}, [(new_part, position)])
        parts, positions = self.db.block_parts(block_id), self.db.block_placements(block_id)
        remaining = empty_regions(current, parts, positions)
        self.assertEqual(len(remaining), 1)
        new_part, position = gap_part(remaining[0], "Red")
        new_part["ID"] = -1
        position.update(ID=-1, BlockPartID=-1)
        self.db.save_block_placements(block_id, 3, [], {}, [(new_part, position)])
        self.assertEqual(validate_layout(current, self.db.block_parts(block_id),
                                         self.db.block_placements(block_id)), [])

    def test_narrow_representable_empty_region_is_not_discarded(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(
            PartWidth="9.999998", PartLength="10", NumberInBlock="1"))
        regions = empty_regions(self.db.get_block(block_id), self.db.block_parts(block_id),
                                self.db.block_placements(block_id))
        self.assertEqual(len(regions), 1)
        self.assertEqual(regions[0].bounds, (9_999_998, 0, 10_000_000, 10_000_000))

    def test_gap_filling_recognizes_exact_rectangles_and_squares(self):
        cases = (
            (box(1_000_000, 2_000_000, 5_000_000, 7_000_000), "Rectangle", None),
            (box(1_000_000, 2_000_000, 5_000_000, 6_000_000), "Square", None),
            (Polygon(((3_000_000, 0), (7_000_000, 3_000_000), (4_000_000, 7_000_000),
                      (0, 4_000_000))), "Square", True),
            (Polygon(((6_000_000, 0), (10_000_000, 3_000_000), (4_000_000, 11_000_000),
                      (0, 8_000_000))), "Rectangle", True),
            (Polygon(((0, 0), (4_000_000, 0), (7_000_000, 4_000_000), (3_000_000, 4_000_000))),
             "Rhomboid", True),
            (Polygon(((0, 0), (4_000_000, 3_000_000), (7_000_000, 7_000_000), (3_000_000, 4_000_000))),
             "Parallelogram", True),
            (Polygon(((0, 0), (4_000_000, 0), (3_000_000, 3_000_000), (0, 3_000_000))),
             "Trapezoid", True),
            (Polygon(((0, 0), (4_000_000, 1_000_000), (3_000_000, 3_000_000), (0, 3_000_000))),
             "Custom Quadrilateral", True),
            (Polygon(((0, 0), (4_000_000, 0), (1_000_000, 1_000_000), (0, 4_000_000))),
             "Custom Quadrilateral", True),
        )
        for area, shape, vertices in cases:
            with self.subTest(shape=shape, vertices=vertices):
                part, position = gap_part(area, "Red")
                self.assertEqual(part["Shape"], shape)
                self.assertEqual(part["Vertices"] is not None, bool(vertices))
                self.assertLess(placed_shape(part, position, 1_000_000).symmetric_difference(area).area, 1)
        with self.assertRaises(FieldError):
            gap_part(Polygon(((0, 0), (4_000_000, 0), (5_000_000, 2_000_000),
                              (3_000_000, 4_000_000), (0, 3_000_000))), "Red")

    def test_rectangle_and_staged_move_save_atomically(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="2", PartLength="10", NumberInBlock="1"))
        original = self.db.block_placements(block_id)[0]
        moved = {**original, "X": 8_000_000, "Mirrored": False}
        rectangle, position = gap_part(box(0, 0, 8_000_000, 10_000_000), "White")
        rectangle["ID"] = -1
        position.update(ID=-1, BlockPartID=-1)
        self.db.connection.execute(
            "CREATE TRIGGER reject_rectangle BEFORE INSERT ON BlockPart WHEN NEW.PartColor='White' "
            "BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.save_block_placements(block_id, 2, [moved], {}, [(rectangle, position)])
        self.assertEqual(self.db.block_placements(block_id)[0]["X"], 0)
        self.assertEqual(self.db.get_block(block_id)["Revision"], 2)
        self.db.connection.execute("DROP TRIGGER reject_rectangle")
        self.db.save_block_placements(block_id, 2, [moved], {}, [(rectangle, position)])
        self.assertEqual(validate_layout(self.db.get_block(block_id), self.db.block_parts(block_id),
                                         self.db.block_placements(block_id)), [])

    def test_rotated_square_shape_cannot_be_changed(self):
        block_id = self.db.add_block(block())
        square, position = gap_part(
            Polygon(((5_000_000, 0), (10_000_000, 5_000_000),
                     (5_000_000, 10_000_000), (0, 5_000_000))), "Red")
        square["ID"] = -1
        position.update(ID=-1, BlockPartID=-1)
        self.db.save_block_placements(block_id, 1, [], {}, [(square, position)])
        saved = self.db.block_parts(block_id)[0]
        with self.assertRaises(FieldError):
            self.db.save_block_part(block_id, 2, part(NumberInBlock="1"), saved["ID"])
        self.assertEqual(self.db.block_parts(block_id)[0]["Vertices"], saved["Vertices"])

    def test_save_seam_triangles_with_existing_staged_placements_atomically(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="2", PartLength="10", NumberInBlock="1"))
        current = self.db.get_block(block_id)
        existing = self.db.block_placements(block_id)[0]
        moved = {**existing, "X": 8_000_000, "Mirrored": False}
        parts = self.db.block_parts(block_id)
        _, regions = split_empty_region(current, parts, [moved], (0, 0), (8_000_000, 10_000_000), 10)
        triangle, position = custom_triangle(regions[0], "Red")
        triangle["ID"] = -1
        position.update(ID=-1, BlockPartID=-1)
        with self.assertRaises(FieldError):
            self.db.save_block_placements(block_id, 1, [moved], {}, [(triangle, position)])
        self.assertEqual(self.db.block_placements(block_id)[0]["X"], 0)
        self.db.connection.execute(
            "CREATE TRIGGER reject_seam BEFORE INSERT ON BlockPart "
            "WHEN NEW.Shape='Custom Triangle' BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.save_block_placements(block_id, 2, [moved], {}, [(triangle, position)])
        self.assertEqual(self.db.block_placements(block_id)[0]["X"], 0)
        self.assertEqual(self.db.get_block(block_id)["Revision"], 2)
        self.db.connection.execute("DROP TRIGGER reject_seam")
        self.db.save_block_placements(block_id, 2, [moved], {}, [(triangle, position)])
        saved = self.db.block_parts(block_id)[1]
        saved_position = self.db.block_placements(block_id)[1]
        self.assertLess(placed_shape(saved, saved_position, 1_000_000).symmetric_difference(regions[0]).area, 1)
        self.assertEqual(self.db.get_block(block_id)["Revision"], 3)

    def test_version_21_upgrade_preserves_existing_parts(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        original = self.db.block_parts(block_id)
        with self.db.connection:
            self.db.connection.execute("ALTER TABLE BlockPart DROP COLUMN Vertices")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute("PRAGMA user_version=21")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(self.path)
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.block_parts(block_id), original)
        self.assertIn("Custom Triangle", self.db.dropdown_choices("Shape", "Block Parts"))

    def test_circular_design_creates_exact_fixed_pieces_and_rejects_nonempty_block(self):
        for shape, left, top in (("Circle", 1_000_000, 2_000_000),
                                 ("Semicircle", 1_000_000, 5_000_000)):
            with self.subTest(shape=shape):
                block_id = self.db.add_block(block(BlockName=shape, FinishedWidth="10", FinishedLength="12"))
                self.db.create_circular_design(block_id, 1, 6_000_000, left, top, shape, "Red", "White")
                current = self.db.get_block(block_id)
                parts = self.db.block_parts(block_id)
                placements = self.db.block_placements(block_id)
                self.assertEqual(validate_layout(current, parts, placements), [])
                self.assertEqual(sum(p["Shape"] == "Quarter Circle" for p in parts),
                                 4 if shape == "Circle" else 2)
                with self.assertRaises(FieldError):
                    self.db.create_circular_design(block_id, 2, 6_000_000, left, top, shape, "Red", "White")
                self.assertEqual(self.db.get_block(block_id)["Revision"], 2)
                self.assertEqual(self.db.get_block(block_id)["Revision"], 2)

    def test_circular_tray_additions_save_atomically_with_existing_parts(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="2", PartLength="10", NumberInBlock="1"))
        generated, positions = circular_design(4_000_000, 6_000_000, 3_000_000,
                                               500_000, 1_500_000, "Circle", "Red", "White")
        for index, (piece, position) in enumerate(zip(generated, positions), 1):
            piece.update(ID=-index, Vertices=None)
            position.update(ID=-index, BlockPartID=-index, X=10_250_000, Y=index * 10_000_000)
        pending = list(zip(generated, positions))
        self.db.connection.execute(
            "CREATE TRIGGER reject_arc BEFORE INSERT ON BlockPart WHEN NEW.Shape='Quarter Circle' "
            "BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.save_block_placements(block_id, 2, [], {}, pending)
        self.assertEqual(len(self.db.block_parts(block_id)), 1)
        self.db.connection.execute("DROP TRIGGER reject_arc")
        self.db.save_block_placements(block_id, 2, [], {}, pending)
        self.assertEqual(len(self.db.block_parts(block_id)), 9)
        self.assertTrue(all(piece["Diameter"] == 3_000_000 for piece in self.db.block_parts(block_id)[1:]))

    def test_circular_design_matches_circle_and_covers_block_at_edges(self):
        cases = (("Circle", 10, 10, 10, 0, 0), ("Circle", 10, 12, 6, 1, 2),
                 ("Semicircle", 10, 5, 10, 0, 0), ("Semicircle", 10, 12, 6, 1, 9),
                 ("Semicircle", 10, 12, 6, 4, 0))
        for shape, width, height, diameter, left, top in cases:
            with self.subTest(shape=shape, left=left, top=top):
                units = 1_000_000
                parts, placements = circular_design(width * units, height * units, diameter * units,
                                                    left * units, top * units, shape, "Red", "White")
                pieces = [placed_shape(p, location) for p, location in zip(parts, placements)]
                target = box(0, 0, width, height)
                circle = Point(left + diameter / 2, top + diameter / 2).buffer(diameter / 2, quad_segs=64)
                if shape == "Semicircle":
                    circle = circle.intersection(box(0, 0, width, top + diameter / 2))
                colored = unary_union([g for p, g in zip(parts, pieces) if p["PartColor"] == "Red"])
                self.assertLess(colored.symmetric_difference(circle).area, 1e-10)
                self.assertLess(unary_union(pieces).symmetric_difference(target).area, 1e-10)
                self.assertLess(sum(g.area for g in pieces) - unary_union(pieces).area, 1e-10)

    def test_circular_design_invalid_or_stale_save_is_atomic(self):
        block_id = self.db.add_block(block())
        for revision, diameter, left, color in ((1, 3_000_001, 0, "Red"), (1, 6_000_000, 5_000_000, "Red"),
                                                (1, 6_000_000, 0, "invalid"), (2, 6_000_000, 0, "Red")):
            with self.subTest(revision=revision, diameter=diameter, left=left, color=color):
                with self.assertRaises(FieldError):
                    self.db.create_circular_design(block_id, revision, diameter, left, 0, "Circle", color, "White")
                self.assertEqual(self.db.get_block(block_id)["Revision"], 1)
                self.assertEqual(self.db.block_parts(block_id), [])
                self.assertEqual(self.db.block_placements(block_id), [])

        self.db.connection.execute(
            "CREATE TRIGGER reject_circle_part BEFORE INSERT ON BlockPart "
            "WHEN NEW.Shape='Quarter Circle' BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.create_circular_design(block_id, 1, 6_000_000, 0, 0, "Circle", "Red", "White")
        self.assertEqual(self.db.get_block(block_id)["Revision"], 1)
        self.assertEqual(self.db.block_parts(block_id), [])
        self.assertEqual(self.db.block_placements(block_id), [])

    def test_curved_shapes_support_bounding_box_entry(self):
        quarter = part(Shape="Quarter Circle", PartWidth="", PartLength="", Diameter="",
                       BoundingWidth="3", BoundingHeight="3")
        self.assertEqual(parse_part(part_from_bounding_box(quarter))["Diameter"], 6_000_000)
        corner = part(Shape="Curved Corner", PartWidth="", PartLength="", Diameter="6",
                      BoundingWidth="4", BoundingHeight="5")
        parsed = parse_part(part_from_bounding_box(corner))
        self.assertEqual((parsed["PartWidth"], parsed["PartLength"], parsed["Diameter"]),
                         (4_000_000, 5_000_000, 6_000_000))

    def test_parallelogram_dimensions_geometry_validation_and_mirroring(self):
        source = part(Shape="Parallelogram", NumberInBlock="1",
                      PartWidth="3", PartLength="2", SlantOffset="1")
        parsed = parse_part(source)
        self.assertEqual(part_bounding_box(parsed), ("4", "2"))
        self.assertAlmostEqual(finished_shape(parsed).area, 6)
        self.assertGreater(cutting_shape(parsed, 1, 250_000).area, 6)
        boxed = parse_part(part_from_bounding_box({**source, "BoundingWidth": "4", "BoundingHeight": "2"}))
        self.assertEqual(boxed, parsed)
        placement = {"X": 0, "Y": 0, "Rotation": 0, "Mirrored": False}
        normal = placed_shape(parsed, placement)
        mirrored = placed_shape(parsed, {**placement, "Mirrored": True})
        self.assertEqual(normal.bounds, mirrored.bounds)
        self.assertGreater(normal.symmetric_difference(mirrored).area, 0)
        for mode, value in (("side", "0"), ("side", "00.00"), ("box", "0")):
            with self.subTest(mode=mode, value=value), self.assertRaises(FieldError) as error:
                if mode == "side":
                    parse_part({**source, "SlantOffset": value})
                else:
                    part_from_bounding_box({**source, "BoundingWidth": "4", "BoundingHeight": "2",
                                            "SlantOffset": value})
            self.assertIn("Square or Rectangle", self.db.error_message(error.exception))
        with self.assertRaises(FieldError) as error:
            part_from_bounding_box({**source, "BoundingWidth": "1", "BoundingHeight": "2"})
        self.assertIn("less than Bounding Width", self.db.error_message(error.exception))
        for rotation in (0, 45, 90, 270):
            for mirror in (False, True):
                position = {"X": 4_000_000, "Y": 4_000_000, "Rotation": rotation, "Mirrored": mirror}
                shape = placed_shape(parsed, position)
                recovered, recovered_position = fit_linear_polygon(shape, parsed, position)
                self.assertEqual(recovered["Shape"], "Rhomboid")
                self.assertLess(shape.symmetric_difference(placed_shape(recovered, recovered_position)).area, 1e-5)

    def test_vertex_backed_rhomboid_fit_keeps_millionth_inch_position(self):
        source = part(PartWidth="4", PartLength="3", NumberInBlock="1")
        target = Polygon(((2, 1), (6, 2), (7, 5), (3, 4)))
        recovered, position = fit_linear_polygon(target, source)
        self.assertEqual(recovered["Shape"], "Rhomboid")
        self.assertIsNotNone(recovered["Vertices"])
        self.assertEqual((position["X"], position["Y"]), (2_000_000, 1_000_000))
        self.assertLess(target.symmetric_difference(placed_shape(recovered, position)).area, 1e-5)

    def test_version_20_upgrade_preserves_parts_and_adds_parallelogram(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        original = self.db.block_parts(block_id)
        with self.db.connection:
            self.db.connection.execute("ALTER TABLE BlockPart DROP COLUMN Vertices")
            self.db.connection.execute("ALTER TABLE BlockPart DROP COLUMN SlantOffset")
            self.db.connection.execute("DELETE FROM Dropdown WHERE TableName='Block Parts' "
                                       "AND FieldName='Shape' AND ListItem='Parallelogram'")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute("PRAGMA user_version=20")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(self.path)
        self.db = Database(self.path, upgrade=True)
        self.assertTrue(self.db.upgrade_backup.exists())
        self.assertEqual(self.db.block_parts(block_id), original)
        self.assertIn("Parallelogram", self.db.dropdown_choices("Shape", "Block Parts"))
        self.assertIn("Rhomboid", self.db.dropdown_choices("Shape", "Block Parts"))

    def test_bounding_box_calculates_dimensions_and_retains_precision(self):
        cases = (
            ("Right Triangle", "3", "4", {"SideA": 3_000_000, "SideB": 4_000_000, "SideC": 5_000_000}),
            ("Right Triangle", "4", "4", {"SideC": 5_656_854}),
            ("Isosceles Triangle", "6", "4", {"SideA": 6_000_000, "SideB": 5_000_000, "SideC": 5_000_000}),
            ("Circle", "3 1/2", "", {"Diameter": 3_500_000}),
            ("Semicircle", "4", "2", {"Diameter": 4_000_000}),
            ("Square", "2", "2", {"PartWidth": 2_000_000, "PartLength": 2_000_000}),
            ("Rectangle", "2", "3", {"PartWidth": 2_000_000, "PartLength": 3_000_000}),
        )
        for shape, width, height, expected in cases:
            with self.subTest(shape=shape, width=width, height=height):
                values = part_from_bounding_box(part(Shape=shape, BoundingWidth=width, BoundingHeight=height))
                parsed = parse_part(values)
                for name, value in expected.items():
                    self.assertEqual(parsed[name], value)
                actual_width, actual_height = part_bounding_box(parsed)
                self.assertEqual(actual_width, width)
                self.assertEqual(actual_height, height or width)
        self.assertEqual(parse_part(part_from_bounding_box(part(
            Shape="Right Triangle", BoundingWidth="0.000003", BoundingHeight="0.000004")))["SideC"], 5)

    def test_bounding_box_rejects_invalid_sizes_and_proportions(self):
        for shape, width, height in (("Circle", "4", "2"), ("Semicircle", "4", "3"),
                                     ("Square", "4", "3"), ("Right Triangle", "0", "4"),
                                     ("Isosceles Triangle", "4", ""), ("Circle", "bad", "")):
            with self.subTest(shape=shape, width=width, height=height), self.assertRaises(FieldError):
                part_from_bounding_box(part(Shape=shape, BoundingWidth=width, BoundingHeight=height))

    def test_equilateral_dimensions_geometry_and_grid(self):
        source = part(Shape="Equilateral Triangle", PartWidth="", PartLength="",
                      SideA="4", SideB="4", SideC="4")
        parsed = parse_part(source)
        geom = finished_shape(parsed)
        self.assertAlmostEqual(geom.area, 4 * (3 ** 0.5), places=6)
        self.assertEqual(part_bounding_box(parsed), ("4", "3.464102"))
        self.assertGreater(cutting_shape(parsed, 1, 250_000).area, geom.area)
        boxed = part_from_bounding_box({**source, "BoundingWidth": "4", "BoundingHeight": ""})
        self.assertEqual(parse_part(boxed), parsed)
        with self.assertRaises(FieldError):
            part_from_bounding_box({**source, "BoundingWidth": "4", "BoundingHeight": "3"})
        with self.assertRaises(FieldError) as error:
            parse_part({**source, "SideC": "3"})
        self.assertEqual(error.exception.details["reason"], "triangle_equilateral")
        base = {**parsed, "ID": 1}
        placement = {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 0, "Y": 0,
                     "Rotation": 0, "Mirrored": False}
        target = self.db.get_block(self.db.add_block(block()))
        self.assertIsNotNone(align_placement(target, [base], [placement], placement, 0, 0, SKETCH_GRID_STEP, 0))

    def test_new_unplaced_instances_are_staged_to_the_right_without_moving_existing_ones(self):
        block_id = self.db.add_block(block())
        part_id = self.db.save_block_part(block_id, 1, part(NumberInBlock="1"))
        self.db.save_block_part(block_id, 2, part(NumberInBlock="3"), part_id, unplaced=True)

        placements = self.db.block_placements(block_id)
        self.assertEqual([(placement["X"], placement["Y"]) for placement in placements], [
            (0, 0),
            (10_250_000, 0),
            (10_250_000, 10_250_000),
        ])

    def test_triangle_validation_messages_identify_the_problem(self):
        for shape, sides, expected in (
                ("Isosceles Triangle", ("1", "11", "1"), "cannot be built"),
                ("Isosceles Triangle", ("3", "4", "5"), "at least two sides"),
                ("Right Triangle", ("3", "4", "6"), "Pythagorean"),
                ("Equilateral Triangle", ("3", "3", "4"), "All three sides")):
            values = part(Shape=shape, PartWidth="", PartLength="",
                          SideA=sides[0], SideB=sides[1], SideC=sides[2])
            with self.subTest(shape=shape), self.assertRaises(FieldError) as error:
                parse_part(values)
            message = self.db.error_message(error.exception)
            self.assertIn(expected.lower(), message.lower())
            self.assertNotIn("choose a value from the list", message.lower())

    def test_equilateral_choice_added_to_existing_database_without_changing_defaults(self):
        with self.db.connection:
            self.db.connection.execute(
                "DELETE FROM Dropdown WHERE TableName='Block Parts' AND FieldName='Shape' "
                "AND ListItem='Equilateral Triangle'")
            self.db.connection.execute(
                "UPDATE Dropdown SET Def=1 WHERE TableName='Block Parts' AND FieldName='Shape' "
                "AND ListItem='Circle'")
        self.db.close()
        self.db = Database(self.path)
        self.assertIn("Equilateral Triangle", self.db.dropdown_choices("Shape", "Block Parts"))
        self.assertEqual(self.db.dropdown_default("Shape", "Block Parts"), "Circle")
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.dropdown_default("Shape", "Block Parts"), "Circle")

    def test_bounding_triangle_preserves_sketch_alignment_and_cutting_offsets(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part_from_bounding_box(part(
            Shape="Right Triangle", BoundingWidth="10", BoundingHeight="10")))
        parts = self.db.block_parts(block_id)
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, placements[1]["ID"], 0, 0, 180, False)
        placements = self.db.block_placements(block_id)
        current = self.db.get_block(block_id)
        self.assertEqual(validate_layout(current, parts, placements), [])
        self.assertIsNotNone(align_placement(current, parts, placements, placements[0],
                                             0, 0, SKETCH_GRID_STEP, 0))
        cut = cutting_shape(parts[0], 1, current["SeamAllowance"])
        self.assertGreater(cut.area, finished_shape(parts[0]).area)
        self.assertLess(cut.bounds[0], 0)
        self.assertGreater(cut.bounds[2], 10)

    def test_saved_template_creates_scaled_independent_block_with_groups(self):
        template_id = self.db.add_template(block(BlockName="Custom"))
        self.db.save_block_part(template_id, 1, part())
        placements = self.db.block_placements(template_id)
        self.db.save_block_placement(template_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.save_block_fabric_rule(template_id, 3, "Grouped",
                                       {placements[0]["ID"]: "Same", placements[1]["ID"]: "Same"})
        self.assertNotIn(template_id, [row["ID"] for row in self.db.blocks()])
        self.assertIn(template_id, [row["ID"] for row in self.db.blocks(templates=True)])
        block_id = self.db.create_block_from_saved_template(
            template_id, block(FinishedWidth="20", FinishedLength="20"))
        self.assertEqual(self.db.block_parts(block_id)[0]["PartWidth"], 10_000_000)
        new_placements = self.db.block_placements(block_id)
        self.assertEqual(new_placements[1]["X"], 10_000_000)
        self.assertEqual(self.db.block_fabric_rule(block_id)["groups"],
                         {p["ID"]: "Same" for p in new_placements})
        resized = self.db.create_block_from_saved_template(
            template_id, block(FinishedWidth="20", FinishedLength="10"))
        self.assertEqual(self.db.block_parts(resized)[0]["PartWidth"], 10_000_000)
        self.assertEqual(self.db.block_parts(resized)[0]["PartLength"], 10_000_000)
        self.db.delete_block(template_id, 4)
        self.assertEqual(len(self.db.block_parts(block_id)), 1)

    def test_builtin_templates_are_editable_and_seeded_only_once(self):
        templates = {row["BlockName"]: row for row in self.db.blocks(templates=True)}
        self.assertEqual(set(templates), set(BLOCK_TEMPLATES))
        chosen = templates["Flying Geese"]
        self.db.update_block(chosen["ID"], chosen["Revision"], block(
            BlockName="My geese", Description="Customized"))
        deleted = templates["Four Patch"]
        self.db.delete_block(deleted["ID"], deleted["Revision"])
        self.db.close()
        self.db = Database(self.path)
        names = {row["BlockName"] for row in self.db.blocks(templates=True)}
        self.assertIn("My geese", names)
        self.assertNotIn("Four Patch", names)
        self.assertEqual(len(names), len(BLOCK_TEMPLATES) - 1)

    def test_existing_template_name_is_preserved_when_builtins_are_first_seeded(self):
        for row in self.db.blocks(templates=True):
            self.db.delete_block(row["ID"], row["Revision"])
        existing = self.db.add_template(block(BlockName="Flying Geese", Description="My custom design"))
        with self.db.connection:
            self.db.connection.execute("DELETE FROM ScreenState WHERE ScreenName='BuiltInTemplatesSeeded'")
        self.db.close()
        self.db = Database(self.path)
        templates = self.db.blocks(templates=True)
        self.assertEqual(self.db.get_template(existing)["Description"], "My custom design")
        self.assertIn("Flying Geese (Built-in)", {row["BlockName"] for row in templates})
        self.assertEqual(len({row["BlockName"].casefold() for row in templates}), len(templates))

    def test_builtin_templates_support_safe_independent_width_and_height(self):
        for template in self.db.blocks(templates=True):
            with self.subTest(template=template["BlockName"]):
                block_id = self.db.create_block_from_saved_template(
                    template["ID"], block(FinishedWidth="8", FinishedLength="12"))
                self.assertEqual(validate_layout(self.db.get_block(block_id), self.db.block_parts(block_id),
                                                 self.db.block_placements(block_id)), [])

    def test_independent_resize_converts_squares_and_preserves_groups(self):
        template_id = self.db.add_template(block(BlockName="Four square pieces"))
        self.db.save_block_part(template_id, 1, part(Shape="Square", PartWidth="5", PartLength="5",
                                                    NumberInBlock="4"))
        placements = self.db.block_placements(template_id)
        for revision, (placement, (x, y)) in enumerate(zip(placements, (
                (0, 0), (5_000_000, 0), (0, 5_000_000), (5_000_000, 5_000_000))), 2):
            self.db.save_block_placement(template_id, revision, placement["ID"], x, y, 0, False)
        self.db.save_block_fabric_rule(template_id, 6, "Grouped",
                                       {p["ID"]: "Same" for p in placements})
        block_id = self.db.create_block_from_saved_template(
            template_id, block(FinishedWidth="8", FinishedLength="12"))
        parts = self.db.block_parts(block_id)
        self.assertEqual([(p["Shape"], p["PartWidth"], p["PartLength"], p["NumberInBlock"]) for p in parts],
                         [("Rectangle", 4_000_000, 6_000_000, 4)])
        self.assertEqual(len(self.db.block_fabric_rule(block_id)["groups"]), 4)
        self.assertEqual(validate_layout(self.db.get_block(block_id), parts,
                                         self.db.block_placements(block_id)), [])

    def test_independent_resize_rejects_curves_and_unrepresentable_shapes_atomically(self):
        curved = self.db.add_template(block(BlockName="Circle"))
        self.db.save_block_part(curved, 1, part(Shape="Circle", PartWidth="", PartLength="", Diameter="5"))
        rotated = self.db.add_template(block(BlockName="Rotated"))
        self.db.save_block_part(rotated, 1, part(NumberInBlock="1"))
        placement = self.db.block_placements(rotated)[0]
        self.db.save_block_placement(rotated, 2, placement["ID"], 0, 0, 45, False)
        before = len(self.db.blocks())
        for template_id in (curved, rotated):
            with self.subTest(template=template_id), self.assertRaises(FieldError):
                self.db.create_block_from_saved_template(template_id, block(FinishedWidth="8", FinishedLength="12"))
        self.assertEqual(len(self.db.blocks()), before)

    def test_version_17_upgrade_adds_templates_without_losing_blocks(self):
        block_id = self.db.add_block(block())
        self.db.close()
        connection = sqlite3.connect(self.path)
        try:
            connection.execute("DROP TABLE TemplateSetMember")
            connection.execute("DROP TABLE TemplateSet")
            connection.execute("DROP TABLE BlockTemplate")
            connection.execute("ALTER TABLE BlockPart DROP COLUMN Vertices")
            connection.execute("ALTER TABLE BlockPart DROP COLUMN SlantOffset")
            connection.execute("ALTER TABLE BlockPart DROP COLUMN Applique")
            connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            connection.execute("PRAGMA user_version=17")
            connection.commit()
        finally:
            connection.close()
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.get_block(block_id)["BlockName"], "Test")
        template_id = self.db.add_template(block(BlockName="New template"))
        self.assertEqual(self.db.get_template(template_id)["BlockName"], "New template")

    def test_v19_upgrade_defaults_existing_parts_to_non_applique(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(NumberInBlock="1"))
        self.db.close()
        connection = sqlite3.connect(self.path)
        try:
            connection.execute("ALTER TABLE BlockPart DROP COLUMN Vertices")
            connection.execute("ALTER TABLE BlockPart DROP COLUMN SlantOffset")
            connection.execute("ALTER TABLE BlockPart DROP COLUMN Applique")
            connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            connection.execute("PRAGMA user_version=19")
            connection.commit()
        finally:
            connection.close()
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.block_parts(block_id)[0]["Applique"], 0)

    def test_validated_layout_approval_is_immutable_and_copy_is_independent(self):
        block_id = self.db.add_block(block())
        part_id = self.db.save_block_part(block_id, 1, part())
        placements = self.db.block_placements(block_id)
        with self.assertRaises(FieldError):
            self.db.approve_block(block_id, 2)
        self.db.save_block_placement(block_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        self.assertEqual(self.db.get_block(block_id)["Status"], "Approved")
        for action in (lambda: self.db.update_block(block_id, 4, block()),
                       lambda: self.db.delete_block_part(block_id, 4, part_id),
                       lambda: self.db.delete_block(block_id, 4)):
            with self.assertRaises(FieldError):
                action()
        new_id = self.db.copy_block(block_id)
        self.assertEqual(self.db.get_block(new_id)["ParentID"], block_id)
        self.assertEqual(len(self.db.block_placements(new_id)), 2)
        self.db.update_block(new_id, 1, block(BlockName="New"))
        self.assertEqual(self.db.get_block(block_id)["BlockName"], "Test")

    def test_stale_edits_and_invalid_geometry_are_rejected(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        with self.assertRaises(FieldError):
            self.db.update_block(block_id, 1, block())
        issues = validate_layout(self.db.get_block(block_id), self.db.block_parts(block_id),
                                 self.db.block_placements(block_id))
        self.assertIn("Parts overlap.", issues)
        self.assertIn("Parts do not completely cover the block.", issues)
        for invalid in (
            part(Shape="Square"), part(Shape="Right Triangle", PartWidth="", PartLength="",
                                         SideA="3", SideB="4", SideC="6"),
            part(Shape="Isosceles Triangle", PartWidth="", PartLength="", SideA="1", SideB="2", SideC="4"),
            part(NumberInBlock="0"),
        ):
            with self.assertRaises(FieldError):
                parse_part(invalid)

    def test_shapes_have_actual_seam_offsets_and_scale_does_not_change_allowance(self):
        rectangle = parse_part(part())
        geom = cutting_shape(rectangle, 2, 250_000)
        self.assertAlmostEqual(geom.bounds[2] - geom.bounds[0], 10.5)
        self.assertAlmostEqual(geom.bounds[3] - geom.bounds[1], 20.5)
        triangle = parse_part(part(Shape="Right Triangle", PartWidth="", PartLength="",
                                   SideA="3", SideB="4", SideC="5"))
        self.assertGreater(cutting_shape(triangle, 1, 250_000).area, finished_shape(triangle).area)
        circle = parse_part(part(Shape="Circle", PartWidth="", PartLength="", Diameter="4"))
        self.assertAlmostEqual(cutting_shape(circle, 1, 250_000).bounds[2]
                               - cutting_shape(circle, 1, 250_000).bounds[0], 4.5, places=3)

    def test_applique_parts_overlay_supported_base_parts_without_affecting_base_coverage(self):
        block_id = self.db.add_template(block())
        self.db.save_block_part(block_id, 1, part(NumberInBlock="1", PartWidth="10", PartLength="10"))
        self.db.save_block_part(block_id, 2, part(
            PartName="Applique", NumberInBlock="1", PartWidth="2", PartLength="2", Applique="Yes"))
        parts = self.db.block_parts(block_id)
        placements = self.db.block_placements(block_id)
        self.assertEqual(parts[0]["Applique"], 0)
        self.assertEqual(parts[1]["Applique"], 1)
        self.assertEqual(validate_layout(self.db.get_block(block_id), parts, placements), [])
        placements[1]["X"] = 9_000_000
        self.assertIn("Applique parts must be completely supported by base parts.",
                      validate_layout(self.db.get_block(block_id), parts, placements))
        document = self.db.template_exchange(block_id)
        self.assertEqual(document["parts"][1]["values"]["Applique"], "Yes")
        document["block"]["BlockName"] = "Imported"
        imported_id = self.db.import_template(document)
        self.assertEqual(self.db.block_parts(imported_id)[1]["Applique"], 1)

    def test_grid_snaps_placement_without_rounding_dimensions_or_rotation(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(NumberInBlock="1", PartWidth="1.03", PartLength="2"))
        parts = self.db.block_parts(block_id)
        moving = self.db.block_placements(block_id)[0]
        moving["Rotation"] = 45
        aligned = align_placement(
            self.db.get_block(block_id), parts, [moving], moving, 1_190_000, 1_060_000, SKETCH_GRID_STEP, 0)
        self.assertIsNotNone(aligned)
        self.assertEqual((aligned["X"], aligned["Y"]), (1_250_000, 1_000_000))
        shape = placed_shape(parts[0], aligned)
        self.assertAlmostEqual(shape.area, 2.06, places=6)

    def test_auto_grid_uses_bounding_boxes_with_eighth_floor(self):
        for width, expected in (("4", 1_000_000), ("4.5", 500_000), ("4.25", 250_000),
                                ("4.125", 125_000), ("4.03", 1_000_000), ("4.19", 250_000)):
            self.assertEqual(automatic_grid_step([parse_part(part(PartWidth=width))]), expected)
        triangle = parse_part(part(Shape="Right Triangle", PartWidth="", PartLength="",
                                   SideA="1", SideB="1", SideC="1.414214"))
        self.assertEqual(automatic_grid_step([triangle]), 1_000_000)
        triangle = parse_part(part(Shape="Equilateral Triangle", PartWidth="", PartLength="",
                                   SideA="4", SideB="4", SideC="4"))
        self.assertEqual(automatic_grid_step([triangle]), 500_000)

    def test_all_block_edges_snap_off_grid_without_changing_shape(self):
        target = self.db.get_block(self.db.add_block(block(FinishedWidth="10.03", FinishedLength="10.03")))
        p = {**parse_part(part(PartWidth="2", PartLength="2", NumberInBlock="1")), "ID": 1}
        moving = {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 0, "Y": 0,
                  "Rotation": 0, "Mirrored": False}
        for x, y, expected in ((.03, 3.02, (0, 3_000_000)), (3.02, .03, (3_000_000, 0)),
                                (8, 3.02, (8_030_000, 3_000_000)),
                                (3.02, 8, (3_000_000, 8_030_000)), (8, 8, (8_030_000, 8_030_000))):
            result = align_placement(target, [p], [moving], moving, round(x * 1e6), round(y * 1e6),
                                     SKETCH_GRID_STEP, .1)
            self.assertEqual((result["X"], result["Y"]), expected)
        result = align_placement(target, [p], [moving], moving, 8_000_000, 3_400_000, 1_000_000, .1)
        self.assertEqual((result["X"], result["Y"]), (8_030_000, 3_000_000))

    def test_equilateral_snaps_to_eighth_and_exact_off_grid_edge(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="4", PartLength="2.03", NumberInBlock="1"))
        self.db.save_block_part(block_id, 2, part(
            Shape="Equilateral Triangle", PartWidth="", PartLength="", SideA="4", SideB="4", SideC="4",
            NumberInBlock="1"))
        parts = self.db.block_parts(block_id)
        first, moving = self.db.block_placements(block_id)
        target = self.db.get_block(block_id)
        free = align_placement(target, parts, [moving], moving, 1_190_000, 3_690_000, SKETCH_GRID_STEP, 0)
        self.assertEqual((free["X"], free["Y"]), (1_250_000, 3_750_000))
        snapped = align_placement(target, parts, [first, moving], moving, 0, 2_060_000, SKETCH_GRID_STEP, 0.1)
        self.assertEqual((snapped["X"], snapped["Y"]), (0, 2_030_000))
        a = placed_shape(parts[0], first)
        b = placed_shape(parts[1], snapped)
        self.assertLess(a.intersection(b).area, 1e-10)
        self.assertAlmostEqual(a.boundary.intersection(b.boundary).length, 4)
        self.assertEqual(parts[1]["SideA"], 4_000_000)

    def test_snap_aligns_nearest_part_corners_off_grid(self):
        target = self.db.get_block(self.db.add_block(block()))
        fixed_part = {**parse_part(part(PartWidth="2", PartLength="2", NumberInBlock="1")), "ID": 1}
        moving_part = {**parse_part(part(PartWidth="1", PartLength="2", NumberInBlock="1")), "ID": 2}
        fixed = {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 2_030_000, "Y": 2_060_000,
                 "Rotation": 0, "Mirrored": False}
        moving = {"ID": 2, "BlockPartID": 2, "Instance": 1, "X": 4_060_000, "Y": 2_100_000,
                  "Rotation": 0, "Mirrored": False}
        result = align_placement(target, [fixed_part, moving_part], [fixed, moving], moving,
                                 moving["X"], moving["Y"], SKETCH_GRID_STEP, .1)
        self.assertEqual((result["X"], result["Y"]), (4_030_000, 2_060_000))

    def test_snap_combines_edges_from_two_adjacent_parts(self):
        target = self.db.get_block(self.db.add_block(block()))
        vertical = {**parse_part(part(PartWidth="2", PartLength="1", NumberInBlock="1")), "ID": 1}
        horizontal = {**parse_part(part(PartWidth="1", PartLength="2", NumberInBlock="1")), "ID": 2}
        moving_part = {**parse_part(part(PartWidth="2", PartLength="2", NumberInBlock="1")), "ID": 3}
        fixed = [
            {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 2_030_000, "Y": 4_500_000,
             "Rotation": 0, "Mirrored": False},
            {"ID": 2, "BlockPartID": 2, "Instance": 1, "X": 4_500_000, "Y": 2_040_000,
             "Rotation": 0, "Mirrored": False},
        ]
        moving = {"ID": 3, "BlockPartID": 3, "Instance": 1, "X": 4_060_000, "Y": 4_070_000,
                  "Rotation": 0, "Mirrored": False}
        result = align_placement(target, [vertical, horizontal, moving_part], [*fixed, moving], moving,
                                 moving["X"], moving["Y"], SKETCH_GRID_STEP, .1)
        self.assertEqual((result["X"], result["Y"]), (4_030_000, 4_040_000))
        too_far = align_placement(target, [vertical, horizontal, moving_part], [*fixed, moving], moving,
                                  4_110_000, 4_120_000, SKETCH_GRID_STEP, .1)
        self.assertNotEqual((too_far["X"], too_far["Y"]), (4_030_000, 4_040_000))

    def test_snap_combines_block_edge_with_adjacent_part(self):
        target = self.db.get_block(self.db.add_block(block()))
        fixed_part = {**parse_part(part(PartWidth="2", PartLength="2", NumberInBlock="1")), "ID": 1}
        moving_part = {**parse_part(part(PartWidth="2", PartLength="2", NumberInBlock="1")), "ID": 2}
        fixed = {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 1_000_000, "Y": 2_030_000,
                 "Rotation": 0, "Mirrored": False}
        moving = {"ID": 2, "BlockPartID": 2, "Instance": 1, "X": 40_000, "Y": 4_070_000,
                  "Rotation": 0, "Mirrored": False}
        result = align_placement(target, [fixed_part, moving_part], [fixed, moving], moving,
                                 moving["X"], moving["Y"], SKETCH_GRID_STEP, .1)
        self.assertEqual((result["X"], result["Y"]), (0, 4_030_000))

    def test_corner_snap_prefers_nearest_part_and_respects_rotation(self):
        target = self.db.get_block(self.db.add_block(block()))
        fixed_part = {**parse_part(part(PartWidth="2", PartLength="2", NumberInBlock="1")), "ID": 1}
        moving_part = {**parse_part(part(PartWidth="1", PartLength="2", NumberInBlock="1")), "ID": 2}
        fixed = [
            {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 2_050_000, "Y": 2_040_000,
             "Rotation": 0, "Mirrored": False},
            {"ID": 2, "BlockPartID": 2, "Instance": 1, "X": 6_100_000, "Y": 3_100_000,
             "Rotation": 0, "Mirrored": False},
        ]
        moving = {"ID": 3, "BlockPartID": 2, "Instance": 1, "X": 4_060_000, "Y": 2_100_000,
                  "Rotation": 90, "Mirrored": True}
        result = align_placement(target, [fixed_part, moving_part], [*fixed, moving], moving,
                                 moving["X"], moving["Y"], SKETCH_GRID_STEP, .1)
        self.assertEqual((result["X"], result["Y"], result["Rotation"], result["Mirrored"]),
                         (4_050_000, 2_040_000, 90, True))

    def test_corner_snap_uses_triangle_vertex_not_bounding_box(self):
        target = self.db.get_block(self.db.add_block(block()))
        triangle = {**parse_part(part(Shape="Equilateral Triangle", PartWidth="", PartLength="",
                                      SideA="4", SideB="4", SideC="4", NumberInBlock="1")), "ID": 1}
        rectangle = {**parse_part(part(PartWidth="1", PartLength="1", NumberInBlock="1")), "ID": 2}
        fixed = {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 2_000_000, "Y": 2_000_000,
                 "Rotation": 0, "Mirrored": False}
        moving = {"ID": 2, "BlockPartID": 2, "Instance": 1, "X": 4_040_000, "Y": 5_500_000,
                  "Rotation": 0, "Mirrored": False}
        result = align_placement(target, [triangle, rectangle], [fixed, moving], moving,
                                 moving["X"], moving["Y"], SKETCH_GRID_STEP, .1)
        self.assertEqual((result["X"], result["Y"]), (4_000_000, 5_464_102))
        self.assertLess(placed_shape(triangle, fixed).intersection(placed_shape(rectangle, result)).area, 1e-10)

    def test_multi_part_snap_never_introduces_overlap(self):
        target = self.db.get_block(self.db.add_block(block()))
        vertical = {**parse_part(part(PartWidth="2", PartLength="1", NumberInBlock="1")), "ID": 1}
        horizontal = {**parse_part(part(PartWidth="1", PartLength="2", NumberInBlock="1")), "ID": 2}
        moving_part = {**parse_part(part(PartWidth="2", PartLength="2", NumberInBlock="1")), "ID": 3}
        blocker = {**parse_part(part(PartWidth="0.04", PartLength="0.04", NumberInBlock="1")), "ID": 4}
        fixed = [
            {"ID": 1, "BlockPartID": 1, "Instance": 1, "X": 2_030_000, "Y": 4_500_000,
             "Rotation": 0, "Mirrored": False},
            {"ID": 2, "BlockPartID": 2, "Instance": 1, "X": 4_500_000, "Y": 2_040_000,
             "Rotation": 0, "Mirrored": False},
            {"ID": 4, "BlockPartID": 4, "Instance": 1, "X": 4_000_000, "Y": 4_010_000,
             "Rotation": 0, "Mirrored": False},
        ]
        moving = {"ID": 3, "BlockPartID": 3, "Instance": 1, "X": 4_060_000, "Y": 4_070_000,
                  "Rotation": 0, "Mirrored": False}
        result = align_placement(target, [vertical, horizontal, moving_part, blocker], [*fixed, moving], moving,
                                 moving["X"], moving["Y"], SKETCH_GRID_STEP, .1)
        self.assertIsNotNone(result)
        self.assertNotEqual((result["X"], result["Y"]), (4_030_000, 4_040_000))
        for fixed_part, placement in zip((vertical, horizontal, blocker), fixed):
            self.assertLess(placed_shape(moving_part, result).intersection(
                placed_shape(fixed_part, placement)).area, 1e-10)

    def test_snap_matches_diagonal_edges_and_rejects_overlap(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(
            Shape="Right Triangle", PartWidth="", PartLength="", SideA="4", SideB="4", SideC="5.656854"))
        parts = self.db.block_parts(block_id)
        first, moving = self.db.block_placements(block_id)
        moving["Rotation"] = 180
        target = self.db.get_block(block_id)
        snapped = align_placement(target, parts, [first, moving], moving,
                                  20_000, 20_000, SKETCH_GRID_STEP, 0.1)
        self.assertEqual((snapped["X"], snapped["Y"]), (0, 0))
        a, b = placed_shape(parts[0], first), placed_shape(parts[0], snapped)
        self.assertLess(a.intersection(b).area, 0.00001)
        self.assertLess(a.boundary.distance(b.boundary), 0.00001)
        moving["Rotation"] = 0
        self.assertIsNone(align_placement(target, parts, [first, moving], moving,
                                         0, 0, SKETCH_GRID_STEP, 0))

    def test_scaled_edge_snaps_preserve_applique_support(self):
        block_id = self.db.add_block(block(Scale="200"))
        self.db.save_block_part(block_id, 1, part(PartWidth="4", PartLength="4", NumberInBlock="1"))
        self.db.save_block_part(block_id, 2, part(PartWidth="2", PartLength="2", NumberInBlock="1",
                                                  Applique="Yes"))
        parts = self.db.block_parts(block_id)
        first, applique = self.db.block_placements(block_id)
        target = self.db.get_block(block_id)
        result = align_placement(target, parts, [first, applique], applique,
                                 1_940_000, 1_000_000, SKETCH_GRID_STEP, 0.15)
        self.assertEqual((result["X"], result["Y"]), (2_000_000, 1_000_000))
        self.assertIsNone(align_placement(target, parts, [first, applique], applique,
                                         4_000_000, 4_000_000, SKETCH_GRID_STEP, 0))

    def test_slightly_overlapping_circles_snap_to_true_tangent(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(Shape="Circle", PartWidth="", PartLength="", Diameter="2.03"))
        parts = self.db.block_parts(block_id)
        first, moving = self.db.block_placements(block_id)
        snapped = align_placement(self.db.get_block(block_id), parts, [first, moving], moving,
                                  2_000_000, 0, SKETCH_GRID_STEP, 0.1)
        self.assertEqual((snapped["X"], snapped["Y"]), (2_030_000, 0))
        a, b = placed_shape(parts[0], first), placed_shape(parts[0], snapped)
        self.assertLess(a.intersection(b).area, 1e-10)
        self.assertAlmostEqual(a.distance(b), 0)

    def test_templates_create_complete_editable_layouts(self):
        for name in BLOCK_TEMPLATES:
            for width, length, scale in (("12", "12", "100"), ("12", "10", "10000")):
                with self.subTest(template=name, size=(width, length), scale=scale):
                    block_id = self.db.create_block_template(
                        name, block(BlockName="Ignored", FinishedWidth=width,
                                    FinishedLength=length, Scale=scale))
                    current = self.db.get_block(block_id)
                    self.assertEqual(current["BlockName"], name)
                    self.assertEqual(current["Status"], "Draft")
                    self.assertGreater(len(self.db.block_parts(block_id)), 1)
                    self.assertEqual(validate_layout(
                        current, self.db.block_parts(block_id), self.db.block_placements(block_id)), [])
                    self.db.approve_block(block_id, current["Revision"])

    def test_template_fabric_rules_copy_and_individual_groups(self):
        for name in BLOCK_TEMPLATES:
            block_id = self.db.create_block_template(name, block())
            rule = self.db.block_fabric_rule(block_id)
            self.assertEqual(rule["mode"], "Distinct" if name.startswith("Log Cabin") else "Grouped")
            if not name.startswith("Log Cabin"):
                self.assertEqual(len(rule["groups"]), len(self.db.block_placements(block_id)))
                copy_id = self.db.copy_block(block_id)
                self.assertEqual(sorted(rule["groups"].values()),
                                 sorted(self.db.block_fabric_rule(copy_id)["groups"].values()))
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placements = self.db.block_placements(block_id)
        self.db.save_block_fabric_rule(block_id, 2, "Distinct", {placements[0]["ID"]: "Same"})
        self.assertEqual(self.db.block_fabric_rule(block_id),
                         {"mode": "Distinct", "groups": {placements[0]["ID"]: "Same"}})
        with self.assertRaises(FieldError):
            self.db.save_block_fabric_rule(block_id, 2, "Grouped", {})
        with self.assertRaises(FieldError):
            self.db.save_block_fabric_rule(block_id, 3, "Grouped", {999999: "Same"})
        self.db.save_block_fabric_rule(block_id, 3, "Legacy", {placements[0]["ID"]: "Same"})
        self.assertEqual(self.db.block_fabric_rule(block_id),
                         {"mode": "Legacy", "groups": {placements[0]["ID"]: "Same"}})

    def test_v16_upgrade_preserves_blocks_and_plans_with_legacy_rule(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        with self.db.connection:
            self.db.connection.execute("DROP TABLE PlacementFabricGroup")
            self.db.connection.execute("DROP TABLE BlockFabricRule")
            self.db.connection.execute("ALTER TABLE BlockPart DROP COLUMN Vertices")
            self.db.connection.execute("ALTER TABLE BlockPart DROP COLUMN SlantOffset")
            self.db.connection.execute("ALTER TABLE BlockPart DROP COLUMN Applique")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute("PRAGMA user_version=16")
        self.db.close()
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.block_fabric_rule(block_id), {"mode": "Legacy", "groups": {}})
        self.assertEqual(len(self.db.block_parts(block_id)), 1)
        self.assertEqual(self.db.block_parts(block_id)[0]["Applique"], 0)

    def test_log_cabin_spiral_light_dark_ranges_and_square_original(self):
        spiral_id = self.db.create_block_template(
            "Log Cabin (Spiral)", block(FinishedWidth="12.000001", FinishedLength="10"))
        parts = {p["PartName"]: p for p in self.db.block_parts(spiral_id)}
        self.assertEqual(len(parts), 9)
        self.assertEqual(parts["Center"]["Shape"], "Rectangle")
        self.assertEqual((parts["Center"]["PartWidth"], parts["Center"]["PartLength"]),
                         (2_400_000, 2_000_000))
        self.assertEqual((parts["Center"]["MinimumColorValue"], parts["Center"]["MaximumColorValue"]),
                         (None, None))
        for side in ("top", "left", "bottom", "right"):
            for ring in ("Inner", "Outer"):
                item = parts[f"{ring} {side} log"]
                expected = ("White", 1, 4) if side in ("top", "left") else ("Black", 7, 10)
                self.assertEqual((item["PartColor"], item["MinimumColorValue"], item["MaximumColorValue"]),
                                 expected)
        placements = {p["BlockPartID"]: p for p in self.db.block_placements(spiral_id)}
        # The inner bottom and left logs continue around the preceding logs, not concentric rings.
        center = parts["Center"]
        bottom, left = parts["Inner bottom log"], parts["Inner left log"]
        self.assertEqual(placements[bottom["ID"]]["X"], placements[center["ID"]]["X"])
        self.assertEqual(placements[left["ID"]]["Y"], placements[center["ID"]]["Y"])
        self.assertEqual(validate_layout(self.db.get_block(spiral_id), list(parts.values()),
                                         list(placements.values())), [])
        square_id = self.db.create_block_template("Log Cabin (Square)", block())
        square = {p["PartName"]: p for p in self.db.block_parts(square_id)}
        self.assertEqual(square["Inner top log"]["PartColor"], "Red")
        self.assertEqual(square["Inner bottom log"]["PartColor"], "Red")
        self.assertEqual(square["Outer top log"]["PartColor"], "Blue")
        self.assertIsNone(square["Outer top log"]["MinimumColorValue"])
        self.db.approve_block(spiral_id, 1)
        copy_id = self.db.copy_block(spiral_id)
        copied = {p["PartName"]: p for p in self.db.block_parts(copy_id)}
        self.assertEqual(copied["Inner right log"]["MinimumColorValue"], 7)
        self.assertEqual(copied["Inner right log"]["MaximumColorValue"], 10)

    def test_spiral_center_follows_block_proportions_and_preserves_saved_blocks(self):
        existing = self.db.add_block(block(BlockName="Existing"))
        self.db.save_block_part(existing, 1, part(PartName="Existing center", Shape="Square",
                                                 NumberInBlock="1", PartWidth="2", PartLength="2"))
        before = self.db.block_parts(existing)
        for width, length, center_width, center_length, shape in (
                ("12", "10", 2_400_000, 2_000_000, "Rectangle"),
                ("10", "12", 2_000_000, 2_400_000, "Rectangle"),
                ("12", "12", 2_400_000, 2_400_000, "Square")):
            with self.subTest(width=width, length=length):
                block_id = self.db.create_block_template(
                    "Log Cabin (Spiral)", block(FinishedWidth=width, FinishedLength=length))
                parts = self.db.block_parts(block_id)
                center = next(item for item in parts if item["PartName"] == "Center")
                self.assertEqual((center["Shape"], center["PartWidth"], center["PartLength"]),
                                 (shape, center_width, center_length))
                self.assertEqual(validate_layout(self.db.get_block(block_id), parts,
                                                 self.db.block_placements(block_id)), [])
        self.assertEqual(self.db.block_parts(existing), before)

    def test_color_value_range_requires_valid_ordered_pair(self):
        for minimum, maximum in (("1", ""), ("", "4"), ("5", "4"), ("0", "4"), ("1", "11")):
            with self.subTest(minimum=minimum, maximum=maximum), self.assertRaises(FieldError):
                parse_part(part(MinimumColorValue=minimum, MaximumColorValue=maximum))
        parsed = parse_part(part(MinimumColorValue="1", MaximumColorValue="10"))
        self.assertEqual((parsed["MinimumColorValue"], parsed["MaximumColorValue"]), (1, 10))
        with self.assertRaises(FieldError) as raised:
            parse_part(part(MinimumColorValue="8", MaximumColorValue="2"))
        self.assertIn("minimum cannot exceed the maximum", self.db.error_message(raised.exception))

    def test_unknown_template_does_not_create_a_block(self):
        with self.assertRaises(FieldError):
            self.db.create_block_template("Unknown", block())
        self.assertEqual(self.db.blocks(), [])

    def test_large_block_does_not_accept_small_physical_gap(self):
        block_id = self.db.add_block(block(FinishedWidth="1000", FinishedLength="1000"))
        self.db.save_block_part(block_id, 1, part(NumberInBlock="1", PartWidth="999.999",
                                                  PartLength="1000"))
        issues = validate_layout(self.db.get_block(block_id), self.db.block_parts(block_id),
                                 self.db.block_placements(block_id))
        self.assertIn("Parts do not completely cover the block.", issues)
        with self.assertRaises(FieldError):
            self.db.approve_block(block_id, 2)

    def test_block_sets_persist_and_remove_deleted_members_without_affecting_fabric(self):
        first = self.db.add_block(block(BlockName="Alpha"))
        second = self.db.add_block(block(BlockName="Beta"))
        set_id = self.db.save_set("Project", [first, second], "QuiltBlock")
        self.db.save_sort((("Scale", "desc"),), "QuiltBlockSort")
        self.db.delete_block(first, 1)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.set_members(set_id, "QuiltBlock"), [second])
        self.assertEqual(self.db.load_sort("QuiltBlockSort"), (("Scale", "desc"), ("ID", "asc")))
        self.assertEqual(self.db.sets(), [])

    def test_failed_part_save_rolls_back_and_stale_instances_cannot_update(self):
        block_id = self.db.add_block(block())
        self.db.connection.execute(
            "CREATE TRIGGER FailPlacement BEFORE INSERT ON BlockPartPlacement "
            "BEGIN SELECT RAISE(ABORT, 'placement failed'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.save_block_part(block_id, 1, part())
        self.assertEqual(self.db.block_parts(block_id), [])
        self.assertEqual(self.db.get_block(block_id)["Revision"], 1)
        self.db.connection.execute("DROP TRIGGER FailPlacement")
        self.db.save_block_part(block_id, 1, part())
        other = Database(self.path)
        try:
            other.update_block(block_id, 2, block(BlockName="Changed"))
            with self.assertRaises(FieldError):
                self.db.save_block_placement(block_id, 2, self.db.block_placements(block_id)[0]["ID"],
                                             0, 0, 0, False)
        finally:
            other.close()

    def test_batch_placements_are_atomic_and_revision_checked(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        first, second = [dict(p) for p in self.db.block_placements(block_id)]
        part_id = first["BlockPartID"]
        changes = [{**first, "X": 5_000_000, "Mirrored": False},
                   {**second, "Y": 5_000_000, "Mirrored": True}]
        with self.assertRaises(FieldError):
            self.db.save_block_placements(block_id, 2, [changes[0], {**changes[1], "ID": -1}],
                                          {part_id: True})
        self.assertEqual(self.db.block_placements(block_id)[0]["X"], 0)
        self.assertFalse(self.db.block_parts(block_id)[0]["Applique"])
        self.assertEqual(self.db.get_block(block_id)["Revision"], 2)
        self.db.save_block_placements(block_id, 2, changes, {part_id: True})
        saved = self.db.block_placements(block_id)
        self.assertEqual((saved[0]["X"], saved[1]["Y"], saved[1]["Mirrored"]),
                         (5_000_000, 5_000_000, 1))
        self.assertTrue(self.db.block_parts(block_id)[0]["Applique"])
        self.assertEqual(self.db.get_block(block_id)["Revision"], 3)
        with self.assertRaises(FieldError):
            self.db.save_block_placements(block_id, 2, changes, {})
        self.assertEqual(self.db.get_block(block_id)["Revision"], 3)

    def test_upgrade_v6_requires_consent_and_retains_backup(self):
        with self.db.connection:
            for name in ("TemplateSetMember", "TemplateSet", "BlockTemplate", "QuiltPlacementFabric",
                         "QuiltPartFabric", "QuiltPlan", "QuiltColorMap", "QuiltBlockUse", "Quilt",
                         "BlockSetMember", "BlockSet", "BlockPartPlacement", "BlockPart", "QuiltBlock"):
                self.db.connection.execute(f"DROP TABLE {name}")
            downgrade_dropdown_schema(self.db.connection)
            self.db.connection.execute("ALTER TABLE QuiltBack DROP COLUMN SideMargin")
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("PRAGMA user_version=6")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(self.path)
        self.db = Database(self.path, upgrade=True)
        self.assertTrue(self.db.upgrade_backup.exists())
        with closing(sqlite3.connect(self.db.upgrade_backup)) as backup:
            self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0], 6)
        self.assertEqual(self.db.blocks(), [])

    def test_upgrade_v8_preserves_supported_dropdown_sets(self):
        self.db.add_dropdown_choice("FabricPiece", "Color", "Blue")
        row = next(row for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Blue")
        set_id = self.db.save_set("Fabric colors", [row["ID"]], "DropDown", ("FabricPiece", "Color"))
        with self.db.connection:
            for name in ("TemplateSetMember", "TemplateSet", "BlockTemplate", "QuiltPlacementFabric",
                         "QuiltPartFabric", "QuiltPlan", "QuiltColorMap", "QuiltBlockUse", "Quilt",
                         "BlockSetMember", "BlockSet", "BlockPartPlacement", "BlockPart", "QuiltBlock"):
                self.db.connection.execute(f"DROP TABLE {name}")
            self.db.connection.execute("ALTER TABLE Dropdown RENAME TO DropdownCurrent")
            self.db.connection.execute("""
                CREATE TABLE Dropdown (
                    ID INTEGER PRIMARY KEY AUTOINCREMENT, TableName TEXT NOT NULL,
                    FieldName TEXT NOT NULL, ListItem TEXT NOT NULL COLLATE NOCASE,
                    Def INTEGER NOT NULL DEFAULT 0, Use INTEGER NOT NULL DEFAULT 1,
                    UNIQUE(TableName, FieldName, ListItem))
            """)
            self.db.connection.execute(
                "INSERT INTO Dropdown (ID, TableName, FieldName, ListItem, Def, Use) "
                "SELECT ID, TableName, FieldName, ListItem, Def, Use FROM DropdownCurrent")
            self.db.connection.execute("DROP TABLE DropdownCurrent")
            self.db.connection.execute("ALTER TABLE QuiltBack DROP COLUMN SideMargin")
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("PRAGMA user_version=8")
        self.db.close()
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.set_members(set_id, "DropDown", ("FabricPiece", "Color")), [row["ID"]])
        with self.assertRaises(FieldError):
            self.db.dropdown_rows("Update", table_name="HelpText")
        self.assertEqual(self.db.blocks(), [])
