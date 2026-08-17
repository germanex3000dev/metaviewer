# metaviewer

**metaviewer** is a menu-driven terminal user interface (TUI) written in Python for inspecting, searching, editing, and wiping file metadata using `exiftool`. Optimized for mobile terminals like **Termux**, it provides a lightweight keyboard-driven workflow for batch metadata operations and GPS extractions.

---

## Features

* **Single & Batch Inspection:** Interactively browse files and inspect metadata records with scrollable UI controls.
* **Recursive Directory Scanning:** Traverse entire folder structures to gather metadata across subdirectories.
* **GPS Extraction & Mapping:** Extract coordinates and quickly generate clickable Google Maps links.
* **Search & Filter:** Search for specific keys or values across all loaded metadata tags.
* **Export Options:** Save extracted metadata to formatted JSON or flat CSV files.
* **Metadata Editor:** Quick-edit standard tags (e.g., `Author`, `CreateDate`, `GPSLatitude`) or update arbitrary fields.
* **Metadata Eraser:** Safely wipe all embedded metadata from target files in place.

---

## Requirements

* **Python 3.x**
* **exiftool** installed and available in your system path[cite: 1]

### Installation on Termux

```bash
pkg update && pkg upgrade
pkg install python exiftool
