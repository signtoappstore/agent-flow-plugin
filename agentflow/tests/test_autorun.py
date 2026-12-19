#!/usr/bin/env python3
"""bin/agentflow-autorun: the one loop. The board read in code that ranks the work, the board moves made in code, and the
tick that opens one fresh session per ticket; the launchd job. GitHub, Claude and the runner are faked."""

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
    """agentflow-board route() as the loop reads it: an agent ticket the table acts on is work (in code when the row only
    writes); a person's move is human. The rank is the loop's order."""

    def bucket(self, r, **kw):
        return au.classify(r, LAB, "me", **kw)[0]

    def move(self, r, **kw):
        return au.classify(r, LAB, "me", **kw)[2]

    def rank(self, r, **kw):
        return au.classify(r, LAB, "me", **kw)[3]

    def test_ready(self):
        self.assertEqual(self.bucket(row("ready")), "work")  # SA designs it
        self.assertEqual(self.bucket(row("ready", assignees=["me"])), "work")
        self.assertEqual(self.bucket(row("ready", assignees=["an"])), "skip")  # a person's ticket
        self.assertEqual(self.bucket(row("ready", ["agentflow"], ["an"])), "work")  # the agent's: assignee does not matter
        self.assertEqual(self.bucket(row("ready", ["agentflow", "needs-info"])), "human")
        self.assertEqual(self.bucket(row("ready", ["agentflow", "needs-info"], unblock=True)), "work")
        self.assertEqual(self.move(row("ready", ["agentflow", "needs-info"], unblock=True)), "unblock")  # in code
        self.assertEqual(self.bucket(row("ready", ["agentflow", "blocked"])), "skip")
        self.assertEqual(self.bucket(row("ready", in_group=9)), "skip")  # goes with its parent
        # DEV takes designed work before SA designs new work; QC sent back goes first
        self.assertEqual([self.rank(row("ready", ["agentflow", "qc-failed"])), self.rank(row("ready", ["agentflow"])), self.rank(row("ready"))],
                         [3, 4, 5])
        self.assertIsNone(self.move(row("ready", ["agentflow"])))  # a session

    def test_in_progress_and_review(self):
        self.assertEqual((self.bucket(row("in_progress", ["agentflow"])), self.rank(row("in_progress", ["agentflow"]))), ("work", 3))
        self.assertEqual(self.bucket(row("in_progress")), "skip")  # a person works it
        self.assertEqual(self.rank(row("in_progress", ["agentflow"], state={"assist": "asked"})), 2)  # SA assist
        # designed before 3.24 (step: code, waiting on an SA code review that no longer exists): blocked in code, no session
        self.assertEqual((self.bucket(row("in_review", ["agentflow"])), self.move(row("in_review", ["agentflow"]))), ("work", "stuck"))
        self.assertIn("3.24", au.classify(row("in_review", ["agentflow"], state={"step": "code"}), LAB, "me")[4])
        for step in ("verify", "final"):
            r = row("in_review", ["agentflow"], state={"step": step})
            self.assertEqual(self.bucket(r, flows_running=True), "flows")  # waited for in code, not by a session
            self.assertEqual((self.bucket(r), self.move(r)), ("work", "finalize"))  # flows over: close it in code
        asked = row("in_review", ["agentflow"], state={"step": "verify", "assist": "asked"})
        self.assertEqual((self.move(asked), self.rank(asked)), (None, 2))  # SA assist row comes before finalize
        self.assertEqual(self.rank(row("in_review", ["agentflow"], state={"step": "verify"}), pr={"state": "OPEN", "pending": 1}), 0)  # feedback first

    def test_in_qc(self):
        self.assertEqual(self.bucket(row("in_qc", ["agentflow", "qc-manual"])), "human")
        self.assertEqual(self.bucket(row("in_qc", ["agentflow", "qc-manual"]), pr={"state": "OPEN", "pending": 1}), "work")
        self.assertEqual(self.rank(row("in_qc", ["agentflow", "qc-manual"]), pr={"state": "OPEN", "pending": 1}), 0)
        self.assertEqual((self.bucket(row("in_qc", ["agentflow", "qc-failed"])), self.rank(row("in_qc", ["agentflow", "qc-failed"]))), ("work", 1))
        self.assertEqual(self.bucket(row("in_qc", ["agentflow"])), "human")  # In QC without qc-manual: a person looks

    def test_ready_to_merge(self):
        rtm = ["agentflow"]
        self.assertEqual(self.bucket(row("ready_to_merge", rtm), pr={"state": "OPEN", "pending": 0}), "human")
        self.assertEqual(self.move(row("ready_to_merge", rtm), pr={"state": "MERGED"}), "done")
        self.assertEqual(self.move(row("ready_to_merge", rtm), pr={"state": "CLOSED"}), "stuck")
        self.assertEqual((self.move(row("ready_to_merge", rtm), pr={"state": "OPEN", "pending": 2}),
                          self.rank(row("ready_to_merge", rtm), pr={"state": "OPEN", "pending": 2})), (None, 0))
        self.assertEqual(self.move(row("ready_to_merge", rtm + ["changes-requested"])), None)
        self.assertEqual(self.move(row("ready_to_merge", rtm + ["qc-manual"])), "qc-manual-pass")  # QC passed, in code
        self.assertEqual(self.move(row("ready_to_merge", rtm + ["qc-manual", "changes-requested"])), None)  # feedback first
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

    def fake(self, items, bodies, prs=None, closed_issues=(), priority=None):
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
        project = {"fields": {"nodes": [{"name": "Priority", "options": [{"name": x} for x in priority or []]}]}}
        return SimpleNamespace(
            _origin_slug=lambda root: "o/r", board_ref=real.board_ref, _label_name=real._label_name, _state_block=real._state_block,
            _group_row=real._group_row, _numbers=real._numbers, gql=lambda q, **kw: {"viewer": {"login": "me"}}, route=real.route,
            iter_items=lambda url, names: iter(items), _issues=issues, _feedback=lambda slug, n: (prs or {}).get(n) or {"pr": None},
            field=real.field, get_project=lambda url: project)

    @staticmethod
    def item(n, status, labels=(), state="OPEN", repo="o/r", assignees=(), priority=None):
        return {"item_id": "I%d" % n, "type": "ISSUE", "number": n, "title": "t", "state": state, "closed_at": None, "repo": repo,
                "labels": list(labels), "assignees": list(assignees), "fields": {"Status": status, "Priority": priority}}

    CFG = {"board": {"url": "https://github.com/orgs/o/projects/1",
                     "status": {"backlog": "Backlog", "ready": "Ready", "in_progress": "In Progress", "in_review": "In Review",
                                "in_qc": "In QC", "ready_to_merge": "Ready to Merge", "done": "Done"},
                     "fields": {"priority": "Priority"}},
           "labels": LAB}

    def wake(self, fake, root="/repo"):
        with mock.patch.object(au, "board", return_value=fake), mock.patch.object(au, "runner_active", return_value=False):
            return au.wake(self.CFG, root)

    def test_reads_the_board_like_the_dispatch_table(self):
        state = lambda **kv: "AC\n<!-- agentflow:state\n%s\n-->" % "\n".join("%s: %s" % x for x in kv.items())
        items = [self.item(1, "Backlog"), self.item(2, "Ready", assignees=["me"]), self.item(3, "Ready", assignees=["an"]),
                 self.item(4, "In QC", ["agentflow", "qc-manual"]), self.item(5, "Ready to Merge", ["agentflow"]),
                 self.item(6, "Ready", ["agentflow", "needs-info"]), self.item(7, "Ready", ["agentflow", "needs-info"]),
                 self.item(8, "Done", ["agentflow"], state="CLOSED"), self.item(9, "In QC", ["agentflow"], state="CLOSED"),
                 self.item(10, "Ready", repo="o/other"), self.item(11, "In Review", ["agentflow", "blocked"]),
                 self.item(12, "In Review", ["agentflow"], state="CLOSED")]
        bodies = {n: state(stage="x") for n in (2, 3, 4, 11)}
        bodies[5] = state(stage="ready_to_merge", pr=57, group="#13")
        bodies[6], bodies[7] = state(waiting_on="#20"), state(waiting_on="#21")
        res = self.wake(self.fake(items, bodies, closed_issues={20}, prs={
            4: {"state": "OPEN", "pending": []}, 5: {"state": "MERGED", "pending": []}, 12: {"state": "OPEN", "pr": 60}}))
        self.assertEqual([(w["issue"], w["stage"], w.get("act")) for w in res["work"]],
                         [(5, "ready_to_merge", "done"), (6, "ready", "unblock"), (9, "closed", "done"), (12, "closed", "stuck"),
                          (2, "ready", None)])  # moves made in code first, then sessions by rank
        self.assertTrue(res["work"][0]["group"])  # its subs follow it
        self.assertEqual(res["work"][3]["note"], "issue đã đóng nhưng PR #60 còn mở")
        self.assertEqual([h["issue"] for h in res["human"]], [4, 7])
        self.assertTrue(res["fp"])
        self.assertEqual(sorted(res["fps"], key=int), ["2", "3", "4", "5", "6", "7", "9", "11", "12"])

    def test_sessions_go_by_rank_then_priority_then_number(self):
        items = [self.item(3, "Ready", ["agentflow"], priority="P2"), self.item(4, "Ready", ["agentflow"], priority="P0"),
                 self.item(5, "Ready", priority="P0"), self.item(6, "In Progress", ["agentflow"], priority="P2"),
                 self.item(7, "Ready", ["agentflow"]), self.item(8, "Ready", ["agentflow"], priority="P0")]
        res = self.wake(self.fake(items, {n: "" for n in range(3, 9)}, priority=["P0", "P1", "P2"]))
        # unfinished work first; DEV takes designed work before SA designs new; Priority; no Priority last
        self.assertEqual([w["issue"] for w in res["work"]], [6, 4, 8, 3, 7, 5])
        res = self.wake(self.fake(items, {n: "" for n in range(3, 9)}, priority=[]))  # field without options: rank, number
        self.assertEqual([w["issue"] for w in res["work"]], [6, 3, 4, 7, 8, 5])

    def test_worktrees_of_closed_or_done_tickets_are_listed_to_clean(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("af-2", "af-8", "af-9-fix", "af-12", "af-audit", "af-3-staging"):
                os.makedirs(os.path.join(root, ".claude", "worktrees", name))
            items = [self.item(2, "Ready", ["agentflow"]), self.item(8, "Done", ["agentflow"], state="CLOSED"),
                     self.item(9, "In Review", ["agentflow"], state="CLOSED"), self.item(12, "Done", ["agentflow"])]
            fake = self.fake(items, {2: ""})
            self.assertEqual(self.wake(fake, root)["clean"], [8, 9, 12])
            sys.path.insert(0, os.path.join(ROOT, "scripts"))
            import claims
            claims.take(root, 9, "typed", "agentflow:dev", os.getpid())  # a session still holds it: not now
            self.assertEqual(self.wake(fake, root)["clean"], [8, 12])

    def test_a_ticket_another_session_holds_is_not_work(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import claims
        claims.take("/repo", 2, "typed", "agentflow:dev", os.getpid())
        res = self.wake(self.fake([self.item(2, "Ready", assignees=["me"])], {2: ""}))
        self.assertEqual(res["work"], [])
        self.assertEqual(res["busy"][0]["issue"], 2)


class Act(unittest.TestCase):
    """The rows of dispatch §3 that only write run as one agentflow-board command, no session."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.f = {"log": os.path.join(tmp.name, "log")}
        self.calls, self.code, self.out = [], 0, {}

    def board_cmd(self, root, args, timeout=300):
        self.calls.append([str(x) for x in args])
        return (0, {}, "") if args[0] == "group-sync" else (self.code, dict(self.out), "boom" if self.code not in (0, 4) else "")

    def act(self, **w):
        with mock.patch.object(au, "board_cmd", side_effect=self.board_cmd):
            return au.act("/repo", "o/r", dict({"issue": 5}, **w), self.f)

    def test_each_move_is_one_command(self):
        cases = [(dict(stage="ready_to_merge", act="done"), ["sys", "o/r", "--issue", "5", "done", "--expect", "ready_to_merge"]),
                 (dict(stage="closed", act="done"), ["sys", "o/r", "--issue", "5", "done"]),  # card anywhere: no --expect
                 (dict(stage="ready_to_merge", act="qc-manual-pass"), ["sys", "o/r", "--issue", "5", "qc-manual-pass", "--expect", "ready_to_merge"]),
                 (dict(stage="ready_to_merge", act="stuck", note="PR #57 đã đóng mà chưa merge"),
                  ["sys", "o/r", "--issue", "5", "stuck", "--note", "PR #57 đã đóng mà chưa merge"]),
                 (dict(stage="ready", act="unblock"), ["unblock", "o/r", "--issue", "5"]),
                 (dict(stage="in_review", act="finalize"), ["finalize", "o/r", "--issue", "5"])]
        for w, cmd in cases:
            with self.subTest(cmd[4] if cmd[0] == "sys" else cmd[0]):
                self.calls = []
                self.assertTrue(self.act(**w))
                self.assertEqual(self.calls, [cmd])

    def test_a_group_ticket_takes_its_subs_along(self):
        self.assertTrue(self.act(stage="ready_to_merge", act="done", group=True))
        self.assertEqual(self.calls[-1], ["group-sync", "o/r", "--issue", "5"])
        self.code = 1
        self.calls = []
        self.assertFalse(self.act(stage="ready_to_merge", act="done", group=True))
        self.assertEqual(len(self.calls), 1)  # nothing moved: the subs stay

    def test_what_code_cannot_close_goes_to_a_session(self):
        self.code, self.out = 4, {"needs": ["có màn chưa soát ảnh"]}
        self.assertFalse(self.act(stage="in_review", act="finalize"))
        self.code, self.out = 1, {}
        self.assertFalse(self.act(stage="ready_to_merge", act="done"))
        with open(self.f["log"], encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("#5 chưa chốt được (có màn chưa soát ảnh) — DEV verify", text)
        self.assertIn("#5 done lỗi exit 1 boom — để session xử lý", text)

    def test_in_qc_says_the_qc_build_went_out(self):
        self.out = {"result": "in_qc", "qc_build": {"dispatched": [{"workflow": "w.yml", "on": ["apps"]}]}}
        self.assertTrue(self.act(stage="in_review", act="finalize"))
        with open(self.f["log"], encoding="utf-8") as fh:
            self.assertIn("code: #5 finalize → in_qc · bản QC đã phát", fh.read())


class Tick(unittest.TestCase):
    """One tick: board moves in code, then one fresh session per ticket, ranked, while the board has work."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        for patcher in (mock.patch.object(au, "HOME", self.home), mock.patch.object(au, "notify", side_effect=self.notified),
                        mock.patch.object(au, "preflight", side_effect=lambda root: dict(self.pf)),
                        mock.patch.object(au, "run_session", side_effect=self.session),
                        mock.patch.object(au, "act", side_effect=self.moved),
                        mock.patch.object(au, "wake", side_effect=self.read),
                        mock.patch.object(au, "await_flows", side_effect=self.await_flows),
                        mock.patch.object(au, "clean_worktrees", side_effect=self.cleaned)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.pf, self.boards, self.events, self.notes, self.cleans, self.act_ok = {"push": True}, [], [], [], [], True

    def cleaned(self, root, numbers, f, mem, staging=False):
        self.cleans.append((list(numbers), staging))

    def notified(self, root, text):
        self.notes.append(text)

    def session(self, a, root, f, issue):
        self.events.append(("session", issue))
        return 0

    def moved(self, root, slug, w, f):
        self.events.append((w["act"], w["issue"]))
        return self.act_ok

    def await_flows(self, issues, deadline):
        self.events.append(("wait", tuple(issues)))
        return True

    def read(self, cfg, root):
        board = self.boards.pop(0) if len(self.boards) > 1 else self.boards[0]
        return dict({"repo": "o/r", "work": [], "flows": [], "busy": [], "human": [], "errors": [], "fps": {}}, **board)

    @property
    def sessions(self):
        return [n for kind, n in self.events if kind == "session"]

    def args(self, **kw):
        return SimpleNamespace(**dict(dict(max_sessions=10, wait_flows=120, retry=60, session_timeout=360, permission_mode="auto",
                                           max_budget_usd=None, plugin_dir=None, run_args="", dry_run=False), **kw))

    def tick(self, **kw):
        return au.tick(self.args(**kw), {}, os.path.join(self.home, "repo"))

    def log(self):
        with open(au.files(os.path.join(self.home, "repo"))["log"], encoding="utf-8") as fh:
            return fh.read()

    @staticmethod
    def board(*work, flows=(), **fps):
        """A board read: work items (#n, or (#n, act)), each ticket's fingerprint given as t<n>=…"""
        items = [{"issue": w, "stage": "ready", "why": "x", "rank": 4, "prio": 0} if isinstance(w, int) else
                 {"issue": w[0], "stage": "in_review", "why": "y", "rank": -1, "prio": 0, "act": w[1]} for w in work]
        return {"work": items, "flows": [{"issue": n, "stage": "in_review", "why": "flow"} for n in flows],
                "fps": {k[1:]: v for k, v in fps.items()}}

    def test_an_idle_board_opens_no_session(self):
        self.boards = [{"human": [{"issue": 7, "stage": "in_qc", "why": "chờ QC tay"}]}]
        self.assertEqual(self.tick(), 0)
        self.assertEqual(self.events, [])
        self.assertIn("chờ người: #7 chờ QC tay", self.log())

    def test_one_ticket_a_session_in_rank_order(self):
        self.boards = [self.board(42, 43, t42="a", t43="a"), self.board(43, t42="b", t43="a"), self.board(t42="b", t43="b")]
        self.tick()
        self.assertEqual(self.sessions, [42, 43])
        self.assertIn("session 1: #42 ready · x · sau đó: #43 x", self.log())

    def test_at_most_max_sessions_a_tick(self):
        self.boards = [self.board(42, t42=str(i)) for i in range(10)]
        self.tick(max_sessions=3)
        self.assertEqual(self.sessions, [42, 42, 42])
        self.assertIn("đủ 3 session", self.log())

    def test_a_session_that_moves_nothing_parks_its_ticket_and_the_loop_goes_on(self):
        self.boards = [self.board(42, 43, t42="a", t43="a"), self.board(42, 43, t42="a", t43="a"), self.board(42, t42="a", t43="b")]
        self.tick()
        self.assertEqual(self.sessions, [42, 43])  # #42 waits; #43 still gets its turn
        self.assertIn("#42: session không đổi gì (exit 0)", self.log())
        self.assertIn("chờ thử lại: #42", self.log())
        self.events = []
        self.boards = [self.board(42, t42="a")]
        self.tick()
        self.assertEqual(self.sessions, [])  # same ticket, nothing new: no session
        self.boards = [self.board(42, t42="c"), self.board(t42="d")]
        self.tick()
        self.assertEqual(self.sessions, [42])  # the ticket changed (a person answered, a PR got a comment)
        self.boards = [self.board(42, t42="e")]
        self.tick()
        f = au.files(os.path.join(self.home, "repo"))
        memo = au.memo(f)
        memo["held"]["42"]["until"] = time.time() - 1
        au.memo(f, memo)
        self.events = []
        self.tick()
        self.assertEqual(self.sessions, [42])  # retry time passed

    def test_a_failing_session_that_moves_nothing_pings_the_person(self):
        self.boards = [self.board(42, t42="a")]
        with mock.patch.object(au, "run_session", return_value=1):
            self.tick()
        self.assertEqual(len(self.notes), 1)
        self.assertIn("session #42 exit 1", self.notes[0])

    def test_no_push_no_session_and_one_ping(self):
        self.pf = {"push": False, "push_error": "credential"}
        self.boards = [self.board(42, t42="a")]
        self.tick()
        self.tick()
        self.assertEqual(self.sessions, [])
        self.assertEqual(self.notes, ["agentflow-autorun o/r: credential"])

    def test_moves_that_only_write_run_in_code_before_any_session(self):
        self.boards = [self.board((41, "done"), (40, "finalize"), 42, t40="a", t41="a", t42="a"), self.board(42, t42="a"),
                       self.board(t42="b")]
        self.tick()
        self.assertEqual(self.events, [("done", 41), ("finalize", 40), ("session", 42)])

    def test_a_move_code_cannot_make_goes_to_a_session(self):
        self.act_ok = False  # finalize exit 4: DEV verify has a screenshot to look at
        self.boards = [self.board((40, "finalize"), t40="a"), self.board((40, "finalize"), t40="a"), self.board(t40="b")]
        self.tick()
        self.assertEqual(self.events, [("finalize", 40), ("session", 40)])

    def test_a_move_that_left_the_ticket_as_it_was_is_not_made_twice(self):
        self.boards = [self.board((40, "finalize"), t40="a"), self.board((40, "finalize"), t40="a"), self.board(t40="b")]
        self.tick()
        self.assertEqual(self.events, [("finalize", 40), ("session", 40)])

    def test_the_next_ticket_runs_while_flows_run_then_the_flows_go_first(self):
        self.boards = [self.board(42, flows=[41], t41="a", t42="a"), self.board(flows=[41], t41="a", t42="b"),
                       self.board((41, "finalize"), t41="a", t42="b"), self.board(t41="c", t42="b")]
        self.tick()
        self.assertEqual(self.events, [("session", 42), ("wait", (41,)), ("finalize", 41)])

    def test_dry_run_opens_nothing_and_moves_nothing(self):
        self.boards = [self.board((41, "done"), 42, t41="a", t42="a")]
        self.tick(dry_run=True)
        self.assertEqual(self.events, [])
        self.assertIn("code: #41 done (dry-run)", self.log())
        self.assertIn("session 1: #42", self.log())

    def test_one_tick_at_a_time(self):
        f = au.files(os.path.join(self.home, "repo"))
        os.makedirs(self.home, exist_ok=True)
        with open(f["lock"], "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.boards = [self.board(42, t42="a")]
            self.assertEqual(self.tick(), 0)
        self.assertEqual(self.events, [])
        self.assertIn("nhịp trước còn chạy", self.log())

    def test_worktrees_of_finished_tickets_go_at_the_end_of_a_tick(self):
        self.boards = [dict(self.board(42, t42="a"), clean=[3]), dict(self.board(t42="b"), clean=[3, 42])]
        self.tick()
        # once, after the sessions, from the newest read; no session holds a ticket: leftover staging worktrees go too
        self.assertEqual((self.sessions, self.cleans), ([42], [([3, 42], True)]))
        self.cleans = []
        self.boards = [dict(self.board(42, t42="c"), clean=[3])]
        self.tick(dry_run=True)
        self.assertEqual(self.cleans, [])
        with mock.patch.object(au.claims, "listing", return_value=[{"issue": 7, "live": True}]):  # a person's /do #7 runs
            self.boards = [dict(self.board(), clean=[3])]
            self.tick()
            self.boards = [self.board()]
            self.tick()
        self.assertEqual(self.cleans, [([3], False)])

    def test_the_memo_of_the_whole_board_park_is_dropped(self):
        f = au.files(os.path.join(self.home, "repo"))
        au.memo(f, {"stuck_fp": "x", "retry_after": time.time() + 999})  # written by 3.20–3.24
        self.boards = [self.board(42, t42="a"), self.board(t42="b")]
        self.tick()
        self.assertEqual(self.sessions, [42])
        self.assertNotIn("stuck_fp", au.memo(f))

    def test_clean_keeps_unpushed_work_and_says_so_once(self):
        f = au.files(os.path.join(self.home, "repo"))
        mem = {}
        result = json.dumps({"removed": ["/r/.claude/worktrees/af-3"], "kept": ["/r/.claude/worktrees/af-4"]})
        with mock.patch.object(au.subprocess, "run", return_value=SimpleNamespace(stdout=result + "\n")) as run:
            self.clean_real(os.path.join(self.home, "repo"), [3, 4], f, mem)
            self.clean_real(os.path.join(self.home, "repo"), [4], f, mem)
            self.clean_real(os.path.join(self.home, "repo"), [], f, mem, staging=True)
        self.assertEqual(run.call_args_list[0][0][0][-5:], ["clean", "--issue", "3", "--issue", "4"])
        self.assertEqual(run.call_args_list[-1][0][0][-2:], ["clean", "--staging"])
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
        self.assertEqual(self.events, [])


class Session(unittest.TestCase):
    def test_a_fresh_headless_session_holds_one_ticket(self):
        a = SimpleNamespace(permission_mode="auto", max_budget_usd=5.0, plugin_dir="/x/agentflow")
        cmd = au.session_command(a, 42)
        self.assertEqual(cmd[1:3], ["-p", "/agentflow:do #42 --tick"])
        self.assertIn("--max-budget-usd", cmd)
        self.assertEqual(cmd[-2:], ["--plugin-dir", os.path.realpath("/x/agentflow")])

    def test_run_session_logs_and_times_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "claude")
            with open(fake, "w") as fh:
                fh.write("#!/bin/sh\necho \"args: $*\"\necho \"autorun=$AGENTFLOW_AUTORUN\"\n[ \"$SLOW\" = 1 ] && sleep 30\nexit 0\n")
            os.chmod(fake, 0o755)
            f = {"log": os.path.join(tmp, "log")}
            a = SimpleNamespace(permission_mode="auto", max_budget_usd=None, plugin_dir=None, session_timeout=1)
            with mock.patch.dict(os.environ, {"AGENTFLOW_CLAUDE": fake}):
                self.assertEqual(au.run_session(a, tmp, f, 42), 0)
                with open(f["log"]) as fh:
                    text = fh.read()
                self.assertIn("args: -p /agentflow:do #42 --tick --permission-mode auto", text)
                self.assertIn("autorun=1", text)
                a.session_timeout = 0.02
                with mock.patch.dict(os.environ, {"SLOW": "1"}):
                    started = time.time()
                    self.assertEqual(au.run_session(a, tmp, f, 42), 124)
                    self.assertLess(time.time() - started, 25)

    def test_an_old_schedule_still_starts(self):
        """A launchd job installed by 3.20–3.24 passes --run-args: the tick still parses, the value is not used."""
        with mock.patch.object(au, "cmd_tick") as tick:
            au.main(["tick", "--run-args", "--max 3", "--max-sessions", "4"])
        self.assertEqual(tick.call_args[0][0].max_sessions, 4)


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
        return SimpleNamespace(**dict(dict(every=15, max_sessions=10, wait_flows=120, retry=60, session_timeout=360,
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
