#!/usr/bin/env python3
"""bin/agentflow-autorun: the board read in code that decides whether a fresh /agentflow:run session is worth opening, the
tick that opens one session per round, and the launchd job. GitHub, Claude and the runner are faked."""

import fcntl
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def load():
    loader = importlib.machinery.SourceFileLoader("agentflow_autorun", os.path.join(ROOT, "bin", "agentflow-autorun"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


au = load()
LAB = {"agent": "agentflow", "blocked": "blocked", "needs_info": "needs-info", "changes_requested": "changes-requested",
       "qc_failed": "qc-failed", "qc_manual": "qc-manual"}


def row(stage, labels=(), assignees=(), **extra):
    return dict({"number": 1, "stage": stage, "labels": list(labels), "assignees": list(assignees), "state": {}}, **extra)


class Classify(unittest.TestCase):
    """Mirrors dispatch §3: an agent ticket the table acts on is work; a person's move is human."""

    def bucket(self, r, **kw):
        return au.classify(r, LAB, "me", **kw)[0]

    def test_ready(self):
        self.assertEqual(self.bucket(row("ready")), "work")  # SA designs it
        self.assertEqual(self.bucket(row("ready", assignees=["me"])), "work")
        self.assertEqual(self.bucket(row("ready", assignees=["an"])), "skip")  # a person's ticket
        self.assertEqual(self.bucket(row("ready", ["agentflow"], ["an"])), "work")  # the agent's: assignee does not matter
        self.assertEqual(self.bucket(row("ready", ["agentflow", "needs-info"])), "human")
        self.assertEqual(self.bucket(row("ready", ["agentflow", "needs-info"], unblock=True)), "work")
        self.assertEqual(self.bucket(row("ready", ["agentflow", "blocked"])), "skip")
        self.assertEqual(self.bucket(row("ready", in_group=9)), "skip")  # goes with its parent

    def test_in_progress_and_review(self):
        self.assertEqual(self.bucket(row("in_progress", ["agentflow"])), "work")
        self.assertEqual(self.bucket(row("in_progress")), "skip")  # a person works it
        self.assertEqual(self.bucket(row("in_review", ["agentflow"])), "work")
        verify = row("in_review", ["agentflow"], state={"step": "verify"})
        self.assertEqual(self.bucket(verify, flows_running=True), "flows")  # waited for in code, not by a session
        self.assertEqual(self.bucket(verify), "work")
        self.assertEqual(self.bucket(row("in_review", ["agentflow"]), flows_running=True), "work")  # SA reviews meanwhile

    def test_in_qc(self):
        self.assertEqual(self.bucket(row("in_qc", ["agentflow", "qc-manual"])), "human")
        self.assertEqual(self.bucket(row("in_qc", ["agentflow", "qc-manual"]), pr={"state": "OPEN", "pending": 1}), "work")
        self.assertEqual(self.bucket(row("in_qc", ["agentflow", "qc-failed"])), "work")
        self.assertEqual(self.bucket(row("in_qc", ["agentflow"])), "work")  # old ticket: requeue

    def test_ready_to_merge(self):
        rtm = ["agentflow"]
        self.assertEqual(self.bucket(row("ready_to_merge", rtm), pr={"state": "OPEN", "pending": 0}), "human")
        self.assertEqual(self.bucket(row("ready_to_merge", rtm), pr={"state": "MERGED"}), "work")
        self.assertEqual(self.bucket(row("ready_to_merge", rtm), pr={"state": "CLOSED"}), "work")
        self.assertEqual(self.bucket(row("ready_to_merge", rtm), pr={"state": "OPEN", "pending": 2}), "work")
        self.assertEqual(self.bucket(row("ready_to_merge", rtm + ["changes-requested"])), "work")
        self.assertEqual(self.bucket(row("ready_to_merge", rtm + ["qc-manual"])), "work")  # QC passed: qc-manual-pass
        self.assertEqual(self.bucket(row("ready_to_merge", rtm), pr=None), "human")  # PR unread: wait

    def test_fingerprint_moves_with_what_a_session_writes(self):
        base = [row("ready", ["agentflow"], state={"stage": "ready"})]
        same = au.fingerprint(base)
        self.assertEqual(same, au.fingerprint([row("ready", ["agentflow"], state={"stage": "ready"})]))
        self.assertNotEqual(same, au.fingerprint([row("in_progress", ["agentflow"], state={"stage": "ready"})]))
        self.assertNotEqual(same, au.fingerprint([row("ready", ["agentflow", "needs-info"], state={"stage": "ready"})]))
        self.assertNotEqual(same, au.fingerprint([row("ready", ["agentflow"], state={"stage": "ready", "design": "abc"})]))


class Wake(unittest.TestCase):
    """wake() over a fake GitHub: the board, issue bodies, PRs."""

    def setUp(self):
        self.claims = tempfile.TemporaryDirectory()
        self.addCleanup(self.claims.cleanup)
        patcher = mock.patch.dict(os.environ, {"AGENTFLOW_CLAIMS_DIR": self.claims.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake(self, items, bodies, prs=None, closed_issues=()):
        real = au.board()
        def issues(slug, numbers):
            out = {}
            for n in numbers:
                if n in closed_issues:
                    out[n] = {"state": "CLOSED"}
                elif n in bodies:
                    out[n] = {"number": n, "state": "OPEN", "body": bodies[n], "labels": {"nodes": []}, "subIssues": {"nodes": []},
                              "projectItems": {"nodes": []}, "parent": None}
                else:
                    out[n] = None
            return out
        return SimpleNamespace(
            _origin_slug=lambda root: "o/r", board_ref=real.board_ref, _label_name=real._label_name, _state_block=real._state_block,
            _group_row=real._group_row, _numbers=real._numbers, gql=lambda q, **kw: {"viewer": {"login": "me"}},
            iter_items=lambda url, names: iter(items), _issues=issues, _feedback=lambda slug, n: (prs or {})[n])

    @staticmethod
    def item(n, status, labels=(), state="OPEN", repo="o/r", assignees=()):
        return {"item_id": "I%d" % n, "type": "ISSUE", "number": n, "title": "t", "state": state, "closed_at": None, "repo": repo,
                "labels": list(labels), "assignees": list(assignees), "fields": {"Status": status}}

    CFG = {"board": {"url": "https://github.com/orgs/o/projects/1",
                     "status": {"backlog": "Backlog", "ready": "Ready", "in_progress": "In Progress", "in_review": "In Review",
                                "in_qc": "In QC", "ready_to_merge": "Ready to Merge", "done": "Done"}},
           "labels": LAB}

    def wake(self, fake):
        with mock.patch.object(au, "board", return_value=fake), mock.patch.object(au, "runner_active", return_value=False):
            return au.wake(self.CFG, "/repo")

    def test_reads_the_board_like_the_dispatch_table(self):
        state = lambda **kv: "AC\n<!-- agentflow:state\n%s\n-->" % "\n".join("%s: %s" % x for x in kv.items())
        items = [self.item(1, "Backlog"), self.item(2, "Ready", assignees=["me"]), self.item(3, "Ready", assignees=["an"]),
                 self.item(4, "In QC", ["agentflow", "qc-manual"]), self.item(5, "Ready to Merge", ["agentflow"]),
                 self.item(6, "Ready", ["agentflow", "needs-info"]), self.item(7, "Ready", ["agentflow", "needs-info"]),
                 self.item(8, "Done", ["agentflow"], state="CLOSED"), self.item(9, "In QC", ["agentflow"], state="CLOSED"),
                 self.item(10, "Ready", repo="o/other"), self.item(11, "In Review", ["agentflow", "blocked"])]
        bodies = {n: state(stage="x") for n in (2, 3, 4, 5, 11)}
        bodies[6], bodies[7] = state(waiting_on="#20"), state(waiting_on="#21")
        res = self.wake(self.fake(items, bodies, prs={4: {"state": "OPEN", "pending": []}, 5: {"state": "MERGED", "pending": []}},
                                  closed_issues={20}))
        self.assertEqual([(w["issue"], w["stage"]) for w in res["work"]],
                         [(2, "ready"), (5, "ready_to_merge"), (6, "ready"), (9, "closed")])
        self.assertEqual([h["issue"] for h in res["human"]], [4, 7])
        self.assertTrue(res["fp"])

    def test_worktrees_of_closed_or_done_tickets_are_listed_to_clean(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("af-2", "af-8", "af-9-fix", "af-12", "af-audit", "af-3-staging"):
                os.makedirs(os.path.join(root, ".claude", "worktrees", name))
            items = [self.item(2, "Ready", ["agentflow"]), self.item(8, "Done", ["agentflow"], state="CLOSED"),
                     self.item(9, "In Review", ["agentflow"], state="CLOSED"), self.item(12, "Done", ["agentflow"])]
            fake = self.fake(items, {2: ""})
            with mock.patch.object(au, "board", return_value=fake), mock.patch.object(au, "runner_active", return_value=False):
                self.assertEqual(au.wake(self.CFG, root)["clean"], [8, 9, 12])
                sys.path.insert(0, os.path.join(ROOT, "scripts"))
                import claims
                claims.take(root, 9, "typed", "agentflow:dev", os.getpid())  # a session still holds it: not now
                self.assertEqual(au.wake(self.CFG, root)["clean"], [8, 12])

    def test_a_ticket_another_session_holds_is_not_work(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import claims
        claims.take("/repo", 2, "typed", "agentflow:dev", os.getpid())
        res = self.wake(self.fake([self.item(2, "Ready", assignees=["me"])], {2: ""}))
        self.assertEqual(res["work"], [])
        self.assertEqual(res["busy"][0]["issue"], 2)


class Tick(unittest.TestCase):
    """One tick: a fresh session per round while the board has work and the last session moved it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        for patcher in (mock.patch.object(au, "HOME", self.home), mock.patch.object(au, "notify", side_effect=self.notified),
                        mock.patch.object(au, "preflight", side_effect=lambda root: dict(self.pf)),
                        mock.patch.object(au, "run_session", side_effect=self.session),
                        mock.patch.object(au, "wake", side_effect=self.read),
                        mock.patch.object(au, "await_flows", side_effect=self.await_flows),
                        mock.patch.object(au, "clean_worktrees", side_effect=self.cleaned)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.pf, self.boards, self.sessions, self.notes, self.waits, self.cleans = {"push": True}, [], 0, [], 0, []

    def cleaned(self, root, numbers, f, mem):
        self.cleans.append(list(numbers))

    def notified(self, root, text):
        self.notes.append(text)

    def session(self, a, root, f):
        self.sessions += 1
        return 0

    def await_flows(self, issues, deadline):
        self.waits += 1
        return True

    def read(self, cfg, root):
        board = self.boards.pop(0) if len(self.boards) > 1 else self.boards[0]
        return dict({"repo": "o/r", "work": [], "flows": [], "busy": [], "human": [], "errors": []}, **board)

    def args(self, **kw):
        return SimpleNamespace(**dict(dict(max_sessions=4, wait_flows=120, retry=60, session_timeout=360, permission_mode="auto",
                                           max_budget_usd=None, plugin_dir=None, run_args="", dry_run=False), **kw))

    def tick(self, **kw):
        return au.tick(self.args(**kw), {}, os.path.join(self.home, "repo"))

    def log(self):
        with open(au.files(os.path.join(self.home, "repo"))["log"], encoding="utf-8") as fh:
            return fh.read()

    WORK = [{"issue": 42, "stage": "ready", "why": "x"}]

    def test_an_idle_board_opens_no_session(self):
        self.boards = [{"fp": "a", "human": [{"issue": 7, "stage": "in_qc", "why": "chờ QC tay"}]}]
        self.assertEqual(self.tick(), 0)
        self.assertEqual(self.sessions, 0)
        self.assertIn("chờ người: #7 chờ QC tay", self.log())

    def test_rounds_go_on_while_sessions_move_the_board(self):
        self.boards = [{"fp": "a", "work": self.WORK}, {"fp": "b", "work": self.WORK}, {"fp": "c"}]
        self.tick()
        self.assertEqual(self.sessions, 2)

    def test_at_most_max_sessions_a_tick(self):
        self.boards = [{"fp": str(i), "work": self.WORK} for i in range(10)]
        self.tick(max_sessions=3)
        self.assertEqual(self.sessions, 3)
        self.assertIn("đủ 3 session", self.log())

    def test_a_session_that_moves_nothing_waits_for_retry_or_a_change(self):
        self.boards = [{"fp": "a", "work": self.WORK}]
        self.tick()
        self.assertEqual(self.sessions, 1)
        self.tick()
        self.assertEqual(self.sessions, 1)  # same board: no second session
        self.boards = [{"fp": "b", "work": self.WORK}, {"fp": "c"}]
        self.tick()
        self.assertEqual(self.sessions, 2)  # the board changed (a person answered, a PR got a comment)
        self.boards = [{"fp": "d", "work": self.WORK}]
        self.tick()
        f = au.files(os.path.join(self.home, "repo"))
        memo = au.memo(f)
        memo["retry_after"] = time.time() - 1
        au.memo(f, memo)
        self.tick()
        self.assertEqual(self.sessions, 4)  # retry time passed

    def test_a_failing_session_that_moves_nothing_pings_the_person(self):
        self.boards = [{"fp": "a", "work": self.WORK}]
        with mock.patch.object(au, "run_session", return_value=1):
            self.tick()
        self.assertEqual(len(self.notes), 1)

    def test_no_push_no_session_and_one_ping(self):
        self.pf = {"push": False, "push_error": "credential"}
        self.boards = [{"fp": "a", "work": self.WORK}]
        self.tick()
        self.tick()
        self.assertEqual(self.sessions, 0)
        self.assertEqual(self.notes, ["agentflow-autorun o/r: credential"])

    def test_flows_are_awaited_in_code_then_a_session_reads_them(self):
        self.boards = [{"fp": "a", "flows": [{"issue": 42, "stage": "in_review", "why": "flow"}]},
                       {"fp": "b", "work": self.WORK}, {"fp": "c"}]
        self.tick()
        self.assertEqual((self.waits, self.sessions), (1, 1))

    def test_dry_run_opens_nothing(self):
        self.boards = [{"fp": "a", "work": self.WORK}]
        self.tick(dry_run=True)
        self.assertEqual(self.sessions, 0)
        self.assertIn("session 1: #42", self.log())

    def test_one_tick_at_a_time(self):
        f = au.files(os.path.join(self.home, "repo"))
        os.makedirs(self.home, exist_ok=True)
        with open(f["lock"], "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.boards = [{"fp": "a", "work": self.WORK}]
            self.assertEqual(self.tick(), 0)
        self.assertEqual(self.sessions, 0)
        self.assertIn("nhịp trước còn chạy", self.log())

    def test_worktrees_of_finished_tickets_go_at_the_end_of_a_tick(self):
        self.boards = [{"fp": "a", "work": self.WORK, "clean": [3]}, {"fp": "b", "clean": [3, 42]}]
        self.tick()
        self.assertEqual((self.sessions, self.cleans), (1, [[3, 42]]))  # once, after the sessions, from the newest read
        self.cleans = []
        self.boards = [{"fp": "c", "work": self.WORK, "clean": [3]}]
        self.tick(dry_run=True)
        self.assertEqual(self.cleans, [])

    def test_clean_keeps_unpushed_work_and_says_so_once(self):
        f = au.files(os.path.join(self.home, "repo"))
        mem = {}
        result = json.dumps({"removed": ["/r/.claude/worktrees/af-3"], "kept": ["/r/.claude/worktrees/af-4"]})
        with mock.patch.object(au.subprocess, "run", return_value=SimpleNamespace(stdout=result + "\n")) as run:
            self.clean_real(os.path.join(self.home, "repo"), [3, 4], f, mem)
            self.clean_real(os.path.join(self.home, "repo"), [4], f, mem)
        self.assertEqual(run.call_args_list[0][0][0][-5:], ["clean", "--issue", "3", "--issue", "4"])
        self.assertEqual(self.log().count("giữ worktree"), 1)
        self.assertIn("dọn worktree của ticket đã xong: af-3", self.log())

    def test_the_log_keeps_its_newest_half_past_its_cap(self):
        f = au.files(os.path.join(self.home, "repo"))
        with mock.patch.object(au, "LOG_MAX", 1000):
            for i in range(100):
                au.log(f, "dòng %03d" % i)
        text = self.log()
        self.assertLess(len(text.encode()), 1100)
        self.assertIn("dòng 099", text)
        self.assertNotIn("dòng 000", text)
        self.assertTrue(text.splitlines()[0][:4].isdigit())  # cut at a line start

    clean_real = staticmethod(au.clean_worktrees)  # the real one: setUp patches au.clean_worktrees

    def test_github_down_opens_nothing(self):
        with mock.patch.object(au, "wake", side_effect=SystemExit(3)):
            self.assertEqual(self.tick(), 1)
        self.assertEqual(self.sessions, 0)


class Session(unittest.TestCase):
    def test_a_fresh_headless_run_with_tick(self):
        a = SimpleNamespace(run_args="--max 3", permission_mode="auto", max_budget_usd=5.0, plugin_dir="/x/agentflow")
        cmd = au.session_command(a)
        self.assertEqual(cmd[1:3], ["-p", "/agentflow:run --tick --max 3"])
        self.assertIn("--max-budget-usd", cmd)
        self.assertEqual(cmd[-2:], ["--plugin-dir", os.path.realpath("/x/agentflow")])

    def test_run_session_logs_and_times_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "claude")
            with open(fake, "w") as fh:
                fh.write("#!/bin/sh\necho \"args: $*\"\necho \"autorun=$AGENTFLOW_AUTORUN\"\n[ \"$SLOW\" = 1 ] && sleep 30\nexit 0\n")
            os.chmod(fake, 0o755)
            f = {"log": os.path.join(tmp, "log")}
            a = SimpleNamespace(run_args="", permission_mode="auto", max_budget_usd=None, plugin_dir=None, session_timeout=1)
            with mock.patch.dict(os.environ, {"AGENTFLOW_CLAUDE": fake}):
                self.assertEqual(au.run_session(a, tmp, f), 0)
                with open(f["log"]) as fh:
                    text = fh.read()
                self.assertIn("args: -p /agentflow:run --tick --permission-mode auto", text)
                self.assertIn("autorun=1", text)
                a.session_timeout = 0.02
                with mock.patch.dict(os.environ, {"SLOW": "1"}):
                    started = time.time()
                    self.assertEqual(au.run_session(a, tmp, f), 124)
                    self.assertLess(time.time() - started, 25)


class Runner(unittest.TestCase):
    def test_a_live_runner_of_the_ticket_counts(self):
        mod = au.e2e()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(mod, "TMP", tmp):
            folder = os.path.join(tmp, "af-42-e2e", "flows")
            os.makedirs(folder)
            proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "_runner", folder])
            self.addCleanup(proc.wait)
            self.addCleanup(proc.kill)
            with open(os.path.join(folder, "state.json"), "w") as fh:
                json.dump({"pid": proc.pid, "done": False}, fh)
            # the runner is minutes old when a tick looks; this child may still be re-exec'ing itself (macOS framework Python)
            deadline = time.time() + 10
            while not au.runner_active(42) and time.time() < deadline:
                time.sleep(0.1)
            self.assertTrue(au.runner_active(42))
            self.assertFalse(au.runner_active(43))
            with open(os.path.join(folder, "state.json"), "w") as fh:
                json.dump({"pid": proc.pid, "done": True}, fh)
            self.assertFalse(au.runner_active(42))


class Schedule(unittest.TestCase):
    def args(self, **kw):
        return SimpleNamespace(**dict(dict(every=15, max_sessions=4, wait_flows=120, retry=60, session_timeout=360,
                                           permission_mode="auto", max_budget_usd=None, plugin_dir=None, run_args=""), **kw))

    def test_plist_runs_the_shim_every_interval_never_claude_directly(self):
        f = au.files("/w/foxygym")
        plist = au.plist_for("/w/foxygym", self.args(), f)
        self.assertEqual(plist["Label"], "com.agentflow.autorun.foxygym")
        self.assertEqual(plist["StartInterval"], 900)
        self.assertIn(f["shim"], plist["ProgramArguments"][-1])
        self.assertTrue(plist["RunAtLoad"])

    def test_the_shim_follows_plugin_updates(self):
        with tempfile.TemporaryDirectory() as home:
            def plugin(version):
                tool = os.path.join(home, "cache", version, "bin", "agentflow-autorun")
                os.makedirs(os.path.dirname(tool))
                with open(tool, "w") as fh:
                    fh.write("import sys\nprint(%r, sys.argv[1:])\n" % version)
                return os.path.dirname(os.path.dirname(tool))
            root = os.path.join(home, "repo")
            os.makedirs(root)
            fallback = plugin("dev")
            registry = os.path.join(home, ".claude", "plugins", "installed_plugins.json")
            os.makedirs(os.path.dirname(registry))
            shim = os.path.join(home, "shim.py")
            with open(shim, "w") as fh:
                fh.write(au.SHIM % (root, os.path.join(fallback, "bin", "agentflow-autorun"), False, ["tick", "--retry", "60"]))
            run = lambda: subprocess.run([sys.executable, "-I", shim], capture_output=True, text=True, env={"HOME": home}).stdout.strip()
            self.assertEqual(run(), "dev ['tick', '--retry', '60']")  # nothing installed yet
            entries = [{"scope": "user", "installPath": plugin("3.20.0")},
                       {"scope": "local", "projectPath": root, "installPath": plugin("3.21.0")},
                       {"scope": "local", "projectPath": "/elsewhere", "installPath": plugin("3.22.0")}]
            with open(registry, "w") as fh:
                json.dump({"plugins": {"agentflow@agent-flow-plugins": entries, "other@x": entries}}, fh)
            self.assertEqual(run(), "3.21.0 ['tick', '--retry', '60']")  # this repo's install wins over the user's
            text = au.shim_text(root, self.args(plugin_dir=fallback))
            self.assertIn("True", text.split("\n")[4])  # --plugin-dir pins the job to that folder
            compile(text, "shim", "exec")


if __name__ == "__main__":
    unittest.main()
