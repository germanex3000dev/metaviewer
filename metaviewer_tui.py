#!/usr/bin/env python3
"""
metaviewer - Metadata inspection multitool (TUI) for Termux
Wraps exiftool. Menu-driven: browse files, inspect, batch scan, GPS extract,
search fields, export JSON/CSV.

By Germanex3000

Run:
    python metaviewer.py
    python metaviewer.py /path/to/start/dir
"""

import curses
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PRIORITY_FIELDS = [
    "FileName", "FileType", "FileSize", "FileModifyDate",
    "MIMEType",
    "ImageWidth", "ImageHeight",
    "Make", "Model", "Software",
    "CreateDate", "DateTimeOriginal", "ModifyDate",
    "GPSLatitude", "GPSLongitude", "GPSPosition", "GPSAltitude",
    "Author", "Creator", "Producer", "Title", "Subject",
    "Duration", "AudioBitrate", "VideoCodec",
]

# Common writable fields for the quick-edit menu. Not every field applies to
# every filetype -- exiftool will report an error per-field if it doesn't.
QUICK_EDIT_FIELDS = [
    "DateTimeOriginal",
    "CreateDate",
    "Author",
    "Artist",
    "Title",
    "Subject",
    "Copyright",
    "GPSLatitude",
    "GPSLongitude",
]


# ---------- exiftool backend ----------

def check_exiftool():
    return shutil.which("exiftool") is not None


def run_exiftool(paths, all_fields=False):
    cmd = ["exiftool", "-json", "-G1", "-a", "-u"] + [str(p) for p in paths]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return []
    if not result.stdout.strip():
        return []
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return []


def strip_group(key):
    return key.split(":")[-1]


def filter_record(record, all_fields):
    if all_fields:
        return record
    out = {}
    for k, v in record.items():
        bare = strip_group(k)
        if bare in PRIORITY_FIELDS or bare == "SourceFile":
            out[k] = v
    return out


def extract_gps(record):
    lat = lon = None
    for k, v in record.items():
        bare = strip_group(k)
        if bare == "GPSLatitude":
            lat = v
        elif bare == "GPSLongitude":
            lon = v
    return lat, lon


def write_field(path, field, value):
    """Set a single field. Returns (ok, message)."""
    cmd = ["exiftool", "-overwrite_original", f"-{field}={value}", str(path)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    ok = result.returncode == 0 and "error" not in result.stderr.lower()
    msg = (result.stdout + result.stderr).strip()
    return ok, msg


def erase_field(path, field):
    """Clear a single field. Returns (ok, message)."""
    cmd = ["exiftool", "-overwrite_original", f"-{field}=", str(path)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    ok = result.returncode == 0 and "error" not in result.stderr.lower()
    msg = (result.stdout + result.stderr).strip()
    return ok, msg


def wipe_all_metadata(paths):
    """Strip ALL metadata from given files in place. Returns list of (path, ok, message)."""
    results = []
    for p in paths:
        cmd = ["exiftool", "-all=", "-overwrite_original", str(p)]
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        ok = result.returncode == 0 and "error" not in result.stderr.lower()
        msg = (result.stdout + result.stderr).strip()
        results.append((p, ok, msg))
    return results


def collect_dir_files(base):
    return sorted([p for p in Path(base).iterdir()], key=lambda p: (p.is_file(), p.name.lower()))


def collect_recursive(base):
    return sorted([p for p in Path(base).rglob("*") if p.is_file()])


# ---------- TUI helpers ----------

class TUI:
    def __init__(self, stdscr, start_dir):
        self.scr = stdscr
        self.cwd = Path(start_dir).resolve()
        self.selected = set()
        self.status = ""
        curses.curs_set(0)
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_RED, -1)      # accents
        curses.init_pair(2, curses.COLOR_YELLOW, -1)   # highlights / GPS
        curses.init_pair(3, curses.COLOR_WHITE, curses.COLOR_RED)  # selection bar
        curses.init_pair(4, curses.COLOR_BLACK, -1)    # dim

    def h(self):
        return self.scr.getmaxyx()[0]

    def w(self):
        return self.scr.getmaxyx()[1]

    def header(self, title):
        self.scr.erase()
        w = self.w()
        bar = f" metaviewer :: {title} ".ljust(w - 1)
        self.scr.addnstr(0, 0, bar, w - 1, curses.color_pair(3) | curses.A_BOLD)

    def footer(self, hint):
        h, w = self.scr.getmaxyx()
        self.scr.addnstr(h - 1, 0, hint[:w - 1], w - 1, curses.color_pair(1))

    def msg(self, text, pause=True):
        h, w = self.scr.getmaxyx()
        self.scr.addnstr(h - 2, 0, text[:w - 1], w - 1, curses.color_pair(2) | curses.A_BOLD)
        self.scr.refresh()
        if pause:
            self.scr.getch()

    # ---- menu selector ----
    def menu(self, title, options, hint="↑/↓ move  ENTER select  q back"):
        idx = 0
        while True:
            self.header(title)
            for i, opt in enumerate(options):
                attr = curses.color_pair(3) | curses.A_BOLD if i == idx else curses.color_pair(0)
                self.scr.addnstr(2 + i, 2, opt, self.w() - 4, attr)
            self.footer(hint)
            self.scr.refresh()
            key = self.scr.getch()
            if key in (curses.KEY_UP, ord('k')):
                idx = (idx - 1) % len(options)
            elif key in (curses.KEY_DOWN, ord('j')):
                idx = (idx + 1) % len(options)
            elif key in (curses.KEY_ENTER, 10, 13):
                return idx
            elif key in (ord('q'), 27):
                return None

    # ---- file browser (multi-select) ----
    def browse(self, multi=True):
        cwd = self.cwd
        idx = 0
        top = 0
        selected = set()
        while True:
            entries = collect_dir_files(cwd)
            display = [".. (up)"] + [
                (str(p.name) + "/") if p.is_dir() else p.name for p in entries
            ]
            h = self.h()
            visible = h - 4
            if idx < top:
                top = idx
            if idx >= top + visible:
                top = idx - visible + 1

            self.header(f"Browse: {cwd}")
            for row, i in enumerate(range(top, min(len(display), top + visible))):
                marker = " "
                real_i = i - 1  # offset for ".." entry
                if multi and real_i >= 0 and entries[real_i] in selected:
                    marker = "*"
                attr = curses.color_pair(3) | curses.A_BOLD if i == idx else curses.color_pair(0)
                line = f"{marker} {display[i]}"
                self.scr.addnstr(2 + row, 2, line, self.w() - 4, attr)

            hint = "↑/↓ move  ENTER open/select  SPACE mark  a scan-all  q back"
            self.footer(hint)
            if selected:
                self.scr.addnstr(self.h() - 2, 0, f"{len(selected)} file(s) marked",
                                  self.w() - 1, curses.color_pair(2))
            self.scr.refresh()

            key = self.scr.getch()
            if key in (curses.KEY_UP, ord('k')):
                idx = (idx - 1) % len(display)
            elif key in (curses.KEY_DOWN, ord('j')):
                idx = (idx + 1) % len(display)
            elif key == ord(' ') and multi:
                if idx == 0:
                    continue
                target = entries[idx - 1]
                if target.is_file():
                    if target in selected:
                        selected.discard(target)
                    else:
                        selected.add(target)
            elif key == ord('a'):
                # select all files in current dir (non-recursive)
                for p in entries:
                    if p.is_file():
                        selected.add(p)
            elif key in (curses.KEY_ENTER, 10, 13):
                if idx == 0:
                    cwd = cwd.parent
                    idx, top = 0, 0
                    continue
                target = entries[idx - 1]
                if target.is_dir():
                    cwd = target
                    idx, top = 0, 0
                    continue
                else:
                    if multi:
                        selected.add(target)
                        return list(selected), cwd
                    else:
                        return [target], cwd
            elif key in (ord('q'), 27):
                if selected:
                    return list(selected), cwd
                return None, cwd

    # ---- record viewer ----
    def view_records(self, records, all_fields=False, title="Metadata"):
        rec_idx = 0
        scroll = 0
        while True:
            if not records:
                self.header(title)
                self.scr.addnstr(2, 2, "No metadata returned.", self.w() - 4)
                self.footer("q back")
                self.scr.refresh()
                if self.scr.getch() in (ord('q'), 27):
                    return
                continue

            record = records[rec_idx]
            filtered = filter_record(record, all_fields)
            src = record.get("SourceFile", "unknown")
            lines = []
            for k, v in filtered.items():
                if k == "SourceFile":
                    continue
                bare = strip_group(k)
                lines.append((bare, str(v)))
            lat, lon = extract_gps(record)

            self.header(f"{title} [{rec_idx+1}/{len(records)}]")
            self.scr.addnstr(1, 2, src, self.w() - 4, curses.color_pair(2) | curses.A_BOLD)

            h = self.h()
            visible = h - 5
            if scroll > max(0, len(lines) - visible):
                scroll = max(0, len(lines) - visible)

            row = 3
            for k, v in lines[scroll:scroll + visible]:
                text = f"{k:<20}: {v}"
                self.scr.addnstr(row, 2, text, self.w() - 4)
                row += 1

            if lat and lon:
                gline = f"GPS: {lat}, {lon}"
                self.scr.addnstr(h - 3, 2, gline, self.w() - 4, curses.color_pair(2) | curses.A_BOLD)

            hint = "↑/↓ scroll  n/p next/prev file  a toggle-all-fields  g maps-link  q back"
            self.footer(hint)
            self.scr.refresh()

            key = self.scr.getch()
            if key in (curses.KEY_UP, ord('k')):
                scroll = max(0, scroll - 1)
            elif key in (curses.KEY_DOWN, ord('j')):
                scroll += 1
            elif key == ord('n'):
                rec_idx = (rec_idx + 1) % len(records)
                scroll = 0
            elif key == ord('p'):
                rec_idx = (rec_idx - 1) % len(records)
                scroll = 0
            elif key == ord('a'):
                all_fields = not all_fields
                scroll = 0
            elif key == ord('g') and lat and lon:
                url = f"https://maps.google.com/?q={lat},{lon}"
                self.msg(f"Map: {url}  (copy manually)", pause=True)
            elif key in (ord('q'), 27):
                return

    def input_line(self, prompt):
        h, w = self.scr.getmaxyx()
        curses.echo()
        curses.curs_set(1)
        self.scr.addnstr(h - 2, 0, prompt, w - 1, curses.color_pair(2))
        self.scr.move(h - 2, min(len(prompt) + 1, w - 2))
        self.scr.refresh()
        try:
            val = self.scr.getstr(h - 2, len(prompt) + 1, w - len(prompt) - 2).decode("utf-8")
        except Exception:
            val = ""
        curses.noecho()
        curses.curs_set(0)
        return val.strip()


# ---------- actions ----------

def action_inspect_single(tui):
    result, tui.cwd = tui.browse(multi=False)
    if not result:
        return
    records = run_exiftool(result)
    tui.view_records(records, title="Inspect")


def action_batch_scan(tui):
    result, tui.cwd = tui.browse(multi=True)
    if not result:
        return
    tui.msg(f"Scanning {len(result)} file(s)...", pause=False)
    records = run_exiftool(result)
    tui.view_records(records, title="Batch Scan")


def action_recursive_scan(tui):
    result, tui.cwd = tui.browse(multi=False)
    base = tui.cwd
    choice = tui.menu(f"Recursive scan: {base}", ["Scan this directory", "Cancel"])
    if choice != 0:
        return
    files = collect_recursive(base)
    if not files:
        tui.msg("No files found.")
        return
    tui.msg(f"Scanning {len(files)} file(s) recursively...", pause=False)
    records = run_exiftool(files)
    tui.view_records(records, title=f"Recursive: {base.name}")


def action_gps_extract(tui):
    result, tui.cwd = tui.browse(multi=True)
    if not result:
        return
    records = run_exiftool(result)
    gps_hits = []
    for r in records:
        lat, lon = extract_gps(r)
        if lat and lon:
            gps_hits.append((r.get("SourceFile", "?"), lat, lon))

    tui.header("GPS Extraction")
    if not gps_hits:
        tui.scr.addnstr(2, 2, "No GPS data found in selected files.", tui.w() - 4)
    else:
        for i, (src, lat, lon) in enumerate(gps_hits[:tui.h() - 4]):
            line = f"{Path(src).name}: {lat}, {lon}"
            tui.scr.addnstr(2 + i, 2, line, tui.w() - 4, curses.color_pair(2))
    tui.footer("any key to return")
    tui.scr.refresh()
    tui.scr.getch()


def action_export(tui):
    result, tui.cwd = tui.browse(multi=True)
    if not result:
        return
    fmt = tui.menu("Export format", ["JSON", "CSV (flat, priority fields)"])
    if fmt is None:
        return
    records = run_exiftool(result)
    outname = tui.input_line("Output filename: ")
    if not outname:
        return
    outpath = Path.cwd() / outname
    try:
        if fmt == 0:
            outpath.write_text(json.dumps(records, indent=2))
        else:
            import csv
            fields = ["SourceFile"] + PRIORITY_FIELDS
            with open(outpath, "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(fields)
                for r in records:
                    row = []
                    flat = {strip_group(k): v for k, v in r.items()}
                    for fld in fields:
                        row.append(flat.get(fld, ""))
                    writer.writerow(row)
        tui.msg(f"Wrote {outpath}")
    except Exception as e:
        tui.msg(f"Export failed: {e}")


def action_search(tui):
    result, tui.cwd = tui.browse(multi=True)
    if not result:
        return
    records = run_exiftool(result, all_fields=True)
    term = tui.input_line("Search field/value contains: ")
    if not term:
        return
    term_l = term.lower()
    matches = []
    for r in records:
        for k, v in r.items():
            if term_l in k.lower() or term_l in str(v).lower():
                matches.append(r)
                break
    if not matches:
        tui.msg("No matches.")
        return
    tui.view_records(matches, all_fields=True, title=f"Search: '{term}'")


def action_editor(tui):
    result, tui.cwd = tui.browse(multi=False)
    if not result:
        return
    target = result[0]

    while True:
        choice = tui.menu(
            f"Editor: {target.name}",
            ["Quick-edit common fields", "Raw field editor (any field)", "Back"],
        )
        if choice is None or choice == 2:
            return

        if choice == 0:
            field_choice = tui.menu("Quick-edit field", QUICK_EDIT_FIELDS + ["Back"])
            if field_choice is None or field_choice == len(QUICK_EDIT_FIELDS):
                continue
            field = QUICK_EDIT_FIELDS[field_choice]
        else:
            field = tui.input_line("Field name (e.g. Author, GPSLatitude): ")
            if not field:
                continue

        value = tui.input_line(f"New value for {field}: ")
        # empty value is allowed (acts as clear), but confirm intent either way
        ok, msg = write_field(target, field, value)
        if ok:
            tui.msg(f"Updated {field} on {target.name}")
        else:
            tui.msg(f"Failed: {msg[:200]}")


def action_eraser(tui):
    result, tui.cwd = tui.browse(multi=True)
    if not result:
        return

    tui.header("Eraser :: Full Metadata Wipe")
    tui.scr.addnstr(2, 2, f"{len(result)} file(s) selected for FULL metadata wipe:",
                     tui.w() - 4, curses.color_pair(1) | curses.A_BOLD)
    for i, p in enumerate(result[:tui.h() - 6]):
        tui.scr.addnstr(4 + i, 4, str(p), tui.w() - 6)
    tui.scr.addnstr(tui.h() - 3, 2,
                     "This overwrites the original file(s). This cannot be undone.",
                     tui.w() - 4, curses.color_pair(2) | curses.A_BOLD)
    tui.footer("")
    tui.scr.refresh()

    confirm = tui.input_line(f"Type WIPE to confirm erasing {len(result)} file(s): ")
    if confirm != "WIPE":
        tui.msg("Cancelled. No changes made.")
        return

    tui.msg("Wiping metadata...", pause=False)
    results = wipe_all_metadata(result)

    tui.header("Eraser :: Results")
    row = 2
    for p, ok, msg in results:
        status = "OK" if ok else "FAIL"
        color = curses.color_pair(2) if ok else curses.color_pair(1)
        tui.scr.addnstr(row, 2, f"[{status}] {p.name}", tui.w() - 4, color | curses.A_BOLD)
        row += 1
        if row >= tui.h() - 2:
            break
    tui.footer("any key to return")
    tui.scr.refresh()
    tui.scr.getch()


# ---------- main menu ----------

def main(stdscr, start_dir):
    tui = TUI(stdscr, start_dir)

    if not check_exiftool():
        tui.header("metaviewer")
        tui.scr.addnstr(2, 2, "exiftool not found.", tui.w() - 4, curses.color_pair(1) | curses.A_BOLD)
        tui.scr.addnstr(3, 2, "Install with: pkg install exiftool", tui.w() - 4)
        tui.footer("press any key to exit")
        tui.scr.refresh()
        tui.scr.getch()
        return

    options = [
        "Inspect single file",
        "Batch scan (multi-select)",
        "Recursive directory scan",
        "GPS extraction",
        "Search fields/values",
        "Export (JSON/CSV)",
        "Editor (edit metadata fields)",
        "Eraser (full metadata wipe)",
        "Quit",
    ]
    actions = [
        action_inspect_single,
        action_batch_scan,
        action_recursive_scan,
        action_gps_extract,
        action_search,
        action_export,
        action_editor,
        action_eraser,
        None,
    ]

    while True:
        choice = tui.menu("Main Menu", options, hint="↑/↓ move  ENTER select  q quit")
        if choice is None or choice == len(options) - 1:
            break
        try:
            actions[choice](tui)
        except curses.error:
            pass


def entry():
    start_dir = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
    if not Path(start_dir).is_dir():
        print(f"Not a directory: {start_dir}")
        sys.exit(1)
    curses.wrapper(main, start_dir)


if __name__ == "__main__":
    entry()

