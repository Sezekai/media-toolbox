# Media Toolbox

Small, everyday tools for your own videos and pictures, in one portable Windows program.

**How it looks (2.14):** black with a faint dot grid and one row of tabs at the top: Home and the four groups (Videos, Pictures, Folders, Downloads), then the open group's tools (what doesn't fit goes under More). Ctrl+0 to Ctrl+4 jump to Home and the groups, Ctrl+Tab to the next tool, and Tab with the arrow keys moves along the tabs. A tool's screen has no title over it, so its list gets the room: its name and what it does show the first time you open it, and each screen has one white button, the next step. Settings (and the Downloads options) come in sections that fold, each saying what's set in it. Each group has its colour, and everything belonging to it wears it, from its tab to the ticks, selected rows and progress inside its tools. The running job is always in the pill at the top, with its progress, percentage, time elapsed and time left; click it to go to that tool. File lists are compact so you see as many rows as possible. The look before 2.13 is saved on the Look screen as "Media Toolbox 2.12".

**Fits any window (2.13.1):** nothing is cut off or scrolls sideways: toolbars and button rows wrap onto another line, table columns shrink (and the least important step out) in a narrow window, and in Settings each control sits right next to its name. Text is never smaller than 13 px, and the text size on the Look screen now goes up to 18.

## What it does

| Tool | What it's for |
|---|---|
| **Home** | Where the app opens: every tool below, grouped (Videos, Pictures, Folders, Downloads), with what it does. Click a tile, or Tab to it and press Enter, to open it. |
| **Silent videos** | Finds videos with no sound (or, if you like, very quiet ones) in one or more folders, then moves the ones you tick to another folder. Every move can be undone. Shows each video's length (sort by it too) and has filters: rules like *Length shorter than 10 seconds* or *Size smaller than 5 MB*, matching all or any of them. **Tick all N** ticks everything you're looking at. Enter opens Gallery, T or the mouse's back button returns, and clicking the video plays or pauses it. |
| **GIF maker** | Turns videos into GIFs. Each video can have its own timeframe, frame rate, width and file name; tick several to set them together. "Match each video" keeps every video's own frame rate and width. |
| **Video thumbnails** | Chooses the picture File Explorer shows for a video: any frame from it, or any picture. Pick one per video, or for every ticked video at once (for example the frame 30% of the way in), then set them all. The video and sound are copied, not re-encoded, and each original goes to the Recycle Bin. MP4 and M4V show in File Explorer; MKV needs a thumbnail add-on such as Icaros. |
| **Make stills** | Takes two pictures from each video, one a second in and one from the middle, named `video - start.jpg` and `video - middle.jpg`, to search in Google Lens. The names match Lens Library's Import. Videos that already have both stills are skipped. |
| **Duplicate videos** | Finds copies of a video, including smaller re-encodes and clips cut from a longer video, using [Video Duplicate Finder](https://github.com/0x90d/videoduplicatefinder)'s engine. Search a folder, or check new videos against a library one at a time. Uses an NVIDIA GPU when there is one. |
| **WebP to JPG** | Converts `.webp` pictures to `.jpg` beside each original, and can send the originals to the Recycle Bin. |
| **Zip subfolders** | Makes one `.zip` per folder inside a folder. |
| **Copy folder structure** | Recreates a folder's folders somewhere else, without the files. Untick any folders to leave out; “Untick subfolders” beside a folder keeps it but leaves out everything inside it. |
| **Compare videos** | Watch copies of a video side by side (or in a grid for 4+), all in step, and keep the best. Pick a folder: each folder in it with two or more videos is a comparison. The copies are lined up automatically even when they start or end at different points (each can be nudged a frame), and one control bar plays them all. Each shows its resolution, frame rate, codecs, bitrates, size, length and sound, with the best picture and the best sound marked; the sound plays from the best-sounding copy and you can listen to any other. Zoom into each video with the wheel and drag to move around; each keeps its zoom while playing. Tick what to keep and Apply: if asked, the best picture gets another copy's sound first (lined up; the picture is copied unchanged, never re-encoded), then the rest go to the Recycle Bin. Files the Recycle Bin won't take are reported and skipped. With **Move kept videos to**, the kept copies then move to one folder (undoable) and each comparison folder, once empty, goes to the Recycle Bin. Keys: ← → 3 s, Shift+← → 5 s, `,` `.` a frame. |
| **Compare images** | Pictures side by side, split, held or one at a time, like Waifu2x Batch's Compare: **Hold** (hold the mouse or Space for the reference), **Split** (drag the seam), **Side by side** and **Sequence** (Q W E R). Zoom and pan are shared (Ctrl+wheel or Ctrl+drag for just one picture); 0 fits, 1 shows real pixels. In the list beside them, click a picture to show it (Split: on the right) and Ctrl+click to make it the reference (Hold: the held one; Split: on the left); X swaps the two. Drag in the list (or Ctrl+← →) to change the order, which Sequence and Side by side follow (remembered per folder). Side by side's layout can be Auto, In a row, In a column or a Grid with the columns or rows you choose. Over each picture: name, resolution, type, file size, colour and date, with the best marked. **Files** tab: empty every time; drop pictures in or click to choose them. **Folders** tab: every folder (in the ones you add) with two or more pictures becomes a group; the folders are remembered. H hides everything but the pictures, F is full screen. |
| **Duplicate images** | Finds exact copies, resized or re-saved copies, crops and similar pictures, down to a minimum similarity you set. Add any number of folders and untick subfolders to leave them out; look anywhere, only inside each folder, or only between folders. Groups are built around the best picture (resolution, then lossless, then size); each copy says what it is (exact, smaller, re-saved, cropped, similar with a %). A big viewer (the same as Compare images) shows the group; tick the ones to go (Tick the worse ones / the best ones, or by hand), then **Recycle**, **Move ticked to…**, or **Move groups to folders…** (each group in its own folder). Recycle Bin only; moves can be undone. Fingerprints are cached, so later scans only read new or changed pictures. |
| **Match colours** | Gives pictures the colours of a target picture. Choose the target (the colours to copy) and the pictures to change, or drop them in (the first becomes the target). Each picture is lined up with the target by matching distinctive points (so it works when one is cropped, resized, shifted, re-framed inside a bigger picture, or has parts moved), then fine-aligned pixel by pixel. Areas that really differ (logos, text, painted-over or extended parts) are found by comparing shapes and left out. From the rest it learns the colour change: one smooth colour table for the whole picture (balance, temperature, tints and casts, brightness, contrast, curves, saturation, filters), plus local corrections for parts that changed colour differently from the rest. Pictures that share nothing get their overall colours matched. **Match**: Automatic, One change for the whole picture, or Overall colours only. A strength slider blends with the original. Preview Target, Before and After in the Compare images viewer (Q W E R), then save next to the original as “… (matched)”, into a folder, or in place of the original (which goes to the Recycle Bin). Format, EXIF, colour profile and transparency are kept. |
| **Crop borders** | Crops pictures to the art inside their border, for whole folders at a time: art-book scans with wide margins (even with the artist's name or a page number in them), photos with a thin border, borders of any colour. Text in the border is left out because it's thin and sparse, while the art is a solid block. Tilted scans are straightened, pages with several pictures are split into separate files, and a scan's shadow along the spine isn't mistaken for a picture. Every picture is shown in a grid with its crop drawn on; click one to check it big and drag any edge or corner, remove or add a picture's box, change the turn, use the whole picture, or find it again. Then **Save all**: next to the original as “… (cropped)” (split pages as “… (1)”, “… (2)”), into a folder, or in place of the original (which goes to the Recycle Bin). Format, EXIF, colour profile and transparency are kept. Art that fades into a border of the same colour has no edge to find: it's cropped where the art visibly starts, and you can drag the edge out. |
| **Eraser** | **Erase:** select what to remove (brush, lasso, box, or click a colour; Ctrl takes away from the selection; **Find text** selects the letters of any text) and press **Erase**: it's filled in by LaMa, an AI model made for removing objects, on your GPU (DirectML) or CPU. Only the selected pixels change, and small marks on big pictures keep full detail. Hold Space to see the original; undo and redo as much as you like. Works best on backgrounds, textures, skies and hatching; where it covered something specific (part of a face, a hand) it fills in a believable guess. **Watermark on many pictures:** add pictures that all carry the same see-through watermark, draw a box round it on one, and **Work it out**: it's found in every picture (where it can't be spotted, its place is taken from the others), its colour and opacity are worked out from all of them together, and the overlay is reversed, so what was underneath comes back instead of being guessed. Parts too solid to see through are filled in by the AI. Save next to the original, into a folder, or in place of it (Recycle Bin). The AI models (LaMa ~93 MB and a 2.4 MB text finder) are downloaded once, after asking. |
| **Downloads** | Runs [gallery-dl](https://codeberg.org/mikf/gallery-dl) with a memory. Every download remembers what it fetched, so running it again downloads only what's new, even after you've moved or sorted the files. Two Twitter bookmark accounts (Main and Second, or both one after the other) share one history, so a tweet saved on either account downloads once. Any other page gallery-dl supports can be downloaded with its options laid out (folder, file names, login, kinds of file, dates, sizes, speed, extras), saved under a name, edited and saved again. Downloads run without saving go to Recent with their history; deleting one sends its history to the Recycle Bin. Everything a run does goes to the log as it happens: each file the scan looks at (new or already had), why it stopped, each file as it starts and is saved, skipped or failed, and all of gallery-dl's own messages (switch on **Detailed gallery-dl output** under Advanced for its debug lines too). The same is written to the **download history log** (a plain text file per month in Download history, kept for good); **History log** opens every past run with search. What you already have comes from everywhere: the download history, the download folder and your folders ("Also skip files already in", listed once and kept up to date; names match whatever the extension, so a .jpeg counts for a .jpg and an .mp4 for a .gif), and files found in folders are added to the history. Twitter runs stop after 50 tweets in a row that you already have. The **Bookmarks list** scans an account's whole bookmarks and shows every file green (have it, and where) or red (missing), newest first: mark a row and everything older as downloaded, download everything newer up to a row, or download or mark just the rows you select. More than 300 new files in a run asks first, and can check your folders first. |

### How Downloads knows what's new
Each run first scans the page without downloading, then downloads exactly the new files, so the progress bar has a real total. History is gallery-dl's own download archive: Twitter files are remembered by tweet and picture number, so a retweet of something you have is skipped and moving files never makes them download again. For bookmarks (newest first) the scan stops at the files you kept from last time (on the first run, the files already in the folder), at the tweets that were at the top of the last run, or after five known tweets in a row; a tweet you bookmark again jumps to the top and never stops it early. "Stop after N in a row" (50) is the safety net. **Also skip files already in** lists the folders you sort downloads into: new files whose names are already there are remembered without downloading. Before each bookmarks run the app reads which Twitter account Firefox is signed in to and, for **Both**, waits for you to switch accounts in Firefox before doing the second one.

Plus: **Look** (themes, colours, fonts, corners and spacing), **Settings** (behaviour, the duplicate engine, storage, Diagnose and Repair, resets) and the **keyboard shortcuts popup** (K, on any screen).

### Drag and drop
Drag folders or files from File Explorer onto any tool instead of choosing them: folders and matching files are added to the list (videos for Silent videos, GIF maker and Video thumbnails; `.webp` pictures for WebP to JPG). On Duplicate videos, a folder becomes the folder to search (or the library), and videos are added to "Videos to check". On Zip subfolders and Copy folder structure, a folder becomes the folder to work on.

### Safe by design
- Nothing is ever deleted for good: removals go to the Recycle Bin and are written to `deletions.csv`.
- Every move goes into the move log (press **L**, then **Moves**) with **Undo**. **Ctrl+Z** undoes the last one.
- Moves are shown for review first: untick a file to leave it, or change where it goes.
- Nothing is downloaded without asking first, and the question says what, how big, and where it goes.
- Long jobs show a progress bar, percentage, time elapsed and time left. Downloads also show MB and MB/s. Long jobs can be paused or stopped, and new jobs wait in a queue.

Nothing plays by itself. Videos open paused on their first frame (Compare videos, and the video viewer in Gallery) and play only when you press Play or Space. Leaving a screen stops whatever was playing there. Hover previews still play silently while the pointer rests on a video's picture; turn them off in Settings.

## Where things live

Keep the program in a folder of its own, for example `D:\Media Toolbox\App\MediaToolbox.exe`. If that folder is called `App`, the big folders go beside it in `D:\Media Toolbox`; otherwise they go beside the program.

| What | Where |
|---|---|
| Settings, results, move log, logs | `%LOCALAPPDATA%\Media Toolbox` (`logs` inside it; a crash leaves `crash-<date>.txt`) |
| Duplicate engine | `Models\vdf-cli` |
| FFmpeg for the engine | `Models\ffmpeg` (copied from the program) |
| gallery-dl (if downloaded by the app) | `Models\gallery-dl` (or your own `gallery-dl.exe`, chosen in Settings) |
| Downloads lists and histories | `%LOCALAPPDATA%\Media Toolbox\Downloads` (`downloads.json`, `history\*.sqlite3`) |
| Fingerprints of scanned videos | `Fingerprints` |
| Thumbnails, temporary files | `Cache\thumbs`, `Cache\temp` |

Any of these can be moved to another drive in **Settings › Storage**. If a drive isn't connected, the app says which and offers Retry or Choose a new place; it never makes the folder somewhere else. Version 1's files in `%APPDATA%\Media Toolbox` are moved into these places the first time version 2 starts.

If the app closes unexpectedly twice in a row, it starts in safe mode (no GPU decoding, no hover previews, the standard Windows title bar) and offers to turn them back on.

## Keys

Single letters work when you're not typing in a box.

| Key | Does |
|---|---|
| K | Open or close the keyboard shortcuts popup (also the keyboard button in the top bar; Esc or a click outside closes it) |
| S | Settings |
| L | Open or close the log |
| M | Hide or show the tabs (groups and tools) |
| H | Hide toolbars and side panels |
| F or F11 | Full screen |
| / or Ctrl+F | Go to the filter box |
| Esc | Close or leave, innermost first |
| Ctrl+Z | Undo the last move |
| Ctrl+A | Tick everything shown (again to untick) |
| Space | Tick the selected item |
| ← → PgUp PgDn Home End | Move between items |
| + − or Ctrl+wheel | Bigger or smaller pictures and cards |
| 0 / 1 | Gallery: fit, or actual size |
| Ctrl+Shift+I | Copy a debug report |

## Install and update

**Install:** download `MediaToolbox-v<version>-windows.zip` from the newest [release](../../releases) and unzip it where you want the app. It holds `Media Toolbox\App\MediaToolbox.exe`; the Models, Fingerprints and Cache folders are made beside `App`, and settings and logs live in `%LOCALAPPDATA%\Media Toolbox`.

**Update:** press **Update**. The app checks a few seconds after it starts and twice a day while it's open (a message at the top, an **Update: X** button in the top bar, and **Settings › About**). Update shows the version, size and what's new, downloads with full progress and Stop, checks the download (size, GitHub's SHA-256, every file, the version), then **Restart now** or **When I quit**: the app closes, the new version goes in place of the `App` folder and the app opens again. If anything goes wrong, the old version is put back and the app says why the next time it opens. Settings, models and files are outside `App`, so they're never touched. **Tether** can do the same from the phone (`app-info.json` beside the program; `MediaToolbox.exe --quit` closes a running copy properly).

**By hand:** close the app and replace the `App` folder with the one from the zip. Versions before 2.11.0 only swapped `MediaToolbox.exe`, so 2.11.0 itself has to go in this way once.

Updates follow [app-standards/updates](https://github.com/Sezekai/app-standards/blob/main/updates/UPDATES.md) (kit 1.2; its Python updater file is 1.1, the newest there is): `app_updater.py` and `tools/updates/` are copied from there unchanged, and every release passes the kit's update test (an old copy updates itself to the new release, and `--quit` closes a running copy and opens nothing) before it's published.

## Build and test it yourself

```
pip install -r requirements.txt pytest
python -m pytest tests        # the tests
python main.py                # run from source (uses dev-root\ beside the code)
```

To build the .exe, put `ffmpeg.exe` and `ffprobe.exe` in this folder and run `build.bat`. It ends by running the built program's self-test (`MediaToolbox.exe --selftest <folder>`), which opens every screen off-screen, saves pictures of them, checks FFmpeg and exits with 0 when everything works.

Raise the number in `version.py` to publish a new release; a push with an unchanged number builds and tests but doesn't publish.

## Licences

Media Toolbox's own code is yours. FFmpeg (bundled) is from gyan.dev's builds (GPL). OpenCV (bundled, used by Match colours, Crop borders and the Eraser) is Apache-2.0. ONNX Runtime with DirectML (bundled, runs the Eraser's AI) is MIT. The Eraser's models are downloaded when you first use it, from OpenCV's copies on Hugging Face: LaMa (github.com/advimman/lama) and PP-OCRv3 text detection, both Apache-2.0. The duplicate engine, vdf-cli, is AGPL-3.0 and is downloaded separately when you ask; it isn't part of this program or this repository. Fonts in `fonts\` are under the SIL Open Font License or the Ubuntu Font Licence (each folder has its licence).
