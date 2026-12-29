#!/usr/bin/env python3
"""Unit tests for coverage.py. Run: python3 -m unittest test_coverage  (from the scripts/ directory)"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "coverage.py")


class Coverage(unittest.TestCase):
    def run_cli(self, must, reviewed, unreviewable=()):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [os.path.join(tmp, name) for name in ("scan.json", "must.txt", "reviewed.txt")]
            scan = {"unreviewable": [{"path": p, "reason": r} for p, r in unreviewable]}
            for path, text in zip(paths, (json.dumps(scan), "\n".join(must), "\n".join(reviewed)), strict=True):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            return subprocess.run([sys.executable, "-I", SCRIPT, *paths], capture_output=True, text=True)

    def missing(self, *args):
        done = self.run_cli(*args)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_prints_files_nobody_reviewed(self):
        self.assertEqual(self.missing(["a.md", "b.md", "c.md"], ["b.md"]), ["a.md", "c.md"])

    def test_everything_reviewed_prints_nothing(self):
        self.assertEqual(self.missing(["./a.md", "", "b/../b/c.md"], ["a.md", "./b/c.md"]), [])

    def test_a_binary_is_never_reviewed(self):
        self.assertEqual(self.missing(["./b.wasm"], ["./b.wasm"], [("b.wasm", "binary")]), ["b.wasm"])

    def test_paged_through_files_can_be_reviewed(self):
        unreviewable = [("a.js", "long-lines"), ("b.txt", "oversized")]
        self.assertEqual(self.missing(["a.js", "b.txt"], ["a.js", "b.txt"], unreviewable), [])

    def test_invisible_characters_in_a_name_do_not_break_the_match(self):
        name = "a\u200bb.wasm"
        self.assertEqual(self.missing([name], [name], [("a<U+200B>b.wasm", "binary")]), ["a<U+200B>b.wasm"])
        self.assertEqual(self.missing([name], ["a<U+200B>b.wasm"]), [])

    def test_names_that_differ_by_a_space_are_different_files(self):
        self.assertEqual(self.missing(["a.sh", "a.sh "], ["a.sh"]), ["a.sh "])

    def test_a_name_that_spells_out_a_character_is_a_different_file(self):
        names = ["run.sh", "run<U+002E>sh", "run<U+FFFFFF>sh"]
        self.assertEqual(self.missing(names, ["run.sh"]), names[1:])

    def test_two_names_that_are_shown_alike_need_a_closer_look(self):
        names = ["a\u200bb.sh", "a<U+200B>b.sh"]
        self.assertEqual(self.missing(names, names[:1]), ["a<U+200B>b.sh"])

    def test_names_with_line_breaks_are_never_covered(self):
        unreviewable = [("run.sh<U+000A>README.md", "control-in-name")]
        names = ["run.sh", "README.md"]
        self.assertEqual(self.missing(names, names, unreviewable), ["run.sh<U+000A>README.md"])
        self.assertEqual(self.missing([*names, "run.sh\rREADME.md"], names), ["run.sh<U+000D>README.md"])

    def test_empty_must_review_list_is_an_error(self):
        self.assertEqual(self.run_cli(["", " "], []).returncode, 2)


if __name__ == "__main__":
    unittest.main()
