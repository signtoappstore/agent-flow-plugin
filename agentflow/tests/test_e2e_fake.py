"""The e2e harness (tests/e2e/run.py) answers agentflow-board's reads and writes from the state its fake MCP server uses:
agents write through `transition` and the orchestrator through `sys` since 3.23, so an e2e that only faked MCP tested the
fallback, not the path that runs. No token spent."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "e2e"))
import run  # noqa: E402


class BoardWritesReachTheFake(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="af-e2e-fake-")
        self.addCleanup(shutil.rmtree, self.base, True)
        self.repo, bare = run.make_repo(self.base)
        self.bare = bare
        run.git(bare, "branch", "feat/42-chia", "master")
        self.state_path = os.path.join(self.base, "github.json")
        state = {"status": "Ready to Merge", "status_history": [], "calls": [],
                 "pr": {"number": 57, "state": "open", "draft": True, "title": "t", "body": "Closes #42", "head": "feat/42-chia", "base": "master",
                        "reviews": [], "comments": []},
                 "issue": {"number": 42, "title": "Thêm hàm chia", "state": "open", "labels": ["Feature", "agentflow", "qc-manual"], "assignees": [],
                           "comments": [], "body": run.ISSUE_BODY + "\n\n<!-- agentflow:state\nstage: in_qc\npr: 57\nqc_round: 1\n-->"}}
        with open(self.state_path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        server = run.serve_checks(bare, "new", run.git(bare, "rev-parse", "staging"), self.state_path)
        self.addCleanup(server.shutdown)
        self.env = dict(os.environ, GITHUB_TOKEN="fake-e2e", GH_TOKEN="fake-e2e", AGENTFLOW_JOURNAL=os.path.join(self.base, "journal.jsonl"),
                        AGENTFLOW_GITHUB_API="http://127.0.0.1:%d" % server.server_address[1])

    def board(self, *args):
        res = subprocess.run([sys.executable, "-I", os.path.join(run.PLUGIN, "bin", "agentflow-board"), *args], cwd=self.repo, env=self.env,
                             capture_output=True, text=True, timeout=60)
        return res.returncode, res.stdout + res.stderr

    def state(self):
        with open(self.state_path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_context_and_sys_transitions_read_and_write_the_shared_state(self):
        code, out = self.board("context", "acme/app", "--issue", "42")
        self.assertEqual(code, 0, out)
        self.assertIn("Status: Ready to Merge", out)
        self.assertIn("=== PR #57 — open · draft", out)
        self.assertIn("(feat/42-chia → master)", out)

        code, out = self.board("sys", "acme/app", "--issue", "42", "qc-manual-pass", "--expect", "ready_to_merge")
        self.assertEqual(code, 0, out)
        st = self.state()
        self.assertEqual((st["pr"]["draft"], st["issue"]["labels"], st["status"]), (False, ["Feature", "agentflow"], "Ready to Merge"))
        self.assertIn("stage: ready_to_merge", st["issue"]["body"])
        self.assertEqual(st["issue"]["comments"][-1]["body"], "[AF:SYS] qc-manual-pass")

        code, out = self.board("sys", "acme/app", "--issue", "42", "feedback", "--expect", "ready_to_merge")
        self.assertEqual(code, 0, out)
        st = self.state()
        self.assertEqual((st["pr"]["draft"], st["status"], st["status_history"]), (True, "In Progress", ["In Progress"]))
        self.assertIn("changes-requested", st["issue"]["labels"])
        self.assertEqual([c["tool"] for c in st["calls"]][-5:],  # protocol §6: state → comment → labels → draft → Status
                         ["issue_write", "add_issue_comment", "issue_write", "update_pull_request", "projects_write"])

        code, out = self.board("sys", "acme/app", "--issue", "42", "done", "--expect", "ready_to_merge")  # the card moved since
        self.assertEqual(code, 4, out)
        self.assertTrue(self.state()["issue"]["comments"][-1]["body"].startswith("[AF:SYS] abort"))

    def test_finalize_closes_the_ticket_in_the_fake(self):
        """3.24: code closes a ticket whose flows are green on the PR head — the e2e must see the same writes."""
        st, sha = self.state(), run.git(self.bare, "rev-parse", "feat/42-chia")
        st["status"] = "In Review"
        st["issue"]["labels"] = ["Feature", "agentflow"]
        st["issue"]["body"] = run.ISSUE_BODY + "\n\n<!-- agentflow:state\nstage: in_review\nstep: verify\npr: 57\n-->"
        st["issue"]["comments"] = [{"id": 1, "user": {"login": "agentflow"}, "author_association": "OWNER", "body": "[AF:SA] design @abc1234"}]
        st["pr"]["body"] = "Closes #42\n\n- [ ] AC1 div(6, 2) = 3\n\n### QC tay\n\n—\n"
        with open(self.state_path, "w", encoding="utf-8") as fh:
            json.dump(st, fh)
        runs = os.path.join(self.base, "e2e-runs", "af-42-e2e", "0-core")
        os.makedirs(runs)
        with open(os.path.join(runs, "state.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "core", "done": True, "head": sha, "total": 1, "results": [{"flow": "e2e/test_div.py", "exit": 0}]}, fh)
        self.env["AGENTFLOW_E2E_TMP"] = os.path.join(self.base, "e2e-runs")
        code, out = self.board("finalize", "acme/app", "--issue", "42")
        self.assertEqual(code, 0, out)
        st = self.state()
        self.assertEqual((st["status"], st["pr"]["draft"]), ("Ready to Merge", False))
        self.assertTrue(st["issue"]["comments"][-1]["body"].startswith("[AF:SYS] finalized"))
        self.assertIn("- [x] AC1 div(6, 2) = 3", st["pr"]["body"])
        self.assertIn("**Staging**: 1 flow xanh", st["pr"]["body"])



class TheLoopReadsTheFake(unittest.TestCase):
    """The loop scenario runs the real agentflow-autorun: its board read (wake) and a dry tick against the fake, no token."""

    def test_wake_and_a_dry_tick_see_the_three_ready_tickets_in_order(self):
        base = tempfile.mkdtemp(prefix="af-e2e-loop-")
        self.addCleanup(shutil.rmtree, base, True)
        repo, bare = run.make_repo(base)
        state_path = os.path.join(base, "github.json")
        state = {"status": "Ready", "status_history": [], "calls": [], "pr": None,
                 "issue": {"number": 42, "title": "Thêm hàm chia", "state": "open", "body": run.ISSUE_BODY, "labels": ["Feature"], "assignees": [], "comments": []}}
        run.seed_scenario("loop", repo, state)
        with open(state_path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        server = run.serve_checks(bare, "loop", run.git(bare, "rev-parse", "staging"), state_path)
        self.addCleanup(server.shutdown)
        env = dict(os.environ, GITHUB_TOKEN="fake-e2e", GH_TOKEN="fake-e2e", AGENTFLOW_GITHUB_API="http://127.0.0.1:%d" % server.server_address[1],
                   AGENTFLOW_AUTORUN_HOME=os.path.join(base, "autorun"), AGENTFLOW_CLAIMS_DIR=os.path.join(base, "claims"),
                   AGENTFLOW_E2E_TMP=os.path.join(base, "runs"), AGENTFLOW_JOURNAL=os.path.join(base, "journal.jsonl"))
        tool = os.path.join(run.PLUGIN, "bin", "agentflow-autorun")
        res = subprocess.run([sys.executable, "-I", tool, "wake"], cwd=repo, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual([(w["issue"], w["stage"], w.get("act")) for w in out["work"]], [(42, "ready", None), (43, "ready", None), (44, "ready", None)])
        res = subprocess.run([sys.executable, "-I", tool, "tick", "--dry-run"], cwd=repo, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        with open(os.path.join(base, "autorun", "autorun-app.log"), encoding="utf-8") as fh:
            self.assertIn("session 1: #42 ready · Ready — SA thiết kế · sau đó: #43", fh.read())


if __name__ == "__main__":
    unittest.main()
