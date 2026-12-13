"""Quilt block list, part maintenance and placement editor."""

import math
import tkinter as tk
import webbrowser
from decimal import Decimal
from html import escape
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from shapely.geometry import Point
from shapely.ops import nearest_points

from .blocks import (
    BLOCK_COLUMNS, BLOCK_FIELDS, BLOCK_FILTER_FIELDS, PART_FIELDS, PART_ENTRY_FIELDS, SKETCH_TRAY_GAP,
    align_placement, automatic_grid_step, circular_design, connected_seam_region, connected_seam_targets,
    cutting_shape, empty_regions, equilateral_height,
    finished_shape, gap_part, part_display_color, part_from_bounding_box, placed_shape, placement_fits, snap_seam_endpoint,
    seam_corner_targets, split_empty_region, uncovered_gaps, validate_layout,
)
from .model import (
    Field, FieldError, UNITS_PER_INCH, caption, display_fractional_measurement, display_measurement,
    measurement, normalize_sort, validate_fields,
)


def display_scale(value):
    return format(Decimal(value), "f")


def display_part_measurement(value):
    if value is None:
        return ""
    eighth = UNITS_PER_INCH // 8
    return display_fractional_measurement(((value + eighth - 1) // eighth) * eighth)


PART_MEASUREMENTS = ("SideA", "SideB", "SideC", "Diameter", "PartWidth", "PartLength", "SlantOffset")
PART_LIST_COLUMNS = ("ID", "PartName", "Shape", "PartColor", "MinimumColorValue", "MaximumColorValue",
                     "Applique", *PART_MEASUREMENTS, "NumberInBlock")
PART_NUMERIC_COLUMNS = frozenset(("ID", "MinimumColorValue", "MaximumColorValue",
                                  *PART_MEASUREMENTS, "NumberInBlock"))


def configure_part_list(listing):
    titles = {"MinimumColorValue": "Min Col Val", "MaximumColorValue": "Max Col Val",
              "Applique": "Applique",
              "NumberInBlock": "Count"}
    for name in listing.columns:
        anchor = "e" if name in PART_NUMERIC_COLUMNS else "w"
        listing.tree.heading(name, text=titles.get(name, caption(name)), anchor=anchor)
        listing.tree.column(name, anchor=anchor)


def size_part_columns(listing):
    heading_font = tkfont.nametofont("TkHeadingFont")
    data_font = tkfont.nametofont("TkDefaultFont")
    for name in listing.columns:
        values = [listing.tree.set(item, name) for item in listing.tree.get_children()]
        width = max(heading_font.measure(listing.tree.heading(name)["text"]),
                    *(data_font.measure(value) for value in ("", *values))) + 18
        listing.tree.column(name, width=width, minwidth=width, stretch=False)


def sketch_extent(block, parts, placements, scale):
    width = block["FinishedWidth"] / UNITS_PER_INCH * scale
    length = block["FinishedLength"] / UNITS_PER_INCH * scale
    view_width, view_length = width, length
    for placement in placements:
        geom = placed_shape(parts[placement["BlockPartID"]], placement, scale)
        view_width = max(view_width, geom.bounds[2])
        view_length = max(view_length, geom.bounds[3])
    return width, length, view_width, view_length


def sketch_factor(canvas, block, parts, placements, scale):
    _, _, view_width, view_length = sketch_extent(block, parts, placements, scale)
    return min((max(canvas.winfo_width(), 100) - 30) / view_width,
               (max(canvas.winfo_height(), 100) - 30) / view_length)


def is_in_tray(block, placement):
    return placement["X"] >= block["FinishedWidth"] + SKETCH_TRAY_GAP


def visible_grid_step(grid_step, scale, factor):
    choices = (UNITS_PER_INCH // 4, UNITS_PER_INCH // 2, UNITS_PER_INCH)
    return next((step for step in choices
                 if step >= grid_step and step / UNITS_PER_INCH * scale * factor >= 14),
                UNITS_PER_INCH)


def draw_block_sketch(canvas, block, parts, placements, selected_id=None, grid_step=None, factor=None):
    scale = float(Decimal(block["Scale"]) / 100)
    width, length, view_width, view_length = sketch_extent(block, parts, placements, scale)
    canvas.delete("all")
    if factor is None:
        factor = min((max(canvas.winfo_width(), 100) - 30) / view_width,
                     (max(canvas.winfo_height(), 100) - 30) / view_length)
    if grid_step:
        visible_step = visible_grid_step(grid_step, scale, factor)
        pitch = visible_step / UNITS_PER_INCH * scale
        for x in range(0, math.floor(width / pitch + 1e-9) + 1):
            position = x * pitch
            canvas.create_line(15 + position * factor, 15, 15 + position * factor,
                              15 + length * factor, fill="#e7e7e7", tags=("grid",))
        for y in range(0, math.floor(length / pitch + 1e-9) + 1):
            position = y * pitch
            canvas.create_line(15, 15 + position * factor, 15 + width * factor,
                              15 + position * factor, fill="#e7e7e7", tags=("grid",))
        for inch in range(block["FinishedWidth"] // UNITS_PER_INCH + 1):
            position = inch * scale
            canvas.create_line(15 + position * factor, 15, 15 + position * factor,
                              15 + length * factor, fill="black", width=2,
                              tags=("grid", "grid-major"))
        for inch in range(block["FinishedLength"] // UNITS_PER_INCH + 1):
            position = inch * scale
            canvas.create_line(15, 15 + position * factor, 15 + width * factor,
                              15 + position * factor, fill="black", width=2,
                              tags=("grid", "grid-major"))
    if any(is_in_tray(block, p) for p in placements):
        divider_x = 15 + (width + SKETCH_TRAY_GAP / UNITS_PER_INCH * scale / 2) * factor
        canvas.create_line(divider_x, 15, divider_x, 15 + view_length * factor,
                           fill="#666666", dash=(4, 4), tags=("tray-divider",))
    canvas.create_rectangle(15, 15, 15 + width * factor, 15 + length * factor,
                            outline="#444444", tags=("block-outline",))
    outlines, labels = [], []
    ordered = sorted(placements, key=lambda p: (bool(parts[p["BlockPartID"]]["Applique"]),
                                                p["ID"] == selected_id))
    for placement in ordered:
        part = parts[placement["BlockPartID"]]
        geom = placed_shape(part, placement, scale)
        points = [coord for x, y in geom.exterior.coords for coord in (15 + x * factor, 15 + y * factor)]
        tag = f"placement-{placement['ID']}"
        tags = ("placement", tag, "unpositioned") if is_in_tray(block, placement) else ("placement", tag)
        canvas.create_polygon(*points, fill=part_display_color(part["PartColor"]), outline="",
                              tags=tags)
        center = geom.representative_point()
        canvas.create_polygon(*points, fill="", outline="#a00000" if placement["ID"] == selected_id else "black",
                              width=4, tags=tags)
        canvas.create_polygon(*points, fill="", outline="white", width=2, tags=tags)
        x, y, label = (15 + center.x * factor, 15 + center.y * factor,
                       f"{part['ID']}/{placement['Instance']}")
        text = canvas.create_text(x, y, text=label, fill="black", font=("TkDefaultFont", 11, "bold"),
                                  tags=tags)
        left, top, right, bottom = canvas.bbox(text)
        badge = canvas.create_rectangle(left - 3, top - 2, right + 3, bottom + 2, fill="#fffde7",
                                        outline="black", tags=tags)
        canvas.tag_lower(badge, text)
    return visible_step if grid_step else None


class BlockScreenMixin:
    def show_partial_sketch_window(self, window, width, height):
        """Open at the partial-screen size without the generic dialog's vertical offset."""
        window.after_cancel(window.position_after_id)

        def place():
            window.position_after_id = None
            fitted_width = min(width, max(1, window.winfo_screenwidth() - 32))
            fitted_height = min(height, max(1, window.winfo_screenheight() - 80))
            window.geometry(f"{fitted_width}x{fitted_height}+0+0")

        window.position_after_id = window.after_idle(place)

    def add_sketch_window_controls(self, window):
        normal_geometry = None

        def maximize():
            nonlocal normal_geometry
            if normal_geometry is not None:
                return
            if window.position_after_id is not None:
                window.after_cancel(window.position_after_id)
                window.position_after_id = None
            window.update_idletasks()
            normal_geometry = window.geometry()
            width = max(1, int((window.winfo_screenwidth() - 16) * .9))
            height = max(1, int((window.winfo_screenheight() - 48) * .9))
            window.geometry(f"{width}x{height}+0+0")

        def restore():
            nonlocal normal_geometry
            if normal_geometry is None:
                return
            window.geometry(normal_geometry)
            normal_geometry = None

        screen_help = window.nav.buttons["Screen Help"]
        screen_help.pack_forget()
        self.button(screen_help.master, "Full Screen", maximize)
        self.button(screen_help.master, "Partial Screen", restore)
        screen_help.pack(side="left", padx=(0, 5))

    def build_blocks(self):
        from .ui import Form, RecordList

        self.block_state = self.new_list_state(self.db.load_sort("QuiltBlockSort"), BLOCK_FILTER_FIELDS)
        self.block_id = self.block_revision = None
        self.block_selection = ()
        ttk.Label(self.block_page, text="Quilt Blocks", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        entry = ttk.Frame(self.block_page, style="Entry.TFrame")
        entry.pack(fill="x")
        self.block_form = Form(
            entry, BLOCK_FIELDS, columns=3, style="Entry.TFrame",
            database=self.db, dropdown_scope="QuiltBlock",
        )
        self.block_form.pack(fill="x")
        self.block_form.labels["Scale"].configure(text="Scale (%)")
        actions = ttk.Frame(entry, padding=4, style="Entry.TFrame")
        actions.pack(fill="x")
        for label, action in (("Add", self.add_block), ("Update", self.update_block),
                              ("Create from Template", self.create_block_template),
                              ("Delete", self.delete_block), ("Clear", self.clear_block_entry),
                              ("New Version", self.copy_block), ("Parts", self.open_parts),
                              ("Sketch", self.open_block_sketch), ("Fabric Rules", self.open_fabric_rules),
                              ("Approve", self.approve_block)):
            self.button(actions, label, action)
        tools = ttk.Frame(entry, padding=4, style="Entry.TFrame")
        tools.pack(fill="x")
        for label, action in (("Select Highlighted", self.block_highlight), ("Filter", self.block_filter),
                              ("Set Selection", self.block_sets), ("Reset Selection", self.block_reset),
                              ("Sort", self.block_sort), ("Refresh", self.refresh_blocks_safe)):
            self.button(tools, label, action)
        self.block_list = RecordList(
            self.block_page, BLOCK_COLUMNS, name_limit="BlockName",
            formatters={"Scale": lambda value: f"{display_scale(value)}%"},
        )
        font = tkfont.nametofont("TkHeadingFont")
        for name in ("FinishedWidth", "FinishedLength", "Scale", "Status", "Revision"):
            width = font.measure(caption(name) + "00") + 12
            self.block_list.tree.column(name, width=width, minwidth=width, stretch=False)
        self.block_list.compact_columns("BlockName")
        self.block_list.tree.heading("Scale", text="Scale (%)")
        self.block_list.pack(fill="both", expand=True)
        self.block_list.tree.bind("<<TreeviewSelect>>", self.command(self.select_block))
        self.block_initial = self.block_form.values()
        self.refresh_blocks()

    def allow_block_discard(self):
        return self.block_form.values() == self.block_initial or messagebox.askyesno(
            "Unsaved Changes", "Discard unsaved block details?", parent=self.root.grab_current() or self.root)

    def clear_block(self):
        self.block_id = self.block_revision = None
        self.block_selection = ()
        self.block_form.defaults()
        self.block_initial = self.block_form.values()
        self.block_list.tree.selection_remove(self.block_list.tree.selection())

    def clear_block_entry(self):
        if self.allow_block_discard():
            self.clear_block()

    def refresh_blocks_safe(self):
        if self.allow_block_discard():
            self.refresh_blocks()

    def refresh_blocks(self, prefer=None):
        state = self.block_state
        rows = self.db.blocks(state["filters"], state["selected_ids"], state["sort"])
        self.clear_block()
        self.block_list.fill(rows, "blocks", state["sort"], self.list_context(state))
        font = tkfont.nametofont("TkDefaultFont")
        scale_width = max(
            [tkfont.nametofont("TkHeadingFont").measure("Scale (%)")]
            + [font.measure(f"{display_scale(row['Scale'])}%") for row in rows]
        ) + 18
        self.block_list.tree.column("Scale", width=scale_width, minwidth=scale_width)
        if prefer is not None and self.block_list.tree.exists(str(prefer)):
            self.block_list.tree.selection_set(str(prefer))
            self.select_block()

    def select_block(self):
        selected = self.block_list.tree.selection()
        if selected == self.block_selection:
            return
        if not self.allow_block_discard():
            self.block_list.tree.selection_set(self.block_selection)
            return
        if len(selected) != 1:
            self.clear_block()
            self.block_list.tree.selection_set(selected)
            self.block_selection = selected
            return
        row = self.db.get_block(int(selected[0]))
        values = {field.name: row[field.name] for field in BLOCK_FIELDS}
        for name in ("FinishedWidth", "FinishedLength", "SeamAllowance"):
            values[name] = display_measurement(values[name]) if values[name] else "0"
        values["Scale"] = display_scale(values["Scale"])
        self.block_form.assign(values)
        self.block_initial = self.block_form.values()
        self.block_id, self.block_revision = row["ID"], row["Revision"]
        self.block_selection = selected

    def require_block(self):
        if self.block_id is None or self.block_list.tree.selection() != (str(self.block_id),):
            raise FieldError("OneRecord", "QuiltBlock")
        return self.block_id

    def add_block(self):
        self.refresh_blocks(self.db.add_block(self.block_form.values()))

    def create_block_template(self):
        if self.block_id is not None and not self.allow_block_discard():
            return
        saved = {f"{row['BlockName']} (template ID {row['ID']})": row
                 for row in self.db.blocks(templates=True)}
        if not saved:
            raise FieldError("Database", "Block Template", detail="Create a template before creating a block.")
        window = self.dialog("Create Block from Template", "QuiltBlock")
        content = ttk.Frame(window, padding=8)
        content.pack(fill="both", expand=True)
        ttk.Label(
            content, text="Set finished width and length on the Quilt Block form before creating a template."
        ).pack(anchor="w", pady=(0, 8))
        choices = tuple(saved)
        selected = tk.StringVar(value=choices[0])
        chooser = ttk.Combobox(
            content, textvariable=selected, values=choices, state="readonly",
        )
        chooser.pack(fill="x")
        self.attach_help(chooser, "TemplateName")
        description = ttk.Label(content, text=saved[selected.get()]["Description"], wraplength=480)
        description.pack(anchor="w", pady=8)
        def update_description(_event):
            name = selected.get()
            description.configure(text=saved[name]["Description"])
        chooser.bind("<<ComboboxSelected>>", update_description)

        def create():
            name = selected.get()
            block_id = self.db.create_block_from_saved_template(saved[name]["ID"], self.block_form.values())
            window.destroy()
            self.refresh_blocks(block_id)

        controls = ttk.Frame(content)
        controls.pack(fill="x", pady=(4, 0))
        self.button(controls, "Create", create)
        self.button(controls, "Cancel", window.destroy)

    def update_block(self):
        block_id = self.require_block()
        self.db.update_block(block_id, self.block_revision, self.block_form.values())
        self.refresh_blocks(block_id)

    def delete_block(self):
        block_id = self.require_block()
        if self.allow_block_discard() and messagebox.askyesno(
                "Delete Block", "Delete this draft and all its parts?", parent=self.root):
            self.db.delete_block(block_id, self.block_revision)
            self.refresh_blocks()

    def copy_block(self):
        block_id = self.require_block()
        if self.allow_block_discard():
            self.refresh_blocks(self.db.copy_block(block_id))

    def block_highlight(self):
        ids = [int(item) for item in self.block_list.tree.selection()]
        if not ids:
            raise FieldError("NoHighlight", "QuiltBlock")
        if self.allow_block_discard():
            self.block_state["selected_ids"] = ids
            self.block_state["selection_description"] = "Highlighted-record restriction"
            self.refresh_blocks()

    def block_reset(self):
        if self.allow_block_discard():
            self.block_state["filters"] = {field.name: "" for field in BLOCK_FILTER_FIELDS}
            self.block_state["selected_ids"] = None
            self.block_state["selection_description"] = ""
            self.refresh_blocks()

    def block_filter(self):
        from .ui import Form
        window = self.dialog("Filter Quilt Blocks", "QuiltBlock Filter")
        form = Form(window, BLOCK_FILTER_FIELDS, columns=1, database=self.db,
                    dropdown_scope="QuiltBlock Filter")
        form.pack(fill="x")
        form.assign(self.block_state["filters"])
        self.watch_dialog(window, form)
        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")

        def apply():
            clean = validate_fields(BLOCK_FILTER_FIELDS, form.values())
            if self.allow_block_discard():
                self.block_state["filters"] = clean
                window.destroy()
                self.refresh_blocks()
        self.button(actions, "Apply", apply)
        self.button(actions, "Clear Fields", form.defaults)
        self.button(actions, "Cancel", window.destroy)

    def block_sort(self):
        from .ui import Form
        window = self.dialog("Sort Quilt Blocks", "QuiltBlock Sort")
        fields = tuple(field for index in range(1, len(BLOCK_COLUMNS) + 1) for field in (
            Field(f"SortField{index}", "choice", choices=("", *map(caption, BLOCK_COLUMNS))),
            Field(f"Direction{index}", "choice", choices=("asc", "desc"), default="asc")))
        form = Form(window, fields)
        form.pack(fill="x")
        lookup = {caption(name): name for name in BLOCK_COLUMNS}
        for index, (name, direction) in enumerate(self.block_state["sort"], 1):
            form.variables[f"SortField{index}"].set(caption(name))
            form.variables[f"Direction{index}"].set(direction)
        self.watch_dialog(window, form)
        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")

        def apply():
            values = validate_fields(fields, form.values())
            order = normalize_sort([(lookup[values[f"SortField{i}"]], values[f"Direction{i}"])
                                    for i in range(1, len(BLOCK_COLUMNS) + 1)
                                    if values[f"SortField{i}"]], BLOCK_COLUMNS)
            if self.allow_block_discard():
                self.db.save_sort(order, "QuiltBlockSort")
                self.block_state["sort"] = order
                window.destroy()
                self.refresh_blocks()
        self.button(actions, "Apply", apply)
        self.button(actions, "Clear Fields", form.defaults)
        self.button(actions, "Cancel", window.destroy)

    def block_sets(self):
        from .ui import Form
        window = self.dialog("Quilt Block Sets", "QuiltBlock Set")
        choices = {f"{row['SetName']} (ID {row['ID']})": row["ID"] for row in self.db.sets("QuiltBlock")}
        fields = (Field("SavedSet", "choice", choices=("", *choices)), Field("SetName"))
        form = Form(window, fields, columns=1)
        form.pack(fill="x")
        self.watch_dialog(window, form)
        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")

        def chosen():
            value = validate_fields(fields, form.values())["SavedSet"]
            if not value:
                raise FieldError("Required", "SavedSet")
            return choices[value]

        def save():
            rows = self.db.blocks(self.block_state["filters"], self.block_state["selected_ids"],
                                  self.block_state["sort"])
            self.db.save_set(form.values()["SetName"], [row["ID"] for row in rows], "QuiltBlock")
            window.destroy()

        def apply():
            ids = self.db.set_members(chosen(), "QuiltBlock")
            if self.allow_block_discard():
                self.block_state["selected_ids"] = ids
                self.block_state["filters"] = {field.name: "" for field in BLOCK_FILTER_FIELDS}
                self.block_state["selection_description"] = "Saved selection set"
                window.destroy()
                self.refresh_blocks()

        def delete():
            set_id = chosen()
            if messagebox.askyesno("Delete Set", "Delete this set? Blocks are kept.", parent=window):
                self.db.delete_set(set_id, "QuiltBlock")
                window.destroy()
        for label, action in (("Save Current", save), ("Apply Saved", apply),
                              ("Delete Saved", delete), ("Cancel", window.destroy)):
            self.button(actions, label, action)

    def open_parts(self, block_id=None, on_change=None):
        from .ui import Form, RecordList
        regular_block = block_id is None
        if regular_block:
            block_id = self.require_block()
            if not self.allow_block_discard():
                return
            self.block_form.assign(self.block_initial)
        revision = self.block_revision if regular_block else self.db.get_block(block_id)["Revision"]

        def revision_changed(value):
            nonlocal revision
            revision = value
            if regular_block:
                self.block_revision = value
            if on_change:
                on_change(value)
        window = self.dialog("Block Parts", "Block Parts")
        form = Form(window, PART_ENTRY_FIELDS, columns=3, style="Entry.TFrame",
                    database=self.db, dropdown_scope="Block Parts")
        form.labels["MinimumColorValue"].configure(text="Min Color Val")
        form.labels["MaximumColorValue"].configure(text="Max Color Value")
        form.labels["BoundingWidth"].configure(text="Bounding Width (in)")
        form.labels["BoundingHeight"].configure(text="Bounding Height (in)")

        form.pack(fill="x")
        preview_area = ttk.Frame(window, padding=(8, 0))
        preview_area.pack(fill="x")
        preview = tk.Canvas(preview_area, width=180, height=110, background="white", highlightthickness=0)
        preview.pack(side="left")
        self.attach_help(preview, "PartDimensionPreview")
        dimension_info = ttk.Frame(preview_area)
        dimension_info.pack(side="left", padx=8)
        ttk.Label(dimension_info, text="Changing modes clears existing sizing information.").pack(anchor="w")
        dimension_status = ttk.Label(dimension_info, wraplength=650)
        dimension_status.pack(anchor="w")
        updating_dimensions = False
        previous_mode = "Side Dimensions"
        listing = None

        def update_dimensions(*_):
            nonlocal updating_dimensions, previous_mode
            if updating_dimensions:
                return
            updating_dimensions = True
            try:
                values = form.values()
                mode, shape = values["DimensionEntry"], values["Shape"]
                if mode != previous_mode:
                    for name in (*PART_MEASUREMENTS, "BoundingWidth", "BoundingHeight"):
                        form.variables[name].set("")
                    previous_mode = mode
                    values = form.values()
                bounding = mode == "Bounding Box"
                selected_rows = listing.tree.selection() if listing is not None else ()
                saved = (next((p for p in self.db.block_parts(block_id)
                               if p["ID"] == int(selected_rows[0])), None) if selected_rows else None)
                vertex_part = bool(saved and saved["Shape"] == shape and saved.get("Vertices") is not None)
                form.widgets["Shape"].configure(state="disabled" if vertex_part else "readonly")
                form.widgets["DimensionEntry"].configure(state="disabled" if vertex_part else "readonly")
                needed = (("PartWidth", "PartLength", "Diameter") if shape == "Curved Corner" else
                          ("PartWidth", "PartLength", "SlantOffset") if shape in ("Parallelogram", "Rhomboid") else
                          ("PartWidth", "PartLength") if shape in ("Rectangle", "Square", "Trapezoid",
                                                                  "Custom Quadrilateral") else
                          ("SideA", "SideB", "SideC") if "Triangle" in shape else
                          ("Diameter",) if shape in ("Circle", "Semicircle", "Quarter Circle") else ())
                form.labels["PartWidth"].configure(
                    text="Base Width" if shape in ("Parallelogram", "Rhomboid") else "Part Width")
                form.labels["PartLength"].configure(
                    text="Height" if shape in ("Parallelogram", "Rhomboid") else "Part Length")
                for name in PART_MEASUREMENTS:
                    form.widgets[name].configure(state="normal" if bounding and
                                                 ((shape in ("Parallelogram", "Rhomboid") and name == "SlantOffset") or
                                                  (shape == "Curved Corner" and name == "Diameter")) else
                                                 "readonly" if vertex_part and name in needed else
                                                 "readonly" if bounding and name in needed else
                                                 "normal" if not bounding and name in needed else "disabled")
                for name in ("BoundingWidth", "BoundingHeight"):
                    form.widgets[name].configure(
                        state=("readonly" if name == "BoundingHeight" and shape == "Equilateral Triangle"
                               else "normal") if bounding else "disabled")
                preview.delete("all")
                try:
                    if not needed:
                        raise FieldError("Required", "Shape")
                    if bounding:
                        if vertex_part:
                            raise FieldError("Choice", "DimensionEntry")
                        if shape == "Equilateral Triangle":
                            width = measurement(values["BoundingWidth"], "BoundingWidth")
                            height = equilateral_height(width)
                            if height <= 0:
                                raise FieldError("Measurement", "BoundingWidth")
                            form.variables["BoundingHeight"].set(display_measurement(height))
                            values = form.values()
                        values = part_from_bounding_box(values)
                        for name in PART_MEASUREMENTS:
                            if not ((name == "SlantOffset" and shape in ("Parallelogram", "Rhomboid")) or
                                    (name == "Diameter" and shape == "Curved Corner")):
                                form.variables[name].set(values[name])
                    part = {**values, **{name: measurement(values[name], name) for name in needed}}
                    if shape == "Custom Triangle" or vertex_part:
                        if not vertex_part:
                            raise FieldError("Choice", "Shape")
                        part["Vertices"] = saved["Vertices"]
                    geometry = finished_shape(part)
                    if geometry.is_empty or not geometry.is_valid or geometry.area <= 0:
                        raise FieldError("Choice", "Shape")
                    left, bottom, right, top = geometry.bounds
                    factor = min(140 / (right - left), 70 / (top - bottom))
                    points = [coord for x, y in geometry.exterior.coords
                              for coord in (20 + (x - left) * factor, 20 + (top - y) * factor)]
                    preview.create_rectangle(20, 20, 20 + (right - left) * factor,
                                             20 + (top - bottom) * factor, outline="#888888", dash=(3, 3))
                    preview.create_polygon(*points, fill="#dceeff", outline="black")
                    preview.create_text(90, 100, text="Width / horizontal base")
                    dimensions = ", ".join(f"{caption(name)}: {values[name]} in" for name in needed)
                    dimension_status.configure(text=f"Finished, unscaled, before rotation; no seam allowance.\n{dimensions}")
                except FieldError as error:
                    previous_mode = mode
                    if bounding:
                        for name in PART_MEASUREMENTS:
                            if not ((name == "SlantOffset" and shape in ("Parallelogram", "Rhomboid")) or
                                    (name == "Diameter" and shape == "Curved Corner")):
                                form.variables[name].set("")
                        if shape == "Equilateral Triangle":
                            form.variables["BoundingHeight"].set("")
                    dimension_status.configure(text=f"Enter valid dimensions. {caption(error.field)}: "
                                               "check the shape's required size or proportions.")
            finally:
                updating_dimensions = False

        for name in ("Shape", "DimensionEntry", "BoundingWidth", "BoundingHeight", *PART_MEASUREMENTS):
            form.variables[name].trace_add("write", update_dimensions)
        update_dimensions()
        self.watch_dialog(window, form)
        controls = ttk.Frame(window, padding=4)
        controls.pack(fill="x")
        listing = RecordList(
            window, PART_LIST_COLUMNS,
            formatters={**{name: display_part_measurement for name in PART_MEASUREMENTS},
                        "Applique": lambda value: "Yes" if value else "No"},
        )
        configure_part_list(listing)
        listing.pack(fill="both", expand=True)
        previous_selection = ()

        def size_window():
            if not window.winfo_exists():
                return
            width = max(520, form.winfo_reqwidth(), controls.winfo_reqwidth(),
                        window.nav.winfo_reqwidth(),
                        sum(listing.tree.column(name, "width") for name in listing.columns) + 48)
            width = min(width, window.winfo_screenwidth())
            height = min(max(400, window.nav.winfo_reqheight() + form.winfo_reqheight()
                             + preview_area.winfo_reqheight() + controls.winfo_reqheight()
                             + max(180, listing.winfo_reqheight()) + 24), window.winfo_screenheight())
            window.geometry(f"{width}x{height}")
            window.update_idletasks()
            window.geometry(f"+{max(0, min(window.winfo_x(), window.winfo_screenwidth() - width))}"
                            f"+{max(0, min(window.winfo_y(), window.winfo_screenheight() - height))}")

        def refresh():
            nonlocal previous_selection, updating_dimensions, previous_mode
            previous_selection = ()
            rows = self.db.block_parts(block_id)
            listing.fill(rows, "part definitions", (("ID", "asc"),),
                         "    Size values are rounded to 1/8 inch for display. Actual value may be different")
            size_part_columns(listing)
            window.after_idle(size_window)
            updating_dimensions = True
            try:
                form.defaults()
                previous_mode = form.variables["DimensionEntry"].get()
            finally:
                updating_dimensions = False
            update_dimensions()
            self.dialog_forms[window] = (form, form.values())

        def select():
            nonlocal previous_selection, updating_dimensions, previous_mode
            selected = listing.tree.selection()
            if selected == previous_selection:
                return
            if len(selected) != 1:
                return
            if form.values() != self.dialog_forms[window][1] and not messagebox.askyesno(
                    "Unsaved Changes", "Discard unsaved part details?", parent=window):
                listing.tree.selection_set(previous_selection)
                return
            row = next(row for row in self.db.block_parts(block_id) if row["ID"] == int(selected[0]))
            values = {field.name: row[field.name] for field in PART_FIELDS}
            for name in PART_MEASUREMENTS:
                values[name] = display_measurement(values[name]) if values[name] is not None else ""
            values["NumberInBlock"] = str(values["NumberInBlock"])
            values["Applique"] = "Yes" if values["Applique"] else "No"
            values.update(DimensionEntry="Side Dimensions", BoundingWidth="", BoundingHeight="")
            updating_dimensions = True
            try:
                form.assign(values)
                previous_mode = form.variables["DimensionEntry"].get()
            finally:
                updating_dimensions = False
            update_dimensions()
            self.dialog_forms[window] = (form, form.values())
            previous_selection = selected

        def save(update=False):
            selected = listing.tree.selection()
            if update and len(selected) != 1:
                raise FieldError("OneRecord", "BlockPart")
            values = form.values()
            if values["DimensionEntry"] == "Bounding Box":
                values = part_from_bounding_box(values)
            elif values["DimensionEntry"] != "Side Dimensions":
                raise FieldError("Choice", "DimensionEntry")
            values = {field.name: values[field.name] for field in PART_FIELDS}
            needed = (("PartWidth", "PartLength", "Diameter") if values["Shape"] == "Curved Corner" else
                      ("PartWidth", "PartLength", "SlantOffset")
                      if values["Shape"] in ("Parallelogram", "Rhomboid") else
                      ("PartWidth", "PartLength")
                      if values["Shape"] in ("Rectangle", "Square", "Trapezoid", "Custom Quadrilateral") else
                      ("SideA", "SideB", "SideC") if "Triangle" in values["Shape"] else ("Diameter",))
            for name in PART_MEASUREMENTS:
                if name not in needed:
                    values[name] = ""
            self.db.save_block_part(block_id, revision, values,
                                    int(selected[0]) if update else None, unplaced=True)
            revision_changed(revision + 1)
            refresh()

        def delete():
            selected = listing.tree.selection()
            if len(selected) != 1:
                raise FieldError("OneRecord", "BlockPart")
            if (form.values() != self.dialog_forms[window][1] and not messagebox.askyesno(
                    "Unsaved Changes", "Discard unsaved part details?", parent=window)):
                return
            if messagebox.askyesno("Delete Part", "Delete this part and its placements?", parent=window):
                self.db.delete_block_part(block_id, revision, int(selected[0]))
                revision_changed(revision + 1)
                refresh()

        def clear():
            if form.values() == self.dialog_forms[window][1] or messagebox.askyesno(
                    "Unsaved Changes", "Discard unsaved part details?", parent=window):
                refresh()

        def close():
            if form.values() == self.dialog_forms[window][1] or messagebox.askyesno(
                    "Unsaved Changes", "Discard unsaved part details?", parent=window):
                window.destroy()

        listing.tree.bind("<<TreeviewSelect>>", self.command(select))
        for label, action in (("Add", lambda: save()), ("Update", lambda: save(True)), ("Delete", delete),
                              ("Clear", clear),
                              ("Fabric Rules", lambda: self.open_fabric_rules(block_id, revision, revision_changed)),
                              ("Close", close)):
            self.button(controls, label, action)
        window.protocol("WM_DELETE_WINDOW", self.command(close))
        window.bind("<Escape>", lambda _: self.command(close)())
        refresh()

    def open_fabric_rules(self, block_id=None, revision=None, on_change=None):
        regular_block = block_id is None
        if regular_block:
            block_id = self.require_block()
            if not self.allow_block_discard():
                return
            self.block_form.assign(self.block_initial)
            revision = self.block_revision
        original = self.db.block_fabric_rule(block_id)
        groups = dict(original["groups"])
        parts = {p["ID"]: p for p in self.db.block_parts(block_id)}
        placements = self.db.block_placements(block_id)
        window = self.dialog("Fabric Rules", "Fabric Rules")
        window.geometry("760x520")
        ttk.Label(window, text="Distinct uses a different fabric name for each position or group until "
                  "reuse is approved. Grouped only requires positions with the same group name to match. "
                  "Legacy retains the previous planner and ignores groups. "
                  "Blank group names leave positions independent. Use Ctrl or Shift to select multiple positions.",
                  wraplength=700, padding=8).pack(anchor="w")
        mode = tk.StringVar(value=original["mode"])
        row = ttk.Frame(window, padding=6)
        row.pack(fill="x")
        ttk.Label(row, text="Rule").pack(side="left")
        chooser = ttk.Combobox(row, textvariable=mode, state="readonly",
                               values=("Legacy", "Distinct", "Grouped"), width=15)
        chooser.pack(side="left", padx=8)
        self.attach_help(chooser, "FabricRule")
        tree = ttk.Treeview(window, columns=("part", "instance", "group"), show="headings", selectmode="extended")
        for column, title in (("part", "Part"), ("instance", "Instance"), ("group", "Fabric group")):
            anchor = "e" if column == "instance" else "w"
            tree.heading(column, text=title, anchor=anchor)
            tree.column(column, anchor=anchor)
        tree.pack(fill="both", expand=True, padx=8)
        group = tk.StringVar()
        edit = ttk.Frame(window, padding=6)
        edit.pack(fill="x")
        ttk.Label(edit, text="Group name").pack(side="left")
        entry = ttk.Entry(edit, textvariable=group)
        entry.pack(side="left", padx=8)
        self.attach_help(entry, "FabricGroup")
        previous = ()
        displayed_group = ""

        def refresh():
            for p in placements:
                values = (parts[p["BlockPartID"]]["PartName"], p["Instance"], groups.get(p["ID"], ""))
                if tree.exists(str(p["ID"])):
                    tree.item(str(p["ID"]), values=values)
                else:
                    tree.insert("", "end", iid=str(p["ID"]), values=values)

        def choose(_event):
            nonlocal previous, displayed_group
            selection = tree.selection()
            if selection == previous:
                return
            if (previous and group.get().strip() != displayed_group
                    and not messagebox.askyesno("Unsaved Changes", "Discard the unapplied group name?",
                                               parent=window)):
                tree.selection_set(previous)
                return
            selected_groups = {groups.get(int(item), "") for item in selection}
            displayed_group = selected_groups.pop() if len(selected_groups) == 1 else ""
            group.set(displayed_group)
            previous = selection

        def apply_group():
            nonlocal displayed_group
            selection = tree.selection()
            if not selection:
                raise FieldError("NoHighlight", "BlockPartPlacement")
            value = group.get().strip()
            if len(value) > 120:
                raise FieldError("TooLong", "FabricGroup", limit=120)
            for item in selection:
                if value:
                    groups[int(item)] = value
                else:
                    groups.pop(int(item), None)
            displayed_group = value
            group.set(value)
            refresh()

        def dirty():
            selection = tree.selection()
            pending = bool(selection) and group.get().strip() != displayed_group
            return mode.get() != original["mode"] or groups != original["groups"] or pending

        self.dialog_dirty[window] = dirty

        def cancel():
            if not dirty() or messagebox.askyesno("Unsaved Changes", "Discard fabric rule changes?",
                                                  parent=window):
                window.destroy()

        def save():
            selection = tree.selection()
            if selection and group.get().strip() != displayed_group:
                apply_group()
            self.db.save_block_fabric_rule(block_id, revision, mode.get(), groups)
            window.destroy()
            if on_change:
                on_change(revision + 1)
            if regular_block:
                self.refresh_blocks(block_id)

        tree.bind("<<TreeviewSelect>>", choose)
        self.button(edit, "Apply Group", apply_group)
        controls = ttk.Frame(window, padding=6)
        controls.pack(fill="x")
        self.button(controls, "Save Selection and Return", save)
        self.button(controls, "Cancel", cancel)
        window.protocol("WM_DELETE_WINDOW", self.command(cancel))
        window.bind("<Escape>", lambda _: self.command(cancel)())
        refresh()

    def open_circular_design(self, block, accepted):
        from .ui import Form, nonnegative_measurement

        colors = self.db.dropdown_items("Block Parts", "PartColor")
        if not colors:
            raise FieldError("Required", "PartColor")
        diameter = min(block["FinishedWidth"], block["FinishedLength"])
        diameter -= diameter % 2
        if not diameter:
            raise FieldError("Database", "Block Sketch", detail="The block is too small for a circular design.")
        window = self.dialog("Circular Design", "Circular Design")
        self.show_partial_sketch_window(window, 950, 760)
        ttk.Label(window, text="Set a design box no larger than the block. Dimensions and positions are unscaled inches. "
                  "Drag the curved shape or enter its upper-left position.",
                  wraplength=850, padding=8).pack(anchor="w")
        fields = (
            Field("DesignWidth", "length", required=True, default=display_measurement(block["FinishedWidth"]), width=8),
            Field("DesignLength", "length", required=True, default=display_measurement(block["FinishedLength"]), width=8),
            Field("Shape", "choice", choices=("Circle", "Semicircle"), default="Circle", width=10),
            Field("Diameter", required=True, default=display_measurement(diameter), width=8),
            Field("PositionX", required=True, default=display_measurement((block["FinishedWidth"] - diameter) // 2), width=8),
            Field("PositionY", required=True, default=display_measurement((block["FinishedLength"] - diameter) // 2), width=8),
            Field("CircleColor", "choice", choices=tuple(colors), default=colors[0], width=10),
            Field("BackgroundColor", "choice", choices=tuple(colors), default=colors[-1], width=10),
        )
        form = Form(window, fields, columns=2)
        form.pack(fill="x")
        controls = ttk.Frame(window, padding=4)
        controls.pack(fill="x")
        actions = ttk.Frame(window, padding=4)
        actions.pack(side="bottom", fill="x")
        status = ttk.Label(window, padding=4, wraplength=850)
        status.pack(side="bottom", fill="x")
        canvas = tk.Canvas(window, width=650, height=440, background="white", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self.watch_dialog(window, form)
        drag = None

        def dimensions():
            width = measurement(form.variables["DesignWidth"].get(), "DesignWidth")
            length = measurement(form.variables["DesignLength"].get(), "DesignLength")
            if width > block["FinishedWidth"] or length > block["FinishedLength"]:
                raise FieldError("Choice", "Circular Design", reason="circular_design", detail=(
                    "The design box must not exceed the block's width or length."))
            return width, length

        def values():
            data = form.values()
            if data["CircleColor"] not in colors or data["BackgroundColor"] not in colors:
                raise FieldError("Choice", "PartColor")
            return (measurement(data["Diameter"], "Diameter"),
                    nonnegative_measurement(data["PositionX"], "PositionX"),
                    nonnegative_measurement(data["PositionY"], "PositionY"),
                    data["Shape"], data["CircleColor"], data["BackgroundColor"])

        def factor():
            width, length = dimensions()
            return min((max(canvas.winfo_width(), 100) - 30) * UNITS_PER_INCH / width,
                       (max(canvas.winfo_height(), 100) - 30) * UNITS_PER_INCH / length)

        def draw(*_):
            canvas.delete("all")
            try:
                diameter, left, top, shape, circle_color, background_color = values()
                width, length = dimensions()
                parts, placements = circular_design(width, length,
                                                    diameter, left, top, shape, circle_color, background_color)
            except FieldError as error:
                status.configure(text=self.db.error_message(error))
                return
            zoom = factor()
            outlines = []
            for part, placement in zip(parts, placements):
                geometry = placed_shape(part, placement)
                points = [coord for x, y in geometry.exterior.coords
                          for coord in (15 + x * zoom, 15 + y * zoom)]
                canvas.create_polygon(*points, fill=part_display_color(part["PartColor"]), outline="")
                outlines.append(points)
            step = visible_grid_step(UNITS_PER_INCH // 4, 1, zoom)
            for size, vertical in ((width, True), (length, False)):
                for position in range(0, size + 1, step):
                    coordinate = 15 + position / UNITS_PER_INCH * zoom
                    major = position % UNITS_PER_INCH == 0
                    ends = ((coordinate, 15, coordinate, 15 + length / UNITS_PER_INCH * zoom)
                            if vertical else
                            (15, coordinate, 15 + width / UNITS_PER_INCH * zoom, coordinate))
                    canvas.create_line(*ends, fill="#666666" if major else "#aaaaaa",
                                       dash=(3, 3), tags=("design-grid",))
            for points in outlines:
                canvas.create_polygon(*points, fill="", outline="black", width=2, tags=("design-seam",))
            canvas.create_rectangle(15, 15, 15 + width / UNITS_PER_INCH * zoom,
                                    15 + length / UNITS_PER_INCH * zoom,
                                    outline="black", width=2)
            status.configure(text=f"{shape}: {len(parts)} fixed pieces; dark outlines are dividing seams. "
                             "The semicircle's flat edge is at the bottom. Accept stages pieces in the tray.")

        def preset(bottom=False):
            width, length = dimensions()
            diameter = measurement(form.variables["Diameter"].get(), "Diameter")
            shape = form.variables["Shape"].get()
            if shape not in ("Circle", "Semicircle"):
                raise FieldError("Choice", "Shape")
            height = diameter if shape == "Circle" else diameter // 2
            form.variables["PositionX"].set(display_measurement(max(0, (width - diameter) // 2)))
            form.variables["PositionY"].set(display_measurement(max(
                0, length - height if bottom else (length - height) // 2)))

        def start_drag(event):
            nonlocal drag
            try:
                diameter, left, top, shape, _, _ = values()
                circular_design(*dimensions(), *values())
            except FieldError:
                return
            x = (event.x - 15) / factor() * UNITS_PER_INCH
            y = (event.y - 15) / factor() * UNITS_PER_INCH
            height = diameter if shape == "Circle" else diameter // 2
            if left <= x <= left + diameter and top <= y <= top + height:
                drag = (x - left, y - top)

        def move_drag(event):
            if drag is None:
                return
            diameter, _, _, shape, _, _ = values()
            width, length = dimensions()
            height = diameter if shape == "Circle" else diameter // 2
            x = round((event.x - 15) / factor() * UNITS_PER_INCH - drag[0])
            y = round((event.y - 15) / factor() * UNITS_PER_INCH - drag[1])
            form.variables["PositionX"].set(display_measurement(max(0, min(width - diameter, x))))
            form.variables["PositionY"].set(display_measurement(max(0, min(length - height, y))))

        def accept():
            accepted(*circular_design(*dimensions(), *values()))
            window.destroy()

        for variable in form.variables.values():
            variable.trace_add("write", draw)
        self.button(controls, "Center", preset)
        self.button(controls, "Bottom Center", lambda: preset(True))
        self.button(actions, "Accept Design", accept)
        self.button(actions, "Cancel", window.destroy)
        canvas.bind("<Configure>", draw)
        canvas.bind("<ButtonPress-1>", start_drag)
        canvas.bind("<B1-Motion>", move_drag)
        def end_drag(_):
            nonlocal drag
            drag = None
        canvas.bind("<ButtonRelease-1>", end_drag)
        draw()

    def open_seam_design(self, block, parts, placements, grid_step, accepted):
        from .ui import Form

        colors = self.db.dropdown_items("Block Parts", "PartColor")
        if not colors:
            raise FieldError("Required", "PartColor")
        window = self.dialog("Draw Seam", "Draw Seam")
        self.show_partial_sketch_window(window, 950, 760)
        self.add_sketch_window_controls(window)
        ttk.Label(window, text="Draw a seam, then select an area to fill.",
                  wraplength=700, padding=4).pack(anchor="w")
        form = Form(window, (Field("PartName", required=True, default="Seam part"),
                             Field("PartColor", "choice", choices=tuple(colors), default=colors[0])), columns=2)
        form.pack(fill="x")
        gap_controls = ttk.Frame(window)
        gap_controls.pack(fill="x")
        gap_form = Form(gap_controls, (Field("GapSize", "length", default="1/16", width=8),), columns=1)
        gap_form.configure(padding=0)
        gap_form.pack(side="left")
        connected_mode = tk.BooleanVar(master=window, value=False)
        mode = ttk.Checkbutton(gap_controls, text="Connected Seam", variable=connected_mode)
        mode.pack(side="left", padx=(5, 5))
        self.attach_help(mode, "ConnectedSeam")
        canvas = tk.Canvas(window, width=650, height=440, background="white", highlightthickness=0)
        message_frame = ttk.Frame(window, padding=4)
        message = tk.Text(message_frame, height=4, width=1, wrap="word", state="disabled",
                          font="TkDefaultFont", takefocus=False)
        message_scroll = ttk.Scrollbar(message_frame, orient="vertical", command=message.yview)
        message.configure(yscrollcommand=message_scroll.set)
        message_scroll.pack(side="right", fill="y")
        message.pack(side="left", fill="both", expand=True)
        controls = ttk.Frame(window, padding=4)
        controls.pack(side="bottom", fill="x")
        message_frame.pack(side="bottom", fill="x")
        canvas.pack(fill="both", expand=True)
        self.watch_dialog(window, form)
        preview_block = {**block, "Scale": "100"}
        part_lookup = {part["ID"]: part for part in parts}
        endpoints, regions, chosen = [], [], None
        selecting_existing = False
        error_text = ""
        targets = []
        gaps = []
        gap_summary = ""
        path_regions = []

        def target_radius():
            return canvas.winfo_fpixels("0.125i")

        def drawing_margin():
            return max(15, math.ceil(target_radius()) + 2)

        def part_for_region(region, color, name="Seam part"):
            part, position = gap_part(region, color, name)
            part_id = min([0, *(item["ID"] for item in parts)]) - 1
            placement_id = min([0, *(item["ID"] for item in placements)]) - 1
            candidate = {**position, "ID": placement_id, "BlockPartID": part_id}
            if not placement_fits(block, [*parts, {**part, "ID": part_id}],
                                  [*placements, candidate], candidate):
                raise FieldError("Choice", "Draw Seam", reason="seam_geometry", detail=(
                    "This area cannot be saved without overlapping another part or extending "
                    "outside the block. Try a different seam or select another area."))
            return part, position

        def zoom():
            _, _, width, height = sketch_extent(
                preview_block, part_lookup, [p for p in placements if not is_in_tray(block, p)], 1)
            margin = drawing_margin()
            return min((max(canvas.winfo_width(), 2 * margin + 1) - 2 * margin) / width,
                       (max(canvas.winfo_height(), 2 * margin + 1) - 2 * margin) / height)

        def draw(*_):
            nonlocal targets
            canvas.delete("all")
            factor = zoom()
            draw_block_sketch(canvas, preview_block, part_lookup,
                              [p for p in placements if not is_in_tray(block, p)],
                              grid_step=grid_step, factor=factor)
            margin = drawing_margin()
            canvas.move("all", margin - 15, margin - 15)
            if connected_mode.get() and endpoints and not regions and not selecting_existing:
                targets = connected_seam_targets(path_regions, endpoints)
            else:
                targets = (seam_corner_targets(block, parts, placements, endpoints[0])
                           if len(endpoints) == 1 and not selecting_existing and not connected_mode.get() else [])
            mode.configure(state="disabled" if endpoints or selecting_existing else "normal")
            undo_button.configure(state="normal" if endpoints and connected_mode.get() else "disabled")
            radius = target_radius()
            for x, y in targets:
                cx, cy = margin + x / UNITS_PER_INCH * factor, margin + y / UNITS_PER_INCH * factor
                canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius,
                                   outline="#005a99", width=2, tags=("seam-target",))
            for index, region in enumerate(regions):
                points = [coord for x, y in region.exterior.coords
                          for coord in (margin + x / UNITS_PER_INCH * factor, margin + y / UNITS_PER_INCH * factor)]
                canvas.create_polygon(*points,
                                      fill=("" if region.interiors else
                                            part_display_color(form.variables["PartColor"].get()) if index == chosen else "#fff6bd"),
                                      stipple="" if index == chosen or region.interiors else "gray50",
                                      outline="#005a99", width=2, tags=("seam-region",))
            if endpoints:
                coords = [coord for x, y in endpoints
                          for coord in (margin + x / UNITS_PER_INCH * factor, margin + y / UNITS_PER_INCH * factor)]
                if len(endpoints) == 1:
                    canvas.create_oval(coords[0] - 4, coords[1] - 4, coords[0] + 4, coords[1] + 4,
                                       fill="red", tags=("seam-line",))
                else:
                    canvas.create_line(*coords, fill="red", width=3, tags=("seam-line",))
            for gap in gaps:
                coordinates = [coord for x, y in gap.exterior.coords
                               for coord in (margin + x / UNITS_PER_INCH * factor,
                                             margin + y / UNITS_PER_INCH * factor)]
                canvas.create_line(*coordinates, fill="#d00000", width=2, tags=("gap-outline",))
                for ring in gap.interiors:
                    coordinates = [coord for x, y in ring.coords
                                   for coord in (margin + x / UNITS_PER_INCH * factor,
                                                 margin + y / UNITS_PER_INCH * factor)]
                    canvas.create_line(*coordinates, fill="#d00000", width=2, tags=("gap-outline",))
                point = gap.representative_point()
                cx, cy = margin + point.x / UNITS_PER_INCH * factor, margin + point.y / UNITS_PER_INCH * factor
                canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius,
                                   outline="#d00000", width=2, tags=("gap-marker",))
            if error_text:
                text = error_text
            elif chosen is not None:
                part, _ = gap_part(regions[chosen], form.variables["PartColor"].get())
                names = (("SideA", "SideB", "SideC") if part["Shape"] == "Custom Triangle" else
                         ("PartWidth", "PartLength", "SlantOffset")
                         if part["Shape"] in ("Parallelogram", "Rhomboid") else ("PartWidth", "PartLength"))
                text = (f"Selected {part['Shape']}: " + " x ".join(
                    display_measurement(part[name]) for name in names) +
                    " in. Accept stages the part; Save Changes persists it.")
            else:
                text = ("Click an existing empty area." if selecting_existing else
                        "Click a highlighted area." if regions else
                        "Click a bend or a boundary to finish; Undo Point removes the last point."
                        if connected_mode.get() and endpoints else
                        "Click a boundary to start the connected seam."
                        if connected_mode.get() else
                        "Click on or inside a corner circle, or choose another boundary point."
                        if len(endpoints) == 1 else "Click the first seam endpoint." if not endpoints else
                        "Click one of the highlighted areas.")
            if gap_summary:
                text += "\n" + gap_summary
            if message.get("1.0", "end-1c") != text:
                message.configure(state="normal")
                message.delete("1.0", "end")
                message.insert("1.0", text)
                message.configure(state="disabled")

        def click(event):
            nonlocal endpoints, regions, chosen, error_text, path_regions
            factor = zoom()
            margin = drawing_margin()
            point = ((event.x - margin) / factor * UNITS_PER_INCH,
                     (event.y - margin) / factor * UNITS_PER_INCH)
            error_text = ""
            if connected_mode.get() and not regions and not selecting_existing:
                tolerance = (target_radius() + 1) / factor * UNITS_PER_INCH
                try:
                    point = snap_seam_endpoint(block, parts, placements, point, grid_step, tolerance,
                                               corner_targets=targets if endpoints else None)
                    if not endpoints:
                        choices = []
                        for region in empty_regions(block, parts, placements):
                            boundary_point = nearest_points(Point(point), region.boundary)[1]
                            distance = Point(point).distance(boundary_point)
                            if distance <= 1:
                                choices.append((distance, region, (boundary_point.x, boundary_point.y)))
                        if not choices:
                            raise FieldError("Choice", "Draw Seam", reason="seam_geometry",
                                             detail="Start the connected seam on an empty area's boundary.")
                        _, _, point = min(choices, key=lambda item: item[0])
                        path_regions = [region for _, region, boundary in choices
                                        if math.dist(boundary, point) <= 0.001]
                        endpoints = [point]
                    else:
                        options = []
                        for region in path_regions:
                            boundary = nearest_points(Point(point), region.boundary)[1]
                            complete = Point(point).distance(boundary) <= 1
                            candidate = (boundary.x, boundary.y) if complete else point
                            result = connected_seam_region(region, [*endpoints, candidate], complete)
                            if result is not None:
                                options.append((region, candidate, complete, result))
                        if not options:
                            raise FieldError("Choice", "Draw Seam", reason="seam_geometry", detail=(
                                "The seam must stay inside one empty area without crossing itself or a part. "
                                "Choose another point or use Undo Point."))
                        _, point, complete, result = options[0]
                        endpoints.append(point)
                        if complete:
                            regions = result
                        else:
                            path_regions = [region for region, candidate, is_complete, _ in options
                                            if not is_complete and math.dist(candidate, point) <= 0.001]
                except FieldError as error:
                    error_text = self.db.error_message(error)
            elif len(endpoints) < 2 and not selecting_existing and not connected_mode.get():
                # Include the outer pixel of the two-pixel circle outline in its hit area.
                tolerance = (target_radius() + 1) / factor * UNITS_PER_INCH
                try:
                    point = snap_seam_endpoint(block, parts, placements, point, grid_step, tolerance,
                                               corner_targets=targets if endpoints else None)
                    endpoints.append(point)
                    if len(endpoints) == 2:
                        snapped, regions = split_empty_region(block, parts, placements, *endpoints, tolerance)
                        endpoints = list(snapped)
                except FieldError as error:
                    if len(endpoints) == 2:
                        endpoints = endpoints[:1]
                    regions, chosen = [], None
                    error_text = self.db.error_message(error)
            else:
                selected = next((index for index, region in enumerate(regions)
                                 if region.covers(Point(point))), None)
                if selected is not None:
                    try:
                        part_for_region(regions[selected], form.variables["PartColor"].get())
                        chosen = selected
                    except FieldError as error:
                        chosen = None
                        error_text = self.db.error_message(error)
            draw()

        def reset():
            nonlocal endpoints, regions, chosen, error_text, selecting_existing, path_regions
            endpoints, regions, chosen, error_text = [], [], None, ""
            selecting_existing = False
            path_regions = []
            draw()

        def select_existing():
            nonlocal endpoints, regions, chosen, error_text, selecting_existing, path_regions
            endpoints, regions, chosen, error_text = [], empty_regions(block, parts, placements), None, ""
            selecting_existing = True
            path_regions = []
            draw()

        def undo_point():
            nonlocal endpoints, regions, chosen, error_text, path_regions
            if endpoints:
                endpoints = endpoints[:-1]
                regions, chosen, error_text = [], None, ""
                path_regions = [region for region in empty_regions(block, parts, placements)
                                if endpoints and Point(endpoints[0]).distance(region.boundary) <= 0.001
                                and (len(endpoints) == 1 or
                                     connected_seam_region(region, endpoints) is not None)]
            draw()

        def check_gaps():
            nonlocal gaps, gap_summary
            minimum = measurement(gap_form.variables["GapSize"].get(), "GapSize")
            gaps = uncovered_gaps(block, parts, placements, minimum)
            gap_summary = (f"Check Gaps: {len(gaps)} uncovered "
                           f"{'area' if len(gaps) == 1 else 'areas'} above "
                           f"{display_measurement(minimum)} in (finished size). "
                           "Unfinished areas are included; red marks indicate their locations.")
            draw()

        def clear_gap_check(*_):
            nonlocal gaps, gap_summary
            gaps, gap_summary = [], ""
            draw()

        def accept():
            if chosen is None:
                raise FieldError("Choice", "Draw Seam", reason="seam_geometry", detail="Select an area first.")
            color, name = form.variables["PartColor"].get(), form.variables["PartName"].get().strip()
            if color not in colors:
                raise FieldError("Choice", "PartColor")
            if not name:
                raise FieldError("Required", "PartName")
            part, position = part_for_region(regions[chosen], color, name)
            accepted(part, position)
            window.destroy()

        self.button(gap_controls, "Check Gaps", check_gaps)
        undo_button = self.button(gap_controls, "Undo Point", undo_point)
        self.button(controls, "Reset Seam", reset)
        self.button(controls, "Select Empty Area", select_existing)
        self.button(controls, "Accept Part", accept)
        self.button(controls, "Cancel", window.destroy)
        canvas.bind("<Configure>", draw)
        canvas.bind("<Button-1>", lambda event: self.command(lambda: click(event))())
        form.variables["PartColor"].trace_add("write", draw)
        gap_form.variables["GapSize"].trace_add("write", clear_gap_check)
        connected_mode.trace_add("write", draw)
        draw()

    def open_block_sketch(self, block_id=None, on_change=None):
        from .ui import Form
        regular_block = block_id is None
        if regular_block:
            selected_ids = self.block_list.tree.selection()
            if len(selected_ids) > 1:
                if self.allow_block_discard():
                    self.open_block_comparison([int(item) for item in selected_ids])
                return
            block_id = self.require_block()
            if not self.allow_block_discard():
                return
            self.block_form.assign(self.block_initial)
        revision = self.block_revision if regular_block else self.db.get_block(block_id)["Revision"]
        window = self.dialog("Block Sketch", "Block Sketch")
        self.show_partial_sketch_window(window, 1000, 850)
        self.add_sketch_window_controls(window)
        window.nav.title.configure(text="Block Sketch")
        legend = ttk.Label(window, text="Labels: part ID / instance number", padding=(8, 0))
        legend.pack(anchor="w")

        block = self.db.get_block(block_id)
        scale = float(Decimal(block["Scale"]) / 100)
        width = block["FinishedWidth"] / UNITS_PER_INCH * scale
        length = block["FinishedLength"] / UNITS_PER_INCH * scale
        content = ttk.Frame(window)
        sidebar = ttk.Frame(content, width=340, padding=(8, 4))
        sidebar.pack(side="right", fill="y")
        sidebar.pack_propagate(False)
        actions = ttk.Frame(sidebar, padding=4)
        actions.pack(side="bottom", fill="x")
        sidebar_canvas = tk.Canvas(sidebar, highlightthickness=0)
        self.attach_help(sidebar_canvas, "BlockSketch")
        sidebar_scroll = ttk.Scrollbar(sidebar, orient="vertical", command=sidebar_canvas.yview)
        sidebar_canvas.configure(yscrollcommand=sidebar_scroll.set)
        sidebar_scroll.pack(side="right", fill="y")
        sidebar_canvas.pack(side="left", fill="both", expand=True)
        sidebar_body = ttk.Frame(sidebar_canvas)
        sidebar_window = sidebar_canvas.create_window((0, 0), window=sidebar_body, anchor="nw")
        sidebar_body.bind("<Configure>", lambda _: sidebar_canvas.configure(scrollregion=sidebar_canvas.bbox("all")))
        sidebar_canvas.bind("<Configure>", lambda event: sidebar_canvas.itemconfigure(sidebar_window, width=event.width))
        tray_help = ttk.Label(
            sidebar_body, text="Drag tray icons onto the block. Return a part to the tray to rotate before placing it.",
            wraplength=300)
        tray_help.pack(fill="x", pady=(0, 6))
        selector_frame = ttk.LabelFrame(sidebar_body, text="Instances", padding=4)
        selector_frame.pack(fill="x", pady=(0, 6))
        selector_canvas = tk.Canvas(selector_frame, width=300, height=108, highlightthickness=0)
        self.attach_help(selector_canvas, "BlockSketch")
        selector_scroll = ttk.Scrollbar(selector_frame, orient="vertical", command=selector_canvas.yview)
        selector_canvas.configure(yscrollcommand=selector_scroll.set)
        selector_canvas.pack(side="left", fill="both", expand=True)
        selector_scroll.pack(side="right", fill="y")
        selector_strip = ttk.Frame(selector_canvas)
        selector_window = selector_canvas.create_window((0, 0), window=selector_strip, anchor="nw")
        selector_strip.bind(
            "<Configure>",
            lambda _: selector_canvas.configure(scrollregion=selector_canvas.bbox("all")),
        )
        selector_canvas.bind(
            "<Configure>",
            lambda event: selector_canvas.itemconfigure(selector_window, width=event.width),
        )
        tray_actions = ttk.Frame(sidebar_body)
        tray_actions.pack(fill="x", pady=(0, 4))
        canvas = tk.Canvas(content, width=600, height=450, background="white")
        self.attach_help(canvas, "BlockSketch")
        tray_frame = ttk.LabelFrame(content, text="Tray")
        tray_frame.pack(side="right", fill="y")
        tray = tk.Canvas(tray_frame, width=120, highlightthickness=0, background="white")
        self.attach_help(tray, "BlockSketch")
        tray_scroll = ttk.Scrollbar(tray_frame, orient="vertical", command=tray.yview)
        tray.configure(yscrollcommand=tray_scroll.set)
        tray_scroll.pack(side="right", fill="y")
        tray.pack(side="left", fill="both", expand=True)
        fields = (Field("Placement", "choice"), Field("PositionX", required=True, default="0"),
                  Field("PositionY", required=True, default="0"),
                  Field("Rotation", required=True, default="0"),
                  Field("Mirror", "choice", choices=("No", "Yes"), default="No"))
        form = Form(sidebar_body, fields, columns=1, database=self.db, dropdown_scope="Block Sketch")
        self.watch_dialog(window, form)
        grid_choices = ("1", "1/2", "1/4")
        grid_form = Form(window, (
            Field("GridSize", "choice", choices=("Auto", *grid_choices), default="Auto", width=8),
            Field("SnapSize", "choice", choices=(*grid_choices, "1/8"), default="1/8", width=8)),
            database=self.db, dropdown_scope="Block Sketch")
        grid_form.pack(fill="x")
        grid_legend = ttk.Label(window, padding=(8, 2))
        grid_legend.pack(anchor="w")
        content.pack(fill="both", expand=True)
        messages = ttk.Frame(sidebar_body)
        status = ttk.Label(messages)
        dimensions = ttk.Label(messages, text="Select a placement to see cut dimensions.")
        messages.columnconfigure(0, weight=1)
        status.grid(row=0, column=0, sticky="ew", padx=4, pady=2)
        dimensions.grid(row=1, column=0, sticky="ew", padx=4, pady=2)
        messages.bind("<Configure>", lambda event: (
            status.configure(wraplength=max(1, event.width - 16)),
            dimensions.configure(wraplength=max(1, event.width - 16))))
        form.pack(fill="x", pady=(0, 6))
        messages.pack(fill="x")
        canvas.pack(side="left", fill="both", expand=True)
        last_placement = ""
        parts = {p["ID"]: dict(p) for p in self.db.block_parts(block_id)}
        placements = {p["ID"]: dict(p) for p in self.db.block_placements(block_id)}
        original_parts = {key: dict(value) for key, value in parts.items()}
        original_placements = {key: dict(value) for key, value in placements.items()}
        placement_fields = ("X", "Y", "Rotation", "Mirrored")
        preview = None
        drag_start = drag_origin = None
        selector_buttons = {}

        def changed_placements():
            return [p for key, p in placements.items()
                    if key in original_placements
                    and any(p[name] != original_placements[key][name] for name in placement_fields)]

        def changed_applique():
            return {key: bool(part["Applique"]) for key, part in parts.items()
                    if key in original_parts and part["Applique"] != original_parts[key]["Applique"]}

        def new_parts():
            return [part for key, part in parts.items() if key not in original_parts]

        self.dialog_dirty[window] = lambda: bool(changed_placements() or changed_applique() or new_parts() or preview)

        def view_factor():
            return sketch_factor(canvas, block, parts,
                                 [p for p in placements.values() if not is_in_tray(block, p)], scale)

        def draw():
            displayed = [preview if preview is not None and p["ID"] == preview["ID"] else p
                         for p in placements.values()]
            choices = {f"{parts[p['BlockPartID']]['PartName']} / part {p['BlockPartID']} / instance {p['Instance']}":
                       p for p in displayed}
            form.widgets["Placement"].configure(values=tuple(choices))
            selected_id = next((p["ID"] for p in displayed
                                if choices.get(form.variables["Placement"].get(), {}).get("ID") == p["ID"]), None)
            grid_value = grid_form.variables["GridSize"].get()
            grid_step = (max(UNITS_PER_INCH // 4, automatic_grid_step(list(parts.values()))) if grid_value == "Auto"
                         else measurement(grid_value, "GridSize"))
            snap_step = measurement(grid_form.variables["SnapSize"].get(), "SnapSize")
            shown_on_block = [p for p in displayed if not is_in_tray(block, p) or p is preview]
            visible_step = draw_block_sketch(canvas, block, parts, shown_on_block, selected_id, grid_step, view_factor())
            tray.delete("all")
            icons = [p for p in placements.values() if is_in_tray(block, p)]
            for index, p in enumerate(icons):
                part = parts[p["BlockPartID"]]
                geom = placed_shape(part, {**p, "X": 0, "Y": 0}, 1)
                minx, miny, maxx, maxy = geom.bounds
                icon_factor = min(42 / (maxx - minx), 38 / (maxy - miny))
                x, y = 30 + (index % 2) * 55, 25 + (index // 2) * 65
                center_x, center_y = (minx + maxx) / 2, (miny + maxy) / 2
                points = [coord for px, py in geom.exterior.coords
                          for coord in (x + (px - center_x) * icon_factor, y + (py - center_y) * icon_factor)]
                tags = ("tray-icon", f"placement-{p['ID']}")
                tray.create_polygon(*points, fill=part_display_color(part["PartColor"]),
                                    outline="#a00000" if p["ID"] == selected_id else "black",
                                    width=2, tags=tags)
                tray.create_text(x, y + 26, text=f"{part['ID']}/{p['Instance']}", tags=tags)
            tray.configure(scrollregion=(0, 0, 110, max(1, math.ceil(len(icons) / 2) * 65)))
            grid_legend.configure(text=f"Grid: {display_measurement(grid_step)} in; "
                                  f"Visible lines: {display_measurement(visible_step)} in; "
                                  f"Snap: {display_measurement(snap_step)} in (unscaled). "
                                  "Part and block edges may snap between grid lines.")
            for number, p in enumerate(displayed, 1):
                button = selector_buttons.get(p["ID"])
                if button is None:
                    button = ttk.Button(selector_strip, text=str(number), width=3,
                                        command=self.command(lambda placement_id=p["ID"]: choose_instance(placement_id)))
                    selector_buttons[p["ID"]] = button
                    self.attach_help(button, "BlockSketch")
                button.grid(row=(number - 1) // 6, column=(number - 1) % 6, padx=2, pady=2)
                button.configure(text=str(number))
            issues = validate_layout(block, list(parts.values()), displayed)
            status.configure(text="; ".join(issues) if issues else "Layout is valid.")
            return choices

        def selected():
            choices = draw()
            if form.variables["Placement"].get() not in choices:
                raise FieldError("Required", "Placement")
            return choices[form.variables["Placement"].get()]

        def load():
            nonlocal last_placement
            choice = form.variables["Placement"].get()
            if choice != last_placement and last_placement:
                form.variables["Placement"].set(last_placement)
                if not stage_current():
                    return
                form.variables["Placement"].set(choice)
            p = selected()
            part = parts[p["BlockPartID"]]
            cut = cutting_shape(part, scale, block["SeamAllowance"])
            minx, miny, maxx, maxy = cut.bounds
            cut_width = display_fractional_measurement(Decimal(str(maxx - minx)) * UNITS_PER_INCH, round_up=True)
            cut_length = display_fractional_measurement(Decimal(str(maxy - miny)) * UNITS_PER_INCH, round_up=True)
            dimensions.configure(text=f"Fabric rectangle needed (with seam allowance): {cut_width} x {cut_length} in "
                                 "(~ rounded up to 1/16 in; uniform seam offset)")
            for name, value in (("PositionX", display_measurement(p["X"]) if p["X"] else "0"),
                                ("PositionY", display_measurement(p["Y"]) if p["Y"] else "0"),
                                ("Rotation", str(p["Rotation"])),
                                ("Mirror", "Yes" if p["Mirrored"] else "No")):
                form.variables[name].set(value)
            self.dialog_forms[window] = (form, form.values())
            last_placement = choice

        def choose_instance(placement_id):
            choices = draw()
            name = next((name for name, p in choices.items() if p["ID"] == placement_id), None)
            if name is None or name == form.variables["Placement"].get():
                return
            form.variables["Placement"].set(name)
            load()

        def preserves_staged(candidate, candidate_parts):
            proposed = {**placements, candidate["ID"]: candidate}
            flagged = {key for key, part in candidate_parts.items()
                       if key not in original_parts or part["Applique"] != original_parts[key]["Applique"]}
            for p in proposed.values():
                if p["ID"] == candidate["ID"]:
                    continue
                if is_in_tray(block, p):
                    continue
                if (p["BlockPartID"] not in flagged and
                        not any(p[name] != original_placements[p["ID"]][name] for name in placement_fields)):
                    continue
                if not placement_fits(block, list(candidate_parts.values()), list(proposed.values()), p):
                    return False
            return True

        def stage_current():
            from .ui import nonnegative_measurement
            if not last_placement or form.values() == self.dialog_forms[window][1]:
                return True
            p = selected()
            values = form.values()
            if values["Mirror"] not in ("Yes", "No"):
                raise FieldError("Choice", "Mirror")
            try:
                rotation = int(values["Rotation"])
            except ValueError as error:
                raise FieldError("Choice", "Rotation") from error
            if not 0 <= rotation < 360:
                raise FieldError("Choice", "Rotation")
            baseline = self.dialog_forms[window][1]
            x = (p["X"] if is_in_tray(block, p) and values["PositionX"] == baseline["PositionX"]
                 else nonnegative_measurement(values["PositionX"], "PositionX"))
            y = (p["Y"] if is_in_tray(block, p) and values["PositionY"] == baseline["PositionY"]
                 else nonnegative_measurement(values["PositionY"], "PositionY"))
            candidate = {**p, "X": x, "Y": y, "Rotation": rotation,
                         "Mirrored": values["Mirror"] == "Yes"}
            if is_in_tray(block, p) and (x, y) == (p["X"], p["Y"]):
                aligned = candidate
            else:
                factor = view_factor()
                aligned = align_placement(
                    block, list(parts.values()), list(placements.values()), candidate, x, y,
                    measurement(grid_form.variables["SnapSize"].get(), "SnapSize"), 10 / factor)
            if aligned is None or (not is_in_tray(block, aligned) and not preserves_staged(aligned, parts)):
                status.configure(text="Edit rejected: the placement must fit and align without invalidating staged changes.")
                return False
            placements[p["ID"]] = aligned
            form.variables["PositionX"].set(display_measurement(aligned["X"]))
            form.variables["PositionY"].set(display_measurement(aligned["Y"]))
            self.dialog_forms[window] = (form, form.values())
            draw()
            return True

        def return_to_tray():
            if not last_placement:
                raise FieldError("Required", "Placement")
            if not stage_current():
                return
            p = selected()
            if is_in_tray(block, p):
                return
            bottom = 0
            for other in placements.values():
                if is_in_tray(block, other):
                    geom = placed_shape(parts[other["BlockPartID"]], other)
                    bottom = max(bottom, math.ceil(geom.bounds[3] * UNITS_PER_INCH) + SKETCH_TRAY_GAP)
            placements[p["ID"]] = {**p, "X": block["FinishedWidth"] + SKETCH_TRAY_GAP, "Y": bottom}
            last_values = placements[p["ID"]]
            form.variables["PositionX"].set(display_measurement(last_values["X"]))
            form.variables["PositionY"].set(display_measurement(last_values["Y"]))
            self.dialog_forms[window] = (form, form.values())
            draw()

        def revert_part():
            nonlocal last_placement
            if not last_placement:
                raise FieldError("Required", "Placement")
            p = selected()
            if p["ID"] not in original_placements:
                del placements[p["ID"]]
                del parts[p["BlockPartID"]]
                selector_buttons.pop(p["ID"]).destroy()
                last_placement = ""
                form.variables["Placement"].set("")
                self.dialog_forms[window] = (form, form.values())
                draw()
                return
            original = dict(original_placements[p["ID"]])
            others_changed = bool(changed_applique()) or any(
                item["ID"] != p["ID"] for item in changed_placements())
            if (not is_in_tray(block, original)
                    and ((others_changed and not placement_fits(
                        block, list(parts.values()), list(placements.values()), original))
                         or not preserves_staged(original, parts))):
                status.configure(text="Cannot revert: the saved position conflicts with staged changes.")
                return
            placements[p["ID"]] = original
            load()
            draw()

        def save():
            nonlocal revision, original_parts, original_placements, last_placement
            if not stage_current():
                return
            modified, applique = changed_placements(), changed_applique()
            added = new_parts()
            if not modified and not applique and not added:
                return
            pending = [(part, next(p for p in placements.values() if p["BlockPartID"] == part["ID"]))
                       for part in added]
            self.db.save_block_placements(
                block_id, revision, [{**p, "Mirrored": bool(p["Mirrored"])} for p in modified], applique, pending)
            revision += 1
            if added:
                parts.clear()
                parts.update({p["ID"]: dict(p) for p in self.db.block_parts(block_id)})
                placements.clear()
                placements.update({p["ID"]: dict(p) for p in self.db.block_placements(block_id)})
                for button in selector_buttons.values():
                    button.destroy()
                selector_buttons.clear()
                form.variables["Placement"].set("")
                last_placement = ""
            original_placements = {key: dict(value) for key, value in placements.items()}
            original_parts = {key: dict(value) for key, value in parts.items()}
            if regular_block:
                self.block_revision = revision
            if on_change:
                on_change(revision)
            self.dialog_forms[window] = (form, form.values())
            draw()

        def draw_seam():
            if block["Status"] != "Draft":
                raise FieldError("Conflict", "QuiltBlock", reason="approved")
            if not stage_current():
                return

            def accepted(part, position):
                part_id = min([0, *parts]) - 1
                placement_id = min([0, *placements]) - 1
                part["ID"] = part_id
                position.update(ID=placement_id, BlockPartID=part_id)
                parts[part_id] = part
                placements[placement_id] = position
                draw()

            self.open_seam_design(block, list(parts.values()), list(placements.values()),
                                  measurement(grid_form.variables["SnapSize"].get(), "SnapSize"), accepted)

        def design_circle():
            if block["Status"] != "Draft":
                raise FieldError("Conflict", "QuiltBlock", reason="approved")
            if not stage_current():
                return

            def accepted(new_parts, new_positions):
                bottom = max((math.ceil(placed_shape(parts[p["BlockPartID"]], p).bounds[3] * UNITS_PER_INCH)
                              + SKETCH_TRAY_GAP for p in placements.values() if is_in_tray(block, p)), default=0)
                for part, position in zip(new_parts, new_positions):
                    part_id = min([0, *parts]) - 1
                    placement_id = min([0, *placements]) - 1
                    part["ID"] = part_id
                    part["Vertices"] = None
                    position.update(ID=placement_id, BlockPartID=part_id,
                                    X=block["FinishedWidth"] + SKETCH_TRAY_GAP, Y=bottom)
                    parts[part_id] = part
                    placements[placement_id] = position
                    bottom = math.ceil(placed_shape(part, position).bounds[3] * UNITS_PER_INCH) + SKETCH_TRAY_GAP
                draw()

            self.open_circular_design(block, accepted)

        def placement_at(event):
            hits = []
            for item in reversed(canvas.find_overlapping(event.x - 3, event.y - 3, event.x + 3, event.y + 3)):
                for tag in canvas.gettags(item):
                    if tag.startswith("placement-"):
                        try:
                            hits.append(int(tag.removeprefix("placement-")))
                        except ValueError:
                            pass
            selected_placement = next((p["ID"] for name, p in draw().items()
                                       if name == form.variables["Placement"].get()), None)
            return selected_placement if selected_placement in hits else next(iter(hits), None)

        def start_drag(event):
            nonlocal drag_start, drag_origin
            placement_id = placement_at(event)
            if placement_id is None:
                return
            choices = draw()
            name = next((name for name, p in choices.items() if p["ID"] == placement_id), None)
            if name is None:
                return
            choose_instance(placement_id)
            if form.variables["Placement"].get() != name:
                return
            if not stage_current():
                return
            drag_start, drag_origin = (event.x_root, event.y_root), dict(placements[placement_id])

        def start_tray_drag(event):
            nonlocal drag_start, drag_origin
            x, y = tray.canvasx(event.x), tray.canvasy(event.y)
            hits = tray.find_overlapping(x - 3, y - 3, x + 3, y + 3)
            placement_id = next((int(tag.removeprefix("placement-"))
                                 for item in reversed(hits) for tag in tray.gettags(item)
                                 if tag.startswith("placement-")), None)
            if placement_id is None:
                return
            choose_instance(placement_id)
            if not stage_current():
                return
            if selected()["ID"] != placement_id:
                return
            drag_start, drag_origin = (event.x_root, event.y_root), dict(placements[placement_id])

        def move_drag(event):
            nonlocal preview
            if drag_start is None or drag_origin is None:
                return
            factor = view_factor()
            units_per_pixel = UNITS_PER_INCH / (factor * scale)
            if is_in_tray(block, drag_origin):
                x, y = event.x_root - canvas.winfo_rootx(), event.y_root - canvas.winfo_rooty()
                if not (0 <= x < canvas.winfo_width() and 0 <= y < canvas.winfo_height()):
                    preview = None
                    draw()
                    return
                shape = placed_shape(parts[drag_origin["BlockPartID"]],
                                     {**drag_origin, "X": 0, "Y": 0}, scale)
                minx, miny, maxx, maxy = shape.bounds
                px = (x - 15 - (maxx - minx) * factor / 2) * units_per_pixel
                py = (y - 15 - (maxy - miny) * factor / 2) * units_per_pixel
            else:
                px = drag_origin["X"] + (event.x_root - drag_start[0]) * units_per_pixel
                py = drag_origin["Y"] + (event.y_root - drag_start[1]) * units_per_pixel
            preview = {
                **drag_origin,
                "X": max(0, round(px)),
                "Y": max(0, round(py)),
            }
            for name, coordinate in (("PositionX", "X"), ("PositionY", "Y")):
                form.variables[name].set(display_measurement(preview[coordinate]))
            draw()

        def find_open_position(parts, placements, moving, x, y, step, tolerance):
            part = parts[moving["BlockPartID"]]
            scale_factor = scale / UNITS_PER_INCH
            geom = placed_shape(part, moving, scale)
            gx = geom.bounds[2] - geom.bounds[0]
            gy = geom.bounds[3] - geom.bounds[1]
            xs = {0, max(0, round(block["FinishedWidth"] - gx / scale_factor))}
            ys = {0, max(0, round(block["FinishedLength"] - gy / scale_factor))}
            for other in placements:
                if other["ID"] == moving["ID"]:
                    continue
                other_part = parts[other["BlockPartID"]]
                bounds = placed_shape(other_part, other, scale).bounds
                xs.update(max(0, round(value / scale_factor)) for value in (bounds[0], bounds[2],
                                                                            bounds[0] - gx, bounds[2] - gx))
                ys.update(max(0, round(value / scale_factor)) for value in (bounds[1], bounds[3],
                                                                            bounds[1] - gy, bounds[3] - gy))
            xs.add(max(0, round(x / step) * step))
            ys.add(max(0, round(y / step) * step))
            candidates = sorted(((cx, cy) for cx in xs for cy in ys),
                                key=lambda item: ((item[0] - x) ** 2 + (item[1] - y) ** 2,
                                                  item[0], item[1]))
            for cx, cy in candidates:
                result = align_placement(block, list(parts.values()), placements, moving,
                                         cx, cy, step, tolerance)
                if result is not None:
                    return result
            return None

        def finish_drag(event):
            nonlocal drag_start, drag_origin, preview
            if drag_start is None or drag_origin is None:
                return
            start = drag_start
            origin = drag_origin
            drag_start = drag_origin = None
            released_over_canvas = (canvas.winfo_rootx() <= event.x_root < canvas.winfo_rootx() + canvas.winfo_width()
                                    and canvas.winfo_rooty() <= event.y_root < canvas.winfo_rooty() + canvas.winfo_height())
            if (math.dist(start, (event.x_root, event.y_root)) < 3 or preview is None
                    or (is_in_tray(block, origin) and not released_over_canvas)):
                preview = None
                load()
                draw()
                return
            moving = preview or origin
            current_placements = list(placements.values())
            factor = view_factor()
            tolerance = 10 / factor
            step = measurement(grid_form.variables["SnapSize"].get(), "SnapSize")
            result = align_placement(block, list(parts.values()), current_placements, moving,
                                     moving["X"], moving["Y"], step, tolerance)
            candidate_parts = parts
            if result is None and not parts[moving["BlockPartID"]]["Applique"]:
                geometry = placed_shape(parts[moving["BlockPartID"]], moving, scale)
                overlaps = any(
                    geometry.intersection(placed_shape(parts[p["BlockPartID"]], p, scale)).area > 1e-8
                    for p in current_placements if p["ID"] != moving["ID"] and
                    not parts[p["BlockPartID"]]["Applique"]
                )
                if overlaps and messagebox.askyesno(
                        "Make Applique?", "This part overlaps another part without a nearby aligned edge. "
                        "Make all instances of this part Applique?", parent=window):
                    applique_parts = dict(parts)
                    applique_parts[moving["BlockPartID"]] = {
                        **parts[moving["BlockPartID"]], "Applique": True,
                    }
                    result = align_placement(block, list(applique_parts.values()), current_placements, moving,
                                             moving["X"], moving["Y"], step, tolerance)
                    if result is not None:
                        candidate_parts = applique_parts
                elif overlaps:
                    result = find_open_position(parts, current_placements, moving, moving["X"], moving["Y"],
                                                step, tolerance)
            preview = None
            if result is None or not preserves_staged(result, candidate_parts):
                load()
                status.configure(text="Drop rejected: no valid position without invalidating staged changes.")
                return
            placements[result["ID"]] = result
            parts.update(candidate_parts)
            for name, coordinate in (("PositionX", "X"), ("PositionY", "Y")):
                form.variables[name].set(display_measurement(result[coordinate]))
            self.dialog_forms[window] = (form, form.values())
            draw()

        def close():
            has_pending = bool(changed_placements() or changed_applique() or new_parts() or preview)
            if (form.values() == self.dialog_forms[window][1] and not has_pending) or messagebox.askyesno(
                    "Unsaved Changes", "Discard unsaved placement details?", parent=window):
                window.destroy()

        def print_sketch():
            if not stage_current():
                return
            path = filedialog.asksaveasfilename(
                parent=window, title="Save Block Sketch", confirmoverwrite=True, defaultextension=".html",
                initialfile="QuiltBlock.html", filetypes=(("HTML report", "*.html"),))
            if not path:
                return
            current = block
            issues = validate_layout(current, list(parts.values()), list(placements.values()))
            tray_items = [p for p in placements.values() if is_in_tray(current, p)]
            positioned = [p for p in placements.values() if not is_in_tray(current, p)]
            _, _, view_width, view_length = sketch_extent(current, parts, positioned, scale)
            factor = min((560 if tray_items else 700) / view_width, 500 / view_length)
            block_width, block_height = width * factor, length * factor
            drawing_width = view_width * factor
            report_width = drawing_width + (140 if tray_items else 0)
            report_height = max(view_length * factor, math.ceil(len(tray_items) / 2) * 62)
            svg, outlines, labels = [], [], []
            lines = []
            cutting_outlines = []
            tray_index = 0
            for p in sorted(placements.values(), key=lambda item: bool(parts[item["BlockPartID"]]["Applique"])):
                part = parts[p["BlockPartID"]]
                if is_in_tray(current, p):
                    geom = placed_shape(part, {**p, "X": 0, "Y": 0}, 1)
                    x1, y1, x2, y2 = geom.bounds
                    icon_factor = min(44 / (x2 - x1), 38 / (y2 - y1))
                    cx, cy = drawing_width + 45 + tray_index % 2 * 60, 25 + tray_index // 2 * 62
                    ox, oy = cx - (x1 + x2) * icon_factor / 2, cy - (y1 + y2) * icon_factor / 2
                    points = " ".join(f"{ox + x * icon_factor:.4f},{oy + y * icon_factor:.4f}"
                                      for x, y in geom.exterior.coords)
                    labels.append((cx, cy + 24, f'{part["ID"]}/{p["Instance"]}'))
                    tray_index += 1
                else:
                    geom = placed_shape(part, p, scale)
                    points = " ".join(f"{x * factor:.4f},{y * factor:.4f}" for x, y in geom.exterior.coords)
                    center = geom.representative_point()
                    labels.append((center.x * factor, center.y * factor, f'{part["ID"]}/{p["Instance"]}'))
                color = part_display_color(part["PartColor"])
                svg.append(f'<polygon points="{points}" fill="{color}"/>')
                outlines.append(points)
                cut = cutting_shape(part, scale, current["SeamAllowance"])
                x1, y1, x2, y2 = cut.bounds
                offset_points = " ".join(
                    f"{(x - x1) * 120 / max(x2 - x1, y2 - y1):.4f},"
                    f"{(y - y1) * 120 / max(x2 - x1, y2 - y1):.4f}"
                    for x, y in cut.exterior.coords)
                cutting_outlines.append(
                    f'<h3>{escape(part["PartName"])} ({part["ID"]}/{p["Instance"]})</h3>'
                    f'<svg xmlns="http://www.w3.org/2000/svg" width="125" height="125">'
                    f'<polygon points="{offset_points}" fill="none" stroke="black"/></svg>')
                cut_width = display_fractional_measurement(Decimal(str(x2 - x1)) * UNITS_PER_INCH, round_up=True)
                cut_length = display_fractional_measurement(Decimal(str(y2 - y1)) * UNITS_PER_INCH, round_up=True)
                lines.append(f'{part["PartName"]} ({part["ID"]}/{p["Instance"]}, {part["Shape"]}, '
                             f'{part["PartColor"]}): fabric rectangle needed (with seam allowance) {cut_width} x {cut_length} in')
            for points in outlines:
                svg.append(f'<polygon points="{points}" fill="none" stroke="black" stroke-width="4"/>')
                svg.append(f'<polygon points="{points}" fill="none" stroke="white" stroke-width="2"/>')
            svg.append(f'<rect x="0" y="0" width="{block_width}" height="{block_height}" '
                       'fill="none" stroke="#444"/>')
            if tray_items:
                divider_x = drawing_width + 10
                svg.append(f'<line x1="{divider_x}" y1="0" x2="{divider_x}" '
                           f'y2="{report_height}" stroke="#666" stroke-dasharray="4,4"/>')
            for x, y, label in labels:
                badge_width = max(34, len(label) * 9 + 8)
                svg.append(f'<rect x="{x - badge_width / 2:.4f}" y="{y - 10:.4f}" '
                           f'width="{badge_width}" height="20" fill="#fffde7" stroke="black"/>')
                svg.append(f'<text x="{x:.4f}" y="{y:.4f}" text-anchor="middle" '
                           f'dominant-baseline="central" font-size="14" font-weight="bold">{label}</text>')
            report = ('<!doctype html><html><head><meta charset="utf-8"><title>Block sketch</title>'
                      '<style>body{font-family:sans-serif}pre{white-space:pre-wrap}'
                      '@media print{button{display:none}}</style></head><body>'
                      f'<h1>{escape(current["BlockName"])}</h1>'
                      f'<p>{escape("; ".join(issues) if issues else "Layout is valid.")}</p>'
                      '<p>Labels: part ID / instance number</p>'
                      '<p>~ marks cut dimensions rounded up to 1/16 in.</p>'
                      '<button onclick="window.print()">Print</button>'
                      f'<svg xmlns="http://www.w3.org/2000/svg" width="{report_width}" '
                      f'height="{report_height}">{"".join(svg)}</svg>'
                      f'<pre>{escape(chr(10).join(lines))}</pre>'
                      '<h2>Cutting outlines (not to scale)</h2>' + "".join(cutting_outlines) +
                      '<script>window.addEventListener("load",()=>window.print());</script></body></html>')
            destination = Path(path).resolve()
            with destination.open("w", encoding="utf-8") as output:
                output.write(report)
            if not webbrowser.open(destination.as_uri()):
                raise FieldError("Database", "Print", detail=f"Open {destination} manually and print.")

        form.widgets["Placement"].bind("<<ComboboxSelected>>", self.command(load))
        for variable in grid_form.variables.values():
            variable.trace_add("write", lambda *_: draw())
        canvas.bind("<Configure>", lambda _: draw())
        canvas.bind("<ButtonPress-1>", lambda event: self.command(lambda: start_drag(event))())
        canvas.bind("<B1-Motion>", move_drag)
        canvas.bind("<ButtonRelease-1>", finish_drag)
        tray.bind("<ButtonPress-1>", lambda event: self.command(lambda: start_tray_drag(event))())
        tray.bind("<B1-Motion>", move_drag)
        tray.bind("<ButtonRelease-1>", finish_drag)
        self.button(tray_actions, "Return to Tray", return_to_tray)
        self.button(tray_actions, "Revert Part", revert_part)
        design_actions = ttk.Frame(sidebar_body)
        design_actions.pack(fill="x")
        self.button(design_actions, "Circular Design", design_circle)
        self.button(design_actions, "Draw Seam", draw_seam)
        self.button(actions, "Save Changes", save)
        self.button(actions, "Print Sketch", print_sketch)
        self.button(actions, "Close", close)
        window.protocol("WM_DELETE_WINDOW", self.command(close))
        window.bind("<Escape>", lambda _: self.command(close)())
        draw()

    def open_block_comparison(self, block_ids):
        window = self.dialog("Compare Block Sketches", "Compare Block Sketches")
        window.geometry("1000x700")
        actions = ttk.Frame(window, padding=4)
        actions.pack(side="bottom", fill="x")
        self.button(actions, "Close", window.destroy)

        container = ttk.Frame(window)
        container.pack(fill="both", expand=True)
        scroll = tk.Canvas(container, highlightthickness=0)
        vertical = ttk.Scrollbar(container, orient="vertical", command=scroll.yview)
        horizontal = ttk.Scrollbar(container, orient="horizontal", command=scroll.xview)
        scroll.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        vertical.pack(side="right", fill="y")
        horizontal.pack(side="bottom", fill="x")
        scroll.pack(side="left", fill="both", expand=True)
        cards = ttk.Frame(scroll, padding=4)
        scroll.create_window(0, 0, window=cards, anchor="nw")
        cards.bind("<Configure>", lambda _: scroll.configure(scrollregion=scroll.bbox("all")))

        for index, block_id in enumerate(block_ids):
            block = self.db.get_block(block_id)
            parts = {part["ID"]: part for part in self.db.block_parts(block_id)}
            placements = self.db.block_placements(block_id)
            card = ttk.LabelFrame(
                cards, text=f"{block['BlockName']} (ID {block_id}, revision {block['Revision']}, {block['Status']})",
                padding=4)
            card.grid(row=index // 3, column=index % 3, sticky="nw", padx=4, pady=4)
            ttk.Label(card, text="Labels: part ID / instance number").pack(anchor="w")
            sketch = tk.Canvas(card, width=280, height=220, background="white")
            sketch.pack()
            self.attach_help(sketch, "BlockSketch")
            sketch.bind("<Configure>", lambda _, c=sketch, b=block, p=parts, ps=placements:
                        draw_block_sketch(c, b, p, ps))
            issues = validate_layout(block, list(parts.values()), placements)
            ttk.Label(card, text="; ".join(issues) if issues else "Layout is valid.",
                      wraplength=280).pack(anchor="w")

    def approve_block(self):
        block_id = self.require_block()
        if self.block_form.values() != self.block_initial:
            if self.db.get_block(block_id)["Status"] != "Draft":
                raise FieldError("Conflict", "QuiltBlock", reason="approved")
            raise FieldError("Conflict", "QuiltBlock", reason="unsaved")
        self.db.approve_block(block_id, self.block_revision)
        self.refresh_blocks(block_id)
