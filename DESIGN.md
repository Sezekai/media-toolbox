# Design guideline

> **Copy for Media Toolbox.** The suite's design from Sezekai/app-standards, with this app's own changes:
> - **Since 2.13 the look is "Dot matrix with group colours":** black with a dot grid, Doto headings, Figtree text, pill-shaped controls, tabs at the top instead of the rail, the running job in a pill in the top bar instead of the status bar, and a colour for each group of tools. The sections from "Default look" to "The running job" describe it.
> - **Since 2.14:** one row of tabs (with More and keyboard access), tool screens without a title (the name shows on the first visit), one white button per screen, control edges you can see, and settings in sections that fold.
> - The Duplicate videos screen keeps three columns and its copy cards; only colours and the Best copy tag follow this file.
> - Saved themes: "Media Toolbox 2.12" (the look before 2.13) and "Media Toolbox classic" (version 1's look).

Version 1 (November 2026). How every new app looks. Its partner, STANDARDS.md, covers how the app behaves (files, data, progress rules, keyboard, settings). Each topic lives in only one of the two files; if anything ever seems to disagree, **STANDARDS.md wins**.

These rules are for **new apps**, and for existing apps only when the owner decides to bring one in line. Waifu2x Batch is the closest existing example and has working code for most of this page (the Appearance screen, theme engine, status bar and views), but it keeps its own design.

## Mode and scene

**Operate.** One person on their own Windows PC (a 27" 1440p monitor, sometimes the 15" 1080p laptop screen) works through folders of images, videos and files.

- **The screen is mostly the work:** lists, images, results.
- **Controls** stay small, aligned and in the same place in every app.
- **The look** is dark, compact, flat and calm. Colour is used for meaning, not decoration.

## Default look

Since 2.13 the look is "Dot matrix with group colours", picked from twelve options on a mock-up page.

| Part | Default |
| --- | --- |
| Background | Dot matrix: black with a faint dot every 16 px |
| Accent | White (`#f2f2f2`): the main button, focus rings, and anything outside the tool groups |
| Group colours | Videos `#ff9f4a`, Pictures `#7fd3ff`, Folders `#a6f070`, Downloads `#ff8fc7` (see Groups) |
| Font | Figtree, 13 px; headings in Doto |
| Corners | Pill: 14 px on controls (so 28 px controls are fully round), 16 px on panels |
| Density | Compact: 28 px controls, 23 px rows |
| Buttons | Flat |

Background, accent, font, corners and density can be changed on the Look screen and saved as a theme; the
look before 2.13 is saved there as "Media Toolbox 2.12". The tab bar, the group colours, Doto headings and the
dot grid belong to the app and stay whatever the theme.

## Colour tokens

Every colour on screen comes from one of these tokens or from the group colours. Nothing else is hard-coded,
except the black labels drawn over images.

| Token | Job | Dot matrix |
| --- | --- | --- |
| `ground` | Window background (the dot grid is drawn on it) | `#000000` |
| `rail` | Top bar and tabs | `#000000` |
| `panel` | Panels, Home tiles, the job pill, drawers | `#0b0b0b` |
| `raised` | Buttons, chips | `#161616` |
| `raised2` | Hover, selected segment, unlit progress dots | `#242424` |
| `field` | Text boxes, lists, tables | `#060606` |
| `line` | Borders and dividers | `#232323` |
| `line2` | Stronger borders, tick-box edges | `#454545` |
| `text` | Main text | `#f2f2f2` |
| `sec` | Secondary text, labels | `#ababab` |
| `faint` | Hints, placeholders, metadata, column headers | `#8a8a8a` |
| `stage` | Behind images and videos | `#000000` |
| `ok` / `warn` / `danger` | Success, warning, danger | `#52d39a` / `#f2b64c` / `#f0616d` |
| accent stops | 1 to 4 colours and an angle | `#f2f2f2` |

Derived values:

- **Text on the accent (`on-acc`):** dark (`#0b0c0f`) or white, whichever reads better on every stop.
- **Tints:** for selection and ticks, the group's colour (or the accent) is mixed into the surface, about 16%.
- **Dot grid:** `text` mixed 11% into `ground` (16% on light grounds).
- **Contrast:** text, secondary text and faint text stay at 4.5:1 or above on `panel`.
- **Edges:** `edge` (fields, text areas) is `line2` moved towards `text` until it stands 3:1 against `panel`,
  `field`, `raised` and `ground`; `edge-tick` (tick boxes, radio buttons) the same at 3.4:1; `edge-button`
  (default buttons, segmented controls) at about 2.1:1; `edge-quiet` (ghost buttons) from `line` at 1.6:1. In
  Dot matrix these come to about `#707070`, `#7a7a7a`, `#5a5a5a` and `#3f3f3f`.
- **Text on a group colour (`on-group`):** `#111111`, for the open group's pill and tags filled with a group
  colour.

### The accent is only for

- the main button (white, dark text; one per toolbar),
- focus rings,
- ticks, selection and progress on screens outside the groups (Home, Look, Settings).

### Groups

Every tool belongs to one of four groups (`tool_groups.py`), and everything belonging to a group wears its
colour:

| Group | Colour | Tools |
| --- | --- | --- |
| Videos | `#ff9f4a` | Silent videos, GIF maker, Video thumbnails, Make stills, Duplicate videos, Compare videos |
| Pictures | `#7fd3ff` | Compare images, Duplicate images, Match colours, Crop borders, Eraser, WebP to JPG |
| Folders | `#a6f070` | Zip subfolders, Copy folder structure |
| Downloads | `#ff8fc7` | Downloads |

- **Outside a tool:** the group's tab (filled with the colour when open), its tools' icons in the second row,
  its heading and tiles on Home.
- **Inside a tool:** ticks, ticked and selected rows, the selected item's outline, tags (Best copy, Best
  picture), sliders, progress bars and a comparison's chosen copy.
- **The running job:** its dot and progress dots take the colour of the tool that started it.
- **On light grounds** group colours used as text are deepened so they stay readable.
- They never mean state; `ok`, `warn` and `danger` keep that job.

### State colours

- `ok`: done.
- `warn`: needs attention (a stall, running on the CPU, a missing drive).
- `danger`: failed, and actions that delete.

They are never used for anything else.

## Type

- **Text:** Figtree. Weights 400 for text, 600 for buttons, labels and tool names. 13 px text, and the
  smallest text anywhere (captions, notes, small labels, column headers) is one size under it but never under
  13 px. The text size goes from 12 to 18 and moves everything together: fixed-width fields, columns and labels
  grow with it, so nothing is cut off at any size.
- **Headings: Doto,** the dot-matrix face, in lower case like a readout: a screen's name (38 px), Home's group
  headings (22 px, in the group's colour) and "media toolbox" in the top bar (19 px).
- **Group names on the tabs:** Unbounded, 12 px.
- **Small labels:** Geist Mono in capitals with a little tracking: the job pill, column headers, counts.
- **Monospace** (JetBrains Mono) only in the log, in paths meant to be copied, and in hex colour fields.
- **Tabular (even-width) numbers** wherever digits line up: sizes, times, counts, percentages.
- **Bundled fonts:** all under the SIL Open Font License. Doto (Black), Unbounded (SemiBold) and Geist Mono
  (Medium) are bundled as single faces for the jobs above and aren't offered as the interface font.
  - Inter, Geist, Manrope, Figtree, Onest, Rubik, Lexend, IBM Plex Sans, Atkinson Hyperlegible Next, Ubuntu, Plus Jakarta Sans
  - DM Sans, Work Sans, Public Sans, Nunito Sans, Sora, Space Grotesk, Outfit, Red Hat Text, Albert Sans, JetBrains Mono

## Sizes

- **Control height (`--ch`):** every button, text box, drop-down and segmented control (28 px compact).
- **Row height (`--rh`):** list rows are 23 px, so a full window shows as many files as possible.
- **Gaps:** 8 px between controls and between panels, 10 px inside panels, 24 px around the page.
- **Labels:** field labels in toolbars share one 88 px column (wider with bigger text), so fields line up from
  row to row.
- **Corners:** `--rc` on controls, `--rp` on panels. Tick boxes are round when controls are pills. Text in a
  pill-shaped field starts clear of the curve.
- **No shadows,** except on things that float: dialogs, pop-ups, toasts and a comparison seam's grip.

## Layout

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ media toolbox   ( ● SILENT VIDEOS 3/12  clip_022.mp4  ●●●●●○○○  38%  0:02 ELAPSED  0:39 LEFT ) ◼  ◐ ✱ ≡ ⌨  ─ ▢ ✕ │ top bar, 40 px
│ (⌂) (● Videos) (● Pictures) (● Folders) (● Downloads) │ ◇ Silent videos  ◇ GIF maker  ◇ …  (More ▾) │ navigation, 44 px
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ ┌ toolbar panel, the whole width ──────────────────────────────────────────────────────┐ │
│ │ Label  [ field ……………… ] [Browse] ☐ option                                  [Main]     │ │
│ │ Label  [ field ] ☐ option                                                            │ │
│ └──────────────────────────────────────────────────────────────────────────────────────┘ │
│ ┌ work area: list, table or image, takes all the height ──────────────────────────────┐ │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

### Top bar (40 px), no menu bar

- **No menu:** anything an app needs from one lives in the app itself: a tab, a button, or a shortcut listed in
  the keyboard shortcuts popup (K).
- **Left:** "media toolbox" in Doto.
- **The job pill** (see The running job) in the middle of the bar, with Pause and Stop beside it while a job
  runs, the job's next step after it finishes and the GPU chip. It stays centred on the window, dropping detail
  to fit; only when the bar is too narrow for that does it move over. Its outline is drawn on the half pixel so
  it stays whole at 125% and 150% display scaling.
- **Update button** when there's one, at the right before the actions.
- **Actions:** round icon buttons for Look, Settings, Log and Keys, centred on the same line as the window
  buttons (which fill the bar's 40 px height).
- **Window buttons:** minimise, maximise and close, flush to the corner, following the theme. Every empty part
  of the bar drags the window and double-click maximises it. Windows keeps snapping, snap layouts, the shadow
  and resizing from every edge (Media Toolbox's `shell.py` answers `WM_NCCALCSIZE` and `WM_NCHITTEST` for this).
  A maximised window never covers the taskbar.
- **Safe mode** keeps Windows' own title bar; the top bar stays, without the window buttons.
- **Full screen** keeps the top bar (the job stays in sight) and hides the window buttons.

### Navigation: one row, 44 px

- **Left:** Home (its icon alone, in a 30 px round button), then Videos, Pictures, Folders and Downloads as
  30 px pills: the group's dot and its name in Unbounded (no counts). The open group's pill is filled with its
  colour, with dark text (`on-group`).
- **After a divider:** the open group's tools, each with its icon in the group's colour and its name; the open
  tool is in `text`, semibold, underlined 2 px in the colour. On Home the row says RECENT and lists the tools
  used last ("Tools you use show here" until there are some); on Look and Settings, those two.
- **More ▾:** the tools that don't fit go in a menu at the end; the open tool always stays on the row.
- **Clicking a group** opens its page: its tools as tiles, like Home.
- A small dot in the group's colour marks a tool that needs attention (for example when its engine isn't
  installed), on its tab, its group's pill, and More when it's inside.
- **Keyboard:** Tab reaches every pill and tab, with a 2 px `text` ring; Left and Right move along the row;
  Space or Enter opens. Anywhere, even while typing: Ctrl+0 Home, Ctrl+1 to Ctrl+4 the groups (as clicking
  their pills), Ctrl+Tab and Ctrl+Shift+Tab the next and previous tool in the group.
- **M hides the row** for more room, and M brings it back. The choice is remembered. H hides it along with the
  screen's toolbars and side panels.

### The rest of the window

- **Header:** a tool's name is said once, by its tab. Tool screens have no title: the toolbar panel spans the
  whole width and the work area gets the height. Home, the group pages, Look and Settings keep their name in
  Doto, lower case, with what the screen does beside it on one line.
- **First visit:** while a tool has nothing in it, its empty state introduces it: the tool's icon in the
  group's colour (30 px), its name in Doto at three times the text size (smaller in a narrow panel, never cut),
  what it does in `text+2` `secondary`, centred, up to 480 px wide, then the one sentence on what to do and the
  button that does it, as the screen's white button. Once something is added, the empty state is back to its
  faint icon and sentence.
- **Toolbar panel:** the whole width, under the navigation.
  - Row one is the main input and the main action.
  - Row two holds the settings for that action.
  - A setting for one step sits beside that step, not in the toolbar (Silent videos' "Move to" is beside Move,
    over the results).
  - Rows wrap on narrow windows and never scroll sideways: a label stays with the control after it, Browse
    stays with its path box, and a divider never starts or ends a line.
- **Option sections** (Settings, the Downloads options): settings come in sections that fold. A section's
  header is a 38 px row with a hairline over it: an arrow (down when open), its name in semibold and, while
  it's folded, a line in `secondary` saying what's set in it ("From a browser · Firefox, its usual profile"),
  starting in the column where the settings' controls start. Tab reaches a header; Space or Enter folds it.
  Which are open is remembered. The Downloads options open with "What and where" only, and "Open all" (or "Fold
  all") sits beside the panel's name.
- **Setting rows:** inside a section, one row per setting with a hairline between rows (no card per setting):
  its name and a short note in a column on the left (about 42% of the row, 160 to 340 px) and its controls
  right beside that column, so each control sits next to what it's for and the spare width is at the end. The
  column is the same on every row, so controls line up. A text box grows up to 520 px; buttons, switches and
  tick boxes keep their size and wrap. When the row is too narrow for the name on one line beside the controls,
  the controls go under the text, and the panel can't be made narrower than its widest control. Long names
  wrap; nothing is cut off.
- **Work area:** fills the remaining height. A summary line with the filters, views and list buttons sits on top.
- **Side panels:** when a screen needs a list and a detail view, the list is a panel on the left (default 292 px).
- **Folder tree** (default 230 px): when an app works on several folders, they're listed in a tree on the left of the work area:
  - "All folders" first, then each folder with its subfolders and counts.
  - Clicking a folder filters to it and everything under it.
  - × on a folder takes it off the list.
- **Resizable and remembered:** side panels, the folder tree and table columns can be dragged wider or narrower, and come back at that size next time. Each has a sensible minimum, so nothing collapses to nothing.
- **Log drawer (220 px):** slides up over the bottom of the screen, with Copy, Clear and Close.
- **Fitting: no sideways scrolling and nothing cut off, anywhere.**
  - Tables: the first text column takes the spare width and cuts long text with "…". When the table gets
    narrower than its columns, they shrink in proportion down to the width of their heading, then the
    right-most columns step out until there's room again (their values are in the item's details). Lists cut
    long names with "…" instead of scrolling.
  - Rows of buttons under lists wrap onto another line (the right-hand group stays on the right), and panels
    can't be dragged narrower than what's in them.
  - A panel's contents scroll up and down only when the panel is shorter than what they need at the least
    (lists shrink first). A screen scrolls up and down as a whole only when the window is too short for its
    minimum (a small window with big text); otherwise it fills the window exactly.
  - Look's settings are one column of cards that scrolls as a whole.
- **Minimum window:** 1100 × 680. Every screen is checked at 1100, 1280, 1440 and 1920 wide, at 100% and 125%
  display scaling, at text sizes 13 and 18, empty and with a list loaded, for anything cut off, squeezed,
  hanging outside its panel or scrolling sideways.

### Home

- "toolbox" in Doto, then a section per group: its dot, its heading in Doto in the group's colour ("video
  tools", "picture tools", "folder tools", "downloads") and how many tools, over tiles three to a row.
- **A tile:** the tool's icon dark on a rounded square of the group's colour, its name, and what it does in two
  lines at most. The tile's border takes the group's colour on hover and focus. Click, or Tab to it and press
  Enter, to open the tool.
- Folder tools and downloads share the last row, lined up with the columns above.
- Nothing else: no running job box (the pill shows it) and no reminders.

## The running job

What it must show is in STANDARDS.md ("Progress you can trust"). How it looks, as a pill in the top bar:

- **The dot and progress dots** in the colour of the tool that started the job; the lit head dot is white.
- **Then, in Geist Mono capitals:** the job's short name and count ("SILENT VIDEOS 23/60"), what it's working
  on in `faint` (this part shortens first when room runs out), the 16 progress dots, the %, the time elapsed
  and the time left.
- **When it stalls,** the dot turns `warn` and the detail says how long nothing has moved. Paused jobs show a
  grey dot and "PAUSED".
- **Unknown size:** three lit dots run along the row instead.
- **When idle:** "NOTHING RUNNING", or the last result ("FINISHED  6 made  ●●●●  100%  TOOK 2:04"); a failure
  has a `danger` dot and says the log has the details.
- **Clicking the pill** opens the tool that runs the job; L opens the log. The tooltip has everything in full.
- **Beside it:** Pause and Stop while a job runs, the job's next step after it finishes, and the GPU chip ("RTX
  3060 Laptop GPU · 87% · 3.1 / 6.0 GB", or "On the CPU (slow)" in `warn`).

## Components

### Buttons and controls

- **Buttons:**
  - **Primary (the white button):** gradient, `on-acc` text, weight 600. **One per screen, and it's the next
    step.** It moves as the work moves on: with no folder, the empty state's Add folder is white and the main
    action is greyed out; with files found, the action on them is white (Move, Keep, Save all, Recycle ticked)
    and the search before it becomes a default button ("Scan again", "Find again"). A screen where the next
    step is a danger (Recycle ticked) shows it as the solid danger button instead.
  - **Default:** `raised` with an `edge-button` border (about 2:1 against the panel).
  - **Ghost (quiet):** no fill, a faint `edge-quiet` border, text between `text` and `sec`.
  - **Danger-ghost:** `danger` text with a soft danger border, for things like Reset.
  - **Danger:** solid, inside a confirmation dialog, or as a screen's next step when that step removes files.
  - With the Glow button style turned on in Appearance (off by default), the primary and active buttons get a soft glow along their bottom edge in the accent. Nothing else changes.
- **Drop-downs:** the native `<select>` (or the platform's own combo box) with a 14 px chevron.
- **Edges you can see:** text boxes, drop-downs, spin boxes and text areas have an `edge` border and tick boxes
  and radio buttons an `edge-tick` ring, worked out from the theme so they stand at least 3:1 against the panel,
  field and ground (WCAG 1.4.11). Hover brightens an edge; keyboard focus draws a 2 px ring.
- **Checkboxes, radio buttons and sliders:** native, coloured with the accent (`accent-color`).
- **Segmented control:** a `field`-coloured track with 2 px padding. The chosen segment is `raised2`. Counts sit in `faint` after the label ("Not done 8").
- **Pills:** 24 px, round, for filters in side panels and for the title bar's status.
- **Tags:** 20 px round labels for status (`ok`, `warn`, an accent tint) and for categories (category colour).

### Views of a collection: List, Grid, Gallery

A segmented control in the work area's summary line switches between them, with a Sort drop-down, a direction button and a size slider beside it.

- **List:** a table.
  - A sticky header in `panel` at 12 px / 600 / `sec`, with a checkbox column first.
  - Every column header sorts; click again to reverse. A small accent triangle marks the sorted column.
  - Thumbnails are 18–160 px, set with the slider or Ctrl + mouse wheel; rows grow with them.
  - An option shows a larger preview when hovering a thumbnail or file name.
- **Grid:** cards.
  - A thumbnail on `stage`, contained and never cropped, then name, sizes, settings and status.
  - 110–480 px wide, with the same slider and Ctrl + wheel. The tick box sits on the thumbnail's corner.
- **Gallery:** one image, **with nothing drawn over it**.
  - A 300 px side panel on the right holds everything else: name and position ("5 of 17"), the tick, file details, settings, actions, zoom, previous / next, then the keys.
  - Zoom keeps the centre of the view still, not the mouse position.
  - H hides the panels (side panel included), leaving just the image; F is full screen.
  - Double-click in List or Grid opens the Gallery.

### Selecting, ticking and own settings

- **Selecting and ticking:**
  - A click selects an item (a tint of the group's colour; its details and settings show). The outline is
    drawn only while the list has the keyboard's focus, so you can see where the arrow keys are.
  - Ctrl+click or its tick box ticks it for the action. Shift with either ticks the range from the last ticked item.
  - An option ("When you click an item") switches to click-to-tick. Ctrl+A ticks everything shown.
  - Ticked rows get a faint accent tint; the row being worked on gets the selection tint.
- **Settings per item** (when relevant): a selection bar above the list (accent-tinted, one line) edits the settings of the ticked items, or the selected one when nothing is ticked.
  - A setting that differs between them shows "Mixed".
  - **Defaults faint, own settings bright:** in the columns that show settings (GIF maker's Timeframe and GIF),
    a value an item takes from the toolbar's defaults is `faint`; a value of its own is `text`.
  - **Use the defaults** clears them. The toolbar's settings are the defaults for everything else.

### Cards, actions and messages

- **Cards** (versions, themes, results): flat. `raised`, with a 1 px `line` border that becomes the accent when chosen. Small actions appear on hover.
- **Destructive actions:** the button is `danger` or danger-ghost. It always opens a confirmation dialog first (what happens is in STANDARDS.md, "Files on disk").
- **Diagnosis results:** a list of findings, each with:
  - an icon in `ok` / `warn` / `danger` / accent (info);
  - a bold one-line title;
  - the evidence in `sec`;
  - a **Fix:** line.

  One button applies the fix when the app can do it (Repair …). A report can be copied or opened.
- **Banners:** one line with an icon, a bold lead, a sentence and one button. Tinted from the accent (6% fill, 26% border), never brown or yellow. Use them for "needs setting up first" states.
- **Empty states:** a 28 px faint icon, one sentence on what goes here, and the button that fills it. On a
  tool's first visit the tool's introduction takes the icon's place (see "First visit").
- **Dialogs:** in-app only (no Windows pop-ups). A title, a sentence, an optional input, and actions on the right. Enter confirms; Esc cancels. File and folder pickers stay native.
- **Toasts:** bottom right, 4–7 s, with an icon in `ok` / `danger` / accent. Used for "done" and short errors. Long errors go to the log.
- **Pop-ups** (view options, menus): `panel` with a `line2` border and a soft shadow; closed by clicking outside or Esc.

### Keyboard shortcuts popup

Every app shows its keys in a popup, not on a screen of their own, so they can be read without leaving the work.

- **Opening:** K on any screen, or the keyboard button in the top bar. It opens over whatever screen is showing.
- **Closing:** K again, Esc, or a click anywhere outside the popup. Closing leaves the screen exactly as it was.
- **Look:** a `panel` card with the dialog's corners and shadow over a dim scrim, titled "Keyboard shortcuts", with "K or Esc closes" in the caption style beside the title. Keys are shown as keycaps (mono font, `raised` fill, `line2` border, 4 px corners) with what they do beside them, grouped under small headings (Anywhere, then each kind of view, then Dialogs, then keys for this screen if it has its own).
- **Always fits the window:** it never runs past the window's edges. When the keys don't fit in one column, they flow into more columns (each about 340 px wide) before anything scrolls; a group's heading stays with its first key. Only when the window is too narrow for enough columns does the popup scroll, and then only up and down.
- **Resizing** the window while it's open reflows the columns.
- While it's open, other single-letter keys do nothing.

### Icons, focus and motion

- **Icons:** one outline set on a 24-unit grid, 1.6 stroke, round ends; 16 px in controls and the tabs, 17 px for the top bar's actions. No emoji, and no mixed icon sets.
- **Focus:** a 2 px accent ring on every interactive element.
- **Motion:** 150–250 ms. Only the drawer, pop-ups, toasts and the sliding progress bars move; nothing decorative. Respect the system's reduced-motion setting.

## Appearance (every app has this screen)

The **Look** button in the top bar opens it.

### The screen

- **Themes panel (left):**
  - It lists the built-in Default and every saved theme. Each shows a swatch strip (ground, panel, raised, gradient), its name and its font.
  - Clicking a theme uses it.
  - Each saved theme has Rename, Duplicate, Export and Delete, plus Update when the current look has been edited away from it.
  - At the bottom: Save as theme…, Import… and Export….
- **Preview:** sample buttons, a select, a checkbox, a progress bar, statuses and tags, so changes can be judged without leaving the screen.

### Background

- **Presets:** Obsidian, Carbon, Graphite, Midnight, Ink blue, Slate, Aubergine, Wine, Forest, Deep teal, Mocha, **Indigo**, and the light themes Daylight and Linen.
- **Indigo** (from Nirvash):
  - `ground #0e0f17`, `rail #0a0b12`, `panel #161826`, `raised #1d2032`, `raised2 #252942`
  - `field #0b0c13`, `line #2b3050`, `line2 #3a4170`, `stage #07080d`
  - `text #e8eaf6`, `sec #8d93b5`, `faint #7c82a8`
  - States: `ok #5be38a`, `warn #ffbf5a`, `danger #ff5f73`
  - Nirvash's own faint `#5d6388` was raised to `#7c82a8` to meet 4.5:1. It pairs with the Teal → Violet accent.
- **Every colour can be changed:** a colour picker and a hex field for each of the 12 tokens and the 3 state colours.

### Accent

- **Presets:** 13 gradients and 7 solid colours.
  - Gradients: Lime → Teal, Violet → Blue, Violet → Pink, Teal → Violet, Blue → Cyan, Aqua → Lime, Mint → Sky, Amber → Pink, Coral → Orange, Sunset, Rose → Peach, Gold → Lime, Aurora.
  - Solids: Lime, Teal, Blue, Violet, Green, Orange, Pink.
- **The gradient editor:**
  - 1 to 4 colours (add or remove);
  - a direction slider;
  - text on the accent (Auto, Dark or Light), with a live contrast readout that warns below 4.5:1.

### Font

- **Bundled fonts,** each shown in its own face.
- **Fonts on this computer** (Segoe UI, Segoe UI Variable, Satoshi, Bahnschrift, Aptos, Calibri), marked installed or not installed.
- **Fonts the owner adds:** Add font… picks the font files (all weights at once), guesses the name and weights from the file names, asks for the name, and copies the files into the app's data folder.
- **Text size:** 12, 13, 14 or 15 px.

### Shape, spacing and buttons

- **Corners:** Square, Sharp, Standard, Soft or Round, plus sliders for control and panel radius.
- **Density:** Compact, Comfortable or Roomy, plus sliders for control and row height.
- **Button style:** Flat (default) or Glow (a soft accent glow on the primary and active buttons).

### Outline and highlight

- **Outline:** the line around whatever is selected or has the keyboard's focus (rows, cards, tiles, buttons, fields). Its colour is the accent unless the person picks another, and its width is 1–4 px (default 2). A selected row's outline runs unbroken around the whole row, including a tree's indent, and sits inside the row so the view's edge never cuts it.
- **Highlight:** the tint behind selected, ticked and chosen things (12% for selected, 17% for ticked). Its colour is the accent unless the person picks another.

### Behaviour

- **Reset to default** brings back Obsidian, Lime → Teal, Inter, Standard, Compact, Flat, and the accent for the outline (2 px) and highlight. Saved themes stay.
- **Live changes:** everything applies as it changes. Pickers and sliders update in place without redrawing the form.
- **Storage:**
  - The current look, the active theme and the saved themes are kept in `appearance.json` in `%LOCALAPPDATA%\<App>`, so updates keep them.
  - Added fonts are kept in `fonts\<id>\`, with a `fonts\index.json` listing each family, file, weight and style.

### Theme file (`*.theme.json`)

The same format in every app, so a theme exported from one can be imported into another.

```json
{
  "version": 1,
  "name": "My theme",
  "background": {
    "ground": "#0a0a0b", "rail": "#060607", "panel": "#111113", "raised": "#19191c", "raised2": "#232327",
    "field": "#070708", "line": "#212125", "line2": "#2e2e33", "text": "#ececee", "sec": "#a0a0a7",
    "faint": "#7d7d84", "stage": "#040405"
  },
  "states": { "ok": "#52d39a", "warn": "#f2b64c", "danger": "#f0616d" },
  "accent": { "stops": ["#b6f05a", "#2fd6b4"], "angle": 90, "onAccent": "auto" },
  "font": { "family": "Inter", "size": 13 },
  "corners": { "control": 6, "panel": 10 },
  "density": { "control": 28, "row": 24 },
  "buttons": { "style": "flat" },
  "outline": { "colour": "", "width": 2 },
  "highlight": { "colour": "" }
}
```

Reading a theme:

- Missing or invalid values fall back to the default.
- Colours are `#rgb` or `#rrggbb`.
- Accent: 1 to 4 stops, angle 0–360. `onAccent` is `auto`, `dark` or `light`.
- Limits: font size 11–16, control radius 0–16, panel radius 0–24, control height 24–44, row height 20–40.
- `buttons.style` is `flat` or `glow`. An older theme without it is `flat`.
- `outline.colour` and `highlight.colour` are a colour, or empty for the accent. `outline.width` is 1–4. An older theme without them uses the accent and 2 px.
- A font named in a theme that isn't available falls back to Inter.

**Working code:** `lib/theme.js` and `renderer/fonts` in the `Sezekai/waifu2x-batch` repo implement this theme engine: presets, contrast checks, theme files and fonts. Copy them for an Electron app. Add the Indigo preset and the button style, which that app doesn't have.

### Carrying it to other toolkits

- **Electron:** reuse `lib/theme.js` and the CSS variable names as they are.
- **PySide6:**
  - Build the QSS from the same tokens, using `qlineargradient` for the accent gradient.
  - Add custom fonts with `QFontDatabase.addApplicationFont` from the data folder.
- **WPF:**
  - Put the tokens in a `ResourceDictionary` as `SolidColorBrush`es plus one `LinearGradientBrush`, and swap the dictionary to change themes.
  - Load custom fonts with a `FontFamily` pointing at the data-folder files.

## Not in this world

- Glass, blur or glows. **One exception:** the Glow button style in Appearance, off by default.
- Drop shadows on panels.
- Coloured side borders.
- Uppercase kicker labels above headings.
- Decorative monospace.
- Gradient text.
- Colour as decoration. **One exception:** the category colours, used only for groups the owner creates.
- Windows pop-up dialogs.
- A native menu bar, or a title bar in the system colour.
- Sideways scrolling.
- Illustrations in empty states.
- More than one primary button in a toolbar.

An app may add anything from this list for itself, only when the owner asks, and records it in its own copy of this file.
