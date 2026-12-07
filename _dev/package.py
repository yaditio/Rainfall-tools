"""Build the installable Rainfall Tools plugin zip.

Run with::

    _dev\\qgis_python.ps1 -Script "_dev\\package.py"

Writes ``dist/rainfall_tools-<version>.zip`` containing the ``rainfall_tools``
folder (no ``__pycache__``, no tests) plus ``metadata.txt`` inside it, ready
for *Plugins → Manage and Install Plugins → Install from ZIP*.
"""

from __future__ import annotations

import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(HERE)
PLUGIN_DIR = os.path.join(PROJECT_ROOT, "rainfall_tools")
DIST_DIR = os.path.join(PROJECT_ROOT, "dist")

#: Files and folders that never ship inside the zip.
EXCLUDED_NAMES = {"__pycache__", "tests"}

#: Top-level files inside the plugin folder that ship in the zip.
INCLUDED_SUFFIXES = (".py", ".txt", ".svg", ".zip")

#: Extensionless files inside the plugin folder that ship in the zip.
INCLUDED_NAMES = {"LICENSE"}


def read_version() -> str:
    """Read the version from ``metadata.txt``."""
    path = os.path.join(PLUGIN_DIR, "metadata.txt")
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip().startswith("version="):
                return line.split("=", 1)[1].strip()
    raise RuntimeError("version= not found in metadata.txt")


def collect_files() -> list[tuple[str, str]]:
    """Return ``(absolute_path, arcname)`` pairs for every shipped file."""
    pairs: list[tuple[str, str]] = []
    for root, dirs, files in os.walk(PLUGIN_DIR):
        dirs[:] = [d for d in dirs if d not in EXCLUDED_NAMES]
        for name in sorted(files):
            if name.endswith(".pyc"):
                continue
            if not name.endswith(INCLUDED_SUFFIXES) and name not in INCLUDED_NAMES:
                continue
            absolute = os.path.join(root, name)
            arcname = os.path.join(
                "rainfall_tools", os.path.relpath(absolute, PLUGIN_DIR)
            )
            pairs.append((absolute, arcname.replace(os.sep, "/")))
    return pairs


def main() -> int:
    version = read_version()
    os.makedirs(DIST_DIR, exist_ok=True)
    zip_path = os.path.join(DIST_DIR, f"rainfall_tools-{version}.zip")

    pairs = collect_files()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for absolute, arcname in pairs:
            archive.write(absolute, arcname)

    print(f"PACKAGED: {zip_path}")
    print(f"  files: {len(pairs)}")
    print(f"  version: {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
