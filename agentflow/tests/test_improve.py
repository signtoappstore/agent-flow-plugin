#!/usr/bin/env python3
"""bin/agentflow-improve: the campaign state /agentflow:audit-improve keeps on GitHub between ticks. The parts that decide
(features, status, next action, the person's auto-ready rule, the stored state, the launchd job) are pure and run here."""

import datetime as dt
import importlib.machinery
import importlib.util
import os
import plistlib
import sys
import unittest
from types import SimpleNamespace

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def load():
    loader = importlib.machinery.SourceFileLoader("agentflow_improve", os.path.join(ROOT, "bin", "agentflow-improve"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


imp = load()
bd = imp.board()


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


class Action(unittest.TestCase):
    CFG = imp.improve_cfg({"improve": {"wip": 2}})

    def features(self):
        return imp.group_features(AREAS)

    def test_verify_first_then_audit_by_churn(self):
        feats = self.features()
        statuses = {f["feature"]: "chờ" for f in feats}
        statuses["auth"] = "xác minh"
        state = {"features": {"auth": {"sha": "a", "tickets": [7]}}}
        got = imp.pick_action(feats, statuses, {}, state, self.CFG, 0, [])
        self.assertEqual((got["kind"], got["feature"], got["lenses"], got["known"]), ("verify", "auth", ["qa"], [7]))
        statuses["auth"] = "đạt"
        got = imp.pick_action(feats, statuses, {}, state, self.CFG, 0, ["mobile/lib/features/pt/a.dart"] * 3)
        self.assertEqual((got["kind"], got["feature"]), ("audit", "pt"))
        self.assertEqual(got["lenses"], ["qa", "ux", "product", "arch"])

    def test_backend_only_feature_gets_qa_and_arch(self):
        feats = self.features()
        statuses = {f["feature"]: "đạt" for f in feats}
        statuses["media"] = "chờ"
        got = imp.pick_action(feats, statuses, {}, {"features": {}}, self.CFG, 0, [])
        self.assertEqual((got["feature"], got["lenses"]), ("media", ["qa", "arch"]))

    def test_full_campaign_waits_then_reaudits_then_idles(self):
        feats = self.features()
        statuses = {f["feature"]: "chờ" for f in feats}
        self.assertEqual(imp.pick_action(feats, statuses, {}, {"features": {}}, self.CFG, 4, [])["kind"], "idle")
        statuses = {f["feature"]: "đạt" for f in feats}
        statuses["pt"] = "đổi code"
        got = imp.pick_action(feats, statuses, {"pt": ["a", "b"]}, {"features": {"pt": {"sha": "x"}}}, self.CFG, 0, [])
        self.assertEqual((got["kind"], got["feature"], got["since"]), ("reaudit", "pt", "x"))
        statuses["pt"] = "đạt"
        self.assertEqual(imp.pick_action(feats, statuses, {}, {"features": {}}, self.CFG, 0, [])["kind"], "idle")


BODY = ("### Tiêu chí nghiệm thu\n- [ ] Khi khách mở Lịch PT, thì danh sách hiện buổi đã đặt\n\n### Hành vi không đổi\n- Đặt lịch\n\n"
        "Nguồn: agentflow-improve · qa/pt/booking-list · %s · %s · @abc1234")
CFG = {"labels": {"blocked": "blocked", "needs_info": "needs-info", "platform": {"mobile": "platform:mobile"}},
       "classify": "label", "types": {"Bug": "fix"}}


def node(sev="cao", effort="S", labels=("Bug", "platform:mobile"), title="Lịch PT không hiện buổi đã đặt"):
    return {"labels": list(labels), "body": BODY % (sev, effort), "title": title, "type": None}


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

    def test_off_unless_the_person_turns_it_on(self):
        self.assertFalse(imp.improve_cfg({})["auto_ready"]["enabled"])
        self.assertFalse(imp.improve_cfg({"improve": {"auto_ready": {"enabled": "yes"}}})["auto_ready"]["enabled"])


class State(unittest.TestCase):
    def test_round_trip_and_record(self):
        state = imp.parse_state("")
        findings = [{"id": "qa:F1", "fp": "qa/pt/a", "sev": "cao"}, {"id": "ux:F2", "fp": "ux/pt/b", "sev": "thấp"}]
        imp.apply_record(state, "pt", "audit", "abc1234def", "2026-12-18", "beta", findings, imp._pairs("qa:F1=#41, x=y"))
        self.assertEqual(state["features"]["pt"]["tickets"], [41])
        self.assertEqual(state["ledger"]["qa/pt/a"]["ticket"], 41)
        self.assertEqual(state["ledger"]["ux/pt/b"]["state"], "ghi nhận")
        feats = imp.group_features(AREAS)
        body = imp.render("o/r", state, feats, {"pt": "đang sửa"}, {41: {"state": "OPEN"}})
        self.assertIn("| pt | 1 | đang sửa | 2026-12-18 @abc1234 | beta | #41 |", body)
        self.assertEqual(imp.parse_state(body), state)
        imp.apply_record(state, "pt", "audit", "fff", "2026-12-19", None, [{"id": "qa:F1", "fp": "qa/pt/a", "sev": "cao"}], {})
        self.assertEqual(state["ledger"]["qa/pt/a"]["ticket"], 41)  # a re-audit keeps the ticket a fingerprint already has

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
             "| mobile /pt/bookings | ✓ | ✗ qa:F1 | ⛔ |\n| mobile /pay/transfer | ✓ | · | · |\n| mobile / | · | · | · |\n\n"
             "## Xác minh sửa\n- #12 ✓\n- #13 ✗\n")
LEGACY_BODY = ("Phạm vi: cả sản phẩm\n\n## Sức khoẻ\n\n| Ngày | @sha |\n|---|---|\n| 2026-11-01 | @aaaaaaa |\n\n"
               "## Bản đồ phủ\n\n| Vùng | admin | member | Mức | Lần cuối |\n|---|---|---|---|---|\n"
               "| mobile /pt/bookings | ✓ | ✗ #12 | Beta | @aaaaaaa 2026-11-01 |\n| mobile /auth | · | · | · | — |\n\n"
               "## Sổ phát hiện\n\n| # | fp | sev | tiêu đề | ticket |\n|---|---|---|---|---|\n"
               "| 1 | `qa/pt/booking-list` | cao | Lịch PT trống | #12 |\n| 2 | `ux/pay/copy` | thấp | Chữ | ghi nhận |\n"
               "| 3 | `arch/auth/token` | vừa | Token | đã có #9 |\n\nagentflow-checklist\n")


class Coverage(unittest.TestCase):
    """The campaign issue is the audit's only state: the coverage map (area × role) of 3.14–3.21 checklists lives in it."""

    def test_run_merges_into_the_map_and_round_trips(self):
        state = imp.parse_state("")
        state["coverage"]["mobile /"] = {"cells": {"admin": "✓"}, "sha": "aaaaaaa", "date": "2026-11-01", "level": "Beta"}
        state["roles"] = ["admin"]
        tested, ok, bad = imp.merge_coverage(state, COVER_RUN, "b" * 40, "2026-12-18", {"qa:F1": "#45"},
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

    def test_legacy_checklist_issue_imports_ledger_and_map(self):
        state = imp.parse_state("")
        imp.apply_legacy(state, LEGACY_BODY)
        self.assertEqual(state["ledger"]["qa/pt/booking-list"], {"sev": "cao", "feature": "", "ticket": 12, "state": "ticket"})
        self.assertEqual(state["ledger"]["ux/pay/copy"]["state"], "ghi nhận")
        self.assertEqual(state["ledger"]["arch/auth/token"]["ticket"], 9)
        self.assertEqual(list(state["coverage"]), ["mobile /pt/bookings"])  # an untested row is not coverage
        self.assertEqual(state["roles"], ["admin", "member"])
        self.assertEqual(state["features"], {})  # old tickets stay out of the WIP count


class Scope(unittest.TestCase):
    CFG = imp.improve_cfg({})

    def test_feature_and_focus(self):
        feats, state = imp.group_features(AREAS), imp.parse_state("")
        got = imp.chosen_action(feats, AREAS, state, self.CFG, feature="pt")
        self.assertEqual((got["kind"], got["areas"]), ("audit", ["mobile /pt/bookings"]))
        self.assertEqual(imp.chosen_action(feats, AREAS, state, self.CFG, feature="nope")["kind"], "error")
        got = imp.chosen_action(feats, AREAS, state, self.CFG, focus="login")
        self.assertEqual((got["kind"], got["features"]), ("focus", ["auth"]))
        self.assertEqual(sorted(got["areas"]), ["API auth /login", "web /login"])
        self.assertEqual(imp.chosen_action(feats, AREAS, state, self.CFG, focus="payment")["kind"], "audit")  # a feature's name
        got = imp.chosen_action(feats, AREAS + [area("web /reports", surface="web", files=["web/src/reports/x.ts"])], state,
                                self.CFG, focus="src/reports")
        self.assertEqual(got["areas"], ["web /reports"])  # by file
        self.assertEqual(imp.chosen_action(feats, AREAS, state, self.CFG, focus="zzz")["kind"], "error")

    def test_focus_record_files_each_ticket_under_its_feature_and_keeps_the_audit(self):
        state = imp.parse_state("")
        feats = [f for f in imp.group_features(AREAS) if f["feature"] in ("auth", "pt")]
        findings = [{"id": "qa:F1", "fp": "qa/pt/booking-list", "sev": "cao"}, {"id": "qa:F2", "fp": "qa/login/otp", "sev": "vừa"},
                    {"id": "qa:F3", "fp": "qa/auth/dup", "sev": "vừa"}]
        owners = {f["id"]: imp.owner_of(f["fp"], feats) for f in findings}
        imp.apply_record(state, "auth,pt", "focus", "c" * 40, "2026-12-18", "beta", findings,
                         {"qa:F1": 50, "qa:F2": 51}, {"qa:F3": 9}, owners)
        self.assertEqual((state["features"]["pt"]["tickets"], state["features"]["auth"]["tickets"]), ([50], [51]))
        self.assertNotIn("sha", state["features"]["pt"])  # some areas tested: the feature is not audited yet
        self.assertEqual(state["ledger"]["qa/auth/dup"], {"sev": "vừa", "feature": "auth", "ticket": 9, "state": "ticket"})
        self.assertNotIn(9, state["features"]["auth"]["tickets"])  # a duplicate of an open issue is not campaign work


class WorkFiles(unittest.TestCase):
    """plan.json + known.md: what the auditors read (3.14 `agentflow-audit plan`, now from the campaign issue)."""

    def test_order_cells_and_known(self):
        state = imp.parse_state("")
        state["roles"] = ["admin", "member"]
        state["coverage"] = {"mobile /pt/bookings": {"cells": {"admin": "✓", "member": "✗ #12"}, "sha": None, "date": "2026-11-01",
                                                     "level": "Beta"}}
        state["ledger"] = {"qa/pt/booking-list": {"sev": "cao", "feature": "", "ticket": 12, "state": "ticket"},
                           "ux/pay/copy": {"sev": "thấp", "feature": "", "ticket": None, "state": "ghi nhận"},
                           "qa/pt/slots": {"sev": "vừa", "feature": "pt", "ticket": None, "state": "ghi nhận"}}
        feats = imp.group_features(AREAS + [area("mobile /pt/slots")])
        action = imp.make_action("audit", [f for f in feats if f["feature"] == "pt"], "x", ["qa"], state)
        nodes = {12: {"state": "CLOSED", "closed_at": "2026-12-01T00:00:00Z"}}
        amap = {"areas": AREAS + [area("mobile /pt/slots")], "roles": [{"role": "admin"}], "missing_accounts": ["owner"]}
        work = imp.work_files(None, "o/r", ROOT, "HEAD", action, {"state": state, "nodes": nodes, "features": feats}, amap)
        sel = work["plan"]["selected"]
        self.assertEqual([(s["area"], s["why"]) for s in sel], [("mobile /pt/bookings", "verify #12"), ("mobile /pt/slots", "new")])
        self.assertEqual(sel[0]["cells"], {"admin": "✓", "member": "✗ #12"})
        self.assertEqual((work["plan"]["roles"], work["plan"]["covered_before"], work["plan"]["level"] if "level" in work["plan"] else None),
                         (["admin", "member"], 1, None))
        self.assertEqual(sel[0]["level"], "Beta")
        self.assertEqual(work["known"], ["qa/pt/booking-list → #12 closed", "qa/pt/slots → ghi nhận"])  # pay is another feature

    def test_pipeline_is_left_to_autorun_when_its_job_is_installed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as home:
            old = os.environ.get("HOME")
            os.environ["HOME"] = home
            try:
                repo = os.path.join(home, "My Repo")
                os.makedirs(repo)
                self.assertFalse(imp.autorun_installed(repo))
                os.makedirs(os.path.join(home, "Library", "LaunchAgents"))
                open(os.path.join(home, "Library", "LaunchAgents", "com.agentflow.autorun.my-repo.plist"), "w").close()
                self.assertTrue(imp.autorun_installed(repo))
            finally:
                os.environ["HOME"] = old


class Schedule(unittest.TestCase):
    def test_launchd_job_runs_one_fresh_session_a_tick(self):
        a = SimpleNamespace(every=45, permission_mode="auto", max_budget_usd=None, plugin_dir=None)
        job = imp.plist_for("Org/My.Repo", "/Users/x/my repo", a, "/tmp/log")
        self.assertEqual(job["Label"], "com.agentflow.improve.org-my-repo")
        self.assertEqual(job["StartInterval"], 45 * 60)
        self.assertFalse(job["RunAtLoad"])
        cmd = job["ProgramArguments"][2]
        self.assertIn("cd '/Users/x/my repo' && exec claude -p '/agentflow:audit-improve tick' --permission-mode auto", cmd)
        self.assertNotIn("--max-budget-usd", cmd)
        plistlib.dumps(job)
        a.max_budget_usd = 20.0
        self.assertIn("--max-budget-usd 20.0", imp.tick_command("/r", a))


class Config(unittest.TestCase):
    def test_validator(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import afconfig
        problems = []
        afconfig._check_improve({"wip": 0, "lenses": ["qa", "seo"], "auto_ready": {"enabled": "on", "sev": ["gấp"], "exclude": "("}},
                                lambda m: problems.append(m), lambda m: None)
        text = " ".join(problems)
        for part in ("improve.wip", "seo", "enabled", "gấp", "exclude"):
            self.assertIn(part, text)


if __name__ == "__main__":
    unittest.main()
