import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from shapely.geometry import Polygon, box

from quilting.block_exchange import decode_exchange, validate_exchange
from quilting.blocks import custom_triangle, gap_part, placed_shape, split_empty_region, validate_layout
from quilting.database import Database
from quilting.model import FieldError
from quilting.svg_blocks import import_svg
from tests.test_blocks import block, part


class BlockExchangeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "blocks.db")
        self.template = next(row for row in self.db.blocks(templates=True) if row["BlockName"] == "Flying Geese")
        self.document = self.db.template_exchange(self.template["ID"])
        self.choices = self.db.template_part_choices()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_round_trip_preserves_geometry_and_fabric_rules_without_database_ids(self):
        source = copy.deepcopy(self.document)
        document = decode_exchange(json.dumps(source).encode(), self.choices)
        document["block"]["BlockName"] = "Flying Geese copy"
        imported = self.db.import_template(document)
        result = self.db.template_exchange(imported)
        self.assertEqual(result["parts"], source["parts"])
        self.assertEqual(result["rule"], source["rule"])
        self.assertEqual(result["block"], {**source["block"], "BlockName": "Flying Geese copy"})
        self.assertEqual(self.db.get_template(imported)["Status"], "Draft")

    def test_version_two_import_without_offset_remains_supported(self):
        source = copy.deepcopy(self.document)
        source["version"] = 2
        for item in source["parts"]:
            del item["values"]["SlantOffset"]
        source["block"]["BlockName"] = "Version two"
        template_id = self.db.import_template(decode_exchange(json.dumps(source).encode(), self.choices))
        self.assertTrue(all(part["SlantOffset"] is None for part in self.db.block_parts(template_id)))
        source = copy.deepcopy(self.document)
        source["version"] = 3
        self.assertEqual(decode_exchange(json.dumps(source).encode(), self.choices), source)

    def test_curved_design_exchange_and_proportional_resize(self):
        template_id = self.db.add_template(block(BlockName="Circular template"))
        self.db.create_circular_design(template_id, 1, 6_000_000, 2_000_000, 2_000_000,
                                       "Circle", "Red", "White")
        document = self.db.template_exchange(template_id)
        self.assertEqual(document["version"], 4)
        document["block"]["BlockName"] = "Circular copy"
        imported = self.db.import_template(decode_exchange(json.dumps(document).encode(), self.choices))
        resized = self.db.create_block_from_saved_template(imported, block(FinishedWidth="20", FinishedLength="20"))
        parts = self.db.block_parts(resized)
        self.assertEqual(sum(p["Shape"] == "Quarter Circle" for p in parts), 4)
        self.assertEqual(next(p["Diameter"] for p in parts if p["Shape"] == "Curved Corner"), 12_000_000)
        self.db.approve_block(resized, 1)
        quilt = self.db.add_quilt("Circular quilt")
        self.db.set_quilt_use(quilt, 1, resized, 1)
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 2))
        from quilting.quilt_report import cutting_list_description
        report = cutting_list_description(plan, "Entire Quilt")
        self.assertIn("Curved Corner; finished width 10, length 10, diameter 12", report)
        self.assertIn("Quarter Circle; finished diameter 12", report)
        with self.assertRaises(FieldError):
            self.db.create_block_from_saved_template(imported, block(FinishedWidth="20", FinishedLength="10"))
        document["version"] = 3
        with self.assertRaises(FieldError):
            decode_exchange(json.dumps(document).encode(), self.choices)

    def test_seam_triangles_exchange_copy_and_resize(self):
        template = self.db.add_template(block(BlockName="Seam template"))
        current = self.db.get_block(template)
        _, regions = split_empty_region(current, [], [], (0, 0), (10_000_000, 10_000_000), 1)
        staged = []
        for index, region in enumerate(regions, 1):
            triangle, position = custom_triangle(region, "Red")
            triangle["ID"] = -index
            position.update(ID=-index, BlockPartID=-index)
            staged.append((triangle, position))
        self.db.save_block_placements(template, 1, [], {}, staged)
        source = self.db.template_exchange(template)
        self.assertEqual(source["version"], 5)
        source["block"]["BlockName"] = "Seam copy"
        imported = self.db.import_template(decode_exchange(json.dumps(source).encode(), self.choices))
        self.assertEqual([p["Vertices"] for p in self.db.block_parts(imported)],
                         [p["Vertices"] for p in self.db.block_parts(template)])
        resized = self.db.create_block_from_saved_template(imported, block(FinishedWidth="20", FinishedLength="10"))
        self.assertEqual(validate_layout(self.db.get_block(resized), self.db.block_parts(resized),
                                         self.db.block_placements(resized)), [])
        copied = self.db.copy_block(resized)
        self.assertEqual([p["Vertices"] for p in self.db.block_parts(copied)],
                         [p["Vertices"] for p in self.db.block_parts(resized)])
        self.db.approve_block(resized, 1)
        quilt = self.db.add_quilt("Seam quilt")
        self.db.set_quilt_use(quilt, 1, resized, 1)
        from quilting.quilt_report import cutting_list_description
        report = cutting_list_description(self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 2)), "Entire Quilt")
        self.assertIn("Custom Triangle", report)
        invalid = copy.deepcopy(source)
        invalid["parts"][0]["vertices"][0][0] = "-1"
        with self.assertRaises(FieldError):
            decode_exchange(json.dumps(invalid).encode(), self.choices)

    def test_rotated_square_exchange_copy_and_resize_preserves_exact_vertices(self):
        template = self.db.add_template(block(BlockName="Diamond template"))
        areas = (
            Polygon(((5_000_000, 0), (10_000_000, 5_000_000), (5_000_000, 10_000_000), (0, 5_000_000))),
            Polygon(((0, 0), (5_000_000, 0), (0, 5_000_000))),
            Polygon(((5_000_000, 0), (10_000_000, 0), (10_000_000, 5_000_000))),
            Polygon(((10_000_000, 5_000_000), (10_000_000, 10_000_000), (5_000_000, 10_000_000))),
            Polygon(((0, 5_000_000), (5_000_000, 10_000_000), (0, 10_000_000))),
        )
        pending = []
        for index, area in enumerate(areas, 1):
            part, position = gap_part(area, "Red")
            part["ID"] = -index
            position.update(ID=-index, BlockPartID=-index)
            pending.append((part, position))
        self.db.save_block_placements(template, 1, [], {}, pending)
        document = self.db.template_exchange(template)
        self.assertEqual(document["version"], 6)
        document["block"]["BlockName"] = "Diamond copy"
        copied = self.db.import_template(decode_exchange(json.dumps(document).encode(), self.choices))
        square = self.db.block_parts(copied)[0]
        position = self.db.block_placements(copied)[0]
        self.assertEqual(square["Shape"], "Square")
        self.assertIsNotNone(square["Vertices"])
        self.assertEqual(placed_shape(square, position, 1_000_000).symmetric_difference(areas[0]).area, 0)
        duplicate = self.db.copy_block(copied)
        self.assertEqual(self.db.block_parts(duplicate)[0]["Vertices"], square["Vertices"])
        resized = self.db.create_block_from_saved_template(copied, block(FinishedWidth="20", FinishedLength="20"))
        self.assertEqual(validate_layout(self.db.get_block(resized), self.db.block_parts(resized),
                                         self.db.block_placements(resized)), [])
        rhomboid_block = self.db.create_block_from_saved_template(
            copied, block(FinishedWidth="20", FinishedLength="10"))
        fitted = next(p for p in self.db.block_parts(rhomboid_block) if p["Shape"] == "Parallelogram")
        self.assertIsNotNone(fitted["Vertices"])
        invalid = copy.deepcopy(document)
        invalid["parts"][0]["vertices"][0][0] = "1"
        with self.assertRaises(FieldError):
            decode_exchange(json.dumps(invalid).encode(), self.choices)

    def test_rhomboid_gap_exchange_copy_and_resize_preserves_vertices(self):
        template = self.db.add_template(block(BlockName="Rhomboid template"))
        areas = (
            Polygon(((0, 0), (4_000_000, 0), (6_000_000, 3_000_000), (2_000_000, 3_000_000))),
            Polygon(((0, 0), (2_000_000, 3_000_000), (0, 3_000_000))),
            Polygon(((4_000_000, 0), (10_000_000, 0), (6_000_000, 3_000_000))),
            Polygon(((6_000_000, 3_000_000), (10_000_000, 0), (10_000_000, 3_000_000))),
            box(0, 3_000_000, 10_000_000, 10_000_000),
        )
        pending = []
        for index, area in enumerate(areas, 1):
            part, position = gap_part(area, "Red")
            part["ID"] = -index
            position.update(ID=-index, BlockPartID=-index)
            pending.append((part, position))
        self.assertEqual(pending[0][0]["Shape"], "Rhomboid")
        self.db.save_block_placements(template, 1, [], {}, pending)
        document = self.db.template_exchange(template)
        self.assertEqual(document["version"], 7)
        document["block"]["BlockName"] = "Rhomboid copy"
        copied = self.db.import_template(decode_exchange(json.dumps(document).encode(), self.choices))
        rhomboid = next(p for p in self.db.block_parts(copied) if p["Shape"] == "Rhomboid")
        self.assertIsNotNone(rhomboid["Vertices"])
        duplicate = self.db.copy_block(copied)
        self.assertEqual(next(p for p in self.db.block_parts(duplicate) if p["Shape"] == "Rhomboid")["Vertices"],
                         rhomboid["Vertices"])
        resized = self.db.create_block_from_saved_template(copied, block(FinishedWidth="20", FinishedLength="10"))
        resized_rhomboid = next(p for p in self.db.block_parts(resized) if p["Shape"] == "Rhomboid")
        self.assertIsNotNone(resized_rhomboid["Vertices"])
        self.assertEqual(validate_layout(self.db.get_block(resized), self.db.block_parts(resized),
                                         self.db.block_placements(resized)), [])

    def test_trapezoid_exchange_and_resize_preserve_vertices(self):
        template = self.db.add_template(block(BlockName="Trapezoid template"))
        areas = (
            Polygon(((0, 0), (10_000_000, 0), (8_000_000, 5_000_000), (2_000_000, 5_000_000))),
            Polygon(((0, 0), (2_000_000, 5_000_000), (0, 5_000_000))),
            Polygon(((10_000_000, 0), (10_000_000, 5_000_000), (8_000_000, 5_000_000))),
            box(0, 5_000_000, 10_000_000, 10_000_000),
        )
        pending = []
        for index, area in enumerate(areas, 1):
            part, position = gap_part(area, "Red")
            part["ID"] = -index
            position.update(ID=-index, BlockPartID=-index)
            pending.append((part, position))
        self.db.save_block_placements(template, 1, [], {}, pending)
        document = self.db.template_exchange(template)
        self.assertEqual(document["version"], 8)
        document["block"]["BlockName"] = "Trapezoid copy"
        copied = self.db.import_template(decode_exchange(json.dumps(document).encode(), self.choices))
        self.assertEqual(self.db.block_parts(copied)[0]["Vertices"], self.db.block_parts(template)[0]["Vertices"])
        resized = self.db.create_block_from_saved_template(copied, block(FinishedWidth="20", FinishedLength="10"))
        self.assertEqual(validate_layout(self.db.get_block(resized), self.db.block_parts(resized),
                                         self.db.block_placements(resized)), [])
        malformed = copy.deepcopy(document)
        malformed["parts"][0]["vertices"][0][0] = "1"
        with self.assertRaises(FieldError):
            decode_exchange(json.dumps(malformed).encode(), self.choices)

    def test_custom_quadrilateral_round_trip(self):
        template = self.db.add_template(block(BlockName="Custom quadrilateral"))
        self.db.save_block_part(template, 1, part(PartWidth="10", NumberInBlock="1"))
        area = Polygon(((1_000_000, 1_000_000), (5_000_000, 2_000_000),
                        (4_000_000, 5_000_000), (1_000_000, 4_000_000)))
        patch, position = gap_part(area, "Red")
        self.assertEqual(patch["Shape"], "Custom Quadrilateral")
        patch.update(ID=-1, Applique=True)
        position.update(ID=-1, BlockPartID=-1)
        self.db.save_block_placements(template, 2, [], {}, [(patch, position)])
        document = self.db.template_exchange(template)
        self.assertEqual(document["version"], 8)
        document["block"]["BlockName"] = "Custom quadrilateral copy"
        copied = self.db.import_template(decode_exchange(json.dumps(document).encode(), self.choices))
        copied_patch = self.db.block_parts(copied)[1]
        self.assertEqual(copied_patch["Vertices"], patch["Vertices"])
        resized = self.db.create_block_from_saved_template(copied, block(FinishedWidth="20", FinishedLength="10"))
        self.assertEqual(validate_layout(self.db.get_block(resized), self.db.block_parts(resized),
                                         self.db.block_placements(resized)), [])

    def test_vertex_rectangle_keeps_arbitrary_placement_rotation_when_resized(self):
        template = self.db.add_template(block(BlockName="Rotated applique"))
        self.db.save_block_part(template, 1, part(PartWidth="10", PartLength="10", NumberInBlock="1"))
        area = Polygon(((3_000_000, 0), (7_000_000, 3_000_000), (4_000_000, 7_000_000), (0, 4_000_000)))
        square, position = gap_part(area, "Red")
        square.update(ID=-1, Applique=True)
        position.update(ID=-1, BlockPartID=-1, Rotation=30, X=1_000_000, Y=1_000_000)
        self.db.save_block_placements(template, 2, [], {}, [(square, position)])
        resized = self.db.create_block_from_saved_template(template, block(FinishedWidth="20", FinishedLength="20"))
        new_square = self.db.block_parts(resized)[1]
        new_position = self.db.block_placements(resized)[1]
        self.assertEqual(new_position["Rotation"], 30)
        self.assertEqual((new_position["X"], new_position["Y"]), (2_000_000, 2_000_000))
        self.assertEqual(validate_layout(self.db.get_block(resized), self.db.block_parts(resized),
                                         self.db.block_placements(resized)), [])

    def test_svg_parallelogram_round_trip_resize_and_cutting_plan(self):
        content = b'''<svg width="10in" height="10in" viewBox="0 0 10 10">
          <polygon points="0,0 6,0 10,10 4,10" fill="red"/>
          <polygon points="6,0 10,0 10,10" fill="white"/>
          <polygon points="0,0 4,10 0,10" fill="blue"/>
        </svg>'''
        template = self.db.import_template(import_svg(content, "parallelogram.svg", self.choices))
        exported = self.db.template_exchange(template)
        self.assertEqual(exported["version"], 7)
        exported["block"]["BlockName"] = "Parallelogram copy"
        imported = self.db.import_template(decode_exchange(json.dumps(exported).encode(), self.choices))
        for width, height, expected in (("20", "20", (12_000_000, 20_000_000, 8_000_000)),
                                        ("20", "10", (12_000_000, 10_000_000, 8_000_000))):
            block_id = self.db.create_block_from_saved_template(imported, block(FinishedWidth=width, FinishedLength=height))
            parallelogram = next(p for p in self.db.block_parts(block_id) if p["Shape"] == "Rhomboid")
            self.assertEqual(tuple(parallelogram[n] for n in ("PartWidth", "PartLength", "SlantOffset")), expected)
        copied = self.db.copy_block(block_id)
        self.assertEqual(next(p for p in self.db.block_parts(copied) if p["Shape"] == "Rhomboid")["SlantOffset"],
                         8_000_000)
        self.db.approve_block(block_id, 1)
        quilt = self.db.add_quilt("Rhomboid")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        from tests.test_inventory import fabric
        self.db.save_piece(fabric(Color="Red", UsableWidth="100", UsableLength="100"))
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 3))
        from quilting.quilt_report import cutting_list_description
        report = cutting_list_description(plan, "Entire Quilt")
        self.assertIn("Rhomboid", report)
        self.assertIn("base 12, height 10, slant offset 8", report)

    def test_equilateral_applique_template_round_trip_and_resize(self):
        template_id = self.db.add_template(block(BlockName="Equilateral design"))
        self.db.save_block_part(template_id, 1, part(PartWidth="10", NumberInBlock="1"))
        self.db.save_block_part(template_id, 2, part(
            Shape="Equilateral Triangle", PartWidth="", PartLength="", SideA="4", SideB="4", SideC="4",
            NumberInBlock="1", Applique="Yes"))
        document = self.db.template_exchange(template_id)
        document["block"]["BlockName"] = "Equilateral copy"
        imported = self.db.import_template(decode_exchange(json.dumps(document).encode(), self.choices))
        copied = self.db.block_parts(imported)
        self.assertEqual(copied[1]["Shape"], "Equilateral Triangle")
        resized = self.db.create_block_from_saved_template(imported, block(FinishedWidth="20", FinishedLength="20"))
        scaled = self.db.block_parts(resized)[1]
        self.assertEqual(scaled["Shape"], "Equilateral Triangle")
        self.assertEqual((scaled["SideA"], scaled["SideB"], scaled["SideC"]), (8_000_000,) * 3)

    def test_duplicate_name_and_invalid_documents_do_not_create_templates(self):
        before = len(self.db.blocks(templates=True))
        with self.assertRaises(FieldError):
            self.db.import_template(self.document)
        for mutate in (
                lambda doc: doc.update(version=1),
                lambda doc: doc["parts"][0]["placements"][0].update(rotation=360),
                lambda doc: doc["parts"][0]["placements"][0].update(group="x" * 121),
                lambda doc: doc["parts"][0]["placements"][0].update(x="999"),
                lambda doc: doc["parts"][0].update(placements=[]),
                lambda doc: doc["parts"][0]["values"].update(Shape="Oval")):
            document = copy.deepcopy(self.document)
            document["block"]["BlockName"] = "Invalid"
            mutate(document)
            with self.subTest(document=document), self.assertRaises(FieldError):
                self.db.import_template(document)
        self.assertEqual(len(self.db.blocks(templates=True)), before)

    def test_json_rejects_duplicate_fields_invalid_utf8_and_bad_syntax(self):
        for content in (b'{"version":1,"version":1}', b"\xff", b"{"):
            with self.subTest(content=content), self.assertRaises(FieldError):
                decode_exchange(content, self.choices)

    def test_import_rolls_back_if_writing_a_placement_fails(self):
        self.document["block"]["BlockName"] = "Failure"
        before = len(self.db.blocks(templates=True))
        self.db.connection.execute(
            "CREATE TEMP TRIGGER fail_import BEFORE INSERT ON BlockPartPlacement "
            "BEGIN SELECT RAISE(ABORT, 'placement failed'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.import_template(self.document)
        self.assertEqual(len(self.db.blocks(templates=True)), before)
        self.assertFalse(any(row["BlockName"] == "Failure" for row in self.db.blocks()))

    def test_svg_import_preserves_shapes_positions_and_colors_but_not_inferred_rules(self):
        content = b'''<svg xmlns="http://www.w3.org/2000/svg" width="10in" height="10in"
                       viewBox="0 0 100 100">
          <path d="M 0 0 L 100 0 L 0 100 z" fill="#ff0000"/>
          <polygon points="100,0 100,100 0,100" fill="blue"/>
        </svg>'''
        document = import_svg(content, "triangles.svg", self.choices)
        parsed = validate_exchange(document, self.choices)
        self.assertEqual(parsed["block"]["FinishedWidth"], 10_000_000)
        self.assertEqual([p["PartColor"] for p in parsed["parts"]], ["Red", "Blue"])
        self.assertEqual(parsed["rule"], "Legacy")
        self.assertEqual(parsed["groups"], {})
        imported = self.db.import_template(document)
        self.assertEqual(len(self.db.block_placements(imported)), 2)

    def test_svg_pixel_units_and_relative_paths(self):
        content = b'''<svg width="960px" height="960px" viewBox="0 0 10 10">
          <path d="m 0 0 h 10 v 10 h -10 z" fill="white"/>
        </svg>'''
        document = import_svg(content, "square.svg", self.choices)
        self.assertEqual(validate_exchange(document, self.choices)["block"]["FinishedWidth"], 10_000_000)

    def test_independent_scaling_converts_rotated_square_to_parallelogram(self):
        content = b'''<svg width="10in" height="10in" viewBox="0 0 10 10">
          <polygon points="5,0 10,5 5,10 0,5" fill="red"/>
          <polygon points="0,0 5,0 0,5" fill="white"/>
          <polygon points="5,0 10,0 10,5" fill="white"/>
          <polygon points="10,5 10,10 5,10" fill="white"/>
          <polygon points="5,10 0,10 0,5" fill="white"/>
        </svg>'''
        template = self.db.import_template(import_svg(content, "diamond.svg", self.choices))
        from tests.test_blocks import block
        resized = self.db.create_block_from_saved_template(template, block(FinishedWidth="8", FinishedLength="12"))
        fitted = next(part for part in self.db.block_parts(resized) if part["Shape"] == "Parallelogram")
        self.assertIsNotNone(fitted["Vertices"])
        self.assertEqual(validate_layout(self.db.get_block(resized), self.db.block_parts(resized),
                                         self.db.block_placements(resized)), [])

    def test_svg_rejects_unsafe_or_unrepresentable_content(self):
        files = (
            b'<!DOCTYPE svg [<!ENTITY x "bad">]><svg width="1in" height="1in">&x;</svg>',
            b'<svg width="1in" height="1in"><image href="https://example.com/a.png"/></svg>',
            b'<svg width="1in" height="1in"><rect width="96" height="96" transform="rotate(5)"/></svg>',
            b'<svg width="1in" height="1in"><path d="M0 0 C0 1 1 1 1 0 Z"/></svg>',
            b'<svg width="1in" height="1in"><rect width="96" height="96" fill="url(#f)"/></svg>',
            b'<svg width="1in" height="1in"><rect width="96" height="96" stroke="url(https://x)"/></svg>',
            b'<svg width="1in" height="1in"><rect width="48" height="96"/></svg>',
            b'<svg width="1in" height="2in" viewBox="0 0 1 1"><rect width="1" height="1"/></svg>',
        )
        for content in files:
            with self.subTest(content=content), self.assertRaises(FieldError):
                import_svg(content, "bad.svg", self.choices)


if __name__ == "__main__":
    unittest.main()
