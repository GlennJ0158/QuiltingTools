"""Editable block-template maintenance."""

from tkinter import messagebox, ttk

from .blocks import BLOCK_COLUMNS, BLOCK_FIELDS, BLOCK_FILTER_FIELDS
from .block_ui import display_part_measurement, display_scale
from .model import Field, FieldError, caption, display_measurement, normalize_sort, validate_fields


class TemplateScreenMixin:
    def build_templates(self):
        from .ui import Form, RecordList

        self.template_state = self.new_list_state(self.db.load_sort("BlockTemplateSort"), BLOCK_FILTER_FIELDS)
        self.template_id = self.template_revision = None
        self.template_selection = ()
        ttk.Label(self.template_page, text="Block Templates", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        entry = ttk.Frame(self.template_page, style="Entry.TFrame")
        entry.pack(fill="x")
        self.template_form = Form(entry, BLOCK_FIELDS, columns=3, style="Entry.TFrame",
                                  database=self.db, dropdown_scope="QuiltBlock")
        self.template_form.pack(fill="x")
        actions = ttk.Frame(entry, padding=4, style="Entry.TFrame")
        actions.pack(fill="x")
        for label, action in (("Add", self.add_template), ("Update", self.update_template),
                              ("Delete", self.delete_template), ("Clear", self.clear_template_entry),
                              ("Parts", self.template_parts), ("Sketch", self.template_sketch),
                              ("Fabric Rules", self.template_rules)):
            self.button(actions, label, action)
        tools = ttk.Frame(entry, padding=4, style="Entry.TFrame")
        tools.pack(fill="x")
        for label, action in (("Select Highlighted", self.template_highlight), ("Filter", self.template_filter),
                              ("Set Selection", self.template_sets), ("Reset Selection", self.template_reset),
                              ("Sort", self.template_sort)):
            self.button(tools, label, action)
        self.template_list = RecordList(self.template_page, BLOCK_COLUMNS,
                                        formatters={"Scale": lambda value: f"{display_scale(value)}%"})
        self.template_list.pack(fill="both", expand=True)
        self.template_list.tree.bind("<<TreeviewSelect>>", self.command(self.select_template))
        sizes = ("SideA", "SideB", "SideC", "Diameter", "PartWidth", "PartLength")
        columns = ("ID", "PartName", "Shape", "PartColor", "MinimumColorValue", "MaximumColorValue",
                   *sizes, "NumberInBlock")
        self.template_part_list = RecordList(self.template_page, columns,
                                             formatters={name: display_part_measurement for name in sizes})
        for name, title in (("MinimumColorValue", "Min Color"), ("MaximumColorValue", "Max Val"),
                            ("NumberInBlock", "Count")):
            self.template_part_list.tree.heading(name, text=title)
        self.template_part_list.pack(fill="both", expand=True)
        self.template_initial = self.template_form.values()
        self.refresh_templates()

    def allow_template_discard(self):
        return self.template_form.values() == self.template_initial or messagebox.askyesno(
            "Unsaved Changes", "Discard unsaved template details?",
            parent=self.root.grab_current() or self.root)

    def clear_template(self):
        self.template_id = self.template_revision = None
        self.template_selection = ()
        self.template_form.defaults()
        self.template_initial = self.template_form.values()
        self.template_list.tree.selection_remove(self.template_list.tree.selection())
        self.refresh_template_parts()

    def clear_template_entry(self):
        if self.allow_template_discard():
            self.clear_template()

    def refresh_template_parts(self):
        rows = self.db.block_parts(self.template_id) if self.template_id is not None else []
        self.template_part_list.fill(
            rows, "part definitions", (("ID", "asc"),),
            "    Size values are rounded to 1/8 inch for display. Actual value may be different")

    def refresh_templates(self, prefer=None):
        state = self.template_state
        rows = self.db.blocks(state["filters"], state["selected_ids"], state["sort"], templates=True)
        self.clear_template()
        self.template_list.fill(rows, "templates", state["sort"], self.list_context(state))
        if prefer is not None and self.template_list.tree.exists(str(prefer)):
            self.template_list.tree.selection_set(str(prefer))
            self.select_template()

    def select_template(self):
        selected = self.template_list.tree.selection()
        if selected == self.template_selection:
            return
        if not self.allow_template_discard():
            self.template_list.tree.selection_set(self.template_selection)
            return
        if len(selected) != 1:
            self.clear_template()
            self.template_list.tree.selection_set(selected)
            self.template_selection = selected
            return
        row = self.db.get_template(int(selected[0]))
        values = {field.name: row[field.name] for field in BLOCK_FIELDS}
        for name in ("FinishedWidth", "FinishedLength", "SeamAllowance"):
            values[name] = display_measurement(values[name]) if values[name] else "0"
        values["Scale"] = display_scale(values["Scale"])
        self.template_form.assign(values)
        self.template_initial = self.template_form.values()
        self.template_id, self.template_revision = row["ID"], row["Revision"]
        self.template_selection = selected
        self.refresh_template_parts()

    def require_template(self):
        if self.template_id is None or self.template_list.tree.selection() != (str(self.template_id),):
            raise FieldError("OneRecord", "Block Template")
        return self.template_id

    def add_template(self):
        self.refresh_templates(self.db.add_template(self.template_form.values()))

    def update_template(self):
        template_id = self.require_template()
        self.db.update_block(template_id, self.template_revision, self.template_form.values())
        self.refresh_templates(template_id)

    def delete_template(self):
        template_id = self.require_template()
        if self.allow_template_discard() and messagebox.askyesno(
                "Delete Template", "Delete this template and its parts?", parent=self.root):
            self.db.delete_block(template_id, self.template_revision)
            self.refresh_templates()

    def template_changed(self, revision):
        self.template_revision = revision
        self.refresh_template_parts()

    def template_editor_id(self):
        template_id = self.require_template()
        if not self.allow_template_discard():
            return None
        self.template_form.assign(self.template_initial)
        return template_id

    def template_parts(self):
        template_id = self.template_editor_id()
        if template_id is not None:
            self.open_parts(template_id, self.template_changed)

    def template_sketch(self):
        template_id = self.template_editor_id()
        if template_id is not None:
            self.open_block_sketch(template_id, self.template_changed)

    def template_rules(self):
        template_id = self.template_editor_id()
        if template_id is not None:
            self.open_fabric_rules(template_id, self.template_revision, self.template_changed)

    def template_highlight(self):
        ids = [int(item) for item in self.template_list.tree.selection()]
        if not ids:
            raise FieldError("NoHighlight", "Block Template")
        if self.allow_template_discard():
            self.template_state["selected_ids"] = ids
            self.template_state["selection_description"] = "Highlighted-record restriction"
            self.refresh_templates()

    def template_reset(self):
        if self.allow_template_discard():
            self.template_state["filters"] = {field.name: "" for field in BLOCK_FILTER_FIELDS}
            self.template_state["selected_ids"] = None
            self.template_state["selection_description"] = ""
            self.refresh_templates()

    def template_filter(self):
        from .ui import Form

        window = self.dialog("Filter Templates", "QuiltBlock Filter")
        form = Form(window, BLOCK_FILTER_FIELDS, columns=1)
        form.pack(fill="x")
        form.assign(self.template_state["filters"])
        self.watch_dialog(window, form)
        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")

        def apply():
            clean = validate_fields(BLOCK_FILTER_FIELDS, form.values())
            if self.allow_template_discard():
                self.template_state["filters"] = clean
                window.destroy()
                self.refresh_templates()
        for label, action in (("Apply", apply), ("Clear Fields", form.defaults), ("Cancel", window.destroy)):
            self.button(actions, label, action)

    def template_sort(self):
        from .ui import Form

        window = self.dialog("Sort Templates", "QuiltBlock Sort")
        fields = tuple(field for index in range(1, len(BLOCK_COLUMNS) + 1) for field in (
            Field(f"SortField{index}", "choice", choices=("", *map(caption, BLOCK_COLUMNS))),
            Field(f"Direction{index}", "choice", choices=("asc", "desc"), default="asc")))
        form = Form(window, fields)
        form.pack(fill="x")
        lookup = {caption(name): name for name in BLOCK_COLUMNS}
        for index, (name, direction) in enumerate(self.template_state["sort"], 1):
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
            if self.allow_template_discard():
                self.db.save_sort(order, "BlockTemplateSort")
                self.template_state["sort"] = order
                window.destroy()
                self.refresh_templates()
        for label, action in (("Apply", apply), ("Clear Fields", form.defaults), ("Cancel", window.destroy)):
            self.button(actions, label, action)

    def template_sets(self):
        from .ui import Form

        window = self.dialog("Template Sets", "QuiltBlock Set")
        choices = {f"{row['SetName']} (ID {row['ID']})": row["ID"]
                   for row in self.db.sets("Block Template")}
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
            state = self.template_state
            rows = self.db.blocks(state["filters"], state["selected_ids"], state["sort"], templates=True)
            self.db.save_set(form.values()["SetName"], [row["ID"] for row in rows], "Block Template")
            window.destroy()

        def apply():
            ids = self.db.set_members(chosen(), "Block Template")
            if self.allow_template_discard():
                self.template_state["selected_ids"] = ids
                self.template_state["filters"] = {field.name: "" for field in BLOCK_FILTER_FIELDS}
                self.template_state["selection_description"] = "Saved selection set"
                window.destroy()
                self.refresh_templates()

        def delete():
            set_id = chosen()
            if messagebox.askyesno("Delete Set", "Delete this set? Templates are kept.", parent=window):
                self.db.delete_set(set_id, "Block Template")
                window.destroy()
        for label, action in (("Save Current", save), ("Apply Saved", apply),
                              ("Delete Saved", delete), ("Cancel", window.destroy)):
            self.button(actions, label, action)
