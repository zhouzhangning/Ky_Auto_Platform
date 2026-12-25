"""Offline checks for ship.probe. Run with python -B -m unittest test_contract."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import ship


MERGE = "ab" * 20
HEAD = "cd" * 20
WORKER = f"verify-live worker:demo {MERGE}"
PAGES = f"verify-live pages:demo {MERGE}"
ACTIONS = "repos/org/app/actions"
SEARCH = f"{ACTIONS}/workflows/deploy.yml/runs"


def run_record(run_id=123, *, attempt=1, status="completed", conclusion="success"):
    return {
        "id": run_id,
        "run_attempt": attempt,
        "path": ".github/workflows/deploy.yml",
        "event": "push",
        "head_branch": "main",
        "head_sha": MERGE,
        "status": status,
        "conclusion": conclusion,
        "html_url": f"https://github.com/org/app/actions/runs/{run_id}",
    }


def job(*names, result="success", step_result="success"):
    return {
        "name": "Deploy and verify",
        "status": "completed",
        "conclusion": result,
        "steps": [
            {"number": i, "name": name, "status": "completed", "conclusion": step_result}
            for i, name in enumerate(names, start=1)
        ],
    }


class TestReleaseProbe(unittest.TestCase):
    def setUp(self):
        self.task = {
            "repo": "org/app",
            "workflow": "deploy.yml",
            "base": "main",
            "targets": ["worker:demo", "pages:demo"],
            "merge": MERGE,
            "pr": 42,
            "head": HEAD,
        }
        self.runs = [run_record()]
        self.attempt_jobs = {1: [job(WORKER), job(PAGES)]}
        self.requests = []
        api = patch.object(ship, "api", side_effect=self.respond)
        self.addCleanup(api.stop)
        api.start()

    def respond(self, path):
        url = urlsplit(path)
        self.assertFalse(url.netloc, "Expected a repository API path")
        query = parse_qs(url.query)
        self.requests.append(url.path)
        if url.path == SEARCH:
            self.assertEqual(query.get("branch"), ["main"])
            self.assertEqual(query.get("event"), ["push"])
            self.assertEqual(query.get("head_sha"), [MERGE])
            return {"total_count": len(self.runs), "workflow_runs": self.runs}
        for run in self.runs:
            endpoint = f"{ACTIONS}/runs/{run['id']}"
            if url.path == endpoint:
                return run
            for attempt, jobs in self.attempt_jobs.items():
                if url.path == f"{endpoint}/attempts/{attempt}/jobs":
                    self.assertEqual(query.get("per_page"), ["100"])
                    records = [
                        dict(j, id=1000 + i, run_id=run["id"], run_attempt=attempt,
                             head_sha=MERGE)
                        for i, j in enumerate(jobs)
                    ]
                    return {"total_count": len(records), "jobs": records}
        self.fail(f"Unexpected API request: {path}")

    def test_skipped_workflow_is_not_a_verified_release(self):
        self.runs = [run_record(conclusion="skipped")]
        self.assertEqual(ship.probe(self.task), "SKIPPED")

    def test_missing_push_run_waits_without_claiming_success(self):
        self.runs = []
        self.assertEqual(ship.probe(self.task), "WAIT_RUN")
        self.assertIn(SEARCH, self.requests)

    def test_multiple_matching_runs_do_not_pick_the_newest(self):
        self.runs = [run_record(124), run_record(123)]
        self.assertEqual(ship.probe(self.task), "AMBIGUOUS")

    def test_running_or_queued_is_not_failure(self):
        for status in ("queued", "in_progress"):
            with self.subTest(status=status):
                self.runs = [run_record(status=status, conclusion=None)]
                task = dict(self.task)
                self.assertEqual(ship.probe(task), "RUNNING")
                self.assertEqual(task["run_id"], 123)

    def test_failed_run_overrides_successful_steps(self):
        for conclusion in ("failure", "cancelled", "timed_out"):
            with self.subTest(conclusion=conclusion):
                self.runs = [run_record(conclusion=conclusion)]
                self.assertEqual(ship.probe(dict(self.task)), "FAILED")

    def test_proof_for_each_target_tracks_merge_and_attempt(self):
        self.assertEqual(ship.probe(self.task), "VERIFIED")
        self.assertIn(SEARCH, self.requests)
        self.assertEqual(self.task["run_id"], 123)
        self.assertEqual(self.task["attempt"], 1)

    def test_both_proofs_in_one_successful_job(self):
        self.attempt_jobs[1] = [job("Build", WORKER, PAGES)]
        self.assertEqual(ship.probe(self.task), "VERIFIED")

    def test_green_workflow_without_complete_live_proofs(self):
        cases = {
            "no jobs": [],
            "checks only": [job("Test", "Dry run")],
            "pages missing": [job(WORKER)],
            "worker missing": [job(PAGES)],
            "duplicate worker": [job(WORKER, WORKER)],
            "skipped step": [job(WORKER), job(PAGES, step_result="skipped")],
            "failed step": [job(WORKER), job(PAGES, step_result="failure")],
            "failed job": [job(WORKER), job(PAGES, result="failure")],
            "job name only": [job(WORKER), dict(job("Check"), name=PAGES)],
        }
        for reason, jobs in cases.items():
            with self.subTest(reason=reason):
                self.attempt_jobs[1] = jobs
                self.assertEqual(ship.probe(dict(self.task)), "UNVERIFIED")

    def test_step_name_must_be_an_exact_target_and_full_merge_sha(self):
        for wrong in (
            PAGES.replace(MERGE, HEAD),
            PAGES.replace(MERGE, MERGE[:7]),
            PAGES.replace("pages:demo", "pages:demo-stage"),
            "dry-run " + PAGES,
            PAGES + " skipped",
        ):
            with self.subTest(wrong=wrong):
                self.attempt_jobs[1] = [job(WORKER, wrong)]
                self.assertEqual(ship.probe(dict(self.task)), "UNVERIFIED")

    def test_resume_pinned_run_checks_only_current_attempt(self):
        self.task.update(run_id=123, attempt=1)
        self.runs = [run_record(123, attempt=2), run_record(124)]
        self.attempt_jobs[2] = [job(PAGES)]
        self.assertEqual(ship.probe(self.task), "UNVERIFIED")
        self.assertNotIn(SEARCH, self.requests)
        self.assertIn(f"{ACTIONS}/runs/123", self.requests)
        self.assertIn(f"{ACTIONS}/runs/123/attempts/2/jobs", self.requests)
        self.assertEqual(self.task["attempt"], 2)
        self.assertEqual(self.task["run_id"], 123)

    def test_retry_can_verify_after_both_targets_are_rechecked(self):
        self.task.update(run_id=123, attempt=1)
        self.runs = [run_record(attempt=2)]
        self.attempt_jobs[1] = [job(WORKER)]
        self.attempt_jobs[2] = [job(WORKER, PAGES)]
        self.assertEqual(ship.probe(self.task), "VERIFIED")
        self.assertEqual(self.task["attempt"], 2)

    def test_resume_after_network_failure_does_not_search_again(self):
        with TemporaryDirectory() as folder, patch.object(ship, "HOME", Path(folder).resolve()):
            work = ship.HOME / "work" / "t-0123456789ab"
            task = dict(self.task, work=str(work), state="WAIT_RUN")
            ship.pin(task)
            def interrupt(path):
                if "/attempts/" in path:
                    raise ship.Stop("offline")
                return self.respond(path)
            with patch.object(ship, "api", side_effect=interrupt), self.assertRaises(ship.Stop):
                ship.watch(work, 0)
            self.assertEqual(ship.load_task(work)["run_id"], 123)
            self.assertEqual(ship.load_task(work)["state"], "UNKNOWN")
            self.requests.clear()
            with patch.object(ship, "echo"):
                self.assertEqual(ship.watch(work, 0), 0)
            self.assertNotIn(SEARCH, self.requests)
            self.assertEqual(ship.load_task(work)["state"], "VERIFIED")

    def test_thirty_local_profiles_no_overlapping_targets(self):
        with TemporaryDirectory() as folder, patch.object(ship, "HOME", Path(folder).resolve()), \
                patch.object(ship, "root_at", side_effect=lambda p: p), \
                patch.object(ship, "common", side_effect=lambda p: p / ".git"), \
                patch.object(ship, "git", return_value=""), \
                patch.object(ship, "remote_repo", side_effect=lambda p, r: "org/" + p.name):
            def register(index, target):
                ship.bind(ship.HOME / f"app{index}", f"org/app{index}", "origin", "main",
                          "ship.yml", [target])
            for index in range(30):
                register(index, f"worker:demo-{index}")
            with self.assertRaises(ship.Stop):
                register(31, "worker:demo-1")
            self.assertEqual(len(ship.registry()), 30)

    def test_reject_custom_remote_and_credential_urls(self):
        self.assertEqual(ship.parse_remote("git@github.com:Org/App.git"), "org/app")
        self.assertEqual(ship.parse_remote("https://github.com/Org/App"), "org/app")
        for value in ("https://user@github.com/org/app", "file:///tmp/fake", "https://github.com.evil/org/app"):
            with self.assertRaises(ship.Stop):
                ship.parse_remote(value)


if __name__ == "__main__":
    unittest.main()
