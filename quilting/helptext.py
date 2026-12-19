"""Default help catalog, keyed by screen and field, column or button."""

from .model import (
    FABRIC_FIELDS, FILTER_FIELDS, GRAIN_DIRECTIONS, LIST_COLUMNS, PRINT_DIRECTIONS, SORT_FIELDS,
    STATUSES, Field,
)
from .errors import ERROR_COLUMNS, ERROR_FIELDS, ERROR_FILTER_FIELDS
from .blocks import BLOCK_COLUMNS, BLOCK_FIELDS, BLOCK_FILTER_FIELDS, COLORS, PART_FIELDS, PART_ENTRY_FIELDS, SHAPES
from .backs import PALETTE
from .back_plan_ui import PLAN_FILTER_FIELDS, PLAN_SORT_COLUMNS

NAVIGATION = ("Fabric", "Quilt Backs", "Block Template", "QuiltBlock", "Quilt", "DropDown", "HelpText", "ErrorMessage", "Setup", "Screen Help")
DROPDOWN_FORM_FIELDS = (
    Field("TableName", "choice"),
    Field("FieldName", "choice"),
    Field("ListItem"),
    Field("Def", "choice"),
    Field("Use", "choice"),
)
HELP_FIELDS = (
    Field("TableName", required=True),
    Field("FieldName", required=True),
    Field("HoverText", required=True, limit=4000, kind="memo", width=80),
    Field("FullText", required=True, limit=16000, kind="memo", width=80),
    Field("RichText", "choice", choices=("False", "True"), default="False"),
)
HELP_COLUMNS = ("ID", "TableName", "FieldName", "HoverText", "FullText", "RichText")
DROPDOWN_COLUMNS = ("ID", "TableName", "FieldName", "ListItem", "Def", "Use", "UserModified")
HISTORY_COLUMNS = ("ID", "Action", "DateCreated")
BACK_LAYOUT_COLUMNS = ("ID", "Layout", "Parts", "Seams", "Grain", "Minimum", "FabricArea")
BACK_COLUMNS = ("ID", "BackName", "BackWidth", "BackLength", "Status", "DateModified")
BACK_FILTER_FIELDS = (
    Field("BackName"),
    Field("Status", "choice", choices=("", "Draft", "Cut", "Assembled")),
)
DROPDOWN_FILTER_FIELDS = (
    Field("ListItem"),
    Field("Default", "choice", choices=("", "Yes", "No")),
)
HELP_FILTER_FIELDS = tuple(
    Field(name, "choice", choices=("", "False", "True"))
    if name == "RichText" else Field(name, limit=16000 if name == "FullText" else 4000)
    for name in HELP_COLUMNS[1:]
)
HISTORY_FILTER_FIELDS = (
    Field("Action", "choice", choices=("", "Added", "Updated")),
    Field("DateCreated"),
    Field("Values", limit=16000),
)

SCREEN_HELP = {
    "Quilt Back Plans": ("Manage the generated potential plans.",
                         "The six controls apply only to generated plans. Selected plans are displayed; "
                         "highlighted plans are chosen with the mouse. Sets last for this generated batch."),
    "Quilt Back Plan Filter": ("Filter generated potential plans.",
                               "Blank fields impose no restriction. Grain direction and source-size "
                               "criteria must all match at least one source rectangle. Fabric counts "
                               "count distinct physical source IDs; area is in square inches."),
    "Quilt Back Plan Sort": ("Sort generated potential plans.",
                             "Choose distinct columns and directions. Plan ID breaks ties."),
    "Quilt Back Plan Set": ("Save or recall a potential-plan selection.",
                            "Sets contain all displayed plan IDs and last only until plans are regenerated "
                            "or the current batch is cleared."),
    "Quilt Back Plan Multiple": ("Compare potential plan sketches.",
                                 "Click sketches to highlight or unhighlight them. Apply narrows the main "
                                 "plan list to highlights; with no highlights it leaves the list unchanged. "
                                 "Cancel leaves the list unchanged."),
    "Block Template": ("Maintain reusable block templates.",
                       "Add a template and use Parts and Sketch to define its geometry. Open Fabric Rules "
                       "from Parts to define groups. Built-in designs are editable templates. Create from "
                       "Template makes an independent draft. Straight-sided parts can resize independently when their "
                       "resulting geometry is supported; curves require proportional resizing. The standard "
                       "list tools filter, select, sort, refresh and restore the template working list."),
    "Block Import Review": ("Review a block before importing.", "Inspect the sketch, dimensions, "
                            "part colors, positions and fabric groups. Choose a unique template name, "
                            "then Import to create a draft. Edit its parts and rules afterward."),
    "Eligible Fabrics": ("Assign fabric pieces to block positions or groups.",
                         "For Grouped or Distinct rules, choose a group or ungrouped position and assign "
                         "pieces to every position in that choice. Legacy rules use part assignments. "
                         "Repeat for each choice, then Save Selection and Return. Remove Assignment "
                         "removes highlighted assignments; Cancel discards changes. No assignment means "
                         "any otherwise matching fabric may be used. Assignments restrict color mappings; "
                         "planning also checks value, availability and fit and does not reserve fabric."),
    "Quilt Layout Plans": ("Generate and select numbered block layouts.",
                           "Plans belong to the Active Quilt selected on the Quilt screen. Enter target "
                           "dimensions, generate layouts, select plans to sketch or edit a draft. Saved plans "
                           "keep their original block counts. New Blank Plan uses all current blocks in its "
                           "tray. Sketch Selected opens the tray editor; outdated plans offer a new current "
                           "plan or historical editing. Compare Selected (read-only) previews saved plans. "
                           "Delete Selected Plan permanently removes selected plans after confirmation. "
                           "Layouts are independent of fabric cutting plans."),
    "Quilt Cutting Plans": ("Manage saved cutting plans for the active quilt.",
                            "Select one plan and View Selected Plan to show its results on the Quilt screen. "
                            "Select one or more records and Delete Selected Records to remove them after "
                            "confirmation. This does not change inventory, quilts or layout plans."),
    "Edit Quilt Layout": ("Edit one saved block layout.",
                          "Drag unplaced blocks from the tray or move placed blocks. Drops snap to "
                          "nearby seams and quilt edges and must fit without overlap. Return to Tray "
                          "removes a block from the quilt. Select a block to enter its position and rotation. "
                          "Drafts can have gaps, overlaps or blocks outside the target."),
    "Quilt Layout Sketches": ("Compare selected quilt layouts.",
                              "Each sketch is labelled with its saved plan number."),
    "Quilt": ("Compose a quilt and plan its cuts.", "Create or select a quilt and save its optional finished "
              "dimensions with Save Quilt Details. Choose approved block "
              "versions and their quantities. Map each part color to one or more inventory color "
              "values, then choose Plan Quilt. Plans pack conservative cut bounding rectangles, "
              "can report shortages and do not reserve or change inventory. Existing plans are "
              "snapshots; regenerate after changes. Available sources follow the Fabric working list. "
              "Eligible Fabrics assigns pieces to groups or individual ungrouped positions; Legacy "
              "rules assign by part. Unassigned positions may use any otherwise matching piece. "
              "Choose Entire Quilt or By Block, then "
              "Print Quilt Plan to print the saved plan."),
    "QuiltBlock": ("Maintain reusable block designs.", "Save a draft block, add parts, set each "
                   "instance's position and orientation in Sketch, then approve a fully covered, "
                   "non-overlapping layout. Approved blocks are immutable; New Version copies one "
                   "to an independent draft. Highlight multiple blocks and choose Sketch to compare "
                   "their saved layouts. Scale changes finished dimensions, not seam allowance."),
    "Block Parts": ("Maintain a block's part definitions.", "Choose one supported shape and enter its "
                    "finished dimensions, color, applique setting and number per block. Applique parts "
                    "are layered above and must be fully supported by base parts. Triangle a is the horizontal base; "
                    "b and c meet its left and right ends. Circles and semicircles use diameter. "
                    "Parallelograms and rhomboids use base width, perpendicular height and a positive horizontal "
                    "slant offset; rhomboids have unequal adjacent sides. Use Square or Rectangle for zero offset. "
                    "Mirror reverses the slant. "
                    "The list rounds sizes up to 1/8 inch for display only. Fabric Rules edits "
                    "the block's placement grouping. Optional Bounding Box entry calculates triangle "
                    "sides or diameter from finished, unscaled width and height before rotation, without "
                    "seam allowance. Side Dimensions keeps existing geometry unchanged. Equilateral "
                    "triangles require three equal sides; bounding-box height is calculated from width. "
                    "Custom triangles are created with Draw Seam. Their side lengths are rounded display "
                    "values and cannot be edited; their exact vertices define the shape."),
    "Block Sketch": ("Arrange each part instance.", "Choose a part instance, enter its unscaled base "
                     "position, rotation and mirror setting, or select an instance with its numbered "
                     "button and drag it. New instances appear as compact icons in the tray until positioned. "
                     "Return to Tray lifts a selected part so it can be rotated before placing it again; "
                     "Revert Part restores its saved placement when it does not conflict with staged changes. "
                     "Use the right sidebar for instance selection, placement controls, status and actions. "
                     "Release previews alignment. Switch instances to stage multiple "
                     "changes, then Save Changes commits them together. Print Sketch includes staged edits. "
                     "Positions snap to a 1/8-inch unscaled grid or nearby part corners and edges, "
                     "including compatible edges of multiple parts; exact shape "
                     "dimensions are retained. The grid scales with the block. Grid Size defaults to Auto, "
                     "using rounded bounding-box dimensions with a 1/4-inch floor. Snap Size is independent "
                     "and defaults to 1/8 inch. The Setup Snap Distance controls proximity to part and block "
                     "edges in finished inches; grid choices last for this sketch session. "
                     "Base parts cannot overlap and must cover the block. Applique parts are layered above "
                     "base parts and must be fully supported. Invalid drops are rejected."),
    "Circular Design": ("Preview a circular block design.", "Set Design Width and Design Length no larger "
                        "than the draft block's unscaled dimensions. Existing parts and staged edits are retained. "
                        "Choose a circle or a semicircle with its flat edge at the bottom, enter its diameter "
                        "and unscaled upper-left position within the design box, or drag it. "
                        "Center and Bottom Center are presets within that box. "
                        "The preview shows fabric colors, a temporary grid and dividing seams through the arc "
                        "center. Accept Design stages all pieces in the tray for individual placement. "
                        "Save Changes persists them; Cancel adds nothing."),
    "Draw Seam": ("Create a part from empty space.", "Click two boundary points of the same "
                  "empty area to preview a seam, then click a triangular or four-sided area to fill. Endpoints snap "
                  "to nearby vertices or the snap grid and boundary. Accept Part stages the exact fixed piece. "
                  "Select Empty Area can fill an existing gap without a seam. Save Changes commits "
                  "it with other sketch edits; Cancel leaves the sketch unchanged. "
                  "After the first point, blue circles mark corners that can form a valid seam. "
                  "Each circle is 1/4 inch in diameter on screen using the display's reported scaling. "
                  "Setup Snap Distance controls proximity to corners and boundaries in unscaled inches. "
                  "Other boundary points remain available. "
                  "An invalid second point keeps the first point and displays drawing-specific advice. "
                  "Check Gaps outlines and marks uncovered base areas larger than Gap Size, including "
                  "unfinished areas; a preview seam is not a part. Gap Size is the diameter of the largest "
                  "circle that fits in an area, "
                  "measured at finished block scale; areas at or below it are ignored. "
                  "The check does not change any parts. "
                  "For a seam with bends, turn on Connected Seam before starting. Click a boundary, "
                  "click bend points inside the empty area, then click a boundary to finish. "
                  "Undo Point removes the last point; Reset Seam starts over. The line cannot cross "
                  "itself, a part, or the boundary before its endpoint. The resulting part must be "
                  "a straight-sided triangle or four-sided shape."),
    "Fabric Rules": ("Set fabric selection rules for this block.", "Choose Legacy, Distinct, or Grouped. "
                     "Assign the same group name to positions that must share a fabric name; blank "
                     "positions are independent. Distinct also prefers different names across groups."),
    "Compare Block Sketches": ("Compare selected block layouts.", "Each sketch shows the saved layout "
                               "and its validation status. Close this view and select one block to edit it."),
    "QuiltBlock Filter": ("Filter the block list.", "Match literal name text and optional status."),
    "QuiltBlock Sort": ("Sort the block list.", "Choose distinct columns and ascending or descending order."),
    "QuiltBlock Set": ("Save or apply a block selection.", "Named sets contain listed block IDs; "
                       "deleting a set never deletes blocks."),
    "Fabric": (
        "Maintain one record for each physical usable fabric rectangle.",
        "Enter usable dimensions in inches, excluding selvage and damaged edges. Highlight one row "
        "to edit it. Add makes a separate rectangle; Update changes one highlighted rectangle, or "
        "applies checked fields to multiple highlighted rectangles while preserving all other values. "
        "A blank checked optional field clears its value; required fields remain validated. "
        "History shows saved changes. Retire a piece instead of deleting its history. "
        "Select Highlighted, Filter and Set Selection restrict the working list; Reset Selection "
        "shows all records and Refresh reloads the current working list. Print List and Print Labels "
        "use highlighted rows if any, otherwise the "
        "current working list, in its current sort order. Print List is a landscape, double-spaced "
        "inventory worksheet; Print Labels formats Avery 8660 sheets. Sort saves an ordered list "
        "of sort fields. Quilt Backs and Quilt planning "
        "use only available fabric in this working list. Quilt Backs drafts do not "
        "change fabric; confirmed cuts retire sources and add operator-measured remnants. "
        "Navigation cancels unfinished work after confirmation; "
        "committed records are never undone.",
    ),
    "Quilt Backs": (
        "Plan, sketch and record rectangular quilt-back panels.",
        "Enter the quilt size, separate top/bottom and side overhang margins, and one seam allowance. "
        "Add saves these details as a new Draft before a layout exists. The Quilt Backs list appears "
        "first; highlight one back to load its exact entry values. Update saves the selected Draft "
        "and clears its layout if dimensions, margins or seam allowance change. Delete removes a "
        "Draft after confirmation; Cut and Assembled records cannot be updated or deleted. "
        "Available rectangles initially follow the Fabric working list. Use Named Selection applies "
        "a saved Fabric selection or restores the Fabric working list; Select Highlighted restricts "
        "the source list independently. Filter, Set Selection, Reset Selection, Sort and Refresh apply to "
        "fabric rectangles without changing Fabric Inventory or the saved backs. Reset Selection "
        "restores the current Fabric working list. Highlight specific rectangles, or leave "
        "none highlighted to use all listed available rectangles, and generate layouts up "
        "to twenty panels. A source may supply multiple panels when a nonoverlapping shelf cut fits. "
        "Ranked alternatives favor minimum panel sizes, consistent grain, fewer parts and smaller "
        "source pieces. Source pieces are not rotated. Set a controlled sketch color per selected fabric; the "
        "legend also shows its inventory color description. Save Draft attaches or replaces the "
        "selected layout on the highlighted Draft, or creates a new Draft if none is highlighted. "
        "Saving a draft does not change inventory. Preview, Print Plan and Confirm Cuts require a layout. "
        "Confirm Cuts asks the operator to report any reusable remainder; source retirement and "
        "remnant creation are committed together. Displayed list measurements are rounded "
        "to 1/16 inch; entry fields and planning retain exact stored precision.",
    ),
    "Quilt Backs Fabric Selection": (
        "Choose the fabric source list for quilt backs.",
        "Apply a saved Fabric selection, or choose Current Fabric working list to restore the "
        "original source list. Only available pieces are shown; the Fabric screen is unchanged.",
    ),
    "Quilt Backs Filter": (
        "Filter saved quilt backs.",
        "Match literal text in Back Name and optionally choose a status. Both criteria apply together.",
    ),
    "Quilt Backs Sort": (
        "Choose the saved quilt backs order.",
        "Choose distinct columns and directions. Dimensions and IDs sort numerically; ID breaks ties.",
    ),
    "Quilt Backs Set": (
        "Save or recall a snapshot of saved quilt backs.",
        "Save Current saves all listed back IDs. Apply Saved clears other restrictions; "
        "Delete Saved removes only the snapshot.",
    ),
    "DropDown": (
        "Maintain supported dropdown lists and defaults.",
        "Choose a supported Table Name and Field Name. Dynamic menus whose values come from data "
        "are outside the DropDown system. UserModified is read-only. Protected system items cannot "
        "be added, deleted, or have their item text or Use flag changed; only Def can be changed, "
        "after confirmation that the change may affect internal program operations or assumptions. "
        "The list shows values for that key or all rows. Select Highlighted, Filter, Set Selection, "
        "Reset Selection, Sort and Refresh manage the current list. Refresh reloads the list without "
        "changing its restrictions. Add, Update and Delete maintain user-editable values and their "
        "Def and Use flags. Multiple active defaults produce a warning; the first encountered is used. "
        "Only supported lists appear here. Dynamic menus whose values are determined by data are "
        "outside the DropDown system. UserModified is read-only. Protected items can only have their "
        "default changed, after confirmation. "
        "Choose Show Everything in Table Name to view all dropdown rows. "
        "Select a specific table and field to add an item.",
    ),
    "Add Item": (
        "Add a color or fabric choice without saving the current form.",
        "Enter one nonblank choice and choose Add Item. The choice is saved immediately and "
        "selected in the originating form, but no fabric or block is saved. Fabric choices may "
        "optionally be set as defaults. Cancel restores the previous "
        "choice. Navigation abandons unfinished input after confirmation; a successfully saved "
        "choice is not removed when later form edits are discarded.",
    ),
    "HelpText": (
        "Edit the tooltip and detailed help for application controls.",
        "Highlight one help record. Table Name identifies its screen; Field Name identifies its "
        "field, Column: name, Button: caption, or ScreenHelp entry. Edit Hover Text and Full Text, "
        "then choose Update. Select Highlighted, Filter, Set Selection, Reset Selection, Sort and "
        "Refresh manage the list; Refresh reloads it without changing its restrictions. "
        "saved sets contain HelpText row IDs. Hover Text appears as a tooltip and Full Text appears with F1. "
        "ScreenHelp entries supply Screen Help. Generated keys are read-only; user edits are "
        "preserved when the application restarts or new help objects are added. Click a column "
        "title to sort ascending or descending; the order is saved independently of Fabric.",
    ),
    "ErrorMessage": (
        "Maintain a searchable troubleshooting reference.",
        "Add, Update or Delete reference messages using Error Text, Likely Cause and Description. "
        "Numbered fixes in Description correspond to numbered likely causes. ID is generated. "
        "Select Highlighted restricts the working list; Filter searches text in all three fields; "
        "Set Selection saves or recalls named snapshots; Sort saves multi-column ordering. Reset Selection "
        "shows all messages. Print saves an HTML report of exactly the displayed rows in their "
        "current order and opens the browser print dialog. Empty lists print headings only. "
        "Unsaved form text is not printed. Reference edits and deletions do not change runtime "
        "ErrorText dialogs. Defaults are populated once, not recreated after deletion. Braced "
        "placeholders stand for variable runtime values; operating-system errors are represented "
        "by their enclosing message template rather than every possible detail.",
    ),
    "Error Filter": (
        "Search the ErrorMessage working list.",
        "Match text anywhere in Error Text, Likely Cause and Description, ignoring ASCII case. "
        "Nonblank criteria are combined with AND and any highlighted-record restriction. "
        "Percent and underscore are literal characters. Blank fields impose no restriction. "
        "Apply updates the working list; Cancel leaves it unchanged.",
    ),
    "Error Sort": (
        "Choose the ErrorMessage list's saved multi-field order.",
        "Choose distinct columns in priority order, with asc or desc for each. ID sorts "
        "numerically and is added to break ties. Unused rows can be blank. Apply saves this "
        "order independently of Fabric and HelpText; Print uses the displayed order.",
    ),
    "Error Set": (
        "Save or recall a snapshot of the ErrorMessage working list.",
        "Save Current saves IDs of all listed messages, not just highlights. Choose a unique "
        "Set Name. Apply Saved clears other restrictions and recalls the snapshot. New messages "
        "are not added automatically; deleted messages are removed from membership. Delete Saved "
        "removes only the set, never messages. ErrorMessage sets are separate from Fabric sets.",
    ),
    "Setup": (
        "Set sketch snap distance, back up data or restore a backup.",
        "Backup Database makes a verified copy of committed records at a new filename. "
        "Restore Database makes a separate verified database and never replaces the open one. "
        "Close the application and open the restored path to use it. Keep the live database on "
        "a local disk and coordinate backups, restores and upgrades with other users. "
        "Save Snap Distance sets how near sketch objects must be to snap targets, from 1/4 to 4 inches.",
    ),
    "Filter": (
        "Restrict the Fabric working list without changing inventory.",
        "Text filters match text anywhere in the field, ignoring case. Minimum dimensions are "
        "inclusive inches and respect the rectangle's recorded orientation. Modification date bounds "
        "use mm/dd/yyyy at 00:01 local time and include the boundary. Date Modified changes on "
        "any saved modification, not only use. Blank means no "
        "restriction. Apply validates and applies the criteria; Cancel leaves the list unchanged.",
    ),
    "Sort": (
        "Choose the Fabric list's saved multi-field sort order.",
        "Choose distinct sort fields in priority order, with asc or desc for each. Leave unused "
        "fields blank. ID is added as a final tie-breaker. Apply validates and saves the sort. "
        "Cancel closes this dialog without changing the saved order.",
    ),
    "Set Selection": (
        "Save or recall a snapshot of the Fabric working list.",
        "Save Current saves IDs of every record in the working list, not just highlighted rows. "
        "Apply Saved recalls the chosen snapshot and clears other list restrictions. Later edits "
        "do not remove members and new records are not added automatically. Delete Saved removes "
        "only the named set, never fabric. Saved changes take effect immediately.",
    ),
    "History": (
        "Review committed additions and updates to a fabric rectangle.",
        "Highlight a history row to see its Before and After values. Select Highlighted, Filter, "
        "Set Selection, Reset Selection, Sort and Refresh operate only on this piece's history; "
        "saved sets are scoped to "
        "this piece. Reset Selection restores its full history. Each inventory save and its history "
        "commit together. Measurements display in inches and timestamps display local time to the "
        "minute. This screen is read-only.",
    ),
    "DropDown Filter": (
        "Restrict the active values for the selected table or screen key.",
        "List Item matches literal text anywhere in the value, ignoring case. Default selects "
        "only the current default or all other values. Apply updates this key's working list; "
        "Reset Selection removes the filter and highlighted-row restriction.",
    ),
    "DropDown Sort": (
        "Choose the selected key's saved multi-field order.",
        "Choose distinct columns in priority order, with asc or desc for each. Leave unused rows "
        "blank. The default order puts the default choice first; ID is appended to break ties.",
    ),
    "DropDown Set": (
        "Save or recall a snapshot of the selected key's values.",
        "Save Current saves IDs of all listed values, not just highlights. Sets are scoped to the "
        "selected Table Name and Field Name, or to Show Everything. Applying a set clears other list restrictions; "
        "deleting it never changes the source values.",
    ),
    "HelpText Filter": (
        "Search the HelpText working list.",
        "Each nonblank Table Name, Field Name, Hover Text and Full Text criterion matches literal "
        "text anywhere in that field, ignoring case. Criteria are combined with AND. Apply updates "
        "the list; Reset Selection clears filters and highlighted-row restrictions.",
    ),
    "HelpText Sort": (
        "Choose the HelpText list's saved multi-field order.",
        "Choose distinct columns in priority order, with asc or desc for each. ID is appended to "
        "break ties. This sort is saved independently from other lists.",
    ),
    "HelpText Set": (
        "Save or recall a snapshot of HelpText rows.",
        "Save Current saves IDs of all listed help records, not just highlights. Applying a set "
        "clears other restrictions. Deleting a set never changes help text.",
    ),
    "History Filter": (
        "Search the selected fabric piece's history.",
        "Action matches Added or Updated exactly. Date Created and Values match literal text "
        "anywhere in their displayed timestamp or saved Before/After snapshots, ignoring case. "
        "Nonblank criteria are combined with AND.",
    ),
    "History Sort": (
        "Choose this piece's history order.",
        "Choose distinct columns in priority order, with asc or desc for each. ID is appended to "
        "break ties. The sort setting is shared by History windows.",
    ),
    "History Set": (
        "Save or recall a snapshot of this piece's history.",
        "Save Current saves IDs of all listed history rows, not just highlights. Sets are scoped "
        "to this piece. Applying a set clears other restrictions; deleting a set does not change history.",
    ),
    "Screen Help": (
        "Read detailed help without leaving the current operation.",
        "This window shows the selected control's Full Text or the current screen's ScreenHelp "
        "entry. Edit changes the stored Hover Text, Rich Text setting and Full Text; Save commits them immediately. "
        "Cancel or Close asks before discarding unsaved help edits. Close resumes the underlying "
        "operation without losing its edits. Choosing a "
        "navigation destination instead closes unfinished dialogs and resets unsaved forms after "
        "confirmation. Already committed changes are retained.",
    ),
}

FIELD_HELP = {
    "CircleColor": ("Choose the circle color.", "Apply this color to the circle or semicircle pieces."),
    "DesignWidth": ("Set the circular design box width.", "Enter a positive unscaled width in inches, "
                    "no larger than the block width. The circle and its background must fit inside the box."),
    "DesignLength": ("Set the circular design box length.", "Enter a positive unscaled length in inches, "
                     "no larger than the block length. The circle and its background must fit inside the box."),
    "BackgroundColor": ("Choose the background color.", "Apply this color to the surrounding pieces."),
    "FabricRule": ("Choose a fabric selection rule.", "Legacy retains existing behavior; Distinct "
                   "prefers unique fabrics and Grouped enforces matching groups."),
    "FabricGroup": ("Name a fabric-sharing group.", "Positions with the same group name must use "
                    "the same fabric name. Leave blank for an independent position."),
    "BlockPartChoice": ("Choose a block part, group or position.", "Select a group or ungrouped position "
                        "to review its assigned fabric pieces; Legacy rules select parts."),
    "ColorValue": ("Choose the fabric's lightness value.", "Optional: 1 is very light and 10 is "
                   "very dark. Leave blank if unknown. Ranged block parts cannot use unknown values."),
    "TemplateName": ("Choose a block template.", "Select a template. Its description appears below; "
                     "Create makes an editable draft using the QuiltBlock form's dimensions."),
    "PaletteColor": ("Choose the sketch color.", "Select a palette color for the highlighted source fabric. "
                     "Apply changes the sketch color only."),
    "RemainingWidth": ("Enter the reusable remainder width.", "The default is an estimate from the planned cuts, "
                       "not a measurement. Enter the measured width in the source's recorded orientation, "
                       "or leave both dimensions blank if consumed."),
    "RemainingLength": ("Enter the reusable remainder length.", "The default is an estimate from the planned cuts, "
                        "not a measurement. Enter the measured length in the source's recorded orientation, "
                        "or leave both dimensions blank if consumed."),
    "QuiltName": ("Name a quilt project.", "Required name, up to 120 characters."),
    "SavedQuilt": ("Choose a saved quilt.", "Select a saved quilt to review its composition and plans."),
    "ApprovedBlock": ("Choose an approved block version.", "Choose one approved block and set its quantity."),
    "Quantity": ("Enter the number of blocks.", "Enter an integer from 1 through 10,000."),
    "InventoryColor": ("Select a fabric inventory color.", "Map each part color to one or more inventory colors."),
    "SavedQuiltPlan": ("Choose a saved cutting plan.", "Saved plans are snapshots and do not reserve fabric."),
    "QuiltReportFormat": ("Choose the cutting list format.", "Entire Quilt combines equivalent parts; "
                          "By Block groups them by block type. Both include source allocations and shortages."),
    "QuiltPlanDetails": ("Review the cutting plan.", "Shows source IDs, allocations, cutting bounds and shortages."),
    "QuiltLayoutList": ("Select numbered layout plans.", "Highlight one plan for Sketch Selected or Edit Layout "
                        "to open its tray editor. Select multiple plans to compare read-only or delete. "
                        "Each plan shows its saved block count; older quilt revisions are identified. "
                        "New Blank Plan uses current quilt blocks."),
    "QuiltLayoutBlocks": ("Select a block instance.", "Select a block in the list or tray, or drag it "
                          "to the quilt. Only unplaced blocks are shown in the tray."),
    **{field.name: (f"Enter {field.label.lower()}.", f"Enter the {field.label.lower()} for this block or part.")
       for field in (*BLOCK_FIELDS, *PART_FIELDS)},
    "MinimumColorValue": ("Choose the minimum fabric color value.", "Set both limits from 1 to 10 "
                          "with minimum no greater than maximum, or leave both blank for no restriction."),
    "MaximumColorValue": ("Choose the maximum fabric color value.", "Set both limits from 1 to 10 "
                          "with minimum no greater than maximum, or leave both blank for no restriction."),
    "Applique": ("Set whether this part is applique.", "Yes layers every instance of this part above the base "
                 "layout; each instance must be fully supported by base parts. No keeps it in the "
                 "non-overlapping base layout."),
    "Placement": ("Choose an instance to position.", "Select a numbered part instance."),
    "PositionX": ("Enter its horizontal position.", "Unscaled distance from the left edge in inches."),
    "PositionY": ("Enter its vertical position.", "Unscaled distance from the top edge in inches."),
    "Rotation": ("Rotate the selected instance.", "Enter a whole number of degrees from 0 to 359."),
    "GridSize": ("Choose the grid spacing.", "Auto uses the finest increment needed by unrotated "
                 "bounding-box dimensions rounded to eighths, from 1 inch down to 1/4 inch. Choose a "
                 "manual spacing of 1, 1/2 or 1/4 inch. Visible lines may be thinned to the next coarser "
                 "choice; the legend shows their spacing. This does not change part dimensions or snap spacing."),
    "SnapSize": ("Choose the placement snap interval.", "Choose 1, 1/2, 1/4 or 1/8 inch independently "
                 "of the visible grid. Nearby part edges and all four block edges use exact geometry "
                 "and may snap between grid lines. Settings last for the current sketch session."),
    "SnapDistance": ("Set the shared snap-target distance in inches.",
                     "Enter a distance from 1/4 through 4 inches and choose Save Snap Distance. "
                     "The database stores this setting; the default is 1 inch. This controls proximity to "
                     "edges and corners in Block Sketch, Draw Seam and Quilt Layout, not snap-grid spacing."),
    "GapSize": ("Set the minimum reported gap size.", "Enter a positive finished-size measurement in inches. "
                "Check Gaps reports uncovered areas only when the largest circle that fits inside "
                "has a diameter greater than this value. The default is 1/16 inch."),
    "ConnectedSeam": ("Draw a seam with bends.", "Enable before starting; click a boundary, then bend "
                      "points in the empty area, then a boundary to finish. Undo Point removes the last "
                      "point. Reset Seam clears the path."),
    "Mirror": ("Mirror the selected instance.", "Mirror horizontally before rotation."),
    "BlockSketch": ("Finished-size block sketch.", "Position each instance using the placement controls."),
    "DimensionEntry": ("Choose how to enter part dimensions.", "Side Dimensions edits the existing sizes. "
                       "Bounding Box calculates sizes from finished, unscaled width and height before "
                       "rotation and without seam allowance. Changing modes clears all sizing fields. "
                       "Saved parts reopen in Side Dimensions mode."),
    "SlantOffset": ("Enter the parallelogram's horizontal slant offset.", "Use a positive horizontal "
                    "offset from one base to the other. Zero requires a Square or Rectangle. In Bounding "
                    "Box mode the offset must be less than the bounding width; base width is the difference."),
    "BoundingWidth": ("Finished bounding-box width in inches.", "Triangle width is the horizontal base. "
                      "Circle width is its diameter; semicircle width is its straight edge. Enter a "
                      "positive decimal or fraction. Calculated sides retain millionth-inch precision."),
    "BoundingHeight": ("Finished bounding-box height in inches.", "Right triangles have their right angle "
                       "at the lower-left; isosceles triangles have a centered apex. Circle height must "
                       "equal width, or may be blank. Semicircle height must equal half its width. "
                       "Unequal circle dimensions and arbitrary triangles are not supported. For an "
                       "equilateral triangle, height is calculated from its width."),
    "PartDimensionPreview": ("Preview the unrotated finished part.", "The dashed box encloses the finished "
                             "part; the caption identifies its horizontal base. Dimensions exclude "
                             "seam allowance and block scale. Rotation and mirroring are set in Sketch."),
    "ErrorText": ("Enter the error message or template.", "Required plain text up to 4,000 characters. "
                  "Braces identify variable runtime details. Editing this troubleshooting reference "
                  "does not change the message displayed by the program."),
    "LikelyCause": ("Describe why this error may occur.", "Required plain text up to 4,000 characters. "
                    "Number separate likely causes so Description can give a matching fix for each."),
    "Description": ("Describe a likely fix for each cause.", "Required plain text up to 16,000 "
                    "characters. Use the same numbering as Likely Cause and explain safe recovery."),
    "FabricName": ("Identify this physical rectangle.", "Required fabric name, up to 120 characters. "
                   "Choose FabricName is a display-only placeholder; enter or select a value before saving. "
                   "Several physical rectangles can share a name; each remains a separate record."),
    "Color": ("Describe the fabric color.", "Optional color description. Choose an existing value "
              "or Add Item. With no default, Choose Color is only a placeholder; leaving it blank saves NULL. "
              "Fabric filters match text contained anywhere in this value."),
    "FabricPattern": ("Name the fabric print or design.", "Optional print or design name, not a quilt "
                    "construction pattern. Choose an existing value or Add Item. With no default, "
                    "Choose Fabric Pattern is only a placeholder; leaving it blank saves NULL."),
    "UsableWidth": ("Enter usable width in inches.", "Required positive width, excluding selvage and "
                    "damage. Enter 42, 42.5 or 42 1/2. Fractions through 1/64 and up to six decimal "
                    "places are stored exactly. Maximum 10,800 inches; do not include unit symbols."),
    "UsableLength": ("Enter usable length in inches.", "Required positive length, excluding damage. "
                     "Use whole inches, up to six decimal places or a fraction through 1/64. "
                     "Maximum 10,800 inches. Width and length retain the orientation you assign."),
    "GrainDirection": ("Identify lengthwise grain relative to this rectangle.", "Along Length and "
                       "Along Width refer to the recorded dimensions. Unknown is explicit and "
                       "does not mean rotation is safe."),
    "PrintDirection": ("Identify the directional print's orientation.", "Along Length and Along "
                       "Width refer to the recorded dimensions. Non-directional means rotation "
                       "does not affect the print's orientation. Unknown is not non-directional."),
    "StorageLocation": ("Locate the fabric on a shelf or in a bin.", "Optional physical storage "
                        "location. Choose an existing value or Add Item; maximum 120 characters. "
                        "With no default, Choose StorageLocation is only a placeholder; leaving it blank saves NULL."),
    "Status": ("Choose Available or Retired.", "Available pieces appear in the initial Fabric list. "
               "Retired pieces retain their records and history. Retirement is not a cutting "
               "transaction. Use Reset Selection to include retired pieces."),
    "Notes": ("Record optional details or reasons for a correction.", "Optional notes up to 4,000 "
              "characters. Inventory corrections should explain changes to the usable dimensions."),
    "MinimumWidth": ("Set an inclusive minimum width in inches.", "Blank means no width restriction. "
                     "Use the same inch formats as Usable Width. Filtering does not rotate pieces."),
    "MaximumWidth": ("Set an inclusive maximum width in inches.", "Blank means no width restriction. "
                     "Use the same inch formats as Usable Width. Filtering does not rotate pieces."),
    "MinimumLength": ("Set an inclusive minimum length in inches.", "Blank means no length "
                      "restriction. Use the same inch formats as Usable Length. Filtering does "
                      "not rotate pieces."),
    "MaximumLength": ("Set an inclusive maximum length in inches.", "Blank means no length "
                      "restriction. Use the same inch formats as Usable Length. Filtering does "
                      "not rotate pieces."),
    "SavedSet": ("Choose a saved selection snapshot.", "Choose the named set to apply or delete. "
                 "Applying a set clears other Fabric list restrictions; deleting it keeps fabric."),
    "SetName": ("Name a snapshot of the entire working list.", "Enter a unique name, up to 120 "
                "characters. Save Current includes all working-list records, not just highlights."),
    "TableName": ("Screen owning this help entry.", "Read-only screen name for the selected generated "
                  "help object. Choose a different row to edit help for another screen."),
    "FieldName": ("Object owning this help entry.", "Read-only object key within the selected screen. "
                  "Column: keys identify list headings; Button: keys identify action buttons."),
    "HoverText": ("Edit the brief tooltip.", "Required plain text, up to 4,000 characters, displayed "
                  "when the pointer rests on this object. Update saves it; navigation can discard "
                  "unsaved edits after confirmation."),
    "FullText": ("Edit detailed F1 or screen help.", "Required text, up to 16,000 characters. "
                 "F1 displays this text for the object. Set Rich Text to True to retain supported "
                 "formatting when pasting. Screen Help uses the ScreenHelp record for the current "
                 "screen. Update saves changes immediately."),
    "RichText": ("Choose whether detailed help retains formatting.", "True enables limited rich text "
                 "when pasting formatted content. False keeps Full Text as plain text."),
    "BackName": ("Name the quilt back.", "Required name, up to 120 characters, retained with its plan."),
    "QuiltWidth": ("Enter the quilt's finished width in inches.", "Use the supported exact inch formats. "
                   "For a quilt back, the planned back adds the same margin on both sides."),
    "QuiltLength": ("Enter the quilt's finished length in inches.", "Use the supported exact inch formats. "
                    "For a quilt back, the planned back adds the same margin at both ends."),
    "Margin": ("Set the top and bottom overhang.", "Backing target length adds twice this margin. "
               "Values over 10 inches produce a warning."),
    "SideMargin": ("Set the left and right overhang.", "Backing target width adds twice this margin. "
                   "Values over 10 inches produce a warning."),
    "SeamAllowance": ("Set one allowance for every panel seam.", "Cut widths and lengths include this "
                      "same allowance on both joined edges."),
    "ListItem": ("Enter a new dropdown choice.", "Required nonblank text, up to 120 characters. "
                 "Choose Add Item to save it. Existing choices differing only in ASCII case or "
                 "surrounding spaces reuse the existing spelling."),
    "HistoryValues": ("Before and After values for the highlighted change.", "Read-only details of "
                       "the selected history row. Added records have no Before snapshot."),
    "HelpContent": ("Detailed help for the selected screen or control.", "View the Full Text or choose "
                    "Edit to change it. Close this window to resume your work."),
}

BUTTON_HELP = {
    "Edit": ("Edit this help entry.", "Edit the stored tooltip and detailed help for the displayed object."),
    "Save": ("Save this help entry.", "Validate and save both texts; concurrent changes are rejected."),
    "Prior": ("Show the prior potential plan.", "Move backward through the current preview group."),
    "Next": ("Show the next potential plan.", "Move forward through the current preview group."),
    "Multiple": ("Compare multiple potential plans.", "Open a scrollable thumbnail gallery of the preview group."),
    "Eligible Fabrics": ("Assign fabric to block parts.", "Choose a block already added to the quilt, "
                         "then assign pieces to each part and save the selection."),
    "Assign Fabric to Part": ("Assign highlighted fabric pieces.", "Add highlighted eligible pieces "
                              "to the selected part. Changes are saved with Save Selection and Return."),
    "Assign Fabric": ("Assign highlighted fabric pieces.", "Apply highlighted pieces to every position "
                      "in the selected group or to the selected ungrouped position."),
    "Remove Assignment": ("Remove highlighted fabric assignments.", "Remove highlighted pieces from "
                          "the selected part, group or position. If none remain, it is unrestricted by fabric ID."),
    "Save Selection and Return": ("Save fabric assignments.", "Save all assignment changes for this block "
                                  "and return to the quilt. This does not reserve or consume fabric."),
    "Create": ("Create the selected template.", "Create an editable draft with the dimensions, "
               "scale and seam allowance from the QuiltBlock form."),
    "Create from Template": ("Create a block from a named template.",
                             "Create an editable draft using the entered size, scale and seam allowance."),
    "Quilt": ("Open quilt planning.", "Compose quilts and create non-consuming cutting plans."),
    "Add Quilt": ("Save a new quilt project.", "Enter a name and optional finished dimensions to create a quilt."),
    "Save Quilt Details": ("Save details for the active quilt.",
                           "Save the active quilt's name and optional finished dimensions."),
    "Add / Update Block": ("Add or update a block quantity.", "Choose an approved version and its required count."),
    "Remove Block": ("Remove the selected block from the quilt.", "This never deletes the block version."),
    "Map Color": ("Map a part color to an inventory color.", "A part color can map to multiple inventory colors."),
    "Remove Mapping": ("Remove the highlighted color mapping.",
                       "Highlight a mapped row to remove its quilt-wide mapping. If no row is highlighted, "
                       "the Part Color and Inventory Color fields are used. Inventory is unchanged."),
    "Plan Quilt": ("Generate a cutting plan.", "Allocate part cut bounds to matching available fabric; "
                   "the saved plan reports unfilled demand and does not change inventory."),
    "Sketch Quilt": ("Open quilt layout plans.", "Generate, edit and sketch numbered block layouts."),
    "Generate Layouts": ("Generate block arrangements.", "Enter target dimensions; up to ten complete layouts "
                         "are saved. Search may stop early."),
    "New Blank Plan": ("Create a blank layout using current quilt blocks.",
                       "Open an empty quilt with all current block copies in the tray, ready to drag into place. "
                       "Existing saved plans are not changed."),
    "Delete Selected Plan": ("Permanently delete highlighted layout plans.",
                             "Confirm deletion of selected plans. This does not change the quilt, its blocks, "
                             "cutting plans or other layout plans."),
    "Edit Layout": ("Edit one saved layout.", "Highlight one numbered layout to move or rotate its blocks."),
    "Sketch Selected": ("Open one plan in the interactive tray editor.",
                         "Select one plan. An outdated plan offers a new blank plan using current blocks, "
                         "historical editing, or cancellation."),
    "Compare Selected (read-only)": ("Compare saved layout previews without editing.",
                                     "Select one or more plans to view their saved arrangements. "
                                     "Use Sketch Selected for the interactive tray editor."),
    "Cutting Plans": ("List saved cutting plans for the active quilt.",
                      "View one saved plan or delete selected records after confirmation."),
    "View Selected Plan": ("View one highlighted cutting plan.",
                           "Close this list and show the selected plan's results on the Quilt screen."),
    "Delete Selected Records": ("Permanently delete selected cutting plans.",
                                "Confirm deletion of one or more selected cutting plans. "
                                "Inventory, quilts and layout plans remain unchanged."),
    "Apply Position": ("Apply the entered block placement.", "Apply X, Y and rotation to the selected block."),
    "Print Quilt Plan": ("Print the selected cutting plan.", "Choose a cutting list format, then save an HTML "
                         "report at a new path and print in a browser."),
    "QuiltBlock": ("Open block design.", "Maintain and approve reusable block definitions."),
    "Block Template": ("Open block templates.", "Maintain reusable block templates and their parts."),
    "New Version": ("Copy the block to a draft version.", "The source version remains unchanged."),
    "Parts": ("Open part maintenance.", "Add, update or delete part definitions on a draft."),
    "Sketch": ("Open or compare sketches.", "Select one block to edit placements, or highlight multiple "
               "blocks to compare their saved layouts."),
    "Fabric Rules": ("Edit per-position fabric rules.", "Set the block's selection mode and sharing groups."),
    "Import Block": ("Import a block template.", "Open a Quilting Tools block exchange file or a "
                     "supported assembled SVG drawing, then review it before importing."),
    "Export Block": ("Export the selected template.", "Save its validated geometry, colors and fabric "
                     "rules to a new Quilting Tools block exchange file."),
    "Import": ("Import the reviewed block.", "Create an independent draft template with a unique name."),
    "Apply Group": ("Set the selected positions' group.", "Use Ctrl or Shift to select multiple positions, "
                    "then apply the same name to share fabric; leave blank to remove their groups."),
    "Approve": ("Approve a complete layout.", "Approval requires all instances and no gaps, overlap or overflow."),
    "Save Changes": ("Save all sketch changes.", "Persist all staged positions, orientations and applique changes together."),
    "Circular Design": ("Design circular pieces in a box.", "Preview a circle or semicircle and its "
                        "background inside a box no larger than the block. Stage the pieces in the tray "
                        "without replacing existing parts; Save Changes persists them."),
    "Draw Seam": ("Draw a seam across empty space.", "Choose two boundary points, select a triangle "
                  "or four-sided area and stage a fixed part."),
    "Reset Seam": ("Discard the preview seam.", "Choose new seam endpoints without changing the block."),
    "Select Empty Area": ("Choose an existing gap.", "Select an existing supported empty area without "
                          "drawing another seam."),
    "Check Gaps": ("Mark uncovered areas.", "Mark uncovered base areas larger than Gap Size, including "
                   "unfinished areas. Applique does not fill base gaps. This does not move or resize parts."),
    "Undo Point": ("Remove the last connected seam point.", "Remove the last point, including a "
                   "completed endpoint, without changing the block."),
    "Accept Part": ("Stage the selected part.", "Create the fixed part in the working sketch. "
                        "Save Changes persists it together with other staged edits."),
    "Center": ("Center the curved shape.", "Center the circle or semicircle within the design box."),
    "Bottom Center": ("Place the curved shape at bottom center.", "Center horizontally and align its "
                      "bounding box with the design box's bottom edge."),
    "Accept Design": ("Stage the previewed pieces in the tray.", "Add the circular design pieces to the "
                      "working sketch's tray without moving existing parts. Place them individually "
                      "and use Save Changes to persist them. Cancel adds nothing."),
    "Return to Tray": ("Lift the selected part into the tray.", "Move the selected instance to the tray "
                       "so it can be rotated before placing it. Save Changes persists the staged move."),
    "Revert Part": ("Restore the selected part's saved placement.", "Discard staged changes for the selected "
                    "instance if its saved position does not conflict with other staged changes."),
    "Full Screen": ("Expand the sketch window.", "Maximize the sketch window and enlarge the drawing "
                    "without changing its proportions or placement data."),
    "Partial Screen": ("Restore the sketch window.", "Return the sketch window to its previous size "
                       "and position without changing staged edits."),
    "Print Sketch": ("Print this block sketch.", "Save an HTML report of the current working sketch, including "
                     "staged edits; confirm before replacing an existing file. The report includes finished "
                     "shapes and bounding cut dimensions."),
    "ErrorMessage": ("Open error-message maintenance.", "Switch to the searchable troubleshooting reference."),
    "Delete": ("Delete the highlighted reference message.", "Highlight exactly one message. After "
               "confirmation, delete its reference entry and saved-set memberships, not runtime ErrorText."),
    "Print": ("Print exactly the listed messages in their current order.", "Save an HTML report, "
              "then use the browser print dialog. All listed messages are included, not just "
              "highlights; unsaved form edits are excluded. If the browser does not open, open "
              "the saved report manually. An empty list produces a headings-only report."),
    "Fabric": ("Open Fabric inventory.", "Switch to the Fabric working list and entry form."),
    "Quilt Backs": ("Plan and track quilt-back construction.", "Open the quilt-back planner."),
    "DropDown": ("Open dropdown maintenance.", "Switch to fabric choice and default maintenance."),
    "HelpText": ("Open help maintenance.", "Switch to editable tooltip and detailed-help records."),
    "Setup": ("Open backup and restore utilities.", "Switch to Setup for verified database copies."),
    "Save Snap Distance": ("Save the shared sketch snap distance.",
                           "Save a distance from 1/4 to 4 inches for sketch target snapping."),
    "Screen Help": ("Show help for this screen.", "Open detailed help for the current screen. "
                    "This does not navigate away or discard unfinished work."),
    "Add": ("Save a new physical fabric rectangle.", "Validate and save a separate fabric record "
            "with a new ID and history, even when the form was filled from an existing piece."),
    "Update": ("Save changes to the highlighted record.", "Validate and save the selected record. "
               "For fabric, check fields to apply them across multiple highlighted pieces; unchecked "
               "values are preserved and blank checked optional values are cleared. Required values are "
               "validated. Stale revisions are rejected, and each changed piece records history."),
    "Clear": ("Discard entry changes and clear the highlighted record.", "After confirmation for "
              "unsaved changes, clear the form without deleting saved records."),
    "History": ("Review the highlighted piece's saved changes.", "Select exactly one fabric "
                "rectangle, then open its committed Before and After history."),
    "Print List": ("Print a physical inventory worksheet.", "Save an HTML worksheet and print it in a "
                   "browser. Highlighted rows are printed if any; otherwise the current working list "
                   "is printed in its current sort order. The worksheet uses landscape layout and "
                   "double-spaced rows so physical changes can be recorded."),
    "Print Labels": ("Print Avery 8660 labels for fabric rectangles.", "Save an HTML label sheet and print "
                     "it in a browser at actual size on Avery 8660 stock. Highlighted rows are labeled "
                     "if any; otherwise the current working list is used in its current sort order. "
                     "IDs are prominent; labels show the fabric name, pattern (Type), color, length and "
                     "width. Dimensions round up to 1/16 in without a rounding marker. Long text may be clipped."),
    "Select Highlighted": ("Restrict the list to highlighted records.", "Requires at least one "
                           "highlight. Restricts the working list without changing inventory."),
    "Filter": ("Set Fabric list criteria.", "Open text, minimum-size and status filters. "
               "Unapplied criteria can be canceled without changing the working list."),
    "Set Selection": ("Save or recall a working-list snapshot.", "Open named selection sets to "
                      "save the entire working list, apply an existing set or delete a set."),
    "Sort": ("Choose Fabric list sort priorities.", "Open the saved multi-field sort editor. "
             "Sort numbers numerically, not as formatted text."),
    "Reset Selection": ("Show all rows in this list's scope.", "Clear filters and highlighted-record "
                        "or saved-set restrictions without changing saved records."),
    "Refresh": ("Reload committed records.", "After confirmation for unsaved edits, reload the "
                "working list using its current restrictions and sort."),
    "Backup Database": ("Create a verified backup at a new filename.", "Copy committed SQLite data "
                        "and verify the result before publishing it. Existing files are never "
                        "overwritten. Unsaved form edits are not part of the backup."),
    "Restore Database": ("Restore a backup to a separate new file.", "Choose a valid backup and a "
                         "new destination. Verify the copy without replacing the open database. "
                         "Reopen the application with the new path to use the restored data."),
    "Add Item": ("Save a choice for the selected field.", "Enter a nonblank item up to 120 "
                 "characters. Existing names differing only in ASCII case or surrounding spaces "
                 "reuse the stored spelling. Fixed direction and status choices cannot be extended."),
    "Set Default": ("Mark the highlighted item as this key's default.", "Select exactly one active "
                    "dropdown record. Save its default immediately; FabricPiece form defaults "
                    "change for new or cleared forms, but saved fabric is not modified."),
    "Generate Plans": ("Rank feasible rectangular panel layouts.", "Generate candidates from highlighted "
                       "rectangles, or all listed available rectangles if none are highlighted. If the "
                       "search stops after about five seconds, other plans may exist; highlight fewer "
                       "relevant rectangles and try again."),
    "Set Sketch Color": ("Choose the controlled sketch color for one fabric.", "This plan-only palette "
                         "color does not change inventory. The printed legend also retains the recorded color."),
    "Preview Sketch": ("Preview the selected assembly sketch.", "Panels are shaded by the controlled "
                       "palette. Arrows show recorded grain direction; unknown grain is labeled."),
    "Save Draft": ("Save the selected plan without changing inventory.", "The saved draft records "
                   "source IDs and revisions. Inventory is adjusted only when cuts are confirmed."),
    "Confirm Cuts": ("Record operator-reported cuts and remnants.", "Sources are rechecked for availability "
                     "and revision. Retired sources and new reusable remnants are committed atomically."),
    "Mark Assembled": ("Mark a cut back as assembled.", "This records the operator's completion status; "
                       "it does not change inventory."),
    "Print Plan": ("Print the sketch and assembly legend.", "Save an HTML plan; confirm before replacing "
                   "an existing file. The report includes target dimensions, seam allowance, panel cut sizes, "
                   "colors and grain."),
    "Use Named Selection": ("Choose a saved Fabric selection.", "Apply a saved Fabric selection "
                            "or return to the current Fabric working list without changing it."),
    "Apply": ("Validate and apply this dialog's settings.", "Apply the current criteria or sort "
              "and close the dialog. Invalid input leaves the dialog open for correction."),
    "Clear Fields": ("Reset this dialog's input fields.", "Clear optional inputs and restore field "
                     "defaults. Nothing is applied until you choose Apply."),
    "Cancel": ("Close without applying unfinished changes.", "Abandon this dialog's unsaved input. "
               "Already committed actions, such as saving a selection set, are not undone."),
    "Close": ("Close this help or history window.", "Return to the underlying operation without "
              "changing inventory or applying unfinished input."),
    "Save Current": ("Save all working-list IDs as a named set.", "Enter a unique Set Name. "
                     "The snapshot is saved immediately and includes all records in the working list."),
    "Apply Saved": ("Recall the selected snapshot.", "Choose a saved set. Its member IDs become "
                    "the working list, with other filters and highlight restrictions cleared."),
    "Delete Saved": ("Delete the selected set, keeping fabric.", "After confirmation, remove only "
                     "the saved selection snapshot. The current working list remains unchanged."),
    "Reset Selection": ("Clear list filters and saved-set restrictions.", "Restore all rows in the "
                        "current list's scope and clear filters and highlighted-row restrictions."),
}

SCREEN_FIELDS = {
    "Setup": (Field("SnapDistance", "length"),),
    "Quilt Back Plan Filter": PLAN_FILTER_FIELDS,
    "Quilt Back Plan Sort": tuple(field for index in range(1, len(PLAN_SORT_COLUMNS) + 1) for field in (
        Field(f"SortField{index}"), Field(f"Direction{index}"))),
    "Quilt Back Plan Set": (Field("SavedSet"), Field("SetName")),
    "Block Template": BLOCK_FIELDS,
    "Block Import Review": (Field("BlockName"), Field("BlockSketch")),
    "Eligible Fabrics": (Field("BlockPartChoice"),),
    "Quilt": (Field("QuiltName"), Field("QuiltWidth"), Field("QuiltLength"), Field("SavedQuilt"),
              Field("ApprovedBlock"), Field("Quantity"),
              Field("PartColor"), Field("InventoryColor"), Field("SavedQuiltPlan"), Field("QuiltReportFormat"),
              Field("QuiltPlanDetails")),
    "Quilt Layout Plans": (Field("QuiltWidth"), Field("QuiltLength"), Field("QuiltLayoutList")),
    "Quilt Cutting Plans": (Field("SavedQuiltPlan"),),
    "Edit Quilt Layout": (Field("QuiltLayoutBlocks"), Field("PositionX"), Field("PositionY"), Field("Rotation")),
    "Quilt Layout Sketches": (),
    "QuiltBlock": (*BLOCK_FIELDS, Field("TemplateName")),
    "Block Parts": (*PART_ENTRY_FIELDS, Field("PartDimensionPreview")),
    "Block Sketch": (Field("BlockSketch"), Field("Placement"), Field("PositionX"), Field("PositionY"),
                     Field("Rotation"), Field("Mirror"), Field("GridSize"), Field("SnapSize")),
    "Circular Design": (Field("DesignWidth"), Field("DesignLength"), Field("Shape"), Field("Diameter"), Field("PositionX"), Field("PositionY"),
                        Field("CircleColor"), Field("BackgroundColor")),
    "Draw Seam": (Field("PartName"), Field("PartColor"), Field("GapSize"), Field("ConnectedSeam")),
    "Fabric Rules": (Field("FabricRule"), Field("FabricGroup")),
    "Compare Block Sketches": (Field("BlockSketch"),),
    "QuiltBlock Filter": BLOCK_FILTER_FIELDS,
    "QuiltBlock Sort": tuple(field for index in range(1, len(BLOCK_COLUMNS) + 1) for field in (
        Field(f"SortField{index}"), Field(f"Direction{index}"))),
    "QuiltBlock Set": (Field("SavedSet"), Field("SetName")),
    "ErrorMessage": ERROR_FIELDS,
    "Error Filter": ERROR_FILTER_FIELDS,
    "Error Sort": tuple(field for index in range(1, len(ERROR_COLUMNS) + 1) for field in (
        Field(f"SortField{index}"), Field(f"Direction{index}"))),
    "Error Set": (Field("SavedSet"), Field("SetName")),
    "Fabric": FABRIC_FIELDS,
    "Quilt Backs": (
        Field("BackName", required=True),
        Field("QuiltWidth", "length", required=True, width=8),
        Field("QuiltLength", "length", required=True, width=8),
        Field("Margin", "length", default="4", width=8),
        Field("SideMargin", "length", default="4", width=8),
        Field("SeamAllowance", "length", default="1/2", width=8),
    ),
    "Quilt Backs Fabric Selection": (Field("SavedSet"),),
    "Quilt Backs Filter": BACK_FILTER_FIELDS,
    "Quilt Backs Sort": tuple(field for index in range(1, len(BACK_COLUMNS) + 1) for field in (
        Field(f"SortField{index}"), Field(f"Direction{index}"))),
    "Quilt Backs Set": (Field("SavedSet"), Field("SetName")),
    "Filter": FILTER_FIELDS,
    "DropDown": DROPDOWN_FORM_FIELDS,
    "DropDown Filter": DROPDOWN_FILTER_FIELDS,
    "DropDown Sort": tuple(field for index in range(1, len(DROPDOWN_COLUMNS) + 1) for field in (
        Field(f"SortField{index}"), Field(f"Direction{index}"))),
    "DropDown Set": (Field("SavedSet"), Field("SetName")),
    "HelpText": HELP_FIELDS,
    "HelpText Filter": HELP_FILTER_FIELDS,
    "HelpText Sort": tuple(field for index in range(1, len(HELP_COLUMNS) + 1) for field in (
        Field(f"SortField{index}"), Field(f"Direction{index}"))),
    "HelpText Set": (Field("SavedSet"), Field("SetName")),
    "Sort": tuple(field for index in range(1, len(SORT_FIELDS) + 1) for field in (
        Field(f"SortField{index}"), Field(f"Direction{index}"))),
    "Set Selection": (Field("SavedSet"), Field("SetName")),
    "Add Item": (Field("ListItem"), Field("Def")),
    "History Filter": HISTORY_FILTER_FIELDS,
    "History Sort": tuple(field for index in range(1, len(HISTORY_COLUMNS) + 1) for field in (
        Field(f"SortField{index}"), Field(f"Direction{index}"))),
    "History Set": (Field("SavedSet"), Field("SetName")),
    "History": (Field("HistoryValues"),),
    "Screen Help": (Field("HelpContent"), Field("HoverText"), Field("RichText")),
}
SCREEN_COLUMNS = {
    "Block Template": tuple(dict.fromkeys((*BLOCK_COLUMNS, "PartName", "Shape", "PartColor",
                                            "MinimumColorValue", "MaximumColorValue", "Applique", "SideA", "SideB",
                                            "SideC", "Diameter", "PartWidth", "PartLength", "SlantOffset",
                                            "NumberInBlock"))),
    "Eligible Fabrics": ("ID", "FabricName", "Color", "ColorValue", "UsableWidth", "UsableLength",
                         "Assigned", "Eligibility"),
    "QuiltBlock": BLOCK_COLUMNS,
    "Block Parts": ("ID", "PartName", "Shape", "PartColor", "MinimumColorValue", "MaximumColorValue",
                    "Applique", "SideA", "SideB", "SideC", "Diameter", "PartWidth", "PartLength", "SlantOffset",
                    "NumberInBlock"),
    "ErrorMessage": ERROR_COLUMNS,
    "Fabric": LIST_COLUMNS,
    "DropDown": DROPDOWN_COLUMNS,
    "HelpText": HELP_COLUMNS,
    "History": ("ID", "Action", "DateCreated"),
    "Quilt Backs": tuple(dict.fromkeys((
        *LIST_COLUMNS, *BACK_LAYOUT_COLUMNS, "BackName", "BackWidth", "BackLength",
        "Status", "DateModified",
    ))),
}
SCREEN_BUTTONS = {
    "Quilt Back Plans": ("Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh"),
    "Quilt Back Plan Filter": ("Apply", "Clear Fields", "Cancel"),
    "Quilt Back Plan Sort": ("Apply", "Clear Fields", "Cancel"),
    "Quilt Back Plan Set": ("Save Current", "Apply Saved", "Delete Saved", "Cancel"),
    "Quilt Back Plan Multiple": ("Apply", "Cancel"),
    "Block Template": ("Add", "Update", "Delete", "Clear", "Parts", "Sketch",
                       "Import Block", "Export Block", "Select Highlighted", "Filter", "Set Selection",
                       "Reset Selection", "Sort", "Refresh"),
    "Block Import Review": ("Import", "Cancel"),
    "Quilt": ("Add Quilt", "Save Quilt Details", "Add / Update Block", "Remove Block", "Map Color", "Remove Mapping",
              "Eligible Fabrics", "Plan Quilt", "Sketch Quilt", "Print Quilt Plan", "Cutting Plans"),
    "Quilt Layout Plans": ("Generate Layouts", "New Blank Plan", "Edit Layout", "Sketch Selected",
                           "Compare Selected (read-only)", "Delete Selected Plan", "Close"),
    "Quilt Cutting Plans": ("View Selected Plan", "Delete Selected Records", "Close"),
    "Edit Quilt Layout": ("Full Screen", "Partial Screen", "Apply Position", "Return to Tray", "Save Draft", "Cancel"),
    "Quilt Layout Sketches": (),
    "Eligible Fabrics": ("Assign Fabric to Part", "Assign Fabric", "Remove Assignment", "Save Selection and Return", "Cancel"),
    "QuiltBlock": ("Add", "Update", "Create from Template", "Create", "Cancel", "Delete", "Clear",
                   "New Version", "Parts", "Sketch", "Fabric Rules", "Approve",
                   "Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh"),
    "Block Parts": ("Add", "Update", "Delete", "Clear", "Fabric Rules", "Close"),
    "Block Sketch": ("Full Screen", "Partial Screen", "Return to Tray", "Revert Part",
                     "Circular Design", "Draw Seam", "Save Changes", "Print Sketch", "Close"),
    "Circular Design": ("Center", "Bottom Center", "Accept Design", "Cancel"),
    "Draw Seam": ("Full Screen", "Partial Screen", "Check Gaps", "Undo Point", "Reset Seam",
                  "Select Empty Area", "Accept Part", "Cancel"),
    "Fabric Rules": ("Apply Group", "Save Selection and Return", "Cancel"),
    "Compare Block Sketches": ("Close",),
    "QuiltBlock Filter": ("Apply", "Clear Fields", "Cancel"),
    "QuiltBlock Sort": ("Apply", "Clear Fields", "Cancel"),
    "QuiltBlock Set": ("Save Current", "Apply Saved", "Delete Saved", "Cancel"),
    "ErrorMessage": ("Add", "Update", "Delete", "Clear", "Select Highlighted", "Filter",
                     "Set Selection", "Reset Selection", "Sort", "Refresh", "Print"),
    "Error Filter": ("Apply", "Clear Fields", "Cancel"),
    "Error Sort": ("Apply", "Clear Fields", "Cancel"),
    "Error Set": ("Save Current", "Apply Saved", "Delete Saved", "Cancel"),
    "Fabric": ("Add", "Update", "Clear", "History", "Print List", "Print Labels", "Select Highlighted", "Filter",
               "Set Selection", "Reset Selection", "Sort", "Refresh"),
    "Quilt Backs": ("Add", "Update", "Delete", "Generate Plans", "Set Sketch Color", "Preview Sketch", "Save Draft",
                    "Confirm Cuts", "Mark Assembled", "Print Plan", "Use Named Selection",
                    "Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh",
                    "Apply", "Cancel", "Close", "Prior", "Next", "Multiple"),
    "Quilt Backs Fabric Selection": ("Apply", "Cancel"),
    "Quilt Backs Filter": ("Apply", "Clear Fields", "Cancel"),
    "Quilt Backs Sort": ("Apply", "Clear Fields", "Cancel"),
    "Quilt Backs Set": ("Save Current", "Apply Saved", "Delete Saved", "Cancel"),
    "DropDown": ("Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort",
                 "Refresh", "Add", "Update", "Delete"),
    "Add Item": ("Add Item", "Cancel"),
    "HelpText": ("Update", "Clear", "Select Highlighted", "Filter", "Set Selection",
                 "Reset Selection", "Sort", "Refresh"),
    "Setup": ("Save Snap Distance", "Backup Database", "Restore Database"),
    "Filter": ("Apply", "Clear Fields", "Cancel"),
    "Sort": ("Apply", "Clear Fields", "Cancel"),
    "Set Selection": ("Save Current", "Apply Saved", "Delete Saved", "Cancel"),
    "History": ("Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh", "Close"),
    "DropDown Filter": ("Apply", "Clear Fields", "Cancel"),
    "DropDown Sort": ("Apply", "Clear Fields", "Cancel"),
    "DropDown Set": ("Save Current", "Apply Saved", "Delete Saved", "Cancel"),
    "HelpText Filter": ("Apply", "Clear Fields", "Cancel"),
    "HelpText Sort": ("Apply", "Clear Fields", "Cancel"),
    "HelpText Set": ("Save Current", "Apply Saved", "Delete Saved", "Cancel"),
    "History Filter": ("Apply", "Clear Fields", "Cancel"),
    "History Sort": ("Apply", "Clear Fields", "Cancel"),
    "History Set": ("Save Current", "Apply Saved", "Delete Saved", "Cancel"),
    "Screen Help": ("Edit", "Save", "Cancel", "Close"),
}
SYSTEM_DROPDOWNS = {
    ("FabricPiece", "GrainDirection"): (GRAIN_DIRECTIONS, "Unknown"),
    ("FabricPiece", "PrintDirection"): (PRINT_DIRECTIONS, "Unknown"),
    ("FabricPiece", "Status"): (STATUSES, "Available"),
    ("Block Parts", "Shape"): (SHAPES, ""),
    ("QuiltBlock Filter", "Status"): (("Draft", "Approved"), ""),
    ("Quilt Backs Filter", "Status"): (("", "Draft", "Cut", "Assembled"), ""),
    ("Quilt", "QuiltReportFormat"): (("Entire Quilt", "By Block"), "Entire Quilt"),
    ("Block Sketch", "Mirror"): (("No", "Yes"), "No"),
    ("DropDown Filter", "Default"): (("", "Yes", "No"), ""),
    ("History Filter", "Action"): (("", "Added", "Updated"), ""),
}
DROPDOWN_LIST_FIELDS = {
    "FabricPiece": ("FabricName", "Color", "FabricPattern", "StorageLocation"),
    "Block Parts": ("PartColor",),
}
for _table, _ in SYSTEM_DROPDOWNS:
    DROPDOWN_LIST_FIELDS[_table] = tuple(dict.fromkeys((
        *DROPDOWN_LIST_FIELDS.get(_table, ()),
        *(field for owner, field in SYSTEM_DROPDOWNS if owner == _table),
    )))
DYNAMIC_LIST_HELP = {
    ("Quilt", "SavedQuilt"),
    ("Quilt", "ApprovedBlock"),
    ("Quilt", "SavedQuiltPlan"),
    ("Block Sketch", "Placement"),
    ("QuiltBlock Set", "SavedSet"),
    ("Error Set", "SavedSet"),
    ("Quilt Backs Set", "SavedSet"),
    ("DropDown Set", "SavedSet"),
    ("HelpText Set", "SavedSet"),
    ("Set Selection", "SavedSet"),
    ("History Set", "SavedSet"),
}
PROTECTED_LIST_HELP = {
    ("Fabric", "GrainDirection"),
    ("Fabric", "PrintDirection"),
    ("Fabric", "Status"),
    ("Block Parts", "Shape"),
    ("QuiltBlock Filter", "Status"),
    ("Quilt Backs Filter", "Status"),
    ("Quilt", "QuiltReportFormat"),
    ("Block Sketch", "Mirror"),
    ("DropDown Filter", "Default"),
    ("History Filter", "Action"),
}
COLUMN_HELP = {
    "Assigned": ("Whether this piece is assigned to the selected part or positions.",
                 "Yes means all selected positions are assigned; Some means only part of the group is assigned. "
                 "Save to keep assignment changes."),
    "Eligibility": ("Whether this piece can be considered.", "Color mapping and color value are shown here; "
                    "the planner also checks availability and fit. Assigned pieces outside the working list remain visible."),
    "Revision": ("Saved revision number.", "Changes whenever this block or its parts are saved."),
    "ID": ("Unique saved record number.", "Database-generated identity for this record; not a row "
           "count or list position. The identity remains stable when the list is sorted."),
    "Def": ("Whether this item is the key's default.", "1 marks a default; 0 means it "
            "is not a default. If multiple defaults exist, the first active item encountered is used."),
    "Use": ("Whether this dropdown value is active.", "1 means the value is active and appears "
            "in its associated selection list. Inactive values remain visible in the maintenance list."),
    "UserModified": ("Whether users may maintain this item.",
                     "1 means the list item can be changed or deleted. 0 means only its default "
                     "can be changed; the item is system-defined."),
    "ListItem": ("Saved value for this key.", "The exact stored spelling for the selected "
                 "Table Name and Field Name. FabricPiece field values appear in fabric forms."),
    "Action": ("Type of saved inventory change.", "Added creates a new physical rectangle; Updated "
               "changes an existing one. Highlight the row to review Before and After values."),
    "DateCreated": ("When this change was committed.", "Displayed in local time to the minute. "
                    "The database retains the complete timestamp."),
    "DateModified": ("When this plan was last changed.", "Displayed in local time to the minute."),
    "BackWidth": ("Finished backing width.", "Quilt width plus twice the uniform side margin."),
    "BackLength": ("Finished backing length.", "Quilt length plus twice the uniform end margin."),
    "Layout": ("How the backing panels are joined.", "Vertical panels are joined side by side; "
               "horizontal panels are joined end to end."),
    "Parts": ("Number of panels in this candidate.", "Fewer panels generally mean less assembly work."),
    "Seams": ("Number of seams between panels.", "Each seam uses the uniform seam allowance entered for this back."),
    "Grain": ("Whether panel grain directions agree.", "Unknown source grain is shown explicitly in the sketch."),
    "Minimum": ("Smallest-panel target reached.", "20% is preferred, then 10%; every panel must be at least five inches."),
    "FabricArea": ("Total area of source pieces.", "This favors smaller available source rectangles; actual remainder is measured by the operator."),
}


def default_help():
    """Generate a complete catalog without replacing stored user text."""
    rows = {}
    for screen, pair in SCREEN_HELP.items():
        rows[screen, "ScreenHelp"] = pair
        for button in (*NAVIGATION, *SCREEN_BUTTONS.get(screen, ())):
            hover, full = BUTTON_HELP[button]
            if button in NAVIGATION[:-1]:
                full += (" Before switching, confirm discarding unsaved work. Unfinished dialogs "
                         "are closed and their grabs released; committed changes remain saved.")
            if screen == "HelpText" and button == "Update":
                hover, full = "Save the selected help pair.", (
                    "Save Hover Text and Full Text for the selected generated key. Keys stay "
                    "unchanged. New tooltip and F1 lookups use the saved text immediately.")
            if screen == "Screen Help" and button == "Cancel":
                hover, full = ("Cancel help editing.", "After confirmation for unsaved changes, "
                               "discard the edits and return to the displayed help.")
            if screen == "DropDown" and button in ("Add", "Update", "Delete"):
                hover, full = (f"{button} a dropdown value.",
                               "Add requires an item and explicit Def and Use choices. Highlight one row "
                               "to update or delete it. Update can ignore either flag.")
            if screen == "HelpText" and button == "Set Selection":
                hover, full = "Save or recall a HelpText list snapshot.", SCREEN_HELP["HelpText Set"][1]
            if screen == "Quilt Backs" and button == "Select Highlighted":
                hover, full = ("Restrict the source fabric list to highlighted rectangles.",
                               "Keep only highlighted available sources in this screen. "
                               "Fabric Inventory and the Quilt Backs list are unchanged.")
            if screen == "Quilt Backs" and button == "Refresh":
                hover, full = ("Reload available source rectangles.",
                               "Refresh the source list using its current selection, filters and sort "
                               "before generating or confirming a plan.")
            if screen == "Quilt Back Plans" and button in (
                    "Select Highlighted", "Filter", "Set Selection", "Reset Selection", "Sort", "Refresh"):
                hover, full = {
                    "Select Highlighted": ("Keep highlighted potential plans.",
                                           "Restrict the displayed plan list to highlighted plans."),
                    "Filter": SCREEN_HELP["Quilt Back Plan Filter"],
                    "Set Selection": SCREEN_HELP["Quilt Back Plan Set"],
                    "Reset Selection": ("Show all generated plans.", "Clear plan filters and selection restrictions."),
                    "Sort": SCREEN_HELP["Quilt Back Plan Sort"],
                    "Refresh": ("Refresh potential plans.", "Reapply the current plan selection, filters and sort."),
                }[button]
            if screen == "Quilt Backs" and button == "Apply":
                hover, full = ("Apply the chosen sketch color.",
                               "Use this palette color for the selected source in sketches; "
                               "the inventory color is unchanged.")
            if screen == "Edit Quilt Layout" and button == "Save Draft":
                hover, full = ("Save the block layout draft.",
                               "Save applied positions even if the draft has gaps, overlaps or "
                               "blocks outside the target. Fabric inventory is unchanged.")
            if screen == "Edit Quilt Layout" and button == "Return to Tray":
                hover, full = ("Return the selected block to the tray.",
                               "Remove the block from the quilt without deleting it. Save Draft to persist.")
            if screen == "Quilt Backs" and button == "Close":
                hover, full = ("Close the sketch preview.",
                               "Return to the quilt back without changing inventory.")
            if screen == "Quilt Backs" and button == "Preview Sketch":
                hover, full = ("Preview the sketch and planned remnants.",
                               "Each part's source and largest planned rectangular remnant are listed beside "
                               "the sketch. Remnants are estimates; measure actual fabric before confirming cuts.")
            if screen == "Quilt Backs" and button == "Confirm Cuts":
                hover, full = ("Record measured cuts and remnants.",
                               "Defaults are estimates from exact planned cuts. Measure and verify each remnant "
                               "before confirming; clear both fields if consumed. Sources are rechecked for "
                               "availability and revision, and inventory changes commit atomically.")
            if screen == "ErrorMessage" and button in (
                    "Add", "Update", "Filter", "Sort", "Reset Selection", "Set Selection"):
                hover, full = {
                    "Add": ("Save a new reference message.", "Validate all three text fields and "
                            "save a new message with a generated ID, even when copying an existing row."),
                    "Update": ("Save the highlighted reference message.", "Select exactly one row. "
                               "Save the form; stale changes are rejected. Runtime errors are unchanged."),
                    "Filter": SCREEN_HELP["Error Filter"],
                    "Sort": SCREEN_HELP["Error Sort"],
                    "Set Selection": ("Save or recall an error-message working list.", SCREEN_HELP["Error Set"][1]),
                    "Reset Selection": ("Show all saved reference messages.", "Clear text filters "
                                        "and saved-set/highlight restrictions without deleting messages."),
                }[button]
            if screen == "QuiltBlock" and button in ("Add", "Update", "Delete", "Filter", "Sort"):
                hover, full = {
                    "Add": ("Save a new block draft.", "Save the entered block as a new independent draft."),
                    "Update": ("Save the selected draft.", "Save block details if the revision is current. "
                               "Approved versions cannot be changed."),
                    "Delete": ("Delete the selected draft.", "After confirmation, delete this draft and its "
                               "parts. Approved versions cannot be deleted."),
                    "Filter": SCREEN_HELP["QuiltBlock Filter"],
                    "Sort": SCREEN_HELP["QuiltBlock Sort"],
                }[button]
            if screen == "Block Parts" and button in ("Add", "Update", "Delete", "Clear"):
                hover, full = (f"{button} a part definition.", "Maintain a draft's finished-size part "
                               "definitions and their individual placements.")
            if screen in ("DropDown", "HelpText", "History", "Quilt Backs") and button in (
                    "Filter", "Set Selection", "Sort", "Reset Selection"):
                if button == "Set Selection":
                    hover, full = "Save or recall a working-list snapshot.", SCREEN_HELP[f"{screen} Set"][1]
                elif button == "Reset Selection":
                    hover, full = BUTTON_HELP[button]
                else:
                    hover, full = SCREEN_HELP[f"{screen} {button}"]
            if screen == "Quilt Backs" and button in (
                    "Add", "Update", "Delete", "Save Draft", "Filter", "Set Selection", "Sort", "Reset Selection"):
                hover, full = {
                    "Add": ("Save a new quilt back Draft.", "Save the entry fields before generating a layout. "
                            "Add always creates a new back; inventory is unchanged."),
                    "Update": ("Save the highlighted quilt back Draft.", "Select exactly one Draft. "
                               "Save its entry fields; changes to dimensions, margins or seam allowance "
                               "clear the saved layout. Stale changes are rejected."),
                    "Delete": ("Delete the highlighted quilt back Draft.", "After confirmation, remove the "
                               "Draft and its layout. Cut and Assembled records cannot be deleted. Fabric is kept."),
                    "Save Draft": ("Save the selected layout on a Draft.", "Attach or replace the layout "
                                   "on the highlighted Draft, or create a new Draft if none is highlighted. "
                                   "Source IDs and revisions are saved; inventory is unchanged."),
                    "Filter": ("Filter available fabric rectangles.", "Apply fabric criteria locally. "
                               "Only Available pieces are shown; saved backs and Fabric Inventory are unchanged."),
                    "Set Selection": ("Save or recall a fabric selection.", "Save Current saves all listed "
                                      "source IDs as a Fabric selection set. Apply Saved uses it locally. "
                                      "Delete Saved removes only the set, not fabric."),
                    "Sort": ("Sort available fabric rectangles.", "Choose fabric fields and directions. "
                             "This screen's source order changes; Fabric Inventory and saved backs do not."),
                    "Reset Selection": ("Restore the current Fabric working list.", "Clear local fabric "
                                        "filters and selection restrictions. Saved backs and Fabric Inventory "
                                        "are unchanged."),
                }[button]
            if screen == "Error Set" and button == "Delete Saved":
                hover, full = ("Delete only the selected message set.",
                               "After confirmation, remove the named snapshot. Messages and the "
                               "current working list remain unchanged.")
            rows[screen, f"Button:{button}"] = hover, full
        extra_fields = ((Field("PaletteColor"), Field("RemainingWidth"), Field("RemainingLength"))
                        if screen == "Quilt Backs" else ())
        for field in (*SCREEN_FIELDS.get(screen, ()), *extra_fields):
            if screen in ("Sort", "Error Sort", "DropDown Sort", "HelpText Sort", "History Sort",
                          "QuiltBlock Sort", "Quilt Backs Sort", "Quilt Back Plan Sort"):
                pair = (("Choose a distinct field for this priority.",
                         "Choose a list column; earlier rows have higher priority. Leave unused "
                         "rows blank. ID is appended as a tie-breaker.") if field.name.startswith("SortField")
                        else ("Choose ascending or descending order.",
                              "asc sorts smallest to largest or A to Z; desc reverses the order. "
                              "This direction applies to the field on the same row."))
            elif screen == "DropDown":
                pair = {
                    "TableName": ("Choose a database table or application screen.",
                                  "Choose the owner of a supported list, or Show Everything for all rows. "
                                  "Dynamic menus are not listed."),
                    "FieldName": ("Choose a supported field within the selected owner.",
                                  "The available names depend on Table Name. Disabled for Show Everything."),
                    "ListItem": COLUMN_HELP["ListItem"],
                    "Def": ("Choose how to change the default flag.",
                            "Choose Set Default or Clear Default for Add; Update may ignore the flag."),
                    "Use": ("Choose how to change the active flag.",
                            "Choose Set Use or Clear Use for Add; Update may ignore the flag."),
                }[field.name]
            elif screen == "Add Item" and field.name == "Def":
                pair = ("Choose whether this item is the default.",
                        "Set Default marks the added item as a default. You can clear the other defaults.")
            elif screen == "Edit Quilt Layout" and field.name in ("PositionX", "PositionY"):
                pair = ("Enter a finished-size position in inches.",
                        "Enter a decimal or fraction from the target's left or top edge. "
                        "Negative and outside positions are allowed in drafts.")
            elif screen == "Edit Quilt Layout" and field.name == "Rotation":
                pair = ("Choose a block rotation.",
                        "Choose 0 through 315 degrees in 45-degree increments. X and Y identify the "
                        "upper-left corner of the rotated block's bounding box.")
            elif (screen, field.name) == ("Quilt", "PartColor"):
                pair = ("Choose a part color used in this quilt.",
                        "Colors come from the Block Parts dropdown. Map colors used by the quilt "
                        "to inventory colors; adding a name does not change any block.")
            elif (screen, field.name) == ("Quilt", "InventoryColor"):
                pair = ("Choose an inventory color.", "Add Item saves a color name but does not create fabric. "
                        "Planning needs matching available fabric in the Fabric working selection.")
            elif (screen, field.name) == ("Block Parts", "PartColor"):
                pair = ("Choose a part color.", "Add Item adds a name to the shared Block Parts color list. "
                        "Names outside the built-in palette appear neutral in sketches and reports.")
            elif (screen, field.name) in DYNAMIC_LIST_HELP:
                pair = (FIELD_HELP.get(field.name, (f"Choose {field.label}.", ""))[0],
                        FIELD_HELP.get(field.name, (f"Choose {field.label}.", ""))[1]
                        + " This is a dynamic list whose values come directly from the data. "
                        "This list does not use the DropDown system for setting or updating values.")
            elif (screen, field.name) in PROTECTED_LIST_HELP:
                pair = (FIELD_HELP.get(field.name, (f"Choose {field.label}.", ""))[0],
                        FIELD_HELP.get(field.name, (f"Choose {field.label}.", ""))[1]
                        + " This is a system-generated protected list. The values are used in internal "
                        "program logic and changing values can interfere with program operation. "
                        "The user may change the default value using the DropDown system.")
            elif screen == "QuiltBlock" and field.name == "Description":
                pair = ("Describe this block.", "Optional block description, up to 4,000 characters.")
            elif screen == "QuiltBlock Filter":
                pair = SCREEN_HELP["QuiltBlock Filter"]
            elif screen == "Error Filter":
                pair = (f"Search {field.label.lower()}.",
                        "Blank means no restriction. Match literal text anywhere in this field, "
                        "ignoring ASCII case. Nonblank fields are combined with AND.")
            elif screen == "DropDown Filter" and field.name == "Default":
                pair = ("Show default choices or all other choices.", SCREEN_HELP[screen][1])
            elif screen == "History Filter" and field.name == "Action":
                pair = ("Match a saved inventory action.", SCREEN_HELP[screen][1])
            elif screen == "History Filter" and field.name == "Values":
                pair = ("Search saved Before and After values.", SCREEN_HELP[screen][1])
            elif screen in ("DropDown Filter", "HelpText Filter", "History Filter", "Quilt Backs Filter",
                            "Quilt Back Plan Filter"):
                pair = (f"Filter by {field.label.lower()}.", SCREEN_HELP[screen][1])
            elif screen.endswith(" Set") and field.name == "SavedSet":
                pair = ("Choose a saved working-list snapshot.", SCREEN_HELP[screen][1])
            elif screen == "Filter" and field.name in ("AfterDateModified", "BeforeDateModified"):
                pair = (f"Filter fabric by {field.label.lower()}.",
                        "Enter mm/dd/yyyy; the boundary is 00:01 local time and is inclusive. "
                        "Leave blank for no limit. Date Modified includes all saved changes, not just use.")
            elif screen == "Filter" and field.name not in (
                    "MinimumWidth", "MaximumWidth", "MinimumLength", "MaximumLength"):
                pair = (f"Filter fabric by {field.label.lower()}.",
                        "Blank means no restriction. " + (
                            "Choose Available or Retired for an exact status match."
                            if field.name == "Status" else
                            "Match text anywhere in this field, ignoring case. Percent and "
                            "underscore are literal text, not wildcard characters."))
            else:
                pair = FIELD_HELP[field.name]
            rows[screen, field.name] = pair
        for column in SCREEN_COLUMNS.get(screen, ()):
            pair = COLUMN_HELP.get(column) or FIELD_HELP[column]
            if column == "TableName" and screen == "DropDown":
                pair = ("Database table or screen owning this value.",
                        "Identifies the table or application screen paired with Field Name.")
            if column == "FieldName" and screen == "DropDown":
                pair = ("Field or button owning this value list.",
                        "The field or button paired with the Table Name or application screen.")
            hover, full = pair
            if screen == "HelpText":
                full += " Use Sort to configure the saved multi-column HelpText order."
            rows[screen, f"Column:{column}"] = hover, full
    return rows
