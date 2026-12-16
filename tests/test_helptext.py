import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from quilting.backs import INCH, generate_layouts
from quilting.database import Database, SCHEMA_VERSION, UpgradeRequired
from quilting.helptext import HELP_FIELDS, HELP_FILTER_FIELDS, default_help
from quilting.model import FieldError
from tests.test_inventory import assert_legacy_rows_preserved, downgrade_color_value_schema, downgrade_dropdown_schema, fabric


def previous_sketch_help(full):
    return full.replace(
        "nearby part corners and edges, including compatible edges of multiple parts;",
        "nearby part edges;").replace(
        "New instances appear as compact icons in the tray until positioned. "
        "Return to Tray lifts a selected part so it can be rotated before placing it again; "
        "Revert Part restores its saved placement when it does not conflict with staged changes. ",
        "New instances appear in the tray to the right until positioned. ",
    ).replace("using rounded bounding-box dimensions with a 1/4-inch floor.",
              "using rounded bounding-box dimensions with a 1/8-inch floor.")


class HelpTextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "help.db"
        self.db = Database(self.path)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_circular_box_help_updates_previous_default_but_keeps_custom_help(self):
        key = ("Circular Design", "Button:Accept Design")
        previous = ("Save the previewed pieces.", "Create the fixed pieces and placements immediately "
                    "in the still-empty draft block. Cancel makes no changes.")
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                (*previous, *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), default_help()[key])
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom circular help' WHERE TableName=? AND FieldName=?", key)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key)[1], "Custom circular help")

    def test_seam_corner_help_updates_old_default_and_preserves_custom_text(self):
        key = ("Draw Seam", "ScreenHelp")
        hover, full = default_help()[key]
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText=? WHERE TableName=? AND FieldName=?",
                (full.split(" After the first point, blue circles")[0], *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), (hover, full))
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom seam help' WHERE TableName=? AND FieldName=?", key)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key)[1], "Custom seam help")

    def test_gap_check_help_updates_old_default_and_preserves_custom_text(self):
        key = ("Draw Seam", "ScreenHelp")
        hover, full = default_help()[key]
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText=? WHERE TableName=? AND FieldName=?",
                (full.split(" Check Gaps outlines")[0], *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), (hover, full))
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom seam help' WHERE TableName=? AND FieldName=?", key)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key)[1], "Custom seam help")

    def test_connected_seam_help_updates_old_default_and_preserves_custom_text(self):
        key = ("Draw Seam", "ScreenHelp")
        hover, full = default_help()[key]
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText=? WHERE TableName=? AND FieldName=?",
                (full.split(" For a seam with bends,")[0], *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), (hover, full))
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom seam help' WHERE TableName=? AND FieldName=?", key)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key)[1], "Custom seam help")

    def test_generated_help_and_user_edits_survive_reopen_and_backup(self):
        defaults = default_help()
        rows = self.db.help_rows()
        self.assertEqual({(row["TableName"], row["FieldName"]) for row in rows}, set(defaults))
        for key, pair in defaults.items():
            self.assertTrue(all(text.strip() for text in pair), key)
            self.assertEqual(self.db.help_pair(*key), pair)
        row = rows[0]
        values = {field.name: row[field.name] for field in HELP_FIELDS}
        values.update(HoverText="My tooltip", FullText="My detailed help\nSecond paragraph.")
        self.db.save_help(row["ID"], values, row)
        # A missing future object is reseeded, while existing user text remains untouched.
        with self.db.connection:
            self.db.connection.execute("DELETE FROM HelpText WHERE ID = ?", (rows[1]["ID"],))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(len(self.db.help_rows()), len(defaults))
        self.assertEqual(self.db.help_pair(row["TableName"], row["FieldName"]),
                         (values["HoverText"], values["FullText"]))
        backup = Path(self.temp.name) / "backup.db"
        self.db.backup(backup)
        copied = Database(backup)
        try:
            self.assertEqual(copied.help_rows(), self.db.help_rows())
        finally:
            copied.close()

    def test_help_validation_immutable_keys_and_conflicts(self):
        row = self.db.help_rows()[0]
        values = {field.name: row[field.name] for field in HELP_FIELDS}
        for name, value in (("HoverText", " "), ("FullText", "x" * 16001),
                            ("TableName", "Other"), ("FieldName", "Other"),
                            ("RichText", "Sometimes")):
            with self.subTest(field=name), self.assertRaises(FieldError):
                self.db.save_help(row["ID"], {**values, name: value}, row)
        self.db.save_help(row["ID"], {**values, "FullText": "Changed elsewhere"}, row)
        with self.assertRaises(FieldError) as conflict:
            self.db.save_help(row["ID"], {**values, "HoverText": "Stale edit"}, row)
        self.assertEqual(conflict.exception.key, "Conflict")
        self.assertEqual(self.db.help_pair(row["TableName"], row["FieldName"])[1], "Changed elsewhere")
        self.assertFalse(self.db.connection.in_transaction)
        with self.assertRaises(FieldError):
            self.db.help_pair("Missing", "Missing")

    def test_rich_text_defaults_filters_saves_and_migrates_existing_help(self):
        row = self.db.help_rows()[0]
        self.assertEqual(row["RichText"], "False")
        values = {field.name: row[field.name] for field in HELP_FIELDS}
        values.update(FullText="<p><strong>Formatted Help</strong></p>", RichText="True")
        self.db.save_help(row["ID"], values, row)
        self.assertEqual(self.db.help_record(row["TableName"], row["FieldName"])["RichText"], 1)
        filters = {field.name: "" for field in HELP_FILTER_FIELDS}
        filters["RichText"] = "True"
        self.assertEqual(
            [item["ID"] for item in self.db.help_rows(filters)],
            [row["ID"]],
        )

        self.db.close()
        with sqlite3.connect(self.path) as old:
            old.execute("ALTER TABLE HelpText DROP COLUMN RichText")
            old.execute("PRAGMA user_version = 24")
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.help_record(row["TableName"], row["FieldName"])["RichText"], 0)
        self.assertEqual(self.db.help_pair(row["TableName"], row["FieldName"])[1],
                         "<p><strong>Formatted Help</strong></p>")

    def test_new_dialog_help_is_seeded_without_replacing_custom_help(self):
        key = ("Quilt Backs", "Button:Print Plan")
        row = next(row for row in self.db.help_rows()
                   if (row["TableName"], row["FieldName"]) == key)
        values = {field.name: row[field.name] for field in HELP_FIELDS}
        self.db.save_help(row["ID"], {**values, "HoverText": "Custom print help"}, row)
        with self.db.connection:
            self.db.connection.execute(
                "DELETE FROM HelpText WHERE TableName = ? AND FieldName = ?",
                ("QuiltBlock", "Button:Create"))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key)[0], "Custom print help")
        self.assertEqual(self.db.help_pair("QuiltBlock", "Button:Create"),
                         default_help()["QuiltBlock", "Button:Create"])

    def test_print_help_updates_old_defaults_and_preserves_custom_text(self):
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? "
                "WHERE TableName='Block Sketch' AND FieldName='Button:Print Sketch'",
                ("Print this block sketch.",
                 "Save an HTML report at a new filename; the report includes finished shapes and bounding cut dimensions."),
            )
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? "
                "WHERE TableName='Quilt Backs' AND FieldName='Button:Print Plan'",
                ("Print the sketch and assembly legend.", "Custom printing instructions."),
            )
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair("Block Sketch", "Button:Print Sketch"),
                         default_help()["Block Sketch", "Button:Print Sketch"])
        self.assertEqual(self.db.help_pair("Quilt Backs", "Button:Print Plan")[1],
                         "Custom printing instructions.")

    def test_help_editor_help_migrates_defaults_without_overwriting_custom_text(self):
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? "
                "WHERE TableName='Screen Help' AND FieldName='HelpContent'",
                ("Detailed help for the selected screen or control.",
                 "Read-only Full Text from the selected HelpText record. Close this window to resume your work."),
            )
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom screen help' "
                "WHERE TableName='Screen Help' AND FieldName='ScreenHelp'")
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair("Screen Help", "HelpContent"),
                         default_help()["Screen Help", "HelpContent"])
        self.assertEqual(self.db.help_pair("Screen Help", "ScreenHelp")[1], "Custom screen help")

    def test_block_sketch_help_updates_previous_defaults_without_replacing_custom_text(self):
        old = (
            "Arrange each part instance.",
            "Choose a part instance, enter its unscaled base position, rotation and mirror setting, "
            "then Save Placement. The displayed sketch uses the block scale. Approval requires no "
            "overlap, gaps or out-of-bounds areas.",
        )
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? "
                "WHERE TableName='Block Sketch' AND FieldName='ScreenHelp'", old)
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom applique help' "
                "WHERE TableName='Block Parts' AND FieldName='Applique'")
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair("Block Sketch", "ScreenHelp"),
                         default_help()["Block Sketch", "ScreenHelp"])
        self.assertEqual(self.db.help_pair("Block Parts", "Applique")[1], "Custom applique help")

    def test_sketch_save_help_renames_old_record_preserving_custom_text(self):
        key = ("Block Sketch", "Button:Save Changes")
        for old, expected in (
                (("Save the selected placement.", "Persist the part instance position and orientation."),
                 default_help()[key]),
                (("Custom hover", "Custom save help"), ("Custom hover", "Custom save help"))):
            with self.subTest(old=old):
                with self.db.connection:
                    self.db.connection.execute(
                        "UPDATE HelpText SET FieldName='Button:Save Placement', HoverText=?, FullText=? "
                        "WHERE TableName=? AND FieldName=?", (*old, *key))
                self.db.close()
                self.db = Database(self.path)
                self.assertEqual(self.db.help_pair(*key), expected)

    def test_sketch_help_migrates_recent_defaults_without_overwriting_custom_text(self):
        screen = ("Block Sketch", "ScreenHelp")
        printing = ("Block Sketch", "Button:Print Sketch")
        old_screen = ("Arrange each part instance.", "Choose a part instance, enter its unscaled base "
                      "position, rotation and mirror setting, or select an instance with its numbered "
                      "button and drag it. Release previews alignment; Save Placement commits one move. "
                      "The grid uses the common increment of base-piece dimensions and scales to the block. "
                      "Base parts cannot overlap and must cover the block. Applique parts are layered above "
                      "base parts and must be fully supported. Invalid drops are rejected.")
        old_print = ("Print this block sketch.", "Save an HTML report; confirm before replacing an "
                     "existing file. The report includes finished shapes and bounding cut dimensions.")
        with self.db.connection:
            for key, pair in ((screen, old_screen), (printing, old_print)):
                self.db.connection.execute(
                    "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                    (*pair, *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*screen), default_help()[screen])
        self.assertEqual(self.db.help_pair(*printing), default_help()[printing])
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText='Custom' WHERE TableName=? AND FieldName=?", screen)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*screen)[0], "Custom")

    def test_grid_help_migrates_previous_defaults_but_preserves_custom_help(self):
        key = ("Block Sketch", "ScreenHelp")
        hover, full = default_help()[key]
        old = previous_sketch_help(full).replace(
            "Positions snap to a 1/8-inch unscaled grid or nearby part edges; exact shape dimensions are retained. "
            "The grid scales with the block.",
            "The grid uses the common increment of base-piece dimensions and scales to the block.")
        old = old.replace(
            " Grid Size defaults to Auto, using rounded bounding-box dimensions with a 1/8-inch floor. "
            "Snap Size is independent and defaults to 1/8 inch. All four block edges are snap targets. "
            "Settings last for this sketch session.", "")
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                (hover, old, *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), (hover, full))
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom grid help' WHERE TableName=? AND FieldName=?", key)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key)[1], "Custom grid help")

    def test_compact_tray_help_updates_previous_defaults_and_keeps_custom_grid_help(self):
        screen = ("Block Sketch", "ScreenHelp")
        grid = ("Block Sketch", "GridSize")
        hover, full = default_help()[screen]
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                (hover, previous_sketch_help(full), *screen))
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom grid help' WHERE TableName=? AND FieldName=?", grid)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*screen), (hover, full))
        self.assertEqual(self.db.help_pair(*grid)[1], "Custom grid help")
        self.assertEqual(self.db.help_pair("Block Sketch", "Button:Return to Tray"),
                         default_help()["Block Sketch", "Button:Return to Tray"])

    def test_corner_snap_help_updates_previous_default_but_preserves_custom_text(self):
        key = ("Block Sketch", "ScreenHelp")
        hover, full = default_help()[key]
        old = full.replace(
            "nearby part corners and edges, including compatible edges of multiple parts;",
            "nearby part edges;")
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                (hover, old, *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), (hover, full))
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom sketch help' WHERE TableName=? AND FieldName=?", key)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key)[1], "Custom sketch help")

    def test_grid_settings_help_migrates_prior_fixed_grid_help(self):
        key = ("Block Sketch", "ScreenHelp")
        hover, full = default_help()[key]
        old = previous_sketch_help(full).replace(
            " Grid Size defaults to Auto, using rounded bounding-box dimensions with a 1/8-inch floor. "
            "Snap Size is independent and defaults to 1/8 inch. All four block edges are snap targets. "
            "Settings last for this sketch session.", "")
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                (hover, old, *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), (hover, full))

    def test_bounding_box_help_updates_previous_parts_help_and_preserves_custom_text(self):
        key = ("Block Parts", "ScreenHelp")
        hover, full = default_help()[key]
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText=? WHERE TableName=? AND FieldName=?",
                (full.split(" Optional Bounding Box entry")[0], *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), (hover, full))
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom parts help' WHERE TableName=? AND FieldName=?", key)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key)[1], "Custom parts help")

    def test_equilateral_help_updates_only_unmodified_defaults(self):
        screen = ("Block Parts", "ScreenHelp")
        height = ("Block Parts", "BoundingHeight")
        suffixes = (" Equilateral triangles require three equal sides; bounding-box height is calculated from width.",
                    " For an equilateral triangle, height is calculated from its width.")
        with self.db.connection:
            for key, suffix in zip((screen, height), suffixes):
                hover, full = default_help()[key]
                self.db.connection.execute(
                    "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                    (hover, full.removesuffix(suffix), *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*screen), default_help()[screen])
        self.assertEqual(self.db.help_pair(*height), default_help()[height])
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom height instructions' WHERE TableName=? AND FieldName=?",
                height)
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*height)[1], "Custom height instructions")

    def test_back_maintenance_help_updates_old_defaults_and_preserves_custom_text(self):
        old = (
            "Restrict the adjacent list to highlighted records.",
            "Restrict the source fabric list or saved plans list, according to "
            "which button is used. Neither changes the Fabric working list.",
        )
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText = ?, FullText = ? "
                "WHERE TableName = 'Quilt Backs' AND FieldName = 'Button:Select Highlighted'", old,
            )
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText = 'Custom filter help' "
                "WHERE TableName = 'Quilt Backs' AND FieldName = 'Button:Filter'",
            )
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair("Quilt Backs", "Button:Select Highlighted"),
                         default_help()["Quilt Backs", "Button:Select Highlighted"])
        self.assertEqual(self.db.help_pair("Quilt Backs", "Button:Filter")[0], "Custom filter help")
        self.assertEqual(self.db.help_pair("Quilt Backs", "Button:Add"),
                         default_help()["Quilt Backs", "Button:Add"])

    def test_remnant_help_updates_old_defaults_but_preserves_custom_text(self):
        old_width = (
            "Enter the reusable remainder width.",
            "Enter the measured width in the source's recorded orientation, "
            "or leave both remainder dimensions blank if consumed.",
        )
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText = ?, FullText = ? "
                "WHERE TableName = 'Quilt Backs' AND FieldName = 'RemainingWidth'", old_width,
            )
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText = 'Custom remnant help' "
                "WHERE TableName = 'Quilt Backs' AND FieldName = 'RemainingLength'",
            )
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair("Quilt Backs", "RemainingWidth"),
                         default_help()["Quilt Backs", "RemainingWidth"])
        self.assertEqual(self.db.help_pair("Quilt Backs", "RemainingLength")[0], "Custom remnant help")

    def test_filter_help_updates_old_default_but_preserves_custom_text(self):
        hover, full = default_help()["Filter", "ScreenHelp"]
        previous = ("Text filters match text anywhere in the field, ignoring case. Minimum dimensions are "
                    "inclusive inches and respect the rectangle's recorded orientation. Blank means no "
                    "restriction. Apply validates and applies the criteria; Cancel leaves the list unchanged.")
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText=? WHERE TableName='Filter' AND FieldName='ScreenHelp'",
                (previous,))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair("Filter", "ScreenHelp"), (hover, full))
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET FullText='Custom filter help' WHERE TableName='Filter' AND FieldName='ScreenHelp'")
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair("Filter", "ScreenHelp"), (hover, "Custom filter help"))
        for field in ("AfterDateModified", "BeforeDateModified"):
            self.assertIn("00:01 local time", self.db.help_pair("Filter", field)[1])

    def test_group_help_updates_old_default_but_preserves_custom_text(self):
        key = ("Fabric Rules", "Button:Apply Group")
        previous = ("Set the selected position's group.",
                    "Use the same name for positions that must share fabric; leave blank to remove a group.")
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                (*previous, *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), default_help()[key])
        custom = ("My hover", "My group help")
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                (*custom, *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), custom)

    def test_template_help_updates_old_default_but_preserves_custom_text(self):
        key = ("Block Template", "ScreenHelp")
        previous = (
            ("Maintain reusable block templates.",
             "Add a template and use Parts, Sketch and Fabric Rules to define its geometry and "
             "groups. Create from Template makes an independent draft block. Custom templates "
             "resize proportionally; width and length must keep the template's aspect ratio."),
            ("Maintain reusable block templates.",
             "Add a template and use Parts, Sketch and Fabric Rules to define its geometry and "
             "groups. Built-in designs are editable templates. Create from Template makes an "
             "independent draft. Straight-sided parts can resize independently when their "
             "resulting geometry is supported; curves require proportional resizing."),
        )
        for pair in previous:
            with self.db.connection:
                self.db.connection.execute(
                    "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                    (*pair, *key))
            self.db.close()
            self.db = Database(self.path)
            self.assertEqual(self.db.help_pair(*key), default_help()[key])
        custom = ("My hover", "My template help")
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=?",
                (*custom, *key))
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.help_pair(*key), custom)

    def test_help_sort_is_validated_and_persists_independently(self):
        self.db.save_sort((("UsableWidth", "desc"),))
        self.db.save_sort((("HoverText", "desc"),), "HelpTextSort")
        with self.assertRaises(FieldError):
            self.db.save_sort((("UsableWidth", "asc"),), "HelpTextSort")
        self.db.close()
        self.db = Database(self.path)
        self.assertEqual(self.db.load_sort(), (("UsableWidth", "desc"), ("ID", "asc")))
        self.assertEqual(self.db.load_sort("HelpTextSort"), (("HoverText", "desc"), ("ID", "asc")))
        texts = [row["HoverText"].lower() for row in self.db.help_rows()]
        self.assertEqual(texts, sorted(texts, reverse=True))
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE ScreenState SET StateValues = 'not json' WHERE ScreenName = 'HelpTextSort'")
        with self.assertRaises(FieldError):
            self.db.load_sort("HelpTextSort")

    def test_additional_working_lists_filter_sort_and_scope_saved_sets(self):
        self.db.add_dropdown_item("Color", "Blue")
        self.db.add_dropdown_item("Color", "Sage")
        self.db.add_dropdown_item("FabricPattern", "Blue")
        dropdown_ids = {row["ListItem"]: row["ID"] for row in self.db.dropdown_rows("Color")}
        sage = dropdown_ids["Sage"]
        dropdown_filter = {"ListItem": "a", "Default": ""}
        self.assertEqual([row["ListItem"] for row in self.db.dropdown_rows(
            "Color", dropdown_filter)], ["Sage"])
        self.db.save_sort((("ListItem", "desc"),), "DropDownSort")
        self.assertEqual(self.db.load_sort("DropDownSort"), (("ListItem", "desc"), ("ID", "asc")))
        color_set = self.db.save_set("Only Sage", [sage], "DropDown", "Color")
        self.assertEqual(self.db.set_members(color_set, "DropDown", "Color"), [sage])
        self.assertEqual(self.db.sets("DropDown", "FabricPattern"), [])
        with self.assertRaises(FieldError):
            self.db.set_members(color_set, "DropDown", "FabricPattern")

        help_rows = self.db.help_rows(
            {"TableName": "History", "FieldName": "", "HoverText": "", "FullText": "", "RichText": ""})
        self.assertTrue(help_rows)
        help_set = self.db.save_set("History help", [help_rows[0]["ID"]], "HelpText")
        self.assertEqual(self.db.set_members(help_set, "HelpText"), [help_rows[0]["ID"]])
        self.db.save_sort((("TableName", "desc"), ("ID", "asc")), "HelpTextSort")
        table_names = [row["TableName"] for row in self.db.help_rows()]
        self.assertEqual(table_names[0], sorted(table_names, key=str.casefold, reverse=True)[0])

        piece_id = self.db.save_piece(fabric())
        self.db.save_piece(fabric(Notes="Changed"), piece_id, 1)
        history_filter = {"Action": "Updated", "DateCreated": "", "Values": "Changed"}
        history = self.db.history(piece_id, history_filter)
        self.assertEqual(len(history), 1)
        history_set = self.db.save_set("Update", [history[0]["ID"]], "History", piece_id)
        other_piece = self.db.save_piece(fabric(FabricName="Second"))
        self.assertEqual(self.db.sets("History", other_piece), [])
        self.assertEqual(self.db.set_members(history_set, "History", piece_id), [history[0]["ID"]])
        self.assertEqual(dropdown_ids["Blue"], self.db.dropdown_rows("Color")[1]["ID"])

    def test_version_four_upgrade_adds_working_list_tables_without_losing_data(self):
        piece_id = self.db.save_piece(fabric())
        history_id = self.db.history(piece_id)[0]["ID"]
        message_id = self.db.save_error({
            "ErrorText": "Existing error",
            "LikelyCause": "Existing cause",
            "Description": "Existing fix",
        })
        self.db.save_set("Existing errors", [message_id], "ErrorMessage")
        with self.db.connection:
            for table in ("TemplateSetMember", "TemplateSet", "BlockTemplate", "QuiltPlacementFabric",
                          "QuiltPartFabric", "QuiltPlan", "QuiltColorMap", "QuiltBlockUse", "Quilt",
                          "BlockSetMember", "BlockSet", "BlockPartPlacement", "BlockPart", "QuiltBlock"):
                self.db.connection.execute(f"DROP TABLE {table}")
            for table in ("QuiltBackCutSource", "QuiltBackPanel", "QuiltBack"):
                self.db.connection.execute(f"DROP TABLE {table}")
            self.db.connection.execute("DROP TABLE WorkingListMember")
            self.db.connection.execute("DROP TABLE WorkingListSet")
            downgrade_dropdown_schema(self.db.connection)
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("PRAGMA user_version = 4")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(self.path)
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.connection.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(self.db.history(piece_id)[0]["ID"], history_id)
        self.assertEqual(self.db.get_error(message_id)["ErrorText"], "Existing error")
        self.assertEqual(self.db.sets("ErrorMessage")[0]["SetName"], "Existing errors")
        self.assertEqual(self.db.sets("History", piece_id), [])
        with closing(sqlite3.connect(self.db.upgrade_backup)) as backup:
            self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0], 4)

    def test_version_five_upgrade_scopes_dropdown_keys_and_preserves_sets(self):
        color = self.db.add_dropdown_item("Color", "Blue")
        color_id = next(row["ID"] for row in self.db.dropdown_rows("Color")
                        if row["ListItem"] == color)
        set_id = self.db.save_set("Blue colors", [color_id], "DropDown", "Color")
        with self.db.connection:
            dynamic_set_id = self.db.connection.execute(
                "INSERT INTO WorkingListSet (ScreenName, ScopeName, SetName, DateCreated) "
                "VALUES ('DropDown', 'InventoryColor', 'Legacy dynamic colors', '2000-01-01')",
            ).lastrowid
            for table in ("TemplateSetMember", "TemplateSet", "BlockTemplate", "QuiltPlacementFabric",
                          "QuiltPartFabric", "QuiltPlan", "QuiltColorMap", "QuiltBlockUse", "Quilt",
                          "BlockSetMember", "BlockSet", "BlockPartPlacement", "BlockPart", "QuiltBlock"):
                self.db.connection.execute(f"DROP TABLE {table}")
            self.db.connection.execute("DROP INDEX IF EXISTS DropdownDefaultIndex")
            self.db.connection.execute("ALTER TABLE Dropdown RENAME TO DropdownCurrent")
            self.db.connection.execute("""
                CREATE TABLE Dropdown (
                    ID INTEGER PRIMARY KEY AUTOINCREMENT,
                    TableName TEXT NOT NULL CHECK(TableName = 'FabricPiece'),
                    FieldName TEXT NOT NULL,
                    ListItem TEXT NOT NULL COLLATE NOCASE CHECK(length(ListItem) <= 120),
                    Def INTEGER NOT NULL DEFAULT 0 CHECK(Def IN (0, 1)),
                    Use INTEGER NOT NULL DEFAULT 1 CHECK(Use IN (0, 1)),
                    UNIQUE(TableName, FieldName, ListItem)
                )
            """)
            self.db.connection.execute(
                "INSERT INTO Dropdown (ID, TableName, FieldName, ListItem, Def, Use) "
                "SELECT ID, TableName, FieldName, ListItem, Def, Use FROM DropdownCurrent "
                "WHERE TableName = 'FabricPiece'")
            self.db.connection.execute("DROP TABLE DropdownCurrent")
            self.db.connection.execute(
                "CREATE UNIQUE INDEX DropdownDefaultIndex ON Dropdown(TableName, FieldName) "
                "WHERE Def = 1 AND Use = 1")
            self.db.connection.execute(
                "UPDATE WorkingListSet SET ScopeName = 'Color' WHERE ID = ?", (set_id,))
            for table in ("QuiltBackCutSource", "QuiltBackPanel", "QuiltBack"):
                self.db.connection.execute(f"DROP TABLE {table}")
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("PRAGMA user_version = 5")
        self.db.close()
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.dropdown_rows("Color")[0]["ID"], color_id)
        self.assertEqual(self.db.set_members(
            set_id, "DropDown", ("FabricPiece", "Color")), [color_id])
        self.assertEqual(self.db.connection.execute(
            "SELECT ScopeName FROM WorkingListSet WHERE ID = ?", (dynamic_set_id,),
        ).fetchone()[0], "InventoryColor")
        with self.assertRaises(FieldError):
            self.db.add_dropdown_choice("HelpText", "Update", "Apply help changes")

    def test_version_seven_upgrade_preserves_back_and_dropdown_sets(self):
        source_id = self.db.save_piece(fabric(UsableWidth="100", UsableLength="100"))
        layout = generate_layouts([self.db.get_piece(source_id)], 30 * INCH, 30 * INCH, 0, INCH)[0]
        back_id = self.db.save_back_draft("Legacy back", 30 * INCH, 30 * INCH, 0, INCH, layout)
        back_set = self.db.save_set("Backs", [back_id], "Quilt Backs")
        self.db.add_dropdown_item("Color", "Blue")
        color_id = next(row["ID"] for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Blue")
        color_set = self.db.save_set("Colors", [color_id], "DropDown", "Color")
        with self.db.connection:
            for table in ("TemplateSetMember", "TemplateSet", "BlockTemplate", "QuiltPlacementFabric",
                          "QuiltPartFabric", "QuiltPlan", "QuiltColorMap", "QuiltBlockUse", "Quilt",
                          "BlockSetMember", "BlockSet", "BlockPartPlacement", "BlockPart", "QuiltBlock"):
                self.db.connection.execute(f"DROP TABLE {table}")
            self.db.connection.execute(
                "UPDATE WorkingListSet SET ScopeName = 'Color' WHERE ID = ?", (color_set,))
            self.db.connection.execute("DROP INDEX IF EXISTS DropdownDefaultIndex")
            self.db.connection.execute("ALTER TABLE Dropdown RENAME TO DropdownCurrent")
            self.db.connection.execute("""
                CREATE TABLE Dropdown (
                    ID INTEGER PRIMARY KEY AUTOINCREMENT,
                    TableName TEXT NOT NULL CHECK(TableName = 'FabricPiece'),
                    FieldName TEXT NOT NULL,
                    ListItem TEXT NOT NULL COLLATE NOCASE CHECK(length(ListItem) <= 120),
                    Def INTEGER NOT NULL DEFAULT 0 CHECK(Def IN (0, 1)),
                    Use INTEGER NOT NULL DEFAULT 1 CHECK(Use IN (0, 1)),
                    UNIQUE(TableName, FieldName, ListItem)
                )
            """)
            self.db.connection.execute(
                "INSERT INTO Dropdown (ID, TableName, FieldName, ListItem, Def, Use) "
                "SELECT ID, TableName, FieldName, ListItem, Def, Use FROM DropdownCurrent "
                "WHERE TableName = 'FabricPiece'")
            self.db.connection.execute("DROP TABLE DropdownCurrent")
            self.db.connection.execute(
                "CREATE UNIQUE INDEX DropdownDefaultIndex ON Dropdown(TableName, FieldName) "
                "WHERE Def = 1 AND Use = 1")
            self.db.connection.execute("ALTER TABLE QuiltBack DROP COLUMN SideMargin")
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("PRAGMA user_version = 7")
        self.db.close()
        with self.assertRaises(UpgradeRequired):
            Database(self.path)
        self.db = Database(self.path, upgrade=True)
        self.assertEqual(self.db.set_members(color_set, "DropDown", ("FabricPiece", "Color")), [color_id])
        self.assertEqual(self.db.set_members(back_set, "Quilt Backs"), [back_id])
        self.assertEqual(self.db.get_quilt_back(back_id)["BackName"], "Legacy back")
        self.assertEqual(self.db.connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        with closing(sqlite3.connect(self.db.upgrade_backup)) as backup:
            self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0], 7)
            self.assertEqual(
                backup.execute("SELECT ScopeName FROM WorkingListSet WHERE ID = ?", (color_set,)).fetchone()[0],
                "Color",
            )

    def make_version_two(self):
        self.db.save_piece(fabric(Color="Sage"))
        with self.db.connection:
            for table in ("TemplateSetMember", "TemplateSet", "BlockTemplate", "QuiltPlacementFabric",
                          "QuiltPartFabric", "QuiltPlan", "QuiltColorMap", "QuiltBlockUse", "Quilt",
                          "BlockSetMember", "BlockSet", "BlockPartPlacement", "BlockPart", "QuiltBlock"):
                self.db.connection.execute(f"DROP TABLE {table}")
            for table in ("QuiltBackCutSource", "QuiltBackPanel", "QuiltBack"):
                self.db.connection.execute(f"DROP TABLE {table}")
            for table in ("WorkingListMember", "WorkingListSet",
                          "ErrorMessageMember", "ErrorMessageSet", "ErrorMessage"):
                self.db.connection.execute(f"DROP TABLE {table}")
            self.db.connection.execute("DROP TABLE HelpText")
            downgrade_dropdown_schema(self.db.connection)
            self.db.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN FabricPattern TO PatternName")
            downgrade_color_value_schema(self.db.connection)
            self.db.connection.execute("PRAGMA user_version = 2")
        tables = ("FabricPiece", "FabricHistory", "Dropdown", "ErrorText")
        before = {name: [tuple(row) for row in self.db.connection.execute(f"SELECT * FROM {name}")]
                  for name in tables}
        self.db.close()
        return before

    def test_version_two_upgrade_requires_consent_and_preserves_existing_tables(self):
        before = self.make_version_two()
        original = self.path.read_bytes()
        with self.assertRaises(UpgradeRequired):
            Database(self.path)
        self.assertEqual(self.path.read_bytes(), original)
        self.db = Database(self.path, upgrade=True)
        for name, rows in before.items():
            assert_legacy_rows_preserved(self, self.db, name, rows)
        self.assertEqual(self.db.connection.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(len(self.db.help_rows()), len(default_help()))
        with closing(sqlite3.connect(self.db.upgrade_backup)) as backup:
            self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0], 2)
            Database.validate(backup, allow_legacy=True)

    def test_failed_help_upgrade_rolls_back_and_keeps_verified_backup(self):
        before = self.make_version_two()
        with patch.object(Database, "_seed_help", side_effect=sqlite3.IntegrityError("seed failed")):
            with self.assertRaises(sqlite3.IntegrityError):
                Database(self.path, upgrade=True)
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertIsNone(connection.execute(
                "SELECT name FROM sqlite_master WHERE name = 'HelpText'").fetchone())
            self.assertEqual(connection.execute("SELECT * FROM ErrorText").fetchall(), before["ErrorText"])
        self.assertEqual(len(list(self.path.parent.glob("PreUpgrade_*"))), 1)
        self.db = Database(self.path, upgrade=True)
