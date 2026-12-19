"""Quilt composition, color mapping and informational cutting plans."""

import webbrowser
from decimal import Decimal
from fractions import Fraction
from html import escape
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from .blocks import part_display_color
from .model import ADD_ITEM, Field, FieldError, display_fabric_name, display_fractional_measurement, display_measurement
from .quilt_planner import PlanningCancelled, matches_color_value
from .quilt_report import cutting_list_description
from .quilt_layout_ui import QuiltLayoutMixin


class QuiltScreenMixin(QuiltLayoutMixin):
    def build_quilts(self):
        from .ui import Form
        ttk.Label(self.quilt_page, text="Quilts and Cutting Plans",
                  font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        entry = ttk.Frame(self.quilt_page, style="Entry.TFrame")
        entry.pack(fill="x")
        name_row = ttk.Frame(entry, style="Entry.TFrame")
        name_row.pack(fill="x")
        self.quilt_name_form = Form(name_row, (
            Field("QuiltName", required=True), Field("QuiltLength", "length", width=8),
            Field("QuiltWidth", "length", width=8)), columns=3, style="Entry.TFrame")
        self.quilt_name_form.pack(side="left")
        self.button(name_row, "Add Quilt", self.add_quilt)
        self.button(name_row, "Save Quilt Details", self.save_quilt_details)
        bar = ttk.Frame(entry, padding=4, style="Entry.TFrame")
        bar.pack(fill="x")
        ttk.Label(bar, text="Active Quilt", style="Entry.TLabel").pack(side="left")
        self.quilt_choice = ttk.Combobox(bar, state="readonly", width=45)
        self.quilt_choice.pack(side="left", padx=8)
        self.attach_help(self.quilt_choice, "SavedQuilt")
        self.quilt_choice.bind("<<ComboboxSelected>>", self.command(self.open_quilt))
        self.quilt_status = ttk.Label(bar, text="No quilt selected", style="Entry.TLabel")
        self.quilt_status.pack(side="left")
        ttk.Label(entry, text="1. Blocks and color mappings", style="Entry.TLabel").pack(anchor="w", padx=4)
        self.quilt_form = Form(entry, (
            Field("ApprovedBlock", "choice"), Field("Quantity", default="1"),
            Field("PartColor", "choice"),
            Field("InventoryColor", "choice")), columns=2, style="Entry.TFrame",
            database=self.db, dropdown_scope="Quilt")
        self.quilt_form.pack(fill="x")
        self.quilt_color_previous = {"PartColor": "", "InventoryColor": ""}
        for name in self.quilt_color_previous:
            variable = self.quilt_form.variables[name]
            variable.trace_add("write", lambda *_, name=name: self.remember_quilt_color(name))
            self.quilt_form.widgets[name].bind(
                "<<ComboboxSelected>>", self.command(lambda name=name: self.choose_quilt_color(name)))
        block_actions = ttk.Frame(self.quilt_form, style="Entry.TFrame")
        block_actions.grid(row=0, column=4, sticky="w")
        self.button(block_actions, "Add / Update Block", self.set_quilt_block)
        self.button(block_actions, "Remove Block", self.remove_quilt_block)
        color_actions = ttk.Frame(self.quilt_form, style="Entry.TFrame")
        color_actions.grid(row=1, column=4, sticky="w")
        self.button(color_actions, "Map Color", self.map_quilt_color)
        self.button(color_actions, "Remove Mapping", self.remove_quilt_mapping)
        ttk.Label(entry, text="Add each approved block and quantity, then map its part colors to inventory colors. "
                  "Adding a color name does not change a block or create fabric.",
                  wraplength=1100, style="Entry.TLabel").pack(anchor="w", padx=4)
        actions = ttk.Frame(entry, padding=4, style="Entry.TFrame")
        actions.pack(fill="x")
        for label, action in (("Eligible Fabrics", self.show_eligible_fabrics),
                              ("Plan Quilt", self.generate_quilt_plan), ("Sketch Quilt", self.open_quilt_layouts),
                              ("Print Quilt Plan", self.print_quilt_plan)):
            self.button(actions, label, action)
        ttk.Label(self.quilt_page, text="Blocks in active quilt (select a row to edit or remove)").pack(anchor="w")
        block_list = ttk.Frame(self.quilt_page)
        block_list.pack(fill="x", padx=8)
        self.quilt_blocks = ttk.Treeview(block_list,
                                         columns=("ID", "BlockName", "Quantity", "FinishedWidth", "FinishedLength",
                                                  "PartColor", "InventoryColor", "Scale"),
                                         show="headings", selectmode="browse", height=4)
        id_width = max(tkfont.nametofont("TkDefaultFont").measure("00000"),
                       tkfont.nametofont("TkHeadingFont").measure("ID")) + 12
        scale_width = max(tkfont.nametofont("TkDefaultFont").measure("10000.00"),
                          tkfont.nametofont("TkHeadingFont").measure("Scale (%)")) + 12
        for column, title, width, anchor in (
                ("ID", "ID", id_width, "e"), ("BlockName", "Block", 60, "w"),
                ("Quantity", "Quantity", 75, "e"), ("FinishedWidth", "Width (in)", 85, "e"),
                ("FinishedLength", "Length (in)", 85, "e"), ("PartColor", "Part color", 100, "w"),
                ("InventoryColor", "Inventory color", 110, "w"), ("Scale", "Scale (%)", scale_width, "e")):
            self.quilt_blocks.heading(column, text=title, anchor=anchor)
            self.quilt_blocks.column(column, width=width, minwidth=width, anchor=anchor,
                                     stretch=False)
        self.quilt_blocks.grid(row=0, column=0, sticky="ew")
        scrollbar = ttk.Scrollbar(block_list, orient="vertical", command=self.quilt_blocks.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(block_list, orient="horizontal", command=self.quilt_blocks.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        block_list.columnconfigure(0, weight=1)
        self.quilt_blocks.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
        self.quilt_blocks.bind("<<TreeviewSelect>>", self.command(self.choose_listed_quilt_block))
        self.quilt_summary = ttk.Label(self.quilt_page, text="", wraplength=1100, justify="left")
        self.quilt_summary.pack(fill="x")
        report_bar = ttk.Frame(self.quilt_page, padding=4)
        report_bar.pack(fill="x")
        ttk.Label(report_bar, text="2. Cutting plan results: ").pack(side="left")
        ttk.Label(report_bar, text="Saved cutting plan").pack(side="left")
        self.quilt_plan_choice = ttk.Combobox(report_bar, state="readonly", width=45)
        self.quilt_plan_choice.pack(side="left", padx=8)
        self.attach_help(self.quilt_plan_choice, "SavedQuiltPlan")
        self.quilt_plan_choice.bind("<<ComboboxSelected>>", self.command(self.open_quilt_plan))
        self.button(report_bar, "Cutting Plans", self.open_cutting_plans)
        ttk.Label(report_bar, text="Print format").pack(side="left")
        self.quilt_report_format = ttk.Combobox(
            report_bar, state="readonly", width=14,
            values=self.db.dropdown_choices("QuiltReportFormat", "Quilt"),
        )
        self.quilt_report_format.set(self.db.dropdown_default("QuiltReportFormat", "Quilt") or "")
        self.quilt_report_format.pack(side="left", padx=8)
        self.attach_help(self.quilt_report_format, "QuiltReportFormat")
        from tkinter import Text
        self.quilt_text = Text(self.quilt_page, wrap="word", state="disabled", height=12)
        self.quilt_text.pack(fill="both", expand=True)
        self.attach_help(self.quilt_text, "QuiltPlanDetails")
        self.quilt_id = self.quilt_revision = self.quilt_plan_id = None
        self.quilt_initial = self.quilt_form.values()
        self.quilt_name_initial = self.quilt_name_form.values()
        self.last_quilt_choice = ""
        self.refresh_quilts()
        self.set_quilt_text("")

    def allow_quilt_discard(self):
        return (self.quilt_form.values() == self.quilt_initial
                and self.quilt_name_form.values() == self.quilt_name_initial) or messagebox.askyesno(
                    "Unsaved Changes", "Discard unsaved quilt inputs?",
                    parent=self.root.grab_current() or self.root)

    def refresh_quilts(self):
        self.quilt_choices = {f"{row['QuiltName']} (ID {row['ID']})": row["ID"] for row in self.db.quilts()}
        self.quilt_choice.configure(values=tuple(self.quilt_choices))
        self.approved_blocks = {
            f"{row['BlockName']} (ID {row['ID']}, scale {row['Scale']}%)": row["ID"]
            for row in self.db.blocks() if row["Status"] == "Approved"
        }
        self.quilt_form.widgets["ApprovedBlock"].configure(values=tuple(self.approved_blocks))
        self.refresh_quilt_colors()

    def refresh_quilt_colors(self):
        used = set()
        if self.quilt_id is not None:
            used = {part["PartColor"] for use in self.db.quilt_uses(self.quilt_id)
                    for part in self.db.block_parts(use["ID"])}
        for name, colors in (
                ("PartColor", used | set(self.db.dropdown_items("Block Parts", "PartColor"))),
                ("InventoryColor", set(self.db.fabric_colors()) | set(self.db.dropdown_items("FabricPiece", "Color")))):
            self.quilt_form.widgets[name].configure(values=(ADD_ITEM, *sorted(colors, key=str.casefold)))

    def remember_quilt_color(self, name):
        value = self.quilt_form.variables[name].get()
        if value != ADD_ITEM:
            self.quilt_color_previous[name] = value

    def choose_quilt_color(self, name):
        variable = self.quilt_form.variables[name]
        if variable.get() != ADD_ITEM:
            return
        variable.set(self.quilt_color_previous[name])
        scope, field = (("Block Parts", "PartColor") if name == "PartColor" else ("FabricPiece", "Color"))
        self.open_add_item(self.quilt_form, field, scope=scope, refresh=self.refresh_quilt_colors,
                           target_name=name)

    def add_quilt(self):
        values = self.quilt_name_form.values()
        if self.quilt_form.values() != self.quilt_initial and not self.allow_quilt_discard():
            return
        quilt_id = self.db.add_quilt(values["QuiltName"], values["QuiltWidth"], values["QuiltLength"])
        self.quilt_name_form.defaults()
        self.quilt_name_initial = self.quilt_name_form.values()
        self.quilt_form.defaults()
        self.quilt_initial = self.quilt_form.values()
        self.refresh_quilts()
        self.load_quilt(quilt_id)
        self.quilt_status.configure(text=f"Created; revision {self.quilt_revision}")

    def save_quilt_details(self):
        quilt_id = self.require_quilt()
        values = self.quilt_name_form.values()
        self.db.update_quilt(quilt_id, self.quilt_revision, values["QuiltName"],
                             values["QuiltWidth"], values["QuiltLength"])
        self.quilt_name_initial = values
        self.refresh_quilts()
        self.load_quilt(quilt_id)

    def open_quilt(self):
        selected = self.quilt_choice.get()
        if selected not in self.quilt_choices:
            raise FieldError("Choice", "SavedQuilt")
        if not self.allow_quilt_discard():
            self.quilt_choice.set(self.last_quilt_choice)
            return
        self.quilt_name_form.defaults()
        self.quilt_name_initial = self.quilt_name_form.values()
        self.quilt_form.defaults()
        self.quilt_initial = self.quilt_form.values()
        self.load_quilt(self.quilt_choices[selected])

    def load_quilt(self, quilt_id):
        row = self.db.get_quilt(quilt_id)
        if quilt_id != self.quilt_id or self.quilt_name_form.values() == self.quilt_name_initial:
            self.quilt_name_form.assign({
                "QuiltName": row["QuiltName"],
                "QuiltWidth": display_measurement(row["QuiltWidth"]) if row["QuiltWidth"] is not None else "",
                "QuiltLength": display_measurement(row["QuiltLength"]) if row["QuiltLength"] is not None else "",
            })
            self.quilt_name_initial = self.quilt_name_form.values()
        self.quilt_id, self.quilt_revision = quilt_id, row["Revision"]
        self.last_quilt_choice = next(label for label, value in self.quilt_choices.items() if value == quilt_id)
        self.quilt_choice.set(self.last_quilt_choice)
        self.quilt_status.configure(text=f"Revision {row['Revision']}")
        uses = self.db.quilt_uses(quilt_id)
        mappings = self.db.quilt_mappings(quilt_id)
        parts_by_block = {use["ID"]: self.db.block_parts(use["ID"]) for use in uses}
        self.quilt_blocks.delete(*self.quilt_blocks.get_children())
        font = tkfont.nametofont("TkDefaultFont")
        heading_font = tkfont.nametofont("TkHeadingFont")
        name_width = max([heading_font.measure("Block") + 12]
                         + [font.measure(use["BlockName"] + "   ") + 12 for use in uses])
        self.quilt_blocks.column("BlockName", width=name_width, minwidth=name_width, stretch=False)
        for use in uses:
            scale = Fraction(use["Scale"]) / 100
            part_colors = sorted({part["PartColor"] for part in parts_by_block[use["ID"]]}, key=str.casefold)
            for part_color in part_colors or ("",):
                inventory_colors = [mapping["InventoryColor"] for mapping in mappings
                                    if mapping["PartColor"].casefold() == part_color.casefold()]
                for inventory_color in inventory_colors or ("",):
                    self.quilt_blocks.insert("", "end", values=(
                        use["ID"], use["BlockName"], use["Quantity"],
                        display_fractional_measurement(use["FinishedWidth"] * scale),
                        display_fractional_measurement(use["FinishedLength"] * scale), part_color, inventory_color,
                        f'{Decimal(use["Scale"]):.2f}'))
        parts = [part for block_parts in parts_by_block.values() for part in block_parts]
        colors = tuple(sorted({part["PartColor"] for part in parts}))
        self.refresh_quilt_colors()
        assigned = self.db.quilt_part_fabrics(quilt_id)
        placement_assignments = self.db.quilt_placement_fabrics(quilt_id)
        unmapped = sorted(set(colors) - {mapping["PartColor"] for mapping in mappings})
        part_lookup = {part["ID"]: part for part in parts}
        unassigned = [f"{part_lookup[p['BlockPartID']]['PartName']} ({p['BlockPartID']}/{p['Instance']})"
                      for use in uses for p in self.db.block_placements(use["ID"])
                      if p["BlockPartID"] not in assigned and p["ID"] not in placement_assignments]
        self.quilt_summary.configure(text="Color mappings: " + (", ".join(
                f"{r['PartColor']} -> {r['InventoryColor']}" for r in mappings) or "none")
            + "\nUnmapped colors: " + (", ".join(unmapped) or "none")
            + "\nPositions without fabric assignments (any matching fabric may be used): "
            + (", ".join(unassigned) or "none"))
        self.quilt_plan_id = None
        self.refresh_quilt_plans()

    def refresh_quilt_plans(self):
        self.quilt_plan_choices = {
            f"Plan {plan['ID']} / quilt revision {plan['QuiltRevision']} / {plan['DateCreated']}": plan["ID"]
            for plan in self.db.quilt_plans(self.require_quilt())}
        self.quilt_plan_choice.configure(values=tuple(self.quilt_plan_choices))
        if self.quilt_plan_id in self.quilt_plan_choices.values():
            self.quilt_plan_choice.set(next(label for label, key in self.quilt_plan_choices.items()
                                            if key == self.quilt_plan_id))
        else:
            self.quilt_plan_choice.set("")
            self.quilt_plan_id = None
            self.set_quilt_text("")

    def require_quilt(self):
        if self.quilt_id is None:
            raise FieldError("OneRecord", "Quilt")
        return self.quilt_id

    def chosen_quilt_block(self):
        name = self.quilt_form.values()["ApprovedBlock"]
        if name not in self.approved_blocks:
            raise FieldError("Required", "ApprovedBlock")
        return self.approved_blocks[name]

    def choose_listed_quilt_block(self):
        selected = self.quilt_blocks.selection()
        if not selected:
            return
        block_id = int(self.quilt_blocks.set(selected[0], "ID"))
        label = next((name for name, value in self.approved_blocks.items() if value == block_id), None)
        if label:
            values = self.quilt_form.values()
            quantity = self.quilt_blocks.set(selected[0], "Quantity")
            if (any(values[name] != self.quilt_initial[name] for name in ("ApprovedBlock", "Quantity"))
                    and (values["ApprovedBlock"], values["Quantity"]) != (label, quantity)
                    and not messagebox.askyesno(
                        "Unsaved Changes", "Discard unsaved block selection and quantity?",
                        parent=self.root.grab_current() or self.root)):
                self.quilt_blocks.selection_remove(selected[0])
                return
            self.quilt_form.variables["ApprovedBlock"].set(label)
            self.quilt_form.variables["Quantity"].set(quantity)
            self.quilt_initial.update(ApprovedBlock=label, Quantity=quantity)

    def after_quilt_change(self, fields):
        values = self.quilt_form.values()
        for name in fields:
            self.quilt_initial[name] = values[name]
        self.load_quilt(self.quilt_id)

    def set_quilt_block(self):
        quilt_id = self.require_quilt()
        try:
            quantity = int(self.quilt_form.values()["Quantity"])
        except ValueError as error:
            raise FieldError("Choice", "Quantity") from error
        self.db.set_quilt_use(quilt_id, self.quilt_revision, self.chosen_quilt_block(), quantity)
        self.after_quilt_change(("ApprovedBlock", "Quantity"))

    def remove_quilt_block(self):
        quilt_id = self.require_quilt()
        self.db.remove_quilt_use(quilt_id, self.quilt_revision, self.chosen_quilt_block())
        self.after_quilt_change(("ApprovedBlock",))

    def map_quilt_color(self):
        quilt_id = self.require_quilt()
        values = self.quilt_form.values()
        if values["PartColor"] not in self.quilt_form.widgets["PartColor"].cget("values"):
            raise FieldError("Choice", "PartColor")
        self.db.add_quilt_mapping(quilt_id, self.quilt_revision, values["PartColor"], values["InventoryColor"])
        self.after_quilt_change(("PartColor", "InventoryColor"))

    def remove_quilt_mapping(self):
        quilt_id = self.require_quilt()
        selected = self.quilt_blocks.selection()
        if selected:
            part_color = self.quilt_blocks.set(selected[0], "PartColor")
            inventory_color = self.quilt_blocks.set(selected[0], "InventoryColor")
            fields = ()
        else:
            values = self.quilt_form.values()
            part_color, inventory_color = values["PartColor"], values["InventoryColor"]
            fields = ("PartColor", "InventoryColor")
        if not any(row["PartColor"] == part_color and row["InventoryColor"] == inventory_color
                   for row in self.db.quilt_mappings(quilt_id)):
            raise FieldError("Database", "Quilt", reason="mapping", detail=(
                "No mapping exists for the selected colors. Highlight a mapped row, or clear the row "
                "selection and choose an existing Part Color and Inventory Color."))
        self.db.remove_quilt_mapping(quilt_id, self.quilt_revision, part_color, inventory_color)
        self.after_quilt_change(fields)

    def show_eligible_fabrics(self):
        from .ui import Form, RecordList

        quilt_id = self.require_quilt()
        block_id = self.chosen_quilt_block()
        if block_id not in {use["ID"] for use in self.db.quilt_uses(quilt_id)}:
            raise FieldError("Database", "ApprovedBlock",
                             detail="Add this block to the quilt with Add / Update Block first.")
        self.quilt_initial["ApprovedBlock"] = self.quilt_form.values()["ApprovedBlock"]
        if self.db.block_fabric_rule(block_id)["mode"] != "Legacy":
            self.show_group_eligible_fabrics(quilt_id, block_id)
            return
        revision = self.quilt_revision
        parts = self.db.block_parts(block_id)
        block = self.db.get_block(block_id)
        choices = {f"{block['BlockName']} / {part['PartName']} (part ID {part['ID']}; "
                   f"{part['PartColor']}; value "
                   f"{str(part['MinimumColorValue']) + '-' + str(part['MaximumColorValue']) if part['MinimumColorValue'] is not None else 'any'})": part
                   for part in parts}
        original = {key: set(ids) for key, ids in self.db.quilt_part_fabrics(quilt_id, block_id).items()}
        assigned = {key: set(ids) for key, ids in original.items()}
        window = self.dialog("Eligible Fabrics", "Eligible Fabrics")
        self.dialog_dirty[window] = lambda: assigned != original
        window.geometry("1100x650")
        ttk.Label(window, text="Choose a part. Highlight one or more eligible pieces and choose Assign "
                  "Fabric to Part; repeat for each part. Highlight assigned pieces and choose Remove "
                  "Assignment to remove them. Save Selection and Return saves all changes; Cancel discards them. "
                  "No assignment means any matching fabric may be used. Assignments restrict, but do not "
                  "replace, quilt-wide color mappings. Planning also checks fit and availability; it does not reserve fabric.",
                  wraplength=950, padding=8).pack(anchor="w")
        form = Form(window, (Field("BlockPartChoice", "choice", choices=tuple(choices), width=85),), columns=1)
        form.pack(fill="x")
        detail = ttk.Label(window, text="", wraplength=1000, padding=4)
        detail.pack(anchor="w")
        listing = RecordList(window, ("ID", "FabricName", "Color", "ColorValue", "UsableWidth", "UsableLength",
                                      "Assigned", "Eligibility"))
        listing.pack(fill="both", expand=True)

        def refresh():
            selected = form.variables["BlockPartChoice"].get()
            part = choices[selected]
            current = {row["ID"]: row for row in self.available_inventory()}
            ids = assigned.get(part["ID"], set())
            rows = {row["ID"]: row for row in current.values() if matches_color_value(part, row)}
            for piece_id in ids:
                if piece_id not in rows:
                    rows[piece_id] = self.db.get_piece(piece_id)
            mappings = {row["InventoryColor"].casefold() for row in self.db.quilt_mappings(quilt_id)
                        if row["PartColor"] == part["PartColor"]}
            decorated = []
            for row in rows.values():
                reason = ("Outside available Fabric working selection" if row["ID"] not in current
                          else "Color value no longer matches" if not matches_color_value(part, row)
                          else "Inventory color not mapped" if not row["Color"] or row["Color"].casefold() not in mappings
                          else "Color and value match; fit checked during planning")
                decorated.append({**row, "Assigned": "Yes" if row["ID"] in ids else "", "Eligibility": reason})
            eligible = [row for row in current.values() if matches_color_value(part, row)]
            mapped_count = sum(bool(row["Color"]) and row["Color"].casefold() in mappings for row in eligible)
            warning = ("No color-mapped, value-eligible pieces in the Fabric working selection. "
                       if not mapped_count else "")
            detail.configure(text=f"Part ID {part['ID']}: {len(ids)} assigned piece(s); "
                             f"{len(eligible)} available value-eligible piece(s), "
                             f"{mapped_count} with mapped colors. {warning}"
                             "Rows include saved assignments even if no longer eligible. "
                             "The list otherwise uses the available Fabric working selection.")
            listing.fill(decorated, "fabric pieces", self.sort)

        def change_assignment(add):
            if form.variables["BlockPartChoice"].get() not in choices:
                raise FieldError("Required", "BlockPartChoice")
            part = choices[form.variables["BlockPartChoice"].get()]
            ids = {int(value) for value in listing.tree.selection()}
            if not ids:
                raise FieldError("NoHighlight", "Fabric")
            current = {row["ID"]: row for row in self.available_inventory()}
            if add and any(piece_id not in current or not matches_color_value(part, current[piece_id])
                           for piece_id in ids):
                raise FieldError("Database", "Fabric", detail="Assign only available pieces in the Fabric "
                                 "working selection that match the part's color value range.")
            if add:
                assigned.setdefault(part["ID"], set()).update(ids)
            else:
                assigned.setdefault(part["ID"], set()).difference_update(ids)
                if not assigned[part["ID"]]:
                    assigned.pop(part["ID"])
            refresh()

        def cancel():
            if assigned != original and not messagebox.askyesno(
                    "Unsaved Changes", "Discard unsaved fabric assignments?", parent=window):
                return
            window.destroy()

        def save():
            if assigned != original:
                self.db.save_quilt_part_fabrics(quilt_id, revision, block_id, assigned)
                self.load_quilt(quilt_id)
            window.destroy()

        form.widgets["BlockPartChoice"].bind("<<ComboboxSelected>>", self.command(refresh))
        if choices:
            form.variables["BlockPartChoice"].set(next(iter(choices)))
            refresh()
        else:
            listing.fill([], "value-eligible fabric pieces", self.sort)
        bar = ttk.Frame(window, padding=8)
        bar.pack(fill="x")
        self.button(bar, "Assign Fabric to Part", lambda: change_assignment(True))
        self.button(bar, "Remove Assignment", lambda: change_assignment(False))
        self.button(bar, "Save Selection and Return", save)
        self.button(bar, "Cancel", cancel)
        window.protocol("WM_DELETE_WINDOW", cancel)
        window.bind("<Escape>", lambda _: cancel())

    def show_group_eligible_fabrics(self, quilt_id, block_id):
        from .ui import Form, RecordList

        revision = self.quilt_revision
        parts = {part["ID"]: part for part in self.db.block_parts(block_id)}
        placements = self.db.block_placements(block_id)
        rule = self.db.block_fabric_rule(block_id)
        grouped = {}
        for placement in placements:
            group = rule["groups"].get(placement["ID"])
            key = ("group", group.casefold()) if group else ("placement", placement["ID"])
            grouped.setdefault(key, []).append(placement)
        choices = {}
        for (kind, _), members in grouped.items():
            if kind == "group":
                name = rule["groups"][members[0]["ID"]]
                label = f"Group: {name} ({len(members)} position(s))"
            else:
                member = members[0]
                part = parts[member["BlockPartID"]]
                label = f"Ungrouped: {part['PartName']} (part {part['ID']}/{member['Instance']})"
            choices[label] = members
        original = {key: set(ids) for key, ids in self.db.quilt_placement_fabrics(quilt_id, block_id).items()}
        assigned = {key: set(ids) for key, ids in original.items()}
        window = self.dialog("Eligible Fabrics", "Eligible Fabrics")
        window.geometry("1100x650")
        self.dialog_dirty[window] = lambda: assigned != original
        ttk.Label(window, text="Choose a group or ungrouped position. Assigning pieces to a group applies "
                  "the restriction to all its positions. A group uses one fabric name, not necessarily one "
                  "physical piece. No assignment permits any otherwise matching fabric. Color mappings, "
                  "value ranges, availability and cutting fit still apply.", wraplength=950, padding=8).pack(anchor="w")
        form = Form(window, (Field("BlockPartChoice", "choice", choices=tuple(choices), width=85),), columns=1)
        form.pack(fill="x")
        detail = ttk.Label(window, text="", wraplength=1000, padding=4)
        detail.pack(anchor="w")
        listing = RecordList(window, ("ID", "FabricName", "Color", "ColorValue", "UsableWidth", "UsableLength",
                                      "Assigned", "Eligibility"))
        listing.pack(fill="both", expand=True)

        def refresh():
            members = choices[form.variables["BlockPartChoice"].get()]
            member_parts = [parts[member["BlockPartID"]] for member in members]
            member_sets = [assigned.get(member["ID"], set()) for member in members]
            saved_ids = set().union(*member_sets)
            current = {row["ID"]: row for row in self.available_inventory()}
            rows = {row["ID"]: row for row in current.values()
                    if any(matches_color_value(part, row) for part in member_parts)}
            for piece_id in saved_ids - set(rows):
                rows[piece_id] = self.db.get_piece(piece_id)
            mappings = {}
            for row in self.db.quilt_mappings(quilt_id):
                mappings.setdefault(row["PartColor"], set()).add(row["InventoryColor"].casefold())
            decorated = []
            for row in rows.values():
                count = sum(row["ID"] in values for values in member_sets)
                reason = ("Outside available Fabric working selection" if row["ID"] not in current
                          else "Color and value match no position"
                          if not row["Color"] or not any(
                              matches_color_value(part, row) and
                              row["Color"].casefold() in mappings.get(part["PartColor"], set())
                              for part in member_parts)
                          else "Matches some positions; others may need different pieces"
                          if not all(matches_color_value(part, row) and
                                     row["Color"].casefold() in mappings.get(part["PartColor"], set())
                                     for part in member_parts)
                          else "Color and value match; fit checked during planning")
                decorated.append({**row, "Assigned": "Yes" if count == len(members) else
                                  "Some" if count else "", "Eligibility": reason})
            detail.configure(text=f"{len(members)} position(s); {len(saved_ids)} assigned piece(s). "
                             "'Some' identifies an existing assignment that applies to only part of the group.")
            listing.fill(decorated, "fabric pieces", self.sort)

        def change_assignment(add):
            choice = form.variables["BlockPartChoice"].get()
            if choice not in choices:
                raise FieldError("Required", "BlockPartChoice")
            members = choices[choice]
            ids = {int(value) for value in listing.tree.selection()}
            if not ids:
                raise FieldError("NoHighlight", "Fabric")
            current = {row["ID"]: row for row in self.available_inventory()}
            if add and any(piece_id not in current or not any(
                    matches_color_value(parts[member["BlockPartID"]], current[piece_id])
                    for member in members) for piece_id in ids):
                raise FieldError("Database", "Fabric", detail="Assign only available pieces matching at least "
                                 "one position's color value range.")
            for member in members:
                placement_id = member["ID"]
                if add:
                    assigned.setdefault(placement_id, set()).update(ids)
                else:
                    assigned.setdefault(placement_id, set()).difference_update(ids)
                    if not assigned[placement_id]:
                        assigned.pop(placement_id)
            refresh()

        def cancel():
            if assigned != original and not messagebox.askyesno(
                    "Unsaved Changes", "Discard unsaved fabric assignments?", parent=window):
                return
            window.destroy()

        def save():
            if assigned != original:
                self.db.save_quilt_placement_fabrics(quilt_id, revision, block_id, assigned)
                self.load_quilt(quilt_id)
            window.destroy()

        form.widgets["BlockPartChoice"].bind("<<ComboboxSelected>>", self.command(refresh))
        if choices:
            form.variables["BlockPartChoice"].set(next(iter(choices)))
            refresh()
        else:
            listing.fill([], "fabric pieces", self.sort)
        bar = ttk.Frame(window, padding=8)
        bar.pack(fill="x")
        self.button(bar, "Assign Fabric", lambda: change_assignment(True))
        self.button(bar, "Remove Assignment", lambda: change_assignment(False))
        self.button(bar, "Save Selection and Return", save)
        self.button(bar, "Cancel", cancel)
        window.protocol("WM_DELETE_WINDOW", self.command(cancel))
        window.bind("<Escape>", lambda _: self.command(cancel)())

    def generate_quilt_plan(self):
        quilt_id = self.require_quilt()
        if (self.quilt_form.values() != self.quilt_initial
                or self.quilt_name_form.values() != self.quilt_name_initial):
            raise FieldError("Database", "Quilt", detail="Save block quantities and color mappings, "
                             "or clear unsaved inputs before planning.")
        parts = [part for use in self.db.quilt_uses(quilt_id) for part in self.db.block_parts(use["ID"])]
        mapped = {row["PartColor"] for row in self.db.quilt_mappings(quilt_id)}
        missing_colors = sorted({part["PartColor"] for part in parts} - mapped)
        assigned = self.db.quilt_part_fabrics(quilt_id)
        placement_assignments = self.db.quilt_placement_fabrics(quilt_id)
        unrestricted = [placement for use in self.db.quilt_uses(quilt_id)
                        for placement in self.db.block_placements(use["ID"])
                        if placement["BlockPartID"] not in assigned and placement["ID"] not in placement_assignments]
        if (missing_colors or unrestricted) and not messagebox.askyesno(
                "Incomplete Fabric Choices",
                "Unmapped colors: " + (", ".join(missing_colors) or "none")
                + f"\nPositions without assignments: {len(unrestricted)}. "
                "Unassigned positions can use any otherwise matching fabric. "
                "Unmapped colors will produce shortages. Continue planning?",
                parent=self.root):
            return
        def reuse_decision(item):
            return messagebox.askyesno(
                "Reuse fabric?",
                f"No unused qualifying fabric can complete {item['part_name']} in "
                f"{item['block_name']}, block copy {item['block_number']}.\n\n"
                "Reuse fabric already chosen in this block? Choose No to cancel and add or change fabric.",
                parent=self.root)

        try:
            plan_id = self.db.create_quilt_plan(
                quilt_id, self.quilt_revision, [row["ID"] for row in self.available_inventory()],
                reuse_decision=reuse_decision)
        except PlanningCancelled:
            messagebox.showinfo("Planning canceled", "No plan was saved. Add or change fabric and try again.",
                                parent=self.root)
            return
        self.quilt_initial = self.quilt_form.values()
        self.load_quilt(quilt_id)
        self.load_quilt_plan(plan_id)

    def open_quilt_plan(self):
        selected = self.quilt_plan_choice.get()
        if selected not in self.quilt_plan_choices:
            raise FieldError("Choice", "SavedQuiltPlan")
        self.load_quilt_plan(self.quilt_plan_choices[selected])

    def open_cutting_plans(self):
        from .ui import display_timestamp

        quilt_id = self.require_quilt()
        quilt = self.db.get_quilt(quilt_id)
        window = self.dialog("Quilt Cutting Plans", "Quilt Cutting Plans")
        window.geometry("850x550")
        ttk.Label(window, text=f"Active Quilt: {quilt['QuiltName']} (ID {quilt_id})",
                  padding=8, wraplength=800).pack(anchor="w")
        ttk.Label(window, text="Select one plan to view its cutting results on the Quilt screen. "
                  "Ctrl or Shift selects multiple plans for deletion. Saved plans are snapshots; "
                  "deleting them does not change inventory.", padding=8, wraplength=800).pack(anchor="w")
        listing = ttk.Frame(window, padding=8)
        listing.pack(fill="both", expand=True)
        tree = ttk.Treeview(listing, columns=("ID", "QuiltRevision", "Status", "DateCreated"),
                            show="headings", selectmode="extended")
        for name, title, size, anchor in (
                ("ID", "Plan #", 75, "e"), ("QuiltRevision", "Quilt revision", 115, "e"),
                ("Status", "Revision status", 220, "w"), ("DateCreated", "Created", 180, "w")):
            tree.heading(name, text=title, anchor=anchor)
            tree.column(name, width=size, anchor=anchor)
        scroll = ttk.Scrollbar(listing, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        self.attach_help(tree, "SavedQuiltPlan")

        def refresh():
            tree.delete(*tree.get_children())
            revision = self.db.get_quilt(quilt_id)["Revision"]
            for plan in self.db.quilt_plans(quilt_id):
                tree.insert("", "end", iid=str(plan["ID"]), values=(
                    plan["ID"], plan["QuiltRevision"],
                    "Current quilt revision" if plan["QuiltRevision"] == revision else "Older quilt revision",
                    display_timestamp(plan["DateCreated"])))
            if self.quilt_plan_id is not None and tree.exists(str(self.quilt_plan_id)):
                tree.selection_set(str(self.quilt_plan_id))

        def chosen(one=False):
            ids = [int(item) for item in tree.selection()]
            if not ids:
                raise FieldError("NoHighlight", "QuiltPlan")
            if one and len(ids) != 1:
                raise FieldError("OneRecord", "QuiltPlan")
            return ids

        def view():
            self.load_quilt_plan(chosen(True)[0])
            window.destroy()

        def delete():
            ids = chosen()
            if not messagebox.askyesno(
                    "Delete Cutting Plans",
                    f"Delete selected cutting plan(s) {', '.join(map(str, ids))} for quilt "
                    f"{quilt['QuiltName']}? This cannot be undone. "
                    "The quilt, inventory and other plans will not be changed.", parent=window):
                return
            self.db.delete_quilt_plans(quilt_id, ids)
            self.refresh_quilt_plans()
            refresh()

        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")
        self.button(actions, "View Selected Plan", view)
        self.button(actions, "Delete Selected Records", delete)
        self.button(actions, "Close", window.destroy)
        refresh()

    def load_quilt_plan(self, plan_id):
        plan = self.db.get_quilt_plan(plan_id)
        if plan["QuiltID"] != self.require_quilt():
            raise FieldError("Choice", "QuiltPlan")
        self.quilt_plan_id = plan_id
        self.quilt_plan_choice.set(next(label for label, value in self.quilt_plan_choices.items() if value == plan_id))
        self.set_quilt_text(self.quilt_plan_description(plan))

    @staticmethod
    def quilt_plan_description(plan):
        data = plan["PlanData"]
        fmt = display_fractional_measurement
        cut_fmt = lambda value: display_fractional_measurement(value, round_up=True)
        lines = [f"Quilt: {data['quilt']['QuiltName']} (revision {plan['QuiltRevision']}); plan {plan['ID']}",
                 "Informational only: inventory is not reserved or changed. Replan after inventory changes.",
                 "Packing uses conservative cut-outline bounding rectangles; it is not a proven optimum.",
                 "~ marks dimensions and positions rounded to 1/16 in; cut sizes round up. "
                 "The plan uses exact sizes and positions: verify rounded cuts fit without overlap "
                 "and check allocations before cutting.",
                 f"Required parts: {data['part_count']}"]
        assignments = data.get("assignments", {})
        if assignments:
            lines.append("Fabric restrictions saved with this plan:")
            for use in data["uses"]:
                for part in use["parts"]:
                    ids = assignments.get(str(part["ID"]), assignments.get(part["ID"], []))
                    if ids:
                        lines.append(f"  {use['block']['BlockName']} / {part['PartName']} "
                                     f"(part ID {part['ID']}): fabric IDs {', '.join(map(str, ids))}")
        for source in data["sources"]:
            fabric = source["source"]
            value = fabric.get("ColorValue")
            lines.append(f"\nSource {display_fabric_name(fabric['FabricName'], fabric['ID'])} / {fabric['Color']}; "
                         f"{fmt(fabric['UsableWidth'])} x {fmt(fabric['UsableLength'])} in; "
                         f"revision {fabric['Revision']}; grain {fabric['GrainDirection']}; "
                         f"print {fabric['PrintDirection']}; color value {value if value is not None else 'unknown'}")
            for cut in source["cuts"]:
                lines.append(f"  Block {cut['block_name']} (ID {cut['block_id']}), "
                             f"{cut['part_name']} (ID {cut['part_id']}), {cut['shape']} / {cut['color']}: "
                             f"fabric rectangle needed (with seam allowance) {cut_fmt(cut['cut_width'])} x {cut_fmt(cut['cut_length'])} in; "
                             f"source position {fmt(cut['x'])}, {fmt(cut['y'])}; "
                             f"{'rotated 90 degrees' if cut['rotated'] else 'not rotated'}; "
                             f"block copy {cut['block_number']}, part instance {cut['instance']}, "
                             f"{'mirrored' if cut['mirrored'] else 'not mirrored'}, "
                             f"assembly rotation {cut['block_rotation']} degrees")
        if data["missing"]:
            lines.append("\nMissing parts (no assigned when restricted, mapped, value-eligible "
                         "and fitting fabric found):")
            for item in data["missing"]:
                minimum, maximum = item.get("MinimumColorValue"), item.get("MaximumColorValue")
                value_range = f"; color value {minimum}-{maximum}" if minimum is not None else ""
                lines.append(f"  {item['block_name']} / {item['part_name']} / {item['color']}: "
                             f"{item['count']} of {cut_fmt(item['cut_width'])} x {cut_fmt(item['cut_length'])} in "
                             f"({'mirrored' if item['mirrored'] else 'not mirrored'}{value_range})")
        else:
            lines.append("\nAll required parts allocated in this snapshot.")
        return "\n".join(lines)

    def set_quilt_text(self, text):
        self.quilt_text.configure(state="normal")
        self.quilt_text.delete("1.0", "end")
        self.quilt_text.insert("1.0", text or "No cutting plan selected. Choose a saved plan or select Plan Quilt.")
        self.quilt_text.configure(state="disabled")

    def print_quilt_plan(self):
        if self.quilt_plan_id is None:
            raise FieldError("OneRecord", "QuiltPlan")
        plan = self.db.get_quilt_plan(self.quilt_plan_id)
        destination = filedialog.asksaveasfilename(
            parent=self.root, title="Save Quilt Cutting Plan", confirmoverwrite=True, defaultextension=".html",
            initialfile="QuiltPlan.html", filetypes=(("HTML report", "*.html"),))
        if not destination:
            return
        diagrams = []
        for entry in plan["PlanData"]["sources"]:
            source = entry["source"]
            factor = min(700e6 / source["UsableWidth"], 500e6 / source["UsableLength"])
            shapes = []
            for number, cut in enumerate(entry["cuts"], 1):
                points = []
                for x, y in cut["outline"]:
                    if cut["rotated"]:
                        x, y = cut["cut_length"] / 1e6 - y, x
                    points.append(f"{(cut['x'] / 1e6 + x) * factor:.4f},"
                                  f"{(cut['y'] / 1e6 + y) * factor:.4f}")
                shapes.append(f'<polygon points="{" ".join(points)}" fill="{part_display_color(cut["color"])}" stroke="black"/>')
                shapes.append(f'<text x="{(cut["x"] + cut["source_width"] / 2) / 1e6 * factor:.4f}" '
                              f'y="{(cut["y"] + cut["source_length"] / 2) / 1e6 * factor:.4f}" '
                              f'text-anchor="middle">{number}</text>')
            w, h = source["UsableWidth"] / 1e6 * factor, source["UsableLength"] / 1e6 * factor
            diagrams.append(f'<h2>Source {escape(display_fabric_name(source["FabricName"], source["ID"]))}</h2>'
                            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">'
                            f'<rect width="{w}" height="{h}" fill="none" stroke="black"/>'
                            f'{"".join(shapes)}</svg>')
        report = ('<!doctype html><html><head><meta charset="utf-8"><title>Quilt plan</title>'
                  '<style>pre{white-space:pre-wrap}@media print{button{display:none}}</style></head>'
                  '<body><button onclick="window.print()">Print</button>'
                  f'<pre>{escape(cutting_list_description(plan, self.quilt_report_format.get()))}</pre>'
                  f'<h2>Detailed source allocations</h2><pre>{escape(self.quilt_plan_description(plan))}</pre>'
                  + "".join(diagrams) +
                  '<script>window.addEventListener("load",()=>window.print());</script></body></html>')
        path = Path(destination).resolve()
        with path.open("w", encoding="utf-8") as output:
            output.write(report)
        if not webbrowser.open(path.as_uri()):
            raise FieldError("Database", "Print", detail=f"Open {path} manually and print.")
