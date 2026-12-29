#!/usr/bin/env python3
"""Which must-review files did nobody review? For /vet-plugin.

Usage: python3 -I coverage.py <scan.json> <must.txt> <reviewed.txt>     (one path per line)

Prints each must-review path that no reviewer listed, or that scan.py says cannot be read as text.
Prints nothing when everything was reviewed.
"""

import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves it out

from scan import visible  # noqa: E402

PAGEABLE = {"oversized", "long-lines"}  # a reviewer can still read these in full, piece by piece


def read_paths(path):
    with open(path, encoding="utf-8", newline="\n") as f:  # a carriage return can be part of a name
        return {os.path.normpath(line.removesuffix("\n")) for line in f if line.strip()}


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as f:
        unreviewable = json.load(f)["unreviewable"]
    # scan.py writes invisible characters as <U+200B> and `find` does not, so compare that spelling.
    must = Counter(map(visible, read_paths(sys.argv[2])))
    if not must:
        print("coverage.py: the must-review list is empty", file=sys.stderr)
        sys.exit(2)
    reviewed = set(map(visible, read_paths(sys.argv[3])))
    unreadable = {entry["path"] for entry in unreviewable if entry["reason"] not in PAGEABLE}
    ambiguous = {path for path, names in must.items() if names > 1}  # two files shown the same way
    # A line break splits a name into other names, so such a file is reported wherever it is.
    unlistable = {entry["path"] for entry in unreviewable if entry["reason"] == "control-in-name"}
    for path in sorted(unlistable | must.keys() - (reviewed - unreadable - ambiguous)):
        print(path)


if __name__ == "__main__":
    main()
