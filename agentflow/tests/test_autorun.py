#!/usr/bin/env python3
"""bin/agentflow-autorun: the one loop. The board read in code that ranks the work, the board moves made in code, the loop
that takes one ticket at a time to a person's gate in fresh sessions, start/stop/status. GitHub, Claude and the runner are faked."""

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
import warnings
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
        # In Review off the verify/final step: blocked in code, no session
        self.assertEqual((self.bucket(row("in_review", ["agentflow"])), self.move(row("in_review", ["agentflow"]))), ("work", "stuck"))
        self.assertIn("'code'", au.classify(row("in_review", ["agentflow"], state={"step": "code"}), LAB, "me")[4])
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
        merge = [row("ready_to_merge", ["agentflow"], pr={"state": "OPEN", "pending": 0})]  # a person's new review comment wakes it
        self.assertNotEqual(au.fingerprint(merge), au.fingerprint([row("ready_to_merge", ["agentflow"], pr={"state": "OPEN", "pending": 1})]))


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

    def wake(self, fake, root="/repo", **kw):
        with mock.patch.object(au, "board", return_value=fake), mock.patch.object(au, "runner_active", return_value=False):
            return au.wake(self.CFG, root, **kw)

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

    def test_auto_takes_the_questions_autopilot_may_answer(self):
        state = lambda **kv: "AC\n<!-- agentflow:state\n%s\n-->" % "\n".join("%s: %s" % x for x in kv.items())
        need = ["agentflow", "needs-info"]
        items = [self.item(1, "Backlog", ["needs-info"]), self.item(2, "Ready"), self.item(3, "Ready", ["needs-info"]),
                 self.item(4, "Ready", ["needs-info"]), self.item(5, "Ready", need), self.item(6, "Ready", need),
                 self.item(7, "Ready", ["needs-info"], assignees=["an"]), self.item(8, "Ready", need + ["blocked"]),
                 self.item(9, "In QC", need + ["qc-manual"]), self.item(10, "In Progress", need), self.item(11, "Ready", ["agentflow"]),
                 self.item(12, "Ready to Merge", ["agentflow"]), self.item(13, "In Review", need), self.item(14, "Ready")]
        bodies = {n: "AC" for n in range(1, 15)}
        bodies.update({4: state(autopilot="on"), 5: state(autopilot="off"), 6: state(waiting_on="#20"), 11: state(autopilot="on"),
                       13: state(step="final"), 14: state(autopilot="off")})
        prs = {12: {"state": "MERGED", "pending": []}, 9: {"state": "OPEN", "pending": []}}
        fake = self.fake(items, bodies, prs=prs)
        res = self.wake(fake, auto=True)
        self.assertEqual([(w["issue"], w.get("auto"), w.get("act")) for w in res["work"]],
                         [(12, None, "done"),  # a move made in code needs no autopilot
                          (13, True, None),  # the label goes first, then the read after it finalizes
                          (10, True, None), (11, None, None),  # already on
                          (2, True, None), (3, True, None), (14, None, None)])  # off: works, keeps its gates
        self.assertEqual([h["issue"] for h in res["human"]],
                         [4, 5, 6, 7, 9])  # asks on autopilot · off · waits for #20 · a person's · QC by hand
        plain = self.wake(fake)
        self.assertFalse([w for w in plain["work"] if w.get("auto")])
        self.assertEqual([h["issue"] for h in plain["human"]], [3, 4, 5, 6, 7, 9, 10, 13])
        self.assertEqual(plain["fps"]["3"], res["fps"]["3"])  # the same ticket, whoever looks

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
                 (dict(stage="ready", act="autopilot"), ["sys", "o/r", "--issue", "5", "autopilot", "--expect", "ready"]),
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
        self.assertFalse(self.act(stage="ready", act="autopilot"))
        with open(self.f["log"], encoding="utf-8") as fh:
            self.assertIn("#5 autopilot lỗi exit 1 boom — thử lại sau", fh.read())

    def test_in_qc_says_the_qc_build_went_out(self):
        self.out = {"result": "in_qc", "qc_build": {"dispatched": [{"workflow": "w.yml", "on": ["apps"]}]}}
        self.assertTrue(self.act(stage="in_review", act="finalize"))
        with open(self.f["log"], encoding="utf-8") as fh:
            self.assertIn("code: #5 finalize → in_qc · bản QC đã phát", fh.read())


class Run(unittest.TestCase):
    """The loop: board moves in code, then one ticket at a time to a person's gate, each step a fresh session, until a stop."""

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
                        mock.patch.object(au, "idle", side_effect=self.idle),
                        mock.patch.object(au, "installed_tool", return_value=None),
                        mock.patch.object(au, "clean_worktrees", side_effect=self.cleaned)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.pf, self.boards, self.events, self.notes, self.cleans, self.act_ok = {"push": True}, [], [], [], [], True
        self.idles_left = 0  # idle periods before the person types stop
        self.f = au.files(os.path.join(self.home, "repo"))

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

    def await_flows(self, issues, deadline, f=None):
        self.events.append(("wait", tuple(issues), f is not None))
        return True

    def idle(self, f, minutes):
        self.events.append(("idle",))
        if self.idles_left <= 0:
            self.ask_stop()
        self.idles_left -= 1

    def ask_stop(self, how="graceful"):
        with open(self.f["stop"], "w") as fh:
            fh.write(how)

    def read(self, cfg, root, auto=False):
        self.auto = auto
        board = self.boards.pop(0) if len(self.boards) > 1 else self.boards[0]
        if isinstance(board, BaseException):
            raise board
        return dict({"repo": "o/r", "work": [], "flows": [], "busy": [], "human": [], "errors": [], "fps": {}}, **board)

    @property
    def sessions(self):
        return [e[1] for e in self.events if e[0] == "session"]

    def args(self, **kw):
        return SimpleNamespace(**dict(dict(every=5, wait_flows=240, retry=60, session_timeout=360, permission_mode="auto",
                                           max_budget_usd=None, plugin_dir=None, auto=False, until_idle=False, dry_run=False), **kw))

    def run_loop(self, **kw):
        return au.run(self.args(**kw), {}, os.path.join(self.home, "repo"))

    def log(self):
        with open(self.f["log"], encoding="utf-8") as fh:
            return fh.read()

    @staticmethod
    def board(*work, flows=(), human=(), **fps):
        """A board read: work items (#n, or (#n, act)) in rank order, each ticket's fingerprint given as t<n>=…"""
        items = [{"issue": w, "stage": "ready", "why": "x", "rank": 4, "prio": 0} if isinstance(w, int) else
                 {"issue": w[0], "stage": "in_review", "why": "y", "rank": -1, "prio": 0, "act": w[1]} for w in work]
        return {"work": items, "flows": [{"issue": n, "stage": "in_review", "why": "flow"} for n in flows],
                "human": [{"issue": n, "stage": "ready_to_merge", "why": "chờ merge"} for n in human], "fps": {k[1:]: v for k, v in fps.items()}}

    def test_an_idle_board_opens_no_session_and_waits_until_a_stop(self):
        self.boards = [{"human": [{"issue": 7, "stage": "in_qc", "why": "chờ QC tay"}]}]
        self.idles_left = 2
        self.assertEqual(self.run_loop(), 0)
        self.assertEqual(self.events, [("idle",)] * 3)  # read again every --every minutes, no session
        self.assertEqual(self.log().count("chờ người: #7 chờ QC tay"), 1)  # said once, not every read
        self.assertIn("dừng theo yêu cầu", self.log())
        self.assertFalse(os.path.exists(self.f["stop"]) or os.path.exists(self.f["live"]))

    def test_one_ticket_a_session_in_rank_order(self):
        self.boards = [self.board(42, 43, t42="a", t43="a"), self.board(43, t42="b", t43="a"), self.board(t42="b", t43="b")]
        self.run_loop()
        self.assertEqual(self.sessions, [42, 43])
        self.assertIn("session 1: #42 ready · x · sau đó: #43 x", self.log())

    def test_the_ticket_reaches_a_gate_before_the_next_starts(self):
        self.boards = [self.board(42, 43, t42="a", t43="a"),
                       self.board(43, flows=[42], t42="b", t43="a"),  # DEV handed its flows to staging
                       self.board(43, 42, t42="c", t43="a"),  # flows over, DEV verify: #43 ranks first, #42 is the loop's
                       self.board(43, human=[42], t42="d", t43="a"),  # Ready to Merge
                       self.board(t42="d", t43="b")]
        self.run_loop()
        self.assertEqual(self.events, [("session", 42), ("wait", (42,), False), ("session", 42), ("session", 43), ("idle",)])
        self.assertIn("#42: xong lượt của loop — chờ người: chờ merge", self.log())

    def test_a_stop_waits_for_the_ticket_without_spinning(self):
        def session(a, root, f, issue):
            self.events.append(("session", issue))
            self.ask_stop()
            return 0
        self.boards = [self.board(42, t42="a"),
                       self.board(42, flows=[41], t41="a", t42="b"),  # another ticket's flows: the wait must not end at the stop
                       self.board(42, t41="b", t42="b"), self.board(human=[42], t41="b", t42="c")]
        with mock.patch.object(au, "run_session", side_effect=session):
            self.run_loop()
        self.assertEqual(self.events, [("session", 42), ("wait", (41,), False), ("session", 42)])

    def test_a_stop_now_during_a_board_read_is_not_taken_for_a_github_error(self):
        self.boards = [self.board(42, t42="a"), au.Stopped()]  # SIGTERM lands in the read after the session
        self.assertEqual(self.run_loop(), 0)
        self.assertEqual(self.sessions, [42])
        self.assertIn("dừng ngay theo yêu cầu", self.log())
        self.assertNotIn("wake lỗi", self.log())

    def test_a_failed_read_after_a_session_still_judges_it(self):
        self.boards = [self.board(42, 43, t42="a", t43="a"), SystemExit(3), self.board(42, 43, t42="a", t43="a"),
                       self.board(42, t42="a", t43="b")]
        self.idles_left = 1  # the wait for GitHub to come back is not the person's stop
        self.run_loop()
        self.assertEqual(self.sessions, [42, 43])  # #42 changed nothing: parked, not run again at once
        self.assertIn("#42: session không đổi gì", self.log())

    def test_running_flows_of_any_ticket_hold_the_next_session(self):
        self.boards = [self.board(42, flows=[41], t41="a", t42="a"), self.board(42, t41="b", t42="a"), self.board(t42="b")]
        self.run_loop()
        self.assertEqual(self.events, [("wait", (41,), True), ("session", 42), ("idle",)])  # not the loop's ticket: a stop ends the wait

    def test_a_long_staging_run_pings_once_and_the_loop_still_waits(self):
        self.boards = [self.board(flows=[41], t41="a")] * 3 + [self.board(t41="b")]
        self.run_loop(wait_flows=-1)
        self.assertEqual([e[0] for e in self.events], ["wait", "wait", "wait", "idle"])
        self.assertEqual(len(self.notes), 1)
        self.assertIn("flow staging #41 chạy quá", self.notes[0])

    def test_a_session_that_moves_nothing_parks_its_ticket_and_the_loop_goes_on(self):
        self.boards = [self.board(42, 43, t42="a", t43="a"), self.board(42, 43, t42="a", t43="a"), self.board(42, t42="a", t43="b")]
        self.run_loop()
        self.assertEqual(self.sessions, [42, 43])  # #42 waits; #43 still gets its turn
        self.assertIn("#42: session không đổi gì (exit 0)", self.log())
        self.assertIn("chờ thử lại: #42", self.log())
        self.events = []
        self.boards = [self.board(42, t42="a")]
        self.run_loop()
        self.assertEqual(self.sessions, [])  # same ticket, nothing new: no session
        self.boards = [self.board(42, t42="c"), self.board(t42="d")]
        self.run_loop()
        self.assertEqual(self.sessions, [42])  # the ticket changed (a person answered, a PR got a comment)
        self.boards = [self.board(42, t42="e")]
        self.events = []
        self.run_loop()
        memo = au.memo(self.f)
        memo["held"]["42"]["until"] = time.time() - 1
        au.memo(self.f, memo)
        self.events = []
        self.boards = [self.board(42, t42="e"), self.board(t42="f")]
        self.run_loop()
        self.assertEqual(self.sessions, [42])  # retry time passed

    def test_a_failing_session_that_moves_nothing_pings_the_person(self):
        self.boards = [self.board(42, t42="a")]
        with mock.patch.object(au, "run_session", return_value=1):
            self.run_loop()
        self.assertEqual(len(self.notes), 1)
        self.assertIn("session #42 exit 1", self.notes[0])

    def test_no_push_no_session_and_one_ping(self):
        self.pf = {"push": False, "push_error": "credential"}
        self.boards = [self.board(42, t42="a")]
        self.idles_left = 1
        self.run_loop()
        self.run_loop()
        self.assertEqual(self.sessions, [])
        self.assertEqual(self.notes, ["agentflow-autorun o/r: credential"])
        self.pf = {"push": True}
        self.boards = [self.board(42, t42="a"), self.board(t42="b")]
        self.run_loop()
        self.assertEqual(self.sessions, [42])
        self.assertNotIn("notified", au.memo(self.f))

    def test_moves_that_only_write_run_in_code_before_any_session(self):
        self.boards = [self.board((41, "done"), (40, "finalize"), 42, t40="a", t41="a", t42="a"), self.board(42, t42="a"),
                       self.board(t42="b")]
        self.run_loop()
        self.assertEqual(self.events, [("done", 41), ("finalize", 40), ("session", 42), ("idle",)])

    def test_a_move_code_cannot_make_goes_to_a_session(self):
        self.act_ok = False  # finalize exit 4: DEV verify has a screenshot to look at
        self.boards = [self.board((40, "finalize"), t40="a"), self.board((40, "finalize"), t40="a"), self.board(t40="b")]
        self.run_loop()
        self.assertEqual(self.events, [("finalize", 40), ("session", 40), ("idle",)])

    def test_a_move_that_left_the_ticket_as_it_was_is_not_made_twice(self):
        self.boards = [self.board((40, "finalize"), t40="a"), self.board((40, "finalize"), t40="a"), self.board(t40="b")]
        self.run_loop()
        self.assertEqual(self.events, [("finalize", 40), ("session", 40), ("idle",)])

    def auto_board(self, *issues, **fps):
        board = self.board(*issues, **fps)
        for w in board["work"]:
            w["auto"] = True
        return board

    def test_auto_turns_autopilot_on_right_before_the_ticket_s_session(self):
        first = self.auto_board(42, 43, t42="a", t43="a")
        second = self.auto_board(43, t42="c", t43="a")
        self.boards = [first, dict(first, work=[dict(first["work"][0], auto=None), first["work"][1]], fps={"42": "b", "43": "a"}),
                       second, self.board(43, t42="c", t43="b"), self.board(t42="c", t43="c")]
        self.run_loop(auto=True)
        self.assertTrue(self.auto)  # the board is read as an --auto loop sees it
        self.assertEqual(self.events, [("autopilot", 42), ("session", 42), ("autopilot", 43), ("session", 43), ("idle",)])
        self.assertNotIn("không đổi gì", self.log())

    def test_a_ticket_autopilot_could_not_be_written_on_waits_for_the_retry(self):
        self.act_ok = False
        self.boards = [self.auto_board(42, t42="a"), dict(self.auto_board(42, t42="a"), work=self.auto_board(42)["work"] + self.board(43)["work"],
                                                         fps={"42": "a", "43": "a"}), self.auto_board(42, t42="a", t43="b")]
        self.run_loop(auto=True)
        self.assertEqual(self.events, [("autopilot", 42), ("session", 43), ("idle",)])  # no session without it, the next ticket goes on
        self.assertIn("chờ thử lại: #42", self.log())

    def test_a_read_that_does_not_show_the_write_yet_does_not_write_twice(self):
        self.boards = [self.auto_board(42, t42="a"), self.auto_board(42, t42="a"), self.board(42, t42="b"), self.board(t42="c")]
        self.idles_left = 1
        self.run_loop(auto=True)
        self.assertEqual([e for e in self.events if e[0] != "idle"], [("autopilot", 42), ("session", 42)])

    def test_dry_run_opens_nothing_and_moves_nothing(self):
        self.boards = [self.board((41, "done"), 42, t41="a", t42="a")]
        self.assertEqual(self.run_loop(dry_run=True), 0)
        self.assertEqual(self.events, [])
        self.assertIn("code: #41 done (dry-run)", self.log())
        self.assertIn("session 1: #42", self.log())
        self.boards = [self.auto_board(42, t42="a")]
        self.assertEqual(self.run_loop(dry_run=True, auto=True), 0)
        self.assertEqual(self.events, [])
        self.assertIn("code: #42 autopilot (dry-run)", self.log())

    def test_until_idle_returns_once_no_ticket_has_work(self):
        self.boards = [self.board(42, t42="a"), self.board(t42="b")]
        self.assertEqual(self.run_loop(until_idle=True), 0)
        self.assertEqual(self.events, [("session", 42)])

    def test_one_loop_per_repo(self):
        os.makedirs(self.home, exist_ok=True)
        with open(self.f["lock"], "w") as held, mock.patch.object(au.time, "sleep"):
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.boards = [self.board(42, t42="a")]
            self.assertEqual(self.run_loop(), 3)
        self.assertEqual(self.events, [])
        self.assertIn("loop của repo này đang chạy", self.log())

    def test_stop_lets_the_ticket_reach_its_gate_first(self):
        def session(a, root, f, issue):
            self.events.append(("session", issue))
            self.ask_stop()  # typed while #42's session runs
            return 0
        self.boards = [self.board(42, 43, t42="a", t43="a"), self.board(42, 43, t42="b", t43="a"),
                       self.board(43, human=[42], t42="c", t43="a")]
        with mock.patch.object(au, "run_session", side_effect=session):
            self.assertEqual(self.run_loop(), 0)
        self.assertEqual(self.sessions, [42, 42])  # #42's next step still ran; #43 waits for the next start
        self.assertIn("dừng theo yêu cầu", self.log())

    def test_stop_now_ends_the_loop_inside_a_session(self):
        self.boards = [self.board(42, 43, t42="a", t43="a")]
        with mock.patch.object(au, "run_session", side_effect=au.Stopped()):
            self.assertEqual(self.run_loop(), 0)
        self.assertIn("dừng ngay theo yêu cầu", self.log())
        self.assertFalse(os.path.exists(self.f["live"]))
        self.assertIsNone(au.running(self.f))

    def test_the_loop_moves_to_the_installed_plugin_between_tickets(self):
        self.boards = [self.board(42, t42="a"), self.board(t42="b")]
        tool = os.path.join(self.home, "new", "bin", "agentflow-autorun")
        seen = []

        def installed(root):
            return tool if self.sessions else None  # the update lands while #42 runs

        with mock.patch.object(au, "installed_tool", side_effect=installed), \
                mock.patch.object(au.os, "execv", side_effect=lambda exe, argv: seen.append(argv) or self.ask_stop()):
            self.run_loop()
        self.assertEqual(self.sessions, [42])
        self.assertEqual(seen[0][:3], [sys.executable, "-I", tool])
        self.assertIn("plugin đổi bản", self.log())
        seen.clear()
        with mock.patch.object(au, "installed_tool", return_value=tool), mock.patch.object(au.os, "execv", side_effect=seen.append):
            self.run_loop(plugin_dir="/pinned")
        self.assertEqual(seen, [])  # --plugin-dir pins

    def test_worktrees_of_finished_tickets_go_once_the_board_is_idle(self):
        self.boards = [dict(self.board(42, t42="a"), clean=[3]), dict(self.board(t42="b"), clean=[3, 42])]
        self.idles_left = 2
        self.run_loop()
        # once, after the sessions, from the newest read; no session holds a ticket: leftover staging worktrees go too
        self.assertEqual((self.sessions, self.cleans), ([42], [([3, 42], True)]))
        self.cleans = []
        with mock.patch.object(au.claims, "listing", return_value=[{"issue": 7, "live": True}]):  # a person's /do #7 runs
            self.boards = [dict(self.board(), clean=[3])]
            self.run_loop()
            self.boards = [self.board()]
            self.run_loop()
        self.assertEqual(self.cleans, [([3], False)])

    def test_clean_keeps_unpushed_work_and_says_so_once(self):
        mem = {}
        result = json.dumps({"removed": ["/r/.claude/worktrees/af-3"], "kept": ["/r/.claude/worktrees/af-4"]})
        with mock.patch.object(au.subprocess, "run", return_value=SimpleNamespace(stdout=result + "\n")) as run:
            self.clean_real(os.path.join(self.home, "repo"), [3, 4], self.f, mem)
            self.clean_real(os.path.join(self.home, "repo"), [4], self.f, mem)
            self.clean_real(os.path.join(self.home, "repo"), [], self.f, mem, staging=True)
        self.assertEqual(run.call_args_list[0][0][0][-5:], ["clean", "--issue", "3", "--issue", "4"])
        self.assertEqual(run.call_args_list[-1][0][0][-2:], ["clean", "--staging"])
        self.assertEqual(self.log().count("giữ worktree"), 1)
        self.assertIn("dọn worktree của ticket đã xong: af-3", self.log())

    def test_the_log_keeps_its_newest_half_past_its_cap(self):
        with mock.patch.object(au, "LOG_MAX", 1000):
            for i in range(100):
                au.log(self.f, "dòng %03d" % i)
        text = self.log()
        self.assertLess(len(text.encode()), 1100)
        self.assertIn("dòng 099", text)
        self.assertNotIn("dòng 000", text)
        self.assertTrue(text.splitlines()[0][:4].isdigit())  # cut at a line start

    clean_real = staticmethod(au.clean_worktrees)  # the real one: setUp patches au.clean_worktrees

    def test_github_down_opens_nothing_and_reads_again_later(self):
        with mock.patch.object(au, "wake", side_effect=SystemExit(3)):
            self.assertEqual(self.run_loop(until_idle=True), 1)
            self.assertEqual(self.events, [])
            self.assertEqual(self.run_loop(), 0)
        self.assertEqual(self.events, [("idle",)])


class Session(unittest.TestCase):
    def test_a_fresh_headless_session_holds_one_ticket(self):
        a = SimpleNamespace(permission_mode="auto", max_budget_usd=5.0, plugin_dir="/x/agentflow")
        cmd = au.session_command(a, 42)
        self.assertEqual(cmd[1:3], ["-p", "/agentflow:do #42 --tick"])
        self.assertIn("--max-budget-usd", cmd)
        self.assertEqual(cmd[-2:], ["--plugin-dir", os.path.realpath("/x/agentflow")])

    def fake_claude(self, tmp):
        fake = os.path.join(tmp, "claude")
        with open(fake, "w") as fh:  # SLOW: a tool that ignores TERM outlives the session's own process
            fh.write("#!/bin/sh\necho $$ > \"$PIDFILE\"\necho \"args: $*\"\necho \"autorun=$AGENTFLOW_AUTORUN\"\n"
                     "if [ \"$SLOW\" = 1 ]; then (trap '' TERM; exec sleep 60) & echo $! > \"$PIDFILE.tool\"; sleep 30; fi\nexit 0\n")
        os.chmod(fake, 0o755)
        return fake

    def test_run_session_logs_and_times_out(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(au, "HOME", tmp):
            f = au.files(tmp)
            a = SimpleNamespace(permission_mode="auto", max_budget_usd=None, plugin_dir=None, session_timeout=1)
            with mock.patch.dict(os.environ, {"AGENTFLOW_CLAUDE": self.fake_claude(tmp), "PIDFILE": os.path.join(tmp, "pid")}):
                self.assertEqual(au.run_session(a, tmp, f, 42), 0)
                with open(f["log"]) as fh:
                    text = fh.read()
                self.assertIn("args: -p /agentflow:do #42 --tick --chrome --permission-mode auto", text)
                self.assertIn("autorun=1", text)
                self.assertNotIn("session", au._json(f["live"]))
                a.session_timeout = 0.02
                with mock.patch.dict(os.environ, {"SLOW": "1"}):
                    started = time.time()
                    self.assertEqual(au.run_session(a, tmp, f, 42), 124)
                    self.assertLess(time.time() - started, 25)

    def test_stop_now_ends_the_session_with_the_loop(self):
        import signal
        import threading
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(au, "HOME", tmp):
            f = au.files(tmp)
            a = SimpleNamespace(permission_mode="auto", max_budget_usd=None, plugin_dir=None, session_timeout=1)
            previous = signal.signal(signal.SIGTERM, au._stopped)
            self.addCleanup(signal.signal, signal.SIGTERM, previous)
            timer = threading.Timer(1.0, os.kill, (os.getpid(), signal.SIGTERM))
            with mock.patch.dict(os.environ, {"AGENTFLOW_CLAUDE": self.fake_claude(tmp), "PIDFILE": os.path.join(tmp, "pid"), "SLOW": "1"}):
                timer.start()
                started = time.time()
                with self.assertRaises(au.Stopped):
                    au.run_session(a, tmp, f, 42)
            self.assertLess(time.time() - started, 20)
            for name in ("pid", "pid.tool"):
                with open(os.path.join(tmp, name)) as fh:
                    pid = int(fh.read())
                deadline = time.time() + 5
                while time.time() < deadline and alive(pid):
                    time.sleep(0.1)
                self.assertFalse(alive(pid), name)  # the session went with the loop, and so did its tool
            self.assertNotIn("session", au._json(f["live"]))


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


def alive(pid):
    """A process still there (a zombie of this test counts as gone)."""
    try:
        os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


class StartStop(unittest.TestCase):
    """start puts `run` in the background, detached and without the env of the Claude Code session that typed it; stop asks it
    to end after its ticket, or at once. A fake `run` stands in: it takes the lock and says what it does, like the loop."""

    FAKE = (
        "import fcntl, json, os, signal, sys, time\n"
        "fh = open(os.environ['FAKE_LOCK'], 'w')\n"
        "fcntl.flock(fh, fcntl.LOCK_EX)\n"
        "with open(os.environ['FAKE_MARK'], 'w') as m:\n"
        "    json.dump({'argv': sys.argv[1:], 'claudecode': os.environ.get('CLAUDECODE'), 'own_session': os.getsid(0) == os.getpid()}, m)\n"
        "if os.environ.get('FAKE_STUBBORN'):\n"
        "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "with open(os.environ['FAKE_LIVE'], 'w') as l:\n"
        "    json.dump({'pid': os.getpid(), 'since': time.time(), 'doing': 'session #42: x', 'issue': 42}, l)\n"
        "time.sleep(60)\n")

    def setUp(self):
        quiet = warnings.catch_warnings()  # start returns while its child runs: that is the point
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        warnings.filterwarnings("ignore", "subprocess .* is still running", ResourceWarning)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        patcher = mock.patch.object(au, "HOME", self.home)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = os.path.join(self.home, "repo")
        os.makedirs(self.root)
        self.f = au.files(self.root)
        self.script = os.path.join(self.home, "fake-run")
        with open(self.script, "w") as fh:
            fh.write(self.FAKE)
        self.mark = os.path.join(self.home, "mark.json")

    def start(self, auto=False, **env):
        a = SimpleNamespace(every=5, retry=60, wait_flows=240, session_timeout=360, permission_mode="auto", max_budget_usd=None, plugin_dir=None,
                            auto=auto)
        env = dict(FAKE_LOCK=self.f["lock"], FAKE_LIVE=self.f["live"], FAKE_MARK=self.mark, CLAUDECODE="1", **env)
        with mock.patch.dict(os.environ, env), mock.patch.object(au, "__file__", self.script):
            res = au.start(a, self.root)
        if res.get("pid"):
            self.addCleanup(self.kill, res["pid"])
        return res

    @staticmethod
    def kill(pid):
        try:
            os.kill(pid, 9)
        except OSError:
            pass

    def test_start_runs_the_loop_detached_once(self):
        res = self.start()
        self.assertTrue(res.get("started"), res)
        mark = au._json(self.mark)
        self.assertEqual(mark["argv"][:3], ["run", "--every", "5"])
        self.assertIsNone(mark["claudecode"])  # not a child of the Claude Code session that typed it
        self.assertTrue(mark["own_session"])  # closing the terminal does not end it
        self.assertTrue(self.start().get("running"))  # one loop per repo
        st = au.status(self.f)
        self.assertEqual((st["running"], st["pid"], st["ticket"], st["doing"]), (True, res["pid"], 42, "session #42: x"))

    def test_start_auto_reaches_the_loop_and_a_loop_without_it_is_said(self):
        res = self.start(auto=True)
        self.assertTrue(res["auto"])
        self.assertIn("--auto", au._json(self.mark)["argv"])
        self.assertFalse(au.status(self.f)["auto"])  # the fake loop's record has no `auto`: it runs without
        again = self.start(auto=True)
        self.assertIn("KHÔNG có --auto", again["note"])
        au.live(self.f, auto=True)
        self.assertTrue(au.status(self.f)["auto"])
        self.assertNotIn("KHÔNG", self.start(auto=True)["note"])

    def test_stop_asks_the_loop_to_end_after_its_ticket(self):
        self.assertEqual(au.stop(self.f), {"running": False})
        res = self.start()
        out = au.stop(self.f)
        self.assertEqual((out["stopping"], out["after"]), (True, "#42 tới cổng người"))
        self.assertEqual(au.stop_requested(self.f), "graceful")
        self.assertEqual(au.status(self.f)["stopping"], "graceful")
        self.assertIsNotNone(au.running(self.f))  # it goes on: the loop reads the request between steps
        self.kill(res["pid"])

    def test_stop_now_ends_the_loop_at_once(self):
        res = self.start()
        out = au.stop(self.f, now=True, grace=10)
        self.assertEqual((out["stopped"], out["pid"], out["ticket"], out["forced"]), (True, res["pid"], 42, False))
        self.assertIsNone(au.running(self.f))
        self.assertFalse(au.status(self.f)["running"])

    def test_exec_hands_the_lock_over(self):
        os.makedirs(self.home, exist_ok=True)
        held = open(self.f["lock"], "w")
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX)
        with mock.patch.dict(os.environ, {au.LOCK_FD: str(os.dup(held.fileno()))}):
            lock = au.take_lock(self.f)  # what the exec'd loop does first: no gap where stop or start sees no loop
            self.assertNotIn(au.LOCK_FD, os.environ)  # its sessions do not get it
        self.addCleanup(lock.close)
        self.assertIsNotNone(au.running(self.f))

    def test_stop_now_kills_a_loop_that_does_not_end(self):
        self.start(FAKE_STUBBORN="1")
        out = au.stop(self.f, now=True, grace=1)
        self.assertTrue(out["forced"])
        deadline = time.time() + 5
        while au.running(self.f) is not None and time.time() < deadline:
            time.sleep(0.1)
        self.assertIsNone(au.running(self.f))


class Installed(unittest.TestCase):
    def test_the_plugin_installed_for_this_repo_first_then_the_user_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            tools = {}
            for name in ("proj", "user", "other"):
                os.makedirs(os.path.join(tmp, name, "bin"))
                tools[name] = os.path.join(tmp, name, "bin", "agentflow-autorun")
                open(tools[name], "w").close()
            repo = os.path.join(tmp, "repo")
            os.makedirs(repo)
            entries = [{"scope": "user", "installPath": os.path.join(tmp, "user")},
                       {"scope": "project", "projectPath": os.path.join(tmp, "elsewhere"), "installPath": os.path.join(tmp, "other")},
                       {"scope": "local", "projectPath": repo, "installPath": os.path.join(tmp, "proj")}]
            os.makedirs(os.path.join(tmp, "plugins"))
            with open(os.path.join(tmp, "plugins", "installed_plugins.json"), "w") as fh:
                json.dump({"plugins": {"agentflow@m": entries, "other@m": [{"scope": "user", "installPath": "/x"}]}}, fh)
            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp}):
                self.assertEqual(au.installed_tool(repo), tools["proj"])
                self.assertEqual(au.installed_tool(os.path.join(tmp, "another")), tools["user"])
                os.remove(tools["proj"])
                self.assertEqual(au.installed_tool(repo), tools["user"])


class Check(unittest.TestCase):
    """What doctor (and so /agentflow:init) says about the loop: claude on PATH with the loop's permission mode, the plugin
    Claude Code installed for the repo (the sessions' /agentflow:do), whether the loop runs."""

    HELP = '#!/bin/sh\necho "Usage: claude [options]"\necho "  --permission-mode <mode>  Permission mode (choices: %s)"\n'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        self.config = os.path.join(self.tmp, "config")
        os.makedirs(os.path.join(self.config, "plugins"))
        self.claude = os.path.join(self.tmp, "claude")
        self.help('"acceptEdits", "auto",\n  "bypassPermissions", "plan"')
        env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.config, "AGENTFLOW_CLAUDE": self.claude})
        env.start()
        self.addCleanup(env.stop)
        home = mock.patch.object(au, "HOME", os.path.join(self.tmp, "home"))
        home.start()
        self.addCleanup(home.stop)

    def help(self, choices):
        with open(self.claude, "w") as fh:
            fh.write(self.HELP % choices.replace('"', '\\"'))
        os.chmod(self.claude, 0o755)

    def install(self, version, scope="local", project=None):
        folder = os.path.join(self.tmp, "cache", version)
        os.makedirs(os.path.join(folder, "bin"), exist_ok=True)
        os.makedirs(os.path.join(folder, ".claude-plugin"), exist_ok=True)
        open(os.path.join(folder, "bin", "agentflow-autorun"), "w").close()
        with open(os.path.join(folder, ".claude-plugin", "plugin.json"), "w") as fh:
            json.dump({"version": version}, fh)
        entry = {"scope": scope, "installPath": folder}
        if scope != "user":
            entry["projectPath"] = project or self.repo
        with open(os.path.join(self.config, "plugins", "installed_plugins.json"), "w") as fh:
            json.dump({"plugins": {"agentflow@m": [entry]}}, fh)

    def check(self):
        return {level: [m for lv, m in res if lv == level] for res in [au.check(self.repo)] for level in ("ok", "warn", "fail")}

    def test_ready_when_claude_and_the_plugin_for_this_repo_are_there(self):
        self.install(au.plugin_version(os.path.join(au.HERE, "..")))
        res = self.check()
        self.assertEqual((res["fail"], res["warn"]), ([], []))
        self.assertTrue(any("loop không chạy" in m and "agentflow-autorun start" in m for m in res["ok"]))

    def test_no_plugin_for_this_repo_fails_the_loop(self):
        self.install("9.9.9", project=os.path.join(self.tmp, "another"))  # installed for another repo only
        self.assertTrue(any("chưa cài agentflow cho repo này" in m for m in self.check()["fail"]))
        self.install("9.9.9", scope="user")  # user scope reaches every repo
        res = self.check()
        self.assertEqual(res["fail"], [])
        self.assertTrue(any("9.9.9" in m for m in res["warn"]))  # not the version of this command: the loop runs that one

    def test_a_loop_pinned_to_a_plugin_dir_needs_no_install(self):
        plugin = os.path.realpath(os.path.join(au.HERE, ".."))
        with mock.patch.object(au, "running", return_value={"pid": 7, "plugin_dir": plugin}):
            res = self.check()
        self.assertEqual(res["fail"], [])
        self.assertTrue(any("--plugin-dir" in m and plugin in m for m in res["ok"]))

    def test_claude_missing_or_without_the_loops_permission_mode_fails(self):
        self.install(au.plugin_version(os.path.join(au.HERE, "..")))
        self.help('"acceptEdits", "plan"')
        self.assertTrue(any("--permission-mode auto" in m for m in self.check()["fail"]))
        os.remove(self.claude)
        self.assertTrue(any("không thấy lệnh" in m for m in self.check()["fail"]))

    def test_a_running_loop_says_its_ticket_and_step(self):
        self.install(au.plugin_version(os.path.join(au.HERE, "..")))
        f = au.files(os.path.realpath(self.repo))
        with mock.patch.object(au, "running", return_value={"pid": 7, "since": time.time(), "issue": 42, "doing": "session #42: x"}):
            ok = self.check()["ok"]
        self.assertTrue(any(m.startswith("loop đang chạy (pid 7") and "#42 · session #42: x" in m for m in ok), ok)
        self.assertFalse(os.path.exists(f["lock"]))  # looking creates nothing

    def test_check_prints_json_and_fails_on_a_fail(self):
        tool = os.path.join(ROOT, "bin", "agentflow-autorun")
        env = dict(os.environ, AGENTFLOW_AUTORUN_HOME=os.path.join(self.tmp, "home"))
        res = subprocess.run([sys.executable, "-I", tool, "check"], cwd=self.repo, env=env, capture_output=True, text=True, timeout=60)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(res.returncode, 1)  # no plugin installed for this repo
        self.assertIn("fail", [level for level, _ in out["checks"]])


class Status(unittest.TestCase):
    def test_status_shows_the_end_of_the_log_and_tickets_still_parked(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.object(au, "HOME", home):
            f = au.files(os.path.join(home, "r"))
            self.assertEqual(au.status(f), {"running": False, "log": f["log"], "held": [], "tail": []})  # the loop never ran here
            au.memo(f, {"held": {"7": {"until": time.time() + 600}, "8": {"until": time.time() - 5}}})
            with open(f["log"], "w", encoding="utf-8") as fh:
                fh.write("".join("line %d\n" % i for i in range(20)))
            res = au.status(f)
            self.assertEqual([h["issue"] for h in res["held"]], [7])  # #8's retry time has passed
            self.assertEqual(res["tail"], ["line %d" % i for i in range(8, 20)])


if __name__ == "__main__":
    unittest.main()
