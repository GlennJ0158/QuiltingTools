import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from tkinter import font as tkfont
from unittest.mock import patch

from shapely.geometry import Polygon

from quilting.block_ui import display_part_measurement, draw_block_sketch, visible_grid_step
from quilting.blocks import align_placement, gap_part, snap_seam_endpoint
from quilting.database import Database
from quilting.model import ADD_ITEM, measurement
from quilting.ui import Application, Form, RecordList
from tests.test_blocks import block, part
from tests.test_ui import descendants
from tests.test_inventory import fabric


def part_entry(**overrides):
    return {"DimensionEntry": "Side Dimensions", "BoundingWidth": "", "BoundingHeight": "", **part(**overrides)}


class PartMeasurementTests(unittest.TestCase):
    def test_rounds_up_to_eighth_without_changing_exact_values(self):
        for value, expected in ((None, ""), (125000, "1/8"), (125001, "1/4"),
                                (1000000, "1"), (1000001, "1 1/8")):
            with self.subTest(value=value):
                self.assertEqual(display_part_measurement(value), expected)

    def test_visible_grid_step_uses_only_even_inch_divisions(self):
        for pixels_per_inch, expected in ((100, 250_000), (40, 500_000), (20, 1_000_000),
                                          (3, 1_000_000)):
            with self.subTest(pixels_per_inch=pixels_per_inch):
                self.assertEqual(visible_grid_step(250_000, 1, pixels_per_inch), expected)


@unittest.skipUnless(os.environ.get("DISPLAY") or os.name == "nt", "GUI tests require a display")
class BlockUITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "blocks.db")
        self.root = tk.Tk()
        self.root.withdraw()
        self.errors = patch("quilting.ui.messagebox.showerror").start()
        self.confirm = patch("quilting.block_ui.messagebox.askyesno", return_value=True).start()
        self.app = Application(self.root, self.db)
        self.app.show_screen("QuiltBlock")
        self.root.update()

    def tearDown(self):
        self.root.destroy()
        self.db.close()
        self.temp.cleanup()
        patch.stopall()

    def click(self, parent, label):
        next(w for w in descendants(parent) if isinstance(w, ttk.Button) and w.cget("text") == label).invoke()
        self.root.update()

    def test_setup_distance_is_used_by_block_and_seam_snapping(self):
        self.db.save_snap_distance("2")
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(NumberInBlock="1", PartWidth="2", PartLength="2"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        sketch.deiconify()
        self.root.update()
        self.click(sketch, "1")
        form = next(w for w in descendants(sketch) if isinstance(w, Form) and "Placement" in w.variables)
        form.variables["PositionX"].set("4")
        with patch("quilting.block_ui.align_placement", wraps=align_placement) as snap:
            self.click(sketch, "Save Changes")
            self.assertEqual(snap.call_args.args[-1], 2.0)
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, _, _ = canvas.coords(canvas.find_withtag("block-outline")[0])
        with patch("quilting.block_ui.snap_seam_endpoint", wraps=snap_seam_endpoint) as snap:
            canvas.event_generate("<Button-1>", x=round(left), y=round(top), when="now")
            self.assertEqual(snap.call_args.args[5], 2_000_000)
        self.errors.assert_not_called()

    def test_part_color_add_item_and_custom_color_sketch(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Parts")
        editor = self.app.dialogs[-1]
        form = next(w for w in descendants(editor) if isinstance(w, Form) and "PartName" in w.variables)
        self.assertIn(ADD_ITEM, form.widgets["PartColor"].cget("values"))
        form.variables["PartColor"].set(ADD_ITEM)
        form.widgets["PartColor"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        dialog = self.app.dialogs[-1]
        self.app.dialog_forms[dialog][0].variables["ListItem"].set("Ocean Blue")
        self.click(dialog, "Add Item")
        self.assertEqual(form.variables["PartColor"].get(), "Ocean Blue")
        form.assign(part_entry(PartColor="Ocean Blue"))
        self.click(editor, "Add")
        self.assertEqual(self.db.block_parts(block_id)[0]["PartColor"], "Ocean Blue")
        canvas = tk.Canvas(self.root)
        parts = {row["ID"]: row for row in self.db.block_parts(block_id)}
        draw_block_sketch(canvas, self.db.get_block(block_id), parts, self.db.block_placements(block_id))
        fills = [canvas.itemcget(item, "fill") for item in canvas.find_withtag("placement")]
        self.assertIn("#b8b8b8", fills)
        self.errors.assert_not_called()

    def test_draw_seam_creates_a_staged_fixed_triangle(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round(left), y=round(top), when="now")
        canvas.event_generate("<Button-1>", x=round(right), y=round(bottom), when="now")
        self.assertEqual(len(canvas.find_withtag("seam-region")), 2)
        canvas.event_generate("<Button-1>", x=round(left + (right-left)*.25),
                              y=round(top + (bottom-top)*.75), when="now")
        self.click(dialog, "Accept Part")
        self.assertEqual(self.db.block_parts(block_id), [])
        self.click(sketch, "Save Changes")
        saved = self.db.block_parts(block_id)
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["Shape"], "Custom Triangle")
        self.assertIsNotNone(saved[0]["Vertices"])
        self.assertEqual(self.db.get_block(block_id)["Revision"], 2)
        self.errors.assert_not_called()
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        self.click(dialog, "Select Empty Area")
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round(left + (right-left)*.75),
                              y=round(top + (bottom-top)*.25), when="now")
        self.click(dialog, "Accept Part")
        self.assertEqual(len(self.db.block_parts(block_id)), 1)
        self.click(sketch, "Save Changes")
        self.assertEqual(len(self.db.block_parts(block_id)), 2)
        self.assertTrue(any("Layout is valid" in w.cget("text") for w in descendants(sketch)
                            if isinstance(w, ttk.Label)))
        self.errors.assert_not_called()
        self.click(sketch, "Close")
        self.click(self.app.block_page, "Parts")
        editor = self.app.dialogs[-1]
        listing = next(w for w in descendants(editor) if isinstance(w, RecordList))
        listing.tree.selection_set(str(saved[0]["ID"]))
        listing.tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        form = next(w for w in descendants(editor) if isinstance(w, Form) and "PartName" in w.variables)
        self.assertEqual(form.variables["Shape"].get(), "Custom Triangle")
        self.assertEqual(str(form.widgets["SideA"].cget("state")), "readonly")
        form.variables["PartName"].set("Renamed seam triangle")
        self.click(editor, "Update")
        self.assertEqual(self.db.block_parts(block_id)[0]["Vertices"], saved[0]["Vertices"])
        self.assertEqual(self.db.block_parts(block_id)[0]["PartName"], "Renamed seam triangle")
        self.errors.assert_not_called()

    def test_check_gaps_marks_uncovered_area_and_respects_threshold(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="9.875", PartLength="10", NumberInBlock="1"))
        before = self.db.block_placements(block_id)
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        self.click(self.app.dialogs[-1], "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        gap_form = next(w for w in descendants(dialog) if isinstance(w, Form) and "GapSize" in w.variables)
        message = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
        self.assertEqual(gap_form.variables["GapSize"].get(), "1/16")
        self.click(dialog, "Check Gaps")
        self.assertEqual(len(canvas.find_withtag("gap-marker")), 1)
        self.assertIn("1 uncovered area", message.get("1.0", "end"))
        gap_form.variables["GapSize"].set("1/8")
        self.root.update()
        self.assertEqual(len(canvas.find_withtag("gap-marker")), 0)
        self.click(dialog, "Check Gaps")
        self.assertEqual(len(canvas.find_withtag("gap-marker")), 0)
        self.assertIn("0 uncovered areas", message.get("1.0", "end"))
        gap_form.variables["GapSize"].set("bad")
        self.click(dialog, "Check Gaps")
        self.errors.assert_called_once()
        self.assertEqual(self.db.block_placements(block_id), before)

    def test_connected_seam_undo_and_save_next_to_existing_part(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="2", PartLength="10", NumberInBlock="1"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        mode = next(w for w in descendants(dialog) if isinstance(w, ttk.Checkbutton)
                    and w.cget("text") == "Connected Seam")
        mode.invoke()
        self.root.update()
        self.assertLessEqual(mode.winfo_rootx() + mode.winfo_width(),
                             dialog.winfo_rootx() + dialog.winfo_width())
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])

        def point(x, y):
            canvas.event_generate("<Button-1>", x=round(left + (right-left)*x/10),
                                  y=round(top + (bottom-top)*y/10), when="now")
            self.root.update()

        point(2, 0)
        self.assertEqual(str(mode.cget("state")), "disabled")
        point(5, 3)
        self.assertEqual(len(canvas.coords(canvas.find_withtag("seam-line")[0])), 4)
        point(0, 5)
        message = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
        self.assertIn("without crossing", message.get("1.0", "end"))
        self.assertEqual(len(canvas.coords(canvas.find_withtag("seam-line")[0])), 4)
        point(2, 6)
        self.assertEqual(len(canvas.find_withtag("seam-region")), 2)
        self.click(dialog, "Undo Point")
        self.assertEqual(len(canvas.find_withtag("seam-region")), 0)
        point(2, 6)
        point(2.8, 3)
        self.assertIn("Selected Custom Triangle", message.get("1.0", "end"))
        self.click(dialog, "Accept Part")
        self.assertEqual(len(self.db.block_parts(block_id)), 1)
        self.click(sketch, "Save Changes")
        self.assertEqual(len(self.db.block_parts(block_id)), 2)
        self.assertEqual(self.db.block_parts(block_id)[1]["Shape"], "Custom Triangle")
        self.errors.assert_not_called()

    def test_connected_seam_reset_and_undo_return_to_start(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        self.click(self.app.dialogs[-1], "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        mode = next(w for w in descendants(dialog) if isinstance(w, ttk.Checkbutton)
                    and w.cget("text") == "Connected Seam")
        mode.invoke()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round((left + right) / 2),
                              y=round((top + bottom) / 2), when="now")
        message = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
        self.assertIn("Start the connected seam", message.get("1.0", "end"))
        self.assertFalse(canvas.find_withtag("seam-line"))
        canvas.event_generate("<Button-1>", x=round(left), y=round(top), when="now")
        self.click(dialog, "Undo Point")
        self.assertFalse(canvas.find_withtag("seam-line"))
        self.assertEqual(str(mode.cget("state")), "normal")
        canvas.event_generate("<Button-1>", x=round(left), y=round(top), when="now")
        self.click(dialog, "Reset Seam")
        self.assertFalse(canvas.find_withtag("seam-line"))
        self.assertEqual(str(mode.cget("state")), "normal")
        self.errors.assert_not_called()

    def test_connected_seam_multiple_bends_saves_quadrilateral(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="2", PartLength="10", NumberInBlock="1"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        mode = next(w for w in descendants(dialog) if isinstance(w, ttk.Checkbutton)
                    and w.cget("text") == "Connected Seam")
        mode.invoke()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        for x, y in ((2, 0), (5, 2), (5, 6), (2, 8), (3, 4)):
            canvas.event_generate("<Button-1>", x=round(left + (right-left)*x/10),
                                  y=round(top + (bottom-top)*y/10), when="now")
            self.root.update()
        message = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
        self.assertIn("Selected ", message.get("1.0", "end"))
        self.click(dialog, "Accept Part")
        self.click(sketch, "Save Changes")
        self.assertEqual(len(self.db.block_parts(block_id)), 2)
        self.assertNotEqual(self.db.block_parts(block_id)[1]["Shape"], "Custom Triangle")
        self.errors.assert_not_called()

    def test_draw_seam_at_fractional_part_corner_saves_and_fills_after_reopening(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(
            Shape="Right Triangle", PartWidth="", PartLength="", SideA="4", SideB="4",
            SideC="5.656854", NumberInBlock="1"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        for x, y in ((left, top + (bottom - top) * .4), (right, bottom),
                     (left + (right - left) * .1, top + (bottom - top) * .8)):
            canvas.event_generate("<Button-1>", x=round(x), y=round(y), when="now")
        message = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
        self.assertIn("Selected Custom Triangle", message.get("1.0", "end"))
        self.click(dialog, "Accept Part")
        self.click(sketch, "Save Changes")
        self.click(sketch, "Close")
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        self.click(dialog, "Select Empty Area")
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round(left + (right - left) * .8),
                              y=round(top + (bottom - top) * .2), when="now")
        self.click(dialog, "Accept Part")
        self.click(sketch, "Save Changes")
        self.assertEqual(len(self.db.block_parts(block_id)), 3)
        self.assertTrue(any("Layout is valid" in w.cget("text") for w in descendants(sketch)
                            if isinstance(w, ttk.Label)))
        self.errors.assert_not_called()

    def test_failed_second_seam_point_keeps_first_and_allows_retry(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        self.click(self.app.dialogs[-1], "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and
                      w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        first = (round(left), round(top))
        canvas.event_generate("<Button-1>", x=first[0], y=first[1], when="now")
        canvas.event_generate("<Button-1>", x=first[0], y=first[1], when="now")
        self.assertEqual(len(canvas.find_withtag("seam-line")), 1)
        self.assertEqual(len(canvas.find_withtag("seam-region")), 0)
        message = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
        self.assertIn("without crossing a part", message.get("1.0", "end"))
        self.assertNotIn("permissions", message.get("1.0", "end"))
        canvas.event_generate("<Button-1>", x=round(right), y=round(bottom), when="now")
        self.assertEqual(len(canvas.find_withtag("seam-region")), 2)

    def test_seam_full_and_partial_screen_preserve_in_progress_seam(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        self.click(self.app.dialogs[-1], "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and
                      w.find_withtag("block-outline"))
        left, top, _, _ = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round(left), y=round(top), when="now")
        target = canvas.coords(canvas.find_withtag("seam-target")[0])
        target_diameter = target[2] - target[0]
        self.assertAlmostEqual(target_diameter, canvas.winfo_fpixels("0.25i"))
        self.assertGreaterEqual(target[0], 0)
        self.assertGreaterEqual(target[1], 0)
        self.assertLessEqual(target[2], canvas.winfo_width())
        self.assertLessEqual(target[3], canvas.winfo_height())
        original_geometry = dialog.geometry()
        self.click(dialog, "Full Screen")
        self.assertEqual(dialog.winfo_width(), int((dialog.winfo_screenwidth() - 16) * .9))
        self.assertEqual(dialog.winfo_height(), int((dialog.winfo_screenheight() - 48) * .9))
        self.assertEqual(len(canvas.find_withtag("seam-line")), 1)
        self.assertEqual(canvas.type(canvas.find_withtag("seam-line")[0]), "oval")
        target = canvas.coords(canvas.find_withtag("seam-target")[0])
        self.assertAlmostEqual(target[2] - target[0], target_diameter)
        self.click(dialog, "Partial Screen")
        self.assertEqual(dialog.geometry(), original_geometry)
        _, _, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round(right), y=round(bottom), when="now")
        self.assertEqual(len(canvas.find_withtag("seam-region")), 2)
        self.errors.assert_not_called()

    def test_seam_circle_size_boundary_click_and_error_do_not_shift_grid(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        self.click(self.app.dialogs[-1], "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and
                      w.find_withtag("block-outline"))
        with patch.object(canvas, "winfo_fpixels", side_effect=lambda distance: float(distance[:-1]) * 96):
            canvas.event_generate("<Configure>", when="now")
            self.root.update()
            left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
            canvas.event_generate("<Button-1>", x=round(left), y=round(top), when="now")
            self.root.update()
            targets = canvas.find_withtag("seam-target")
            self.assertEqual(len(targets), 1)
            x1, y1, x2, y2 = canvas.coords(targets[0])
            self.assertAlmostEqual(x2 - x1, 24)
            self.assertAlmostEqual(y2 - y1, 24)
            self.assertAlmostEqual((x1 + x2) / 2, right)
            self.assertAlmostEqual((y1 + y2) / 2, bottom)
            before = (dialog.geometry(), canvas.winfo_geometry(),
                      canvas.coords(canvas.find_withtag("block-outline")[0]))
            canvas.event_generate("<Button-1>", x=round(left), y=round(top), when="now")
            self.root.update()
            self.assertEqual(before, (dialog.geometry(), canvas.winfo_geometry(),
                                     canvas.coords(canvas.find_withtag("block-outline")[0])))
            self.assertEqual(len(canvas.find_withtag("seam-target")), 1)
            message = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
            self.assertIn("without crossing a part", message.get("1.0", "end"))
            self.assertNotIn("permissions", message.get("1.0", "end"))
            self.assertNotIn("Error ID: 13", message.get("1.0", "end"))
            canvas.event_generate("<Button-1>", x=round(right - 13), y=round(bottom), when="now")
            self.root.update()
            self.assertEqual(len(canvas.find_withtag("seam-region")), 2)
            self.assertEqual(len(canvas.find_withtag("seam-target")), 0)
            coords = canvas.coords(canvas.find_withtag("seam-line")[0])
            self.assertAlmostEqual(coords[2], right)
            self.assertAlmostEqual(coords[3], bottom)
        self.errors.assert_not_called()

    def test_multiple_staged_seam_triangles_save_together(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        for x, y in ((left, top), (right, bottom), (left + (right-left)*.25, top + (bottom-top)*.75)):
            canvas.event_generate("<Button-1>", x=round(x), y=round(y), when="now")
        self.click(dialog, "Accept Part")
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        self.click(dialog, "Select Empty Area")
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round(left + (right-left)*.75),
                              y=round(top + (bottom-top)*.25), when="now")
        self.click(dialog, "Accept Part")
        self.assertEqual(self.db.block_parts(block_id), [])
        self.click(sketch, "Save Changes")
        self.assertEqual(len(self.db.block_parts(block_id)), 2)
        self.assertEqual(self.db.get_block(block_id)["Revision"], 2)
        self.errors.assert_not_called()

    def test_create_rectangle_and_square_from_empty_areas(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        center = (left + right) / 2
        for x, y in ((center, top), (center, bottom), ((left + center) / 2, (top + bottom) / 2)):
            canvas.event_generate("<Button-1>", x=round(x), y=round(y), when="now")
        self.assertTrue(any("Selected Rectangle" in w.get("1.0", "end") for w in descendants(dialog)
                            if isinstance(w, tk.Text)))
        self.click(dialog, "Accept Part")
        self.assertEqual(self.db.block_parts(block_id), [])
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        self.click(dialog, "Select Empty Area")
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round(left + (right-left)*.75),
                              y=round((top + bottom) / 2), when="now")
        self.click(dialog, "Accept Part")
        self.click(sketch, "Save Changes")
        saved = self.db.block_parts(block_id)
        self.assertEqual([part["Shape"] for part in saved], ["Rectangle", "Rectangle"])
        self.assertTrue(all(abs(part["PartWidth"] - 5_000_000) < 100_000 for part in saved))
        self.assertEqual([part["PartLength"] for part in saved], [10_000_000, 10_000_000])
        self.assertTrue(any("Layout is valid" in w.cget("text") for w in descendants(sketch)
                            if isinstance(w, ttk.Label)))
        self.errors.assert_not_called()

        square_id = self.db.add_block(block(BlockName="Square gap"))
        self.click(sketch, "Close")
        self.app.refresh_blocks(square_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        self.click(dialog, "Select Empty Area")
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round((left + right) / 2),
                              y=round((top + bottom) / 2), when="now")
        self.click(dialog, "Accept Part")
        self.click(sketch, "Save Changes")
        self.assertEqual(self.db.block_parts(square_id)[0]["Shape"], "Square")
        self.errors.assert_not_called()

    def test_select_rotated_square_and_edit_its_metadata(self):
        block_id = self.db.add_block(block())
        corners = (
            ((0, 0), (5_000_000, 0), (0, 5_000_000)),
            ((5_000_000, 0), (10_000_000, 0), (10_000_000, 5_000_000)),
            ((10_000_000, 5_000_000), (10_000_000, 10_000_000), (5_000_000, 10_000_000)),
            ((0, 5_000_000), (5_000_000, 10_000_000), (0, 10_000_000)),
        )
        pending = []
        for index, points in enumerate(corners, 1):
            triangle, position = gap_part(Polygon(points), "Red")
            triangle["ID"] = -index
            position.update(ID=-index, BlockPartID=-index)
            pending.append((triangle, position))
        self.db.save_block_placements(block_id, 1, [], {}, pending)
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        self.click(dialog, "Select Empty Area")
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round((left + right) / 2),
                              y=round((top + bottom) / 2), when="now")
        self.assertTrue(any("Selected Square" in w.get("1.0", "end") for w in descendants(dialog)
                            if isinstance(w, tk.Text)))
        self.click(dialog, "Accept Part")
        self.click(sketch, "Save Changes")
        saved = self.db.block_parts(block_id)[-1]
        self.assertEqual(saved["Shape"], "Square")
        self.assertIsNotNone(saved["Vertices"])
        self.click(sketch, "Close")
        self.click(self.app.block_page, "Parts")
        editor = self.app.dialogs[-1]
        listing = next(w for w in descendants(editor) if isinstance(w, RecordList))
        listing.tree.selection_set(str(saved["ID"]))
        listing.tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        form = next(w for w in descendants(editor) if isinstance(w, Form) and "PartName" in w.variables)
        self.assertEqual(str(form.widgets["PartWidth"].cget("state")), "readonly")
        self.assertEqual(str(form.widgets["DimensionEntry"].cget("state")), "disabled")
        self.assertEqual(str(form.widgets["Shape"].cget("state")), "disabled")
        form.variables["PartName"].set("Diamond")
        self.click(editor, "Update")
        self.assertEqual(self.db.block_parts(block_id)[-1]["Vertices"], saved["Vertices"])
        self.assertEqual(self.db.block_parts(block_id)[-1]["PartName"], "Diamond")
        self.errors.assert_not_called()

    def test_select_rhomboid_gap_part_and_keep_its_geometry_read_only(self):
        block_id = self.db.add_block(block())
        area = Polygon(((1_000_000, 1_000_000), (5_000_000, 1_000_000),
                        (8_000_000, 5_000_000), (4_000_000, 5_000_000)))
        rhomboid, position = gap_part(area, "Red")
        self.assertEqual(rhomboid["Shape"], "Rhomboid")
        rhomboid["ID"] = -1
        position.update(ID=-1, BlockPartID=-1)
        self.db.save_block_placements(block_id, 1, [], {}, [(rhomboid, position)])
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Parts")
        editor = self.app.dialogs[-1]
        listing = next(w for w in descendants(editor) if isinstance(w, RecordList))
        saved = self.db.block_parts(block_id)[0]
        listing.tree.selection_set(str(saved["ID"]))
        listing.tree.event_generate("<<TreeviewSelect>>")
        self.root.update()
        form = next(w for w in descendants(editor) if isinstance(w, Form) and "PartName" in w.variables)
        self.assertEqual(form.variables["Shape"].get(), "Rhomboid")
        self.assertEqual(str(form.widgets["Shape"].cget("state")), "disabled")
        self.assertEqual(str(form.widgets["DimensionEntry"].cget("state")), "disabled")
        form.variables["PartName"].set("Slanted patch")
        self.click(editor, "Update")
        self.assertEqual(self.db.block_parts(block_id)[0]["Vertices"], saved["Vertices"])
        self.assertEqual(self.db.block_parts(block_id)[0]["PartName"], "Slanted patch")
        self.errors.assert_not_called()

    def test_select_and_save_trapezoid_gap(self):
        block_id = self.db.add_block(block())
        triangle, position = gap_part(Polygon(((0, 0), (4_000_000, 0), (0, 10_000_000))), "Red")
        triangle["ID"] = -1
        position.update(ID=-1, BlockPartID=-1)
        self.db.save_block_placements(block_id, 1, [], {}, [(triangle, position)])
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Draw Seam")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        self.click(dialog, "Select Empty Area")
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        left, top, right, bottom = canvas.coords(canvas.find_withtag("block-outline")[0])
        canvas.event_generate("<Button-1>", x=round(left + (right-left)*.7),
                              y=round(top + (bottom-top)*.5), when="now")
        self.assertTrue(any("Selected Trapezoid" in w.get("1.0", "end") for w in descendants(dialog)
                            if isinstance(w, tk.Text)))
        self.click(dialog, "Accept Part")
        self.click(sketch, "Save Changes")
        saved = self.db.block_parts(block_id)[-1]
        self.assertEqual(saved["Shape"], "Trapezoid")
        self.assertIsNotNone(saved["Vertices"])
        self.errors.assert_not_called()

    def test_circular_design_preview_drag_cancel_and_accept(self):
        block_id = self.db.add_block(block(FinishedWidth="10", FinishedLength="12"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Circular Design")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        form = next(w for w in descendants(dialog) if isinstance(w, Form) and "CircleColor" in w.variables)
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("design-seam"))
        form.variables["Shape"].set("Semicircle")
        form.variables["Diameter"].set("6")
        self.click(dialog, "Bottom Center")
        self.assertEqual(form.variables["PositionX"].get(), "2")
        self.assertEqual(form.variables["PositionY"].get(), "9")
        self.assertTrue(canvas.find_withtag("design-grid"))
        self.assertEqual(self.db.block_parts(block_id), [])
        self.click(dialog, "Cancel")
        self.assertEqual(self.db.get_block(block_id)["Revision"], 1)

        self.click(sketch, "Circular Design")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        form = next(w for w in descendants(dialog) if isinstance(w, Form) and "CircleColor" in w.variables)
        form.variables["Diameter"].set("6")
        self.click(dialog, "Center")
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas) and w.find_withtag("design-seam"))
        zoom = min((canvas.winfo_width() - 30) / 10, (canvas.winfo_height() - 30) / 12)
        x, y = round(15 + 5 * zoom), round(15 + 6 * zoom)
        canvas.event_generate("<ButtonPress-1>", x=x, y=y, when="now")
        canvas.event_generate("<B1-Motion>", x=round(x + zoom), y=y, state=0x100, when="now")
        canvas.event_generate("<ButtonRelease-1>", x=round(x + zoom), y=y, when="now")
        self.assertGreater(measurement(form.variables["PositionX"].get(), "PositionX"), 2_500_000)
        self.click(dialog, "Accept Design")
        self.assertEqual(self.db.get_block(block_id)["Revision"], 1)
        self.assertEqual(self.db.block_parts(block_id), [])
        self.click(sketch, "Save Changes")
        self.assertEqual(self.db.get_block(block_id)["Revision"], 2)
        self.assertEqual(len(self.db.block_parts(block_id)), 8)
        self.assertTrue(all(p["X"] == 10_250_000 for p in self.db.block_placements(block_id)))
        self.click(sketch, "Circular Design")
        self.assertEqual(len(self.app.dialogs), 2)
        self.click(self.app.dialogs[-1], "Cancel")
        self.errors.assert_not_called()

    def test_circular_design_box_stages_in_existing_sketch_and_preserves_edits(self):
        self.db.save_snap_distance("1/4")
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="2", PartLength="10", NumberInBlock="1"))
        original = self.db.block_placements(block_id)[0]
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        sketch.deiconify()
        self.root.update()
        self.click(sketch, "1")
        placement_form = next(w for w in descendants(sketch) if isinstance(w, Form) and "Placement" in w.variables)
        placement_form.variables["PositionX"].set("1")
        self.click(sketch, "Circular Design")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        form = next(w for w in descendants(dialog) if isinstance(w, Form) and "DesignWidth" in w.variables)
        form.variables["DesignWidth"].set("4")
        form.variables["DesignLength"].set("6")
        form.variables["Diameter"].set("3")
        self.click(dialog, "Center")
        self.assertEqual(form.variables["PositionX"].get(), "1/2")
        self.assertEqual(form.variables["PositionY"].get(), "1 1/2")
        self.click(dialog, "Accept Design")
        self.assertEqual(len(self.db.block_parts(block_id)), 1)
        self.assertEqual(self.db.block_placements(block_id)[0], original)
        self.click(sketch, "Save Changes")
        self.assertEqual(len(self.db.block_parts(block_id)), 9)
        positions = self.db.block_placements(block_id)
        self.assertEqual(positions[0]["X"], 1_000_000)
        self.assertTrue(all(p["X"] == 10_250_000 for p in positions[1:]))
        self.assertEqual(self.db.get_block(block_id)["Revision"], 3)
        self.click(sketch, "Close")
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        reopened = self.app.dialogs[-1]
        reopened.deiconify()
        self.root.update()
        self.click(reopened, "3")
        placement_form = next(w for w in descendants(reopened) if isinstance(w, Form) and "Placement" in w.variables)
        placement_form.variables["PositionX"].set("4")
        placement_form.variables["PositionY"].set("0")
        self.click(reopened, "Save Changes")
        self.assertEqual(self.db.block_placements(block_id)[2]["X"], 4_000_000)
        self.errors.assert_not_called()

    def test_circular_design_actions_fit_small_screen(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        self.click(self.app.dialogs[-1], "Circular Design")
        dialog = self.app.dialogs[-1]
        dialog.deiconify()
        self.root.update()
        for label in ("Accept Design", "Cancel", "Center", "Bottom Center"):
            button = next(w for w in descendants(dialog) if isinstance(w, ttk.Button) and w.cget("text") == label)
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                 dialog.winfo_rooty() + dialog.winfo_height())
            self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                 dialog.winfo_rootx() + dialog.winfo_width())
        form = next(w for w in descendants(dialog) if isinstance(w, Form) and "DesignWidth" in w.variables)
        for widget in form.widgets.values():
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                 dialog.winfo_rootx() + dialog.winfo_width())
        canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas))
        self.assertGreater(canvas.winfo_height(), 50)

    def test_circular_design_rejects_box_larger_than_block(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        self.click(sketch, "Circular Design")
        dialog = self.app.dialogs[-1]
        form = next(w for w in descendants(dialog) if isinstance(w, Form) and "DesignWidth" in w.variables)
        form.variables["DesignWidth"].set("11")
        self.click(dialog, "Accept Design")
        self.errors.assert_called_once()
        self.assertIn("must not exceed", self.errors.call_args.args[1])
        self.assertEqual(self.db.block_parts(block_id), [])
        self.click(dialog, "Cancel")

    def test_bounding_box_entry_saves_and_reopens_in_both_parts_editors(self):
        for screen in ("QuiltBlock", "Block Template"):
            with self.subTest(screen=screen):
                self.app.show_screen(screen)
                if screen == "QuiltBlock":
                    block_id = self.db.add_block(block())
                    self.app.refresh_blocks(block_id)
                    page = self.app.block_page
                else:
                    block_id = self.db.add_template(block(BlockName="Box template"))
                    self.app.refresh_templates(block_id)
                    page = self.app.template_page
                self.click(page, "Parts")
                window = self.app.dialogs[-1]
                form = next(w for w in window.winfo_children() if isinstance(w, Form))
                rows = (("PartName", "Shape", "NumberInBlock"),
                        ("PartColor", "MinimumColorValue", "MaximumColorValue"),
                        ("DimensionEntry", "PartWidth", "PartLength"),
                        ("BoundingWidth", "BoundingHeight", "Diameter"),
                        ("SideA", "SideB", "SideC"),
                        ("Applique", "SlantOffset"))
                for row_index, names in enumerate(rows):
                    for column_index, name in enumerate(names):
                        with self.subTest(screen=screen, field=name):
                            label = form.labels[name].grid_info()
                            widget = form.widgets[name].grid_info()
                            self.assertEqual((label["row"], label["column"]), (row_index, column_index * 2))
                            self.assertEqual((widget["row"], widget["column"]), (row_index, column_index * 2 + 1))
                form.assign(part_entry(Shape="Right Triangle", PartWidth="", PartLength=""))
                form.variables["DimensionEntry"].set("Bounding Box")
                form.variables["BoundingWidth"].set("4")
                form.variables["BoundingHeight"].set("4")
                self.assertEqual(form.variables["SideC"].get(), "5.656854")
                self.assertEqual(str(form.widgets["SideC"].cget("state")), "readonly")
                preview = next(w for w in descendants(window) if isinstance(w, tk.Canvas))
                self.assertTrue(any(preview.type(item) == "polygon" for item in preview.find_all()))
                self.click(window, "Add")
                saved = self.db.block_parts(block_id)[0]
                self.assertEqual(saved["SideC"], 5_656_854)
                listing = next(w for w in window.winfo_children() if isinstance(w, RecordList))
                listing.tree.selection_set(str(saved["ID"]))
                self.root.update()
                self.assertEqual(form.variables["DimensionEntry"].get(), "Side Dimensions")
                self.assertEqual(form.variables["SideC"].get(), "5.656854")
                before = [dict(p) for p in self.db.block_placements(block_id)]
                self.click(window, "Update")
                self.assertEqual(self.db.block_parts(block_id)[0]["SideC"], saved["SideC"])
                self.assertEqual([dict(p) for p in self.db.block_placements(block_id)], before)
                self.click(window, "Close")
        self.errors.assert_not_called()

    def test_parallelogram_entry_in_both_part_editors(self):
        for screen in ("QuiltBlock", "Block Template"):
            with self.subTest(screen=screen):
                self.app.show_screen(screen)
                block_id = (self.db.add_block(block()) if screen == "QuiltBlock"
                            else self.db.add_template(block(BlockName="Slant template")))
                self.app.open_parts(block_id)
                window = self.app.dialogs[-1]
                form = next(w for w in window.winfo_children() if isinstance(w, Form))
                form.assign(part_entry(Shape="Parallelogram", NumberInBlock="1",
                                       PartWidth="3", PartLength="2", SlantOffset="0"))
                self.click(window, "Add")
                self.assertIn("Square or Rectangle", self.errors.call_args.args[1])
                self.errors.reset_mock()
                form.variables["SlantOffset"].set("1")
                self.click(window, "Add")
                saved = self.db.block_parts(block_id)[0]
                self.assertEqual((saved["PartWidth"], saved["PartLength"], saved["SlantOffset"]),
                                 (3_000_000, 2_000_000, 1_000_000))
                listing = next(w for w in window.winfo_children() if isinstance(w, RecordList))
                listing.tree.selection_set(str(saved["ID"]))
                self.root.update()
                self.assertEqual(form.variables["SlantOffset"].get(), "1")
                form.variables["DimensionEntry"].set("Bounding Box")
                form.variables["BoundingWidth"].set("4")
                form.variables["BoundingHeight"].set("2")
                form.variables["SlantOffset"].set("1")
                self.assertEqual(form.variables["PartWidth"].get(), "3")
                self.assertEqual(form.variables["PartLength"].get(), "2")
                self.click(window, "Update")
                self.assertEqual(self.db.block_parts(block_id)[0]["SlantOffset"], 1_000_000)
                self.click(window, "Close")
                self.app.open_block_sketch(block_id)
                sketch = self.app.dialogs[-1]
                canvas = next(w for w in descendants(sketch) if isinstance(w, tk.Canvas)
                              and w.find_withtag("tray-icon"))
                self.assertTrue(canvas.find_withtag("tray-icon"))
                self.click(sketch, "1")
                placement_form = next(w for w in descendants(sketch)
                                      if isinstance(w, Form) and "Rotation" in w.variables)
                placement_form.variables["PositionX"].set("0")
                placement_form.variables["PositionY"].set("0")
                placement_form.variables["Mirror"].set("Yes")
                self.click(sketch, "Save Changes")
                self.assertTrue(self.db.block_placements(block_id)[0]["Mirrored"])
                self.click(sketch, "Close")
        self.errors.assert_not_called()

    def test_equilateral_part_entry_and_impossible_triangle_message(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Parts")
        window = self.app.dialogs[-1]
        form = next(w for w in window.winfo_children() if isinstance(w, Form))
        self.assertIn("Equilateral Triangle", form.widgets["Shape"].cget("values"))
        form.assign(part_entry(Shape="Equilateral Triangle", PartWidth="", PartLength="",
                               SideA="1", SideB="11", SideC="1"))
        self.click(window, "Add")
        self.assertIn("cannot be built", self.errors.call_args.args[1])
        self.assertNotIn("Choose a value from the list", self.errors.call_args.args[1])
        self.assertEqual(self.db.block_parts(block_id), [])
        self.errors.reset_mock()
        form.variables["DimensionEntry"].set("Bounding Box")
        form.variables["BoundingWidth"].set("4")
        self.assertEqual(form.variables["BoundingHeight"].get(), "3.464102")
        self.assertTrue(form.widgets["BoundingHeight"].instate(("readonly",)))
        self.assertEqual([form.variables[name].get() for name in ("SideA", "SideB", "SideC")],
                         ["4", "4", "4"])
        self.click(window, "Add")
        saved = self.db.block_parts(block_id)[0]
        self.assertEqual(saved["Shape"], "Equilateral Triangle")
        self.assertEqual((saved["SideA"], saved["SideB"], saved["SideC"]), (4_000_000,) * 3)
        self.click(window, "Close")
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        canvas = next(w for w in descendants(sketch) if isinstance(w, tk.Canvas) and w.find_withtag("tray-icon"))
        self.assertTrue(any(canvas.type(item) == "polygon" for item in canvas.find_withtag("tray-icon")))
        self.errors.assert_not_called()

    def test_changing_dimension_mode_clears_sizes_and_rejects_wrong_circle_height(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(Shape="Circle", PartWidth="", PartLength="", Diameter="4"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Parts")
        window = self.app.dialogs[-1]
        form = next(w for w in window.winfo_children() if isinstance(w, Form))
        listing = next(w for w in window.winfo_children() if isinstance(w, RecordList))
        row = self.db.block_parts(block_id)[0]
        listing.tree.selection_set(str(row["ID"]))
        self.root.update()
        self.assertTrue(any("Changing modes clears existing sizing information." in w.cget("text")
                            for w in descendants(window) if isinstance(w, ttk.Label)))
        form.variables["DimensionEntry"].set("Bounding Box")
        size_fields = ("PartWidth", "PartLength", "SideA", "SideB", "SideC",
                       "Diameter", "BoundingWidth", "BoundingHeight")
        self.assertTrue(all(not form.variables[name].get() for name in size_fields))
        self.assertEqual(form.variables["PartName"].get(), row["PartName"])
        form.variables["BoundingWidth"].set("4")
        form.variables["BoundingHeight"].set("2")
        self.click(window, "Update")
        self.errors.assert_called_once()
        self.assertEqual(self.db.block_parts(block_id)[0]["Diameter"], 4_000_000)
        form.variables["BoundingHeight"].set("")
        self.click(window, "Update")
        self.assertEqual(self.db.block_parts(block_id)[0]["Diameter"], 4_000_000)
        listing.tree.selection_set(str(row["ID"]))
        self.root.update()
        self.assertEqual(form.variables["Diameter"].get(), "4")
        form.variables["DimensionEntry"].set("Bounding Box")
        form.variables["BoundingWidth"].set("4")
        form.variables["DimensionEntry"].set("Side Dimensions")
        self.assertTrue(all(not form.variables[name].get() for name in size_fields))

    def test_parts_shape_switch_preserves_inputs_but_saves_only_relevant_sizes(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Parts")
        window = self.app.dialogs[-1]
        form = next(w for w in window.winfo_children() if isinstance(w, Form))
        with patch.object(self.root, "report_callback_exception") as callback_error:
            form.assign(part_entry())
            form.variables["Shape"].set("Circle")
            self.assertTrue(form.widgets["PartWidth"].instate(("disabled",)))
            self.assertEqual(form.variables["PartWidth"].get(), "5")
            form.variables["Diameter"].set("4")
            form.variables["DimensionEntry"].set("Bounding Box")
            form.variables["DimensionEntry"].set("Side Dimensions")
            self.assertEqual(form.variables["Diameter"].get(), "")
            form.variables["Diameter"].set("4")
            self.click(window, "Add")
            self.assertEqual(self.db.block_parts(block_id)[0]["Diameter"], 4_000_000)
            self.assertIsNone(self.db.block_parts(block_id)[0]["PartWidth"])
            form.assign(part_entry(Shape="Right Triangle", PartWidth="", PartLength="",
                                  SideA="1", SideB="1", SideC="10"))
            callback_error.assert_not_called()
        self.errors.assert_not_called()

    def test_create_parts_position_approve_and_create_new_version(self):
        self.app.block_form.assign(block())
        self.click(self.app.block_page, "Add")
        block_id = self.app.block_id
        self.click(self.app.block_page, "Parts")
        window = self.app.dialogs[-1]
        for widget in descendants(window):
            if isinstance(widget, (ttk.Button, ttk.Entry, tk.Text)):
                self.assertTrue(all(self.db.help_pair(*widget.help_key())), str(widget))
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.assign(part_entry())
        self.click(window, "Add")
        self.click(window, "Close")
        self.assertTrue(all(placement["X"] > 10_000_000 for placement in self.db.block_placements(block_id)))
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        for widget in descendants(window):
            if isinstance(widget, (ttk.Button, ttk.Entry, tk.Canvas)):
                self.assertTrue(all(self.db.help_pair(*widget.help_key())), str(widget))
        form = next(child for child in descendants(window) if isinstance(child, Form)
                    and "Placement" in child.variables)
        choice = form.widgets["Placement"].cget("values")[1]
        form.variables["Placement"].set(choice)
        form.widgets["Placement"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        form.variables["PositionX"].set("5")
        form.variables["PositionY"].set("0")
        self.click(window, "1")
        form.variables["PositionX"].set("0")
        form.variables["PositionY"].set("0")
        self.click(window, "Save Changes")
        self.click(window, "Close")
        self.click(self.app.block_page, "Approve")
        self.assertEqual(self.db.get_block(block_id)["Status"], "Approved")
        self.click(self.app.block_page, "New Version")
        self.assertEqual(self.db.get_block(self.app.block_id)["ParentID"], block_id)
        self.errors.assert_not_called()

    def test_filter_and_sort_use_independent_block_working_list(self):
        first = self.db.add_block(block(BlockName="Alpha"))
        self.db.add_block(block(BlockName="Beta"))
        self.app.refresh_blocks()
        self.click(self.app.block_page, "Filter")
        window = self.app.dialogs[-1]
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.variables["BlockName"].set("alp")
        self.click(window, "Apply")
        self.assertEqual(self.app.block_list.tree.get_children(), (str(first),))
        self.click(self.app.block_page, "Reset Selection")
        self.assertEqual(len(self.app.block_list.tree.get_children()), 2)
        self.errors.assert_not_called()

    def test_create_from_template_uses_block_form_dimensions(self):
        self.app.block_form.assign(block(FinishedWidth="12", FinishedLength="10"))
        self.click(self.app.block_page, "Create from Template")
        window = self.app.dialogs[-1]
        chooser = next(widget for widget in descendants(window) if isinstance(widget, ttk.Combobox))
        for widget in descendants(window):
            if isinstance(widget, (ttk.Button, ttk.Combobox)):
                self.assertTrue(all(self.db.help_pair(*widget.help_key())), str(widget))
                widget.tooltip.show()
                widget.tooltip.hide()
        chooser.set(next(choice for choice in chooser.cget("values") if str(choice).startswith("Flying Geese ")))
        chooser.event_generate("<<ComboboxSelected>>")
        self.click(window, "Create")
        saved = self.db.get_block(self.app.block_id)
        self.assertEqual(saved["BlockName"], "Flying Geese")
        self.assertEqual(saved["FinishedWidth"], 12_000_000)
        self.assertEqual(saved["FinishedLength"], 10_000_000)
        self.assertEqual(self.app.block_list.tree.selection(), (str(self.app.block_id),))
        self.errors.assert_not_called()

    def test_export_and_review_import_creates_independent_template(self):
        self.app.show_screen("Block Template")
        source = next(row for row in self.db.blocks(templates=True) if row["BlockName"] == "Flying Geese")
        self.app.refresh_templates(source["ID"])
        path = Path(self.temp.name) / "geese.qtblock"
        with patch("quilting.template_ui.filedialog.asksaveasfilename", return_value=str(path)):
            self.click(self.app.template_page, "Export Block")
        self.assertTrue(path.exists())
        with patch("quilting.template_ui.filedialog.askopenfilename", return_value=str(path)):
            self.click(self.app.template_page, "Import Block")
        window = self.app.dialogs[-1]
        for widget in descendants(window):
            if isinstance(widget, (ttk.Button, ttk.Entry, tk.Canvas)):
                self.assertTrue(all(self.db.help_pair(*widget.help_key())), str(widget))
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.variables["BlockName"].set("Imported geese")
        self.click(window, "Import")
        imported = self.app.template_id
        expected = self.db.template_exchange(source["ID"])
        expected["block"]["BlockName"] = "Imported geese"
        self.assertEqual(self.db.template_exchange(imported), expected)
        self.errors.assert_not_called()

    def test_svg_review_cancel_and_invalid_import_leave_library_unchanged(self):
        self.app.show_screen("Block Template")
        before = len(self.db.blocks(templates=True))
        path = Path(self.temp.name) / "square.svg"
        path.write_text('<svg width="10in" height="10in" viewBox="0 0 10 10">'
                        '<rect width="10" height="10" fill="red"/></svg>', encoding="utf-8")
        with patch("quilting.template_ui.filedialog.askopenfilename", return_value=str(path)):
            self.click(self.app.template_page, "Import Block")
        window = self.app.dialogs[-1]
        self.click(window, "Cancel")
        self.assertEqual(len(self.db.blocks(templates=True)), before)
        path.write_text('<svg width="10in" height="10in"><ellipse/></svg>', encoding="utf-8")
        with patch("quilting.template_ui.filedialog.askopenfilename", return_value=str(path)):
            self.click(self.app.template_page, "Import Block")
        self.assertEqual(len(self.db.blocks(templates=True)), before)
        self.assertIn("Unsupported SVG element", self.errors.call_args.args[1])

    def test_export_never_overwrites_existing_file(self):
        self.app.show_screen("Block Template")
        source = self.db.blocks(templates=True)[0]
        self.app.refresh_templates(source["ID"])
        path = Path(self.temp.name) / "existing.qtblock"
        path.write_text("unchanged", encoding="utf-8")
        with patch("quilting.template_ui.filedialog.asksaveasfilename", return_value=str(path)):
            self.click(self.app.template_page, "Export Block")
        self.assertEqual(path.read_text(encoding="utf-8"), "unchanged")
        self.errors.assert_called_once()

    def test_quilt_approved_block_choices_refresh_from_defined_blocks(self):
        block_id = self.db.create_block_template("Four Patch", block())
        self.app.show_screen("Quilt")
        self.assertNotIn(block_id, self.app.approved_blocks.values())
        self.db.approve_block(block_id, 1)
        self.app.show_screen("QuiltBlock")
        self.app.show_screen("Quilt")
        self.assertIn(block_id, self.app.approved_blocks.values())
        self.assertNotIn("Add Item", self.app.quilt_form.widgets["ApprovedBlock"].cget("values"))
        self.errors.assert_not_called()

    def test_template_screen_edits_parts_rules_and_creates_independent_block(self):
        self.app.show_screen("Block Template")
        self.assertFalse(any(isinstance(widget, ttk.Button) and widget.cget("text") == "Fabric Rules"
                             for widget in descendants(self.app.template_page)))
        self.app.template_form.assign(block(BlockName="Custom design"))
        self.click(self.app.template_page, "Add")
        template_id = self.app.template_id
        self.assertIn(str(template_id), self.app.template_list.tree.get_children())
        self.click(self.app.template_page, "Parts")
        parts_window = self.app.dialogs[-1]
        form = next(child for child in parts_window.winfo_children() if isinstance(child, Form))
        form.assign(part_entry())
        self.click(parts_window, "Add")
        self.click(parts_window, "Close")
        self.click(self.app.template_page, "Sketch")
        sketch = self.app.dialogs[-1]
        form = next(child for child in descendants(sketch) if isinstance(child, Form)
                    and "Placement" in child.variables)
        form.variables["Placement"].set(form.widgets["Placement"].cget("values")[1])
        form.widgets["Placement"].event_generate("<<ComboboxSelected>>")
        form.variables["PositionX"].set("5")
        form.variables["PositionY"].set("0")
        self.click(sketch, "1")
        form.variables["PositionX"].set("0")
        form.variables["PositionY"].set("0")
        self.click(sketch, "Save Changes")
        self.click(sketch, "Close")
        self.click(self.app.template_page, "Parts")
        parts_window = self.app.dialogs[-1]
        self.click(parts_window, "Fabric Rules")
        rules = self.app.dialogs[-1]
        chooser = next(widget for widget in descendants(rules) if isinstance(widget, ttk.Combobox))
        chooser.set("Grouped")
        tree = next(widget for widget in descendants(rules) if isinstance(widget, ttk.Treeview))
        for column, anchor in (("part", "w"), ("instance", "e"), ("group", "w")):
            self.assertEqual(tree.heading(column)["anchor"], anchor)
            self.assertEqual(str(tree.column(column, "anchor")), anchor)
        entry = next(widget for widget in descendants(rules)
                     if isinstance(widget, ttk.Entry) and not isinstance(widget, ttk.Combobox))
        for placement in self.db.block_placements(template_id):
            tree.selection_set(str(placement["ID"]))
            self.root.update()
            entry.delete(0, "end")
            entry.insert(0, "Same")
            self.click(rules, "Apply Group")
        self.click(rules, "Save Selection and Return")
        self.click(parts_window, "Close")
        self.app.show_screen("QuiltBlock")
        self.app.block_form.assign(block(FinishedWidth="20", FinishedLength="20"))
        self.click(self.app.block_page, "Create from Template")
        window = self.app.dialogs[-1]
        chooser = next(widget for widget in descendants(window) if isinstance(widget, ttk.Combobox))
        chooser.set(f"Custom design (template ID {template_id})")
        chooser.event_generate("<<ComboboxSelected>>")
        self.click(window, "Create")
        block_id = self.app.block_id
        self.assertEqual(self.db.block_parts(block_id)[0]["PartWidth"], 10_000_000)
        self.assertEqual(set(self.db.block_fabric_rule(block_id)["groups"].values()), {"Same"})
        self.assertNotEqual(block_id, template_id)
        self.errors.assert_not_called()

    def test_template_list_filter_selection_set_and_delete(self):
        first = self.db.add_template(block(BlockName="Alpha"))
        self.db.add_template(block(BlockName="Beta"))
        self.app.show_screen("Block Template")
        self.assertIn("8 templates", self.app.template_list.heading.cget("text"))
        labels = [widget.cget("text") for widget in descendants(self.app.template_page)
                  if isinstance(widget, ttk.Button)]
        start = labels.index("Select Highlighted")
        self.assertEqual(labels[start:start + 6], [
            "Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh",
        ])
        self.click(self.app.template_page, "Filter")
        window = self.app.dialogs[-1]
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.variables["BlockName"].set("Alpha")
        self.click(window, "Apply")
        self.assertEqual(self.app.template_list.tree.get_children(), (str(first),))
        self.click(self.app.template_page, "Refresh")
        self.assertEqual(self.app.template_list.tree.get_children(), (str(first),))
        self.click(self.app.template_page, "Set Selection")
        window = self.app.dialogs[-1]
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.variables["SetName"].set("Alpha only")
        self.click(window, "Save Current")
        saved = self.db.sets("Block Template")[0]
        self.assertEqual(self.db.set_members(saved["ID"], "Block Template"), [first])
        self.app.template_list.tree.selection_set(str(first))
        self.root.update()
        self.app.template_form.variables["Description"].set("Updated")
        self.click(self.app.template_page, "Update")
        self.assertEqual(self.db.get_template(first)["Description"], "Updated")
        self.click(self.app.template_page, "Delete")
        self.assertEqual(self.db.set_members(saved["ID"], "Block Template"), [])
        self.errors.assert_not_called()

    def test_edit_fabric_rules_per_placement(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placements = self.db.block_placements(block_id)
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Fabric Rules")
        window = self.app.dialogs[-1]
        for widget in descendants(window):
            if isinstance(widget, (ttk.Button, ttk.Entry, ttk.Combobox)):
                self.assertTrue(all(self.db.help_pair(*widget.help_key())), str(widget))
        chooser = next(widget for widget in descendants(window) if isinstance(widget, ttk.Combobox))
        chooser.set("Distinct")
        tree = next(widget for widget in descendants(window) if isinstance(widget, ttk.Treeview))
        entry = next(widget for widget in descendants(window)
                     if isinstance(widget, ttk.Entry) and not isinstance(widget, ttk.Combobox))
        for placement in placements:
            tree.selection_set(str(placement["ID"]))
            self.root.update()
            entry.delete(0, "end")
            entry.insert(0, "Same")
            self.click(window, "Apply Group")
        self.click(window, "Save Selection and Return")
        rule = self.db.block_fabric_rule(block_id)
        self.assertEqual(rule["mode"], "Distinct")
        self.assertEqual(rule["groups"], {p["ID"]: "Same" for p in placements})
        self.errors.assert_not_called()

    def test_multi_select_groups_preserve_mixed_values_and_apply_or_clear_together(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(NumberInBlock="3"))
        placements = self.db.block_placements(block_id)
        ids = tuple(str(p["ID"]) for p in placements)
        self.db.save_block_fabric_rule(block_id, 2, "Grouped",
                                       {placements[0]["ID"]: "First", placements[1]["ID"]: "Second"})
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Fabric Rules")
        window = self.app.dialogs[-1]
        tree = next(widget for widget in descendants(window) if isinstance(widget, ttk.Treeview))
        entry = next(widget for widget in descendants(window)
                     if isinstance(widget, ttk.Entry) and not isinstance(widget, ttk.Combobox))
        self.assertEqual(str(tree.cget("selectmode")), "extended")
        tree.selection_set(ids[:2])
        self.root.update()
        self.assertEqual(entry.get(), "")
        self.click(window, "Save Selection and Return")
        self.assertEqual(self.db.block_fabric_rule(block_id)["groups"],
                         {placements[0]["ID"]: "First", placements[1]["ID"]: "Second"})

        self.click(self.app.block_page, "Fabric Rules")
        window = self.app.dialogs[-1]
        tree = next(widget for widget in descendants(window) if isinstance(widget, ttk.Treeview))
        entry = next(widget for widget in descendants(window)
                     if isinstance(widget, ttk.Entry) and not isinstance(widget, ttk.Combobox))
        tree.selection_set(ids[0])
        self.root.update()
        entry.delete(0, "end")
        entry.insert(0, "Unapplied")
        self.confirm.return_value = False
        tree.selection_set(ids[1])
        self.root.update()
        self.assertEqual(tree.selection(), (ids[0],))
        self.assertEqual(entry.get(), "Unapplied")
        self.confirm.return_value = True
        entry.delete(0, "end")
        entry.insert(0, "First")
        tree.selection_set(ids[:2])
        self.root.update()
        entry.insert(0, "Together")
        self.click(window, "Apply Group")
        tree.selection_set(ids)
        self.root.update()
        entry.insert(0, "All")
        self.click(window, "Save Selection and Return")
        self.assertEqual(self.db.block_fabric_rule(block_id)["groups"], {p["ID"]: "All" for p in placements})

        self.click(self.app.block_page, "Fabric Rules")
        window = self.app.dialogs[-1]
        tree = next(widget for widget in descendants(window) if isinstance(widget, ttk.Treeview))
        entry = next(widget for widget in descendants(window)
                     if isinstance(widget, ttk.Entry) and not isinstance(widget, ttk.Combobox))
        tree.selection_set(ids[:2])
        self.root.update()
        entry.delete(0, "end")
        self.click(window, "Apply Group")
        self.click(window, "Save Selection and Return")
        self.assertEqual(self.db.block_fabric_rule(block_id)["groups"], {placements[2]["ID"]: "All"})
        self.errors.assert_not_called()

    def test_fabric_rules_groups_multiple_positions_selected_with_mouse(self):
        self.root.deiconify()
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placements = self.db.block_placements(block_id)
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Fabric Rules")
        window = self.app.dialogs[-1]
        tree = next(widget for widget in descendants(window) if isinstance(widget, ttk.Treeview))
        chooser = next(widget for widget in descendants(window) if isinstance(widget, ttk.Combobox))
        entry = next(widget for widget in descendants(window)
                     if isinstance(widget, ttk.Entry) and not isinstance(widget, ttk.Combobox))
        chooser.set("Grouped")
        for index, placement in enumerate(placements):
            x, y, width, height = tree.bbox(str(placement["ID"]))
            modifiers = 0x4 if index else 0
            tree.event_generate("<ButtonPress-1>", x=x + 5, y=y + height // 2, state=modifiers)
            tree.event_generate("<ButtonRelease-1>", x=x + 5, y=y + height // 2, state=modifiers)
            self.root.update()
        self.assertEqual(set(tree.selection()), {str(p["ID"]) for p in placements})
        entry.insert(0, "Wings")
        self.click(window, "Apply Group")
        self.click(window, "Save Selection and Return")
        self.assertEqual(self.db.block_fabric_rule(block_id)["groups"], {p["ID"]: "Wings" for p in placements})
        self.errors.assert_not_called()

    def test_parts_form_ranges_and_shape_sensitive_diameter(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Parts")
        window = self.app.dialogs[-1]
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        self.assertEqual(form.labels["MinimumColorValue"].cget("text"), "Min Color Val")
        self.assertEqual(form.labels["MaximumColorValue"].cget("text"), "Max Color Value")
        minimum = form.labels["MinimumColorValue"].grid_info()
        maximum = form.labels["MaximumColorValue"].grid_info()
        self.assertEqual(minimum["row"], maximum["row"])
        self.assertGreater(maximum["column"], minimum["column"])
        diameter = form.widgets["Diameter"]
        form.assign(part_entry(Shape="Circle", PartWidth="", PartLength="", Diameter="4",
                         MinimumColorValue="2", MaximumColorValue="8"))
        self.assertFalse(diameter.instate(("disabled",)))
        form.variables["Shape"].set("Semicircle")
        self.assertFalse(diameter.instate(("disabled",)))
        form.variables["Shape"].set("Rectangle")
        self.assertTrue(diameter.instate(("disabled",)))
        form.variables["Shape"].set("Circle")
        self.assertEqual(form.variables["Diameter"].get(), "4")
        self.click(window, "Add")
        saved = self.db.block_parts(block_id)[0]
        self.assertEqual((saved["Diameter"], saved["MinimumColorValue"], saved["MaximumColorValue"]),
                         (4_000_000, 2, 8))
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        listing.tree.selection_set(str(saved["ID"]))
        self.root.update()
        form.variables["Shape"].set("Rectangle")
        form.variables["PartWidth"].set("5")
        form.variables["PartLength"].set("10")
        form.variables["MaximumColorValue"].set("9")
        self.assertTrue(diameter.instate(("disabled",)))
        self.click(window, "Update")
        saved = self.db.block_parts(block_id)[0]
        self.assertEqual((saved["Diameter"], saved["MinimumColorValue"], saved["MaximumColorValue"]),
                         (None, 2, 9))
        self.errors.assert_not_called()

    def test_parts_list_columns_fit_and_align_values_in_both_views(self):
        self.root.deiconify()
        self.root.update()
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartName="Longer part name",
                                                 PartWidth="123.875", PartLength="10"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Parts")
        window = self.app.dialogs[-1]
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        self.assertEqual(listing.tree.heading("MinimumColorValue")["text"], "Min Col Val")
        self.assertEqual(listing.tree.heading("MaximumColorValue")["text"], "Max Col Val")
        numeric = {"ID", "MinimumColorValue", "MaximumColorValue", "SideA", "SideB", "SideC",
                   "Diameter", "PartWidth", "PartLength", "SlantOffset", "NumberInBlock"}
        for column in listing.columns:
            expected = "e" if column in numeric else "w"
            self.assertEqual(listing.tree.heading(column)["anchor"], expected)
            self.assertEqual(str(listing.tree.column(column, "anchor")), expected)
            self.assertFalse(listing.tree.column(column, "stretch"))
            self.assertEqual(listing.tree.column(column, "width"), listing.tree.column(column, "minwidth"))
        data_font = tkfont.nametofont("TkDefaultFont")
        self.assertGreaterEqual(listing.tree.column("PartWidth", "width"), data_font.measure("123 7/8"))
        self.assertGreater(listing.winfo_height(), 100)
        self.assertGreaterEqual(window.winfo_width(), sum(listing.tree.column(name, "width")
                                                          for name in listing.columns))
        self.click(window, "Close")
        template_id = self.db.add_template(block(BlockName="Template"))
        self.db.save_block_part(template_id, 1, part())
        self.app.show_screen("Block Template")
        self.app.refresh_templates(template_id)
        tree = self.app.template_part_list.tree
        self.assertEqual(tree.heading("MinimumColorValue")["text"], "Min Col Val")
        self.assertEqual(str(tree.column("Diameter", "anchor")), "e")
        self.errors.assert_not_called()

    def test_parts_listing_and_nested_fabric_rules_preserve_part_edits(self):
        block_id = self.db.add_block(block())
        part_id = self.db.save_block_part(
            block_id, 1, part(PartWidth="5.000001", MinimumColorValue="2", MaximumColorValue="8"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Parts")
        window = self.app.dialogs[-1]
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        columns = listing.columns
        values = listing.tree.item(str(part_id), "values")
        self.assertEqual(values[columns.index("PartWidth")], "5 1/8")
        self.assertEqual(values[columns.index("MinimumColorValue")], "2")
        self.assertEqual(values[columns.index("MaximumColorValue")], "8")
        self.assertEqual(listing.tree.heading("NumberInBlock")["text"], "Count")
        self.assertIn("rounded to 1/8 inch", listing.heading.cget("text"))
        listing.tree.selection_set(str(part_id))
        self.root.update()
        self.assertEqual(form.variables["PartWidth"].get(), "5.000001")
        form.variables["PartName"].set("Changed")
        self.click(window, "Fabric Rules")
        rules = self.app.dialogs[-1]
        chooser = next(widget for widget in descendants(rules) if isinstance(widget, ttk.Combobox))
        chooser.set("Grouped")
        self.click(rules, "Save Selection and Return")
        self.assertEqual(form.variables["PartName"].get(), "Changed")
        self.click(window, "Update")
        saved = self.db.block_parts(block_id)[0]
        self.assertEqual((saved["PartName"], saved["PartWidth"]), ("Changed", 5_000_001))
        self.assertEqual(self.db.block_fabric_rule(block_id)["mode"], "Grouped")
        self.errors.assert_not_called()

    def test_spiral_parts_allow_user_to_edit_center_value_range(self):
        block_id = self.db.create_block_template("Log Cabin (Spiral)", block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Parts")
        window = self.app.dialogs[-1]
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        center = next(row for row in self.db.block_parts(block_id) if row["PartName"] == "Center")
        listing.tree.selection_set(str(center["ID"]))
        self.root.update()
        form.variables["PartColor"].set("Blue")
        form.variables["MinimumColorValue"].set("3")
        form.variables["MaximumColorValue"].set("6")
        self.click(window, "Update")
        saved = next(row for row in self.db.block_parts(block_id) if row["ID"] == center["ID"])
        self.assertEqual((saved["PartColor"], saved["MinimumColorValue"], saved["MaximumColorValue"]),
                         ("Blue", 3, 6))
        self.errors.assert_not_called()

    def test_eligible_fabrics_dialog_observes_part_range_and_working_selection(self):
        block_id = self.db.create_block_template("Log Cabin (Spiral)", block())
        self.db.approve_block(block_id, 1)
        ids = [self.db.save_piece(fabric(FabricName=f"Value {value}", ColorValue=value))
               for value in ("1", "4", "5", "7", "10", "")]
        self.app.selected_ids = ids[:-2]
        self.app.show_screen("Quilt")
        quilt = self.db.add_quilt("Test")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.root.deiconify()
        self.root.update()
        page = self.app.quilt_page
        self.assertTrue(page.winfo_ismapped())
        choice = next(label for label, saved_id in self.app.approved_blocks.items() if saved_id == block_id)
        self.app.quilt_form.variables["ApprovedBlock"].set(choice)
        self.click(self.app.quilt_page, "Eligible Fabrics")
        window = self.app.dialogs[-1]
        self.root.update()
        self.assertEqual((window.winfo_rootx(), window.winfo_rooty()),
                         (page.winfo_rootx(), page.winfo_rooty()))
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        for side, expected in (("Inner top log", ids[:2]), ("Inner right log", [ids[3]]),
                               ("Center", ids[:4])):
            label = next(value for value in form.widgets["BlockPartChoice"].cget("values") if side in value)
            form.variables["BlockPartChoice"].set(label)
            form.widgets["BlockPartChoice"].event_generate("<<ComboboxSelected>>")
            self.root.update()
            self.assertEqual(set(listing.tree.get_children()), set(map(str, expected)))
        for widget in descendants(window):
            if isinstance(widget, (ttk.Button, ttk.Entry)):
                self.assertTrue(all(self.db.help_pair(*widget.help_key())), str(widget))
        self.errors.assert_not_called()

    def test_four_patch_maps_used_colors_and_saves_part_assignments(self):
        block_id = self.db.create_block_template("Four Patch", block())
        self.db.approve_block(block_id, 1)
        parts = self.db.block_parts(block_id)
        self.assertEqual(len(parts), 2)
        self.assertEqual(sum(p["NumberInBlock"] for p in parts), 4)
        red_a = self.db.save_piece(fabric(FabricName="Red A", Color="Red", UsableWidth="12", UsableLength="12"))
        red_b = self.db.save_piece(fabric(FabricName="Red B", Color="Red", UsableWidth="12", UsableLength="12"))
        yellow = self.db.save_piece(fabric(FabricName="Yellow", Color="Yellow", UsableWidth="12", UsableLength="12"))
        quilt = self.db.add_quilt("Four patch quilt")
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.root.deiconify()
        self.root.update()
        page = self.app.quilt_page
        self.assertTrue(page.winfo_ismapped())
        choice = next(label for label, saved_id in self.app.approved_blocks.items() if saved_id == block_id)
        self.app.quilt_form.variables["ApprovedBlock"].set(choice)
        self.click(self.app.quilt_page, "Add / Update Block")
        self.assertTrue({"Red", "Yellow", ADD_ITEM} <= set(
            self.app.quilt_form.widgets["PartColor"].cget("values")))
        self.assertIn("Unmapped colors: Red, Yellow", self.app.quilt_summary.cget("text"))
        for color in ("Red", "Yellow"):
            self.app.quilt_form.variables["PartColor"].set(color)
            self.app.quilt_form.variables["InventoryColor"].set(color)
            self.click(self.app.quilt_page, "Map Color")
        self.click(self.app.quilt_page, "Eligible Fabrics")
        window = self.app.dialogs[-1]
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        for color, piece_id in (("Red", red_b), ("Yellow", yellow)):
            label = next(value for value in form.widgets["BlockPartChoice"].cget("values")
                         if value.startswith(f"Group: {color} "))
            form.variables["BlockPartChoice"].set(label)
            form.widgets["BlockPartChoice"].event_generate("<<ComboboxSelected>>")
            self.root.update()
            self.assertEqual(listing.tree.set(str(piece_id), "FabricName"),
                             self.db.get_piece(piece_id)["FabricName"])
            self.assertEqual(listing.tree.set(str(piece_id), "ID"), str(piece_id))
            listing.tree.selection_set(str(piece_id))
            self.click(window, "Assign Fabric")
            self.assertEqual(listing.tree.set(str(piece_id), "Assigned"), "Yes")
        self.assertTrue(self.app.unfinished())
        self.click(window, "Save Selection and Return")
        self.assertFalse(window.winfo_exists())
        colors = {p["ID"]: p["PartColor"] for p in parts}
        expected = {p["ID"]: [red_b if colors[p["BlockPartID"]] == "Red" else yellow]
                    for p in self.db.block_placements(block_id)}
        self.assertEqual(self.db.quilt_placement_fabrics(quilt), expected)
        self.assertIn("Positions without fabric assignments", self.app.quilt_summary.cget("text"))
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, self.app.quilt_revision))
        self.assertEqual({source["source"]["ID"] for source in plan["PlanData"]["sources"]}, {red_b, yellow})
        self.assertNotIn(red_a, {source["source"]["ID"] for source in plan["PlanData"]["sources"]})
        self.app.selected_ids = [red_a, yellow]
        self.click(self.app.quilt_page, "Eligible Fabrics")
        window = self.app.dialogs[-1]
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        label = next(value for value in form.widgets["BlockPartChoice"].cget("values")
                     if value.startswith("Group: Red "))
        form.variables["BlockPartChoice"].set(label)
        form.widgets["BlockPartChoice"].event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(listing.tree.set(str(red_b), "Assigned"), "Yes")
        self.assertIn("Outside available", listing.tree.set(str(red_b), "Eligibility"))
        listing.tree.selection_set(str(red_b))
        self.click(window, "Remove Assignment")
        self.click(window, "Save Selection and Return")
        red_part_id = next(p["ID"] for p in parts if p["PartColor"] == "Red")
        for placement in self.db.block_placements(block_id):
            if placement["BlockPartID"] == red_part_id:
                self.assertNotIn(placement["ID"], self.db.quilt_placement_fabrics(quilt))
        existing_plans = len(self.db.quilt_plans(quilt))
        with patch("quilting.quilt_ui.messagebox.askyesno", return_value=False) as warning:
            self.click(self.app.quilt_page, "Plan Quilt")
        self.assertIn("Positions without assignments: 2", warning.call_args.args[1])
        self.assertEqual(len(self.db.quilt_plans(quilt)), existing_plans)
        self.errors.assert_not_called()

    def test_assignment_cancel_and_navigation_guard_discard_unsaved_changes(self):
        block_id = self.db.create_block_template("Four Patch", block())
        self.db.approve_block(block_id, 1)
        source = self.db.save_piece(fabric(Color="Red"))
        quilt = self.db.add_quilt("Test")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.app.quilt_form.variables["ApprovedBlock"].set(next(
            name for name, value in self.app.approved_blocks.items() if value == block_id))
        self.click(self.app.quilt_page, "Eligible Fabrics")
        self.assertEqual(self.app.quilt_initial["ApprovedBlock"],
                         self.app.quilt_form.variables["ApprovedBlock"].get())
        window = self.app.dialogs[-1]
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        listing.tree.selection_set(str(source))
        self.click(window, "Assign Fabric")
        with patch("quilting.quilt_ui.messagebox.askyesno", return_value=False):
            self.click(window, "Cancel")
            self.assertTrue(window.winfo_exists())
            self.app.show_screen("Fabric")
            self.assertEqual(self.app.current, "Quilt")
        self.click(window, "Cancel")
        self.assertEqual(self.db.quilt_placement_fabrics(quilt), {})
        self.errors.assert_not_called()

    def test_assignment_picker_separates_groups_and_ungrouped_instances(self):
        block_id = self.db.add_block(block(FinishedWidth="9"))
        self.db.save_block_part(block_id, 1, part(PartWidth="3", NumberInBlock="3"))
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, placements[1]["ID"], 3_000_000, 0, 0, False)
        self.db.save_block_placement(block_id, 3, placements[2]["ID"], 6_000_000, 0, 0, False)
        self.db.save_block_fabric_rule(block_id, 4, "Grouped",
                                       {placements[0]["ID"]: "A", placements[1]["ID"]: "B"})
        self.db.approve_block(block_id, 5)
        sources = [self.db.save_piece(fabric(FabricName=f"Choice {i}", Color="Red"))
                   for i in range(3)]
        quilt = self.db.add_quilt("Separate groups")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.app.quilt_form.variables["ApprovedBlock"].set(next(
            name for name, value in self.app.approved_blocks.items() if value == block_id))
        self.click(self.app.quilt_page, "Eligible Fabrics")
        window = self.app.dialogs[-1]
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        labels = form.widgets["BlockPartChoice"].cget("values")
        for prefix, source in zip(("Group: A ", "Group: B ", "Ungrouped:"), sources):
            form.variables["BlockPartChoice"].set(next(label for label in labels if label.startswith(prefix)))
            form.widgets["BlockPartChoice"].event_generate("<<ComboboxSelected>>")
            self.root.update()
            listing.tree.selection_set(str(source))
            self.click(window, "Assign Fabric")
        self.click(window, "Save Selection and Return")
        self.assertEqual(self.db.quilt_placement_fabrics(quilt),
                         {placement["ID"]: [source] for placement, source in zip(placements, sources)})
        self.errors.assert_not_called()

    def test_group_assignment_can_use_same_named_pieces_with_different_value_ranges(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartName="Light", NumberInBlock="1",
                                                   MinimumColorValue="1", MaximumColorValue="3"))
        self.db.save_block_part(block_id, 2, part(PartName="Dark", NumberInBlock="1",
                                                   MinimumColorValue="8", MaximumColorValue="10"))
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 3, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.save_block_fabric_rule(block_id, 4, "Grouped", {p["ID"]: "Same" for p in placements})
        self.db.approve_block(block_id, 5)
        sources = [self.db.save_piece(fabric(FabricName="Same", Color="Red", ColorValue=value,
                                              UsableWidth="6", UsableLength="11")) for value in ("2", "9")]
        quilt = self.db.add_quilt("Mixed values")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        self.app.show_screen("Quilt")
        self.app.refresh_quilts()
        self.app.load_quilt(quilt)
        self.app.quilt_form.variables["ApprovedBlock"].set(next(
            name for name, value in self.app.approved_blocks.items() if value == block_id))
        self.click(self.app.quilt_page, "Eligible Fabrics")
        window = self.app.dialogs[-1]
        listing = next(child for child in window.winfo_children() if isinstance(child, RecordList))
        self.assertEqual(set(listing.tree.get_children()), set(map(str, sources)))
        listing.tree.selection_set(tuple(map(str, sources)))
        self.click(window, "Assign Fabric")
        self.click(window, "Save Selection and Return")
        plan = self.db.get_quilt_plan(self.db.create_quilt_plan(quilt, self.app.quilt_revision))["PlanData"]
        self.assertEqual({entry["source"]["ID"] for entry in plan["sources"]}, set(sources))
        self.errors.assert_not_called()

    def test_scale_displays_plain_percentage_without_changing_values_or_range(self):
        scales = ("1", "100", "500", "500.25", "10000", "0.1", "123.123456789012345")
        ids = [self.db.add_block(block(BlockName=f"Scale {scale}", Scale=scale)) for scale in scales]
        self.app.refresh_blocks()
        self.assertEqual(self.app.block_list.tree.heading("Scale")["text"], "Scale (%)")
        for block_id, scale in zip(ids, scales):
            with self.subTest(scale=scale):
                self.assertEqual(self.app.block_list.tree.set(str(block_id), "Scale"), f"{scale}%")
                self.app.block_list.tree.selection_set(str(block_id))
                self.root.update()
                self.assertEqual(self.app.block_form.variables["Scale"].get(), scale)
        self.assertEqual(self.app.block_form.labels["Scale"].cget("text"), "Scale (%)")
        self.assertGreaterEqual(
            self.app.block_list.tree.column("Scale", "width"),
            tkfont.nametofont("TkDefaultFont").measure("123.123456789012345%"),
        )
        self.assertEqual([row["ID"] for row in self.db.blocks(sort=(("Scale", "asc"),))],
                         [ids[i] for i in (5, 0, 1, 6, 2, 3, 4)])
        self.errors.assert_not_called()

    def test_stale_block_error_gives_refresh_steps_and_preserves_unsaved_input(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        other = Database(self.db.path)
        try:
            other.update_block(block_id, 1, block(BlockName="Changed elsewhere"))
        finally:
            other.close()
        self.app.block_form.variables["Description"].set("Unsaved work")
        self.click(self.app.block_page, "Update")
        message = self.errors.call_args.args[1]
        self.assertIn("Error ID: 7", message)
        self.assertIn("choose Refresh", message)
        self.assertIn("Select the block again", message)
        self.assertEqual(self.app.block_form.variables["Description"].get(), "Unsaved work")
        self.assertEqual(self.db.get_block(block_id)["BlockName"], "Changed elsewhere")
        self.click(self.app.block_page, "Refresh")
        self.app.block_list.tree.selection_set(str(block_id))
        self.root.update()
        self.app.block_form.variables["Description"].set("Re-entered")
        self.click(self.app.block_page, "Update")
        self.assertEqual(self.db.get_block(block_id)["Description"], "Re-entered")

    def test_approved_block_error_explains_new_version(self):
        block_id = self.db.create_block_template("Flying Geese", block())
        self.db.approve_block(block_id, 1)
        self.app.refresh_blocks(block_id)
        self.app.block_form.variables["Description"].set("Requested edit")
        self.click(self.app.block_page, "Update")
        message = self.errors.call_args.args[1]
        self.assertIn("Error ID: 7", message)
        self.assertIn("Approved", message)
        self.assertIn("New Version", message)
        self.assertEqual(self.app.block_form.variables["Description"].get(), "Requested edit")
        self.click(self.app.block_page, "New Version")
        self.assertNotEqual(self.app.block_id, block_id)
        self.assertEqual(self.db.get_block(self.app.block_id)["Status"], "Draft")
        self.app.block_form.variables["Description"].set("New draft edit")
        self.click(self.app.block_page, "Update")
        self.assertEqual(self.db.get_block(self.app.block_id)["Description"], "New draft edit")

    def test_opening_parts_does_not_replace_loaded_revision_after_external_change(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        other = Database(self.db.path)
        try:
            other.update_block(block_id, 1, block(BlockName="Changed elsewhere"))
        finally:
            other.close()
        self.click(self.app.block_page, "Parts")
        window = self.app.dialogs[-1]
        form = next(child for child in window.winfo_children() if isinstance(child, Form))
        form.assign(part_entry())
        self.click(window, "Add")
        self.assertIn("choose Refresh", self.errors.call_args.args[1])
        self.assertEqual(self.db.block_parts(block_id), [])
        self.assertEqual(form.variables["PartName"].get(), part()["PartName"])
        self.assertEqual(self.db.get_block(block_id)["BlockName"], "Changed elsewhere")

    def test_approve_with_unsaved_block_details_explains_how_to_proceed(self):
        block_id = self.db.create_block_template("Flying Geese", block())
        self.app.refresh_blocks(block_id)
        self.app.block_form.variables["Description"].set("Unsaved")
        self.click(self.app.block_page, "Approve")
        message = self.errors.call_args.args[1]
        self.assertIn("unsaved details", message)
        self.assertIn("Choose Update", message)
        self.assertEqual(self.db.get_block(block_id)["Status"], "Draft")

    def test_print_sketch_escapes_text_and_includes_cut_outlines(self):
        block_id = self.db.add_block(block(BlockName="<Block>"))
        self.db.save_block_part(block_id, 1, part(PartName="<Panel>", PartWidth="5.01"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        path = Path(self.temp.name) / "sketch.html"
        path.write_text("Old sketch")
        with patch("quilting.block_ui.filedialog.asksaveasfilename", return_value=str(path)) as save, \
                patch("quilting.block_ui.webbrowser.open", return_value=True) as browser:
            self.click(window, "Print Sketch")
        self.assertTrue(save.call_args.kwargs["confirmoverwrite"])
        browser.assert_called_once_with(path.as_uri())
        report = path.read_text()
        self.assertIn("&lt;Block&gt;", report)
        self.assertIn("&lt;Panel&gt;", report)
        self.assertIn("Cutting outlines", report)
        self.assertIn("~5 9/16 x 10 1/2", report)
        self.assertIn("~ marks cut dimensions rounded up", report)
        self.assertIn("Parts overlap", report)
        self.assertIn("Labels: part ID / instance number", report)
        self.assertIn('fill="#fffde7"', report)
        self.assertIn('stroke="white" stroke-width="2"', report)
        self.errors.assert_not_called()

    def test_dark_block_sketch_has_contrasting_boundaries_and_labels(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartColor="Black"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        canvas = next(widget for widget in descendants(window)
                      if isinstance(widget, tk.Canvas) and widget.find_withtag("placement"))
        items = canvas.find_all()
        self.assertTrue(any(canvas.type(item) == "polygon" and canvas.itemcget(item, "outline") == "white"
                            for item in items))
        self.assertTrue(any(canvas.type(item) == "rectangle" and canvas.itemcget(item, "fill") == "#fffde7"
                            for item in items))
        self.assertTrue(any("part ID / instance" in widget.cget("text") for widget in descendants(window)
                            if isinstance(widget, ttk.Label)))
        self.errors.assert_not_called()

    def test_sketch_drag_updates_selected_placement_without_saving_until_requested(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()
        canvas = next(widget for widget in descendants(window)
                      if isinstance(widget, tk.Canvas) and widget.find_withtag("placement"))
        self.assertTrue(canvas.winfo_ismapped(), f"canvas unmapped: {canvas.winfo_geometry()}")
        buttons = [widget for widget in descendants(window)
                   if isinstance(widget, ttk.Button) and widget.cget("text") in ("1", "2")]
        self.assertEqual(len(buttons), 2)
        second = next(p for p in self.db.block_placements(block_id) if p["Instance"] == 2)
        buttons[1].invoke()
        self.root.update()
        polygon = next(item for item in canvas.find_withtag(f"placement-{second['ID']}")
                       if canvas.type(item) == "polygon" and canvas.itemcget(item, "fill"))
        left, top, right, bottom = canvas.bbox(polygon)
        start = ((left + right) // 2, (top + bottom) // 2)
        factor = min((canvas.winfo_width() - 30) / 10, (canvas.winfo_height() - 30) / 10)
        delta = round(5 * factor)
        canvas.event_generate("<ButtonPress-1>", x=start[0], y=start[1], when="now")
        self.root.update()
        canvas.event_generate("<B1-Motion>", state=0x100, x=start[0] + delta, y=start[1], when="now")
        self.root.update()
        form = next(widget for widget in descendants(window) if isinstance(widget, Form))
        self.assertAlmostEqual(float(form.variables["PositionX"].get()), 5, delta=1 / factor)
        canvas.event_generate("<ButtonRelease-1>", x=start[0] + delta, y=start[1])
        self.root.update()
        self.assertEqual(self.db.block_placements(block_id)[1]["X"], 0)
        self.assertEqual(form.variables["PositionX"].get(), "5")
        self.click(window, "Save Changes")
        self.assertEqual(self.db.block_placements(block_id)[1]["X"], 5_000_000)
        self.assertTrue(canvas.find_withtag("grid"))
        self.errors.assert_not_called()

    def test_sketch_stages_multiple_edits_prints_and_saves_together(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartLength="5", NumberInBlock="4"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        form = next(child for child in descendants(window) if isinstance(child, Form)
                    and "Placement" in child.variables)
        self.click(window, "1")
        form.variables["PositionX"].set("5")
        self.click(window, "2")
        form.variables["PositionY"].set("5")
        self.click(window, "3")
        form.variables["PositionX"].set("5")
        form.variables["PositionY"].set("5")
        form.variables["Mirror"].set("Yes")
        self.confirm.assert_not_called()
        self.assertTrue(self.app.unfinished())
        self.assertTrue(all(p["X"] == p["Y"] == 0 for p in self.db.block_placements(block_id)))
        path = Path(self.temp.name) / "working.html"
        with patch("quilting.block_ui.filedialog.asksaveasfilename", return_value=str(path)), \
                patch("quilting.block_ui.webbrowser.open", return_value=True):
            self.click(window, "Print Sketch")
        self.assertIn("Layout is valid.", path.read_text())
        self.click(window, "4")
        self.assertEqual(self.db.get_block(block_id)["Revision"], 2)
        self.click(window, "Save Changes")
        saved = self.db.block_placements(block_id)
        self.assertEqual([(p["X"], p["Y"]) for p in saved],
                         [(5_000_000, 0), (0, 5_000_000), (5_000_000, 5_000_000), (0, 0)])
        self.assertTrue(saved[2]["Mirrored"])
        self.assertEqual(self.db.get_block(block_id)["Revision"], 3)
        self.assertFalse(self.app.unfinished())
        self.errors.assert_not_called()

    def test_sketch_rejects_bad_entry_and_confirms_discard_of_staged_changes(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartLength="5", NumberInBlock="4"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        form = next(child for child in descendants(window) if isinstance(child, Form)
                    and "Placement" in child.variables)
        self.click(window, "1")
        form.variables["PositionX"].set("invalid")
        self.click(window, "2")
        self.assertEqual(form.variables["Placement"].get(), form.widgets["Placement"].cget("values")[0])
        self.assertEqual(form.variables["PositionX"].get(), "invalid")
        self.errors.assert_called_once()
        form.variables["PositionX"].set("5")
        self.click(window, "2")
        self.confirm.return_value = False
        self.click(window, "Close")
        self.assertTrue(window.winfo_exists())
        self.assertTrue(self.app.unfinished())
        self.confirm.return_value = True
        self.click(window, "Close")
        self.assertEqual(self.db.block_placements(block_id)[0]["X"], 0)

    def test_sketch_can_drag_multiple_stacked_instances_before_save(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartLength="5", NumberInBlock="4"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("placement"))
        placements = self.db.block_placements(block_id)
        for number, (dx, dy) in enumerate(((5, 0), (0, 5)), 1):
            self.click(window, str(number))
            polygon = next(item for item in canvas.find_withtag(f"placement-{placements[number - 1]['ID']}")
                           if canvas.type(item) == "polygon" and canvas.itemcget(item, "fill"))
            left, top, right, bottom = canvas.bbox(polygon)
            x, y = (left + right) // 2, (top + bottom) // 2
            factor = min((canvas.winfo_width() - 30) / 10, (canvas.winfo_height() - 30) / 10)
            end_x, end_y = x + round(dx * factor), y + round(dy * factor)
            canvas.event_generate("<ButtonPress-1>", x=x, y=y, when="now")
            canvas.event_generate("<B1-Motion>", state=0x100, x=end_x, y=end_y, when="now")
            canvas.event_generate("<ButtonRelease-1>", x=end_x, y=end_y, when="now")
            self.root.update()
        self.assertEqual([(p["X"], p["Y"]) for p in self.db.block_placements(block_id)], [(0, 0)] * 4)
        self.confirm.assert_not_called()
        self.click(window, "Save Changes")
        saved = self.db.block_placements(block_id)
        self.assertEqual([(p["X"], p["Y"]) for p in saved[:2]], [(5_000_000, 0), (0, 5_000_000)])
        self.assertEqual(self.db.get_block(block_id)["Revision"], 3)
        self.errors.assert_not_called()

    def test_sketch_stages_exact_edge_join_before_other_changes(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="4", PartLength="2.03", NumberInBlock="1"))
        self.db.save_block_part(block_id, 2, part(
            Shape="Equilateral Triangle", PartWidth="", PartLength="", SideA="4", SideB="4", SideC="4",
            NumberInBlock="1"))
        self.db.save_block_part(block_id, 3, part(PartName="Extra", PartWidth="2", PartLength="2",
                                                  NumberInBlock="1"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        form = next(child for child in descendants(window) if isinstance(child, Form)
                    and "Placement" in child.variables)
        self.click(window, "2")
        form.variables["PositionY"].set("2.06")
        self.click(window, "3")
        form.variables["PositionX"].set("5.19")
        form.variables["PositionY"].set("5.19")
        self.click(window, "Save Changes")
        saved = self.db.block_placements(block_id)
        self.assertEqual((saved[1]["X"], saved[1]["Y"]), (0, 2_030_000))
        self.assertEqual((saved[2]["X"], saved[2]["Y"]), (5_250_000, 5_250_000))
        self.click(window, "Close")
        self.assertFalse(self.confirm.called)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        form = next(child for child in descendants(window) if isinstance(child, Form)
                    and "Placement" in child.variables)
        self.click(window, "2")
        self.assertEqual(form.variables["PositionY"].get(), "2.03")
        self.errors.assert_not_called()

    def test_grid_settings_are_independent_session_controls_and_rotation_error_is_clear(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(NumberInBlock="1", PartWidth="2", PartLength="2"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()
        form = next(w for w in descendants(window) if isinstance(w, Form) and "Placement" in w.variables)
        settings = next(w for w in window.winfo_children() if isinstance(w, Form) and "GridSize" in w.variables)
        legend = next(w for w in window.winfo_children() if isinstance(w, ttk.Label) and "Grid:" in w.cget("text"))
        self.assertIn("Grid: 1 in;", legend.cget("text"))
        self.assertIn("Snap: 1/8 in", legend.cget("text"))
        settings.variables["GridSize"].set("1/2")
        settings.variables["SnapSize"].set("1/4")
        self.assertIn("Grid: 1/2 in;", legend.cget("text"))
        self.assertIn("Snap: 1/4 in", legend.cget("text"))
        self.assertFalse(self.app.unfinished())
        self.click(window, "1")
        for rotation in ("-90", "360", "2.5", "bad"):
            form.variables["Rotation"].set(rotation)
            self.click(window, "Save Changes")
            self.assertIn("Rotation must be a whole number between 0 and 359", self.errors.call_args.args[1])
            self.assertNotIn("Choose a value from the list", self.errors.call_args.args[1])
        form.variables["Rotation"].set("270")
        form.variables["PositionX"].set("1.14")
        form.variables["PositionY"].set("1.14")
        self.click(window, "Save Changes")
        saved = self.db.block_placements(block_id)[0]
        self.assertEqual((saved["X"], saved["Y"], saved["Rotation"]), (1_250_000, 1_250_000, 270))
        self.click(window, "Close")
        self.confirm.assert_not_called()
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        settings = next(w for w in window.winfo_children() if isinstance(w, Form) and "GridSize" in w.variables)
        self.assertEqual(settings.values(), {"GridSize": "Auto", "SnapSize": "1/8"})

    def test_auto_grid_never_uses_eighth_inch_visible_lines(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="2 1/8", NumberInBlock="1"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        legend = next(w for w in window.winfo_children() if isinstance(w, ttk.Label) and "Grid:" in w.cget("text"))
        self.assertIn("Grid: 1/4 in;", legend.cget("text"))
        self.assertIn("Snap: 1/8 in", legend.cget("text"))

    def test_grid_legend_tracks_actual_line_spacing_when_sketch_resizes(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(NumberInBlock="1"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        settings = next(w for w in window.winfo_children() if isinstance(w, Form) and "GridSize" in w.variables)
        legend = next(w for w in window.winfo_children() if isinstance(w, ttk.Label) and "Grid:" in w.cget("text"))
        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("grid"))
        self.assertEqual(tuple(settings.widgets["GridSize"].cget("values")), ("Auto", "1", "1/2", "1/4"))
        settings.variables["GridSize"].set("1/4")
        spacings = []
        for geometry in ("700x500", "1100x900"):
            window.geometry(geometry)
            self.root.update()
            text = legend.cget("text")
            visible = text.split("Visible lines: ", 1)[1].split(" in", 1)[0]
            spacing = measurement(visible, "GridSize") / 1_000_000
            lines = [canvas.coords(item) for item in canvas.find_withtag("grid")
                     if canvas.coords(item)[0] == canvas.coords(item)[2]]
            factor = min((max(canvas.winfo_width(), 100) - 30) / 10,
                         (max(canvas.winfo_height(), 100) - 30) / 10)
            self.assertAlmostEqual(lines[1][0] - lines[0][0], spacing * factor)
            self.assertIn(spacing, (0.25, 0.5, 1))
            self.assertIn("Grid: 1/4 in;", text)
            self.assertIn("Snap: 1/8 in", text)
            spacings.append(spacing)
        self.assertGreater(spacings[0], spacings[1])

    def test_sketch_emphasizes_nominal_inch_grid_lines_and_orders_screen_buttons(self):
        scale = 0.8
        block_id = self.db.add_block(block(Scale="80"))
        self.db.save_block_part(block_id, 1, part(NumberInBlock="1"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()

        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("grid-major"))
        major_lines = canvas.find_withtag("grid-major")
        vertical = [item for item in major_lines if canvas.coords(item)[0] == canvas.coords(item)[2]]
        horizontal = [item for item in major_lines if canvas.coords(item)[1] == canvas.coords(item)[3]]
        factor = min((max(canvas.winfo_width(), 100) - 30) / 8,
                     (max(canvas.winfo_height(), 100) - 30) / 8)
        self.assertEqual(len(vertical), 11)
        self.assertEqual(len(horizontal), 11)
        for inch, item in enumerate(vertical):
            self.assertAlmostEqual(canvas.coords(item)[0], 15 + inch * scale * factor)
            self.assertEqual(canvas.itemcget(item, "fill"), "black")
            self.assertEqual(float(canvas.itemcget(item, "width")), 2)
        for inch, item in enumerate(horizontal):
            self.assertAlmostEqual(canvas.coords(item)[1], 15 + inch * scale * factor)
            self.assertEqual(canvas.itemcget(item, "fill"), "black")
            self.assertEqual(float(canvas.itemcget(item, "width")), 2)

        buttons = window.nav.buttons["Screen Help"].master.pack_slaves()
        self.assertEqual(tuple(button.cget("text") for button in buttons),
                         ("Full Screen", "Partial Screen", "Screen Help"))

    def test_sketch_shows_new_instances_in_right_tray_with_controls_in_sidebar(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(NumberInBlock="2"), unplaced=True)
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()

        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        outline = canvas.coords(canvas.find_withtag("block-outline")[0])
        placements = self.db.block_placements(block_id)
        first = placements[0]
        tray = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("tray-icon"))
        polygon = next(item for item in tray.find_withtag(f"placement-{first['ID']}")
                       if tray.type(item) == "polygon")
        self.assertGreater(tray.winfo_rootx(), canvas.winfo_rootx() + outline[2])
        self.assertLessEqual(tray.bbox(polygon)[2] - tray.bbox(polygon)[0], 46)
        path = Path(self.temp.name) / "tray.html"
        with patch("quilting.block_ui.filedialog.asksaveasfilename", return_value=str(path)), \
                patch("quilting.block_ui.webbrowser.open", return_value=True):
            self.click(window, "Print Sketch")
        self.assertIn('stroke-dasharray="4,4"', path.read_text())
        self.assertIn("Parts extend outside the block.", path.read_text())

        form = next(w for w in descendants(window) if isinstance(w, Form) and "Placement" in w.variables)
        self.assertGreater(form.winfo_rootx(), canvas.winfo_rootx())
        for label in ("Save Changes", "Print Sketch", "Close"):
            button = next(w for w in descendants(window)
                          if isinstance(w, ttk.Button) and w.cget("text") == label)
            self.assertGreater(button.winfo_rootx(), canvas.winfo_rootx())

        self.click(window, "1")
        polygon = next(item for item in tray.find_withtag(f"placement-{first['ID']}")
                       if tray.type(item) == "polygon")
        left, top, right, bottom = tray.bbox(polygon)
        target_x = round(outline[0] + (outline[2] - outline[0]) / 4)
        target_y = round(outline[1] + (outline[3] - outline[1]) / 2)
        start_x, start_y = (left + right) // 2, (top + bottom) // 2
        tray.event_generate("<ButtonPress-1>", x=start_x, y=start_y, when="now")
        x = canvas.winfo_rootx() + target_x - tray.winfo_rootx()
        y = canvas.winfo_rooty() + target_y - tray.winfo_rooty()
        tray.event_generate("<B1-Motion>", state=0x100, x=x, y=y, when="now")
        preview = next(item for item in canvas.find_withtag(f"placement-{first['ID']}")
                       if canvas.type(item) == "polygon" and canvas.itemcget(item, "fill"))
        coords = canvas.coords(preview)
        self.assertAlmostEqual(max(coords[0::2]) - min(coords[0::2]), (outline[2] - outline[0]) / 2)
        self.assertAlmostEqual(max(coords[1::2]) - min(coords[1::2]), outline[3] - outline[1])
        tray.event_generate("<ButtonRelease-1>", x=x, y=y, when="now")
        self.root.update()
        self.click(window, "Save Changes")
        self.assertLess(self.db.block_placements(block_id)[0]["X"], 10_000_000)
        self.errors.assert_not_called()

    def test_lift_rotate_revert_and_place_without_rotating_into_other_parts(self):
        block_id = self.db.add_block(block(FinishedWidth="4", FinishedLength="4"))
        self.db.save_block_part(block_id, 1, part(PartWidth="2", PartLength="4", NumberInBlock="1"))
        self.db.save_block_part(block_id, 2, part(PartName="Other", PartWidth="2", PartLength="2",
                                                  NumberInBlock="1"))
        initial = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 3, initial[1]["ID"], 2_000_000, 0, 0, False)
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        form = next(w for w in descendants(window) if isinstance(w, Form) and "Placement" in w.variables)
        self.click(window, "1")
        self.click(window, "Return to Tray")
        self.assertEqual(self.db.block_placements(block_id)[0]["X"], 0)
        self.click(window, "Revert Part")
        self.assertTrue(canvas.find_withtag(f"placement-{initial[0]['ID']}"))
        self.click(window, "Return to Tray")
        form.variables["Rotation"].set("90")
        tray = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("tray-icon"))
        icon = next(item for item in tray.find_withtag(f"placement-{initial[0]['ID']}")
                    if tray.type(item) == "polygon")
        left, top, right, bottom = tray.bbox(icon)
        tray.event_generate("<ButtonPress-1>", x=(left + right) // 2, y=(top + bottom) // 2, when="now")
        tray.event_generate("<B1-Motion>", state=0x100, x=200, y=20, when="now")
        tray.event_generate("<ButtonRelease-1>", x=200, y=20, when="now")
        self.assertEqual(form.variables["Rotation"].get(), "90")
        self.assertTrue(tray.find_withtag(f"placement-{initial[0]['ID']}"))
        icon = next(item for item in tray.find_withtag(f"placement-{initial[0]['ID']}")
                    if tray.type(item) == "polygon")
        left, top, right, bottom = tray.bbox(icon)
        tray.event_generate("<ButtonPress-1>", x=(left + right) // 2, y=(top + bottom) // 2, when="now")
        bounds = canvas.coords(canvas.find_withtag("block-outline")[0])
        target_x = round((bounds[0] + bounds[2]) / 2)
        target_y = round(bounds[1] + (bounds[3] - bounds[1]) * 3 / 4)
        x = canvas.winfo_rootx() + target_x - tray.winfo_rootx()
        y = canvas.winfo_rooty() + target_y - tray.winfo_rooty()
        tray.event_generate("<B1-Motion>", state=0x100, x=x, y=y, when="now")
        tray.event_generate("<ButtonRelease-1>", x=x, y=y, when="now")
        self.root.update()
        self.assertEqual(self.db.block_placements(block_id)[0]["Rotation"], 0)
        self.click(window, "Save Changes")
        placed = self.db.block_placements(block_id)[0]
        self.assertEqual((placed["X"], placed["Y"], placed["Rotation"]), (0, 2_000_000, 90))
        self.errors.assert_not_called()

    def test_many_tray_icons_scroll_without_shrinking_the_grid_and_rotation_persists(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="5", PartLength="10", NumberInBlock="40"),
                                unplaced=True)
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        tray = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("tray-icon"))
        bounds = canvas.coords(canvas.find_withtag("block-outline")[0])
        self.assertAlmostEqual(bounds[2] - bounds[0],
                               min(canvas.winfo_width() - 30, canvas.winfo_height() - 30))
        self.assertGreater(float(tray.cget("scrollregion").split()[-1]), tray.winfo_height())
        path = Path(self.temp.name) / "many-tray-parts.html"
        with patch("quilting.block_ui.filedialog.asksaveasfilename", return_value=str(path)), \
                patch("quilting.block_ui.webbrowser.open", return_value=True):
            self.click(window, "Print Sketch")
        self.assertIn('width="500.0" height="500.0" fill="none" stroke="#444"', path.read_text())
        self.click(window, "1")
        form = next(w for w in descendants(window) if isinstance(w, Form) and "Placement" in w.variables)
        form.variables["Rotation"].set("90")
        self.click(window, "Save Changes")
        self.assertEqual(self.db.block_placements(block_id)[0]["Rotation"], 90)
        self.click(window, "Close")
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        self.click(window, "1")
        form = next(w for w in descendants(window) if isinstance(w, Form) and "Placement" in w.variables)
        self.assertEqual(form.variables["Rotation"].get(), "90")
        self.errors.assert_not_called()

    def test_dragging_equilateral_snaps_to_eighth_inch(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(
            Shape="Equilateral Triangle", PartWidth="", PartLength="", SideA="4", SideB="4", SideC="4",
            NumberInBlock="1"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("placement"))
        polygon = next(item for item in canvas.find_withtag("placement")
                       if canvas.type(item) == "polygon" and canvas.itemcget(item, "fill"))
        left, top, right, bottom = canvas.bbox(polygon)
        x, y = (left + right) // 2, (top + bottom) // 2
        factor = min((canvas.winfo_width() - 30) / 10, (canvas.winfo_height() - 30) / 10)
        dx, dy = round(1.22 * factor), round(1.10 * factor)
        canvas.event_generate("<ButtonPress-1>", x=x, y=y, when="now")
        canvas.event_generate("<B1-Motion>", state=0x100, x=x + dx, y=y + dy, when="now")
        canvas.event_generate("<ButtonRelease-1>", x=x + dx, y=y + dy, when="now")
        self.root.update()
        self.click(window, "Save Changes")
        saved = self.db.block_placements(block_id)[0]
        self.assertEqual((saved["X"], saved["Y"]), (1_250_000, 1_125_000))
        self.click(window, "Close")
        self.confirm.assert_not_called()
        self.errors.assert_not_called()

    def test_drag_snaps_between_two_neighbors_and_saves(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartWidth="2", PartLength="1", NumberInBlock="1"))
        self.db.save_block_part(block_id, 2, part(PartWidth="1", PartLength="2", NumberInBlock="1"))
        self.db.save_block_part(block_id, 3, part(PartWidth="2", PartLength="2", NumberInBlock="1"))
        placements = self.db.block_placements(block_id)
        positions = ((2_030_000, 4_500_000), (4_500_000, 2_040_000), (7_000_000, 7_000_000))
        updates = [{**placement, "X": x, "Y": y, "Mirrored": bool(placement["Mirrored"])}
                   for placement, (x, y) in zip(placements, positions)]
        self.db.save_block_placements(block_id, 4, updates, {})
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()
        self.click(window, "3")
        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        polygon = next(item for item in canvas.find_withtag(f"placement-{placements[2]['ID']}")
                       if canvas.type(item) == "polygon" and canvas.itemcget(item, "fill"))
        left, top, right, bottom = canvas.bbox(polygon)
        x, y = (left + right) // 2, (top + bottom) // 2
        bounds = canvas.coords(canvas.find_withtag("block-outline")[0])
        factor = (bounds[2] - bounds[0]) / 10
        dx, dy = round((4.06 - 7) * factor), round((4.07 - 7) * factor)
        canvas.event_generate("<ButtonPress-1>", x=x, y=y, when="now")
        canvas.event_generate("<B1-Motion>", state=0x100, x=x + dx, y=y + dy, when="now")
        canvas.event_generate("<ButtonRelease-1>", x=x + dx, y=y + dy, when="now")
        self.root.update()
        self.click(window, "Save Changes")
        saved = self.db.block_placements(block_id)[2]
        self.assertEqual((saved["X"], saved["Y"]), (4_030_000, 4_040_000))
        self.confirm.assert_not_called()
        self.errors.assert_not_called()

    def test_sketch_stages_shared_applique_and_multiple_instances(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartName="Base", PartWidth="10", NumberInBlock="1"))
        self.db.save_block_part(block_id, 2, part(PartName="Decoration", PartWidth="2", PartLength="2"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("placement"))
        placements = self.db.block_placements(block_id)
        self.click(window, "2")
        polygon = next(item for item in canvas.find_withtag(f"placement-{placements[1]['ID']}")
                       if canvas.type(item) == "polygon" and canvas.itemcget(item, "fill"))
        left, top, right, bottom = canvas.bbox(polygon)
        x, y = (left + right) // 2, (top + bottom) // 2
        factor = min((canvas.winfo_width() - 30) / 10, (canvas.winfo_height() - 30) / 10)
        canvas.event_generate("<ButtonPress-1>", x=x, y=y, when="now")
        canvas.event_generate("<B1-Motion>", state=0x100, x=x + round(2 * factor),
                              y=y + round(2 * factor), when="now")
        canvas.event_generate("<ButtonRelease-1>", x=x + round(2 * factor),
                              y=y + round(2 * factor), when="now")
        self.root.update()
        self.assertEqual(self.confirm.call_count, 1)
        self.assertFalse(self.db.block_parts(block_id)[1]["Applique"])
        self.click(window, "3")
        form = next(child for child in descendants(window) if isinstance(child, Form)
                    and "Placement" in child.variables)
        form.variables["PositionX"].set("4")
        form.variables["PositionY"].set("2")
        self.click(window, "Save Changes")
        self.assertTrue(self.db.block_parts(block_id)[1]["Applique"])
        saved = self.db.block_placements(block_id)
        self.assertAlmostEqual(saved[1]["X"], 2_000_000, delta=20_000)
        self.assertAlmostEqual(saved[1]["Y"], 2_000_000, delta=20_000)
        self.assertEqual((saved[2]["X"], saved[2]["Y"]), (4_000_000, 2_000_000))
        self.assertEqual(self.db.get_block(block_id)["Revision"], 4)
        self.errors.assert_not_called()

    def test_sketch_conflict_keeps_all_staged_edits(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartLength="5", NumberInBlock="4"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        form = next(child for child in descendants(window) if isinstance(child, Form)
                    and "Placement" in child.variables)
        self.click(window, "1")
        form.variables["PositionX"].set("5")
        self.click(window, "2")
        form.variables["PositionY"].set("5")
        self.db.update_block(block_id, 2, block(BlockName="Changed elsewhere"))
        self.click(window, "Save Changes")
        self.errors.assert_called_once()
        self.assertTrue(self.app.unfinished())
        self.assertTrue(all(p["X"] == p["Y"] == 0 for p in self.db.block_placements(block_id)))
        self.click(window, "1")
        self.assertEqual(form.variables["PositionX"].get(), "5")
        self.click(window, "2")
        self.assertEqual(form.variables["PositionY"].get(), "5")

    def test_selected_base_can_be_dragged_from_under_applique(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part(PartName="Base", NumberInBlock="1"))
        self.db.save_block_part(block_id, 2, part(PartName="Decoration", PartWidth="2", PartLength="2",
                                                  NumberInBlock="1", Applique="Yes"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        self.root.update()
        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("placement"))
        placements = self.db.block_placements(block_id)
        self.click(window, "1")
        polygon = next(item for item in canvas.find_withtag(f"placement-{placements[1]['ID']}")
                       if canvas.type(item) == "polygon" and canvas.itemcget(item, "fill"))
        left, top, right, bottom = canvas.bbox(polygon)
        x, y = (left + right) // 2, (top + bottom) // 2
        factor = min((canvas.winfo_width() - 30) / 10, (canvas.winfo_height() - 30) / 10)
        canvas.event_generate("<ButtonPress-1>", x=x, y=y, when="now")
        canvas.event_generate("<B1-Motion>", state=0x100, x=x + round(5 * factor), y=y, when="now")
        canvas.event_generate("<ButtonRelease-1>", x=x + round(5 * factor), y=y, when="now")
        self.root.update()
        self.click(window, "Save Changes")
        saved = self.db.block_placements(block_id)
        self.assertEqual((saved[0]["X"], saved[1]["X"]), (5_000_000, 0))
        self.errors.assert_not_called()

    def test_sketch_actions_remain_visible_in_short_window(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        window.geometry("900x400+0+0")
        self.root.update()
        for label in ("Save Changes", "Print Sketch", "Close"):
            button = next(w for w in descendants(window) if isinstance(w, ttk.Button) and w.cget("text") == label)
            self.assertTrue(button.winfo_ismapped())
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                 window.winfo_rooty() + window.winfo_height())
        form = next(w for w in descendants(window) if isinstance(w, Form) and "Placement" in w.variables)
        sidebar_canvas = form.master.master
        sidebar_canvas.yview_moveto(1)
        self.root.update()
        self.assertLess(form.widgets["Rotation"].winfo_rooty(),
                        sidebar_canvas.winfo_rooty() + sidebar_canvas.winfo_height())

    def test_sketch_and_seam_open_partial_with_visible_controls(self):
        block_id = self.db.add_block(block())
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        sketch = self.app.dialogs[-1]
        sketch.deiconify()
        self.root.update()

        def check_window(window, width, height, labels):
            self.assertGreaterEqual(window.winfo_rootx(), 0)
            self.assertGreaterEqual(window.winfo_rooty(), 0)
            self.assertLessEqual(window.winfo_rootx() + window.winfo_width(), window.winfo_screenwidth())
            self.assertLessEqual(window.winfo_rooty() + window.winfo_height(), window.winfo_screenheight())
            self.assertEqual(window.state(), "normal")
            self.assertEqual(window.winfo_width(), min(width, window.winfo_screenwidth() - 32))
            self.assertEqual(window.winfo_height(), min(height, window.winfo_screenheight() - 80))
            canvas = next(w for w in descendants(window)
                          if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
            self.assertGreater(canvas.winfo_width(), window.winfo_width() * .25)
            self.assertGreater(canvas.winfo_height(), window.winfo_height() * .3)
            for label in labels:
                button = next(w for w in descendants(window)
                              if isinstance(w, ttk.Button) and w.cget("text") == label)
                self.assertTrue(button.winfo_ismapped())
                self.assertGreaterEqual(button.winfo_rootx(), window.winfo_rootx())
                self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                     window.winfo_rootx() + window.winfo_width())
                self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                     window.winfo_rooty() + window.winfo_height())

        check_window(sketch, 1000, 850,
                     ("Full Screen", "Partial Screen", "Screen Help", "Save Changes", "Print Sketch", "Close"))
        self.click(sketch, "Draw Seam")
        seam = self.app.dialogs[-1]
        seam.deiconify()
        self.root.update()
        check_window(seam, 950, 760,
                     ("Full Screen", "Partial Screen", "Screen Help", "Check Gaps", "Undo Point", "Reset Seam", "Select Empty Area",
                      "Accept Part", "Cancel"))

    def test_sketch_maximize_restore_expands_proportionally_and_preserves_edits(self):
        block_id = self.db.add_block(block(FinishedWidth="10", FinishedLength="5"))
        self.db.save_block_part(block_id, 1, part(PartWidth="2", PartLength="2", NumberInBlock="1"))
        self.app.refresh_blocks(block_id)
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        window.geometry("800x500+10+10")
        self.root.update()
        canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas) and w.find_withtag("block-outline"))
        form = next(w for w in descendants(window) if isinstance(w, Form) and "Placement" in w.variables)
        self.click(window, "1")
        form.variables["Rotation"].set("180")
        original_geometry = window.geometry()
        original_bounds = canvas.coords(canvas.find_withtag("block-outline")[0])
        messages = [w for w in descendants(window) if isinstance(w, ttk.Label)
                    and ("Parts do not completely cover" in w.cget("text")
                         or "Fabric rectangle needed (with seam allowance)" in w.cget("text"))]
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0].winfo_rootx(), messages[1].winfo_rootx())
        self.assertLess(messages[0].winfo_rooty(), messages[1].winfo_rooty())
        self.click(window, "Full Screen")
        self.assertEqual(window.state(), "normal")
        self.assertEqual(window.winfo_width(), int((window.winfo_screenwidth() - 16) * .9))
        self.assertEqual(window.winfo_height(), int((window.winfo_screenheight() - 48) * .9))
        expanded_bounds = canvas.coords(canvas.find_withtag("block-outline")[0])
        old_width, old_height = original_bounds[2] - original_bounds[0], original_bounds[3] - original_bounds[1]
        width, height = expanded_bounds[2] - expanded_bounds[0], expanded_bounds[3] - expanded_bounds[1]
        self.assertGreater(width, old_width)
        self.assertGreater(height, old_height)
        self.assertAlmostEqual(width / height, 2, places=5)
        self.assertLessEqual(width, canvas.winfo_width() - 29)
        self.assertLessEqual(height, canvas.winfo_height() - 29)
        self.assertEqual(form.variables["Rotation"].get(), "180")
        self.assertTrue(self.app.unfinished())
        self.click(window, "Partial Screen")
        self.assertEqual(window.geometry(), original_geometry)
        self.assertEqual(form.variables["Rotation"].get(), "180")
        self.click(window, "Save Changes")
        self.assertEqual(self.db.block_placements(block_id)[0]["Rotation"], 180)
        self.click(window, "Close")
        self.confirm.assert_not_called()
        self.errors.assert_not_called()

    def test_template_sketch_maximize_restore_keeps_working_edits(self):
        template_id = self.db.add_template(block(BlockName="Sketch resize template"))
        self.db.save_block_part(template_id, 1, part(PartWidth="2", PartLength="2", NumberInBlock="1"))
        self.app.show_screen("Block Template")
        self.app.refresh_templates(template_id)
        self.click(self.app.template_page, "Sketch")
        window = self.app.dialogs[-1]
        window.deiconify()
        window.geometry("800x500+10+10")
        self.root.update()
        form = next(w for w in descendants(window) if isinstance(w, Form) and "Placement" in w.variables)
        self.click(window, "1")
        form.variables["PositionX"].set("2")
        self.click(window, "Full Screen")
        self.click(window, "Partial Screen")
        self.click(window, "Save Changes")
        self.assertEqual(self.db.block_placements(template_id)[0]["X"], 2_000_000)
        self.click(window, "Close")
        self.confirm.assert_not_called()
        self.errors.assert_not_called()

    def test_compare_selected_sketches_without_editing_blocks(self):
        ids = [self.db.add_block(block(BlockName=name)) for name in ("Alpha", "Beta", "Gamma", "Delta")]
        self.db.save_block_part(ids[0], 1, part(PartColor="Red"))
        self.db.save_block_part(ids[1], 1, part(PartColor="Blue"))
        before = [dict(self.db.get_block(block_id)) for block_id in ids]
        self.app.refresh_blocks()
        self.app.block_list.tree.selection_set(tuple(map(str, ids)))
        self.root.update()
        self.click(self.app.block_page, "Sketch")
        window = self.app.dialogs[-1]
        self.assertEqual(window.title(), "Compare Block Sketches")
        cards = [widget for widget in descendants(window) if isinstance(widget, ttk.LabelFrame)]
        self.assertEqual(len(cards), 4)
        self.assertTrue(all(any(f"ID {block_id}" in card.cget("text") for card in cards)
                            for block_id in ids))
        sketches = [next(widget for widget in descendants(card) if isinstance(widget, tk.Canvas))
                    for card in cards]
        self.assertTrue(any(sketches[0].itemcget(item, "fill") == "red"
                            for item in sketches[0].find_withtag("all")))
        self.assertTrue(any(sketches[1].itemcget(item, "fill") == "blue"
                            for item in sketches[1].find_withtag("all")))
        self.assertTrue(any("Parts overlap" in widget.cget("text") for widget in descendants(cards[0])
                            if isinstance(widget, ttk.Label)))
        scroll = next(widget for widget in descendants(window)
                      if isinstance(widget, tk.Canvas) and widget not in sketches)
        self.assertGreater(scroll.bbox("all")[3], sketches[0].winfo_height())
        self.assertFalse(any(isinstance(widget, Form) for widget in descendants(window)))
        self.click(window, "Close")
        self.assertEqual([dict(self.db.get_block(block_id)) for block_id in ids], before)
        self.assertEqual(set(self.app.block_list.tree.selection()), set(map(str, ids)))
        self.errors.assert_not_called()

    def test_quilt_workflow_saves_allocations_and_prints_without_consuming_inventory(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        source_id = self.db.save_piece(fabric(FabricName="<Fabric & name>", Color="Red",
                                               UsableWidth="12", UsableLength="22"))
        before = self.db.get_piece(source_id)
        self.app.show_screen("Quilt")
        self.app.quilt_name_form.variables["QuiltName"].set("Test Quilt")
        self.click(self.app.quilt_page, "Add Quilt")
        form = self.app.quilt_form
        form.variables["ApprovedBlock"].set(next(iter(self.app.approved_blocks)))
        form.variables["Quantity"].set("2")
        self.click(self.app.quilt_page, "Add / Update Block")
        form.variables["PartColor"].set("Red")
        form.variables["InventoryColor"].set("Red")
        self.click(self.app.quilt_page, "Map Color")
        self.click(self.app.quilt_page, "Plan Quilt")
        self.assertIn("All required parts allocated", self.app.quilt_text.get("1.0", "end"))
        self.assertIn(f"<Fabric & name> ({source_id})", self.app.quilt_text.get("1.0", "end"))
        path = Path(self.temp.name) / "quilt.html"
        path.write_text("Old quilt plan")
        with patch("quilting.quilt_ui.filedialog.asksaveasfilename", return_value=str(path)) as save, \
                patch("quilting.quilt_ui.webbrowser.open", return_value=True):
            self.click(self.app.quilt_page, "Print Quilt Plan")
        self.assertTrue(save.call_args.kwargs["confirmoverwrite"])
        report = path.read_text()
        self.assertIn("<polygon", report)
        self.assertIn("part instance 1", report)
        self.assertIn("Cutting list: Entire Quilt", report)
        self.assertIn(f"<h2>Source &lt;Fabric &amp; name&gt; ({source_id})</h2>", report)
        self.assertIn(f"from Fabric &lt;Fabric &amp; name&gt; ({source_id})", report)
        self.assertIn("4 Red Rectangle", report)
        self.app.quilt_report_format.set("By Block")
        path_by_block = Path(self.temp.name) / "quilt-by-block.html"
        with patch("quilting.quilt_ui.filedialog.asksaveasfilename", return_value=str(path_by_block)), \
                patch("quilting.quilt_ui.webbrowser.open", return_value=True):
            self.click(self.app.quilt_page, "Print Quilt Plan")
        report = path_by_block.read_text()
        self.assertIn("Cutting list: By Block", report)
        self.assertIn(f"from Fabric &lt;Fabric &amp; name&gt; ({source_id})", report)
        self.assertIn("quantity 2", report)
        self.assertIn("Panel (part ID", report)
        self.assertIn("<polygon", report)
        self.assertEqual(self.db.get_piece(source_id), before)
        form.variables["Quantity"].set("3")
        self.click(self.app.quilt_page, "Plan Quilt")
        self.errors.assert_called_once()
        self.assertIn("Save block quantities", self.errors.call_args.args[1])

    def test_quilt_planning_respects_fabric_working_selection(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.approve_block(block_id, 3)
        first = self.db.save_piece(fabric(FabricName="First", Color="Red", UsableWidth="12", UsableLength="22"))
        self.db.save_piece(fabric(FabricName="Second", Color="Red", UsableWidth="12", UsableLength="22"))
        quilt = self.db.add_quilt("Test")
        self.db.set_quilt_use(quilt, 1, block_id, 2)
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        self.app.selected_ids = [first]
        self.app.show_screen("Quilt")
        self.app.load_quilt(quilt)
        self.app.generate_quilt_plan()
        data = self.db.get_quilt_plan(self.app.quilt_plan_id)["PlanData"]
        self.assertEqual([entry["source"]["ID"] for entry in data["sources"]], [first])
        self.assertEqual(data["missing"], [])
        self.app.selected_ids = []
        self.app.generate_quilt_plan()
        data = self.db.get_quilt_plan(self.app.quilt_plan_id)["PlanData"]
        self.assertEqual(data["sources"], [])
        self.assertEqual(data["missing"][0]["count"], 4)

    def test_quilt_reuse_prompt_cancel_and_continue(self):
        block_id = self.db.add_block(block())
        self.db.save_block_part(block_id, 1, part())
        placements = self.db.block_placements(block_id)
        self.db.save_block_placement(block_id, 2, placements[1]["ID"], 5_000_000, 0, 0, False)
        self.db.save_block_fabric_rule(block_id, 3, "Distinct", {})
        self.db.approve_block(block_id, 4)
        self.db.save_piece(fabric(FabricName="Only", Color="Red", UsableWidth="12", UsableLength="22"))
        quilt = self.db.add_quilt("Test")
        self.db.set_quilt_use(quilt, 1, block_id, 1)
        self.db.add_quilt_mapping(quilt, 2, "Red", "Red")
        self.app.show_screen("Quilt")
        self.app.load_quilt(quilt)
        with patch("quilting.quilt_ui.messagebox.askyesno", side_effect=[True, False]) as prompt, \
                patch("quilting.quilt_ui.messagebox.showinfo") as info:
            self.app.generate_quilt_plan()
            self.assertEqual(prompt.call_count, 2)
            info.assert_called_once()
            self.assertEqual(self.db.quilt_plans(quilt), [])
        with patch("quilting.quilt_ui.messagebox.askyesno", side_effect=[True, True]):
            self.app.generate_quilt_plan()
        self.assertEqual(len(self.db.quilt_plans(quilt)), 1)
        self.errors.assert_not_called()
