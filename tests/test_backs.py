import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from itertools import chain, repeat
from pathlib import Path
from unittest.mock import patch

from quilting.backs import (
    INCH, PALETTE, escaped_legend, generate_layouts, layout_from_record, layout_svg,
    palette_suggestion, planned_remnants, ratio_label,
)
from quilting.back_plan_ui import PLAN_FILTER_FIELDS, matching_plan, plan_filter_values
from quilting.database import Database, SCHEMA_VERSION, UpgradeRequired
from quilting.model import FieldError
from tests.test_inventory import downgrade_color_value_schema, downgrade_dropdown_schema, fabric


class QuiltBackPlanningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "inventory.db"
        self.db = Database(self.path)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def add_piece(self, **overrides):
        return self.db.save_piece(fabric(**overrides))

    def test_search_timeout_returns_only_complete_plans_and_reports_incomplete_search(self):
        source_id = self.add_piece(UsableWidth="30", UsableLength="30")
        source = self.db.get_piece(source_id)
        with patch("quilting.backs.monotonic", side_effect=chain(repeat(0, 12), repeat(6))):
            result = generate_layouts([source], 10 * INCH, 10 * INCH, 0, 0)
        self.assertTrue(result.timed_out)
        self.assertTrue(result)
        for layout in result:
            self.db.save_back_draft("Partial search", 10 * INCH, 10 * INCH, 0, 0, layout)
        with patch("quilting.backs.monotonic", side_effect=chain([0], repeat(6))):
            result = generate_layouts([source], 10 * INCH, 10 * INCH, 0, 0)
        self.assertTrue(result.timed_out)
        self.assertEqual(result, [])
        self.assertFalse(generate_layouts([source], 10 * INCH, 10 * INCH, 0, 0).timed_out)

    def test_candidate_filters_match_one_source_and_count_distinct_rectangles(self):
        first = self.add_piece(UsableWidth="60", UsableLength="70", GrainDirection="Along Width")
        second = self.add_piece(UsableWidth="80", UsableLength="90", GrainDirection="Along Length")
        sources = {i: self.db.get_piece(i) for i in (first, second)}
        first_layout = generate_layouts([sources[first]], 30 * INCH, 30 * INCH, 0, 0)[0]
        second_layout = generate_layouts([sources[second]], 30 * INCH, 30 * INCH, 0, 0)[0]
        layout = replace(first_layout, panels=(first_layout.panels[0], second_layout.panels[0],
                                               first_layout.panels[0]), stock_area=11_400 * INCH * INCH)
        values = {field.name: "" for field in PLAN_FILTER_FIELDS}
        values.update(GrainDirection="Along Width", MinimumSourceWidth="75", MinimumFabrics="2")
        self.assertFalse(matching_plan(layout, sources, plan_filter_values(values)))
        values["GrainDirection"] = "Along Length"
        self.assertTrue(matching_plan(layout, sources, plan_filter_values(values)))
        values["MinimumFabrics"] = "3"
        self.assertFalse(matching_plan(layout, sources, plan_filter_values(values)))
        values.update(MinimumFabrics="", MinimumParts="3", MaximumSeams="2",
                      MinimumFabricArea="11400", MaximumFabricArea="11400", Layout="Single")
        self.assertTrue(matching_plan(layout, sources, plan_filter_values(values)))
        for field, value in (("MinimumParts", "-1"), ("MaximumSeams", "abc"),
                             ("MinimumFabricArea", "NaN")):
            with self.subTest(field=field), self.assertRaises(FieldError):
                plan_filter_values({**values, field: value})
        with self.assertRaises(FieldError):
            plan_filter_values({**values, "MinimumSourceWidth": "90", "MaximumSourceWidth": "80"})

    def test_planned_remnant_uses_largest_unused_rectangle_across_all_cuts(self):
        source_id = self.add_piece(UsableWidth="100", UsableLength="100")
        layout = generate_layouts([self.db.get_piece(source_id)], 10 * INCH, 10 * INCH, 0, 0)[0]
        panel = layout.panels[0]
        source = {source_id: {"UsableWidth": 42 * INCH, "UsableLength": 60 * INCH}}
        one = replace(layout, panels=(replace(panel, cut_width=26 * INCH, cut_length=50 * INCH),))
        self.assertEqual(planned_remnants(one, source)[source_id], (16 * INCH, 60 * INCH))
        two = replace(layout, panels=(
            replace(panel, cut_width=26 * INCH, cut_length=100 * INCH),
            replace(panel, number=2, source_y=100 * INCH,
                    cut_width=26 * INCH, cut_length=100 * INCH),
        ))
        source[source_id]["UsableLength"] = 220 * INCH
        self.assertEqual(planned_remnants(two, source)[source_id], (16 * INCH, 220 * INCH))
        full = replace(layout, panels=(replace(panel, cut_width=42 * INCH, cut_length=220 * INCH),))
        self.assertIsNone(planned_remnants(full, source)[source_id])
        invalid = replace(layout, panels=(replace(panel, source_x=40 * INCH, cut_width=10 * INCH),))
        with self.assertRaises(FieldError):
            planned_remnants(invalid, source)

    def test_planned_remnant_largest_area_matches_grid_search(self):
        source_id = self.add_piece(UsableWidth="100", UsableLength="100")
        layout = generate_layouts([self.db.get_piece(source_id)], 10 * INCH, 10 * INCH, 0, 0)[0]
        panel = layout.panels[0]
        cuts = ((0, 0, 2, 3), (3, 0, 2, 2), (1, 4, 3, 1))
        panels = tuple(replace(panel, number=index, source_x=x, source_y=y,
                               cut_width=width, cut_length=length)
                       for index, (x, y, width, length) in enumerate(cuts, 1))
        result = planned_remnants(
            replace(layout, panels=panels), {source_id: {"UsableWidth": 6, "UsableLength": 6}},
        )[source_id]
        best_area = max(
            (x2 - x1) * (y2 - y1)
            for x1 in range(6) for x2 in range(x1 + 1, 7)
            for y1 in range(6) for y2 in range(y1 + 1, 7)
            if all(x1 >= x + w or x2 <= x or y1 >= y + h or y2 <= y for x, y, w, h in cuts)
        )
        self.assertEqual(result[0] * result[1], best_area)

    def test_entry_only_back_persists_exact_values_and_cannot_confirm_cuts(self):
        back_id = self.db.save_back_entry(
            "Entry only", 30_123_456, 40_015_625, 0, 250_000, side_margin=2_500_000,
        )
        self.db.close()
        self.db = Database(self.path)
        back = self.db.get_quilt_back(back_id)
        self.assertEqual(back["QuiltWidth"], 30_123_456)
        self.assertEqual(back["BackWidth"], 35_123_456)
        self.assertEqual(back["BackLength"], 40_015_625)
        self.assertEqual(back["Panels"], [])
        with self.assertRaises(FieldError):
            self.db.confirm_back_cut(back_id, {})
        self.assertEqual(self.db.get_quilt_back(back_id), back)
        for width, margin in ((0, 0), (-1, 0), (30 * INCH, -1), (10_801 * INCH, 0)):
            with self.subTest(width=width, margin=margin), self.assertRaises(FieldError):
                self.db.save_back_entry("Invalid", width, 40 * INCH, margin, 0)
        self.assertEqual(len(self.db.quilt_backs()), 1)

    def test_entry_layout_replacement_invalidation_and_draft_deletion(self):
        source_id = self.add_piece(UsableWidth="100", UsableLength="100")
        layout = generate_layouts([self.db.get_piece(source_id)], 30 * INCH, 40 * INCH, 0, 0)[0]
        back_id = self.db.save_back_entry("Back", 30 * INCH, 40 * INCH, 0, 0)
        original = self.db.get_quilt_back(back_id)
        self.assertEqual(
            self.db.save_back_draft("Back", 30 * INCH, 40 * INCH, 0, 0, layout,
                                    back_id=back_id, original=original), back_id,
        )
        back = self.db.get_quilt_back(back_id)
        self.assertEqual(back["DateCreated"], original["DateCreated"])
        self.assertTrue(back["Panels"])
        self.db.save_back_entry("Renamed", 30 * INCH, 40 * INCH, 0, 0, back_id=back_id, original=back)
        renamed = self.db.get_quilt_back(back_id)
        self.assertEqual(renamed["Panels"], back["Panels"])
        self.db.save_back_entry("Renamed", 30 * INCH, 40 * INCH, INCH, 0,
                                back_id=back_id, original=renamed)
        changed = self.db.get_quilt_back(back_id)
        self.assertEqual(changed["Panels"], [])
        self.assertEqual(changed["BackLength"], 42 * INCH)
        layout = generate_layouts([self.db.get_piece(source_id)], 30 * INCH, 40 * INCH, INCH, 0)[0]
        self.db.save_back_draft("Renamed", 30 * INCH, 40 * INCH, INCH, 0, layout,
                                back_id=back_id, original=changed)
        quilt_set = self.db.save_set("Backs", [back_id], "Quilt Backs")
        source_set = self.db.save_set("Sources", [source_id], "Fabric")
        self.db.delete_back_draft(back_id, self.db.get_quilt_back(back_id))
        self.assertEqual(self.db.quilt_backs(), [])
        self.assertEqual(self.db.set_members(quilt_set, "Quilt Backs"), [])
        self.assertEqual(self.db.set_members(source_set, "Fabric"), [source_id])
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM QuiltBackPanel").fetchone()[0], 0)
        self.assertEqual(self.db.get_piece(source_id)["Status"], "Available")

    def test_stale_back_edits_deletes_and_layout_saves_are_rejected_atomically(self):
        source_id = self.add_piece(UsableWidth="100", UsableLength="100")
        layout = generate_layouts([self.db.get_piece(source_id)], 30 * INCH, 40 * INCH, 0, 0)[0]
        back_id = self.db.save_back_draft("Back", 30 * INCH, 40 * INCH, 0, 0, layout)
        original = self.db.get_quilt_back(back_id)
        with closing(Database(self.path)) as other:
            other.save_back_entry("Changed elsewhere", 30 * INCH, 40 * INCH, 0, 0,
                                  back_id=back_id, original=original)
        changed = self.db.get_quilt_back(back_id)
        operations = (
            lambda: self.db.save_back_entry("Stale", 30 * INCH, 40 * INCH, 0, 0,
                                           back_id=back_id, original=original),
            lambda: self.db.delete_back_draft(back_id, original),
            lambda: self.db.save_back_draft("Stale", 30 * INCH, 40 * INCH, 0, 0, layout,
                                           back_id=back_id, original=original),
            lambda: self.db.confirm_back_cut(back_id, {source_id: None}, original=original),
        )
        for operation in operations:
            with self.assertRaises(FieldError) as error:
                operation()
            self.assertEqual(error.exception.key, "Conflict")
            self.assertEqual(self.db.get_quilt_back(back_id), changed)
            self.assertFalse(self.db.connection.in_transaction)
        source = self.db.get_piece(source_id)
        self.db.save_piece(fabric(UsableWidth="100", UsableLength="100", Notes="Changed"),
                           source_id, source["Revision"])
        with self.assertRaises(FieldError):
            self.db.save_back_draft("New layout", 30 * INCH, 40 * INCH, 0, 0, layout,
                                    back_id=back_id, original=changed)
        self.assertEqual(self.db.get_quilt_back(back_id), changed)

    def test_cut_and_assembled_backs_cannot_be_updated_deleted_or_replanned(self):
        source_id = self.add_piece(UsableWidth="100", UsableLength="100")
        layout = generate_layouts([self.db.get_piece(source_id)], 30 * INCH, 40 * INCH, 0, 0)[0]
        back_id = self.db.save_back_draft("Back", 30 * INCH, 40 * INCH, 0, 0, layout)
        self.db.confirm_back_cut(back_id, {source_id: None})
        for status in ("Cut", "Assembled"):
            if status == "Assembled":
                self.db.mark_quilt_back_assembled(back_id)
            back = self.db.get_quilt_back(back_id)
            with self.subTest(status=status):
                for operation in (
                    lambda: self.db.save_back_entry("Changed", 30 * INCH, 40 * INCH, 0, 0,
                                                   back_id=back_id, original=back),
                    lambda: self.db.delete_back_draft(back_id, back),
                    lambda: self.db.save_back_draft("Changed", 30 * INCH, 40 * INCH, 0, 0, layout,
                                                   back_id=back_id, original=back),
                ):
                    with self.assertRaises(FieldError):
                        operation()
                    self.assertEqual(self.db.get_quilt_back(back_id), back)
        self.assertEqual(self.db.get_piece(source_id)["Status"], "Retired")
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM QuiltBackCutSource").fetchone()[0], 1)

    def test_one_piece_plan_and_palette_sketch(self):
        source_id = self.add_piece(
            FabricName="Blue cotton", Color="Navy", UsableWidth="110",
            UsableLength="110", GrainDirection="Along Width",
        )
        piece = self.db.get_piece(source_id)
        layouts = generate_layouts([piece], 100 * INCH, 100 * INCH, 4 * INCH, INCH)
        self.assertTrue(layouts)
        layout = layouts[0]
        self.assertEqual(layout.direction, "single")
        self.assertEqual(layout.panels[0].cut_width, 108 * INCH)
        self.assertEqual(layout.panels[0].finished_width, 108 * INCH)
        self.assertEqual(layout.panels[0].grain_axis, "x")
        self.assertEqual(layout.ratio_tier, 2)
        self.assertEqual(palette_suggestion("navy"), "Blue")
        self.assertIn(PALETTE["Blue"], layout_svg(layout))
        self.assertIn("marker-end", layout_svg(layout))
        self.assertIn('fill="#fffde7"', layout_svg(layout))
        self.assertIn('stroke="white" stroke-width="2"', layout_svg(layout))
        self.assertEqual(ratio_label(layout.ratio_tier), "20% target met")

    def test_legend_rounds_cut_up_but_finished_and_origin_to_nearest(self):
        source_id = self.add_piece(UsableWidth="100", UsableLength="100")
        layout = generate_layouts([self.db.get_piece(source_id)], 40 * INCH, 40 * INCH, 0, 0)[0]
        panel = replace(layout.panels[0], finished_width=40_010_000,
                        cut_width=40_010_000, source_x=10_000)
        legend = escaped_legend(replace(layout, panels=(panel,)))
        self.assertIn("~40 × 40 in", legend)
        self.assertIn("~40 1/16 × 40 in", legend)
        self.assertIn("~0, 0 in", legend)

    def test_saved_back_legend_identifies_duplicate_names_and_escapes_html(self):
        ids = [self.add_piece(FabricName="<Same & fabric>", UsableWidth="30", UsableLength="60")
               for _ in range(2)]
        pieces = [self.db.get_piece(piece_id) for piece_id in ids]
        layout = generate_layouts(pieces, 50 * INCH, 50 * INCH, 0, 0)[0]
        back_id = self.db.save_back_draft("Back", 50 * INCH, 50 * INCH, 0, 0, layout)
        saved = self.db.get_quilt_back(back_id)
        legend = escaped_legend(layout_from_record(saved))
        for piece_id in ids:
            self.assertIn(f"&lt;Same &amp; fabric&gt; ({piece_id})", legend)
        self.assertNotIn("<Same & fabric>", legend)
        self.assertTrue(all(panel["FabricName"] == "<Same & fabric>" for panel in saved["Panels"]))

    def test_separate_margins_are_saved_and_checked(self):
        source_id = self.add_piece(UsableWidth="100", UsableLength="100")
        source = self.db.get_piece(source_id)
        layout = generate_layouts([source], 40 * INCH, 50 * INCH, 3 * INCH, INCH,
                                  side_margin=5 * INCH)[0]
        self.assertEqual((layout.target_width, layout.target_length), (50 * INCH, 56 * INCH))
        with self.assertRaises(FieldError):
            self.db.save_back_draft("Back", 40 * INCH, 50 * INCH, 3 * INCH, INCH, layout,
                                    side_margin=4 * INCH)
        back_id = self.db.save_back_draft("Back", 40 * INCH, 50 * INCH, 3 * INCH, INCH, layout,
                                          side_margin=5 * INCH)
        self.db.close()
        self.db = Database(self.path)
        back = self.db.get_quilt_back(back_id)
        self.assertEqual((back["Margin"], back["SideMargin"]), (3 * INCH, 5 * INCH))

    def test_v12_upgrade_preserves_existing_margin(self):
        source_id = self.add_piece(UsableWidth="100", UsableLength="100")
        layout = generate_layouts([self.db.get_piece(source_id)], 40 * INCH, 40 * INCH, 4 * INCH, INCH)[0]
        back_id = self.db.save_back_draft("Old back", 40 * INCH, 40 * INCH, 4 * INCH, INCH, layout)
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Quilt Backs' AND FieldName='Margin'",
                ("Set the same overhang on all four sides.",
                 "Backing target width and length each add twice this value to the quilt dimensions."),
            )
            self.db.connection.execute("ALTER TABLE QuiltBack DROP COLUMN SideMargin")
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute("PRAGMA user_version = 12")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(self.path)
        self.db = Database(self.path, upgrade=True)
        back = self.db.get_quilt_back(back_id)
        self.assertEqual((back["Margin"], back["SideMargin"]), (4 * INCH, 4 * INCH))
        self.assertIn("top and bottom", self.db.help_pair("Quilt Backs", "Margin")[0])
        self.assertIn("left and right", self.db.help_pair("Quilt Backs", "SideMargin")[0])
        with closing(sqlite3.connect(self.db.upgrade_backup)) as backup:
            self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0], 12)

    def test_v13_upgrade_renames_cut_snapshot_keys(self):
        source_id = self.add_piece(FabricPattern="Floral", UsableWidth="100", UsableLength="100")
        layout = generate_layouts([self.db.get_piece(source_id)], 40 * INCH, 40 * INCH, 0, 0)[0]
        back_id = self.db.save_back_draft("Back", 40 * INCH, 40 * INCH, 0, 0, layout)
        self.db.confirm_back_cut(back_id, {source_id: None})
        with self.db.connection:
            row = self.db.connection.execute(
                "SELECT BeforeValues, AfterValues FROM QuiltBackCutSource WHERE QuiltBackID=?", (back_id,)).fetchone()
            snapshots = []
            for text in row:
                snapshot = json.loads(text)
                snapshot["PatternName"] = snapshot.pop("FabricPattern")
                snapshots.append(json.dumps(snapshot))
            self.db.connection.execute(
                "UPDATE QuiltBackCutSource SET BeforeValues=?, AfterValues=? WHERE QuiltBackID=?",
                (*snapshots, back_id))
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute("PRAGMA user_version=13")
        self.db.close()
        self.db = Database(self.path, upgrade=True)
        row = self.db.connection.execute(
            "SELECT BeforeValues, AfterValues FROM QuiltBackCutSource WHERE QuiltBackID=?", (back_id,)).fetchone()
        for text in row:
            snapshot = json.loads(text)
            self.assertEqual(snapshot["FabricPattern"], "Floral")
            self.assertNotIn("PatternName", snapshot)

    def test_equal_strip_candidates_include_seam_allowance_and_grain_mix(self):
        pieces = [
            self.db.get_piece(self.add_piece(
                FabricName=f"Piece {index}", Color=color, UsableWidth="42",
                UsableLength="60", GrainDirection=grain,
            ))
            for index, (color, grain) in enumerate(
                (("Red", "Along Width"), ("Blue", "Along Length")), 1,
            )
        ]
        layouts = generate_layouts(pieces, 50 * INCH, 50 * INCH, 0, INCH)
        two_panel = next(layout for layout in layouts if len(layout.panels) == 2)
        self.assertEqual(two_panel.direction, "vertical")
        self.assertEqual([panel.finished_width for panel in two_panel.panels],
                         [25 * INCH, 25 * INCH])
        self.assertEqual([panel.cut_width for panel in two_panel.panels],
                         [26 * INCH, 26 * INCH])
        self.assertFalse(two_panel.grain_consistent)

    def test_one_source_can_supply_multiple_nonoverlapping_panels(self):
        source_id = self.add_piece(
            FabricName="Long backing", UsableWidth="42", UsableLength="220",
            GrainDirection="Along Width",
        )
        piece = self.db.get_piece(source_id)
        layout = next(layout for layout in generate_layouts(
            [piece], 50 * INCH, 100 * INCH, 0, INCH,
        ) if len(layout.panels) == 2)
        self.assertEqual([panel.source_id for panel in layout.panels], [source_id, source_id])
        self.assertEqual(layout.panels[0].source_y, 0)
        self.assertEqual(layout.panels[1].source_y, 100 * INCH)
        back_id = self.db.save_back_draft(
            "Long backing plan", 50 * INCH, 100 * INCH, 0, INCH, layout,
        )
        self.assertEqual(
            [panel["SourceY"] for panel in self.db.get_quilt_back(back_id)["Panels"]],
            [0, 100 * INCH],
        )
        self.db.confirm_back_cut(back_id, {source_id: ("20", "40")})
        self.assertEqual(self.db.get_piece(source_id)["Status"], "Retired")
        self.assertEqual(self.db.connection.execute(
            "SELECT count(*) FROM QuiltBackCutSource WHERE QuiltBackID = ?", (back_id,),
        ).fetchone()[0], 1)

    def test_rotation_is_not_silently_assumed_and_fallback_tiers(self):
        source_id = self.add_piece(
            FabricName="Narrow fabric", UsableWidth="30", UsableLength="80",
        )
        self.assertEqual(
            generate_layouts([self.db.get_piece(source_id)], 80 * INCH, 30 * INCH, 0, 0),
            [],
        )
        sources = [
            self.db.get_piece(self.add_piece(
                FabricName=f"Wide {index}", UsableWidth="170", UsableLength="1000",
            ))
            for index in range(6)
        ]
        layouts = generate_layouts(sources, 1000 * INCH, 1000 * INCH, 0, 0)
        self.assertTrue(layouts)
        self.assertTrue(all(layout.ratio_tier == 1 for layout in layouts))
        self.assertTrue(all(panel.finished_width >= 100 * INCH
                            for layout in layouts for panel in layout.panels))

    def test_draft_does_not_change_stock_then_cut_and_remnant_are_atomic(self):
        sources = [
            self.add_piece(FabricName=f"Backing {index}", Color="Green",
                           UsableWidth="42", UsableLength="60",
                           GrainDirection="Along Width", ColorValue="8")
            for index in range(2)
        ]
        pieces = [self.db.get_piece(source_id) for source_id in sources]
        layout = next(layout for layout in generate_layouts(
            pieces, 50 * INCH, 50 * INCH, 0, INCH,
        ) if len(layout.panels) == 2)
        back_id = self.db.save_back_draft(
            "Guest room", 50 * INCH, 50 * INCH, 0, INCH, layout,
        )
        self.assertEqual(self.db.get_quilt_back(back_id)["Status"], "Draft")
        self.assertTrue(all(self.db.get_piece(source_id)["Status"] == "Available"
                            for source_id in sources))
        with self.assertRaises(FieldError):
            self.db.confirm_back_cut(back_id, {
                sources[0]: ("5", "10"), sources[1]: ("5", ""),
            })
        self.assertEqual(self.db.get_quilt_back(back_id)["Status"], "Draft")
        self.assertTrue(all(self.db.get_piece(source_id)["Status"] == "Available"
                            for source_id in sources))
        back = self.db.confirm_back_cut(back_id, {
            sources[0]: ("30", "45"), sources[1]: None,
        })
        self.assertEqual(back["Status"], "Cut")
        self.assertEqual(self.db.get_piece(sources[0])["Status"], "Retired")
        self.assertEqual(self.db.get_piece(sources[1])["Status"], "Retired")
        remnant_id = self.db.connection.execute(
            "SELECT RemnantPieceID FROM QuiltBackCutSource WHERE QuiltBackID = ? AND FabricPieceID = ?",
            (back_id, sources[0]),
        ).fetchone()[0]
        self.assertEqual(self.db.get_piece(remnant_id)["UsableWidth"], 30 * INCH)
        self.assertEqual(self.db.get_piece(remnant_id)["ColorValue"], 8)
        self.assertEqual(self.db.history(remnant_id)[0]["Action"], "Added")
        self.assertEqual(self.db.history(sources[0])[0]["Action"], "Updated")
        assembled = self.db.mark_quilt_back_assembled(back_id)
        self.assertEqual(assembled["Status"], "Assembled")

    def test_stale_source_revision_blocks_cut_without_partial_inventory_updates(self):
        source_ids = [
            self.add_piece(FabricName=f"Piece {index}", UsableWidth="42", UsableLength="60")
            for index in range(2)
        ]
        pieces = [self.db.get_piece(source_id) for source_id in source_ids]
        layout = next(layout for layout in generate_layouts(
            pieces, 50 * INCH, 50 * INCH, 0, 0,
        ) if len(layout.panels) == 2)
        back_id = self.db.save_back_draft("Conflict", 50 * INCH, 50 * INCH, 0, 0, layout)
        other = Database(self.path)
        try:
            row = other.get_piece(source_ids[0])
            other.save_piece(fabric(
                FabricName=row["FabricName"], UsableWidth="42", UsableLength="60", Notes="Changed",
            ), source_ids[0], row["Revision"])
        finally:
            other.close()
        with self.assertRaises(FieldError) as raised:
            self.db.confirm_back_cut(back_id, {source_id: None for source_id in source_ids})
        self.assertEqual(raised.exception.key, "Conflict")
        self.assertEqual(self.db.get_quilt_back(back_id)["Status"], "Draft")
        self.assertEqual(self.db.get_piece(source_ids[1])["Status"], "Available")

    def test_version_five_upgrade_adds_back_tables_and_keeps_a_verified_backup(self):
        self.add_piece(FabricName="Legacy")
        with self.db.connection:
            for table in ("TemplateSetMember", "TemplateSet", "BlockTemplate", "QuiltPlacementFabric",
                          "QuiltPartFabric", "QuiltPlan", "QuiltColorMap", "QuiltBlockUse", "Quilt",
                          "BlockSetMember", "BlockSet", "BlockPartPlacement", "BlockPart", "QuiltBlock"):
                self.db.connection.execute(f"DROP TABLE {table}")
            for table in ("QuiltBackCutSource", "QuiltBackPanel", "QuiltBack"):
                self.db.connection.execute(f"DROP TABLE {table}")
            downgrade_dropdown_schema(self.db.connection)
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("PRAGMA user_version = 5")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(self.path)
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.connection.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(self.db.pieces()[0]["FabricName"], "Legacy")
        with closing(sqlite3.connect(self.db.upgrade_backup)) as backup:
            self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0], 5)
        self.assertEqual(
            [row[0] for row in self.db.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'QuiltBack%' ORDER BY name",
            )],
            ["QuiltBack", "QuiltBackCutSource", "QuiltBackPanel"],
        )

    def test_version_six_upgrade_preserves_existing_working_sets(self):
        help_id = self.db.help_rows()[0]["ID"]
        set_id = self.db.save_set("Existing help", [help_id], "HelpText")
        connection = self.db.connection
        with connection:
            for table in ("TemplateSetMember", "TemplateSet", "BlockTemplate", "QuiltPlacementFabric",
                          "QuiltPartFabric", "QuiltPlan", "QuiltColorMap", "QuiltBlockUse", "Quilt",
                          "BlockSetMember", "BlockSet", "BlockPartPlacement", "BlockPart", "QuiltBlock"):
                connection.execute(f"DROP TABLE {table}")
            connection.execute("ALTER TABLE WorkingListMember RENAME TO NewMember")
            connection.execute("ALTER TABLE WorkingListSet RENAME TO NewSet")
            connection.execute(
                "CREATE TABLE WorkingListSet ("
                "ID INTEGER PRIMARY KEY AUTOINCREMENT, "
                "ScreenName TEXT NOT NULL CHECK(ScreenName IN "
                "('DropDown', 'HelpText', 'History')), "
                "ScopeName TEXT NOT NULL DEFAULT '', "
                "SetName TEXT NOT NULL CHECK(length(trim(SetName)) BETWEEN 1 AND 120), "
                "DateCreated TEXT NOT NULL, "
                "UNIQUE(ScreenName, ScopeName, SetName COLLATE NOCASE))"
            )
            connection.execute(
                "CREATE TABLE WorkingListMember ("
                "SelectionSetID INTEGER NOT NULL REFERENCES WorkingListSet(ID) ON DELETE CASCADE, "
                "RecordID INTEGER NOT NULL, PRIMARY KEY (SelectionSetID, RecordID))"
            )
            connection.execute("INSERT INTO WorkingListSet SELECT * FROM NewSet")
            connection.execute("INSERT INTO WorkingListMember SELECT * FROM NewMember")
            connection.execute("DROP TABLE NewMember")
            connection.execute("DROP TABLE NewSet")
            downgrade_dropdown_schema(connection)
            connection.execute("ALTER TABLE QuiltBack DROP COLUMN SideMargin")
            connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(connection)
            connection.execute("PRAGMA user_version = 6")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(self.path)
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.set_members(set_id, "HelpText"), [help_id])
        self.assertEqual(self.db.connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        with closing(sqlite3.connect(self.db.upgrade_backup)) as backup:
            self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0], 6)
            self.assertEqual(
                backup.execute("SELECT RecordID FROM WorkingListMember").fetchone()[0], help_id,
            )

    def test_version_eleven_upgrade_makes_panel_inventory_color_nullable(self):
        source_id = self.add_piece(Color="Navy", UsableWidth="100", UsableLength="100")
        layout = generate_layouts([self.db.get_piece(source_id)], 30 * INCH, 30 * INCH, 0, INCH)[0]
        back_id = self.db.save_back_draft("Legacy color snapshot", 30 * INCH, 30 * INCH, 0, INCH, layout)
        before = self.db.get_quilt_back(back_id)["Panels"][0]["InventoryColor"]
        empty_source_id = self.add_piece(Color=None, UsableWidth="100", UsableLength="100")
        empty_layout = generate_layouts(
            [self.db.get_piece(empty_source_id)], 30 * INCH, 30 * INCH, 0, INCH,
        )[0]
        empty_back_id = self.db.save_back_draft(
            "Legacy empty snapshot", 30 * INCH, 30 * INCH, 0, INCH, empty_layout,
        )
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE QuiltBackPanel SET InventoryColor = '' WHERE QuiltBackID = ?",
                (empty_back_id,),
            )
            sql = self.db.connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='QuiltBackPanel'",
            ).fetchone()[0]
            old_sql = sql.replace("CREATE TABLE QuiltBackPanel", "CREATE TABLE QuiltBackPanelOld", 1)
            old_sql = old_sql.replace(
                "InventoryColor TEXT CHECK(InventoryColor IS NULL OR length(InventoryColor) <= 120)",
                "InventoryColor TEXT NOT NULL CHECK(length(InventoryColor) <= 120)",
            )
            self.db.connection.execute(old_sql)
            columns = ", ".join(row[1] for row in self.db.connection.execute(
                "PRAGMA table_info(QuiltBackPanel)"))
            self.db.connection.execute(
                f"INSERT INTO QuiltBackPanelOld ({columns}) SELECT {columns} FROM QuiltBackPanel")
            self.db.connection.execute("DROP TABLE QuiltBackPanel")
            self.db.connection.execute("ALTER TABLE QuiltBackPanelOld RENAME TO QuiltBackPanel")
            self.db.connection.execute("ALTER TABLE QuiltBack DROP COLUMN SideMargin")
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute("PRAGMA user_version = 11")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(self.path)
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(
            self.db.get_quilt_back(back_id)["Panels"][0]["InventoryColor"], before,
        )
        self.assertIsNone(self.db.get_quilt_back(empty_back_id)["Panels"][0]["InventoryColor"])
        inventory_color = next(row for row in self.db.connection.execute(
            "PRAGMA table_info(QuiltBackPanel)") if row[1] == "InventoryColor")
        self.assertEqual(inventory_color[3], 0)
        uncolored_id = self.add_piece(Color=None, UsableWidth="100", UsableLength="100")
        uncolored_layout = generate_layouts(
            [self.db.get_piece(uncolored_id)], 30 * INCH, 30 * INCH, 0, INCH,
        )[0]
        uncolored_back_id = self.db.save_back_draft(
            "Uncolored snapshot", 30 * INCH, 30 * INCH, 0, INCH, uncolored_layout,
        )
        self.assertIsNone(self.db.get_quilt_back(uncolored_back_id)["Panels"][0]["InventoryColor"])
        self.assertEqual(self.db.connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
