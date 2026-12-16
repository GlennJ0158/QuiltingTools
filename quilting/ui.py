"""Tkinter list/detail screens with shared control and field-binding conventions."""

import json
import logging
import re
import sqlite3
import traceback
import tkinter as tk
import webbrowser
from datetime import datetime
from html import escape
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk

from . import VERSION
from .backs import (
    INCH, PALETTE, escaped_legend, generate_layouts, layout_from_record, layout_svg,
    palette_suggestion, planned_remnants, ratio_label,
)
from .database import (
    ALL_DROPDOWN_ROWS, ALL_DROPDOWN_SCOPE, DROPDOWN_COLUMNS, DROPDOWN_FILTER_FIELDS,
    DROPDOWN_SCOPE_FIELDS, HELP_FILTER_FIELDS,
    HISTORY_FILTER_FIELDS, HISTORY_COLUMNS, SCHEMA_VERSION, Database, MissingHelp,
)
from .block_ui import BlockScreenMixin
from .back_plan_ui import BackPlanToolsMixin
from .template_ui import TemplateScreenMixin
from .quilt_ui import QuiltScreenMixin
from .errors import ERROR_COLUMNS, ERROR_FIELDS, ERROR_FILTER_FIELDS
from .helptext import (
    BACK_COLUMNS, BACK_FILTER_FIELDS, BACK_LAYOUT_COLUMNS, HELP_COLUMNS, HELP_FIELDS, NAVIGATION, SCREEN_FIELDS,
)
from .richtext import bind_rich_paste, rich_html, set_content
from .model import (
    ADD_ITEM, DROPDOWN_FIELDS, FABRIC_FIELDS, FILTER_FIELDS, LIST_COLUMNS, NUMERIC_COLUMNS,
    SORT_FIELDS, Field, FieldError, caption, display_fabric_name, display_fractional_measurement, display_measurement,
    display_label_measurement, label_id_font_size, measurement, normalize_sort,
    validate_fields,
)


class ToolTip:
    """Look up current database text on hover; never retain a grab or stale window."""

    def __init__(self, widget, text):
        self.widget, self.text = widget, text
        self.window = self.timer = None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Unmap>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def schedule(self, event=None):
        self.hide()
        self.timer = self.widget.after(450, self.show)

    def show(self):
        self.timer = None
        text = self.text()
        if not text:
            return
        self.window = tk.Toplevel(self.widget)
        self.window.overrideredirect(True)
        self.window.geometry(f"+{self.widget.winfo_pointerx() + 12}+{self.widget.winfo_pointery() + 18}")
        ttk.Label(self.window, text=text, wraplength=480, padding=8, relief="solid").pack()

    def hide(self, event=None):
        if self.timer is not None:
            self.widget.after_cancel(self.timer)
            self.timer = None
        if self.window is not None:
            self.window.destroy()
            self.window = None


def display_timestamp(value):
    """Keep the date while displaying local time only to the minute."""
    return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M")


def display_back_measurement(value):
    return display_fractional_measurement(value)


def display_field_key(value):
    return {"FabricPattern": "Fabric Pattern", "Column:FabricPattern": "Column:Fabric Pattern"}.get(value, value)


def stored_field_key(value):
    return {"Fabric Pattern": "FabricPattern", "Column:Fabric Pattern": "Column:FabricPattern"}.get(value, value)


def nonnegative_measurement(value, field):
    text = value.strip()
    if re.fullmatch(r"0(?:\.0{1,6})?", text):
        return 0
    return measurement(text, field)


def configure_button_style(style):
    # Native button elements can ignore background colors; use only clam's
    # button elements so the rest of the current theme remains unchanged.
    for element in ("border", "focus", "padding", "label"):
        name = f"QuiltingButton.{element}"
        if name not in style.element_names():
            style.element_create(name, "from", "clam", f"Button.{element}")
    style.layout("TButton", [
        ("QuiltingButton.border", {"sticky": "nswe", "border": "1", "children": [
            ("QuiltingButton.focus", {"sticky": "nswe", "children": [
                ("QuiltingButton.padding", {"sticky": "nswe", "children": [
                    ("QuiltingButton.label", {"sticky": "nswe"}),
                ]}),
            ]}),
        ]}),
    ])
    style.configure("TButton", background="#9fd9a6", foreground="#172b17",
                    focuscolor="#172b17", focusthickness=1, padding=(3, 2))
    style.map("TButton",
              background=[("disabled", "#f2a4ad"), ("pressed", "!disabled", "#78be82"),
                          ("active", "!disabled", "#8dce95"), ("!disabled", "#9fd9a6")],
              foreground=[("disabled", "#542028"), ("!disabled", "#172b17")],
              relief=[("disabled", "flat"), ("pressed", "!disabled", "sunken"), ("!disabled", "raised")])


class Form(ttk.Frame):
    """All editable controls are declared and read through one verified registry."""

    def __init__(self, parent, fields, columns=2, style="TFrame", database=None,
                 memo_height=None, memo_width=None, memo_scrollbars=False,
                 dropdown_scope="FabricPiece", wide_memos=(), allow_blank_choices=(), help_names=None,
                 allow_field_apply=False):
        super().__init__(parent, padding=8, style=style)
        self.fields = tuple(fields)
        self.database = database
        self.dropdown_scope = dropdown_scope
        self.allow_blank_choices = allow_blank_choices
        self.variables, self.widgets, self.labels = {}, {}, {}
        self.apply_variables, self.apply_checks, self.label_positions = {}, {}, {}
        self.apply_mode = False
        self.previous_choices = {}
        help_names = help_names or {}
        owner = self.winfo_toplevel().help_owner
        label_style = "Entry.TLabel" if style == "Entry.TFrame" else "TLabel"
        for index, field in enumerate(self.fields):
            row, pair = divmod(index, columns)
            column = pair * 2
            if field.name in wide_memos and index == len(self.fields) - 1 and pair:
                row += 1
                column = 0
            label_text = ("Top/Bottom Margin (in)" if dropdown_scope == "Quilt Backs"
                          and field.name == "Margin" else field.label)
            label = ttk.Label(self, text=label_text, style=label_style)
            self.labels[field.name] = label
            label.grid(row=row, column=column, sticky="w", padx=(4, 8), pady=4)
            help_name = help_names.get(field.name, field.name)
            owner.attach_help(label, help_name)
            if allow_field_apply:
                apply_variable = tk.BooleanVar(master=self, value=False)
                apply_check = ttk.Checkbutton(self, text=f"Apply {label_text}", variable=apply_variable)
                apply_check.grid(row=row, column=column, sticky="w", padx=(4, 8), pady=4)
                apply_check.grid_remove()
                self.apply_variables[field.name] = apply_variable
                self.apply_checks[field.name] = apply_check
                self.label_positions[field.name] = (row, column)
                owner.attach_help(apply_check, help_name)
            variable = tk.StringVar(master=self, value=field.default)
            container = None
            if field.kind == "memo":
                if memo_scrollbars:
                    container = ttk.Frame(self, style=style)
                widget = tk.Text(
                    container or self, width=memo_width or field.width,
                    height=memo_height or (3 if field.name == "HoverText" else 6),
                    wrap="word", undo=True,
                )
                if container is not None:
                    scroll = ttk.Scrollbar(container, orient="vertical", command=widget.yview)
                    widget.configure(yscrollcommand=scroll.set)
                    widget.pack(side="left", fill="both", expand=field.name in wide_memos)
                    scroll.pack(side="left", fill="y")
                variable.trace_add("write", lambda *_, name=field.name: self.assign_text(name))
                widget.bind("<<Modified>>", lambda event, name=field.name: self.read_text(name))
            elif field.kind in ("choice", "dropdown"):
                widget = ttk.Combobox(self, textvariable=variable, values=self.choices(field),
                                      state="readonly", width=field.width, justify="left")
            else:
                widget = ttk.Entry(self, textvariable=variable, width=field.width, justify="left")
            wide = field.name in wide_memos
            (container or widget).grid(row=row, column=column + 1,
                                       columnspan=columns * 2 - column - 1
                                       if wide and index == len(self.fields) - 1 else 1,
                                       sticky="ew" if wide else "w", padx=(0, 20), pady=4)
            self.variables[field.name], self.widgets[field.name] = variable, widget
            owner.attach_help(widget, help_name)
            if database is not None and (
                    field.name in DROPDOWN_FIELDS and field.kind == "dropdown"
                    or (dropdown_scope, field.name) == ("Block Parts", "PartColor")):
                widget.bind("<<ComboboxSelected>>", lambda event, name=field.name: self.choose_item(name))
                variable.trace_add("write", lambda *_, name=field.name: self.remember_choice(name))
            self.columnconfigure(column + 1, weight=1)
        if database is not None:
            self.defaults()
        self.assert_bindings()

    def assign_text(self, name):
        widget = self.widgets[name]
        value = self.variables[name].get()
        if widget.get("1.0", "end-1c") != value:
            widget.delete("1.0", "end")
            widget.insert("1.0", value)
            widget.edit_reset()
        widget.edit_modified(False)

    def read_text(self, name):
        widget = self.widgets[name]
        if widget.edit_modified():
            self.variables[name].set(widget.get("1.0", "end-1c"))
            widget.edit_modified(False)

    def remember_choice(self, name):
        value = self.variables[name].get()
        if value != ADD_ITEM and value != self.placeholder(name):
            self.previous_choices[name] = value

    def placeholder(self, name):
        return self.database.dropdown_placeholder(name) if self.database is not None else f"Choose {name}"

    def uses_dropdown_list(self, name):
        field = next(field for field in self.fields if field.name == name)
        return (field.kind in ("choice", "dropdown") and self.database is not None
                and (self.dropdown_scope, name) != ("Quilt", "PartColor")
                and self.database.has_dropdown_list(self.dropdown_scope, name))

    def choices(self, field):
        if self.uses_dropdown_list(field.name):
            choices = self.database.dropdown_choices(field.name, self.dropdown_scope)
        else:
            choices = field.choices
        if (self.dropdown_scope, field.name) == ("Block Parts", "PartColor"):
            choices = (ADD_ITEM, *choices)
        return ("", *choices) if field.name in self.allow_blank_choices else choices

    def refresh_choices(self):
        if self.database is not None:
            for field in self.fields:
                if self.uses_dropdown_list(field.name):
                    self.widgets[field.name].configure(values=self.choices(field))

    def choose_item(self, name):
        if self.variables[name].get() != ADD_ITEM:
            return
        previous = self.previous_choices.get(name, self.placeholder(name))
        # Never leave the action sentinel in an inventory form, including after Cancel or an error.
        self.variables[name].set(previous)
        self.winfo_toplevel().help_owner.open_add_item(self, name)

    def assert_bindings(self):
        names = {field.name for field in self.fields}
        if len(names) != len(self.fields) or set(self.variables) != names or set(self.widgets) != names:
            raise FieldError("Binding", "Form", detail="field, variable and widget registries differ")
        for name in names:
            if isinstance(self.widgets[name], tk.Text):
                continue
            if str(self.widgets[name].cget("textvariable")) != str(self.variables[name]):
                raise FieldError("Binding", name, detail="the control is not assigned to its variable")

    def values(self):
        self.assert_bindings()
        for field in self.fields:
            if field.kind == "memo":
                self.read_text(field.name)
        return {
            name: "" if self.uses_dropdown_list(name) and variable.get() == self.placeholder(name)
            else variable.get()
            for name, variable in self.variables.items()
        }

    def assign(self, values):
        self.assert_bindings()
        self.refresh_choices()
        if set(values) != set(self.variables):
            raise FieldError("Binding", "Form", detail="loaded values do not match the form fields")
        for name, value in values.items():
            field = next(field for field in self.fields if field.name == name)
            if value is None or value == "":
                value = self.placeholder(name) if self.uses_dropdown_list(name) else ""
            self.variables[name].set(value)

    def defaults(self):
        self.assign({
            field.name: self.database.dropdown_default(field.name, self.dropdown_scope)
            if self.uses_dropdown_list(field.name) else field.default
            for field in self.fields
        })

    def set_apply_mode(self, enabled):
        self.apply_mode = enabled
        for field in self.fields:
            if enabled:
                self.labels[field.name].grid_remove()
                row, column = self.label_positions[field.name]
                self.apply_checks[field.name].grid(
                    row=row, column=column, sticky="w", padx=(4, 8), pady=4,
                )
            else:
                self.apply_checks[field.name].grid_remove()
                self.apply_variables[field.name].set(False)
                self.labels[field.name].grid()

    def apply_values(self):
        values = self.values()
        return {name: values[name] for name, variable in self.apply_variables.items() if variable.get()}

    def focus_field(self, name):
        if name in self.widgets:
            self.widgets[name].focus_set()


class RecordList(ttk.Frame):
    def __init__(self, parent, columns, measurement_display=display_fractional_measurement, name_limit=None,
                 formatters=None):
        super().__init__(parent, padding=(8, 0, 8, 8))
        self.columns = columns
        self.measurement_display = measurement_display
        self.name_limit = name_limit
        self.formatters = formatters or {}
        self.heading = ttk.Label(self, text="", wraplength=1100)
        self.heading.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(4, 3))
        self.tree = ttk.Treeview(self, columns=columns, show="headings", selectmode="extended")
        owner = self.winfo_toplevel().help_owner
        self.tree.help_column = columns[0]
        owner.attach_help(self.tree, lambda: f"Column:{self.tree.help_column}")

        def column_help(event):
            column = self.tree.identify_column(event.x)
            if column:
                name = columns[int(column[1:]) - 1]
                if name != self.tree.help_column:
                    self.tree.help_column = name
                    self.tree.tooltip.schedule()

        self.tree.bind("<Motion>", column_help, add="+")
        for name in columns:
            anchor = "e" if name in NUMERIC_COLUMNS else "w"
            label = caption(name) + (" (in)" if name in ("UsableWidth", "UsableLength") else "")
            self.tree.heading(name, text=label, anchor=anchor)
            self.tree.column(name, anchor=anchor, width=150, minwidth=100, stretch=True)
        self.tree.column("ID", width=70, minwidth=60, stretch=False)
        vertical = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        horizontal = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.tree.grid(row=1, column=0, sticky="nsew")
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal.grid(row=2, column=0, sticky="ew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.bind("<Configure>", lambda event: self.heading.configure(wraplength=max(1, event.width - 24)))

    def compact_columns(self, name):
        font = tkfont.nametofont("TkHeadingFont")
        for column in self.columns:
            sample = "M" * 25 if column == name else (
                "0000-00-00 00:00" if column == "DateModified" else caption(column) + " 0000")
            width = max(font.measure(caption(column)), font.measure(sample)) + 18
            self.tree.column(column, width=width, minwidth=width, stretch=False)

    def fill(self, rows, noun, sort, context=""):
        self.tree.delete(*self.tree.get_children())
        if "FabricName" in self.columns:
            font = tkfont.nametofont("TkDefaultFont")
            width = max((font.measure(row["FabricName"]) + 18
                         for row in rows), default=150)
            self.tree.column("FabricName", width=max(150, width), stretch=False)
        has_rounded_measurement = False
        for row in rows:
            values = [
                self.formatters[name](row[name]) if name in self.formatters
                else self.measurement_display(row[name]) if name in (
                    "UsableWidth", "UsableLength", "BackWidth", "BackLength", "FinishedWidth", "FinishedLength",
                )
                else display_timestamp(row[name]) if name in ("DateCreated", "DateModified")
                else display_field_key(row[name]) if name == "FieldName"
                else str(row[name])[:25] if name == self.name_limit
                else "" if row[name] is None else row[name] for name in self.columns
            ]
            has_rounded_measurement |= any(
                name in ("UsableWidth", "UsableLength", "BackWidth", "BackLength",
                         "FinishedWidth", "FinishedLength") and str(value).startswith("~")
                for name, value in zip(self.columns, values))
            self.tree.insert("", "end", iid=str(row["ID"]), values=values)
        order = ", ".join(f"{caption(name)} {direction}" for name, direction in sort) if sort else ""
        self.heading.configure(text=f"{len(rows)} {noun} selected"
                               + (f"; Sort: {order}" if order else "") + context
                               + ("; ~ means rounded to 1/16 in" if has_rounded_measurement else ""))


class Application(BackPlanToolsMixin, TemplateScreenMixin, BlockScreenMixin, QuiltScreenMixin):
    def __init__(self, root, database):
        self.root, self.db = root, database
        root.bind_class("Text", "<Tab>", self.focus_next)
        root.bind_class("Text", "<Shift-Tab>", self.focus_previous)
        root.bind_class("Text", "<ISO_Left_Tab>", self.focus_previous)
        root.help_owner = self
        self.current = "Fabric"
        self.dialogs, self.dialog_forms, self.dialog_dirty = [], {}, {}
        self.missing_help_warned = set()
        self.help_id = None
        self.filters = {field.name: "" for field in FILTER_FIELDS}
        self.filters["Status"] = "Available"
        self.selected_ids = None
        self.selection_description = ""
        self.sort = self.db.load_sort()
        self.piece_id = self.revision = None
        self.bulk_revisions = {}
        self.last_selection = ()
        root.title(f"Quilting Tools v{VERSION} - Fabric Inventory")
        root.geometry("1250x800")
        root.minsize(1000, 650)
        root.report_callback_exception = self.callback_error
        root.protocol("WM_DELETE_WINDOW", self.command(self.close))
        style = ttk.Style(root)
        configure_button_style(style)
        style.configure("Entry.TFrame", background="#c3dafd")
        style.configure("Entry.TLabel", background="#c3dafd")
        self.nav = self.navigation(root)
        self.pages = ttk.Frame(root)
        self.pages.pack(fill="both", expand=True)
        body = ttk.Frame(self.pages)
        self.inventory_page = body
        self.dropdown_page = ttk.Frame(self.pages, padding=8)
        self.backs_page = ttk.Frame(self.pages, padding=8)
        self.template_page = ttk.Frame(self.pages, padding=8)
        self.block_page = ttk.Frame(self.pages, padding=8)
        self.quilt_page = ttk.Frame(self.pages, padding=8)
        self.help_page = ttk.Frame(self.pages, padding=8)
        self.error_page = ttk.Frame(self.pages, padding=8)
        self.setup_page = ttk.Frame(self.pages, padding=12)
        self.screens = {"Fabric": body, "Quilt Backs": self.backs_page, "Block Template": self.template_page,
                        "QuiltBlock": self.block_page,
                        "Quilt": self.quilt_page, "DropDown": self.dropdown_page,
                        "HelpText": self.help_page, "ErrorMessage": self.error_page, "Setup": self.setup_page}
        for name, page in self.screens.items():
            page.help_screen = name
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"Fabric Inventory - v{VERSION}", font=("TkDefaultFont", 14, "bold"),
                  padding=8).pack(anchor="w")
        ttk.Label(body, text=f"Database: {self.db.path}", padding=(8, 0, 8, 4)).pack(anchor="w")
        entry = ttk.Frame(body, style="Entry.TFrame")
        entry.pack(fill="x")
        self.form = Form(entry, FABRIC_FIELDS, style="Entry.TFrame", database=self.db,
                         memo_height=2, memo_scrollbars=True, wide_memos=("Notes",),
                         allow_field_apply=True)
        self.form.pack(fill="x")
        self.details = ttk.Label(entry, padding=(8, 4), style="Entry.TLabel")
        actions = ttk.Frame(entry, padding=8, style="Entry.TFrame")
        self.inventory_actions = actions
        actions.pack(fill="x")
        self.add_button = self.button(actions, "Add", self.add)
        self.update_button = self.button(actions, "Update", self.update)
        self.button(actions, "Clear", self.clear)
        self.button(actions, "History", self.open_history)
        self.button(actions, "Print List", self.print_fabric_list)
        self.button(actions, "Print Labels", self.print_fabric_labels)
        ttk.Label(self.setup_page, text="Setup/Utilities", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        about = ttk.Frame(self.setup_page)
        about.pack(fill="x")
        ttk.Label(about, text=f"Database: {self.db.path}", padding=(0, 8)).pack(side="left", anchor="n")
        ttk.Label(
            about,
            text=f"About Quilting Tools\nApplication version {VERSION}\n"
                 f"Database schema {SCHEMA_VERSION} (oldest supported)\n"
                 "Measurements in inches; exact values are stored.",
            justify="left", padding=(8, 8),
        ).pack(side="right", anchor="n")
        snap_row = ttk.Frame(self.setup_page)
        snap_row.pack(fill="x")
        self.setup_form = Form(snap_row, (Field("SnapDistance", "length", required=True, width=8),), columns=1)
        self.setup_form.pack(side="left")
        self.button(snap_row, "Save Snap Distance", self.save_snap_distance)
        self.setup_form.assign({"SnapDistance": display_measurement(self.db.snap_distance())})
        self.setup_initial = self.setup_form.values()
        utilities = ttk.Frame(self.setup_page)
        utilities.pack(fill="x", pady=8)
        self.button(utilities, "Backup Database", self.backup)
        self.button(utilities, "Restore Database", self.restore)
        ttk.Label(self.setup_page, text="Restore creates a new database; it never replaces the open one. "
                  "Dropdown defaults apply to new forms, not existing inventory.", wraplength=800).pack(anchor="w")
        self.list_buttons = []
        for label, action in (
            ("Select Highlighted", self.select_highlighted),
            ("Filter", self.open_filter),
            ("Set Selection", self.open_sets),
            ("Reset Selection", self.reset_selection),
            ("Sort", self.open_sort),
            ("Refresh", self.refresh_view),
        ):
            self.list_buttons.append(self.button(actions, label, action))
        self.list = RecordList(body, LIST_COLUMNS)
        self.list.pack(fill="both", expand=True)
        self.list.tree.bind("<<TreeviewSelect>>", self.command(self.on_select))
        self.status = ttk.Label(body, padding=(8, 4), text="Measurements are in inches. F1 shows field help.")
        self.status.pack(fill="x")
        self.initial_values = self.form.values()
        self.clear_details()
        self.refresh()
        self.build_dropdowns()
        self.build_helptext()
        self.build_errors()
        self.build_backs()
        self.build_blocks()
        self.build_templates()
        self.build_quilts()

    def context(self, widget):
        while widget is not None:
            if hasattr(widget, "help_screen"):
                return widget.help_screen
            widget = widget.master
        return self.current

    @staticmethod
    def focus_next(event):
        event.widget.tk_focusNext().focus_set()
        return "break"

    @staticmethod
    def focus_previous(event):
        event.widget.tk_focusPrev().focus_set()
        return "break"

    def attach_help(self, widget, name):
        if isinstance(widget, (ttk.Label, tk.Canvas)):
            widget.configure(takefocus=False)

        def key():
            return self.context(widget), name() if callable(name) else name

        widget.help_key = key
        widget.tooltip = ToolTip(widget, lambda: self.help_pair(*key())[0])

        def show(event):
            self.command(lambda: self.show_help(*key()))()
            return "break"

        widget.bind("<F1>", show, add="+")
        if isinstance(widget, ttk.Button):
            widget.bind("<Button-3>", show, add="+")

    def help_pair(self, screen, name):
        try:
            return self.db.help_pair(screen, name)
        except MissingHelp:
            text = f"Warning: help is unavailable for {screen}/{name}. You can continue working."
            if (screen, name) not in self.missing_help_warned:
                logging.warning(text)
                self.missing_help_warned.add((screen, name))
            return text, text

    def navigation(self, parent, *, dialog=False):
        bar = ttk.Frame(parent, padding=(8, 4))
        bar.pack(fill="x", side="top")
        bar.title = ttk.Label(bar, text="", font=("TkDefaultFont", 14, "bold"))
        bar.title.pack(side="left")
        buttons = ttk.Frame(bar)
        buttons.pack(side="right")
        bar.buttons = {}
        for label in (("Screen Help",) if dialog else NAVIGATION):
            action = (lambda parent=parent: self.screen_help(parent)) if label == "Screen Help" else (
                lambda name=label: self.show_screen(name))
            bar.buttons[label] = self.button(buttons, label, action)
        return bar

    def unfinished(self):
        forms = []
        if self.current == "Fabric":
            forms.append((self.form, self.initial_values))
        elif self.current == "DropDown":
            forms.append((self.dropdown_form, self.dropdown_initial))
        elif self.current == "Quilt Backs":
            forms.append((self.back_form, self.back_initial))
        elif self.current == "QuiltBlock":
            forms.append((self.block_form, self.block_initial))
        elif self.current == "Block Template":
            forms.append((self.template_form, self.template_initial))
        elif self.current == "Quilt":
            forms.extend(((self.quilt_form, self.quilt_initial),
                          (self.quilt_name_form, self.quilt_name_initial)))
        elif self.current == "Setup":
            forms.append((self.setup_form, self.setup_initial))
        elif self.current == "HelpText":
            forms.append((self.help_form, self.help_initial))
        elif self.current == "ErrorMessage":
            forms.append((self.error_form, self.error_initial))
        forms.extend(self.dialog_forms.values())
        return (any(form.values() != initial for form, initial in forms)
                or any(dirty() for dirty in self.dialog_dirty.values()))

    def allow_navigation(self):
        return not self.unfinished() or messagebox.askyesno(
            "Unsaved Changes", "Discard unsaved work and close unfinished operations?",
            parent=self.root.grab_current() or self.root,
        )

    def show_screen(self, name):
        if name not in self.screens:
            raise FieldError("Choice", "Screen")
        if not self.allow_navigation():
            return
        for window in list(reversed(self.dialogs)):
            window.destroy()
        self.list.tree.selection_remove(self.list.tree.selection())
        self.last_selection = ()
        self.clear_details()
        self.clear_dropdown_details()
        self.clear_help()
        self.clear_error()
        self.clear_block()
        self.clear_template()
        self.quilt_form.defaults()
        self.quilt_initial = self.quilt_form.values()
        self.quilt_name_form.defaults()
        self.quilt_name_initial = self.quilt_name_form.values()
        if name == "Fabric":
            self.refresh()
        elif name == "DropDown":
            self.dropdown_form.variables["TableName"].set(ALL_DROPDOWN_ROWS)
            self.dropdown_table_changed()
        elif name == "Quilt Backs":
            self.refresh_back_stock()
            self.refresh_backs()
        elif name == "QuiltBlock":
            self.refresh_blocks()
        elif name == "Block Template":
            self.refresh_templates()
        elif name == "Quilt":
            self.refresh_quilts()
            if self.quilt_id is not None:
                self.load_quilt(self.quilt_id)
        elif name == "Setup":
            self.setup_form.assign({"SnapDistance": display_measurement(self.db.snap_distance())})
            self.setup_initial = self.setup_form.values()
        elif name == "HelpText":
            self.refresh_help()
        elif name == "ErrorMessage":
            self.refresh_errors()
        self.screens[self.current].pack_forget()
        self.current = name
        self.screens[name].pack(fill="both", expand=True)
        self.nav.title.configure(text="Quilt Backs" if name == "Quilt Backs" else "")
        self.root.title(f"Quilting Tools v{VERSION} - {name}")

    def save_snap_distance(self):
        self.db.save_snap_distance(self.setup_form.values()["SnapDistance"])
        self.setup_form.assign({"SnapDistance": display_measurement(self.db.snap_distance())})
        self.setup_initial = self.setup_form.values()

    def command(self, action):
        def run(*_):
            try:
                action()
            except FieldError as error:
                self.show_error(error)
            except (sqlite3.Error, OSError) as error:
                self.show_error(FieldError("Database", "Database", detail=str(error)))
        return run

    def show_error(self, error):
        try:
            text = self.db.error_message(error)
        except (sqlite3.Error, FieldError, KeyError, ValueError) as catalog_error:
            traceback.print_exception(catalog_error)
            text = f"{caption(error.field)}: {error}\n\nError catalog failure: {catalog_error}"
        parent = self.root.grab_current() or self.root
        messagebox.showerror("Quilting Tools", text, parent=parent)
        container = self.screens[self.current] if parent == self.root else parent
        for form in container.winfo_children():
            if isinstance(form, Form):
                form.focus_field(error.field)

    def callback_error(self, exception_type, error, trace):
        traceback.print_exception(exception_type, error, trace)
        self.show_error(FieldError("Unexpected", "Application", detail=str(error)))

    def button(self, parent, text, action):
        widget = ttk.Button(parent, text=text, command=self.command(action))
        widget.pack(side="left", padx=(0, 5))
        self.attach_help(widget, f"Button:{text}")
        return widget

    def dirty(self):
        return (self.form.values() != self.initial_values
                or any(variable.get() for variable in self.form.apply_variables.values()))

    def allow_discard(self):
        return not self.dirty() or messagebox.askyesno(
            "Unsaved Changes", "Discard the unsaved fabric details?", parent=self.root,
        )

    def clear_details(self):
        self.piece_id = self.revision = None
        self.bulk_revisions = {}
        self.form.defaults()
        self.form.set_apply_mode(False)
        self.initial_values = self.form.values()
        self.details.pack_forget()
        self.add_button.state(["!disabled"])
        self.update_button.state(["disabled"])

    def load_piece(self, piece_id):
        row = self.db.get_piece(piece_id)
        self.form.assign({
            field.name: display_measurement(row[field.name]) if field.kind == "length" else row[field.name]
            for field in FABRIC_FIELDS
        })
        self.piece_id, self.revision = piece_id, row["Revision"]
        self.initial_values = self.form.values()
        self.details.pack_forget()
        self.add_button.state(["!disabled"])
        self.update_button.state(["!disabled"])

    def on_select(self):
        selected = self.list.tree.selection()
        if selected == self.last_selection:
            return
        if not self.allow_discard():
            self.list.tree.selection_set(self.last_selection)
            return
        if len(selected) == 1:
            self.load_piece(int(selected[0]))
        else:
            self.clear_details()
            if selected:
                piece_ids = [int(item) for item in selected]
                self.bulk_revisions = {
                    piece_id: self.db.get_piece(piece_id)["Revision"] for piece_id in piece_ids
                }
                self.form.set_apply_mode(True)
                self.details.configure(
                    text=f"{len(selected)} highlighted; check fields to apply to every selected piece. "
                         "A blank checked optional field clears it.",
                )
                self.details.pack(anchor="w", before=self.inventory_actions)
                self.add_button.state(["disabled"])
                self.update_button.state(["!disabled"])
        self.last_selection = selected

    def refresh(self, prefer_id=None, prefer_ids=None):
        rows = self.db.pieces(self.filters, self.selected_ids, self.sort)
        keep = ((str(prefer_id),) if prefer_id is not None else
                tuple(str(piece_id) for piece_id in prefer_ids) if prefer_ids is not None else
                self.list.tree.selection())
        self.rows = rows
        context = f"; {self.selection_description}" if self.selection_description else ""
        active_filters = [f"{caption(name)}={value}" for name, value in self.filters.items() if value]
        if active_filters:
            context += "; Filter: " + ", ".join(active_filters)
        self.list.fill(rows, "fabric pieces", self.sort, context)
        self.last_selection = ()
        self.clear_details()
        visible = set(self.list.tree.get_children())
        kept = tuple(item for item in keep if item in visible)
        if kept:
            self.list.tree.selection_set(kept)
            self.list.tree.see(kept[0])
            self.on_select()

    def refresh_view(self):
        if self.allow_discard():
            self.clear_details()
            self.refresh()

    def fabric_print_rows(self):
        selected_ids = set(self.list.tree.selection())
        return [row for row in self.rows if not selected_ids or str(row["ID"]) in selected_ids]

    def print_fabric_list(self):
        destination = filedialog.asksaveasfilename(
            parent=self.root, title="Save Fabric Inventory Print List", confirmoverwrite=True,
            defaultextension=".html", initialfile="FabricInventory.html",
            filetypes=(("HTML report", "*.html"),),
        )
        if not destination:
            return
        columns = (
            ("ID", lambda row: row["ID"]),
            ("Fabric Name", lambda row: row["FabricName"]),
            ("Color", lambda row: row["Color"] or ""),
            ("Color Value", lambda row: row["ColorValue"] if row["ColorValue"] is not None else ""),
            ("Fabric Pattern", lambda row: row["FabricPattern"] or ""),
            ("Length", lambda row: display_measurement(row["UsableLength"])),
            ("Width", lambda row: display_measurement(row["UsableWidth"])),
            ("Grain Direction", lambda row: row["GrainDirection"]),
            ("Print Direction", lambda row: row["PrintDirection"]),
            ("Location", lambda row: row["StorageLocation"] or ""),
        )
        rows = "".join(
            "<tr>" + "".join(f"<td>{escape(str(value(row)))}</td>" for _, value in columns) + "</tr>"
            for row in self.fabric_print_rows()
        )
        headings = "".join(f"<th>{escape(name)}</th>" for name, _ in columns)
        report = (
            '<!doctype html><html><head><meta charset="utf-8"><title>Fabric Inventory</title>'
            "<style>@page{size:letter landscape;margin:.35in}"
            "body{font-family:Arial,sans-serif;font-size:9pt}"
            "table{border-collapse:collapse;width:100%;table-layout:auto}"
            "th,td{border:1px solid #777;padding:3px 5px;text-align:left;vertical-align:middle}"
            "thead{display:table-header-group}tbody td{line-height:2}"
            "tr{break-inside:avoid}</style></head><body>"
            "<h1>Fabric Inventory</h1>"
            f"<table><thead><tr>{headings}</tr></thead><tbody>{rows}</tbody></table>"
            "</body></html>"
        )
        path = Path(destination).resolve()
        with path.open("w", encoding="utf-8") as output:
            output.write(report)
        if not webbrowser.open(path.as_uri()):
            raise FieldError("Database", "Print",
                             detail=f"No browser opened. Open {path} manually and choose Print.")

    def print_fabric_labels(self):
        destination = filedialog.asksaveasfilename(
            parent=self.root, title="Save Avery 8660 Fabric Labels", confirmoverwrite=True,
            defaultextension=".html", initialfile="FabricLabels.html",
            filetypes=(("HTML report", "*.html"),),
        )
        if not destination:
            return
        rows = self.fabric_print_rows()
        labels = []
        for row in rows:
            piece_id = str(row["ID"])
            id_font_size = label_id_font_size(piece_id)
            labels.append(
                f'<div class="label"><div class="id" style="font-size:{id_font_size}pt">'
                f'{escape(piece_id)}</div><div class="details">'
                f'<div class="name">{escape(row["FabricName"])}</div>'
                f'<div>Type: {escape(row["FabricPattern"] or "")} '
                f'Color: {escape(row["Color"] or "")}</div>'
                f'<div>L:{escape(display_label_measurement(row["UsableLength"]))} '
                f'W:{escape(display_label_measurement(row["UsableWidth"]))}</div>'
                "</div></div>"
            )
        sheets = []
        for offset in range(0, len(labels), 30):
            sheets.append('<section class="sheet">' + "".join(labels[offset:offset + 30]) + "</section>")
        empty_message = "<p>No fabric records in the current working list.</p>" if not rows else ""
        report = (
            '<!doctype html><html><head><meta charset="utf-8"><title>Avery 8660 Fabric Labels</title>'
            "<style>@page{size:letter portrait;margin:0}"
            "html,body{margin:0;padding:0;font-family:Arial,sans-serif}"
            ".sheet{box-sizing:border-box;width:8.5in;height:11in;padding:.5in .1875in;"
            "display:grid;grid-template-columns:repeat(3,2.625in);"
            "grid-template-rows:repeat(10,1in);column-gap:.125in;row-gap:0;"
            "break-after:page;page-break-after:always}"
            ".sheet:last-child{break-after:auto;page-break-after:auto}"
            ".label{box-sizing:border-box;width:2.625in;height:1in;padding:.04in .05in;"
            "display:grid;grid-template-columns:.75in 1fr;grid-template-rows:1fr;"
            "column-gap:.05in;overflow:hidden}"
            ".id{grid-column:1;grid-row:1;display:flex;align-items:center;justify-content:flex-start;"
            "font-family:Arial,sans-serif;font-weight:bold;line-height:1;white-space:nowrap;overflow:hidden}"
            ".details{grid-column:2;grid-row:1;min-width:0;display:flex;flex-direction:column;"
            "justify-content:center;font-size:12pt;line-height:1.05;overflow:hidden}"
            ".details>div{white-space:nowrap;overflow:hidden;text-overflow:clip}"
            ".name{font-weight:bold;margin-bottom:.02in}"
            "@media screen{.sheet{margin:12px auto;box-shadow:0 0 4px #888}}"
            "</style></head><body>"
            + (empty_message or "".join(sheets)) +
            '<script>window.addEventListener("load",()=>{const c=document.createElement("canvas");'
            "const x=c.getContext('2d');document.querySelectorAll('.id').forEach(e=>{"
            "x.font='bold 1px Arial';const w=x.measureText(e.textContent.trim()).width;"
            "e.style.fontSize=(Math.min(e.clientWidth/w,e.clientHeight)*.96)+'px';});"
            "window.print();});</script></body></html>"
        )
        path = Path(destination).resolve()
        with path.open("w", encoding="utf-8") as output:
            output.write(report)
        if not webbrowser.open(path.as_uri()):
            raise FieldError("Database", "Print",
                             detail=f"No browser opened. Open {path} manually and choose Print.")

    def clear(self):
        if self.allow_discard():
            self.list.tree.selection_remove(self.list.tree.selection())
            self.last_selection = ()
            self.clear_details()

    def add(self):
        if len(self.list.tree.selection()) > 1:
            raise FieldError("OneRecord", "Fabric Inventory")
        piece_id = self.db.save_piece(self.form.values())
        self.initial_values = self.form.values()
        self.refresh(prefer_id=piece_id)
        self.saved_status(piece_id, "Added")

    def update(self):
        selected = self.list.tree.selection()
        if len(selected) > 1:
            changes = self.form.apply_values()
            if not changes:
                raise FieldError("Required", "Update")
            piece_ids = [int(item) for item in selected]
            self.db.update_pieces(piece_ids, self.bulk_revisions, changes)
            self.initial_values = self.form.values()
            self.refresh(prefer_ids=piece_ids)
            self.status.configure(text=f"Updated fabric pieces {', '.join(map(str, piece_ids))}.")
            return
        if self.piece_id is None or selected != (str(self.piece_id),):
            raise FieldError("OneRecord", "Fabric Inventory")
        piece_id = self.db.save_piece(self.form.values(), self.piece_id, self.revision)
        self.initial_values = self.form.values()
        self.refresh(prefer_id=piece_id)
        self.saved_status(piece_id, "Saved")

    def saved_status(self, piece_id, verb):
        suffix = "" if self.list.tree.exists(str(piece_id)) else " (outside the current working selection)"
        self.status.configure(text=f"{verb} fabric piece {piece_id}{suffix}.")

    def select_highlighted(self):
        ids = [int(item) for item in self.list.tree.selection()]
        if not ids:
            raise FieldError("NoHighlight", "Fabric Inventory")
        if self.allow_discard():
            self.selected_ids = ids
            self.selection_description = "Highlighted-record restriction"
            self.refresh()

    def reset_selection(self):
        if self.allow_discard():
            self.filters = {field.name: "" for field in FILTER_FIELDS}
            self.selected_ids, self.selection_description = None, ""
            self.refresh()

    def dialog(self, title, screen):
        window = tk.Toplevel(self.root)
        window.help_owner, window.help_screen = self, screen
        window.title(title)
        window.transient(self.root)
        window.minsize(520, 200)
        window.nav = self.navigation(window, dialog=True)
        self.dialogs.append(window)
        window.grab_set()
        window.position_after_id = window.after_idle(lambda: self._position_dialog_idle(window))
        window.bind("<Destroy>", lambda event: self.dialog_closed(window) if event.widget == window else None)
        window.bind("<Escape>", lambda _: window.destroy())
        return window

    def _position_dialog_idle(self, window):
        window.position_after_id = None
        self.position_dialog(window)

    def position_dialog(self, window):
        if not window.winfo_exists():
            return
        listing = next((widget for widget in self._descendants(self.screens[self.current])
                        if isinstance(widget, RecordList)), None)
        anchor = listing or self.screens[self.current]
        if anchor.winfo_ismapped():
            x, y = anchor.winfo_rootx(), anchor.winfo_rooty()
        else:
            x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
        window.update_idletasks()
        x = max(0, min(x, window.winfo_screenwidth() - window.winfo_width()))
        y = max(0, min(y, window.winfo_screenheight() - 120))
        window.geometry(f"+{x}+{y}")

    @staticmethod
    def _descendants(parent):
        for child in parent.winfo_children():
            yield child
            yield from Application._descendants(child)

    def dialog_closed(self, window):
        if window.position_after_id is not None:
            try:
                window.after_cancel(window.position_after_id)
            except tk.TclError:
                pass
            window.position_after_id = None
        self.dialogs.remove(window)
        self.dialog_forms.pop(window, None)
        self.dialog_dirty.pop(window, None)
        if self.dialogs:
            self.dialogs[-1].grab_set()

    def watch_dialog(self, window, form):
        self.dialog_forms[window] = form, form.values()

    def open_filter(self, screen=None, state=None, scope=None, refresh=None):
        screen = screen or self.current
        if screen in ("DropDown", "HelpText", "History", "Quilt Backs"):
            state = self.working_list_state(screen, state)
            fields = self.working_list_fields(screen)
            title = f"Filter {screen}"
            window = self.dialog(title, f"{screen} Filter")
            form = Form(
                window, fields, columns=1, database=self.db,
                dropdown_scope=f"{screen} Filter",
            )
            form.pack(fill="both", expand=True)
            form.assign(state["filters"])
            self.watch_dialog(window, form)
            actions = ttk.Frame(window, padding=8)
            actions.pack(fill="x")

            def apply_working_list():
                values = validate_fields(fields, form.values())
                if self.allow_working_list_change(screen):
                    state["filters"] = values
                    window.destroy()
                    (refresh or {"DropDown": self.refresh_dropdowns,
                                 "HelpText": self.refresh_help}[screen])()

            self.button(actions, "Apply", apply_working_list)
            self.button(actions, "Clear Fields", form.defaults)
            self.button(actions, "Cancel", window.destroy)
            return
        errors = screen == "ErrorMessage"
        fields = ERROR_FILTER_FIELDS if errors else FILTER_FIELDS
        window = self.dialog("Filter Error Messages" if errors else "Filter Fabric Inventory",
                             "Error Filter" if errors else "Filter")
        form = Form(
            window, fields, columns=1,
            database=None if errors else self.db,
            dropdown_scope="ErrorMessage Filter" if errors else "FabricPiece",
            allow_blank_choices=() if errors else ("Color",),
        )
        if not errors:
            for minimum, maximum in (("MinimumWidth", "MaximumWidth"), ("MinimumLength", "MaximumLength"),
                                     ("AfterDateModified", "BeforeDateModified")):
                row = form.labels[minimum].grid_info()["row"]
                form.labels[maximum].grid_configure(row=row, column=2)
                form.widgets[maximum].grid_configure(row=row, column=3)
        form.pack(fill="both", expand=True)
        form.assign(state["filters"] if state is not None else self.error_filters if errors else self.filters)
        self.watch_dialog(window, form)
        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")

        def apply():
            values = form.values()
            validate_fields(fields, values)
            if state is not None or (self.allow_error_discard if errors else self.allow_discard)():
                if state is not None:
                    state["filters"] = values
                elif errors:
                    self.error_filters = values
                else:
                    self.filters = values
                window.destroy()
                (refresh or (self.refresh_errors if errors else self.refresh))()

        self.button(actions, "Apply", apply)
        def clear_fields():
            form.defaults()
            if not errors:
                form.variables["Color"].set(form.placeholder("Color"))

        self.button(actions, "Clear Fields", clear_fields)
        self.button(actions, "Cancel", window.destroy)

    def open_dropdowns(self):
        self.show_screen("DropDown")

    def open_add_item(self, source, name, scope=None, refresh=None, target_name=None):
        scope = scope or source.dropdown_scope
        target_name = target_name or name
        window = self.dialog(f"Add Item - {caption(name)}", "Add Item")
        fields = (Field("ListItem", required=True),)
        if scope == "FabricPiece":
            fields += (Field("Def", "choice", choices=("Clear Default", "Set Default"),
                             default="Clear Default"),)
        form = Form(window, fields, columns=1)
        form.pack(fill="x")
        self.watch_dialog(window, form)

        def add():
            values = validate_fields(form.fields, form.values())
            item = values["ListItem"]
            set_default = values.get("Def") == "Set Default"
            clear_others = False
            if set_default and self.db.other_dropdown_defaults("FabricPiece", name, item_value=item):
                decision = messagebox.askyesnocancel(
                    "Existing Defaults", "Clear the other defaults for this list?",
                    parent=window,
                )
                if decision is None:
                    return
                clear_others = decision
            stored = (self.db.add_dropdown_item(name, item, set_default, clear_others)
                      if scope == "FabricPiece" else self.db.add_dropdown_choice(scope, name, item))
            if refresh:
                refresh()
            else:
                source.refresh_choices()
            source.variables[target_name].set(stored)
            window.destroy()
            if set_default and sum(row["Def"] for row in self.db.dropdown_rows(
                    name, include_inactive=True)) > 1:
                messagebox.showwarning(
                    "Multiple Defaults", "This list has more than one default. "
                    "Only the first active default encountered is used; clear the others.",
                    parent=self.root,
                )

        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")
        self.button(actions, "Add Item", add)
        self.button(actions, "Cancel", window.destroy)
        window.update_idletasks()
        widget = source.widgets[target_name]
        x = min(widget.winfo_rootx() + widget.winfo_width(),
                max(0, window.winfo_screenwidth() - window.winfo_width()))
        y = min(widget.winfo_rooty() + widget.winfo_height(),
                max(0, window.winfo_screenheight() - window.winfo_height()))
        window.geometry(f"+{max(0, x)}+{max(0, y)}")
        form.focus_field("ListItem")

    def new_list_state(self, sort=None, fields=()):
        return {
            "filters": {field.name: "" for field in fields},
            "selected_ids": None,
            "selection_description": "",
            "sort": sort,
        }

    @staticmethod
    def list_context(state):
        context = f"; {state['selection_description']}" if state["selection_description"] else ""
        filters = [f"{caption(name)}={value}" for name, value in state["filters"].items() if value]
        if filters:
            context += "; Filter: " + ", ".join(filters)
        return context

    def add_working_list_tools(self, parent, screen, state=None, scope=None, refresh=None, rows=None):
        if refresh is None:
            refresh = {"DropDown": self.refresh_dropdowns, "HelpText": self.refresh_help}.get(screen)
        if refresh is None:
            raise FieldError("Choice", "Screen")

        self.button(parent, "Select Highlighted", lambda: self.select_working_list(
            screen, state, scope, refresh))
        self.button(parent, "Filter", lambda: self.open_filter(screen, state, scope, refresh))
        self.button(parent, "Set Selection", lambda: self.open_sets(
            screen, state, scope, refresh, rows))
        self.button(parent, "Reset Selection", lambda: self.reset_working_list(
            screen, state, refresh))
        self.button(parent, "Sort", lambda: self.open_sort(screen, state, refresh))
        self.button(parent, "Refresh", lambda: self.refresh_working_list(screen, refresh))

    def refresh_working_list(self, screen, refresh):
        if self.allow_working_list_change(screen):
            refresh()

    def working_list_state(self, screen, state=None):
        if state is not None:
            return state
        if screen == "DropDown":
            return self.dropdown_states[self.dropdown_key()]
        if screen == "HelpText":
            return self.help_state
        if screen == "Quilt Backs":
            return self.back_state
        raise FieldError("Choice", "Screen")

    def working_list_fields(self, screen):
        return {
            "DropDown": DROPDOWN_FILTER_FIELDS,
            "HelpText": HELP_FILTER_FIELDS,
            "History": HISTORY_FILTER_FIELDS,
            "Quilt Backs": BACK_FILTER_FIELDS,
        }[screen]

    def working_list_sort(self, screen, state):
        if state["sort"] is None:
            return {
                "DropDown": self.db.load_sort("DropDownSort"),
                "HelpText": self.db.load_sort("HelpTextSort"),
                "History": self.db.load_sort("HistorySort"),
                "Quilt Backs": self.db.load_sort("QuiltBackSort"),
            }[screen]
        return state["sort"]

    def allow_working_list_change(self, screen):
        if screen == "HelpText":
            return self.help_form_values() == self.help_initial or messagebox.askyesno(
                "Unsaved Changes", "Discard unsaved help text?", parent=self.root.grab_current() or self.root,
            )
        if screen == "DropDown":
            return self.allow_dropdown_discard()
        return True

    def select_working_list(self, screen, state=None, scope=None, refresh=None):
        state = self.working_list_state(screen, state)
        listing = {"DropDown": self.dropdown_list, "HelpText": self.help_list,
                   "Quilt Backs": self.back_list}.get(screen)
        if screen == "History" and refresh is None:
            raise FieldError("Choice", "Screen")
        selected = listing.tree.selection() if listing is not None else state["tree"].selection()
        if not selected:
            raise FieldError("NoHighlight", screen)
        if self.allow_working_list_change(screen):
            state["selected_ids"] = [int(item) for item in selected]
            state["selection_description"] = "Highlighted-record restriction"
            (refresh or {"DropDown": self.refresh_dropdowns, "HelpText": self.refresh_help}[screen])()

    def reset_working_list(self, screen, state=None, refresh=None):
        state = self.working_list_state(screen, state)
        if self.allow_working_list_change(screen):
            state["filters"] = {field.name: "" for field in self.working_list_fields(screen)}
            state["selected_ids"] = None
            state["selection_description"] = ""
            (refresh or {"DropDown": self.refresh_dropdowns,
                         "HelpText": self.refresh_help}[screen])()

    def build_dropdowns(self):
        window = self.dropdown_page
        ttk.Label(window, text="DropDown", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        self.dropdown_owner_fields = DROPDOWN_SCOPE_FIELDS
        all_fields = tuple(dict.fromkeys(
            display_field_key(name) for names in self.dropdown_owner_fields.values() for name in names
        ))
        fields = (
            Field("TableName", "choice", choices=(*self.dropdown_owner_fields, ALL_DROPDOWN_ROWS),
                  default=ALL_DROPDOWN_ROWS),
            Field("FieldName", "choice", choices=all_fields),
            Field("ListItem"),
            Field("Def", "choice", choices=("", "Set Default", "Clear Default", "Ignore for Update"),
                  default="Clear Default"),
            Field("Use", "choice", choices=("", "Set Use", "Clear Use", "Ignore for Update"),
                  default="Set Use"),
        )
        ttk.Label(window, text="Choose a database table or screen, then a field or button, "
                  "or choose Show Everything. "
                  "FabricPiece choices continue to populate fabric forms.", wraplength=900, padding=8).pack(anchor="w")
        entry = ttk.Frame(window, style="Entry.TFrame")
        entry.pack(fill="x")
        self.dropdown_form = Form(entry, fields, columns=3, style="Entry.TFrame")
        self.dropdown_form.pack(fill="x")
        actions = ttk.Frame(entry, padding=8, style="Entry.TFrame")
        actions.pack(fill="x")
        self.button(actions, "Add", self.add_dropdown)
        self.button(actions, "Update", self.update_dropdown)
        self.button(actions, "Delete", self.delete_dropdown)
        tools = ttk.Frame(window, padding=(8, 0))
        tools.pack(fill="x")
        self.add_working_list_tools(tools, "DropDown")
        self.dropdown_list = RecordList(window, DROPDOWN_COLUMNS)
        tree = self.dropdown_list.tree
        char_width = tkfont.nametofont("TkDefaultFont").measure("0" * 5) + 10
        for name, width in (
            ("TableName", 150), ("FieldName", 160), ("ListItem", 220),
            ("Def", char_width), ("Use", char_width),
        ):
            tree.column(name, width=width, minwidth=width, stretch=False)
        for name in DROPDOWN_COLUMNS:
            tree.column(name, stretch=False)
        self.dropdown_list.pack(fill="both", expand=True)
        self.dropdown_states = {
            (table_name, field_name): self.new_list_state(
                self.db.load_sort("DropDownSort"), DROPDOWN_FILTER_FIELDS,
            )
            for table_name, names in self.dropdown_owner_fields.items()
            for field_name in names
        }
        self.dropdown_states[ALL_DROPDOWN_SCOPE] = self.new_list_state(
            self.db.load_sort("DropDownAllSort"), DROPDOWN_FILTER_FIELDS,
        )
        self.dropdown_form.widgets["TableName"].bind(
            "<<ComboboxSelected>>", self.command(self.dropdown_table_changed))
        self.dropdown_form.widgets["FieldName"].bind(
            "<<ComboboxSelected>>", self.command(self.dropdown_field_changed))
        tree.bind("<<TreeviewSelect>>", self.command(self.on_dropdown_select))
        self.dropdown_row = None
        self.dropdown_selection = ()
        self.dropdown_initial = self.dropdown_form.values()
        self.dropdown_table_changed()

    def dropdown_table(self):
        table_name = self.dropdown_form.variables["TableName"].get()
        if table_name not in self.dropdown_owner_fields and table_name != ALL_DROPDOWN_ROWS:
            raise FieldError("Choice", "TableName")
        return table_name

    def dropdown_field(self):
        field_name = stored_field_key(self.dropdown_form.variables["FieldName"].get())
        if field_name not in self.dropdown_owner_fields[self.dropdown_table()]:
            raise FieldError("Choice", "FieldName")
        return field_name

    def dropdown_key(self):
        table_name = self.dropdown_table()
        return ALL_DROPDOWN_SCOPE if table_name == ALL_DROPDOWN_ROWS else (table_name, self.dropdown_field())

    def dropdown_table_changed(self):
        if not self.allow_dropdown_discard():
            self.dropdown_form.variables["TableName"].set(self.dropdown_initial["TableName"])
            return
        table_name = self.dropdown_table()
        widget = self.dropdown_form.widgets["FieldName"]
        if table_name == ALL_DROPDOWN_ROWS:
            field_name = ""
            widget.configure(values=(), state="disabled")
        else:
            fields = tuple(display_field_key(name) for name in self.dropdown_owner_fields[table_name])
            field_name = self.dropdown_form.variables["FieldName"].get()
            widget.configure(values=fields, state="readonly")
            if field_name not in fields:
                field_name = fields[0]
        self.dropdown_form.variables["FieldName"].set(field_name)
        self.dropdown_initial["TableName"] = table_name
        self.dropdown_initial["FieldName"] = field_name
        self.refresh_dropdowns()

    def dropdown_field_changed(self):
        if not self.allow_dropdown_discard():
            self.dropdown_form.variables["FieldName"].set(self.dropdown_initial["FieldName"])
            return
        self.refresh_dropdowns()

    def allow_dropdown_discard(self):
        values = self.dropdown_form.values()
        return all(values[name] == self.dropdown_initial[name] for name in ("ListItem", "Def", "Use")) or (
            messagebox.askyesno("Unsaved Changes", "Discard unsaved dropdown details?",
                                parent=self.root.grab_current() or self.root))

    def clear_dropdown_details(self):
        self.dropdown_row = None
        self.dropdown_selection = ()
        self.dropdown_list.tree.selection_remove(self.dropdown_list.tree.selection())
        for name, value in (("ListItem", ""), ("Def", "Clear Default"), ("Use", "Set Use")):
            self.dropdown_form.variables[name].set(value)
        self.dropdown_initial = self.dropdown_form.values()

    def on_dropdown_select(self):
        selected = self.dropdown_list.tree.selection()
        if selected == self.dropdown_selection:
            return
        if not self.allow_dropdown_discard():
            self.dropdown_list.tree.selection_set(self.dropdown_selection)
            return
        if len(selected) != 1:
            self.clear_dropdown_details()
            self.dropdown_list.tree.selection_set(selected)
            self.dropdown_selection = selected
            return
        self.dropdown_row = self.db.get_dropdown(int(selected[0]))
        self.dropdown_selection = selected
        self.dropdown_form.variables["ListItem"].set(self.dropdown_row["ListItem"])
        self.dropdown_form.variables["Def"].set("Ignore for Update")
        self.dropdown_form.variables["Use"].set("Ignore for Update")
        self.dropdown_initial = self.dropdown_form.values()

    def refresh_dropdowns(self):
        table_name, field_name = self.dropdown_key()
        state = self.dropdown_states[table_name, field_name]
        order = self.working_list_sort("DropDown", state)
        rows = self.db.dropdown_rows(
            field_name, state["filters"], state["selected_ids"], order, table_name, include_inactive=True,
        )
        context = self.list_context(state)
        self.clear_dropdown_details()
        self.dropdown_list.fill(
            rows, "dropdown records", order, context)
        self.form.refresh_choices()
        self.dropdown_initial["TableName"] = table_name
        self.dropdown_initial["FieldName"] = self.dropdown_form.values()["FieldName"]

    def add_dropdown(self):
        self.save_dropdown()

    def update_dropdown(self):
        self.save_dropdown(self.require_dropdown())

    def require_dropdown(self):
        if self.dropdown_row is None or self.dropdown_list.tree.selection() != (str(self.dropdown_row["ID"]),):
            raise FieldError("OneRecord", "Dropdown")
        return self.dropdown_row["ID"]

    def save_dropdown(self, item_id=None):
        table_name, field_name = self.dropdown_key()
        if table_name == ALL_DROPDOWN_ROWS:
            if item_id is None:
                raise FieldError("Database", "TableName",
                                 detail="Choose a specific table and field before adding an item.")
            table_name, field_name = self.dropdown_row["TableName"], self.dropdown_row["FieldName"]
        values = self.dropdown_form.values()
        flags = {"Set Default": 1, "Clear Default": 0, "Set Use": 1, "Clear Use": 0,
                 "Ignore for Update": None, "": None}
        if values["Def"] not in ("", "Set Default", "Clear Default", "Ignore for Update"):
            raise FieldError("Choice", "Def")
        if values["Use"] not in ("", "Set Use", "Clear Use", "Ignore for Update"):
            raise FieldError("Choice", "Use")
        clear_others = False
        if (item_id is not None and values["Def"] not in ("", "Ignore for Update")
                and flags[values["Def"]] != self.dropdown_row["Def"]
                and not self.dropdown_row["UserModified"]):
            if not messagebox.askyesno(
                    "Protected Default",
                    "Changing this system-list default may change internal program operations or assumptions. "
                    "Continue?",
                    parent=self.root,
            ):
                return
        if values["Def"] == "Set Default" and self.db.other_dropdown_defaults(
                table_name, field_name, item_id=item_id):
            decision = messagebox.askyesnocancel(
                "Existing Defaults", "Clear the other defaults for this list?", parent=self.root,
            )
            if decision is None:
                return
            clear_others = decision
        _, warning = self.db.save_dropdown(
            table_name, field_name, values["ListItem"], flags[values["Def"]], flags[values["Use"]],
            item_id, self.dropdown_row if item_id is not None else None, clear_others,
        )
        self.refresh_dropdowns()
        if warning:
            messagebox.showwarning(
                "Multiple Defaults", "This list has more than one default. "
                "Only the first active default encountered is used; clear the others.",
                parent=self.root,
            )

    def delete_dropdown(self):
        item_id = self.require_dropdown()
        if not self.allow_dropdown_discard():
            return
        if messagebox.askyesno("Delete Dropdown Item", "Delete the highlighted dropdown item?",
                               parent=self.root):
            self.db.delete_dropdown(item_id, self.dropdown_row)
            self.refresh_dropdowns()

    def build_helptext(self):
        ttk.Label(self.help_page, text="HelpText", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        entry = ttk.Frame(self.help_page, style="Entry.TFrame")
        entry.pack(fill="x")
        self.help_form = Form(entry, HELP_FIELDS, columns=1, style="Entry.TFrame")
        self.help_form.pack(fill="x")
        bind_rich_paste(
            self.help_form.widgets["FullText"],
            lambda: self.help_form.variables["RichText"].set("True"),
            lambda: self.help_form.variables["RichText"].get() == "True",
        )
        for name in ("TableName", "FieldName"):
            self.help_form.widgets[name].configure(state="readonly")
        self.help_state = self.new_list_state(
            self.db.load_sort("HelpTextSort"), HELP_FILTER_FIELDS,
        )
        actions = ttk.Frame(entry, padding=8, style="Entry.TFrame")
        actions.pack(fill="x")
        self.help_update = self.button(actions, "Update", self.update_help)
        self.button(actions, "Clear", lambda: self.clear_help() if self.allow_navigation() else None)
        tools = ttk.Frame(self.help_page, padding=(8, 0))
        tools.pack(fill="x")
        self.add_working_list_tools(tools, "HelpText")
        self.help_list = RecordList(self.help_page, HELP_COLUMNS)
        self.help_list.pack(fill="both", expand=True)
        self.help_list.tree.configure(selectmode="browse")
        self.help_list.tree.bind("<<TreeviewSelect>>", self.command(self.on_help_select))
        for name in HELP_COLUMNS:
            self.help_list.tree.heading(name, command=self.command(lambda name=name: self.sort_help(name)))
        self.clear_help()
        self.refresh_help()

    def clear_help(self):
        self.help_id = None
        self.help_selection = ()
        self.help_previous = None
        self.help_list.tree.selection_remove(self.help_list.tree.selection())
        self.help_form.defaults()
        self.help_initial = self.help_form_values()
        self.help_update.state(["disabled"])

    def help_form_values(self):
        values = self.help_form.values()
        widget = self.help_form.widgets["FullText"]
        values["FullText"] = (rich_html(widget) if values["RichText"] == "True"
                              else widget.get("1.0", "end-1c"))
        return values

    def on_help_select(self):
        selected = self.help_list.tree.selection()
        if selected == self.help_selection:
            return
        if self.help_form_values() != self.help_initial and not self.allow_navigation():
            self.help_list.tree.selection_set(self.help_selection)
            return
        if not selected:
            self.clear_help()
            return
        row = next(row for row in self.help_rows if str(row["ID"]) == selected[0])
        self.help_id = row["ID"]
        self.help_selection = selected
        self.help_previous = row
        self.help_form.assign({field.name: display_field_key(row[field.name]) if field.name == "FieldName"
                               else row[field.name] for field in HELP_FIELDS})
        set_content(self.help_form.widgets["FullText"], row["FullText"], row["RichText"] == "True")
        self.help_initial = self.help_form_values()
        self.help_update.state(["!disabled"])

    def refresh_help(self):
        keep = self.help_id
        self.help_rows = self.db.help_rows(
            self.help_state["filters"], self.help_state["selected_ids"], self.help_state["sort"],
        )
        self.help_list.fill(
            self.help_rows, "help records", self.help_state["sort"], self.list_context(self.help_state),
        )
        self.help_selection = ()
        if keep is not None and self.help_list.tree.exists(str(keep)):
            self.help_list.tree.selection_set(str(keep))
            self.on_help_select()
        else:
            self.clear_help()

    def update_help(self):
        if self.help_id is None:
            raise FieldError("OneRecord", "HelpText")
        values = self.help_form_values()
        values["FieldName"] = stored_field_key(values["FieldName"])
        self.db.save_help(self.help_id, values, self.help_previous)
        self.help_initial = self.help_form_values()
        self.refresh_help()

    def sort_help(self, name):
        if not self.allow_navigation():
            return
        order = self.db.load_sort("HelpTextSort")
        direction = "desc" if order[0] == (name, "asc") else "asc"
        self.db.save_sort(((name, direction),), "HelpTextSort")
        self.help_state["sort"] = self.db.load_sort("HelpTextSort")
        self.help_form.assign(self.help_initial)
        self.refresh_help()

    def build_errors(self):
        self.error_filters = {field.name: "" for field in ERROR_FILTER_FIELDS}
        self.error_selected_ids = None
        self.error_selection_description = ""
        self.error_sort = self.db.load_sort("ErrorMessageSort")
        ttk.Label(self.error_page, text="Error Message",
                  font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        ttk.Label(self.error_page, text="Reference edits do not change runtime error dialogs. "
                  "Numbered fixes correspond to numbered likely causes; braces mark variable details.",
                  wraplength=1100).pack(anchor="w")
        entry = ttk.Frame(self.error_page, style="Entry.TFrame")
        entry.pack(fill="x")
        identity = ttk.Frame(entry, padding=(12, 4), style="Entry.TFrame")
        identity.pack(anchor="w")
        id_label = ttk.Label(identity, text="ID", style="Entry.TLabel")
        id_label.pack(side="left", padx=(0, 8))
        self.error_id_value = tk.StringVar(master=identity)
        id_field = ttk.Entry(identity, textvariable=self.error_id_value, state="readonly", width=10)
        id_field.pack(side="left")
        self.attach_help(id_label, "Column:ID")
        self.attach_help(id_field, "Column:ID")
        self.error_form = Form(
            entry, ERROR_FIELDS, columns=2, style="Entry.TFrame", memo_height=3, memo_width=28,
            memo_scrollbars=True, wide_memos=("ErrorText", "LikelyCause", "Description"),
        )
        self.error_form.pack(fill="x")
        self.error_details = ttk.Label(entry, padding=4, style="Entry.TLabel")
        self.error_details.pack(anchor="w")
        actions = ttk.Frame(entry, padding=8, style="Entry.TFrame")
        actions.pack(fill="x")
        self.button(actions, "Add", self.add_error)
        self.error_update = self.button(actions, "Update", self.update_error)
        self.error_delete = self.button(actions, "Delete", self.delete_error)
        self.button(actions, "Clear", self.clear_error_entry)
        tools = ttk.Frame(self.error_page, padding=(8, 0))
        tools.pack(fill="x")
        for label, action in (
            ("Select Highlighted", self.select_errors), ("Filter", self.open_filter),
            ("Set Selection", self.open_sets), ("Reset Selection", self.reset_errors),
            ("Sort", self.open_sort), ("Refresh", self.refresh_error_view),
            ("Print", self.print_errors),
        ):
            self.button(tools, label, action)
        self.error_list = RecordList(self.error_page, ERROR_COLUMNS)
        self.error_list.pack(fill="both", expand=True)
        self.error_list.tree.bind("<<TreeviewSelect>>", self.command(self.on_error_select))
        self.clear_error()
        self.refresh_errors()

    def build_backs(self):
        self.backs_page.columnconfigure(0, weight=1)
        for row in (2, 6, 8):
            self.backs_page.rowconfigure(row, weight=1)
        entry = ttk.Frame(self.backs_page, style="Entry.TFrame")
        entry.grid(row=0, column=0, sticky="ew")
        self.back_form = Form(entry, SCREEN_FIELDS["Quilt Backs"], columns=3, style="Entry.TFrame",
                              dropdown_scope="Quilt Backs")
        self.back_form.pack(fill="x")
        for column in range(1, 6, 2):
            self.back_form.columnconfigure(column, weight=0)
        self.back_form.columnconfigure(6, weight=1)
        self.back_initial = self.back_form.values()
        entry_actions = ttk.Frame(entry, padding=8, style="Entry.TFrame")
        entry_actions.pack(fill="x")
        self.button(entry_actions, "Add", self.add_back)
        self.back_update_button = self.button(entry_actions, "Update", self.update_back)
        self.back_delete_button = self.button(entry_actions, "Delete", self.delete_back)
        ttk.Label(self.backs_page, text="Quilt Backs", padding=(8, 0)).grid(row=1, column=0, sticky="w")
        self.back_state = self.new_list_state(self.db.load_sort("QuiltBackSort"), BACK_FILTER_FIELDS)
        self.back_list = RecordList(self.backs_page, BACK_COLUMNS, display_back_measurement, name_limit="BackName")
        self.back_list.compact_columns("BackName")
        self.back_list.tree.configure(height=3)
        self.back_list.grid(row=2, column=0, sticky="nsew")
        self.back_list.tree.bind("<<TreeviewSelect>>", self.command(self.on_back_select))
        final_actions = ttk.Frame(self.backs_page, padding=(8, 0))
        final_actions.grid(row=3, column=0, sticky="ew")
        self.back_confirm_button = self.button(final_actions, "Confirm Cuts", self.open_back_cut)
        self.back_assembled_button = self.button(final_actions, "Mark Assembled", self.mark_back_assembled)
        ttk.Label(self.backs_page, text="Available Source Rectangles", padding=(8, 0)).grid(
            row=4, column=0, sticky="w")
        stock_actions = ttk.Frame(self.backs_page, padding=(8, 0))
        stock_actions.grid(row=5, column=0, sticky="ew")
        self.button(stock_actions, "Select Highlighted", self.select_back_fabric)
        self.back_fabric_state = self.new_list_state(None, FILTER_FIELDS)
        self.button(stock_actions, "Filter", lambda: self.open_filter(
            "Fabric", self.back_fabric_state, refresh=self.refresh_back_stock))
        self.button(stock_actions, "Set Selection", lambda: self.open_sets(
            "Fabric", self.back_fabric_state, refresh=self.refresh_back_stock, rows=self.back_available_inventory))
        self.button(stock_actions, "Reset Selection", self.reset_back_fabric)
        self.button(stock_actions, "Sort", lambda: self.open_sort(
            "Fabric", self.back_fabric_state, refresh=self.refresh_back_stock))
        self.button(stock_actions, "Refresh", self.refresh_back_stock)
        self.button(stock_actions, "Set Sketch Color", self.set_back_palette)
        self.button(stock_actions, "Use Named Selection", self.open_back_fabric_selection)
        self.back_stock = RecordList(self.backs_page, LIST_COLUMNS, display_back_measurement)
        self.back_stock.tree.configure(height=5)
        self.back_stock.grid(row=6, column=0, sticky="nsew")
        actions = ttk.Frame(self.backs_page, padding=(8, 0))
        actions.grid(row=7, column=0, sticky="ew")
        primary_actions = ttk.Frame(actions)
        primary_actions.pack(fill="x")
        self.button(primary_actions, "Generate Plans", self.generate_back_plans)
        self.button(primary_actions, "Preview Sketch", self.preview_back)
        self.button(primary_actions, "Save Draft", self.save_back_draft)
        self.back_print_button = self.button(primary_actions, "Print Plan", self.print_back_plan)
        plan_actions = ttk.Frame(actions)
        plan_actions.help_screen = "Quilt Back Plans"
        plan_actions.pack(fill="x")
        for label, action in (
            ("Select Highlighted", self.select_plan_highlights), ("Filter", self.filter_plans),
            ("Set Selection", self.plan_selection_sets), ("Reset Selection", self.reset_plan_selection),
            ("Sort", self.sort_plans), ("Refresh", self.refresh_plan_list),
        ):
            self.button(plan_actions, label, action)
        self.back_candidates = RecordList(self.backs_page, BACK_LAYOUT_COLUMNS)
        self.back_candidates.tree.configure(height=4)
        for column in ("Parts", "Seams", "FabricArea"):
            self.back_candidates.tree.column(column, anchor="e")
        self.back_candidates.grid(row=8, column=0, sticky="nsew")
        self.back_candidates.tree.bind(
            "<<TreeviewSelect>>", self.command(self.on_back_candidate_select),
        )
        self.back_status = ttk.Label(self.backs_page, text="Choose available rectangles to generate plans.")
        self.back_status.grid(row=9, column=0, sticky="ew", padx=8, pady=4)
        self.back_layouts = []
        self.back_selected_layout = None
        self.back_layout_values = None
        self.back_layout_sources = {}
        self.back_selected_id = None
        self.back_record = None
        self.back_selection = ()
        self.back_palette = {}
        self.reset_plan_batch()
        self.back_initial = self.back_form.values()
        self.refresh_back_stock()
        self.back_candidates.fill([], "ranked layout plans", None)
        self.refresh_backs()
        self.back_confirm_button.state(["disabled"])
        self.back_assembled_button.state(["disabled"])
        self.back_update_button.state(["disabled"])
        self.back_delete_button.state(["disabled"])

    def refresh_back_stock(self):
        rows = self.back_available_inventory()
        state = self.back_fabric_state
        self.back_stock.fill(rows, "available fabric rectangles", state["sort"] or self.sort, self.list_context(state))

    def back_available_inventory(self):
        state = self.back_fabric_state
        inherited = state["selected_ids"] is None and not any(state["filters"].values())
        return [row for row in self.db.pieces(
            self.filters if inherited else state["filters"],
            self.selected_ids if inherited else state["selected_ids"], state["sort"] or self.sort,
        ) if row["Status"] == "Available"]

    def select_back_fabric(self):
        selected = self.back_stock.tree.selection()
        if not selected:
            raise FieldError("NoHighlight", "Fabric Inventory")
        self.back_fabric_state["selected_ids"] = [int(item) for item in selected]
        self.back_fabric_state["selection_description"] = "Highlighted-record restriction"
        self.refresh_back_stock()

    def reset_back_fabric(self):
        self.back_fabric_state["filters"] = {field.name: "" for field in FILTER_FIELDS}
        self.back_fabric_state["selected_ids"] = None
        self.back_fabric_state["selection_description"] = ""
        self.refresh_back_stock()

    def open_back_fabric_selection(self):
        sets = {
            f"{row['SetName']} ({row['RecordCount']} records; ID {row['ID']})": row["ID"]
            for row in self.db.sets("Fabric")
        }
        working_list = "Current Fabric working list"
        fields = (Field("SavedSet", "choice", choices=(working_list, *sets), default=working_list),)
        window = self.dialog("Choose Fabric Selection", "Quilt Backs Fabric Selection")
        form = Form(window, fields, columns=1)
        form.pack(fill="x")
        self.watch_dialog(window, form)

        def apply():
            choice = validate_fields(fields, form.values())["SavedSet"]
            if choice == working_list:
                self.reset_back_fabric()
            else:
                set_id = sets[choice]
                self.back_fabric_state["filters"] = {field.name: "" for field in FILTER_FIELDS}
                self.back_fabric_state["selected_ids"] = self.db.set_members(set_id, "Fabric")
                self.back_fabric_state["selection_description"] = f"Selection set ID {set_id}"
            window.destroy()
            self.refresh_back_stock()

        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")
        self.button(actions, "Apply", apply)
        self.button(actions, "Cancel", window.destroy)

    def available_inventory(self):
        return [row for row in self.db.pieces(self.filters, self.selected_ids, self.sort)
                if row["Status"] == "Available"]

    def refresh_backs(self, prefer_id=None):
        selected = self.back_list.tree.selection()
        keep = (str(prefer_id),) if prefer_id is not None else selected
        state = self.back_state
        rows = self.db.quilt_backs(state["filters"], state["selected_ids"], state["sort"])
        self.back_list.fill(rows, "quilt backs", state["sort"], self.list_context(state))
        kept = tuple(item for item in keep if self.back_list.tree.exists(item))
        if kept:
            self.back_list.tree.selection_set(kept)
            self.back_list.tree.see(kept[0])
        self.on_back_select(force=True)

    def back_entry_values(self, warn=False):
        values = self.back_form.values()
        clean = {"back_name": values["BackName"]}
        for name, field in (
            ("quilt_width", "QuiltWidth"), ("quilt_length", "QuiltLength"),
            ("margin", "Margin"), ("side_margin", "SideMargin"), ("seam_allowance", "SeamAllowance"),
        ):
            if field in ("QuiltWidth", "QuiltLength"):
                clean[name] = measurement(values[field], field)
            else:
                clean[name] = nonnegative_measurement(values[field], field) if values[field] else 0
        if warn and (clean["margin"] > 10 * INCH or clean["side_margin"] > 10 * INCH):
            messagebox.showwarning(
                "Large Margin", "A top/bottom or side margin exceeds 10 inches.", parent=self.root,
            )
        return clean

    def generate_back_plans(self):
        selected = self.back_stock.tree.selection()
        values = self.back_entry_values(warn=True)
        if self.back_record is not None and self.back_record["Status"] != "Draft":
            raise FieldError("Conflict", "QuiltBackID")
        pieces = [self.db.get_piece(int(piece_id)) for piece_id in selected] if selected else self.back_available_inventory()
        self.back_layout_sources = {piece["ID"]: piece for piece in pieces}
        self.back_confirm_button.state(["disabled"])
        self.back_assembled_button.state(["disabled"])
        self.back_layouts = generate_layouts(
            pieces, values["quilt_width"], values["quilt_length"], values["margin"],
            values["seam_allowance"], self.back_palette, side_margin=values["side_margin"],
        )
        self.back_layout_values = values
        self.reset_plan_batch()
        self.refresh_plan_list()
        self.back_selected_layout = self.back_layouts[0] if self.back_layouts else None
        if self.back_layouts:
            self.back_candidates.tree.selection_set("1")
            self.back_status.configure(
                text=f"{len(self.back_layouts)} candidate plans. "
                     f"Best: {ratio_label(self.back_layouts[0].ratio_tier)}; "
                     f"{len(self.back_layouts[0].panels)} panels; "
                     f"{'grain consistent' if self.back_layouts[0].grain_consistent else 'grain differs'}."
            )
        else:
            self.back_status.configure(text=("Search stopped without finding a plan."
                                             if self.back_layouts.timed_out else
                                             "No feasible plan from the selected available rectangles."))
        if self.back_layouts.timed_out:
            self.back_status.configure(text=self.back_status.cget("text") + " Search stopped; other plans may exist.")
            messagebox.showwarning(
                "Quilt Back Search Stopped",
                "The search stopped after about five seconds. Other plans may exist, and the plans shown "
                "may not be the best available. Try highlighting fewer relevant fabric rectangles and "
                "generate plans again.",
                parent=self.root,
            )

    def on_back_candidate_select(self):
        selected = self.back_candidates.tree.selection()
        if len(selected) == 1:
            index = int(selected[0]) - 1
            if 0 <= index < len(self.back_layouts):
                self.back_selected_layout = self.back_layouts[index]
                return
        if self.back_layout_values is not None:
            self.back_selected_layout = None

    def set_back_palette(self):
        selected = self.back_stock.tree.selection()
        if len(selected) != 1:
            raise FieldError("OneRecord", "FabricPiece")
        piece = self.db.get_piece(int(selected[0]))
        initial = self.back_palette.get(piece["ID"], palette_suggestion(piece["Color"]))
        window = self.dialog("Set Sketch Color", "Quilt Backs")
        window.geometry("480x240")
        ttk.Label(
            window,
            text=f"{display_fabric_name(piece['FabricName'], piece['ID'])} — "
                 f"{piece['Color'] or '(no color recorded)'}",
            padding=10, wraplength=440,
        ).pack(anchor="w")
        color = tk.StringVar(master=window, value=initial)
        chooser = ttk.Combobox(
            window, textvariable=color, values=tuple(PALETTE), state="readonly",
        )
        chooser.pack(anchor="w", padx=10, pady=8)
        self.attach_help(chooser, "PaletteColor")
        self.button(window, "Apply", lambda: self.apply_back_palette(window, piece["ID"], color.get()))
        self.button(window, "Cancel", window.destroy)

    def apply_back_palette(self, window, piece_id, color):
        if color not in PALETTE:
            raise FieldError("Choice", "PaletteColor")
        self.back_palette[piece_id] = color
        window.destroy()

    def preview_back(self):
        plan_ids = []
        position = 0
        if self.back_layout_values is not None:
            displayed = list(self.back_candidates.tree.get_children())
            highlighted = set(self.back_candidates.tree.selection())
            plan_ids = [int(item) for item in displayed if item in highlighted] if len(highlighted) > 1 \
                else [int(item) for item in displayed]
            if not plan_ids:
                raise FieldError("NoHighlight", "QuiltBackPlan")
            if len(highlighted) == 1:
                position = plan_ids.index(int(next(iter(highlighted))))
            layout = self.back_layouts[plan_ids[position] - 1]
        else:
            layout = self.back_selected_layout
            if layout is None:
                raise FieldError("NoHighlight", "QuiltBackPlan")
        if self.back_layout_values is None:
            sources = self.saved_back_sources(self.back_record)
        else:
            sources = self.back_layout_sources
        window = self.dialog("Quilt Back Sketch", "Quilt Backs")
        window.geometry("1000x700")
        ttk.Label(window, text="Labels: panel number", padding=(8, 4)).pack(anchor="w")
        actions = ttk.Frame(window)
        actions.pack(side="bottom", fill="x", padx=12, pady=4)
        content = ttk.Frame(window)
        content.pack(fill="both", expand=True, padx=12, pady=4)
        content.columnconfigure(0, weight=3, uniform="preview")
        content.columnconfigure(1, weight=2, uniform="preview")
        content.rowconfigure(0, weight=1)
        canvas = tk.Canvas(content, background="white", highlightthickness=0)
        canvas.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.attach_help(canvas, "ScreenHelp")

        def draw(event=None):
            canvas.delete("all")
            scale = min(max(1, canvas.winfo_width() - 40) / layout.target_width,
                        max(1, canvas.winfo_height() - 40) / layout.target_length)
            rectangles = []
            for panel in layout.panels:
                x, y = 20 + panel.x * scale, 20 + panel.y * scale
                width, height = panel.finished_width * scale, panel.finished_length * scale
                canvas.create_rectangle(
                    x, y, x + width, y + height,
                    fill=PALETTE.get(panel.palette_color, PALETTE["Gray"]), outline="",
                )
                rectangles.append((panel, x, y, width, height))
            for _, x, y, width, height in rectangles:
                canvas.create_rectangle(x, y, x + width, y + height, outline="black", width=4)
                canvas.create_rectangle(x, y, x + width, y + height, outline="white", width=2)
            for panel, x, y, width, height in rectangles:
                text = canvas.create_text(x + width / 2, y + height / 2, text=f"Part {panel.number}",
                                          fill="black", font=("TkDefaultFont", 11, "bold"))
                left, top, right, bottom = canvas.bbox(text)
                badge = canvas.create_rectangle(left - 3, top - 2, right + 3, bottom + 2,
                                                fill="#fffde7", outline="black")
                canvas.tag_lower(badge, text)
                if panel.grain_axis == "x":
                    coords = (x + width * .3, y + height * .7, x + width * .7, y + height * .7)
                elif panel.grain_axis == "y":
                    coords = (x + width * .7, y + height * .3, x + width * .7, y + height * .7)
                else:
                    coords = None
                    text = canvas.create_text(x + width / 2, y + height * .72, text="Grain unknown")
                    left, top, right, bottom = canvas.bbox(text)
                    badge = canvas.create_rectangle(left - 2, top - 1, right + 2, bottom + 1,
                                                    fill="#fffde7", outline="black")
                    canvas.tag_lower(badge, text)
                if coords:
                    canvas.create_line(*coords, arrow=tk.LAST, fill="white", width=5)
                    canvas.create_line(*coords, arrow=tk.LAST, fill="black", width=2)

        canvas.bind("<Configure>", draw)
        side = ttk.Frame(content)
        side.grid(row=0, column=1, sticky="nsew")
        heading = ttk.Label(side, font=("TkDefaultFont", 11, "bold"))
        heading.pack(anchor="w")
        notice = ttk.Label(side, text="Estimated remnants: measure actual fabric before confirming cuts.")
        notice.pack(fill="x", pady=4)
        notice.bind("<Configure>", lambda event: notice.configure(wraplength=max(1, event.width)))
        legend_frame = ttk.Frame(side)
        legend_frame.pack(fill="both", expand=True)
        legend = tk.Text(legend_frame, wrap="word", width=30, takefocus=True)
        legend.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(legend_frame, orient="vertical", command=legend.yview)
        scroll.pack(side="right", fill="y")
        legend.configure(yscrollcommand=scroll.set)
        self.attach_help(legend, "ScreenHelp")
        def render():
            remnants = planned_remnants(layout, sources)
            heading.configure(text=f"Layout Plan {plan_ids[position] if plan_ids else 'Not saved'}")
            legend.configure(state="normal")
            legend.delete("1.0", "end")
            for panel in layout.panels:
                source = sources[panel.source_id]
                remaining = remnants[panel.source_id]
                remnant = (f"L {display_measurement(remaining[1])} × W {display_measurement(remaining[0])} in"
                           if remaining else "none")
                legend.insert(
                    "end", f"Part {panel.number}: {panel.palette_color} = "
                    f"{display_fabric_name(panel.source_name, panel.source_id)} "
                    f"({panel.source_color or 'no color recorded'}); grain {panel.grain_axis or 'unknown'}; "
                    f"Fabric L {display_measurement(source['UsableLength'])} × "
                    f"W {display_measurement(source['UsableWidth'])} in; Remnant {remnant}\n",
                )
            legend.configure(state="disabled")
            prior.state(["!disabled"] if position > 0 else ["disabled"])
            next_button.state(["!disabled"] if position + 1 < len(plan_ids) else ["disabled"])
            draw()

        def move(delta):
            nonlocal position, layout
            position += delta
            layout = self.back_layouts[plan_ids[position] - 1]
            render()

        prior = self.button(actions, "Prior", lambda: move(-1))
        next_button = self.button(actions, "Next", lambda: move(1))
        multiple = self.button(actions, "Multiple", lambda: self.show_multiple_back_plans(window, plan_ids))
        if not plan_ids:
            multiple.state(["disabled"])
        self.button(actions, "Print Plan", lambda: self.print_back_plan(layout))
        self.button(actions, "Close", window.destroy)
        render()

    @staticmethod
    def saved_back_sources(back):
        return {
            panel["FabricPieceID"]: {
                "UsableWidth": panel["SourceWidth"], "UsableLength": panel["SourceLength"],
            }
            for panel in back["Panels"]
        }

    def selected_back_plan(self):
        if self.back_layout_values is not None:
            selected = self.back_candidates.tree.selection()
            if len(selected) != 1:
                raise FieldError("OneRecord", "QuiltBackPlan")
            return self.back_layouts[int(selected[0]) - 1]
        if self.back_selected_layout is None:
            raise FieldError("NoHighlight", "QuiltBackPlan")
        return self.back_selected_layout

    def save_back_draft(self):
        layout = self.selected_back_plan()
        back_id = self.db.save_back_draft(
            **self.back_entry_values(), layout=layout,
            back_id=self.back_selected_id, original=self.back_record,
        )
        self.back_initial = self.back_form.values()
        self.refresh_backs(back_id)
        self.back_status.configure(text=f"Draft {back_id} saved. Inventory has not changed.")

    def allow_back_discard(self):
        return self.back_form.values() == self.back_initial or messagebox.askyesno(
            "Unsaved Changes", "Discard unsaved quilt back details?", parent=self.root,
        )

    def add_back(self):
        back_id = self.db.save_back_entry(**self.back_entry_values(warn=True))
        self.back_initial = self.back_form.values()
        self.refresh_backs(back_id)
        self.back_status.configure(text=f"Draft {back_id} added. Generate and save a layout before confirming cuts.")

    def require_back_draft(self):
        if self.back_selected_id is None or self.back_list.tree.selection() != (str(self.back_selected_id),):
            raise FieldError("OneRecord", "QuiltBack")
        if self.back_record["Status"] != "Draft":
            raise FieldError("Conflict", "QuiltBackID")
        return self.back_selected_id

    def update_back(self):
        back_id = self.require_back_draft()
        self.db.save_back_entry(
            **self.back_entry_values(warn=True), back_id=back_id, original=self.back_record,
        )
        self.back_initial = self.back_form.values()
        self.refresh_backs(back_id)
        self.back_status.configure(
            text=f"Draft {back_id} updated. Inventory has not changed."
                 + (" Generate and save a layout before confirming cuts." if not self.back_record["Panels"] else ""),
        )

    def delete_back(self):
        back_id = self.require_back_draft()
        if not self.allow_back_discard():
            return
        if messagebox.askyesno("Delete Quilt Back", f"Delete draft {back_id}? Fabric inventory is kept.",
                              parent=self.root):
            self.db.delete_back_draft(back_id, self.back_record)
            self.back_form.defaults()
            self.back_initial = self.back_form.values()
            self.refresh_backs()
            self.back_status.configure(text=f"Draft {back_id} deleted. Inventory has not changed.")

    def on_back_select(self, force=False):
        selected = self.back_list.tree.selection()
        if selected == self.back_selection and not force:
            return
        if not self.allow_back_discard():
            self.back_list.tree.selection_set(self.back_selection)
            return
        was_saved = self.back_selected_id is not None
        self.back_selection = selected
        self.back_selected_id = int(selected[0]) if len(selected) == 1 else None
        self.back_record = None
        self.back_update_button.state(["disabled"])
        self.back_delete_button.state(["disabled"])
        if self.back_selected_id is None:
            if was_saved:
                self.back_selected_layout = None
                self.back_layout_values = None
                self.back_layout_sources = {}
            self.back_confirm_button.state(["disabled"])
            self.back_assembled_button.state(["disabled"])
            return
        back = self.db.get_quilt_back(self.back_selected_id)
        self.back_record = back
        self.back_form.assign({
            field.name: back[field.name] if field.name == "BackName" else display_measurement(back[field.name])
            for field in SCREEN_FIELDS["Quilt Backs"]
        })
        self.back_initial = self.back_form.values()
        self.back_selected_layout = layout_from_record(back) if back["Panels"] else None
        self.back_layout_values = None
        self.back_layouts = []
        self.reset_plan_batch()
        self.back_candidates.fill([], "ranked layout plans", None)
        self.back_update_button.state(["!disabled"] if back["Status"] == "Draft" else ["disabled"])
        self.back_delete_button.state(["!disabled"] if back["Status"] == "Draft" else ["disabled"])
        self.back_confirm_button.state(
            ["!disabled"] if back["Status"] == "Draft" and back["Panels"] else ["disabled"])
        self.back_assembled_button.state(["!disabled"] if back["Status"] == "Cut" else ["disabled"])
        self.back_status.configure(
            text=f"Back {back['ID']}: {back['BackName']} — {back['Status']}"
                 f"{'; no saved layout' if not back['Panels'] else ''}; "
                 f"{display_back_measurement(back['BackWidth'])} × "
                 f"{display_back_measurement(back['BackLength'])} in. (~ rounded to 1/16 in)",
        )

    def open_back_cut(self):
        if self.back_selected_id is None:
            raise FieldError("OneRecord", "QuiltBack")
        back = self.db.get_quilt_back(self.back_selected_id)
        if (back["Status"] != "Draft" or not back["Panels"] or self.back_layout_values is not None
                or self.back_form.values() != self.back_initial):
            raise FieldError("Conflict", "QuiltBackID")
        sources = {}
        for panel in back["Panels"]:
            sources.setdefault(panel["FabricPieceID"], []).append(panel)
        remnants = planned_remnants(layout_from_record(back), self.saved_back_sources(back))
        fields = []
        for source_id in sources:
            remaining = remnants[source_id]
            fields.extend((
                Field(f"RemainingWidth{source_id}", "length", width=8,
                      default=display_measurement(remaining[0]) if remaining else ""),
                Field(f"RemainingLength{source_id}", "length", width=8,
                      default=display_measurement(remaining[1]) if remaining else ""),
            ))
        window = self.dialog("Record Actual Cuts and Remainders", "Quilt Backs")
        window.back_record = back
        window.geometry("760x420")
        actions = ttk.Frame(window)
        actions.pack(side="bottom", fill="x", padx=8, pady=4)
        scroller = ttk.Frame(window)
        scroller.pack(fill="both", expand=True)
        scroll_canvas = tk.Canvas(scroller, highlightthickness=0)
        scroll_canvas.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(scroller, orient="vertical", command=scroll_canvas.yview)
        scrollbar.pack(side="right", fill="y")
        scroll_canvas.configure(yscrollcommand=scrollbar.set)
        content = ttk.Frame(scroll_canvas)
        content_window = scroll_canvas.create_window(0, 0, window=content, anchor="nw")
        content.bind("<Configure>", lambda _: scroll_canvas.configure(scrollregion=scroll_canvas.bbox("all")))
        scroll_canvas.bind("<Configure>", lambda event: scroll_canvas.itemconfigure(
            content_window, width=event.width))
        ttk.Label(
            content, text="Defaults are estimated from exact planned cuts, not measured fabric. "
                         "Measure and verify each remnant before confirming; edit both dimensions as needed "
                         "or leave both blank if the source was consumed. "
                         "~ marks values rounded to 1/16 in; cut sizes round up. "
                         "The plan uses exact sizes and positions: verify rounded cuts fit without "
                         "overlap and check allocations before cutting.",
            wraplength=700, padding=8,
        ).pack(anchor="w")
        for source_id, panels in sources.items():
            panel = panels[0]
            planned = ", ".join(
                f"Part {item['PanelNumber']}: {display_fractional_measurement(item['CutWidth'], round_up=True)} × "
                f"{display_fractional_measurement(item['CutLength'], round_up=True)} in"
                for item in panels
            )
            ttk.Label(
                content,
                text=f"Source {display_fabric_name(panel['FabricName'], source_id)} "
                     f"({panel['InventoryColor'] or 'no color recorded'}), "
                     f"{display_back_measurement(panel['SourceWidth'])} × "
                     f"{display_back_measurement(panel['SourceLength'])} in. Planned cuts (~ rounded up): {planned}",
                padding=(8, 4), wraplength=700,
            ).pack(anchor="w")
        help_names = {field.name: ("RemainingWidth" if field.name.startswith("RemainingWidth")
                                   else "RemainingLength") for field in fields}
        form = Form(content, tuple(fields), columns=2, help_names=help_names)
        form.pack(fill="x")
        for source_id in sources:
            for dimension in ("Width", "Length"):
                form.labels[f"Remaining{dimension}{source_id}"].configure(
                    text=f"Remaining {dimension} {source_id} (in)")

        def reveal_focused(event):
            widget = event.widget
            top = widget.winfo_rooty() - content.winfo_rooty()
            bottom = top + widget.winfo_height()
            view_top = scroll_canvas.canvasy(0)
            view_bottom = view_top + scroll_canvas.winfo_height()
            if top < view_top:
                scroll_canvas.yview_moveto(top / max(1, content.winfo_height()))
            elif bottom > view_bottom:
                scroll_canvas.yview_moveto((bottom - scroll_canvas.winfo_height()) / max(1, content.winfo_height()))

        for widget in form.widgets.values():
            widget.bind("<FocusIn>", reveal_focused, add="+")
        self.watch_dialog(window, form)
        self.button(actions, "Confirm Cuts", lambda: self.commit_back_cut(window, form, sources))
        self.button(actions, "Cancel", window.destroy)

    def commit_back_cut(self, window, form, sources):
        values = form.values()
        remnants = {}
        for source_id in sources:
            width = values[f"RemainingWidth{source_id}"]
            length = values[f"RemainingLength{source_id}"]
            remnants[source_id] = None if not width and not length else (width, length)
        if not messagebox.askyesno(
                "Verify Remainders", "Have you measured and verified the remaining dimensions for every source? "
                "Estimated defaults may not match the actual fabric.", parent=window):
            return
        back = self.db.confirm_back_cut(window.back_record["ID"], remnants, original=window.back_record)
        window.destroy()
        self.refresh_back_stock()
        self.refresh_backs(back["ID"])
        self.back_status.configure(
            text=f"Back {back['ID']} cuts recorded. Sources were retired; entered remnants were added."
        )

    def mark_back_assembled(self):
        if self.back_selected_id is None:
            raise FieldError("OneRecord", "QuiltBack")
        back = self.db.mark_quilt_back_assembled(self.back_selected_id)
        self.refresh_backs(back["ID"])

    def print_back_plan(self, preview_layout=None):
        chosen = preview_layout if preview_layout is not None else self.selected_back_plan()
        if self.back_layout_values is not None:
            layout = chosen
            title = self.back_layout_values["back_name"] or "Quilt Back Draft"
            quilt_width = self.back_layout_values["quilt_width"]
            quilt_length = self.back_layout_values["quilt_length"]
        elif self.back_selected_id is not None:
            back = self.db.get_quilt_back(self.back_selected_id)
            if not back["Panels"]:
                raise FieldError("NoHighlight", "QuiltBackPlan")
            layout = layout_from_record(back)
            title = back["BackName"]
            quilt_width, quilt_length = back["QuiltWidth"], back["QuiltLength"]
        else:
            layout = chosen
            values = self.back_form.values()
            title = values["BackName"] or "Quilt Back Draft"
            quilt_width = measurement(values["QuiltWidth"], "QuiltWidth")
            quilt_length = measurement(values["QuiltLength"], "QuiltLength")
        destination = filedialog.asksaveasfilename(
            parent=self.root, title="Save Quilt Back Plan", confirmoverwrite=True,
            defaultextension=".html", initialfile="QuiltBackPlan.html",
            filetypes=(("HTML plan", "*.html"),),
        )
        if not destination:
            return
        assembly_order = (
            "single panel; no seams" if layout.direction == "single"
            else "left to right" if layout.direction == "vertical"
            else "top to bottom"
        )
        report = (
            '<!doctype html><html><head><meta charset="utf-8"><title>' + escape(title)
            + "</title><style>body{font-family:sans-serif}table{border-collapse:collapse}"
            "th,td{border:1px solid #888;padding:6px;text-align:left}"
            "@media print{button{display:none}}</style></head><body>"
            f"<h1>{escape(title)}</h1><p>Quilt: {display_fractional_measurement(quilt_width)} × "
            f"{display_fractional_measurement(quilt_length)} in. Back target: "
            f"{display_fractional_measurement(layout.target_width)} × "
            f"{display_fractional_measurement(layout.target_length)} in. Uniform seam allowance: "
            f"{display_fractional_measurement(layout.seam_allowance)} in.</p>"
            "<p>~ marks values rounded to 1/16 in; cut sizes round up. "
            "The layout uses exact sizes and positions: verify rounded cuts fit without overlap "
            "and check allocations before cutting.</p>"
            f"<p>Assembly order: {assembly_order}. "
            "Join adjacent edges using the stated uniform seam allowance.</p>"
            "<p>Labels: panel number</p>"
            f"{layout_svg(layout)}{escaped_legend(layout)}"
            '<button onclick="window.print()">Print</button>'
            '<script>window.addEventListener("load",()=>window.print());</script></body></html>'
        )
        path = Path(destination).resolve()
        with path.open("w", encoding="utf-8") as output:
            output.write(report)
        if not webbrowser.open(path.as_uri()):
            raise FieldError("Database", "Print", detail=f"No browser opened. Open {path} manually and choose Print.")

    def allow_error_discard(self):
        return self.error_form.values() == self.error_initial or messagebox.askyesno(
            "Unsaved Changes", "Discard unsaved error-message details?",
            parent=self.root.grab_current() or self.root,
        )

    def clear_error(self):
        self.error_id = None
        self.error_id_value.set("")
        self.error_selection = ()
        self.error_list.tree.selection_remove(self.error_list.tree.selection())
        self.error_form.defaults()
        self.error_initial = self.error_form.values()
        self.error_details.configure(text="New error message")
        self.error_update.state(["disabled"])
        self.error_delete.state(["disabled"])

    def clear_error_entry(self):
        if self.allow_error_discard():
            self.clear_error()

    def on_error_select(self):
        selected = self.error_list.tree.selection()
        if selected == self.error_selection:
            return
        if not self.allow_error_discard():
            self.error_list.tree.selection_set(self.error_selection)
            return
        if len(selected) != 1:
            self.clear_error()
            self.error_list.tree.selection_set(selected)
            self.error_selection = selected
            return
        row = self.db.get_error(int(selected[0]))
        self.error_id = row["ID"]
        self.error_id_value.set(str(self.error_id))
        self.error_selection = selected
        self.error_form.assign({field.name: row[field.name] for field in ERROR_FIELDS})
        self.error_initial = self.error_form.values()
        self.error_details.configure(text="")
        self.error_update.state(["!disabled"])
        self.error_delete.state(["!disabled"])

    def refresh_errors(self, prefer_id=None):
        self.error_rows = self.db.error_rows(
            self.error_filters, self.error_selected_ids, self.error_sort,
        )
        context = f"; {self.error_selection_description}" if self.error_selection_description else ""
        filters = [f"{caption(name)}={value}" for name, value in self.error_filters.items() if value]
        if filters:
            context += "; Filter: " + ", ".join(filters)
        self.clear_error()
        self.error_list.fill(self.error_rows, "error messages", self.error_sort, context)
        if prefer_id is not None and self.error_list.tree.exists(str(prefer_id)):
            self.error_list.tree.selection_set(str(prefer_id))
            self.error_list.tree.see(str(prefer_id))
            self.on_error_select()
        elif prefer_id is not None:
            self.error_details.configure(text=f"Saved message {prefer_id} (outside the current working selection)")

    def refresh_error_view(self):
        if self.allow_error_discard():
            self.refresh_errors()

    def add_error(self):
        message_id = self.db.save_error(self.error_form.values())
        self.refresh_errors(message_id)

    def require_error(self):
        if self.error_id is None or self.error_list.tree.selection() != (str(self.error_id),):
            raise FieldError("OneRecord", "ErrorMessage")
        return self.error_id

    def update_error(self):
        message_id = self.require_error()
        self.db.save_error(self.error_form.values(), message_id, self.error_initial)
        self.refresh_errors(message_id)

    def delete_error(self):
        message_id = self.require_error()
        if not self.allow_error_discard():
            return
        if messagebox.askyesno("Delete Error Message",
                              f"Delete reference message {message_id}? Runtime error dialogs are unchanged.",
                              parent=self.root):
            self.db.delete_error(message_id, self.error_initial)
            self.refresh_errors()

    def select_errors(self):
        ids = [int(item) for item in self.error_list.tree.selection()]
        if not ids:
            raise FieldError("NoHighlight", "ErrorMessage")
        if self.allow_error_discard():
            self.error_selected_ids = ids
            self.error_selection_description = "Highlighted-record restriction"
            self.refresh_errors()

    def reset_errors(self):
        if self.allow_error_discard():
            self.error_filters = {field.name: "" for field in ERROR_FILTER_FIELDS}
            self.error_selected_ids = None
            self.error_selection_description = ""
            self.refresh_errors()

    def print_errors(self):
        destination = filedialog.asksaveasfilename(
            parent=self.root, title="Save Error Message Print Report", confirmoverwrite=True,
            defaultextension=".html",
            initialfile="ErrorMessages.html", filetypes=(("HTML report", "*.html"),),
        )
        if not destination:
            return
        # Snapshot displayed values, not a fresh database query or just the highlights.
        rows = "".join(
            "<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in self.error_list.tree.item(item, "values"))
            + "</tr>" for item in self.error_list.tree.get_children()
        )
        headings = "".join(f"<th>{escape(caption(name))}</th>" for name in ERROR_COLUMNS)
        report = (
            '<!doctype html><html><head><meta charset="utf-8"><title>Error Messages</title>'
            "<style>body{font-family:sans-serif}table{border-collapse:collapse;width:100%}"
            "th,td{border:1px solid #888;padding:6px;text-align:left;vertical-align:top}"
            "td{white-space:pre-wrap;overflow-wrap:anywhere}thead{display:table-header-group}"
            "@media print{button{display:none}}</style></head><body>"
            '<h1>Error Messages</h1><p>' + escape(self.error_list.heading.cget("text"))
            + '</p><button onclick="window.print()">Print</button>'
            f"<table><thead><tr>{headings}</tr></thead><tbody>{rows}</tbody></table>"
            '<script>window.addEventListener("load",()=>window.print());</script></body></html>'
        )
        path = Path(destination).resolve()
        with path.open("w", encoding="utf-8") as output:
            output.write(report)
        if not webbrowser.open(path.as_uri()):
            raise FieldError("Database", "Print",
                             detail=f"No browser opened. Open {path} manually and choose Print.")

    def open_sort(self, screen=None, state=None, refresh=None):
        screen = screen or self.current
        if screen in ("DropDown", "HelpText", "History", "Quilt Backs"):
            state = self.working_list_state(screen, state)
            columns = {
                "DropDown": DROPDOWN_COLUMNS,
                "HelpText": HELP_COLUMNS,
                "History": HISTORY_COLUMNS,
                "Quilt Backs": BACK_COLUMNS,
            }[screen]
            sort_key = {"DropDown": "DropDownSort", "HelpText": "HelpTextSort",
                        "History": "HistorySort", "Quilt Backs": "QuiltBackSort"}[screen]
            if screen == "DropDown" and self.dropdown_key() == ALL_DROPDOWN_SCOPE:
                sort_key = "DropDownAllSort"
            order = self.working_list_sort(screen, state)
            title = f"Sort {screen}"
            window = self.dialog(title, f"{screen} Sort")
            fields = []
            for index in range(1, len(columns) + 1):
                fields.extend((
                    Field(f"SortField{index}", "choice", choices=("", *map(caption, columns))),
                    Field(f"Direction{index}", "choice", choices=("asc", "desc"), default="asc"),
                ))
            form = Form(window, fields)
            form.pack(fill="both", expand=True)
            lookup = {caption(name): name for name in columns}
            for index, (name, direction) in enumerate(order, 1):
                form.variables[f"SortField{index}"].set(caption(name))
                form.variables[f"Direction{index}"].set(direction)
            self.watch_dialog(window, form)
            actions = ttk.Frame(window, padding=8)
            actions.pack(fill="x")

            def apply_working_sort():
                values = validate_fields(fields, form.values())
                requested = [
                    (lookup[values[f"SortField{index}"]], values[f"Direction{index}"])
                    for index in range(1, len(columns) + 1) if values[f"SortField{index}"]
                ]
                order = normalize_sort(requested, columns)
                if self.allow_working_list_change(screen):
                    self.db.save_sort(order, sort_key)
                    state["sort"] = order
                    window.destroy()
                    (refresh or {"DropDown": self.refresh_dropdowns,
                                 "HelpText": self.refresh_help}[screen])()

            self.button(actions, "Apply", apply_working_sort)
            self.button(actions, "Clear Fields", form.defaults)
            self.button(actions, "Cancel", window.destroy)
            return
        errors = screen == "ErrorMessage"
        columns = ERROR_COLUMNS if errors else SORT_FIELDS
        window = self.dialog("Sort Error Messages" if errors else "Sort Fabric Inventory",
                             "Error Sort" if errors else "Sort")
        fields = []
        for index in range(1, len(columns) + 1):
            fields.extend((
                Field(f"SortField{index}", "choice", choices=("", *map(caption, columns))),
                Field(f"Direction{index}", "choice", choices=("asc", "desc"), default="asc"),
            ))
        form = Form(window, fields)
        form.pack(fill="both", expand=True)
        lookup = {caption(name): name for name in columns}
        for index, (name, direction) in enumerate(
                (state["sort"] or self.sort) if state is not None else self.error_sort if errors else self.sort, 1):
            form.variables[f"SortField{index}"].set(caption(name))
            form.variables[f"Direction{index}"].set(direction)
        self.watch_dialog(window, form)

        def apply():
            values = validate_fields(fields, form.values())
            requested = [
                (lookup[values[f"SortField{index}"]], values[f"Direction{index}"])
                for index in range(1, len(columns) + 1) if values[f"SortField{index}"]
            ]
            order = normalize_sort(requested, columns)
            if state is not None or (self.allow_error_discard if errors else self.allow_discard)():
                if state is not None:
                    state["sort"] = order
                elif errors:
                    self.db.save_sort(order, "ErrorMessageSort")
                    self.error_sort = order
                else:
                    self.db.save_sort(order, "FabricInventorySort")
                    self.sort = order
                window.destroy()
                (refresh or (self.refresh_errors if errors else self.refresh))()

        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")
        self.button(actions, "Apply", apply)
        self.button(actions, "Clear Fields", form.defaults)
        self.button(actions, "Cancel", window.destroy)

    def open_sets(self, screen=None, state=None, scope=None, refresh=None, rows=None):
        screen = screen or self.current
        if screen in ("DropDown", "HelpText", "History", "Quilt Backs"):
            state = self.working_list_state(screen, state)
            refresh = refresh or {"DropDown": self.refresh_dropdowns,
                                  "HelpText": self.refresh_help}.get(screen)
            if screen == "DropDown":
                scope = scope or self.dropdown_key()
                list_rows = rows or (lambda: self.db.dropdown_rows(
                    scope[1], state["filters"], state["selected_ids"], state["sort"],
                    scope[0], include_inactive=True,
                ))
            elif screen == "HelpText":
                scope = None
                list_rows = rows or (lambda: self.db.help_rows(
                    state["filters"], state["selected_ids"], state["sort"],
                ))
            elif screen == "Quilt Backs":
                scope = None
                list_rows = rows or (lambda: self.db.quilt_backs(
                    state["filters"], state["selected_ids"], state["sort"],
                ))
            else:
                scope = str(scope)
                list_rows = rows
            choices = {
                f"{row['SetName']} ({row['RecordCount']} records; ID {row['ID']})": row["ID"]
                for row in self.db.sets(screen, scope)
            }
            title = f"{screen} Selection Sets"
            window = self.dialog(title, f"{screen} Set")
            fields = (Field("SavedSet", "choice", choices=("", *choices)), Field("SetName"))
            form = Form(window, fields, columns=1)
            form.pack(fill="x")
            self.watch_dialog(window, form)
            ttk.Label(window, text=f"{len(list_rows())} records in the current working list. "
                      "Save Current saves all of them.", padding=8).pack(anchor="w")
            actions = ttk.Frame(window, padding=8)
            actions.pack(fill="x")

            def chosen():
                values = validate_fields(fields, form.values())
                if not values["SavedSet"]:
                    raise FieldError("Required", "SavedSet")
                return choices[values["SavedSet"]]

            def save_working_set():
                self.db.save_set(form.values()["SetName"], [row["ID"] for row in list_rows()],
                                 screen, scope)
                window.destroy()

            def apply_working_set():
                set_id = chosen()
                ids = self.db.set_members(set_id, screen, scope)
                if self.allow_working_list_change(screen):
                    state["filters"] = {field.name: "" for field in self.working_list_fields(screen)}
                    state["selected_ids"] = ids
                    state["selection_description"] = f"Selection set ID {set_id}"
                    window.destroy()
                    refresh()

            def delete_working_set():
                set_id = chosen()
                if messagebox.askyesno("Delete Selection Set", "Delete this set? Source records are kept.",
                                       parent=window):
                    self.db.delete_set(set_id, screen, scope)
                    window.destroy()

            self.button(actions, "Save Current", save_working_set)
            self.button(actions, "Apply Saved", apply_working_set)
            self.button(actions, "Delete Saved", delete_working_set)
            self.button(actions, "Cancel", window.destroy)
            return
        errors = screen == "ErrorMessage"
        window = self.dialog("Error Message Sets" if errors else "Set Selection",
                             "Error Set" if errors else "Set Selection")
        list_rows = rows or (lambda: self.error_rows if errors else self.rows)
        choices = {f"{row['SetName']} ({row['RecordCount']} records; ID {row['ID']})": row["ID"]
                   for row in self.db.sets(screen)}
        fields = (Field("SavedSet", "choice", choices=("", *choices)), Field("SetName"))
        form = Form(window, fields, columns=1)
        form.pack(fill="x")
        self.watch_dialog(window, form)
        ttk.Label(window, text=f"{len(list_rows())} records in the current working list. "
                  "Save Current saves all of them.", padding=8).pack(anchor="w")

        def chosen():
            values = validate_fields(fields, form.values())
            if not values["SavedSet"]:
                raise FieldError("Required", "SavedSet")
            return choices[values["SavedSet"]]

        def save():
            self.db.save_set(form.values()["SetName"], [row["ID"] for row in list_rows()], screen)
            window.destroy()
            if state is None:
                (self.error_details if errors else self.status).configure(text="Saved selection set.")

        def apply():
            set_id = chosen()
            ids = self.db.set_members(set_id, screen)
            if state is not None or (self.allow_error_discard if errors else self.allow_discard)():
                if state is not None:
                    state["filters"] = {field.name: "" for field in FILTER_FIELDS}
                    state["selected_ids"] = ids
                    state["selection_description"] = f"Selection set ID {set_id}"
                elif errors:
                    self.error_filters = {field.name: "" for field in ERROR_FILTER_FIELDS}
                    self.error_selected_ids = ids
                    self.error_selection_description = f"Selection set ID {set_id}"
                else:
                    self.filters = {field.name: "" for field in FILTER_FIELDS}
                    self.selected_ids = ids
                    self.selection_description = f"Selection set ID {set_id}"
                window.destroy()
                (refresh or (self.refresh_errors if errors else self.refresh))()

        def delete():
            set_id = chosen()
            if messagebox.askyesno("Delete Selection Set", "Delete this set? Source records are kept.",
                                   parent=window):
                self.db.delete_set(set_id, screen)
                window.destroy()
                if state is None:
                    (self.error_details if errors else self.status).configure(
                        text="Deleted selection set. The current working list is unchanged.")

        actions = ttk.Frame(window, padding=8)
        actions.pack(fill="x")
        self.button(actions, "Save Current", save)
        self.button(actions, "Apply Saved", apply)
        self.button(actions, "Delete Saved", delete)
        self.button(actions, "Cancel", window.destroy)

    def open_history(self):
        if self.piece_id is None:
            raise FieldError("OneRecord", "Fabric Inventory")
        piece_id = self.piece_id
        piece = self.db.get_piece(piece_id)
        window = self.dialog(
            f"{display_fabric_name(piece['FabricName'], piece_id)} - History", "History",
        )
        window.geometry("950x600")
        state = self.new_list_state(self.db.load_sort("HistorySort"), HISTORY_FILTER_FIELDS)
        rows = []

        def refresh_history():
            nonlocal rows
            keep = listing.tree.selection()
            rows = self.db.history(
                piece_id, state["filters"], state["selected_ids"], state["sort"],
            )
            listing.fill(rows, "history records", state["sort"], self.list_context(state))
            visible = set(listing.tree.get_children())
            kept = tuple(item for item in keep if item in visible)
            if kept:
                listing.tree.selection_set(kept)
                listing.tree.see(kept[0])
            else:
                text.configure(state="normal")
                text.delete("1.0", "end")
                text.configure(state="disabled")

        identity = ttk.Label(window, text=f"Fabric ID: {piece_id}   Fabric Name: {piece['FabricName']}   "
                             f"Color: {piece['Color'] or ''}", padding=(8, 4), justify="left")
        identity.pack(fill="x")
        identity.bind("<Configure>", lambda event: identity.configure(wraplength=max(1, event.width - 16)))
        tools = ttk.Frame(window, padding=(8, 0))
        tools.pack(fill="x")
        self.add_working_list_tools(
            tools, "History", state, piece_id, refresh_history, lambda: rows,
        )
        listing = RecordList(window, ("ID", "Action", "DateCreated"))
        state["tree"] = listing.tree
        listing.pack(fill="both", expand=True)
        text = tk.Text(window, height=14, wrap="word", state="disabled")
        text.pack(fill="both", expand=True, padx=8, pady=8)
        scroll = ttk.Scrollbar(text, orient="vertical", command=text.yview)
        scroll.pack(side="right", fill="y")
        text.configure(yscrollcommand=scroll.set)
        self.attach_help(text, "HistoryValues")
        refresh_history()

        def show():
            selected = listing.tree.selection()
            if len(selected) != 1:
                return
            row = next(row for row in rows if row["ID"] == int(selected[0]))
            lines = ["~ marks values rounded to 1/16 in."]
            for key, label in (("BeforeValues", "Before"), ("AfterValues", "After")):
                snapshot = json.loads(row[key]) if row[key] is not None else None
                lines.append(label + ":")
                if snapshot is None:
                    lines.append("  (new piece)")
                else:
                    for name, value in snapshot.items():
                        if name in ("UsableWidth", "UsableLength"):
                            value = display_fractional_measurement(value) + " in"
                        elif name in ("DateCreated", "DateModified"):
                            value = display_timestamp(value)
                        elif name == "FabricName":
                            value = display_fabric_name(value, piece_id)
                        lines.append(f"  {caption(name)}: {value}")
            text.configure(state="normal")
            text.delete("1.0", "end")
            text.insert("1.0", "\n".join(lines))
            text.configure(state="disabled")

        listing.tree.bind("<<TreeviewSelect>>", self.command(show))
        self.button(window, "Close", window.destroy)

    def backup(self):
        if self.dirty() and not messagebox.askokcancel(
                "Backup Database", "The backup includes saved records only. Continue?", parent=self.root):
            return
        destination = filedialog.asksaveasfilename(
            parent=self.root, title="Save Database Backup (new file only)", defaultextension=".db",
            initialfile=f"QuiltingInventory_Backup_{datetime.now():%Y%m%d_%H%M%S}.db",
            filetypes=(("SQLite database", "*.db"),),
        )
        if destination:
            result = self.db.backup(destination)
            messagebox.showinfo("Backup Complete", f"Verified backup saved to:\n{result}", parent=self.root)

    def restore(self):
        source = filedialog.askopenfilename(
            parent=self.root, title="Choose a Quilting Tools Backup",
            filetypes=(("SQLite database", "*.db"), ("All files", "*")),
        )
        if not source:
            return
        destination = filedialog.asksaveasfilename(
            parent=self.root, title="Restore to a New Database (existing files are never replaced)",
            defaultextension=".db", initialfile="QuiltingInventory_Restored.db",
        )
        if destination:
            result = Database.restore_to_new(source, destination)
            messagebox.showinfo(
                "Restore Complete",
                f"Verified database created at:\n{result}\n\nThe current database has not changed. "
                f'Close this application, then run:\npython QuiltingTools.py --database "{result}"',
                parent=self.root,
            )

    def show_help(self, screen, name):
        _, full = self.help_pair(screen, name)
        try:
            record = self.db.help_record(screen, name)
        except MissingHelp:
            record = None
        window = self.dialog(f"{screen} - {caption(name)}", "Screen Help")
        window.geometry("800x520")
        hover_frame = ttk.Frame(window, padding=(12, 4))
        ttk.Label(hover_frame, text="Hover Text").pack(anchor="w")
        hover_content = ttk.Frame(hover_frame)
        hover_content.pack(fill="x")
        hover = tk.Text(hover_content, height=3, wrap="word")
        hover.pack(side="left", fill="x", expand=True)
        hover_scroll = ttk.Scrollbar(hover_content, orient="vertical", command=hover.yview)
        hover_scroll.pack(side="right", fill="y")
        hover.configure(yscrollcommand=hover_scroll.set)
        self.attach_help(hover, "HoverText")
        rich_enabled = tk.BooleanVar(window, value=bool(record and record["RichText"]))
        rich_check = ttk.Checkbutton(window, text="Rich Text", variable=rich_enabled)
        self.attach_help(rich_check, "RichText")
        full_label = ttk.Label(window, text="Full Text", padding=(12, 0))
        actions = ttk.Frame(window, padding=8)
        actions.pack(side="bottom", fill="x")
        full_content = ttk.Frame(window)
        full_content.pack(fill="both", expand=True)
        text = tk.Text(window, wrap="word", padx=12, pady=12)
        scroll = ttk.Scrollbar(full_content, orient="vertical", command=text.yview)
        scroll.pack(side="right", fill="y")
        text.pack(in_=full_content, side="left", fill="both", expand=True)
        text.configure(yscrollcommand=scroll.set)
        set_content(text, full, rich_enabled.get())
        text.configure(state="disabled")
        self.attach_help(text, "HelpContent")
        editing = False
        initial_full = full

        def contents(widget):
            return widget.get("1.0", "end-1c")

        def dirty():
            if not editing:
                return False
            current_full = rich_html(text) if rich_enabled.get() else contents(text)
            return (contents(hover) != record["HoverText"] or current_full != initial_full
                    or rich_enabled.get() != bool(record["RichText"]))

        def discard():
            return not dirty() or messagebox.askyesno(
                "Unsaved Changes", "Discard unsaved help changes?", parent=window)

        def close():
            if discard():
                window.destroy()

        def edit():
            nonlocal editing, initial_full
            editing = True
            hover.delete("1.0", "end")
            hover.insert("1.0", record["HoverText"])
            set_content(text, record["FullText"], rich_enabled.get())
            initial_full = rich_html(text) if rich_enabled.get() else contents(text)
            text.configure(state="normal")
            hover_frame.pack(fill="x", before=full_content)
            rich_check.pack(anchor="w", padx=12, before=full_content)
            full_label.pack(anchor="w", before=full_content)
            edit_button.state(["disabled"])
            save_button.state(["!disabled"])
            cancel_button.state(["!disabled"])
            text.focus_set()

        def show_read_only():
            nonlocal editing, record
            record = self.db.help_record(screen, name)
            full = self.db.help_pair(screen, name)[1]
            rich_enabled.set(bool(record["RichText"]))
            editing = False
            hover_frame.pack_forget()
            rich_check.pack_forget()
            full_label.pack_forget()
            set_content(text, full, rich_enabled.get())
            text.configure(state="disabled")
            edit_button.state(["!disabled"])
            save_button.state(["disabled"])
            cancel_button.state(["disabled"])

        def pasted_rich_text():
            rich_enabled.set(True)

        def save():
            values = {field.name: record[field.name] for field in HELP_FIELDS}
            values.update(
                HoverText=contents(hover),
                FullText=rich_html(text) if rich_enabled.get() else contents(text),
                RichText="True" if rich_enabled.get() else "False",
            )
            self.db.save_help(record["ID"], values, record)
            show_read_only()

        def cancel():
            if discard():
                show_read_only()

        edit_button = self.button(actions, "Edit", edit)
        save_button = self.button(actions, "Save", save)
        cancel_button = self.button(actions, "Cancel", cancel)
        self.button(actions, "Close", close)
        bind_rich_paste(text, pasted_rich_text, rich_enabled.get)
        edit_button.state(["disabled"] if record is None else ["!disabled"])
        save_button.state(["disabled"])
        cancel_button.state(["disabled"])
        self.dialog_dirty[window] = dirty
        window.protocol("WM_DELETE_WINDOW", self.command(close))
        window.bind("<Escape>", lambda event: self.command(close)())

    def screen_help(self, parent=None):
        parent = parent or self.root.grab_current() or self.root
        self.show_help(self.context(parent), "ScreenHelp")

    def close(self):
        if self.allow_navigation():
            self.root.destroy()
