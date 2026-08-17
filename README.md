# metaviewer
 
A terminal UI (TUI) metadata inspection and editing multitool for Termux, built on top of `exiftool`. Browse your filesystem, inspect metadata, extract GPS coordinates, search across fields, edit or wipe metadata, and export results to JSON or CSV — all from a single curses-based interface.
 
## Features
 
- **Interactive file browser** — navigate directories with single-select or multi-select modes
- **Single file inspection** — view metadata for one file at a time
- **Batch scan** — inspect metadata across multiple manually selected files
- **Recursive directory scan** — scan every file in a directory tree
- **GPS extraction** — pull latitude/longitude out of selected files and generate a Google Maps link
- **Field/value search** — search across all metadata fields and values for a matching term
- **Export** — write scan results to JSON or a flattened CSV (priority fields only)
- **Quick-edit and raw editor** — update common fields from a preset list, or write to any arbitrary field
- **Full metadata eraser** — strip all metadata from selected files in place, with a typed confirmation step
- **Priority field filtering** — a curated set of the most relevant fields is shown by default, with a toggle to reveal every field exiftool returns
## Requirements
 
- Python 3
- `exiftool` available on `PATH`
- A terminal that supports `curses` (standard on Termux/Linux; Windows requires `windows-curses`)
## Installation
 
Install exiftool through Termux's package manager.
 
```
pkg install exiftool
```
 
Clone the repository.
 
```
git clone https://github.com/germanex3000dev/metaviewer.git
```
 
Move into the project directory.
 
```
cd metaviewer
```
 
No additional Python packages are required — `metaviewer` only uses the standard library (`curses`, `json`, `os`, `shutil`, `subprocess`, `sys`, `pathlib`, `csv`).
 
## Usage
 
Run with no arguments to start browsing from the current working directory.
 
```
python metaviewer_tui.py
```
 
Run with a path argument to start browsing from a specific directory.
 
```
python metaviewer_tui.py /path/to/start/dir
```
 
If `exiftool` isn't found on `PATH`, the tool will display an install hint and exit on startup rather than failing partway through a scan.
 
## Main Menu
 
On launch you're presented with the main menu:
 
| Option | Description |
|---|---|
| Inspect single file | Browse and select one file, view its metadata |
| Batch scan (multi-select) | Select multiple files, scan them together |
| Recursive directory scan | Scan every file under a chosen directory, including subdirectories |
| GPS extraction | Select files and list any GPS coordinates found, with a maps link |
| Search fields/values | Search selected files' full metadata for a term (matches field names or values) |
| Export (JSON/CSV) | Select files, scan them, and write results to a JSON or CSV file |
| Editor (edit metadata fields) | Quick-edit common fields or write to any field on a single file |
| Eraser (full metadata wipe) | Permanently strip all metadata from selected files |
| Quit | Exit the program |
 
## Navigation & Keybindings
 
**Menus**
 
- `↑`/`↓` or `k`/`j` — move selection
- `ENTER` — confirm
- `q` or `ESC` — back / cancel
**File browser**
 
- `↑`/`↓` or `k`/`j` — move selection
- `ENTER` — open a directory, or select a file (confirms and returns in single-select mode)
- `SPACE` — mark/unmark a file (multi-select mode only)
- `a` — mark every file in the current directory (non-recursive)
- `q` or `ESC` — confirm with whatever is marked, or cancel if nothing is marked
**Record viewer**
 
- `↑`/`↓` or `k`/`j` — scroll the current record's fields
- `n` / `p` — jump to the next/previous file in the result set
- `a` — toggle between priority fields and all fields
- `g` — open a Google Maps link for the current record, if GPS data is present
- `q` or `ESC` — back to the previous menu
## Priority Fields
 
By default, only a curated subset of fields is displayed to keep the view readable:
 
```
FileName, FileType, FileSize, FileModifyDate, MIMEType,
ImageWidth, ImageHeight, Make, Model, Software,
CreateDate, DateTimeOriginal, ModifyDate,
GPSLatitude, GPSLongitude, GPSPosition, GPSAltitude,
Author, Creator, Producer, Title, Subject,
Duration, AudioBitrate, VideoCodec
```
 
Press `a` in the record viewer to toggle full-field display, which shows everything exiftool reports for the file.
 
## Editing Metadata
 
The **Editor** operates on a single selected file at a time and offers two modes:
 
- **Quick-edit common fields** — choose from a preset list: `DateTimeOriginal`, `CreateDate`, `Author`, `Artist`, `Title`, `Subject`, `Copyright`, `GPSLatitude`, `GPSLongitude`
- **Raw field editor** — type any exiftool field name and set its value directly
Leaving a value blank when prompted clears that field. Not every field applies to every file type; exiftool will report a per-field error if a write isn't applicable, and that error is shown back to you rather than failing silently.
 
Writes use `exiftool -overwrite_original`, meaning the original file is modified in place with no backup.
 
## Metadata Eraser
 
The **Eraser** permanently strips **all** metadata from every selected file using `exiftool -all= -overwrite_original`.
 
Before anything is wiped, you'll see the full list of files that were selected and must type `WIPE` exactly to proceed. Any other input cancels the operation with no changes made. Because this uses `-overwrite_original`, there is no backup and the action cannot be undone — make sure you have copies of anything you care about before confirming.
 
Results are reported per file as `[OK]` or `[FAIL]` after the wipe completes.
 
## Export
 
Export scans the currently selected files and writes the results in one of two formats:
 
- **JSON** — the full raw exiftool output for all selected files, indented for readability
- **CSV** — a flattened table restricted to `SourceFile` plus the priority fields listed above; any field missing for a given file is left blank
You'll be prompted for an output filename, and the file is written to the directory you launched `metaviewer` from.
 
## GPS Extraction
 
Scans selected files for `GPSLatitude` and `GPSLongitude`, listing every file where both are present alongside a ready-to-open Google Maps link (also available via the `g` key in the record viewer when viewing a single record with GPS data).
 
## Search
 
Runs a full-field scan (not limited to priority fields) across selected files, then filters for records where the search term appears in either a field name or a field value (case-insensitive). Matching records are shown in the record viewer with full fields visible.
 
## Notes & Limitations
 
- The eraser and editor both write with `-overwrite_original`; there is no undo and no backup file is created
- Curses rendering is clipped to the current terminal size — very small terminal windows will truncate long lines and long file lists
- GPS links are generated as plain text for manual copying; the tool does not open a browser automatically
- Field writes are attempted with exiftool's default field-name resolution; ambiguous or unsupported field names for a given file type will return an error message rather than partially applying
## Author
 
Built by **Germanex3000** ([germanex3000dev](https://github.com/germanex3000dev)).
