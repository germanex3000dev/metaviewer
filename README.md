# metaviewer

A terminal UI (TUI) metadata inspection and editing multitool for Termux and Linux, built on top of `exiftool`. Browse your filesystem, inspect metadata, extract GPS coordinates, search and compare, batch-rename, edit or wipe metadata, and export results — all from a single curses-based interface using only the Python standard library.

## Features

- **Splash screen + animated main menu** — a branded banner with a block **META / VIEWER** logo in a bordered frame and a crimson `metaviewer` bar, then a 14-tool menu navigable by arrows/`j`/`k` or the number keys
- **Interactive file browser** — type icons and per-kind colors, name filter (`/`), sort cycle (`s`), type filter (`t`), hidden-file toggle (`.`), live metadata preview pane (`p`), multi-select with `SPACE` (marking a directory selects its whole subtree), mark-all (`a`), clear (`d`); the name/type/size/date columns collapse gracefully to a name+size list on narrow terminals
- **Inspect / Batch / Recursive scan** — view metadata of one file, selected files, or an entire directory tree
- **Scan by media type** — images, videos, audio, documents, archives, code & config
- **GPS extraction** — list coordinates, open Google/OpenStreetMap links, copy coordinates, export GPX or KML
- **Field/value search** — find records whose metadata contains a term
- **Directory statistics** — a summary report (counts by type, total sizes, biggest files) for a folder tree
- **Compare two files** — side-by-side diff of their metadata
- **Find duplicates** — by size + MD5
- **Export** — JSON / CSV / TXT (CSV & TXT cover priority fields)
- **Editor** — quick-edit presets, raw field editor, batch set, batch date shift
- **Template renamer** — batch rename with tokens like `{date}`, `{time}`, `{author}`, `{model}`, `{name}`, `{ext}`
- **Eraser** — full metadata wipe, or strip a single category (GPS/EXIF/XMP/IPTC), with a typed `WIPE` confirmation
- **Record viewer** — grouped, colored fields; priority-field toggle (`a`), prev/next (`n`/`p`), maps (`g`), copy GPS (`c`), quick JSON export (`e`)
- **Theme** — pure black canvas with crimson red (#ff0000) ink and inverse bars, in the spirit of a dark Linux rice; 256-color on capable terminals, safe 8-color fallback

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
cd metaviewer
```

No additional Python packages are required — `metaviewer` only uses the standard library (`curses`, `json`, `os`, `shutil`, `subprocess`, `sys`, `pathlib`, `threading`).

## Usage

Run with no arguments to start browsing from the current working directory.

```
python metaviewer_tui.py
```

Run with a path argument to start browsing from a specific directory.

```
python metaviewer_tui.py /path/to/start/dir
```

If `exiftool` isn't found on `PATH`, the tool displays an install hint and exits on startup rather than failing partway through a scan.

## Screens

- **Splash** — a black-on-crimson banner: a full-width `metaviewer` brand bar, a bordered frame holding the block-letter **META** and **VIEWER** logo, and a footer with the exiftool version and starting directory. Any key dismisses it.
- **Main menu** — the 14 tools with one-line descriptions; press a number to jump straight to an item.
- **File browser** — navigate/select files; ENTER opens directories, SPACE marks files, arrows scroll. A preview pane (`p`) shows live metadata for the file under the cursor.
- **Record viewer** — the metadata of the current record grouped by section (File, EXIF, GPS, XMP, IPTC, Video, …); scroll with arrows, hop between records with `n`/`p`.
- **Reports** — stats, compare, duplicates, GPS hits, and search results reuse the record viewer or a simple report layout.

## Main Menu

| Option | Description |
|---|---|
| Inspect single file | Browse, select one file, view its metadata |
| Batch scan | Inspect several selected files |
| Recursive directory scan | Every file under a folder, including subdirectories |
| Scan by media type | Images / videos / audio / documents / archives / code & config |
| GPS extraction | List coordinates, open maps, export GPX/KML |
| Search fields / values | Find records containing a term |
| Directory statistics | Summary report of a folder tree |
| Compare two files | Diff their metadata |
| Find duplicate files | By size + checksum |
| Export | JSON / CSV / TXT |
| Editor | Set fields, batch set, date shift |
| Rename from metadata | Token-based batch rename |
| Eraser | Wipe metadata, strip categories |
| Quit | Exit the program |

## Keybindings

**Menus**

- `↑`/`↓` or `k`/`j` — move selection
- `1`–`9` — jump directly to an item
- `ENTER` — confirm
- `q` or `ESC` — back / cancel

**File browser**

- `↑`/`↓` or `k`/`j` — move selection
- `ENTER` — open a directory (confirms and returns on a file)
- `SPACE` — mark/unmark a file (a marked directory counts its whole subtree)
- `a` — mark every file in the current directory
- `d` — clear all marks
- `/` — filter by name (type `!` to skip the dialog and filter directly with typed characters)
- `s` — cycle sort order
- `t` — filter by media type
- `.` — toggle hidden files
- `p` — toggle the metadata preview pane
- `q` or `ESC` — confirm with what's marked, or cancel if nothing is marked

**Record viewer**

- `↑`/`↓` or `k`/`j` — scroll the current record's fields
- `n` / `p` — next / previous file in the result set
- `a` — toggle priority fields / all fields
- `g` / `m` — open Google Maps or OpenStreetMap for GPS coordinates
- `c` — copy GPS coordinates to the clipboard
- `e` — quick-export the record as JSON
- `q` or `ESC` — back

## Priority Fields

By default only a curated subset of fields is shown to keep the view readable:

```
FileName, FileType, FileSize, FileModifyDate, MIMEType,
ImageWidth, ImageHeight, Make, Model, Software,
CreateDate, DateTimeOriginal, ModifyDate,
GPSLatitude, GPSLongitude, GPSPosition, GPSAltitude,
Author, Creator, Producer, Title, Subject,
Duration, AudioBitrate, VideoCodec
```

Press `a` in the record viewer to toggle full-field display.

## Editing Metadata

The **Editor** offers four modes:

- **Quick-edit** — pick `DateTimeOriginal`, `CreateDate`, `Author`, `Artist`, `Title`, `Subject`, `Copyright`, `GPSLatitude` or `GPSLongitude` and type a new value
- **Raw field editor** — type any exiftool field name and set its value directly
- **Batch set** — set one field on many selected files at once
- **Batch date shift** — shift all dates of selected files by an offset such as `1:00:00` or `-3d`

Leaving a value blank when prompted clears that field. Writes use `exiftool -overwrite_original` (in place, no backup).

## Rename from Metadata

The renamer applies a token template to every selected file, skipping files whose template resolves to a name that already exists:

| Token | Meaning |
|---|---|
| `{date}` | value of `CreateDate` or `DateTimeOriginal` (`YYYYMMDDHHMMSS`) |
| `{time}` | just the `HHMMSS` portion |
| `{author}` | `Author`, `Artist` or `Creator` |
| `{model}` | camera `Model` |
| `{name}` | original file stem |
| `{ext}` | original extension |

Example: `{date}_{author}_{name}` → `20240501120000_Germanex3000_photo1.jpg`

## Metadata Eraser

The **Eraser** either wipes all metadata from the selected files (`-all=`) or strips one category (GPS / EXIF / XMP / IPTC). You must type `WIPE` to confirm; any other input cancels. Results are reported per file as `[OK]` or `[FAIL]`.

## Export

- **JSON** — the full raw exiftool output for all selected files
- **CSV / TXT** — a flattened table of the priority fields listed above

You're prompted for an output filename; the file is written to the directory you launched `metaviewer` from.

## GPS Extraction

Scans the selected files for `GPSLatitude` / `GPSLongitude`, lists every hit with a maps link, and lets you export the coordinates as GPX or KML for use in mapping apps. The `g` and `m` keys open maps directly in the record viewer, and `c` copies coordinates — `termux-open-url` is used on Android so links open in the default browser.

## Notes & Limitations

- The eraser and editor both write with `-overwrite_original`; there is no undo and no backup is created
- Curses rendering is clipped to the terminal size — very small terminals will truncate long lines
- Field writes use exiftool's default field-name resolution; ambiguous or unsupported names return an error message rather than applying partially
- On 256-color terminals a dark crimson-on-black theme is used (pure black background, `#ff0000` ink, inverted black-on-red bars and selections); otherwise the tool falls back to a safe red/black 8-color palette

## Author

Built by **Germanex3000** ([germanex3000dev](https://github.com/germanex3000dev)).