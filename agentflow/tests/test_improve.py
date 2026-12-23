#!/usr/bin/env python3
"""bin/agentflow-improve: the campaign state /agentflow:audit-improve keeps on GitHub between runs. The parts that decide
(features, status, the run's queue, the person's auto-ready rule, the stored state, how tickets are filed) run here on a
fake GitHub."""

import importlib.machinery
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def load():
    loader = importlib.machinery.SourceFileLoader("agentflow_improve", os.path.join(ROOT, "bin", "agentflow-improve"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


imp = load()
bd = imp.board()
audit = imp.audit()


def area(name, kind="ui", surface="mobile", files=("lib/routes.dart",)):
    return {"area": name, "kind": kind, "surface": surface, "files": list(files), "count": 1}


AREAS = [
    area("mobile /"), area("mobile /auth"), area("web /login", surface="web"), area("web /register", surface="web"),
    area("API auth /login", kind="api", surface="backend"), area("API auth /account-deletion", kind="api", surface="backend"),
    area("mobile /account/edit"), area("web /account/delete", surface="web"), area("mobile /pt/bookings"),
    area("mobile /pay/transfer"), area("API payment /webhook", kind="api", surface="backend"),
    area("API media /upload", kind="api", surface="backend"),
]


class Features(unittest.TestCase):
    def test_groups_routes_api_and_aliases(self):
        rows = {f["feature"]: f for f in imp.group_features(AREAS)}
        self.assertEqual(sorted(rows), ["account", "auth", "home", "media", "payment", "pt"])
        self.assertIn("API auth /account-deletion", rows["account"]["areas"])  # the path's feature when a screen has it
        self.assertIn("API auth /login", rows["auth"]["areas"])
        self.assertEqual(rows["auth"]["surfaces"], ["backend", "mobile", "web"])
        self.assertFalse(rows["media"]["ui"])
        self.assertNotIn("auth", rows["account"]["tokens"])  # `API auth /account-deletion` does not make auth files account's

    def test_config_aliases_merge_features(self):
        rows = {f["feature"]: f for f in imp.group_features(AREAS + [area("web /train", surface="web")], {"pt": ["train"]})}
        self.assertIn("web /train", rows["pt"]["areas"])
        self.assertNotIn("train", rows)

    def test_big_feature_splits_by_second_segment_and_keeps_an_entity_together(self):
        areas = []
        for name in ("bookings", "brands", "finance", "payouts", "refunds", "reviews"):
            areas += [area("web /admin/%s" % name, surface="web"), area("API admin /%s" % name, kind="api", surface="backend")]
        rows = imp.group_features(areas, max_areas=5)
        self.assertEqual([f["feature"] for f in rows], ["admin/bookings–brands", "admin/finance–payouts", "admin/refunds–reviews"])
        self.assertEqual(rows[0]["tokens"], ["bookings", "brands"])
        self.assertTrue(all(len(f["areas"]) <= 5 for f in rows))

    def test_touches(self):
        self.assertTrue(imp.touches(["workout"], "mobile/lib/workout_session_cubit.dart"))
        self.assertTrue(imp.touches(["pt"], "mobile/lib/features/pt/booking.dart"))
        self.assertFalse(imp.touches(["pt"], "mobile/lib/ptr.dart"))  # a short word must be whole
        self.assertFalse(imp.touches(["auth"], "lib/oauth.dart"))
        self.assertFalse(imp.touches([], "lib/x.dart"))


class Status(unittest.TestCase):
    T = {1: {"state": "OPEN", "closed_at": None}, 2: {"state": "CLOSED", "closed_at": "2026-12-10T00:00:00Z"}}

    def test_states(self):
        self.assertEqual(imp.feature_status(None, {}, []), "chờ")
        self.assertEqual(imp.feature_status({"sha": "a", "tickets": [1, 2]}, self.T, []), "đang sửa")
        self.assertEqual(imp.feature_status({"sha": "a", "tickets": [2]}, self.T, []), "xác minh")
        verified = {"sha": "a", "tickets": [2], "verified": "2026-12-11T00:00:00Z"}
        self.assertEqual(imp.feature_status(verified, self.T, []), "đạt")
        self.assertEqual(imp.feature_status(verified, self.T, ["lib/pt/x.dart"]), "đổi code")
        self.assertEqual(imp.feature_status({"sha": "a"}, {}, []), "đạt")


class Queue(unittest.TestCase):
    """The run takes every feature with work, in order; the person can name one."""
    CFG = imp.improve_cfg({"improve": {"wip": 2}})

    def features(self):
        return imp.group_features(AREAS)

    def test_verify_then_audit_by_churn_then_reaudit(self):
        feats = self.features()
        statuses = {f["feature"]: "đạt" for f in feats}
        statuses.update(auth="xác minh", pt="chờ", media="chờ", account="đổi code", payment="đang sửa")
        state = {"features": {"auth": {"sha": "a", "tickets": [7]}, "account": {"sha": "x"}}}
        calls = []

        def churned():
            calls.append(1)
            return ["mobile/lib/features/pt/a.dart"] * 3

        got = imp.queue(feats, statuses, {"account": ["a", "b"]}, state, self.CFG, churned)
        self.assertEqual([(x["kind"], x["feature"]) for x in got],
                         [("verify", "auth"), ("audit", "pt"), ("audit", "media"), ("reaudit", "account")])
        self.assertEqual((got[0]["lenses"], got[0]["known"]), (["frontend"], [7]))
        self.assertEqual(got[1]["lenses"], ["frontend", "design", "backend"])
        self.assertEqual(got[2]["lenses"], ["frontend", "backend"])  # no screen: nothing for the design expert
        self.assertEqual(got[3]["since"], "x")
        self.assertEqual(len(calls), 1)
        self.assertEqual(imp.queue(feats, {f["feature"]: "đạt" for f in feats}, {}, state, self.CFG, churned), [])
        self.assertEqual(len(calls), 1)  # nothing waits for its first audit: no git log

    def test_plan_hands_each_feature_out_once(self):
        issue = {"number": 3, "body": imp.render("o/r", imp.parse_state(""), self.features(), {}, {})}
        cfg = {"improve": {"auto_ready": {"enabled": True}}}
        res = imp.plan(bd, cfg, ROOT, "o/r", issue, self.features(), "HEAD")
        self.assertEqual(res["action"]["kind"], "audit")
        first = res["action"]["feature"]
        self.assertEqual(len(res["queue"]), 6)
        self.assertEqual(res["queue"][0], "audit %s" % first)
        self.assertEqual((res["promote"], res["held"]), ([], []))
        res = imp.plan(bd, cfg, ROOT, "o/r", issue, self.features(), "HEAD", skip=[first])
        self.assertNotEqual(res["action"]["feature"], first)
        names = [f["feature"] for f in self.features()]
        res = imp.plan(bd, cfg, ROOT, "o/r", issue, self.features(), "HEAD", skip=names)
        self.assertEqual(res["action"]["kind"], "done")
        self.assertIn("6 chờ", res["action"]["why"])

    def test_the_person_names_a_feature(self):
        issue = {"number": 3, "body": ""}
        res = imp.plan(bd, {}, ROOT, "o/r", issue, self.features(), "HEAD", feature="pt")
        self.assertEqual((res["action"]["kind"], res["action"]["areas"], res["queue"]), ("audit", ["mobile /pt/bookings"], ["audit pt"]))
        res = imp.plan(bd, {}, ROOT, "o/r", issue, self.features(), "HEAD", feature="pt", skip=["pt"])
        self.assertEqual(res["action"], {"kind": "done", "why": "xong `pt`"})
        res = imp.plan(bd, {}, ROOT, "o/r", issue, self.features(), "HEAD", feature="nope")
        self.assertEqual(res["action"]["kind"], "error")
        self.assertIn("pt", res["action"]["why"])


BODY = ("### Tiêu chí nghiệm thu\n- [ ] Khi khách mở Lịch PT, thì danh sách hiện buổi đã đặt\n\n### Hành vi không đổi\n- Đặt lịch\n\n"
        "Nguồn: agentflow-improve · frontend/pt/booking-list · %s · %s · @abc1234")
CFG = {"labels": {"blocked": "blocked", "needs_info": "needs-info", "platform": {"mobile": "platform:mobile"}},
       "classify": "label", "types": {"Bug": "fix"}}


def node(sev="cao", effort="S", labels=("Bug", "platform:mobile"), title="Lịch PT không hiện buổi đã đặt", number=41):
    return {"number": number, "labels": list(labels), "body": BODY % (sev, effort), "title": title, "type": None}


PARENT = ("### Vấn đề và mục tiêu\nHội viên không thấy buổi đã đặt\n\nNguồn: agentflow-improve · nhóm · cao · M · @abc1234")


class AutoReady(unittest.TestCase):
    RULE = imp.improve_cfg({"improve": {"auto_ready": {"enabled": True}}})["auto_ready"]

    def test_matching_bug_goes(self):
        self.assertIsNone(imp.auto_ready_why(bd, CFG, self.RULE, node()))

    def test_each_condition_holds_it_back(self):
        cases = [(node(labels=("Improvement", "platform:mobile")), "type"), (node(sev="thấp"), "sev"),
                 (node(effort="L"), "effort"), (node(title="Thanh toán lỗi khi pay"), "vùng rủi ro"),
                 (node(labels=("Bug",)), "nền tảng"), (node(labels=("Bug", "platform:mobile", "blocked")), "blocked")]
        for ticket, why in cases:
            with self.subTest(why):
                self.assertIn(why, imp.auto_ready_why(bd, CFG, self.RULE, ticket))
        human = dict(node(), body="### Tiêu chí nghiệm thu\n- [ ] x")
        self.assertIn("không phải ticket của audit-improve", imp.auto_ready_why(bd, CFG, self.RULE, human))
        vague = dict(node(), body=(BODY % ("cao", "S")).replace("hiện buổi đã đặt", "hiển thị đúng"))
        self.assertIn("ac-lint", imp.auto_ready_why(bd, CFG, self.RULE, vague))

    def test_a_parent_goes_when_every_sub_does(self):
        parent = {"number": 40, "labels": ["Improvement", "platform:mobile"], "body": PARENT, "title": "Cho hội viên thấy lịch PT",
                  "type": None}
        self.assertIsNone(imp.auto_ready_why(bd, CFG, self.RULE, parent, [node(number=41), node(effort="M", number=42)]))
        why = imp.auto_ready_why(bd, CFG, self.RULE, parent, [node(number=41), node(sev="thấp", number=42)])
        self.assertEqual(why, "sub #42: sev thấp ngoài luật")
        self.assertIn("nền tảng", imp.auto_ready_why(bd, CFG, self.RULE, dict(parent, labels=["Improvement"]), [node()]))

    def test_off_unless_the_person_turns_it_on(self):
        self.assertFalse(imp.improve_cfg({})["auto_ready"]["enabled"])
        self.assertFalse(imp.improve_cfg({"improve": {"auto_ready": {"enabled": "yes"}}})["auto_ready"]["enabled"])


class State(unittest.TestCase):
    def test_round_trip_and_record(self):
        state = imp.parse_state("")
        findings = [{"id": "frontend:F1", "fp": "frontend/pt/a", "sev": "cao"}, {"id": "design:F2", "fp": "design/pt/b", "sev": "thấp"}]
        imp.apply_record(state, "pt", "audit", "abc1234def", "2026-12-18", "beta", findings, {"frontend:F1": 41}, parents=[40])
        self.assertEqual(state["features"]["pt"]["tickets"], [40, 41])
        self.assertEqual(state["ledger"]["frontend/pt/a"]["ticket"], 41)
        self.assertEqual(state["ledger"]["design/pt/b"]["state"], "ghi nhận")
        feats = imp.group_features(AREAS)
        body = imp.render("o/r", state, feats, {"pt": "đang sửa"}, {41: {"state": "OPEN"}})
        self.assertIn("| pt | 1 | đang sửa | 2026-12-18 @abc1234 | beta | #40 · #41 |", body)
        self.assertEqual(imp.parse_state(body), state)
        self.assertEqual(sorted(json.loads(imp.STATE.search(body).group(1))), ["features", "ledger"])
        imp.apply_record(state, "pt", "audit", "fff", "2026-12-19", None, [{"id": "frontend:F1", "fp": "frontend/pt/a", "sev": "cao"}], {})
        self.assertEqual(state["ledger"]["frontend/pt/a"]["ticket"], 41)  # a re-audit keeps the ticket a fingerprint already has

    def test_verify_keeps_the_audit(self):
        state = imp.parse_state("")
        imp.apply_record(state, "pt", "audit", "a", "2026-12-18")
        imp.apply_record(state, "pt", "verify", "b", "2026-12-20")
        e = state["features"]["pt"]
        self.assertEqual((e["sha"], e["date"], e["verified_sha"]), ("a", "2026-12-18", "b"))
        self.assertGreater(e["verified"], "2026-12-18")

    def test_worst_level(self):
        self.assertEqual(imp.worst_level([{"level": "Production"}, {"level": "Beta"}]), "beta")
        self.assertIsNone(imp.worst_level([]))


COVER_RUN = ("## Bản đồ phủ\n\n| Vùng | admin | member | guest |\n|---|---|---|---|\n"
             "| mobile /pt/bookings | ✓ | ✗ frontend:F1 | ⛔ |\n| mobile /pay/transfer | ✓ | · | · |\n| mobile / | · | · | · |\n\n"
             "## Xác minh sửa\n- #12 ✓\n- #13 ✗\n")


class Coverage(unittest.TestCase):
    """The campaign issue is the audit's only state: the coverage map (area × role) lives in it."""

    def test_run_merges_into_the_map_and_round_trips(self):
        state = imp.parse_state("")
        state["coverage"]["mobile /"] = {"cells": {"admin": "✓"}, "sha": "aaaaaaa", "date": "2026-11-01", "level": "Beta"}
        state["roles"] = ["admin"]
        tested, ok, bad = imp.merge_coverage(state, COVER_RUN, "b" * 40, "2026-12-18", {"frontend:F1": "#45"},
                                             {"mobile /pt/bookings": "Prototype", "mobile /": "Production"})
        self.assertEqual(sorted(tested), ["mobile /pay/transfer", "mobile /pt/bookings"])
        self.assertEqual((ok, bad), (1, 1))
        self.assertEqual(state["roles"], ["admin", "member", "guest"])
        row = state["coverage"]["mobile /pt/bookings"]
        self.assertEqual((row["cells"]["member"], row["sha"], row["level"]), ("✗ #45", "bbbbbbb", "Prototype"))
        self.assertEqual(state["coverage"]["mobile /"]["level"], "Beta")  # graded without a test this run: ignored
        body = imp.render("o/r", state, imp.group_features(AREAS), {}, {}, 12)
        self.assertIn("## Bản đồ phủ (3/12 vùng đã test)", body)
        self.assertIn("| mobile /pt/bookings | ✓ | ✗ #45 | ⛔ | Prototype | @bbbbbbb 2026-12-18 |", body)
        back = imp.parse_state(body)
        self.assertEqual(back["coverage"], state["coverage"])
        self.assertNotIn("coverage", body.split("<!-- agentflow:improve")[1])  # the table is the store, not the JSON

    def test_a_long_map_drops_its_oldest_rows_to_fit_the_issue(self):
        state = imp.parse_state("")
        state["roles"] = ["admin"]
        for i in range(3000):
            state["coverage"]["web /area-%04d" % i] = {"cells": {"admin": "✓"}, "sha": "a" * 7,
                                                        "date": "2026-%02d-01" % (1 + i % 12), "level": None}
        body = imp.render("o/r", state, [], {}, {})
        self.assertLess(len(body), 65536)
        kept = imp.parse_state(body)["coverage"]
        self.assertTrue(kept and len(kept) < 3000)
        self.assertEqual({r["date"] for r in kept.values()} & {"2026-01-01"}, set())  # the oldest went first


class WorkFiles(unittest.TestCase):
    """plan.json + known.md: what the auditors read, from the campaign issue."""

    def test_order_cells_and_known(self):
        state = imp.parse_state("")
        state["roles"] = ["admin", "member"]
        state["coverage"] = {"mobile /pt/bookings": {"cells": {"admin": "✓", "member": "✗ #12"}, "sha": None, "date": "2026-11-01",
                                                     "level": "Beta"}}
        state["ledger"] = {"frontend/pt/booking-list": {"sev": "cao", "feature": "", "ticket": 12, "state": "ticket"},
                           "ux/pay/copy": {"sev": "thấp", "feature": "", "ticket": None, "state": "ghi nhận"},
                           "frontend/pt/slots": {"sev": "vừa", "feature": "pt", "ticket": None, "state": "ghi nhận"}}
        feats = imp.group_features(AREAS + [area("mobile /pt/slots")])
        action = imp.make_action("audit", [f for f in feats if f["feature"] == "pt"], "x", ["frontend"], state)
        nodes = {12: {"state": "CLOSED", "closed_at": "2026-12-01T00:00:00Z"}}
        amap = {"areas": AREAS + [area("mobile /pt/slots")], "roles": [{"role": "admin"}], "missing_accounts": ["owner"]}
        work = imp.work_files(None, "o/r", ROOT, "HEAD", action, {"state": state, "nodes": nodes, "features": feats}, amap)
        sel = work["plan"]["selected"]
        self.assertEqual([(s["area"], s["why"]) for s in sel], [("mobile /pt/bookings", "verify #12"), ("mobile /pt/slots", "new")])
        self.assertEqual(sel[0]["cells"], {"admin": "✓", "member": "✗ #12"})
        self.assertEqual((work["plan"]["roles"], work["plan"]["covered_before"], work["plan"]["level"] if "level" in work["plan"] else None),
                         (["admin", "member"], 1, None))
        self.assertEqual(sel[0]["level"], "Beta")
        self.assertEqual(work["known"], ["frontend/pt/booking-list → #12 closed", "frontend/pt/slots → ghi nhận"])  # pay is another feature


FRONTEND = """# audit frontend · o/r @abc1234 · 2026-12-19
Phạm vi: pt

## F1. Hiện buổi đã đặt trong Lịch PT
- fp: frontend/pt/booking-list
- check: FE1
- type: Bug
- sev: cao
- effort: S
- platform: mobile
- verify: tái hiện
- evidence: audit-pt-member-list.png

### Phương án
- A: nạp lại danh sách sau khi đặt xong — lợi: đúng ngay · giá: một lần gọi API · rủi ro: thấp · effort S
### Khuyến nghị
A — danh sách là nguồn duy nhất người dùng nhìn
### Tiêu chí nghiệm thu
- [ ] Khi hội viên mở Lịch PT, thì buổi đã đặt hiện trong danh sách
### Hành vi không đổi
- Đặt lịch

## F2. Giữ buổi đã chọn khi đặt lịch lỗi
- fp: frontend/pt/booking-lost
- check: FE4
- type: Bug
- sev: vừa
- effort: M
- platform: mobile
- verify: tái hiện
- evidence: audit-pt-member-error.png

### Phương án
- A: giữ lựa chọn trong state của màn — lợi: không mất thao tác · giá: sửa một màn · rủi ro: thấp · effort M
- B: lưu nháp ở server — lợi: giữ qua thiết bị · giá: thêm API · rủi ro: dữ liệu rác · effort L
### Khuyến nghị
A — đủ cho lỗi này; B khi cần đặt lịch qua nhiều thiết bị
### Tiêu chí nghiệm thu
- [ ] Khi đặt lịch lỗi, thì buổi đã chọn vẫn được chọn
### Hành vi không đổi
- Đặt lịch thành công

## F3. Đưa flow Lịch PT vào regression
- fp: frontend/pt/flow
- check: FE11
- type: Task
- sev: vừa
- effort: S
- verify: tái hiện
- evidence: audit-pt-flow.log — _audit/pt.yaml pass

### Phương án
- A: đưa flow thăm dò vào thư mục regression — lợi: CUJ có lưới · giá: một file · rủi ro: thấp · effort S
- B: viết lại bằng test api — lợi: nhanh · giá: không kiểm màn · rủi ro: sót lỗi hiển thị · effort S
### Khuyến nghị
A — lỗi nằm ở màn, cần flow e2e
### Tiêu chí nghiệm thu
- [ ] Khi chạy flow Lịch PT trên staging, thì flow pass 3 lần
### Hành vi không đổi
- Flow khác
"""
BROKEN = {"FE1": "F1", "FE4": "F2", "FE11": "F3"}


def checklist(lens="frontend", prefix="FE", broken=BROKEN):
    """`## Checklist` of a run: the criteria of references/audit-<lens>.md, three of them broken by the findings above."""
    with open(os.path.join(ROOT, "references", "audit-%s.md" % lens), encoding="utf-8") as fh:
        codes = re.findall(r"^\| *(%s\d+) *\|" % prefix, fh.read(), re.M)
    rows = []
    for code in codes:
        if code in broken:
            rows.append("| %s | ✗ | %s |" % (code, broken[code]))
        elif code == codes[-1]:
            rows.append("| %s | · | không có staging.url |" % code)
        else:
            rows.append("| %s | ✓ | audit-pt-member-list.png |" % code)
    return "\n## Checklist\n| Mã | Kết quả | Bằng chứng |\n|---|---|---|\n%s\n" % "\n".join(rows)


TICKETS = """# tickets · pt · o/r @abc1234

## T1. Cho hội viên thấy và giữ lịch PT đã đặt
- type: Bug

### Vấn đề và mục tiêu
Hội viên không thấy buổi đã đặt (audit-pt-member-list.png) và mất buổi đã chọn khi đặt lỗi. Mục tiêu: lịch đúng sau mỗi lần đặt.

## T1.1. Hiện buổi đã đặt trong Lịch PT
- findings: frontend:F1

## T1.2. Giữ buổi đã chọn khi đặt lịch lỗi
- findings: frontend:F2

## Không lên ticket
- frontend:F3 — đã có #9
"""
FIELDS = {"Status": ["Backlog", "Ready"], "Priority": ["P0", "P1", "P2"], "Size": ["XS", "S", "M", "L", "XL"]}


class FakeGitHub:
    """agentflow-board's client: issues numbered from 100, every write kept."""

    def __init__(self, fail_at=None):
        self.calls, self.n, self.fail_at, self.writes = [], 99, fail_at, 0
        self.proj = {"id": "P", "fields": {"nodes": [
            {"id": "F_" + name, "name": name, "options": [{"id": "%s_%s" % (name, o), "name": o} for o in opts]}
            for name, opts in FIELDS.items()]}}

    def __getattr__(self, name):
        return getattr(bd, name)  # ac-lint, field, _kind: the real ones

    def get_project(self, url):
        return self.proj

    def http(self, method, path, body=None):
        self.calls.append((method, path, body))
        self.writes += 1
        if self.writes == self.fail_at:
            raise RuntimeError("HTTP 502 %s %s" % (method, path))
        if method == "POST" and path.endswith("/issues"):
            self.n += 1
            return {"number": self.n, "id": 9000 + self.n, "node_id": "I_%d" % self.n}
        return {}

    def gql(self, query, **kw):
        self.calls.append(("GQL", re.search(r"\{\s*(\w+)\(", query).group(1), kw))
        return {"addProjectV2ItemById": {"item": {"id": "item_%s" % kw.get("c")}}}


CFG_FILE = {"board": {"url": "https://github.com/orgs/o/projects/1", "status": {"backlog": "Backlog"},
                      "fields": {"priority": "Priority", "size": "Size"}},
            "labels": {"platform": {"mobile": "platform:mobile", "web": "platform:web"}},
            "classify": "label", "types": {"Feature": "feat", "Improvement": "improve", "Bug": "fix", "Task": "chore"}}


class Filing(unittest.TestCase):
    """A feature's tickets: the editor's groups as parent + sub-issues under the campaign, on the board at Backlog."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        os.makedirs(os.path.join(self.dir, "findings"))
        with open(os.path.join(self.dir, "findings", "frontend.md"), "w", encoding="utf-8") as fh:
            fh.write(FRONTEND)
        with open(os.path.join(self.dir, "tickets.md"), "w", encoding="utf-8") as fh:
            fh.write(TICKETS)

    def plan(self):
        return audit.plan_tickets(self.dir, CFG_FILE)

    def test_editor_groups_become_parent_and_subs(self):
        plan = self.plan()
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["skipped"], [{"id": "frontend:F3", "why": "đã có #9", "dupe": 9}])
        gh = FakeGitHub()
        by_finding, parents, made, error = imp.file_tickets(imp.Filer(gh, CFG_FILE, "o/r"), 3, plan["tickets"], "abc1234def")
        self.assertIsNone(error)
        self.assertEqual((by_finding, parents, made), ({"frontend:F1": 101, "frontend:F2": 102}, [100], [{"issue": 100, "subs": [101, 102]}]))
        posts = [c for c in gh.calls if c[0] == "POST" and c[1] == "/repos/o/r/issues"]
        parent, sub = posts[0][2], posts[1][2]
        self.assertEqual((parent["title"], parent["labels"]), ("Cho hội viên thấy và giữ lịch PT đã đặt", ["platform:mobile", "Bug"]))
        self.assertTrue(parent["body"].endswith("Nguồn: agentflow-improve · nhóm · cao · M · @abc1234"))
        self.assertIn("Khi hội viên mở Lịch PT", sub["body"])
        self.assertTrue(sub["body"].endswith("Nguồn: agentflow-improve · frontend/pt/booking-list · cao · S · @abc1234"))
        links = [(c[1], c[2]["sub_issue_id"]) for c in gh.calls if c[1].endswith("/sub_issues")]
        self.assertEqual(links, [("/repos/o/r/issues/3/sub_issues", 9100), ("/repos/o/r/issues/100/sub_issues", 9101),
                                 ("/repos/o/r/issues/100/sub_issues", 9102)])
        patch = next(c for c in gh.calls if c[0] == "PATCH")
        self.assertIn("### Việc con (một PR)\n- #101 Hiện buổi đã đặt trong Lịch PT\n- #102 Giữ buổi", patch[2]["body"])
        sets = [c[2]["o"] for c in gh.calls if c[0] == "GQL" and c[1] == "updateProjectV2ItemFieldValue"]
        self.assertEqual(sets[:3], ["Status_Backlog", "Priority_P0", "Size_M"])  # parent: cao, S + M = 3 points
        self.assertEqual(sets[3:6], ["Status_Backlog", "Priority_P0", "Size_S"])
        self.assertEqual(sets[6:9], ["Status_Backlog", "Priority_P1", "Size_M"])

    def test_issue_type_and_a_size_never_the_last_option(self):
        cfg = dict(CFG_FILE, classify="issue-type")
        gh = FakeGitHub()
        gh.proj["fields"]["nodes"][2]["options"] = [{"id": "Size_S", "name": "S"}, {"id": "Size_M", "name": "M"}, {"id": "Size_L", "name": "L"}]
        ticket = dict(standalone_of(self.plan(), "frontend:F2"), effort="L")
        imp.file_tickets(imp.Filer(gh, cfg, "o/r"), 3, [ticket], "abc")
        post = next(c for c in gh.calls if c[0] == "POST" and c[1] == "/repos/o/r/issues")
        self.assertEqual((post[2]["type"], post[2]["labels"]), ("Bug", ["platform:mobile"]))
        sizes = [c[2]["o"] for c in gh.calls if c[0] == "GQL" and c[2].get("f") == "F_Size"]
        self.assertEqual(sizes, ["Size_M"])  # L is this board's last option: "split first"

    def test_a_failed_write_stops_and_says_what_was_created(self):
        gh = FakeGitHub(fail_at=4)  # parent, its link to the campaign, the first sub, then its link fails
        filer = imp.Filer(gh, CFG_FILE, "o/r")
        by_finding, parents, made, error = imp.file_tickets(filer, 3, self.plan()["tickets"], "abc")
        self.assertIn("HTTP 502", error)
        self.assertEqual((parents, made, filer.created), ([100], [{"issue": 100, "subs": []}], [100, 101]))
        self.assertEqual(by_finding, {})

    def test_without_the_editor_each_high_or_medium_finding_is_its_own_ticket(self):
        os.remove(os.path.join(self.dir, "tickets.md"))
        plan = self.plan()
        self.assertTrue(plan["errors"])
        tickets = imp.standalone(plan["findings"])
        self.assertEqual([t["ids"] for t in tickets], [["frontend:F1"], ["frontend:F3"], ["frontend:F2"]])  # ranked: sev, then cheaper first
        self.assertTrue(all(not t["subs"] for t in tickets))

    def test_record_files_subs_and_parents_under_the_feature(self):
        state = imp.parse_state("")
        plan = self.plan()
        imp.apply_record(state, "pt", "audit", "c" * 40, "2026-12-19", None, plan["findings"], {"frontend:F1": 101, "frontend:F2": 102},
                         {"frontend:F3": 9}, [100])
        self.assertEqual(state["features"]["pt"]["tickets"], [100, 101, 102])
        self.assertEqual(state["ledger"]["frontend/pt/flow"], {"sev": "vừa", "feature": "pt", "ticket": 9, "state": "ticket"})
        self.assertNotIn(9, state["features"]["pt"]["tickets"])  # a duplicate of an open issue is not campaign work


class FakeRepo(FakeGitHub):
    """FakeGitHub that also keeps the campaign issue and answers ticket_nodes."""

    def __init__(self):
        super().__init__()
        self.campaign = None

    def http(self, method, path, body=None):
        if method == "GET" and "labels=audit-improve" in path:
            return [self.campaign] if self.campaign else []
        res = super().http(method, path, body)
        if method == "POST" and path.endswith("/issues") and "audit-improve" in (body or {}).get("labels", []):
            self.campaign = dict(res, body=body["body"], labels=[{"name": "audit-improve"}])
        if method == "PATCH" and self.campaign and path.endswith("/issues/%d" % self.campaign["number"]):
            self.campaign["body"] = body["body"]
        return res

    def gql(self, query, **kw):
        if "repository(" in query:
            empty = {"nodes": []}
            return {"repository": {"i%s" % n: {"state": "OPEN", "closedAt": None, "title": "t", "body": "", "labels": empty,
                                               "issueType": None, "projectItems": empty, "parent": None, "subIssues": empty}
                                   for n in re.findall(r"i(\d+): issue", query)}}
        return super().gql(query, **kw)


class Run(unittest.TestCase):
    """next → the agents' files → file → next: one feature end to end on a fake GitHub."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.gh = FakeRepo()
        board, config = imp.board, imp.config
        imp.board, imp.config = (lambda: self.gh), (lambda: (CFG_FILE, ROOT))
        self.addCleanup(setattr, imp, "board", board)
        self.addCleanup(setattr, imp, "config", config)
        self.map = os.path.join(self.tmp.name, "map.json")
        with open(self.map, "w", encoding="utf-8") as fh:
            json.dump({"areas": AREAS, "roles": [{"role": "member"}], "missing_accounts": []}, fh)
        self.out = os.path.join(self.tmp.name, "run")

    def call(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf), self.assertRaises(SystemExit) as cm:
            imp.main(list(argv))
        return cm.exception.code, json.loads(buf.getvalue().strip().splitlines()[-1])

    def next(self):
        return self.call("next", "o/r", "--map", self.map, "--out", self.out, "--sha", "abc1234def", "--feature", "pt",
                         "--base", "HEAD")

    def test_one_feature_end_to_end(self):
        code, res = self.next()
        self.assertEqual((code, res["created"], res["campaign"], res["queue"]), (0, True, 100, ["audit pt"]))
        d = res["action"]["dir"]
        self.assertEqual((res["action"]["max"], res["action"]["area_count"]), (8, 1))
        self.assertEqual(sorted(os.listdir(d)), ["action.json", "evidence", "findings", "known.md", "plan.json"])
        for name, text in (("findings/frontend.md", FRONTEND + checklist()), ("tickets.md", TICKETS),
                           ("decisions.md", "- frontend:F2: B — đặt lịch qua nhiều thiết bị là hướng sản phẩm quý này\n"),
                           ("evidence/audit-pt-member-list.png", ""), ("evidence/audit-pt-member-error.png", ""),
                           ("evidence/audit-pt-flow.log", ""),
                           ("coverage.md", "## Bản đồ phủ\n\n| Vùng | member |\n|---|---|\n| mobile /pt/bookings | ✗ frontend:F1 |\n")):
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        code, res = self.call("file", "o/r", "--dir", d)
        self.assertEqual(code, 0, res)
        self.assertEqual((res["tickets"], res["dupes"], res["fallback"], res["status"]), (["#101 (#102 #103)"], ["#9"], None, "đang sửa"))
        self.assertEqual((res["high"], res["noted"], res["covered"]), (1, 0, [0, 1, 12]))
        self.assertEqual((res["checks"], res["decided"]), ({"frontend": "10/14 ✗ FE1 FE4 FE11 ⋯ FE14"}, 1))
        body = self.gh.campaign["body"]
        self.assertIn("| mobile /pt/bookings | ✗ #102 |", body)
        self.assertIn("#101 · #102 · #103", body)
        self.assertIn("## Checklist chuyên gia", body)
        self.assertIn("| pt | 10/14 ✗ FE1 FE4 FE11 ⋯ FE14 | — | — |", body)
        comment = next(c[2]["body"] for c in self.gh.calls if c[0] == "POST" and c[1].endswith("/issues/100/comments"))
        self.assertIn("### Checklist `pt` · @abc1234", comment)
        self.assertIn("| FE1 | Chức năng theo role | ✗ | #102 |", comment)  # a broken criterion names the ticket filed for it
        self.assertIn("| FE11 | Automation: độ phủ | ✗ | #9 |", comment)
        self.assertIn("| FE14 | Quan sát được | · | không có staging.url |", comment)
        sub = next(c[2]["body"] for c in self.gh.calls if c[0] == "POST" and c[1].endswith("/issues") and "Giữ buổi" in c[2]["title"])
        self.assertIn("### Hướng đã chốt\nB — đặt lịch qua nhiều thiết bị là hướng sản phẩm quý này (chuyên gia khuyến nghị A)", sub)
        self.assertEqual(self.next()[1]["action"], {"kind": "done", "why": "xong `pt`"})

    def test_a_verify_without_the_frontend_records_nothing(self):
        d = self.next()[1]["action"]["dir"]
        with open(os.path.join(d, "action.json"), encoding="utf-8") as fh:
            act = json.load(fh)
        with open(os.path.join(d, "action.json"), "w", encoding="utf-8") as fh:
            json.dump(dict(act, kind="verify"), fh)
        code, res = self.call("file", "o/r", "--dir", d)
        self.assertEqual((code, res["recorded"]), (0, False))
        self.assertEqual([c for c in self.gh.calls if c[0] == "PATCH"], [])


def standalone_of(plan, fid):
    return next(t for t in imp.standalone(plan["findings"]) if t["ids"] == [fid])


class Config(unittest.TestCase):
    def test_validator(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import afconfig
        problems = []
        afconfig._check_improve({"wip": 0, "experts": ["frontend", "seo"], "auto_ready": {"enabled": "on", "sev": ["gấp"], "exclude": "("}},
                                lambda m: problems.append(m), lambda m: None)
        text = " ".join(problems)
        for part in ("improve.wip", "seo", "enabled", "gấp", "exclude"):
            self.assertIn(part, text)


if __name__ == "__main__":
    unittest.main()
