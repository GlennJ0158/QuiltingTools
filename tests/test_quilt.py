import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from quilting.database import Database, SCHEMA_VERSION, UpgradeRequired
from quilting.model import FieldError
from quilting.quilt_report import cutting_list_description
from quilting.quilt_planner import PlanningCancelled
from quilting.quilt_ui import QuiltScreenMixin
from tests.test_blocks import block, part
from tests.test_inventory import downgrade_color_value_schema, fabric


class QuiltPlanningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "quilt.db")
        self.block_id = self.db.add_block(block())
        self.db.save_block_part(self.block_id, 1, part())
        placements = self.db.block_placements(self.block_id)
        self.db.save_block_placement(self.block_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(self.block_id, 3)
        self.quilt_id = self.db.add_quilt("Test quilt")
        self.db.set_quilt_use(self.quilt_id, 1, self.block_id, 2)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_quilt_dimensions_validate_persist_and_detect_conflicts(self):
        quilt = self.db.add_quilt("Measured", "60 1/2", "80")
        self.assertEqual((self.db.get_quilt(quilt)["QuiltWidth"], self.db.get_quilt(quilt)["QuiltLength"]),
                         (60_500_000, 80_000_000))
        with self.assertRaises(FieldError):
            self.db.update_quilt(quilt, 1, "Measured", "0", "80")
        self.db.update_quilt(quilt, 1, "Measured", "", "90")
        with self.assertRaises(FieldError):
            self.db.update_quilt(quilt, 1, "Measured", "50", "90")
        path = self.db.path
        self.db.close()
        self.db = Database(path)
        self.assertEqual((self.db.get_quilt(quilt)["QuiltWidth"], self.db.get_quilt(quilt)["QuiltLength"]),
                         (None, 90_000_000))

    def test_v23_quilt_dimensions_upgrade_preserves_existing_quilt(self):
        path = self.db.path
        with self.db.connection:
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Quilt Layout Plans' "
                "AND FieldName='QuiltWidth'",
                ("Enter the quilt's finished width in inches.",
                 "The planned back adds the same margin on both sides. Use the supported exact inch formats."))
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom length help' WHERE TableName='Quilt Layout Plans' "
                "AND FieldName='QuiltLength'")
            self.db.connection.execute("PRAGMA user_version=23")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(path)
        self.db = Database(path, upgrade=True)
        row = self.db.get_quilt(self.quilt_id)
        self.assertEqual((row["QuiltName"], row["QuiltWidth"], row["QuiltLength"]), ("Test quilt", None, None))
        self.assertEqual(self.db.quilt_uses(self.quilt_id)[0]["Quantity"], 2)
        self.assertTrue(self.db.upgrade_backup.exists())
        self.assertIn("For a quilt back", self.db.help_pair("Quilt Layout Plans", "QuiltWidth")[1])
        self.assertEqual(self.db.help_pair("Quilt Layout Plans", "QuiltLength")[1], "Custom length help")

    def test_custom_colors_persist_and_plan_only_after_matching_fabric_exists(self):
        self.db.add_dropdown_choice("Block Parts", "PartColor", "Ocean Blue")
        self.db.add_dropdown_item("Color", "Deep Sea")
        block_id = self.db.add_block(block(BlockName="Custom color"))
        self.db.save_block_part(block_id, 1, part(PartColor="Ocean Blue"))
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        quilt = self.db.add_quilt("Custom quilt")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        self.db.add_quilt_mapping(quilt, 2, "Ocean Blue", "Deep Sea")
        self.assertTrue(self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 3))["PlanData"]["missing"])
        self.db.save_piece(fabric(Color="Deep Sea", UsableWidth="40", UsableLength="40"))
        self.assertFalse(self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 3))["PlanData"]["missing"])
        path = self.db.path
        self.db.close()
        self.db = Database(path)
        self.assertIn("Ocean Blue", self.db.dropdown_items("Block Parts", "PartColor"))
        self.assertEqual(self.db.block_parts(block_id)[0]["PartColor"], "Ocean Blue")
        self.assertEqual(self.db.quilt_mappings(quilt)[0]["InventoryColor"], "Deep Sea")

    def test_layout_snapshots_survive_changes_and_detect_stale_edits(self):
        ids, _ = self.db.create_quilt_layouts(self.quilt_id, 2, 20_000_000, 10_000_000)
        self.assertTrue(ids)
        saved = self.db.get_quilt_layout(ids[0])
        placements = saved["LayoutData"]["placements"]
        placements[0]["x"] = "-1000000"
        self.db.save_quilt_layout(ids[0], saved["Revision"], placements)
        with self.assertRaises(FieldError):
            self.db.save_quilt_layout(ids[0], saved["Revision"], placements)
        self.db.set_quilt_use(self.quilt_id, 2, self.block_id, 3)
        path = self.db.path
        self.db.close()
        self.db = Database(path)
        restored = self.db.get_quilt_layout(ids[0])
        self.assertEqual(restored["LayoutData"]["placements"][0]["x"], "-1000000")
        self.assertEqual(restored["LayoutData"]["uses"][0]["quantity"], 2)
        self.assertEqual(restored["QuiltRevision"], 2)

    def test_manual_layout_can_start_without_an_exact_fit(self):
        ids, stopped = self.db.create_quilt_layouts(self.quilt_id, 2, 20_000_000, 20_000_000)
        self.assertEqual((ids, stopped), ([], False))
        layout_id = self.db.create_quilt_layout_draft(self.quilt_id, 2, 20_000_000, 20_000_000)
        data = self.db.get_quilt_layout(layout_id)["LayoutData"]
        self.assertEqual(len(data["placements"]), 2)
        self.assertEqual([(item["x"], item["y"]) for item in data["placements"]], [("0", "0"), ("0", "0")])
        from quilting.quilt_layout import layout_issues
        self.assertTrue(all(item["in_tray"] for item in data["placements"]))
        self.assertFalse(layout_issues(data["uses"], data["width"], data["length"], data["placements"])["overlap"])
        self.db.save_quilt_layout(layout_id, 1, data["placements"])
        path = self.db.path
        self.db.close()
        self.db = Database(path)
        self.assertTrue(all(item["in_tray"] for item in self.db.get_quilt_layout(layout_id)["LayoutData"]["placements"]))

    def test_layout_rotations_persist_and_invalid_angles_are_rejected(self):
        layout = self.db.create_quilt_layout_draft(self.quilt_id, 2, 30_000_000, 30_000_000)
        placements = self.db.get_quilt_layout(layout)["LayoutData"]["placements"]
        revision = 1
        for angle in range(0, 360, 45):
            placements[0]["rotation"] = angle
            self.db.save_quilt_layout(layout, revision, placements)
            revision += 1
            self.assertEqual(self.db.get_quilt_layout(layout)["LayoutData"]["placements"][0]["rotation"], angle)
        for angle in (30, -45, 360, "45"):
            placements[0]["rotation"] = angle
            with self.subTest(angle=angle), self.assertRaises(FieldError):
                self.db.save_quilt_layout(layout, revision, placements)
        path = self.db.path
        self.db.close()
        self.db = Database(path)
        self.assertEqual(self.db.get_quilt_layout(layout)["LayoutData"]["placements"][0]["rotation"], 315)

    def test_delete_layout_is_scoped_revision_checked_and_persistent(self):
        layout = self.db.create_quilt_layout_draft(self.quilt_id, 2, 20_000_000, 10_000_000)
        other_layout = self.db.create_quilt_layout_draft(self.quilt_id, 2, 20_000_000, 10_000_000)
        other_quilt = self.db.add_quilt("Other")
        plan = self.db.create_quilt_plan(self.quilt_id, 2)
        data = self.db.get_quilt_layout(layout)["LayoutData"]
        self.db.save_quilt_layout(layout, 1, data["placements"])
        for quilt, revision in ((self.quilt_id, 1), (other_quilt, 2)):
            with self.assertRaises(FieldError) as error:
                self.db.delete_quilt_layout(quilt, layout, revision)
            self.assertEqual(error.exception.key, "Conflict")
        self.db.delete_quilt_layout(self.quilt_id, layout, 2)
        path = self.db.path
        self.db.close()
        self.db = Database(path)
        self.assertEqual([row["ID"] for row in self.db.quilt_layouts(self.quilt_id)], [other_layout])
        self.assertEqual(self.db.get_quilt(self.quilt_id)["Revision"], 2)
        self.assertEqual(self.db.quilt_uses(self.quilt_id)[0]["Quantity"], 2)
        self.assertEqual(self.db.get_quilt_plan(plan)["QuiltID"], self.quilt_id)
        with self.assertRaises(FieldError) as error:
            self.db.save_quilt_layout(layout, 2, data["placements"])
        self.assertEqual(error.exception.key, "MissingRecord")

    def test_existing_default_layout_help_updates_without_overwriting_custom_help(self):
        path = self.db.path
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Edit Quilt Layout' AND FieldName='Rotation'",
                ("Choose a block rotation.", "Choose 0 or 90 degrees."))
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                ("Edit one saved block layout.",
                 "Select a block, enter its position and rotation, and apply it. "
                 "Drafts can have gaps, overlaps or blocks outside the target.",
                 "Edit Quilt Layout", "ScreenHelp"))
            self.db.connection.execute(
                "UPDATE HelpText SET FullText=? WHERE TableName=? AND FieldName=?",
                ("My custom help", "Edit Quilt Layout", "QuiltLayoutBlocks"))
        self.db.close()
        self.db = Database(path)
        self.assertIn("tray", self.db.help_pair("Edit Quilt Layout", "ScreenHelp")[1])
        self.assertIn("45-degree", self.db.help_pair("Edit Quilt Layout", "Rotation")[1])
        self.assertEqual(self.db.help_pair("Edit Quilt Layout", "QuiltLayoutBlocks")[1], "My custom help")

    def test_bulk_plan_deletion_is_atomic_and_scoped(self):
        layout_ids = [self.db.create_quilt_layout_draft(self.quilt_id, 2, 20_000_000, 10_000_000)
                      for _ in range(2)]
        plans = [self.db.create_quilt_plan(self.quilt_id, 2) for _ in range(2)]
        other = self.db.add_quilt("Other")
        self.db.set_quilt_use(other, 1, self.block_id, 1)
        other_plan = self.db.create_quilt_plan(other, 2)
        other_layout = self.db.create_quilt_layout_draft(other, 2, 10_000_000, 10_000_000)
        for revisions in ({layout_ids[0]: 1, layout_ids[1]: 99},
                          {layout_ids[0]: 1, other_layout: 1}):
            with self.assertRaises(FieldError):
                self.db.delete_quilt_layouts(self.quilt_id, revisions)
            self.assertEqual(len(self.db.quilt_layouts(self.quilt_id)), 2)
        for ids in ([plans[0], other_plan], [plans[0], 999999]):
            with self.assertRaises(FieldError):
                self.db.delete_quilt_plans(self.quilt_id, ids)
            self.assertEqual(len(self.db.quilt_plans(self.quilt_id)), 2)
        self.db.delete_quilt_layouts(self.quilt_id, dict.fromkeys(layout_ids, 1))
        self.db.delete_quilt_plans(self.quilt_id, plans)
        path = self.db.path
        self.db.close()
        self.db = Database(path)
        self.assertEqual(self.db.quilt_layouts(self.quilt_id), [])
        self.assertEqual(self.db.quilt_plans(self.quilt_id), [])
        self.assertEqual(self.db.get_quilt_plan(other_plan)["QuiltID"], other)
        self.assertEqual(self.db.get_quilt_layout(other_layout)["QuiltID"], other)
        self.assertEqual(self.db.quilt_uses(self.quilt_id)[0]["Quantity"], 2)
        self.assertEqual(self.db.get_quilt(self.quilt_id)["Revision"], 2)

    def test_layout_schema_upgrade_preserves_existing_quilt(self):
        path = self.db.path
        with self.db.connection:
            self.db.connection.execute("DROP TABLE QuiltLayout")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute("PRAGMA user_version=22")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(path)
        self.db = Database(path, upgrade=True)
        self.assertEqual(self.db.quilt_uses(self.quilt_id)[0]["Quantity"], 2)
        self.assertEqual(self.db.quilt_layouts(self.quilt_id), [])
        self.assertTrue(self.db.upgrade_backup.exists())

    def make_rule_quilt(self, mode, groups=None):
        block_id = self.db.add_block(block(BlockName="Rules"))
        small_part = self.db.save_block_part(block_id, 1, part(
            PartName="Small", NumberInBlock="1", PartWidth="4"))
        large_part = self.db.save_block_part(block_id, 2, part(
            PartName="Large", NumberInBlock="1", PartWidth="6"))
        placements = self.db.block_placements(block_id)
        large_place = next(p for p in placements if p["BlockPartID"] == large_part)
        self.db.save_block_placement(block_id, 3, large_place["ID"], 4_000_000, 0, 0, False)
        group_map = {p["ID"]: groups[p["BlockPartID"]] for p in placements} if groups else {}
        self.db.save_block_fabric_rule(block_id, 4, mode, group_map)
        self.db.approve_block(block_id, 5)
        quilt = self.db.add_quilt("Rules quilt")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        return quilt, block_id, small_part, large_part, placements

    def test_placement_assignments_distinguish_instances_of_same_part(self):
        block_id = self.db.copy_block(self.block_id)
        placements = self.db.block_placements(block_id)
        self.db.save_block_fabric_rule(block_id, 1, "Grouped", {})
        self.db.approve_block(block_id, 2)
        quilt = self.db.add_quilt("Position choices")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        first = self.db.save_piece(fabric(FabricName="First", Color="Red", UsableWidth="12", UsableLength="12"))
        second = self.db.save_piece(fabric(FabricName="Second", Color="Red", UsableWidth="12", UsableLength="12"))
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        self.db.save_quilt_placement_fabrics(quilt, 3, block_id,
                                             {placements[0]["ID"]: [first], placements[1]["ID"]: [second]})
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 4))["PlanData"]
        actual = {cut["placement_id"]: entry["source"]["ID"]
                  for entry in plan["sources"] for cut in entry["cuts"]}
        self.assertEqual(actual, {placements[0]["ID"]: first, placements[1]["ID"]: second})
        with self.assertRaises(FieldError):
            self.db.save_quilt_placement_fabrics(quilt, 4, block_id, {999999: [first]})

    def test_group_assignment_allows_multiple_pieces_with_same_fabric_name(self):
        quilt, block_id, _, _, placements = self.make_rule_quilt("Grouped")
        copy_id = self.db.copy_block(block_id)
        copied = self.db.block_placements(copy_id)
        self.db.save_block_fabric_rule(copy_id, 1, "Grouped", {p["ID"]: "Same" for p in copied})
        self.db.approve_block(copy_id, 2)
        quilt = self.db.add_quilt("Grouped choices")
        self.db.set_quilt_use(quilt, 1, copy_id, 1)
        first = self.db.save_piece(fabric(FabricName="Same", Color="Red", UsableWidth="7", UsableLength="11"))
        second = self.db.save_piece(fabric(FabricName="same", Color="Red", UsableWidth="5", UsableLength="11"))
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        self.db.save_quilt_placement_fabrics(
            quilt, 3, copy_id, {p["ID"]: [first, second] for p in copied})
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 4))["PlanData"]
        self.assertEqual({entry["source"]["ID"] for entry in plan["sources"]}, {first, second})

    def test_upgrade_expands_existing_grouped_part_assignments_to_placements(self):
        quilt, block_id, small, _, placements = self.make_rule_quilt("Grouped")
        source = self.db.save_piece(fabric(FabricName="Saved", Color="Red"))
        self.db.save_quilt_part_fabrics(quilt, 2, block_id, {small: [source]})
        path = self.db.path
        self.db.close()
        connection = sqlite3.connect(path)
        try:
            connection.execute("DROP TABLE QuiltPlacementFabric")
            connection.execute("ALTER TABLE BlockPart DROP COLUMN Vertices")
            connection.execute("ALTER TABLE BlockPart DROP COLUMN SlantOffset")
            connection.execute("ALTER TABLE BlockPart DROP COLUMN Applique")
            connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            connection.execute("PRAGMA user_version=18")
            connection.commit()
        finally:
            connection.close()
        self.db = Database(path, upgrade=True)
        expected = {p["ID"]: [source] for p in placements if p["BlockPartID"] == small}
        self.assertEqual(self.db.quilt_placement_fabrics(quilt), expected)
        self.assertEqual(self.db.quilt_part_fabrics(quilt), {})

    def test_distinct_uses_smallest_fitting_sources_in_decreasing_part_size(self):
        quilt, _, small_part, large_part, _ = self.make_rule_quilt("Distinct")
        too_small = self.db.save_piece(fabric(FabricName="Tiny", Color="Red",
                                              UsableWidth="5", UsableLength="11"))
        middle = self.db.save_piece(fabric(FabricName="Middle", Color="Red",
                                           UsableWidth="7", UsableLength="11"))
        self.db.save_piece(fabric(FabricName="Large", Color="Red", UsableWidth="20", UsableLength="20"))
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 3))["PlanData"]
        selected = {cut["part_id"]: entry["source"]["ID"] for entry in plan["sources"] for cut in entry["cuts"]}
        self.assertEqual(selected, {large_part: middle, small_part: too_small})
        self.assertFalse(plan["missing"])

    def test_reuse_prompts_without_lock_preserves_prior_choices_and_cancel_saves_nothing(self):
        quilt, _, small_part, large_part, _ = self.make_rule_quilt("Distinct")
        first = self.db.save_piece(fabric(FabricName="One", Color="Red", UsableWidth="11", UsableLength="22"))
        self.db.save_piece(fabric(FabricName="one", Color="Red", UsableWidth="12", UsableLength="22"))
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        events = []

        def allow(item):
            events.append(item["part_name"])
            other = Database(self.db.path)
            try:
                other.add_quilt("No lock held")
            finally:
                other.close()
            return True

        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 3, reuse_decision=allow))["PlanData"]
        self.assertEqual(events, ["Small"])
        cuts = {cut["part_id"]: entry["source"]["ID"] for entry in plan["sources"] for cut in entry["cuts"]}
        self.assertEqual(cuts[large_part], first)
        self.assertIn(small_part, cuts)
        count = len(self.db.quilt_plans(quilt))
        with self.assertRaises(PlanningCancelled):
            self.db.create_quilt_plan(quilt, 3, reuse_decision=lambda item: False)
        self.assertEqual(len(self.db.quilt_plans(quilt)), count)
        self.assertFalse(self.db.connection.in_transaction)

    def test_grouped_positions_use_same_name_across_pieces_and_enforce_restrictions(self):
        quilt, block_id, small_part, large_part, placements = self.make_rule_quilt("Grouped")
        groups = {p["ID"]: "Mirror" for p in placements}
        copy_id = self.db.copy_block(block_id)
        copied = self.db.block_placements(copy_id)
        self.db.save_block_fabric_rule(copy_id, 1, "Grouped", {p["ID"]: "Mirror" for p in copied})
        self.assertEqual(set(self.db.block_fabric_rule(copy_id)["groups"].values()), {"Mirror"})
        # Groups can span different part definitions, even when each must use a different piece.
        original = self.db.connection.execute("SELECT Revision FROM QuiltBlock WHERE ID=?", (block_id,)).fetchone()[0]
        with self.assertRaises(FieldError):
            self.db.save_block_fabric_rule(block_id, original, "Grouped", groups)
        quilt2 = self.db.add_quilt("Grouped")
        self.db.approve_block(copy_id, 2)
        self.db.set_quilt_use(quilt2, 1, copy_id, 1)
        first = self.db.save_piece(fabric(FabricName="Same", Color="Red", UsableWidth="7", UsableLength="11"))
        second = self.db.save_piece(fabric(FabricName="same", Color="Red", UsableWidth="5", UsableLength="11"))
        self.db.save_piece(fabric(FabricName="Different", Color="Red", UsableWidth="5", UsableLength="11"))
        self.db.add_quilt_mapping(quilt2, 2, "Red", "Red")
        copied_parts = self.db.block_parts(copy_id)
        self.db.save_quilt_part_fabrics(quilt2, 3, copy_id,
                                        {copied_parts[0]["ID"]: [second], copied_parts[1]["ID"]: [first]})
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt2, 4))["PlanData"]
        self.assertEqual({entry["source"]["ID"] for entry in plan["sources"]}, {first, second})
        self.assertFalse(plan["missing"])
        self.db.save_quilt_part_fabrics(quilt2, 4, copy_id,
                                        {copied_parts[0]["ID"]: [second], copied_parts[1]["ID"]: [second]})
        with self.assertRaises(FieldError):
            self.db.create_quilt_plan(quilt2, 5)
        self.assertEqual(len(self.db.quilt_plans(quilt2)), 1)

    def test_changes_during_prompt_invalidate_snapshot(self):
        quilt, _, _, _, _ = self.make_rule_quilt("Distinct")
        source = self.db.save_piece(fabric(FabricName="Only", Color="Red",
                                           UsableWidth="12", UsableLength="22"))
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")

        def change_inventory(_item):
            other = Database(self.db.path)
            try:
                other.save_piece(fabric(FabricName="Only", Color="Red", UsableWidth="13", UsableLength="22"),
                                 source, 1)
            finally:
                other.close()
            return True

        with self.assertRaises(FieldError) as error:
            self.db.create_quilt_plan(quilt, 3, reuse_decision=change_inventory)
        self.assertIn("changed during planning", error.exception.details["detail"])
        self.assertEqual(self.db.quilt_plans(quilt), [])
        self.assertFalse(self.db.connection.in_transaction)

    def test_used_markers_are_independent_per_block_copy(self):
        quilt, block_id, _, _, _ = self.make_rule_quilt("Distinct")
        self.db.save_piece(fabric(FabricName="Only", Color="Red", UsableWidth="30", UsableLength="30"))
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        self.db.set_quilt_use(quilt, 3, block_id, 2)
        prompts = []
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(
            quilt, 4, reuse_decision=lambda item: prompts.append(item["block_number"]) or True))["PlanData"]
        self.assertEqual(prompts, [1, 2])
        self.assertEqual(sum(len(source["cuts"]) for source in plan["sources"]), 4)

    def test_exhausted_inventory_cancels_without_requesting_reuse(self):
        quilt, _, _, _, _ = self.make_rule_quilt("Distinct")
        self.db.save_piece(fabric(FabricName="Only", Color="Red", UsableWidth="7", UsableLength="11"))
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        prompts = []
        with self.assertRaises(FieldError) as error:
            self.db.create_quilt_plan(quilt, 3, reuse_decision=lambda item: prompts.append(item) or True)
        detail = error.exception.details["detail"]
        self.assertIn("No plan was saved", detail)
        self.assertIn("Part Small", detail)
        self.assertIn("cut 4 1/2 x 10 1/2 in", detail)
        self.assertIn("part color Red; mapped colors Red", detail)
        self.assertIn("Fabric Only", detail)
        self.assertIn("7 x 11 in", detail)
        self.assertIn("remaining free rectangles", detail)
        self.assertIn("not inventory consumption", detail)
        self.assertEqual(prompts, [])
        self.assertEqual(self.db.quilt_plans(quilt), [])

    def test_shortage_explains_when_no_fabric_has_a_mapped_color(self):
        quilt, _, _, _, _ = self.make_rule_quilt("Grouped")
        self.db.save_piece(fabric(FabricName="Blue", Color="Blue"))
        with self.assertRaises(FieldError) as error:
            self.db.create_quilt_plan(quilt, 2)
        detail = error.exception.details["detail"]
        self.assertIn("mapped colors none", detail)
        self.assertIn("Selected available fabric matching these colors", detail)
        self.assertIn("\nNone.", detail)
        self.assertEqual(self.db.quilt_plans(quilt), [])

    def test_group_shortage_identifies_all_members_and_assigned_fabric(self):
        _, block_id, _, _, _ = self.make_rule_quilt("Grouped")
        copy_id = self.db.copy_block(block_id)
        placements = self.db.block_placements(copy_id)
        self.db.save_block_fabric_rule(copy_id, 1, "Grouped", {p["ID"]: "Shared" for p in placements})
        self.db.approve_block(copy_id, 2)
        quilt = self.db.add_quilt("Group shortage")
        self.db.set_quilt_use(quilt, 1, copy_id, 1)
        source = self.db.save_piece(fabric(FabricName="Shared", Color="Red",
                                           ColorValue="4", UsableWidth="7", UsableLength="11"))
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        parts = self.db.block_parts(copy_id)
        self.db.save_quilt_part_fabrics(quilt, 3, copy_id, {p["ID"]: [source] for p in parts})
        with self.assertRaises(FieldError) as error:
            self.db.create_quilt_plan(quilt, 4)
        detail = error.exception.details["detail"]
        self.assertIn("Part Small", detail)
        self.assertIn("Part Large", detail)
        self.assertIn(f"assigned fabric IDs {source}", detail)
        self.assertIn(f"Fabric Shared (ID {source}), color Red, value 4", detail)
        self.assertIn("Group members may need the same fabric name", detail)
        self.assertEqual(self.db.quilt_plans(quilt), [])

    def test_part_assignments_restrict_mapping_persist_and_leave_saved_plan_unchanged(self):
        red_a = self.db.save_piece(fabric(FabricName="A", Color="Red", UsableWidth="12", UsableLength="22"))
        red_b = self.db.save_piece(fabric(FabricName="B", Color="Red", UsableWidth="12", UsableLength="22"))
        blue = self.db.save_piece(fabric(FabricName="C", Color="Blue", UsableWidth="12", UsableLength="22"))
        self.db.add_quilt_mapping(self.quilt_id, 2, "Red", "Red")
        part_id = self.db.block_parts(self.block_id)[0]["ID"]
        before_id = self.db.create_quilt_plan(self.quilt_id, 3)
        old = json.dumps(self.db.get_quilt_plan(before_id)["PlanData"], sort_keys=True)
        self.db.save_quilt_part_fabrics(self.quilt_id, 3, self.block_id, {part_id: [red_b, blue]})
        with self.assertRaises(FieldError):
            self.db.save_quilt_part_fabrics(self.quilt_id, 3, self.block_id, {part_id: [red_a]})
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(self.quilt_id, 4))
        self.assertEqual([entry["source"]["ID"] for entry in plan["PlanData"]["sources"]], [red_b])
        self.assertEqual(plan["PlanData"]["assignments"][str(part_id)], [red_b, blue])
        self.assertIn(f"part ID {part_id}", QuiltScreenMixin.quilt_plan_description(plan))
        self.assertEqual(json.dumps(self.db.get_quilt_plan(before_id)["PlanData"], sort_keys=True), old)
        restricted = self.db.get_quilt_plan(self.db.create_quilt_plan(self.quilt_id, 4, [red_a]))
        self.assertFalse(restricted["PlanData"]["sources"])
        self.assertEqual(restricted["PlanData"]["missing"][0]["count"], 4)
        self.db.save_quilt_part_fabrics(self.quilt_id, 4, self.block_id, {})
        self.assertEqual(self.db.quilt_part_fabrics(self.quilt_id), {})
        unrestricted = self.db.get_quilt_plan(self.db.create_quilt_plan(self.quilt_id, 5, [red_a]))
        self.assertEqual(unrestricted["PlanData"]["sources"][0]["source"]["ID"], red_a)

    def test_assignments_are_scoped_to_quilt_and_removed_with_block(self):
        source = self.db.save_piece(fabric(Color="Red"))
        part_id = self.db.block_parts(self.block_id)[0]["ID"]
        other = self.db.add_quilt("Other")
        self.db.set_quilt_use(other, 1, self.block_id, 1)
        self.db.save_quilt_part_fabrics(self.quilt_id, 2, self.block_id, {part_id: [source]})
        self.assertEqual(self.db.quilt_part_fabrics(other), {})
        with self.assertRaises(FieldError):
            self.db.save_quilt_part_fabrics(other, 2, self.block_id, {999999: [source]})
        self.db.remove_quilt_use(self.quilt_id, 3, self.block_id)
        self.assertEqual(self.db.quilt_part_fabrics(self.quilt_id), {})

    def test_v15_upgrade_preserves_quilt_and_unrestricted_plans(self):
        source = self.db.save_piece(fabric(Color="Red", UsableWidth="12", UsableLength="22"))
        self.db.add_quilt_mapping(self.quilt_id, 2, "Red", "Red")
        plan_id = self.db.create_quilt_plan(self.quilt_id, 3)
        old_data = self.db.get_quilt_plan(plan_id)["PlanData"]
        old_data.pop("assignments")
        before = json.dumps(old_data, sort_keys=True)
        with self.db.connection:
            self.db.connection.execute("UPDATE QuiltPlan SET PlanData=? WHERE ID=?", (before, plan_id))
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText='Custom hover', FullText='Custom help' "
                "WHERE TableName='Eligible Fabrics' AND FieldName='BlockPartChoice'")
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Eligible Fabrics' "
                "AND FieldName='ScreenHelp'",
                ("Review fabrics matching a block part's color value range.",
                 "Choose a part to list value-eligible available fabric in the Fabric working "
                 "selection. Map inventory colors on the Quilt screen; planning also checks "
                 "those mappings and the size of each piece."))
            self.db.connection.execute("DROP TABLE QuiltPartFabric")
            self.db.connection.execute("ALTER TABLE BlockPart DROP COLUMN Vertices")
            self.db.connection.execute("ALTER TABLE BlockPart DROP COLUMN SlantOffset")
            self.db.connection.execute("ALTER TABLE BlockPart DROP COLUMN Applique")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute("PRAGMA user_version=15")
        path = self.db.path
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(path)
        self.db = Database(path, upgrade=True)
        self.assertEqual(self.db.connection.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        self.assertTrue(self.db.upgrade_backup.exists())
        self.assertEqual(self.db.quilt_part_fabrics(self.quilt_id), {})
        self.assertEqual(self.db.help_pair("Eligible Fabrics", "BlockPartChoice"), ("Custom hover", "Custom help"))
        self.assertIn("Save Selection and Return", self.db.help_pair("Eligible Fabrics", "ScreenHelp")[1])
        self.assertEqual(json.dumps(self.db.get_quilt_plan(plan_id)["PlanData"], sort_keys=True), before)
        self.assertIn("Required parts:", QuiltScreenMixin.quilt_plan_description(self.db.get_quilt_plan(plan_id)))
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(self.quilt_id, 3))
        self.assertEqual(plan["PlanData"]["sources"][0]["source"]["ID"], source)

    def test_multiple_parts_share_small_source_and_inventory_is_unchanged(self):
        small = self.db.save_piece(fabric(FabricName="Small", Color="Red", UsableWidth="12", UsableLength="22"))
        large = self.db.save_piece(fabric(FabricName="Large", Color="Red", UsableWidth="100", UsableLength="100"))
        self.db.add_quilt_mapping(self.quilt_id, 2, "Red", "Red")
        before = self.db.pieces()
        plan_id = self.db.create_quilt_plan(self.quilt_id, 3)
        plan = self.db.get_quilt_plan(plan_id)["PlanData"]
        self.assertEqual(plan["part_count"], 4)
        self.assertEqual(plan["missing"], [])
        self.assertEqual([entry["source"]["ID"] for entry in plan["sources"]], [small])
        self.assertEqual(len(plan["sources"][0]["cuts"]), 4)
        self.assertEqual(self.db.pieces(), before)
        self.assertEqual(self.db.get_piece(large)["Revision"], 1)
        cuts = plan["sources"][0]["cuts"]
        for i, cut in enumerate(cuts):
            for other in cuts[:i]:
                overlap = (cut["x"] < other["x"] + other["source_width"]
                           and other["x"] < cut["x"] + cut["source_width"]
                           and cut["y"] < other["y"] + other["source_length"]
                           and other["y"] < cut["y"] + cut["source_length"])
                self.assertFalse(overlap)

    def test_unmapped_and_insufficient_fabric_produce_saved_partial_plan(self):
        self.db.save_piece(fabric(Color="Red", UsableWidth="6", UsableLength="11"))
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(self.quilt_id, 2))["PlanData"]
        self.assertEqual(plan["missing"][0]["count"], 4)
        self.db.add_quilt_mapping(self.quilt_id, 2, "Red", "Red")
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(self.quilt_id, 3))["PlanData"]
        self.assertEqual(len(plan["sources"][0]["cuts"]), 1)
        self.assertEqual(plan["missing"][0]["count"], 3)

    def test_part_ranges_limit_matching_pieces_and_saved_plan_is_a_snapshot(self):
        block_id = self.db.add_block(block(BlockName="Contrasting"))
        light_id = self.db.save_block_part(block_id, 1, part(
            PartName="Light", NumberInBlock="1", MinimumColorValue="1", MaximumColorValue="4"))
        dark_id = self.db.save_block_part(block_id, 2, part(
            PartName="Dark", NumberInBlock="1", MinimumColorValue="7", MaximumColorValue="10"))
        dark_placement = next(p for p in self.db.block_placements(block_id) if p["BlockPartID"] == dark_id)
        self.db.save_block_placement(block_id, 3, dark_placement["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 4)
        quilt = self.db.add_quilt("Contrast")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        for value in ("", "5", "1", "10"):
            self.db.save_piece(fabric(FabricName=f"Value {value}", Color="Red", ColorValue=value,
                                      UsableWidth="6", UsableLength="11"))
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        plan_id = self.db.create_quilt_plan(quilt, 3)
        plan = self.db.get_quilt_plan(plan_id)
        by_part = {cut["part_id"]: entry["source"]["ColorValue"]
                   for entry in plan["PlanData"]["sources"] for cut in entry["cuts"]}
        self.assertEqual(by_part, {light_id: 1, dark_id: 10})
        self.assertFalse(plan["PlanData"]["missing"])
        self.assertIn("color value 1-4", cutting_list_description(plan, "Entire Quilt"))
        before = json.dumps(plan["PlanData"], sort_keys=True)
        light_source = next(entry["source"]["ID"] for entry in plan["PlanData"]["sources"]
                            if entry["source"]["ColorValue"] == 1)
        self.db.save_quilt_part_fabrics(quilt, 3, block_id, {light_id: [light_source]})
        self.db.save_piece(fabric(FabricName="Value 1", Color="Red", ColorValue="5",
                                  UsableWidth="6", UsableLength="11"),
                           light_source, 1)
        self.assertEqual(json.dumps(self.db.get_quilt_plan(plan_id)["PlanData"], sort_keys=True), before)
        new_plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 4))["PlanData"]
        self.assertEqual(new_plan["missing"][0]["part_id"], light_id)
        self.assertEqual(new_plan["missing"][0]["count"], 1)

    def test_v13_upgrade_renames_saved_plan_source_pattern(self):
        self.db.save_piece(fabric(Color="Red", FabricPattern="Floral", UsableWidth="12", UsableLength="22",
                                  Notes="PatternName is just text"))
        self.db.add_quilt_mapping(self.quilt_id, 2, "Red", "Red")
        plan_id = self.db.create_quilt_plan(self.quilt_id, 3)
        plan = self.db.get_quilt_plan(plan_id)["PlanData"]
        source = plan["sources"][0]["source"]
        source["PatternName"] = source.pop("FabricPattern")
        with self.db.connection:
            self.db.connection.execute("UPDATE QuiltPlan SET PlanData=? WHERE ID=?", (json.dumps(plan), plan_id))
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute("PRAGMA user_version=13")
        path = self.db.path
        self.db.close()
        self.db = Database(path, upgrade=True)
        source = self.db.get_quilt_plan(plan_id)["PlanData"]["sources"][0]["source"]
        self.assertEqual(source["FabricPattern"], "Floral")
        self.assertNotIn("PatternName", source)
        self.assertEqual(source["Notes"], "PatternName is just text")

    def test_v14_upgrade_preserves_old_saved_plan_and_reporting(self):
        self.db.save_piece(fabric(Color="Red", UsableWidth="12", UsableLength="22"))
        self.db.add_quilt_mapping(self.quilt_id, 2, "Red", "Red")
        plan_id = self.db.create_quilt_plan(self.quilt_id, 3)
        old = self.db.get_quilt_plan(plan_id)["PlanData"]
        for use in old["uses"]:
            for record in use["parts"]:
                record.pop("MinimumColorValue")
                record.pop("MaximumColorValue")
        for entry in old["sources"]:
            entry["source"].pop("ColorValue")
            for cut in entry["cuts"]:
                cut.pop("MinimumColorValue")
                cut.pop("MaximumColorValue")
        with self.db.connection:
            self.db.connection.execute("UPDATE QuiltPlan SET PlanData=? WHERE ID=?", (json.dumps(old), plan_id))
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltLength")
            self.db.connection.execute("ALTER TABLE Quilt DROP COLUMN QuiltWidth")
            self.db.connection.execute("PRAGMA user_version=14")
        path = self.db.path
        self.db.close()
        self.db = Database(path, upgrade=True)
        plan = self.db.get_quilt_plan(plan_id)
        self.assertEqual(plan["PlanData"], old)
        self.assertIn("Cutting list:", cutting_list_description(plan, "Entire Quilt"))
        regenerated = self.db.get_quilt_plan(self.db.create_quilt_plan(self.quilt_id, 3))["PlanData"]
        self.assertFalse(regenerated["missing"])

    def test_quilts_share_approved_version_and_conflicts_are_rejected(self):
        second = self.db.add_quilt("Another")
        self.db.set_quilt_use(second, 1, self.block_id, 1)
        self.assertEqual(self.db.quilt_uses(second)[0]["ID"], self.block_id)
        with self.assertRaises(FieldError):
            self.db.set_quilt_use(self.quilt_id, 1, self.block_id, 3)
        draft = self.db.copy_block(self.block_id)
        with self.assertRaises(FieldError):
            self.db.set_quilt_use(second, 2, draft, 1)
        with self.assertRaises(FieldError):
            self.db.add_quilt_mapping(second, 2, "Red", "not in inventory")


class QuiltCuttingListTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "reports.db")
        quilt = self.db.add_quilt("Report quilt")
        for index in range(6):
            size, scale = ("1", "200") if index == 1 else ("2", "100")
            block_id = self.db.add_block(block(BlockName=f"Block {index + 1}", FinishedWidth=size,
                                               FinishedLength=size, Scale=scale))
            self.db.save_block_part(block_id, 1, part(PartName=f"Panel {index + 1}", Shape="Square",
                                                     NumberInBlock="1", PartWidth=size, PartLength=size))
            self.db.approve_block(block_id, 2)
            self.db.set_quilt_use(quilt, index + 1, block_id, 6)
        self.fabric_a = self.db.save_piece(fabric(FabricName="First", Color="Red",
                                                  UsableWidth="2.5", UsableLength="45"))
        self.fabric_b = self.db.save_piece(fabric(FabricName="Second", Color="Red",
                                                  UsableWidth="2.5", UsableLength="40"))
        self.db.add_quilt_mapping(quilt, 7, "Red", "Red")
        self.plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, 8))

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_entire_quilt_combines_equivalent_scaled_parts_and_reports_sources_and_shortage(self):
        report = cutting_list_description(self.plan, "Entire Quilt")
        self.assertIn("Total blocks: 36; required parts: 36", report)
        self.assertEqual(report.count("36 Red Square"), 1)
        self.assertIn("finished width 2, length 2 in", report)
        self.assertIn("seam allowance 1/4 in; fabric rectangle needed (with seam allowance) 2 1/2 x 2 1/2 in", report)
        self.assertIn(f"18 from Fabric First ({self.fabric_a}) / Red, 2 1/2 x 45 in", report)
        self.assertIn(f"16 from Fabric Second ({self.fabric_b}) / Red, 2 1/2 x 40 in", report)
        self.assertIn("Missing: 2", report)

    def test_duplicate_names_in_saved_plan_are_distinguished_in_both_cutting_formats(self):
        for piece_id, length in ((self.fabric_a, "45"), (self.fabric_b, "40")):
            self.db.save_piece(fabric(FabricName="Same fabric", Color="Red",
                                      UsableWidth="2.5", UsableLength=length), piece_id, 1)
        plan_id = self.db.create_quilt_plan(self.plan["QuiltID"], self.plan["QuiltRevision"])
        self.db.save_piece(fabric(FabricName="Renamed", Color="Red",
                                  UsableWidth="2.5", UsableLength="45"), self.fabric_a, 2)
        plan = self.db.get_quilt_plan(plan_id)
        data = plan["PlanData"]
        before = json.dumps(data, sort_keys=True)
        for report in (cutting_list_description(plan, "Entire Quilt"),
                       cutting_list_description(plan, "By Block"),
                       QuiltScreenMixin.quilt_plan_description(plan)):
            self.assertIn(f"Same fabric ({self.fabric_a})", report)
            self.assertIn(f"Same fabric ({self.fabric_b})", report)
        self.assertEqual(json.dumps(data, sort_keys=True), before)

    def test_rounding_plan_output_does_not_change_snapshot_or_claim_fit(self):
        data = self.plan["PlanData"]
        source = data["sources"][0]
        source["source"]["UsableWidth"] = 2_510_000
        cut = source["cuts"][0]
        cut["cut_width"] = 2_510_000
        cut["x"] = 10_000
        before = json.dumps(data, sort_keys=True)
        for text in (QuiltScreenMixin.quilt_plan_description(self.plan),
                     cutting_list_description(self.plan, "Entire Quilt"),
                     cutting_list_description(self.plan, "By Block")):
            self.assertIn("~2 9/16", text)
            self.assertIn("~2 1/2", text)
            self.assertIn("verify rounded cuts fit without overlap", text)
            self.assertIn("check allocations before cutting", text)
        self.assertIn("source position ~0", QuiltScreenMixin.quilt_plan_description(self.plan))
        self.assertEqual(json.dumps(data, sort_keys=True), before)

    def test_by_block_keeps_block_totals_and_partial_allocations_separate(self):
        report = cutting_list_description(self.plan, "By Block")
        for index in range(6):
            self.assertIn(f"Block Block {index + 1} (ID", report)
            self.assertIn(f"Panel {index + 1} (part ID", report)
        self.assertEqual(report.count("quantity 6"), 6)
        self.assertEqual(report.count("6 Red Square"), 6)
        self.assertIn("Missing: 2", report)

    def test_distinct_geometry_seams_and_mirroring_are_not_combined(self):
        data = self.plan["PlanData"]
        second_use = data["uses"][1]
        second_use["block"]["SeamAllowance"] = 500_000
        cuts = [cut for source in data["sources"] for cut in source["cuts"]
                if cut["block_id"] == second_use["block"]["ID"]]
        cuts[0]["mirrored"] = True
        report = cutting_list_description(self.plan, "Entire Quilt")
        self.assertIn("1 Red Square; finished width 2, length 2 in; seam allowance 1/2 in", report)
        self.assertIn("5 Red Square; finished width 2, length 2 in; seam allowance 1/2 in", report)
        self.assertIn("30 Red Square; finished width 2, length 2 in; seam allowance 1/4 in", report)

    def test_triangle_side_lengths_remain_distinct_even_with_same_cut_bounds(self):
        data = self.plan["PlanData"]
        for use, sides in zip(data["uses"][:2], ((3, 3, 5), (5, 5, 6))):
            use["block"]["Scale"] = "100"
            part_data = use["parts"][0]
            part_data["Shape"] = "Isosceles Triangle"
            for field, value in zip(("SideA", "SideB", "SideC"), sides):
                part_data[field] = value * 1_000_000
        report = cutting_list_description(self.plan, "Entire Quilt")
        self.assertIn("6 Red Isosceles Triangle; finished a 3, b 3, c 5 in", report)
        self.assertIn("6 Red Isosceles Triangle; finished a 5, b 5, c 6 in", report)
