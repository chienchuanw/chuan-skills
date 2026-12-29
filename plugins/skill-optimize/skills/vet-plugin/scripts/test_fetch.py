#!/usr/bin/env python3
"""Unit tests for fetch.sh. A local repository stands in for GitHub through git's insteadOf.

Run: python3 -m unittest test_fetch  (from the scripts/ directory)
"""

import os
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fetch.sh")
URL = "https://github.com/fixture/repo.git"


class Fetch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = os.path.join(self.tmp, "remote", "repo.git")
        os.makedirs(self.repo)
        config = os.path.join(self.tmp, "gitconfig")
        with open(config, "w") as f:
            f.write(
                f'[url "file://{self.tmp}/remote/"]\n\tinsteadOf = https://github.com/fixture/\n'
                "[user]\n\tname = t\n\temail = t@example.com\n"
            )
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": config, "GIT_CONFIG_NOSYSTEM": "1"}
        self.git("init", "-q")
        self.git("config", "uploadpack.allowFilter", "true")
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")
        os.symlink("/etc/passwd", os.path.join(self.repo, "link"))
        self.first = self.commit("one")
        self.second = self.commit("two")
        self.dest = os.path.join(self.tmp, "clone")

    def git(self, *args):
        done = subprocess.run(
            ["git", "-C", self.repo, *args], env=self.env, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def commit(self, text):
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write(text)
        self.git("add", "-A")
        self.git("commit", "-qm", text)
        return self.git("rev-parse", "HEAD")

    def fetch(self, *args):
        return subprocess.run(["bash", SCRIPT, *args], env=self.env, capture_output=True, text=True)

    def content(self):
        with open(os.path.join(self.dest, "a.txt")) as f:
            return f.read()

    def test_prints_the_full_sha_it_checked_out(self):
        done = self.fetch(URL, self.dest)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, self.second), done.stderr)
        self.assertEqual(self.content(), "two")

    def test_checks_out_a_given_commit(self):
        self.assertEqual(self.fetch(URL, self.dest, self.first).stdout.strip(), self.first)
        self.assertEqual(self.content(), "one")

    def test_symlinks_become_plain_files(self):
        self.fetch(URL, self.dest)
        link = os.path.join(self.dest, "link")
        self.assertTrue(os.path.isfile(link) and not os.path.islink(link))

    def test_unknown_commit_fails(self):
        self.assertNotEqual(self.fetch(URL, self.dest, "1" * 40).returncode, 0)
        self.assertFalse(os.path.exists(self.dest), "a failed fetch must not block a retry")

    def test_refuses_other_transports_and_options(self):
        for url in ("ext::sh -c id", f"file://{self.repo}", "http://github.com/a/b", "--upload-pack=id", self.repo):
            done = self.fetch(url, self.dest)
            self.assertEqual(done.returncode, 2, url)
            self.assertFalse(os.path.exists(self.dest))

    def test_refuses_shell_syntax_in_a_url(self):
        for tail in ("r$(id).git", "`id`", "r;id", "a b", "r\n"):
            self.assertIn("characters", self.fetch("https://github.com/o/" + tail, self.dest).stderr, tail)

    def test_refuses_an_option_as_commit(self):
        self.assertEqual(self.fetch(URL, self.dest, "--upload-pack=id").returncode, 2)

    def test_refuses_an_empty_commit(self):
        self.assertEqual(self.fetch(URL, self.dest, "").returncode, 2)

    def test_refuses_an_existing_directory(self):
        os.makedirs(self.dest)
        self.assertEqual(self.fetch(URL, self.dest).returncode, 2)


if __name__ == "__main__":
    unittest.main()
