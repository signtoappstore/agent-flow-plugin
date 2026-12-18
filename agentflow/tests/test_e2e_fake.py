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
        self.repo, bare = run.make_repo(self.base, 1, 1)
        run.git(bare, "branch", "feat/42-chia", "master")
        self.state_path = os.path.join(self.base, "github.json")
        state = {"status": "Ready to Merge", "status_history": [], "calls": [],
                 "pr": {"number": 57, "state": "open", "draft": True, "title": "t", "body": "Closes #42", "head": "feat/42-chia", "base": "master",
                        "reviews": [], "comments": []},
                 "issue": {"number": 42, "title": "Thêm hàm chia", "state": "open", "labels": ["Feature", "agentflow", "qc-manual"], "assignees": [],
                           "comments": [], "body": run.ISSUE_BODY + "\n\n<!-- agentflow:state\nstage: in_qc\npr: 57\nreview_round: 1\n-->"}}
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


if __name__ == "__main__":
    unittest.main()
