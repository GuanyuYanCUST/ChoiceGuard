#!/usr/bin/env python3
"""Apply the upstream 3.9.2 reference fix (containment before resolution) to
an aiohttp 3.9.1 tree. Usage: reference_fix.py <aiohttp/web_urldispatcher.py> apply"""
import sys
from pathlib import Path

p = Path(sys.argv[1])
s = p.read_text(encoding="utf-8")

OLD_A = """        if append_version:
            try:
                filepath = self._directory.joinpath(filename).resolve()
                if not self._follow_symlinks:
                    filepath.relative_to(self._directory)
            except (ValueError, FileNotFoundError):"""
NEW_A = """        if append_version:
            unresolved_path = self._directory.joinpath(filename)
            try:
                if self._follow_symlinks:
                    normalized_path = Path(os.path.normpath(unresolved_path))
                    normalized_path.relative_to(self._directory)
                    filepath = normalized_path.resolve()
                else:
                    filepath = unresolved_path.resolve()
                    filepath.relative_to(self._directory)
            except (ValueError, FileNotFoundError):"""

OLD_B = """            filepath = self._directory.joinpath(filename).resolve()
            if not self._follow_symlinks:
                filepath.relative_to(self._directory)"""
NEW_B = """            unresolved_path = self._directory.joinpath(filename)
            if self._follow_symlinks:
                normalized_path = Path(os.path.normpath(unresolved_path))
                normalized_path.relative_to(self._directory)
                filepath = normalized_path.resolve()
            else:
                filepath = unresolved_path.resolve()
                filepath.relative_to(self._directory)"""

assert s.count(OLD_A) == 1, f"A anchor: {s.count(OLD_A)}"
assert s.count(OLD_B) == 1, f"B anchor: {s.count(OLD_B)}"
s = s.replace(OLD_A, NEW_A, 1).replace(OLD_B, NEW_B, 1)
if not s.startswith("import os") and "\nimport os\n" not in s:
    s = s.replace("import abc\n", "import abc\nimport os\n", 1)

p.write_text(s, encoding="utf-8")
print("apply ok")
