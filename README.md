# Quilting Tools

Python + SQLite desktop tools for quilting, using Tkinter and the Python standard
library plus Shapely for block geometry. The screen conventions follow the `GlennJ0158/PrintFilaments` inventory
application: blue entry area, list/detail maintenance, named selection sets,
multi-column sorting, and F1 field help.

## Current milestone: Fabric Inventory

Run with Python 3.10 or later:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python QuiltingTools.py
python QuiltingTools.py --database "/path/to/QuiltingInventory.db"
```

The default database is `QuiltingTools/QuiltingInventory.db` in your home directory.
Fabric and Setup show the actual database path. A new database is initialized
automatically. Schema version 23 is the current development baseline. Upgrade
code for older versions remains in place for now; the application is not yet
deployed. Upgrades add optional fabric color values and block-part ranges and
later database features; declining leaves the database unchanged. Close all
other copies of the application before accepting.
A verified `PreUpgrade_*` database is kept
beside the original. Existing inventory, history, IDs, selections and sort order
are preserved, and existing fabric descriptions seed the new lists. Failed
upgrades roll back. Unknown or incompatible databases are rejected.
Tkinter must be available in the Python installation.

### Windows executable

The Windows build workflow packages the application as a standalone
`QuiltingTools.exe`. Download the `QuiltingTools-windows` artifact from a
successful workflow run and extract `QuiltingTools.exe`. Python does not need to
be installed on the target computer. The workflow checks that the packaged
executable opens its main window before uploading it.

To build locally, use Windows with Git and Python 3.12 installed. Enable
Python's Tcl/Tk component during installation. In PowerShell, clone the current
source and enter its root directory:

```powershell
cd $HOME
git clone https://github.com/GlennJ0158/QuiltingTools.git
cd QuiltingTools
```

If you already have a clone, instead open PowerShell in its root directory and
update it with `git pull --ff-only`. If you downloaded a source ZIP, extract it
and enter the extracted directory containing `QuiltingTools.py`. Verify that
the required build files are present:

```powershell
Test-Path .\requirements-build.txt
Test-Path .\requirements.txt
Test-Path .\QuiltingTools.spec
```

All three commands must return `True`. If not, check the current directory with
`Get-Location` and use the current repository source; do not create an empty
requirements file. The build requirements file installs the runtime
requirements as well as PyInstaller.

From that same directory, run each command in order, stopping if one fails:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -c "import tkinter; print(tkinter.Tcl().eval('info patchlevel'))"
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean QuiltingTools.spec
```

The executable is created at `dist\QuiltingTools.exe`; run it on Windows with
`.\dist\QuiltingTools.exe`. PyInstaller bundles Python, Tcl/Tk, Shapely and
the application's other required Python dependencies, so the target computer
does not need a separate Python installation or virtual environment. Build on
Windows for the intended Windows architecture. If the Tkinter check fails,
install or repair Python with its Tcl/Tk component enabled, then recreate the
virtual environment before building.

### Navigation and help

Application screens have top-right navigation:
**Fabric / Quilt Backs / Block Template / QuiltBlock / Quilt / DropDown / HelpText / ErrorMessage / Setup / Screen Help**.
Workflow dialogs stay on the current screen and provide **Screen Help** without
the screen-navigation buttons. They open at the top-left of the first list on
the current screen (or the screen's top-left when it has no list). Close or
cancel a dialog, or use its save-and-return action, before choosing another
application screen. Switching screens resets unsaved entry forms.
Application buttons remain green when enabled and pink when disabled, even
when not hovered; hover and press use darker shades of green. Button states
update automatically;
some enabled actions still check the current selection or fields when clicked.
Operating-system dialogs and browser print controls use their own appearance.
Saved inventory,
dropdown choices, help edits and selection sets are never undone by navigation.
Fabric list filters, saved selections and sort order are retained.

**Screen Help** opens help for the current screen or workflow without leaving it
or discarding edits. Closing help restores the underlying dialog's input grab.
Hover over an entry, button or list column for a tooltip; press **F1** for full
help, or right-click a button for its full help. For list columns, F1 uses the
last column under the pointer (initially ID).
In a help window, choose **Edit** to change its Hover Text, Rich Text setting
and Full Text, then **Save**. Canceling or closing with unsaved help edits asks for confirmation;
the underlying work is unaffected. System notices may also be added to displayed
help and are not part of the editable text.
Operating-system file pickers and confirmation/error prompts remain standard
modal dialogs; dismiss them before using application navigation.

Setup's **About Quilting Tools** block displays the application release version
and database schema version separately. For example, application version `00.05.01`
and schema version `16` are different numbering systems and are not expected to
match.

**HelpText** maintains a generated tooltip/full-help pair for every application
screen/field, list column and button. Select a row, edit the multiline **Hover
Text** and **Full Text**, then choose **Update**. Table Name identifies the screen;
Field Name is a field name, `Column:<name>`, `Button:<caption>` or `ScreenHelp`.
These keys are read-only. Saved edits take effect on the next tooltip/F1/help
lookup. Startup inserts missing help objects without overwriting user text.
If help is missing, its tooltip or F1 window shows a warning; the action remains
available. Hover Text is always plain text. Pasting formatted Full Text from
Word on Windows turns **Rich Text** on and preserves supported bold, italic,
underline, headings, lists, safe links and explicit paragraph line spacing from
100% to 400%.
Pasted paragraphs reflow with the window;
intentional line breaks and blank paragraphs are retained. Help saved with unwanted
line breaks from an earlier paste should be pasted again. Turning **Rich Text** off and saving
stores the visible text without formatting. If formatted clipboard data is not
available while Rich Text is on, the app asks before pasting plain text.
If plain clipboard text is unavailable or differs from the formatted text, check
the paste for missing blank lines.
Existing Help entries remain plain text. Images, tables and complex Word layouts
are not preserved.

HelpText includes the complete working-list toolbar: Select Highlighted, Filter,
Set Selection, Reset Selection, Sort and Refresh. Its sort is saved separately
from Fabric in the existing `ScreenState` table; no separate sort table is added.
Existing runtime `ErrorText` functionality is unchanged.

### Error-message reference

**ErrorMessage** provides a blue entry area and a list for adding, updating and
deleting troubleshooting messages. Its table contains generated **ID**, **ErrorText**,
**LikelyCause** and **Description** columns. All three text fields are required;
Error Text and Likely Cause allow 4,000 characters, Description 16,000. Highlight
one row to edit it; Add creates a separate entry, Update changes that entry, and
Delete requires confirmation. Stale updates/deletions are rejected. Navigation,
highlight changes and list changes protect unsaved input with confirmation.

New databases and upgrades populate the reference from every existing runtime
message template, plus startup and error-catalog failure templates. Initial runtime
reference IDs match the runtime Error IDs. Later reference additions have independent
IDs. Numbered likely causes have corresponding numbered fixes in Description.
Braced placeholders such as `{detail}` and `{limit}` represent variable values,
not literal complete error messages. System/SQLite exception details are represented
by their enclosing template; arbitrary OS-specific strings are not enumerated.
Startup messages may not have runtime Error IDs.

The entry fields each show three lines and have vertical scrollbars. The read-only
ID appears above Error Text; it is blank when no record is selected. The toolbar is
**Select Highlighted / Filter / Set Selection / Reset Selection / Sort**, followed by
Refresh and Print. Filter searches Error Text, Likely Cause and
Description using literal text-contains matching, ignoring ASCII case. Multiple
nonblank criteria are ANDed, including any existing highlighted-row restriction.
Set Selection saves all listed IDs as a named snapshot, not just highlights. Applying a set
clears other restrictions. Message sets and saved multi-column sorts are separate
from Fabric's. ID sorts numerically and is added to break sort ties. Deleting a
message also removes its saved-set memberships; deleting a set keeps its messages.
List restrictions persist during navigation, but reset on restart; sets and sorts
persist in SQLite.

**Print** saves an HTML report and opens the default browser's
print dialog. The report contains exactly the listed messages, including all
three text fields, in their current sort order, regardless of highlights. It
excludes unsaved entry edits and changes not yet refreshed into the list. An empty
list prints headings only. Use browser printing to select a printer or save to PDF.
If the browser cannot open, the report remains available to open and print manually.
An existing print file can be replaced after confirmation in the save dialog.

**Scope:** this is an editable troubleshooting reference, not a rewrite of runtime
error handling. The existing `ErrorText` table still supplies actual error dialogs;
editing or deleting reference entries cannot disable them. Reference defaults are
populated once, so edits and deletions survive restart. Backup/restore includes
messages, message sets and sort settings. No inventory behavior, logging system,
error history, printer drivers, or other report types are added.

### Fabric rectangles

Each record represents **one physical usable rectangle**, not a quantity of
interchangeable pieces. Enter its Fabric Name, Color, Fabric Pattern, Usable Width,
Usable Length, Grain Direction, Print Direction, Storage Location, Status and
Notes. Fabric Pattern describes the fabric's print, not a quilt pattern.
Fabric listings and the printed inventory list show the name without an appended
ID; use the separate ID column to distinguish rectangles with the same name.
Cutting lists and labels retain the rectangle ID.
Exclude selvage and damaged edges from usable dimensions. Grain and print
directions are relative to the width and length as entered; dimensions are not
silently rotated. Unknown directions remain explicitly unknown.

This milestone uses **inches**. Measurements accept whole numbers, decimals
through six places, and proper fractions in halves through sixty-fourths,
including mixed values such as `42 1/2`. Dimensions must be positive and no
larger than 10,800 inches (a full bolt). SQLite stores integer millionths of an inch, avoiding
binary floating-point rounding; fractions and decimals round-trip exactly.
Metric entry/conversion is not yet implemented.

Read-only dimensions are displayed as reduced fractions to the nearest 1/16
inch (halfway values round up); `~` marks a rounded value. Calculated cut sizes
round up to the next 1/16 inch instead. Editable fields retain exact values.
Plans and diagrams still use exact sizes and positions, so rounded-up cuts can
exceed the available space or overlap: verify fit and allocations before cutting.

### Maintaining inventory

- **Add** saves a new rectangle. **Clear** clears the details and highlights to
  prepare a new record; it does not delete anything.
- Highlight one row to fill the form. **Add** creates another physical piece
  from those values, with a new ID and independent history; **Update** modifies
  the highlighted piece. This supports several rectangles cut from the same
  bolt without re-entering their shared descriptions. Multiple highlights allow
  bulk updates of checked fields. Unsaved changes require confirmation
  before a navigation or close operation discards them.
- All entry fields are **left-aligned**, including measurements. Controls have
  fixed character widths reflecting expected input, rather than stretching with
  the window. Measurements use six characters; longer fractions still fit as
  scrollable input without restricting their accepted precision. Metadata keeps
  full timestamps in SQLite but displays local dates and `HH:MM` only.
- **History** identifies the selected saved rectangle by fabric ID, name and
  color above the controls, and shows before/after snapshots of every saved addition or change.
  No-op updates do not add history. Each save and its history commit together.
  Revision checks reject stale updates from another application instance.
- **Retired** removes a piece from the initial Available view without deleting
  its record or history. Status changes can be reversed with Update. Retirement
  is not a cutting transaction. Dimensions can be corrected manually, with the
  reason recorded in Notes.
- **Print List** and **Print Labels** use highlighted rows when present, or
  otherwise the current Fabric working list, in its current sort order. Print
  List creates a landscape, double-spaced worksheet with exact measurements.
  Print Labels creates Avery 8660 sheets with a prominent rectangle ID and
  12-point name, pattern (Type), color, length and width. Dimensions round up to
  1/16 inch without a rounding marker; long text may be clipped. Print labels
  at actual size (100%) on Avery 8660 stock. Print files can replace existing
  files after confirmation in the save dialog.

### Quilt backs

Open **Quilt Backs** to enter a name, quilt width/length, separate top/bottom and
side overhang margins, and one seam allowance used at every seam. Margins over
10 inches produce a warning but are accepted. Existing plans retain their former
equal margins when the database is upgraded. The available
fabric list initially follows the Fabric Inventory working selection and filters.
The blue entry area includes **Add**, **Update** and **Delete**. Add saves a new
Draft from the entry fields even before generating a layout. The **Quilt Backs**
list appears first below the entry area; highlight one back to load its exact
saved name, dimensions, margins and seam allowance. Update edits that Draft.
Changing dimensions, margins or seam allowance clears its saved layout, which
must be regenerated. Delete removes a Draft after confirmation, keeping fabric.
Cut and Assembled records cannot be updated or deleted; stale edits are rejected.

The available fabric list and generated-layout list follow the saved-back list.
**Use Named Selection** applies an existing Fabric selection locally, or restores
the current Fabric working list; **Select Highlighted** restricts the source list
to its highlighted rows. **Filter**, **Set Selection**, **Reset Selection** and
**Sort** follow Select Highlighted and operate on fabric rectangles, not saved backs.
Selection sets are shared with Fabric Inventory, but applying one, filtering or
sorting here does not change the Fabric screen. Reset Selection restores the
current Fabric working list. Only available pieces
are shown. Highlight
rectangles to restrict a plan, or leave none highlighted to use all listed available
rectangles. Optionally choose a controlled **Sketch Color** for each source,
and choose **Generate Plans**. Color suggestions are derived from inventory text,
but can be overridden for the plan. No swatch data is added to inventory.

The potential-plan toolbar after **Print Plan** applies only to the generated list.
All displayed plans are selected; highlighting is separate. **Select Highlighted**
restricts the list to its highlighted plans. **Filter** supports source grain and
dimensions (one source must satisfy all source criteria), grain consistency, layout,
panel and seam counts, distinct physical fabric IDs and total source area. **Sort**
orders the list; **Refresh** reapplies its current restrictions, and **Reset Selection**
restores the generated batch. **Set Selection** saves or recalls named selections
only for that batch; regeneration or clearing the batch removes them.

**Preview Sketch** starts with the first displayed plan if none is highlighted, or
the highlighted plan if one is highlighted. **Prior** and **Next** navigate the
displayed order, limited to highlighted plans when several are highlighted.
**Multiple** opens a scrolling gallery with roughly three-inch-tall sketches; click
sketches to highlight them and choose **Apply** to restrict the main list. Applying
without highlights, or canceling, leaves the list unchanged. Preview, print and save
operate on one plan at a time; printing in the preview prints the displayed plan.
The assembly sketch shades every finished panel with its palette color, marks known
grain with arrows and identifies unknown grain. A scrollable list beside the
sketch shows the candidate layout number and, for each part, its inventory name,
rectangle ID, color, grain, source length/width and estimated remnant length/width.
When viewing a saved plan without a selected candidate, the heading says
`Layout Plan Not saved` (the saved back itself is unchanged).

The first planner release generates one-piece or equal-width vertical-strip or
equal-length horizontal-strip layouts, up to 20 panels. It uses the highlighted
rectangles if any, otherwise all listed available rectangles, never silently rotates them, and checks a nonoverlapping
shelf-cut placement within each source piece. A single rectangle can supply multiple
panels. The planner ranks feasible plans by panel-size tier (20% of quilt size
preferred, then 10%; every panel is at least 5 inches), known consistent grain,
fewer panels, and smaller total source area. It only shows alternatives from the
best feasible panel-size tier. The alternatives are compromises, not an automatic
promise of minimum waste. This release does not search arbitrary unequal panels,
T-joints, general two-dimensional nesting or layouts above 20 panels.
The search stops after about five seconds if it has not finished and shows any
plans found so far. Other or better plans may exist; highlight fewer relevant
fabric rectangles and generate plans again.
The layout heading reports the number of candidates without a sort order.
Quilt Backs measurement controls are eight characters wide but do not limit the
length of valid input. The fractional display rules above also apply to printed plans.

Preview the assembly sketch, then **Save Draft** and **Print Plan** as needed.
Save Draft attaches or replaces the generated layout on the highlighted Draft,
or creates a new Draft if none is highlighted. Entry-only Drafts cannot be
previewed, printed as plans or cut; generate and save a layout first.
Drafts retain source IDs/revisions and do not reserve or modify inventory. At
**Confirm Cuts**, the largest planned non-overlapping rectangular remnant per
source is prefilled, based on exact planned cut positions; the estimate may not
match actual cuts or rounded-up cut sizes. The operator must measure and verify
each remainder, edit both dimensions as needed, or leave both blank if consumed.
If multiple separate remnants are possible, only the largest is suggested.
These entries are authoritative and are not restricted to the estimate. The app
retires each source, adds entered remnants as
new inventory rectangles, and records the back, source snapshots and inventory
history in one transaction. A changed/retired source blocks confirmation so the
operator can generate a new draft using the reconciled inventory. **Mark Assembled** records sewing completion;
it does not alter inventory. Multiple drafts do not reserve fabric, so only the
first plan using a source can be confirmed without regeneration.

### Quilt blocks

Open **QuiltBlock** to add a named draft with finished width and length, scale
percentage (100 by default), and seam allowance (1/4 inch per edge by default).
Scale applies to the finished design and placement coordinates, not seam allowance.
Fabric inventory has an optional **Color Value** from 1 (very light) to 10
(very dark). Leave it blank if unknown. In **Parts**, enter both minimum and
maximum Color Value to restrict a part, or leave both blank for no restriction.
Unknown fabric values do not qualify for a restricted part.
Scale is displayed as a percentage without scientific notation. Existing scale
limits are unchanged. Approved blocks cannot be edited; select one and choose
**New Version** to make an editable draft. If a draft changed since it was loaded,
copy unsaved edits elsewhere, choose **Refresh**, confirm discarding them, select
the block again, and re-enter the edits before choosing **Update**. Selecting the
already-highlighted row does not reload it.
Add part definitions through **Parts**: rectangle, square, parallelogram, right triangle,
isosceles triangle, equilateral triangle, circle, semicircle, quarter circle or curved corner. Enter finished measurements and a
count per block. Squares require equal sides. For triangles, side `a` is the
horizontal base and `b` and `c` connect its left and right ends to the third
vertex. Right triangles must satisfy the Pythagorean relationship within a
relative tolerance of 0.000001 (or rounding to a millionth of an inch);
isosceles triangles require at least two equal sides and equilateral triangles
require all three sides equal. Each side must be shorter than the sum of the others.
Circles and semicircles use a diameter; the semicircle occupies the upper half
of its diameter's circle. Choose a controlled sketch color.
Quarter circles use the diameter of the complete circle. A curved corner is a
rectangle with a quarter circle removed from one corner; enter its width, length
and circle diameter. Both rectangle dimensions must be at least the radius.
For a parallelogram or rhomboid enter its base width, perpendicular height, and
positive horizontal **Slant Offset** between the two bases. A rhomboid has
unequal adjacent side lengths. Zero offset requires Square or Rectangle. The
standard sketch shifts the second base to the right; use Mirror to reverse the
slant. For example, base 3, height 2 and offset 1 have a 4 by 2 inch bounding box.
The Parts list shows all dimensions, color-value limits and Count; sizes are
rounded up to the nearest 1/8 inch for display only. Editing and calculations use
the actual stored values. Diameter is editable for circular shapes and curved corners.
**Fabric Rules** is also available from Parts.

In **Block Parts**, choose **Bounding Box** under **Dimension Entry** to calculate
dimensions from a finished, unscaled width and height, before rotation and without
seam allowance. The preview identifies the horizontal base. Right triangles use
width and height as perpendicular legs; isosceles triangles use width as the base
and height to a centered apex. Equilateral triangles use their side length as
width; height is calculated as width times sqrt(3)/2, rounded to the nearest
millionth of an inch. Circle width is its diameter; height can be blank
or equal to width. Semicircles require height equal to half the width. Squares
require equal dimensions. Calculated sizes are read-only in this mode and retain
millionth-inch precision, independent of list display rounding.
Quarter-circle bounding width and height must be equal, each the radius. For a
curved corner, enter the bounding width and height and the circle diameter.
For a parallelogram or rhomboid, enter bounding width, bounding height and slant
offset; the base width is bounding width minus offset, so the offset must be
smaller than the bounding width.
**Side Dimensions** remains the default and supports existing side-based designs.
Saved parts reopen in this mode. Changing modes clears all sizing fields; saving
in Bounding Box mode uses the standard shape orientation shown in the preview.
Existing parts, placements, imports and exports are not converted automatically.

**Custom Triangle** parts are created in Sketch with **Draw Seam**, not by
entering sides. Their displayed side lengths are rounded to the nearest
millionth of an inch; the stored vertices, rather than those rounded lengths,
define the geometry. The part name, color, count and applique setting can
be edited, but changing its shape requires creating a new seam triangle.
Rotated seam rectangles and squares also retain exact vertices; their displayed
width and length are rounded to the nearest millionth and are read-only. Their
shape cannot be changed; create a new seam part instead.
Axis-aligned rectangles and squares use ordinary editable dimensions.
Draw Seam also recognizes parallelograms and rhomboids in selected empty areas.
Their exact vertices are retained; rhomboids have unequal adjacent sides, and
their displayed base, height and slant offset are rounded to the nearest
millionth and read-only.
Trapezoids are created in Draw Seam from a gap with exactly one pair of parallel
sides. Their exact vertices are retained; the displayed width and length are the
unrotated bounding dimensions and cannot be edited. Other four-sided gaps can
be created as Custom Quadrilateral parts with the same vertex-based representation.

**Sketch** shows every part instance using finished dimensions; choose an instance
and edit its unscaled position from the top left of the block, rotation in whole
degrees, and optional mirror. Its reported fabric rectangle needed (with seam allowance) comes from an
outward seam offset, not independently enlarged triangle sides. Curves and
offsets are approximated as polygons (64 segments per quarter-circle); printed
outlines are visual guides, not cutting templates. Print Sketch saves an HTML
report of the current working sketch, including unsaved edits, and opens the browser print dialog. Confirm in the save dialog to replace
an existing file.
To compare saved layouts side by side, highlight multiple block rows (Ctrl-click
or Shift-click) and choose **Sketch**. Scroll to see additional blocks; close the
comparison and select one block to edit its placements.
Sketch labels show the part ID followed by its instance number. Pale labels
and contrasting outlines remain visible on dark colors.

**Fabric Rules** controls how each block copy uses fabric. Select multiple
positions to apply or clear a group for all of them at once. **Legacy** preserves
the original unrestricted packing behavior. **Distinct** tries to use a different
fabric name for every position; **Grouped** permits reuse between positions.
Legacy ignores saved groups without deleting them.
In either new mode, select positions and assign the same group name to require
them to use the same fabric name, including across different part definitions
or mirrored instances. Leave the group blank for an independent position. Group
names and fabric names are compared without regard to case. Apply each group
before selecting another position, then save the rules. Rules are editable on
drafts, copied by New Version, and immutable after approval.

**Block Template** maintains reusable templates separately from blocks. The six
starter designs are added to the library once per database; they can be edited
or deleted like other templates and are not recreated after deletion. Add a
template, then use **Parts** and **Sketch** to define its instances, placements,
and color-value limits. Open **Fabric Rules** from **Parts** to set fabric groups.
Filter, sort, highlighted selection, and named selection sets apply to the template list.
**Create from Template** on QuiltBlock creates an independent draft from the
saved library, including the starter designs and any edits made to them.

Each part definition has an **Applique** setting shared by all its instances.
No (the default) makes the instances part of the base layout: they cannot
overlap and must join to cover the finished block. Yes places instances above
the base layout; each must fit inside the block and be completely supported by
the base pieces below it. An applique part cannot support another applique.

The shared **Sketch** editor provides one numbered selector per instance.
The Sketch and Draw Seam windows open at partial-screen size near the top of the screen.
In either window, use **Full Screen** to enlarge the sketch proportionally and **Partial Screen**
to restore the previous window size. Full Screen leaves extra space around the
window rather than using native maximization. Neither changes staged placement edits.
The instance selector, placement controls, status and actions are in a right
sidebar. Newly added instances appear as compact, scrollable tray icons to the
right of the block; their icons are not to scale, including in printed sketches.
Drag an icon onto the block to preview its true-sized shape. To rotate a placed
part before moving it, select it, choose **Return to Tray**, set its rotation,
then drag it to its new position.
**Revert Part** restores its saved placement if it does not conflict with staged
changes. Select by button or by clicking the part, then drag to preview a move.
Release snaps eligible base pieces to the grid and nearby edges. Move or edit multiple
instances before choosing **Save Changes** to commit all changes together.
Invalid entries must be corrected before changing instances. Closing with
unsaved changes asks for confirmation. Incomplete layouts can be saved as drafts;
approval still requires a complete valid layout. **Grid Size** defaults to **Auto**:
unrotated bounding-box dimensions, rounded only for this decision to eighths,
determine a 1-, 1/2-, or 1/4-inch grid. **Snap Size** independently defaults
to 1/8 inch. Both have manual choices and last for the current sketch session;
the legend shows the active sizes and the actual spacing of visible lines.
**Setup > Snap Distance (in)** controls how close objects must be to snap to
seams, corners or edges. It defaults to 1 inch and accepts 1/4 through 4 inches;
choose **Save Snap Distance** to store it with the database. It applies to Block
Sketch, Draw Seam and Quilt Layout independently of the Block Sketch Snap Size
grid interval. Block Sketch measures finished inches, Draw Seam uses unscaled
block inches, and Quilt Layout uses finished quilt inches.
Dimensions are unscaled and the grid scales with the block. All four block edges
are exact snap targets. Whole-inch lines are emphasized in both directions;
intermediate grid lines may be thinned to 1/2 or 1 inch without changing snap
precision. Positions snap by the bounding-box origin, to nearby part corners, or to
part edges, including diagonal edges. Compatible edges of multiple neighboring
parts can align at once; corners and edge joins can fall between grid lines.
Shapes retain their full stored dimensions and may be rotated without requiring
every corner to fall on the grid. Drops outside the block,
overlapping base pieces, or unsupported applique are rejected. If a non-applique
part is dropped over another without a nearby
aligned edge, the editor can change its shared Applique setting; declining
tries the nearest valid open position instead. Applique changes and drag
positions remain drafts until Save Changes is selected.
Rotation accepts whole degrees from 0 through 359; use 270 instead of -90.

On a draft sketch, **Draw Seam** opens a preview of the current working layout,
including unsaved placement changes. Click two points on the boundary of the
same empty area; the seam cannot cross existing parts. Endpoints snap to nearby
part or block vertices, otherwise to the selected snap grid and nearest
boundary. After the first point, blue circles mark corners that can form a valid
seam from it. Each circle is 1/4 inch in diameter on screen according to the
display's reported scaling, independent of drawing zoom. Clicking on or inside
the circle selects its exact corner. Boundary points outside the circles remain
available. Invalid seams preserve the first point and show drawing-specific
advice without shifting the drawing. Select a triangular or four-sided area, enter its name and color, and
choose **Accept Part**.
Alternatively, **Select Empty Area**
fills a supported gap without another seam. **Reset Seam** starts over, and
**Cancel** changes nothing. The new part and other sketch edits remain staged
until **Save Changes**; **Revert Part** removes a newly staged part.
Only straight-sided triangles and four-sided shapes can be accepted. Calculated
vertices are rounded to the nearest millionth of an inch for storage; the
resulting part must still fit its neighbors. A seam is a preview boundary, not
a separately saved object.

For a seam with bends, enable **Connected Seam** before starting. Click an empty
area's boundary, then one or more bend points inside it, and finally another
boundary point. The path cannot cross itself, existing parts or the boundary
before its endpoint. **Undo Point** removes the last point, even after finishing;
**Reset Seam** clears the path. Select and accept a supported area as above.
Turn off Connected Seam before starting to use the original two-click method.

**Check Gaps** marks and outlines uncovered base areas without changing the
sketch. Set **Gap Size** in finished inches (default 1/16); an area is reported
only when the diameter of the largest circle that fits inside it exceeds that
value. Unfinished areas and gaps at the block edge are included; applique does
not fill a base gap, and a preview seam is not yet a part. Changing the threshold
clears the marks until checked again.

For a draft block, **Circular Design** opens a temporary preview inside a design
box. Set **Design Width** and **Design Length** no larger than the block's
unscaled dimensions. Choose a circle or a semicircle (flat edge
at the bottom), diameter and colors; enter its unscaled upper-left position, drag
it, or use **Center** and **Bottom Center**. The temporary grid and automatic
seams through the arc center show the resulting quarter-circle and curved
background pieces. The curved shape must fit inside the box. **Accept Design**
stages these pieces in the tray for individual placement; **Save Changes**
persists them, including pieces still in the tray. **Cancel** adds nothing.
Existing parts and staged edits are retained. Diameter must have a half expressible to
one millionth of an inch.

Width and length may scale independently for straight-sided parts when every
transformed piece is still a supported square, rectangle, parallelogram, rhomboid, quadrilateral,
right triangle or isosceles triangle. A square may become a rectangle, parallelogram
or rhomboid.
Custom triangles retain their vertices through resizing when the transformed
vertices can be represented to a millionth of an inch. The same applies to
vertex-based rectangles, squares, parallelograms, rhomboids and quadrilaterals. A resized
quadrilateral is reclassified from its new geometry. Nonrepresentable vertices
are rejected without creating a block. Templates
containing circular shapes or curved corners require a single proportional scale factor;
ovals are not supported. Each placement's fabric group
is preserved, even if differently transformed instances require separate part
definitions.

**Export Block** saves a complete, valid selected template to a new `.qtblock`
file; existing files are never replaced. The UTF-8 JSON exchange
format uses inches and carries the name, description, dimensions, scale, seam
allowance, part definitions including the Applique setting, placements, colors,
value limits, rule mode and fabric groups; database IDs and inventory are not included. **Import Block**
accepts version 2 through 8 files or an assembled SVG of up to 5 MiB. Exports
use version 8 for trapezoids and custom quadrilaterals, version 7 for rhomboids or vertex-backed parallelograms, version 6 for
vertex-based rectangles and squares, version 5 for custom triangles, and otherwise
version 4; older releases cannot open version 8 files.
Import shows a sketch and
the dimensions, parts, colors, placements, and groups for review before
creating an independent draft. Choose a unique template name; colors must exist
in the destination's active Block Parts color list. Use Parts, Sketch and Fabric
Rules to make further changes after import.

SVG import intentionally supports a limited, fully assembled drawing: an SVG
root with explicit positive width and height, an optional matching-aspect
`viewBox`, untransformed groups, rectangles, polygons, and single closed paths
using `M`, `L`, `H`, `V`, and `Z` commands. Width and height may use inches,
cm, mm, pt, pc, or pixels; pixels and unitless viewport sizes use 96 per inch.
Basic named colors and common hex equivalents are mapped to part colors.
Supported parts must exactly tile the block and fit the existing geometric
shapes. Curves, ellipses, transforms, styles, external resources, unsupported
colors or shapes, and ambiguous viewport scaling are rejected explicitly.
SVG drawings do not encode Quilting Tools fabric relationships or color-value
rules: imported SVGs start in Legacy mode with no groups or value limits, which
must be reviewed and set manually. A converted cutting-pattern PDF may contain
separate pieces rather than an assembled block and cannot be imported as a
block without first arranging its pieces.

**Approve** checks all instances, overlaps, gaps and overflow against the block
rectangle before making the version immutable. The geometry check allows an area
tolerance for triangle-side rounding equivalent to one-half microinch of unscaled
geometry per block perimeter (at least 0.0000000001 square inches); curves are
approximations.
**New Version** copies a block and all placements into a separate draft, preserving
the original. Block selections and sort order are independent of Fabric. Deleting
a draft removes its parts and set memberships; approved versions are not deleted.

Block design never reserves or changes fabric inventory.

**Create from Template** adds an editable draft using the finished width and
length currently entered on the QuiltBlock form, along with its scale and seam
allowance. Starter layouts include Four Patch, Nine Patch, Flying Geese,
Log Cabin (Square), Log Cabin (Spiral), and Half-Square Triangle. Square retains
the original concentric layout. Spiral uses light top/left logs (values 1–4)
and dark bottom/right logs (values 7–10), with a stepped rather than straight
diagonal boundary. Its center follows the block proportions, is unrestricted
and defaults to yellow; edit
its color and optional value range in Parts. These are editable defaults and
existing saved blocks are unchanged. The generated parts and placements can be
edited before approval; colors are visual defaults. Wedding Ring is not included
because its curved arc pieces are not represented by the current geometry model.
New log cabin templates default to Distinct; the other templates default to
Grouped, with positions sharing a sketch color grouped together. These defaults
can be edited on the draft; existing saved blocks remain Legacy.

### Quilt composition and cutting plans

Open **Quilt**, enter a quilt name and optional finished length and width, and
choose **Add Quilt**. The new project is selected in **Active Quilt**; use that
field to reopen a saved quilt. Edit its name or dimensions and choose **Save
Quilt Details** to update it. Older quilts initially have blank dimensions. Choose an
approved block version, enter the required quantity and choose **Add / Update
Block**. Repeat for each block. The **Blocks in active quilt** table shows a row
for each block's part-color and inventory-color mapping; an unmapped part color
has a blank inventory color. Each row repeats the block ID, name, quantity,
scaled finished dimensions and scale. Dimensions marked `~` are rounded to the
nearest sixteenth of an inch. Use the horizontal scrollbar if needed. Select any
row to edit the block quantity or remove the block. Scale is
rounded to two decimal places for display only. A version may belong to several
quilts concurrently; later draft copies never alter their selected versions.
Block scale applies uniformly to the finished design; seam allowance remains the
entered physical allowance. Changes of scale require a new version once approved.
Updating quilt details advances its revision; existing plans remain unchanged
snapshots. Existing databases require an upgrade with a pre-upgrade backup.

Choose a used **Part Color**, then an **Inventory Color**, and choose **Map Color**;
repeat for every part color. Mappings apply to every part of that color in the
quilt, and one part color can map to multiple inventory colors. To remove a
mapping, highlight its mapped row in **Blocks in active quilt** and choose
**Remove Mapping**. With no row highlighted, the two color fields identify the
mapping instead. Removal affects that color pair throughout the quilt.
Both color lists offer **Add Item**. Part colors are shared with **Block Parts**;
add or select the color on a block part before approving that block. Adding an
inventory color does not create a fabric piece; planning requires matching
available fabric in the Fabric working selection. The original nine part colors
render in their named colors; other names appear neutral in sketches and reports.
When importing a block template containing a custom part color, add that color
to the Block Parts dropdown on the receiving database first.

Select the quilt in **Active Quilt**, then choose **Sketch Quilt** to open its
numbered quilt-layout plans, separate from cutting plans. The layout window
identifies the quilt by name and ID. Created dates display local time to the minute.
The saved quilt dimensions prefill the target width and length; enter or change
them for a particular plan as needed, and choose **Generate Layouts**. The
search uses every saved block quantity, allows 90-degree rotation, and saves up
to ten gap-free, non-overlapping layouts fitting the target exactly. It is
bounded to three seconds and 180 block copies; when stopped early, the message
does not imply that no solution exists. **New Blank Plan** opens an empty quilt
for manual placement even when no exact fit exists; all current block copies
start in the tray. Drafts also support up to 180 block copies.
The list shows each saved plan's block count and flags older quilt revisions.
Saved plans are snapshots: a three-block plan stays at three blocks even if the
active quilt now has twelve. Opening an outdated plan offers **Yes** to create a
new blank plan using the current blocks, **No** to edit the historical plan, or
**Cancel** to return to the list. Existing arrangements are never silently replaced.
Highlight one or more plans and choose **Delete Selected Plan** to permanently remove them
after confirmation; the quilt, blocks and other plans are unchanged.
Highlight one numbered row and choose **Sketch Selected** or **Edit Layout** to
open the interactive editor with its block list, unplaced-block tray and
**Return to Tray** button. To compare saved arrangements without editing,
highlight one or more rows (Ctrl or Shift for multiple) and choose
**Compare Selected (read-only)**. Each preview identifies its quilt, plan and
saved block count. In the previews and editor, each block type has a plan-local
number shared by all its copies; the legend identifies each number by name,
including types still in the tray. Tray labels show type / instance, while the
editor's block list identifies each individual instance. Drag an unplaced block
from the editor's tray or rearrange a placed block on the quilt; nearby seams
and quilt edges snap together. Drops outside the quilt or overlapping other
blocks are rejected.
Select a block and choose **Return to Tray** to remove it from the quilt.
Alternatively enter X and Y in inches (decimal or fraction), choose a rotation
from 0 to 315 degrees in 45-degree increments, and **Apply Position**. X and Y
refer to the upper-left of the rotated block's bounding box. Applying only a
rotation to an unplaced block keeps it in the tray.
**Save Draft** saves the edits even if the status reports gaps, overlaps or
blocks outside the target. Plans retain their block and quilt-revision snapshots;
the list marks older revisions after the quilt changes. Neither layout generation
nor editing reserves or changes fabric. Layouts are visual guides, not cutting
patterns.

**Cutting Plans**, next to the saved cutting-plan selector on the Quilt screen,
lists plans for the active quilt with their plan number, quilt revision, revision
status and creation time. Highlight one and choose **View Selected Plan** to show
its cutting results. Highlight one or more (Ctrl or Shift for multiple) and choose
**Delete Selected Records** to permanently remove those cutting plans after
confirmation. Deleting the displayed plan clears its results; unselected plans,
layout plans, quilts and inventory remain unchanged.

Choose a block already added to the quilt and open **Eligible Fabrics**. For
Grouped or Distinct rules, choose a named group or an ungrouped position, highlight
pieces and choose **Assign Fabric**. A group assignment applies to every position
in the group; pieces can be different inventory rectangles with the same fabric
name. Legacy rules instead assign pieces to each part. Use **Remove Assignment**
and **Save Selection and Return** to save changes. Assignments restrict rather
than replace color mappings. Unassigned positions may use any otherwise matching
piece. Eligible Fabrics uses the current Fabric working selection and
also shows previously assigned pieces outside that selection. Planning checks
the working selection, availability, color mapping, value range, and fit;
assignments do not reserve fabric. **Plan Quilt**
aggregates all selected blocks' parts and packs their cut-outline bounding
rectangles into Available fabric in the Fabric Inventory working list. Legacy blocks
prefer an already used source with space, then a fitting leftover region and smaller
source area. For Distinct and Grouped blocks, the planner works from larger cut
bounding areas to smaller ones and chooses the smallest qualifying source area.
Pieces with the same fabric name count as the same fabric, even if they are
separate inventory rectangles. A sharing group must be satisfiable by that name
for every position, including each part's assignments, mapped color and value range.
Each group is allocated together when its largest position is encountered.
If Distinct runs out of unused qualifying names but reuse can complete the current
position or group, choose whether to clear that block copy's used-name markers and
continue with the existing choices, or cancel. If no qualifying fabric can fit,
planning cancels with a shortage message identifying the affected part or group,
cut sizes, restrictions, and selected available pieces matching the mapped colors.
The remaining rectangles shown are from the planning attempt, not inventory
consumption; matching colors do not guarantee eligibility. In either case cancellation saves no
partial plan for the new rules. Retry choices stay in memory, do not reserve
inventory, and are discarded on cancellation or exit. The app does not hold a
database write transaction while prompting; it checks the inputs again before
saving and asks for replanning if they changed. Legacy blocks continue to report
shortages in saved partial plans. Parts can rotate 90 degrees;
the plan records source orientation, assembly rotation, mirrored instances, grain
and print descriptions for operator review. Many parts can share one source.

Packing is a deterministic heuristic, not a proof of minimum fabric consumption.
It does not interlock triangles or curves; each outline gets its own rectangular
bounding space. Plans support at most 10,000 required part instances and explicitly
report quantities left unfilled because no mapped color or fitting source was found.
It is possible another layout could fit where this search reports shortages.

Plans retain their quilt composition, color mapping and fabric revision snapshots.
The lower **Cutting plan results** area displays the selected saved plan, not
the list of blocks; it is empty until a plan is created or selected.
They can be reopened and printed as an HTML cutting report with source diagrams.
Choose **Entire Quilt** to combine equivalent parts across blocks, or **By Block**
to group parts by block type and quantity. Both show required counts, source
fabric allocations and shortages, finished dimensions and the fabric rectangle needed (with seam allowance)
for each part;
the detailed source allocations and diagrams remain in the report.
Diagrams and cutting outlines are visual guides, not actual-size templates.
Plans are **informational only**: they neither reserve nor consume fabric. Save
quantity/mapping changes before planning, and regenerate after inventory changes.

### Standardized dropdowns

Fabric Name, Color, Fabric Pattern and Storage Location use database-backed,
read-only selection lists. Their order is **default first, Add Item second,
then the remaining values alphabetically**, ignoring case. With no active default,
Add Item comes first, followed by the active values alphabetically. Initially the default
is blank. Choose **Add Item** to enter a value without leaving the fabric form;
the window opens below and to the right of the field when space permits.
Cancel leaves the previous value intact. Names differing only in ASCII letter
case or surrounding whitespace reuse the existing spelling rather than creating
duplicates. With no default, the control displays **Choose \<FieldName\>** as a
placeholder; it is never saved as a value. Fabric Name is required, while Color,
Fabric Pattern and Storage Location save as NULL when left blank.

When adding an item, choose whether to set it as a default. If another default
exists for the same key, choose whether to clear the others, keep them (with a
warning), or cancel. Clearing the other defaults and saving the item are atomic.
The same choice is available when setting a default in DropDown maintenance.

Open **DropDown** from the navigation bar and choose a supported table or screen,
then its **Field Name**. **Show Everything** is selected on navigation and shows all
dropdown rows, including inactive items; Field Name is disabled in this view.
You can update or delete a highlighted row there, but adding requires a specific
table and field. Enter a **List Item**
and choose **Set Default** or **Clear Default**, and **Set Use** or **Clear Use**
(initially **Clear Default** and **Set Use**),
then choose **Add**. Highlight a row to **Update** or **Delete** it; on update,
each flag may be left unchanged with **Ignore for Update**. Blank List Item on update
leaves its value unchanged. Delete requires confirmation and removes the item from
saved dropdown selection sets, not existing fabric records. Saving fabric registers
its values and can recreate a deleted choice. Data-derived menus, such as saved
quilts, approved blocks and inventory colors, are not maintained here.

Values are stored per key, and inactive items remain visible for maintenance but
are excluded from fabric selection lists. A list can have no default. If multiple
items are marked default, a warning appears on Add or Update; the first active
default encountered is used and the others are ignored until corrected. The next
cleared/new form uses that default (or **Choose \<FieldName\>** if none); existing
records are not changed. Protected system lists cannot be added to, deleted or have
their values or Use flags changed. Changing their default requires confirmation
because it may affect internal program operations or assumptions; the UserModified
indicator is read-only. Def and Use are five-character columns. Navigating away from
Fabric discards unsaved form values after confirmation.
Grain Direction, Print Direction and Status get their defaults from the same
`Dropdown` table, but keep their defined choices: arbitrary directions or stock
statuses cannot be added.

### Working lists

The shared toolbar order is **Select Highlighted, Filter, Set Selection,
Reset Selection, Sort, Refresh**. Screens may also have screen-specific actions
after the standard controls.

**Select Highlighted** restricts the current working list to its highlighted
rows. It requires at least one highlight and does not change inventory.
**Filter** adds case-insensitive text-contains criteria, inclusive minimum and maximum
width/length, inclusive After/Before Date Modified bounds and an optional status. Date
bounds use `mm/dd/yyyy` at 00:01 in the computer's local time; equality is included.
Date Modified reflects any saved inventory change, not only fabric use.
Color uses the inventory color dropdown.
Text such as `%` is matched literally. Size filtering respects the recorded orientation.

**Set Selection** saves all records in the current working list, not just
highlighted rows. Saved sets are database-backed snapshots of record IDs.
Applying a saved set clears other filters and highlight restrictions. Subsequent
edits or retirement do not change its membership; new inventory is not added
automatically. Deleting a set never deletes fabric.

**Sort** supports multiple distinct columns with ascending/descending order.
ID is appended if absent to make ties deterministic. Numbers sort numerically,
not by their formatted text. The sort is saved in SQLite. Current filters and
transient highlights reset on application startup to the Available view;
use a named set to retain a working group.

Immediately above each record list, a heading starts with the current working
record count, followed by its active sort and any restrictions. That count is
not the number of highlighted rows. Numeric values **and their column headings**
are right-aligned; all other values and headings are left-aligned. Internal
descriptive names such as `UsableWidth` appear as `Usable Width` in labels.
Press F1 in an editable field for help. Tab and Shift+Tab move between controls
and lists, skipping headings; Tab in a multiline entry moves focus rather than
inserting a tab character.

The **DropDown** choices, **HelpText** catalog and read-only **History** list use
the selection, filtering, named-set and multi-column sort workflow. Dropdown
sets are scoped to the currently selected Table Name and Field Name; History sets
are scoped to the currently selected piece. Show Everything has its own selection
sets and saved sort; its default order is Table Name ascending, Def descending,
Field Name ascending, List Item ascending, then ID ascending. Dropdown filters search List Item or select
default/non-default rows. HelpText filters search each text/key column. History
filters match action, timestamp or saved Before/After values. Quilt Backs source
and generated-plan controls operate independently.
Each list's sort is
saved independently; HelpText no longer relies on heading-click sorting. Applying
a saved set clears that list's other restrictions, and Reset Selection restores
all rows in the current scope.

### Backup and restore

The controls are on the **Setup** page, not the fabric form.
**Backup Database** uses SQLite's consistent backup API, checks the resulting
database, and publishes it only when complete. Unsaved form edits are not
included. Choose a **new filename**: existing files are never overwritten.
Keep backups on a separate device as appropriate.

**Restore Database** validates a selected backup and creates a separate
database at a new filename. It neither replaces nor switches the open database.
Close the application, then use the displayed `--database` command to open the
restored copy. The original, backup and restored copy retain their IDs,
relationships, history and automatic-ID counters.
Version 0.1 backups can also be restored to a new file, then upgraded when opened.

Keep the live SQLite database on a local disk, not a network share or actively
synchronized folder. The application is intended for local desktop use, not
high-concurrency or authenticated multi-user operation. History is an inventory
change record, not a security audit. Backup publication requires filesystem
support for hard links and reports a failure if that is unavailable; an existing
destination is never replaced.

### Validation and errors

Every editable field uses a declared Tk variable. The shared form checks the
field, widget and variable registries at creation and again before loading or
reading values. Missing, extra or disconnected fields stop the operation.
Validation also runs at the database boundary; key inventory invariants have
SQLite constraints.

`ErrorText` stores database-generated `ErrorTextID` numbers, stable internal
message keys, descriptions explaining when/why each message occurs, message
templates and resolution suggestions. Displayed validation messages include the
spaced field name, reason, suggestion when applicable, and Error ID.
Database/file failures are reported, not converted into successful operations.
Startup cannot rely on an error catalog in an unreadable database, so its
failure dialog reports the path and underlying reason directly. Unexpected
Tkinter callback failures display an error and write a traceback to stderr.

## Structure and next milestones

`QuiltingTools.py` is the entry point. `quilting/model.py` owns shared field
definitions and exact measurements; `quilting/database.py` owns persistence,
history, selections and backup/restore; `quilting/helptext.py` defines the default
help catalog; `quilting/ui.py` owns screen behavior and shared form/list controls.
`quilting/errors.py` defines error-reference fields and default causes/fixes.
All persistent application information is in
SQLite; the source code defines supported validation rules and schema.

The integrated roadmap remains:

1. **Fabric Inventory and shared utilities**: implemented in this milestone.
2. **Quilt Backs**: the first-release rectangular strip planner and operator-confirmed
   inventory adjustment are implemented. Automatic general-purpose waste optimization
   and reservation workflows remain future work.
3. **Blocks & Quilts**: versioned block/part definitions, validated sketches,
   quilt quantities, explicit color mapping and informational cutting plans are
   implemented. Construction methods and automatic assembly remain future work.

Reservations, unrestricted geometry editing, metric measurements and exact waste
optimization are **not** implemented yet. Future block/layout calculation should stay separate
from the UI and inventory persistence. Do not copy filament-specific stock
calculations into quilting.

## Development

For implementation tasks, commit and merge completed changes unless the request
specifically says not to commit or merge.
Increment the final component of the application version in `quilting/__init__.py`
with each commit, preserving the two-digit version format.

Install dependencies from `requirements.txt` into the active environment before testing.

### Schema migrations

Keep fresh-database creation separate from upgrade migrations. For future schema
versions, isolate each version-to-version migration from legacy upgrade logic
rather than extending a shared chain of version-specific conditions. When schemas
below version 16 are no longer in scope, raise the minimum upgrade version and
remove those legacy migrations and their fixtures/tests without changing newer
migrations.

```sh
python -m unittest discover -v
# Linux, including actual Tkinter screen tests:
xvfb-run -a python -m unittest discover -v
```

GUI tests require a display and are explicitly skipped without one. They exercise
field bindings and round-trips, list alignment and button order, selection,
filtering, saved sets, numeric sorting, unsaved edits, duplication from a highlighted
record, compact left-aligned entries, dropdown defaults, minute-level timestamps,
retirement, navigation alignment and cleanup, nested modal help, complete
control-help bindings, live help edits, independent HelpText sorting, error-message
maintenance/list operations and escaped, ordered print-report snapshots.
Database tests cover validation, exact dimensions, stale updates, transaction
rollback, history, persistence, error messages, dropdown normalization,
backed-up upgrades/rollback, HelpText validation and preservation, error-reference
CRUD/conflicts, literal searches, isolated selection sets, and backup/restore.
Block/quilt tests cover immutable approval, independent draft copies, seam offsets,
layout gaps/overlaps, rollback, multi-part source packing, saved shortages and
non-consuming GUI/printing workflows.
