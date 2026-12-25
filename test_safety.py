"""Offline tests of desktop/CLI safety boundaries. No real git or gh commands."""

import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import ship


class DesktopSafety(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.work = home / "work" / "t-abcdef012345"
        self.work.mkdir(parents=True)
        self.profile = dict(repo="org/app", remote="origin", base="main",
                            root=str(home / "root"), common=str(home / "git"),
                            targets=["worker:test"], workflow="release.yml")
        self.task = dict(self.profile, work=str(self.work), branch="codex/" + self.work.name,
                         state="READY", start="a" * 40)
        self.head = "b" * 40
        self.enterContext(patch.object(ship, "HOME", home))
        self.enterContext(patch.object(ship, "root_at", return_value=self.work))
        self.enterContext(patch.object(ship, "common", return_value=home / "git"))
        self.enterContext(patch.object(ship, "remote_repo", return_value="org/app"))
        self.git = self.enterContext(patch.object(ship, "git", side_effect=self.local))
        self.api = self.enterContext(patch.object(ship, "api", side_effect=self.github))
        self.enterContext(patch.object(ship, "run", side_effect=AssertionError("unexpected process")))
        ship.save(home / "state/projects.json", [self.profile])
        ship.pin(self.task)

    def local(self, work, op, *args):
        if op == "branch":
            return self.task["branch"]
        if op == "status":
            return ""
        if op == "rev-parse":
            return self.head
        if op == "ls-remote":
            return self.task["start"] + "\trefs/heads/main"
        if op == "push":
            self.assertEqual(args[-1], self.head + ":refs/heads/codex/" + self.work.name)
            return ""
        if op == "merge-base":
            return ""
        self.fail(op)

    def github(self, route, body=None):
        self.assertIsNone(body, "Never create a second PR for an existing one")
        if route == "repos/org/app":
            return dict(full_name="org/app", archived=False)
        if route == "repos/org/app/actions/workflows/release.yml":
            return dict(path=".github/workflows/release.yml", state="active")
        self.fail(route)

    def test_environment_honors_only_absolute_ship_home(self):
        with patch.dict(os.environ, SHIP_HOME=str(self.work)):
            self.assertEqual(ship.data_root(), self.work)
        with patch.dict(os.environ, SHIP_HOME="relative"):
            self.assertEqual(ship.data_root(), Path(ship.__file__).resolve().parent)

    def test_reject_modified_branch_even_if_checkout_matches(self):
        for branch in ("main", "codex/t-abcdef012346", "refs/heads/main", "dev"):
            with self.subTest(branch=branch):
                self.task["branch"] = branch
                ship.pin(self.task)
                with self.assertRaises(ship.Stop):
                    ship.submit(self.work)
        self.api.assert_not_called()
        self.git.assert_not_called()

    def test_never_push_if_task_branch_is_also_registered_baseline(self):
        self.profile["base"] = self.task["branch"]
        self.task.update(self.profile)
        ship.save(ship.HOME / "state/projects.json", [self.profile])
        ship.pin(self.task)
        with self.assertRaises(ship.Stop):
            ship.submit(self.work)
        self.api.assert_not_called()
        self.git.assert_not_called()

    def test_reject_modified_path_or_profile_before_network(self):
        for changes in (dict(work=str(self.work.parent)), dict(targets=["worker:other"]),
                        dict(repo="elsewhere/app"), dict(start="not-a-commit")):
            with self.subTest(changes=changes):
                ship.save(ship.record(self.work), dict(self.task, **changes))
                with self.assertRaises(ship.Stop):
                    ship.submit(self.work)
        self.api.assert_not_called()
        self.git.assert_not_called()

    def test_local_head_changed_after_confirmation(self):
        with self.assertRaisesRegex(ship.Stop, "本地提交"):
            ship.submit(self.work, expected_head="c" * 40)
        self.api.assert_not_called()
        self.assertFalse(any(call.args[1] == "push" for call in self.git.call_args_list))

    def test_nested_task_lock_and_independent_submit_lock(self):
        with ship.locked(self.work.name), ship.locked("submit-" + self.work.name):
            with self.assertRaisesRegex(ship.Stop, "已有操作"):
                ship.submit(self.work)
        self.api.assert_not_called()
        self.git.assert_not_called()

    def test_retry_after_interrupted_push_with_open_pr(self):
        old = "c" * 40
        self.task.update(pr=12, head=old, state="WAIT_REVIEW")
        ship.pin(self.task)
        def disconnected(work, op, *args):
            if op == "push":
                raise ship.Stop("offline")
            return self.local(work, op, *args)

        prior = dict(state="OPEN", headRefOid=old)
        new = dict(state="OPEN", headRefOid=self.head)
        with patch.object(ship, "read_pr", side_effect=[prior, prior, new, new]):
            with patch.object(ship, "git", side_effect=disconnected):
                with self.assertRaisesRegex(ship.Stop, "offline"):
                    ship.submit(self.work, self.head)
            self.assertEqual(ship.load_task(self.work)["state"], "PUSH_UNCERTAIN")
            t = ship.submit(self.work, self.head)
            self.assertEqual((t["head"], t["pr"], t["state"]), (self.head, 12, "WAIT_REVIEW"))
            self.assertNotIn("previous_head", t)
            ship.submit(self.work, self.head)
        self.assertEqual(sum(c.args[1] == "push" for c in self.git.call_args_list), 1)

    def test_unknown_remote_head_stops_retry(self):
        ship.pin(dict(self.task, pr=12, head=self.head, previous_head="c" * 40,
                      state="PUSH_UNCERTAIN"))
        with patch.object(ship, "read_pr", return_value=dict(state="OPEN", headRefOid="d" * 40)):
            with self.assertRaises(ship.Stop):
                ship.submit(self.work, self.head)
        self.assertFalse(any(call.args[1] == "push" for call in self.git.call_args_list))


class QuietCommands(unittest.TestCase):
    def test_pyinstaller_paths_stay_local_to_the_frozen_worker(self):
        root = Path(__file__).resolve().parent
        bundle = root / "bundle"
        system_git = root / "git" / "bin"
        paths = os.pathsep.join(map(str, (bundle, system_git, bundle / "ext")))
        with patch.object(ship.sys, "_MEIPASS", str(bundle), create=True), \
                patch.dict(os.environ, _PYI_ARCHIVE_FILE="ignored", _MEIPASS2="ignored",
                           PYINSTALLER_RESET_ENVIRONMENT="1", PATH=paths, GH_CONFIG_DIR="kept"):
            env = ship.command_env()
            self.assertEqual(env["PATH"], str(system_git))
            self.assertEqual(env["GH_CONFIG_DIR"], "kept")
            self.assertEqual(os.environ["PATH"], paths)
            self.assertFalse(any(k.startswith(("_PYI_", "_MEIPASS", "PYINSTALLER_")) for k in env))

    def test_background_process_has_no_console_or_inherited_git_location(self):
        with patch.dict(os.environ, GIT_DIR="elsewhere", GH_REPO="elsewhere/app"), \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], 0, stdout=b"result", stderr=b"")) as proc:
            self.assertEqual(ship.run(["gh", "--version"]), "result")
        cfg = proc.call_args.kwargs
        self.assertEqual(cfg["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertFalse(cfg["shell"])
        self.assertNotIn("GIT_DIR", cfg["env"])
        self.assertNotIn("GH_REPO", cfg["env"])


if __name__ == "__main__":
    unittest.main()
