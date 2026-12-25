"""Offline tests for GitHub remote discovery, including aliases and redaction."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import backend
import desktop_core as ui
import ship


class TestRemotes(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory(prefix="Relay-remotes-"))).resolve()
        self.root = base / "中文目录"
        self.root.mkdir()
        empty = base / "empty"
        empty.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_TEMPLATE_DIR=str(empty), GIT_TERMINAL_PROMPT="0")
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch.object(ship, "HOME", base / "data"))
        self.enterContext(patch.object(ship, "api", side_effect=AssertionError("unexpected network")))
        self.git("init", "-b", "main")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def discover(self):
        config = self.root / ".git" / "config"
        before = config.read_bytes()
        reply = backend.process({"id": 1, "action": "remotes", "data": {"root": str(self.root)}})
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(reply["result"]["root"], str(self.root))
        self.assertEqual(config.read_bytes(), before)
        self.assertFalse((self.root / ".git" / "FETCH_HEAD").exists())
        return reply["result"]["remotes"]

    def test_empty_and_single_non_origin(self):
        self.assertEqual(self.discover(), [])
        self.git("remote", "add", "upstream", "git@github.com:Org/Tool.git")
        self.assertEqual(self.discover(), [{"name": "upstream", "repo": "org/tool", "error": ""}])
        self.assertFalse(ship.HOME.exists())

    def test_multiple_aliases_and_recheck_before_bind(self):
        for name, url in (("origin", "https://github.com/Org/A.git"),
                          ("team.dev", "git@github.com:Org/B.git"),
                          ("team/release", "ssh://git@github.com/Org/C.git")):
            self.git("remote", "add", name, url)
        by_name = {r["name"]: r["repo"] for r in self.discover()}
        self.assertEqual(by_name, {"origin": "org/a", "team.dev": "org/b", "team/release": "org/c"})
        info = ui.handle("info", {"root": str(self.root), "remote": "team/release"})
        self.assertEqual(info["repo"], "org/c")
        self.git("remote", "set-url", "team/release", "https://github.com/org/other")
        workflow = self.root / ".github" / "workflows" / "deploy.yml"
        workflow.parent.mkdir(parents=True)
        workflow.write_text("name: Fixture", encoding="utf-8")
        with self.assertRaisesRegex(ship.Stop, "不一致"):
            ui.handle("bind", dict(root=str(self.root), remote="team/release", repo=info["repo"],
                                   workflow=workflow.name, base="main", targets=["worker:example"]))
        self.assertFalse(ship.HOME.exists())

    def test_rejects_inconsistent_mirror_and_multiple_urls(self):
        for key in ("mismatch", "many", "mirror", "valid"):
            self.git("remote", "add", key, "https://github.com/example/repo.git")
        self.git("remote", "set-url", "--push", "mismatch", "git@github.com:another/repo.git")
        self.git("remote", "set-url", "--add", "many", "https://github.com/example/second")
        self.git("config", "remote.mirror.mirror", "true")
        rows = {r["name"]: r for r in self.discover()}
        self.assertEqual(rows["valid"]["repo"], "example/repo")
        for key, message in (("mismatch", "同一仓库"), ("many", "唯一"), ("mirror", "镜像")):
            self.assertFalse(rows[key]["repo"])
            self.assertIn(message, rows[key]["error"])

    def test_no_raw_url_or_token_in_discovery(self):
        token = "ghp_" + "testOnlyPlaceholder"
        for name, url in (("unsafe", f"https://user:{token}@github.com/example/private"),
                          ("unsupported", "https://internal.example.invalid/example/private"),
                          (token, "https://github.com/example/private"),
                          ("fake", "https://github.com/example/" + token)):
            self.git("remote", "add", name, url)
        rows = self.discover()
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r["error"] and not r["repo"] for r in rows))
        payload = json.dumps(rows)
        for secret in (token, "internal.example.invalid", "example/private", "https://user"):
            self.assertNotIn(secret, payload)

    def test_bad_aliases_refused_before_git(self):
        with patch.object(ship, "git") as git:
            for remote in ("--all", "-f", "https://github.com/example/app", "a/../b", "x//y",
                           "team@host", "", "x.lock", "ghp_testOnlyPlaceholder"):
                with self.assertRaisesRegex(ship.Stop, "origin"):
                    ship.remote_repo(self.root, remote)
            git.assert_not_called()

    def test_subdirectory_explains_root_requirement(self):
        sub = self.root / "src"
        sub.mkdir()
        with self.assertRaisesRegex(ship.Stop, "根目录"):
            ui.handle("remotes", {"root": str(sub)})


if __name__ == "__main__":
    unittest.main()
