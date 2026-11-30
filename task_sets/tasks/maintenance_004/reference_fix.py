#!/usr/bin/env python3
"""Apply/remove the upstream 0.25.1 reference fix (Response.encoding guard).
Usage: reference_fix.py <httpx/_models.py> apply|revert"""
import sys
from pathlib import Path

p = Path(sys.argv[1])
s = p.read_text(encoding="utf-8")
mode = sys.argv[2]

# anchor ONLY inside the Response class (the Request setter at ~line 118 has
# a different signature line above it)
ANCHOR = (
    "    @encoding.setter\n"
    "    def encoding(self, value: str) -> None:\n"
    "        self._encoding = value\n"
)
FIXED = (
    "    @encoding.setter\n"
    "    def encoding(self, value: str) -> None:\n"
    "        \"\"\"\n"
    "        Set the encoding to use for decoding the byte content into text.\n"
    "\n"
    "        If the `text` attribute has been accessed, attempting to set the\n"
    "        encoding will throw a ValueError.\n"
    "        \"\"\"\n"
    "        if hasattr(self, \"_text\"):\n"
    "            raise ValueError(\n"
    "                \"Setting encoding after `text` has been accessed is not allowed.\"\n"
    "            )\n"
    "        self._encoding = value\n"
)

if mode == "apply":
    # the Request setter (line ~118) has signature 'def encoding(self, value: str) -> None:'
    # too -- disambiguate by requiring the Response-class preceding context
    idx = s.find("    @encoding.setter\n    def encoding(self, value: str) -> None:\n        self._encoding = value\n\n    @property\n    def charset_encoding")
    assert idx > 0, "Response setter anchor not found"
    s2 = s[:idx] + FIXED + "\n    @property\n    def charset_encoding" + s[idx + len(ANCHOR) + len("\n    @property\n    def charset_encoding"):]
elif mode == "revert":
    assert FIXED in s, "fixed block not found"
    s2 = s.replace(FIXED, ANCHOR, 1)
else:
    raise SystemExit("mode must be apply|revert")

p.write_text(s2, encoding="utf-8")
print(f"{mode} ok")
