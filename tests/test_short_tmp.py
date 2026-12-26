"""support.short_tmp: the short-dir choice, with no real /tmp needed."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests import support


class ShortTmp(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.made = []
        real = tempfile.mkdtemp

        def spy(prefix="", dir=None):
            d = real(prefix=prefix, dir=dir)
            self.made.append(d)
            return d
        self.real, self.spy = real, spy

    def test_tmp_refused_falls_to_gettempdir(self):
        gt = os.path.join(self.root, "g")
        os.mkdir(gt)

        def fake(prefix="", dir=None):
            if dir == "/tmp":
                raise PermissionError(dir)
            return self.spy(prefix, dir)
        with mock.patch.dict(os.environ, {"SESSIONVIEW_TEST_SHORT_DIR": ""}), \
                mock.patch.object(tempfile, "mkdtemp", fake), \
                mock.patch.object(tempfile, "gettempdir", return_value=gt):
            d = support.short_tmp("t-", tail="s")
        self.assertEqual(os.path.dirname(d), gt)

    def test_tmp_works_so_nothing_after_it_is_tried(self):
        stand_in = os.path.join(self.root, "t")     # plays /tmp: no real /tmp is written
        gt = os.path.join(self.root, "g")
        os.mkdir(stand_in)
        os.mkdir(gt)
        asked = []

        def fake(prefix="", dir=None):
            asked.append(dir)
            return self.spy(prefix, stand_in if dir == "/tmp" else dir)
        with mock.patch.dict(os.environ, {"SESSIONVIEW_TEST_SHORT_DIR": ""}), \
                mock.patch.object(tempfile, "mkdtemp", fake), \
                mock.patch.object(tempfile, "gettempdir", return_value=gt):
            d = support.short_tmp("t-", tail="s")
        self.assertEqual(asked, ["/tmp"])
        self.assertEqual(os.path.dirname(d), stand_in)

    def test_override_tried_first(self):
        ov = os.path.join(self.root, "ov", "deep")
        with mock.patch.dict(os.environ, {"SESSIONVIEW_TEST_SHORT_DIR": ov}), \
                mock.patch.object(tempfile, "mkdtemp", self.spy):
            d = support.short_tmp("t-", tail="s")
        self.assertEqual(os.path.dirname(d), ov)
        self.assertEqual(len(self.made), 1)

    def test_too_long_skipped_and_removed(self):
        long_base = os.path.join(self.root, "x" * 120)
        short = os.path.join(self.root, "s")
        os.mkdir(short)

        def fake(prefix="", dir=None):
            if dir == "/tmp":
                raise PermissionError(dir)
            return self.spy(prefix, dir)
        with mock.patch.dict(os.environ, {"SESSIONVIEW_TEST_SHORT_DIR": long_base}), \
                mock.patch.object(tempfile, "mkdtemp", fake), \
                mock.patch.object(tempfile, "gettempdir", return_value=short):
            d = support.short_tmp("t-", tail="s")
        self.assertEqual(os.path.dirname(d), short)
        self.assertEqual(len(self.made), 2)
        self.assertFalse(os.path.exists(self.made[0]))
        self.assertTrue(os.path.isdir(d))

    def test_none_fits_raises(self):
        with mock.patch.dict(os.environ, {"SESSIONVIEW_TEST_SHORT_DIR": self.root}), \
                mock.patch.object(tempfile, "mkdtemp", self.spy):
            with self.assertRaises(RuntimeError) as cm:
                support.short_tmp("t-", tail="s" * 200)
        self.assertIn("SESSIONVIEW_TEST_SHORT_DIR", str(cm.exception))
        for d in self.made:
            self.assertFalse(os.path.exists(d))

    def test_a_link_is_measured_where_it_leads(self):
        """tmux binds the resolved path (macOS's /tmp is /private/tmp): a
        candidate that fits only before its links resolve is passed over."""
        root = os.path.realpath(self.root)
        far = os.path.join(root, "x" * 40)
        os.mkdir(far)
        link = os.path.join(root, "l")
        os.symlink(far, link)
        short = os.path.join(root, "s")
        os.mkdir(short)
        tail = "s" * (99 - len(os.fsencode(os.path.join(link, "t-abcdefgh"))))  # 100 unresolved
        self.assertGreater(len(tail), 0, root)

        def fake(prefix="", dir=None):
            if dir == "/tmp":
                raise PermissionError(dir)
            return self.spy(prefix, dir)
        with mock.patch.dict(os.environ, {"SESSIONVIEW_TEST_SHORT_DIR": link}), \
                mock.patch.object(tempfile, "mkdtemp", fake), \
                mock.patch.object(tempfile, "gettempdir", return_value=short):
            d = support.short_tmp("t-", tail=tail)
        self.assertEqual(os.path.dirname(d), short)
        self.assertEqual(os.listdir(far), [])


if __name__ == "__main__":
    unittest.main()
