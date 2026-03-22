"""
tests/test_stream_migration.py
Unit tests for the stream-level migration changes.
"""

import sys
import os
import unittest
from unittest.mock import patch, MagicMock

# Allow imports from project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ---------------------------------------------------------------------------
# Minimal config stub so configuration.get() doesn't fail without config.ini
# ---------------------------------------------------------------------------

class FakeConfig:
    scmcommand = "lscm"
    repo = "https://rtc.example.com/ccm"
    user = "testuser"
    password = "testpass"
    workspace = "TestWorkspace"
    encoding = "utf-8"
    rtcversion = 5
    stored = True
    includecomponentroots = False
    useexistingworkspace = False
    streamtomigrate = "DevStream"
    streamuuid = "_stream-uuid-123"
    previousstream = ""
    initialcomponentbaselines = []
    useprovidedhistory = False
    useautomaticconflictresolution = False
    maxchangesetstoaccepttogether = 10
    workitemprefix = ""
    gitreponame = "DevStream_git"
    directory = "/tmp/test_migration"

    def getlogpath(self, filename):
        return os.path.join("/tmp/test_logs", filename)

    def gethistorypath(self, filename):
        return os.path.join("/tmp/test_history", filename)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestSorter(unittest.TestCase):

    def test_merges_two_component_histories_by_date(self):
        import sorter
        from rtcFunctions import ChangeEntry

        comp_a = [
            ChangeEntry("r1", "Alice", "a@x.com", "2023-01-01 08:00:00", "Fix A1", "CompA"),
            ChangeEntry("r3", "Alice", "a@x.com", "2023-01-03 10:00:00", "Fix A2", "CompA"),
        ]
        comp_b = [
            ChangeEntry("r2", "Bob", "b@x.com", "2023-01-02 09:00:00", "Fix B1", "CompB"),
            ChangeEntry("r4", "Bob", "b@x.com", "2023-01-04 11:00:00", "Fix B2", "CompB"),
        ]

        result = sorter.tosortedlist({"CompA": comp_a, "CompB": comp_b})

        self.assertEqual(len(result), 4)
        self.assertEqual([e.revision for e in result], ["r1", "r2", "r3", "r4"])

    def test_empty_histories(self):
        import sorter
        result = sorter.tosortedlist({})
        self.assertEqual(result, [])

    def test_single_component(self):
        import sorter
        from rtcFunctions import ChangeEntry

        entries = [
            ChangeEntry("r1", "Alice", "a@x.com", "2023-01-01 08:00:00", "First", "CompA"),
            ChangeEntry("r2", "Alice", "a@x.com", "2023-01-02 08:00:00", "Second", "CompA"),
        ]
        result = sorter.tosortedlist({"CompA": entries})
        self.assertEqual([e.revision for e in result], ["r1", "r2"])


class TestChangeEntry(unittest.TestCase):

    def setUp(self):
        from rtcFunctions import ChangeEntry
        self.entry = ChangeEntry("_abc123", "Dev User", "dev@example.com",
                                 "2024-03-15 14:30:00", "Fixed login bug", "AuthComponent")

    def test_initial_state_is_unaccepted(self):
        self.assertFalse(self.entry.isAccepted())

    def test_set_accepted(self):
        self.entry.setAccepted()
        self.assertTrue(self.entry.isAccepted())

    def test_set_unaccepted(self):
        self.entry.setAccepted()
        self.entry.setUnaccepted()
        self.assertFalse(self.entry.isAccepted())

    def test_getgitauthor(self):
        author = self.entry.getgitauthor()
        self.assertIn("Dev User", author)
        self.assertIn("dev@example.com", author)

    def test_tostring(self):
        s = self.entry.tostring()
        self.assertIn("AuthComponent", s)
        self.assertIn("_abc123"[:8], s)


class TestGetChangeEntriesToAccept(unittest.TestCase):

    def _make_entries(self, specs):
        from rtcFunctions import ChangeEntry
        return {rev: ChangeEntry(rev, "A", "a@b.com", date, "msg", comp)
                for rev, date, comp in specs}

    def test_no_history_sorts_by_date(self):
        from rtcFunctions import ImportHandler
        entries = self._make_entries([
            ("r1", "2023-01-03 10:00:00", "C"),
            ("r2", "2023-01-01 08:00:00", "A"),
            ("r3", "2023-01-02 09:00:00", "B"),
        ])
        result = ImportHandler.getchangeentriestoaccept(entries, None)
        self.assertEqual([e.revision for e in result], ["r2", "r3", "r1"])

    def test_with_history_uses_component_order(self):
        from rtcFunctions import ImportHandler
        entries = self._make_entries([
            ("r1", "2023-01-01 08:00:00", "C"),
            ("r2", "2023-01-02 09:00:00", "A"),
            ("r3", "2023-01-03 10:00:00", "B"),
        ])
        # history dict: component → ordered list of revision UUIDs
        history = {
            "C": ["r1"],
            "A": ["r2"],
            "B": ["r3"],
        }
        result = ImportHandler.getchangeentriestoaccept(entries, history)
        # All three should appear; order is interleaved by date
        revs = [e.revision for e in result]
        self.assertIn("r1", revs)
        self.assertIn("r2", revs)
        self.assertIn("r3", revs)


class TestStreamLevelCollection(unittest.TestCase):
    """
    Tests that getallchangeentriesforstream() merges all components
    into one deduplicated, date-sorted list.
    """

    @patch('configuration.get')
    @patch('shell.execute')
    @patch('rtcFunctions.ImportHandler._parsechangeentries')
    def test_deduplicates_shared_changesets(self, mock_parse, mock_exec, mock_cfg):
        from rtcFunctions import ImportHandler, ChangeEntry, ComponentBaseLineEntry

        mock_cfg.return_value = FakeConfig()
        mock_exec.return_value = 0

        # Two components share revision "r2"
        comp_a_changes = [
            ChangeEntry("r1", "A", "a@b.com", "2023-01-01 00:00:00", "msg", "CompA"),
            ChangeEntry("r2", "B", "b@b.com", "2023-01-02 00:00:00", "shared", "CompA"),
        ]
        comp_b_changes = [
            ChangeEntry("r2", "B", "b@b.com", "2023-01-02 00:00:00", "shared", "CompB"),
            ChangeEntry("r3", "C", "c@b.com", "2023-01-03 00:00:00", "msg", "CompB"),
        ]
        mock_parse.side_effect = [comp_a_changes, comp_b_changes]

        entries = [
            ComponentBaseLineEntry("_c1", "_b1", "CompA", "Baseline1"),
            ComponentBaseLineEntry("_c2", "_b2", "CompB", "Baseline2"),
        ]

        handler = ImportHandler()
        result = handler.getallchangeentriesforstream(entries)

        # r2 should appear only once (deduplicated)
        revisions = [e.revision for e in result]
        self.assertEqual(len(revisions), 3)
        self.assertEqual(revisions.count("r2"), 1)
        # Sorted by date
        self.assertEqual(revisions, ["r1", "r2", "r3"])


if __name__ == '__main__':
    unittest.main()
