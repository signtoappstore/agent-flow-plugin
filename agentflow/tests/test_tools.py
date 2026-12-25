#!/usr/bin/env python3
"""agentflow-settings, agentflow-journal, agentflow-notify, agentflow-base, agentflow-audit, mcp-headers, result-check: run as
the user runs them."""

import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
FAKE_PAT = "gh" + "p_" + "a1B2" * 9


def tool(name, *args, cwd=None, stdin=None, env=None):
    path = os.path.join(ROOT, "bin", name) if name.startswith("agentflow-") else os.path.join(ROOT, "scripts", name)
    full = {"PATH": "/usr/bin:/bin", "HOME": cwd or tempfile.gettempdir()}
    full.update(env or {})
    return subprocess.run([sys.executable, "-I", path, *args], cwd=cwd, input=stdin, capture_output=True, text=True, env=full)


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.realpath(self.tmp.name)
        subprocess.run(["git", "init", "-q", "-b", "master"], cwd=self.repo, check=True)
        self.settings = os.path.join(self.repo, ".claude", "settings.local.json")

    def read_settings(self):
        with open(self.settings, encoding="utf-8") as fh:
            return json.load(fh)


class Settings(RepoCase):
    def test_secret_is_stored_private_and_never_shown(self):
        res = tool("agentflow-settings", "set-secret", "GITHUB_TOKEN", cwd=self.repo, stdin="s3cret-value\n")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("s3cret-value", res.stdout + res.stderr)
        self.assertEqual(self.read_settings()["env"]["GITHUB_TOKEN"], "s3cret-value")
        self.assertEqual(stat.S_IMODE(os.stat(self.settings).st_mode), 0o600)
        shown = tool("agentflow-settings", "show", cwd=self.repo)
        self.assertNotIn("s3cret-value", shown.stdout)
        self.assertEqual(json.loads(shown.stdout)["env"]["GITHUB_TOKEN"], "<set>")

    def test_existing_world_readable_file_is_tightened(self):
        os.makedirs(os.path.dirname(self.settings))
        with open(self.settings, "w") as fh:
            fh.write("{}")
        os.chmod(self.settings, 0o644)
        tool("agentflow-settings", "set-secret", "X", cwd=self.repo, stdin="v\n")
        self.assertEqual(stat.S_IMODE(os.stat(self.settings).st_mode), 0o600)

    def test_stale_temp_file_cannot_widen_the_mode(self):
        os.makedirs(os.path.dirname(self.settings))
        with open(self.settings + ".tmp", "w") as fh:
            fh.write("")
        os.chmod(self.settings + ".tmp", 0o644)
        tool("agentflow-settings", "set-secret", "X", cwd=self.repo, stdin="v\n")
        self.assertEqual(stat.S_IMODE(os.stat(self.settings).st_mode), 0o600)

    def test_show_masks_secret_looking_keys_anywhere(self):
        os.makedirs(os.path.dirname(self.settings))
        with open(self.settings, "w") as fh:
            json.dump({"mcpServers": {"x": {"headers": {"Authorization": "Bearer abc"}}}, "apiKeyHelper": "keep", "env": {"A": ""}}, fh)
        shown = json.loads(tool("agentflow-settings", "show", cwd=self.repo).stdout)
        self.assertEqual(shown["mcpServers"]["x"]["headers"]["Authorization"], "<set>")
        self.assertEqual(shown["env"]["A"], "<empty>")

    def test_set_merges_and_parses_json(self):
        tool("agentflow-settings", "set", "permissions.defaultMode", '"bypassPermissions"', cwd=self.repo)
        tool("agentflow-settings", "set", "enabledPlugins.agentflow@m", "true", cwd=self.repo)
        tool("agentflow-settings", "set", "x.plain", "not json", cwd=self.repo)
        self.assertEqual(self.read_settings(), {"permissions": {"defaultMode": "bypassPermissions"}, "enabledPlugins": {"agentflow@m": True}, "x": {"plain": "not json"}})

    def test_refuses_env_and_locked_keys(self):
        for key, value in (("env.A", "1"), ("disableAllHooks", "true"), ("hooks.PreToolUse", "[]"), ("enabledPlugins.agentflow@m", "false")):
            with self.subTest(key):
                self.assertNotEqual(tool("agentflow-settings", "set", key, value, cwd=self.repo).returncode, 0)
        self.assertFalse(os.path.exists(self.settings))

    def test_has(self):
        self.assertEqual(tool("agentflow-settings", "has", "A", cwd=self.repo).returncode, 1)
        tool("agentflow-settings", "set-secret", "A", cwd=self.repo, stdin="v\n")
        self.assertEqual(tool("agentflow-settings", "has", "A", cwd=self.repo).returncode, 0)

    def test_empty_stdin_writes_nothing(self):
        self.assertNotEqual(tool("agentflow-settings", "set-secret", "A", cwd=self.repo, stdin="\n").returncode, 0)
        self.assertFalse(os.path.exists(self.settings))

    def test_broken_json_reports_without_content(self):
        os.makedirs(os.path.dirname(self.settings))
        with open(self.settings, "w") as fh:
            fh.write('{"env": {"T": "leaky-value"')
        res = tool("agentflow-settings", "show", cwd=self.repo)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("JSON", res.stderr)
        self.assertNotIn("leaky-value", res.stdout + res.stderr)

    def test_exec_runs_with_the_file_env_over_the_process_env(self):
        tool("agentflow-settings", "set-secret", "A", cwd=self.repo, stdin="from-file\n")
        probe = "import os,sys; sys.exit(0 if os.environ.get('A') == 'from-file' and os.environ.get('B') == 'kept' else 1)"
        for prefix in (["--"], []):
            with self.subTest(prefix):
                res = tool("agentflow-settings", "exec", *prefix, sys.executable, "-c", probe, cwd=self.repo, env={"A": "stale", "B": "kept"})
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertNotIn("from-file", res.stdout + res.stderr)

    def test_import_copies_the_value_in_use_without_echo(self):
        res = tool("agentflow-settings", "import", "TELEGRAM_BOT_TOKEN", cwd=self.repo, env={"TELEGRAM_BOT_TOKEN": FAKE_PAT})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn(FAKE_PAT, res.stdout + res.stderr)
        res = tool("agentflow-settings", "import", "STAGING_TEST_USER", cwd=self.repo, env={"STAGING_TEST_USER": "qa@x"})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.read_settings()["env"], {"TELEGRAM_BOT_TOKEN": FAKE_PAT, "STAGING_TEST_USER": "qa@x"})
        self.assertEqual(stat.S_IMODE(os.stat(self.settings).st_mode), 0o600)

    def test_allow_appends_unique_rules_and_keeps_the_rest(self):
        os.makedirs(os.path.dirname(self.settings))
        with open(self.settings, "w") as fh:
            json.dump({"permissions": {"allow": ["Bash"], "defaultMode": "acceptEdits"}, "env": {"A": "1"}}, fh)
        res = tool("agentflow-settings", "allow", "Bash", "Edit", "mcp__plugin_agentflow_github", "Edit", cwd=self.repo)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.read_settings(), {"permissions": {"allow": ["Bash", "Edit", "mcp__plugin_agentflow_github"], "defaultMode": "acceptEdits"}, "env": {"A": "1"}})
        self.assertIn("đã có đủ", tool("agentflow-settings", "allow", "Edit", cwd=self.repo).stdout)

    def test_allow_user_writes_the_user_settings_and_keeps_its_mode(self):
        cfg = os.path.join(self.repo, "cfg")
        os.makedirs(cfg)
        user = os.path.join(cfg, "settings.json")
        with open(user, "w") as fh:
            json.dump({"model": "opus", "permissions": {"allow": ["Read"]}}, fh)
        os.chmod(user, 0o644)
        res = tool("agentflow-settings", "allow", "--user", "Read", "mcp__plugin_agentflow_github", cwd=self.repo, env={"CLAUDE_CONFIG_DIR": cfg})
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(user) as fh:
            self.assertEqual(json.load(fh), {"model": "opus", "permissions": {"allow": ["Read", "mcp__plugin_agentflow_github"]}})
        self.assertEqual(stat.S_IMODE(os.stat(user).st_mode), 0o644)
        self.assertFalse(os.path.exists(self.settings))
        self.assertEqual(tool("agentflow-settings", "allow", "--user", cwd=self.repo, env={"CLAUDE_CONFIG_DIR": cfg}).returncode, 2)

    def test_github_token_is_not_imported_from_gh(self):
        self.assertNotEqual(tool("agentflow-settings", "import", "GITHUB_TOKEN", cwd=self.repo).returncode, 0)

    def test_unset_removes_one_env_key(self):
        tool("agentflow-settings", "set-secret", "GITHUB_TOKEN", cwd=self.repo, stdin="old\n")
        tool("agentflow-settings", "set-secret", "TELEGRAM_CHAT_ID", cwd=self.repo, stdin="1\n")
        res = tool("agentflow-settings", "unset", "GITHUB_TOKEN", cwd=self.repo)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.read_settings()["env"], {"TELEGRAM_CHAT_ID": "1"})
        self.assertEqual(stat.S_IMODE(os.stat(self.settings).st_mode), 0o600)
        self.assertEqual(tool("agentflow-settings", "unset", "GITHUB_TOKEN", cwd=self.repo).returncode, 0)

    def test_import_without_a_value_writes_nothing(self):
        self.assertNotEqual(tool("agentflow-settings", "import", "STAGING_TEST_USER", cwd=self.repo).returncode, 0)
        self.assertFalse(os.path.exists(self.settings))

    def test_exec_without_command_or_missing_binary(self):
        for args in (["exec"], ["exec", "--"]):
            self.assertEqual(tool("agentflow-settings", *args, cwd=self.repo).returncode, 2)
        res = tool("agentflow-settings", "exec", "--", "no-such-binary-af", cwd=self.repo)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("no-such-binary-af", res.stderr)

    def test_worktree_shares_the_main_settings(self):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "i", "--allow-empty"], cwd=self.repo, check=True)
        subprocess.run(["git", "worktree", "add", "-q", "wt", "-b", "f"], cwd=self.repo, check=True)
        tool("agentflow-settings", "set-secret", "A", cwd=os.path.join(self.repo, "wt"), stdin="v\n")
        self.assertEqual(self.read_settings()["env"]["A"], "v")


class Journal(RepoCase):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.repo, "j", "journal.jsonl")
        self.env = {"AGENTFLOW_JOURNAL": self.path}

    def jr(self, *args):
        return tool("agentflow-journal", *args, cwd=self.repo, env=self.env)

    def rows(self):
        with open(self.path, encoding="utf-8") as fh:
            return [json.loads(x) for x in fh]

    def test_add_list_mark_stats(self):
        first = self.jr("add", "retry", "nên X", "--issue", "7", "--role", "dev", "--repo", "o/r").stdout.split()[1]
        second = self.jr("add", "slow", "nên Y").stdout.split()[1]
        self.assertIn("nên X", self.jr("list").stdout)
        self.assertEqual(self.rows()[0]["issue"], 7)
        self.assertIn("marked 1/1", self.jr("mark", first, "--as", "applied", "--ref", "v2").stdout)
        self.assertNotIn("nên X", self.jr("list").stdout)
        self.assertIn("nên X", self.jr("list", "--all").stdout)
        self.assertIn("slow", self.jr("stats").stdout)
        self.assertNotIn("retry", self.jr("stats").stdout)
        self.jr("mark", second, "--as", "dismissed")
        self.assertIn("không có entry mới", self.jr("stats").stdout)

    def test_unknown_kind_refused(self):
        self.assertNotEqual(self.jr("add", "nope", "x").returncode, 0)

    def test_token_is_scrubbed_before_it_reaches_disk(self):
        self.jr("add", "tool_error", "call lỗi với %s rồi" % FAKE_PAT)
        with open(self.path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn(FAKE_PAT, text)
        self.assertIn("<secret>", text)

    def test_note_is_one_line_and_bounded(self):
        self.jr("add", "other", "a\nb  " + "c" * 1000)
        note = self.rows()[0]["note"]
        self.assertNotIn("\n", note)
        self.assertLessEqual(len(note), 400)

    def test_corrupt_line_is_skipped(self):
        self.jr("add", "other", "ok")
        with open(self.path, "a") as fh:
            fh.write("{broken\n")
        self.assertIn("ok", self.jr("list").stdout)

    def test_empty_journal(self):
        self.assertIn("trống", self.jr("list").stdout)


class Notify(RepoCase):
    def write_cfg(self, text):
        with open(os.path.join(self.repo, "agentflow.yaml"), "w") as fh:
            fh.write(text)

    def test_off_by_default(self):
        self.write_cfg("notify:\n  telegram: false\n")
        res = tool("agentflow-notify", "blocked", "x", cwd=self.repo)
        self.assertEqual((res.returncode, res.stdout.strip()), (0, "notify: off"))

    def test_event_not_listed(self):
        self.write_cfg("notify:\n  telegram: true\n  events: [blocked]\n")
        self.assertIn("không bật", tool("agentflow-notify", "qc_manual", "x", cwd=self.repo).stdout)

    def test_missing_credentials_does_not_fail(self):
        self.write_cfg("notify:\n  telegram: true\n  events: [blocked]\n")
        res = tool("agentflow-notify", "blocked", "x", cwd=self.repo)
        self.assertEqual(res.returncode, 0)
        self.assertIn("thiếu", res.stdout)

    def test_unreachable_network_does_not_fail_nor_leak(self):
        self.write_cfg("notify:\n  telegram: true\n  events: [blocked]\n")
        env = {"TELEGRAM_BOT_TOKEN": "123:bot-secret", "TELEGRAM_CHAT_ID": "1", "HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"}
        res = tool("agentflow-notify", "blocked", "x", cwd=self.repo, env=env)
        self.assertEqual(res.returncode, 0)
        self.assertNotIn("bot-secret", res.stdout + res.stderr)

    def test_credentials_from_the_settings_file_without_restart(self):
        self.write_cfg("notify:\n  telegram: true\n  events: [blocked]\n")
        for name, value in (("TELEGRAM_BOT_TOKEN", "123:bot-secret"), ("TELEGRAM_CHAT_ID", "1")):
            tool("agentflow-settings", "set-secret", name, cwd=self.repo, stdin=value + "\n")
        res = tool("agentflow-notify", "blocked", "x", cwd=self.repo, env={"HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"})
        self.assertEqual(res.returncode, 0)
        self.assertIn("failed", res.stdout)  # it tried to send: the credentials were found
        self.assertNotIn("bot-secret", res.stdout + res.stderr)

    def test_broken_config_and_outside_repo(self):
        self.write_cfg("\tbad: [\n")
        self.assertEqual(tool("agentflow-notify", "blocked", "x", cwd=self.repo).returncode, 0)
        self.assertEqual(tool("agentflow-notify", "blocked", "x", cwd=tempfile.gettempdir()).returncode, 0)

    def test_usage(self):
        self.assertEqual(tool("agentflow-notify", cwd=self.repo).returncode, 0)


WRAPPED = """const isWordChar = (char?: string) =>
  !!char && (char.toLowerCase() !== char.toUpperCase() || /[0-9_]/.test(char));
const isRNAnimatedValue = (v: unknown): v is Animated.Value =>
  !!v &&
  typeof (v as Animated.Value).setValue === 'function' &&
  typeof (v as Animated.Value).interpolate === 'function';
const label = isLoggedIn
  ? translate('home.greeting', { name: user.fullName })
  : translate('home.guest');
"""
ONE_LINERS = """const isEven = (n: number) => n % 2 === 0;
const short = isDone ? 'Xong' : 'Chưa';
const Row = ({ item }: Props) => (
  <View>{item.visible && <Text>{item.name}</Text>}</View>
);
const x = a?.b ?? c;
// a comment that ends with &&
items.map((item) => {
  return item;
});
"""


class Style(RepoCase):
    def setUp(self):
        super().setUp()
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        self.git("switch", "-q", "-c", "feat")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.repo, check=True)

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_wrapped_expressions_one_hit_each(self):
        self.write("src/a.ts", ONE_LINERS + WRAPPED)
        res = tool("agentflow-style", "master", cwd=self.repo)
        self.assertEqual(res.returncode, 1, res.stderr)
        hits = [line.split("  ")[:2] for line in res.stdout.splitlines() if line.startswith("src/")]
        self.assertEqual(hits, [["src/a.ts:11", "arrow"], ["src/a.ts:13-15", "arrow,logic"], ["src/a.ts:18-19", "ternary"]])

    def test_one_liners_comments_and_other_files_are_clean(self):
        self.write("src/a.ts", ONE_LINERS)
        self.write("notes.md", "a = b &&\n")
        self.write("lib/a.g.dart", "bool get x =>\n    a;\n")
        res = tool("agentflow-style", "master", cwd=self.repo)
        self.assertEqual((res.returncode, res.stdout.strip()), (0, "agentflow-style: sạch"))

    def test_only_added_lines_count(self):
        self.write("lib/a.dart", "bool get isX =>\n    a;\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "old")
        self.git("switch", "-q", "-c", "next")
        self.write("lib/a.dart", "bool get isX =>\n    a;\nfinal ok = a &&\n    b;\n")
        res = tool("agentflow-style", "feat", cwd=self.repo)
        self.assertEqual(res.returncode, 1)
        self.assertIn("lib/a.dart:3  logic", res.stdout)
        self.assertNotIn("lib/a.dart:1", res.stdout)

    def test_head_mode_reads_commits_not_the_working_tree(self):
        self.write("src/b.ts", WRAPPED)
        self.git("add", ".")
        self.git("commit", "-q", "-m", "feat")
        self.write("src/c.ts", WRAPPED)
        res = tool("agentflow-style", "master", "feat", cwd=self.repo)
        self.assertEqual(res.returncode, 1)
        self.assertIn("src/b.ts:1", res.stdout)
        self.assertNotIn("src/c.ts", res.stdout)

    def test_bad_ref_and_usage(self):
        self.assertEqual(tool("agentflow-style", "nope", cwd=self.repo).returncode, 2)
        self.assertEqual(tool("agentflow-style", cwd=self.repo).returncode, 2)


class McpHeaders(RepoCase):
    def test_settings_file_token_is_ignored(self):
        os.makedirs(os.path.dirname(self.settings))
        with open(self.settings, "w") as fh:
            json.dump({"env": {"GITHUB_TOKEN": "abc"}}, fh)
        out = json.loads(tool("mcp-headers.py", cwd=self.repo).stdout)
        self.assertNotIn("Authorization", out)
        self.assertIn("projects", out["X-MCP-Toolsets"])

    def test_token_from_env(self):
        self.assertEqual(json.loads(tool("mcp-headers.py", cwd=self.repo, env={"GH_TOKEN": "xyz"}).stdout)["Authorization"], "Bearer xyz")

    def test_stdout_stays_json_without_token(self):
        out = json.loads(tool("mcp-headers.py", cwd=self.repo).stdout)
        self.assertNotIn("Authorization", out)

    def test_every_tool_family_the_prompts_use_is_enabled(self):
        toolsets = json.loads(tool("mcp-headers.py", cwd=self.repo).stdout)["X-MCP-Toolsets"].split(",")
        for name in ("context", "issues", "pull_requests", "projects", "actions"):
            self.assertIn(name, toolsets)


E2E_CONFIG = """schema: 5
surfaces:
  backend:
    path: "backend/"
  web:
    path: "web/"
    platform: "Web"
    e2e_dir: ".maestro"
  mobile:
    path: "mobile/"
    platform: "Mobile"
    e2e_dir: ".maestro"
    install: "flutter build apk"
e2e_map:
  "backend/services/billing/**": [pay]
run:
  max_regression: 3
"""
FAKE_MAESTRO = """#!/usr/bin/env python3
# Maestro as the runner sees it: `maestro [--driver-host-port P] [--device D] test [flags] --format junit --output X --test-output-dir O -e K=V… FLOW…`.
# A flow named *bad* fails its assert; *syntax* aborts the whole call before any flow (no report), like a YAML error;
# *crash* kills the call when its turn comes, once: the flows before it are only in the output;
# *slow* takes 5 s; *lost* fails its first run with the simulator dropping the driver, as measured on two simulators.
# FAKE_MAESTRO_OLD: a version without --driver-host-port. Every call is appended to $FAKE_MAESTRO_LOG as one JSON line.
import json, os, sys, time
args = sys.argv[1:]
began = time.time()
port = args[args.index("--driver-host-port") + 1] if "--driver-host-port" in args else None
if port and os.environ.get("FAKE_MAESTRO_OLD"):
    sys.exit("Unknown option: '--driver-host-port'")
device = args[args.index("--device") + 1] if "--device" in args else None
args = args[args.index("test") + 1:]
flows, env, out, i = [], {}, None, 0
while i < len(args):
    a = args[i]
    if a in ("--format", "--test-output-dir"):
        i += 2
        continue
    if a == "--output":
        out = args[i + 1]
        i += 2
        continue
    if a == "-e":
        k, _, v = args[i + 1].partition("=")
        env[k] = v
        i += 2
        continue
    if not a.startswith("-"):
        flows.append(a)
    i += 1
def log():
    if os.environ.get("FAKE_MAESTRO_LOG"):
        with open(os.environ["FAKE_MAESTRO_LOG"], "a") as fh:
            fh.write(json.dumps({"device": device, "flows": flows, "account": env.get("ACCOUNT"), "port": port, "span": [began, time.time()],
                                 "env": sorted(env), "secret": os.environ.get("MAESTRO_PASSWORD"),
                                 "no_reinstall": "--no-reinstall-driver" in sys.argv}) + "\\n")
if any("syntax" in f for f in flows):
    log()
    print("Unknown Property: timeout at " + next(f for f in flows if "syntax" in f))
    sys.exit(1)
cases, failed = [], 0
for f in flows:
    time.sleep(5 if "slow" in f else 0.3)
    marker = os.environ.get("FAKE_MAESTRO_LOG", "/nonexistent") + "." + os.path.basename(f)
    if "crash" in f and not os.path.exists(marker):
        open(marker, "w").close()
        log()
        sys.exit("java.nio.file.FileSystemException")
    lost = "lost" in f and not os.path.exists(marker)
    if lost:
        open(marker, "w").close()
    bad = "bad" in f or lost
    failed += bad
    why = "Device became unreachable while processing terminateApp" if lost else 'Assert that "Done" is visible... FAILED'
    print("[%s] %s (1m 3s)%s" % ("Failed" if bad else "Passed", os.path.basename(f)[:-5], " (%s)" % why if bad else ""), flush=True)
    cases.append('<testcase id="%s" name="%s" file="%s" time="1.5" status="%s">%s</testcase>' % (
        f, f, f, "ERROR" if bad else "SUCCESS", "<failure>%s</failure>" % why if bad else ""))
if out:
    with open(out, "w") as fh:
        fh.write('<testsuites><testsuite name="Test Suite">%s</testsuite></testsuites>' % "".join(cases))
log()
sys.exit(1 if failed else 0)
"""
# `xcrun simctl` with three iPhone types; its simulators live in $FAKE_SIMS ({name: device}), their data beside that file.
FAKE_XCRUN = """#!/usr/bin/env python3
import fcntl, json, os, plistlib, sys
path, args = os.environ["FAKE_SIMS"], sys.argv[2:]
lock = open(path + ".lock", "w")
fcntl.flock(lock, fcntl.LOCK_EX)
sims = json.load(open(path)) if os.path.exists(path) else {}
kind, ios = "com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro", "com.apple.CoreSimulator.SimRuntime.iOS-27-2"
types = [("iPhone 18 Pro Max", kind + "-Max"), ("iPhone 18 Pro", kind), ("iPhone SE (3rd generation)", kind[:-6] + "SE-3rd-generation"),
         ("iPhone 13 mini", kind[:-6] + "13-mini")]
code, sim = 0, next((s for s in sims.values() if len(args) > 1 and s["udid"] == args[1]), None)
if args[0] == "list":
    print(json.dumps({"devices": {ios: list(sims.values())}, "runtimes": [{"identifier": ios, "version": "27.2", "isAvailable": True,
          "platform": "iOS", "supportedDeviceTypes": [{"name": n, "identifier": t} for n, t in types]}]}))
elif args[0] == "create":
    assert args[2] in dict(types).values() and args[3:] == [ios], args
    udid = "UDID-" + args[1]
    logs = os.path.join(path + ".data", udid, "var/db/diagnostics/Persist")
    os.makedirs(logs)
    open(os.path.join(logs, "1.tracev3"), "w").close()
    sims[args[1]] = {"udid": udid, "name": args[1], "state": "Shutdown", "isAvailable": True, "deviceTypeIdentifier": args[2],
                     "dataPath": os.path.join(path + ".data", udid), "lastUsedAt": "2026-12-%02d" % (len(sims) + 1)}
    print(udid)
elif args[0] in ("boot", "shutdown") and args[0] in os.environ.get("FAKE_SIM_REJECTS", "") and not os.path.exists(path + args[0]):
    open(path + args[0], "w").close()  # CoreSimulator rejects the first one
    code = 22
elif args[0] == "bootstatus":
    sim["state"] = "Booted"
elif args[0] in ("boot", "shutdown"):
    want = "Booted" if args[0] == "boot" else "Shutdown"
    code = 149 if sim["state"] == want else 0
    sim["state"] = want
elif args[0] == "delete":
    del sims[sim["name"]]
elif args[0] == "listapps":  # the app of this simulator, with the link it declares
    app = path + ".app"
    os.makedirs(app, exist_ok=True)
    plistlib.dump({"CFBundleURLTypes": [{"CFBundleURLSchemes": ["shop"]}]}, open(os.path.join(app, "Info.plist"), "wb"))
    print(json.dumps({"x.shop": {"ApplicationType": "User", "Path": app}, "com.apple.Maps": {"ApplicationType": "System", "Path": app}}))
json.dump(sims, open(path, "w"))
with open(path + ".log", "a") as fh:
    fh.write(" ".join(args) + "\\n")
sys.exit(code)
"""
SIGN_IN = "- runFlow:\n    file: shared/form.yaml\n    env:\n      EMAIL: ${%s}\n- tapOn: Orders\n"


class E2E(RepoCase):
    """agentflow-e2e: which existing flows a change re-runs (and why), and detached runs awaited in short steps."""

    def setUp(self):
        super().setUp()
        self.out = tempfile.TemporaryDirectory()
        self.addCleanup(self.out.cleanup)
        self.env = {"AGENTFLOW_E2E_TMP": self.out.name}
        files = {
            "agentflow.yaml": E2E_CONFIG,
            "web/.maestro/af-42-tc1-new.yaml": "url: x\ntags: [af-42]\n---\n- tapOn:\n    id: settings-language\n",
            "web/.maestro/settings.yaml": "url: x\ntags: [account]\n---\n- tapOn:\n    id: settings-language\n",
            "web/.maestro/inbox.yaml": "url: x\ntags:\n  - account\n---\n- runScript:\n    file: scripts/inbox.js\n",
            "web/.maestro/scripts/inbox.js": "var r = http.get(api + '/notification/private/inbox')\n",
            "web/.maestro/pay.yaml": "url: x\ntags: [pay]\n---\n- launchApp\n",
            "web/.maestro/shared/sign-in.yaml": "url: x\n---\n- tapOn:\n    id: auth-submit\n",
            "mobile/.maestro/settings.yaml": "appId: x\ntags: [account]\n---\n- tapOn:\n    id: settings-language\n",
            "mobile/.maestro/pay.yaml": "appId: x\ntags: [pay]\n---\n- launchApp\n",
            "web/src/settings.tsx": "export const A = 1\n",
            "web/src/auth.tsx": "export const B = 1\n",
            "backend/services/notification/src/inbox.ts": "export const C = 1\n",
            "backend/services/billing/src/pay.ts": "export const D = 1\n",
        }
        for n in range(5):  # a subflow most flows use says nothing about which flow a change hits
            files["web/.maestro/home-%d.yaml" % n] = "url: x\n---\n- runFlow: shared/sign-in.yaml\n"
        for rel, text in files.items():
            self.write(rel, text)
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        self.git("switch", "-q", "-c", "feat")

    git = Style.git
    write = Style.write

    def select(self, *args):
        res = tool("agentflow-e2e", "select", *args, cwd=self.repo, env=self.env)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        return json.loads(res.stdout)

    def change(self, rel, text):
        self.write(rel, text)
        self.git("commit", "-q", "-am", "change")

    def flows(self, out):
        return {r["flow"]: r["why"] for r in out["regression"]}

    def test_ticket_flows_apart_and_id_hits_only_its_own_surface(self):
        self.change("web/src/settings.tsx", "export const A = <b data-testid='settings-language' />\n")
        out = self.select("--diff", "master...feat", "--issue", "42")
        self.assertEqual(out["ticket"], ["web/.maestro/af-42-tc1-new.yaml"])
        self.assertEqual(out["client"], ["web"])
        self.assertIsNone(out["only"])
        self.assertEqual(self.flows(out), {"web/.maestro/settings.yaml": ["id:settings-language←web/src/settings.tsx"]})

    def test_backend_only_diff_keeps_regression_on_web(self):
        self.change("backend/services/billing/src/pay.ts", "export const D = 2\n")
        self.change("backend/services/notification/src/inbox.ts", "export const C = 2\n")
        out = self.select("--diff", "master...feat")
        self.assertEqual((out["client"], out["only"]), ([], "web"))
        self.assertEqual(self.flows(out), {
            "web/.maestro/pay.yaml": ["map:pay←backend/services/billing/**"],
            "web/.maestro/inbox.yaml": ["api:/notification←backend/services/notification/src/inbox.ts"]})

    def test_common_subflow_is_not_evidence(self):
        self.change("web/src/auth.tsx", "export const B = <b data-testid='auth-submit' />\n")
        self.assertEqual(self.select("--diff", "master...feat")["regression"], [])

    def test_cap_moves_the_rest_to_over(self):
        out = self.select("--paths", "backend/services/billing/src/pay.ts", "backend/services/notification/src/x.ts", "--max", "1")
        self.assertEqual(len(out["regression"]), 1)
        self.assertEqual(out["regression"][0]["flow"], "web/.maestro/pay.yaml")  # map ranks above api
        self.assertEqual(out["over"], ["web/.maestro/inbox.yaml"])

    def test_paths_read_at_a_ref_not_the_working_tree(self):
        self.write("web/src/settings.tsx", "export const A = <b data-testid='settings-language' />\n")  # not committed
        self.assertEqual(self.select("--paths", "web/src/settings.tsx", "--ref", "master")["regression"], [])
        self.assertEqual(len(self.select("--paths", "web/src/settings.tsx", "--issue", "42")["regression"]), 1)

    def test_changed_flow_reruns(self):
        self.change("web/.maestro/settings.yaml", "url: x\ntags: [account]\n---\n- tapOn:\n    id: other\n")
        self.assertIn("changed:flow đổi trong diff", self.flows(self.select("--diff", "master...feat"))["web/.maestro/settings.yaml"])

    def maestro_env(self):
        fake = os.path.join(self.out.name, "bin")
        os.makedirs(fake, exist_ok=True)
        with open(os.path.join(fake, "maestro"), "w") as fh:
            fh.write(FAKE_MAESTRO)
        with open(os.path.join(fake, "xcrun"), "w") as fh:
            fh.write(FAKE_XCRUN)
        with open(os.path.join(fake, "plutil"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\ncat\n")
        for name in ("maestro", "xcrun", "plutil"):
            os.chmod(os.path.join(fake, name), 0o755)
        return dict(self.env, PATH=fake + ":/usr/bin:/bin", FAKE_MAESTRO_LOG=os.path.join(self.out.name, "calls.jsonl"),
                    FAKE_SIMS=os.path.join(self.out.name, "sims.json"))

    def run_flows(self, *flows, extra=(), name="web"):
        env = self.maestro_env()
        res = tool("agentflow-e2e", "run", "--issue", "42", "--dir", os.path.join(self.repo, "web"), "--name", name, *extra, *flows,
                   cwd=self.repo, env=env)
        return res, env

    def wait(self, env, *args):
        res = tool("agentflow-e2e", "wait", *args, cwd=self.repo, env=env)
        return res.returncode, json.loads(res.stdout)

    def test_here_serves_a_code_only_this_machine_can_show(self):
        res = tool("agentflow-e2e", "here", cwd=self.repo, env=self.env)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertRegex(out["url"], r"^http://127\.0\.0\.1:\d+/$")
        self.assertNotIn(out["code"], out["url"])  # an error page shows the url, never the code
        with urllib.request.urlopen(out["url"], timeout=10) as page:
            self.assertIn("<title>AgentFlow %s</title>" % out["code"], page.read().decode())

    def test_run_is_detached_and_wait_reports_failures_without_secrets(self):
        self.write("web/.maestro/af-42-tc2-bad.yaml", "url: x\n---\n")
        secret = os.path.join(self.out.name, "e2e.env")
        with open(secret, "w") as fh:
            fh.write('export E2E_PASSWORD="s3cret"\n# note\n')
        res, env = self.run_flows(".maestro/af-42-tc1-new.yaml", ".maestro/af-42-tc2-bad.yaml",
                                  extra=("--repeat", "2", "--env-file", secret, "-e", "TOKEN_X=t0k"))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["total"], 4)
        code, out = self.wait(env, "--issue", "42", "--max", "0.1")
        self.assertEqual((code, out["done"]), (2, False))
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        self.assertEqual((code, out["done"]), (1, True))
        run = out["runs"][0]
        self.assertEqual((run["done"], run["total"]), (4, 4))
        self.assertEqual([(f["flow"], f["rep"]) for f in run["failed"]], [(".maestro/af-42-tc2-bad.yaml", 1), (".maestro/af-42-tc2-bad.yaml", 2)])
        self.assertIn("FAILED", run["failed"][0]["step"])
        folder = os.path.join(self.out.name, "af-42-e2e", "web")
        for name in os.listdir(folder):
            if name.endswith(".json"):
                with open(os.path.join(folder, name)) as fh:
                    text = fh.read()
                self.assertNotIn("s3cret", text)
                self.assertNotIn("t0k", text)

    def test_green_run_and_missing_flow(self):
        res, env = self.run_flows(".maestro/af-42-tc1-new.yaml")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.wait(env, "--issue", "42", "--max", "30")[0], 0)
        res, _ = self.run_flows(".maestro/nope.yaml")
        self.assertEqual(res.returncode, 3)
        self.assertEqual(json.loads(res.stdout)["missing"], [".maestro/nope.yaml"])
        self.assertEqual(self.wait(env, "--issue", "7", "--max", "0.1")[0], 3)

    def test_reset_drops_runs_of_an_earlier_turn(self):
        self.write("web/.maestro/af-42-tc2-bad.yaml", "url: x\n---\n")
        _, env = self.run_flows(".maestro/af-42-tc2-bad.yaml", name="mobile")  # an earlier turn, failed
        self.assertEqual(self.wait(env, "--issue", "42", "--max", "30")[0], 1)
        self.run_flows(".maestro/af-42-tc1-new.yaml")
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        self.assertEqual((code, sorted(r["name"] for r in out["runs"])), (1, ["mobile", "web"]))  # without --reset it still counts
        self.run_flows(".maestro/af-42-tc1-new.yaml", extra=("--reset",))
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        self.assertEqual((code, [r["name"] for r in out["runs"]]), (0, ["web"]))

    def start(self, issue, surface, *flows, extra=()):
        env = self.maestro_env()
        res = tool("agentflow-e2e", "run", "--issue", str(issue), "--dir", os.path.join(self.repo, surface), "--name", surface,
                   *extra, *flows, cwd=self.repo, env=env)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return env

    def test_one_ticket_at_a_time_on_a_device_web_runs_side_by_side(self):
        flows = [".maestro/settings.yaml", ".maestro/pay.yaml"] * 3
        env = self.start(42, "mobile", *flows)
        self.start(43, "mobile", *flows)
        code, out = self.wait(env, "--issue", "43", "--name", "mobile", "--max", "0.5")
        self.assertEqual((code, out["runs"][0].get("queued"), out["runs"][0]["done"]), (2, "#42 mobile", 0))
        self.assertEqual(self.wait(env, "--issue", "42", "--name", "mobile", "--max", "30")[0], 0)
        code, out = self.wait(env, "--issue", "43", "--name", "mobile", "--max", "30")
        self.assertEqual((code, out["runs"][0]["done"], "queued" in out["runs"][0]), (0, 6, False))
        self.start(44, "web", ".maestro/af-42-tc1-new.yaml", ".maestro/settings.yaml")
        self.start(45, "web", ".maestro/af-42-tc1-new.yaml", ".maestro/settings.yaml")
        code, out = self.wait(env, "--issue", "45", "--name", "web", "--max", "0.2")
        self.assertNotIn("queued", out["runs"][0])
        for n in ("44", "45"):  # detached runners must end before the temp dir goes
            self.assertEqual(self.wait(env, "--issue", n, "--max", "30")[0], 0)

    def rev(self):
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True, check=True).stdout.strip()

    def baseline(self, surface, *flows):
        env = self.maestro_env()
        res = tool("agentflow-e2e", "run", "--baseline", "--issue", "42", "--dir", os.path.join(self.repo, surface), "--name", surface,
                   *flows, cwd=self.repo, env=env)
        out = json.loads(res.stdout)
        if out.get("run"):  # detached runner must end before the temp dir goes
            self.wait(env, "--issue", "42", "--max", "30")
        return res.returncode, out

    def test_baseline_runs_on_a_build_without_the_change(self):
        self.write("agentflow.yaml", E2E_CONFIG + "staging:\n  branch: staging\n")
        self.git("commit", "-q", "-am", "staging key")
        base = self.rev()
        self.git("update-ref", "refs/remotes/origin/master", base)
        self.git("update-ref", "refs/remotes/origin/staging", base)
        self.change("web/.maestro/af-42-tc1-new.yaml", "url: x\ntags: [af-42]\n---\n- tapOn:\n    id: b\n")
        self.assertEqual(self.baseline("web", ".maestro/af-42-tc1-new.yaml")[1]["baseline"], "skipped")  # flows only
        self.change("web/src/settings.tsx", "export const A = 2\n")
        code, out = self.baseline("web", ".maestro/af-42-tc1-new.yaml")
        self.assertEqual((code, out["run"], out["baseline"]), (0, "web-baseline", base))
        self.git("update-ref", "refs/remotes/origin/staging", self.rev())  # staging merged the ticket
        code, out = self.baseline("web", ".maestro/af-42-tc1-new.yaml")
        self.assertEqual(out["baseline"], "skipped")
        self.assertIn("staging đã có commit", out["why"])
        record = os.path.join(self.out.name, "af-device-default.installed")
        self.assertIn("chưa có bản cài", self.baseline("mobile", ".maestro/settings.yaml")[1]["why"])
        with open(record, "w") as fh:
            fh.write("mobile %s" % base)
        self.assertEqual(self.baseline("mobile", ".maestro/settings.yaml")[1]["baseline"], base)
        with open(record, "w") as fh:
            fh.write("mobile %s" % self.rev())
        self.assertIn("bản đang cài đã có commit", self.baseline("mobile", ".maestro/settings.yaml")[1]["why"])
        res, _ = self.run_flows(".maestro/af-42-tc1-new.yaml", extra=("--baseline", "--install"))
        self.assertEqual(res.returncode, 3)

    def test_install_only_when_the_device_holds_another_build(self):
        count = os.path.join(self.out.name, "installs")
        self.write("agentflow.yaml", E2E_CONFIG.replace('install: "flutter build apk"', 'install: "echo x >> %s"' % count))
        self.write("mobile/lib/app.dart", "void main() {}\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "app")
        def installs():
            if not os.path.exists(count):
                return 0
            with open(count) as fh:
                return len(fh.read().split())

        def run(issue):
            env = self.start(issue, "mobile", ".maestro/settings.yaml", extra=("--install",))
            code, out = self.wait(env, "--issue", str(issue), "--name", "mobile", "--max", "30")
            self.assertEqual(code, 0, out)
            return out["runs"][0]["install"]
        self.assertEqual((run(42), installs()), ("ok", 1))
        self.assertEqual((run(42), installs()), ("skipped", 1))
        self.change("mobile/.maestro/settings.yaml", "appId: x\ntags: [account]\n---\n- tapOn:\n    id: other\n")
        self.assertEqual((run(43), installs()), ("skipped", 1))  # a flow change needs no new build
        self.change("mobile/lib/app.dart", "void main() { print(1); }\n")
        self.assertEqual((run(43), installs()), ("ok", 2))
        self.write("mobile/lib/app.dart", "void main() { print(2); }\n")  # uncommitted edit: never trust the record
        self.assertEqual((run(43), installs()), ("ok", 3))
        self.git("commit", "-q", "-am", "app 2")
        env = self.start(44, "mobile", extra=("--install",))  # build while the deploy runs, flows after
        self.assertEqual(self.wait(env, "--issue", "44", "--name", "mobile", "--max", "30")[0], 0)
        self.assertEqual((run(44), installs()), ("skipped", 4))

    def test_failed_install_is_the_failure_reported(self):
        self.write("agentflow.yaml", E2E_CONFIG.replace('install: "flutter build apk"', 'install: "echo no emulator >&2; exit 4"'))
        env = self.start(42, "mobile", ".maestro/settings.yaml", extra=("--install",))
        code, out = self.wait(env, "--issue", "42", "--name", "mobile", "--max", "30")
        run = out["runs"][0]
        self.assertEqual((code, run["install"], run["done"], run["failed"][0]["flow"], run["failed"][0]["step"]), (1, "failed", 0, "install", "no emulator"))
        res = tool("agentflow-e2e", "run", "--issue", "42", "--dir", os.path.join(self.repo, "web"), "--name", "web", "--install",
                   ".maestro/settings.yaml", cwd=self.repo, env=env)
        self.assertEqual(res.returncode, 3)  # web has no install command

    def calls(self):
        path = os.path.join(self.out.name, "calls.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as fh:
            return [json.loads(l) for l in fh if l.strip()]

    def test_flows_of_a_device_go_to_maestro_in_one_call_and_the_driver_is_installed_once(self):
        flows = [".maestro/settings.yaml", ".maestro/pay.yaml"]
        env = self.start(42, "mobile", *flows, extra=("--repeat", "2"))
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        self.assertEqual((code, out["runs"][0]["done"]), (0, 4))
        calls = self.calls()
        self.assertEqual([sorted(c["flows"]) for c in calls], [sorted(flows)] * 2)  # 2 calls for 4 runs, not 4
        self.assertEqual([c["no_reinstall"] for c in calls], [False, True])
        res = tool("agentflow-e2e", "run", "--issue", "43", "--dir", os.path.join(self.repo, "web"), "--name", "web",
                   ".maestro/settings.yaml", ".maestro/pay.yaml", "--repeat", "2", cwd=self.repo, env=env)
        self.assertEqual(self.wait(env, "--issue", "43", "--max", "30")[0], 0, res.stdout)
        self.assertFalse(any(c["no_reinstall"] for c in self.calls()[2:]))  # web: no device driver

    def test_a_broken_flow_does_not_hide_the_others(self):
        self.write("web/.maestro/af-42-tc3-syntax.yaml", "url: x\n---\n")
        res, env = self.run_flows(".maestro/settings.yaml", ".maestro/af-42-tc3-syntax.yaml", ".maestro/pay.yaml")
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        run = out["runs"][0]
        self.assertEqual((code, run["done"], [f["flow"] for f in run["failed"]]), (1, 3, [".maestro/af-42-tc3-syntax.yaml"]))
        self.assertIn("Unknown Property", run["failed"][0]["step"])

    def test_a_call_that_dies_keeps_its_results_and_goes_on_in_one_call(self):
        flows = self.account_flows("web", SHOP=5)
        order = [".maestro/a-ok.yaml", ".maestro/b-bad.yaml", ".maestro/c-crash.yaml", ".maestro/d-ok.yaml", ".maestro/e-ok.yaml"]
        for old, new in zip(flows, order):
            os.rename(os.path.join(self.repo, "web", old), os.path.join(self.repo, "web", new))
        res, env = self.run_flows(*order)
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        run = out["runs"][0]
        self.assertEqual((code, run["done"], [f["flow"] for f in run["failed"]]), (1, 5, [order[1]]), res.stdout)
        self.assertIn('Assert that "Done" is visible', run["failed"][0]["step"])
        first, second = [c["flows"] for c in self.calls()]
        done = first[:first.index(order[2])]
        self.assertEqual(sorted(second), sorted(set(order) - set(done)))  # not one call per flow, nothing twice

    def test_a_flow_name_no_folder_can_hold_is_refused(self):
        self.write("web/.maestro/long.yaml", "url: x\nname: %s\n---\n- tapOn: A\n" % ("một tên dài " * 20))
        res, _ = self.run_flows(".maestro/long.yaml", ".maestro/pay.yaml")
        self.assertEqual((res.returncode, json.loads(res.stdout)["flows"]), (3, [".maestro/long.yaml"]))

    def test_a_simulator_that_drops_its_driver_is_not_a_failed_flow(self):
        self.write("mobile/.maestro/lost.yaml", "appId: x\n---\n- launchApp\n")
        flows = [".maestro/lost.yaml", ".maestro/settings.yaml"]
        env = self.start(42, "mobile", *flows)
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        self.assertEqual((code, out["runs"][0]["failed"]), (0, []), out)
        calls = self.calls()
        self.assertEqual([c["flows"] for c in calls], [flows, [flows[0]]])  # the batch, then the lost flow alone
        self.assertFalse(calls[1]["no_reinstall"])

    def test_two_devices_share_the_flows_each_with_its_accounts_and_a_repeat_goes_to_the_other(self):
        envs = []
        for n in (1, 2):
            path = os.path.join(self.out.name, "sim%d.env" % n)
            with open(path, "w") as fh:
                fh.write("ACCOUNT=sim%d@x\n" % n)
            envs += ["--shard-env", path]
        self.write("mobile/.maestro/af-42-tc1-new.yaml", "appId: x\ntags: [af-42]\n---\n- launchApp\n")
        flows = [".maestro/af-42-tc1-new.yaml", ".maestro/settings.yaml", ".maestro/pay.yaml"]
        env = self.start(42, "mobile", *flows, extra=("--device", "A", "--device", "B", "--repeat-own", "2", *envs))
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        self.assertEqual((code, out["runs"][0]["done"], out["runs"][0]["total"]), (0, 4, 4))
        calls = self.calls()
        self.assertEqual({c["device"]: c["account"] for c in calls}, {"A": "sim1@x", "B": "sim2@x"})
        own = [c["device"] for c in calls for f in c["flows"] if "af-42" in f]
        self.assertEqual(sorted(own), ["A", "B"])  # the repeat ran on the other device
        self.assertEqual(sorted(f for c in calls for f in c["flows"] if "af-42" not in f), sorted(flows[1:]))  # others once
        ports = {c["device"]: c["port"] for c in calls}
        self.assertTrue(ports["A"] and ports["B"] and ports["A"] != ports["B"], ports)  # each device its own driver port
        res = tool("agentflow-e2e", "run", "--issue", "42", "--dir", os.path.join(self.repo, "mobile"), "--name", "mobile",
                   "--device", "A", "--device", "B", "--shard-env", envs[1], ".maestro/pay.yaml", cwd=self.repo, env=env)
        self.assertEqual(res.returncode, 3)  # one account file per device

    def account_flows(self, surface, **accounts):
        """Flows signing in as each account: account_flows("web", SHOP=2) → two flows with SHOP_EMAIL."""
        self.write("%s/.maestro/shared/form.yaml" % surface, "url: x\n---\n- inputText: ${EMAIL}\n- inputText: ${PASSWORD}\n")
        flows = []
        for name, count in accounts.items():
            for n in range(count):
                flows.append(".maestro/%s-%d.yaml" % (name.lower(), n))
                self.write("%s/%s" % (surface, flows[-1]), "url: x\n---\n" + SIGN_IN % (name + "_EMAIL"))
        return flows

    def overlap(self, a, b):
        return a["span"][0] < b["span"][1] and b["span"][0] < a["span"][1]

    def test_web_lanes_run_at_once_and_an_account_signs_in_once(self):
        flows = self.account_flows("web", SHOP=3, STAFF=2, FREE=2)
        res, env = self.run_flows(*flows, ".maestro/pay.yaml", extra=("--lanes", "4", "-e", "SHOP_EMAIL=s@x", "-e", "STAFF_EMAIL=t@x"))
        self.assertGreater(json.loads(res.stdout)["lanes"], 1)
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        self.assertEqual((code, out["runs"][0]["done"]), (0, 8), out)
        calls = self.calls()
        self.assertEqual(sorted(sorted(c["flows"]) for c in calls), sorted([flows[:3], flows[3:5], flows[5:], [".maestro/pay.yaml"]]))
        self.assertTrue(any(self.overlap(a, b) for a in calls for b in calls if a is not b), calls)  # browsers side by side
        self.assertEqual({c["port"] for c in calls}, {None})  # a browser has no device driver

    def test_staging_lanes_cap_every_run_of_this_machine_together(self):
        self.write("agentflow.yaml", E2E_CONFIG + "staging:\n  branch: staging\n  lanes: 2\n")
        web, mobile = self.account_flows("web", SHOP=1, STAFF=1, FREE=1), self.account_flows("mobile", DRIVER=1)
        res, env = self.run_flows(*web, extra=("--lanes", "4"))
        self.assertLessEqual(json.loads(res.stdout)["lanes"], 2)
        tool("agentflow-e2e", "run", "--issue", "43", "--dir", os.path.join(self.repo, "mobile"), "--name", "mobile", *mobile,
             cwd=self.repo, env=env)
        for issue in ("42", "43"):
            code, out = self.wait(env, "--issue", issue, "--max", "40")
            self.assertEqual(code, 0, out)
        calls = self.calls()
        self.assertEqual(len(calls), 4)
        for call in calls:
            self.assertLessEqual(sum(o["span"][0] <= call["span"][0] < o["span"][1] for o in calls), 2, calls)

    def test_account_sets_share_the_flows_of_one_role_among_lanes(self):
        flows, sets = self.account_flows("web", SHOP=4), []
        for n in (1, 2):
            path = os.path.join(self.tmp.name, "set%d.env" % n)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("ACCOUNT=set%d\nSHOP_EMAIL=shop%d@x\n" % (n, n))
            sets += ["--shard-env", path]
        res, env = self.run_flows(*flows, extra=("--lanes", "4", *sets))
        self.assertEqual(json.loads(res.stdout)["lanes"], 2)  # never more lanes than sets
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        self.assertEqual((code, out["runs"][0]["done"]), (0, 4), out)
        calls = self.calls()
        self.assertEqual(sorted(f for c in calls for f in c["flows"]), sorted(flows))
        self.assertEqual({c["account"] for c in calls}, {"set1", "set2"})
        self.assertTrue(any(self.overlap(a, b) for a in calls for b in calls if a["account"] != b["account"]), calls)

    def test_account_sets_without_machines_for_them_never_take_the_booted_device(self):
        flows, sets = self.account_flows("mobile", SHOP=2), []
        for n in (1, 2):
            path = os.path.join(self.tmp.name, "set%d.env" % n)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("SHOP_EMAIL=shop%d@x\n" % n)
            sets += ["--shard-env", path]
        res = tool("agentflow-e2e", "run", "--issue", "42", "--dir", os.path.join(self.repo, "mobile"), "--name", "mobile",
                   *sets, *flows, cwd=self.repo, env=self.maestro_env())
        self.assertEqual(res.returncode, 3)
        self.assertIn("e2e_lanes", json.loads(res.stdout)["error"])
        self.assertEqual(self.calls(), [])

    def test_one_account_is_never_used_by_two_runs_at_once(self):
        web, mobile = self.account_flows("web", SHOP=2), self.account_flows("mobile", SHOP=2)
        env = self.maestro_env()
        for issue, surface, flows in ((42, "web", web), (43, "mobile", mobile)):
            tool("agentflow-e2e", "run", "--issue", str(issue), "--dir", os.path.join(self.repo, surface), "--name", surface,
                 "-e", "SHOP_EMAIL=Shop@x" if issue == 42 else "SHOP_EMAIL=shop@x", "--repeat", "2", *flows, cwd=self.repo, env=env)
        for issue in ("42", "43"):
            self.assertEqual(self.wait(env, "--issue", issue, "--max", "40")[0], 0)
        calls = self.calls()
        self.assertEqual(len(calls), 4)  # two flows of the account a call, twice, on each surface
        self.assertFalse(any(self.overlap(a, b) for i, a in enumerate(calls) for b in calls[i + 1:]), calls)

    def test_an_exclusive_flow_runs_alone(self):
        flows = self.account_flows("web", SHOP=2, STAFF=2)
        self.write("web/.maestro/ops-switch.yaml", "url: x\ntags: [exclusive]\n---\n- tapOn: Pause\n")
        _, env = self.run_flows(".maestro/ops-switch.yaml", *flows, extra=("--lanes", "3"))
        self.assertEqual(self.wait(env, "--issue", "42", "--max", "30")[0], 0)
        calls = self.calls()
        alone = [c for c in calls if ".maestro/ops-switch.yaml" in c["flows"]]
        self.assertEqual([c["flows"] for c in alone], [[".maestro/ops-switch.yaml"]])
        self.assertFalse(any(self.overlap(alone[0], c) for c in calls if c is not alone[0]), calls)

    def test_flows_of_one_serial_tag_wait_for_each_other_only(self):
        flows = self.account_flows("web", SHOP=2, STAFF=2)
        for flow in (flows[0], flows[2]):  # two accounts, one catalogue release
            self.write("web/" + flow, "url: x\ntags: [serial-release]\n---\n" + SIGN_IN % ("SHOP_EMAIL" if "shop" in flow else "STAFF_EMAIL"))
        _, env = self.run_flows(*flows, extra=("--lanes", "4"))
        self.assertEqual(self.wait(env, "--issue", "42", "--max", "30")[0], 0)
        calls = self.calls()
        self.assertEqual(sorted(c["flows"] for c in calls), sorted([f] for f in flows))  # the tagged flow leaves its account's call
        release = [c for c in calls if c["flows"][0] in (flows[0], flows[2])]
        self.assertFalse(self.overlap(*release), calls)
        self.assertTrue(any(self.overlap(a, b) for a in calls for b in calls if a is not b), calls)

    def test_run_names_what_signs_in_more_than_once(self):
        self.write("web/.maestro/shared/sign-out.yaml", "url: x\n---\n- tapOn: Sign out\n")
        flow = self.account_flows("web", SHOP=1)[0]
        self.write("web/" + flow, "url: x\n---\n- launchApp:\n    clearState: true\n" + SIGN_IN % "SHOP_EMAIL" + "- runFlow: shared/sign-out.yaml\n")
        res, env = self.run_flows(flow)
        notes = json.loads(res.stdout)["sessions"]
        self.assertEqual(len(notes), 3, notes)
        self.assertIn(".maestro/shared/form.yaml gõ lại tài khoản", notes[0])
        self.assertIn("clearState trước khi đăng nhập: shop-0.yaml", notes[1])
        self.assertIn("đăng xuất ở cuối flow: shop-0.yaml", notes[2])
        self.assertEqual(self.wait(env, "--issue", "42", "--max", "30")[0], 0)
        res, env = self.run_flows(".maestro/pay.yaml")
        self.assertNotIn("sessions", json.loads(res.stdout))
        self.assertEqual(self.wait(env, "--issue", "42", "--max", "30")[0], 0)

    def test_maestro_variables_stay_off_the_command_line(self):
        secret = os.path.join(self.out.name, "e2e.env")
        with open(secret, "w") as fh:
            fh.write("MAESTRO_PASSWORD=s3cret\nAPP_ID=app.x\n")
        _, env = self.run_flows(".maestro/pay.yaml", extra=("--env-file", secret))
        self.assertEqual(self.wait(env, "--issue", "42", "--max", "30")[0], 0)
        self.assertEqual([(c["secret"], c["env"]) for c in self.calls()], [("s3cret", ["APP_ID"])])

    def test_an_older_maestro_without_the_port_flag(self):
        env = dict(self.maestro_env(), FAKE_MAESTRO_OLD="1")
        for flows in ([".maestro/pay.yaml"], [".maestro/pay.yaml", ".maestro/settings.yaml"]):
            res = tool("agentflow-e2e", "run", "--issue", "42", "--dir", os.path.join(self.repo, "mobile"), "--name", "mobile", *flows,
                       cwd=self.repo, env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            code, out = self.wait(env, "--issue", "42", "--max", "30")
            self.assertEqual((code, out["runs"][0]["done"]), (0, len(flows)), out)

    def sims(self):
        with open(os.path.join(self.out.name, "sims.json.log")) as fh:
            return [l.strip() for l in fh if not l.startswith("list ")]

    def test_a_surface_with_lanes_boots_its_own_simulators_and_builds_once(self):
        self.git("remote", "add", "origin", "git@github.com:acme/shop.git")
        built = os.path.join(self.out.name, "builds")
        command = "install: '[ -n \"$AF_BUILT\" ] || echo built >> %s; echo \"$AF_DEVICE\" >> %s.on'" % (built, built)
        self.write("agentflow.yaml", E2E_CONFIG.replace('install: "flutter build apk"', command + "\n    e2e_lanes: 2"))
        self.write("mobile/lib/app.dart", "void main() {}\n")
        flows = self.account_flows("mobile", SHOP=2, STAFF=2)
        self.git("add", ".")
        self.git("commit", "-q", "-m", "app")
        env = self.start(42, "mobile", *flows, extra=("--install", "--repeat", "2"))
        code, out = self.wait(env, "--issue", "42", "--max", "40")
        self.assertEqual((code, out["runs"][0]["done"], out["runs"][0]["install"]), (0, 8, "ok"), out)
        pool = ["UDID-shop-1", "UDID-shop-2"]
        self.assertEqual({c["device"] for c in self.calls()}, set(pool))
        with open(built) as fh, open(built + ".on") as on:
            self.assertEqual((fh.read().split(), sorted(on.read().split())), (["built"], pool))
        log = self.sims()
        self.assertEqual([l.split()[1] for l in log if l.startswith("create")], ["shop-1", "shop-2"])
        for udid in pool:  # booted for the run, off after it
            self.assertEqual([l.split()[0] for l in log if udid in l], ["boot", "bootstatus", "listapps", "spawn", "shutdown"])
        links = [l.split("-->")[1] for l in log if l.startswith("spawn")]  # no `Open in "Shop"?` over the flows
        self.assertEqual(links, ["shop -string x.shop"] * 2)
        env = self.start(43, "mobile", flows[0], extra=("--install",))  # one short flow: one simulator, already holding the build
        code, out = self.wait(env, "--issue", "43", "--max", "30")
        self.assertEqual((code, out["runs"][0]["install"], len([l for l in self.sims() if l.startswith("create")])), (0, "skipped", 2))

    def xcrun(self, env, *args):
        fake = os.path.join(self.out.name, "bin", "xcrun")
        return subprocess.run([fake, "simctl", *args], capture_output=True, text=True, env=dict(os.environ, **env)).stdout.strip()

    def simulators(self):
        with open(os.path.join(self.out.name, "sims.json")) as fh:
            return {name: sim["state"] for name, sim in json.load(fh).items()}

    def pool(self, env, count):
        """Simulators the project (acme/shop) already has."""
        self.git("remote", "add", "origin", "https://github.com/acme/shop.git")
        kind, ios = "com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro", "com.apple.CoreSimulator.SimRuntime.iOS-27-2"
        return [self.xcrun(env, "create", "shop-%d" % k, kind, ios) for k in range(1, count + 1)]

    def lend(self, env, *args, cwd=None):
        """A loan held by an open pipe → (process, its answer)."""
        proc = subprocess.Popen([sys.executable, "-I", os.path.join(ROOT, "bin", "agentflow-e2e"), "lend", *args], text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=cwd or self.repo, env=dict(os.environ, **env))
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.stdin.close)
        return proc, json.loads(proc.stdout.readline())

    def test_lend_uses_the_simulators_there_are_and_keeps_them(self):
        env = self.maestro_env()
        pool = self.pool(env, 5)
        loans = [self.lend(env) for _ in pool]
        self.assertEqual([out["device"] for _, out in loans], pool)  # five scripts at once, five simulators, none twice
        res = tool("agentflow-e2e", "lend", "--", "true", cwd=self.repo, env=env)
        self.assertEqual((res.returncode, len(json.loads(res.stdout)["busy"])), (4, 5), res.stdout)  # a sixth waits, creates nothing
        self.assertEqual(set(self.simulators().values()), {"Booted"})
        loans[2][0].stdin.close()  # the borrower ended, or died
        self.assertEqual(loans[2][0].wait(10), 0)
        self.assertEqual(self.simulators(), {"shop-%d" % k: "Shutdown" if k == 3 else "Booted" for k in range(1, 6)})
        self.assertFalse(os.listdir(os.path.join(self.out.name, "sims.json.data", pool[2], "var/db/diagnostics/Persist")))
        loans[4][0].terminate()
        loans[4][0].wait(10)
        self.assertEqual(self.simulators()["shop-5"], "Shutdown")
        res = tool("agentflow-e2e", "lend", "--", "sh", "-c", "echo on $AF_DEVICE; exit 7", cwd=self.repo, env=env)
        self.assertEqual((res.returncode, res.stdout.strip()), (7, "on " + pool[2]))
        log = self.sims()
        self.assertEqual((len([l for l in log if l.startswith("create")]), [l for l in log if l.startswith("delete")]), (5, []))

    def test_a_simulator_goes_off_again_when_simctl_rejects_a_call(self):
        env = dict(self.maestro_env(), FAKE_SIM_REJECTS="boot shutdown")
        pool = self.pool(env, 1)
        res = tool("agentflow-e2e", "lend", "--", "sh", "-c", "echo $AF_DEVICE", cwd=self.repo, env=env)
        self.assertEqual((res.returncode, res.stdout.strip()), (0, pool[0]), res.stderr)
        self.assertEqual(self.simulators(), {"shop-1": "Shutdown"})
        self.assertEqual([l.split()[0] for l in self.sims()], ["create", "boot", "bootstatus", "shutdown", "shutdown"])
        self.assertEqual([n for n in os.listdir(self.out.name) if n.endswith(".booted")], [])

    def test_a_simulator_somebody_booted_is_neither_lent_nor_shut_down(self):
        env = self.maestro_env()
        pool = self.pool(env, 5)
        self.xcrun(env, "boot", pool[0])  # Device Hub, or a script run with --device
        res = tool("agentflow-e2e", "lend", "--", "sh", "-c", "echo $AF_DEVICE", cwd=self.repo, env=env)
        self.assertEqual(res.stdout.strip(), pool[1])
        self.write("agentflow.yaml", E2E_CONFIG.replace('install: "flutter build apk"', "e2e_lanes: 5"))
        flows = self.account_flows("mobile", SHOP=2, STAFF=2)
        env = self.start(42, "mobile", *flows)
        self.assertEqual(self.wait(env, "--issue", "42", "--max", "40")[0], 0)
        self.assertNotIn(pool[0], {c["device"] for c in self.calls()})
        self.assertEqual({n for n, state in self.simulators().items() if state == "Booted"}, {"shop-1"})

    def test_no_more_simulators_open_when_memory_runs_out(self):
        env = self.maestro_env()
        pool = self.pool(env, 5)
        with open(os.path.join(self.out.name, "bin", "sysctl"), "w") as fh:
            fh.write("#!/bin/sh\necho 2\n")
        os.chmod(fh.name, 0o755)
        self.write("agentflow.yaml", E2E_CONFIG.replace('install: "flutter build apk"', "e2e_lanes: 5"))
        flows = self.account_flows("mobile", SHOP=2, STAFF=2)
        env = self.start(42, "mobile", *flows)
        code, out = self.wait(env, "--issue", "42", "--max", "40")
        self.assertEqual((code, out["runs"][0]["done"], len(out["runs"][0]["lost"])), (0, 4, 1), out)  # one simulator runs them all
        self.assertEqual(len({c["device"] for c in self.calls()} & set(pool)), 1)
        self.assertEqual(set(self.simulators().values()), {"Shutdown"})

    def test_stopping_a_queued_run_leaves_the_simulator_to_who_has_it(self):
        env = self.maestro_env()
        self.pool(env, 1)
        self.lend(env)
        self.write("agentflow.yaml", E2E_CONFIG.replace('install: "flutter build apk"', "e2e_lanes: 2"))
        env = self.start(42, "mobile", ".maestro/pay.yaml")
        code, out = self.wait(env, "--issue", "42", "--max", "2")
        self.assertEqual((code, out["runs"][0]["queued"][:4]), (2, "lend"))
        tool("agentflow-e2e", "stop", "--issue", "42", cwd=self.repo, env=env)
        self.assertEqual(self.simulators(), {"shop-1": "Booted"})

    def test_lend_creates_a_missing_simulator_up_to_the_cap(self):
        env = self.maestro_env()
        self.pool(env, 0)
        self.assertEqual(tool("agentflow-e2e", "lend", "--", "true", cwd=self.repo, env=env).returncode, 0)
        self.assertEqual(tool("agentflow-e2e", "lend", "--", "true", cwd=self.repo, env=env).returncode, 0)
        self.assertEqual(self.simulators(), {"shop-1": "Shutdown"})

    def test_each_project_has_simulators_of_its_own_name(self):
        env = self.maestro_env()
        pool = self.pool(env, 1)
        self.write("web/src/x.ts", "")
        self.git("worktree", "add", "-q", os.path.join(self.repo, ".claude", "worktrees", "af-42"))
        for folder in ("mobile", ".claude/worktrees/af-42"):  # a worktree is the same project
            res = tool("agentflow-e2e", "lend", "--", "sh", "-c", "echo $AF_DEVICE", cwd=os.path.join(self.repo, folder), env=env)
            self.assertEqual(res.stdout.strip(), pool[0])
        other = os.path.join(self.out.name, "booking app")  # no origin: the folder's name
        subprocess.run(["git", "init", "-q", other], check=True)
        res = tool("agentflow-e2e", "lend", "--", "sh", "-c", "echo $AF_DEVICE", cwd=other, env=env)
        self.assertEqual(res.stdout.strip(), "UDID-booking-app-1")
        self.assertEqual(set(self.simulators()), {"shop-1", "booking-app-1"})
        res = tool("agentflow-e2e", "lend", "--", "true", cwd=self.out.name, env=env)
        self.assertEqual((res.returncode, "tên repo" in json.loads(res.stdout)["error"]), (3, True), res.stdout)

    def test_simulators_named_without_the_final_s_belong_to_the_project(self):
        env = self.maestro_env()
        self.git("remote", "add", "origin", "git@github.com:acme/microservices.git")
        kind, ios = "com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro", "com.apple.CoreSimulator.SimRuntime.iOS-27-2"
        for name in ("Microservice-1", "microservices-web-1", "service-1"):
            self.xcrun(env, "create", name, kind, ios)
        first, second = self.lend(env), self.lend(env)
        self.assertEqual([loan[1]["device"] for loan in (first, second)], ["UDID-Microservice-1", "UDID-Microservice-2"])
        self.assertEqual(len(self.simulators()), 4)  # the missing one takes the name the others have

    def test_a_loan_forgets_which_build_the_simulator_held(self):
        env = self.maestro_env()
        record = os.path.join(self.out.name, "af-device-%s.installed" % self.pool(env, 1)[0])
        with open(record, "w") as fh:
            fh.write("mobile abc")
        self.assertEqual(tool("agentflow-e2e", "lend", "--", "true", cwd=self.repo, env=env).returncode, 0)
        self.assertFalse(os.path.exists(record))  # the script may have installed another one over it

    def test_lend_without_a_command_needs_a_pipe(self):
        res = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bin", "agentflow-e2e"), "lend"], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, cwd=self.repo, env=dict(os.environ, **self.maestro_env()))
        self.assertEqual(res.returncode, 3)
        self.assertIn("lend --", json.loads(res.stdout)["error"])

    def test_a_screen_size_has_its_own_simulator_and_two_sizes_are_kept(self):
        env = self.maestro_env()
        self.pool(env, 5)
        res = tool("agentflow-e2e", "run", "--issue", "42", "--dir", os.path.join(self.repo, "mobile"), "--name", "mobile",
                   "--model", "iPhone SE (3rd generation)", ".maestro/pay.yaml", cwd=self.repo, env=env)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.wait(env, "--issue", "42", "--max", "30")[0], 0)
        self.assertEqual({c["device"] for c in self.calls()}, {"UDID-shop-iPhone-SE-3rd-generation"})
        for model, device in (("iPhone 18 Pro", "UDID-shop-1"), ("iphone 13 mini", "UDID-shop-iPhone-13-mini"),
                              ("iPhone SE (3rd generation)", "UDID-shop-iPhone-SE-3rd-generation"),
                              ("iPhone 18 Pro Max", "UDID-shop-iPhone-18-Pro-Max")):
            res = tool("agentflow-e2e", "lend", "--model", model, "--", "sh", "-c", "echo $AF_DEVICE", cwd=self.repo, env=env)
            self.assertEqual(res.stdout.strip(), device)
        self.assertEqual(sorted(self.simulators())[5:], ["shop-iPhone-13-mini", "shop-iPhone-18-Pro-Max"])
        self.assertEqual(sorted(self.simulators())[:5], ["shop-%d" % k for k in range(1, 6)])  # lanes never give way
        res = tool("agentflow-e2e", "lend", "--model", "iPhone 99", "--", "true", cwd=self.repo, env=env)
        self.assertEqual((res.returncode, "iPhone 99" in json.loads(res.stdout)["error"]), (3, True))

    def test_lanes_need_an_install_command_that_knows_its_device(self):
        self.write("agentflow.yaml", E2E_CONFIG.replace('install: "flutter build apk"', 'install: "flutter build apk"\n    e2e_lanes: 2'))
        res = tool("agentflow-e2e", "run", "--issue", "42", "--dir", os.path.join(self.repo, "mobile"), "--name", "mobile", "--install",
                   ".maestro/pay.yaml", cwd=self.repo, env=self.maestro_env())
        self.assertEqual(res.returncode, 3)
        self.assertIn("$AF_DEVICE", json.loads(res.stdout)["error"])

    def fake_board(self, *answers):
        """agentflow-board checks answering each call with the next JSON line (the last one repeats)."""
        script = os.path.join(self.out.name, "board")
        state = os.path.join(self.out.name, "board.n")
        with open(script, "w") as fh:
            fh.write("#!/usr/bin/env python3\nimport json, os, sys\nanswers = %r\nn = int(open(%r).read()) if os.path.exists(%r) else 0\n"
                     "open(%r, 'w').write(str(n + 1))\nopen(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                     "print(json.dumps(answers[min(n, len(answers) - 1)]))\n" % (list(answers), state, state, state, script + ".args"))
        self.write("agentflow.yaml", E2E_CONFIG + "staging:\n  branch: staging\n")
        self.git("commit", "-q", "-am", "staging key")
        self.git("remote", "add", "origin", "https://github.com/acme/shop.git")
        return dict(self.maestro_env(), AGENTFLOW_E2E_BOARD=script)

    def test_after_deploy_waits_for_the_pipeline_then_runs(self):
        env = self.fake_board({"state": "pending", "contains": True}, {"state": "success", "contains": True, "failed": []})
        res = tool("agentflow-e2e", "run", "--issue", "42", "--dir", os.path.join(self.repo, "web"), "--name", "web",
                   "--after-deploy", "abc123", "--deploy-at", "2026-12-12T10:00:00Z", ".maestro/settings.yaml", cwd=self.repo, env=env)
        self.assertEqual(json.loads(res.stdout)["after_deploy"], "abc123")
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        run = out["runs"][0]
        self.assertEqual((code, run["deploy"], run["done"], run["head"]), (0, "success", 1, self.rev()))
        with open(env["AGENTFLOW_E2E_BOARD"] + ".args") as fh:
            self.assertIn("checks acme/shop --branch staging --contains abc123 --since 2026-12-12T10:00:00Z", fh.read())

    def test_a_red_pipeline_runs_no_flow(self):
        env = self.fake_board({"state": "failure", "contains": True, "failed": [{"name": "deploy-web"}]})
        tool("agentflow-e2e", "run", "--issue", "42", "--dir", os.path.join(self.repo, "web"), "--name", "web",
             "--after-deploy", "abc123", ".maestro/settings.yaml", cwd=self.repo, env=env)
        code, out = self.wait(env, "--issue", "42", "--max", "30")
        run = out["runs"][0]
        self.assertEqual((code, run["deploy"], run["done"], run["failed"][0]["flow"]), (1, "failure", 0, "deploy"))
        self.assertIn("deploy-web", run["failed"][0]["step"])
        self.assertEqual(self.calls(), [])

    def test_stop_frees_the_device(self):
        self.write("mobile/.maestro/slow.yaml", "appId: x\n---\n- launchApp\n")
        env = self.start(42, "mobile", ".maestro/slow.yaml", ".maestro/settings.yaml")
        res = tool("agentflow-e2e", "stop", "--issue", "42", cwd=self.repo, env=env)
        self.assertEqual(json.loads(res.stdout)["stopped"], ["mobile"])
        code, out = self.wait(env, "--issue", "42", "--max", "5")
        self.assertEqual((code, out["done"], out["runs"][0]["stopped"]), (1, True, True))
        env = self.start(43, "mobile", ".maestro/settings.yaml")
        self.assertEqual(self.wait(env, "--issue", "43", "--max", "30")[0], 0)  # the lock went with the stopped runner

    def test_wait_log_until_exit_line(self):
        log = os.path.join(self.out.name, "build.log")
        with open(log, "w") as fh:
            fh.write("building\n")
        code, out = self.wait(self.env, "--log", log, "--max", "0.1")
        self.assertEqual((code, out["done"]), (2, False))
        with open(log, "a") as fh:
            fh.write("error: x\nexit 1\n")
        code, out = self.wait(self.env, "--log", log, "--max", "5")
        self.assertEqual((code, out["exit"]), (1, 1))
        self.assertIn("error: x", out["tail"])


DRIVE_MAESTRO = """#!/usr/bin/env python3
# `maestro --device D test … FLOW` (a flow named *bad* fails) and `maestro --device D hierarchy`.
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_DRIVE_LOG"], "a") as fh:
    fh.write(json.dumps({"maestro": args, "password": os.environ.get("MAESTRO_PASSWORD")}) + "\\n")
if "hierarchy" in args:
    print("Running on device")
    print(json.dumps({"attributes": {}, "children": [
        {"attributes": {"resource-id": "pay_submit", "text": "Thanh toán", "bounds": "[0,900][390,960]", "clickable": "true"}, "children": []},
        {"attributes": {"resource-id": "", "text": "", "bounds": "[0,0][390,844]"}, "children": [
            {"attributes": {"accessibilityText": "Đóng", "bounds": "[340,50][380,90]", "enabled": "false"}, "children": []}]}]}))
    sys.exit(0)
flow = args[-1]
if "bad" in flow:
    print('Assert that id: pay_done is visible... FAILED')
    sys.exit(1)
print("[Passed] " + flow)
"""
DRIVE_XCRUN = """#!/usr/bin/env python3
# `xcrun simctl`: two booted simulators; screenshot writes a file; recordVideo writes one when interrupted.
import json, os, signal, sys, time
args = sys.argv[2:]
if args[0] == "list":
    print(json.dumps({"devices": {"com.apple.CoreSimulator.SimRuntime.iOS-27-2": [
        {"udid": "SIM-1", "name": "iPhone 18", "state": "Booted"}, {"udid": "SIM-2", "name": "agentflow-2", "state": "Booted"}]}}))
elif args[0] == "io" and args[2] == "screenshot":
    open(args[3], "wb").write(b"png")
elif args[0] == "io" and args[2] == "recordVideo":
    def done(*_):
        open(args[-1], "wb").write(b"mp4")
        sys.exit(0)
    signal.signal(signal.SIGINT, done)
    time.sleep(60)
"""
DRIVE_FFMPEG = """#!/usr/bin/env python3
# ffmpeg as video_report calls it: freezedetect lines on stderr, or one sheet per `-frames:v`.
import sys
args = sys.argv[1:]
if "null" in args:
    sys.stderr.write("  Duration: 00:00:02.60, start: 0.000000\\n[freezedetect @ 0x1] lavfi.freezedetect.freeze_start: 0\\n"
                     "[freezedetect @ 0x1] lavfi.freezedetect.freeze_duration: 1\\n[freezedetect @ 0x1] lavfi.freezedetect.freeze_end: 1\\n"
                     "[freezedetect @ 0x1] lavfi.freezedetect.freeze_start: 1.4\\n")
else:
    open(args[-1] % 1, "wb").write(b"png")
"""


class Drive(RepoCase):
    """agentflow-e2e drive: an expert of the audit holds one device, runs a flow on it, looks and records."""

    write = Style.write

    def setUp(self):
        super().setUp()
        self.out = tempfile.TemporaryDirectory()
        self.addCleanup(self.out.cleanup)
        fake = os.path.join(self.out.name, "bin")
        os.makedirs(fake)
        for name, text in (("maestro", DRIVE_MAESTRO), ("xcrun", DRIVE_XCRUN), ("ffmpeg", DRIVE_FFMPEG)):
            with open(os.path.join(fake, name), "w", encoding="utf-8") as fh:
                fh.write(text)
            os.chmod(os.path.join(fake, name), 0o755)
        self.log = os.path.join(self.out.name, "calls.log")
        self.env = {"AGENTFLOW_E2E_TMP": self.out.name, "PATH": fake + ":/usr/bin:/bin", "FAKE_DRIVE_LOG": self.log}
        self.write("agentflow.yaml", E2E_CONFIG)
        self.write("mobile/.maestro/_audit/pay.yaml", "appId: x\n---\n- tapOn:\n    id: pay_submit\n")
        self.write("mobile/.maestro/_audit/bad.yaml", "appId: x\n---\n- assertVisible:\n    id: pay_done\n")
        self.write("secret/mobile.env", "E2E_MEMBER_EMAIL=m@x\nMAESTRO_PASSWORD=hunter2\n")
        self.addCleanup(self.drive, "--name", "frontend", "--close")

    def drive(self, *args, code=0):
        res = tool("agentflow-e2e", "drive", "--issue", "0", *args, cwd=self.repo, env=self.env)
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        return json.loads(res.stdout)

    def calls(self):
        with open(self.log, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]

    def test_a_flow_needs_the_device_held_first(self):
        out = self.drive("--name", "frontend", "--dir", "mobile", ".maestro/_audit/pay.yaml", code=3)
        self.assertIn("--open", out["error"])
        self.write("web/.maestro/home.yaml", "url: x\n---\n- launchApp\n")
        self.assertIn("Chrome", self.drive("--name", "design", "--dir", "web", "--open", code=3)["error"])  # a web surface has no device

    def test_open_holds_the_device_against_runs_and_other_sessions(self):
        held = self.drive("--name", "frontend", "--dir", "mobile", "--open")
        self.assertEqual((held["device"], held["platform"], held["minutes"]), ("SIM-1", "ios", 15))
        with open(os.path.join(self.out.name, "af-device-SIM-1.lock"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "#0 drive frontend")
        again = self.drive("--name", "frontend", "--dir", "mobile", "--open")
        self.assertEqual((again["device"], again["held"]), ("SIM-1", "đang giữ từ trước"))
        busy = self.drive("--name", "design", "--dir", "mobile", "--open", code=4)
        self.assertEqual(busy["busy"], "#0 drive frontend")
        other = self.drive("--name", "design", "--dir", "mobile", "--device", "SIM-2", "--open")  # another device is free
        self.assertEqual(other["device"], "SIM-2")
        self.drive("--name", "design", "--close")
        self.assertEqual(self.drive("--name", "frontend", "--close")["closed"], "frontend")
        deadline = time.time() + 5
        while time.time() < deadline:  # the holder ends within a second of its state going away
            res = tool("agentflow-e2e", "drive", "--issue", "0", "--name", "design", "--dir", "mobile", "--open", cwd=self.repo, env=self.env)
            if res.returncode == 0:
                break
            time.sleep(0.3)
        self.assertEqual(json.loads(res.stdout)["device"], "SIM-1")
        self.drive("--name", "design", "--close")

    def test_run_a_flow_then_look_at_the_screen(self):
        self.drive("--name", "frontend", "--dir", "mobile", "--open")
        proof = os.path.join(self.out.name, "evidence")
        out = self.drive("--name", "frontend", "--dir", "mobile", "--out", proof, "--env-file", "secret/mobile.env", "--shot",
                         "audit-pay-member-default", "--tree", ".maestro/_audit/pay.yaml")
        self.assertEqual((out["flow"]["exit"], out["shot"]), (0, os.path.join(os.path.realpath(proof), "audit-pay-member-default.png")))
        self.assertEqual(out["tree"]["elements"], [
            {"id": "pay_submit", "text": "Thanh toán", "bounds": "[0,900][390,960]", "clickable": True},
            {"label": "Đóng", "bounds": "[340,50][380,90]", "disabled": True}])
        test = next(c for c in self.calls() if "test" in c["maestro"])
        self.assertEqual(test["maestro"][:3], ["--device", "SIM-1", "test"])
        self.assertIn("E2E_MEMBER_EMAIL=m@x", test["maestro"])
        self.assertEqual(test["password"], "hunter2")  # a MAESTRO_* value goes by the environment, not by -e
        self.assertNotIn("hunter2", json.dumps(test["maestro"]) + json.dumps(out))
        failed = self.drive("--name", "frontend", "--dir", "mobile", ".maestro/_audit/bad.yaml", code=1)
        self.assertIn("pay_done is visible... FAILED", failed["flow"]["failed"])
        self.assertEqual(self.drive("--name", "frontend", "--dir", "mobile", "nope.yaml", code=3)["missing"], ["nope.yaml"])

    def test_record_gives_the_video_its_frames_and_where_it_moves(self):
        self.drive("--name", "frontend", "--dir", "mobile", "--open")
        proof = os.path.realpath(os.path.join(self.out.name, "evidence"))
        out = self.drive("--name", "frontend", "--dir", "mobile", "--out", proof, "--record", "audit-pay-open", ".maestro/_audit/pay.yaml")
        self.assertEqual(out["video"], os.path.join(proof, "audit-pay-open.mp4"))
        self.assertEqual(out["sheets"], [os.path.join(proof, "audit-pay-open-sheet-1.png")])
        self.assertEqual([out["seconds"], out["step_ms"], out["cols"]], [2.6, 100, 8])
        self.assertEqual(out["moves"], [{"at": 1.0, "ms": 400}])  # still, 400 ms of movement, still to the end
        self.assertIn("thêm flow", self.drive("--name", "frontend", "--dir", "mobile", "--record", "x", code=3)["error"])

    def test_without_ffmpeg_the_video_is_all_there_is(self):
        os.remove(os.path.join(self.out.name, "bin", "ffmpeg"))
        self.drive("--name", "frontend", "--dir", "mobile", "--open")
        out = self.drive("--name", "frontend", "--dir", "mobile", "--record", "clip", ".maestro/_audit/pay.yaml")
        self.assertTrue(out["video"].endswith("clip.mp4"))
        self.assertIn("thiếu ffmpeg", out["frames"])
        self.assertNotIn("sheets", out)


MCP_MAESTRO = """#!/usr/bin/env python3
# `maestro mcp --no-viewer`: an MCP server over stdio. Every start is one line in $FAKE_MCP_STARTS.
import json, os, sys
assert sys.argv[1:] == ["mcp", "--no-viewer"], sys.argv
with open(os.environ["FAKE_MCP_STARTS"], "a") as fh:
    fh.write("start\\n")
print("Maestro MCP starting", flush=True)  # not JSON: the launcher skips it
for line in sys.stdin:
    msg = json.loads(line)
    method, ident = msg.get("method"), msg.get("id")
    if method == "initialize":
        result = {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {"listChanged": True}},
                  "serverInfo": {"name": "maestro", "version": "1.0.0"}, "instructions": "long text for every session"}
    elif method == "tools/list":
        result = {"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in ("list_devices", "run", "inspect_screen", "run_on_cloud",
                                                                                   "open_maestro_viewer", "take_screenshot", "cheat_sheet")]}
    elif method == "tools/call":
        if msg["params"]["name"] == "run" and msg["params"]["arguments"].get("yaml") == "die":
            sys.exit(1)
        result = {"content": [{"type": "text", "text": "ran %s on %s" % (msg["params"]["name"], msg["params"]["arguments"].get("device_id"))}]}
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": ident, "result": result}), flush=True)
"""


class MaestroMcp(unittest.TestCase):
    """scripts/maestro-mcp.py: Maestro's MCP server, started at the first tool call, local tools only."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.fake)
        self.starts = os.path.join(self.tmp.name, "starts")
        self.env = {"AGENTFLOW_E2E_TMP": self.tmp.name, "FAKE_MCP_STARTS": self.starts, "HOME": self.tmp.name,
                    "PATH": self.fake + ":/usr/bin:/bin"}

    def install(self):
        with open(os.path.join(self.fake, "maestro"), "w", encoding="utf-8") as fh:
            fh.write(MCP_MAESTRO)
        os.chmod(os.path.join(self.fake, "maestro"), 0o755)

    def started(self):
        if not os.path.exists(self.starts):
            return 0
        with open(self.starts, encoding="utf-8") as fh:
            return len(fh.read().split())

    def session(self, *calls):
        """One Claude Code session: the handshake, the tool list, then `calls` → the answers by id."""
        messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                     "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        for n, (name, arguments) in enumerate(calls):
            messages.append({"jsonrpc": "2.0", "id": 10 + n, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        proc = subprocess.Popen([sys.executable, "-I", os.path.join(ROOT, "scripts", "maestro-mcp.py")], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.stderr.close)
        answers = {}
        wanted = {m["id"] for m in messages if "id" in m}
        for message in messages:
            proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()
        while wanted - set(answers):  # stdin stays open while calls are out, as a client's does
            line = proc.stdout.readline()
            if not line:
                break
            answer = json.loads(line)
            answers[answer["id"]] = answer
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=20), 0, proc.stderr.read())
        self.assertEqual(set(answers), wanted)
        return answers

    def test_without_maestro_the_server_has_no_tools(self):
        out = self.session(("inspect_screen", {"device_id": "SIM-1"}))
        self.assertEqual(out[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(out[2]["result"], {"tools": []})
        self.assertIn("thiếu Maestro CLI", out[10]["error"]["message"])

    def test_maestro_starts_at_the_first_call_and_only_local_tools_pass(self):
        self.install()
        first = self.session()
        names = [t["name"] for t in first[2]["result"]["tools"]]
        self.assertEqual(names, ["list_devices", "run", "inspect_screen", "take_screenshot", "cheat_sheet"])  # no cloud upload, no viewer
        self.assertEqual(first[1]["result"]["serverInfo"]["name"], "maestro")
        self.assertNotIn("instructions", first[1]["result"])  # nothing for the context of every session
        self.assertEqual(self.started(), 1)  # the one time this machine asks Maestro what it offers
        again = self.session()
        self.assertEqual((again[1], again[2]), (first[1], first[2]))
        self.assertEqual(self.started(), 1)  # a session that calls no tool starts no JVM
        out = self.session(("inspect_screen", {"device_id": "SIM-1"}), ("run_on_cloud", {"app_file": "a.apk", "flows": "f"}),
                           ("take_screenshot", {"device_id": "SIM-1"}))
        self.assertEqual(out[10]["result"]["content"][0]["text"], "ran inspect_screen on SIM-1")
        self.assertIn("không mở cho agent", out[11]["error"]["message"])
        self.assertEqual(out[12]["result"]["content"][0]["text"], "ran take_screenshot on SIM-1")
        self.assertEqual(self.started(), 2)

    def test_a_new_maestro_binary_is_asked_again(self):
        self.install()
        self.session()
        with open(os.path.join(self.fake, "maestro"), "a", encoding="utf-8") as fh:
            fh.write("# upgraded\n")
        self.session()
        self.assertEqual(self.started(), 2)

    def test_a_call_maestro_died_on_is_answered(self):
        self.install()
        self.session()
        out = self.session(("run", {"device_id": "SIM-1", "yaml": "die"}))
        self.assertIn("đã thoát", out[10]["error"]["message"])


AUDIT_CONFIG = """schema: 5
labels:
  platform: {web: "platform:web", mobile: "platform:mobile"}
surfaces:
  web:
    path: "web/"
    platform: "web"
    e2e_dir: ".maestro"
forbidden: ["web/src/secret/**"]
"""
SAME = "".join("  const step%d = total * %d + offset;\n" % (i, i) for i in range(10))
AUDIT_FILES = {
    "agentflow.yaml": AUDIT_CONFIG,
    "web/src/features/cart/cart.ts": "import { pay } from '../pay/pay'\n// TODO: tách giỏ hàng\nexport function cart() { return pay() }\n",
    "web/src/features/pay/pay.ts": "import { cart } from '../cart/cart'\nexport function pay() {\n  try { return cart() } catch (e) {}\n  console.log('paid')\n}\n",
    "web/src/features/cart/format.ts": "export function a(total, offset) {\n" + SAME + "}\n",
    "web/src/features/pay/format.ts": "export function b(total, offset) {\n" + SAME + "}\n",
    "web/src/domain/order.ts": "import { api } from '../data/api'\nexport const order = api\n",
    "web/src/data/api.ts": "export const api = 'https://staging.example.com/v1'\n",
    "web/src/features/cart/view.tsx": "export const V = () => <button data-testid=\"cart_checkout\" />\n",
    "web/src/auth/login.tsx": "export const L = () => <form><input data-testid=\"login_email\" /><input data-testid=\"login_password\" /></form>\n",
    "web/src/secret/keys.ts": "".join("export const k%d = %d\n" % (i, i) for i in range(400)),
    "web/.maestro/shared/login.yaml": "url: ${STAGING_URL}\n---\n- tapOn:\n    id: login_email\n- inputText: ${EMAIL}\n- tapOn:\n    id: login_password\n- inputText: hunter2\n",
    "web/.maestro/checkout.yaml": "url: ${STAGING_URL}\nname: Checkout\ntags: [smoke, pay]\n---\n- runFlow: shared/login.yaml\n- tapOn:\n    id: cart_checkout\n- assertVisible:\n    id: pay_done\n",
    "web/.maestro/profile.yaml": "url: ${STAGING_URL}\n---\n- tapOn: \"Profile\"\n- tapOn:\n    point: \"50%,50%\"\n    optional: true\n",
    "web/.maestro/config.yaml": "flows:\n  - \"*.yaml\"\n",
}
FE_FINDINGS = """# audit frontend · o/r @abc1234 · 2026-11-24
Phạm vi: web · Đã chạy: 2 flow · Không chạy được: mobile (không có thiết bị)

## F1. Báo lỗi khi bấm thanh toán lúc mất mạng
- fp: frontend/checkout/offline-no-feedback
- check: FE3
- type: Bug
- sev: cao
- effort: S
- platform: web
- verify: tái hiện
- evidence: audit-checkout-offline.png (state: bấm Thanh toán, mất mạng)

### Các bước tái hiện
1. Đăng nhập, thêm hàng, tắt mạng, bấm Thanh toán
### Phương án
- A: Bắt lỗi mạng ở `pay()` rồi hiện banner thử lại — lợi: sửa đúng gốc · giá: 1 file · effort S
### Khuyến nghị
A — lỗi bị nuốt ở đúng một chỗ
### Tiêu chí nghiệm thu
- [ ] Khi mất mạng và bấm Thanh toán, thì người dùng thấy thông báo thử lại trong 1 giây

## F2. Phủ automation cho luồng hồ sơ
- fp: frontend/profile/no-flow
- check: FE11
- type: Task
- sev: thấp
- effort: M
- verify: code
- evidence: web/.maestro/profile.yaml:3 — no_assert, optional, point

### Phương án
- A: Viết lại flow hồ sơ bằng id và assert — lợi: bắt được lỗi lưu · giá: gắn id ở màn hồ sơ · effort M
- B: Chỉ thêm assert vào flow đang có — lợi: nhanh · rủi ro: vẫn chọn bằng toạ độ · effort S
### Khuyến nghị
A — flow chọn bằng toạ độ gãy mỗi lần đổi bố cục
### Tiêu chí nghiệm thu
- [ ] Flow hồ sơ assert tên người dùng sau khi lưu

## F3. Báo lỗi khi bấm thanh toán lúc mất mạng (lặp)
- fp: frontend/checkout/offline-no-feedback
- check: FE3
- type: Bug
- sev: vừa
- effort: S
- verify: tái hiện
- evidence: audit-checkout-offline-2.png — lần chạy thứ hai

### Phương án
- A: như F1
### Khuyến nghị
A — như F1
### Tiêu chí nghiệm thu
- [ ] như F1

## Ngoài danh sách
- 4 mục thấp về khoảng cách chữ
"""
BE_FINDINGS = """# audit backend · o/r @abc1234 · 2026-11-24

## F1. Cắt vòng phụ thuộc giữa giỏ hàng và thanh toán
- fp: backend/features-cart-pay/cycle
- check: BE13
- type: Task
- sev: vừa
- effort: M
- verify: code
- evidence: web/src/features/cart/cart.ts:1 — scan cycles: cart ↔ pay
- regressed: #12

### Phương án
- A: Tách phần dùng chung sang module `order` — lợi: hết vòng · giá: 4 file · effort M
- B: Đảo chiều import bằng callback — lợi: 1 file · rủi ro: khó đọc · effort S
### Khuyến nghị
A — vòng nằm ở hotspot, callback chỉ giấu phụ thuộc
### Tiêu chí nghiệm thu
- [ ] `agentflow-audit scan web` không còn cycle cart ↔ pay

## F2. Mục viết sai
- fp: Backend/Bad Line 12
- type: Chore
- sev: urgent
- effort: XL
- platform: desktop
- evidence: x

không có tiêu chí
"""


class Audit(RepoCase):
    """agentflow-audit: the numbers that tell the auditor where to read, and the findings file the campaign files."""

    git = Style.git
    write = Style.write

    def setUp(self):
        super().setUp()
        for rel, text in AUDIT_FILES.items():
            self.write(rel, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        for n in range(3):  # cart and pay always change together, from two folders
            for rel in ("web/src/features/cart/cart.ts", "web/src/features/pay/pay.ts"):
                with open(os.path.join(self.repo, rel), "a", encoding="utf-8") as fh:
                    fh.write("// change %d\n" % n)
            self.git("commit", "-q", "-am", "change %d" % n)

    def audit(self, *args, code=0):
        res = tool("agentflow-audit", *args, cwd=self.repo)
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        return res.stdout

    def test_scan_points_at_cycles_upward_imports_duplicates_and_hotspots(self):
        out = json.loads(self.audit("scan", "--top", "5"))
        self.assertEqual(out["paths"], ["web"])
        self.assertEqual([c["modules"] for c in out["cycles"]], [["web/src/features/cart", "web/src/features/pay"]])
        self.assertEqual(out["cycles"][0]["edges"][0]["at"], "web/src/features/cart/cart.ts:1")
        self.assertEqual(out["upward"]["examples"], [{"rule": "domain→data", "at": "web/src/domain/order.ts:1", "to": "web/src/data/api.ts"}])
        self.assertEqual(out["duplicates"]["blocks"], 1)
        self.assertEqual(out["duplicates"]["top"][0]["lines"], 10)
        self.assertEqual({h["path"] for h in out["hotspots"]}, {"web/src/features/cart/cart.ts", "web/src/features/pay/pay.ts"})
        self.assertEqual(out["coupling"], [{"a": "web/src/features/cart/cart.ts", "b": "web/src/features/pay/pay.ts", "together": 4, "ratio": 1.0}])
        self.assertEqual(out["smells"]["empty_catch"]["at"], ["web/src/features/pay/pay.ts:3"])
        self.assertEqual(out["smells"]["debug_print"]["count"], 1)
        self.assertEqual(out["smells"]["hardcoded_env_url"]["at"], ["web/src/data/api.ts:1"])
        self.assertEqual(out["markers"]["count"], 1)
        self.assertNotIn("web/src/secret/keys.ts", json.dumps(out))  # forbidden: never opened, never listed

    def test_scan_of_one_folder(self):
        out = json.loads(self.audit("scan", "web/src/domain", "web/src/data"))
        self.assertEqual(out["cycles"], [])
        self.assertEqual(out["upward"]["count"], 1)
        self.assertEqual(sorted(out["size"]), ["ts"])

    def test_flows_lint_and_stale_ids(self):
        out = json.loads(self.audit("flows"))
        web = out["surfaces"][0]
        self.assertEqual((web["surface"], web["dir"], web["flows"], web["subflows"]), ("web", "web/.maestro", 2, 1))
        self.assertEqual(web["tags"], {"smoke": 1, "pay": 1})
        self.assertEqual([s["id"] for s in web["stale_ids"]], ["pay_done"])
        self.assertEqual(web["issues"]["no_assert"], ["web/.maestro/profile.yaml"])
        self.assertEqual(web["issues"]["credential_literal"], ["web/.maestro/shared/login.yaml"])
        self.assertEqual(web["issues"]["relogin"], ["web/.maestro/shared/login.yaml"])  # types the account whatever session is open
        by_file = {f["file"]: f for f in out["flows"]}
        self.assertEqual(sorted(by_file["web/.maestro/profile.yaml"]["issues"]), ["no_assert", "no_tags", "optional", "point", "text_selectors"])
        self.assertEqual(by_file["web/.maestro/checkout.yaml"]["issues"], [])
        self.assertNotIn("web/.maestro/config.yaml", by_file)  # workspace config, not a flow

    def test_ids_built_at_run_time_labels_and_vacuous_asserts(self):
        self.write("web/src/features/cart/list.tsx", "export const R = (i) => <li data-testid={`cart-row-${i}`} />\n")
        self.write("web/src/ui/stepper.tsx", "export const S = ({ id }) => <button data-testid={`${id}-increase`} />\n")
        self.write("web/.maestro/cart.yaml", "url: ${STAGING_URL}\ntags: [cart]\n---\n- tapOn:\n    id: cart-row-0\n"
                   "- tapOn: {id: cart-qty-increase}\n- assertNotVisible:\n    id: cart-legacy-banner\n- extendedWaitUntil:\n"
                   "    notVisible:\n      id: cart_checkout\n    timeout: 5000\n- assertVisible:\n    id: \"Remove item 2\"\n"
                   "- assertVisible:\n    id: cart-gone-for-good\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "cart flow")
        web = json.loads(self.audit("flows"))["surfaces"][0]
        self.assertEqual([s["id"] for s in web["stale_ids"]], ["cart-gone-for-good", "pay_done"])
        self.assertEqual(web["vacuous_ids"], [{"id": "cart-legacy-banner", "flows": ["web/.maestro/cart.yaml"]}])
        cart = next(f for f in json.loads(self.audit("flows"))["flows"] if f["file"] == "web/.maestro/cart.yaml")
        self.assertNotIn("text_selectors", cart["issues"])  # one label among five ids

    def test_flows_without_surfaces_find_specs_by_folder_name(self):
        self.write("agentflow.yaml", "schema: 5\n")
        self.write("e2e/home.spec.ts", "import { test, expect } from '@playwright/test'\ntest.only('home', async ({ page }) => {\n"
                                       "  await page.waitForTimeout(3000)\n  await page.locator('xpath=//div[2]').click()\n})\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "specs")
        out = json.loads(self.audit("flows"))
        spec = next(s for s in out["specs"] if s["file"] == "e2e/home.spec.ts")
        self.assertEqual(spec["framework"], "playwright")
        self.assertEqual(sorted(spec["issues"]), ["hard_wait", "no_assert", "only", "xpath_or_nth"])

    def test_findings_merge_rank_and_report_errors(self):
        self.write("out/frontend.md", FE_FINDINGS)
        self.write("out/backend.md", BE_FINDINGS)
        out = json.loads(self.audit("findings", "out/frontend.md", "out/backend.md", code=1))
        self.assertEqual([f["id"] for f in out["findings"]], ["frontend:F1", "backend:F1", "frontend:F2"])
        self.assertEqual(out["findings"][0]["also"], ["frontend:F3"])  # same fp twice: the higher sev stays
        self.assertEqual(out["findings"][0]["platform"], ["web"])
        self.assertEqual(out["findings"][1]["regressed"], "#12")
        self.assertEqual(out["by_sev"], {"cao": 1, "vừa": 1, "thấp": 1})
        self.assertEqual(out["by_verify"], {"tái hiện": 1, "code": 2})
        self.assertNotIn("body", out["findings"][0])
        [error] = out["errors"]
        self.assertEqual(error["id"], "backend:F2")
        for part in ("type phải", "sev phải", "effort phải", "fp `Backend/Bad Line 12`", "platform desktop", "thiếu tiêu chí",
                     "thiếu `- check:`", "thiếu `- verify:`", "### Phương án", "### Khuyến nghị"):
            self.assertIn(part, error["error"])

    def test_findings_body_is_the_ticket_only(self):
        self.write("out/frontend.md", FE_FINDINGS)
        body = self.audit("findings", "out/frontend.md", "--body", "frontend:F2")
        self.assertTrue(body.startswith("### Phương án"))
        self.assertNotIn("Ngoài danh sách", body)
        self.assertNotIn("- fp:", body)
        self.assertEqual(json.loads(self.audit("findings", "out/frontend.md", "--body", "frontend:F9", code=3))["error"][:9], "không có ")

    def test_findings_need_the_lens_line(self):
        self.write("out/x.md", FE_FINDINGS.split("\n", 1)[1])
        out = json.loads(self.audit("findings", "out/x.md", code=1))
        self.assertIn("thiếu dòng đầu", out["errors"][0]["error"])

    def errors_of(self, text):
        self.write("out/frontend.md", text)
        out = json.loads(self.audit("findings", "out/frontend.md", code=1))
        return " | ".join("%s: %s" % (e.get("id"), e["error"]) for e in out["errors"])

    def test_a_finding_says_how_it_was_verified_and_its_evidence_exists(self):
        guess = FE_FINDINGS.replace("- verify: tái hiện\n- evidence: audit-checkout-offline.png", "- verify: suy luận\n- evidence: có vẻ thiếu")
        self.assertIn("frontend:F1: mục cao không dựa trên suy luận", self.errors_of(guess))
        self.assertIn("frontend:F1: verify tái hiện cần file trong EVIDENCE",
                      self.errors_of(FE_FINDINGS.replace("audit-checkout-offline.png (state", "màn thanh toán (state")))
        gone = FE_FINDINGS.replace("web/.maestro/profile.yaml:3", "web/.maestro/gone.yaml:3")
        self.assertIn("frontend:F2: không thấy `web/.maestro/gone.yaml`", self.errors_of(gone))
        self.assertIn("frontend:F2: `web/.maestro/profile.yaml:300` vượt số dòng",
                      self.errors_of(FE_FINDINGS.replace("profile.yaml:3", "profile.yaml:300")))
        self.assertIn("frontend:F2: verify code cần `path:line`", self.errors_of(FE_FINDINGS.replace("profile.yaml:3 —", "profile.yaml —")))
        self.assertIn("frontend:F2: verify phải là", self.errors_of(FE_FINDINGS.replace("- verify: code", "- verify: chắc chắn")))

    def test_evidence_of_a_run_is_a_file_of_its_evidence_folder(self):
        self.write("run/pay/findings/frontend.md", FE_FINDINGS)
        self.write("run/pay/evidence/audit-checkout-offline.png", "png")
        res = json.loads(self.audit("findings", "run/pay/findings/frontend.md", code=1))
        [error] = res["errors"]  # the first picture is there, the second one is not
        self.assertEqual((error["id"], "không thấy `audit-checkout-offline-2.png` trong EVIDENCE" in error["error"]), ("frontend:F3", True))

    def test_a_finding_lists_its_options_and_recommends_one(self):
        one = FE_FINDINGS.replace("- B: Chỉ thêm assert vào flow đang có — lợi: nhanh · rủi ro: vẫn chọn bằng toạ độ · effort S\n", "")
        self.assertIn("frontend:F2: body cần `### Phương án` với ≥ 2 dòng", self.errors_of(one))  # only a small Bug has one way
        other = FE_FINDINGS.replace("A — flow chọn bằng toạ độ", "C — flow chọn bằng toạ độ")
        self.assertIn("frontend:F2: `### Khuyến nghị` phải mở đầu bằng chữ của một phương án", self.errors_of(other))
        self.write("out/frontend.md", FE_FINDINGS)
        out = json.loads(self.audit("findings", "out/frontend.md"))
        task = next(f for f in out["findings"] if f["id"] == "frontend:F2")
        self.assertEqual(([o["key"] for o in task["options"]], task["recommend"]), (["A", "B"], "A"))
        self.assertTrue(task["recommend_why"].startswith("flow chọn bằng toạ độ"))

    def test_the_checklist_gives_every_criterion_its_result(self):
        codes = list(self.checks("frontend"))
        rows = {c: "| %s | ✓ | checkout.yaml pass 2/2 |" % c for c in codes}
        rows.update(FE3="| FE3 | ✗ | F1, F3 |", FE11="| FE11 | ✗ | frontend:F2 |", FE7="| FE7 | · | không có thiết bị |",
                    FE14="| FE14 | — | tính năng không gửi sự kiện |")
        table = "\n## Checklist\n| Mã | Kết quả | Bằng chứng |\n|---|---|---|\n%s\n"
        self.write("out/frontend.md", FE_FINDINGS + table % "\n".join(rows.values()))
        out = json.loads(self.audit("findings", "out/frontend.md"))
        self.assertEqual(out["checks"], {"frontend": "%d/%d ✗ FE3 FE11 ⋯ FE7" % (len(codes) - 4, len(codes) - 1)})
        self.assertEqual(out["checklists"]["frontend"][2], {"code": "FE3", "name": self.checks("frontend")["FE3"], "mark": "✗",
                                                           "note": "F1, F3", "cites": ["frontend:F1", "frontend:F3"]})
        broken = dict(rows, FE3="| FE3 | ✓ | ổn |", FE11="| FE11 | ✗ | lỗi |", FE2="| FE2 | ✓ | — |", FE5="| FE5 | ✗ | F2 |")
        del broken["FE9"]
        errors = self.errors_of(FE_FINDINGS + table % "\n".join(list(broken.values()) + ["| FE99 | ✓ | x |", "| FE1 | ? | x |"]))
        for part in ("FE11 ✗ phải dẫn mục", "FE2 ✓ cần bằng chứng", "FE5 ✗ dẫn F2: không phải mục `- check: FE5`", "thiếu dòng FE9",
                     "`FE99` không phải tiêu chí", "FE1 có hai dòng", "F1 khai check FE3 nhưng bảng ghi FE3 ✓"):
            self.assertIn(part, errors)

    def test_an_audit_run_needs_the_checklist(self):
        self.write("run/pay/findings/frontend.md", FE_FINDINGS.replace("audit-checkout-offline-2.png", "audit-checkout-offline.png"))
        self.write("run/pay/evidence/audit-checkout-offline.png", "png")
        self.write("run/pay/action.json", json.dumps({"kind": "audit"}))
        out = json.loads(self.audit("findings", "run/pay/findings/frontend.md", code=1))
        self.assertEqual([e["id"] for e in out["errors"]], ["checklist"])
        self.assertIn("thiếu `## Checklist`: mỗi tiêu chí FE1–FE14 một dòng", out["errors"][0]["error"])
        self.write("run/pay/action.json", json.dumps({"kind": "verify"}))  # a verify run re-tests fixes: no checklist
        self.write("run/pay/findings/frontend.md", "# audit frontend · o/r\nPhạm vi: xác minh #12\n")
        self.assertEqual(json.loads(self.audit("findings", "run/pay/findings/frontend.md"))["count"], 0)

    def checks(self, lens):
        with open(os.path.join(ROOT, "references", "audit-%s.md" % lens), encoding="utf-8") as fh:
            text = fh.read()
        prefix = {"frontend": "FE", "design": "PD", "backend": "BE"}[lens]
        return dict(re.findall(r"^\| *(%s\d+) *\| *\**(.+?)\** *\|" % prefix, text, re.M))


PD_FINDINGS = """# audit design · o/r @abc1234 · 2026-11-24

## F1. Góc nhìn thiết kế cho lỗi thanh toán mất mạng
- extends: frontend:F1
- evidence: audit-checkout-offline.png — banner lỗi đỏ chữ 11px, tương phản 2.8:1
- platform: web
- role: member

### Góc nhìn Product & Design
Banner lỗi dùng màu và cỡ chữ lệch token `danger`.

## F2. Thống nhất bo góc nút theo token radius
- fp: design/buttons/radius-mismatch
- check: PD8
- type: Improvement
- sev: thấp
- effort: S
- verify: tái hiện
- evidence: audit-home-default.png, audit-pay-default.png — 4px và 12px

### Phương án
- A: Đưa mọi nút chính về `radius.md` — lợi: một giá trị · giá: 6 màn · effort S
- B: Thêm token `radius.button` — lợi: tách khỏi card · giá: thêm một token · effort S
### Khuyến nghị
A — hệ thiết kế đã có `radius.md`, không cần token mới
### Tiêu chí nghiệm thu
- [ ] Mọi nút chính dùng `radius.md`

## F3. Trỏ vào mục không có
- extends: frontend:F9
- evidence: x

### Góc nhìn
không có đích
"""
BE_VIEW = """# audit backend · o/r @abc1234 · 2026-11-24

## F1. Nguyên nhân gốc lỗi thanh toán mất mạng
- extends: frontend:F2
- sev: cao
- prefer: B
- evidence: web/src/features/pay/pay.ts:3 — catch rỗng

### Góc nhìn SA & Backend
`pay()` nuốt lỗi mạng.
"""
MAP_FILES = {
    "agentflow.yaml": AUDIT_CONFIG.replace("forbidden:", "staging:\n  branch: staging\n  notes: \"Tài khoản ở secret/staging/, coach dùng E2E_COACH_EMAIL\"\nforbidden:"),
    "web/package.json": '{"dependencies": {"next": "15.0.0"}}\n',
    "web/src/app/(main)/page.tsx": "export default function P() { return null }\n",
    "web/src/app/(main)/orders/[orderId]/page.tsx": "export default function P() { return null }\n",
    "web/src/app/login/page.tsx": "export default function P() { return null }\n",
    "web/src/app/api/health/route.ts": "export async function GET() { return Response.json({ ok: true }) }\n",
    "web/src/features/admin/guard.ts": "export const canSee = (user) => user.role === 'admin' || isOwner(user)\n"
                                        "export enum UserRole { Admin = 'admin', Member = 'member' }\n"
                                        "export enum SlotRole { Warmup = 'warmup' }\n",
    "backend/src/routes/orders.router.ts": "router.get('/orders', requireAuth, list)\nrouter.post('/orders/:id/refund', refund)\n",
    "mobile/lib/routes.dart": "class R {\n  static const String home = '/';\n  static const String gym = '/gym/detail';\n}\n"
                              "final r = GoRouter(routes: [GoRoute(path: R.home, builder: (c, s) => const Home()),\n"
                              "  GoRoute(path: gym.substring(1), builder: (c, s) => const Gym())]);\n",
    "web/.maestro/admin.yaml": "url: ${STAGING_URL}\ntags: [admin]\n---\n- inputText: ${E2E_ADMIN_EMAIL}\n- assertVisible:\n    id: x\n",
}


PAY_FE = """# audit frontend · o/r @abc1234 · 2026-12-19
Phạm vi: payment

## F1. Báo lỗi khi bấm Thanh toán lúc mất mạng
- fp: frontend/checkout/offline
- check: FE3
- type: Bug
- sev: cao
- effort: S
- platform: web
- verify: tái hiện
- evidence: audit-checkout-offline.png

### Các bước tái hiện
1. Tắt mạng, bấm Thanh toán
### Phương án
- A: Bắt lỗi mạng ở lớp gọi API rồi hiện banner — lợi: một chỗ · effort S
- B: Kiểm mạng trước khi cho bấm — lợi: chặn sớm · rủi ro: mạng rớt giữa chừng vẫn lọt · effort S
### Khuyến nghị
A — lỗi bị nuốt ở lớp gọi API
### Tiêu chí nghiệm thu
- [ ] Khi mất mạng và bấm "Thanh toán", thì màn hiện "Mất kết nối, thử lại"
### Hành vi không đổi
- Thanh toán khi có mạng

## F2. Giữ giỏ hàng sau khi thanh toán lỗi
- fp: frontend/checkout/cart-lost
- check: FE4
- type: Bug
- sev: vừa
- effort: M
- platform: web
- verify: tái hiện
- evidence: audit-checkout-error.png

### Phương án
- A: Chỉ xoá giỏ khi server xác nhận đơn — lợi: đúng gốc · giá: đổi thứ tự gọi · effort M
- B: Lưu giỏ vào bộ nhớ máy rồi khôi phục — lợi: không đụng server · rủi ro: lệch giá · effort L
### Khuyến nghị
A — giỏ bị xoá trước khi biết kết quả thanh toán
### Tiêu chí nghiệm thu
- [ ] Khi thanh toán lỗi, thì giỏ hàng còn đủ món đã chọn
### Hành vi không đổi
- Giỏ hàng khi thanh toán thành công

## F3. Ghi flow thanh toán vào regression
- fp: frontend/checkout/flow
- check: FE11
- type: Task
- sev: thấp
- effort: S
- verify: tái hiện
- evidence: audit-checkout-pass.log — _audit/checkout.yaml pass

### Phương án
- A: Đưa flow thăm dò vào `e2e_dir` với tag `pay` — lợi: có regression · effort S
- B: Viết lại bằng test API — lợi: nhanh hơn · rủi ro: không thấy UI · effort M
### Khuyến nghị
A — flow đã pass, chỉ cần chuyển chỗ
### Tiêu chí nghiệm thu
- [ ] Khi chạy flow checkout trên staging, thì flow pass 3 lần
### Hành vi không đổi
- Flow khác
"""
PAY_PD = """# audit design · o/r @abc1234 · 2026-12-19

## F1. Tăng tương phản nút Thanh toán ở dark mode
- fp: design/checkout/contrast
- check: PD10
- type: Improvement
- sev: vừa
- effort: S
- platform: web
- verify: tái hiện
- evidence: audit-checkout-dark.png

### Phương án
- A: Dùng token `primary.onDark` cho nút — lợi: đạt 4.5:1 · effort S
- B: Thêm viền sáng quanh nút — lợi: giữ màu · rủi ro: lệch hệ thiết kế · effort S
### Khuyến nghị
A — token đã có, chỉ chưa dùng ở màn này
### Tiêu chí nghiệm thu
- [ ] Khi mở màn Thanh toán ở dark mode, thì nút "Thanh toán" có tương phản 4.5:1
### Hành vi không đổi
- Light mode

## F2. Thanh toán lỗi hiện mã kỹ thuật
- fp: design/checkout/error-copy
- check: PD11
- type: Bug
- sev: vừa
- effort: S
- platform: web
- verify: tái hiện
- evidence: audit-checkout-error.png

### Phương án
- A: Ánh xạ mã lỗi sang câu của l10n — lợi: một bảng · effort S
### Khuyến nghị
A — mã lỗi đang đi thẳng ra màn
### Tiêu chí nghiệm thu
- [ ] Khi thanh toán lỗi, thì màn hiện "Thanh toán chưa xong, thử lại"
### Hành vi không đổi
- Thông báo thành công
"""
PAY_TICKETS = """# tickets · payment · o/r @abc1234

## T1. Giữ việc của khách khi thanh toán lỗi hay mất mạng
- type: Bug

### Vấn đề và mục tiêu
Khách mất giỏ hàng và không biết vì sao khi thanh toán lỗi (audit-checkout-error.png). Mục tiêu: lỗi nào cũng nói rõ và giữ giỏ.
### Ngoài phạm vi
- Đổi cổng thanh toán

## T1.1. Báo lỗi khi bấm Thanh toán lúc mất mạng
- findings: frontend:F1

## T1.2. Báo lỗi dễ hiểu và giữ giỏ khi thanh toán lỗi
- findings: frontend:F2, design:F2

### Các bước tái hiện
1. Thanh toán bằng thẻ bị từ chối
### Tiêu chí nghiệm thu
- [ ] Khi thanh toán lỗi, thì giỏ hàng còn đủ món đã chọn
- [ ] Khi thanh toán lỗi, thì màn hiện "Thanh toán chưa xong, thử lại"
### Hành vi không đổi
- Thanh toán thành công

## T2. Tăng tương phản nút Thanh toán ở dark mode
- findings: design:F1

## Không lên ticket
"""


class AuditTickets(RepoCase):
    """tickets: the editor groups one feature's findings into parent + sub-issues; code checks the shape before filing."""

    write = Style.write

    def setUp(self):
        super().setUp()
        self.write("agentflow.yaml", AUDIT_CONFIG)
        self.write("f/findings/frontend.md", PAY_FE)
        self.write("f/findings/design.md", PAY_PD)

    def tickets(self, text, code=0, *args):
        self.write("f/tickets.md", text)
        res = tool("agentflow-audit", "tickets", "f", *args, cwd=self.repo)
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        return res.stdout if args else json.loads(res.stdout)

    def errors(self, text):
        return " | ".join("%s: %s" % (e.get("id"), e["error"]) for e in self.tickets(text, 1)["errors"])

    def test_a_parent_with_subs_and_a_standalone_ticket(self):
        out = self.tickets(PAY_TICKETS)
        parent, single = out["tickets"]
        self.assertEqual((parent["type"], parent["sev"], parent["effort"], parent["ids"]), ("Bug", "cao", "M", []))
        self.assertEqual([(s["key"], s["sev"], s["effort"], sorted(s["ids"]), s["ac"]) for s in parent["subs"]],
                         [("T1.1", "cao", "S", ["frontend:F1"], 1), ("T1.2", "vừa", "M", ["design:F2", "frontend:F2"], 2)])
        self.assertEqual((single["type"], single["ids"], single["subs"]), ("Improvement", ["design:F1"], []))
        self.assertEqual(out["noted"], ["frontend:F3"])  # thấp: only the ledger
        self.assertEqual({w["id"] for w in out["warnings"]}, {"T2"})  # ac-lint warnings: states an Improvement leaves out
        body = self.tickets(PAY_TICKETS, 0, "--body", "T1.1")
        self.assertTrue(body.startswith("### Các bước tái hiện"))  # one finding, no body: the auditor's body

    def test_every_high_or_medium_finding_has_one_place(self):
        text = PAY_TICKETS.replace("## T2. Tăng tương phản nút Thanh toán ở dark mode\n- findings: design:F1\n", "")
        self.assertIn("design:F1: mục vừa chưa có chỗ", self.errors(text))
        out = self.tickets(text.replace("## Không lên ticket\n", "## Không lên ticket\n- design:F1 — đã có #45\n"))
        self.assertEqual(out["skipped"], [{"id": "design:F1", "why": "đã có #45", "dupe": 45}])
        twice = PAY_TICKETS.replace("- findings: design:F1", "- findings: design:F1, frontend:F1")
        self.assertIn("frontend:F1: mục nằm ở 2 ticket", self.errors(twice))

    def test_group_shape(self):
        one_sub = PAY_TICKETS.replace("## T1.2. Báo lỗi dễ hiểu và giữ giỏ khi thanh toán lỗi\n- findings: frontend:F2, design:F2",
                                      "## T3. Báo lỗi dễ hiểu và giữ giỏ khi thanh toán lỗi\n- findings: frontend:F2, design:F2")
        self.assertIn("T1: 1 sub", self.errors(one_sub))
        self.assertIn("T1: cha không có AC", self.errors(PAY_TICKETS.replace("- Đổi cổng thanh toán", "- [ ] Khi x, thì y")))
        self.assertIn("T1: body cha thiếu `### Vấn đề và mục tiêu`", self.errors(PAY_TICKETS.replace("### Vấn đề và mục tiêu", "### Bối cảnh")))
        self.assertIn("T1: cha không mang `- findings:`", self.errors(PAY_TICKETS.replace("- type: Bug\n", "- findings: frontend:F3\n")))
        self.write("f/findings/frontend.md", PAY_FE.replace("effort: S\n- platform: web\n- verify: tái hiện\n- evidence: audit-checkout-offline",
                                                            "effort: L\n- platform: web\n- verify: tái hiện\n- evidence: audit-checkout-offline")
                   .replace("effort: M", "effort: L"))
        self.assertIn("T1: nhóm 8 điểm effort", self.errors(PAY_TICKETS))

    def test_bodies_follow_the_ticket_standard(self):
        merged = PAY_TICKETS.replace(PAY_TICKETS[PAY_TICKETS.index("### Các bước tái hiện\n1. Thanh toán"):PAY_TICKETS.index("## T2.")], "")
        self.assertIn("T1.2: gộp 2 mục ⇒ viết body chung", self.errors(merged))
        vague = PAY_TICKETS.replace("thì giỏ hàng còn đủ món đã chọn", "thì giỏ hàng hiển thị đúng")
        self.assertIn("T1.2: ac-lint: AC1 có từ mơ hồ", self.errors(vague))
        self.assertIn("T1.1: findings: không có mục frontend:F9", self.errors(PAY_TICKETS.replace("- findings: frontend:F1", "- findings: frontend:F9")))
        self.assertIn("T2: type phải là", self.errors(PAY_TICKETS.replace("- findings: design:F1", "- findings: design:F1\n- type: Epic")))


class AuditMap(RepoCase):
    """agentflow-audit map: the whole product, every role and its test accounts (the coverage map is agentflow-improve's)."""

    git = Style.git
    write = Style.write

    def setUp(self):
        super().setUp()
        for rel, text in MAP_FILES.items():
            self.write(rel, text)
        self.write("secret/staging/web.env", "E2E_ADMIN_EMAIL=a@x\nE2E_ADMIN_PASSWORD=hunter2\nE2E_MEMBER_EMAIL=m@x\nSTAGING_URL=x\n")
        self.git("add", "-A", ":!secret")
        self.git("commit", "-q", "-m", "base")
        self.out = os.path.join(self.repo, "out")
        os.makedirs(self.out)

    def audit(self, *args, code=0):
        res = tool("agentflow-audit", *args, cwd=self.repo)
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        return res.stdout

    def save(self, name, text):
        path = os.path.join(self.out, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_map_lists_screens_endpoints_roles_and_accounts(self):
        out = json.loads(self.audit("map", "web", "backend", "mobile"))
        self.assertEqual(sorted(s["area"] for s in out["screens"] if s["at"].startswith("web/")), ["/", "/login", "/orders/:orderId"])
        self.assertEqual(sorted(s["area"] for s in out["screens"] if s["at"].startswith("mobile/")), ["/", "/gym/detail"])
        by_path = {(e["method"], e["path"]): e for e in out["endpoints"]}
        self.assertTrue(by_path[("GET", "/orders")]["auth_hint"])
        self.assertFalse(by_path[("POST", "/orders/:p/refund")]["auth_hint"])
        self.assertIn(("GET", "/api/health"), by_path)
        self.assertEqual(out["unguarded"][0]["path"], "/api/health")
        roles = [r["role"] for r in out["roles"]]
        self.assertEqual(roles[:2], ["admin", "member"])
        self.assertIn("owner", roles)
        self.assertIn("guest", roles)  # a login screen: someone not signed in
        self.assertNotIn("warmup", roles)  # SlotRole names no actor
        self.assertEqual(out["accounts"]["admin"], ["E2E_ADMIN_EMAIL", "E2E_ADMIN_PASSWORD"])
        self.assertEqual(out["accounts"]["coach"], ["E2E_COACH_EMAIL"])  # named by the notes
        self.assertEqual(out["env_files"], [os.path.join(self.repo, "secret/staging/web.env")])
        self.assertIn("owner", out["missing_accounts"])
        self.assertNotIn("hunter2", json.dumps(out))  # key names only
        kinds = {a["area"]: a["kind"] for a in out["areas"]}
        self.assertEqual(kinds["API orders"], "api")
        self.assertEqual(kinds["web /orders/:orderId"], "ui")

    def test_map_groups_screens_when_the_table_would_be_too_long(self):
        out = json.loads(self.audit("map", "--max-areas", "4", "web"))
        self.assertLessEqual(len(out["areas"]), 4)
        self.assertIn("/orders", [a["area"] for a in out["areas"]])


class AuditPanel(RepoCase):
    """findings: an expert adds its view to a finding another expert found, and may prefer another way to solve it."""

    git = Style.git
    write = Style.write

    def setUp(self):
        super().setUp()
        for rel, text in AUDIT_FILES.items():
            self.write(rel, text)
        self.write("f/findings/frontend.md", FE_FINDINGS)
        self.write("f/findings/design.md", PD_FINDINGS)
        self.write("f/findings/backend.md", BE_VIEW)
        self.files = ["f/findings/%s.md" % lens for lens in ("frontend", "design", "backend")]

    def audit(self, *args, code=0):
        res = tool("agentflow-audit", *args, cwd=self.repo)
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        return res.stdout

    def test_views_join_the_finding_they_extend(self):
        out = json.loads(self.audit("findings", *self.files, code=1))
        by_id = {f["id"]: f for f in out["findings"]}
        self.assertEqual(by_id["frontend:F1"]["panel"], ["frontend", "design"])
        self.assertEqual(by_id["frontend:F1"]["roles"], ["member"])
        self.assertEqual(by_id["frontend:F2"]["sev"], "cao")  # the backend expert showed a lost payment error: raised
        self.assertEqual(by_id["frontend:F2"]["sev_from"], "thấp → cao (backend:F1)")
        self.assertNotIn("design:F1", by_id)
        self.assertIn("design:F2", by_id)
        self.assertEqual(out["panel"], 2)
        self.assertEqual(out["by_lens"], {"frontend": 2, "design": 1})
        [error] = out["errors"]
        self.assertEqual(error["id"], "design:F3")
        body = self.audit("findings", *self.files, "--body", "frontend:F1")
        self.assertLess(body.index("### Tiêu chí nghiệm thu"), body.index("### Góc nhìn Product & Design"))

    def test_a_view_cannot_extend_its_own_lens(self):
        self.write("out/fe2.md", "# audit frontend · o/r\n\n## F1. x\n- extends: frontend:F2\n- evidence: y\n\n### Góc nhìn\nz\n")
        out = json.loads(self.audit("findings", "out/fe2.md", code=1))
        self.assertIn("chuyên gia khác", out["errors"][0]["error"])

    def test_an_expert_who_prefers_another_option_makes_the_finding_contested(self):
        out = json.loads(self.audit("findings", *self.files, code=1))
        task = next(f for f in out["findings"] if f["id"] == "frontend:F2")
        self.assertEqual(task["stances"], [{"lens": "backend", "id": "backend:F1", "prefer": "B"}])
        self.assertEqual(out["contested"], ["frontend:F2"])
        self.write("f/findings/backend.md", BE_VIEW.replace("- prefer: B", "- prefer: D"))
        errors = json.loads(self.audit("findings", *self.files, code=1))["errors"]
        self.assertIn("backend:F1", [e["id"] for e in errors])
        self.assertIn("không có phương án đó", " ".join(e["error"] for e in errors))

    def test_the_digest_is_what_the_orchestrator_decides_on(self):
        self.audit("findings", *self.files, "--out", "f/index.json", "--digest", "f/digest.md", code=1)
        with open(os.path.join(self.repo, "f/digest.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertTrue(text.startswith("# digest · 3 mục (2 cao · 0 vừa · 1 thấp) · 1 tranh luận chờ chốt"))
        block = text[text.index("## frontend:F2 · cao · Task · M · code · FE11"):]
        for line in ("- A: Viết lại flow hồ sơ", "- B: Chỉ thêm assert", "khuyến nghị: A — flow chọn bằng toạ độ",
                     "tranh luận: backend (backend:F1) chọn B", "hội đồng: frontend · backend"):
            self.assertIn(line, block)
        self.assertIn("## Thấp (chỉ ghi Sổ)\n- design:F2 · thấp", text)
        self.assertIn("## Lỗi dạng (mục bị loại)\n- design:F3", text)
        stdout = json.loads(self.audit("findings", *self.files, "--out", "f/index.json", code=1))
        self.assertEqual((stdout["contested"], stdout["errors"]), (["frontend:F2"], ["design:F3"]))

    def test_the_orchestrator_s_choice_joins_the_ticket(self):
        self.write("f/decisions.md", "- frontend:F2: B — backend chỉ ra lỗi nằm ở `pay()`, flow cũ chỉ thiếu assert\n")
        out = json.loads(self.audit("findings", *self.files, code=1))
        task = next(f for f in out["findings"] if f["id"] == "frontend:F2")
        self.assertEqual(task["decision"]["option"], "B")
        self.assertEqual(task["effort"], "S")  # the effort of the option chosen, not of the one recommended
        self.assertEqual(out["contested"], [])
        body = self.audit("findings", *self.files, "--body", "frontend:F2")
        self.assertTrue(body.rstrip().endswith("### Hướng đã chốt\nB — backend chỉ ra lỗi nằm ở `pay()`, flow cũ chỉ thiếu assert "
                                               "(chuyên gia khuyến nghị A)"))
        self.write("f/decisions.md", "- frontend:F2: D — x\n- frontend:F8: A — y\n- frontend:F1: A\n")
        errors = {e["id"]: e["error"] for e in json.loads(self.audit("findings", *self.files, code=1))["errors"]}
        self.assertIn("mục không có phương án D", errors["frontend:F2"])
        self.assertIn("không có mục đó", errors["frontend:F8"])
        self.assertIn("thiếu lý do", errors["frontend:F1"])


def png(width, height, pad=0):
    """A PNG header the size reader understands, padded to weigh `pad` bytes more."""
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00"
            + b"\0" * (4 + pad))


READY_CONFIG = """schema: 5
surfaces:
  web:
    path: "web/"
  mobile:
    path: "mobile/"
forbidden: ["web/src/secret/**"]
"""
READY_FILES = {
    "agentflow.yaml": READY_CONFIG,
    "web/package.json": '{"dependencies": {"vite": "5.0.0", "react": "18.3.1", "lucide-react": "0.400.0", "react-icons": "5.0.0", '
                        '"@sentry/react": "8.0.0"}}\n',
    "web/index.html": '<html><head><link rel="icon" href="/vite.svg" /><title>Vite + React</title></head></html>\n',
    "web/public/vite.svg": "<svg/>\n",
    "web/src/theme/colors.ts": "export const colors = { primary: '#0a84ff', danger: '#ff3b30' }\n",
    "web/src/i18n/vi.json": '{"home": "Trang chủ"}\n',
    "web/src/main.tsx": "import Home from './pages/home'\nexport const routes = <Route path=\"/home\" element={<Home />} />\n",
    "web/src/pages/home.tsx": "import { Search } from 'lucide-react'\n"
                              "import { FaUser } from 'react-icons/fa'\n"
                              "import hero from '../assets/hero.png'\n"
                              "import gone from '../assets/gone.png'\n"
                              "import { Card } from '../components/card'\n"
                              "export default function Home() {\n"
                              "  const { data } = useQuery(['feed'], load)\n"
                              "  return <div style={{ color: '#ff0000', padding: 10 }}>\n"
                              "    <p>Lorem ipsum dolor sit amet</p>\n"
                              "    <button onClick={() => {}}>Đăng nhập</button>\n"
                              "    <span>Something went wrong, try again</span>\n"
                              "    <img src=\"https://picsum.photos/200\" /> <i>🔥</i>\n"
                              "    {data.map((x) => <Card key={x.id} />)}\n"
                              "    <p>{error.message}</p> <img src={hero} /> <img src={gone} /> <Search /> <FaUser />\n"
                              "  </div>\n}\n",
    "web/src/components/card.tsx": "export const Card = () => <div className=\"bg-[#123abc] p-[13px]\">Coming soon</div>\n",
    "web/src/secret/keys.tsx": "export const K = () => <p>Lorem ipsum</p>\n",
    "mobile/pubspec.yaml": "name: app\nflutter:\n  assets:\n    - assets/images/\n",
    "mobile/lib/pages/profile.dart": "class ProfilePage extends StatelessWidget {\n"
                                     "  Widget build(BuildContext context) {\n"
                                     "    return Column(children: [\n"
                                     "      Image.asset('assets/images/logo.png'),\n"
                                     "      Image.asset('assets/images/gone.png'),\n"
                                     "      Icon(Icons.add), Icon(CupertinoIcons.add),\n"
                                     "      Container(color: Colors.red, padding: EdgeInsets.all(Spacing.x3)),\n"
                                     "      Container(color: const Color(0xFF123456), padding: EdgeInsets.all(10)),\n"
                                     "      TextButton(onPressed: () {}, child: Text('Sắp ra mắt')),\n"
                                     "    ]);\n  }\n}\n",
    "mobile/android/app/src/main/AndroidManifest.xml": '<manifest><application android:label="my_app" android:icon="@mipmap/ic_launcher">'
                                                       '<intent-filter android:label="flutter_web_auth_2"/></application></manifest>\n',
    "mobile/ios/Runner.xcodeproj/project.pbxproj": "// project\n",
    "mobile/ios/Runner/Assets.xcassets/AppIcon.appiconset/Contents.json":
        '{"images": [{"size": "60x60", "scale": "2x", "filename": "a.png"}, {"size": "1024x1024", "scale": "1x"}]}\n',
}
READY_IMAGES = {
    "web/src/assets/hero.png": png(1600, 900, 400 * 1024),
    "web/src/assets/unused-banner.png": png(800, 200),
    "web/src/assets/icons/ic_star.png": png(24, 24),
    "mobile/assets/images/logo.png": png(100, 100),
    "mobile/assets/images/2.0x/logo.png": png(200, 200),
    "mobile/android/app/src/main/res/mipmap-hdpi/ic_launcher.png": png(72, 72),
    "mobile/ios/Runner/Assets.xcassets/AppIcon.appiconset/a.png": png(120, 120),
}


class AuditReady(RepoCase):
    """agentflow-audit ready: what still makes the product look like a prototype, counted where ux should look."""

    write = Style.write

    def setUp(self):
        super().setUp()
        for rel, text in READY_FILES.items():
            self.write(rel, text)
        for rel, data in READY_IMAGES.items():
            os.makedirs(os.path.dirname(os.path.join(self.repo, rel)), exist_ok=True)
            with open(os.path.join(self.repo, rel), "wb") as fh:
                fh.write(data)
        Style.git(self, "add", "-A")
        Style.git(self, "commit", "-q", "-m", "base")

    def audit(self, *args, code=0):
        res = tool("agentflow-audit", *args, cwd=self.repo)
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        return res.stdout

    def test_prototype_traces_a_user_sees(self):
        out = json.loads(self.audit("ready"))
        proto = out["prototype"]
        self.assertEqual(proto["lorem"]["at"], ["web/src/pages/home.tsx:9"])  # the forbidden folder is never read
        self.assertEqual(proto["coming_soon"]["count"], 2)  # English and Vietnamese
        self.assertEqual(proto["placeholder_image"]["at"], ["web/src/pages/home.tsx:12"])
        self.assertEqual(proto["dead_handler"]["files"], 2)  # onClick={() => {}} and onPressed: () {}
        self.assertEqual(proto["raw_error"]["at"], ["web/src/pages/home.tsx:14"])
        self.assertEqual(sorted(proto["default_title"]["at"]), ["mobile/android/app/src/main/AndroidManifest.xml:1", "web/index.html:1"])
        self.assertEqual(proto["template_leftovers"], [{"path": "web/public/vite.svg", "used": True}])
        self.assertNotIn("Lorem", json.dumps(out["prototype"].get("todo_text", {})))

    def test_design_system_drift_outside_the_token_files(self):
        ds = json.loads(self.audit("ready"))["design_system"]
        self.assertEqual(ds["token_files"], ["web/src/theme/colors.ts"])
        self.assertEqual(ds["hardcoded"]["hex"]["at"], ["web/src/pages/home.tsx:8"])  # the tokens' own hex do not count
        self.assertEqual(ds["hardcoded"]["arbitrary_value"]["at"], ["web/src/components/card.tsx:1"])  # one hit a line
        self.assertEqual(ds["hardcoded"]["default_palette"]["at"], ["mobile/lib/pages/profile.dart:7"])
        self.assertEqual(ds["hardcoded"]["color_literal"]["count"], 1)
        self.assertEqual(ds["hardcoded"]["off_grid"]["count"], 2)  # padding: 10 and EdgeInsets.all(10), not Spacing.x3
        self.assertEqual(ds["icon_mixed"], {"mobile (dart)": ["cupertino", "material"], "web (js)": ["lucide", "react-icons/fa"]})
        self.assertEqual(ds["emoji"]["count"], 1)

    def test_assets_identity_copy_states_and_ops(self):
        out = json.loads(self.audit("ready"))
        assets = out["assets"]
        self.assertEqual(assets["heavy"][0]["path"], "web/src/assets/hero.png")
        self.assertEqual(assets["heavy"][0]["px"], "1600x900")
        self.assertEqual(assets["raster_icons"]["at"], ["web/src/assets/icons/ic_star.png"])
        gaps = {g["asset"]: g["missing"] for g in assets["density_gaps"]["top"]}
        self.assertEqual(gaps["mobile/assets/images/logo.png"], ["3.0x"])
        self.assertEqual(gaps["mobile/android/app/src/main/res/mipmap/ic_launcher"], ["mdpi", "xhdpi", "xxhdpi", "xxxhdpi"])
        self.assertIn("web/src/assets/unused-banner.png", assets["unused"]["top"])
        self.assertNotIn("web/src/assets/hero.png", assets["unused"]["top"])
        self.assertEqual(sorted(m["ref"] for m in assets["missing"]), ["../assets/gone.png", "assets/images/gone.png"])
        identity = out["identity"]
        self.assertIn("app icon 1024×1024 (App Store)", identity["ios"]["missing"])
        self.assertIn("launch screen", identity["ios"]["missing"])
        self.assertIn("adaptive icon (mipmap-anydpi-v26)", identity["android"]["missing"])
        self.assertEqual(identity["web"]["missing"], ["apple-touch-icon", "web manifest (icon 192/512)", "ảnh chia sẻ (og:image)"])
        self.assertFalse(out["fonts"]["custom"])
        self.assertTrue(out["copy"]["l10n"])
        self.assertEqual(out["copy"]["mixed_lang"]["en"], 1)
        self.assertIn("web/src/pages/home.tsx", out["states"]["no_loading"])
        self.assertIn("web/src/pages/home.tsx", out["states"]["no_empty"])
        self.assertEqual(out["ops"]["crash_reporting"], ["sentry"])
        self.assertEqual(out["ops"]["tracking"], [])

    def test_signals_of_each_area_follow_the_screens_imports(self):
        amap = os.path.join(self.repo, "map.json")
        with open(amap, "w", encoding="utf-8") as fh:
            fh.write(self.audit("map"))
        areas = {a["area"]: a for a in json.loads(self.audit("ready", "--map", amap))["areas"]}
        home = next(a for name, a in areas.items() if name.endswith("/home"))
        self.assertEqual(home["signals"]["coming_soon"], 1)  # from the card it imports
        self.assertEqual(home["signals"]["lorem"], 1)
        self.assertEqual(home["files"], 3)  # main.tsx → pages/home.tsx → components/card.tsx


READY_FE = """# audit frontend · o/r @abc1234 · 2026-11-28

## F1. Nút Xuất báo cáo không làm gì
- fp: frontend/reports/export-dead
- check: FE1
- type: Bug
- sev: vừa
- effort: S
- verify: tái hiện
- evidence: audit-reports-admin-default.png

### Phương án
- A: Nối nút với endpoint xuất CSV đã có — lợi: xong việc chính · effort S
### Khuyến nghị
A — endpoint đã có, nút chưa gọi
### Tiêu chí nghiệm thu
- [ ] Bấm Xuất tải về file CSV
"""
READY_PD = """# audit design · o/r @abc1234 · 2026-11-28

## F1. Góc nhìn: nút chết là dấu vết prototype
- extends: frontend:F1
- ready: prototype
- evidence: ready.json prototype.dead_handler

### Góc nhìn Product & Design
Nút chính của màn không làm gì: chưa đạt production.

## F2. Thay emoji bằng icon của bộ đang dùng ở 3 màn
- fp: design/profile/emoji-icons
- check: PD12
- type: Improvement
- sev: thấp
- effort: S
- verify: tái hiện
- evidence: audit-profile-member-default.png

### Phương án
- A: Thay bằng icon cùng bộ đang dùng — lợi: đồng bộ · effort S
- B: Vẽ bộ icon riêng — lợi: nhận diện · giá: cần designer · effort L
### Khuyến nghị
A — bộ icon đang dùng đã có đủ hình
### Tiêu chí nghiệm thu
- [ ] Không còn emoji làm icon

## F3. Ảnh hero mờ trên màn chủ
- fp: design/home/hero-blurry
- check: PD12
- type: Bug
- sev: vừa
- ready: beta
- effort: S
- verify: tái hiện
- evidence: audit-home-guest-default.png

### Phương án
- A: Xuất lại ảnh hero bản @2x, @3x — lợi: nét trên mọi máy · effort S
### Khuyến nghị
A — chỉ thiếu bản mật độ cao
### Tiêu chí nghiệm thu
- [ ] Ảnh hero có bản @2x, @3x

## Mức sẵn sàng
| Vùng | Mức | Lý do |
|---|---|---|
| web /reports | Prototype | design:F1 — nút Xuất chưa nối |
| web /home | Beta | design:F3 |
| web /profile | Production | design:F2 chỉ đánh bóng |
| web /orders | Production | — |
| web /settings | Beta | không dẫn mục |
| web /cart | Production | design:F3 |
"""


class AuditReadiness(RepoCase):
    """findings: the design expert grades each tested area Prototype · Beta · Production, and the grade follows its findings."""

    write = Style.write

    def setUp(self):
        super().setUp()
        self.write("agentflow.yaml", AUDIT_CONFIG)
        self.write("out/frontend.md", READY_FE)
        self.write("out/design.md", READY_PD)

    def audit(self, *args, code=0):
        res = tool("agentflow-audit", *args, cwd=self.repo)
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        return res

    def test_grades_must_match_the_findings_they_cite(self):
        out = json.loads(self.audit("findings", "out/frontend.md", "out/design.md", code=1).stdout)
        self.assertEqual(next(f for f in out["findings"] if f["id"] == "frontend:F1")["ready"], "prototype")  # the view marked it
        self.assertEqual({g["area"]: g["level"] for g in out["ready"]},
                         {"web /reports": "Prototype", "web /home": "Beta", "web /profile": "Production", "web /orders": "Production"})
        self.assertEqual(out["ready"][0]["cites"], ["frontend:F1"])  # a view stands for the finding it extends
        self.assertEqual(out["by_level"], {"Prototype": 1, "Beta": 1, "Production": 2})
        errors = {e["id"]: e["error"] for e in out["errors"]}
        self.assertIn("phải dẫn ít nhất một mục", errors["ready:web /settings"])
        self.assertIn("mức Production nhưng mục dẫn ra cho Beta", errors["ready:web /cart"])

    def test_only_the_design_expert_grades(self):
        self.write("out/backend.md", "# audit backend · o/r\n\n## F1. x\n- extends: frontend:F1\n- evidence: y\n\n### Góc nhìn\nz\n\n"
                                  "## Mức sẵn sàng\n| Vùng | Mức | Lý do |\n|---|---|---|\n| web /a | Beta | frontend:F1 |\n")
        out = json.loads(self.audit("findings", "out/frontend.md", "out/backend.md", code=1).stdout)
        self.assertIn("chỉ design chấm", out["errors"][0]["error"])
        self.assertEqual(out["ready"], [])


class Base(unittest.TestCase):
    """agentflow-base: a ticket's worktree comes from origin, whatever the person does in the main checkout meanwhile."""

    CONFIG = "schema: 5\ngit:\n  base: null\n  protected: [production]\nstaging:\n  branch: staging\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        top = os.path.realpath(self.tmp.name)
        self.origin, self.main, self.other = (os.path.join(top, n) for n in ("o.git", "main", "other"))
        subprocess.run(["git", "init", "-q", "--bare", "-b", "master", self.origin], check=True)
        self.git(top, "clone", "-q", self.origin, self.main)
        self.write(self.main, "agentflow.yaml", self.CONFIG)
        self.write(self.main, "a.txt", "a\n")
        self.commit(self.main, "init")
        self.git(self.main, "push", "-q", "origin", "master", "master:staging")
        self.git(self.main, "remote", "set-head", "origin", "master")
        self.git(top, "clone", "-q", self.origin, self.other)  # someone else pushing to the same branches
        self.wt = os.path.join(self.main, ".claude", "worktrees", "af-7")

    def git(self, cwd, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, cwd, rel, text):
        with open(os.path.join(cwd, rel), "w") as fh:
            fh.write(text)

    def commit(self, cwd, msg):
        self.git(cwd, "add", "-A")
        self.git(cwd, "commit", "-qm", msg)

    def base(self, *args, code=0):
        res = tool("agentflow-base", *args, cwd=self.main, env={"GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "t",
                   "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        return json.loads(res.stdout)

    def push_from_other(self, branch, rel):
        self.git(self.other, "fetch", "-q", "origin")
        self.git(self.other, "switch", "-q", "-C", branch, "origin/" + branch)
        self.write(self.other, rel, rel + "\n")
        self.commit(self.other, rel)
        self.git(self.other, "push", "-q", "origin", branch)

    def test_new_work_starts_detached_at_the_fresh_base_without_a_local_branch(self):
        self.push_from_other("master", "newer.txt")  # the base moved since the main checkout last fetched
        self.git(self.main, "switch", "-q", "-c", "user/wip")
        self.write(self.main, "a.txt", "dirty\n")
        out = self.base("worktree", "7", "--branch", "feat/7-x")
        self.assertEqual((out["path"], out["sync"], out["remote"], out["ahead"], out["behind_base"]), (self.wt, "created", False, 0, 0))
        self.assertEqual(out["head"], self.git(self.main, "rev-parse", "origin/master"))
        self.assertTrue(os.path.isfile(os.path.join(self.wt, "newer.txt")))
        self.assertEqual(self.git(self.wt, "status", "--porcelain"), "")  # the person's dirty edit stays where it is
        self.assertEqual(self.git(self.main, "branch", "--list", "feat/7-x"), "")
        self.assertEqual(subprocess.run(["git", "check-ignore", "-q", ".claude/worktrees/"], cwd=self.main).returncode, 0)
        self.assertEqual(self.git(self.main, "status", "--porcelain"), "M a.txt")
        self.write(self.wt, "b.txt", "b\n")
        self.commit(self.wt, "b")
        self.git(self.wt, "push", "-q", "origin", "HEAD:refs/heads/feat/7-x")
        self.assertEqual(self.git(self.main, "ls-remote", "origin", "feat/7-x").split()[0], self.git(self.wt, "rev-parse", "HEAD"))

    def test_the_person_checking_out_the_ticket_branch_does_not_stop_the_agent(self):
        self.base("worktree", "7", "--branch", "feat/7-x")
        self.write(self.wt, "b.txt", "b\n")
        self.commit(self.wt, "b")
        self.git(self.wt, "push", "-q", "origin", "HEAD:refs/heads/feat/7-x")
        self.git(self.main, "fetch", "-q", "origin")
        self.git(self.main, "switch", "-q", "feat/7-x")  # git refuses this when a worktree holds the branch
        self.push_from_other("feat/7-x", "c.txt")
        out = self.base("worktree", "7", "--branch", "feat/7-x")
        self.assertEqual((out["sync"], out["remote"], out["ahead"]), ("fast_forward", True, 0))
        self.assertTrue(os.path.isfile(os.path.join(self.wt, "c.txt")))
        self.assertEqual(self.git(self.main, "rev-parse", "--abbrev-ref", "HEAD"), "feat/7-x")

    def test_existing_worktree_keeps_edits_and_unpushed_commits(self):
        self.base("worktree", "7", "--branch", "feat/7-x")
        self.write(self.wt, "b.txt", "b\n")
        self.commit(self.wt, "b")
        self.git(self.wt, "push", "-q", "origin", "HEAD:refs/heads/feat/7-x")
        self.write(self.wt, "d.txt", "d\n")
        self.commit(self.wt, "d")  # a run died before pushing
        self.write(self.wt, "e.txt", "e\n")  # and before committing
        out = self.base("worktree", "7", "--branch", "feat/7-x")
        self.assertEqual((out["sync"], out["dirty"], out["ahead"]), ("ahead", True, 1))
        self.push_from_other("feat/7-x", "c.txt")
        out = self.base("worktree", "7", "--branch", "feat/7-x")
        self.assertEqual(out["sync"], "diverged")
        self.assertIn("merge origin/feat/7-x", out["next"])
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-qm", "e")
        out = self.base("worktree", "7", "--branch", "feat/7-x")
        self.assertEqual((out["sync"], out["dirty"], out["ahead"]), ("merged", False, 3))
        self.assertTrue(all(os.path.isfile(os.path.join(self.wt, f)) for f in ("b.txt", "c.txt", "d.txt", "e.txt")))

    def test_new_work_kept_until_pushed_and_base_drift_reported(self):
        self.base("worktree", "7", "--branch", "feat/7-x")
        self.write(self.wt, "b.txt", "b\n")
        self.commit(self.wt, "b")
        self.push_from_other("master", "newer.txt")
        out = self.base("worktree", "7", "--branch", "feat/7-x")
        self.assertEqual((out["sync"], out["remote"], out["ahead"], out["behind_base"]), ("kept", False, 1, 1))

    def test_new_work_not_started_yet_moves_to_the_fresh_base(self):
        self.base("worktree", "7", "--branch", "feat/7-x")  # an earlier run stopped before its first edit
        self.push_from_other("master", "newer.txt")
        out = self.base("worktree", "7", "--branch", "feat/7-x")
        self.assertEqual((out["sync"], out["head"], out["behind_base"]), ("fresh", self.git(self.main, "rev-parse", "origin/master"), 0))

    def ticket_with_pushed_work(self):
        self.base("worktree", "7", "--branch", "feat/7-x")
        self.write(self.wt, "a.txt", "mine\n")
        self.write(self.wt, "b.txt", "b\n")
        self.commit(self.wt, "b")
        self.git(self.wt, "push", "-q", "origin", "HEAD:refs/heads/feat/7-x")

    def test_sync_base_merges_a_base_that_moved_elsewhere(self):
        self.ticket_with_pushed_work()
        self.push_from_other("master", "newer.txt")
        out = self.base("worktree", "7", "--branch", "feat/7-x")  # without the flag: reported, not merged
        self.assertEqual((out["behind_base"], out["base_overlap"], out["base_conflict"]), (1, [], []))
        self.assertNotIn("base_sync", out)
        out = self.base("worktree", "7", "--branch", "feat/7-x", "--sync-base")
        self.assertEqual((out["base_sync"], out["behind_base"], out["ahead"]), ("merged", 0, 1))
        self.assertEqual(out["head"], self.git(self.wt, "rev-parse", "HEAD"))
        self.assertTrue(os.path.isfile(os.path.join(self.wt, "newer.txt")))
        self.assertEqual(self.git(self.wt, "rev-list", "--count", "--merges", "origin/feat/7-x..HEAD"), "1")  # a merge, never a rebase
        self.assertEqual(self.base("worktree", "7", "--branch", "feat/7-x", "--sync-base")["behind_base"], 0)

    def test_sync_base_leaves_a_conflict_and_a_dirty_worktree_to_the_dev(self):
        self.ticket_with_pushed_work()
        self.push_from_other("master", "a.txt")  # the base rewrote the line the ticket changed
        out = self.base("worktree", "7", "--branch", "feat/7-x", "--sync-base")
        self.assertEqual((out["base_sync"], out["base_overlap"], out["base_conflict"]), ("conflict", ["a.txt"], ["a.txt"]))
        self.assertIn("merge origin/master", out["next"])
        self.assertEqual(self.git(self.wt, "status", "--porcelain"), "")  # nothing half-merged left behind
        self.assertEqual(self.git(self.wt, "rev-parse", "HEAD"), self.git(self.main, "rev-parse", "origin/feat/7-x"))
        self.write(self.wt, "b.txt", "editing\n")
        self.assertEqual(self.base("worktree", "7", "--branch", "feat/7-x", "--sync-base")["base_sync"], "dirty")

    def test_drift_reads_origin_only(self):
        self.ticket_with_pushed_work()
        design = self.git(self.main, "rev-parse", "origin/master")
        self.push_from_other("master", "a.txt")
        self.push_from_other("master", "c.txt")
        out = self.base("drift", "--branch", "feat/7-x", "--since", design)
        self.assertEqual((out["remote"], out["behind_base"], out["overlap"], out["conflict"], out["merged"]),
                         (True, 2, ["a.txt"], ["a.txt"], False))
        self.assertEqual(out["since"], {"sha": design, "commits": 2, "files": ["a.txt", "c.txt"], "files_more": 0})
        self.assertEqual(self.git(self.wt, "status", "--porcelain"), "")  # the worktree is not touched
        out = self.base("drift", "--branch", "feat/9-none")
        self.assertEqual(out["remote"], False)
        self.assertNotIn("behind_base", out)
        self.assertIn("error", self.base("drift", "--since", "0" * 40)["since"])

    def test_drift_sees_a_branch_the_base_already_holds(self):
        self.ticket_with_pushed_work()
        self.git(self.other, "fetch", "-q", "origin")
        self.git(self.other, "switch", "-q", "-C", "master", "origin/master")
        self.git(self.other, "merge", "-q", "--no-ff", "--no-edit", "origin/feat/7-x")
        self.git(self.other, "push", "-q", "origin", "master")
        out = self.base("drift", "--branch", "feat/7-x")
        self.assertEqual((out["merged"], out["behind_base"]), (True, 1))

    def test_base_from_git_base(self):
        self.git(self.main, "push", "-q", "origin", "master:main")
        self.write(self.main, "agentflow.yaml", self.CONFIG.replace("base: null", "base: main"))
        self.push_from_other("main", "on-main.txt")
        out = self.base("worktree", "7", "--branch", "feat/7-x")
        self.assertEqual((out["base"], out["head"]), ("main", self.git(self.main, "rev-parse", "origin/main")))
        self.assertIn("error", self.base("worktree", "8", "--branch", "main", code=1))

    def test_worktree_deleted_by_hand_is_recreated_and_other_worktrees_are_left_alone(self):
        mine = os.path.join(os.path.dirname(self.main), "mine")
        self.git(self.main, "worktree", "add", "-q", "--detach", mine, "origin/master")  # the person's own, now out of reach
        self.base("worktree", "7", "--branch", "feat/7-x")
        shutil.rmtree(self.wt)
        shutil.rmtree(mine)
        self.assertEqual(self.base("worktree", "7", "--branch", "feat/7-x")["sync"], "created")
        self.assertIn(mine, self.git(self.main, "worktree", "list", "--porcelain"))  # never pruned by agentflow
        shutil.rmtree(self.wt)
        self.assertEqual(self.base("clean", "--issue", "7"), {"removed": [self.wt], "kept": []})
        self.assertIn(mine, self.git(self.main, "worktree", "list", "--porcelain"))

    def test_other_branch_only_over_a_worktree_that_holds_nothing_unpushed(self):
        self.base("worktree", "7", "--branch", "feat/7-x")
        self.write(self.wt, "b.txt", "b\n")
        self.commit(self.wt, "b")
        self.assertIn("feat/7-x", self.base("worktree", "7", "--branch", "fix/7-y", code=1)["error"])
        self.git(self.wt, "push", "-q", "origin", "HEAD:refs/heads/feat/7-x")
        out = self.base("worktree", "7", "--branch", "fix/7-y")
        self.assertEqual((out["sync"], out["head"]), ("switched", self.git(self.main, "rev-parse", "origin/master")))

    def test_audit_worktree_is_reset_to_the_fresh_base_each_time(self):
        wt = os.path.join(self.main, ".claude", "worktrees", "af-audit")
        out = self.base("audit")
        self.assertEqual((out["path"], out["sync"], out["base"], out["head"]), (wt, "created", "master", self.git(self.main, "rev-parse", "origin/master")))
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), out["head"])
        self.git(self.other, "fetch", "-q", "origin")
        self.git(self.other, "switch", "-q", "-C", "master", "origin/master")
        self.write(self.other, ".gitignore", "build/\n")
        self.commit(self.other, "ignore build")
        self.git(self.other, "push", "-q", "origin", "master")
        os.makedirs(os.path.join(wt, "_audit"))
        os.makedirs(os.path.join(wt, "build"))
        self.write(wt, "_audit/checkout.yaml", "url: x\n")  # scratch flow of the last audit
        self.write(wt, "build/app.bin", "deps\n")  # ignored once the new base is checked out: kept for the next build
        self.write(wt, "a.txt", "edited by a build\n")
        self.write(self.main, "a.txt", "the person's own edit\n")
        out = self.base("audit")
        self.assertEqual((out["sync"], out["head"]), ("reset", self.git(self.main, "rev-parse", "origin/master")))
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), out["head"])
        self.assertFalse(os.path.exists(os.path.join(wt, "_audit")))
        self.assertTrue(os.path.isfile(os.path.join(wt, "build", "app.bin")))
        self.assertEqual(self.git(wt, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.main, "status", "--porcelain"), "M a.txt")  # the main checkout is the person's
        self.assertEqual(self.git(self.main, "branch", "--format=%(refname:short)"), "master")
        self.assertEqual(self.base("clean", "--issue", "7")["removed"], [])  # ticket cleanup never takes the audit worktree
        self.assertTrue(os.path.isdir(wt))

    def test_refuses_base_protected_staging_and_bad_names(self):
        for branch in ("master", "production", "staging", "-x", "a..b"):
            with self.subTest(branch):
                self.assertIn("error", self.base("worktree", "7", "--branch=" + branch, code=1))
        self.assertFalse(os.path.exists(self.wt))

    def test_single_branch_clone_still_sees_the_ticket_branch(self):
        self.push_from_other("master", "x.txt")
        self.git(self.other, "push", "-q", "origin", "master:feat/7-x")
        self.git(self.main, "config", "remote.origin.fetch", "+refs/heads/master:refs/remotes/origin/master")
        out = self.base("worktree", "7", "--branch", "feat/7-x")
        self.assertEqual((out["remote"], out["head"]), (True, self.git(self.main, "rev-parse", "refs/remotes/origin/feat/7-x")))

    def test_clean_never_drops_unpushed_work(self):
        self.base("worktree", "7", "--branch", "feat/7-x")
        self.write(self.wt, "b.txt", "b\n")
        self.commit(self.wt, "b")
        staging = self.wt + "-staging"
        self.git(self.main, "worktree", "add", "-q", "--detach", staging, "origin/staging")
        self.write(staging, "s.txt", "s\n")
        self.assertEqual(self.base("clean", "--issue", "7", "--staging"), {"removed": [staging], "kept": [self.wt]})
        self.git(self.wt, "push", "-q", "origin", "HEAD:refs/heads/feat/7-x")
        self.assertEqual(self.base("clean", "--issue", "7", "--issue", "8"), {"removed": [self.wt], "kept": []})

    def test_fix_worktree_for_a_staging_fix_starts_from_the_base_beside_the_ticket(self):
        self.base("worktree", "7", "--branch", "feat/7-x")
        self.write(self.wt, "b.txt", "b\n")
        self.commit(self.wt, "b")
        out = self.base("worktree", "7", "--fix", "--branch", "fix/staging-ci")
        self.assertEqual((out["path"], out["sync"], out["head"]), (self.wt + "-fix", "created", self.git(self.main, "rev-parse", "origin/master")))
        self.assertFalse(os.path.exists(os.path.join(self.wt + "-fix", "b.txt")))
        self.write(self.wt + "-fix", "ci.yml", "x\n")
        self.commit(self.wt + "-fix", "fix ci")
        self.git(self.wt + "-fix", "push", "-q", "origin", "HEAD:refs/heads/fix/staging-ci")
        self.base("worktree", "7", "--fix", "--branch", "staging", code=1)
        self.assertEqual(self.base("clean", "--issue", "7"), {"removed": [self.wt + "-fix"], "kept": [self.wt]})


class MetricsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.repo = os.path.join(self.home, "my.repo")
        os.makedirs(self.repo)
        self.folder = os.path.join(self.home, "claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", self.repo), "s1", "subagents")  # as Claude Code names it
        os.makedirs(self.folder)

    def spawn(self, name, agent, prompt, usages, minutes=10):
        with open(os.path.join(self.folder, name + ".meta.json"), "w") as fh:
            json.dump({"agentType": agent}, fh)
        lines = [{"type": "user", "timestamp": "2026-11-26T10:00:00Z", "message": {"content": prompt}}]
        for u in usages:
            lines.append({"type": "assistant", "timestamp": "2026-11-26T10:%02d:00Z" % minutes, "message": {"usage": u}})
        with open(os.path.join(self.folder, name + ".jsonl"), "w") as fh:
            fh.write("\n".join(json.dumps(l) for l in lines) + "\nnot json\n")

    def metrics(self, *args):
        res = tool("agentflow-metrics", "--project", self.repo, "--json", *args, cwd=self.repo, env={"CLAUDE_CONFIG_DIR": os.path.join(self.home, "claude")})
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)


class Metrics(MetricsCase):
    """agentflow-metrics: cost per ticket and per step from the local transcripts of agentflow spawns only."""

    def test_per_ticket_and_step(self):
        big = {"input_tokens": 0, "cache_read_input_tokens": 10_000_000, "cache_creation_input_tokens": 0, "output_tokens": 0}
        self.spawn("a1", "agentflow:dev", "REPO: o/r\nISSUE: #42\nMODE: new", [big, dict(big, output_tokens=200_000)], minutes=30)
        self.spawn("a2", "agentflow:sa", "REPO: o/r\nISSUE: #42\nMODE: design", [dict(big, speed="fast")])
        self.spawn("a3", "agentflow:sa", [{"type": "text", "text": "ISSUE: #43\nMODE: design"}], [big])
        self.spawn("a4", "general-purpose", "ISSUE: #42", [big])  # not an agentflow spawn
        res = self.metrics()
        self.assertEqual((res["tickets"], res["spawns"]), (2, 3))
        top = res["top"][0]
        self.assertEqual((top["issue"], top["eq"], top["minutes"]), (42, 4_000_000, 40))
        steps = {r["step"]: r for r in res["by_step"]}
        self.assertEqual((steps["dev/new"]["turns_median"], steps["dev/new"]["peak_median"], steps["dev/new"]["share"]), (2, 10_000_000, 0.6))
        self.assertEqual((steps["sa/design"]["fast_share"], steps["dev/new"]["fast_share"]), (0.5, 0))  # which requests ran in fast mode
        self.assertEqual(self.metrics("--issue", "43")["tickets"], 1)

    def test_one_reply_written_as_many_lines_is_one_request_and_a_persons_answer_is_not_agent_time(self):
        usage = {"input_tokens": 0, "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 0, "output_tokens": 100}
        lines = [
            {"type": "user", "timestamp": "2026-11-26T10:00:00Z", "message": {"content": "ISSUE: #42\nMODE: design"}},
            {"type": "assistant", "timestamp": "2026-11-26T10:01:00Z", "message": {"id": "m1", "usage": dict(usage, output_tokens=10),
             "content": [{"type": "thinking", "thinking": "…"}]}},
            {"type": "assistant", "timestamp": "2026-11-26T10:01:00Z", "message": {"id": "m1", "usage": usage,
             "content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}]}},
            {"type": "user", "timestamp": "2026-11-26T10:05:00Z", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"}]}},
            {"type": "assistant", "timestamp": "2026-11-26T10:06:00Z", "message": {"id": "m2", "usage": usage, "content": []}},
            {"type": "user", "timestamp": "2026-11-26T10:36:00Z", "message": {"content": "The coordinator sent a message: 1A 2A"}},
            {"type": "assistant", "timestamp": "2026-11-26T10:37:00Z", "message": {"id": "m3", "usage": usage, "content": []}},
        ]
        with open(os.path.join(self.folder, "d1.meta.json"), "w") as fh:
            json.dump({"agentType": "agentflow:sa"}, fh)
        with open(os.path.join(self.folder, "d1.jsonl"), "w") as fh:
            fh.write("\n".join(json.dumps(l) for l in lines) + "\n")
        res = self.metrics()
        step = res["by_step"][0]
        self.assertEqual((step["turns_median"], res["top"][0]["eq"]), (3, 301_500))  # 3 requests, not 4 lines
        self.assertEqual((res["minutes"], res["human_minutes"], step["tool_share"]), (7, 30, 0.57))

    def test_main_session_counts_per_command_and_prices_by_model(self):
        u = {"input_tokens": 0, "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 100_000, "output_tokens": 10_000,
             "cache_creation": {"ephemeral_1h_input_tokens": 100_000, "ephemeral_5m_input_tokens": 0}}
        cmd = lambda name: {"type": "user", "message": {"content": "<command-message>%s</command-message>\n<command-name>/%s</command-name>" % (name, name)}}
        reply = lambda i, model="claude-opus-5-5", **kw: {"type": "assistant", "message": {"id": "m%d" % i, "model": model, "usage": dict(u, **kw)}}
        lines = [reply(0), cmd("agentflow:do"), reply(1), reply(1), reply(2, speed="fast"),
                 {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t"}]}}, reply(3),
                 cmd("goal"), reply(4), {"type": "user", "message": {"content": "/agentflow:audit-improve --feature payment"}}, reply(5, model="claude-unknown")]
        with open(os.path.join(os.path.dirname(os.path.dirname(self.folder)), "s1.jsonl"), "w") as fh:
            fh.write("\n".join(json.dumps(l) for l in lines) + "\n")
        main = {r["command"]: r for r in self.metrics()["main"]}
        self.assertEqual(sorted(main), ["audit-improve", "do"])  # nothing before the first command, nothing under /goal
        self.assertEqual((main["do"]["runs"], main["do"]["turns"], main["do"]["peak"]), (1, 3, 1_100_000))
        self.assertEqual(main["do"]["usd"], round((0.2 + 0.8 + 0.2) * 4, 2))  # read $0.2 + 1h write 2×$4×0.1 + output $20×0.01, fast ×2
        self.assertEqual((main["audit-improve"]["turns"], main["audit-improve"]["usd"]), (1, 0))  # unpriced model: tokens only

    def test_nothing_yet(self):
        res = tool("agentflow-metrics", "--project", self.repo, cwd=self.repo, env={"CLAUDE_CONFIG_DIR": os.path.join(self.home, "nope")})
        self.assertIn("chưa có lượt agent", res.stdout)


class MetricsQuality(MetricsCase):
    """agentflow-metrics: SA assists and DEV reworks per ticket, what fills each step's context, the SA code map's reach."""

    def write(self, name, agent, lines):
        with open(os.path.join(self.folder, name + ".meta.json"), "w") as fh:
            json.dump({"agentType": agent}, fh)
        with open(os.path.join(self.folder, name + ".jsonl"), "w") as fh:
            fh.write("\n".join(json.dumps(l) for l in lines) + "\n")

    def step(self, name, agent, issue, mode):
        usage = {"input_tokens": 0, "cache_read_input_tokens": 100_000, "cache_creation_input_tokens": 0, "output_tokens": 0}
        self.write(name, agent, [
            {"type": "user", "timestamp": "2026-11-26T10:00:00Z", "message": {"content": "ISSUE: #%d\nMODE: %s" % (issue, mode)}},
            {"type": "assistant", "timestamp": "2026-11-26T10:00:30Z", "message": {"id": name, "usage": usage, "content": []}}])

    def test_assists_reworks_and_first_pass_of_the_tickets_dev_worked_on(self):
        self.step("d1", "agentflow:dev", 42, "new")
        self.step("s1", "agentflow:sa", 42, "assist")
        self.step("d2", "agentflow:dev", 42, "rework")
        self.step("d3", "agentflow:dev", 43, "new")
        self.step("s2", "agentflow:sa", 44, "design")  # not coded yet: not counted
        res = self.metrics()
        self.assertEqual(res["quality"], {"tickets": 2, "assists": 1, "reworks": 1, "first_pass": 1})
        self.assertEqual({t["issue"]: (t["assists"], t["reworks"]) for t in res["top"]}[42], (1, 1))

    def test_context_rent_and_code_map(self):
        usage = lambda read: {"input_tokens": 0, "cache_read_input_tokens": read, "cache_creation_input_tokens": 0, "output_tokens": 0}
        design = "[AF:SA] design @abc\n<details>Bản đồ code: `web/src/a.ts:10-40` → service, `mobile/lib/b.dart:5` → cubit</details>"
        call = lambda i, name, given: {"type": "assistant", "timestamp": "2026-11-26T10:0%d:00Z" % i, "message": {
            "id": "m%d" % i, "usage": usage(10_000 * (i + 1)), "content": [{"type": "tool_use", "id": "t%d" % i, "name": name, "input": given}]}}
        result = lambda i, text: {"type": "user", "timestamp": "2026-11-26T10:0%d:10Z" % i, "message": {
            "content": [{"type": "tool_result", "tool_use_id": "t%d" % i, "content": text}]}}
        self.write("d1", "agentflow:dev", [
            {"type": "user", "timestamp": "2026-11-26T10:00:00Z", "message": {"content": "ISSUE: #42\nMODE: new"}},
            call(0, "Bash", {"command": "agentflow-board context o/r --issue 42"}), result(0, design + "x" * 2997),
            call(1, "Bash", {"command": "git show origin/master:web/src/a.ts"}), result(1, "y" * 3000),
            call(2, "Read", {"file_path": "/h/r/.claude/worktrees/af-42/web/src/other.ts"}), result(2, [{"type": "text", "text": "z" * 3000}]),
            call(3, "Grep", {"pattern": "foo", "path": "/h/r/.claude/worktrees/af-42/web"}), result(3, "w" * 30),
        ])
        step = self.metrics()["by_step"][0]
        self.assertEqual(step["context_mean"], 25_000)
        self.assertEqual(list(step["rent"])[:3], ["ticket/PR", "đọc code", "dò code"])  # 4 + (3 + 2) later reads of 1k tokens
        self.assertEqual(step["map"], 0.5)  # web/src/a.ts is on the map, web/src/other.ts is not

    def test_code_paths(self):
        sys.path.insert(0, os.path.join(ROOT, "bin"))
        import importlib.machinery, importlib.util
        loader = importlib.machinery.SourceFileLoader("afm", os.path.join(ROOT, "bin", "agentflow-metrics"))
        spec = importlib.util.spec_from_loader("afm", loader)
        afm = importlib.util.module_from_spec(spec)
        loader.exec_module(afm)
        self.assertEqual(afm.code_paths("cd /x/.claude/worktrees/af-7 && sed -n '1,9p' web/a.ts; git show origin/feat/x:api/b.go | head;"
                                        " cat /tmp/af-7.log CLAUDE.md web/CLAUDE.md https://github.com/o/r.git"), {"web/a.ts", "api/b.go"})
        self.assertEqual(afm.code_paths("/Users/u/r/.claude/worktrees/af-12/mobile/lib/c.dart"), {"mobile/lib/c.dart"})
        self.assertEqual(afm.category("Bash", {"command": "git grep -n foo | head -20"}), "dò code")
        self.assertEqual(afm.category("Bash", {"command": "git diff --stat origin/master...origin/feat/x"}), "diff/log")
        self.assertEqual(afm.category("mcp__plugin_agentflow_github__issue_read", {}), "ticket/PR")
        self.assertEqual(afm.category("Read", {"file_path": "/p/agentflow/references/protocol.md"}), "tài liệu plugin")


LONG_TS = "import { a } from './a';\n\nexport interface Thing {\n  id: string;\n}\n\n" + "".join(
    "export function step%d(input: Thing): string {\n  return input.id + '%s';\n}\n\n" % (i, "x" * 60) for i in range(160))


class ContextGuard(unittest.TestCase):
    """PostToolUse: a long whole file reaches an agentflow agent as an outline."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.agent = "t%d%d" % (os.getpid(), id(self))

    def hook(self, payload):
        res = tool("context-guard.py", stdin=json.dumps(payload), env={"TMPDIR": tempfile.gettempdir()})
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)["hookSpecificOutput"] if res.stdout.strip() else None

    def bash(self, command, stdout, agent="agentflow:sa"):
        response = {"stdout": stdout, "stderr": "", "interrupted": False, "isImage": False}
        return self.hook({"agent_type": agent, "agent_id": self.agent, "tool_name": "Bash", "tool_input": {"command": command},
                          "tool_response": response, "cwd": self.home, "transcript_path": os.path.join(self.home, "s.jsonl")})

    def test_a_long_whole_file_becomes_its_outline(self):
        for command in ("git show origin/master:web/src/thing.ts", "cd /w/af-3 && git -C /w/af-3 show HEAD:web/src/thing.ts 2>/dev/null",
                        "cat web/src/thing.ts"):
            with self.subTest(command):
                out = self.bash(command, LONG_TS)
                short = out["updatedToolOutput"]
                self.assertEqual((short["stderr"], short["interrupted"]), ("", False))  # the shape of a Bash result
                self.assertTrue(short["stdout"].startswith("[AF:context] web/src/thing.ts dài"))
                self.assertIn("     3  export interface Thing {", short["stdout"])
                self.assertIn("sed -n 'a,bp'", short["stdout"])
                self.assertLess(len(short["stdout"]), len(LONG_TS) / 2)

    def test_the_plugins_own_files_reach_the_agent_whole(self):
        # An outline of protocol.md (15.8k) would leave a spawn with headings instead of the rules it works by.
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        for command in ("cat %s" % os.path.join(os.path.realpath(root), "references", "protocol.md"),
                        "cat ${CLAUDE_PLUGIN_ROOT}/references/protocol.md"):
            with self.subTest(command):
                self.assertIsNone(self.bash(command, LONG_TS))

    def test_ranges_batches_short_files_and_other_agents_untouched(self):
        for command in ("git show origin/master:a.ts | sed -n '1,$p'", "git show m:a.ts; git show m:b.ts", "git diff origin/master...x",
                        "sed -n '1,900p' a.ts", "cat a.ts b.ts"):
            with self.subTest(command):
                self.assertIsNone(self.bash(command, LONG_TS))
        self.assertIsNone(self.bash("cat a.ts", "short"))
        self.assertIsNone(self.bash("cat a.ts", LONG_TS, agent="Explore"))
        self.assertIsNone(self.bash("cat a.ts", LONG_TS, agent=""))

    def test_broken_input(self):
        self.assertEqual(tool("context-guard.py", stdin="not json").stdout, "")
        self.assertIsNone(self.hook({"agent_type": "agentflow:dev", "tool_name": "Bash", "tool_input": None, "tool_response": "x"}))


class Outline(unittest.TestCase):
    def test_outline_of_files_on_disk_and_at_a_ref(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "thing.ts"), "w") as fh:
                fh.write(LONG_TS)
            with open(os.path.join(tmp, "cubit.dart"), "w") as fh:
                fh.write("class TrainCubit extends Cubit<int> {\n  TrainCubit() : super(0);\n\n  Future<void> load() async {\n"
                         "    if (x) {\n      return;\n    }\n    emit(1);\n  }\n}\n")
            res = tool("agentflow-base", "outline", ".", "thing.ts", "cubit.dart", "gone.py", cwd=tmp)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("thing.ts — %d dòng" % LONG_TS.count("\n"), res.stdout)
            self.assertIn("     7  export function step0(input: Thing): string {", res.stdout)
            self.assertIn("     1  class TrainCubit extends Cubit<int> {", res.stdout)
            self.assertIn("     4  Future<void> load() async {", res.stdout)
            self.assertNotIn("if (x)", res.stdout)
            self.assertIn("gone.py — không có ở .", res.stdout)
            self.assertEqual(tool("agentflow-base", "outline", ".", "gone.py", cwd=tmp).returncode, 1)

    def test_markdown_outline_is_its_headings(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "CLAUDE.md"), "w") as fh:
                fh.write("# web\n\nLuật.\n\n## Routes\n\n```bash\n# not a heading\n```\n\n### `/train`\n#hashtag\n")
            res = tool("agentflow-base", "outline", ".", "CLAUDE.md", cwd=tmp)
            self.assertEqual(res.stdout.splitlines()[1:], ["     1  # web", "     5  ## Routes", "    11  ### `/train`"])


class ResultCheck(unittest.TestCase):
    def check(self, message, agent="agentflow:dev", active=False):
        payload = {"agent_type": agent, "last_assistant_message": message, "stop_hook_active": active}
        res = tool("result-check.py", stdin=json.dumps(payload))
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout.strip()

    def test_valid(self):
        for message in ("Xong.\n\nRESULT: in_review · ok\nPR: #5 @abc\nNOTE: x", "RESULT: ready · needs_info", "RESULT: in_qc · waiting_human", "RESULT: in_review · deploying", "RESULT: in_qc · blocked", "RESULT: in_progress · escalated", "RESULT: in_review · abort"):
            with self.subTest(message):
                self.assertEqual(self.check(message), "")

    def test_invalid_is_sent_back(self):
        for message in ("Tôi đã xong.", "", "RESULT: in_review", "RESULT: in_review · done", "RESULT: nowhere · ok", "result: ready · ok",
                        "RESULT: in_progress · verify"):
            with self.subTest(message):
                self.assertEqual(json.loads(self.check(message))["decision"], "block")

    def test_the_report_handed_back_counts(self):
        # Claude Code hands a subagent's report back with the SubagentHandback tool: the last message is then empty.
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "s1", "subagents")
            os.makedirs(folder)
            path = os.path.join(folder, "agent-a1.jsonl")
            def handback(message):
                block = {"type": "tool_use", "id": "x", "name": "SubagentHandback", "input": {"message": message}}
                with open(path, "a") as fh:
                    fh.write(json.dumps({"type": "assistant", "message": {"content": [block]}}) + "\n")
            handback("Đang làm…")
            payload = lambda **kw: dict({"agent_type": "agentflow:dev", "last_assistant_message": "", "stop_hook_active": False}, **kw)
            run = lambda data: tool("result-check.py", stdin=json.dumps(data)).stdout.strip()
            self.assertEqual(json.loads(run(payload(agent_transcript_path=path)))["decision"], "block")
            handback("Xong.\n\nRESULT: in_review · ok\nPR: #5 @abc\nNOTE: x")
            self.assertEqual(run(payload(agent_transcript_path=path)), "")
            self.assertEqual(run(payload(transcript_path=os.path.join(tmp, "s1.jsonl"), agent_id="a1")), "")
            self.assertEqual(json.loads(run(payload(transcript_path=os.path.join(tmp, "s1.jsonl"), agent_id="../x")))["decision"], "block")

    def test_blocks_only_once(self):
        self.assertEqual(self.check("không có", active=True), "")

    def test_a_stop_frees_the_ticket_for_other_sessions(self):
        # scripts/claims.py: the guard claimed #42 when this session spawned the DEV; once the DEV ends with its RESULT, a
        # tick of the loop or a /agentflow:do in another terminal may take the ticket.
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as claims_dir:
            repo = os.path.join(os.path.realpath(tmp), "repo")
            os.makedirs(repo)
            subprocess.run(["git", "init", "-q", "-b", "master"], cwd=repo, check=True)
            spawn = os.path.join(tmp, "agent-a1.jsonl")
            with open(spawn, "w") as fh:
                fh.write(json.dumps({"type": "user", "message": {"role": "user", "content": "REPO: o/r\nISSUE: #42\nMODE: new"}}) + "\n")
            claim = os.path.join(claims_dir, re.sub(r"[^A-Za-z0-9]+", "-", repo).strip("-")[-120:], "42.json")
            os.makedirs(os.path.dirname(claim))
            with open(claim, "w") as fh:
                json.dump({"issue": 42, "session": "s1", "agent": "agentflow:dev", "at": 9e12, "pid": None}, fh)
            def stop(message, **extra):
                data = dict({"agent_type": "agentflow:dev", "last_assistant_message": message, "stop_hook_active": False,
                             "session_id": "s1", "cwd": repo, "agent_transcript_path": spawn}, **extra)
                return tool("result-check.py", stdin=json.dumps(data), env={"AGENTFLOW_CLAIMS_DIR": claims_dir}).stdout.strip()
            self.assertEqual(json.loads(stop("đang làm"))["decision"], "block")
            self.assertTrue(os.path.exists(claim))  # sent back for its RESULT: still on the ticket
            self.assertEqual(stop("RESULT: in_review · ok", session_id="s2"), "")
            self.assertTrue(os.path.exists(claim))  # another session's agent
            self.assertEqual(stop("RESULT: in_review · ok"), "")
            self.assertFalse(os.path.exists(claim))

    def test_the_auditor_reports_on_no_ticket(self):
        self.assertEqual(self.check("RESULT: audit · ok\nNOTE: 7 phát hiện", agent="agentflow:audit"), "")
        self.assertEqual(json.loads(self.check("RESULT: in_review · ok", agent="agentflow:audit"))["decision"], "block")
        self.assertEqual(json.loads(self.check("RESULT: audit · ok"))["decision"], "block")  # a DEV always has a ticket stage

    def test_other_agents_untouched(self):
        self.assertEqual(self.check("không có", agent="Explore"), "")
        self.assertEqual(self.check("không có", agent=""), "")

    def test_broken_stdin(self):
        self.assertEqual(tool("result-check.py", stdin="not json").returncode, 0)


if __name__ == "__main__":
    unittest.main()
