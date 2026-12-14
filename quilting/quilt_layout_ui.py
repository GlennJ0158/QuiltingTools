"""Quilt layout plan selection, editing and sketches."""

import copy
import tkinter as tk
from fractions import Fraction
from tkinter import messagebox, ttk
from tkinter import font as tkfont

from .blocks import part_display_color, placed_shape
from .model import Field, FieldError, UNITS_PER_INCH, display_measurement, measurement
from .quilt_layout import block_sizes, layout_issues, rotate_point, rotated_size, snap_block

ROTATIONS = tuple(range(0, 360, 45))


def position_text(value):
    return str(Fraction(value) / UNITS_PER_INCH)


def parse_position(value, field):
    text = value.strip()
    try:
        if not text or len(text) > 120:
            raise ValueError("Position is required and must be at most 120 characters")
        position = Fraction(text) * UNITS_PER_INCH
        if abs(position) > 10800 * UNITS_PER_INCH:
            raise ValueError("Position must be within 10,800 inches of the origin")
        return str(position)
    except (ValueError, ZeroDivisionError) as error:
        raise FieldError("Database", field, detail=f"Enter an inch value or fraction: {error}") from error


def layout_status(data):
    issues = layout_issues(data["uses"], data["width"], data["length"], data["placements"])
    problems = [name for name, present in (("gaps", issues["gaps"]), ("overlaps", issues["overlap"]),
                                           ("outside target", issues["outside"])) if present]
    unplaced = sum(item.get("in_tray", False) for item in data["placements"])
    if unplaced:
        problems.insert(0, f"{unplaced} in tray")
    return ", ".join(problems) if problems else "Complete"


def block_numbers(data):
    """Assign plan-local numbers in the order block types first appear."""
    numbers = {}
    for item in data["placements"]:
        block_id = item["block_id"]
        if block_id not in numbers:
            numbers[block_id] = len(numbers) + 1
    return numbers


def add_block_legend(parent, data, height):
    numbers = block_numbers(data)
    names = {use["block"]["ID"]: use["block"]["BlockName"] for use in data["uses"]}
    frame = ttk.LabelFrame(parent, text="Block legend")
    text = tk.Text(frame, width=22, height=height, wrap="word", takefocus=True)
    scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    text.pack(side="left", fill="both", expand=True)
    text.insert("1.0", "\n".join(f"{number}: {names[block_id]}"
                                 for block_id, number in numbers.items()))
    text.configure(state="disabled")
    return frame


def draw_quilt_layout(canvas, layout_id, data, selected=None):
    canvas.delete("all")
    uses = {use["block"]["ID"]: use for use in data["uses"]}
    numbers = block_numbers(data)
    sizes = block_sizes(data["uses"])
    width, length = Fraction(data["width"]), Fraction(data["length"])
    rectangles = []
    for index, item in enumerate(data["placements"]):
        if item.get("in_tray", False):
            continue
        w, h = sizes[item["block_id"]]
        w, h = rotated_size(w, h, item["rotation"])
        x, y = Fraction(item["x"]), Fraction(item["y"])
        rectangles.append((index, x, y, w, h))
    left = min([Fraction(0), *(x for _, x, _, _, _ in rectangles)])
    top = min([Fraction(0), *(y for _, _, y, _, _ in rectangles)])
    right = max([width, *(x + w for _, x, _, w, _ in rectangles)])
    bottom = max([length, *(y + h for _, _, y, _, h in rectangles)])
    factor = min((max(canvas.winfo_width(), 500) - 30) / float(right - left),
                 (max(canvas.winfo_height(), 300) - 55) / float(bottom - top))

    def point(x, y):
        return 15 + float(x - left) * factor, 40 + float(y - top) * factor

    canvas.create_text(15, 15, anchor="w", text=f"Plan {layout_id} - {layout_status(data)}")
    x1, y1 = point(0, 0)
    x2, y2 = point(width, length)
    canvas.create_rectangle(x1, y1, x2, y2, fill="white", outline="")
    for index, x, y, w, h in rectangles:
        item = data["placements"][index]
        tags = (f"layout-block-{index}",)
        use = uses[item["block_id"]]
        block = use["block"]
        parts = {part["ID"]: part for part in use["parts"]}
        scale = float(Fraction(block["Scale"]) / 100)
        original_width, original_height = (float(value / UNITS_PER_INCH)
                                           for value in sizes[item["block_id"]])
        for placement in sorted(use["placements"], key=lambda p: bool(parts[p["BlockPartID"]]["Applique"])):
            part = parts[placement["BlockPartID"]]
            geometry = placed_shape(part, placement, scale)
            coords = []
            for px, py in geometry.exterior.coords:
                px, py = rotate_point(px, py, original_width, original_height, item["rotation"])
                coords.extend(point(x + Fraction(str(px)) * UNITS_PER_INCH,
                                    y + Fraction(str(py)) * UNITS_PER_INCH))
            canvas.create_polygon(*coords, fill=part_display_color(part["PartColor"]), outline="", tags=tags)
        bx1, by1 = point(x, y)
        bx2, by2 = point(x + w, y + h)
        outline = []
        for px, py in ((0, 0), (original_width, 0), (original_width, original_height), (0, original_height)):
            px, py = rotate_point(px, py, original_width, original_height, item["rotation"])
            outline.extend(point(x + Fraction(str(px)) * UNITS_PER_INCH,
                                 y + Fraction(str(py)) * UNITS_PER_INCH))
        canvas.create_polygon(*outline, fill="", outline="#a00000" if index == selected else "black",
                              width=3 if index == selected else 1, tags=tags)
        label = canvas.create_text((bx1 + bx2) / 2, (by1 + by2) / 2,
                                   text=str(numbers[item["block_id"]]), fill="black", tags=tags)
        bounds = canvas.bbox(label)
        if bounds:
            badge = canvas.create_rectangle(bounds[0] - 2, bounds[1] - 1, bounds[2] + 2, bounds[3] + 1,
                                            fill="#fffde7", outline="", tags=tags)
            canvas.tag_lower(badge, label)
    canvas.create_rectangle(x1, y1, x2, y2, outline="#005a99", width=2)
    return left, top, factor


class QuiltLayoutMixin:
    def open_quilt_layouts(self):
        from .ui import Form, display_timestamp

        quilt_id = self.require_quilt()
        if (self.quilt_form.values() != self.quilt_initial
                or self.quilt_name_form.values() != self.quilt_name_initial):
            raise FieldError("Database", "Quilt", detail="Save or clear unsaved quilt inputs first.")
        window = self.dialog("Quilt Layout Plans", "Quilt Layout Plans")
        window.geometry("950x650")
        quilt = self.db.get_quilt(quilt_id)
        ttk.Label(window, text=f"Active Quilt: {quilt['QuiltName']} (ID {quilt_id})",
                  wraplength=850, padding=(8, 8, 8, 0)).pack(anchor="w")
        block_count = sum(use["Quantity"] for use in self.db.quilt_uses(quilt_id))
        ttk.Label(window, text=f"Current quilt: {block_count} blocks; revision {quilt['Revision']}. "
                  "Saved plans keep the blocks from when they were created.",
                  wraplength=850, padding=(8, 4)).pack(anchor="w")
        ttk.Label(window, text="Highlight one plan, then choose Sketch Selected or Edit Layout for the tray editor. "
                  "Compare Selected (read-only) previews multiple saved plans. New Blank Plan opens an empty quilt "
                  "with the current blocks in its tray; Generate Layouts creates automatic arrangements. "
                  "Layout plans do not reserve fabric.",
                  wraplength=850, padding=8).pack(anchor="w")
        form = Form(window, (Field("QuiltWidth", required=True), Field("QuiltLength", required=True)), columns=2)
        form.pack(fill="x")
        form.assign({name: display_measurement(quilt[name]) if quilt[name] is not None else ""
                     for name in ("QuiltWidth", "QuiltLength")})
        listing = ttk.Frame(window)
        listing.pack(fill="both", expand=True, padx=8)
        tree = ttk.Treeview(listing, columns=("ID", "QuiltRevision", "BlockCount", "Status", "DateCreated"),
                            show="headings", selectmode="extended", height=10)
        plan_width = tkfont.nametofont("TkHeadingFont").measure("Plan #   ") + 12
        for name, title, size in (("ID", "Plan #", plan_width), ("QuiltRevision", "Quilt revision", 110),
                                  ("BlockCount", "Blocks", 65),
                                  ("Status", "Layout status", 250), ("DateCreated", "Created", 180)):
            anchor = "e" if name in ("ID", "QuiltRevision", "BlockCount") else "w"
            tree.heading(name, text=title, anchor=anchor)
            tree.column(name, width=size, minwidth=size if name == "ID" else 20,
                        stretch=name != "ID", anchor=anchor)
        scroll = ttk.Scrollbar(listing, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        self.attach_help(tree, "QuiltLayoutList")
        selection_status = ttk.Label(window, text="No plan selected.", wraplength=850, padding=(8, 4))
        selection_status.pack(anchor="w")
        listed = {}

        def select_plan(_=None):
            ids = tree.selection()
            if len(ids) == 1:
                plan_id = ids[0]
                selection_status.configure(
                    text=f"Selected plan {plan_id}: {tree.set(plan_id, 'BlockCount')} blocks; "
                    f"{tree.set(plan_id, 'Status')}. Editing does not add blocks from newer quilt revisions.")
            else:
                selection_status.configure(text=f"{len(ids)} plans selected." if ids else "No plan selected.")

        def refresh():
            selected = tree.selection()
            tree.delete(*tree.get_children())
            listed.clear()
            for item in self.db.quilt_layouts(quilt_id):
                listed[item["ID"]] = item["Revision"]
                saved = self.db.get_quilt_layout(item["ID"])
                status = layout_status(saved["LayoutData"])
                if item["QuiltRevision"] != self.db.get_quilt(quilt_id)["Revision"]:
                    status += " (older quilt revision)"
                tree.insert("", "end", iid=str(item["ID"]),
                            values=(item["ID"], item["QuiltRevision"], len(saved["LayoutData"]["placements"]),
                                    status, display_timestamp(item["DateCreated"])))
            tree.selection_set(tuple(item for item in selected if tree.exists(item)))
            select_plan()

        def dimensions():
            values = form.values()
            width = measurement(values["QuiltWidth"], "QuiltWidth")
            length = measurement(values["QuiltLength"], "QuiltLength")
            current = self.db.get_quilt(quilt_id)
            if current["Revision"] != self.quilt_revision:
                raise FieldError("Conflict", "Quilt")
            return width, length

        def generate():
            width, length = dimensions()
            ids, stopped = self.db.create_quilt_layouts(quilt_id, self.quilt_revision, width, length)
            refresh()
            if ids:
                tree.selection_set(tuple(map(str, ids)))
            detail = (f"Saved {len(ids)} plan(s)." if ids else "No complete layout was found.")
            if stopped:
                detail += " Search stopped early; other arrangements may exist."
            messagebox.showinfo("Generate Quilt Layouts", detail, parent=window)

        def new_draft():
            width, length = dimensions()
            layout_id = self.db.create_quilt_layout_draft(quilt_id, self.quilt_revision, width, length)
            refresh()
            tree.selection_set(str(layout_id))
            self.edit_quilt_layout(layout_id, refresh)

        def chosen(one=False):
            ids = [int(item) for item in tree.selection()]
            if not ids:
                raise FieldError("NoHighlight", "QuiltLayout")
            if one and len(ids) != 1:
                raise FieldError("OneRecord", "QuiltLayout")
            return ids

        def open_selected():
            layout_id = chosen(True)[0]
            saved = self.db.get_quilt_layout(layout_id)
            current = self.db.get_quilt(quilt_id)
            if saved["QuiltRevision"] != current["Revision"]:
                current_count = sum(use["Quantity"] for use in self.db.quilt_uses(quilt_id))
                decision = messagebox.askyesnocancel(
                    "Older Quilt Plan",
                    f"Plan {layout_id} contains {len(saved['LayoutData']['placements'])} blocks from "
                    f"quilt revision {saved['QuiltRevision']}. The current quilt has {current_count} blocks "
                    f"(revision {current['Revision']}).\n\n"
                    "Yes: create a new blank plan with all current blocks in the tray.\n"
                    "No: edit the historical plan without adding current blocks.\n"
                    "Cancel: return to the plan list.",
                    parent=window)
                if decision is None:
                    return
                if decision:
                    new_draft()
                    return
            self.edit_quilt_layout(layout_id, refresh)

        def delete_plan():
            ids = chosen()
            if not messagebox.askyesno(
                    "Delete Layout Plans",
                    f"Delete selected layout plan(s) {', '.join(map(str, ids))} for quilt {quilt['QuiltName']}? "
                    "This cannot be undone. The quilt, blocks and other plans will not be changed.",
                    parent=window):
                return
            self.db.delete_quilt_layouts(quilt_id, {key: listed[key] for key in ids})
            refresh()

        tree.bind("<<TreeviewSelect>>", select_plan)
        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")
        self.button(actions, "Generate Layouts", generate)
        self.button(actions, "New Blank Plan", new_draft)
        self.button(actions, "Edit Layout", open_selected)
        self.button(actions, "Sketch Selected", open_selected)
        actions = ttk.Frame(window, padding=(8, 0, 8, 8))
        actions.pack(fill="x")
        self.button(actions, "Compare Selected (read-only)", lambda: self.sketch_quilt_layouts(chosen()))
        self.button(actions, "Delete Selected Plan", delete_plan)
        self.button(actions, "Close", window.destroy)
        refresh()

    def sketch_quilt_layouts(self, ids):
        window = self.dialog("Quilt Layout Sketches (read-only)", "Quilt Layout Sketches")
        window.geometry("850x700")
        area = tk.Canvas(window, highlightthickness=0)
        scrollbar = ttk.Scrollbar(window, orient="vertical", command=area.yview)
        area.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        area.pack(side="left", fill="both", expand=True)
        content = ttk.Frame(area)
        area.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", lambda _: area.configure(scrollregion=area.bbox("all")))
        for layout_id in ids:
            saved = self.db.get_quilt_layout(layout_id)
            quilt = self.db.get_quilt(saved["QuiltID"])
            ttk.Label(content, text=f"{quilt['QuiltName']} - Plan {layout_id} (read-only); "
                      f"{len(saved['LayoutData']['placements'])} saved blocks",
                      wraplength=760).pack(anchor="w", padx=8)
            row = ttk.Frame(content)
            row.pack(fill="x", padx=8, pady=8)
            canvas = tk.Canvas(row, width=580, height=380, background="white")
            canvas.pack(side="left", fill="both", expand=True)
            add_block_legend(row, saved["LayoutData"], 12).pack(side="left", fill="y", padx=(8, 0))
            draw_quilt_layout(canvas, layout_id, saved["LayoutData"])
            canvas.bind("<Configure>", lambda _, c=canvas, plan=layout_id, data=saved["LayoutData"]:
                        draw_quilt_layout(c, plan, data))

    def edit_quilt_layout(self, layout_id, refresh_parent):
        from .ui import Form

        saved = self.db.get_quilt_layout(layout_id)
        data = copy.deepcopy(saved["LayoutData"])
        original = copy.deepcopy(data["placements"])
        window = self.dialog(f"Edit Quilt Layout {layout_id}", "Edit Quilt Layout")
        self.show_partial_sketch_window(window, 1100, 720)
        self.add_sketch_window_controls(window)
        quilt = self.db.get_quilt(saved["QuiltID"])
        current_count = sum(use["Quantity"] for use in self.db.quilt_uses(saved["QuiltID"]))
        ttk.Label(window, text=f"Quilt: {quilt['QuiltName']} (ID {saved['QuiltID']}) - Plan {layout_id}: "
                  f"{len(data['placements'])} saved blocks, quilt revision {saved['QuiltRevision']}. "
                  f"Current quilt: {current_count} blocks, revision {quilt['Revision']}.",
                  wraplength=1000, padding=8).pack(anchor="w")
        body = ttk.Frame(window)
        body.pack(fill="both", expand=True)
        side = ttk.Frame(body, padding=8)
        side.pack(side="right", fill="y")
        tray_frame = ttk.Frame(body, padding=4)
        tray_frame.pack(side="left", fill="y")
        ttk.Label(tray_frame, text="Unplaced blocks\n(type / instance)").pack(anchor="w")
        tray = tk.Canvas(tray_frame, width=145, height=480, background="#f4f4f4")
        tray_scroll = ttk.Scrollbar(tray_frame, orient="vertical", command=tray.yview)
        tray.configure(yscrollcommand=tray_scroll.set)
        tray_scroll.pack(side="right", fill="y")
        tray.pack(side="left", fill="y")
        self.attach_help(tray, "QuiltLayoutBlocks")
        sketch = ttk.Frame(body)
        sketch.pack(side="left", fill="both", expand=True)
        add_block_legend(sketch, data, 3).pack(side="bottom", fill="x")
        canvas = tk.Canvas(sketch, width=500, height=480, background="white")
        canvas.pack(side="top", fill="both", expand=True)
        ttk.Label(side, text="Drag blocks from the tray or quilt. Select a block to edit its position and rotation.",
                  wraplength=320).pack(anchor="w")
        listing = ttk.Frame(side)
        listing.pack(fill="x")
        tree = ttk.Treeview(listing, columns=("Instance", "Block", "X", "Y", "Rotation"),
                            show="headings", selectmode="browse", height=8)
        for name, size in (("Instance", 65), ("Block", 120), ("X", 70), ("Y", 70), ("Rotation", 65)):
            tree.heading(name, text=name)
            tree.column(name, width=size, stretch=name == "Block")
        scroll = ttk.Scrollbar(listing, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="x", expand=True)
        self.attach_help(tree, "QuiltLayoutBlocks")
        form = Form(side, (Field("PositionX"), Field("PositionY"),
                           Field("Rotation", "choice", choices=tuple(map(str, ROTATIONS)), default="0")), columns=1)
        form.pack(fill="x")
        status = ttk.Label(side, wraplength=320)
        status.pack(fill="x")
        selected = [None]
        initial = [form.values()]
        transform = [None]
        drag = [None]

        def draw_tray():
            tray.delete("all")
            uses = {use["block"]["ID"]: use for use in data["uses"]}
            numbers = block_numbers(data)
            sizes = block_sizes(data["uses"])
            tray_items = [(i, item) for i, item in enumerate(data["placements"]) if item.get("in_tray", False)]
            for number, (index, item) in enumerate(tray_items):
                use = uses[item["block_id"]]
                block = use["block"]
                width, height = rotated_size(*sizes[item["block_id"]], item["rotation"])
                factor = min(58 / float(width), 46 / float(height))
                left, top = 7 + (number % 2) * 70, 8 + (number // 2) * 74
                tag = (f"layout-block-{index}",)
                parts = {part["ID"]: part for part in use["parts"]}
                scale = float(Fraction(block["Scale"]) / 100)
                original_width, original_height = (float(value / UNITS_PER_INCH)
                                                   for value in sizes[item["block_id"]])
                for placement in sorted(use["placements"],
                                        key=lambda p: bool(parts[p["BlockPartID"]]["Applique"])):
                    part = parts[placement["BlockPartID"]]
                    geometry = placed_shape(part, placement, scale)
                    coords = []
                    for x, y in geometry.exterior.coords:
                        x, y = rotate_point(x, y, original_width, original_height, item["rotation"])
                        coords.extend((left + x * UNITS_PER_INCH * factor,
                                       top + y * UNITS_PER_INCH * factor))
                    tray.create_polygon(*coords, fill=part_display_color(part["PartColor"]), outline="", tags=tag)
                outline = []
                for x, y in ((0, 0), (original_width, 0),
                             (original_width, original_height), (0, original_height)):
                    x, y = rotate_point(x, y, original_width, original_height, item["rotation"])
                    outline.extend((left + x * UNITS_PER_INCH * factor, top + y * UNITS_PER_INCH * factor))
                tray.create_polygon(*outline, fill="", outline="#a00000" if index == selected[0] else "black",
                                    width=2 if index == selected[0] else 1, tags=tag)
                tray.create_text(left + 29, top + 50, anchor="n",
                                 text=f'{numbers[item["block_id"]]} / {index + 1}', tags=tag)
            tray.configure(scrollregion=(0, 0, 140, max(1, ((len(tray_items) + 1) // 2) * 74 + 8)))

        def refresh():
            tree.delete(*tree.get_children())
            names = {use["block"]["ID"]: use["block"]["BlockName"] for use in data["uses"]}
            for index, item in enumerate(data["placements"]):
                tree.insert("", "end", iid=str(index), values=(
                    index + 1, names[item["block_id"]], "Tray" if item.get("in_tray", False)
                    else position_text(item["x"]), "" if item.get("in_tray", False)
                    else position_text(item["y"]), item["rotation"]))
            status.configure(text="Draft status: " + layout_status(data))
            transform[0] = draw_quilt_layout(canvas, layout_id, data, selected[0])
            draw_tray()

        def select():
            items = tree.selection()
            if not items:
                return
            index = int(items[0])
            if selected[0] == index:
                return
            if (form.values() != initial[0] and selected[0] != index
                    and not messagebox.askyesno("Unsaved Position", "Discard unapplied position changes?",
                                                parent=window)):
                tree.selection_set(str(selected[0]))
                return
            selected[0] = index
            item = data["placements"][index]
            form.assign({"PositionX": position_text(item["x"]), "PositionY": position_text(item["y"]),
                         "Rotation": str(item["rotation"])})
            initial[0] = form.values()
            transform[0] = draw_quilt_layout(canvas, layout_id, data, index)
            draw_tray()

        def apply_position():
            if selected[0] is None:
                raise FieldError("OneRecord", "QuiltLayoutBlocks")
            values = form.values()
            if values["Rotation"] not in tuple(map(str, ROTATIONS)):
                raise FieldError("Choice", "Rotation")
            item = data["placements"][selected[0]]
            x = parse_position(values["PositionX"], "PositionX")
            y = parse_position(values["PositionY"], "PositionY")
            rotation = int(values["Rotation"])
            keep_in_tray = (item.get("in_tray", False) and rotation != item["rotation"]
                            and Fraction(x) == Fraction(item["x"]) and Fraction(y) == Fraction(item["y"]))
            item.update(x=x, y=y, rotation=rotation, in_tray=keep_in_tray)
            initial[0] = form.values()
            refresh()
            tree.selection_set(str(selected[0]))

        def return_to_tray():
            if selected[0] is None:
                raise FieldError("OneRecord", "QuiltLayoutBlocks")
            if form.values() != initial[0] and not messagebox.askyesno(
                    "Unsaved Position", "Discard unapplied position changes?", parent=window):
                return
            item = data["placements"][selected[0]]
            item["in_tray"] = True
            form.assign({"PositionX": position_text(item["x"]), "PositionY": position_text(item["y"]),
                         "Rotation": str(item["rotation"])})
            initial[0] = form.values()
            refresh()
            tree.selection_set(str(selected[0]))

        def start_drag(event):
            widget = event.widget
            x, y = widget.canvasx(event.x), widget.canvasy(event.y)
            index = None
            for canvas_id in reversed(widget.find_overlapping(x, y, x, y)):
                for tag in widget.gettags(canvas_id):
                    if tag.startswith("layout-block-"):
                        index = int(tag.removeprefix("layout-block-"))
                        break
                if index is not None:
                    break
            if index is None:
                return
            if index == selected[0] and form.values() != initial[0]:
                if not messagebox.askyesno("Unsaved Position", "Discard unapplied position changes?",
                                           parent=window):
                    return
                item = data["placements"][index]
                form.assign({"PositionX": position_text(item["x"]), "PositionY": position_text(item["y"]),
                             "Rotation": str(item["rotation"])})
                initial[0] = form.values()
            old = selected[0]
            tree.selection_set(str(index))
            select()
            if selected[0] != index:
                if old is not None:
                    tree.selection_set(str(old))
                return
            item = data["placements"][index]
            if widget is canvas:
                left, top, factor = transform[0]
                pointer_x = left + Fraction(str((event.x - 15) / factor))
                pointer_y = top + Fraction(str((event.y - 40) / factor))
                offset_x = pointer_x - Fraction(item["x"])
                offset_y = pointer_y - Fraction(item["y"])
            else:
                width, height = rotated_size(*block_sizes(data["uses"])[item["block_id"]], item["rotation"])
                offset_x, offset_y = width / 2, height / 2
            drag[0] = (index, offset_x, offset_y, event.x_root, event.y_root)

        def move_drag(event):
            if drag[0] is None:
                return
            canvas.delete("drag-preview")
            if max(abs(event.x_root - drag[0][3]), abs(event.y_root - drag[0][4])) < 4:
                return
            px, py = event.x_root - canvas.winfo_rootx(), event.y_root - canvas.winfo_rooty()
            if not (0 <= px < canvas.winfo_width() and 0 <= py < canvas.winfo_height()):
                return
            index, offset_x, offset_y, _, _ = drag[0]
            item = data["placements"][index]
            width, height = block_sizes(data["uses"])[item["block_id"]]
            factor = transform[0][2]
            x, y = px - float(offset_x) * factor, py - float(offset_y) * factor
            outline = []
            for dx, dy in ((0, 0), (width, 0), (width, height), (0, height)):
                dx, dy = rotate_point(dx, dy, width, height, item["rotation"])
                outline.extend((x + float(dx) * factor, y + float(dy) * factor))
            canvas.create_polygon(*outline, fill="", outline="#a00000", dash=(4, 3),
                                  width=2, tags=("drag-preview",))

        def finish_drag(event):
            canvas.delete("drag-preview")
            if drag[0] is None:
                return
            index, offset_x, offset_y, start_x, start_y = drag[0]
            drag[0] = None
            if max(abs(event.x_root - start_x), abs(event.y_root - start_y)) < 4:
                return
            px, py = event.x_root - canvas.winfo_rootx(), event.y_root - canvas.winfo_rooty()
            if not (0 <= px < canvas.winfo_width() and 0 <= py < canvas.winfo_height()):
                return
            left, top, factor = transform[0]
            x = left + Fraction(str((px - 15) / factor)) - offset_x
            y = top + Fraction(str((py - 40) / factor)) - offset_y
            result = snap_block(data["uses"], data["width"], data["length"], data["placements"],
                                index, x, y, self.db.snap_distance())
            if result is None:
                messagebox.showwarning("Invalid Placement",
                                       "The block must fit inside the quilt without overlapping another block.",
                                       parent=window)
                return
            item = data["placements"][index]
            item.update(x=str(result[0]), y=str(result[1]), in_tray=False)
            form.assign({"PositionX": position_text(item["x"]), "PositionY": position_text(item["y"]),
                         "Rotation": str(item["rotation"])})
            initial[0] = form.values()
            refresh()
            tree.selection_set(str(index))

        def dirty():
            return data["placements"] != original or form.values() != initial[0]

        def close():
            if dirty() and not messagebox.askyesno("Unsaved Changes", "Discard unsaved layout changes?",
                                                   parent=window):
                return
            window.destroy()

        def save():
            if form.values() != initial[0]:
                raise FieldError("Database", "QuiltLayout", detail="Apply or discard the edited position first.")
            self.db.save_quilt_layout(layout_id, saved["Revision"], data["placements"])
            refresh_parent()
            window.destroy()

        tree.bind("<<TreeviewSelect>>", self.command(select))
        controls = ttk.Frame(side, padding=8)
        controls.pack(fill="x")
        self.button(controls, "Apply Position", apply_position)
        self.button(controls, "Return to Tray", return_to_tray)
        self.button(controls, "Save Draft", save)
        self.button(controls, "Cancel", close)
        self.dialog_dirty[window] = dirty
        window.protocol("WM_DELETE_WINDOW", self.command(close))
        window.bind("<Escape>", lambda _: self.command(close)())
        def redraw(_):
            transform[0] = draw_quilt_layout(canvas, layout_id, data, selected[0])

        for widget in (canvas, tray):
            widget.bind("<ButtonPress-1>", start_drag)
            widget.bind("<B1-Motion>", move_drag)
            widget.bind("<ButtonRelease-1>", finish_drag)
        canvas.bind("<Configure>", redraw)
        refresh()
