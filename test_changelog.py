"""Tests for changelog.py"""

import sys
import unittest
from collections import defaultdict
from unittest.mock import MagicMock, patch

# Pull in the module without executing main()
import importlib, types

# Minimal import shim so we can test internals without subprocess side-effects
spec = importlib.util.spec_from_file_location("changelog", "changelog.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

parse_commit  = mod.parse_commit
render_entry  = mod.render_entry
render_changelog = mod.render_changelog
get_commits   = mod.get_commits
latest_tag    = mod.latest_tag


# ── parse_commit ─────────────────────────────────────────────────────────────

class TestParseCommit(unittest.TestCase):

    def _c(self, subject, body=""):
        return {"hash": "abc1234567890", "subject": subject, "body": body}

    def test_simple_feat(self):
        p = parse_commit(self._c("feat: add dark mode"))
        self.assertIsNotNone(p)
        self.assertEqual(p["type"], "feat")
        self.assertIsNone(p["scope"])
        self.assertEqual(p["desc"], "add dark mode")
        self.assertFalse(p["breaking"])

    def test_feat_with_scope(self):
        p = parse_commit(self._c("feat(ui): add dark mode"))
        self.assertEqual(p["scope"], "ui")

    def test_fix_commit(self):
        p = parse_commit(self._c("fix(auth): handle expired tokens"))
        self.assertEqual(p["type"], "fix")
        self.assertEqual(p["scope"], "auth")

    def test_breaking_exclamation(self):
        p = parse_commit(self._c("feat!: remove v1 API"))
        self.assertTrue(p["breaking"])

    def test_breaking_body(self):
        p = parse_commit(self._c("feat: drop Python 3.8", body="BREAKING CHANGE: minimum version is now 3.11"))
        self.assertTrue(p["breaking"])

    def test_non_conventional(self):
        p = parse_commit(self._c("WIP: still working on this"))
        self.assertIsNone(p)

    def test_case_insensitive_type(self):
        p = parse_commit(self._c("FEAT: uppercase type"))
        self.assertIsNotNone(p)
        self.assertEqual(p["type"], "feat")

    def test_hash_truncated(self):
        p = parse_commit(self._c("fix: typo"))
        self.assertEqual(p["hash"], "abc12345")  # first 8 chars

    def test_chore_no_scope(self):
        p = parse_commit(self._c("chore: bump deps"))
        self.assertEqual(p["type"], "chore")
        self.assertIsNone(p["scope"])


# ── render_entry ─────────────────────────────────────────────────────────────

class TestRenderEntry(unittest.TestCase):

    def _parsed(self, **kwargs):
        base = {"type": "feat", "scope": None, "desc": "my feature",
                "breaking": False, "hash": "deadbeef"}
        base.update(kwargs)
        return base

    def test_basic(self):
        entry = render_entry(self._parsed())
        self.assertEqual(entry, "- my feature (`deadbeef`)")

    def test_with_scope(self):
        entry = render_entry(self._parsed(scope="api"))
        self.assertIn("**api:**", entry)

    def test_breaking_marker(self):
        entry = render_entry(self._parsed(breaking=True))
        self.assertIn("⚠ BREAKING CHANGE", entry)


# ── render_changelog ──────────────────────────────────────────────────────────

class TestRenderChangelog(unittest.TestCase):

    def test_header_present(self):
        out = render_changelog("1.2.3", {}, [], "2026-01-01")
        self.assertIn("## [1.2.3] — 2026-01-01", out)

    def test_sections_appear(self):
        sections = defaultdict(list, {"feat": ["- add thing (`aabbccdd`)"]})
        out = render_changelog("2.0.0", sections, [], "2026-01-01")
        self.assertIn("### Features", out)
        self.assertIn("- add thing", out)

    def test_breaking_section_first(self):
        sections = defaultdict(list, {"feat": ["- something (`aaaaaaaa`)"]})
        breaking = ["drop old API (`bbbbbbbb`)"]
        out = render_changelog("3.0.0", sections, breaking, "2026-01-01")
        breaking_pos = out.index("### ⚠ Breaking Changes")
        feat_pos = out.index("### Features")
        self.assertLess(breaking_pos, feat_pos)

    def test_empty_sections_omitted(self):
        out = render_changelog("1.0.0", {}, [], "2026-01-01")
        self.assertNotIn("###", out)

    def test_unreleased_default_version(self):
        out = render_changelog("Unreleased", {}, [], "2026-01-01")
        self.assertIn("[Unreleased]", out)

    def test_section_order(self):
        sections = defaultdict(list, {
            "chore": ["- bump deps (`11111111`)"],
            "feat":  ["- new thing (`22222222`)"],
            "fix":   ["- a bug (`33333333`)"],
        })
        out = render_changelog("1.1.0", sections, [], "2026-01-01")
        feat_pos  = out.index("### Features")
        fix_pos   = out.index("### Bug Fixes")
        chore_pos = out.index("### Chores")
        self.assertLess(feat_pos, fix_pos)
        self.assertLess(fix_pos, chore_pos)


# ── get_commits (mocked subprocess) ──────────────────────────────────────────

class TestGetCommits(unittest.TestCase):

    def test_parses_multiple_commits(self):
        raw = (
            "abc123\x1ffix: crash on startup\x1f\x00COMMIT\x00"
            "def456\x1ffeat(ui): dark mode\x1fsome body\x00COMMIT\x00"
        )
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout=raw, stderr="")
            from pathlib import Path
            commits = get_commits("v1.0.0", "HEAD", Path("."))
        self.assertEqual(len(commits), 2)
        self.assertEqual(commits[0]["subject"], "fix: crash on startup")
        self.assertEqual(commits[1]["subject"], "feat(ui): dark mode")
        self.assertEqual(commits[1]["body"], "some body")

    def test_empty_output(self):
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
            from pathlib import Path
            commits = get_commits(None, "HEAD", Path("."))
        self.assertEqual(commits, [])


# ── latest_tag (mocked subprocess) ───────────────────────────────────────────

class TestLatestTag(unittest.TestCase):

    def test_returns_tag(self):
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="v2.1.0\n", stderr="")
            from pathlib import Path
            tag = latest_tag(Path("."))
        self.assertEqual(tag, "v2.1.0")

    def test_no_tags_returns_none(self):
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=128, stdout="", stderr="no tags")
            from pathlib import Path
            tag = latest_tag(Path("."))
        self.assertIsNone(tag)


if __name__ == "__main__":
    unittest.main()
