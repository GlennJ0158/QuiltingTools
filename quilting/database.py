"""SQLite persistence. Draft planning must never change physical inventory."""

import json
import os
import sqlite3
import tempfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

from shapely import affinity
from shapely.geometry import Polygon

from .backs import MAX_PANELS, MINIMUM_PART, PALETTE
from .blocks import (BLOCK_COLUMNS, BLOCK_FILTER_FIELDS, PART_FIELDS, SKETCH_TRAY_GAP, circular_design, custom_triangle,
                     custom_triangle_vertices, fit_linear_polygon, gap_part, parallelogram_vertices,
                     parse_block, parse_part, placed_shape, placement_fits, rectangle_vertices, rectangular_part,
                     quadrilateral_vertices,
                     validate_layout)
from .block_templates import BLOCK_TEMPLATES, build_block_template
from .block_exchange import encode_template, validate_exchange
from .quilt_planner import plan_quilt
from .quilt_layout import MAX_LAYOUT_BLOCKS, generate_layouts
from .helptext import (
    BACK_COLUMNS, BACK_FILTER_FIELDS, BUTTON_HELP, SCREEN_HELP, DROPDOWN_COLUMNS, DROPDOWN_FILTER_FIELDS,
    HELP_COLUMNS, HELP_FIELDS, HELP_FILTER_FIELDS,
    HISTORY_COLUMNS, HISTORY_FILTER_FIELDS, SYSTEM_DROPDOWNS, DROPDOWN_LIST_FIELDS,
    PROTECTED_LIST_HELP, DYNAMIC_LIST_HELP, default_help,
)
from .errors import (
    BLOCK_CONFLICT_MESSAGES, ERROR_COLUMNS, ERROR_FIELDS, ERROR_FILTER_FIELDS, OLD_CONFLICT_REFERENCE,
    STARTUP_MESSAGES, TROUBLESHOOTING,
)
from .model import (
    ADD_ITEM, DEFAULT_SORT, DROPDOWN_FIELDS, FABRIC_FIELDS, FABRIC_NAMES, FILTER_FIELDS, MESSAGES,
    MAX_INCHES, SORT_FIELDS, UNITS_PER_INCH, Field, FieldError, caption, display_measurement, measurement,
    modified_date_boundary, normalize_sort, validate_fields,
)

APPLICATION_ID = 0x5155494C
SCHEMA_VERSION = 25


class MissingHelp(FieldError):
    def __init__(self, screen, name):
        super().__init__("DatabaseFormat", "HelpText", detail=f"Missing help for {screen}/{name}.")


BLOCK_SCHEMA = """
CREATE TABLE QuiltBlock (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    ParentID INTEGER REFERENCES QuiltBlock(ID),
    BlockName TEXT NOT NULL CHECK(length(trim(BlockName)) BETWEEN 1 AND 120),
    Description TEXT NOT NULL CHECK(length(Description) <= 4000),
    FinishedWidth INTEGER NOT NULL CHECK(FinishedWidth > 0),
    FinishedLength INTEGER NOT NULL CHECK(FinishedLength > 0),
    Scale TEXT NOT NULL,
    SeamAllowance INTEGER NOT NULL CHECK(SeamAllowance >= 0),
    Status TEXT NOT NULL CHECK(Status IN ('Draft', 'Approved')),
    Revision INTEGER NOT NULL DEFAULT 1 CHECK(Revision > 0),
    DateCreated TEXT NOT NULL,
    DateModified TEXT NOT NULL
);
CREATE TABLE BlockPart (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    QuiltBlockID INTEGER NOT NULL REFERENCES QuiltBlock(ID) ON DELETE CASCADE,
    PartName TEXT NOT NULL,
    Shape TEXT NOT NULL,
    PartColor TEXT NOT NULL,
    NumberInBlock INTEGER NOT NULL CHECK(NumberInBlock BETWEEN 1 AND 1000),
    PartWidth INTEGER,
    PartLength INTEGER,
    SideA INTEGER,
    SideB INTEGER,
    SideC INTEGER,
    Diameter INTEGER,
    MinimumColorValue INTEGER CHECK(MinimumColorValue IS NULL OR
        (typeof(MinimumColorValue) = 'integer' AND MinimumColorValue BETWEEN 1 AND 10)),
    MaximumColorValue INTEGER CHECK((MaximumColorValue IS NULL AND MinimumColorValue IS NULL) OR
        (typeof(MaximumColorValue) = 'integer' AND MaximumColorValue BETWEEN 1 AND 10
         AND MinimumColorValue IS NOT NULL AND MinimumColorValue <= MaximumColorValue)),
    Applique INTEGER NOT NULL DEFAULT 0 CHECK(Applique IN (0, 1)),
    SlantOffset INTEGER CHECK(SlantOffset IS NULL OR SlantOffset > 0),
    Vertices TEXT
);
CREATE TABLE BlockPartPlacement (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    BlockPartID INTEGER NOT NULL REFERENCES BlockPart(ID) ON DELETE CASCADE,
    Instance INTEGER NOT NULL CHECK(Instance > 0),
    X INTEGER NOT NULL CHECK(X >= 0),
    Y INTEGER NOT NULL CHECK(Y >= 0),
    Rotation INTEGER NOT NULL CHECK(Rotation BETWEEN 0 AND 359),
    Mirrored INTEGER NOT NULL CHECK(Mirrored IN (0, 1)),
    UNIQUE(BlockPartID, Instance)
);
CREATE TABLE IF NOT EXISTS BlockFabricRule (
    QuiltBlockID INTEGER PRIMARY KEY REFERENCES QuiltBlock(ID) ON DELETE CASCADE,
    Mode TEXT NOT NULL CHECK(Mode IN ('Distinct', 'Grouped'))
);
CREATE TABLE IF NOT EXISTS PlacementFabricGroup (
    PlacementID INTEGER PRIMARY KEY REFERENCES BlockPartPlacement(ID) ON DELETE CASCADE,
    GroupName TEXT NOT NULL CHECK(length(trim(GroupName)) BETWEEN 1 AND 120)
);
CREATE TABLE BlockSet (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    SetName TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK(length(trim(SetName)) BETWEEN 1 AND 120),
    DateCreated TEXT NOT NULL
);
CREATE TABLE BlockSetMember (
    SelectionSetID INTEGER NOT NULL REFERENCES BlockSet(ID) ON DELETE CASCADE,
    QuiltBlockID INTEGER NOT NULL REFERENCES QuiltBlock(ID) ON DELETE CASCADE,
    PRIMARY KEY (SelectionSetID, QuiltBlockID)
);
CREATE TABLE Quilt (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    QuiltName TEXT NOT NULL CHECK(length(trim(QuiltName)) BETWEEN 1 AND 120),
    Revision INTEGER NOT NULL DEFAULT 1 CHECK(Revision > 0),
    DateCreated TEXT NOT NULL,
    DateModified TEXT NOT NULL,
    QuiltWidth INTEGER CHECK(QuiltWidth IS NULL OR QuiltWidth > 0),
    QuiltLength INTEGER CHECK(QuiltLength IS NULL OR QuiltLength > 0)
);
CREATE TABLE QuiltBlockUse (
    QuiltID INTEGER NOT NULL REFERENCES Quilt(ID) ON DELETE CASCADE,
    QuiltBlockID INTEGER NOT NULL REFERENCES QuiltBlock(ID),
    Quantity INTEGER NOT NULL CHECK(Quantity BETWEEN 1 AND 10000),
    PRIMARY KEY (QuiltID, QuiltBlockID)
);
CREATE TABLE QuiltColorMap (
    QuiltID INTEGER NOT NULL REFERENCES Quilt(ID) ON DELETE CASCADE,
    PartColor TEXT NOT NULL,
    InventoryColor TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY (QuiltID, PartColor, InventoryColor)
);
CREATE TABLE QuiltPartFabric (
    QuiltID INTEGER NOT NULL,
    QuiltBlockID INTEGER NOT NULL,
    BlockPartID INTEGER NOT NULL REFERENCES BlockPart(ID) ON DELETE CASCADE,
    FabricPieceID INTEGER NOT NULL REFERENCES FabricPiece(ID),
    PRIMARY KEY (QuiltID, BlockPartID, FabricPieceID),
    FOREIGN KEY (QuiltID, QuiltBlockID) REFERENCES QuiltBlockUse(QuiltID, QuiltBlockID) ON DELETE CASCADE
);
CREATE TABLE QuiltPlan (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    QuiltID INTEGER NOT NULL REFERENCES Quilt(ID),
    QuiltRevision INTEGER NOT NULL,
    PlanData TEXT NOT NULL,
    DateCreated TEXT NOT NULL
);
"""
TEMPLATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS BlockTemplate (
    QuiltBlockID INTEGER PRIMARY KEY REFERENCES QuiltBlock(ID) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS TemplateSet (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    SetName TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK(length(trim(SetName)) BETWEEN 1 AND 120),
    DateCreated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS TemplateSetMember (
    SelectionSetID INTEGER NOT NULL REFERENCES TemplateSet(ID) ON DELETE CASCADE,
    QuiltBlockID INTEGER NOT NULL REFERENCES BlockTemplate(QuiltBlockID) ON DELETE CASCADE,
    PRIMARY KEY (SelectionSetID, QuiltBlockID)
);
"""
PLACEMENT_ASSIGNMENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS QuiltPlacementFabric (
    QuiltID INTEGER NOT NULL,
    QuiltBlockID INTEGER NOT NULL,
    PlacementID INTEGER NOT NULL REFERENCES BlockPartPlacement(ID) ON DELETE CASCADE,
    FabricPieceID INTEGER NOT NULL REFERENCES FabricPiece(ID),
    PRIMARY KEY (QuiltID, PlacementID, FabricPieceID),
    FOREIGN KEY (QuiltID, QuiltBlockID) REFERENCES QuiltBlockUse(QuiltID, QuiltBlockID) ON DELETE CASCADE
);
"""
QUILT_LAYOUT_SCHEMA = """
CREATE TABLE IF NOT EXISTS QuiltLayout (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    QuiltID INTEGER NOT NULL REFERENCES Quilt(ID),
    QuiltRevision INTEGER NOT NULL,
    Revision INTEGER NOT NULL DEFAULT 1,
    LayoutData TEXT NOT NULL,
    DateCreated TEXT NOT NULL,
    DateModified TEXT NOT NULL
);
"""
ERROR_SCHEMA = """
CREATE TABLE ErrorMessage (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    ErrorText TEXT NOT NULL CHECK(length(trim(ErrorText)) BETWEEN 1 AND 4000),
    LikelyCause TEXT NOT NULL CHECK(length(trim(LikelyCause)) BETWEEN 1 AND 4000),
    Description TEXT NOT NULL CHECK(length(trim(Description)) BETWEEN 1 AND 16000)
);
CREATE TABLE ErrorMessageSet (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    SetName TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK(length(trim(SetName)) BETWEEN 1 AND 120),
    DateCreated TEXT NOT NULL
);
CREATE TABLE ErrorMessageMember (
    SelectionSetID INTEGER NOT NULL REFERENCES ErrorMessageSet(ID) ON DELETE CASCADE,
    ErrorMessageID INTEGER NOT NULL REFERENCES ErrorMessage(ID) ON DELETE CASCADE,
    PRIMARY KEY (SelectionSetID, ErrorMessageID)
);
"""
WORKING_LIST_SCHEMA = """
CREATE TABLE WorkingListSet (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    ScreenName TEXT NOT NULL CHECK(ScreenName IN ('DropDown', 'HelpText', 'History', 'Quilt Backs')),
    ScopeName TEXT NOT NULL DEFAULT '',
    SetName TEXT NOT NULL CHECK(length(trim(SetName)) BETWEEN 1 AND 120),
    DateCreated TEXT NOT NULL,
    UNIQUE(ScreenName, ScopeName, SetName COLLATE NOCASE)
);
CREATE TABLE WorkingListMember (
    SelectionSetID INTEGER NOT NULL REFERENCES WorkingListSet(ID) ON DELETE CASCADE,
    RecordID INTEGER NOT NULL,
    PRIMARY KEY (SelectionSetID, RecordID)
);
"""
HELP_SCHEMA = """
CREATE TABLE HelpText (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    TableName TEXT NOT NULL CHECK(length(trim(TableName)) BETWEEN 1 AND 120),
    FieldName TEXT NOT NULL CHECK(length(trim(FieldName)) BETWEEN 1 AND 120),
    HoverText TEXT NOT NULL CHECK(length(trim(HoverText)) BETWEEN 1 AND 4000),
    FullText TEXT NOT NULL CHECK(length(trim(FullText)) BETWEEN 1 AND 16000),
    RichText INTEGER NOT NULL DEFAULT 0 CHECK(RichText IN (0, 1)),
    UNIQUE(TableName, FieldName)
);
"""
DROPDOWN_SCHEMA = """
CREATE TABLE Dropdown (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    TableName TEXT NOT NULL CHECK(length(trim(TableName)) BETWEEN 1 AND 120),
    FieldName TEXT NOT NULL CHECK(length(trim(FieldName)) BETWEEN 1 AND 120),
    ListItem TEXT NOT NULL COLLATE NOCASE CHECK(length(ListItem) <= 120),
    Def INTEGER NOT NULL DEFAULT 0 CHECK(Def IN (0, 1)),
    Use INTEGER NOT NULL DEFAULT 1 CHECK(Use IN (0, 1)),
    UserModified INTEGER NOT NULL DEFAULT 1 CHECK(UserModified IN (0, 1)),
    UNIQUE(TableName, FieldName, ListItem)
);
"""
BACK_SCHEMA = """
CREATE TABLE QuiltBack (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    BackName TEXT NOT NULL CHECK(length(trim(BackName)) BETWEEN 1 AND 120),
    QuiltWidth INTEGER NOT NULL CHECK(QuiltWidth > 0),
    QuiltLength INTEGER NOT NULL CHECK(QuiltLength > 0),
    Margin INTEGER NOT NULL CHECK(Margin >= 0),
    SeamAllowance INTEGER NOT NULL CHECK(SeamAllowance >= 0),
    BackWidth INTEGER NOT NULL CHECK(BackWidth > 0),
    BackLength INTEGER NOT NULL CHECK(BackLength > 0),
    LayoutDirection TEXT NOT NULL CHECK(LayoutDirection IN ('single', 'vertical', 'horizontal')),
    RatioTier INTEGER NOT NULL CHECK(RatioTier IN (0, 1, 2)),
    GrainConsistent INTEGER NOT NULL CHECK(GrainConsistent IN (0, 1)),
    Status TEXT NOT NULL CHECK(Status IN ('Draft', 'Cut', 'Assembled')),
    DateCreated TEXT NOT NULL,
    DateModified TEXT NOT NULL,
    SideMargin INTEGER NOT NULL CHECK(SideMargin >= 0)
);
CREATE TABLE QuiltBackPanel (
    QuiltBackID INTEGER NOT NULL REFERENCES QuiltBack(ID) ON DELETE CASCADE,
    PanelNumber INTEGER NOT NULL CHECK(PanelNumber > 0),
    FabricPieceID INTEGER NOT NULL REFERENCES FabricPiece(ID),
    SourceRevision INTEGER NOT NULL CHECK(SourceRevision > 0),
    FabricName TEXT NOT NULL CHECK(length(trim(FabricName)) BETWEEN 1 AND 120),
    InventoryColor TEXT CHECK(InventoryColor IS NULL OR length(InventoryColor) <= 120),
    SourceGrain TEXT NOT NULL CHECK(SourceGrain IN ('Unknown', 'Along Length', 'Along Width')),
    SourceWidth INTEGER NOT NULL CHECK(SourceWidth > 0),
    SourceLength INTEGER NOT NULL CHECK(SourceLength > 0),
    PaletteColor TEXT NOT NULL CHECK(length(trim(PaletteColor)) BETWEEN 1 AND 32),
    CutWidth INTEGER NOT NULL CHECK(CutWidth > 0),
    CutLength INTEGER NOT NULL CHECK(CutLength > 0),
    FinishedWidth INTEGER NOT NULL CHECK(FinishedWidth > 0),
    FinishedLength INTEGER NOT NULL CHECK(FinishedLength > 0),
    GrainAxis TEXT CHECK(GrainAxis IN ('x', 'y')),
    SourceX INTEGER NOT NULL CHECK(SourceX >= 0),
    SourceY INTEGER NOT NULL CHECK(SourceY >= 0),
    X INTEGER NOT NULL CHECK(X >= 0),
    Y INTEGER NOT NULL CHECK(Y >= 0),
    PRIMARY KEY (QuiltBackID, PanelNumber)
);
CREATE TABLE QuiltBackCutSource (
    QuiltBackID INTEGER NOT NULL REFERENCES QuiltBack(ID) ON DELETE CASCADE,
    FabricPieceID INTEGER NOT NULL REFERENCES FabricPiece(ID),
    SourceRevision INTEGER NOT NULL CHECK(SourceRevision > 0),
    BeforeValues TEXT NOT NULL,
    AfterValues TEXT NOT NULL,
    PlannedCutArea INTEGER NOT NULL CHECK(PlannedCutArea > 0),
    RemnantPieceID INTEGER REFERENCES FabricPiece(ID),
    PRIMARY KEY (QuiltBackID, FabricPieceID)
);
"""
SCHEMA = """
CREATE TABLE FabricPiece (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    FabricName TEXT NOT NULL CHECK(length(trim(FabricName)) BETWEEN 1 AND 120),
    Color TEXT CHECK(Color IS NULL OR length(Color) <= 120),
    FabricPattern TEXT CHECK(FabricPattern IS NULL OR length(FabricPattern) <= 120),
    UsableWidth INTEGER NOT NULL CHECK(typeof(UsableWidth) = 'integer'
        AND UsableWidth BETWEEN 1 AND 100000000000),
    UsableLength INTEGER NOT NULL CHECK(typeof(UsableLength) = 'integer'
        AND UsableLength BETWEEN 1 AND 100000000000),
    GrainDirection TEXT NOT NULL CHECK(GrainDirection IN ('Unknown', 'Along Length', 'Along Width')),
    PrintDirection TEXT NOT NULL CHECK(PrintDirection IN
        ('Unknown', 'Non-directional', 'Along Length', 'Along Width')),
    StorageLocation TEXT CHECK(StorageLocation IS NULL OR length(StorageLocation) <= 120),
    Status TEXT NOT NULL CHECK(Status IN ('Available', 'Retired')),
    Notes TEXT NOT NULL CHECK(length(Notes) <= 4000),
    Revision INTEGER NOT NULL DEFAULT 1 CHECK(Revision >= 1),
    DateCreated TEXT NOT NULL,
    DateModified TEXT NOT NULL,
    ColorValue INTEGER CHECK(ColorValue IS NULL OR
        (typeof(ColorValue) = 'integer' AND ColorValue BETWEEN 1 AND 10))
);
CREATE TABLE FabricHistory (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    FabricPieceID INTEGER NOT NULL REFERENCES FabricPiece(ID),
    Action TEXT NOT NULL CHECK(Action IN ('Added', 'Updated')),
    BeforeValues TEXT,
    AfterValues TEXT NOT NULL,
    DateCreated TEXT NOT NULL
);
CREATE TABLE SelectionSet (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    SetName TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK(length(trim(SetName)) BETWEEN 1 AND 120),
    DateCreated TEXT NOT NULL
);
CREATE TABLE SelectionMember (
    SelectionSetID INTEGER NOT NULL REFERENCES SelectionSet(ID) ON DELETE CASCADE,
    FabricPieceID INTEGER NOT NULL REFERENCES FabricPiece(ID),
    PRIMARY KEY (SelectionSetID, FabricPieceID)
);
CREATE TABLE ErrorText (
    ErrorTextID INTEGER PRIMARY KEY AUTOINCREMENT,
    MessageKey TEXT NOT NULL UNIQUE,
    Description TEXT NOT NULL,
    MessageTemplate TEXT NOT NULL,
    ResolutionText TEXT NOT NULL
);
CREATE TABLE ScreenState (
    ScreenName TEXT PRIMARY KEY,
    StateValues TEXT NOT NULL
);
CREATE INDEX FabricNameIndex ON FabricPiece(FabricName COLLATE NOCASE, ID);
CREATE INDEX FabricHistoryPieceIndex ON FabricHistory(FabricPieceID, ID);
""" + DROPDOWN_SCHEMA + HELP_SCHEMA + ERROR_SCHEMA + WORKING_LIST_SCHEMA + BACK_SCHEMA + BLOCK_SCHEMA + TEMPLATE_SCHEMA + PLACEMENT_ASSIGNMENT_SCHEMA + QUILT_LAYOUT_SCHEMA
TABLE_COLUMNS = {
    "FabricPiece": ("ID", *(name for name in FABRIC_NAMES if name != "ColorValue"),
                    "Revision", "DateCreated", "DateModified", "ColorValue"),
    "FabricHistory": ("ID", "FabricPieceID", "Action", "BeforeValues", "AfterValues", "DateCreated"),
    "SelectionSet": ("ID", "SetName", "DateCreated"),
    "SelectionMember": ("SelectionSetID", "FabricPieceID"),
    "ErrorText": ("ErrorTextID", "MessageKey", "Description", "MessageTemplate", "ResolutionText"),
    "ScreenState": ("ScreenName", "StateValues"),
    "Dropdown": ("ID", "TableName", "FieldName", "ListItem", "Def", "Use", "UserModified"),
    "HelpText": HELP_COLUMNS,
    "ErrorMessage": ERROR_COLUMNS,
    "ErrorMessageSet": ("ID", "SetName", "DateCreated"),
    "ErrorMessageMember": ("SelectionSetID", "ErrorMessageID"),
    "WorkingListSet": ("ID", "ScreenName", "ScopeName", "SetName", "DateCreated"),
    "WorkingListMember": ("SelectionSetID", "RecordID"),
    "QuiltBack": (
        "ID", "BackName", "QuiltWidth", "QuiltLength", "Margin", "SeamAllowance",
        "BackWidth", "BackLength", "LayoutDirection", "RatioTier", "GrainConsistent",
        "Status", "DateCreated", "DateModified", "SideMargin",
    ),
    "QuiltBackPanel": (
        "QuiltBackID", "PanelNumber", "FabricPieceID", "SourceRevision", "FabricName",
        "InventoryColor", "SourceGrain", "SourceWidth", "SourceLength", "PaletteColor",
        "CutWidth", "CutLength", "FinishedWidth", "FinishedLength", "GrainAxis",
        "SourceX", "SourceY", "X", "Y",
    ),
    "QuiltBackCutSource": (
        "QuiltBackID", "FabricPieceID", "SourceRevision", "BeforeValues", "AfterValues",
        "PlannedCutArea", "RemnantPieceID",
    ),
    "QuiltBlock": ("ID", "ParentID", "BlockName", "Description", "FinishedWidth", "FinishedLength",
                   "Scale", "SeamAllowance", "Status", "Revision", "DateCreated", "DateModified"),
    "BlockPart": ("ID", "QuiltBlockID", "PartName", "Shape", "PartColor", "NumberInBlock",
                  "PartWidth", "PartLength", "SideA", "SideB", "SideC", "Diameter",
                  "MinimumColorValue", "MaximumColorValue", "Applique", "SlantOffset", "Vertices"),
    "BlockPartPlacement": ("ID", "BlockPartID", "Instance", "X", "Y", "Rotation", "Mirrored"),
    "BlockFabricRule": ("QuiltBlockID", "Mode"),
    "PlacementFabricGroup": ("PlacementID", "GroupName"),
    "BlockSet": ("ID", "SetName", "DateCreated"),
    "BlockSetMember": ("SelectionSetID", "QuiltBlockID"),
    "Quilt": ("ID", "QuiltName", "Revision", "DateCreated", "DateModified", "QuiltWidth", "QuiltLength"),
    "QuiltBlockUse": ("QuiltID", "QuiltBlockID", "Quantity"),
    "QuiltColorMap": ("QuiltID", "PartColor", "InventoryColor"),
    "QuiltPartFabric": ("QuiltID", "QuiltBlockID", "BlockPartID", "FabricPieceID"),
    "QuiltPlan": ("ID", "QuiltID", "QuiltRevision", "PlanData", "DateCreated"),
    "QuiltLayout": ("ID", "QuiltID", "QuiltRevision", "Revision", "LayoutData", "DateCreated", "DateModified"),
    "BlockTemplate": ("QuiltBlockID",),
    "TemplateSet": ("ID", "SetName", "DateCreated"),
    "TemplateSetMember": ("SelectionSetID", "QuiltBlockID"),
    "QuiltPlacementFabric": ("QuiltID", "QuiltBlockID", "PlacementID", "FabricPieceID"),
}
SAVED_SORTS = {
    "FabricInventorySort": (SORT_FIELDS, DEFAULT_SORT),
    "DropDownSort": (DROPDOWN_COLUMNS,
                     (("Def", "desc"), ("ListItem", "asc"), ("ID", "asc"))),
    "DropDownAllSort": (DROPDOWN_COLUMNS,
                        (("TableName", "asc"), ("Def", "desc"), ("FieldName", "asc"),
                         ("ListItem", "asc"), ("ID", "asc"))),
    "HelpTextSort": (HELP_COLUMNS, (("TableName", "asc"), ("FieldName", "asc"), ("ID", "asc"))),
    "ErrorMessageSort": (ERROR_COLUMNS, (("ID", "asc"),)),
    "HistorySort": (("ID", "Action", "DateCreated"),
                    (("ID", "desc"),)),
    "QuiltBlockSort": (BLOCK_COLUMNS, (("BlockName", "asc"), ("ID", "asc"))),
    "BlockTemplateSort": (BLOCK_COLUMNS, (("BlockName", "asc"), ("ID", "asc"))),
    "QuiltBackSort": (BACK_COLUMNS, (("DateModified", "desc"), ("ID", "desc"))),
}
SELECTION_TABLES = {
    "Fabric": ("SelectionSet", "SelectionMember", "FabricPieceID"),
    "ErrorMessage": ("ErrorMessageSet", "ErrorMessageMember", "ErrorMessageID"),
    "QuiltBlock": ("BlockSet", "BlockSetMember", "QuiltBlockID"),
    "Block Template": ("TemplateSet", "TemplateSetMember", "QuiltBlockID"),
}
WORKING_LIST_SCREENS = frozenset(("DropDown", "HelpText", "History", "Quilt Backs"))
DROPDOWN_SCOPE_FIELDS = {
    **DROPDOWN_LIST_FIELDS,
}
ALL_DROPDOWN_ROWS = "Show Everything"
ALL_DROPDOWN_SCOPE = (ALL_DROPDOWN_ROWS, "")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class Database:
    def __init__(self, path, upgrade=False):
        self.path = Path(path).expanduser().resolve()
        self.upgrade_backup = None
        new = not self.path.exists()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if new:
            # Claim a new path exclusively before SQLite opens it.
            with self.path.open("xb"):
                pass
        self.connection = sqlite3.connect(self.path, timeout=5)
        self.connection.row_factory = sqlite3.Row
        try:
            self.connection.execute("PRAGMA foreign_keys = ON")
            if new:
                self.connection.executescript(
                    f"BEGIN IMMEDIATE;\n{SCHEMA}\nPRAGMA application_id = {APPLICATION_ID};"
                    f"\nPRAGMA user_version = {SCHEMA_VERSION};"
                )
                with self.connection:
                    self.connection.executemany(
                        "INSERT INTO ErrorText (MessageKey, Description, MessageTemplate, ResolutionText) "
                        "VALUES (?, ?, ?, ?)", MESSAGES,
                    )
                    self._seed_dropdowns()
                    self._seed_errors()
            elif (self.connection.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
                  and self.connection.execute("PRAGMA user_version").fetchone()[0] in
                  tuple(range(1, SCHEMA_VERSION))):
                self.validate(self.connection, allow_legacy=True)
                if not upgrade:
                    raise UpgradeRequired()
                self._upgrade()
            self.validate(self.connection)
            with self.connection:
                self._migrate_sketch_save_help()
                self._seed_help()
                self._update_quilt_layout_tray_help()
                self._update_quilt_rotation_help()
                self._update_quilt_plan_management_help()
                self._update_interactive_quilt_help()
                self._update_quilt_color_help()
                self._update_quilt_dimensions_help()
                self.connection.execute(
                    "UPDATE Dropdown SET UserModified = 1 "
                    "WHERE TableName = 'Block Parts' AND FieldName = 'PartColor'")
                self.connection.execute(
                    "INSERT OR IGNORE INTO Dropdown "
                    "(TableName, FieldName, ListItem, Def, Use, UserModified) "
                    "VALUES ('Block Parts', 'Shape', 'Equilateral Triangle', 0, 1, 0)")
                self.connection.execute(
                    "INSERT OR IGNORE INTO Dropdown "
                    "(TableName, FieldName, ListItem, Def, Use, UserModified) "
                    "VALUES ('Block Parts', 'Shape', 'Parallelogram', 0, 1, 0)")
                self.connection.executemany(
                    "INSERT OR IGNORE INTO Dropdown "
                    "(TableName, FieldName, ListItem, Def, Use, UserModified) "
                    "VALUES ('Block Parts', 'Shape', ?, 0, 1, 0)",
                    (("Quarter Circle",), ("Curved Corner",), ("Custom Triangle",), ("Rhomboid",),
                     ("Trapezoid",), ("Custom Quadrilateral",)))
                self._seed_builtin_templates()
                self._update_fabric_filter_help()
                self._update_fabric_group_help()
                self._update_template_help()
                self._update_block_sketch_help()
                self._update_snap_distance_help()
                self._update_back_maintenance_help()
                self._update_back_remnant_help()
                self._update_print_replacement_help()
                self._update_help_editor_help()
                self._update_conflict_reference()
        except (sqlite3.Error, OSError, FieldError):
            self.connection.close()
            raise

    def close(self):
        self.connection.close()

    @staticmethod
    def validate(connection, allow_legacy=False):
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if (connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
                or version not in ((*range(1, SCHEMA_VERSION), SCHEMA_VERSION)
                                   if allow_legacy else (SCHEMA_VERSION,))):
            raise FieldError("DatabaseFormat", "Database", detail="Unsupported database or schema version.")
        for table, expected in TABLE_COLUMNS.items():
            if version < 23 and table == "QuiltLayout":
                continue
            if version < 19 and table == "QuiltPlacementFabric":
                continue
            if version < 18 and table in ("BlockTemplate", "TemplateSet", "TemplateSetMember"):
                continue
            if version < 17 and table in ("BlockFabricRule", "PlacementFabricGroup"):
                continue
            if version < 16 and table == "QuiltPartFabric":
                continue
            if version < 9 and table in ("QuiltBlock", "BlockPart", "BlockPartPlacement", "BlockSet",
                                         "BlockSetMember", "Quilt", "QuiltBlockUse", "QuiltColorMap", "QuiltPlan"):
                continue
            if version < 5 and table in ("WorkingListSet", "WorkingListMember"):
                continue
            if version < 6 and table in ("QuiltBack", "QuiltBackPanel", "QuiltBackCutSource"):
                continue
            if version < 4 and table in ("ErrorMessage", "ErrorMessageSet", "ErrorMessageMember"):
                continue
            if version == 1 and table == "Dropdown":
                continue
            if version < 3 and table == "HelpText":
                continue
            columns = tuple(row[1] for row in connection.execute(f'PRAGMA table_info("{table}")'))
            if version < 15 and table == "FabricPiece":
                expected = expected[:-1]
            if version < 22 and table == "BlockPart":
                expected = expected[:-1]
            if version < 21 and table == "BlockPart":
                expected = expected[:-1]
            if version < 20 and table == "BlockPart":
                expected = expected[:-1]
            if version < 15 and table == "BlockPart":
                expected = expected[:-2]
            if table == "FabricPiece" and version < 14:
                expected = tuple("PatternName" if name == "FabricPattern" else name for name in expected)
            if table == "Dropdown" and version < 11:
                expected = expected[:-1]
            if table == "QuiltBack" and version < 13:
                expected = expected[:-1]
            if table == "Quilt" and version < 24:
                expected = expected[:-2]
            allowed = (expected, expected[:-1]) if table == "HelpText" and version < 25 else (expected,)
            if columns not in allowed:
                raise FieldError("DatabaseFormat", "Database", detail=f"{table} has an unexpected schema.")
        if [row[0] for row in connection.execute("PRAGMA quick_check")] != ["ok"]:
            raise FieldError("DatabaseFormat", "Database", detail="Database integrity check failed.")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise FieldError("DatabaseFormat", "Database", detail="Database relationships are incomplete.")
        keys = {row[0] for row in connection.execute("SELECT MessageKey FROM ErrorText")}
        if not {message[0] for message in MESSAGES} <= keys:
            raise FieldError("DatabaseFormat", "ErrorText", detail="Required error messages are missing.")

    def _upgrade(self):
        backup = self.path.with_name(
            f"PreUpgrade_{datetime.now(timezone.utc):%Y%m%d_%H%M%S_%f}_{self.path.name}",
        )
        self._copy_to_new(self.connection, backup)
        self.upgrade_backup = backup
        # All other clients must be closed before confirmation. Recheck under the write lock.
        self.connection.execute("PRAGMA foreign_keys = OFF")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            self.validate(self.connection, allow_legacy=True)
            version = self.connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in tuple(range(1, SCHEMA_VERSION)):
                raise FieldError("DatabaseFormat", "Database", detail="Database version changed during upgrade.")
            schema = ((DROPDOWN_SCHEMA if version == 1 else "")
                      + (HELP_SCHEMA if version < 3 else "")
                      + (ERROR_SCHEMA if version < 4 else "")
                      + (WORKING_LIST_SCHEMA if version < 5 else "")
                      + (BACK_SCHEMA if version < 6 else "") + (BLOCK_SCHEMA if version < 9 else ""))
            if 5 <= version < 7:
                self.connection.execute("ALTER TABLE WorkingListMember RENAME TO OldWorkingListMember")
                self.connection.execute("ALTER TABLE WorkingListSet RENAME TO OldWorkingListSet")
                schema += WORKING_LIST_SCHEMA
            for statement in schema.split(";"):
                if statement.strip():
                    self.connection.execute(statement)
            if 5 <= version < 7:
                self.connection.execute("INSERT INTO WorkingListSet SELECT * FROM OldWorkingListSet")
                self.connection.execute("INSERT INTO WorkingListMember SELECT * FROM OldWorkingListMember")
                self.connection.execute("DROP TABLE OldWorkingListMember")
                self.connection.execute("DROP TABLE OldWorkingListSet")
            if version < 14:
                self._upgrade_fabric_pattern()
            if version >= 5:
                self._upgrade_dropdown_scopes(version)
            if 2 <= version < 8:
                self._upgrade_dropdown_schema(version)
            elif 8 <= version < 11:
                self.connection.execute("DROP INDEX IF EXISTS DropdownDefaultIndex")
                self.connection.execute(
                    "ALTER TABLE Dropdown ADD COLUMN UserModified INTEGER NOT NULL DEFAULT 1 "
                    "CHECK(UserModified IN (0, 1))")
            if version == 1:
                self._seed_dropdowns()
                message = next(message for message in MESSAGES if message[0] == "Measurement")
                self.connection.execute(
                    "UPDATE ErrorText SET Description = ?, MessageTemplate = ?, ResolutionText = ? "
                    "WHERE MessageKey = ?", (*message[1:], message[0]),
                )
            if version < 11:
                self._upgrade_fabric_nullability()
            if version < 12:
                self._upgrade_back_panel_nullability()
            if 6 <= version < 13:
                self.connection.execute(
                    "ALTER TABLE QuiltBack ADD COLUMN SideMargin INTEGER NOT NULL DEFAULT 0 "
                    "CHECK(SideMargin >= 0)")
                self.connection.execute("UPDATE QuiltBack SET SideMargin = Margin")
            if version < 15:
                self.connection.execute(
                    "ALTER TABLE FabricPiece ADD COLUMN ColorValue INTEGER CHECK(ColorValue IS NULL OR "
                    "(typeof(ColorValue) = 'integer' AND ColorValue BETWEEN 1 AND 10))")
                if version >= 9:
                    self.connection.execute(
                        "ALTER TABLE BlockPart ADD COLUMN MinimumColorValue INTEGER "
                        "CHECK(MinimumColorValue IS NULL OR "
                        "(typeof(MinimumColorValue) = 'integer' AND MinimumColorValue BETWEEN 1 AND 10))")
                    self.connection.execute(
                        "ALTER TABLE BlockPart ADD COLUMN MaximumColorValue INTEGER "
                        "CHECK((MaximumColorValue IS NULL AND MinimumColorValue IS NULL) OR "
                        "(typeof(MaximumColorValue) = 'integer' AND MaximumColorValue BETWEEN 1 AND 10 "
                        "AND MinimumColorValue IS NOT NULL AND MinimumColorValue <= MaximumColorValue))")
            if 9 <= version < 20:
                self.connection.execute(
                    "ALTER TABLE BlockPart ADD COLUMN Applique INTEGER NOT NULL DEFAULT 0 "
                    "CHECK(Applique IN (0, 1))")
            if 9 <= version < 21:
                self.connection.execute(
                    "ALTER TABLE BlockPart ADD COLUMN SlantOffset INTEGER "
                    "CHECK(SlantOffset IS NULL OR SlantOffset > 0)")
            if 9 <= version < 22:
                self.connection.execute("ALTER TABLE BlockPart ADD COLUMN Vertices TEXT")
            if 9 <= version < 16:
                self.connection.execute("""
                    CREATE TABLE QuiltPartFabric (
                        QuiltID INTEGER NOT NULL,
                        QuiltBlockID INTEGER NOT NULL,
                        BlockPartID INTEGER NOT NULL REFERENCES BlockPart(ID) ON DELETE CASCADE,
                        FabricPieceID INTEGER NOT NULL REFERENCES FabricPiece(ID),
                        PRIMARY KEY (QuiltID, BlockPartID, FabricPieceID),
                        FOREIGN KEY (QuiltID, QuiltBlockID)
                            REFERENCES QuiltBlockUse(QuiltID, QuiltBlockID) ON DELETE CASCADE
                    )
                """)
            if version >= 9:
                self.connection.execute("""
                    CREATE TABLE IF NOT EXISTS BlockFabricRule (
                        QuiltBlockID INTEGER PRIMARY KEY REFERENCES QuiltBlock(ID) ON DELETE CASCADE,
                        Mode TEXT NOT NULL CHECK(Mode IN ('Distinct', 'Grouped'))
                    )
                """)
                self.connection.execute("""
                    CREATE TABLE IF NOT EXISTS PlacementFabricGroup (
                        PlacementID INTEGER PRIMARY KEY REFERENCES BlockPartPlacement(ID) ON DELETE CASCADE,
                        GroupName TEXT NOT NULL CHECK(length(trim(GroupName)) BETWEEN 1 AND 120)
                    )
                """)
            if version < 18:
                for statement in TEMPLATE_SCHEMA.split(";"):
                    if statement.strip():
                        self.connection.execute(statement)
            if version < 19:
                self.connection.execute(PLACEMENT_ASSIGNMENT_SCHEMA)
                self.connection.execute(
                    "INSERT OR IGNORE INTO QuiltPlacementFabric "
                    "(QuiltID, QuiltBlockID, PlacementID, FabricPieceID) "
                    "SELECT q.QuiltID, q.QuiltBlockID, p.ID, q.FabricPieceID FROM QuiltPartFabric q "
                    "JOIN BlockFabricRule r ON r.QuiltBlockID=q.QuiltBlockID "
                    "JOIN BlockPartPlacement p ON p.BlockPartID=q.BlockPartID")
                self.connection.execute(
                    "DELETE FROM QuiltPartFabric WHERE QuiltBlockID IN "
                    "(SELECT QuiltBlockID FROM BlockFabricRule) AND EXISTS "
                    "(SELECT 1 FROM BlockPartPlacement p WHERE p.BlockPartID=QuiltPartFabric.BlockPartID)")
            if version < 23:
                self.connection.execute(QUILT_LAYOUT_SCHEMA)
            if 9 <= version < 24:
                self.connection.execute("ALTER TABLE Quilt ADD COLUMN QuiltWidth INTEGER "
                                        "CHECK(QuiltWidth IS NULL OR QuiltWidth > 0)")
                self.connection.execute("ALTER TABLE Quilt ADD COLUMN QuiltLength INTEGER "
                                        "CHECK(QuiltLength IS NULL OR QuiltLength > 0)")
            if version < 25 and "RichText" not in {
                    row[1] for row in self.connection.execute("PRAGMA table_info(HelpText)")}:
                self.connection.execute(
                    "ALTER TABLE HelpText ADD COLUMN RichText INTEGER NOT NULL DEFAULT 0 "
                    "CHECK(RichText IN (0, 1))")
            self.connection.execute(
                "DELETE FROM WorkingListMember WHERE SelectionSetID IN "
                "(SELECT ID FROM WorkingListSet WHERE ScreenName = 'DropDown') "
                "AND RecordID IN (SELECT ID FROM Dropdown WHERE ListItem = '')")
            self.connection.execute("DELETE FROM Dropdown WHERE ListItem = ''")
            self.connection.execute("UPDATE Dropdown SET Def = 0 WHERE Use = 0")
            self._seed_system_dropdowns()
            self._seed_help()
            self._upgrade_quilt_help()
            if version < 13:
                self._upgrade_margin_help()
            if version < 4:
                self._seed_errors()
            self.connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self.validate(self.connection)
            self.connection.commit()
        except (sqlite3.Error, FieldError):
            self.connection.rollback()
            raise
        finally:
            self.connection.execute("PRAGMA foreign_keys = ON")

    def _upgrade_fabric_pattern(self):
        self.connection.execute("ALTER TABLE FabricPiece RENAME COLUMN PatternName TO FabricPattern")
        self.connection.execute(
            "UPDATE Dropdown SET FieldName = 'FabricPattern' "
            "WHERE TableName = 'FabricPiece' AND FieldName = 'PatternName'")
        defaults = default_help()
        for row in self.connection.execute(
                "SELECT ID, TableName, FieldName, HoverText, FullText FROM HelpText "
                "WHERE FieldName IN ('PatternName', 'Column:PatternName')").fetchall():
            new_name = row["FieldName"].replace("PatternName", "FabricPattern")
            pair = defaults.get((row["TableName"], new_name))
            hover, full = row["HoverText"], row["FullText"]
            if pair:
                old_pair = tuple(text.replace("Choose Fabric Pattern", "Choose PatternName")
                                 .replace("FabricPattern", "PatternName")
                                 .replace("fabric pattern", "pattern name")
                                 .replace("Fabric Pattern", "Pattern Name") for text in pair)
                hover = pair[0] if hover == old_pair[0] else hover
                full = pair[1] if full == old_pair[1] else full
            self.connection.execute(
                "UPDATE HelpText SET FieldName = ?, HoverText = ?, FullText = ? WHERE ID = ?",
                (new_name, hover, full, row["ID"]))
        saved = self.connection.execute(
            "SELECT StateValues FROM ScreenState WHERE ScreenName = 'FabricInventorySort'").fetchone()
        if saved:
            try:
                order = json.loads(saved["StateValues"])
                order = [("FabricPattern" if field == "PatternName" else field, direction)
                         for field, direction in order]
                order = normalize_sort(order)
            except (ValueError, TypeError) as error:
                raise FieldError("DatabaseFormat", "Sort", detail=f"Saved sort is invalid: {error}") from error
            self.connection.execute(
                "UPDATE ScreenState SET StateValues = ? WHERE ScreenName = 'FabricInventorySort'",
                (json.dumps(order),))
        for table in ("FabricHistory", "QuiltBackCutSource"):
            for row in self.connection.execute(
                    f"SELECT rowid AS snapshot_rowid, BeforeValues, AfterValues FROM {table}").fetchall():
                values = []
                changed = False
                for text in (row["BeforeValues"], row["AfterValues"]):
                    if text is None:
                        values.append(None)
                        continue
                    try:
                        snapshot = json.loads(text)
                    except (TypeError, ValueError) as error:
                        raise FieldError("DatabaseFormat", table, detail=f"Invalid saved snapshot: {error}") from error
                    if not isinstance(snapshot, dict):
                        raise FieldError("DatabaseFormat", table, detail="Invalid saved snapshot.")
                    if "PatternName" in snapshot:
                        snapshot = self._rename_pattern_snapshot(snapshot, table)
                        text = json.dumps(snapshot)
                        changed = True
                    values.append(text)
                if changed:
                    self.connection.execute(
                        f"UPDATE {table} SET BeforeValues = ?, AfterValues = ? WHERE rowid = ?",
                        (*values, row["snapshot_rowid"]))
        for row in self.connection.execute("SELECT ID, PlanData FROM QuiltPlan").fetchall():
            try:
                plan = json.loads(row["PlanData"])
                sources = plan["sources"]
                if not isinstance(sources, list):
                    raise ValueError("Plan sources must be a list.")
                changed = False
                for entry in sources:
                    source = entry["source"]
                    if not isinstance(source, dict):
                        raise ValueError("Plan source must be an object.")
                    if "PatternName" in source:
                        entry["source"] = self._rename_pattern_snapshot(source, "QuiltPlan")
                        changed = True
            except (TypeError, ValueError, KeyError) as error:
                raise FieldError("DatabaseFormat", "QuiltPlan", detail=f"Invalid saved plan: {error}") from error
            if changed:
                self.connection.execute("UPDATE QuiltPlan SET PlanData = ? WHERE ID = ?",
                                        (json.dumps(plan), row["ID"]))

    @staticmethod
    def _rename_pattern_snapshot(snapshot, table):
        if "FabricPattern" in snapshot:
            raise FieldError("DatabaseFormat", table, detail="Conflicting fabric pattern keys.")
        return {("FabricPattern" if key == "PatternName" else key): value for key, value in snapshot.items()}

    def _upgrade_dropdown_schema(self, version):
        self.connection.execute("DROP INDEX IF EXISTS DropdownDefaultIndex")
        self.connection.execute("ALTER TABLE Dropdown RENAME TO DropdownPrevious")
        for statement in DROPDOWN_SCHEMA.split(";"):
            if statement.strip():
                self.connection.execute(statement)
        self.connection.execute(
            "INSERT INTO Dropdown (ID, TableName, FieldName, ListItem, Def, Use) "
            "SELECT ID, TableName, FieldName, ListItem, Def, Use FROM DropdownPrevious",
        )
        self.connection.execute("DROP TABLE DropdownPrevious")

    def _upgrade_dropdown_scopes(self, version):
        for row in self.connection.execute(
                "SELECT ID, ScopeName FROM WorkingListSet WHERE ScreenName = 'DropDown'").fetchall():
            try:
                scope = json.loads(row["ScopeName"]) if version >= 8 else row["ScopeName"]
            except json.JSONDecodeError:
                scope = row["ScopeName"]
            if isinstance(scope, str):
                scope = ("FabricPiece", scope)
            elif isinstance(scope, list):
                scope = tuple(scope)
            if scope == ("FabricPiece", "PatternName"):
                scope = ("FabricPiece", "FabricPattern")
            if (not isinstance(scope, tuple) or len(scope) != 2
                    or not all(isinstance(part, str) for part in scope)
                    or scope[1] not in DROPDOWN_SCOPE_FIELDS.get(scope[0], ())):
                continue
            self.connection.execute(
                "UPDATE WorkingListSet SET ScopeName = ? WHERE ID = ?",
                (json.dumps(scope, separators=(",", ":")), row["ID"]),
            )

    def _upgrade_fabric_nullability(self):
        columns = ", ".join(name for name in FABRIC_NAMES if name != "ColorValue")
        values = ", ".join(
            f"NULLIF({name}, '')" if name in ("Color", "FabricPattern", "StorageLocation") else name
            for name in FABRIC_NAMES if name != "ColorValue"
        )
        self.connection.execute("""
            CREATE TABLE FabricPieceNullable (
        ID INTEGER PRIMARY KEY AUTOINCREMENT,
        FabricName TEXT NOT NULL CHECK(length(trim(FabricName)) BETWEEN 1 AND 120),
        Color TEXT CHECK(Color IS NULL OR length(Color) <= 120),
        FabricPattern TEXT CHECK(FabricPattern IS NULL OR length(FabricPattern) <= 120),
        UsableWidth INTEGER NOT NULL CHECK(typeof(UsableWidth) = 'integer'
            AND UsableWidth BETWEEN 1 AND 100000000000),
        UsableLength INTEGER NOT NULL CHECK(typeof(UsableLength) = 'integer'
            AND UsableLength BETWEEN 1 AND 100000000000),
        GrainDirection TEXT NOT NULL CHECK(GrainDirection IN ('Unknown', 'Along Length', 'Along Width')),
        PrintDirection TEXT NOT NULL CHECK(PrintDirection IN
            ('Unknown', 'Non-directional', 'Along Length', 'Along Width')),
        StorageLocation TEXT CHECK(StorageLocation IS NULL OR length(StorageLocation) <= 120),
        Status TEXT NOT NULL CHECK(Status IN ('Available', 'Retired')),
        Notes TEXT NOT NULL CHECK(length(Notes) <= 4000),
        Revision INTEGER NOT NULL DEFAULT 1 CHECK(Revision >= 1),
        DateCreated TEXT NOT NULL,
        DateModified TEXT NOT NULL
            )
        """)
        self.connection.execute(
            f"INSERT INTO FabricPieceNullable (ID, {columns}, Revision, DateCreated, DateModified) "
            f"SELECT ID, {values}, Revision, DateCreated, DateModified FROM FabricPiece")
        self.connection.execute("DROP TABLE FabricPiece")
        self.connection.execute("ALTER TABLE FabricPieceNullable RENAME TO FabricPiece")
        self.connection.execute(
            "CREATE INDEX IF NOT EXISTS FabricNameIndex ON FabricPiece(FabricName COLLATE NOCASE, ID)")
        self.connection.execute(
            "CREATE INDEX IF NOT EXISTS FabricHistoryPieceIndex ON FabricHistory(FabricPieceID, ID)")

    def _upgrade_back_panel_nullability(self):
        table_exists = self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'QuiltBackPanel'",
        ).fetchone()
        if table_exists is None:
            return
        columns = tuple(row[1] for row in self.connection.execute("PRAGMA table_info(QuiltBackPanel)"))
        if columns != TABLE_COLUMNS["QuiltBackPanel"]:
            return
        inventory_color = next(
            row for row in self.connection.execute("PRAGMA table_info(QuiltBackPanel)")
            if row[1] == "InventoryColor"
        )
        if not inventory_color[3]:
            return
        self.connection.execute("""
            CREATE TABLE QuiltBackPanelNullable (
                QuiltBackID INTEGER NOT NULL REFERENCES QuiltBack(ID),
                PanelNumber INTEGER NOT NULL CHECK(PanelNumber > 0),
                FabricPieceID INTEGER NOT NULL REFERENCES FabricPiece(ID),
                SourceRevision INTEGER NOT NULL CHECK(SourceRevision > 0),
                FabricName TEXT NOT NULL CHECK(length(trim(FabricName)) BETWEEN 1 AND 120),
                InventoryColor TEXT CHECK(InventoryColor IS NULL OR length(InventoryColor) <= 120),
                SourceGrain TEXT NOT NULL CHECK(SourceGrain IN ('Unknown', 'Along Length', 'Along Width')),
                SourceWidth INTEGER NOT NULL CHECK(SourceWidth > 0),
                SourceLength INTEGER NOT NULL CHECK(SourceLength > 0),
                PaletteColor TEXT NOT NULL CHECK(length(trim(PaletteColor)) BETWEEN 1 AND 32),
                CutWidth INTEGER NOT NULL CHECK(CutWidth > 0),
                CutLength INTEGER NOT NULL CHECK(CutLength > 0),
                FinishedWidth INTEGER NOT NULL CHECK(FinishedWidth > 0),
                FinishedLength INTEGER NOT NULL CHECK(FinishedLength > 0),
                GrainAxis TEXT CHECK(GrainAxis IN ('x', 'y')),
                SourceX INTEGER NOT NULL CHECK(SourceX >= 0),
                SourceY INTEGER NOT NULL CHECK(SourceY >= 0),
                X INTEGER NOT NULL CHECK(X >= 0),
                Y INTEGER NOT NULL CHECK(Y >= 0),
                PRIMARY KEY (QuiltBackID, PanelNumber)
            )
        """)
        columns = ", ".join(TABLE_COLUMNS["QuiltBackPanel"])
        values = ", ".join(
            "NULLIF(InventoryColor, '')" if name == "InventoryColor" else name
            for name in TABLE_COLUMNS["QuiltBackPanel"]
        )
        self.connection.execute(
            f"INSERT INTO QuiltBackPanelNullable ({columns}) SELECT {values} FROM QuiltBackPanel")
        self.connection.execute("DROP TABLE QuiltBackPanel")
        self.connection.execute("ALTER TABLE QuiltBackPanelNullable RENAME TO QuiltBackPanel")

    def _seed_help(self):
        self.connection.executemany(
            "INSERT INTO HelpText (TableName, FieldName, HoverText, FullText) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(TableName, FieldName) DO NOTHING",
            ((screen, name, *pair) for (screen, name), pair in default_help().items()),
        )

    def _seed_builtin_templates(self):
        if self.connection.execute(
                "SELECT 1 FROM ScreenState WHERE ScreenName='BuiltInTemplatesSeeded'").fetchone():
            return
        values = {"BlockName": "", "Description": "", "FinishedWidth": "10", "FinishedLength": "10",
                  "Scale": "100", "SeamAllowance": "1/4"}
        for name in BLOCK_TEMPLATES:
            label, suffix = name, 1
            while self.connection.execute(
                    "SELECT 1 FROM QuiltBlock b JOIN BlockTemplate t ON t.QuiltBlockID=b.ID "
                    "WHERE b.BlockName=? COLLATE NOCASE", (label,)).fetchone():
                label = f"{name} (Built-in{f' {suffix}' if suffix > 1 else ''})"
                suffix += 1
            block_id = self._insert_builtin_block(name, values, stored_name=label)
            self.connection.execute("INSERT INTO BlockTemplate VALUES (?)", (block_id,))
        self.connection.execute("INSERT INTO ScreenState VALUES ('BuiltInTemplatesSeeded', '1')")

    def _update_fabric_filter_help(self):
        hover, full = default_help()["Filter", "ScreenHelp"]
        previous = full.replace(
            "inclusive inches and respect the rectangle's recorded orientation. Modification date bounds "
            "use mm/dd/yyyy at 00:01 local time and include the boundary. Date Modified changes on "
            "any saved modification, not only use. Blank means no ",
            "inclusive inches and respect the rectangle's recorded orientation. Blank means no ",
        )
        self.connection.execute(
            "UPDATE HelpText SET FullText=? WHERE TableName='Filter' AND FieldName='ScreenHelp' "
            "AND HoverText=? AND FullText=?", (full, hover, previous),
        )

    def _update_fabric_group_help(self):
        previous = ("Set the selected position's group.",
                    "Use the same name for positions that must share fabric; leave blank to remove a group.")
        self.connection.execute(
            "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Fabric Rules' "
            "AND FieldName='Button:Apply Group' AND HoverText=? AND FullText=?",
            (*default_help()["Fabric Rules", "Button:Apply Group"], *previous),
        )

    def _update_template_help(self):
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
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Block Template' "
                "AND FieldName='ScreenHelp' AND HoverText=? AND FullText=?",
                (*default_help()["Block Template", "ScreenHelp"], *pair))

    def _migrate_sketch_save_help(self):
        old = ("Save the selected placement.", "Persist the part instance position and orientation.")
        new = default_help()["Block Sketch", "Button:Save Changes"]
        self.connection.execute(
            "UPDATE HelpText SET FieldName='Button:Save Changes', "
            "HoverText=CASE WHEN HoverText=? AND FullText=? THEN ? ELSE HoverText END, "
            "FullText=CASE WHEN HoverText=? AND FullText=? THEN ? ELSE FullText END "
            "WHERE TableName='Block Sketch' AND FieldName='Button:Save Placement' AND NOT EXISTS "
            "(SELECT 1 FROM HelpText WHERE TableName='Block Sketch' AND FieldName='Button:Save Changes')",
            (*old, new[0], *old, new[1]))

    def _update_block_sketch_help(self):
        defaults = default_help()
        circular_help = {
            ("Circular Design", "ScreenHelp"): (
                "Preview a circular block design.", "The design box is the entire empty draft block. "
                "Choose a circle or a semicircle with its flat edge at the bottom, enter its diameter "
                "and unscaled upper-left position, or drag it. Center and Bottom Center are presets. "
                "The preview shows fabric colors, a temporary grid and dividing seams through the arc "
                "center. Accept Design immediately saves the fixed pieces and placements; Cancel saves nothing."),
            ("Block Sketch", "Button:Circular Design"): (
                "Design a circle in an empty block.", "Preview a circle or semicircle and the "
                "surrounding curved pieces before saving them in an otherwise-empty draft block."),
            ("Circular Design", "Button:Center"): (
                "Center the curved shape.", "Center the circle or semicircle bounding box within the block."),
            ("Circular Design", "Button:Bottom Center"): (
                "Place the curved shape at bottom center.", "Center horizontally and align its "
                "bounding box with the block's bottom edge."),
            ("Circular Design", "Button:Accept Design"): (
                "Save the previewed pieces.", "Create the fixed pieces and placements immediately "
                "in the still-empty draft block. Cancel makes no changes."),
        }
        for key, previous in circular_help.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=? "
                "AND HoverText=? AND FullText=?", (*defaults[key], *key, *previous))
        hover, full = defaults["Draw Seam", "ScreenHelp"]
        previous_seam = full.split(" After the first point, blue circles")[0]
        self.connection.execute(
            "UPDATE HelpText SET FullText=? WHERE TableName='Draw Seam' AND FieldName='ScreenHelp' "
            "AND HoverText=? AND FullText=?", (full, hover, previous_seam))
        previous_seam = full.split(" Check Gaps outlines")[0]
        self.connection.execute(
            "UPDATE HelpText SET FullText=? WHERE TableName='Draw Seam' AND FieldName='ScreenHelp' "
            "AND HoverText=? AND FullText=?", (full, hover, previous_seam))
        previous_seam = full.split(" For a seam with bends,")[0]
        self.connection.execute(
            "UPDATE HelpText SET FullText=? WHERE TableName='Draw Seam' AND FieldName='ScreenHelp' "
            "AND HoverText=? AND FullText=?", (full, hover, previous_seam))
        old_seam = ("Create a part from empty space.",
                    "Click two boundary points of the same empty area to preview a seam, then click a triangle, "
                    "rectangle or square to fill. Endpoints snap to nearby vertices or the snap grid and boundary. "
                    "Accept Part stages the exact fixed piece. Select Empty Area can fill an existing gap without "
                    "a seam. Save Changes commits it with other sketch edits; Cancel leaves the sketch unchanged.")
        self.connection.execute(
            "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Draw Seam' AND FieldName='ScreenHelp' "
            "AND HoverText=? AND FullText=?", (*defaults["Draw Seam", "ScreenHelp"], *old_seam))
        old_quadrilateral_help = (
            "Create a part from empty space.",
            "Click two boundary points of the same empty area to preview a seam, then click a supported triangle, "
            "rectangle, square, parallelogram or rhomboid to fill. Endpoints snap to nearby vertices or the snap grid "
            "and boundary. Accept Part stages the exact fixed piece. Select Empty Area can fill an existing gap "
            "without a seam. Save Changes commits it with other sketch edits; Cancel leaves the sketch unchanged.",
        )
        self.connection.execute(
            "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Draw Seam' AND FieldName='ScreenHelp' "
            "AND HoverText=? AND FullText=?", (*defaults["Draw Seam", "ScreenHelp"], *old_quadrilateral_help))
        old_button = ("Draw a seam across empty space.",
                      "Choose two boundary points, select a triangle, rectangle or square and stage a fixed part.")
        self.connection.execute(
            "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Block Sketch' "
            "AND FieldName='Button:Draw Seam' AND HoverText=? AND FullText=?",
            (*defaults["Block Sketch", "Button:Draw Seam"], *old_button))
        old_parts = (
            "Maintain a block's part definitions.",
            "Choose one supported shape and enter its finished dimensions, color, applique setting and number per "
            "block. Applique parts are layered above and must be fully supported by base parts. Triangle a is the "
            "horizontal base; b and c meet its left and right ends. Circles and semicircles use diameter. "
            "Parallelograms use base width, perpendicular height and a positive horizontal slant offset; use Square "
            "or Rectangle for zero offset. Mirror reverses the slant. The list rounds sizes up to 1/8 inch for "
            "display only. Fabric Rules edits the block's placement grouping. Optional Bounding Box entry calculates "
            "triangle sides or diameter from finished, unscaled width and height before rotation, without seam "
            "allowance. Side Dimensions keeps existing geometry unchanged. Equilateral triangles require three equal "
            "sides; bounding-box height is calculated from width. Custom triangles are created with Draw Seam. Their "
            "side lengths are rounded display values and cannot be edited; their exact vertices define the shape.",
        )
        self.connection.execute(
            "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Block Parts' "
            "AND FieldName='ScreenHelp' AND HoverText=? AND FullText=?",
            (*defaults["Block Parts", "ScreenHelp"], *old_parts))
        hover, full = defaults["Block Parts", "ScreenHelp"]
        triangle_help = (" Custom triangles are created with Draw Seam. Their side lengths are rounded display "
                         "values and cannot be edited; their exact vertices define the shape.")
        self.connection.execute(
            "UPDATE HelpText SET FullText=? WHERE TableName='Block Parts' AND FieldName='ScreenHelp' "
            "AND HoverText=? AND FullText=?", (full, hover, full.removesuffix(triangle_help)))
        self.connection.execute(
            "UPDATE HelpText SET FullText=? WHERE TableName='Block Parts' AND FieldName='ScreenHelp' "
            "AND HoverText=? AND FullText=?", (full, hover, full.split(" Optional Bounding Box entry")[0]))
        for field, suffix in (
                ("ScreenHelp", " Equilateral triangles require three equal sides; bounding-box height is "
                 "calculated from width."),
                ("BoundingHeight", " For an equilateral triangle, height is calculated from its width.")):
            hover, full = defaults["Block Parts", field]
            old_full = full.removesuffix(triangle_help) if field == "ScreenHelp" else full
            self.connection.execute(
                "UPDATE HelpText SET FullText=? WHERE TableName='Block Parts' AND FieldName=? "
                "AND HoverText=? AND FullText=?",
                (full, field, hover, old_full.removesuffix(suffix)))
        old_screen = (
            "Arrange each part instance.",
            "Choose a part instance, enter its unscaled base position, rotation and mirror setting, or "
            "select an instance with its numbered button and drag it. Release previews alignment; "
            "Save Placement commits one move. The grid uses the common increment of base-piece dimensions "
            "and scales to the block. Base parts cannot overlap and must cover the block. Applique parts "
            "are layered above base parts and must be fully supported. Invalid drops are rejected.",
        )
        old_print = ("Print this block sketch.", "Save an HTML report; confirm before replacing an "
                     "existing file. The report includes finished shapes and bounding cut dimensions.")
        hover, full = defaults["Block Sketch", "ScreenHelp"]
        old_snap_full = full.replace(
            "nearby part corners and edges, including compatible edges of multiple parts;",
            "nearby part edges;")
        prior_full = old_snap_full.replace(
            "New instances appear as compact icons in the tray until positioned. "
            "Return to Tray lifts a selected part so it can be rotated before placing it again; "
            "Revert Part restores its saved placement when it does not conflict with staged changes. ",
            "New instances appear in the tray to the right until positioned. ",
        ).replace("using rounded bounding-box dimensions with a 1/4-inch floor.",
                  "using rounded bounding-box dimensions with a 1/8-inch floor.")
        old_grid_help = ("Choose the grid spacing.", "Auto uses the finest increment needed by unrotated "
                         "bounding-box dimensions rounded to eighths, from 1 inch down to 1/8 inch. Choose a "
                         "manual spacing to override it. The legend also shows the spacing of visible lines "
                         "when the display is thinned. This does not change part dimensions or snap spacing.")
        prior_grid = ("The grid uses the common increment of base-piece dimensions and scales to the block.")
        new_grid = ("Positions snap to a 1/8-inch unscaled grid or nearby part edges; exact shape "
                    "dimensions are retained. The grid scales with the block.")
        settings_help = (" Grid Size defaults to Auto, using rounded bounding-box dimensions with a 1/8-inch floor. "
                         "Snap Size is independent and defaults to 1/8 inch. All four block edges are snap targets. "
                         "Settings last for this sketch session.")
        previous_default = (
            hover,
            "Choose a part instance, enter its unscaled base position, rotation and mirror setting, or "
            "select an instance with its numbered button and drag it. Release previews alignment. Switch "
            "instances to stage multiple changes, then Save Changes commits them together. Print Sketch "
            "includes staged edits. Positions snap to a 1/8-inch unscaled grid or nearby part edges; exact "
            "shape dimensions are retained. The grid scales with the block. Grid Size defaults to Auto, "
            "using rounded bounding-box dimensions with a 1/8-inch floor. Snap Size is independent and "
            "defaults to 1/8 inch. All four block edges are snap targets. Settings last for this sketch "
            "session. Base parts cannot overlap and must cover the block. Applique parts are layered above "
            "base parts and must be fully supported. Invalid drops are rejected.",
        )
        previous_settings = (hover, previous_default[1].replace(settings_help, ""))
        recent_screen = (hover, previous_settings[1].replace(new_grid, prior_grid))
        prior_settings = (hover, prior_full.replace(settings_help, ""))
        prior_grid_screen = (hover, prior_settings[1].replace(new_grid, prior_grid))
        for field, old_pair in (("ScreenHelp", old_screen), ("ScreenHelp", (hover, prior_full)),
                                ("ScreenHelp", (hover, old_snap_full)),
                                ("ScreenHelp", previous_default), ("GridSize", old_grid_help),
                                ("ScreenHelp", recent_screen), ("ScreenHelp", prior_settings),
                                ("ScreenHelp", prior_grid_screen),
                                ("ScreenHelp", previous_settings),
                                ("Button:Print Sketch", old_print)):
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Block Sketch' "
                "AND FieldName=? AND HoverText=? AND FullText=?",
                (*defaults["Block Sketch", field], field, *old_pair))
        previous = {
            "Block Parts": (
                "Choose one supported shape and enter its finished dimensions, color and number per block. "
                "Triangle a is the horizontal base; b and c meet its left and right ends. Circles and "
                "semicircles use diameter. The list rounds sizes up to 1/8 inch for display only. "
                "Fabric Rules edits the block's placement grouping.",
            ),
            "Block Sketch": (
                "Choose a part instance, enter its unscaled base position, rotation and mirror setting, "
                "then Save Placement. The displayed sketch uses the block scale. Approval requires no "
                "overlap, gaps or out-of-bounds areas.",
            ),
        }
        for screen, pairs in previous.items():
            for old_full in pairs:
                hover, full = defaults[screen, "ScreenHelp"]
                self.connection.execute(
                    "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? "
                    "AND FieldName='ScreenHelp' AND FullText=?",
                    (hover, full, screen, old_full),
                )

    def _upgrade_margin_help(self):
        defaults = default_help()
        screen_hover, screen_full = defaults["Quilt Backs", "ScreenHelp"]
        previous_screen_full = screen_full.replace(
            "Enter the quilt size, separate top/bottom and side overhang margins, and one seam allowance. ",
            "Enter the quilt size, equal overhang margin and one seam allowance for the entire back. ",
        )
        for field, old_pair in (
            ("ScreenHelp", (screen_hover, previous_screen_full)),
            ("Margin", ("Set the same overhang on all four sides.",
                        "Backing target width and length each add twice this value to the quilt dimensions.")),
        ):
            hover, full = defaults["Quilt Backs", field]
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName='Quilt Backs' "
                "AND FieldName=? AND HoverText=? AND FullText=?",
                (hover, full, field, *old_pair),
            )

    def _update_back_maintenance_help(self):
        previous = {
            "ScreenHelp": (
                "Plan, sketch and record rectangular quilt-back panels.",
                "Enter the quilt size, separate top/bottom and side overhang margins, and one seam allowance. "
                "Available rectangles initially follow the Fabric working list. Use Named Selection applies "
                "a saved Fabric selection or restores the Fabric working list; Select Highlighted restricts "
                "the source list independently. Highlight specific rectangles, or leave "
                "none highlighted to use all listed available rectangles, and generate layouts up "
                "to twenty panels. A source may supply multiple panels when a nonoverlapping shelf cut fits. "
                "Ranked alternatives favor minimum panel sizes, consistent grain, fewer parts and smaller "
                "source pieces. Source pieces are not rotated. Set a controlled sketch color per selected fabric; the "
                "legend also shows its inventory color description. Saving a draft does not change inventory. "
                "Confirm Cuts asks the operator to report any reusable remainder; source retirement and "
                "remnant creation are committed together. The Saved Plans controls filter, select and sort "
                "saved backs independently of fabric and candidate plans. Displayed measurements are rounded "
                "to three decimal places; planning and printed plans retain exact stored precision.",
            ),
            "Button:Select Highlighted": (
                "Restrict the adjacent list to highlighted records.",
                "Restrict the source fabric list or saved plans list, according to "
                "which button is used. Neither changes the Fabric working list.",
            ),
            "Button:Save Draft": BUTTON_HELP["Save Draft"],
            "Button:Filter": SCREEN_HELP["Quilt Backs Filter"],
            "Button:Sort": SCREEN_HELP["Quilt Backs Sort"],
            "Button:Set Selection": ("Save or recall a working-list snapshot.", SCREEN_HELP["Quilt Backs Set"][1]),
            "Button:Reset Selection": BUTTON_HELP["Reset Selection"],
        }
        defaults = default_help()
        for field, pair in previous.items():
            pairs = [pair]
            if field == "ScreenHelp":
                pairs.append((pair[0], pair[1].replace(
                    "Enter the quilt size, separate top/bottom and side overhang margins, and one seam allowance. ",
                    "Enter the quilt size, equal overhang margin and one seam allowance for the entire back. ",
                )))
            for old_pair in pairs:
                self.connection.execute(
                    "UPDATE HelpText SET HoverText = ?, FullText = ? WHERE TableName = 'Quilt Backs' "
                    "AND FieldName = ? AND HoverText = ? AND FullText = ?",
                    (*defaults["Quilt Backs", field], field, *old_pair),
                )

    def _update_back_remnant_help(self):
        previous = {
            "RemainingWidth": (
                "Enter the reusable remainder width.",
                "Enter the measured width in the source's recorded orientation, "
                "or leave both remainder dimensions blank if consumed.",
            ),
            "RemainingLength": (
                "Enter the reusable remainder length.",
                "Enter the measured length in the source's recorded orientation, "
                "or leave both remainder dimensions blank if consumed.",
            ),
            "Button:Preview Sketch": BUTTON_HELP["Preview Sketch"],
            "Button:Confirm Cuts": BUTTON_HELP["Confirm Cuts"],
        }
        defaults = default_help()
        for field, pair in previous.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText = ?, FullText = ? WHERE TableName = 'Quilt Backs' "
                "AND FieldName = ? AND HoverText = ? AND FullText = ?",
                (*defaults["Quilt Backs", field], field, *pair),
            )

    def _update_help_editor_help(self):
        previous = {
            "ScreenHelp": (
                "Read detailed help without leaving the current operation.",
                "This window shows the selected control's Full Text or the current screen's ScreenHelp "
                "entry. Close it to resume the underlying operation without losing edits. Choosing a "
                "navigation destination instead closes unfinished dialogs and resets unsaved forms after "
                "confirmation. Already committed changes are retained.",
            ),
            "HelpContent": (
                "Detailed help for the selected screen or control.",
                "Read-only Full Text from the selected HelpText record. Close this window to resume your work.",
            ),
        }
        defaults = default_help()
        for field, pair in previous.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText = ?, FullText = ? WHERE TableName = 'Screen Help' "
                "AND FieldName = ? AND HoverText = ? AND FullText = ?",
                (*defaults["Screen Help", field], field, *pair),
            )

    def _update_print_replacement_help(self):
        previous = {
            ("Block Sketch", "Button:Print Sketch"): (
                "Print this block sketch.",
                "Save an HTML report at a new filename; the report includes finished shapes and bounding cut dimensions.",
            ),
            ("Quilt Backs", "Button:Print Plan"): (
                "Print the sketch and assembly legend.",
                "Save an HTML plan to a new filename; the report includes target dimensions, seam allowance, "
                "panel cut sizes, colors and grain.",
            ),
        }
        defaults = default_help()
        for (screen, field), pair in previous.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText = ?, FullText = ? WHERE TableName = ? "
                "AND FieldName = ? AND HoverText = ? AND FullText = ?",
                (*defaults[screen, field], screen, field, *pair),
            )

    def _upgrade_quilt_help(self):
        previous = {
            ("Eligible Fabrics", "ScreenHelp"): (
                "Review fabrics matching a block part's color value range.",
                "Choose a part to list value-eligible available fabric in the Fabric working "
                "selection. Map inventory colors on the Quilt screen; planning also checks "
                "those mappings and the size of each piece."),
            ("Eligible Fabrics", "BlockPartChoice"): (
                "Choose a block part.", "Select a part to see available fabric pieces "
                "that match its optional color value range."),
            ("Quilt", "Button:Eligible Fabrics"): (
                "Review fabric values for a block part.", "Choose an approved block, then "
                "review available pieces matching each part's color value range."),
            ("Quilt", "PartColor"): (
                "Enter part color.", "Enter the part color for this block or part. "
                "This is a system-generated protected list. The values are used in internal "
                "program logic and changing values can interfere with program operation. "
                "The user may change the default value using the DropDown system."),
            ("Quilt", "ScreenHelp"): (
                "Compose a quilt and plan its cuts.",
                "Create or select a quilt; choose approved block versions and their quantities. "
                "Map each part color to one or more inventory color values, then choose Plan Quilt. "
                "Plans pack conservative cut bounding rectangles, can report shortages and do not "
                "reserve or change inventory. Existing plans are snapshots; regenerate after changes. "
                "Available sources follow the Fabric working list. Eligible Fabrics lists pieces "
                "matching a selected part's optional color value range. Choose Entire Quilt or By Block, "
                "then Print Quilt Plan to print the saved plan."),
        }
        defaults = default_help()
        for (screen, field), old_pair in previous.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=? "
                "AND HoverText=? AND FullText=?",
                (*defaults[screen, field], screen, field, *old_pair))

    def _update_quilt_layout_tray_help(self):
        previous = {
            ("Edit Quilt Layout", "ScreenHelp"): (
                "Edit one saved block layout.",
                "Select a block, enter its position and rotation, and apply it. "
                "Drafts can have gaps, overlaps or blocks outside the target."),
            ("Edit Quilt Layout", "QuiltLayoutBlocks"): (
                "Select a block instance.", "Choose one block to edit its position and rotation."),
            ("Quilt Layout Plans", "ScreenHelp"): (
                "Generate and select numbered block layouts.",
                "Enter target dimensions, generate layouts, select plans to sketch or edit a draft. "
                "Layouts are independent of fabric cutting plans."),
        }
        defaults = default_help()
        for (screen, field), old_pair in previous.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=? "
                "AND HoverText=? AND FullText=?",
                (*defaults[screen, field], screen, field, *old_pair))

    def _update_quilt_rotation_help(self):
        screen, field = "Edit Quilt Layout", "Rotation"
        self.connection.execute(
            "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=? "
            "AND HoverText=? AND FullText=?",
            (*default_help()[screen, field], screen, field, "Choose a block rotation.", "Choose 0 or 90 degrees."))

    def _update_quilt_plan_management_help(self):
        previous = {
            ("Quilt Layout Plans", "ScreenHelp"): (
                "Generate and select numbered block layouts.",
                "Plans belong to the Active Quilt selected on the Quilt screen. Enter target "
                "dimensions, generate layouts, select plans to sketch or edit a draft. "
                "Layouts are independent of fabric cutting plans."),
            ("Quilt Layout Plans", "QuiltLayoutList"): (
                "Select numbered layout plans.", "Highlight one or more plans to sketch, "
                "or one plan to edit. Older quilt revisions are identified."),
        }
        defaults = default_help()
        for (screen, field), old_pair in previous.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=? "
                "AND HoverText=? AND FullText=?",
                (*defaults[screen, field], screen, field, *old_pair))

    def _update_interactive_quilt_help(self):
        previous = {
            ("Quilt Layout Plans", "ScreenHelp"): (
                "Generate and select numbered block layouts.",
                "Plans belong to the Active Quilt selected on the Quilt screen. Enter target "
                "dimensions, generate layouts, select plans to sketch or edit a draft. Saved plans "
                "keep their original block counts. New Blank Plan uses all current blocks in its "
                "tray. Delete Selected Plan permanently removes one plan after confirmation. "
                "Layouts are independent of fabric cutting plans."),
            ("Quilt Layout Plans", "Button:Sketch Selected"): (
                "Sketch selected layouts.", "Highlight one or more plans to compare numbered sketches."),
            ("Quilt Layout Plans", "Button:Delete Selected Plan"): (
                "Permanently delete one highlighted layout plan.",
                "Confirm deletion of one plan. This does not change the quilt, its blocks, "
                "cutting plans or other layout plans."),
            ("Quilt Layout Plans", "QuiltLayoutList"): (
                "Select numbered layout plans.", "Highlight one or more plans to sketch, "
                "or one plan to edit or delete. Each plan shows its saved block count; "
                "older quilt revisions are identified. New Blank Plan uses current quilt blocks."),
        }
        defaults = default_help()
        for (screen, field), old_pair in previous.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=? "
                "AND HoverText=? AND FullText=?",
                (*defaults[screen, field], screen, field, *old_pair))

    def _update_quilt_dimensions_help(self):
        previous = {
            ("Quilt Layout Plans", "QuiltWidth"): (
                "Enter the quilt's finished width in inches.",
                "The planned back adds the same margin on both sides. Use the supported exact inch formats."),
            ("Quilt Layout Plans", "QuiltLength"): (
                "Enter the quilt's finished length in inches.",
                "The planned back adds the same margin at both ends. Use the supported exact inch formats."),
            ("Quilt", "Button:Add Quilt"): (
                "Save a new quilt project.", "Enter a name and create an independent quilt."),
            ("Quilt", "ScreenHelp"): (
                "Compose a quilt and plan its cuts.",
                "Create or select a quilt; choose approved block versions and their quantities. "
                "Map each part color to one or more inventory color values, then choose Plan Quilt. "
                "Plans pack conservative cut bounding rectangles, can report shortages and do not "
                "reserve or change inventory. Existing plans are snapshots; regenerate after changes. "
                "Available sources follow the Fabric working list. Eligible Fabrics assigns pieces "
                "to groups or individual ungrouped positions; Legacy rules assign by part. "
                "Unassigned positions may use any otherwise matching piece. Choose Entire Quilt or By Block, "
                "then Print Quilt Plan to print the saved plan."),
        }
        defaults = default_help()
        for (screen, field), old_pair in previous.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=? "
                "AND HoverText=? AND FullText=?",
                (*defaults[screen, field], screen, field, *old_pair))

    def _update_quilt_color_help(self):
        previous = {
            ("Quilt", "PartColor"): (
                "Choose a part color used in this quilt.",
                "Only colors used by parts in the quilt's added blocks are shown. "
                "Map each color to one or more inventory colors; mappings apply quilt-wide."),
            ("Quilt", "InventoryColor"): (
                "Select a fabric inventory color.",
                "Map each part color to one or more inventory colors. "
                "This is a dynamic list whose values come directly from the data. "
                "This list does not use the DropDown system for setting or updating values."),
            ("Block Parts", "PartColor"): (
                "Enter part color.", "Enter the part color for this block or part. "
                "This is a system-generated protected list. The values are used in internal "
                "program logic and changing values can interfere with program operation. "
                "The user may change the default value using the DropDown system."),
            ("Add Item", "ScreenHelp"): (
                "Add a fabric choice without saving the fabric form.",
                "Enter one nonblank choice and choose Add Item. The choice is saved immediately and "
                "selected in the Fabric form, but no fabric record is saved. Optionally set it as the default "
                "and clear other defaults for this list. Cancel restores the previous "
                "choice. Navigation abandons unfinished input after confirmation; a successfully saved "
                "choice is not removed when later fabric edits are discarded."),
            ("Add Item", "Button:Add Item"): (
                "Save a choice for the selected fabric field.",
                "Enter a nonblank item up to 120 characters. Existing names differing only in ASCII case or "
                "surrounding spaces reuse the stored spelling. Fixed direction and status choices cannot be extended."),
        }
        defaults = default_help()
        for (screen, field), old_pair in previous.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName=? "
                "AND HoverText=? AND FullText=?",
                (*defaults[screen, field], screen, field, *old_pair))

    def _seed_errors(self):
        for row in self.connection.execute("SELECT * FROM ErrorText ORDER BY ErrorTextID").fetchall():
            causes, fixes = TROUBLESHOOTING.get(
                row["MessageKey"], (row["Description"], row["ResolutionText"]),
            )
            self.connection.execute(
                "INSERT INTO ErrorMessage (ID, ErrorText, LikelyCause, Description) VALUES (?, ?, ?, ?)",
                (row["ErrorTextID"], row["MessageTemplate"], causes, fixes),
            )
        self.connection.executemany(
            "INSERT INTO ErrorMessage (ErrorText, LikelyCause, Description) VALUES (?, ?, ?)",
            STARTUP_MESSAGES,
        )

    def _update_conflict_reference(self):
        self.connection.execute(
            "UPDATE ErrorMessage SET LikelyCause = ?, Description = ? "
            "WHERE ID = (SELECT ErrorTextID FROM ErrorText WHERE MessageKey = 'Conflict') "
            "AND ErrorText = (SELECT MessageTemplate FROM ErrorText WHERE MessageKey = 'Conflict') "
            "AND LikelyCause = ? AND Description = ?",
            (*TROUBLESHOOTING["Conflict"], *OLD_CONFLICT_REFERENCE),
        )

    def error_rows(self, filters=None, selected_ids=None, sort=None):
        values = {field.name: "" for field in ERROR_FILTER_FIELDS} if filters is None else filters
        clean = validate_fields(ERROR_FILTER_FIELDS, values)
        order = self.load_sort("ErrorMessageSort") if sort is None else normalize_sort(sort, ERROR_COLUMNS)
        clauses, args = [], []
        for name, value in clean.items():
            if value:
                clauses.append(f'instr(lower("{name}"), lower(?)) > 0')
                args.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        sql_order = ", ".join(f'"{name}" COLLATE NOCASE {direction}' for name, direction in order)
        rows = [dict(row) for row in self.connection.execute(
            f"SELECT * FROM ErrorMessage{where} ORDER BY {sql_order}", args,
        )]
        if selected_ids is not None:
            allowed = set(selected_ids)
            rows = [row for row in rows if row["ID"] in allowed]
        return rows

    def get_error(self, message_id):
        row = self.connection.execute("SELECT * FROM ErrorMessage WHERE ID = ?", (message_id,)).fetchone()
        if row is None:
            raise FieldError("MissingRecord", "ErrorMessage")
        return dict(row)

    def save_error(self, values, message_id=None, previous=None):
        clean = validate_fields(ERROR_FIELDS, values)
        if message_id is not None:
            previous = validate_fields(ERROR_FIELDS, previous if previous is not None else {})
        with self.connection:
            if message_id is None:
                return self.connection.execute(
                    "INSERT INTO ErrorMessage (ErrorText, LikelyCause, Description) VALUES (?, ?, ?)",
                    tuple(clean.values()),
                ).lastrowid
            self.get_error(message_id)
            cursor = self.connection.execute(
                "UPDATE ErrorMessage SET ErrorText = ?, LikelyCause = ?, Description = ? "
                "WHERE ID = ? AND ErrorText = ? AND LikelyCause = ? AND Description = ?",
                (*clean.values(), message_id, *(previous[field.name] for field in ERROR_FIELDS)),
            )
            if cursor.rowcount != 1:
                raise FieldError("Conflict", "ErrorMessage")
        return message_id

    def delete_error(self, message_id, previous):
        previous = validate_fields(ERROR_FIELDS, previous)
        with self.connection:
            self.get_error(message_id)
            cursor = self.connection.execute(
                "DELETE FROM ErrorMessage WHERE ID = ? AND ErrorText = ? AND LikelyCause = ? "
                "AND Description = ?",
                (message_id, *(previous[field.name] for field in ERROR_FIELDS)),
            )
            if cursor.rowcount != 1:
                raise FieldError("Conflict", "ErrorMessage")

    def help_record(self, screen, name):
        row = self.connection.execute(
            "SELECT * FROM HelpText WHERE TableName = ? AND FieldName = ?",
            (screen, name),
        ).fetchone()
        if row is None:
            raise MissingHelp(screen, name)
        return dict(row)

    def help_pair(self, screen, name):
        row = self.help_record(screen, name)
        hover, full = row["HoverText"], row["FullText"]
        if (screen, name) in DYNAMIC_LIST_HELP:
            notice = ("This is a dynamic list whose values come directly from the data. "
                      "This list does not use the DropDown system for setting or updating values.")
            if notice not in full:
                full = f"{full} {notice}"
        elif (screen, name) in PROTECTED_LIST_HELP:
            notice = ("This is a system-generated protected list. The values are used in internal "
                      "program logic and changing values can interfere with program operation. "
                      "The user may change the default value using the DropDown system.")
            if notice not in full:
                full = f"{full} {notice}"
        elif screen == "DropDown" and name == "ScreenHelp":
            notice = ("Only supported lists appear here. Dynamic menus whose values are determined "
                      "by data are outside the DropDown system. UserModified is read-only. Protected "
                      "items can only have their default changed, after confirmation.")
            if notice not in full:
                full = f"{full} {notice}"
            notice = ("Choose Show Everything in Table Name to view all dropdown rows. "
                      "Select a specific table and field to add an item.")
            if notice not in full:
                full = f"{full} {notice}"
        return hover, full

    def help_rows(self, filters=None, selected_ids=None, sort=None):
        values = {field.name: "" for field in HELP_FILTER_FIELDS} if filters is None else filters
        clean = validate_fields(HELP_FILTER_FIELDS, values)
        order = self.load_sort("HelpTextSort") if sort is None else normalize_sort(sort, HELP_COLUMNS)
        clauses, args = [], []
        for name, value in clean.items():
            if value:
                if name == "RichText":
                    clauses.append("RichText = ?")
                    args.append(int(value == "True"))
                elif name == "FieldName":
                    clauses.append("(instr(lower(FieldName), lower(?)) > 0 OR "
                                   "instr(lower(replace(FieldName, 'FabricPattern', 'Fabric Pattern')), lower(?)) > 0)")
                    args.extend((value, value))
                else:
                    clauses.append(f'instr(lower("{name}"), lower(?)) > 0')
                    args.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        sql_order = ", ".join(f'"{name}" COLLATE NOCASE {direction}' for name, direction in order)
        rows = [dict(row) for row in self.connection.execute(
            f"SELECT * FROM HelpText{where} ORDER BY {sql_order}", args,
        )]
        for row in rows:
            row["RichText"] = "True" if row["RichText"] else "False"
        if selected_ids is not None:
            allowed = set(selected_ids)
            rows = [row for row in rows if row["ID"] in allowed]
        return rows

    def save_help(self, help_id, values, previous):
        values = dict(values)
        if values.get("RichText") in (False, True, 0, 1):
            values["RichText"] = "True" if values["RichText"] else "False"
        clean = validate_fields(HELP_FIELDS, values)
        rich_text = int(clean["RichText"] == "True")
        previous_rich_text = int(previous["RichText"] in (True, 1, "True", "1"))
        with self.connection:
            row = self.connection.execute("SELECT * FROM HelpText WHERE ID = ?", (help_id,)).fetchone()
            if row is None:
                raise FieldError("MissingRecord", "HelpText")
            if any(clean[name] != row[name] for name in ("TableName", "FieldName")):
                raise FieldError("Choice", "FieldName")
            cursor = self.connection.execute(
                "UPDATE HelpText SET HoverText = ?, FullText = ?, RichText = ? WHERE ID = ? "
                "AND HoverText = ? AND FullText = ? AND RichText = ?",
                (clean["HoverText"], clean["FullText"], rich_text, help_id,
                 previous["HoverText"], previous["FullText"], previous_rich_text),
            )
            if cursor.rowcount != 1:
                raise FieldError("Conflict", "HelpText")

    def _seed_dropdowns(self):
        from .blocks import COLORS
        self.connection.executemany(
            "INSERT OR IGNORE INTO Dropdown (TableName, FieldName, ListItem, UserModified) "
            "VALUES ('Block Parts', 'PartColor', ?, 1)", ((color,) for color in COLORS))
        for name, field in DROPDOWN_FIELDS.items():
            if field.kind == "dropdown":
                for row in self.connection.execute(f'SELECT DISTINCT "{name}" FROM FabricPiece ORDER BY ID'):
                    if row[0]:
                        self._dropdown_item(name, row[0])
        self._seed_system_dropdowns()

    def _seed_system_dropdowns(self):
        for (table_name, field_name), (items, default) in SYSTEM_DROPDOWNS.items():
            self.connection.execute(
                "UPDATE Dropdown SET UserModified = 0 WHERE TableName = ? AND FieldName = ?",
                (table_name, field_name),
            )
            placeholders = ", ".join("?" for _ in items)
            self.connection.execute(
                f"UPDATE Dropdown SET Def = 0 WHERE TableName = ? AND FieldName = ? "
                f"AND ListItem NOT IN ({placeholders})",
                (table_name, field_name, *items),
            )
            self.connection.execute(
                f"UPDATE Dropdown SET Use = 1 WHERE TableName = ? AND FieldName = ? "
                f"AND ListItem IN ({placeholders})",
                (table_name, field_name, *items),
            )
            current_defaults = self.connection.execute(
                "SELECT ListItem FROM Dropdown WHERE TableName = ? AND FieldName = ? "
                "AND Def = 1 AND Use = 1", (table_name, field_name),
            ).fetchall()
            keep_default = any(row["ListItem"] in items for row in current_defaults)
            for item in items:
                if not item:
                    continue
                self.connection.execute(
                    "INSERT OR IGNORE INTO Dropdown "
                    "(TableName, FieldName, ListItem, Def, Use, UserModified) VALUES (?, ?, ?, ?, 1, 0)",
                    (table_name, field_name, item,
                     int(not keep_default and bool(default) and item == default)),
                )


    def _dropdown_item(self, name, value, reactivate=False):
        field = DROPDOWN_FIELDS.get(name)
        if field is None:
            raise FieldError("Choice", "FieldName")
        if field.kind != "dropdown":
            raise FieldError("Database", "ListItem", detail="This system list is protected.")
        clean = validate_fields((field,), {name: value})[name]
        if clean.casefold() == ADD_ITEM.casefold():
            raise FieldError("Choice", name)
        row = self.connection.execute(
            "SELECT ID, ListItem FROM Dropdown WHERE TableName = 'FabricPiece' AND FieldName = ? "
            "AND ListItem = ? COLLATE NOCASE", (name, clean),
        ).fetchone()
        if row is not None:
            if reactivate:
                self.connection.execute(
                    "UPDATE Dropdown SET Use = 1, Def = 0 WHERE ID = ? AND Use = 0",
                    (row["ID"],),
                )
            return row["ListItem"]
        self.connection.execute(
            "INSERT INTO Dropdown (TableName, FieldName, ListItem, UserModified) "
            "VALUES ('FabricPiece', ?, ?, 1)",
            (name, clean),
        )
        return clean

    def add_dropdown_item(self, name, value, default=False, clear_other_defaults=False):
        if not isinstance(value, str) or not value.strip():
            raise FieldError("Required", name)
        if value.strip().casefold() == self.dropdown_placeholder(name).casefold():
            raise FieldError("Choice", name)
        with self._write_transaction():
            stored = self._dropdown_item(name, value, reactivate=True)
            if default:
                if clear_other_defaults:
                    self.connection.execute(
                        "UPDATE Dropdown SET Def = 0 WHERE TableName = 'FabricPiece' AND FieldName = ?",
                        (name,),
                    )
                self.connection.execute(
                    "UPDATE Dropdown SET Def = 1 WHERE TableName = 'FabricPiece' AND FieldName = ? "
                    "AND ListItem = ? COLLATE NOCASE", (name, stored),
                )
            return stored

    def add_dropdown_choice(self, table_name, field_name, value):
        if (table_name, field_name) in SYSTEM_DROPDOWNS:
            raise FieldError("Database", "ListItem", detail="This system list is protected.")
        if table_name == "FabricPiece" and field_name in DROPDOWN_FIELDS:
            return self.add_dropdown_item(field_name, value)
        if field_name not in DROPDOWN_SCOPE_FIELDS.get(table_name, ()):
            raise FieldError("Choice", "FieldName")
        clean = validate_fields((Field("ListItem", required=True),), {"ListItem": value})["ListItem"]
        if clean.casefold() == ADD_ITEM.casefold():
            raise FieldError("Choice", "ListItem")
        if clean.casefold() == f"choose {field_name}".casefold():
            raise FieldError("Choice", "ListItem")
        with self.connection:
            row = self.connection.execute(
                "SELECT ID, ListItem FROM Dropdown WHERE TableName = ? AND FieldName = ? "
                "AND ListItem = ? COLLATE NOCASE", (table_name, field_name, clean),
            ).fetchone()
            if row is not None:
                self.connection.execute("UPDATE Dropdown SET Use = 1 WHERE ID = ?", (row["ID"],))
                return row["ListItem"]
            self.connection.execute(
                "INSERT INTO Dropdown (TableName, FieldName, ListItem, UserModified) "
                "VALUES (?, ?, ?, 1)",
                (table_name, field_name, clean),
            )
        return clean

    def has_dropdown_list(self, table_name, field_name):
        return field_name in DROPDOWN_SCOPE_FIELDS.get(table_name, ())

    def dropdown_placeholder(self, name):
        if name != "FabricPattern":
            return f"Choose {name}"
        used = {row[0].casefold() for row in self.connection.execute(
            "SELECT ListItem FROM Dropdown WHERE TableName = 'FabricPiece' AND FieldName = ?", (name,))}
        base = "Choose Fabric Pattern"
        candidate = base
        index = 2
        while candidate.casefold() in used:
            candidate = f"{base} ({index})"
            index += 1
        return candidate

    def dropdown_items(self, table_name, field_name):
        if not self.has_dropdown_list(table_name, field_name):
            raise FieldError("Choice", "FieldName")
        rows = self.connection.execute(
            "SELECT ListItem FROM Dropdown WHERE TableName = ? AND FieldName = ? AND Use = 1 "
            "AND ListItem != '' ORDER BY ListItem COLLATE NOCASE",
            (table_name, field_name),
        )
        values = [row["ListItem"] for row in rows]
        if (table_name, field_name) in SYSTEM_DROPDOWNS:
            allowed = SYSTEM_DROPDOWNS[table_name, field_name][0]
            values = [value for value in values if value in allowed]
        return tuple(values)

    def _validate_fields(self, fields, values, table_name):
        choices = {
            field.name: self.dropdown_items(table_name, field.name)
            for field in fields if self.has_dropdown_list(table_name, field.name)
        }
        return validate_fields(fields, values, choices)

    def other_dropdown_defaults(self, table_name, field_name, item_id=None, item_value=None):
        return self.connection.execute(
            "SELECT 1 FROM Dropdown WHERE TableName = ? AND FieldName = ? AND Def = 1 "
            "AND (? IS NULL OR ID != ?) AND (? IS NULL OR ListItem != ? COLLATE NOCASE) LIMIT 1",
            (table_name, field_name, item_id, item_id, item_value, item_value),
        ).fetchone() is not None

    def fabric_colors(self):
        return tuple(row["Color"] for row in self.connection.execute(
            "SELECT DISTINCT Color FROM FabricPiece WHERE Color IS NOT NULL AND trim(Color) != '' "
            "ORDER BY Color COLLATE NOCASE",
        ))

    def dropdown_rows(self, name, filters=None, selected_ids=None, sort=None, table_name="FabricPiece",
                      include_inactive=False):
        all_rows = (table_name, name) == ALL_DROPDOWN_SCOPE
        if not all_rows and (table_name not in DROPDOWN_SCOPE_FIELDS
                             or name not in DROPDOWN_SCOPE_FIELDS[table_name]):
            raise FieldError("Choice", "FieldName")
        values = {field.name: "" for field in DROPDOWN_FILTER_FIELDS} if filters is None else filters
        clean = self._validate_fields(DROPDOWN_FILTER_FIELDS, values, "DropDown Filter")
        sort_key = "DropDownAllSort" if all_rows else "DropDownSort"
        order = self.load_sort(sort_key) if sort is None else normalize_sort(sort, DROPDOWN_COLUMNS)
        clauses, args = ([], []) if all_rows else (["TableName = ?", "FieldName = ?"], [table_name, name])
        if not include_inactive:
            clauses.append("Use = 1")
        if clean["ListItem"]:
            clauses.append("instr(lower(ListItem), lower(?)) > 0")
            args.append(clean["ListItem"])
        if clean["Default"]:
            clauses.append("Def = ?")
            args.append(int(clean["Default"] == "Yes"))
        sql_order = ", ".join(
            f'"{field}"{" COLLATE NOCASE" if field in ("TableName", "FieldName", "ListItem") else ""} {direction}'
            for field, direction in order
        )
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = [dict(row) for row in self.connection.execute(
            "SELECT * FROM Dropdown" + where + f" ORDER BY {sql_order}", args,
        )]
        if selected_ids is not None:
            allowed = set(selected_ids)
            rows = [row for row in rows if row["ID"] in allowed]
        return rows

    def dropdown_default(self, name, table_name="FabricPiece"):
        allowed = SYSTEM_DROPDOWNS.get((table_name, name), (None,))[0]
        for row in self.connection.execute(
                "SELECT ListItem FROM Dropdown WHERE TableName = ? AND FieldName = ? "
                "AND Def = 1 AND Use = 1 AND ListItem != '' ORDER BY ID",
                (table_name, name)):
            if allowed is None or row["ListItem"] in allowed:
                return row["ListItem"]
        return None

    def dropdown_choices(self, name, table_name="FabricPiece"):
        rows = self.dropdown_rows(name, sort=(("ID", "asc"),), table_name=table_name)
        if (table_name, name) in SYSTEM_DROPDOWNS:
            allowed = SYSTEM_DROPDOWNS[table_name, name][0]
            rows = [row for row in rows if row["ListItem"] in allowed]
        rows = [row for row in rows if row["ListItem"]]
        default_row = next((row for row in rows if row["Def"]), None)
        remaining = sorted(
            (row["ListItem"] for row in rows if row is not default_row),
            key=str.casefold,
        )
        leading = (default_row["ListItem"],) if default_row is not None else ()
        choices = (*leading, *remaining)
        if table_name == "FabricPiece" and name in DROPDOWN_FIELDS and DROPDOWN_FIELDS[name].kind == "dropdown":
            choices = ((*leading, ADD_ITEM, *remaining) if leading
                       else (ADD_ITEM, *remaining))
        return choices

    def get_dropdown(self, item_id):
        row = self.connection.execute("SELECT * FROM Dropdown WHERE ID = ?", (item_id,)).fetchone()
        if row is None:
            raise FieldError("MissingRecord", "DropdownID")
        return dict(row)

    def save_dropdown(self, table_name, field_name, value, default, use, item_id=None, original=None,
                      clear_other_defaults=False):
        if field_name not in DROPDOWN_SCOPE_FIELDS.get(table_name, ()):
            raise FieldError("Choice", "FieldName")
        adding = item_id is None
        flag_choices = ((0, 1) if adding else (None, 0, 1))
        if default not in flag_choices or use not in flag_choices:
            raise FieldError("Required" if adding and (default is None or use is None) else "Choice",
                             "Def" if default not in flag_choices else "Use")
        with self._write_transaction():
            row = None if adding else self.get_dropdown(item_id)
            protected = (table_name, field_name) in SYSTEM_DROPDOWNS or (
                row is not None and not row["UserModified"])
            if adding and (table_name, field_name) in SYSTEM_DROPDOWNS:
                raise FieldError("Database", "ListItem", detail="This system list is protected.")
            if row is not None:
                if original != row:
                    raise FieldError("Conflict", "DropdownID")
                if (row["TableName"], row["FieldName"]) != (table_name, field_name):
                    raise FieldError("Choice", "FieldName")
            clean = validate_fields((Field("ListItem", required=adding),), {"ListItem": value})["ListItem"]
            if not clean and row is not None:
                clean = row["ListItem"]
            if protected and row is not None and (
                    clean != row["ListItem"] or (use is not None and use != row["Use"])):
                raise FieldError("Database", "ListItem", detail="Only the default may be changed for a protected item.")
            if (protected and (table_name, field_name) in SYSTEM_DROPDOWNS
                    and clean not in SYSTEM_DROPDOWNS[table_name, field_name][0]):
                raise FieldError("Database", "ListItem", detail="This value is not a supported system choice.")
            if clean.casefold() == ADD_ITEM.casefold():
                raise FieldError("Choice", "ListItem")
            placeholder = (self.dropdown_placeholder(field_name) if table_name == "FabricPiece"
                           else f"Choose {field_name}")
            if clean.casefold() == placeholder.casefold():
                raise FieldError("Choice", "ListItem")
            if table_name == "FabricPiece" and field_name in DROPDOWN_FIELDS and (
                    clean or row is None or row["ListItem"] != ""):
                field = DROPDOWN_FIELDS[field_name]
                clean = validate_fields((field,), {field_name: clean})[field_name]
            target_default = default if default is not None else row["Def"] if row else 0
            target_use = use if use is not None else row["Use"] if row else 1
            if target_use == 0 and default is None:
                target_default = 0
            if target_default == 1 and target_use != 1:
                raise FieldError("Choice", "Def")
            duplicate = self.connection.execute(
                "SELECT ID FROM Dropdown WHERE TableName = ? AND FieldName = ? "
                "AND ListItem = ? COLLATE NOCASE AND ID != ?",
                (table_name, field_name, clean, item_id if item_id is not None else -1),
            ).fetchone()
            if duplicate:
                raise FieldError("Database", "ListItem", detail="A dropdown item with this name already exists.")
            if target_default == 1 and clear_other_defaults:
                self.connection.execute(
                    "UPDATE Dropdown SET Def = 0 WHERE TableName = ? AND FieldName = ? AND ID != ?",
                    (table_name, field_name, item_id if item_id is not None else -1),
                )
            if adding:
                cursor = self.connection.execute(
                    "INSERT INTO Dropdown (TableName, FieldName, ListItem, Def, Use, UserModified) "
                    "VALUES (?, ?, ?, ?, ?, 1)",
                    (table_name, field_name, clean, target_default, target_use),
                )
                item_id = cursor.lastrowid
            else:
                self.connection.execute(
                    "UPDATE Dropdown SET ListItem = ?, Def = ?, Use = ? WHERE ID = ?",
                    (clean, target_default, target_use, item_id),
                )
            multiple_defaults = target_default == 1 and self.connection.execute(
                "SELECT count(*) FROM Dropdown WHERE TableName = ? AND FieldName = ? AND Def = 1",
                (table_name, field_name),
            ).fetchone()[0] > 1
            return item_id, multiple_defaults

    def delete_dropdown(self, item_id, original):
        with self._write_transaction():
            row = self.get_dropdown(item_id)
            if row != original:
                raise FieldError("Conflict", "DropdownID")
            if not row["UserModified"] or (row["TableName"], row["FieldName"]) in SYSTEM_DROPDOWNS:
                raise FieldError("Database", "ListItem", detail="This system item is protected.")
            self.connection.execute(
                "DELETE FROM WorkingListMember WHERE RecordID = ? AND SelectionSetID IN "
                "(SELECT ID FROM WorkingListSet WHERE ScreenName = 'DropDown')",
                (item_id,),
            )
            self.connection.execute("DELETE FROM Dropdown WHERE ID = ?", (item_id,))

    def set_dropdown_default(self, item_id):
        with self.connection:
            row = self.connection.execute(
                "SELECT TableName, FieldName FROM Dropdown WHERE ID = ? AND Use = 1", (item_id,),
            ).fetchone()
            if row is None:
                raise FieldError("MissingRecord", "DropdownID")
            self.connection.execute(
                "UPDATE Dropdown SET Def = 0 WHERE TableName = ? AND FieldName = ?",
                (row["TableName"], row["FieldName"]),
            )
            self.connection.execute("UPDATE Dropdown SET Def = 1 WHERE ID = ?", (item_id,))

    def error_message(self, error):
        row = self.connection.execute(
            "SELECT * FROM ErrorText WHERE MessageKey = ?", (error.key,),
        ).fetchone()
        if row is None:
            raise FieldError("DatabaseFormat", "ErrorText", detail=f"Missing error message {error.key}.")
        if error.key == "Conflict" and error.field == "QuiltBlock" and "reason" in error.details:
            message, resolution = BLOCK_CONFLICT_MESSAGES[error.details["reason"]]
            return f"{caption(error.field)}: {message}\n\n{resolution}\n\nError ID: {row['ErrorTextID']}"
        if (error.key == "Database" and error.field == "Quilt"
                and error.details.get("reason") in ("planning", "mapping")):
            return f"Quilt: {error.details['detail']}\n\nError ID: {row['ErrorTextID']}"
        if error.key == "Choice" and error.details.get("reason") == "seam_geometry":
            return (f"Draw Seam: {error.details['detail']}\n\n"
                    "Choose another corner target or boundary point, or use Reset Seam to start again.\n\n"
                    f"Error ID: {row['ErrorTextID']}")
        if error.key == "Choice" and error.details.get("reason") == "circular_design":
            return (f"Circular Design: {error.details['detail']}\n\n"
                    "Reduce Design Width or Design Length and try again.\n\n"
                    f"Error ID: {row['ErrorTextID']}")
        if error.key == "Choice" and error.field == "Rotation":
            return ("Rotation must be a whole number between 0 and 359 degrees.\n\n"
                    "Use 270 instead of -90.\n\n"
                    f"Error ID: {row['ErrorTextID']}")
        if error.key == "Choice" and error.details.get("reason") == "parallelogram_zero_offset":
            return ("Slant Offset must be positive for a parallelogram.\n\n"
                    "For zero offset, choose Square or Rectangle instead.\n\n"
                    f"Error ID: {row['ErrorTextID']}")
        if error.key == "Choice" and error.details.get("reason") == "parallelogram_box_offset":
            return ("Slant Offset must be less than Bounding Width.\n\n"
                    "Enter a positive base width and try again.\n\n"
                    f"Error ID: {row['ErrorTextID']}")
        triangle_errors = {
            "triangle_impossible": ("A triangle cannot be built with the given side lengths.",
                                    "Each side must be shorter than the sum of the other two sides."),
            "triangle_isosceles": ("These side lengths do not form an isosceles triangle.",
                                   "At least two sides must be equal."),
            "triangle_equilateral": ("These side lengths do not form an equilateral triangle.",
                                     "All three sides must be equal."),
            "triangle_right": ("These side lengths do not form a right triangle.",
                               "The two shorter sides must satisfy the Pythagorean theorem."),
            "triangle_equilateral_box": ("The bounding dimensions do not form an equilateral triangle.",
                                         "The height must be sqrt(3)/2 of the width, rounded to the nearest millionth inch."),
        }
        if error.key == "Choice" and error.details.get("reason") in triangle_errors:
            message, resolution = triangle_errors[error.details["reason"]]
            return f"{caption(error.field)}: {message}\n\n{resolution}\n\nError ID: {row['ErrorTextID']}"
        if (error.key == "Choice" and error.field == "MinimumColorValue"
                and error.details.get("reason") == "range_order"):
            return ("Minimum Color Value: The minimum cannot exceed the maximum.\n\n"
                    "Choose an ordered range from 1 to 10, or leave both values blank.\n\n"
                    f"Error ID: {row['ErrorTextID']}")
        if error.key == "Choice" and error.details.get("reason") == "date_format":
            return (f"{caption(error.field)}: Enter a valid local date in mm/dd/yyyy format. "
                    "The assumed local time is 00:01.\n\n"
                    f"Error ID: {row['ErrorTextID']}")
        text = f"{caption(error.field)}: {row['MessageTemplate'].format(**error.details)}"
        if row["ResolutionText"]:
            text += f"\n\n{row['ResolutionText']}"
        return f"{text}\n\nError ID: {row['ErrorTextID']}"

    def blocks(self, filters=None, selected_ids=None, sort=None, *, templates=False):
        clean = self._validate_fields(
            BLOCK_FILTER_FIELDS, filters or {"BlockName": "", "Status": ""}, "QuiltBlock Filter",
        )
        order = self.load_sort("BlockTemplateSort" if templates else "QuiltBlockSort") if sort is None else normalize_sort(sort, BLOCK_COLUMNS)
        clauses = [("EXISTS" if templates else "NOT EXISTS") +
                   " (SELECT 1 FROM BlockTemplate WHERE QuiltBlockID = QuiltBlock.ID)"]
        args = []
        if clean["BlockName"]:
            clauses.append("instr(lower(BlockName), lower(?)) > 0")
            args.append(clean["BlockName"])
        if clean["Status"]:
            clauses.append("Status = ?")
            args.append(clean["Status"])
        sql_order = ", ".join(
            f'"{name}" {"" if name in ("ID", "FinishedWidth", "FinishedLength", "Revision") else "COLLATE NOCASE "}{direction}'
            if name != "Scale" else f'CAST(Scale AS REAL) {direction}' for name, direction in order)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = [dict(row) for row in self.connection.execute(f"SELECT * FROM QuiltBlock{where} ORDER BY {sql_order}", args)]
        if selected_ids is not None:
            ids = set(selected_ids)
            rows = [row for row in rows if row["ID"] in ids]
        return rows

    def get_block(self, block_id):
        row = self.connection.execute("SELECT * FROM QuiltBlock WHERE ID = ?", (block_id,)).fetchone()
        if row is None:
            raise FieldError("MissingRecord", "QuiltBlock")
        return dict(row)

    def block_parts(self, block_id):
        self.get_block(block_id)
        return [dict(row) for row in self.connection.execute(
            "SELECT * FROM BlockPart WHERE QuiltBlockID = ? ORDER BY ID", (block_id,))]

    def block_placements(self, block_id):
        self.get_block(block_id)
        return [dict(row) for row in self.connection.execute(
            "SELECT p.* FROM BlockPartPlacement p JOIN BlockPart b ON b.ID = p.BlockPartID "
            "WHERE b.QuiltBlockID = ? ORDER BY b.ID, p.Instance", (block_id,))]

    def block_fabric_rule(self, block_id):
        self.get_block(block_id)
        row = self.connection.execute(
            "SELECT Mode FROM BlockFabricRule WHERE QuiltBlockID=?", (block_id,)).fetchone()
        groups = {row["PlacementID"]: row["GroupName"] for row in self.connection.execute(
            "SELECT g.PlacementID, g.GroupName FROM PlacementFabricGroup g "
            "JOIN BlockPartPlacement p ON p.ID=g.PlacementID "
            "JOIN BlockPart b ON b.ID=p.BlockPartID WHERE b.QuiltBlockID=?", (block_id,))}
        return {"mode": row["Mode"] if row else "Legacy", "groups": groups}

    def save_block_fabric_rule(self, block_id, revision, mode, groups):
        if mode not in ("Legacy", "Distinct", "Grouped"):
            raise FieldError("Choice", "FabricRule")
        if not isinstance(groups, dict):
            raise FieldError("Choice", "FabricGroup")
        with self._write_transaction():
            self._block_draft(block_id, revision)
            placements = {p["ID"] for p in self.block_placements(block_id)}
            if any(type(key) is not int or key not in placements or not isinstance(value, str)
                   or not value.strip() or len(value.strip()) > 120 for key, value in groups.items()):
                raise FieldError("Choice", "FabricGroup")
            self.connection.execute("DELETE FROM BlockFabricRule WHERE QuiltBlockID=?", (block_id,))
            self.connection.execute(
                "DELETE FROM PlacementFabricGroup WHERE PlacementID IN "
                "(SELECT p.ID FROM BlockPartPlacement p JOIN BlockPart b ON b.ID=p.BlockPartID "
                "WHERE b.QuiltBlockID=?)", (block_id,))
            if mode != "Legacy":
                self.connection.execute("INSERT INTO BlockFabricRule VALUES (?, ?)", (block_id, mode))
            self.connection.executemany("INSERT INTO PlacementFabricGroup VALUES (?, ?)",
                                        ((key, value.strip()) for key, value in groups.items()))
            self._touch_block(block_id)

    def _block_draft(self, block_id, revision):
        row = self.get_block(block_id)
        if row["Status"] != "Draft":
            raise FieldError("Conflict", "QuiltBlock", reason="approved")
        if row["Revision"] != revision:
            raise FieldError("Conflict", "QuiltBlock", reason="stale")
        return row

    @contextmanager
    def _write_transaction(self):
        self.connection.execute("BEGIN IMMEDIATE")
        with self.connection:
            yield

    def _touch_block(self, block_id):
        self.connection.execute(
            "UPDATE QuiltBlock SET Revision = Revision + 1, DateModified = ? WHERE ID = ?",
            (now(), block_id))

    def add_block(self, values):
        clean = parse_block(values)
        timestamp = now()
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO QuiltBlock (BlockName, Description, FinishedWidth, FinishedLength, "
                "Scale, SeamAllowance, Status, DateCreated, DateModified) "
                "VALUES (?, ?, ?, ?, ?, ?, 'Draft', ?, ?)", (*clean.values(), timestamp, timestamp))
        return cursor.lastrowid

    def add_template(self, values):
        clean = parse_block(values)
        timestamp = now()
        with self._write_transaction():
            cursor = self.connection.execute(
                "INSERT INTO QuiltBlock (BlockName, Description, FinishedWidth, FinishedLength, "
                "Scale, SeamAllowance, Status, DateCreated, DateModified) "
                "VALUES (?, ?, ?, ?, ?, ?, 'Draft', ?, ?)", (*clean.values(), timestamp, timestamp))
            self.connection.execute("INSERT INTO BlockTemplate VALUES (?)", (cursor.lastrowid,))
            return cursor.lastrowid

    def get_template(self, template_id):
        if not self.connection.execute(
                "SELECT 1 FROM BlockTemplate WHERE QuiltBlockID=?", (template_id,)).fetchone():
            raise FieldError("MissingRecord", "Block Template")
        return self.get_block(template_id)

    def template_exchange(self, template_id):
        block = self.get_template(template_id)
        parts = self.block_parts(template_id)
        document = encode_template(block, parts, self.block_placements(template_id),
                                   self.block_fabric_rule(template_id))
        validate_exchange(document, {"PartColor": tuple(part["PartColor"] for part in parts)})
        return document

    def template_part_choices(self):
        return {name: self.dropdown_items("Block Parts", name) for name in ("Shape", "PartColor")}

    def import_template(self, document):
        parsed = validate_exchange(document, self.template_part_choices())
        block = parsed["block"]
        timestamp = now()
        with self._write_transaction():
            if self.connection.execute(
                    "SELECT 1 FROM QuiltBlock b JOIN BlockTemplate t ON t.QuiltBlockID=b.ID "
                    "WHERE b.BlockName = ? COLLATE NOCASE", (block["BlockName"],)).fetchone():
                raise FieldError("Database", "Block Template",
                                 detail="A template with this name already exists. Choose a different name.")
            block_id = self.connection.execute(
                "INSERT INTO QuiltBlock (BlockName, Description, FinishedWidth, FinishedLength, Scale, "
                "SeamAllowance, Status, DateCreated, DateModified) VALUES (?, ?, ?, ?, ?, ?, 'Draft', ?, ?)",
                (*block.values(), timestamp, timestamp)).lastrowid
            self.connection.execute("INSERT INTO BlockTemplate VALUES (?)", (block_id,))
            part_ids = {}
            for part in parsed["parts"]:
                names = ("PartName", "Shape", "PartColor", "NumberInBlock", "PartWidth", "PartLength",
                         "SideA", "SideB", "SideC", "Diameter", "MinimumColorValue", "MaximumColorValue",
                         "Applique", "SlantOffset", "Vertices")
                part_ids[part["ID"]] = self.connection.execute(
                    "INSERT INTO BlockPart (QuiltBlockID, " + ", ".join(names) + ") VALUES (" +
                    ", ".join("?" for _ in range(len(names) + 1)) + ")",
                    (block_id, *(part.get(name) for name in names))).lastrowid
            for placement in parsed["placements"]:
                placement_id = self.connection.execute(
                    "INSERT INTO BlockPartPlacement (BlockPartID, Instance, X, Y, Rotation, Mirrored) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (part_ids[placement["BlockPartID"]], placement["Instance"], placement["X"], placement["Y"],
                     placement["Rotation"], int(placement["Mirrored"]))).lastrowid
                group = parsed["groups"].get(placement["ID"])
                if group:
                    self.connection.execute("INSERT INTO PlacementFabricGroup VALUES (?, ?)", (placement_id, group))
            if parsed["rule"] != "Legacy":
                self.connection.execute("INSERT INTO BlockFabricRule VALUES (?, ?)", (block_id, parsed["rule"]))
            return block_id

    def create_block_from_saved_template(self, template_id, values):
        source = self.get_template(template_id)
        block_values = dict(values)
        block_values["BlockName"] = source["BlockName"]
        block_values["Description"] = source["Description"]
        clean = parse_block(block_values)
        uniform = clean["FinishedWidth"] * source["FinishedLength"] == clean["FinishedLength"] * source["FinishedWidth"]
        width_ratio = clean["FinishedWidth"] / source["FinishedWidth"]
        length_ratio = clean["FinishedLength"] / source["FinishedLength"]
        source_parts = self.block_parts(template_id)
        source_placements = self.block_placements(template_id)
        rule = self.block_fabric_rule(template_id)
        if not uniform and any(part["Shape"] in ("Circle", "Semicircle", "Quarter Circle", "Curved Corner")
                               for part in source_parts):
            raise FieldError("Database", "QuiltBlock", detail=(
                "Templates with curved parts require proportional width and length."))
        source_issues = validate_layout(source, source_parts, source_placements)
        if source_issues:
            raise FieldError("Database", "Block Template", detail=" ".join(source_issues))
        dimensions = ("PartWidth", "PartLength", "SideA", "SideB", "SideC", "Diameter", "SlantOffset")
        planned = []
        for part in source_parts:
            grouped = {}
            for placement in (p for p in source_placements if p["BlockPartID"] == part["ID"]):
                if part["Shape"] == "Custom Triangle" or (
                        part["Shape"] in ("Rectangle", "Square", "Parallelogram", "Rhomboid", "Trapezoid",
                                          "Custom Quadrilateral")
                        and part.get("Vertices") is not None):
                    builder = custom_triangle if part["Shape"] == "Custom Triangle" else gap_part
                    if uniform:
                        numerator, denominator = clean["FinishedWidth"], source["FinishedWidth"]
                        vertices = (custom_triangle_vertices(part) if part["Shape"] == "Custom Triangle"
                                    else parallelogram_vertices(part) if part["Shape"] in ("Parallelogram", "Rhomboid")
                                    else quadrilateral_vertices(part)
                                    if part["Shape"] in ("Trapezoid", "Custom Quadrilateral")
                                    else rectangle_vertices(part))
                        if any(coordinate * numerator % denominator for point in vertices for coordinate in point):
                            raise FieldError("Database", "QuiltBlock", detail=(
                                "The resized vertices cannot be represented to a millionth of an inch."))
                        target = Polygon([[coordinate * numerator // denominator for coordinate in point]
                                          for point in vertices])
                        candidate, _ = builder(target, part["PartColor"], part["PartName"])
                        position = {**placement, "X": (placement["X"] * numerator + denominator // 2) // denominator,
                                    "Y": (placement["Y"] * numerator + denominator // 2) // denominator}
                    else:
                        target = affinity.scale(placed_shape(part, placement, UNITS_PER_INCH),
                                                width_ratio, length_ratio, origin=(0, 0))
                        candidate, position = builder(target, part["PartColor"], part["PartName"])
                    candidate.update({name: part[name] for name in
                                      ("MinimumColorValue", "MaximumColorValue", "Applique")})
                elif uniform:
                    numerator, denominator = clean["FinishedWidth"], source["FinishedWidth"]
                    def resize(value):
                        return None if value is None else (value * numerator + denominator // 2) // denominator
                    candidate = dict(part)
                    candidate.update({name: resize(part[name]) for name in dimensions})
                    position = {**placement, "X": resize(placement["X"]), "Y": resize(placement["Y"])}
                else:
                    target = affinity.scale(placed_shape(part, placement), width_ratio, length_ratio, origin=(0, 0))
                    candidate, position = fit_linear_polygon(target, part, placement)
                key = (candidate["Shape"], *(candidate[name] for name in dimensions), candidate.get("Vertices"))
                if key not in grouped:
                    grouped[key] = (candidate, [])
                grouped[key][1].append((position, rule["groups"].get(placement["ID"])))
            planned.extend(grouped.values())
        timestamp = now()
        with self._write_transaction():
            self._block_draft(template_id, source["Revision"])
            cursor = self.connection.execute(
                "INSERT INTO QuiltBlock (BlockName, Description, FinishedWidth, FinishedLength, "
                "Scale, SeamAllowance, Status, DateCreated, DateModified) "
                "VALUES (?, ?, ?, ?, ?, ?, 'Draft', ?, ?)", (*clean.values(), timestamp, timestamp))
            block_id = cursor.lastrowid
            if rule["mode"] != "Legacy":
                self.connection.execute("INSERT INTO BlockFabricRule VALUES (?, ?)", (block_id, rule["mode"]))
            for part, placements in planned:
                dimension_values = tuple(part[name] for name in dimensions)
                if any(value is not None and value <= 0 for value in dimension_values):
                    raise FieldError("Database", "QuiltBlock", detail="The requested size makes a part too small.")
                part_values = {name: str(part[name]) if part[name] is not None else ""
                               for name in ("PartName", "Shape", "PartColor", "NumberInBlock",
                                            "MinimumColorValue", "MaximumColorValue")}
                part_values["Applique"] = "Yes" if part["Applique"] else "No"
                part_values["NumberInBlock"] = str(len(placements))
                part_values.update({name: display_measurement(value) if value is not None else ""
                                    for name, value in zip(dimensions, dimension_values)})
                parsed = parse_part(part_values, {"PartColor": (part_values["PartColor"],)})
                new_part = self.connection.execute(
                    "INSERT INTO BlockPart (QuiltBlockID, PartName, Shape, PartColor, NumberInBlock, "
                    "PartWidth, PartLength, SideA, SideB, SideC, Diameter, MinimumColorValue, "
                    "MaximumColorValue, Applique, SlantOffset, Vertices) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (block_id, *(parsed[name] for name in ("PartName", "Shape", "PartColor", "NumberInBlock",
                                                           *dimensions[:-1], "MinimumColorValue", "MaximumColorValue",
                                                           "Applique", "SlantOffset")), part.get("Vertices"))).lastrowid
                for instance, (placement, group) in enumerate(placements, 1):
                    new_placement = self.connection.execute(
                        "INSERT INTO BlockPartPlacement (BlockPartID, Instance, X, Y, Rotation, Mirrored) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (new_part, instance, placement["X"], placement["Y"],
                         placement["Rotation"], placement["Mirrored"])).lastrowid
                    if group:
                        self.connection.execute("INSERT INTO PlacementFabricGroup VALUES (?, ?)",
                                                (new_placement, group))
            issues = validate_layout(self.get_block(block_id), self.block_parts(block_id),
                                     self.block_placements(block_id))
            if issues:
                raise FieldError("Database", "QuiltBlock", detail=" ".join(issues))
            return block_id

    def create_block_template(self, name, values):
        with self._write_transaction():
            return self._insert_builtin_block(name, values, use_dropdowns=True)

    def _insert_builtin_block(self, name, values, use_dropdowns=False, stored_name=None):
        if name not in BLOCK_TEMPLATES:
            raise FieldError("Choice", "QuiltBlock")
        block_values = dict(values)
        block_values["BlockName"] = stored_name or name
        block_values["Description"] = BLOCK_TEMPLATES[name]
        clean_block = parse_block(block_values)
        specs = build_block_template(name, clean_block["FinishedWidth"], clean_block["FinishedLength"])
        choices = {
            field: self.dropdown_items("Block Parts", field)
            for field in ("Shape", "PartColor")
        } if use_dropdowns else None
        timestamp = now()
        cursor = self.connection.execute(
            "INSERT INTO QuiltBlock (BlockName, Description, FinishedWidth, FinishedLength, "
            "Scale, SeamAllowance, Status, DateCreated, DateModified) "
            "VALUES (?, ?, ?, ?, ?, ?, 'Draft', ?, ?)",
            (*clean_block.values(), timestamp, timestamp))
        block_id = cursor.lastrowid
        for spec in specs:
            part = parse_part(spec["values"], choices)
            part_cursor = self.connection.execute(
                "INSERT INTO BlockPart (QuiltBlockID, PartName, Shape, PartColor, NumberInBlock, "
                "PartWidth, PartLength, SideA, SideB, SideC, Diameter, MinimumColorValue, "
                "MaximumColorValue, Applique, SlantOffset) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (block_id, *(part[field] for field in (
                    "PartName", "Shape", "PartColor", "NumberInBlock", "PartWidth", "PartLength",
                    "SideA", "SideB", "SideC", "Diameter", "MinimumColorValue", "MaximumColorValue",
                    "Applique", "SlantOffset"))))
            part_id = part_cursor.lastrowid
            self.connection.executemany(
                "INSERT INTO BlockPartPlacement "
                "(BlockPartID, Instance, X, Y, Rotation, Mirrored) VALUES (?, ?, ?, ?, ?, ?)",
                ((part_id, instance, x, y, rotation, int(mirrored))
                 for instance, (x, y, rotation, mirrored) in enumerate(spec["placements"], 1)))
        mode = "Distinct" if name.startswith("Log Cabin") else "Grouped"
        self.connection.execute("INSERT INTO BlockFabricRule VALUES (?, ?)", (block_id, mode))
        if mode == "Grouped":
            self.connection.execute(
                "INSERT INTO PlacementFabricGroup SELECT p.ID, b.PartColor "
                "FROM BlockPartPlacement p JOIN BlockPart b ON b.ID=p.BlockPartID "
                "WHERE b.QuiltBlockID=?", (block_id,))
        issues = validate_layout(
            self.get_block(block_id), self.block_parts(block_id), self.block_placements(block_id),
        )
        if issues:
            raise FieldError("Database", "QuiltBlock", detail=" ".join(issues))
        return block_id

    def update_block(self, block_id, revision, values):
        clean = parse_block(values)
        with self._write_transaction():
            self._block_draft(block_id, revision)
            self.connection.execute(
                "UPDATE QuiltBlock SET BlockName = ?, Description = ?, FinishedWidth = ?, "
                "FinishedLength = ?, Scale = ?, SeamAllowance = ? WHERE ID = ?",
                (*clean.values(), block_id))
            self._touch_block(block_id)

    def delete_block(self, block_id, revision):
        with self._write_transaction():
            self._block_draft(block_id, revision)
            self.connection.execute("DELETE FROM QuiltBlock WHERE ID = ?", (block_id,))

    def copy_block(self, block_id):
        timestamp = now()
        with self._write_transaction():
            source = self.get_block(block_id)
            cursor = self.connection.execute(
                "INSERT INTO QuiltBlock (ParentID, BlockName, Description, FinishedWidth, FinishedLength, "
                "Scale, SeamAllowance, Status, DateCreated, DateModified) VALUES (?, ?, ?, ?, ?, ?, ?, "
                "'Draft', ?, ?)",
                (block_id, *(source[name] for name in (
                    "BlockName", "Description", "FinishedWidth", "FinishedLength", "Scale", "SeamAllowance")),
                 timestamp, timestamp))
            new_id = cursor.lastrowid
            self.connection.execute(
                "INSERT INTO BlockFabricRule SELECT ?, Mode FROM BlockFabricRule WHERE QuiltBlockID=?",
                (new_id, block_id))
            for part in self.block_parts(block_id):
                result = self.connection.execute(
                    "INSERT INTO BlockPart (QuiltBlockID, PartName, Shape, PartColor, NumberInBlock, "
                    "PartWidth, PartLength, SideA, SideB, SideC, Diameter, MinimumColorValue, "
                    "MaximumColorValue, Applique, SlantOffset, Vertices) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (new_id, *(part[name] for name in (
                        "PartName", "Shape", "PartColor", "NumberInBlock", "PartWidth", "PartLength",
                        "SideA", "SideB", "SideC", "Diameter", "MinimumColorValue", "MaximumColorValue",
                        "Applique", "SlantOffset", "Vertices"))))
                self.connection.execute(
                    "INSERT INTO BlockPartPlacement (BlockPartID, Instance, X, Y, Rotation, Mirrored) "
                    "SELECT ?, Instance, X, Y, Rotation, Mirrored FROM BlockPartPlacement WHERE BlockPartID = ?",
                    (result.lastrowid, part["ID"]))
                self.connection.execute(
                    "INSERT INTO PlacementFabricGroup SELECT new.ID, g.GroupName "
                    "FROM BlockPartPlacement old JOIN PlacementFabricGroup g ON g.PlacementID=old.ID "
                    "JOIN BlockPartPlacement new ON new.BlockPartID=? AND new.Instance=old.Instance "
                    "WHERE old.BlockPartID=?", (result.lastrowid, part["ID"]))
        return new_id

    def create_circular_design(self, block_id, revision, diameter, left, top, shape, circle_color, background_color):
        with self._write_transaction():
            block = self._block_draft(block_id, revision)
            if self.block_parts(block_id):
                raise FieldError("Database", "Block Sketch", detail=(
                    "The circular design requires an otherwise empty block."))
            colors = self.dropdown_items("Block Parts", "PartColor")
            if circle_color not in colors or background_color not in colors:
                raise FieldError("Choice", "PartColor")
            parts, placements = circular_design(block["FinishedWidth"], block["FinishedLength"], diameter,
                                                left, top, shape, circle_color, background_color)
            issues = validate_layout(block, parts, placements)
            if issues:
                raise FieldError("Database", "Block Sketch", detail=" ".join(issues))
            for part, placement in zip(parts, placements):
                cursor = self.connection.execute(
                    "INSERT INTO BlockPart (QuiltBlockID, PartName, Shape, PartColor, NumberInBlock, "
                    "PartWidth, PartLength, SideA, SideB, SideC, Diameter, MinimumColorValue, "
                    "MaximumColorValue, Applique, SlantOffset) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (block_id, *(part[name] for name in (
                        "PartName", "Shape", "PartColor", "NumberInBlock", "PartWidth", "PartLength",
                        "SideA", "SideB", "SideC", "Diameter", "MinimumColorValue", "MaximumColorValue",
                        "Applique", "SlantOffset"))))
                self.connection.execute(
                    "INSERT INTO BlockPartPlacement (BlockPartID, Instance, X, Y, Rotation, Mirrored) "
                    "VALUES (?, 1, ?, ?, ?, ?)",
                    (cursor.lastrowid, placement["X"], placement["Y"],
                     placement["Rotation"], int(placement["Mirrored"])))
            self._touch_block(block_id)
    def save_block_part(self, block_id, revision, values, part_id=None, *, unplaced=False):
        clean = parse_part(values, {
            name: self.dropdown_items("Block Parts", name) for name in ("Shape", "PartColor")
        })
        with self._write_transaction():
            self._block_draft(block_id, revision)
            existing = (next((part for part in self.block_parts(block_id) if part["ID"] == part_id), None)
                        if part_id is not None else None)
            if (existing and existing["Shape"] in ("Rectangle", "Square", "Parallelogram", "Rhomboid", "Trapezoid",
                                                  "Custom Quadrilateral")
                    and existing["Vertices"] is not None
                    and clean["Shape"] != existing["Shape"]):
                raise FieldError("Database", "BlockPart", detail=(
                    "The shape of this seam part cannot be changed; create a new seam instead."))
            retained_vertices = (existing["Vertices"] if existing and existing["Shape"] == clean["Shape"] else None)
            if clean["Shape"] == "Custom Triangle":
                if existing is None or existing["Shape"] != "Custom Triangle":
                    raise FieldError("Database", "BlockPart", detail="Create custom triangles using Draw Seam.")
                if any(clean[name] != existing[name] for name in ("SideA", "SideB", "SideC")):
                    raise FieldError("Database", "BlockPart", detail=(
                        "The side lengths of a seam triangle cannot be edited; create a new seam instead."))
            if clean["Shape"] in ("Trapezoid", "Custom Quadrilateral") and not retained_vertices:
                raise FieldError("Database", "BlockPart", detail="Create this part using Draw Seam.")
            if retained_vertices and clean["Shape"] in (
                    "Rectangle", "Square", "Parallelogram", "Rhomboid", "Trapezoid", "Custom Quadrilateral") and any(
                    clean[name] != existing[name] for name in ("PartWidth", "PartLength", "SlantOffset")):
                raise FieldError("Database", "BlockPart", detail=(
                    "The dimensions of this seam part cannot be edited; create a new seam instead."))
            if part_id is None:
                cursor = self.connection.execute(
                    "INSERT INTO BlockPart (QuiltBlockID, PartName, Shape, PartColor, NumberInBlock, "
                    "PartWidth, PartLength, SideA, SideB, SideC, Diameter, MinimumColorValue, "
                    "MaximumColorValue, Applique, SlantOffset) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (block_id, *clean.values()))
                part_id = cursor.lastrowid
            else:
                cursor = self.connection.execute(
                    "UPDATE BlockPart SET PartName=?, Shape=?, PartColor=?, NumberInBlock=?, "
                    "PartWidth=?, PartLength=?, SideA=?, SideB=?, SideC=?, Diameter=?, "
                    "MinimumColorValue=?, MaximumColorValue=?, Applique=?, SlantOffset=?, Vertices=? "
                    "WHERE ID=? AND QuiltBlockID=?",
                    (*clean.values(), retained_vertices, part_id, block_id))
                if cursor.rowcount != 1:
                    raise FieldError("MissingRecord", "BlockPart")
            self.connection.execute(
                "DELETE FROM BlockPartPlacement WHERE BlockPartID=? AND Instance>?",
                (part_id, clean["NumberInBlock"]))
            if unplaced:
                block_width = self.connection.execute(
                    "SELECT FinishedWidth FROM QuiltBlock WHERE ID=?", (block_id,)).fetchone()[0]
                parts = {part["ID"]: part for part in self.block_parts(block_id)}
                placements = self.block_placements(block_id)
                next_y = 0
                for placement in placements:
                    if placement["X"] < block_width + SKETCH_TRAY_GAP:
                        continue
                    geometry = placed_shape(parts[placement["BlockPartID"]], placement)
                    next_y = max(next_y, round(geometry.bounds[3] * UNITS_PER_INCH))
                if next_y:
                    next_y += SKETCH_TRAY_GAP
                new_geometry = placed_shape(
                    {**clean, "Vertices": retained_vertices},
                    {"X": 0, "Y": 0, "Rotation": 0, "Mirrored": False})
                new_height = max(1, round((new_geometry.bounds[3] - new_geometry.bounds[1]) * UNITS_PER_INCH))
                existing_instances = {placement["Instance"] for placement in placements
                                      if placement["BlockPartID"] == part_id}
                for instance in range(1, clean["NumberInBlock"] + 1):
                    if instance in existing_instances:
                        continue
                    self.connection.execute(
                        "INSERT OR IGNORE INTO BlockPartPlacement "
                        "(BlockPartID, Instance, X, Y, Rotation, Mirrored) VALUES (?, ?, ?, ?, 0, 0)",
                        (part_id, instance, block_width + SKETCH_TRAY_GAP, next_y))
                    next_y += new_height + SKETCH_TRAY_GAP
            else:
                self.connection.executemany(
                    "INSERT OR IGNORE INTO BlockPartPlacement "
                    "(BlockPartID, Instance, X, Y, Rotation, Mirrored) VALUES (?, ?, 0, 0, 0, 0)",
                    ((part_id, number) for number in range(1, clean["NumberInBlock"] + 1)))
            self._touch_block(block_id)
        return part_id

    def delete_block_part(self, block_id, revision, part_id):
        with self._write_transaction():
            self._block_draft(block_id, revision)
            cursor = self.connection.execute(
                "DELETE FROM BlockPart WHERE ID=? AND QuiltBlockID=?", (part_id, block_id))
            if cursor.rowcount != 1:
                raise FieldError("MissingRecord", "BlockPart")
            self._touch_block(block_id)

    def save_block_placement(self, block_id, revision, placement_id, x, y, rotation, mirrored, applique=None):
        if (type(x) is not int or type(y) is not int or x < 0 or y < 0
                or type(rotation) is not int or not 0 <= rotation < 360 or type(mirrored) is not bool
                or (applique is not None and type(applique) is not bool)):
            raise FieldError("Choice", "BlockPartPlacement")
        with self._write_transaction():
            self._block_draft(block_id, revision)
            if applique is not None:
                self.connection.execute(
                    "UPDATE BlockPart SET Applique=? WHERE ID=(SELECT BlockPartID FROM BlockPartPlacement "
                    "WHERE ID=? AND BlockPartID IN (SELECT ID FROM BlockPart WHERE QuiltBlockID=?))",
                    (int(applique), placement_id, block_id))
            cursor = self.connection.execute(
                "UPDATE BlockPartPlacement SET X=?, Y=?, Rotation=?, Mirrored=? WHERE ID=? AND "
                "BlockPartID IN (SELECT ID FROM BlockPart WHERE QuiltBlockID=?)",
                (x, y, rotation, int(mirrored), placement_id, block_id))
            if cursor.rowcount != 1:
                raise FieldError("MissingRecord", "BlockPartPlacement")
            self._touch_block(block_id)

    def save_block_placements(self, block_id, revision, placements, applique, new_parts=()):
        for item in placements:
            if (type(item["ID"]) is not int or type(item["X"]) is not int or item["X"] < 0
                    or type(item["Y"]) is not int or item["Y"] < 0
                    or type(item["Rotation"]) is not int or not 0 <= item["Rotation"] < 360
                    or type(item["Mirrored"]) is not bool):
                raise FieldError("Choice", "BlockPartPlacement")
        if (len({item["ID"] for item in placements}) != len(placements)
                or any(type(part_id) is not int or type(value) is not bool
                       for part_id, value in applique.items())):
            raise FieldError("Choice", "BlockPartPlacement")
        with self._write_transaction():
            block = self._block_draft(block_id, revision)
            for part_id, value in applique.items():
                cursor = self.connection.execute(
                    "UPDATE BlockPart SET Applique=? WHERE ID=? AND QuiltBlockID=?",
                    (int(value), part_id, block_id))
                if cursor.rowcount != 1:
                    raise FieldError("MissingRecord", "BlockPart")
            for item in placements:
                cursor = self.connection.execute(
                    "UPDATE BlockPartPlacement SET X=?, Y=?, Rotation=?, Mirrored=? WHERE ID=? AND "
                    "BlockPartID IN (SELECT ID FROM BlockPart WHERE QuiltBlockID=?)",
                    (item["X"], item["Y"], item["Rotation"], int(item["Mirrored"]), item["ID"], block_id))
                if cursor.rowcount != 1:
                    raise FieldError("MissingRecord", "BlockPartPlacement")
            ids = {}
            for part, position in new_parts:
                if (type(part.get("ID")) is not int or part["ID"] >= 0 or part["ID"] in ids
                        or part.get("Shape") not in ("Custom Triangle", "Rectangle", "Square",
                                                     "Parallelogram", "Rhomboid", "Trapezoid", "Custom Quadrilateral",
                                                     "Quarter Circle", "Curved Corner")
                        or type(part.get("Applique")) is not bool
                        or part.get("NumberInBlock") != 1 or type(position.get("ID")) is not int
                        or position["ID"] >= 0 or position.get("BlockPartID") != part["ID"]
                        or position.get("Instance") != 1 or type(position.get("X")) is not int
                        or type(position.get("Y")) is not int or min(position["X"], position["Y"]) < 0
                        or type(position.get("Rotation")) is not int or not 0 <= position["Rotation"] < 360
                        or type(position.get("Mirrored")) is not bool):
                    raise FieldError("Choice", "BlockPartPlacement")
                if part["Shape"] == "Custom Triangle":
                    custom_triangle_vertices(part)
                elif part["Shape"] in ("Trapezoid", "Custom Quadrilateral"):
                    quadrilateral_vertices(part)
                elif part.get("Vertices") is not None:
                    (parallelogram_vertices(part) if part["Shape"] in ("Parallelogram", "Rhomboid")
                     else rectangle_vertices(part))
                values = {field.name: "" if part[field.name] is None else str(part[field.name])
                          for field in PART_FIELDS}
                values["Applique"] = "Yes" if part["Applique"] else "No"
                for name in ("SideA", "SideB", "SideC", "PartWidth", "PartLength", "SlantOffset", "Diameter"):
                    values[name] = display_measurement(part[name]) if part[name] is not None else ""
                parsed = parse_part(values, {"PartColor": self.dropdown_items("Block Parts", "PartColor")})
                current_parts = self.block_parts(block_id)
                current_positions = self.block_placements(block_id)
                if (position["X"] < block["FinishedWidth"] + SKETCH_TRAY_GAP and
                        not placement_fits(block, [*current_parts, part], [*current_positions, position], position)):
                    raise FieldError("Database", "Block Sketch", detail=(
                        "A new part overlaps another base part or extends outside the block."))
                names = ("PartName", "Shape", "PartColor", "NumberInBlock", "PartWidth", "PartLength",
                         "SideA", "SideB", "SideC", "Diameter", "MinimumColorValue", "MaximumColorValue",
                         "Applique", "SlantOffset")
                new_id = self.connection.execute(
                    "INSERT INTO BlockPart (QuiltBlockID, " + ", ".join(names) + ", Vertices) VALUES (" +
                    ", ".join("?" for _ in range(len(names) + 2)) + ")",
                    (block_id, *(parsed[name] for name in names), part["Vertices"])).lastrowid
                placement_id = self.connection.execute(
                    "INSERT INTO BlockPartPlacement (BlockPartID, Instance, X, Y, Rotation, Mirrored) "
                    "VALUES (?, 1, ?, ?, ?, ?)",
                    (new_id, position["X"], position["Y"], position["Rotation"], position["Mirrored"])).lastrowid
                ids[part["ID"]] = (new_id, placement_id)
            if placements or applique or new_parts:
                self._touch_block(block_id)
            return ids

    def approve_block(self, block_id, revision):
        with self._write_transaction():
            block = self._block_draft(block_id, revision)
            issues = validate_layout(block, self.block_parts(block_id), self.block_placements(block_id))
            if issues:
                raise FieldError("Database", "QuiltBlock", detail=" ".join(issues))
            self.connection.execute("UPDATE QuiltBlock SET Status='Approved' WHERE ID=?", (block_id,))
            self._touch_block(block_id)

    def quilts(self):
        return [dict(row) for row in self.connection.execute(
            "SELECT * FROM Quilt ORDER BY QuiltName COLLATE NOCASE, ID")]

    def get_quilt(self, quilt_id):
        row = self.connection.execute("SELECT * FROM Quilt WHERE ID=?", (quilt_id,)).fetchone()
        if row is None:
            raise FieldError("MissingRecord", "Quilt")
        return dict(row)

    def add_quilt(self, name, width="", length=""):
        clean = validate_fields(
            (Field("QuiltName", required=True), Field("QuiltWidth", "length"), Field("QuiltLength", "length")),
            {"QuiltName": name, "QuiltWidth": width, "QuiltLength": length})
        timestamp = now()
        with self.connection:
            return self.connection.execute(
                "INSERT INTO Quilt (QuiltName, DateCreated, DateModified, QuiltWidth, QuiltLength) "
                "VALUES (?, ?, ?, ?, ?)",
                (clean["QuiltName"], timestamp, timestamp, clean["QuiltWidth"], clean["QuiltLength"])).lastrowid

    def update_quilt(self, quilt_id, revision, name, width, length):
        clean = validate_fields(
            (Field("QuiltName", required=True), Field("QuiltWidth", "length"), Field("QuiltLength", "length")),
            {"QuiltName": name, "QuiltWidth": width, "QuiltLength": length})
        with self._write_transaction():
            self._quilt_revision(quilt_id, revision)
            self.connection.execute(
                "UPDATE Quilt SET QuiltName=?, QuiltWidth=?, QuiltLength=? WHERE ID=?",
                (clean["QuiltName"], clean["QuiltWidth"], clean["QuiltLength"], quilt_id))
            self._touch_quilt(quilt_id)

    def _quilt_revision(self, quilt_id, revision):
        row = self.get_quilt(quilt_id)
        if row["Revision"] != revision:
            raise FieldError("Conflict", "Quilt")

    def _touch_quilt(self, quilt_id):
        self.connection.execute("UPDATE Quilt SET Revision=Revision+1, DateModified=? WHERE ID=?",
                                (now(), quilt_id))

    def quilt_uses(self, quilt_id):
        self.get_quilt(quilt_id)
        return [dict(row) for row in self.connection.execute(
            "SELECT b.ID, b.BlockName, b.FinishedWidth, b.FinishedLength, b.Scale, u.Quantity FROM QuiltBlockUse u "
            "JOIN QuiltBlock b ON b.ID=u.QuiltBlockID WHERE u.QuiltID=? ORDER BY b.BlockName, b.ID", (quilt_id,))]

    def set_quilt_use(self, quilt_id, revision, block_id, quantity):
        if type(quantity) is not int or not 1 <= quantity <= 10000:
            raise FieldError("Choice", "Quantity")
        with self._write_transaction():
            self._quilt_revision(quilt_id, revision)
            if self.get_block(block_id)["Status"] != "Approved":
                raise FieldError("Choice", "QuiltBlock")
            self.connection.execute(
                "INSERT INTO QuiltBlockUse (QuiltID, QuiltBlockID, Quantity) VALUES (?, ?, ?) "
                "ON CONFLICT(QuiltID, QuiltBlockID) DO UPDATE SET Quantity=excluded.Quantity",
                (quilt_id, block_id, quantity))
            self._touch_quilt(quilt_id)

    def remove_quilt_use(self, quilt_id, revision, block_id):
        with self._write_transaction():
            self._quilt_revision(quilt_id, revision)
            cursor = self.connection.execute(
                "DELETE FROM QuiltBlockUse WHERE QuiltID=? AND QuiltBlockID=?", (quilt_id, block_id))
            if cursor.rowcount != 1:
                raise FieldError("MissingRecord", "QuiltBlock")
            self._touch_quilt(quilt_id)

    def quilt_mappings(self, quilt_id):
        self.get_quilt(quilt_id)
        return [dict(row) for row in self.connection.execute(
            "SELECT PartColor, InventoryColor FROM QuiltColorMap WHERE QuiltID=? "
            "ORDER BY PartColor, InventoryColor COLLATE NOCASE", (quilt_id,))]

    def add_quilt_mapping(self, quilt_id, revision, part_color, inventory_color):
        used = {part["PartColor"] for use in self.quilt_uses(quilt_id)
                for part in self.block_parts(use["ID"])}
        if part_color not in set(self.dropdown_items("Block Parts", "PartColor")) | used:
            raise FieldError("Choice", "PartColor")
        valid = set(self.fabric_colors()) | set(self.dropdown_items("FabricPiece", "Color"))
        if inventory_color not in valid or not inventory_color:
            raise FieldError("Choice", "InventoryColor")
        with self._write_transaction():
            self._quilt_revision(quilt_id, revision)
            self.connection.execute(
                "INSERT OR IGNORE INTO QuiltColorMap (QuiltID, PartColor, InventoryColor) VALUES (?, ?, ?)",
                (quilt_id, part_color, inventory_color))
            self._touch_quilt(quilt_id)

    def remove_quilt_mapping(self, quilt_id, revision, part_color, inventory_color):
        with self._write_transaction():
            self._quilt_revision(quilt_id, revision)
            cursor = self.connection.execute(
                "DELETE FROM QuiltColorMap WHERE QuiltID=? AND PartColor=? AND InventoryColor=?",
                (quilt_id, part_color, inventory_color))
            if cursor.rowcount != 1:
                raise FieldError("MissingRecord", "QuiltColorMap")
            self._touch_quilt(quilt_id)

    def quilt_part_fabrics(self, quilt_id, block_id=None):
        self.get_quilt(quilt_id)
        sql = ("SELECT BlockPartID, FabricPieceID FROM QuiltPartFabric WHERE QuiltID=?")
        args = [quilt_id]
        if block_id is not None:
            sql += " AND QuiltBlockID=?"
            args.append(block_id)
        assignments = {}
        for row in self.connection.execute(sql + " ORDER BY BlockPartID, FabricPieceID", args):
            assignments.setdefault(row["BlockPartID"], []).append(row["FabricPieceID"])
        return assignments

    def save_quilt_part_fabrics(self, quilt_id, revision, block_id, assignments):
        with self._write_transaction():
            self._quilt_revision(quilt_id, revision)
            if not self.connection.execute(
                    "SELECT 1 FROM QuiltBlockUse WHERE QuiltID=? AND QuiltBlockID=?",
                    (quilt_id, block_id)).fetchone():
                raise FieldError("Choice", "ApprovedBlock")
            valid_parts = {part["ID"] for part in self.block_parts(block_id)}
            if not set(assignments) <= valid_parts:
                raise FieldError("Choice", "BlockPartChoice")
            for ids in assignments.values():
                for piece_id in ids:
                    self.get_piece(piece_id)
            self.connection.execute(
                "DELETE FROM QuiltPartFabric WHERE QuiltID=? AND QuiltBlockID=?", (quilt_id, block_id))
            self.connection.executemany(
                "INSERT INTO QuiltPartFabric (QuiltID, QuiltBlockID, BlockPartID, FabricPieceID) "
                "VALUES (?, ?, ?, ?)",
                ((quilt_id, block_id, part_id, piece_id)
                 for part_id, ids in assignments.items() for piece_id in sorted(set(ids))))
            self._touch_quilt(quilt_id)

    def quilt_placement_fabrics(self, quilt_id, block_id=None):
        self.get_quilt(quilt_id)
        sql = "SELECT PlacementID, FabricPieceID FROM QuiltPlacementFabric WHERE QuiltID=?"
        args = [quilt_id]
        if block_id is not None:
            sql += " AND QuiltBlockID=?"
            args.append(block_id)
        assignments = {}
        for row in self.connection.execute(sql + " ORDER BY PlacementID, FabricPieceID", args):
            assignments.setdefault(row["PlacementID"], []).append(row["FabricPieceID"])
        return assignments

    def save_quilt_placement_fabrics(self, quilt_id, revision, block_id, assignments):
        with self._write_transaction():
            self._quilt_revision(quilt_id, revision)
            if not self.connection.execute(
                    "SELECT 1 FROM QuiltBlockUse WHERE QuiltID=? AND QuiltBlockID=?",
                    (quilt_id, block_id)).fetchone():
                raise FieldError("Choice", "ApprovedBlock")
            valid = {placement["ID"] for placement in self.block_placements(block_id)}
            if not set(assignments) <= valid:
                raise FieldError("Choice", "BlockPartChoice")
            for ids in assignments.values():
                for piece_id in ids:
                    self.get_piece(piece_id)
            self.connection.execute(
                "DELETE FROM QuiltPlacementFabric WHERE QuiltID=? AND QuiltBlockID=?", (quilt_id, block_id))
            self.connection.executemany(
                "INSERT INTO QuiltPlacementFabric (QuiltID, QuiltBlockID, PlacementID, FabricPieceID) "
                "VALUES (?, ?, ?, ?)",
                ((quilt_id, block_id, placement_id, piece_id)
                 for placement_id, ids in assignments.items() for piece_id in sorted(set(ids))))
            self._touch_quilt(quilt_id)

    def quilt_layouts(self, quilt_id):
        self.get_quilt(quilt_id)
        return [dict(row) for row in self.connection.execute(
            "SELECT ID, QuiltRevision, Revision, DateCreated FROM QuiltLayout WHERE QuiltID=? ORDER BY ID",
            (quilt_id,))]

    def get_quilt_layout(self, layout_id):
        row = self.connection.execute("SELECT * FROM QuiltLayout WHERE ID=?", (layout_id,)).fetchone()
        if row is None:
            raise FieldError("MissingRecord", "QuiltLayout")
        result = dict(row)
        try:
            result["LayoutData"] = json.loads(result["LayoutData"])
        except (ValueError, TypeError) as error:
            raise FieldError("DatabaseFormat", "QuiltLayout", detail=str(error)) from error
        return result

    def delete_quilt_layout(self, quilt_id, layout_id, revision):
        self.delete_quilt_layouts(quilt_id, {layout_id: revision})

    def delete_quilt_layouts(self, quilt_id, revisions):
        if not revisions:
            raise FieldError("NoHighlight", "QuiltLayout")
        with self._write_transaction():
            for layout_id, revision in revisions.items():
                saved = self.get_quilt_layout(layout_id)
                if saved["QuiltID"] != quilt_id or saved["Revision"] != revision:
                    raise FieldError("Conflict", "QuiltLayout")
            self.connection.executemany("DELETE FROM QuiltLayout WHERE ID=?", ((key,) for key in revisions))

    def _quilt_layout_inputs(self, quilt_id, revision):
        self._quilt_revision(quilt_id, revision)
        uses = []
        for use in self.quilt_uses(quilt_id):
            block = self.get_block(use["ID"])
            if block["Status"] != "Approved":
                raise FieldError("Choice", "QuiltBlock")
            uses.append({"block": block, "quantity": use["Quantity"],
                         "parts": self.block_parts(use["ID"]),
                         "placements": self.block_placements(use["ID"])})
        if not uses:
            raise FieldError("Required", "QuiltBlock")
        return uses

    def create_quilt_layouts(self, quilt_id, revision, width, length):
        if any(type(value) is not int or not 0 < value <= MAX_INCHES * UNITS_PER_INCH
               for value in (width, length)):
            raise FieldError("Measurement", "Quilt")
        uses = self._quilt_layout_inputs(quilt_id, revision)
        plans, stopped = generate_layouts(uses, width, length)
        ids = []
        if plans:
            with self._write_transaction():
                if self._quilt_layout_inputs(quilt_id, revision) != uses:
                    raise FieldError("Conflict", "Quilt")
                for placements in plans:
                    timestamp = now()
                    data = {"width": width, "length": length, "uses": uses, "placements": placements}
                    ids.append(self.connection.execute(
                        "INSERT INTO QuiltLayout (QuiltID, QuiltRevision, LayoutData, DateCreated, DateModified) "
                        "VALUES (?, ?, ?, ?, ?)", (quilt_id, revision, json.dumps(data), timestamp, timestamp),
                    ).lastrowid)
        return ids, stopped

    def create_quilt_layout_draft(self, quilt_id, revision, width, length):
        if any(type(value) is not int or not 0 < value <= MAX_INCHES * UNITS_PER_INCH
               for value in (width, length)):
            raise FieldError("Measurement", "Quilt")
        uses = self._quilt_layout_inputs(quilt_id, revision)
        if sum(use["quantity"] for use in uses) > MAX_LAYOUT_BLOCKS:
            raise FieldError("Database", "QuiltLayout",
                             detail=f"Layout drafts support at most {MAX_LAYOUT_BLOCKS} block copies.")
        placements = [{"block_id": use["block"]["ID"], "x": "0", "y": "0", "rotation": 0, "in_tray": True}
                      for use in uses for _ in range(use["quantity"])]
        data = {"width": width, "length": length, "uses": uses, "placements": placements}
        with self._write_transaction():
            if self._quilt_layout_inputs(quilt_id, revision) != uses:
                raise FieldError("Conflict", "Quilt")
            timestamp = now()
            return self.connection.execute(
                "INSERT INTO QuiltLayout (QuiltID, QuiltRevision, LayoutData, DateCreated, DateModified) "
                "VALUES (?, ?, ?, ?, ?)", (quilt_id, revision, json.dumps(data), timestamp, timestamp),
            ).lastrowid

    def save_quilt_layout(self, layout_id, revision, placements):
        with self._write_transaction():
            saved = self.get_quilt_layout(layout_id)
            if saved["Revision"] != revision:
                raise FieldError("Conflict", "QuiltLayout")
            data = saved["LayoutData"]
            expected = Counter({use["block"]["ID"]: use["quantity"] for use in data["uses"]})
            actual = Counter()
            clean = []
            try:
                for item in placements:
                    block_id, rotation = item["block_id"], item["rotation"]
                    in_tray = item.get("in_tray", False)
                    if type(block_id) is not int or type(rotation) is not int or rotation not in range(0, 360, 45):
                        raise ValueError("Invalid block or rotation")
                    if type(in_tray) is not bool:
                        raise ValueError("Invalid tray status")
                    x, y = str(item["x"]), str(item["y"])
                    if len(x) > 250 or len(y) > 250:
                        raise ValueError("Position is too long")
                    x, y = str(Fraction(x)), str(Fraction(y))
                    actual[block_id] += 1
                    clean.append({"block_id": block_id, "x": x, "y": y, "rotation": rotation,
                                  "in_tray": in_tray})
                if actual != expected:
                    raise ValueError("Block quantities do not match the saved layout")
            except (KeyError, TypeError, ValueError, ZeroDivisionError) as error:
                raise FieldError("Database", "QuiltLayout", detail=str(error)) from error
            data["placements"] = clean
            self.connection.execute(
                "UPDATE QuiltLayout SET LayoutData=?, Revision=Revision+1, DateModified=? WHERE ID=?",
                (json.dumps(data), now(), layout_id))

    def quilt_plans(self, quilt_id):
        self.get_quilt(quilt_id)
        return [dict(row) for row in self.connection.execute(
            "SELECT ID, QuiltID, QuiltRevision, DateCreated FROM QuiltPlan WHERE QuiltID=? ORDER BY ID DESC",
            (quilt_id,))]

    def get_quilt_plan(self, plan_id):
        row = self.connection.execute("SELECT * FROM QuiltPlan WHERE ID=?", (plan_id,)).fetchone()
        if row is None:
            raise FieldError("MissingRecord", "QuiltPlan")
        result = dict(row)
        try:
            result["PlanData"] = json.loads(result["PlanData"])
        except (ValueError, TypeError) as error:
            raise FieldError("DatabaseFormat", "QuiltPlan", detail=str(error)) from error
        return result

    def delete_quilt_plans(self, quilt_id, plan_ids):
        if not plan_ids:
            raise FieldError("NoHighlight", "QuiltPlan")
        with self._write_transaction():
            for plan_id in plan_ids:
                if self.get_quilt_plan(plan_id)["QuiltID"] != quilt_id:
                    raise FieldError("Conflict", "QuiltPlan")
            self.connection.executemany("DELETE FROM QuiltPlan WHERE ID=?", ((key,) for key in plan_ids))

    def _quilt_plan_inputs(self, quilt_id, revision, selected_ids):
        self._quilt_revision(quilt_id, revision)
        records = self.quilt_uses(quilt_id)
        if not records:
            raise FieldError("Required", "QuiltBlock")
        uses = []
        for record in records:
            block = self.get_block(record["ID"])
            if block["Status"] != "Approved":
                raise FieldError("Choice", "QuiltBlock")
            uses.append({"block": block, "parts": self.block_parts(block["ID"]),
                         "placements": self.block_placements(block["ID"]),
                         "fabric_rule": self.block_fabric_rule(block["ID"]),
                         "quantity": record["Quantity"]})
        mappings = {}
        for row in self.quilt_mappings(quilt_id):
            mappings.setdefault(row["PartColor"], []).append(row["InventoryColor"])
        return (self.get_quilt(quilt_id), uses, mappings, self.pieces(selected_ids=selected_ids),
                self.quilt_part_fabrics(quilt_id), self.quilt_placement_fabrics(quilt_id))

    def create_quilt_plan(self, quilt_id, revision, selected_ids=None, reuse_decision=None):
        inputs = self._quilt_plan_inputs(quilt_id, revision, selected_ids)
        quilt, uses, mappings, sources, assignments, placement_assignments = inputs
        draft = plan_quilt(uses, mappings, sources, assignments, reuse_decision, placement_assignments)
        draft.update(quilt=quilt, uses=uses, mappings=mappings, assignments=assignments,
                     placement_assignments=placement_assignments)
        with self._write_transaction():
            if self._quilt_plan_inputs(quilt_id, revision, selected_ids) != inputs:
                raise FieldError("Database", "Quilt", reason="planning", detail=(
                    "The quilt or selected inventory changed during planning. No plan was saved; try again."))
            return self.connection.execute(
                "INSERT INTO QuiltPlan (QuiltID, QuiltRevision, PlanData, DateCreated) VALUES (?, ?, ?, ?)",
                (quilt_id, revision, json.dumps(draft), now())).lastrowid

    def get_piece(self, piece_id):
        row = self.connection.execute("SELECT * FROM FabricPiece WHERE ID = ?", (piece_id,)).fetchone()
        if row is None:
            raise FieldError("MissingRecord", "FabricPieceID")
        return dict(row)

    def save_piece(self, values, piece_id=None, revision=None):
        with self.connection:
            return self._save_piece(values, piece_id, revision)

    def update_pieces(self, piece_ids, expected_revisions, changes):
        piece_ids = tuple(piece_ids)
        if not piece_ids or len(set(piece_ids)) != len(piece_ids):
            raise FieldError("NoHighlight", "Fabric Inventory")
        if not isinstance(expected_revisions, dict):
            raise FieldError("Binding", "FabricPieceID", detail="selected record revisions are missing")
        if set(expected_revisions) != set(piece_ids):
            raise FieldError("Binding", "FabricPieceID", detail="selected record revisions do not match")
        if not isinstance(changes, dict):
            raise FieldError("Binding", "FabricPiece", detail="bulk update fields must be a mapping")
        if not changes or not set(changes) <= set(FABRIC_NAMES):
            if not changes:
                raise FieldError("Required", "Update")
            raise FieldError("Binding", "FabricPiece", detail="unknown fields in bulk update")
        with self.connection:
            for piece_id in piece_ids:
                row = self.get_piece(piece_id)
                revision = expected_revisions[piece_id]
                if row["Revision"] != revision:
                    raise FieldError("Conflict", "FabricPieceID")
                values = {
                    field.name: (
                        display_measurement(row[field.name])
                        if field.kind == "length" and row[field.name] is not None
                        else "" if field.kind == "length" or row[field.name] is None
                        else str(row[field.name])
                    )
                    for field in FABRIC_FIELDS
                }
                values.update(changes)
                self._save_piece(values, piece_id, revision)
        return tuple(piece_ids)

    def _save_piece(self, values, piece_id=None, revision=None):
        if set(values) != set(FABRIC_NAMES):
            validate_fields(FABRIC_FIELDS, values)
        values = {
            name: "" if values[name] is None and name in ("Color", "FabricPattern", "StorageLocation")
            else values[name] for name in FABRIC_NAMES
        }
        clean = self._validate_fields(FABRIC_FIELDS, values, "FabricPiece")
        clean["ColorValue"] = int(clean["ColorValue"]) if clean["ColorValue"] else None
        timestamp = now()
        for name in DROPDOWN_FIELDS:
            if DROPDOWN_FIELDS[name].kind == "dropdown":
                if not clean[name]:
                    clean[name] = None
                else:
                    clean[name] = self._dropdown_item(name, clean[name])
        if piece_id is None:
            columns = ", ".join(FABRIC_NAMES)
            placeholders = ", ".join("?" for _ in FABRIC_NAMES)
            cursor = self.connection.execute(
                f"INSERT INTO FabricPiece ({columns}, DateCreated, DateModified) "
                f"VALUES ({placeholders}, ?, ?)", (*clean.values(), timestamp, timestamp),
            )
            piece_id, before, action = cursor.lastrowid, None, "Added"
        else:
            before = self.get_piece(piece_id)
            if before["Revision"] != revision:
                raise FieldError("Conflict", "FabricPieceID")
            if all(before[name] == value for name, value in clean.items()):
                return piece_id
            assignments = ", ".join(f"{name} = ?" for name in FABRIC_NAMES)
            cursor = self.connection.execute(
                f"UPDATE FabricPiece SET {assignments}, Revision = Revision + 1, DateModified = ? "
                "WHERE ID = ? AND Revision = ?",
                (*clean.values(), timestamp, piece_id, revision),
            )
            if cursor.rowcount != 1:
                raise FieldError("Conflict", "FabricPieceID")
            action = "Updated"
        after = self.get_piece(piece_id)
        self.connection.execute(
            "INSERT INTO FabricHistory (FabricPieceID, Action, BeforeValues, AfterValues, DateCreated) "
            "VALUES (?, ?, ?, ?, ?)",
            (piece_id, action, json.dumps(before) if before else None, json.dumps(after), timestamp),
        )
        return piece_id

    def _back_draft(self, back_id, original):
        back = self.get_quilt_back(back_id)
        if back["Status"] != "Draft" or back != original:
            raise FieldError("Conflict", "QuiltBackID")
        return back

    def _save_back_entry(self, back_name, quilt_width, quilt_length, margin, seam_allowance,
                         side_margin, back_id, original):
        name = validate_fields(
            (Field("BackName", required=True),), {"BackName": back_name},
        )["BackName"]
        dimensions = {
            "QuiltWidth": quilt_width, "QuiltLength": quilt_length, "Margin": margin,
            "SideMargin": side_margin, "SeamAllowance": seam_allowance,
        }
        for field, value in dimensions.items():
            minimum = 1 if field in ("QuiltWidth", "QuiltLength") else 0
            if type(value) is not int or not minimum <= value <= MAX_INCHES * 1_000_000:
                raise FieldError("Measurement", field)
        timestamp = now()
        if back_id is None:
            # A Draft without panel rows has no saved layout.
            return self.connection.execute(
                "INSERT INTO QuiltBack (BackName, QuiltWidth, QuiltLength, Margin, SeamAllowance, "
                "SideMargin, BackWidth, BackLength, LayoutDirection, RatioTier, GrainConsistent, "
                "Status, DateCreated, DateModified) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'single', 0, 1, 'Draft', ?, ?)",
                (name, quilt_width, quilt_length, margin, seam_allowance, side_margin,
                 quilt_width + 2 * side_margin, quilt_length + 2 * margin, timestamp, timestamp),
            ).lastrowid
        back = self._back_draft(back_id, original)
        if name == back["BackName"] and all(value == back[field] for field, value in dimensions.items()):
            return back_id
        if any(value != back[field] for field, value in dimensions.items()):
            self.connection.execute("DELETE FROM QuiltBackPanel WHERE QuiltBackID = ?", (back_id,))
            self.connection.execute(
                "UPDATE QuiltBack SET LayoutDirection = 'single', RatioTier = 0, GrainConsistent = 1 "
                "WHERE ID = ?", (back_id,),
            )
        self.connection.execute(
            "UPDATE QuiltBack SET BackName = ?, QuiltWidth = ?, QuiltLength = ?, Margin = ?, "
            "SeamAllowance = ?, SideMargin = ?, BackWidth = ?, BackLength = ?, DateModified = ? "
            "WHERE ID = ?",
            (name, quilt_width, quilt_length, margin, seam_allowance, side_margin,
             quilt_width + 2 * side_margin, quilt_length + 2 * margin, timestamp, back_id),
        )
        return back_id

    def save_back_entry(self, back_name, quilt_width, quilt_length, margin, seam_allowance,
                        *, side_margin=None, back_id=None, original=None):
        with self._write_transaction():
            return self._save_back_entry(
                back_name, quilt_width, quilt_length, margin, seam_allowance,
                margin if side_margin is None else side_margin, back_id, original,
            )

    def delete_back_draft(self, back_id, original):
        with self._write_transaction():
            self._back_draft(back_id, original)
            self.connection.execute(
                "DELETE FROM WorkingListMember WHERE RecordID = ? AND SelectionSetID IN "
                "(SELECT ID FROM WorkingListSet WHERE ScreenName = 'Quilt Backs')", (back_id,),
            )
            self.connection.execute("DELETE FROM QuiltBack WHERE ID = ?", (back_id,))

    def save_back_draft(self, back_name, quilt_width, quilt_length, margin, seam_allowance, layout,
                        *, side_margin=None, back_id=None, original=None):
        if side_margin is None:
            side_margin = margin
        if (not layout.panels or len(layout.panels) > MAX_PANELS or layout.ratio_tier < 0
                or layout.direction not in ("single", "vertical", "horizontal")):
            raise FieldError("Required", "FabricPieceID")
        if (layout.target_width != quilt_width + 2 * side_margin
                or layout.target_length != quilt_length + 2 * margin
                or layout.seam_allowance != seam_allowance):
            raise FieldError("Conflict", "QuiltBack")
        timestamp = now()
        with self._write_transaction():
            if back_id is not None:
                self._back_draft(back_id, original)
            sources = {}
            source_cuts = {}
            for panel in layout.panels:
                if min(panel.finished_width, panel.finished_length) < MINIMUM_PART:
                    raise FieldError("Measurement", "Panel")
                source = self.get_piece(panel.source_id)
                if source["Revision"] != panel.source_revision or source["Status"] != "Available":
                    raise FieldError("Conflict", "FabricPieceID")
                if panel.palette_color not in PALETTE:
                    raise FieldError("Choice", "PaletteColor")
                if (panel.source_x < 0 or panel.source_y < 0
                        or panel.source_x + panel.cut_width > source["UsableWidth"]
                        or panel.source_y + panel.cut_length > source["UsableLength"]):
                    raise FieldError("Measurement", "Panel")
                expected_grain = (
                    "x" if source["GrainDirection"] == "Along Width" else
                    "y" if source["GrainDirection"] == "Along Length" else None
                )
                if panel.grain_axis != expected_grain:
                    raise FieldError("Conflict", "GrainDirection")
                rect = (panel.source_x, panel.source_y, panel.cut_width, panel.cut_length)
                for previous in source_cuts.setdefault(panel.source_id, []):
                    if (rect[0] < previous[0] + previous[2]
                            and previous[0] < rect[0] + rect[2]
                            and rect[1] < previous[1] + previous[3]
                            and previous[1] < rect[1] + rect[3]):
                        raise FieldError("Measurement", "Panel")
                source_cuts[panel.source_id].append(rect)
                sources[panel.source_id] = source
            known_grains = {panel.grain_axis for panel in layout.panels if panel.grain_axis}
            if layout.grain_consistent != (len(known_grains) <= 1):
                raise FieldError("Conflict", "GrainDirection")
            ordered = sorted(layout.panels, key=lambda panel: panel.number)
            if [panel.number for panel in ordered] != list(range(1, len(ordered) + 1)):
                raise FieldError("Measurement", "Panel")
            position = 0
            for index, panel in enumerate(ordered):
                joins = int(index > 0) + int(index < len(ordered) - 1)
                if layout.direction == "vertical":
                    valid = (
                        panel.x == position and panel.y == 0
                        and panel.finished_length == layout.target_length
                        and panel.cut_width == panel.finished_width + joins * seam_allowance
                        and panel.cut_length == layout.target_length
                    )
                    position += panel.finished_width
                elif layout.direction == "horizontal":
                    valid = (
                        panel.y == position and panel.x == 0
                        and panel.finished_width == layout.target_width
                        and panel.cut_length == panel.finished_length + joins * seam_allowance
                        and panel.cut_width == layout.target_width
                    )
                    position += panel.finished_length
                else:
                    valid = (
                        len(ordered) == 1 and panel.x == panel.y == 0
                        and panel.finished_width == layout.target_width
                        and panel.finished_length == layout.target_length
                        and panel.cut_width == layout.target_width
                        and panel.cut_length == layout.target_length
                    )
                if not valid:
                    raise FieldError("Measurement", "Panel")
            if ((layout.direction == "vertical" and position != layout.target_width)
                    or (layout.direction == "horizontal" and position != layout.target_length)):
                raise FieldError("Measurement", "Panel")
            back_id = self._save_back_entry(
                back_name, quilt_width, quilt_length, margin, seam_allowance, side_margin, back_id, original,
            )
            self.connection.execute(
                "UPDATE QuiltBack SET LayoutDirection = ?, RatioTier = ?, GrainConsistent = ?, "
                "DateModified = ? WHERE ID = ?",
                ("single" if len(layout.panels) == 1 else layout.direction, layout.ratio_tier,
                 int(layout.grain_consistent), timestamp, back_id),
            )
            self.connection.execute("DELETE FROM QuiltBackPanel WHERE QuiltBackID = ?", (back_id,))
            self.connection.executemany(
                "INSERT INTO QuiltBackPanel (QuiltBackID, PanelNumber, FabricPieceID, "
                "SourceRevision, FabricName, InventoryColor, SourceGrain, SourceWidth, "
                "SourceLength, PaletteColor, "
                "CutWidth, CutLength, FinishedWidth, "
                "FinishedLength, GrainAxis, SourceX, SourceY, X, Y) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ((back_id, panel.number, panel.source_id, panel.source_revision,
                  panel.source_name, panel.source_color, sources[panel.source_id]["GrainDirection"],
                  sources[panel.source_id]["UsableWidth"], sources[panel.source_id]["UsableLength"],
                  panel.palette_color, panel.cut_width, panel.cut_length, panel.finished_width,
                  panel.finished_length, panel.grain_axis, panel.source_x, panel.source_y,
                  panel.x, panel.y)
                 for panel in layout.panels),
            )
        return back_id

    def quilt_backs(self, filters=None, selected_ids=None, sort=None):
        values = {field.name: "" for field in BACK_FILTER_FIELDS} if filters is None else filters
        clean = self._validate_fields(BACK_FILTER_FIELDS, values, "Quilt Backs Filter")
        order = self.load_sort("QuiltBackSort") if sort is None else normalize_sort(sort, BACK_COLUMNS)
        clauses, args = [], []
        if clean["BackName"]:
            clauses.append("instr(lower(BackName), lower(?)) > 0")
            args.append(clean["BackName"])
        if clean["Status"]:
            clauses.append("Status = ?")
            args.append(clean["Status"])
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        sql_order = ", ".join(f'"{name}" COLLATE NOCASE {direction}' for name, direction in order)
        rows = [dict(row) for row in self.connection.execute(
            "SELECT ID, BackName, BackWidth, BackLength, Status, DateModified "
            f"FROM QuiltBack{where} ORDER BY {sql_order}", args,
        )]
        if selected_ids is not None:
            allowed = set(selected_ids)
            rows = [row for row in rows if row["ID"] in allowed]
        return rows

    def get_quilt_back(self, back_id):
        row = self.connection.execute("SELECT * FROM QuiltBack WHERE ID = ?", (back_id,)).fetchone()
        if row is None:
            raise FieldError("MissingRecord", "QuiltBackID")
        back = dict(row)
        back["Panels"] = [dict(panel) for panel in self.connection.execute(
            "SELECT * FROM QuiltBackPanel WHERE QuiltBackID = ? ORDER BY PanelNumber", (back_id,),
        )]
        return back

    def confirm_back_cut(self, back_id, remnants, *, original=None):
        """Record operator-reported cuts and remnants with inventory history atomically."""
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            back = self.get_quilt_back(back_id)
            if (back["Status"] != "Draft" or not back["Panels"]
                    or original is not None and back != original):
                raise FieldError("Conflict", "QuiltBackID")
            panels_by_source = {}
            for panel in back["Panels"]:
                panels_by_source.setdefault(panel["FabricPieceID"], []).append(panel)
            if set(remnants) != set(panels_by_source):
                raise FieldError("Binding", "Remnants", detail="one remainder entry is required per source piece")
            timestamp = now()
            for source_id, panels in panels_by_source.items():
                source = self.get_piece(source_id)
                expected_revision = panels[0]["SourceRevision"]
                if (any(panel["SourceRevision"] != expected_revision for panel in panels)
                        or source["Revision"] != expected_revision or source["Status"] != "Available"):
                    raise FieldError("Conflict", "FabricPieceID")
                planned_cut_area = sum(panel["CutWidth"] * panel["CutLength"] for panel in panels)
                remaining = remnants[source_id]
                remnant_values = None
                if remaining is not None:
                    if not isinstance(remaining, (tuple, list)) or len(remaining) != 2:
                        raise FieldError("Binding", "Remnants", detail="a remnant needs width and length")
                    width = measurement(str(remaining[0]), "UsableWidth")
                    length = measurement(str(remaining[1]), "UsableLength")
                    remnant_values = {
                        **{name: source[name] for name in FABRIC_NAMES},
                        "UsableWidth": width,
                        "UsableLength": length,
                        "Status": "Available",
                        "Notes": f"Reusable remnant from Quilt Back {back_id}, source {source_id}.",
                    }
                before = source
                cursor = self.connection.execute(
                    "UPDATE FabricPiece SET Status = 'Retired', Revision = Revision + 1, "
                    "DateModified = ? WHERE ID = ? AND Revision = ? AND Status = 'Available'",
                    (timestamp, source_id, expected_revision),
                )
                if cursor.rowcount != 1:
                    raise FieldError("Conflict", "FabricPieceID")
                after = self.get_piece(source_id)
                self.connection.execute(
                    "INSERT INTO FabricHistory (FabricPieceID, Action, BeforeValues, AfterValues, DateCreated) "
                    "VALUES (?, 'Updated', ?, ?, ?)",
                    (source_id, json.dumps(before), json.dumps(after), timestamp),
                )
                remnant_id = self._add_piece_in_transaction(remnant_values, timestamp) if remnant_values else None
                self.connection.execute(
                    "INSERT INTO QuiltBackCutSource (QuiltBackID, FabricPieceID, SourceRevision, "
                    "BeforeValues, AfterValues, PlannedCutArea, RemnantPieceID) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (back_id, source_id, expected_revision, json.dumps(before), json.dumps(after),
                     planned_cut_area, remnant_id),
                )
            self.connection.execute(
                "UPDATE QuiltBack SET Status = 'Cut', DateModified = ? WHERE ID = ? AND Status = 'Draft'",
                (timestamp, back_id),
            )
            self.connection.commit()
        except (sqlite3.Error, FieldError, TypeError, ValueError):
            self.connection.rollback()
            raise
        return self.get_quilt_back(back_id)

    def _add_piece_in_transaction(self, values, timestamp):
        if set(values) != set(FABRIC_NAMES):
            raise FieldError("Binding", "FabricPiece")
        clean = {
            name: "" if values[name] is None and name in ("Color", "FabricPattern", "StorageLocation")
            else values[name] for name in FABRIC_NAMES
        }
        for name in DROPDOWN_FIELDS:
            if DROPDOWN_FIELDS[name].kind == "dropdown":
                clean[name] = self._dropdown_item(name, clean[name]) if clean[name] else None
        columns = ", ".join(FABRIC_NAMES)
        placeholders = ", ".join("?" for _ in FABRIC_NAMES)
        cursor = self.connection.execute(
            f"INSERT INTO FabricPiece ({columns}, DateCreated, DateModified) "
            f"VALUES ({placeholders}, ?, ?)",
            (*(clean[name] for name in FABRIC_NAMES), timestamp, timestamp),
        )
        piece_id = cursor.lastrowid
        after = self.get_piece(piece_id)
        self.connection.execute(
            "INSERT INTO FabricHistory (FabricPieceID, Action, BeforeValues, AfterValues, DateCreated) "
            "VALUES (?, 'Added', NULL, ?, ?)",
            (piece_id, json.dumps(after), timestamp),
        )
        return piece_id

    def mark_quilt_back_assembled(self, back_id):
        with self.connection:
            cursor = self.connection.execute(
                "UPDATE QuiltBack SET Status = 'Assembled', DateModified = ? "
                "WHERE ID = ? AND Status = 'Cut'", (now(), back_id),
            )
            if cursor.rowcount != 1:
                if self.connection.execute(
                    "SELECT 1 FROM QuiltBack WHERE ID = ?", (back_id,),
                ).fetchone() is None:
                    raise FieldError("MissingRecord", "QuiltBackID")
                raise FieldError("Conflict", "QuiltBackID")
        return self.get_quilt_back(back_id)

    def pieces(self, filters=None, selected_ids=None, sort=DEFAULT_SORT):
        values = {field.name: "" for field in FILTER_FIELDS} if filters is None else filters
        clean = validate_fields(FILTER_FIELDS, values)
        order = normalize_sort(sort)
        clauses, args = [], []
        for name in ("FabricName", "Color", "FabricPattern", "StorageLocation"):
            if clean[name]:
                clauses.append(f"instr(lower({name}), lower(?)) > 0")
                args.append(clean[name])
        for name, column, operator in (
                ("MinimumWidth", "UsableWidth", ">="), ("MaximumWidth", "UsableWidth", "<="),
                ("MinimumLength", "UsableLength", ">="), ("MaximumLength", "UsableLength", "<=")):
            if clean[name] is not None:
                clauses.append(f"{column} {operator} ?")
                args.append(clean[name])
        if clean["Status"]:
            clauses.append("Status = ?")
            args.append(clean["Status"])
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        order_sql = ", ".join(
            f"{field}{'' if field in ('ID', 'UsableWidth', 'UsableLength', 'ColorValue') else ' COLLATE NOCASE'} {direction}"
            for field, direction in order
        )
        rows = [dict(row) for row in self.connection.execute(
            f"SELECT * FROM FabricPiece{where} ORDER BY {order_sql}", args,
        )]
        after = (modified_date_boundary(clean["AfterDateModified"], "AfterDateModified")
                 if clean["AfterDateModified"] else None)
        before = (modified_date_boundary(clean["BeforeDateModified"], "BeforeDateModified")
                  if clean["BeforeDateModified"] else None)
        if after is not None or before is not None:
            filtered = []
            for row in rows:
                try:
                    modified = datetime.fromisoformat(row["DateModified"]).astimezone(timezone.utc)
                except (ValueError, TypeError, OverflowError, OSError) as error:
                    raise FieldError("DatabaseFormat", "DateModified",
                                     detail=f"Invalid modification timestamp for fabric {row['ID']}.") from error
                if (after is None or modified >= after) and (before is None or modified <= before):
                    filtered.append(row)
            rows = filtered
        if selected_ids is not None:
            allowed = set(selected_ids)
            rows = [row for row in rows if row["ID"] in allowed]
        return rows

    def history(self, piece_id, filters=None, selected_ids=None, sort=None):
        self.get_piece(piece_id)
        values = {field.name: "" for field in HISTORY_FILTER_FIELDS} if filters is None else filters
        clean = validate_fields(HISTORY_FILTER_FIELDS, values)
        order = self.load_sort("HistorySort") if sort is None else normalize_sort(sort, HISTORY_COLUMNS)
        clauses, args = ["FabricPieceID = ?"], [piece_id]
        if clean["Action"]:
            clauses.append("Action = ?")
            args.append(clean["Action"])
        if clean["DateCreated"]:
            clauses.append("instr(lower(DateCreated), lower(?)) > 0")
            args.append(clean["DateCreated"])
        if clean["Values"]:
            clauses.append(
                "instr(lower(coalesce(BeforeValues, '') || ' ' || coalesce(AfterValues, '')), lower(?)) > 0"
            )
            args.append(clean["Values"])
        sql_order = ", ".join(
            f'"{field}" COLLATE NOCASE {direction}' for field, direction in order
        )
        rows = [dict(row) for row in self.connection.execute(
            "SELECT * FROM FabricHistory WHERE " + " AND ".join(clauses) + f" ORDER BY {sql_order}", args,
        )]
        if selected_ids is not None:
            allowed = set(selected_ids)
            rows = [row for row in rows if row["ID"] in allowed]
        return rows

    def _working_list_scope(self, screen, scope):
        if screen not in WORKING_LIST_SCREENS:
            raise FieldError("Choice", "Screen")
        if screen == "DropDown":
            if isinstance(scope, str):
                table_name, field_name = "FabricPiece", scope
            elif isinstance(scope, (tuple, list)) and len(scope) == 2:
                table_name, field_name = scope
            else:
                raise FieldError("Choice", "FieldName")
            if ((table_name, field_name) != ALL_DROPDOWN_SCOPE
                    and (table_name not in DROPDOWN_SCOPE_FIELDS
                         or field_name not in DROPDOWN_SCOPE_FIELDS[table_name])):
                raise FieldError("Choice", "FieldName")
            return json.dumps((table_name, field_name), separators=(",", ":"))
        if screen == "History":
            try:
                piece_id = int(scope)
            except (TypeError, ValueError) as error:
                raise FieldError("Choice", "FabricPieceID") from error
            self.get_piece(piece_id)
            return str(piece_id)
        if scope not in (None, ""):
            raise FieldError("Choice", "Screen")
        return ""

    def _working_list_rows(self, screen, scope):
        if screen == "DropDown":
            table_name, field_name = json.loads(scope)
            return self.dropdown_rows(field_name, table_name=table_name, include_inactive=True)
        if screen == "History":
            return self.history(int(scope))
        if screen == "Quilt Backs":
            return self.quilt_backs()
        return self.help_rows()

    def save_set(self, name, ids, screen="Fabric", scope=None):
        if screen in WORKING_LIST_SCREENS:
            scope_name = self._working_list_scope(screen, scope)
            name = validate_fields((Field("SetName", required=True),), {"SetName": name})["SetName"]
            ids = sorted(set(ids))
            if not ids:
                raise FieldError("EmptySet", "SetName")
            valid_ids = {row["ID"] for row in self._working_list_rows(screen, scope_name)}
            if any(record_id not in valid_ids for record_id in ids):
                raise FieldError("MissingRecord", screen)
            with self.connection:
                if self.connection.execute(
                    "SELECT 1 FROM WorkingListSet WHERE ScreenName = ? AND ScopeName = ? "
                    "AND SetName = ? COLLATE NOCASE", (screen, scope_name, name),
                ).fetchone():
                    raise FieldError("DuplicateSet", "SetName")
                cursor = self.connection.execute(
                    "INSERT INTO WorkingListSet (ScreenName, ScopeName, SetName, DateCreated) "
                    "VALUES (?, ?, ?, ?)", (screen, scope_name, name, now()),
                )
                self.connection.executemany(
                    "INSERT INTO WorkingListMember (SelectionSetID, RecordID) VALUES (?, ?)",
                    ((cursor.lastrowid, record_id) for record_id in ids),
                )
                return cursor.lastrowid
        table, members, column = SELECTION_TABLES[screen]
        name = validate_fields((Field("SetName", required=True),), {"SetName": name})["SetName"]
        ids = sorted(set(ids))
        if not ids:
            raise FieldError("EmptySet", "SetName")
        with self.connection:
            if self.connection.execute(
                    f"SELECT 1 FROM {table} WHERE SetName = ? COLLATE NOCASE", (name,)).fetchone():
                raise FieldError("DuplicateSet", "SetName")
            for record_id in ids:
                {"Fabric": self.get_piece, "ErrorMessage": self.get_error,
                 "QuiltBlock": self.get_block, "Block Template": self.get_template}[screen](record_id)
            cursor = self.connection.execute(
                f"INSERT INTO {table} (SetName, DateCreated) VALUES (?, ?)", (name, now()),
            )
            self.connection.executemany(
                f"INSERT INTO {members} (SelectionSetID, {column}) VALUES (?, ?)",
                ((cursor.lastrowid, piece_id) for piece_id in ids),
            )
            return cursor.lastrowid

    def sets(self, screen="Fabric", scope=None):
        if screen in WORKING_LIST_SCREENS:
            scope_name = self._working_list_scope(screen, scope)
            return [dict(row) for row in self.connection.execute(
                "SELECT s.ID, s.SetName, count(m.RecordID) AS RecordCount "
                "FROM WorkingListSet s LEFT JOIN WorkingListMember m ON s.ID = m.SelectionSetID "
                "WHERE s.ScreenName = ? AND s.ScopeName = ? "
                "GROUP BY s.ID ORDER BY s.SetName COLLATE NOCASE, s.ID",
                (screen, scope_name),
            )]
        table, members, column = SELECTION_TABLES[screen]
        return [dict(row) for row in self.connection.execute(
            f"SELECT s.ID, s.SetName, count(m.{column}) AS RecordCount "
            f"FROM {table} s LEFT JOIN {members} m ON s.ID = m.SelectionSetID "
            "GROUP BY s.ID ORDER BY s.SetName COLLATE NOCASE, s.ID",
        )]

    def set_members(self, set_id, screen="Fabric", scope=None):
        if screen in WORKING_LIST_SCREENS:
            scope_name = self._working_list_scope(screen, scope)
            if self.connection.execute(
                "SELECT 1 FROM WorkingListSet WHERE ID = ? AND ScreenName = ? AND ScopeName = ?",
                (set_id, screen, scope_name),
            ).fetchone() is None:
                raise FieldError("MissingRecord", "SelectionSetID")
            return [row[0] for row in self.connection.execute(
                "SELECT RecordID FROM WorkingListMember WHERE SelectionSetID = ? ORDER BY RecordID",
                (set_id,),
            )]
        table, members, column = SELECTION_TABLES[screen]
        if self.connection.execute(f"SELECT 1 FROM {table} WHERE ID = ?", (set_id,)).fetchone() is None:
            raise FieldError("MissingRecord", "SelectionSetID")
        return [row[0] for row in self.connection.execute(
            f"SELECT {column} FROM {members} WHERE SelectionSetID = ? ORDER BY {column}",
            (set_id,),
        )]

    def delete_set(self, set_id, screen="Fabric", scope=None):
        if screen in WORKING_LIST_SCREENS:
            scope_name = self._working_list_scope(screen, scope)
            with self.connection:
                cursor = self.connection.execute(
                    "DELETE FROM WorkingListSet WHERE ID = ? AND ScreenName = ? AND ScopeName = ?",
                    (set_id, screen, scope_name),
                )
                if cursor.rowcount != 1:
                    raise FieldError("MissingRecord", "SelectionSetID")
            return
        table, _, _ = SELECTION_TABLES[screen]
        with self.connection:
            cursor = self.connection.execute(f"DELETE FROM {table} WHERE ID = ?", (set_id,))
            if cursor.rowcount != 1:
                raise FieldError("MissingRecord", "SelectionSetID")

    def _update_snap_distance_help(self):
        defaults = default_help()
        pairs = {}
        hover, full = defaults["Block Sketch", "ScreenHelp"]
        pairs["Block Sketch"] = (hover, full.replace(
            "The Setup Snap Distance controls proximity to part and block edges in finished inches; "
            "grid choices last for this sketch session.",
            "All four block edges are snap targets. Settings last for this sketch session."))
        hover, full = defaults["Draw Seam", "ScreenHelp"]
        pairs["Draw Seam"] = (hover, full.replace(
            "Setup Snap Distance controls proximity to corners and boundaries in unscaled inches. "
            "Other boundary points remain available.",
            "Clicks on or inside a circle select its exact corner. Other boundary points remain available."))
        hover, full = defaults["Setup", "ScreenHelp"]
        pairs["Setup"] = (
            "Back up saved data or restore a backup to a separate database.",
            full.removesuffix(" Save Snap Distance sets how near sketch objects must be to snap targets, "
                              "from 1/4 to 4 inches."))
        for screen, old_pair in pairs.items():
            self.connection.execute(
                "UPDATE HelpText SET HoverText=?, FullText=? WHERE TableName=? AND FieldName='ScreenHelp' "
                "AND HoverText=? AND FullText=?", (*defaults[screen, "ScreenHelp"], screen, *old_pair))

    def save_sort(self, sort, screen="FabricInventorySort"):
        fields, _ = SAVED_SORTS[screen]
        clean = normalize_sort(sort, fields)
        with self.connection:
            self.connection.execute(
                "INSERT INTO ScreenState VALUES (?, ?) "
                "ON CONFLICT(ScreenName) DO UPDATE SET StateValues = excluded.StateValues",
                (screen, json.dumps(clean)),
            )

    def snap_distance(self):
        row = self.connection.execute(
            "SELECT StateValues FROM ScreenState WHERE ScreenName='SketchSnapDistance'").fetchone()
        if row is None:
            return UNITS_PER_INCH
        try:
            value = json.loads(row[0])
            if type(value) is not int or not UNITS_PER_INCH // 4 <= value <= 4 * UNITS_PER_INCH:
                raise ValueError("Snap distance must be between 1/4 and 4 inches.")
            return value
        except (ValueError, TypeError) as error:
            raise FieldError("DatabaseFormat", "SnapDistance", detail=str(error)) from error

    def save_snap_distance(self, text):
        value = measurement(text, "SnapDistance")
        if not UNITS_PER_INCH // 4 <= value <= 4 * UNITS_PER_INCH:
            raise FieldError("Database", "SnapDistance", detail="Snap distance must be between 1/4 and 4 inches.")
        with self.connection:
            self.connection.execute(
                "INSERT INTO ScreenState VALUES ('SketchSnapDistance', ?) "
                "ON CONFLICT(ScreenName) DO UPDATE SET StateValues=excluded.StateValues", (json.dumps(value),))

    def load_sort(self, screen="FabricInventorySort"):
        fields, default = SAVED_SORTS[screen]
        row = self.connection.execute(
            "SELECT StateValues FROM ScreenState WHERE ScreenName = ?", (screen,),
        ).fetchone()
        if row is None:
            return default
        try:
            return normalize_sort(json.loads(row[0]), fields)
        except (ValueError, TypeError) as error:
            raise FieldError("DatabaseFormat", "Sort", detail=f"Saved sort is invalid: {error}") from error

    @staticmethod
    def _copy_to_new(source, destination):
        destination = Path(destination).expanduser().resolve()
        if destination.exists():
            raise FileExistsError(f"Destination already exists: {destination}. Choose a new filename.")
        handle, temporary = tempfile.mkstemp(prefix=".quilting-backup-", dir=destination.parent)
        os.close(handle)
        temporary = Path(temporary)
        try:
            target = sqlite3.connect(temporary)
            try:
                source.backup(target)
                Database.validate(target, allow_legacy=True)
            finally:
                target.close()
            # Publish only a complete copy; a racing destination must not be overwritten.
            os.link(temporary, destination)
        finally:
            temporary.unlink()
        return destination

    def backup(self, destination):
        return self._copy_to_new(self.connection, destination)

    @staticmethod
    def restore_to_new(source, destination):
        path = Path(source).expanduser().resolve()
        connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            Database.validate(connection, allow_legacy=True)
            return Database._copy_to_new(connection, destination)
        finally:
            connection.close()


class UpgradeRequired(FieldError):
    def __init__(self):
        super().__init__("DatabaseFormat", "Database", detail="A backed-up database upgrade is required.")
