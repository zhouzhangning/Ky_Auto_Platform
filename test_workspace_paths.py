"""Task location selection and confinement for portable Relay."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import desktop_core as ui
import ship


class WorkspacePaths(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home = self.folder / "发布助手"
        self.home.mkdir()
        self.enterContext(patch.object(ship, "HOME", self.home))
        self.key = "t-abcdef123456"
        self.normal = self.home / "work"
        self.sibling = self.folder / "发布助手.relay-work"

    def test_location_preview_does_not_write(self):
        self.assertEqual(ship.work_parent(self.folder / "其他仓库"), self.normal)
        self.assertEqual(ship.work_parent(str(self.home)), self.sibling)
        self.assertFalse(self.normal.exists())
        self.assertFalse(self.sibling.exists())
        with self.assertRaisesRegex(ship.Stop, "SHIP_HOME"):
            ship.work_parent(self.folder)

    def test_legacy_and_sibling_tasks_coexist(self):
        for key, parent, root in ((self.key, self.normal, self.folder / "旧项目"),
                                  ("t-000000000000", self.sibling, self.home)):
            work = parent / key
            ship.pin(dict(root=str(root), work=str(work)))
        self.assertEqual(ui._work(self.key), self.normal / self.key)
        self.assertEqual(ui._work("t-000000000000"), self.sibling / "t-000000000000")
        self.assertEqual(ship.load_task(ui._work(self.key))["root"], str(self.folder / "旧项目"))

    def test_reject_untrusted_task_paths(self):
        for path in (self.folder / self.key, self.sibling / "sub" / self.key,
                     self.normal / "t-000000000000", self.normal / ".." / "work" / self.key):
            with self.subTest(path=path):
                ship.save(ship.task_file(self.key), dict(root=str(self.home), work=str(path)))
                with self.assertRaises(ship.Stop):
                    ui.handle("status", dict(id=self.key))
        ship.save(ship.task_file(self.key), dict(root=str(self.folder / "旧项目"),
                                                work=str(self.sibling / self.key)))
        with self.assertRaisesRegex(ship.Stop, "外部工作区"):
            ui.handle("status", dict(id=self.key))

    def test_reject_redirected_folders_and_records(self):
        # Model a directory junction without requiring Windows Developer Mode.
        original = Path.resolve
        record = ship.task_file(self.key)

        def redirected(path, *args, **kwargs):
            if path.is_relative_to(self.sibling) or path == record:
                return self.folder / "其他位置" / path.name
            return original(path, *args, **kwargs)

        with patch.object(Path, "resolve", redirected):
            for op, arg in ((ship.work_parent, self.home), (ship.record, self.sibling / self.key),
                            (ship.task_file, self.key)):
                with self.subTest(operation=op), self.assertRaisesRegex(ship.Stop, "跳转"):
                    op(arg)


if __name__ == "__main__":
    unittest.main()
