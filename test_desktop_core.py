"""Offline desktop bridge tests. No real project or account is consulted."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import desktop_core as ui
import ship

ID = "t-112233445566"
BASE = "8" * 40
HEAD = "9" * 40


class DesktopBridgeTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="桌面端 试验 ", dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "用户选定目录" / "团队 应用"
        self.root.mkdir(parents=True)
        (self.root / ".git").mkdir()
        self.workflow = self.root / ".github" / "workflows" / "release.yml"
        self.workflow.parent.mkdir(parents=True)
        self.workflow.write_text("name: release", encoding="utf-8")
        self.p = dict(root=str(self.root), repo="org/app", remote="origin", base="main",
                      common=str(self.root / ".git"), workflow="release.yml", targets=["worker:one"])
        self.work = self.home / "work" / ID
        self.work.mkdir(parents=True)
        self.task = dict(self.p, work=str(self.work), state="READY", branch="codex/" + ID, start=BASE)
        for m in (
            patch.object(ship, "HOME", self.home),
            patch.object(ship, "api", side_effect=AssertionError("no GitHub API")),
            patch.object(ship, "git", side_effect=AssertionError("no Git command")),
        ):
            m.start()
            self.addCleanup(m.stop)
        ship.save(self.home / "state" / "projects.json", [self.p])
        ship.pin(self.task)

    def test_list_edit_rename_compatible_with_cli(self):
        snap = ui.handle("snapshot", {})
        self.assertEqual(snap["projects"][0]["name"], self.root.name)
        self.assertNotIn("common", snap["projects"][0])
        self.assertEqual(snap["tasks"][0]["id"], ID)
        self.assertEqual(snap["tasks"][0]["version"], "")
        self.assertFalse(snap["warnings"])
        ui.handle("rename", {"repo": "ORG/APP", "name": "工具组"})
        self.assertEqual(ship.registry(), [self.p])
        task = ui.handle("edit", dict(id=ID, title="表单", version="v1.2.3", notes="测试\n审核",
                                      state="VERIFIED", repo="wrong", branch="main"))
        self.assertEqual(task["title"], "表单")
        self.assertEqual(task["state"], "READY")
        self.assertEqual(ship.load_task(self.work)["branch"], "codex/" + ID)
        ui.handle("edit", {"id": ID, "notes": "只改备注"})
        snapshot = ui.handle("snapshot", {})
        self.assertEqual(snapshot["projects"][0]["name"], "工具组")
        self.assertEqual(snapshot["tasks"][0]["version"], "v1.2.3")
        self.assertTrue(task["created"].endswith("Z"))
        self.assertTrue(task["updated"].endswith("Z"))
        self.assertEqual(json.loads(json.dumps(snapshot)), snapshot)

    def test_malformed_task_does_not_block_others(self):
        other = self.home / "state/tasks/t-aabbccddeeff.json"
        other.write_text("{", encoding="utf-8")
        (self.home / "state/desktop_names.json").write_text("[]", encoding="utf-8")
        self.task.update(run_id=34, run_url="https://not-authorized.invalid", extra="never expose",
                         pr=42, review_url="file:///secret")
        ship.pin(self.task)
        snap = ui.handle("snapshot", {})
        self.assertEqual(len(snap["warnings"]), 2)
        self.assertEqual(snap["tasks"][0]["id"], ID)
        self.assertEqual(snap["tasks"][0]["run_url"], "https://github.com/org/app/actions/runs/34")
        self.assertEqual(snap["tasks"][0]["review_url"], "https://github.com/org/app/pull/42")
        self.assertNotIn("never expose", json.dumps(snap))

    def test_only_expected_project_actions(self):
        for action, data in [
            ("arbitrary", {}), ("edit", {"id": "../outside"}),
            ("openFolder", {"root": str(self.home)}), ("status", {"id": "not-registered"}),
            ("start", {"repo": "not/registered"}), ("edit", {"id": ID, "version": "A" * 81}),
            ("rename", {"repo": "org/app", "name": ""}), ("bind", {"targets": "a"}),
            ("scan", {"folder": "."}), ("inspect", {"id": None}),
        ]:
            with self.subTest(action=action), self.assertRaises(ship.Stop):
                ui.handle(action, data)
        with patch.object(os, "startfile", create=True) as opener:
            ui.handle("openFolder", {"repo": self.p["repo"]})
            opener.assert_called_once_with(str(self.root))
            ui.handle("openFolder", {"id": ID})
            opener.assert_called_with(str(self.work))
            self.work.rmdir()
            with self.assertRaisesRegex(ship.Stop, "目录"):
                ui.handle("inspect", {"id": ID})

    def test_scan_direct_children_only(self):
        for child in ("nested/folder", "wrong-suffix", "no-git", "other"):
            root = self.root.parent / child
            directory = root / ".github/workflows"
            directory.mkdir(parents=True)
            (directory / ("test.yaml" if child != "wrong-suffix" else "build.txt")).touch()
            if child != "no-git":
                (root / ".git").touch()
        candidates = ui.handle("scan", {"folder": str(self.root.parent)})["candidates"]
        self.assertEqual({c["name"] for c in candidates}, {self.root.name, "other"})
        self.assertEqual(ship.registry(), [self.p])
        with patch.object(ui, "MAX_PROJECTS", 1):
            self.assertEqual(len(ui.handle("scan", {"folder": str(self.root.parent)})["candidates"]), 1)

    def test_info_remote_head_or_fallback(self):
        with patch.object(ship, "info", side_effect=lambda *_: dict(self.p)):
            with patch.object(ship, "git", return_value="refs/remotes/origin/release/stable") as git:
                self.assertEqual(ui.handle("info", self.p)["default_base"], "release/stable")
                git.assert_called_once_with(self.root, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
            with patch.object(ship, "git", side_effect=ship.Stop("No symbolic HEAD")):
                self.assertEqual(ui.handle("info", self.p)["default_base"], "main")

    def test_bind_checks_workflow_and_does_not_mutate_profile(self):
        with patch.object(ship, "bind", return_value=self.p) as bind:
            with self.assertRaises(ship.Stop):
                ui.handle("bind", dict(self.p, workflow="other.yml"))
            with self.assertRaises(ship.Stop):
                ui.handle("bind", dict(self.p, workflow="../../other.yml"))
            bind.assert_not_called()
            project = ui.handle("bind", dict(self.p, name="示例"))
            bind.assert_called_once_with(self.root, "org/app", "origin", "main",
                                         "release.yml", ["worker:one"])
        self.assertEqual(project["name"], "示例")
        self.assertEqual(ship.registry(), [self.p])

    def test_start_and_submission_require_exact_approval(self):
        with patch.object(ship, "start", return_value=self.task) as start:
            task = ui.handle("start", {"repo": self.p["repo"], "title": "刷新", "version": "1.0"})
            start.assert_called_once_with(self.root)
        self.assertEqual(task["version"], "1.0")
        self.assertEqual(task["title"], "刷新")
        with patch.object(ship, "submit", return_value=ship.load_task(self.work)) as submit:
            for msg in (dict(id=ID), dict(id=ID, confirm=1, expected_head=HEAD),
                        dict(id=ID, confirm=True), dict(id=ID, confirm=True, expected_head="abc")):
                with self.assertRaises(ship.Stop):
                    ui.handle("submit", msg)
            submit.assert_not_called()
            ui.handle("submit", dict(id=ID, confirm=True, expected_head=HEAD))
            submit.assert_called_once_with(self.work, expected_head=HEAD)
        with patch.object(ship, "refresh", return_value="WAIT_REVIEW"):
            result = ui.handle("status", {"id": ID})
        self.assertEqual(result["state"], "WAIT_REVIEW")
        self.assertEqual(result["version"], "1.0")

    def test_inspect_file_changes_and_baseline(self):
        with patch.object(ship, "validate_work"):
            with patch.object(ship, "git", side_effect=[
                    HEAD, f"{HEAD}\0标题\0", "A\0目录/二.py\0M\0文件名 空格\0",
                    "? 未跟踪.md\0"]) as git:
                result = ui.handle("inspect", {"id": ID})
                self.assertTrue(result["dirty"])
                self.assertEqual(result["commits"], [{"sha": HEAD, "title": "标题"}])
                self.assertEqual({f["path"]: f["status"] for f in result["files"]},
                                 {"目录/二.py": "A", "文件名 空格": "M", "未跟踪.md": "??"})
                self.assertEqual([c.args[1] for c in git.call_args_list],
                                 ["rev-parse", "log", "diff", "status"])
            with patch.object(ship, "git", return_value=f"{HEAD}\trefs/heads/main") as git:
                result = ui.handle("baseline", {"id": ID})
                self.assertEqual(result["remote_head"], HEAD)
                self.assertFalse(result["current"])
                git.assert_called_once_with(self.work, "ls-remote", "--refs", "--exit-code",
                                            "origin", "refs/heads/main")
            with patch.object(ship, "git", return_value=f"{HEAD}\trefs/heads/other"):
                with self.assertRaises(ship.Stop):
                    ui.handle("baseline", {"id": ID})


if __name__ == "__main__":
    unittest.main()
