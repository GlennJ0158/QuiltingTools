import ctypes
import os
import sqlite3
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from html.parser import HTMLParser
from unittest.mock import MagicMock, patch
from tkinter import ttk
from tkinter import font as tkfont

from quilting import VERSION
from quilting.backs import LayoutSearchResult, generate_layouts
from quilting.database import ALL_DROPDOWN_SCOPE, SCHEMA_VERSION, Database
from quilting.helptext import DROPDOWN_COLUMNS, NAVIGATION
from quilting.model import (
    ADD_ITEM, FABRIC_FIELDS, FILTER_FIELDS, LIST_COLUMNS, NUMERIC_COLUMNS, FieldError, validate_fields,
)
from quilting.ui import Application, Form, RecordList, configure_button_style, display_back_measurement, display_timestamp
from tests.test_inventory import fabric
from tests.test_errors import error_values


class ReportCells(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cells = []
        self.in_cell = False

    def handle_starttag(self, tag, attrs):
        if tag == "td":
            self.in_cell = True
            self.cells.append("")

    def handle_endtag(self, tag):
        if tag == "td":
            self.in_cell = False

    def handle_data(self, data):
        if self.in_cell:
            self.cells[-1] += data


def descendants(parent):
    for child in parent.winfo_children():
        yield child
        yield from descendants(child)


@unittest.skipUnless(os.environ.get("DISPLAY") or os.name == "nt", "GUI tests require a display (xvfb-run)")
class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "test.db")
        self.root = tk.Tk()
        self.root.withdraw()
        self.errors = patch("quilting.ui.messagebox.showerror").start()
        self.confirm = patch("quilting.ui.messagebox.askyesno", return_value=True).start()
        self.default_confirm = patch("quilting.ui.messagebox.askyesnocancel", return_value=False).start()
        self.app = Application(self.root, self.db)
        self.root.update()

    def tearDown(self):
        self.root.destroy()
        self.db.close()
        self.temp.cleanup()
        patch.stopall()

    def click(self, parent, label):
        button = next(widget for widget in descendants(parent)
                      if isinstance(widget, ttk.Button) and widget.cget("text") == label)
        button.invoke()
        self.root.update()

    def dialog(self):
        return next(widget for widget in self.root.winfo_children() if isinstance(widget, tk.Toplevel))

    def select_dropdown_table(self, name="FabricPiece"):
        form = self.app.dropdown_form
        form.variables["TableName"].set(name)
        form.widgets["TableName"].event_generate("<<ComboboxSelected>>")
        self.root.update()

    def add_piece(self, **overrides):
        self.app.clear()
        self.app.form.assign(fabric(**overrides))
        self.app.add()
        self.root.update()
        return self.app.piece_id

    def test_button_colors_follow_existing_enabled_state(self):
        style = ttk.Style(self.root)
        button = self.app.update_button
        self.assertTrue(button.instate(["disabled"]))
        self.assertEqual(style.lookup("TButton", "background", button.state()), "#f2a4ad")
        self.assertEqual(str(style.lookup("TButton", "relief", button.state())), "flat")

        piece_id = self.add_piece()
        self.app.load_piece(piece_id)
        self.assertFalse(button.instate(["disabled"]))
        self.assertEqual(style.lookup("TButton", "background", button.state()), "#9fd9a6")
        self.app.clear_details()
        self.assertEqual(style.lookup("TButton", "background", button.state()), "#f2a4ad")

        direct_button = ttk.Button(self.root, text="1")
        self.assertEqual(style.lookup("TButton", "background", direct_button.state()), "#9fd9a6")
        direct_button.state(["disabled", "active", "pressed"])
        self.assertEqual(style.lookup("TButton", "background", direct_button.state()), "#f2a4ad")

    def test_button_style_works_with_available_themes_without_switching_them(self):
        style = ttk.Style(self.root)
        for theme in style.theme_names():
            with self.subTest(theme=theme):
                style.theme_use(theme)
                configure_button_style(style)
                configure_button_style(style)
                self.assertEqual(style.theme_use(), theme)
                self.assertEqual(style.layout("TButton")[0][0], "QuiltingButton.border")
                self.assertEqual(style.lookup("TButton", "background", ()), "#9fd9a6")
                self.assertEqual(style.lookup("TButton", "background", ("focus",)), "#9fd9a6")
                self.assertEqual(style.lookup("TButton", "background", ("disabled", "active", "pressed")), "#f2a4ad")
                self.assertEqual(style.lookup("TButton", "background", ("active",)), "#8dce95")
                self.assertEqual(style.lookup("TButton", "background", ("pressed",)), "#78be82")

    def test_quilt_buttons_support_right_click_and_fields_support_f1(self):
        self.app.show_screen("Quilt")
        self.root.deiconify()
        self.root.update()
        button = next(widget for widget in descendants(self.app.quilt_page)
                      if isinstance(widget, ttk.Button) and widget.cget("text") == "Plan Quilt")
        field = self.app.quilt_form.widgets["Quantity"]
        with patch.object(self.app, "show_help") as show:
            button.event_generate("<Button-3>", x=5, y=5)
            self.root.update()
            show.assert_called_with("Quilt", "Button:Plan Quilt")
            show.reset_mock()
            field.focus_force()
            field.event_generate("<F1>")
            self.root.update()
            show.assert_called_with("Quilt", "Quantity")
        self.errors.assert_not_called()

    def test_quilt_create_add_update_and_select_blocks(self):
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.quilt_name_form.variables["QuiltName"].set("Garden")
        self.click(self.app.quilt_page, "Add Quilt")
        self.assertIn("Garden", self.app.quilt_choice.get())
        self.assertIn("Created", self.app.quilt_status.cget("text"))
        self.assertIn("No cutting plan selected", self.app.quilt_text.get("1.0", "end"))
        form = self.app.quilt_form
        self.app.quilt_name_form.variables["QuiltWidth"].set("72")
        form.variables["ApprovedBlock"].set(next(iter(self.app.approved_blocks)))
        form.variables["Quantity"].set("3")
        self.click(self.app.quilt_page, "Add / Update Block")
        self.assertEqual(self.app.quilt_name_form.variables["QuiltWidth"].get(), "72")
        self.click(self.app.quilt_page, "Save Quilt Details")
        self.assertEqual(self.db.get_quilt(self.app.quilt_id)["QuiltWidth"], 72_000_000)
        tree = self.app.quilt_blocks
        item = tree.get_children()[0]
        self.assertEqual(tree.set(item, "Quantity"), "3")
        tree.selection_set(item)
        tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        form.variables["Quantity"].set("5")
        self.click(self.app.quilt_page, "Add / Update Block")
        item = tree.get_children()[0]
        self.assertEqual(tree.set(item, "Quantity"), "5")
        self.assertEqual(self.db.quilt_uses(self.app.quilt_id)[0]["Quantity"], 5)
        form.variables["Quantity"].set("7")
        self.confirm.return_value = False
        tree.selection_set(item)
        tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        self.assertEqual(form.variables["Quantity"].get(), "7")
        self.confirm.return_value = True
        tree.selection_set(item)
        tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        self.assertEqual(form.variables["Quantity"].get(), "5")
        self.assertEqual(self.app.quilt_initial["Quantity"], "5")
        self.errors.assert_not_called()

    def test_remove_mapping_uses_highlighted_row_and_rejects_unmapped_row(self):
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        quilt = self.db.add_quilt("Colors")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        self.db.add_dropdown_item("Color", "Scarlet")
        self.db.add_dropdown_item("Color", "Rose")
        self.db.add_quilt_mapping(quilt, 2, "Red", "Scarlet")
        self.db.add_quilt_mapping(quilt, 3, "Red", "Rose")
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        tree = self.app.quilt_blocks
        scarlet = next(row for row in tree.get_children() if tree.set(row, "InventoryColor") == "Scarlet")
        tree.selection_set(scarlet)
        self.root.update()
        self.app.quilt_form.variables["PartColor"].set("Red")
        self.app.quilt_form.variables["InventoryColor"].set("Rose")
        self.click(self.app.quilt_page, "Remove Mapping")
        self.assertEqual(self.db.quilt_mappings(quilt), [{"PartColor": "Red", "InventoryColor": "Rose"}])
        self.assertNotEqual(self.app.quilt_form.values(), self.app.quilt_initial)

        self.click(self.app.quilt_page, "Remove Mapping")
        self.assertEqual(self.db.quilt_mappings(quilt), [])
        row = tree.get_children()[0]
        tree.selection_set(row)
        self.root.update()
        self.click(self.app.quilt_page, "Remove Mapping")
        self.assertIn("No mapping exists", self.errors.call_args.args[1])
        self.assertEqual(self.db.quilt_mappings(quilt), [])
        self.db.add_quilt_mapping(quilt, self.app.quilt_revision, "Red", "Rose")
        self.app.load_quilt(quilt)
        tree.selection_remove(*tree.selection())
        self.app.quilt_form.variables["PartColor"].set("Red")
        self.app.quilt_form.variables["InventoryColor"].set("Rose")
        self.click(self.app.quilt_page, "Remove Mapping")
        self.assertEqual(self.db.quilt_mappings(quilt), [])

    def test_quilt_list_shows_each_mapping_and_unmapped_part(self):
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block(Scale="1000.126"))
        self.db.save_block_part(block_id, 1, part(PartColor="Red", NumberInBlock="1"))
        self.db.save_block_part(block_id, 2, part(PartColor="Blue", NumberInBlock="1"))
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 3, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 4)
        quilt = self.db.add_quilt("Colors")
        self.db.set_quilt_use(quilt, 1, block_id, 3)
        self.db.add_dropdown_item("Color", "Scarlet")
        self.db.add_dropdown_item("Color", "Rose")
        self.db.add_quilt_mapping(quilt, 2, "Red", "Scarlet")
        self.db.add_quilt_mapping(quilt, 3, "Red", "Rose")
        other_id = self.db.add_block(block(BlockName="Longest block name"))
        self.db.save_block_part(other_id, 1, part(PartColor="Blue"))
        placements = self.db.block_placements(other_id)
        self.db.save_block_placement(other_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(other_id, 3)
        self.db.set_quilt_use(quilt, 4, other_id, 1)
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.root.update()
        tree = self.app.quilt_blocks
        self.assertEqual(tree["columns"], ("ID", "BlockName", "Quantity", "FinishedWidth", "FinishedLength",
                                           "PartColor", "InventoryColor", "Scale"))
        for column, anchor in (("ID", "e"), ("BlockName", "w"), ("Quantity", "e"),
                               ("FinishedWidth", "e"), ("FinishedLength", "e"),
                               ("PartColor", "w"), ("InventoryColor", "w"), ("Scale", "e")):
            self.assertEqual(str(tree.column(column, "anchor")), anchor)
        self.assertEqual(tree.column("ID", "width"), max(
            tkfont.nametofont("TkDefaultFont").measure("00000"),
            tkfont.nametofont("TkHeadingFont").measure("ID")) + 12)
        rows = [tree.item(item, "values") for item in tree.get_children()]
        self.assertEqual(rows, [
            (str(other_id), "Longest block name", "1", "10", "10", "Blue", "", "100.00"),
            (str(block_id), "Test", "3", "~100", "~100", "Blue", "", "1000.13"),
            (str(block_id), "Test", "3", "~100", "~100", "Red", "Rose", "1000.13"),
            (str(block_id), "Test", "3", "~100", "~100", "Red", "Scarlet", "1000.13"),
        ])
        self.assertEqual(tree.column("BlockName", "width"), max(
            tkfont.nametofont("TkHeadingFont").measure("Block") + 12,
            *(tkfont.nametofont("TkDefaultFont").measure(name + "   ") + 12
              for name in ("Longest block name", "Test"))))
        tree.selection_set(tree.get_children()[-1])
        tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        self.assertEqual(self.app.chosen_quilt_block(), block_id)
        self.assertEqual(self.app.quilt_form.variables["Quantity"].get(), "3")
        self.assertEqual(self.db.get_block(block_id)["Scale"], "1000.126")
        self.root.deiconify()
        self.root.geometry("1000x800")
        self.root.update()
        scale_box = tree.bbox(tree.get_children()[0], "Scale")
        self.assertTrue(scale_box)
        self.assertLessEqual(scale_box[0] + scale_box[2], tree.winfo_width())
        previous_width = tree.column("BlockName", "width")
        self.db.remove_quilt_use(quilt, self.app.quilt_revision, other_id)
        self.app.load_quilt(quilt)
        self.assertLess(tree.column("BlockName", "width"), previous_width)
        self.errors.assert_not_called()

    def test_quilt_dimensions_create_update_reopen_and_prefill_sketch(self):
        self.app.show_screen("Quilt")
        form = self.app.quilt_name_form
        form.variables["QuiltName"].set("Garden")
        form.variables["QuiltWidth"].set("60 1/2")
        form.variables["QuiltLength"].set("80")
        self.click(self.app.quilt_page, "Add Quilt")
        quilt = self.app.quilt_id
        self.assertEqual((self.db.get_quilt(quilt)["QuiltWidth"], self.db.get_quilt(quilt)["QuiltLength"]),
                         (60_500_000, 80_000_000))
        form.variables["QuiltLength"].set("90 1/4")
        self.click(self.app.quilt_page, "Save Quilt Details")
        self.root.deiconify()
        self.root.geometry("1000x800")
        self.root.update()
        save_button = next(w for w in descendants(self.app.quilt_page)
                           if isinstance(w, ttk.Button) and w.cget("text") == "Save Quilt Details")
        self.assertLessEqual(save_button.winfo_rootx() + save_button.winfo_width(),
                             self.root.winfo_rootx() + self.root.winfo_width())
        self.app.load_quilt(quilt)
        self.assertEqual(form.variables["QuiltLength"].get(), "90 1/4")
        self.click(self.app.quilt_page, "Sketch Quilt")
        manager = self.app.dialogs[-1]
        layout_form = next(w for w in descendants(manager) if isinstance(w, Form))
        self.assertEqual(layout_form.values(), {"QuiltWidth": "60 1/2", "QuiltLength": "90 1/4"})
        self.errors.assert_not_called()

    def test_long_quilt_block_names_can_scroll_to_scale(self):
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block(BlockName="W" * 115))
        self.db.save_block_part(block_id, 1, part())
        placement = self.db.block_placements(block_id)[1]
        self.db.save_block_placement(block_id, 2, placement["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        quilt = self.db.add_quilt("Long name")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.root.deiconify()
        self.root.geometry("1000x800")
        self.root.update()
        tree = self.app.quilt_blocks
        self.assertLess(tree.xview()[1], 1)
        tree.xview_moveto(1)
        self.root.update()
        scale_box = tree.bbox(tree.get_children()[0], "Scale")
        self.assertTrue(scale_box)
        self.assertLessEqual(scale_box[0] + scale_box[2], tree.winfo_width())
        self.errors.assert_not_called()

    def test_quilt_color_add_item_shares_lists_and_cancel_restores_selection(self):
        self.app.show_screen("Quilt")
        form = self.app.quilt_form
        for field, value in (("PartColor", "Ocean Blue"), ("InventoryColor", "Deep Sea")):
            form.variables[field].set(ADD_ITEM)
            form.widgets[field].event_generate("<<ComboboxSelected>>")
            self.root.update()
            dialog = self.app.dialogs[-1]
            self.app.dialog_forms[dialog][0].variables["ListItem"].set(value)
            self.click(dialog, "Add Item")
            self.assertEqual(form.variables[field].get(), value)
            form.variables[field].set(ADD_ITEM)
            form.widgets[field].event_generate("<<ComboboxSelected>>")
            self.root.update()
            self.click(self.app.dialogs[-1], "Cancel")
            self.assertEqual(form.variables[field].get(), value)
        self.assertIn("Ocean Blue", self.db.dropdown_items("Block Parts", "PartColor"))
        self.assertIn("Deep Sea", self.db.dropdown_items("FabricPiece", "Color"))
        self.errors.assert_not_called()

    def test_generate_sketch_and_edit_numbered_quilt_layout(self):
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        quilt = self.db.add_quilt("Layout")
        self.db.set_quilt_use(quilt, 1, block_id, 2)
        other_quilt = self.db.add_quilt("Layout")
        self.db.set_quilt_use(other_quilt, 1, block_id, 2)
        other_plan = self.db.create_quilt_layout_draft(other_quilt, 2, 20_000_000, 10_000_000)
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        buttons = [w.cget("text") for w in descendants(self.app.quilt_page) if isinstance(w, ttk.Button)]
        self.assertEqual(buttons.index("Sketch Quilt") + 1, buttons.index("Print Quilt Plan"))
        self.click(self.app.quilt_page, "Sketch Quilt")
        manager = self.app.dialogs[-1]
        self.assertTrue(any(isinstance(w, ttk.Label) and w.cget("text") == f"Active Quilt: Layout (ID {quilt})"
                            for w in descendants(manager)))
        form = next(w for w in descendants(manager) if isinstance(w, Form))
        form.variables["QuiltWidth"].set("20")
        form.variables["QuiltLength"].set("10")
        with patch("quilting.quilt_layout_ui.messagebox.showinfo"):
            self.click(manager, "Generate Layouts")
            self.click(manager, "Generate Layouts")
        tree = next(w for w in descendants(manager) if isinstance(w, ttk.Treeview))
        ids = tree.get_children()
        self.assertGreaterEqual(len(ids), 2)
        self.assertNotIn(str(other_plan), ids)
        self.assertEqual(tree["columns"][0], "ID")
        for column, anchor in (("ID", "e"), ("QuiltRevision", "e"), ("Status", "w"), ("DateCreated", "w")):
            self.assertEqual(str(tree.column(column, "anchor")), anchor)
            self.assertEqual(str(tree.heading(column, "anchor")), anchor)
        self.assertEqual(tree.column("ID", "width"), tkfont.nametofont("TkHeadingFont").measure("Plan #   ") + 12)
        self.assertFalse(tree.column("ID", "stretch"))
        raw_date = self.db.get_quilt_layout(int(ids[0]))["DateCreated"]
        self.assertEqual(tree.set(ids[0], "DateCreated"), display_timestamp(raw_date))
        self.assertRegex(tree.set(ids[0], "DateCreated"), r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        tree.selection_set(ids)
        self.click(manager, "Compare Selected (read-only)")
        sketches = self.app.dialogs[-1]
        canvases = [w for w in descendants(sketches) if isinstance(w, tk.Canvas) and w.find_all()]
        text = [w.itemcget(item, "text") for w in canvases for item in w.find_all() if w.type(item) == "text"]
        for item in ids:
            self.assertTrue(any(f"Plan {item} -" in value for value in text))
        self.assertTrue(any(w.type(item) == "polygon" for w in canvases for item in w.find_all()))
        sketches.destroy()
        self.root.update()
        tree.selection_set(ids[0])
        self.click(manager, "Edit Layout")
        editor = self.app.dialogs[-1]
        block_tree = next(w for w in descendants(editor) if isinstance(w, ttk.Treeview))
        block_tree.selection_set("0")
        block_tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        edit_form = next(w for w in descendants(editor) if isinstance(w, Form))
        edit_form.variables["PositionX"].set("-1")
        self.click(editor, "Apply Position")
        self.click(editor, "Save Draft")
        saved = self.db.get_quilt_layout(int(ids[0]))
        self.assertEqual(saved["LayoutData"]["placements"][0]["x"], "-1000000")
        self.assertIn("outside target", tree.set(ids[0], "Status"))
        form.variables["QuiltLength"].set("20")
        self.click(manager, "New Blank Plan")
        draft = self.app.dialogs[-1]
        self.assertIn("Edit Quilt Layout", draft.title())
        self.assertTrue(any("in tray" in w.cget("text") for w in descendants(draft)
                            if isinstance(w, ttk.Label)))
        self.assertEqual(len(self.db.quilt_layouts(quilt)), len(ids) + 1)
        self.errors.assert_not_called()

    def test_manage_old_quilt_plan_and_create_blank_with_current_blocks(self):
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placement = self.db.block_placements(block_id)[1]
        self.db.save_block_placement(block_id, 2, placement["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        quilt = self.db.add_quilt("Twelve blocks", "60", "20")
        self.db.set_quilt_use(quilt, 1, block_id, 3)
        old_plan = self.db.create_quilt_layout_draft(quilt, 2, 60_000_000, 20_000_000)
        self.db.set_quilt_use(quilt, 2, block_id, 12)
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.click(self.app.quilt_page, "Sketch Quilt")
        manager = self.app.dialogs[-1]
        self.root.deiconify()
        self.root.update()
        for button in (w for w in descendants(manager) if isinstance(w, ttk.Button)):
            self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                 manager.winfo_rootx() + manager.winfo_width())
        tree = next(w for w in descendants(manager) if isinstance(w, ttk.Treeview))
        self.assertEqual(tree.set(str(old_plan), "BlockCount"), "3")
        self.assertIn("older quilt revision", tree.set(str(old_plan), "Status"))
        self.assertTrue(any("Current quilt: 12 blocks" in w.cget("text") for w in descendants(manager)
                            if isinstance(w, ttk.Label)))
        tree.selection_set(str(old_plan))
        self.root.update()
        self.assertTrue(any(f"Selected plan {old_plan}: 3 blocks" in w.cget("text")
                            for w in descendants(manager) if isinstance(w, ttk.Label)))
        self.click(manager, "New Blank Plan")
        editor = self.app.dialogs[-1]
        plans = self.db.quilt_layouts(quilt)
        new_plan = plans[-1]["ID"]
        data = self.db.get_quilt_layout(new_plan)["LayoutData"]
        self.assertEqual(len(data["placements"]), 12)
        self.assertTrue(all(item["in_tray"] for item in data["placements"]))
        self.click(editor, "Save Draft")
        self.assertEqual(tree.selection(), (str(new_plan),))
        with patch.object(self.app, "edit_quilt_layout") as sketch:
            self.click(manager, "Sketch Selected")
            self.assertEqual(sketch.call_args.args[0], new_plan)
        tree.selection_set(str(old_plan))
        self.click(manager, "Edit Layout")
        editor = self.app.dialogs[-1]
        block_tree = next(w for w in descendants(editor) if isinstance(w, ttk.Treeview))
        self.assertEqual(len(block_tree.get_children()), 3)
        self.click(editor, "Cancel")
        self.confirm.return_value = False
        self.click(manager, "Delete Selected Plan")
        self.assertTrue(tree.exists(str(old_plan)))
        self.confirm.return_value = True
        self.click(manager, "Delete Selected Plan")
        self.assertFalse(tree.exists(str(old_plan)))
        self.assertTrue(tree.exists(str(new_plan)))
        self.assertEqual(self.db.quilt_uses(quilt)[0]["Quantity"], 12)
        self.errors.assert_not_called()

    def test_outdated_sketch_offers_current_blocks_and_interactive_tray(self):
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placement = self.db.block_placements(block_id)[1]
        self.db.save_block_placement(block_id, 2, placement["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        quilt = self.db.add_quilt("Current twelve", "60", "20")
        self.db.set_quilt_use(quilt, 1, block_id, 4)
        old = self.db.create_quilt_layout_draft(quilt, 2, 60_000_000, 20_000_000)
        self.db.set_quilt_use(quilt, 2, block_id, 12)
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.click(self.app.quilt_page, "Sketch Quilt")
        manager = self.app.dialogs[-1]
        tree = next(w for w in descendants(manager) if isinstance(w, ttk.Treeview))
        tree.selection_set(str(old))
        self.default_confirm.return_value = None
        self.click(manager, "Sketch Selected")
        self.assertIs(self.app.dialogs[-1], manager)
        self.default_confirm.return_value = True
        self.click(manager, "Sketch Selected")
        editor = self.app.dialogs[-1]
        block_tree = next(w for w in descendants(editor) if isinstance(w, ttk.Treeview))
        self.assertEqual(len(block_tree.get_children()), 12)
        tray = next(w for w in descendants(editor)
                    if isinstance(w, tk.Canvas) and w.cget("background") == "#f4f4f4")
        self.assertTrue(tray.find_withtag("layout-block-11"))
        self.assertTrue(any(isinstance(w, ttk.Button) and w.cget("text") == "Return to Tray"
                            for w in descendants(editor)))
        self.assertEqual(len(self.db.get_quilt_layout(old)["LayoutData"]["placements"]), 4)
        self.click(editor, "Save Draft")
        tree.selection_set(tree.get_children())
        self.confirm.return_value = False
        self.click(manager, "Delete Selected Plan")
        self.assertEqual(len(tree.get_children()), 2)
        self.confirm.return_value = True
        self.click(manager, "Delete Selected Plan")
        self.assertEqual(tree.get_children(), ())
        self.errors.assert_not_called()

    def test_cutting_plan_list_views_and_deletes_selected_records(self):
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placement = self.db.block_placements(block_id)[1]
        self.db.save_block_placement(block_id, 2, placement["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        quilt = self.db.add_quilt("Cutting list")
        self.db.set_quilt_use(quilt, 1, block_id, 2)
        plans = [self.db.create_quilt_plan(quilt, 2) for _ in range(3)]
        other = self.db.add_quilt("Other")
        self.db.set_quilt_use(other, 1, block_id, 1)
        other_plan = self.db.create_quilt_plan(other, 2)
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.root.deiconify()
        self.root.geometry("1000x800")
        self.root.update()
        report_format = self.app.quilt_report_format
        self.assertLessEqual(report_format.winfo_rootx() + report_format.winfo_width(),
                             self.root.winfo_rootx() + self.root.winfo_width())
        self.click(self.app.quilt_page, "Cutting Plans")
        manager = self.app.dialogs[-1]
        tree = next(w for w in descendants(manager) if isinstance(w, ttk.Treeview))
        self.assertEqual(set(tree.get_children()), set(map(str, plans)))
        self.assertFalse(tree.exists(str(other_plan)))
        self.assertRegex(tree.set(str(plans[0]), "DateCreated"), r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        tree.selection_set(str(plans[0]))
        self.click(manager, "View Selected Plan")
        self.assertEqual(self.app.quilt_plan_id, plans[0])
        self.assertIn(f"plan {plans[0]}", self.app.quilt_text.get("1.0", "end"))
        self.click(self.app.quilt_page, "Cutting Plans")
        manager = self.app.dialogs[-1]
        tree = next(w for w in descendants(manager) if isinstance(w, ttk.Treeview))
        tree.selection_set(tuple(map(str, plans[:2])))
        self.confirm.return_value = False
        self.click(manager, "Delete Selected Records")
        self.assertEqual(len(tree.get_children()), 3)
        self.confirm.return_value = True
        self.click(manager, "Delete Selected Records")
        self.assertEqual(tree.get_children(), (str(plans[2]),))
        self.assertIsNone(self.app.quilt_plan_id)
        self.assertEqual(set(self.app.quilt_plan_choices.values()), {plans[2]})
        self.assertIn("No cutting plan selected", self.app.quilt_text.get("1.0", "end"))
        self.assertEqual(self.db.get_quilt_plan(other_plan)["QuiltID"], other)
        self.errors.assert_not_called()

    def test_quilt_layout_numbers_block_types_and_shows_legends(self):
        from tests.test_blocks import block, part

        block_ids = []
        for name in ("Star", "Pinwheel"):
            block_id = self.db.add_block(block(BlockName=name))
            self.db.save_block_part(block_id, 1, part())
            positions = self.db.block_placements(block_id)
            self.db.save_block_placement(block_id, 2, positions[1]["ID"], 5_000_000, 0, 0, False)
            self.db.approve_block(block_id, 3)
            block_ids.append(block_id)
        quilt = self.db.add_quilt("Legend")
        for revision, block_id in enumerate(block_ids, 1):
            self.db.set_quilt_use(quilt, revision, block_id, 6)
        layout = self.db.create_quilt_layout_draft(quilt, 3, 60_000_000, 20_000_000)
        saved = self.db.get_quilt_layout(layout)
        placements = saved["LayoutData"]["placements"]
        for index, item in enumerate(placements):
            item.update(x=str((index % 6) * 10_000_000), y=str((index // 6) * 10_000_000), in_tray=False)
        self.db.save_quilt_layout(layout, saved["Revision"], placements)
        names = {block_ids[0]: "Star", block_ids[1]: "Pinwheel"}
        expected_legend = f'1: {names[placements[0]["block_id"]]}\n2: {names[placements[6]["block_id"]]}'

        def verify_labels_and_legend(window):
            canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas)
                          and w.cget("background") == "white" and w.find_withtag("layout-block-0"))
            labels = []
            for index in range(12):
                labels.append(next(canvas.itemcget(item, "text")
                                   for item in canvas.find_withtag(f"layout-block-{index}")
                                   if canvas.type(item) == "text"))
            self.assertEqual(labels, ["1"] * 6 + ["2"] * 6)
            legend = next(w for w in descendants(window) if isinstance(w, tk.Text))
            self.assertEqual(legend.get("1.0", "end-1c"), expected_legend)
            return canvas

        blank = self.db.create_quilt_layout_draft(quilt, 3, 60_000_000, 20_000_000)
        self.app.sketch_quilt_layouts([layout, blank])
        self.root.update()
        sketches = self.app.dialogs[-1]
        verify_labels_and_legend(sketches)
        legends = [w.get("1.0", "end-1c") for w in descendants(sketches) if isinstance(w, tk.Text)]
        self.assertEqual(legends, [expected_legend, expected_legend])
        sketches.destroy()
        self.app.edit_quilt_layout(layout, lambda: None)
        self.root.update()
        editor = self.app.dialogs[-1]
        verify_labels_and_legend(editor)
        tree = next(w for w in descendants(editor) if isinstance(w, ttk.Treeview))
        tree.selection_set("11")
        tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        self.click(editor, "Return to Tray")
        tray = next(w for w in descendants(editor) if isinstance(w, tk.Canvas)
                    and w.cget("background") == "#f4f4f4")
        self.assertIn("2 / 12", [tray.itemcget(item, "text") for item in tray.find_withtag("layout-block-11")
                                  if tray.type(item) == "text"])
        legend = next(w for w in descendants(editor) if isinstance(w, tk.Text))
        self.assertEqual(legend.get("1.0", "end-1c"), expected_legend)
        self.errors.assert_not_called()

    def test_quilt_layout_tray_mouse_drag_return_and_reopen(self):
        from tests.test_blocks import block, part
        from quilting.quilt_layout import snap_block

        self.db.save_snap_distance("1/4")
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        positions = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, positions[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        quilt = self.db.add_quilt("Mouse layout")
        self.db.set_quilt_use(quilt, 1, block_id, 2)
        layout = self.db.create_quilt_layout_draft(quilt, 2, 20_000_000, 10_000_000)
        self.root.deiconify()
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.app.edit_quilt_layout(layout, lambda: None)
        self.root.update()
        editor = self.app.dialogs[-1]
        canvases = [w for w in descendants(editor) if isinstance(w, tk.Canvas)]
        tray = next(w for w in canvases if w.cget("background") == "#f4f4f4")
        canvas = next(w for w in canvases if w.cget("background") == "white")
        self.assertTrue(tray.find_withtag("layout-block-0"))
        self.assertTrue(tray.find_withtag("layout-block-1"))
        factor = min((max(canvas.winfo_width(), 500) - 30) / 20_000_000,
                     (max(canvas.winfo_height(), 300) - 55) / 10_000_000)

        def drag(widget, x, y, target_x, target_y):
            rootx = canvas.winfo_rootx() + round(target_x)
            rooty = canvas.winfo_rooty() + round(target_y)
            widget.event_generate("<ButtonPress-1>", x=x, y=y)
            widget.event_generate("<B1-Motion>", x=x, y=y, rootx=rootx, rooty=rooty)
            widget.event_generate("<ButtonRelease-1>", x=x, y=y, rootx=rootx, rooty=rooty)
            self.root.update()

        with patch("quilting.quilt_layout_ui.snap_block", wraps=snap_block) as snap:
            drag(tray, 15, 15, 15 + 5_000_000 * factor, 40 + 5_000_000 * factor)
            self.assertEqual(snap.call_args.args[-1], 250_000)
        self.assertFalse(tray.find_withtag("layout-block-0"))
        self.assertTrue(tray.find_withtag("layout-block-1"))
        self.assertTrue(canvas.find_withtag("layout-block-0"))
        drag(tray, 15, 15, 15 + 15_000_000 * factor, 40 + 5_000_000 * factor)
        self.assertFalse(tray.find_withtag("layout-block-1"))
        self.assertTrue(canvas.find_withtag("layout-block-1"))
        with patch("quilting.quilt_layout_ui.messagebox.showwarning") as warning:
            drag(canvas, round(15 + 5_000_000 * factor), round(40 + 5_000_000 * factor),
                 15 + 15_000_000 * factor, 40 + 5_000_000 * factor)
            warning.assert_called_once()
        self.click(editor, "Return to Tray")
        self.assertTrue(tray.find_withtag("layout-block-0"))
        drag(canvas, round(15 + 15_000_000 * factor), round(40 + 5_000_000 * factor),
             15 + 5_000_000 * factor, 40 + 5_000_000 * factor)
        self.assertTrue(canvas.find_withtag("layout-block-1"))
        self.click(editor, "Save Draft")
        saved = self.db.get_quilt_layout(layout)["LayoutData"]["placements"]
        self.assertTrue(saved[0]["in_tray"])
        self.assertFalse(saved[1]["in_tray"])
        self.assertEqual(saved[1]["x"], "0")
        self.app.edit_quilt_layout(layout, lambda: None)
        self.root.update()
        editor = self.app.dialogs[-1]
        tray = next(w for w in descendants(editor) if isinstance(w, tk.Canvas)
                    and w.cget("background") == "#f4f4f4")
        self.assertTrue(tray.find_withtag("layout-block-0"))
        self.assertFalse(tray.find_withtag("layout-block-1"))
        self.errors.assert_not_called()

    def test_selecting_quilt_block_does_not_move_it(self):
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        positions = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, positions[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        quilt = self.db.add_quilt("Selection")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        layout = self.db.create_quilt_layout_draft(quilt, 2, 20_000_000, 10_000_000)
        item = self.db.get_quilt_layout(layout)["LayoutData"]["placements"][0]
        item.update(x="100000", in_tray=False)
        self.db.save_quilt_layout(layout, 1, [item])
        self.root.deiconify()
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.app.edit_quilt_layout(layout, lambda: None)
        self.root.update()
        editor = self.app.dialogs[-1]
        canvas = next(w for w in descendants(editor) if isinstance(w, tk.Canvas)
                      and w.cget("background") == "white")
        factor = min((max(canvas.winfo_width(), 500) - 30) / 20_000_000,
                     (max(canvas.winfo_height(), 300) - 55) / 10_000_000)
        x, y = round(15 + 5_100_000 * factor), round(40 + 5_000_000 * factor)
        canvas.event_generate("<ButtonPress-1>", x=x, y=y)
        canvas.event_generate("<ButtonRelease-1>", x=x, y=y)
        self.root.update()
        form = next(w for w in descendants(editor) if isinstance(w, Form))
        self.assertEqual(form.variables["PositionX"].get(), "1/10")
        self.click(editor, "Save Draft")
        self.assertEqual(self.db.get_quilt_layout(layout)["LayoutData"]["placements"][0]["x"], "100000")
        self.errors.assert_not_called()

    def test_quilt_layout_rotates_tray_block_and_reopens_it(self):
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        positions = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, positions[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        quilt = self.db.add_quilt("Rotation")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        layout = self.db.create_quilt_layout_draft(quilt, 2, 30_000_000, 30_000_000)
        self.root.deiconify()
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.app.edit_quilt_layout(layout, lambda: None)
        self.root.update()
        editor = self.app.dialogs[-1]
        tree = next(w for w in descendants(editor) if isinstance(w, ttk.Treeview))
        tree.selection_set("0")
        tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        form = next(w for w in descendants(editor) if isinstance(w, Form))
        self.assertEqual(form.widgets["Rotation"].cget("values"), tuple(str(i) for i in range(0, 360, 45)))
        form.variables["Rotation"].set("45")
        self.click(editor, "Apply Position")
        self.assertEqual(tree.set("0", "X"), "Tray")
        tray = next(w for w in descendants(editor) if isinstance(w, tk.Canvas)
                    and w.cget("background") == "#f4f4f4")
        outlines = [item for item in tray.find_withtag("layout-block-0")
                    if tray.type(item) == "polygon" and tray.itemcget(item, "outline")]
        coords = tray.coords(outlines[-1])
        self.assertNotEqual(coords[1], coords[3])
        canvas = next(w for w in descendants(editor) if isinstance(w, tk.Canvas)
                      and w.cget("background") == "white")
        factor = min((max(canvas.winfo_width(), 500) - 30) / 30_000_000,
                     (max(canvas.winfo_height(), 300) - 55) / 30_000_000)
        rootx = canvas.winfo_rootx() + round(15 + 15_000_000 * factor)
        rooty = canvas.winfo_rooty() + round(40 + 15_000_000 * factor)
        tray.event_generate("<ButtonPress-1>", x=36, y=30)
        tray.event_generate("<B1-Motion>", x=36, y=30, rootx=rootx, rooty=rooty)
        tray.event_generate("<ButtonRelease-1>", x=36, y=30, rootx=rootx, rooty=rooty)
        self.root.update()
        self.assertTrue(canvas.find_withtag("layout-block-0"))
        self.assertFalse(tray.find_withtag("layout-block-0"))
        self.click(editor, "Save Draft")
        self.assertEqual(self.db.get_quilt_layout(layout)["LayoutData"]["placements"][0]["rotation"], 45)
        self.app.edit_quilt_layout(layout, lambda: None)
        self.root.update()
        editor = self.app.dialogs[-1]
        tree = next(w for w in descendants(editor) if isinstance(w, ttk.Treeview))
        tree.selection_set("0")
        tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        form = next(w for w in descendants(editor) if isinstance(w, Form))
        self.assertEqual(form.variables["Rotation"].get(), "45")
        self.errors.assert_not_called()

    def test_quilt_layout_draws_rotated_block_contents(self):
        from quilting.blocks import part_display_color
        from quilting.quilt_layout_ui import draw_quilt_layout
        from tests.test_blocks import block, part

        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartColor="Red", NumberInBlock="1"))
        self.db.save_block_part(block_id, 2, part(PartColor="Blue", NumberInBlock="1"))
        position = self.db.block_placements(block_id)[1]
        self.db.save_block_placement(block_id, 3, position["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 4)
        quilt = self.db.add_quilt("Colors rotated")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        layout = self.db.create_quilt_layout_draft(quilt, 2, 30_000_000, 30_000_000)
        data = self.db.get_quilt_layout(layout)["LayoutData"]
        item = data["placements"][0]
        item.update(x="5000000", y="5000000", in_tray=False)
        canvas = tk.Canvas(self.root, width=500, height=500)
        for angle, expected in ((0, (-1, 0)), (45, (-1, -1)), (90, (0, -1)),
                                (135, (1, -1)), (180, (1, 0)), (225, (1, 1)),
                                (270, (0, 1)), (315, (-1, 1))):
            with self.subTest(angle=angle):
                item["rotation"] = angle
                draw_quilt_layout(canvas, layout, data)
                centers = {}
                for polygon in canvas.find_withtag("layout-block-0"):
                    if canvas.type(polygon) != "polygon":
                        continue
                    fill = canvas.itemcget(polygon, "fill")
                    if fill not in (part_display_color("Red"), part_display_color("Blue")):
                        continue
                    coords = canvas.coords(polygon)
                    centers[fill] = (sum(coords[::2]) / (len(coords) // 2),
                                     sum(coords[1::2]) / (len(coords) // 2))
                red, blue = centers[part_display_color("Red")], centers[part_display_color("Blue")]
                for actual, direction in zip((red[0] - blue[0], red[1] - blue[1]), expected):
                    if direction:
                        self.assertGreater(actual * direction, 1)
                    else:
                        self.assertAlmostEqual(actual, 0, places=5)

    def test_form_round_trip_assigns_every_field_and_preserves_exact_lengths(self):
        values = fabric(
            FabricName="Green cotton", Color="Sage", FabricPattern="Vines", UsableWidth="40 1/64",
            UsableLength="64.123456", GrainDirection="Along Width", PrintDirection="Non-directional",
            StorageLocation="Bin A", Notes="All fields assigned.",
        )
        self.app.form.assign(values)
        self.app.add()
        self.root.update()
        self.assertEqual(self.db.get_piece(self.app.piece_id)["UsableWidth"], 40_015_625)
        self.assertEqual(validate_fields(FABRIC_FIELDS, self.app.form.values()),
                         validate_fields(FABRIC_FIELDS, values))
        piece_id = self.app.piece_id
        self.app.load_piece(piece_id)
        self.assertEqual(self.app.form.variables["UsableWidth"].get(), "40 1/64")
        self.assertEqual(self.app.form.variables["UsableLength"].get(), "64.123456")
        self.app.form.variables["Notes"].set("Updated notes")
        self.app.update()
        self.root.update()
        self.assertEqual(self.db.get_piece(self.app.piece_id)["Notes"], "Updated notes")
        self.assertEqual(self.db.get_piece(piece_id)["UsableWidth"], 40_015_625)
        self.assertEqual(self.db.get_piece(piece_id)["UsableLength"], 64_123_456)
        self.errors.assert_not_called()

    def test_inventory_lists_show_names_and_separate_ids_for_duplicate_fabric_names(self):
        name = "Same fabric " * 7
        name = name.strip()
        ids = [self.add_piece(FabricName=name) for _ in range(2)]
        for piece_id in ids:
            self.assertEqual(self.app.list.tree.set(str(piece_id), "FabricName"), name)
            self.assertEqual(self.app.list.tree.set(str(piece_id), "ID"), str(piece_id))
            self.assertEqual(self.db.get_piece(piece_id)["FabricName"], name)
        font = tkfont.nametofont("TkDefaultFont")
        self.root.deiconify()
        self.root.update()
        self.assertGreaterEqual(self.app.list.tree.column("FabricName", "width"),
                                font.measure(name))
        self.assertEqual(self.app.form.values()["FabricName"], name)
        self.app.open_history()
        window = self.app.dialogs[-1]
        self.assertIn(f"{name} ({ids[-1]})", window.title())
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        listing.tree.selection_set(listing.tree.get_children()[0])
        self.root.update()
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        self.assertIn(f"Fabric Name: {name} ({ids[-1]})", text.get("1.0", "end"))
        window.destroy()
        self.app.show_screen("Quilt Backs")
        for piece_id in ids:
            self.assertEqual(self.app.back_stock.tree.set(str(piece_id), "FabricName"), name)
            self.assertEqual(self.app.back_stock.tree.set(str(piece_id), "ID"), str(piece_id))

    def test_print_fabric_list_and_labels_use_highlights_or_current_working_list(self):
        first = self.add_piece(FabricName="Zeta", FabricPattern="Floral & Vine", Color="Blue <Green>",
                               UsableWidth="42.01", UsableLength="72.01")
        second = self.add_piece(FabricName="Alpha", UsableWidth="40", UsableLength="60")
        third = self.add_piece(FabricName="Other")
        self.app.list.tree.selection_set((str(first), str(second)))
        self.root.update()

        list_path = Path(self.temp.name) / "fabric-list.html"
        list_path.write_text("Old list")
        with patch("quilting.ui.filedialog.asksaveasfilename", return_value=str(list_path)) as save, \
                patch("quilting.ui.webbrowser.open", return_value=True) as browser:
            self.click(self.app.inventory_page, "Print List")
        self.assertTrue(save.call_args.kwargs["confirmoverwrite"])
        browser.assert_called_once_with(list_path.as_uri())
        report = list_path.read_text(encoding="utf-8")
        cells = ReportCells()
        cells.feed(report)
        self.assertIn("@page{size:letter landscape", report)
        self.assertIn("tbody td{line-height:2}", report)
        for heading in ("ID", "Fabric Name", "Color", "Color Value", "Fabric Pattern",
                        "Length", "Width", "Grain Direction", "Print Direction", "Location"):
            self.assertIn(f"<th>{heading}</th>", report)
        self.assertEqual(
            cells.cells,
            [
                str(second), "Alpha", "", "", "", "60", "40", "Unknown", "Unknown", "",
                str(first), "Zeta", "Blue <Green>", "", "Floral & Vine",
                "72.01", "42.01", "Unknown", "Unknown", "",
            ],
        )
        self.assertNotIn(str(third), cells.cells)

        label_path = Path(self.temp.name) / "fabric-labels.html"
        label_path.write_text("Old labels")
        with patch("quilting.ui.filedialog.asksaveasfilename", return_value=str(label_path)) as save, \
                patch("quilting.ui.webbrowser.open", return_value=True):
            self.click(self.app.inventory_page, "Print Labels")
        self.assertTrue(save.call_args.kwargs["confirmoverwrite"])
        labels = label_path.read_text(encoding="utf-8")
        self.assertIn("width:8.5in;height:11in;padding:.5in .1875in", labels)
        self.assertIn("grid-template-columns:repeat(3,2.625in)", labels)
        self.assertIn("grid-template-rows:repeat(10,1in)", labels)
        self.assertIn("font-size:52pt", labels)
        self.assertEqual(labels.count("font-size:52pt"), 2)
        self.assertIn("Math.min(e.clientWidth/w,e.clientHeight)", labels)
        self.assertIn(
            f'{first}</div><div class="details"><div class="name">Zeta</div>'
            '<div>Type: Floral &amp; Vine Color: Blue &lt;Green&gt;</div>'
            '<div>L:72 1/16 W:42 1/16</div>', labels,
        )
        self.assertIn(
            f'{second}</div><div class="details"><div class="name">Alpha</div>'
            '<div>Type:  Color: </div><div>L:60 W:40</div>', labels,
        )
        self.assertNotIn("~", labels)
        self.assertNotIn('<div class="name">Other</div>', labels)

        self.app.list.tree.selection_remove(self.app.list.tree.selection())
        self.app.filters["FabricName"] = "Alpha"
        self.app.refresh()
        self.assertEqual([row["ID"] for row in self.app.fabric_print_rows()], [second])
        self.assertEqual([row["ID"] for row in self.app.rows], [second])

        self.app.filters = {field.name: "" for field in FILTER_FIELDS}
        self.app.selected_ids = None
        self.app.refresh()
        self.assertEqual([row["ID"] for row in self.app.fabric_print_rows()], [second, third, first])

        for index in range(28):
            self.db.save_piece(fabric(FabricName=f"Extra fabric {index}"))
        self.app.refresh()
        sheet_path = Path(self.temp.name) / "all-fabric-labels.html"
        with patch("quilting.ui.filedialog.asksaveasfilename", return_value=str(sheet_path)), \
                patch("quilting.ui.webbrowser.open", return_value=True):
            self.click(self.app.inventory_page, "Print Labels")
        sheet = sheet_path.read_text(encoding="utf-8")
        self.assertEqual(sheet.count('<section class="sheet">'), 2)
        self.assertEqual(sheet.count('<div class="label">'), 31)
        self.errors.assert_not_called()

    def test_binding_audit_detects_unassigned_and_misassigned_controls(self):
        for field in FABRIC_FIELDS:
            widget = self.app.form.widgets[field.name]
            if isinstance(widget, tk.Text):
                continue
            original = widget.cget("textvariable")
            widget.configure(textvariable="")
            with self.subTest(field=field.name), self.assertRaises(FieldError):
                self.app.form.values()
            widget.configure(textvariable=original)
        del self.app.form.variables["Color"]
        with self.assertRaises(FieldError):
            self.app.form.values()

    def test_numeric_headings_and_cells_align_right_all_others_left(self):
        for name in LIST_COLUMNS:
            expected = "e" if name in NUMERIC_COLUMNS else "w"
            self.assertEqual(str(self.app.list.tree.column(name, "anchor")), expected, name)
            self.assertEqual(str(self.app.list.tree.heading(name, "anchor")), expected, name)
        labels = [button.cget("text") for button in self.app.list_buttons]
        self.assertEqual(labels.index("Select Highlighted") + 1, labels.index("Filter"))
        self.add_piece()
        self.app.open_history()
        history = next(child for child in self.dialog().winfo_children() if isinstance(child, RecordList))
        for name in history.columns:
            expected = "e" if name == "ID" else "w"
            self.assertEqual(str(history.tree.column(name, "anchor")), expected)
            self.assertEqual(str(history.tree.heading(name, "anchor")), expected)

    def test_highlight_filter_and_reset_change_working_count_not_inventory(self):
        first = self.add_piece(UsableWidth="9")
        second = self.add_piece(UsableWidth="100")
        self.app.list.tree.selection_set(str(first))
        self.root.update()
        self.app.select_highlighted()
        self.root.update()
        self.assertEqual(self.app.list.tree.get_children(), (str(first),))
        self.assertTrue(self.app.list.heading.cget("text").startswith("1 fabric pieces selected; Sort:"))
        self.app.reset_selection()
        self.root.update()
        self.app.open_filter()
        window = self.dialog()
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.variables["MinimumWidth"].set("10")
        self.click(window, "Apply")
        self.assertEqual(self.app.list.tree.get_children(), (str(second),))
        self.assertEqual(len(self.db.pieces()), 2)
        self.app.reset_selection()
        self.root.update()
        self.assertEqual(len(self.app.rows), 2)
        self.errors.assert_not_called()

    def test_bad_filter_is_reported_without_changing_working_list(self):
        self.add_piece()
        self.app.open_filter()
        window = self.dialog()
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.variables["MinimumWidth"].set("not a length")
        self.click(window, "Apply")
        self.errors.assert_called_once()
        self.assertIn("Minimum Width:", self.errors.call_args.args[1])
        self.assertEqual(len(self.app.rows), 1)
        self.assertEqual(self.app.filters["MinimumWidth"], "")
        self.assertTrue(window.winfo_exists())

    def test_filter_color_dropdown_and_inclusive_size_fields(self):
        self.db.add_dropdown_item("Color", "Blue")
        self.db.add_dropdown_item("Color", "Red")
        selected = self.add_piece(Color="Blue", UsableWidth="10", UsableLength="20")
        self.add_piece(Color="Red", UsableWidth="10", UsableLength="20")
        self.add_piece(Color="Blue", UsableWidth="11", UsableLength="20")
        self.app.open_filter()
        window = self.dialog()
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        color = form.widgets["Color"]
        self.assertIsInstance(color, ttk.Combobox)
        self.assertIn("Blue", color.cget("values"))
        self.assertIn("", color.cget("values"))
        for minimum, maximum in (("MinimumWidth", "MaximumWidth"), ("MinimumLength", "MaximumLength")):
            self.assertEqual(form.widgets[minimum].grid_info()["row"], form.widgets[maximum].grid_info()["row"])
            self.assertLess(form.widgets[minimum].grid_info()["column"], form.widgets[maximum].grid_info()["column"])
        for name, value in (("Color", "Blue"), ("MinimumWidth", "10"), ("MaximumWidth", "10"),
                            ("MinimumLength", "20"), ("MaximumLength", "20")):
            form.variables[name].set(value)
        self.click(window, "Apply")
        self.assertEqual(self.app.list.tree.get_children(), (str(selected),))
        self.errors.assert_not_called()

    def test_date_modified_filter_validates_applies_and_clears(self):
        first = self.add_piece(FabricName="Old")
        second = self.add_piece(FabricName="Recent")
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE FabricPiece SET DateModified='2020-06-15T12:00:00+00:00' WHERE ID=?", (first,))
            self.db.connection.execute(
                "UPDATE FabricPiece SET DateModified='2024-06-15T12:00:00+00:00' WHERE ID=?", (second,))
        self.app.refresh()
        self.app.open_filter()
        window = self.dialog()
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.variables["BeforeDateModified"].set("02/30/2024")
        self.click(window, "Apply")
        self.errors.assert_called_once()
        self.assertIn("mm/dd/yyyy", self.errors.call_args.args[1])
        self.assertTrue(window.winfo_exists())
        self.assertEqual(self.app.filters["BeforeDateModified"], "")
        self.errors.reset_mock()
        form.variables["BeforeDateModified"].set("01/01/2022")
        self.click(window, "Apply")
        self.assertEqual(self.app.list.tree.get_children(), (str(first),))
        self.app.open_filter()
        window = self.dialog()
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        self.assertEqual(form.variables["BeforeDateModified"].get(), "01/01/2022")
        self.click(window, "Clear Fields")
        self.assertEqual(form.variables["BeforeDateModified"].get(), "")
        self.click(window, "Apply")
        self.assertEqual(set(self.app.list.tree.get_children()), {str(first), str(second)})
        self.errors.assert_not_called()

    def test_notes_are_wide_two_line_scrollable_and_persist(self):
        self.root.deiconify()
        self.root.update()
        notes = self.app.form.widgets["Notes"]
        self.assertIsInstance(notes, tk.Text)
        self.assertEqual(notes.cget("height"), 2)
        self.assertGreater(notes.winfo_width(), self.app.form.winfo_width() * .7)
        scroll = next(w for w in notes.master.winfo_children() if isinstance(w, ttk.Scrollbar))
        value = "First line\nSecond line\nThird line"
        notes.insert("1.0", value)
        self.root.update()
        scroll.tk.call(scroll.cget("command"), "moveto", 1.0)
        self.root.update()
        self.assertGreater(notes.yview()[0], 0)
        self.assertEqual(self.app.form.values()["Notes"], value)
        self.app.form.assign(fabric(Notes=value))
        self.app.add()
        self.assertEqual(self.db.get_piece(self.app.piece_id)["Notes"], value)

    def test_list_names_are_visually_capped_without_changing_records(self):
        name = "A" * 50
        block_id = self.db.add_block({
            "BlockName": name, "Description": "", "FinishedWidth": "12", "FinishedLength": "12",
            "Scale": "100", "SeamAllowance": "1/4",
        })
        source_id = self.db.save_piece(fabric(UsableWidth="100", UsableLength="100"))
        from quilting.backs import generate_layouts, INCH
        layout = generate_layouts([self.db.get_piece(source_id)], 30 * INCH, 30 * INCH, 0, INCH)[0]
        back_id = self.db.save_back_draft(name, 30 * INCH, 30 * INCH, 0, INCH, layout)
        self.app.refresh_blocks()
        self.app.refresh_backs()
        for listing, record_id, field in ((self.app.block_list, block_id, "BlockName"),
                                          (self.app.back_list, back_id, "BackName")):
            self.assertEqual(listing.tree.item(str(record_id), "values")[listing.columns.index(field)], name[:25])
            self.assertTrue(all(not listing.tree.column(column, "stretch") for column in listing.columns))
        self.assertEqual(self.db.get_block(block_id)["BlockName"], name)
        self.assertEqual(self.db.get_quilt_back(back_id)["BackName"], name)

    def test_large_separate_margins_warn_and_generate(self):
        self.add_piece(UsableWidth="100", UsableLength="100")
        self.app.show_screen("Quilt Backs")
        self.app.back_form.assign({
            "BackName": "Back", "QuiltWidth": "30", "QuiltLength": "40",
            "Margin": "11", "SideMargin": "4", "SeamAllowance": "1",
        })
        with patch("quilting.ui.messagebox.showwarning") as warning:
            self.app.generate_back_plans()
            warning.assert_called_once()
        self.assertEqual((self.app.back_selected_layout.target_width, self.app.back_selected_layout.target_length),
                         (38_000_000, 62_000_000))
        self.app.save_back_draft()
        saved = self.db.get_quilt_back(self.app.back_selected_id)
        self.assertEqual((saved["Margin"], saved["SideMargin"]), (11_000_000, 4_000_000))
        self.app.back_form.variables["Margin"].set("10")
        self.app.back_form.variables["SideMargin"].set("10")
        with patch("quilting.ui.messagebox.showwarning") as warning:
            self.app.generate_back_plans()
            warning.assert_not_called()
            self.app.back_form.variables["SideMargin"].set("10.000001")
            self.app.generate_back_plans()
            warning.assert_called_once()
        self.errors.assert_not_called()

    def test_back_margin_fields_fit_and_follow_top_bottom_margin(self):
        self.root.deiconify()
        self.root.geometry("1000x650")
        self.app.show_screen("Quilt Backs")
        self.root.update()
        form = self.app.back_form
        top, side = form.widgets["Margin"], form.widgets["SideMargin"]
        self.assertEqual(form.labels["Margin"].cget("text"), "Top/Bottom Margin (in)")
        self.assertEqual(top.grid_info()["row"], side.grid_info()["row"])
        self.assertLess(top.grid_info()["column"], side.grid_info()["column"])
        for widget in form.widgets.values():
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                 self.root.winfo_rootx() + self.root.winfo_width())

    def test_sort_dialog_persists_numeric_order(self):
        smaller = self.add_piece(UsableWidth="9")
        larger = self.add_piece(UsableWidth="100")
        self.app.open_sort()
        window = self.dialog()
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.defaults()
        form.variables["SortField1"].set("Usable Width")
        form.variables["Direction1"].set("desc")
        self.click(window, "Apply")
        self.assertEqual(self.app.list.tree.get_children(), (str(larger), str(smaller)))
        self.assertEqual(self.db.load_sort(), (("UsableWidth", "desc"), ("ID", "asc")))
        self.errors.assert_not_called()

    def test_selection_set_can_be_saved_and_recalled_in_ui(self):
        first = self.add_piece()
        self.app.open_sets()
        window = self.dialog()
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.variables["SetName"].set("First project")
        self.click(window, "Save Current")
        self.add_piece(FabricName="Another piece")
        self.app.open_sets()
        window = self.dialog()
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.variables["SavedSet"].set(form.widgets["SavedSet"].cget("values")[1])
        self.click(window, "Apply Saved")
        self.assertEqual(self.app.list.tree.get_children(), (str(first),))
        self.assertEqual(self.app.filters["Status"], "")
        self.errors.assert_not_called()

    def test_canceled_discard_preserves_edited_record_and_highlight(self):
        first = self.add_piece()
        second = self.add_piece()
        self.app.form.variables["Notes"].set("Unsaved work")
        self.confirm.return_value = False
        self.app.list.tree.selection_set(str(first))
        self.root.update()
        self.assertEqual(self.app.piece_id, second)
        self.assertEqual(self.app.list.tree.selection(), (str(second),))
        self.assertEqual(self.app.form.variables["Notes"].get(), "Unsaved work")
        self.app.close()
        self.assertTrue(self.root.winfo_exists())
        self.errors.assert_not_called()

    def test_retiring_piece_removes_it_from_available_view_but_keeps_history(self):
        piece_id = self.add_piece()
        self.app.form.variables["Status"].set("Retired")
        self.app.update()
        self.root.update()
        self.assertEqual(self.app.rows, [])
        self.assertIn("outside the current working selection", self.app.status.cget("text"))
        self.assertEqual(self.db.get_piece(piece_id)["Status"], "Retired")
        self.assertEqual(len(self.db.history(piece_id)), 2)
        self.app.reset_selection()
        self.root.update()
        self.assertEqual(self.app.list.tree.get_children(), (str(piece_id),))

    def test_all_entry_fields_are_left_aligned_and_do_not_stretch(self):
        def verify(form):
            for name, widget in form.widgets.items():
                if isinstance(widget, tk.Text):
                    continue
                self.assertEqual(str(widget.cget("justify")), "left", name)
                self.assertEqual(str(widget.grid_info()["sticky"]), "w", name)
                if name in ("UsableWidth", "UsableLength", "MinimumWidth", "MaximumWidth",
                            "MinimumLength", "MaximumLength"):
                    self.assertEqual(widget.cget("width"), 6, name)
        self.root.deiconify()
        self.root.geometry("1600x900")
        self.root.update()
        verify(self.app.form)
        sizes = {name: widget.winfo_width() for name, widget in self.app.form.widgets.items() if name != "Notes"}
        self.root.geometry("1100x700")
        self.root.update()
        self.assertEqual(sizes, {name: widget.winfo_width() for name, widget in self.app.form.widgets.items()
                                 if name != "Notes"})
        self.app.open_filter()
        verify(next(child for child in self.dialog().winfo_children() if isinstance(child, Form)))

    def test_requested_screens_have_blue_entry_panels_below_intro_and_actions(self):
        style = ttk.Style(self.root)
        self.assertEqual(style.lookup("Entry.TFrame", "background"), "#c3dafd")
        for screen, page, form_name, action_name in (
            ("DropDown", self.app.dropdown_page, "dropdown_form", "Add"),
            ("HelpText", self.app.help_page, "help_form", "Update"),
            ("ErrorMessage", self.app.error_page, "error_form", "Add"),
            ("Quilt Backs", self.app.backs_page, "back_form", "Add"),
        ):
            self.app.show_screen(screen)
            form = getattr(self.app, form_name)
            self.assertEqual(form.master.cget("style"), "Entry.TFrame", screen)
            self.assertTrue(all(
                label.cget("style") == "Entry.TLabel"
                for label in form.winfo_children() if isinstance(label, ttk.Label)
            ), screen)
            action = next(
                widget for widget in descendants(page)
                if isinstance(widget, ttk.Button) and widget.cget("text") == action_name
            )
            self.assertEqual(action.master.cget("style"), "Entry.TFrame", screen)
            self.assertNotEqual(form.master, page, screen)

    def test_back_sources_follow_inventory_working_selection_and_default_to_visible_sources(self):
        first = self.add_piece(FabricName="First", UsableWidth="100", UsableLength="100")
        second = self.add_piece(FabricName="Second", UsableWidth="100", UsableLength="100")
        self.app.selected_ids = [first]
        self.app.show_screen("Quilt Backs")
        self.assertEqual(self.app.back_stock.tree.get_children(), (str(first),))
        self.app.back_form.assign({
            "BackName": "Back", "QuiltWidth": "30", "QuiltLength": "30",
            "Margin": "0", "SideMargin": "0", "SeamAllowance": "1",
        })
        self.app.generate_back_plans()
        self.assertTrue(self.app.back_layouts)
        self.assertTrue(all(panel.source_id == first for layout in self.app.back_layouts
                            for panel in layout.panels))
        self.app.selected_ids = None
        self.app.refresh_back_stock()
        self.assertEqual(set(self.app.back_stock.tree.get_children()), {str(first), str(second)})

    def test_back_search_timeout_shows_partial_results_or_incomplete_empty_message(self):
        source_id = self.add_piece(UsableWidth="100", UsableLength="100")
        self.app.show_screen("Quilt Backs")
        self.app.back_form.assign({
            "BackName": "Back", "QuiltWidth": "30", "QuiltLength": "30",
            "Margin": "0", "SideMargin": "0", "SeamAllowance": "1",
        })
        layouts = generate_layouts([self.db.get_piece(source_id)], 30_000_000, 30_000_000, 0, 1_000_000)
        with patch("quilting.ui.messagebox.showwarning") as warning, \
                patch("quilting.ui.generate_layouts", return_value=LayoutSearchResult(layouts, timed_out=True)):
            self.app.generate_back_plans()
            self.assertTrue(self.app.back_candidates.tree.get_children())
            self.assertIn("other plans may exist", self.app.back_status.cget("text"))
            self.assertIn("fewer relevant fabric rectangles", warning.call_args.args[1])
            self.app.save_back_draft()
            self.assertTrue(self.db.get_quilt_back(self.app.back_selected_id)["Panels"])
        with patch("quilting.ui.messagebox.showwarning") as warning, \
                patch("quilting.ui.generate_layouts", return_value=LayoutSearchResult(timed_out=True)):
            self.app.generate_back_plans()
            self.assertFalse(self.app.back_candidates.tree.get_children())
            self.assertIn("stopped without finding a plan", self.app.back_status.cget("text"))
            self.assertNotIn("No feasible plan", self.app.back_status.cget("text"))
            warning.assert_called_once()

    def test_back_fabric_selection_is_independent_and_generation_uses_visible_sources(self):
        first = self.add_piece(FabricName="First", UsableWidth="100", UsableLength="100")
        second = self.add_piece(FabricName="Second", UsableWidth="100", UsableLength="100")
        retired = self.db.save_piece(fabric(
            FabricName="Retired", UsableWidth="100", UsableLength="100", Status="Retired",
        ))
        set_id = self.db.save_set("Sources", [first, second, retired])
        self.app.selected_ids = [first]
        self.app.show_screen("Quilt Backs")
        stock_actions = next(w for w in descendants(self.app.backs_page)
                             if isinstance(w, ttk.Button) and w.cget("text") == "Refresh").master
        self.assertEqual([w.cget("text") for w in stock_actions.winfo_children()
                          if isinstance(w, ttk.Button)],
                         ["Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort",
                          "Refresh", "Set Sketch Color", "Use Named Selection"])
        self.click(stock_actions, "Use Named Selection")
        dialog = self.app.dialogs[-1]
        form = self.app.dialog_forms[dialog][0]
        form.variables["SavedSet"].set(f"Sources (3 records; ID {set_id})")
        self.click(dialog, "Apply")
        self.assertEqual(set(self.app.back_stock.tree.get_children()), {str(first), str(second)})
        with self.assertRaises(FieldError):
            self.app.select_back_fabric()
        self.app.back_stock.tree.selection_set(str(second))
        self.click(stock_actions, "Select Highlighted")
        self.assertEqual(self.app.back_stock.tree.get_children(), (str(second),))
        self.assertEqual(self.app.selected_ids, [first])
        self.app.back_form.assign({
            "BackName": "Back", "QuiltWidth": "30.123456", "QuiltLength": "30",
            "Margin": "0", "SideMargin": "0", "SeamAllowance": "1",
        })
        self.app.generate_back_plans()
        self.assertTrue(self.app.back_layouts)
        self.assertTrue(all(panel.source_id == second for layout in self.app.back_layouts
                            for panel in layout.panels))
        self.app.save_back_draft()
        self.assertEqual(self.db.get_quilt_back(self.app.back_selected_id)["QuiltWidth"], 30_123_456)
        self.click(stock_actions, "Use Named Selection")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertEqual(self.app.back_stock.tree.get_children(), (str(first),))
        self.assertEqual(self.app.selected_ids, [first])
        self.errors.assert_not_called()

    def test_back_layout_count_compact_fields_and_rounded_display(self):
        source = self.add_piece(FabricName="Precise", UsableWidth="100.123456", UsableLength="100")
        self.app.show_screen("Quilt Backs")
        self.assertEqual(self.app.back_candidates.heading.cget("text"), "0 ranked layout plans selected")
        for name in ("QuiltWidth", "QuiltLength", "Margin", "SideMargin", "SeamAllowance"):
            self.assertEqual(int(self.app.back_form.widgets[name].cget("width")), 8)
        self.assertEqual(self.app.back_form.grid_columnconfigure(1)["weight"], 0)
        values = self.app.back_stock.tree.item(str(source), "values")
        self.assertEqual(values[LIST_COLUMNS.index("UsableWidth")], "~100 1/8")
        self.assertIn("~ means rounded", self.app.back_stock.heading.cget("text"))
        self.app.back_form.assign({
            "BackName": "Back", "QuiltWidth": "30", "QuiltLength": "30",
            "Margin": "0", "SideMargin": "0", "SeamAllowance": "1",
        })
        self.app.generate_back_plans()
        self.assertEqual(self.app.back_candidates.heading.cget("text"),
                         f"{len(self.app.back_layouts)} ranked layout plans selected")
        self.app.back_form.variables["QuiltWidth"].set("1000")
        self.app.generate_back_plans()
        self.assertEqual(self.app.back_candidates.heading.cget("text"), "0 ranked layout plans selected")
        self.assertEqual(self.db.get_piece(source)["UsableWidth"], 100_123_456)
        self.assertEqual(display_back_measurement(15_625), "~0")
        self.assertEqual(display_back_measurement(1_234_500), "~1 1/4")
        self.assertEqual(display_back_measurement(10_800_000_000), "10800")

    def test_quilt_back_fabric_tools_do_not_change_inventory_or_saved_backs(self):
        first = self.add_piece(FabricName="Backing A", UsableWidth="100", UsableLength="100")
        second = self.add_piece(FabricName="Backing B", UsableWidth="100", UsableLength="100")
        self.db.save_piece(fabric(FabricName="Retired", Status="Retired"))
        self.app.show_screen("Quilt Backs")
        self.app.back_form.assign({
            "BackName": "Back A", "QuiltWidth": "30", "QuiltLength": "30",
            "Margin": "0", "SideMargin": "0", "SeamAllowance": "1",
        })
        self.app.generate_back_plans()
        layout = self.app.back_selected_layout
        self.db.save_back_draft("Back A", 30_000_000, 30_000_000, 0, 1_000_000, layout)
        self.db.save_back_draft("Back B", 30_000_000, 30_000_000, 0, 1_000_000, layout)
        self.app.refresh_backs()
        self.assertEqual(self.app.back_stock.tree.get_children(), (str(first), str(second)))
        saved_ids = self.app.back_list.tree.get_children()
        candidate_ids = self.app.back_candidates.tree.get_children()
        self.assertTrue(candidate_ids)

        labels = [widget.cget("text") for widget in descendants(self.app.backs_page)
                  if isinstance(widget, ttk.Button)]
        start = len(labels) - 1 - labels[::-1].index("Select Highlighted")
        self.assertEqual(labels[start:start + 6], [
            "Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh",
        ])
        self.click(self.app.backs_page, "Filter")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["FabricName"].set("backing b")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertEqual(
            self.app.back_stock.tree.get_children(), (str(second),),
        )
        self.click(self.app.backs_page, "Refresh")
        self.assertEqual(self.app.back_stock.tree.get_children(), (str(second),))
        self.assertEqual(self.app.back_list.tree.get_children(), saved_ids)
        self.assertEqual(self.app.filters["FabricName"], "")
        self.click(self.app.backs_page, "Reset Selection")
        self.app.back_stock.tree.selection_set(str(second))
        fabric_tools = next(w for w in descendants(self.app.backs_page)
                           if isinstance(w, ttk.Button) and w.cget("text") == "Filter").master
        self.click(fabric_tools, "Select Highlighted")
        self.assertEqual(self.app.back_list.tree.get_children(), saved_ids)
        self.assertEqual(self.app.back_stock.tree.get_children(), (str(second),))
        self.assertEqual(self.app.back_candidates.tree.get_children(), candidate_ids)
        self.click(self.app.backs_page, "Reset Selection")
        self.click(self.app.backs_page, "Sort")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.defaults()
        form.variables["SortField1"].set("Fabric Name")
        form.variables["Direction1"].set("desc")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertEqual(self.app.back_stock.tree.get_children(), (str(second), str(first)))
        self.assertEqual(self.db.load_sort("FabricInventorySort"), self.app.sort)
        self.assertEqual(self.app.back_list.tree.get_children(), saved_ids)
        self.click(self.app.backs_page, "Set Selection")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SetName"].set("Backing sources")
        self.click(self.app.dialogs[-1], "Save Current")
        saved = self.db.sets("Fabric")[0]
        self.assertEqual(set(self.db.set_members(saved["ID"], "Fabric")), {first, second})
        self.assertEqual(len(self.db.sets("Quilt Backs")), 0)
        self.app.back_stock.tree.selection_set(str(second))
        self.click(fabric_tools, "Select Highlighted")
        self.click(self.app.backs_page, "Set Selection")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SavedSet"].set(f"Backing sources (2 records; ID {saved['ID']})")
        self.click(self.app.dialogs[-1], "Apply Saved")
        self.assertEqual(self.app.back_stock.tree.get_children(), (str(second), str(first)))
        self.assertIsNone(self.app.selected_ids)
        self.assertEqual(self.app.back_list.tree.get_children(), saved_ids)
        self.errors.assert_not_called()

    def test_potential_plan_tools_filter_sort_and_batch_sets(self):
        self.add_piece(FabricName="A", UsableWidth="60", UsableLength="70", GrainDirection="Along Width")
        second = self.add_piece(FabricName="B", UsableWidth="80", UsableLength="90",
                                GrainDirection="Along Length")
        self.app.show_screen("Quilt Backs")
        self.app.back_form.assign({
            "BackName": "Back", "QuiltWidth": "30", "QuiltLength": "30",
            "Margin": "0", "SideMargin": "0", "SeamAllowance": "0",
        })
        self.app.generate_back_plans()
        tree = self.app.back_candidates.tree
        all_ids = tree.get_children()
        self.assertGreater(len(all_ids), 1)
        plan_tools = next(widget.master for widget in descendants(self.app.backs_page)
                          if isinstance(widget, ttk.Button) and widget.cget("text") == "Filter"
                          and self.app.context(widget) == "Quilt Back Plans")
        self.assertEqual([w.cget("text") for w in plan_tools.winfo_children()],
                         ["Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh"])
        self.click(plan_tools, "Filter")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["GrainDirection"].set("Along Width")
        form.variables["MinimumSourceWidth"].set("75")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertEqual(tree.get_children(), ())
        self.click(plan_tools, "Filter")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["GrainDirection"].set("Along Length")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertTrue(tree.get_children())
        self.assertTrue(all(any(panel.source_id == second for panel in self.app.back_layouts[int(item)-1].panels)
                            for item in tree.get_children()))
        filtered = tree.get_children()
        self.click(plan_tools, "Set Selection")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SetName"].set("Larger fabric")
        self.click(self.app.dialogs[-1], "Save Current")
        self.click(plan_tools, "Reset Selection")
        self.assertEqual(tree.get_children(), all_ids)
        self.click(plan_tools, "Set Selection")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SavedSet"].set("Larger fabric")
        self.click(self.app.dialogs[-1], "Apply Saved")
        self.assertEqual(tree.get_children(), filtered)
        self.click(plan_tools, "Sort")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["Direction1"].set("desc")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertEqual(tree.get_children(), tuple(reversed(filtered)))
        self.click(plan_tools, "Refresh")
        self.assertEqual(tree.get_children(), tuple(reversed(filtered)))
        self.app.generate_back_plans()
        self.assertFalse(self.app.plan_sets)
        tree.selection_set((all_ids[0], all_ids[1]))
        self.root.update()
        self.click(plan_tools, "Select Highlighted")
        self.assertEqual(tree.get_children(), all_ids[:2])
        self.click(plan_tools, "Reset Selection")
        self.assertEqual(tree.get_children(), all_ids)
        for widget in plan_tools.winfo_children():
            self.assertTrue(all(self.db.help_pair(*widget.help_key())))
        self.errors.assert_not_called()

    def test_potential_plan_preview_navigation_and_thumbnail_selection(self):
        for index in range(3):
            self.add_piece(FabricName=f"Source {index}", UsableWidth="60", UsableLength="60")
        self.app.show_screen("Quilt Backs")
        self.app.back_form.assign({
            "BackName": "Back", "QuiltWidth": "30", "QuiltLength": "30",
            "Margin": "0", "SideMargin": "0", "SeamAllowance": "0",
        })
        self.app.generate_back_plans()
        tree = self.app.back_candidates.tree
        self.app.plan_sort = (("ID", "desc"),)
        self.app.refresh_plan_list()
        ids = tree.get_children()
        self.assertGreaterEqual(len(ids), 3)
        tree.selection_remove(tree.selection())
        self.root.update()
        self.app.preview_back()
        window = self.app.dialogs[-1]
        heading = next(w for w in descendants(window) if isinstance(w, ttk.Label)
                       and w.cget("text").startswith("Layout Plan"))
        self.assertEqual(heading.cget("text"), f"Layout Plan {ids[0]}")
        self.click(window, "Multiple")
        gallery = self.app.dialogs[-1]
        gallery.geometry("900x700")
        self.root.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(gallery) if isinstance(w, tk.Canvas))
        self.assertIsNotNone(canvas.bbox(f"plan-{ids[-1]}"))
        canvas.yview_moveto(1)
        self.assertGreater(canvas.yview()[0], 0)
        self.click(gallery, "Cancel")
        self.click(window, "Next")
        self.assertEqual(heading.cget("text"), f"Layout Plan {ids[1]}")
        with patch.object(self.app, "print_back_plan") as printing:
            self.click(window, "Print Plan")
            self.assertIs(printing.call_args.args[0], self.app.back_layouts[int(ids[1])-1])
        window.destroy()
        tree.selection_set(ids[1])
        self.root.update()
        self.app.preview_back()
        window = self.app.dialogs[-1]
        heading = next(w for w in descendants(window) if isinstance(w, ttk.Label)
                       and w.cget("text").startswith("Layout Plan"))
        self.assertEqual(heading.cget("text"), f"Layout Plan {ids[1]}")
        self.click(window, "Prior")
        self.assertEqual(heading.cget("text"), f"Layout Plan {ids[0]}")
        window.destroy()
        tree.selection_set((ids[0], ids[2]))
        self.root.update()
        with self.assertRaises(FieldError):
            self.app.save_back_draft()
        with self.assertRaises(FieldError):
            self.app.print_back_plan()
        self.app.preview_back()
        window = self.app.dialogs[-1]
        heading = next(w for w in descendants(window) if isinstance(w, ttk.Label)
                       and w.cget("text").startswith("Layout Plan"))
        self.click(window, "Next")
        self.assertEqual(heading.cget("text"), f"Layout Plan {ids[2]}")
        self.click(window, "Multiple")
        gallery = self.app.dialogs[-1]
        self.click(gallery, "Apply")
        self.assertEqual(tree.get_children(), ids)
        self.app.preview_back()
        window = self.app.dialogs[-1]
        self.click(window, "Multiple")
        gallery = self.app.dialogs[-1]
        gallery.geometry("900x700")
        self.root.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(gallery) if isinstance(w, tk.Canvas))
        first_bbox = canvas.bbox(f"plan-{ids[0]}")
        second_bbox = canvas.bbox(f"plan-{ids[2]}")
        self.assertIsNotNone(first_bbox)
        self.assertIsNotNone(second_bbox)
        self.assertEqual(first_bbox[1], second_bbox[1])
        outline = canvas.coords(canvas.find_withtag(f"plan-{ids[0]}")[0])
        self.assertAlmostEqual(outline[3] - outline[1] - 34, canvas.winfo_fpixels("3i"), delta=1)
        canvas.event_generate("<Button-1>", x=first_bbox[0] + 20, y=first_bbox[1] + 20)
        self.root.update()
        canvas.event_generate("<Button-1>", x=second_bbox[0] + 20, y=second_bbox[1] + 20)
        self.root.update()
        self.click(gallery, "Apply")
        self.assertEqual(tree.get_children(), (ids[0], ids[2]))
        self.assertFalse(window.winfo_exists())
        self.assertEqual(len(self.app.back_layouts), len(ids))
        self.errors.assert_not_called()

    def test_quilt_back_entry_maintenance_and_saved_layout_lifecycle(self):
        self.add_piece(UsableWidth="100", UsableLength="100")
        self.app.show_screen("Quilt Backs")
        values = {
            "BackName": "Precise back", "QuiltWidth": "30.123456", "QuiltLength": "40 1/64",
            "Margin": "0", "SideMargin": "2 1/2", "SeamAllowance": "1/4",
        }
        self.app.back_form.assign(values)
        self.click(self.app.backs_page, "Add")
        back_id = self.app.back_selected_id
        self.assertEqual(self.app.back_form.values(), values)
        self.assertEqual(self.db.get_quilt_back(back_id)["Panels"], [])
        self.assertTrue(self.app.back_confirm_button.instate(["disabled"]))
        for action in (self.app.preview_back, self.app.print_back_plan, self.app.open_back_cut):
            with self.assertRaises(FieldError):
                action()
        self.click(self.app.backs_page, "Add")
        copy_id = self.app.back_selected_id
        self.assertNotEqual(back_id, copy_id)
        self.app.back_list.tree.selection_set(str(back_id))
        self.root.update()
        self.app.back_form.variables["BackName"].set("Unsaved name")
        self.confirm.return_value = False
        self.app.back_list.tree.selection_set(str(copy_id))
        self.root.update()
        self.assertEqual(self.app.back_list.tree.selection(), (str(back_id),))
        self.assertEqual(self.app.back_form.variables["BackName"].get(), "Unsaved name")
        self.confirm.return_value = True
        self.click(self.app.backs_page, "Update")
        self.assertEqual(self.db.get_quilt_back(back_id)["BackName"], "Unsaved name")
        self.click(self.app.backs_page, "Generate Plans")
        self.assertTrue(self.app.back_selected_layout)
        self.assertEqual(self.app.back_selected_id, back_id)
        self.click(self.app.backs_page, "Save Draft")
        panels = self.db.get_quilt_back(back_id)["Panels"]
        self.assertTrue(panels)
        self.assertEqual(len(self.db.quilt_backs()), 2)
        self.assertTrue(self.app.back_confirm_button.instate(["!disabled"]))
        self.app.back_form.variables["BackName"].set("Renamed")
        self.click(self.app.backs_page, "Update")
        self.assertEqual(self.db.get_quilt_back(back_id)["Panels"], panels)
        self.app.back_form.variables["QuiltWidth"].set("31.123456")
        self.click(self.app.backs_page, "Update")
        self.assertEqual(self.db.get_quilt_back(back_id)["Panels"], [])
        self.assertIsNone(self.app.back_selected_layout)
        self.assertTrue(self.app.back_confirm_button.instate(["disabled"]))
        self.confirm.return_value = False
        self.click(self.app.backs_page, "Delete")
        self.assertEqual(len(self.db.quilt_backs()), 2)
        self.confirm.return_value = True
        self.click(self.app.backs_page, "Delete")
        self.assertEqual([row["ID"] for row in self.db.quilt_backs()], [copy_id])
        self.assertTrue(all(row["Status"] == "Available" for row in self.db.pieces()))
        self.errors.assert_not_called()

    def test_quilt_back_lists_follow_entry_area_and_keep_actions_with_their_lists(self):
        self.app.show_screen("Quilt Backs")
        self.root.deiconify()
        self.root.geometry("1000x650")
        self.root.update()
        listings = [widget for widget in self.app.backs_page.winfo_children()
                    if isinstance(widget, RecordList)]
        self.assertEqual(listings, [self.app.back_list, self.app.back_stock, self.app.back_candidates])
        entry = self.app.back_form.master
        buttons = [widget for widget in descendants(entry) if isinstance(widget, ttk.Button)]
        self.assertEqual([widget.cget("text") for widget in buttons], ["Add", "Update", "Delete"])
        margin = self.app.back_form.widgets["Margin"]
        for button in buttons:
            self.assertGreater(button.winfo_rooty(), margin.winfo_rooty() + margin.winfo_height())
            self.assertEqual(button.master.cget("style"), "Entry.TFrame")
        labels = [widget.cget("text") for widget in self.app.backs_page.winfo_children()
                  if isinstance(widget, ttk.Label)]
        self.assertIn("Quilt Backs", labels)
        self.assertNotIn("Saved plans", labels)
        stock_action = next(widget for widget in descendants(self.app.backs_page)
                            if isinstance(widget, ttk.Button) and widget.cget("text") == "Refresh")
        self.assertEqual(stock_action.master.master, self.app.backs_page)
        self.assertGreater(stock_action.winfo_rooty(), self.app.back_list.winfo_rooty())
        for widget in stock_action.master.winfo_children():
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                 self.app.backs_page.winfo_rootx() + self.app.backs_page.winfo_width())
        for widget in (*listings, self.app.back_status):
            self.assertTrue(widget.winfo_ismapped())
            self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                 self.app.backs_page.winfo_rooty() + self.app.backs_page.winfo_height())
        self.assertGreater(self.app.back_candidates.tree.winfo_height(), 40)

    def test_add_from_highlighted_piece_creates_new_identity_update_changes_only_new_piece(self):
        first = self.add_piece(Color="Sage", StorageLocation="Bolt 1")
        original = self.db.get_piece(first)
        self.assertFalse(self.app.add_button.instate(["disabled"]))
        self.app.form.variables["UsableLength"].set("30")
        self.click(self.app.inventory_page, "Add")
        second = self.app.piece_id
        self.assertNotEqual(first, second)
        self.assertEqual(self.db.get_piece(first), original)
        self.assertEqual(self.db.get_piece(second)["Color"], "Sage")
        self.assertEqual(self.db.get_piece(second)["UsableLength"], 30_000_000)
        self.app.form.variables["Notes"].set("Second rectangle only")
        self.click(self.app.inventory_page, "Update")
        self.assertEqual(self.db.get_piece(first), original)
        self.assertEqual(self.db.get_piece(second)["Notes"], "Second rectangle only")
        self.assertEqual(len(self.db.history(first)), 1)
        self.assertEqual(len(self.db.history(second)), 2)
        self.errors.assert_not_called()

    def test_bulk_update_applies_checked_fields_and_can_clear_them(self):
        self.db.add_dropdown_item("Color", "Blue")
        first = self.add_piece(
            FabricName="Blue cotton", Color="Red", UsableWidth="40", Notes="Keep first",
        )
        second = self.add_piece(
            FabricName="Green cotton", Color="Red", UsableWidth="42", Notes="Keep second",
        )
        self.app.list.tree.selection_set((str(first), str(second)))
        self.root.update()
        self.assertTrue(self.app.form.apply_mode)
        self.assertEqual(self.app.details.winfo_manager(), "pack")
        self.assertIn("2 highlighted", self.app.details.cget("text"))
        self.app.form.apply_variables["Color"].set(True)
        self.app.form.variables["Color"].set("Blue")
        self.app.update()
        self.root.update()

        for piece_id, name, width, notes in (
                (first, "Blue cotton", 40_000_000, "Keep first"),
                (second, "Green cotton", 42_000_000, "Keep second")):
            row = self.db.get_piece(piece_id)
            self.assertEqual(row["Color"], "Blue")
            self.assertEqual((row["FabricName"], row["UsableWidth"], row["Notes"]),
                             (name, width, notes))

        self.app.form.apply_variables["Color"].set(True)
        self.app.form.variables["Color"].set("")
        self.app.update()
        self.assertIsNone(self.db.get_piece(first)["Color"])
        self.assertIsNone(self.db.get_piece(second)["Color"])
        self.errors.assert_not_called()

    def test_utilities_are_on_setup_page_and_navigation_confirms_discard(self):
        inventory_labels = [widget.cget("text") for widget in descendants(self.app.inventory_page)
                            if isinstance(widget, ttk.Button)]
        setup_labels = [widget.cget("text") for widget in descendants(self.app.setup_page)
                        if isinstance(widget, ttk.Button)]
        for label in ("Backup Database", "Restore Database"):
            self.assertNotIn(label, inventory_labels)
            self.assertIn(label, setup_labels)
        about = next(widget for widget in descendants(self.app.setup_page)
                     if isinstance(widget, ttk.Label) and "About Quilting Tools" in widget.cget("text"))
        self.assertIn(f"Application version {VERSION}", about.cget("text"))
        self.assertIn(f"Database schema {SCHEMA_VERSION} (oldest supported)", about.cget("text"))
        self.app.form.variables["Notes"].set("Unsaved fabric note")
        self.confirm.return_value = False
        self.app.nav.buttons["Setup"].invoke()
        self.root.update()
        self.assertEqual(self.app.current, "Fabric")
        self.assertEqual(self.app.form.variables["Notes"].get(), "Unsaved fabric note")
        self.confirm.return_value = True
        self.app.nav.buttons["Setup"].invoke()
        self.app.nav.buttons["Fabric"].invoke()
        self.root.update()
        self.assertEqual(self.app.form.variables["Notes"].get(), "")

    def test_setup_about_block_is_level_with_database_path_on_right(self):
        self.root.deiconify()
        self.app.show_screen("Setup")
        self.root.update()
        database = next(widget for widget in descendants(self.app.setup_page)
                        if isinstance(widget, ttk.Label) and widget.cget("text").startswith("Database:"))
        about = next(widget for widget in descendants(self.app.setup_page)
                     if isinstance(widget, ttk.Label) and "About Quilting Tools" in widget.cget("text"))
        self.assertEqual(database.winfo_rooty(), about.winfo_rooty())
        self.assertGreater(about.winfo_rootx(), database.winfo_rootx())

    def test_setup_saves_snap_distance_and_guards_unsaved_changes(self):
        self.app.show_screen("Setup")
        form = self.app.setup_form
        self.assertEqual(form.variables["SnapDistance"].get(), "1")
        form.variables["SnapDistance"].set("4.1")
        self.click(self.app.setup_page, "Save Snap Distance")
        self.assertEqual(self.db.snap_distance(), 1_000_000)
        self.assertTrue(self.errors.called)
        self.errors.reset_mock()
        self.confirm.return_value = False
        self.app.show_screen("Fabric")
        self.assertEqual(self.app.current, "Setup")
        form.variables["SnapDistance"].set("1/4")
        self.click(self.app.setup_page, "Save Snap Distance")
        self.assertEqual(self.db.snap_distance(), 250_000)
        self.app.show_screen("Fabric")
        self.app.show_screen("Setup")
        self.assertEqual(form.variables["SnapDistance"].get(), "1/4")
        self.errors.assert_not_called()

    def test_dropdown_add_item_cancel_validation_order_and_default_form_values(self):
        widget = self.app.form.widgets["Color"]
        for name in ("FabricName", "Color", "FabricPattern", "StorageLocation"):
            self.assertEqual(self.app.form.widgets[name].cget("values")[0], ADD_ITEM)
        def enter_item(response):
            self.app.form.variables["Color"].set(ADD_ITEM)
            widget.event_generate("<<ComboboxSelected>>")
            self.root.update()
            window = self.app.dialogs[-1]
            if response is None:
                self.click(window, "Cancel")
            else:
                self.app.dialog_forms[window][0].variables["ListItem"].set(response)
                self.click(window, "Add Item")
                if window.winfo_exists():
                    self.click(window, "Cancel")

        enter_item("Sage")
        self.assertEqual(self.app.form.variables["Color"].get(), "Sage")
        self.assertEqual(self.db.dropdown_choices("Color"), (ADD_ITEM, "Sage"))
        for response in (None, " ", "sAGE"):
            enter_item(response)
            self.assertEqual(self.app.form.variables["Color"].get(), "Sage")
        self.assertEqual(self.errors.call_count, 1)
        self.assertIn("List Item: A value is required", self.errors.call_args.args[1])
        row = next(row for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Sage")
        self.db.set_dropdown_default(row["ID"])
        self.app.clear()
        self.assertEqual(self.app.form.variables["Color"].get(), "Sage")
        self.assertEqual(self.app.form.widgets["Color"].cget("values")[:2], ("Sage", ADD_ITEM))
        self.assertEqual(self.app.form.variables["FabricName"].get(), "Choose FabricName")

    def test_add_item_position_tracks_originating_field_and_nested_dialog(self):
        self.root.geometry("850x600+30+40")
        self.root.deiconify()
        self.root.update()

        def verify_position(form, name):
            widget = form.widgets[name]
            form.variables[name].set(ADD_ITEM)
            widget.event_generate("<<ComboboxSelected>>")
            self.root.update()
            window = self.app.dialogs[-1]
            expected_x = max(0, min(widget.winfo_rootx() + widget.winfo_width(),
                                    window.winfo_screenwidth() - window.winfo_width()))
            expected_y = max(0, min(widget.winfo_rooty() + widget.winfo_height(),
                                    window.winfo_screenheight() - window.winfo_height()))
            self.assertEqual((window.winfo_x(), window.winfo_y()), (expected_x, expected_y))
            self.click(window, "Cancel")

        for name in ("FabricName", "Color", "FabricPattern", "StorageLocation"):
            with self.subTest(field=name):
                verify_position(self.app.form, name)
        self.assertEqual(self.app.form.labels["FabricPattern"].cget("text"), "Fabric Pattern")
        self.assertEqual(self.app.form.variables["FabricPattern"].get(), "Choose Fabric Pattern")
        self.root.geometry(f"850x600+{self.root.winfo_screenwidth() - 150}"
                           f"+{self.root.winfo_screenheight() - 150}")
        self.root.update()
        verify_position(self.app.form, "FabricPattern")
        self.root.geometry("850x600+30+40")
        self.root.update()
        self.app.open_filter()
        self.root.update()
        filter_form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        verify_position(filter_form, "Color")
        self.app.dialogs[-1].destroy()

    def test_fabric_pattern_name_in_dropdown_and_help_maintenance(self):
        self.db.add_dropdown_item("FabricPattern", "Floral")
        self.app.show_screen("DropDown")
        self.select_dropdown_table()
        form = self.app.dropdown_form
        self.assertIn("Fabric Pattern", form.widgets["FieldName"].cget("values"))
        form.variables["FieldName"].set("Fabric Pattern")
        form.widgets["FieldName"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        item = self.db.dropdown_rows("FabricPattern")[0]
        self.assertEqual(self.app.dropdown_list.tree.item(str(item["ID"]), "values")[2], "Fabric Pattern")

        self.app.show_screen("HelpText")
        row = next(row for row in self.app.help_rows
                   if (row["TableName"], row["FieldName"]) == ("Fabric", "FabricPattern"))
        self.assertEqual(self.app.help_list.tree.item(str(row["ID"]), "values")[2], "Fabric Pattern")
        self.app.help_list.tree.selection_set(str(row["ID"]))
        self.root.update()
        self.assertEqual(self.app.help_form.variables["FieldName"].get(), "Fabric Pattern")
        self.app.help_form.variables["HoverText"].set("Custom fabric pattern help")
        self.click(self.app.help_page, "Update")
        self.assertEqual(self.db.help_pair("Fabric", "FabricPattern")[0], "Custom fabric pattern help")
        matches = self.db.help_rows({"TableName": "", "FieldName": "fabric pattern",
                                    "HoverText": "", "FullText": "", "RichText": ""})
        self.assertTrue(any(row["FieldName"] == "FabricPattern" for row in matches))
        self.errors.assert_not_called()

    def test_pasting_formatted_clipboard_enables_and_saves_rich_help(self):
        row = next(item for item in self.app.help_rows
                   if (item["TableName"], item["FieldName"]) == ("Fabric", "FabricName"))
        self.app.help_list.tree.selection_set(str(row["ID"]))
        self.root.update()
        widget = self.app.help_form.widgets["FullText"]
        with patch("quilting.richtext.clipboard_html", return_value="<p><strong>Pasted</strong></p>"), \
                patch.object(widget, "clipboard_get", return_value="Pasted"):
            widget.event_generate("<<Paste>>")
            self.root.update()
        self.assertEqual(self.app.help_form.variables["RichText"].get(), "True")
        self.click(self.app.help_page, "Update")
        saved = self.db.help_record("Fabric", "FabricName")
        self.assertEqual(saved["RichText"], 1)
        self.assertIn("<strong>Pasted</strong>", saved["FullText"])
        self.assertTrue(any(name.startswith("rich_font_bold_") for name in widget.tag_names("end-2c")))

    def test_dropdown_setup_sets_default_without_changing_existing_record(self):
        piece_id = self.add_piece(Color="Blue")
        self.db.add_dropdown_item("Color", "Red")
        self.app.open_dropdowns()
        self.select_dropdown_table()
        window = self.app.dropdown_page
        form = self.app.dropdown_form
        form.variables["FieldName"].set("Color")
        form.widgets["FieldName"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        blue_id = next(row["ID"] for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Blue")
        listing.tree.selection_set(str(blue_id))
        self.root.update()
        form.variables["Def"].set("Clear Default")
        self.click(window, "Update")
        red_id = next(row["ID"] for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Red")
        listing.tree.selection_set(str(red_id))
        self.root.update()
        form.variables["Def"].set("Set Default")
        self.click(window, "Update")
        self.app.nav.buttons["Fabric"].invoke()
        self.assertEqual(self.db.get_piece(piece_id)["Color"], "Blue")
        self.app.clear()
        self.assertEqual(self.app.form.variables["Color"].get(), "Red")
        self.errors.assert_not_called()

    def test_add_item_can_replace_existing_defaults_or_cancel(self):
        self.db.add_dropdown_item("Color", "Blue", default=True)
        widget = self.app.form.widgets["Color"]
        self.app.form.variables["Color"].set(ADD_ITEM)
        widget.event_generate("<<ComboboxSelected>>")
        self.root.update()
        window = self.app.dialogs[-1]
        form = self.app.dialog_forms[window][0]
        form.variables["ListItem"].set("Sage")
        form.variables["Def"].set("Set Default")
        self.default_confirm.return_value = None
        self.click(window, "Add Item")
        self.assertTrue(window.winfo_exists())
        self.assertEqual(self.db.dropdown_default("Color"), "Blue")
        self.assertNotIn("Sage", self.db.dropdown_choices("Color"))
        self.default_confirm.return_value = True
        self.click(window, "Add Item")
        self.assertEqual(self.db.dropdown_default("Color"), "Sage")
        self.assertEqual(self.app.form.variables["Color"].get(), "Sage")
        self.errors.assert_not_called()

    def test_dropdown_navigation_and_add_defaults(self):
        self.app.show_screen("DropDown")
        form = self.app.dropdown_form
        self.assertEqual(form.values()["TableName"], ALL_DROPDOWN_SCOPE[0])
        self.assertEqual(form.values()["Def"], "Clear Default")
        self.assertEqual(form.values()["Use"], "Set Use")
        form.variables["TableName"].set("FabricPiece")
        form.widgets["TableName"].event_generate("<<ComboboxSelected>>")
        form.variables["FieldName"].set("Color")
        form.widgets["FieldName"].event_generate("<<ComboboxSelected>>")
        form.variables["ListItem"].set("Test color")
        self.click(self.app.dropdown_page, "Add")
        item = next(row for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Test color")
        self.assertEqual((item["Def"], item["Use"]), (0, 1))
        self.assertEqual((form.values()["Def"], form.values()["Use"]), ("Clear Default", "Set Use"))
        self.app.show_screen("Fabric")
        self.app.show_screen("DropDown")
        self.assertEqual(form.values()["TableName"], ALL_DROPDOWN_SCOPE[0])
        self.errors.assert_not_called()

    def test_dropdown_add_update_delete_and_multiple_default_warning(self):
        warning = patch("quilting.ui.messagebox.showwarning").start()
        self.app.open_dropdowns()
        self.select_dropdown_table()
        form = self.app.dropdown_form
        form.variables["FieldName"].set("Color")
        form.widgets["FieldName"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        form.variables["ListItem"].set("Blue")
        form.variables["Def"].set("")
        self.click(self.app.dropdown_page, "Add")
        self.assertEqual(self.errors.call_count, 1)
        form.variables["Def"].set("Set Default")
        form.variables["Use"].set("Set Use")
        self.click(self.app.dropdown_page, "Add")
        form.variables["ListItem"].set("Green")
        form.variables["Def"].set("Set Default")
        form.variables["Use"].set("Set Use")
        self.click(self.app.dropdown_page, "Add")
        warning.assert_called_once()
        blue = next(row for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Blue")
        self.app.dropdown_list.tree.selection_set(str(blue["ID"]))
        self.root.update()
        self.assertEqual(form.variables["Def"].get(), "Ignore for Update")
        form.variables["Use"].set("Clear Use")
        self.click(self.app.dropdown_page, "Update")
        self.assertEqual(self.db.get_dropdown(blue["ID"])["Use"], 0)
        self.assertNotIn("Blue", self.db.dropdown_choices("Color"))
        self.app.dropdown_list.tree.selection_set(str(blue["ID"]))
        self.root.update()
        self.click(self.app.dropdown_page, "Delete")
        with self.assertRaises(FieldError):
            self.db.get_dropdown(blue["ID"])

    def test_dropdown_draft_survives_cancelled_selection_and_scope_changes(self):
        self.db.add_dropdown_item("Color", "Blue")
        self.db.add_dropdown_item("Color", "Sage")
        self.app.open_dropdowns()
        self.select_dropdown_table()
        form = self.app.dropdown_form
        form.variables["FieldName"].set("Color")
        form.widgets["FieldName"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        blue = next(row for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Blue")
        sage = next(row for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Sage")
        self.app.dropdown_list.tree.selection_set(str(blue["ID"]))
        self.root.update()
        form.variables["ListItem"].set("Draft")
        self.confirm.return_value = False
        self.app.dropdown_list.tree.selection_set(str(sage["ID"]))
        self.root.update()
        self.assertEqual(self.app.dropdown_list.tree.selection(), (str(blue["ID"]),))
        form.variables["FieldName"].set("FabricPattern")
        form.widgets["FieldName"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(form.variables["FieldName"].get(), "Color")
        self.assertEqual(form.variables["ListItem"].get(), "Draft")

    def test_history_identifies_selected_saved_fabric_and_formats_times(self):
        self.root.deiconify()
        first = self.add_piece(FabricName="First", Color="Red")
        piece_id = self.add_piece(FabricName="Second", Color="Blue")
        row = self.db.get_piece(piece_id)
        self.assertEqual(self.app.details.winfo_manager(), "")
        self.assertEqual(self.app.revision, row["Revision"])
        self.app.form.variables["FabricName"].set("Unsaved name")
        self.app.form.variables["Color"].set("Unsaved color")
        self.app.open_history()
        window = self.dialog()
        identity = next(child for child in window.winfo_children() if isinstance(child, ttk.Label)
                        and child.cget("text").startswith("Fabric ID:"))
        self.assertEqual(identity.cget("text"),
                         f"Fabric ID: {piece_id}   Fabric Name: Second   Color: Blue")
        self.root.update()
        tools = next(widget for widget in descendants(window)
                     if isinstance(widget, ttk.Button) and widget.cget("text") == "Filter").master
        self.assertLess(identity.winfo_y(), tools.winfo_y())
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        item = listing.tree.get_children()[0]
        self.assertRegex(listing.tree.set(item, "DateCreated"), r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
        listing.tree.selection_set(item)
        self.root.update()
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        self.assertNotIn(row["DateCreated"], text.get("1.0", "end"))
        self.assertIn(display_timestamp(row["DateCreated"]), text.get("1.0", "end"))
        window.destroy()
        self.app.list.tree.selection_set(str(first))
        self.root.update()
        self.app.open_history()
        identity = next(child for child in self.dialog().winfo_children() if isinstance(child, ttk.Label)
                        and child.cget("text").startswith("Fabric ID:"))
        self.assertEqual(identity.cget("text"), f"Fabric ID: {first}   Fabric Name: First   Color: Red")
        self.dialog().destroy()
        blank = self.add_piece(FabricName="No color")
        self.app.open_history()
        identity = next(child for child in self.dialog().winfo_children() if isinstance(child, ttk.Label)
                        and child.cget("text").startswith("Fabric ID:"))
        self.assertEqual(identity.cget("text"), f"Fabric ID: {blank}   Fabric Name: No color   Color: ")
        self.errors.assert_not_called()

    def test_tab_traversal_skips_headings_and_visits_controls_and_lists(self):
        self.root.deiconify()
        piece_id = self.add_piece()
        self.root.update()

        def verify_cycle(start):
            start.focus_force()
            self.root.update()
            visited = []
            while True:
                widget = self.root.focus_get()
                self.assertIsNotNone(widget)
                self.assertNotIsInstance(widget, (ttk.Label, tk.Canvas))
                self.assertNotIn(widget, visited)
                visited.append(widget)
                expected = widget.tk_focusNext()
                widget.event_generate("<Tab>")
                self.root.update()
                self.assertEqual(self.root.focus_get(), expected, str(widget))
                if expected == start:
                    break
                self.assertLess(len(visited), 200)
            for expected in reversed(visited):
                widget = self.root.focus_get()
                widget.event_generate("<Shift-Tab>")
                self.root.update()
                self.assertEqual(self.root.focus_get(), expected, str(widget))
            return visited

        for screen in self.app.screens:
            with self.subTest(screen=screen):
                self.app.show_screen(screen)
                self.root.update()
                visited = verify_cycle(self.app.nav.buttons["Screen Help"])
                if screen == "Fabric":
                    self.assertIn(self.app.list.tree, visited)
                    self.assertIn(self.app.form.widgets["Notes"], visited)
                    self.assertIn(self.app.form.widgets["FabricName"], visited)
                if screen == "Quilt Backs":
                    self.assertIn(self.app.back_stock.tree, visited)
        self.app.show_screen("Fabric")
        second = self.add_piece(FabricName="Second piece")
        self.app.list.tree.selection_set((str(piece_id), str(second)))
        self.root.update()
        visited = verify_cycle(self.app.nav.buttons["Screen Help"])
        self.assertIn(self.app.form.apply_checks["FabricName"], visited)
        self.app.list.tree.selection_set(str(piece_id))
        self.root.update()
        self.assertEqual(self.app.details.winfo_manager(), "")
        self.app.load_piece(piece_id)
        self.app.open_history()
        window = self.app.dialogs[-1]
        self.root.update()
        visited = verify_cycle(window.nav.buttons["Screen Help"])
        history_list = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        self.assertIn(history_list.tree, visited)
        history_filter = next(widget for widget in descendants(window)
                              if isinstance(widget, ttk.Button) and widget.cget("text") == "Filter")
        self.assertLess(visited.index(history_filter), visited.index(history_list.tree))
        window.destroy()
        self.app.open_filter()
        window = self.app.dialogs[-1]
        self.root.update()
        visited = verify_cycle(window.nav.buttons["Screen Help"])
        form = self.app.dialog_forms[window][0]
        self.assertIn(form.widgets["FabricName"], visited)
        window.destroy()
        self.errors.assert_not_called()

    def test_tab_and_shift_tab_leave_multiline_entries_without_inserting_text(self):
        self.root.deiconify()
        for screen, form, field in (
                ("Fabric", self.app.form, "Notes"),
                ("HelpText", self.app.help_form, "HoverText"),
                ("ErrorMessage", self.app.error_form, "ErrorText")):
            with self.subTest(screen=screen):
                self.app.show_screen(screen)
                widget = form.widgets[field]
                widget.focus_force()
                self.root.update()
                before = widget.get("1.0", "end-1c")
                next_widget = widget.tk_focusNext()
                widget.event_generate("<Tab>")
                self.root.update()
                self.assertEqual(self.root.focus_get(), next_widget)
                self.assertEqual(widget.get("1.0", "end-1c"), before)
                next_widget.event_generate("<Shift-Tab>")
                self.root.update()
                self.assertEqual(self.root.focus_get(), widget)
                self.assertEqual(widget.get("1.0", "end-1c"), before)

    def test_navigation_order_alignment_and_help_coverage_on_every_screen(self):
        self.root.deiconify()
        piece_id = self.add_piece()

        def verify(parent, nav, dialog=False):
            self.root.update()
            self.assertEqual(tuple(nav.buttons), ("Screen Help",) if dialog else NAVIGATION)
            buttons = list(nav.buttons.values())
            positions = [button.winfo_rootx() for button in buttons]
            self.assertEqual(positions, sorted(positions))
            right = buttons[-1].winfo_rootx() + buttons[-1].winfo_width()
            self.assertLessEqual(parent.winfo_rootx() + parent.winfo_width() - right, 20)
            self.assertLess(nav.winfo_y(), 10)
            for widget in descendants(parent):
                if isinstance(widget, (ttk.Button, ttk.Entry, tk.Text)):
                    self.assertTrue(hasattr(widget, "help_key"), str(widget))
                    pair = self.db.help_pair(*widget.help_key())
                    self.assertTrue(all(pair), str(widget))
                    self.assertTrue(widget.bind("<F1>"), str(widget))
                    if isinstance(widget, ttk.Button):
                        self.assertTrue(widget.bind("<Button-3>"), str(widget))
                if isinstance(widget, Form):
                    for field in widget.widgets.values():
                        self.assertTrue(all(self.db.help_pair(*field.help_key())))
                if isinstance(widget, RecordList):
                    screen = self.app.context(widget)
                    for name in widget.columns:
                        self.assertTrue(all(self.db.help_pair(screen, f"Column:{name}")))

        for screen in self.app.screens:
            self.app.show_screen(screen)
            verify(self.root, self.app.nav)
        self.app.show_screen("Fabric")
        for open_dialog in (self.app.open_filter, self.app.open_sort, self.app.open_sets,
                            lambda: (self.app.load_piece(piece_id), self.app.open_history()),
                            lambda: self.app.open_add_item(self.app.form, "Color"),
                            self.app.screen_help):
            open_dialog()
            window = self.app.dialogs[-1]
            verify(window, window.nav, dialog=True)
            window.destroy()
        for screen in ("DropDown", "HelpText", "ErrorMessage", "QuiltBlock", "Quilt Backs"):
            self.app.show_screen(screen)
            for label in ("Filter", "Sort", "Set Selection"):
                with self.subTest(screen=screen, dialog=label):
                    self.click(self.app.screens[screen], label)
                    window = self.app.dialogs[-1]
                    verify(window, window.nav, dialog=True)
                    window.destroy()
        self.app.open_back_fabric_selection()
        window = self.app.dialogs[-1]
        verify(window, window.nav, dialog=True)
        window.destroy()
        self.errors.assert_not_called()

    def test_missing_help_warns_without_blocking_and_database_errors_are_not_hidden(self):
        self.root.deiconify()
        self.root.update()
        button = self.app.add_button
        screen, key = button.help_key()
        with self.db.connection:
            self.db.connection.execute(
                "DELETE FROM HelpText WHERE TableName = ? AND FieldName = ?", (screen, key))
        with self.assertLogs(level="WARNING") as logs:
            button.tooltip.show()
            label = next(child for child in button.tooltip.window.winfo_children()
                         if isinstance(child, ttk.Label))
            self.assertIn("Warning: help is unavailable", label.cget("text"))
            button.tooltip.hide()
            button.focus_force()
            self.root.update()
            button.event_generate("<F1>")
            self.root.update()
            help_window = self.app.dialogs[-1]
            text = next(child for child in help_window.winfo_children() if isinstance(child, tk.Text))
            self.assertIn("Warning: help is unavailable", text.get("1.0", "end"))
            edit = next(w for w in descendants(help_window) if isinstance(w, ttk.Button) and w.cget("text") == "Edit")
            self.assertTrue(edit.instate(["disabled"]))
            help_window.destroy()
            self.assertEqual(len(logs.output), 1)
        self.app.form.assign(fabric(FabricName="After missing help"))
        button.invoke()
        self.root.update()
        self.assertEqual(self.db.get_piece(self.app.piece_id)["FabricName"], "After missing help")
        self.errors.assert_not_called()
        with patch.object(self.db, "help_pair", side_effect=sqlite3.OperationalError("database failure")):
            button.event_generate("<F1>")
            self.root.update()
        self.errors.assert_called_once()
        self.assertIn("database failure", self.errors.call_args.args[1])

    def test_modal_help_is_available_without_screen_navigation(self):
        piece_id = self.add_piece()
        self.app.form.variables["Notes"].set("Uncommitted fabric edit")
        self.app.open_filter()
        window = self.app.dialogs[-1]
        form = self.app.dialog_forms[window][0]
        form.variables["MinimumWidth"].set("invalid unfinished input")
        self.confirm.reset_mock()
        window.nav.buttons["Screen Help"].invoke()
        help_window = self.app.dialogs[-1]
        text = next(child for child in help_window.winfo_children() if isinstance(child, tk.Text))
        self.assertEqual(text.get("1.0", "end-1c"), self.db.help_pair("Filter", "ScreenHelp")[1])
        self.assertEqual(self.app.current, "Fabric")
        self.confirm.assert_not_called()
        help_window.destroy()
        self.assertEqual(self.root.grab_current(), window)
        self.assertEqual(set(window.nav.buttons), {"Screen Help"})
        window.destroy()
        self.root.update()
        self.assertIsNone(self.root.grab_current())
        self.assertEqual(self.app.dialogs, [])
        self.assertEqual(self.app.dialog_forms, {})
        self.assertEqual(self.app.current, "Fabric")
        self.assertEqual(self.app.form.values()["Notes"], "Uncommitted fabric edit")
        self.assertEqual(self.db.get_piece(piece_id)["Notes"], "")
        self.errors.assert_not_called()

    def test_edit_displayed_help_saves_tooltip_and_full_text_without_losing_work(self):
        self.app.form.variables["Notes"].set("Uncommitted fabric edit")
        self.app.open_filter()
        operation = self.app.dialogs[-1]
        self.app.dialog_forms[operation][0].variables["MinimumWidth"].set("unfinished")
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        hover = next(w for w in descendants(window) if isinstance(w, tk.Text) and w is not text)
        hover.delete("1.0", "end")
        hover.insert("1.0", "New tooltip")
        text.delete("1.0", "end")
        text.insert("1.0", "New detailed help")
        self.click(window, "Save")
        self.assertEqual(self.db.help_pair("Fabric", "Button:Add"), ("New tooltip", "New detailed help"))
        self.assertEqual(text.cget("state"), "disabled")
        self.assertEqual(text.get("1.0", "end-1c"), "New detailed help")
        self.click(window, "Close")
        self.assertEqual(self.root.grab_current(), operation)
        self.assertEqual(self.app.form.variables["Notes"].get(), "Uncommitted fabric edit")
        self.assertEqual(self.app.dialog_forms[operation][0].variables["MinimumWidth"].get(), "unfinished")
        operation.destroy()
        self.app.add_button.tooltip.show()
        self.assertEqual(self.app.add_button.tooltip.window.winfo_children()[0].cget("text"), "New tooltip")
        self.app.add_button.tooltip.hide()
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        self.assertEqual(text.get("1.0", "end-1c"), "New detailed help")
        window.destroy()
        self.errors.assert_not_called()

    def test_pasting_formatted_clipboard_in_screen_help_saves_rich_text(self):
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        rich_check = next(w for w in descendants(window)
                          if isinstance(w, ttk.Checkbutton) and w.cget("text") == "Rich Text")
        self.assertNotIn("selected", rich_check.state())
        with patch("quilting.richtext.clipboard_html", return_value="<p><strong>Pasted</strong></p>"), \
                patch.object(text, "clipboard_get", return_value="Pasted"):
            text.event_generate("<<Paste>>")
            self.root.update()
        self.assertIn("selected", rich_check.state())
        self.click(window, "Save")
        saved = self.db.help_record("Fabric", "Button:Add")
        self.assertEqual(saved["RichText"], 1)
        self.assertIn("<strong>Pasted</strong>", saved["FullText"])
        self.assertIn("Pasted", text.get("1.0", "end-1c"))
        pasted = text.search("Pasted", "1.0", "end")
        self.assertTrue(any(name.startswith("rich_font_bold_") for name in text.tag_names(pasted)))

    def test_screen_help_pastes_windows_html_clipboard_through_native_reader(self):
        source = (b"Version:1.0\r\nStartFragment:0000000000\r\nEndFragment:0000000000\r\n"
                  b"<html><body><!--StartFragment--><p class=MsoNormal>"
                  b"<b>Bold</b> <i>Italic</i></p><!--EndFragment--></body></html>")
        buffer = ctypes.create_string_buffer(source)
        user32, kernel32 = MagicMock(), MagicMock()
        user32.RegisterClipboardFormatW.return_value = 49152
        user32.IsClipboardFormatAvailable.return_value = 1
        user32.OpenClipboard.return_value = 1
        user32.GetClipboardData.return_value = 123
        kernel32.GlobalSize.return_value = len(buffer)
        kernel32.GlobalLock.return_value = ctypes.addressof(buffer)
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        with patch("quilting.richtext.sys.platform", "win32"), \
                patch("quilting.richtext.ctypes.WinDLL", side_effect=[user32, kernel32], create=True), \
                patch.object(text, "clipboard_get", return_value="Bold Italic"):
            text.event_generate("<<Paste>>")
            self.root.update()
        self.click(window, "Save")
        saved = self.db.help_record("Fabric", "Button:Add")
        self.assertEqual(saved["RichText"], 1)
        self.assertIn("<strong>Bold</strong>", saved["FullText"])
        self.assertIn("<em>Italic</em>", saved["FullText"])
        user32.CloseClipboard.assert_called_once_with()

    def test_word_paste_reflows_and_preserves_blank_lines_after_reopening_help(self):
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        text.delete("1.0", "end")
        paragraph = " ".join(["word"] * 80)
        source = (
            f"<p>{paragraph[:199]}\r\n{paragraph[200:]}</p>\r\n"
            "<p><o:p>&nbsp;</o:p></p>\r\n<p>Second<br>line</p>"
        )
        expected = f"{paragraph}\n\nSecond\nline"
        with patch("quilting.richtext.clipboard_html", return_value=source), \
                patch.object(text, "clipboard_get", return_value=expected):
            text.event_generate("<<Paste>>")
            self.root.update()
        self.assertEqual(text.get("1.0", "end-1c"), expected)
        self.click(window, "Save")
        self.assertEqual(text.get("1.0", "end-1c"), expected)
        self.click(window, "Close")
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        self.assertEqual(text.get("1.0", "end-1c"), expected)
        window.geometry("350x520")
        self.root.update()
        narrow_lines = text.count("1.0", "end-1c", "displaylines")[0]
        window.geometry("1000x520")
        self.root.update()
        wide_lines = text.count("1.0", "end-1c", "displaylines")[0]
        self.assertGreater(narrow_lines, wide_lines)
        self.assertEqual(text.get("1.0", "end-1c"), expected)

    def test_paste_restores_missing_blank_line_and_keeps_scrollbar_outside_text(self):
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        text.delete("1.0", "end")
        source = "<p><b>First line</b></p><p>Second line</p>"
        expected = "First line\n\nSecond line"
        with patch("quilting.richtext.clipboard_html", return_value=source), \
                patch.object(text, "clipboard_get", return_value="First line\r\n\r\nSecond line"):
            text.event_generate("<<Paste>>")
            self.root.update()
        self.assertEqual(text.get("1.0", "end-1c"), expected)
        self.assertTrue(any(tag.startswith("rich_font_bold_") for tag in text.tag_names("1.0")))
        self.click(window, "Save")
        self.assertEqual(text.get("1.0", "end-1c"), expected)
        self.click(window, "Close")
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        self.assertEqual(text.get("1.0", "end-1c"), expected)
        self.root.deiconify()
        self.root.update()
        scrollbar = next(child for child in descendants(window)
                         if isinstance(child, ttk.Scrollbar) and child.winfo_ismapped())
        text.configure(state="normal")
        text.delete("1.0", "end")
        text.insert("1.0", "word " * 100)
        text.configure(state="disabled")
        for width in (600, 1000):
            window.geometry(f"{width}x520")
            self.root.update()
            self.assertGreaterEqual(scrollbar.winfo_rootx(), text.winfo_rootx() + text.winfo_width())
            last_char = text.index("1.0 display lineend - 1 chars")
            x, _, char_width, _ = text.bbox(last_char)
            self.assertLessEqual(text.winfo_rootx() + x + char_width, scrollbar.winfo_rootx())

    def test_paste_warns_if_blank_lines_cannot_be_matched(self):
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        text.delete("1.0", "end")
        with patch("quilting.richtext.clipboard_html", return_value="<p>First</p><p>Different</p>"), \
                patch.object(text, "clipboard_get", return_value="First\n\nSecond"), \
                patch("quilting.richtext.messagebox.showwarning") as warning:
            text.event_generate("<<Paste>>")
            self.root.update()
        warning.assert_called_once()
        self.assertEqual(text.get("1.0", "end-1c"), "First\nDifferent")

    def test_paste_warns_when_plain_clipboard_text_is_unavailable(self):
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        text.delete("1.0", "end")
        with patch("quilting.richtext.clipboard_html", return_value="<p><b>First</b></p>"), \
                patch.object(text, "clipboard_get", side_effect=tk.TclError), \
                patch("quilting.richtext.messagebox.showwarning") as warning:
            text.event_generate("<<Paste>>")
            self.root.update()
        warning.assert_called_once()
        self.assertEqual(text.get("1.0", "end-1c"), "First")
        self.assertTrue(any(tag.startswith("rich_font_bold_") for tag in text.tag_names("1.0")))

    def test_screen_help_edit_buttons_remain_visible_when_window_is_resized(self):
        self.root.deiconify()
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        for width, height in ((800, 520), (520, 300)):
            window.geometry(f"{width}x{height}")
            self.root.update()
            for label in ("Save", "Cancel", "Close"):
                button = next(widget for widget in descendants(window)
                              if isinstance(widget, ttk.Button) and widget.cget("text") == label)
                self.assertTrue(button.winfo_ismapped(), label)
                self.assertGreaterEqual(button.winfo_rooty(), window.winfo_rooty(), label)
                self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                     window.winfo_rooty() + window.winfo_height(), label)

    def test_word_line_spacing_survives_paste_save_and_reopen(self):
        self.root.deiconify()
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        text.delete("1.0", "end")
        first = "First paragraph " + "words " * 25
        source = (
            f'<p class="MsoNormal" style="line-height:200%"><span '
            f'style="font-size:14.0pt;line-height:200%">{first}</span></p>'
            '<p class="MsoNormal" style="line-height:200%">Second.</p><p>Normal.</p>'
        )
        expected = first.strip() + "\nSecond.\nNormal."
        with patch("quilting.richtext.clipboard_html", return_value=source), \
                patch.object(text, "clipboard_get", return_value=expected):
            text.event_generate("<<Paste>>")
            self.root.update()
        self.assertEqual(text.get("1.0", "end-1c"), expected)
        text.insert("1.0", "Edited ")
        expected = "Edited " + expected
        self.click(window, "Save")
        self.assertIn('line-height:200%', self.db.help_record("Fabric", "Button:Add")["FullText"])
        self.click(window, "Close")
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        window.geometry("600x520")
        self.root.update()
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        self.assertEqual(text.get("1.0", "end-1c"), expected)
        spacing_tag = next(tag for tag in text.tag_names("1.0") if tag.startswith("rich_lineheight_200_"))
        line_height = tkfont.nametofont("TkTextFont", root=text).metrics("linespace")
        self.assertGreaterEqual(int(text.tag_cget(spacing_tag, "spacing2")), line_height)
        self.assertGreaterEqual(int(text.tag_cget(spacing_tag, "spacing3")), line_height)
        next_line = text.index("1.0 + 1 display lines")
        self.assertTrue(next_line.startswith("1."))
        self.assertGreaterEqual(text.bbox(next_line)[1] - text.bbox("1.0")[1], line_height * 1.8)
        self.assertTrue(any(tag.startswith("rich_lineheight_200_") for tag in text.tag_names("2.0")))
        self.assertFalse(any(tag.startswith("rich_lineheight_") for tag in text.tag_names("3.0")))

    def test_screen_help_rich_text_flag_can_be_changed_and_cancelled(self):
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        rich_check = next(w for w in descendants(window)
                          if isinstance(w, ttk.Checkbutton) and w.cget("text") == "Rich Text")
        rich_check.invoke()
        self.assertIn("selected", rich_check.state())
        self.click(window, "Cancel")
        self.confirm.assert_called_once()
        self.click(window, "Edit")
        self.assertNotIn("selected", rich_check.state())
        rich_check.invoke()
        self.click(window, "Save")
        self.assertEqual(self.db.help_record("Fabric", "Button:Add")["RichText"], 1)
        self.click(window, "Edit")
        self.assertIn("selected", rich_check.state())
        rich_check.invoke()
        self.click(window, "Save")
        self.assertEqual(self.db.help_record("Fabric", "Button:Add")["RichText"], 0)

    def test_screen_help_asks_before_plain_paste_in_rich_mode(self):
        self.app.show_help("Fabric", "Button:Add")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        rich_check = next(w for w in descendants(window)
                          if isinstance(w, ttk.Checkbutton) and w.cget("text") == "Rich Text")
        rich_check.invoke()
        before = text.get("1.0", "end-1c")
        self.confirm.return_value = False
        with patch("quilting.richtext.clipboard_html", return_value=None):
            text.event_generate("<<Paste>>")
            self.root.update()
        self.confirm.assert_called_once()
        self.assertEqual(text.get("1.0", "end-1c"), before)

    def test_help_editor_cancel_close_validation_and_conflicts(self):
        self.app.show_help("Fabric", "Notes")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        original = self.db.help_record("Fabric", "Notes")
        text.delete("1.0", "end")
        self.click(window, "Save")
        self.errors.assert_called_once()
        self.assertEqual(self.db.help_record("Fabric", "Notes"), original)
        text.insert("1.0", "Unsaved change")
        self.confirm.return_value = False
        self.click(window, "Close")
        self.assertTrue(window.winfo_exists())
        self.click(window, "Cancel")
        self.assertEqual(text.get("1.0", "end-1c"), "Unsaved change")
        self.confirm.return_value = True
        self.click(window, "Cancel")
        self.assertEqual(text.cget("state"), "disabled")
        self.assertEqual(self.db.help_record("Fabric", "Notes"), original)
        self.click(window, "Edit")
        text.delete("1.0", "end")
        text.insert("1.0", "Local edit")
        values = {field.name: original[field.name] for field in self.app.help_form.fields}
        values["FullText"] = "Changed elsewhere"
        self.db.save_help(original["ID"], values, original)
        self.errors.reset_mock()
        self.click(window, "Save")
        self.errors.assert_called_once()
        self.assertEqual(self.db.help_pair("Fabric", "Notes")[1], "Changed elsewhere")
        self.assertEqual(text.get("1.0", "end-1c"), "Local edit")
        self.click(window, "Cancel")
        self.click(window, "Edit")
        self.assertEqual(text.get("1.0", "end-1c"), "Changed elsewhere")
        text.delete("1.0", "end")
        text.insert("1.0", "Updated after conflict")
        self.click(window, "Save")
        self.assertEqual(self.db.help_pair("Fabric", "Notes")[1], "Updated after conflict")
        self.click(window, "Close")
        self.assertFalse(window.winfo_exists())

    def test_help_editor_window_close_and_escape_confirm_discard(self):
        self.root.deiconify()
        self.app.show_help("Fabric", "Notes")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        text.insert("end", " unsaved")
        self.confirm.return_value = False
        self.root.tk.call(window.protocol("WM_DELETE_WINDOW"))
        self.assertTrue(window.winfo_exists())
        text.focus_force()
        self.root.update()
        text.event_generate("<Escape>")
        self.root.update()
        self.assertTrue(window.winfo_exists())
        self.confirm.return_value = True
        text.event_generate("<Escape>")
        self.root.update()
        self.assertFalse(window.winfo_exists())
        self.errors.assert_not_called()

    def test_help_editor_preserves_automatic_notices(self):
        self.app.show_help("DropDown", "ScreenHelp")
        window = self.app.dialogs[-1]
        self.click(window, "Edit")
        text = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        text.delete("1.0", "end")
        text.insert("1.0", "My dropdown help.")
        self.click(window, "Save")
        self.assertEqual(self.db.help_record("DropDown", "ScreenHelp")["FullText"], "My dropdown help.")
        self.assertIn("Only supported lists appear here.", text.get("1.0", "end-1c"))
        window.destroy()
        self.errors.assert_not_called()

    def test_workflow_dialogs_keep_screen_help_but_no_screen_navigation(self):
        piece_id = self.add_piece()
        for open_dialog in (
                self.app.open_filter, self.app.open_sort, self.app.open_sets,
                lambda: self.app.open_add_item(self.app.form, "Color"),
                lambda: (self.app.load_piece(piece_id), self.app.open_history())):
            self.app.show_screen("Fabric")
            open_dialog()
            operation = self.app.dialogs[-1]
            self.assertEqual(set(operation.nav.buttons), {"Screen Help"})
            operation.nav.buttons["Screen Help"].invoke()
            help_window = self.app.dialogs[-1]
            self.assertEqual(set(help_window.nav.buttons), {"Screen Help"})
            help_window.destroy()
            operation.destroy()
            self.root.update()
            self.assertFalse(operation.winfo_exists())
            self.assertFalse(help_window.winfo_exists())
            self.assertIsNone(self.root.grab_current())
            self.assertEqual(self.app.current, "Fabric")
            self.assertFalse(self.db.connection.in_transaction)
        self.errors.assert_not_called()

    def test_dialog_opens_at_first_listing_top_left(self):
        self.root.deiconify()
        self.root.update_idletasks()
        listing = self.app.list
        self.assertTrue(listing.winfo_ismapped())
        self.app.open_filter()
        window = self.app.dialogs[-1]
        self.root.update()
        self.assertEqual((window.winfo_rootx(), window.winfo_rooty()),
                         (listing.winfo_rootx(), listing.winfo_rooty()))
        self.assertEqual(set(window.nav.buttons), {"Screen Help"})
        window.destroy()
        self.errors.assert_not_called()

    def test_help_editor_saves_multiline_text_updates_live_help_and_sorts(self):
        self.root.deiconify()
        self.app.show_screen("HelpText")
        row = next(row for row in self.app.help_rows
                   if (row["TableName"], row["FieldName"]) == ("Fabric", "Notes"))
        self.app.help_list.tree.selection_set(str(row["ID"]))
        self.root.update()
        full = self.app.help_form.widgets["FullText"]
        full.delete("1.0", "end")
        full.insert("1.0", "Custom fabric notes help.\nA second line.")
        self.app.help_form.variables["HoverText"].set("Custom tooltip")
        self.click(self.app.help_page, "Update")
        self.app.show_screen("Fabric")
        notes = self.app.form.widgets["Notes"]
        notes.tooltip.show()
        tip = notes.tooltip.window
        self.assertEqual(tip.winfo_children()[0].cget("text"), "Custom tooltip")
        self.assertIsNone(self.root.grab_current())
        notes.tooltip.hide()
        notes.focus_force()
        self.root.update()
        notes.event_generate("<F1>")
        self.root.update()
        help_window = self.app.dialogs[-1]
        help_text = next(child for child in help_window.winfo_children() if isinstance(child, tk.Text))
        self.assertEqual(help_text.get("1.0", "end-1c"), "Custom fabric notes help.\nA second line.")
        help_window.destroy()
        self.app.show_screen("HelpText")
        for _ in range(2):
            self.root.tk.call(self.app.help_list.tree.heading("TableName", "command"))
        self.assertEqual(self.db.load_sort("HelpTextSort"), (("TableName", "asc"), ("ID", "asc")))
        self.assertEqual(self.db.load_sort(), self.app.sort)
        self.errors.assert_not_called()

    def test_help_and_dropdown_drafts_cannot_survive_a_confirmed_screen_switch(self):
        self.app.show_screen("HelpText")
        first, second = self.app.help_list.tree.get_children()[:2]
        self.app.help_list.tree.selection_set(first)
        self.root.update()
        self.app.help_form.variables["FullText"].set("Uncommitted help")
        self.confirm.return_value = False
        self.app.help_list.tree.selection_set(second)
        self.root.update()
        self.assertEqual(self.app.help_list.tree.selection(), (first,))
        self.app.nav.buttons["DropDown"].invoke()
        self.assertEqual(self.app.current, "HelpText")
        self.confirm.return_value = True
        self.app.nav.buttons["DropDown"].invoke()
        self.assertEqual(self.app.help_form.values()["FullText"], "")
        self.app.dropdown_form.variables["ListItem"].set("Uncommitted choice")
        self.confirm.return_value = False
        self.app.nav.buttons["Fabric"].invoke()
        self.assertEqual(self.app.current, "DropDown")
        self.confirm.return_value = True
        self.app.nav.buttons["Fabric"].invoke()
        self.app.nav.buttons["DropDown"].invoke()
        self.assertEqual(self.app.dropdown_form.values()["ListItem"], "")
        self.assertNotIn("Uncommitted choice", self.db.dropdown_choices("FabricName"))
        self.errors.assert_not_called()

    def test_error_entry_add_update_delete_and_unsaved_navigation(self):
        self.app.show_screen("ErrorMessage")
        self.app.error_form.assign(error_values())
        self.click(self.app.error_page, "Add")
        message_id = self.app.error_id
        self.assertIsNotNone(message_id)
        self.app.error_form.variables["Description"].set("1. New fix\nSecond line.")
        self.click(self.app.error_page, "Update")
        self.assertEqual(self.db.get_error(message_id)["Description"], "1. New fix\nSecond line.")
        self.app.error_form.variables["LikelyCause"].set("Draft cause")
        self.confirm.return_value = False
        self.app.nav.buttons["Fabric"].invoke()
        self.assertEqual(self.app.current, "ErrorMessage")
        self.assertEqual(self.app.error_form.values()["LikelyCause"], "Draft cause")
        self.click(self.app.error_page, "Clear")
        self.assertEqual(self.app.error_id, message_id)
        self.confirm.return_value = True
        self.app.nav.buttons["Fabric"].invoke()
        self.assertEqual(self.app.error_form.values()["LikelyCause"], "")
        self.app.nav.buttons["ErrorMessage"].invoke()
        self.app.error_list.tree.selection_set(str(message_id))
        self.root.update()
        self.confirm.return_value = False
        self.click(self.app.error_page, "Delete")
        self.assertEqual(self.db.get_error(message_id)["ID"], message_id)
        self.confirm.return_value = True
        self.click(self.app.error_page, "Delete")
        with self.assertRaises(FieldError):
            self.db.get_error(message_id)
        self.assertIn("Error ID:", self.db.error_message(FieldError("Required", "ErrorText")))
        self.errors.assert_not_called()

    def test_error_filters_highlights_sets_sort_and_help_are_independent(self):
        first = self.db.save_error(error_values(ErrorText="100% cotton", Description="A"))
        second = self.db.save_error(error_values(ErrorText="100% cotton", Description="Z"))
        self.app.show_screen("ErrorMessage")
        buttons = [widget.cget("text") for widget in descendants(self.app.error_page)
                   if isinstance(widget, ttk.Button)]
        start = buttons.index("Select Highlighted")
        self.assertEqual(buttons[start:start + 6], [
            "Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh"])
        self.click(self.app.error_page, "Filter")
        window = self.app.dialogs[-1]
        self.assertTrue(all(self.db.help_pair("Error Filter", "ScreenHelp")))
        self.app.dialog_forms[window][0].variables["ErrorText"].set("100% COTTON")
        self.click(window, "Apply")
        self.assertEqual(self.app.error_list.tree.get_children(), (str(first), str(second)))
        self.click(self.app.error_page, "Sort")
        window = self.app.dialogs[-1]
        self.assertTrue(all(self.db.help_pair("Error Sort", "ScreenHelp")))
        form = self.app.dialog_forms[window][0]
        form.defaults()
        form.variables["SortField1"].set("Description")
        form.variables["Direction1"].set("desc")
        self.click(window, "Apply")
        self.assertEqual(self.app.error_list.tree.get_children(), (str(second), str(first)))
        self.assertEqual(self.db.load_sort("ErrorMessageSort"), (("Description", "desc"), ("ID", "asc")))
        self.assertEqual(self.db.load_sort(), self.app.sort)
        self.click(self.app.error_page, "Set Selection")
        window = self.app.dialogs[-1]
        self.assertTrue(all(self.db.help_pair("Error Set", "ScreenHelp")))
        form = self.app.dialog_forms[window][0]
        form.variables["SetName"].set("Cotton errors")
        self.click(window, "Save Current")
        self.app.error_list.tree.selection_set(str(second))
        self.root.update()
        self.click(self.app.error_page, "Select Highlighted")
        self.assertEqual(self.app.error_list.tree.get_children(), (str(second),))
        self.click(self.app.error_page, "Reset Selection")
        self.click(self.app.error_page, "Set Selection")
        window = self.app.dialogs[-1]
        form = self.app.dialog_forms[window][0]
        form.variables["SavedSet"].set(form.widgets["SavedSet"].cget("values")[1])
        self.click(window, "Apply Saved")
        self.assertEqual(self.app.error_list.tree.get_children(), (str(second), str(first)))
        self.assertEqual(self.db.sets(), [])
        self.assertTrue(all(not value for value in self.app.error_filters.values()))
        self.errors.assert_not_called()

    def test_error_validation_and_canceled_highlight_preserve_form_and_list(self):
        self.app.show_screen("ErrorMessage")
        self.app.error_form.assign(error_values(Description=" "))
        self.click(self.app.error_page, "Add")
        self.errors.assert_called_once()
        self.errors.reset_mock()
        self.app.clear_error()
        first, second = self.app.error_list.tree.get_children()[:2]
        self.app.error_list.tree.selection_set(first)
        self.root.update()
        self.app.error_form.variables["Description"].set("Draft fix")
        self.confirm.return_value = False
        self.app.error_list.tree.selection_set(second)
        self.root.update()
        self.assertEqual(self.app.error_list.tree.selection(), (first,))
        self.assertEqual(self.app.error_form.values()["Description"], "Draft fix")
        self.app.open_filter()
        window = self.app.dialogs[-1]
        window.nav.buttons["Screen Help"].invoke()
        help_window = self.app.dialogs[-1]
        help_window.destroy()
        self.assertEqual(self.root.grab_current(), window)
        self.assertEqual(set(window.nav.buttons), {"Screen Help"})
        self.confirm.return_value = True
        window.destroy()
        self.assertFalse(window.winfo_exists())
        self.assertEqual(self.app.error_form.values()["Description"], "Draft fix")
        self.assertIsNone(self.root.grab_current())
        self.errors.assert_not_called()

    def test_print_snapshots_all_displayed_rows_in_current_order_and_escapes_text(self):
        first = self.db.save_error(error_values(ErrorText="<script>bad()</script> & \"quote\"",
                                                Description="1. Example fix\nMore details"))
        second = self.db.save_error(error_values(ErrorText="Second", Description="Saved fix"))
        self.db.save_error(error_values(ErrorText="Not listed"))
        self.app.show_screen("ErrorMessage")
        self.app.error_selected_ids = [first, second]
        self.app.error_sort = (("ID", "desc"),)
        self.app.refresh_errors()
        self.app.error_list.tree.selection_set(str(first))
        self.root.update()
        self.app.error_form.variables["Description"].set("Uncommitted fix")
        self.db.save_error(error_values(ErrorText="Second", Description="Changed in database"),
                           second, error_values(ErrorText="Second", Description="Saved fix"))
        path = Path(self.temp.name) / "report.html"
        with patch("quilting.ui.filedialog.asksaveasfilename", return_value=str(path)), \
                patch("quilting.ui.webbrowser.open", return_value=True) as browser:
            self.app.print_errors()
        browser.assert_called_once_with(path.as_uri())
        report = path.read_text()
        parsed = ReportCells()
        parsed.feed(report)
        self.assertEqual(parsed.cells, [
            str(second), "Second", "1. Example cause", "Saved fix",
            str(first), '<script>bad()</script> & "quote"', "1. Example cause", "1. Example fix\nMore details",
        ])
        self.assertNotIn("<script>bad()", report)
        self.assertNotIn("Uncommitted fix", report)
        self.assertNotIn("Not listed", report)
        self.assertIn('window.print()', report)
        self.errors.assert_not_called()

    def test_print_empty_cancel_existing_file_and_browser_failure(self):
        self.app.show_screen("ErrorMessage")
        self.app.error_selected_ids = []
        self.app.refresh_errors()
        path = Path(self.temp.name) / "empty.html"
        path.write_text("Original file")
        with patch("quilting.ui.filedialog.asksaveasfilename", return_value=""), \
                patch("quilting.ui.webbrowser.open") as browser:
            self.app.print_errors()
            browser.assert_not_called()
        self.assertEqual(path.read_text(), "Original file")
        with patch("quilting.ui.filedialog.asksaveasfilename", return_value=str(path)), \
                patch("quilting.ui.webbrowser.open", return_value=False):
            self.click(self.app.error_page, "Print")
        self.errors.assert_called_once()
        self.assertIn("Open", self.errors.call_args.args[1])
        report = path.read_text()
        parsed = ReportCells()
        parsed.feed(report)
        self.assertEqual(parsed.cells, [])
        self.assertIn("<th>Error Text</th>", report)
        path.write_text("Replace this report")
        with patch("quilting.ui.filedialog.asksaveasfilename", return_value=str(path)) as save, \
                patch("quilting.ui.webbrowser.open") as browser:
            self.app.print_errors()
            browser.assert_called_once_with(path.as_uri())
        self.assertTrue(save.call_args.kwargs["confirmoverwrite"])
        self.assertEqual(path.read_text(), report)


    def test_dropdown_show_everything_maintains_actual_scope_and_all_rows(self):
        blue, _ = self.db.save_dropdown("FabricPiece", "Color", "Blue", 0, 1)
        amber, _ = self.db.save_dropdown("FabricPiece", "FabricPattern", "Amber", 0, 0)
        self.app.show_screen("DropDown")
        form = self.app.dropdown_form
        form.variables["TableName"].set(ALL_DROPDOWN_SCOPE[0])
        form.widgets["TableName"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(form.variables["FieldName"].get(), "")
        self.assertEqual(str(form.widgets["FieldName"].cget("state")), "disabled")
        listed = self.app.dropdown_list.tree.get_children()
        self.assertEqual(set(map(int, listed)), {
            row["ID"] for row in self.db.connection.execute("SELECT ID FROM Dropdown")
        })
        self.assertIn(str(amber), listed)

        self.app.dropdown_list.tree.selection_set(str(blue))
        self.root.update()
        form.variables["ListItem"].set("Blue updated")
        self.click(self.app.dropdown_page, "Update")
        self.assertEqual(self.db.get_dropdown(blue)["ListItem"], "Blue updated")
        self.assertEqual(form.variables["TableName"].get(), ALL_DROPDOWN_SCOPE[0])

        self.click(self.app.dropdown_page, "Filter")
        filter_form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        filter_form.variables["ListItem"].set("Amber")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertEqual(self.app.dropdown_list.tree.get_children(), (str(amber),))
        self.click(self.app.dropdown_page, "Set Selection")
        set_form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        set_form.variables["SetName"].set("Inactive")
        self.click(self.app.dialogs[-1], "Save Current")
        saved = self.db.sets("DropDown", ALL_DROPDOWN_SCOPE)[0]
        self.assertEqual(self.db.set_members(saved["ID"], "DropDown", ALL_DROPDOWN_SCOPE), [amber])
        self.click(self.app.dropdown_page, "Reset Selection")
        self.click(self.app.dropdown_page, "Set Selection")
        set_form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        set_form.variables["SavedSet"].set(set_form.widgets["SavedSet"].cget("values")[1])
        self.click(self.app.dialogs[-1], "Apply Saved")
        self.assertEqual(self.app.dropdown_list.tree.get_children(), (str(amber),))
        self.app.dropdown_list.tree.selection_set(str(amber))
        self.root.update()
        self.click(self.app.dropdown_page, "Delete")
        self.assertEqual(self.db.set_members(saved["ID"], "DropDown", ALL_DROPDOWN_SCOPE), [])

        self.click(self.app.dropdown_page, "Add")
        self.errors.assert_called_once()
        self.assertIn("Choose a specific table and field", self.errors.call_args.args[1])
        form.variables["TableName"].set("FabricPiece")
        form.widgets["TableName"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(str(form.widgets["FieldName"].cget("state")), "readonly")
        self.assertIn(form.variables["FieldName"].get(), self.app.dropdown_owner_fields["FabricPiece"])

    def test_dropdown_show_everything_preserves_default_and_sort_scopes(self):
        red, _ = self.db.save_dropdown("FabricPiece", "Color", "Red", 1, 1)
        blue, _ = self.db.save_dropdown("FabricPiece", "Color", "Blue", 0, 1)
        pattern, _ = self.db.save_dropdown("FabricPiece", "FabricPattern", "Floral", 1, 1)
        self.db.save_sort((("ListItem", "desc"),), "DropDownSort")
        self.app.show_screen("DropDown")
        form = self.app.dropdown_form
        form.variables["TableName"].set(ALL_DROPDOWN_SCOPE[0])
        form.widgets["TableName"].event_generate("<<ComboboxSelected>>")
        self.root.update()

        self.app.dropdown_list.tree.selection_set(str(blue))
        self.root.update()
        form.variables["Def"].set("Set Default")
        self.default_confirm.return_value = True
        self.click(self.app.dropdown_page, "Update")
        self.default_confirm.assert_called_once()
        self.assertEqual((self.db.get_dropdown(red)["Def"], self.db.get_dropdown(blue)["Def"],
                          self.db.get_dropdown(pattern)["Def"]), (0, 1, 1))

        protected = next(row for row in self.db.dropdown_rows("Status") if row["ListItem"] == "Retired")
        self.app.dropdown_list.tree.selection_set(str(protected["ID"]))
        self.root.update()
        form.variables["Def"].set("Set Default")
        self.confirm.return_value = False
        self.click(self.app.dropdown_page, "Update")
        self.assertEqual(self.db.get_dropdown(protected["ID"])["Def"], 0)
        self.confirm.return_value = True
        form.variables["Def"].set("Ignore for Update")

        self.click(self.app.dropdown_page, "Sort")
        sort_form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        self.assertEqual(sort_form.variables["SortField1"].get(), "Table Name")
        self.assertEqual(sort_form.variables["SortField2"].get(), "Def")
        self.assertEqual(sort_form.variables["Direction2"].get(), "desc")
        sort_form.defaults()
        sort_form.variables["SortField1"].set("ID")
        sort_form.variables["Direction1"].set("desc")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertEqual(self.db.load_sort("DropDownAllSort"), (("ID", "desc"),))
        self.assertEqual(self.db.load_sort("DropDownSort"), (("ListItem", "desc"), ("ID", "asc")))
        self.errors.assert_not_called()

    def test_dropdown_list_controls_filter_sort_and_scope_saved_sets(self):
        self.app.show_screen("DropDown")
        labels = [widget.cget("text") for widget in descendants(self.app.dropdown_page)
                  if isinstance(widget, ttk.Button)]
        start = labels.index("Select Highlighted")
        self.assertEqual(labels[start:start + 6], [
            "Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh",
        ])
        self.app.dropdown_form.variables["FieldName"].set("Color")
        self.db.add_dropdown_item("Color", "Blue")
        self.db.add_dropdown_item("Color", "Sage")
        sage = next(row["ID"] for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Sage")
        self.app.refresh_dropdowns()
        self.click(self.app.dropdown_page, "Filter")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["ListItem"].set("sa")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertEqual(self.app.dropdown_list.tree.get_children(), (str(sage),))
        self.click(self.app.dropdown_page, "Refresh")
        self.assertEqual(self.app.dropdown_list.tree.get_children(), (str(sage),))
        self.click(self.app.dropdown_page, "Set Selection")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SetName"].set("Sage choices")
        self.click(self.app.dialogs[-1], "Save Current")
        self.click(self.app.dropdown_page, "Reset Selection")
        self.app.dropdown_list.tree.selection_set(str(sage))
        self.click(self.app.dropdown_page, "Select Highlighted")
        self.assertEqual(self.app.dropdown_list.tree.get_children(), (str(sage),))
        self.click(self.app.dropdown_page, "Reset Selection")
        self.click(self.app.dropdown_page, "Sort")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.defaults()
        form.variables["SortField1"].set("List Item")
        form.variables["Direction1"].set("desc")
        self.click(self.app.dialogs[-1], "Apply")
        names = [self.app.dropdown_list.tree.item(item, "values")[3]
                 for item in self.app.dropdown_list.tree.get_children()]
        self.assertEqual(names, sorted(names, reverse=True))
        self.click(self.app.dropdown_page, "Set Selection")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SavedSet"].set(form.widgets["SavedSet"].cget("values")[1])
        self.click(self.app.dialogs[-1], "Apply Saved")
        self.assertEqual(self.app.dropdown_list.tree.get_children(), (str(sage),))
        self.assertEqual(self.db.sets("DropDown", "FabricPattern"), [])
        self.errors.assert_not_called()

    def test_quilt_back_plan_preview_cut_confirmation_and_inventory_adjustment(self):
        source_ids = [
            self.db.save_piece(fabric(
                FabricName="Red backing", Color="Red", UsableWidth="42",
                UsableLength="60", GrainDirection="Along Width",
            ))
            for index in range(2)
        ]
        self.app.show_screen("Quilt Backs")
        self.app.back_form.assign({
            "BackName": "Guest back",
            "QuiltWidth": "50",
            "QuiltLength": "50",
            "Margin": "0",
            "SideMargin": "0",
            "SeamAllowance": "1",
        })
        self.app.back_stock.tree.selection_set(str(source_ids[0]))
        self.app.set_back_palette()
        palette = self.app.dialogs[-1]
        self.assertTrue(any(f"Red backing ({source_ids[0]})" in widget.cget("text")
                            for widget in descendants(palette) if isinstance(widget, ttk.Label)))
        for widget in descendants(palette):
            if isinstance(widget, (ttk.Button, ttk.Combobox)):
                self.assertTrue(all(self.db.help_pair(*widget.help_key())), str(widget))
        palette.destroy()
        self.app.back_stock.tree.selection_set(tuple(map(str, source_ids)))
        self.app.back_palette[source_ids[0]] = "Teal"
        self.app.generate_back_plans()
        self.assertTrue(self.app.back_layouts)
        self.assertEqual(self.app.back_selected_layout.panels[0].palette_color, "Teal")
        self.app.preview_back()
        preview = self.dialog()
        self.assertTrue(any(isinstance(widget, tk.Canvas) for widget in descendants(preview)))
        preview_text = next(widget for widget in descendants(preview) if isinstance(widget, tk.Text))
        self.assertEqual(preview_text.cget("wrap"), "word")
        self.assertEqual(preview_text.cget("state"), "disabled")
        self.assertTrue(any(widget.cget("text") == "Layout Plan 1" for widget in descendants(preview)
                            if isinstance(widget, ttk.Label)))
        lines = preview_text.get("1.0", "end-1c").splitlines()
        self.assertEqual(len(lines), len(self.app.back_selected_layout.panels))
        for piece_id in source_ids:
            self.assertIn(f"Red backing ({piece_id})", "\n".join(lines))
        for line in lines:
            self.assertIn("Fabric L 60 × W 42 in; Remnant L 60 × W 16 in", line)
        for widget in descendants(preview):
            if isinstance(widget, ttk.Button):
                self.assertTrue(all(self.db.help_pair(*widget.help_key())), str(widget))
        back_id = self.app.save_back_draft()
        back_id = int(back_id) if back_id else int(self.app.back_selected_id)
        self.assertEqual(self.db.get_quilt_back(back_id)["Status"], "Draft")
        self.assertTrue(all(self.db.get_piece(piece_id)["Status"] == "Available"
                            for piece_id in source_ids))
        report_path = Path(self.temp.name) / "back.html"
        report_path.write_text("Old back plan")
        with patch("quilting.ui.filedialog.asksaveasfilename", return_value=str(report_path)) as save, \
                patch("quilting.ui.webbrowser.open", return_value=True):
            self.app.print_back_plan()
        self.assertTrue(save.call_args.kwargs["confirmoverwrite"])
        report = report_path.read_text(encoding="utf-8")
        self.assertIn("<svg", report)
        self.assertIn("Inventory fabric", report)
        self.assertIn("Teal", report)
        for piece_id in source_ids:
            self.assertIn(f"Red backing ({piece_id})", report)
        self.assertIn("verify rounded cuts fit without overlap", report)
        self.assertIn("check allocations before cutting", report)
        self.app.open_back_cut()
        dialog_window = next(iter(self.app.dialog_forms))
        cut_text = " ".join(widget.cget("text") for widget in descendants(dialog_window)
                            if isinstance(widget, ttk.Label))
        for piece_id in source_ids:
            self.assertIn(f"Red backing ({piece_id})", cut_text)
        self.assertTrue(any("verify rounded cuts fit without overlap" in widget.cget("text")
                            for widget in descendants(dialog_window) if isinstance(widget, ttk.Label)))
        form = self.app.dialog_forms[dialog_window][0]
        for piece_id in source_ids:
            self.assertEqual(form.labels[f"RemainingWidth{piece_id}"].cget("text"),
                             f"Remaining Width {piece_id} (in)")
            self.assertEqual(form.labels[f"RemainingLength{piece_id}"].cget("text"),
                             f"Remaining Length {piece_id} (in)")
            self.assertEqual(form.variables[f"RemainingWidth{piece_id}"].get(), "16")
            self.assertEqual(form.variables[f"RemainingLength{piece_id}"].get(), "60")
        for widget in descendants(dialog_window):
            if isinstance(widget, (ttk.Button, ttk.Entry)):
                self.assertTrue(all(self.db.help_pair(*widget.help_key())), str(widget))
        first_source, second_source = source_ids
        form.variables[f"RemainingWidth{first_source}"].set("5")
        form.variables[f"RemainingLength{first_source}"].set("10")
        self.confirm.return_value = False
        self.app.commit_back_cut(dialog_window, form, {source_id: {} for source_id in source_ids})
        self.assertEqual(self.db.get_quilt_back(back_id)["Status"], "Draft")
        self.assertTrue(dialog_window.winfo_exists())
        self.confirm.return_value = True
        self.app.commit_back_cut(
            dialog_window, form, {source_id: {} for source_id in source_ids},
        )
        self.assertEqual(self.db.get_quilt_back(back_id)["Status"], "Cut")
        self.assertTrue(all(self.db.get_piece(piece_id)["Status"] == "Retired"
                            for piece_id in source_ids))
        remnant_id = self.db.connection.execute(
            "SELECT RemnantPieceID FROM QuiltBackCutSource WHERE QuiltBackID = ? AND FabricPieceID = ?",
            (back_id, second_source),
        ).fetchone()[0]
        self.assertEqual((self.db.get_piece(remnant_id)["UsableWidth"],
                          self.db.get_piece(remnant_id)["UsableLength"]), (16_000_000, 60_000_000))
        self.app.mark_back_assembled()
        self.assertEqual(self.db.get_quilt_back(back_id)["Status"], "Assembled")
        self.errors.assert_not_called()

    def test_quilt_back_preview_and_remnant_defaults_use_saved_source_snapshot(self):
        source_id = self.add_piece(FabricName="Long backing", UsableWidth="42.123456", UsableLength="220.01")
        self.app.show_screen("Quilt Backs")
        self.app.back_form.assign({
            "BackName": "Snapshot", "QuiltWidth": "50", "QuiltLength": "100",
            "Margin": "0", "SideMargin": "0", "SeamAllowance": "1",
        })
        self.app.generate_back_plans()
        self.assertEqual(len(self.app.back_selected_layout.panels), 2)
        self.app.preview_back()
        window = self.app.dialogs[-1]
        text = next(widget for widget in descendants(window) if isinstance(widget, tk.Text))
        lines = text.get("1.0", "end-1c").splitlines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertIn(f"Long backing ({source_id})", line)
            self.assertIn("Fabric L 220.01 × W 42.123456 in; Remnant L 220.01 × W 16.123456 in", line)
        window.destroy()
        self.app.save_back_draft()
        back_id = self.app.back_selected_id
        old_source = self.db.get_piece(source_id)
        self.db.save_piece(fabric(FabricName="Changed", UsableWidth="45", UsableLength="240"),
                           source_id, old_source["Revision"])
        self.app.preview_back()
        window = self.app.dialogs[-1]
        self.assertTrue(any(widget.cget("text") == "Layout Plan Not saved"
                            for widget in descendants(window) if isinstance(widget, ttk.Label)))
        text = next(widget for widget in descendants(window) if isinstance(widget, tk.Text))
        self.assertIn("Fabric L 220.01 × W 42.123456 in; Remnant L 220.01 × W 16.123456 in",
                      text.get("1.0", "end-1c"))
        window.destroy()
        self.app.open_back_cut()
        window = self.app.dialogs[-1]
        form = self.app.dialog_forms[window][0]
        self.assertEqual(form.variables[f"RemainingWidth{source_id}"].get(), "16.123456")
        self.assertEqual(form.variables[f"RemainingLength{source_id}"].get(), "220.01")
        with self.assertRaises(FieldError):
            self.app.commit_back_cut(window, form, {source_id: {}})
        self.assertEqual(self.db.get_quilt_back(back_id)["Status"], "Draft")
        self.assertEqual(self.db.get_piece(source_id)["Status"], "Available")
        window.destroy()
        self.errors.assert_not_called()

    def test_many_back_sources_keep_cut_entries_scrollable_and_keyboard_accessible(self):
        source_ids = [self.db.save_piece(fabric(
            FabricName=f"Source {index}", UsableWidth="5", UsableLength="50",
        )) for index in range(12)]
        self.root.deiconify()
        self.app.show_screen("Quilt Backs")
        self.app.back_form.assign({
            "BackName": "Many sources", "QuiltWidth": "60", "QuiltLength": "50",
            "Margin": "0", "SideMargin": "0", "SeamAllowance": "0",
        })
        self.app.generate_back_plans()
        self.assertEqual(len(self.app.back_selected_layout.panels), 12)
        self.assertGreater(len(self.app.back_layouts), 1)
        self.app.back_candidates.tree.selection_set("2")
        self.root.update()
        self.app.preview_back()
        preview = self.app.dialogs[-1]
        preview.geometry("800x600")
        self.root.update()
        canvas = next(widget for widget in descendants(preview) if isinstance(widget, tk.Canvas))
        legend = next(widget for widget in descendants(preview) if isinstance(widget, tk.Text))
        self.assertTrue(any(widget.cget("text") == "Layout Plan 2"
                            for widget in descendants(preview) if isinstance(widget, ttk.Label)))
        self.assertGreaterEqual(legend.winfo_rootx(), canvas.winfo_rootx() + canvas.winfo_width())
        self.assertLessEqual(legend.winfo_rootx() + legend.winfo_width(),
                             preview.winfo_rootx() + preview.winfo_width())
        self.assertEqual(len(legend.get("1.0", "end-1c").splitlines()), 12)
        self.assertGreater(len(canvas.find_all()), 0)
        legend.focus_force()
        self.root.update()
        self.assertEqual(self.root.focus_get(), legend)
        legend.event_generate("<Tab>")
        self.root.update()
        self.assertNotEqual(self.root.focus_get(), legend)
        for label in ("Print Plan", "Close"):
            button = next(widget for widget in descendants(preview)
                          if isinstance(widget, ttk.Button) and widget.cget("text") == label)
            self.assertTrue(button.winfo_ismapped())
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                 preview.winfo_rooty() + preview.winfo_height())
        preview.destroy()
        self.app.save_back_draft()
        self.app.open_back_cut()
        window = self.app.dialogs[-1]
        form = self.app.dialog_forms[window][0]
        self.root.update()
        field = form.widgets[f"RemainingLength{source_ids[-1]}"]
        field.focus_force()
        self.root.update()
        canvas = next(widget for widget in descendants(window) if isinstance(widget, tk.Canvas))
        self.assertGreater(canvas.yview()[0], 0)
        self.assertGreaterEqual(field.winfo_rooty(), canvas.winfo_rooty())
        self.assertLessEqual(field.winfo_rooty() + field.winfo_height(),
                             canvas.winfo_rooty() + canvas.winfo_height())
        confirm = next(widget for widget in descendants(window)
                       if isinstance(widget, ttk.Button) and widget.cget("text") == "Confirm Cuts")
        self.assertTrue(confirm.winfo_ismapped())
        window.destroy()
        self.errors.assert_not_called()

    def test_consumed_source_has_blank_remnant_defaults(self):
        source_id = self.add_piece(UsableWidth="40", UsableLength="40")
        self.app.show_screen("Quilt Backs")
        self.app.back_form.assign({
            "BackName": "Consumed", "QuiltWidth": "40", "QuiltLength": "40",
            "Margin": "0", "SideMargin": "0", "SeamAllowance": "0",
        })
        self.app.generate_back_plans()
        self.app.preview_back()
        window = self.app.dialogs[-1]
        text = next(widget for widget in descendants(window) if isinstance(widget, tk.Text))
        self.assertIn("Remnant none", text.get("1.0", "end-1c"))
        window.destroy()
        self.app.save_back_draft()
        self.app.open_back_cut()
        window = self.app.dialogs[-1]
        form = self.app.dialog_forms[window][0]
        self.assertEqual(form.variables[f"RemainingWidth{source_id}"].get(), "")
        self.assertEqual(form.variables[f"RemainingLength{source_id}"].get(), "")
        window.destroy()
        self.errors.assert_not_called()

    def test_helptext_list_controls_filter_sort_and_named_selection(self):
        self.app.show_screen("HelpText")
        labels = [widget.cget("text") for widget in descendants(self.app.help_page)
                  if isinstance(widget, ttk.Button)]
        start = labels.index("Select Highlighted")
        self.assertEqual(labels[start:start + 6], [
            "Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh",
        ])
        self.click(self.app.help_page, "Filter")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["TableName"].set("History")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertTrue(self.app.help_rows)
        self.assertTrue(all("history" in row["TableName"].lower() for row in self.app.help_rows))
        self.click(self.app.help_page, "Refresh")
        self.assertTrue(all("history" in row["TableName"].lower() for row in self.app.help_rows))
        first = self.app.help_rows[0]["ID"]
        self.click(self.app.help_page, "Set Selection")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SetName"].set("History help")
        self.click(self.app.dialogs[-1], "Save Current")
        self.click(self.app.help_page, "Reset Selection")
        self.app.help_list.tree.selection_set(str(first))
        self.click(self.app.help_page, "Select Highlighted")
        self.assertEqual(self.app.help_list.tree.get_children(), (str(first),))
        self.click(self.app.help_page, "Reset Selection")
        self.click(self.app.help_page, "Sort")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SortField1"].set("Table Name")
        form.variables["Direction1"].set("desc")
        self.click(self.app.dialogs[-1], "Apply")
        tables = [row["TableName"] for row in self.app.help_rows]
        self.assertEqual(tables, sorted(tables, key=str.casefold, reverse=True))
        self.errors.assert_not_called()

    def test_history_list_controls_are_scoped_to_the_current_piece(self):
        piece_id = self.add_piece()
        self.app.form.variables["Notes"].set("updated history value")
        self.app.update()
        self.app.open_history()
        window = self.app.dialogs[-1]
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        labels = [widget.cget("text") for widget in descendants(window)
                  if isinstance(widget, ttk.Button)]
        start = labels.index("Select Highlighted")
        self.assertEqual(labels[start:start + 6], [
            "Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh",
        ])
        self.click(window, "Filter")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["Action"].set("Updated")
        self.click(self.app.dialogs[-1], "Apply")
        self.assertEqual(len(listing.tree.get_children()), 1)
        self.click(window, "Refresh")
        self.assertEqual(len(listing.tree.get_children()), 1)
        updated_id = listing.tree.get_children()[0]
        self.click(window, "Set Selection")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SetName"].set("Updated only")
        self.click(self.app.dialogs[-1], "Save Current")
        self.click(window, "Reset Selection")
        self.assertEqual(len(listing.tree.get_children()), 2)
        listing.tree.selection_set(updated_id)
        self.click(window, "Select Highlighted")
        self.assertEqual(listing.tree.get_children(), (updated_id,))
        self.click(window, "Reset Selection")
        self.click(window, "Set Selection")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SavedSet"].set(form.widgets["SavedSet"].cget("values")[1])
        self.click(self.app.dialogs[-1], "Apply Saved")
        self.assertEqual(listing.tree.get_children(), (updated_id,))
        self.assertEqual(self.db.sets("History", piece_id)[0]["SetName"], "Updated only")
        other_piece = self.db.save_piece(fabric(FabricName="Other piece"))
        self.assertEqual(self.db.sets("History", other_piece), [])
        self.errors.assert_not_called()

    def test_dropdown_screen_shows_protection_and_limits_supported_keys(self):
        self.app.show_screen("DropDown")
        self.select_dropdown_table()
        self.assertEqual(tuple(field.name for field in self.app.dropdown_form.fields),
                         ("TableName", "FieldName", "ListItem", "Def", "Use"))
        self.app.dropdown_form.variables["FieldName"].set("Color")
        self.app.dropdown_form.widgets["FieldName"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.app.dropdown_form.variables["ListItem"].set("Blue")
        self.app.dropdown_form.variables["Def"].set("Clear Default")
        self.app.dropdown_form.variables["Use"].set("Set Use")
        self.click(self.app.dropdown_page, "Add")
        row = next(row for row in self.db.dropdown_rows("Color") if row["ListItem"] == "Blue")
        self.assertEqual((row["TableName"], row["FieldName"], row["ListItem"]),
                         ("FabricPiece", "Color", "Blue"))
        self.assertEqual(row["UserModified"], 1)
        self.assertEqual(self.app.dropdown_list.tree.item(str(row["ID"]), "values")[1:4],
                         ("FabricPiece", "Color", "Blue"))
        protected = next(row for row in self.db.dropdown_rows("Status", table_name="FabricPiece")
                         if row["ListItem"] == "Available")
        self.assertEqual(protected["UserModified"], 0)
        with self.assertRaises(FieldError):
            self.db.add_dropdown_choice("HelpText", "Update", "Apply help changes")
        expected_width = tkfont.nametofont("TkDefaultFont").measure("0" * 5) + 10
        for name in ("Def", "Use"):
            self.assertEqual(self.app.dropdown_list.tree.column(name, "width"), expected_width)
        for name in DROPDOWN_COLUMNS:
            self.assertFalse(self.app.dropdown_list.tree.column(name, "stretch"))
        self.click(self.app.dropdown_page, "Set Selection")
        form = self.app.dialog_forms[self.app.dialogs[-1]][0]
        form.variables["SetName"].set("Blue colors")
        self.click(self.app.dialogs[-1], "Save Current")
        selection = self.db.sets("DropDown", ("FabricPiece", "Color"))
        self.assertEqual(len(selection), 1)
        self.assertEqual(self.db.set_members(
            selection[0]["ID"], "DropDown", ("FabricPiece", "Color")), [row["ID"]])

    def test_protected_default_change_requires_warning_confirmation(self):
        warning = patch("quilting.ui.messagebox.showwarning").start()
        self.app.open_dropdowns()
        self.select_dropdown_table()
        form = self.app.dropdown_form
        form.variables["FieldName"].set("Status")
        form.widgets["FieldName"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        retired = next(row for row in self.db.dropdown_rows(
            "Status", table_name="FabricPiece") if row["ListItem"] == "Retired")
        self.app.dropdown_list.tree.selection_set(str(retired["ID"]))
        self.root.update()
        form.variables["Def"].set("Set Default")
        self.click(self.app.dropdown_page, "Update")
        self.confirm.assert_called()
        self.assertEqual(self.db.get_dropdown(retired["ID"])["Def"], 1)
        warning.assert_called_once()
        self.errors.assert_not_called()

    def test_error_message_entry_has_scrollable_fields_and_readonly_id(self):
        self.app.show_screen("ErrorMessage")
        page = self.app.error_page
        self.assertTrue(any(isinstance(w, ttk.Label) and w.cget("text") == "Error Message"
                            for w in page.winfo_children()))
        form = self.app.error_form
        self.assertEqual(form.labels["ErrorText"].grid_info()["row"], form.labels["LikelyCause"].grid_info()["row"])
        self.assertGreater(form.labels["Description"].grid_info()["row"], form.labels["LikelyCause"].grid_info()["row"])
        id_field = next(w for w in descendants(page)
                        if isinstance(w, ttk.Entry) and str(w.cget("textvariable")) == str(self.app.error_id_value))
        self.assertEqual(str(id_field.cget("state")), "readonly")
        self.assertEqual(id_field.master.master, form.master)
        self.assertLess(list(form.master.pack_slaves()).index(id_field.master),
                        list(form.master.pack_slaves()).index(form))
        self.assertEqual(self.app.error_id_value.get(), "")
        self.root.deiconify()
        self.root.update()
        for name, widget in form.widgets.items():
            self.assertEqual(widget.cget("height"), 3)
            scroll = next(w for w in widget.master.winfo_children() if isinstance(w, ttk.Scrollbar))
            value = "\n".join(f"{name} line {i}" for i in range(12))
            form.variables[name].set(value)
            self.root.update()
            scroll.tk.call(scroll.cget("command"), "moveto", 1.0)
            self.root.update()
            self.assertGreater(widget.yview()[0], 0)
            self.assertEqual(scroll.get(), widget.yview())
            self.assertEqual(form.values()[name], value)
        form.widgets["Description"].insert("end", "\nEdited")
        self.assertTrue(form.values()["Description"].endswith("\nEdited"))
        self.click(page, "Clear")
        message_id = self.app.error_list.tree.get_children()[0]
        self.app.error_list.tree.selection_set(message_id)
        self.root.update()
        self.assertEqual(self.app.error_id_value.get(), message_id)
        self.click(page, "Clear")
        self.assertEqual(self.app.error_id_value.get(), "")
        self.errors.assert_not_called()

if __name__ == "__main__":
    unittest.main()
