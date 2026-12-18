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
