#!/usr/bin/env python3
"""Apply/remove the upstream 8.1.4 reference fix to a click 8.1.3 tree.
Usage: reference_fix.py <core.py> apply|revert"""
import re
import sys
from pathlib import Path

p = Path(sys.argv[1])
s = p.read_text(encoding="utf-8")
mode = sys.argv[2]

RAISE_BLOCK = (
    "\n" + " " * 12 + "if self.multiple and self.is_flag:\n"
    + " " * 16 + "raise TypeError(" + repr("'multiple' is not valid with 'is_flag', use 'count'.") + ")\n"
)
OLD_DEFAULT = " " * 12 + "self.default: t.Union[t.Any, t.Callable[[], t.Any]] = False"
NEW_DEFAULT = (
    " " * 12 + "if multiple:\n"
    + " " * 16 + "self.default = ()\n"
    + " " * 12 + "else:\n"
    + " " * 16 + "self.default = False"
)

if mode == "apply":
    s2 = re.sub(r"\n {12}if self\.multiple and self\.is_flag:\n {16}raise TypeError\([^\n]*use .count.*\)\n", "\n", s, count=1)
    assert s2 != s, "raise-block anchor not found"
    assert s2.count(OLD_DEFAULT) == 1, f"default anchor: {s2.count(OLD_DEFAULT)}"
    s2 = s2.replace(OLD_DEFAULT, NEW_DEFAULT, 1)
elif mode == "revert":
    s2 = s.replace(NEW_DEFAULT, OLD_DEFAULT, 1)
    anchor = "                    raise TypeError(\"'count' is not valid with 'is_flag'.\")\n"
    assert anchor in s2, "revert anchor missing"
    s2 = s2.replace(anchor, anchor + RAISE_BLOCK.lstrip("\n"), 1)
else:
    raise SystemExit("mode must be apply|revert")

p.write_text(s2, encoding="utf-8")
print(f"{mode} ok")
