#!/usr/bin/env python3
"""scripts/afconfig.py: YAML subset, config validation, forbidden paths, worktree-aware lookups."""

import builtins
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import afconfig  # noqa: E402

TEMPLATE = os.path.join(ROOT, "agentflow.yaml")


def fallback_parse(text):
    """parse_yaml with PyYAML hidden, even where it is installed."""
    real_import = builtins.__import__

    def no_yaml(name, *args, **kwargs):
        if name == "yaml":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)
    with mock.patch("builtins.__import__", no_yaml):
        return afconfig.parse_yaml(text)


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def filled_config():
    with open(TEMPLATE, encoding="utf-8") as fh:
        cfg = fallback_parse(fh.read())
    cfg["board"]["url"] = "https://github.com/orgs/o/projects/1"
    return cfg


class Yaml(unittest.TestCase):
    def test_template_parses_like_pyyaml(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML không có")
        with open(TEMPLATE, encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(fallback_parse(text), yaml.safe_load(text))

    def test_scalars(self):
        cfg = fallback_parse('a: 1\nb: -2\nc: 1.5\nd: true\ne: False\nf: null\ng: ~\nh: "x # y"\ni: \'it\'\'s\'\nj: plain # note\nk:\n')
        self.assertEqual(cfg, {"a": 1, "b": -2, "c": 1.5, "d": True, "e": False, "f": None, "g": None, "h": "x # y", "i": "it's", "j": "plain", "k": None})

    def test_flow_collections(self):
        self.assertEqual(fallback_parse('a: [x, "y z", 3]\nb: {k: v, n: 1}\nc: []\nd: {default: opus}'),
                         {"a": ["x", "y z", 3], "b": {"k": "v", "n": 1}, "c": [], "d": {"default": "opus"}})

    def test_nested_blocks_and_lists(self):
        self.assertEqual(fallback_parse("a:\n  b:\n    c: 1\n  d:\n    - x\n    - y: 2\n      z: 3\ne:\n- q\n"),
                         {"a": {"b": {"c": 1}, "d": ["x", {"y": 2, "z": 3}]}, "e": ["q"]})

    def test_apostrophe_in_plain_text_does_not_swallow_the_comment(self):
        self.assertEqual(fallback_parse("notes: don't use # comment\n"), {"notes": "don't use"})

    def test_hash_inside_word_is_text(self):
        self.assertEqual(fallback_parse("a: x#y\n"), {"a": "x#y"})

    def test_bad_input(self):
        for text in ("\ta: 1\n", "a: 1\n    b: 2\n", "just text\n"):
            with self.subTest(text), self.assertRaises(ValueError):
                fallback_parse(text)
        self.assertEqual(fallback_parse("# only comments\n"), {})


class Validate(unittest.TestCase):
    def problems(self, cfg):
        return [m for level, m in afconfig.validate_config(cfg) if level == "fail"]

    def test_template_is_valid(self):
        self.assertEqual(self.problems(filled_config()), [])

    def test_context_budget_zero_turns_it_off(self):
        cfg = filled_config()
        cfg["run"]["context_budget"] = 0
        self.assertEqual(self.problems(cfg), [])

    def test_each_problem_is_named(self):
        cases = [
            (lambda c: c["board"]["status"].pop("in_qc"), "board.status.in_qc"),
            (lambda c: c["board"]["status"].update(in_qc="In Review"), "cùng trỏ"),
            (lambda c: c["labels"].pop("qc_manual"), "labels.qc_manual"),
            (lambda c: c.update(classify="x"), "classify"),
            (lambda c: c.update(types={}), "types"),
            (lambda c: c["git"].update(branch="{type}/x"), "git.branch"),
            (lambda c: c["staging"].update(branch=""), "staging.branch"),
            (lambda c: c["git"].update(base="staging"), "trùng git.base"),
            (lambda c: c["run"].update(max_qc_rounds="2"), "run.max_qc_rounds"),
            (lambda c: c["notify"].update(events=["x"]), "notify.events"),
            (lambda c: c.update(surfaces={"web": {}}), "surfaces.web"),
            (lambda c: c.update(surfaces={"web": {"path": "web/", "e2e_dir": "."}}), "surfaces.web.e2e_dir"),
            (lambda c: c.update(surfaces={"web": {"path": "web/", "e2e_dir": "../src"}}), "surfaces.web.e2e_dir"),
            (lambda c: c.update(surfaces={"web": {"path": "web/", "e2e_dir": "/abs/e2e"}}), "surfaces.web.e2e_dir"),
            (lambda c: c.update(surfaces={"ci": {"path": "./", "e2e_dir": ".github/e2e"}}), "surfaces.ci.e2e_dir"),
            (lambda c: c.update(surfaces={"app": {"path": "mobile/", "install": ["flutter", "install"]}}), "surfaces.app.install"),
            (lambda c: c["run"].update(max_test_rounds=0), "run.max_test_rounds"),
            (lambda c: c["run"].update(context_budget=20000), "run.context_budget"),
            (lambda c: c["run"].update(context_budget="180k"), "run.context_budget"),
            (lambda c: c["staging"].update(skip_checks=[""]), "staging.skip_checks"),
            (lambda c: c["staging"].update(ops=["curl health"]), "staging.ops"),
            (lambda c: c["staging"].update(ops={"Restart Stack": "x"}), "staging.ops"),
            (lambda c: c["staging"].update(ops={"seed": ["pnpm", "seed"]}), "staging.ops"),
            (lambda c: c["clarify"].update(implement="manual"), "clarify.implement"),
            (lambda c: c.update(clarify="ask"), "clarify phải là map"),
            (lambda c: c["labels"].update(platform=["platform:web"]), "labels.platform"),
            (lambda c: c["staging"].update(workflows={"file": "x.yml"}), "staging.workflows phải là danh sách"),
            (lambda c: c["staging"].update(workflows=["../deploy.yml"]), "staging.workflows[0] phải là tên file"),
            (lambda c: c["staging"].update(workflows=[{"file": "../deploy.yml"}]), "staging.workflows[0] phải là tên file"),
            (lambda c: c["staging"].update(workflows=["d.yml", {"file": "d.yml"}]), "khai hai lần"),
            (lambda c: c["staging"].update(workflows=[{"file": "d.yml", "inputs": {"a": [1]}}]), "inputs"),
        ]
        for change, needle in cases:
            cfg = filled_config()
            change(cfg)
            with self.subTest(needle):
                self.assertTrue(any(needle in m for m in self.problems(cfg)), self.problems(cfg))

    def test_warnings(self):
        cfg = filled_config()
        cfg["oops"] = 1
        cfg["git"]["protected"] = ["staging"]
        warns = [m for level, m in afconfig.validate_config(cfg) if level == "warn"]
        self.assertTrue(any("oops" in m for m in warns))
        self.assertTrue(any("git.protected" in m for m in warns))

    def test_models_are_the_plugins_not_the_repos(self):
        cfg = filled_config()
        self.assertNotIn("models", cfg["run"])
        cfg["run"]["models"] = {"dev": {"default": "sonnet"}, "sa": "sonnet"}
        self.assertEqual(self.problems(cfg), [])
        warns = [m for level, m in afconfig.validate_config(cfg) if level == "warn"]
        self.assertTrue(any("run.models" in m and "xoá được" in m for m in warns), warns)

    def test_the_loop_is_sequential_whatever_an_old_config_says(self):
        cfg = filled_config()
        self.assertFalse({"parallel", "max_tasks"} & set(cfg["run"]))
        cfg["run"].update(parallel=2, max_tasks=0)  # 3.24 and before; a bad value no longer matters
        self.assertEqual(self.problems(cfg), [])
        warns = [m for level, m in afconfig.validate_config(cfg) if level == "warn"]
        for key in ("run.parallel", "run.max_tasks"):
            self.assertTrue(any(key in m and "xoá được" in m for m in warns), warns)

    def test_agent_reads_the_inputs_of_the_workflow_itself(self):
        text = """name: staging
"on":
  push:
    branches: [staging]
  workflow_dispatch:
    inputs:
      backend:
        description: Run backend quality and deploy the stack
        type: boolean
        default: true
      wipe_data:
        description: Drop the mongo volumes before the rollout, no backup
        type: boolean
        default: false
      env:
        description: Target
        type: string
        default: staging
jobs:
  build:
    runs-on: ubuntu-24.04
"""
        inputs = afconfig.dispatch_inputs(text)
        self.assertEqual({n: (i["type"], i["default"], i["wipe"]) for n, i in inputs.items()},
                         {"backend": ("boolean", True, False), "wipe_data": ("boolean", False, True), "env": ("string", "staging", False)})
        self.assertEqual(afconfig.dispatch_inputs("on: [push, workflow_dispatch]\n"), {})
        self.assertIsNone(afconfig.dispatch_inputs("on:\n  push:\n    branches: [staging]\n"))
        self.assertTrue(afconfig.dispatch_inputs("on:\n  workflow_dispatch:\n    inputs:\n      reset_db:\n        type: boolean\n")["reset_db"]["wipe"])

    def test_workflows_are_a_list_of_files(self):
        cfg = filled_config()
        cfg["staging"]["workflows"] = ["staging.yml", {"file": "seed.yml", "inputs": {"env": "staging"}}]
        self.assertEqual(self.problems(cfg), [])
        self.assertEqual(afconfig.staging_workflows(cfg), [{"file": "staging.yml", "inputs": {}}, {"file": "seed.yml", "inputs": {"env": "staging"}}])
        self.assertTrue(afconfig.staging_skip_ci(cfg))
        cfg["staging"]["workflows"] = []
        self.assertFalse(afconfig.staging_skip_ci(cfg), "không khai workflow ⇒ CI tự chạy khi push là đường deploy")

    def test_release_paths_keep_what_the_staging_release_builds(self):
        cfg = {"surfaces": {"backend": {"path": "backend/"}, "web": {"path": "web", "e2e_dir": ".maestro"},
                            "mobile": {"path": "mobile/", "e2e_dir": ".maestro", "install": "flutter build"}, "ci": {"path": ".github/"}}}
        paths = ["backend/services/a.ts", "web/src/page.tsx", "web/.maestro/af-7-tc1.yaml", "mobile/lib/main.dart",
                 "mobile/.maestro/x.yaml", ".github/workflows/staging.yml", "secret/staging/seed.json", "CLAUDE.md",
                 "web/CLAUDE.md", ".claude/skills/x/SKILL.md", "agentflow.yaml", "web/.maestrox/y.yaml"]
        self.assertEqual(afconfig.release_paths(cfg, paths), ["backend/services/a.ts", "web/src/page.tsx", ".github/workflows/staging.yml",
                                                              "secret/staging/seed.json", "web/.maestrox/y.yaml"])
        self.assertEqual(afconfig.release_paths({}, ["src/app.ts", "README.md"]), ["src/app.ts"], "repo một khối: mọi code phải build")
        nested = {"surfaces": {"app": {"path": ".", "install": "x"}, "api": {"path": "server"}}}
        self.assertEqual(afconfig.release_paths(nested, ["server/a.go", "lib/b.dart"]), ["server/a.go"], "surface sâu nhất quyết")

    def test_keys_of_earlier_versions_still_read_and_named_for_removal(self):
        cfg = filled_config()
        cfg["staging"].update(skip_ci=False, timeout_min=30, build="TestFlight", skip_checks=["Distribute*"],
                              workflows=[{"file": "deploy.yml", "when": "push", "toggles": {"mobile": "mobile"}, "wipe": "wipe_data"}])
        self.assertEqual(self.problems(cfg), [])
        warns = " ".join(m for level, m in afconfig.validate_config(cfg) if level == "warn")
        for key in ("staging.skip_ci", "staging.timeout_min", "staging.build", "staging.skip_checks", "staging.workflows[0]: toggles, when, wipe"):
            self.assertIn(key, warns)
        self.assertEqual(afconfig.staging_workflows(cfg), [{"file": "deploy.yml", "inputs": {}}])

    def test_staging_ops(self):
        cfg = filled_config()
        cfg["staging"]["ops"] = {"health": "curl -fsS $STAGING_URL/health", "restart": " ssh mini 'docker compose up -d' ", "seed": ""}
        self.assertEqual(self.problems(cfg), [])
        self.assertEqual(afconfig.staging_ops(cfg), {"health": "curl -fsS $STAGING_URL/health", "restart": "ssh mini 'docker compose up -d'"})
        self.assertEqual(afconfig.staging_ops(filled_config()), {})
        text = "staging:\n  branch: staging\n  ops:\n    health: \"curl -fsS $STAGING_URL/health: 200\"\n"
        self.assertEqual(afconfig.staging_ops(afconfig.parse_yaml(text)), {"health": "curl -fsS $STAGING_URL/health: 200"})

    def test_platform_labels_and_staging_workflows(self):
        cfg = filled_config()
        cfg["staging"]["workflows"] = [{"file": "deploy-staging.yml", "inputs": {"env": "staging"}}, "apk.yaml"]
        cfg["surfaces"] = {"app": {"path": "mobile/", "platform": "Mobile"}, "site": {"path": "web/", "platform": "desktop"}}
        cfg["board"]["fields"] = {"priority": "Priority", "platform": "Platform"}
        self.assertEqual(self.problems(cfg), [])
        warns = [m for level, m in afconfig.validate_config(cfg) if level == "warn"]
        self.assertTrue(any("board.fields.platform" in m and "platform-migrate" in m for m in warns), warns)
        self.assertTrue(any("surfaces.site.platform" in m for m in warns), warns)
        self.assertFalse(any("surfaces.app" in m for m in warns), warns)
        self.assertEqual([w["file"] for w in afconfig.staging_workflows(cfg)], ["deploy-staging.yml", "apk.yaml"])
        self.assertIn("platform:backend", afconfig.label_names(cfg))
        del cfg["labels"]["platform"]
        self.assertTrue(any("labels.platform chưa khai" in m for level, m in afconfig.validate_config(cfg)))
        self.assertEqual(afconfig.platform_labels(cfg), {})

    def test_clarify_is_optional_and_unknown_gate_only_warns(self):
        cfg = filled_config()
        del cfg["clarify"]
        self.assertEqual(self.problems(cfg), [])
        cfg["clarify"] = {"task": "auto", "implement": "ask", "review": "ask"}
        self.assertEqual(self.problems(cfg), [])
        warns = [m for level, m in afconfig.validate_config(cfg) if level == "warn"]
        self.assertTrue(any("clarify.review" in m for m in warns))

    def test_audit_benchmarks_are_optional_names_or_urls(self):
        cfg = filled_config()
        self.assertEqual(cfg["audit"], {"benchmarks": []})  # the template carries the key
        cfg["audit"] = {"benchmarks": ["App A", "https://b.example"]}
        self.assertEqual(self.problems(cfg), [])
        cfg["audit"] = {"benchmarks": "App A"}
        self.assertTrue(any("audit.benchmarks" in m for m in self.problems(cfg)))
        cfg["audit"] = {"benchmarks": [], "lens": "ux"}
        warns = [m for level, m in afconfig.validate_config(cfg) if level == "warn"]
        self.assertTrue(any("audit.lens" in m for m in warns))
        del cfg["audit"]
        self.assertEqual(self.problems(cfg), [])

    def test_legacy_e2e_ci_only_warns(self):
        cfg = filled_config()
        cfg["surfaces"] = {"web": {"path": "web/", "e2e_dir": ".maestro", "e2e_ci": True}, "api": {"path": "api/", "e2e_ci": False}}
        self.assertEqual(self.problems(cfg), [])
        warns = [m for level, m in afconfig.validate_config(cfg) if level == "warn"]
        self.assertTrue(any("surfaces.web.e2e_ci" in m for m in warns))

    def test_mobile_install_and_skipped_checks_are_valid(self):
        cfg = filled_config()
        cfg["surfaces"] = {"app": {"path": "mobile/", "e2e_dir": ".maestro", "install": "flutter install --flavor staging"}}
        cfg["staging"]["skip_checks"] = ["distribute-mobile*"]
        self.assertEqual(self.problems(cfg), [])

    def test_e2e_without_folder_warns(self):
        cfg = filled_config()
        cfg["surfaces"] = {"web": {"path": "web/", "e2e": "pnpm e2e"}}
        self.assertTrue(any("surfaces.web" in m and "e2e_dir" in m for level, m in afconfig.validate_config(cfg) if level == "warn"))


class Paths(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.realpath(self.tmp.name)
        git(self.repo, "init", "-q", "-b", "master")
        self.cfg = {"forbidden": ["secret/**", "conf/", "./private.txt", "*.secret"]}

    def forbidden(self, path):
        return afconfig.is_forbidden(path, self.repo, self.cfg)

    def test_globs(self):
        for path in ("secret/a/b.txt", "conf/x", "private.txt", "deep/dir/x.secret", ".env", "web/.env", ".env.local", "a/b/server.pem", "x.key", "c.p12", "c.pfx", "k.jks", "k.keystore", ".claude/settings.local.json", ".netrc", "a/.git-credentials", "id_rsa", "deep/id_ed25519"):
            with self.subTest(path):
                self.assertTrue(self.forbidden(path))

    def test_not_forbidden(self):
        for path in (".env.example", "web/.env.sample", ".env.template", "cert.pem.dist", "src/env.ts", "README.md", "secrets.md", "key.ts", "", ".claude/settings.json"):
            with self.subTest(path):
                self.assertFalse(self.forbidden(path))

    def test_case_insensitive(self):
        self.assertTrue(self.forbidden(".ENV"))

    def test_symlink_resolves(self):
        with open(os.path.join(self.repo, ".env"), "w") as fh:
            fh.write("x")
        os.symlink(".env", os.path.join(self.repo, "innocent.txt"))
        os.symlink(".env", os.path.join(self.repo, "safe.example"))
        self.assertTrue(self.forbidden("innocent.txt"))
        self.assertTrue(self.forbidden("safe.example"))

    def test_outside_the_repo_only_file_name_globs(self):
        with tempfile.TemporaryDirectory() as other:
            self.assertTrue(self.forbidden(os.path.join(other, ".env")))
            self.assertTrue(self.forbidden(os.path.join(other, "a.pem")))
            self.assertFalse(self.forbidden(os.path.join(other, "secret", "x.txt")))
            self.assertFalse(self.forbidden(os.path.join(other, "a.txt")))

    def test_home_credentials(self):
        with mock.patch.dict(os.environ, {"HOME": self.repo}):
            self.assertTrue(self.forbidden(os.path.join(self.repo, ".ssh", "config")))
            self.assertTrue(self.forbidden(os.path.join(self.repo, ".aws", "credentials")))
            self.assertTrue(self.forbidden(os.path.join(self.repo, ".config", "gh", "hosts.yml")))
            self.assertFalse(self.forbidden(os.path.join(self.repo, ".aws", "config")))


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.realpath(self.tmp.name)
        git(self.repo, "init", "-q", "-b", "master")
        git(self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "i", "--allow-empty")

    def test_worktree_lookups_reach_the_main_checkout(self):
        with open(os.path.join(self.repo, "agentflow.yaml"), "w") as fh:
            fh.write("schema: 5\n")
        git(self.repo, "worktree", "add", "-q", "wt", "-b", "f")
        wt = os.path.join(self.repo, "wt")
        self.assertEqual(afconfig.main_root(wt), self.repo)
        self.assertEqual(afconfig.main_root(self.repo), self.repo)
        self.assertEqual(afconfig.load_config(wt), {"schema": 5})
        with open(os.path.join(wt, "agentflow.yaml"), "w") as fh:
            fh.write("schema: 99\n")
        self.assertEqual(afconfig.load_config(wt), {"schema": 5})  # an agent writes in its worktree: the main copy wins
        self.assertEqual(afconfig.settings_path(wt), os.path.join(self.repo, ".claude", "settings.local.json"))

    def with_origin(self, files):
        """A bare origin with `files` committed on master, cloned as the main checkout. → (origin, main checkout)."""
        origin, main = os.path.join(self.repo, "o.git"), os.path.join(self.repo, "main")
        git(self.repo, "init", "-q", "--bare", "-b", "master", origin)
        git(self.repo, "clone", "-q", origin, main)
        for rel, text in files.items():
            with open(os.path.join(main, rel), "w") as fh:
                fh.write(text)
        git(main, "add", "-A")
        git(main, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "c", "--allow-empty")
        git(main, "push", "-q", "origin", "master")
        git(main, "remote", "set-head", "origin", "master")
        return origin, main

    def test_default_branch_without_origin_head(self):
        _, main = self.with_origin({})
        git(main, "remote", "set-head", "origin", "--delete")
        self.assertEqual(afconfig.default_branch(main), "master")

    def test_no_config(self):
        self.assertIsNone(afconfig.load_config(self.repo))
        self.assertIsNone(afconfig.main_root(tempfile.gettempdir()))

    def test_protected(self):
        cfg = {"git": {"base": "dev", "protected": ["production", "staging"]}, "staging": {"branch": "staging"}}
        self.assertEqual(afconfig.protected_branches(cfg, self.repo), {"dev", "production", "main", "master"})  # no origin: both likely defaults
        self.assertEqual(afconfig.protected_branches({"git": {"protected": "prod"}}, self.repo), {"prod", "main", "master"})
        self.assertEqual(afconfig.protected_branches({"git": {"base": "master"}, "staging": {"branch": "master"}}, self.repo), {"main"})

    def test_base_is_git_base_else_master(self):
        self.assertEqual(afconfig.base_branch({}), "master")
        self.assertEqual(afconfig.base_branch({"git": {"base": None}}), "master")
        self.assertEqual(afconfig.base_branch({"git": {"base": "main"}}), "main")

    def test_committed_config_when_the_person_opens_a_branch_without_it(self):
        _, main = self.with_origin({"agentflow.yaml": "schema: 5\n"})
        git(main, "switch", "-q", "--orphan", "old")  # a branch from before agentflow.yaml was committed
        self.assertFalse(os.path.exists(os.path.join(main, "agentflow.yaml")))
        self.assertEqual(afconfig.load_config(main), {"schema": 5})
        with open(os.path.join(main, "agentflow.yaml"), "w") as fh:
            fh.write("schema: 4\n")
        self.assertEqual(afconfig.load_config(main), {"schema": 4})  # a copy in the main checkout still wins

    def test_default_branch_stays_protected_when_base_differs(self):
        bare = os.path.join(self.repo, "o.git")
        git(self.repo, "init", "-q", "--bare", "-b", "master", bare)
        git(self.repo, "remote", "add", "origin", bare)
        git(self.repo, "push", "-q", "origin", "master")
        git(self.repo, "fetch", "-q", "origin")
        git(self.repo, "remote", "set-head", "origin", "master")
        self.assertEqual(afconfig.protected_branches({"git": {"base": "develop"}}, self.repo), {"develop", "master"})

    def test_token_is_gh_s_never_the_settings_file(self):
        os.makedirs(os.path.join(self.repo, ".claude"))
        with open(os.path.join(self.repo, ".claude", "settings.local.json"), "w") as fh:
            fh.write('{"env": {"GITHUB_TOKEN": "from-settings"}}')
        with mock.patch.dict(os.environ, {"GH_TOKEN": "gh-env", "GITHUB_TOKEN": "github-env"}):
            self.assertEqual(afconfig.github_token(), "gh-env")
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "github-env"}), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GH_TOKEN", None)
            self.assertEqual(afconfig.github_token(), "github-env")
        ran = mock.Mock(return_value=mock.Mock(stdout="from-gh\n"))
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(afconfig.subprocess, "run", ran):
            self.assertEqual(afconfig.github_token(), "from-gh")
        self.assertEqual(ran.call_args[0][0], ["gh", "auth", "token"])

    def test_env_value_reads_the_settings_file_first(self):
        os.makedirs(os.path.join(self.repo, ".claude"))
        with open(os.path.join(self.repo, ".claude", "settings.local.json"), "w") as fh:
            fh.write('{"env": {"TELEGRAM_CHAT_ID": 42, "EMPTY": ""}}')
        with mock.patch.dict(os.environ, {"TELEGRAM_CHAT_ID": "stale", "EMPTY": "from-env", "ONLY_ENV": "e"}):
            self.assertEqual(afconfig.env_value("TELEGRAM_CHAT_ID", self.repo), "42")
            self.assertEqual(afconfig.env_value("EMPTY", self.repo), "from-env")
            self.assertEqual(afconfig.env_value("ONLY_ENV", self.repo), "e")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(afconfig.env_value("MISSING", self.repo), "")


class Misc(unittest.TestCase):
    def test_board_url(self):
        self.assertEqual(afconfig.parse_board_url("https://github.com/orgs/acme/projects/7/views/1"), {"owner_type": "org", "owner": "acme", "number": 7})
        self.assertEqual(afconfig.parse_board_url("https://github.com/users/me/projects/2"), {"owner_type": "user", "owner": "me", "number": 2})
        for bad in (None, "", "https://github.com/acme/repo", "http://github.com/orgs/a/projects/1"):
            self.assertIsNone(afconfig.parse_board_url(bad))

    def test_locked_settings(self):
        for key, value in (("disableAllHooks", "true"), ("hooks", "{}"), ("hooks.PreToolUse", "[]"), ("enabledPlugins.agentflow@m", "false")):
            self.assertTrue(afconfig.settings_key_locked(key, value), key)
        for key, value in (("enabledPlugins.agentflow@m", "true"), ("enabledPlugins.other@m", "false"), ("permissions.defaultMode", '"bypassPermissions"')):
            self.assertFalse(afconfig.settings_key_locked(key, value), key)

    def test_secret_value_regex(self):
        for text in ("gh" + "p_" + "a" * 36, "github_" + "pat_" + "a" * 60, "123456789:" + "A" * 35, "xox" + "b-123-abc-def", "AK" + "IA" + "A" * 16, "-----BEGIN RSA PRIVATE" + " KEY-----"):
            self.assertTrue(afconfig.SECRET_VALUE.search(text), text)
        for text in ("ghp_short", "commit 3f2a9c1", "GITHUB_TOKEN", "12:30", "-----BEGIN CERTIFICATE-----"):
            self.assertFalse(afconfig.SECRET_VALUE.search(text), text)


if __name__ == "__main__":
    unittest.main()
