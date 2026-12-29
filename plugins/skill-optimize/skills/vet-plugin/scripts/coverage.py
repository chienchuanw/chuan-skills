#!/usr/bin/env python3
"""Which must-review files did nobody review? For /vet-plugin.

Usage: python3 -I coverage.py <scan.json> <must.txt> <reviewed.txt>     (one path per line)

Prints each must-review path that no reviewer listed, or that scan.py says cannot be read as text.
Prints nothing when everything was reviewed.
"""

import json
import os
import re
import sys

PAGEABLE = {"oversized", "long-lines"}  # a reviewer can still read these in full, piece by piece


def key(path):
    """One spelling per file: scan.py writes invisible characters as <U+200B>, `find` does not."""
    return os.path.normpath(re.sub(r"<U\+([0-9A-F]{4,6})>", lambda m: chr(int(m[1], 16)), path))


def read_paths(path):
    with open(path, encoding="utf-8") as f:
        return {key(line.rstrip("\r\n")) for line in f if line.strip()}


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as f:
        unreviewable = json.load(f)["unreviewable"]
    must, reviewed = read_paths(sys.argv[2]), read_paths(sys.argv[3])
    if not must:
        print("coverage.py: the must-review list is empty", file=sys.stderr)
        sys.exit(2)
    unreadable = {key(entry["path"]) for entry in unreviewable if entry["reason"] not in PAGEABLE}
    for path in sorted(must - (reviewed - unreadable)):
        print("".join(c if c.isprintable() else f"<U+{ord(c):04X}>" for c in path))


if __name__ == "__main__":
    main()
