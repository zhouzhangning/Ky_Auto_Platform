"""Exercise ship.start against real Git worktrees and a private, local file remote."""

import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import ship


def git(cwd, *args):
    result = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, encoding="utf-8"
    )
    return result.stdout.rstrip("\r\n")


class TestLocalWorktrees(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="本地 发布 ", dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        helper = self.base / "helper"
        helper.mkdir()
        empty = self.base / "empty"
        empty.mkdir()
        # Disable inherited Git overrides, hooks, templates, global config and network.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(
            GIT_ALLOW_PROTOCOL="file",
            GIT_TERMINAL_PROMPT="0",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_TEMPLATE_DIR=str(empty),
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="core.hooksPath",
            GIT_CONFIG_VALUE_0=empty.as_posix(),
            GIT_AUTHOR_NAME="Offline fixture",
            GIT_AUTHOR_EMAIL="tester@example.invalid",
            GIT_COMMITTER_NAME="Offline fixture",
            GIT_COMMITTER_EMAIL="tester@example.invalid",
        )
        for mock in (
            patch.dict(os.environ, env, clear=True),
            patch.object(ship, "HOME", helper),
            patch.object(ship, "remote_repo", return_value="org/app"),
            patch.object(ship, "api", side_effect=AssertionError("unexpected GitHub API call")),
        ):
            mock.start()
            self.addCleanup(mock.stop)

        self.bare = self.base / "远程 仓库.git"
        self.writer = self.base / "另一位 开发者"
        self.main = self.base / "主分支 工作区"
        self.root = self.base / "原有 工作区"
        git(self.base, "init", "--bare", "-b", "main", str(self.bare))
        git(self.base, "clone", "--no-local", str(self.bare), str(self.writer))
        self.initial = self.advance("initial")
        git(self.base, "clone", "--no-local", str(self.bare), str(self.main))
        git(self.main, "worktree", "add", "-b", "feature/existing", str(self.root), "main")
        ship.bind(self.root, "org/app", "origin", "main", "deploy.yml", ["worker:one"])

    def advance(self, value):
        (self.writer / "version.txt").write_text(value, encoding="utf-8")
        git(self.writer, "add", "version.txt")
        git(self.writer, "commit", "-m", value)
        git(self.writer, "push", "origin", "HEAD:refs/heads/main")
        return git(self.writer, "rev-parse", "HEAD")

    def new_task(self, sha):
        task = ship.start(self.root)
        work = Path(task["work"])
        self.assertTrue(work.is_absolute())
        self.assertTrue(work.resolve().is_relative_to(self.base))
        self.assertNotIn(work.resolve(), (self.root, self.main))
        self.assertEqual(task["start"], sha)
        self.assertEqual(git(work, "rev-parse", "HEAD"), sha)
        self.assertEqual(git(work, "branch", "--show-current"), task["branch"])
        self.assertNotIn(task["branch"], ("", "main", "feature/existing"))
        self.assertEqual(git(work, "status", "--porcelain"), "")
        self.assertEqual(ship.load_task(work), task)
        return task, work

    def test_submit_and_resume_without_second_write(self):
        task, work = self.new_task(self.initial)
        with self.assertRaises(ship.Stop):
            ship.submit(work)
        (work / "version.txt").write_text("review me", encoding="utf-8")
        with self.assertRaises(ship.Stop):
            ship.submit(work)
        git(work, "add", "version.txt")
        git(work, "commit", "-m", "Review isolated change")
        head = git(work, "rev-parse", "HEAD")
        requests = []
        def mock_api(path, body=None):
            requests.append((path, body))
            if path == "repos/org/app":
                return {"full_name": "org/app", "archived": False}
            if path.endswith("/actions/workflows/deploy.yml"):
                return {"path": ".github/workflows/deploy.yml", "state": "active"}
            if "/pulls?" in path:
                return []
            if path.endswith("/pulls"):
                self.assertEqual(body["head"], task["branch"])
                self.assertEqual(body["base"], "main")
                return {"number": 32}
            self.fail(path)

        with patch.object(ship, "api", side_effect=mock_api), patch.object(
                ship, "read_pr", return_value={"state":"OPEN", "headRefOid":head}):
            t = ship.submit(work)
            self.assertEqual(git(self.bare, "rev-parse", "refs/heads/main"), self.initial)
            self.assertEqual(git(self.bare, "rev-parse", "refs/heads/" + task["branch"]), head)
            self.assertEqual(t["pr"], 32)
            self.assertEqual(t["head"], head)
            with patch.object(ship, "read_pr", return_value={"state":"OPEN", "headRefOid":head}):
                self.assertEqual(ship.submit(work)["pr"], 32)
                self.assertEqual(ship.refresh(ship.load_task(work)), "WAIT_REVIEW")
            with patch.object(ship, "read_pr", return_value={"state":"MERGED", "headRefOid":"0"*40}):
                self.assertEqual(ship.refresh(t), "CHANGED")
            merged = {"state": "MERGED", "headRefOid": head, "mergeCommit": None}
            with patch.object(ship, "read_pr", return_value=merged):
                self.assertEqual(ship.refresh(t), "WAIT_COMMIT")
                merged["mergeCommit"] = {"oid":"f" * 40}
                with patch.object(ship, "probe", return_value="RUNNING"):
                    self.assertEqual(ship.refresh(t), "RUNNING")
                    self.assertEqual(t["merge"], "f" * 40)
            self.assertEqual(len([body for _, body in requests if body]), 1)
        self.advance("conflicting base")
        with self.assertRaisesRegex(ship.Stop, "基线"):
            ship.submit(work)

    def test_fetch_fresh_main_independent_tasks_and_resume_without_overwriting(self):
        original = self.root / "version.txt"
        original.write_text("staged", encoding="utf-8")
        git(self.root, "add", "version.txt")
        original.write_text("unstaged", encoding="utf-8")
        extra = self.root / "草稿 留存.txt"
        extra.write_bytes(b"private draft")
        before = git(self.root, "status", "--porcelain")

        first_sha = self.advance("upstream-one")
        first, first_work = self.new_task(first_sha)
        self.assertFalse((first_work / extra.name).exists())
        draft = first_work / "pending.txt"
        draft.write_bytes(b"first unfinished task")

        second_sha = self.advance("upstream-two")
        second, second_work = self.new_task(second_sha)
        self.assertNotEqual(first_work, second_work)
        self.assertNotEqual(first["branch"], second["branch"])
        self.assertFalse((second_work / draft.name).exists())
        worktrees = git(self.main, "worktree", "list", "--porcelain")
        self.assertEqual(ship.start(first_work), first)
        self.assertEqual(ship.load_task(first_work), first)
        self.assertEqual(git(self.main, "worktree", "list", "--porcelain"), worktrees)
        self.assertEqual(git(first_work, "rev-parse", "HEAD"), first_sha)
        self.assertEqual(draft.read_bytes(), b"first unfinished task")

        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/existing")
        self.assertEqual(git(self.main, "branch", "--show-current"), "main")
        for work in (self.root, self.main):
            self.assertEqual(git(work, "rev-parse", "HEAD"), self.initial)
            self.assertEqual(git(work, "rev-parse", "refs/remotes/origin/main"), self.initial)
        self.assertEqual(git(self.main, "status", "--porcelain"), "")
        self.assertEqual(git(self.root, "status", "--porcelain"), before)
        self.assertEqual(git(self.root, "show", ":version.txt"), "staged")
        self.assertEqual(original.read_text(encoding="utf-8"), "unstaged")
        self.assertEqual(extra.read_bytes(), b"private draft")
        self.assertEqual(git(self.bare, "rev-parse", "refs/heads/main"), second_sha)
        self.assertEqual(git(self.bare, "for-each-ref", "--format=%(refname)", "refs/heads"),
                         "refs/heads/main")

    def test_manage_own_repository_and_resume_by_task_id(self):
        import desktop_core as ui

        latest = self.advance("fresh version")
        with patch.object(ship, "HOME", self.root):
            ship.bind(self.root, "org/app", "origin", "main", "deploy.yml", ["worker:one"])
            row = ui.handle("start", dict(repo="org/app", version="v1.0.1", title="自管理"))
            work = Path(row["work"])
            self.assertEqual(work.parent, self.root.parent / (self.root.name + ".relay-work"))
            self.assertFalse((self.root / "work").exists())
            self.assertEqual(git(work, "rev-parse", "HEAD"), latest)
            self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.initial)
            task = {"id": row["id"]}

        # A new desktop session can find the task from its persisted id alone.
        with patch.object(ship, "HOME", self.root):
            self.assertEqual(ui.handle("snapshot", {})["tasks"][0]["work"], str(work))
            self.assertEqual(ui.handle("inspect", task)["head"], latest)
            self.assertEqual(ui.handle("status", task)["state"], "READY")
            self.assertEqual(ui.handle("edit", dict(task, notes="再次打开"))["notes"], "再次打开")
            self.assertEqual(ship.start(work)["notes"], "再次打开")
            self.assertTrue(ui.handle("baseline", task)["current"])
            self.assertEqual(git(self.bare, "for-each-ref", "--format=%(refname)", "refs/heads"),
                             "refs/heads/main")
