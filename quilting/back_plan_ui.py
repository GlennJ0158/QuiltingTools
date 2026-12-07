"""Working selection controls for generated quilt-back plans."""

import re
import tkinter as tk
from decimal import Decimal, InvalidOperation
from tkinter import messagebox, ttk

from .backs import INCH, PALETTE, ratio_label
from .model import Field, FieldError, caption, normalize_sort, validate_fields


PLAN_FILTER_FIELDS = (
    Field("GrainDirection", "choice", choices=("", "Unknown", "Along Length", "Along Width")),
    Field("GrainConsistency", "choice", choices=("", "Consistent", "Mixed", "Unknown")),
    Field("MinimumSourceWidth", "length"), Field("MaximumSourceWidth", "length"),
    Field("MinimumSourceLength", "length"), Field("MaximumSourceLength", "length"),
    Field("MinimumFabrics"), Field("MaximumFabrics"),
    Field("MinimumParts"), Field("MaximumParts"),
    Field("MinimumSeams"), Field("MaximumSeams"),
    Field("Layout", "choice", choices=("", "Single", "Vertical", "Horizontal")),
    Field("MinimumFabricArea"), Field("MaximumFabricArea"),
)
PLAN_SORT_COLUMNS = ("ID", "Layout", "Parts", "Seams", "Grain", "Minimum", "FabricArea", "Fabrics")


def plan_filter_values(values):
    clean = validate_fields(PLAN_FILTER_FIELDS, values)
    for name in ("MinimumFabrics", "MaximumFabrics", "MinimumParts", "MaximumParts",
                 "MinimumSeams", "MaximumSeams"):
        value = clean[name]
        if value and not re.fullmatch(r"\d{1,6}", value):
            raise FieldError("Database", name, detail="Enter a nonnegative whole number.")
        clean[name] = int(value) if value else None
    for name in ("MinimumFabricArea", "MaximumFabricArea"):
        value = clean[name]
        if value:
            try:
                number = Decimal(value)
            except InvalidOperation as error:
                raise FieldError("Database", name, detail="Enter a nonnegative area in square inches.") from error
            if not number.is_finite() or number < 0:
                raise FieldError("Database", name, detail="Enter a nonnegative area in square inches.")
            clean[name] = number
        else:
            clean[name] = None
    for low, high in (("MinimumSourceWidth", "MaximumSourceWidth"),
                      ("MinimumSourceLength", "MaximumSourceLength"),
                      ("MinimumFabrics", "MaximumFabrics"), ("MinimumParts", "MaximumParts"),
                      ("MinimumSeams", "MaximumSeams"), ("MinimumFabricArea", "MaximumFabricArea")):
        if clean[low] is not None and clean[high] is not None and clean[low] > clean[high]:
            raise FieldError("Database", low, detail="Minimum cannot exceed maximum.")
    return clean


def plan_values(index, layout):
    grain = "Unknown" if layout.grain_unknown else "Consistent" if layout.grain_consistent else "Mixed"
    return {
        "ID": index, "Layout": layout.direction.title(), "Parts": len(layout.panels),
        "Seams": layout.seam_count, "Grain": grain, "Minimum": ratio_label(layout.ratio_tier),
        "FabricArea": layout.stock_area, "Fabrics": len({panel.source_id for panel in layout.panels}),
    }


def matching_plan(layout, sources, filters):
    row = plan_values(0, layout)
    if filters["Layout"] and filters["Layout"] != row["Layout"]:
        return False
    if filters["GrainConsistency"] and filters["GrainConsistency"] != row["Grain"]:
        return False
    for suffix, value in (("Fabrics", row["Fabrics"]), ("Parts", row["Parts"]),
                          ("Seams", row["Seams"]),
                          ("FabricArea", Decimal(row["FabricArea"]) / (INCH * INCH))):
        lower, upper = filters["Minimum" + suffix], filters["Maximum" + suffix]
        if lower is not None and value < lower or upper is not None and value > upper:
            return False
    source_filter = ("GrainDirection", "MinimumSourceWidth", "MaximumSourceWidth",
                     "MinimumSourceLength", "MaximumSourceLength")
    if any(filters[name] is not None and filters[name] != "" for name in source_filter):
        def matches(source):
            if filters["GrainDirection"] and source["GrainDirection"] != filters["GrainDirection"]:
                return False
            for dimension in ("Width", "Length"):
                value = source["Usable" + dimension]
                lower, upper = filters["MinimumSource" + dimension], filters["MaximumSource" + dimension]
                if lower is not None and value < lower or upper is not None and value > upper:
                    return False
            return True
        return any(matches(sources[source_id]) for source_id in {p.source_id for p in layout.panels})
    return True


class BackPlanToolsMixin:
    def reset_plan_batch(self):
        self.plan_filters = {field.name: "" for field in PLAN_FILTER_FIELDS}
        self.plan_selection = None
        self.plan_sort = (("ID", "asc"),)
        self.plan_sets = {}

    def visible_plan_ids(self):
        filters = plan_filter_values(self.plan_filters)
        ids = [index for index, layout in enumerate(self.back_layouts, 1)
               if (self.plan_selection is None or index in self.plan_selection)
               and matching_plan(layout, self.back_layout_sources, filters)]
        for field, direction in reversed(self.plan_sort):
            ids.sort(key=lambda i: plan_values(i, self.back_layouts[i - 1])[field],
                     reverse=direction == "desc")
        return ids

    def refresh_plan_list(self):
        ids = self.visible_plan_ids()
        rows = []
        for index in ids:
            row = plan_values(index, self.back_layouts[index - 1])
            row["FabricArea"] = f"{row['FabricArea'] / (INCH * INCH):,.1f} sq in"
            rows.append(row)
        self.back_candidates.fill(rows, "ranked layout plans", None)
        if self.back_layout_values is not None:
            self.back_selected_layout = None

    def select_plan_highlights(self):
        selected = self.back_candidates.tree.selection()
        if not selected:
            raise FieldError("NoHighlight", "QuiltBackPlan")
        self.plan_selection = {int(item) for item in selected}
        self.refresh_plan_list()

    def reset_plan_selection(self):
        self.plan_filters = {field.name: "" for field in PLAN_FILTER_FIELDS}
        self.plan_selection = None
        self.refresh_plan_list()

    def filter_plans(self):
        from .ui import Form

        window = self.dialog("Filter Potential Plans", "Quilt Back Plan Filter")
        form = Form(window, PLAN_FILTER_FIELDS, columns=2)
        form.pack(fill="both", expand=True)
        form.assign(self.plan_filters)
        self.watch_dialog(window, form)
        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")

        def apply():
            values = form.values()
            plan_filter_values(values)
            self.plan_filters = values
            window.destroy()
            self.refresh_plan_list()

        self.button(actions, "Apply", apply)
        self.button(actions, "Clear Fields", form.defaults)
        self.button(actions, "Cancel", window.destroy)

    def sort_plans(self):
        from .ui import Form

        fields = tuple(field for index in range(1, len(PLAN_SORT_COLUMNS) + 1) for field in (
            Field(f"SortField{index}", "choice", choices=("", *map(caption, PLAN_SORT_COLUMNS))),
            Field(f"Direction{index}", "choice", choices=("asc", "desc"), default="asc")))
        window = self.dialog("Sort Potential Plans", "Quilt Back Plan Sort")
        form = Form(window, fields)
        form.pack(fill="both", expand=True)
        for index, (name, direction) in enumerate(self.plan_sort, 1):
            form.variables[f"SortField{index}"].set(caption(name))
            form.variables[f"Direction{index}"].set(direction)
        self.watch_dialog(window, form)
        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")

        def apply():
            values = validate_fields(fields, form.values())
            lookup = {caption(name): name for name in PLAN_SORT_COLUMNS}
            requested = [(lookup[values[f"SortField{i}"]], values[f"Direction{i}"])
                         for i in range(1, len(PLAN_SORT_COLUMNS) + 1) if values[f"SortField{i}"]]
            self.plan_sort = normalize_sort(requested, PLAN_SORT_COLUMNS)
            window.destroy()
            self.refresh_plan_list()

        self.button(actions, "Apply", apply)
        self.button(actions, "Clear Fields", form.defaults)
        self.button(actions, "Cancel", window.destroy)

    def plan_selection_sets(self):
        from .ui import Form

        window = self.dialog("Potential Plan Sets", "Quilt Back Plan Set")
        fields = (Field("SavedSet", "choice", choices=("", *self.plan_sets)), Field("SetName"))
        form = Form(window, fields, columns=1)
        form.pack(fill="x")
        self.watch_dialog(window, form)
        ttk.Label(window, text="Sets last only until plans are regenerated or the batch is cleared.",
                  padding=8).pack(anchor="w")
        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")

        def save():
            name = form.values()["SetName"].strip()
            if not name:
                raise FieldError("Required", "SetName")
            if len(name) > 120:
                raise FieldError("TooLong", "SetName", limit=120)
            ids = self.visible_plan_ids()
            if not ids:
                raise FieldError("EmptySet", "SetName")
            if any(name.casefold() == existing.casefold() for existing in self.plan_sets):
                raise FieldError("DuplicateSet", "SetName")
            self.plan_sets[name] = set(ids)
            window.destroy()

        def chosen():
            name = validate_fields(fields, form.values())["SavedSet"]
            if not name:
                raise FieldError("Required", "SavedSet")
            return name

        def apply():
            self.plan_selection = set(self.plan_sets[chosen()])
            self.plan_filters = {field.name: "" for field in PLAN_FILTER_FIELDS}
            window.destroy()
            self.refresh_plan_list()

        def delete():
            name = chosen()
            if messagebox.askyesno("Delete Selection Set", "Delete this plan selection set?", parent=window):
                del self.plan_sets[name]
                window.destroy()

        self.button(actions, "Save Current", save)
        self.button(actions, "Apply Saved", apply)
        self.button(actions, "Delete Saved", delete)
        self.button(actions, "Cancel", window.destroy)

    def show_multiple_back_plans(self, preview, plan_ids):
        window = self.dialog("Multiple Quilt Back Plans", "Quilt Back Plan Multiple")
        window.geometry("1100x750")
        selected = set()
        ttk.Label(window, text="Click sketches to highlight plans; Apply restricts the plan list.",
                  padding=8).pack(anchor="w")
        actions = ttk.Frame(window, padding=8)
        actions.pack(side="bottom", fill="x")
        frame = ttk.Frame(window)
        frame.pack(fill="both", expand=True)
        canvas = tk.Canvas(frame, background="white", takefocus=True)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.attach_help(canvas, "ScreenHelp")
        card_height = max(1, round(canvas.winfo_fpixels("3i")))

        def draw(event=None):
            canvas.delete("all")
            available = max(1, canvas.winfo_width())
            sample = self.back_layouts[plan_ids[0] - 1]
            desired_width = max(1, round(card_height * sample.target_width / sample.target_length))
            sketch_width = min(desired_width, max(1, available - 32))
            sketch_height = max(1, round(card_height * sketch_width / desired_width))
            width, height = sketch_width + 20, sketch_height + 50
            columns = max(1, available // width)
            for position, plan_id in enumerate(plan_ids):
                layout = self.back_layouts[plan_id - 1]
                x, y = (position % columns) * width + 10, (position // columns) * height + 10
                tag = f"plan-{plan_id}"
                canvas.create_rectangle(x - 4, y - 4, x + sketch_width + 4, y + sketch_height + 30,
                                        outline="#1758c7" if plan_id in selected else "#888",
                                        width=4 if plan_id in selected else 1, tags=tag)
                sx, sy = sketch_width / layout.target_width, sketch_height / layout.target_length
                for panel in layout.panels:
                    left, top = x + panel.x * sx, y + panel.y * sy
                    right, bottom = left + panel.finished_width * sx, top + panel.finished_length * sy
                    canvas.create_rectangle(left, top, right, bottom,
                                            fill=PALETTE.get(panel.palette_color, PALETTE["Gray"]),
                                            outline="black", tags=tag)
                    if panel.grain_axis == "x":
                        coords = (left + (right-left)*.3, (top+bottom)/2,
                                  left + (right-left)*.7, (top+bottom)/2)
                    elif panel.grain_axis == "y":
                        coords = ((left+right)/2, top + (bottom-top)*.3,
                                  (left+right)/2, top + (bottom-top)*.7)
                    else:
                        coords = None
                    if coords:
                        canvas.create_line(*coords, arrow=tk.LAST, fill="white", width=3, tags=tag)
                        canvas.create_line(*coords, arrow=tk.LAST, fill="black", width=1, tags=tag)
                canvas.create_text(x + sketch_width / 2, y + sketch_height + 16,
                                   text=f"Plan {plan_id}", tags=tag)
                canvas.tag_bind(tag, "<Button-1>", lambda event, item=plan_id: toggle(item))
            rows = (len(plan_ids) + columns - 1) // columns
            canvas.configure(scrollregion=(0, 0, available, rows * height + 10))

        def toggle(plan_id):
            if plan_id in selected:
                selected.remove(plan_id)
            else:
                selected.add(plan_id)
            draw()

        def apply():
            if selected:
                self.plan_selection = selected.copy()
                self.refresh_plan_list()
            window.destroy()
            preview.destroy()

        canvas.bind("<Configure>", draw)
        canvas.bind("<MouseWheel>", lambda event: canvas.yview_scroll(-int(event.delta / 120), "units"))
        canvas.bind("<Button-4>", lambda event: canvas.yview_scroll(-1, "units"))
        canvas.bind("<Button-5>", lambda event: canvas.yview_scroll(1, "units"))
        self.button(actions, "Apply", apply)
        self.button(actions, "Cancel", window.destroy)
