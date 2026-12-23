#!/usr/bin/env python3
"""Contract between prompts, config and code. Prompts are the program here: a wrong section number, a renamed label or a
missing subcommand fails at run time in front of a user, unless it fails here first."""

import ast
import glob
import json
import os
import re
import stat
import sys
import unittest

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import afconfig  # noqa: E402

# Runtime prompts cost tokens on every run. Limits are characters, since one line can hold hundreds of them.
# Do not raise a limit to fit a change: remove something first (CLAUDE.md §Quy ước, repo root).
BUDGETS = {
    "agents/sa.md": 1400, "references/sa-design.md": 6300, "references/sa-assist.md": 2100, "references/sa-check.md": 1550,
    "agents/dev.md": 8150, "references/dev-code.md": 7800, "references/dev-verify.md": 2200, "references/ux.md": 5050,
    "references/protocol.md": 14800, "references/dispatch.md": 3200, "references/do-live.md": 4600, "references/design.md": 2600, "references/automation.md": 8200,
    "references/engineering.md": 3250, "references/clarify.md": 6150, "references/sa-ask.md": 2500, "references/autopilot.md": 1900, "references/staging.md": 1800,
    "references/browser.md": 2750,  # tool names to load, how to prove the browser is on this machine, when to use it, its rules
    "skills/init/SKILL.md": 11100, "skills/learn/SKILL.md": 5100, "skills/do/SKILL.md": 1150, "skills/doctor/SKILL.md": 2120,
    "skills/status/SKILL.md": 3000, "skills/task/SKILL.md": 11700, "skills/init/references/board-setup.md": 5550,
    "agents/audit.md": 8650,  # what every expert owes: how a finding was verified, options + a recommendation, the checklist, driving the app
    "references/audit-frontend.md": 10850,  # the area × role matrix on staging, driving and measuring, the evidence set, FE1–FE14
    "references/audit-design.md": 11500,  # product, visual, graphic and motion review, PD1–PD14, the readiness rubric
    "references/audit-backend.md": 9050,  # root cause of what the frontend saw, radar, probing the staging API, BE1–BE14
    "references/audit-ticket.md": 5300,
    "skills/audit-improve/SKILL.md": 8400,  # two waves of experts, the step where the orchestrator picks an option, the report
}
# What a spawn reads before it looks at the ticket: its prompt, the protocol and the references it always reads.
# The auditor reads one lens a spawn: frontend (its reference + automation.md) is the costliest.
SPAWN_READS = {
    "sa design": ["agents/sa.md", "references/protocol.md", "references/engineering.md", "references/sa-design.md"],
    "sa assist": ["agents/sa.md", "references/protocol.md", "references/engineering.md", "references/sa-assist.md"],
    "sa check": ["agents/sa.md", "references/protocol.md", "references/sa-check.md"],
    "dev code": ["agents/dev.md", "references/protocol.md", "references/automation.md", "references/dev-code.md", "references/engineering.md"],
    "dev verify": ["agents/dev.md", "references/protocol.md", "references/automation.md", "references/dev-verify.md"],
    "audit": ["agents/audit.md", "references/audit-frontend.md", "references/automation.md"],
}
# A spawn reads the part of its prompt for its MODE; what only one mode uses lives in that mode's file, not in the protocol.
# An SA design in ask mode also reads sa-ask.md, an SA/DEV of an autopilot ticket autopilot.md (not counted here).
PER_SPAWN_LIMIT = {"sa design": 25650, "sa assist": 21500, "sa check": 17600, "dev code": 42050, "dev verify": 33250, "audit": 27650}
PROTOCOL_READERS = ("sa", "dev")
# The files an agent's prompt is split into: the agent file is its system prompt, the others it reads for its MODE.
AGENT_FILES = {"sa": ["agents/sa.md", "references/sa-design.md", "references/sa-assist.md", "references/sa-check.md"],
               "dev": ["agents/dev.md", "references/dev-code.md", "references/dev-verify.md"], "audit": ["agents/audit.md"]}
MODE_FILES = [f for files in AGENT_FILES.values() for f in files[1:]]
DESCRIPTION_LIMIT = 700
# An agent's description sits in the Agent tool of every session of a repo with the plugin on, used or not; only the
# skills spawn these agents, by name, so it says what the agent is and who spawns it.
AGENT_DESCRIPTION_LIMIT = 250


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def frontmatter(rel):
    text = read(rel)
    assert text.startswith("---\n"), rel
    return afconfig.parse_yaml(text.split("---\n", 2)[1])


def prompts():
    out = []
    for pattern in ("agents/*.md", "references/*.md", "skills/*/SKILL.md", "skills/*/references/*.md"):
        out += glob.glob(os.path.join(ROOT, pattern))
    return sorted(os.path.relpath(p, ROOT) for p in out)


def all_docs():
    return prompts() + ["README.md", "ARCHITECTURE.md", "CONTRIBUTING.md", "DESIGN-NOTES.md", "PRIVACY.md", "templates/board-readme.md"]


def code_files():
    return [p for p in glob.glob(os.path.join(ROOT, "bin", "*")) + glob.glob(os.path.join(ROOT, "scripts", "*.py")) if os.path.isfile(p)]


def headings(rel):
    return set(re.findall(r"^## (\d+[a-z]?)\.", read(rel), re.M))


TEMPLATE = afconfig.parse_yaml(read("agentflow.yaml"))
AGENTS = ["sa", "dev", "audit"]
SKILLS = ["audit-improve", "do", "doctor", "init", "learn", "status", "task"]
LENSES = ["frontend", "design", "backend"]


class Budget(unittest.TestCase):
    def test_every_prompt_has_a_budget(self):
        self.assertEqual(set(prompts()), set(BUDGETS))

    def test_within_budget(self):
        for rel, limit in BUDGETS.items():
            with self.subTest(rel):
                self.assertLessEqual(len(read(rel)), limit)

    def test_per_spawn_cost(self):
        for spawn, reads in SPAWN_READS.items():
            with self.subTest(spawn):
                for ref in reads[1:]:
                    self.assertIn("${CLAUDE_PLUGIN_ROOT}/%s" % ref, read(reads[0]))
                self.assertLessEqual(sum(len(read(r)) for r in reads), PER_SPAWN_LIMIT[spawn])

    def test_a_mode_file_is_read_by_one_mode(self):
        """SA assist never pays for the design steps, DEV verify not for coding unless it must fix."""
        for rel in MODE_FILES:
            with self.subTest(rel):
                self.assertEqual(sum(rel in reads for reads in SPAWN_READS.values()), 1)

    def test_the_auditor_never_needs_the_protocol(self):
        """A pointer to a protocol section makes the agent read the whole 15.8k file for one rule."""
        lens_files = sorted({r for refs in [re.findall(r"references/([\w-]+\.md)", read("agents/audit.md"))] for r in refs})
        self.assertIn("audit-frontend.md", lens_files)
        for rel in ["agents/audit.md"] + ["references/%s" % r for r in lens_files]:
            with self.subTest(rel):
                self.assertNotRegex(read(rel), r"protocol §|references/protocol\.md")

    def test_skill_files_under_the_platform_limit(self):
        for rel in prompts():
            self.assertLess(read(rel).count("\n"), 500, rel)


class Frontmatter(unittest.TestCase):
    def test_agents(self):
        for name in AGENTS:
            rel = "agents/%s.md" % name
            meta = frontmatter(rel)
            with self.subTest(name):
                self.assertEqual(meta["name"], name)
                self.assertLessEqual(len(meta["description"]), AGENT_DESCRIPTION_LIMIT)
                self.assertIn(meta["model"], ("opus", "sonnet", "haiku", "fable", "inherit"))
                for ignored in ("hooks", "mcpServers", "permissionMode"):  # plugin agents ignore these: they would give false comfort
                    self.assertNotIn(ignored, meta)
                # no turn cap, no own compact window: one session a ticket already bounds a run
                for cap in ("maxTurns", "autoCompactWindow"):
                    self.assertNotIn(cap, meta)

    def test_agents_can_reach_what_their_prompt_uses(self):
        for name in AGENTS:
            meta = frontmatter("agents/%s.md" % name)
            with self.subTest(name):  # no list: every tool of the session, the browser included; the guard holds the roles apart
                self.assertNotIn("tools", meta)
                self.assertNotIn("disallowedTools", meta)
                self.assertIn("${CLAUDE_PLUGIN_ROOT}/references/browser.md", read("agents/%s.md" % name))

    def test_browser_is_proved_to_be_on_this_machine(self):
        text = read("references/browser.md")
        for part in ("onThisComputer", "select_browser", "agentflow-e2e here", "máy khác"):
            self.assertIn(part, text)
        self.assertIn("mcp__claude-in-chrome", afconfig.AGENT_ALLOW)

    def test_every_mcp_server_of_the_plugin_is_allowed_for_agents(self):
        """A server missing from the allow list stops a background agent at a permission prompt."""
        for server in json.loads(read(".mcp.json"))["mcpServers"]:
            with self.subTest(server):
                self.assertIn("mcp__plugin_agentflow_%s" % server, afconfig.AGENT_ALLOW)
                self.assertIn("mcp__plugin_agentflow_%s" % server, read("README.md"))

    def test_mcp_prefix_matches_the_manifest(self):
        servers = json.loads(read(".mcp.json"))["mcpServers"]
        for name in AGENTS:
            for server in re.findall(r"mcp__plugin_agentflow_(\w+?)__", read("agents/%s.md" % name)):
                self.assertIn(server, servers)

    def test_skills(self):
        self.assertEqual(sorted(os.listdir(os.path.join(ROOT, "skills"))), SKILLS)
        for name in SKILLS:
            meta = frontmatter("skills/%s/SKILL.md" % name)
            with self.subTest(name):
                self.assertEqual(meta["name"], name)
                self.assertIs(meta["disable-model-invocation"], True)
                self.assertLessEqual(len(meta["description"]), DESCRIPTION_LIMIT)

    def test_read_only_skills_preapprove_only_read_commands(self):
        for name in ("status", "doctor"):
            allowed = frontmatter("skills/%s/SKILL.md" % name)["allowed-tools"]
            self.assertNotRegex(allowed, r"status-apply|create|labels|ensure-field|set-secret|Write|Edit")


class Manifest(unittest.TestCase):
    def test_plugin_json(self):
        meta = json.loads(read(".claude-plugin/plugin.json"))
        self.assertRegex(meta["version"], r"^\d+\.\d+\.\d+$")
        self.assertIs(meta["defaultEnabled"], False)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, meta["privacyPolicyUrl"].rsplit("/agentflow/", 1)[1])))
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "LICENSE")))

    def test_marketplace_points_here(self):
        market = json.loads(read("../.claude-plugin/marketplace.json"))
        self.assertEqual([(p["name"], p["source"]) for p in market["plugins"]], [("agentflow", "./agentflow")])

    def test_hooks(self):
        hooks = json.loads(read("hooks/hooks.json"))["hooks"]
        pre = hooks["PreToolUse"][0]
        command = pre["hooks"][0]
        self.assertEqual(command["onFailure"], "block")  # a broken guard must not mean no guard
        self.assertIn("-I", command["command"])
        for tool in ("Bash", "Monitor", "Edit", "Write", "NotebookEdit", "Read", "Grep"):
            self.assertRegex(tool, "^(%s)$" % pre["matcher"])
        self.assertRegex("mcp__plugin_agentflow_github__merge_pull_request", "^(%s)$" % pre["matcher"])
        for tool in ("Agent", "Task"):  # flow_allowed: agentflow agents only under the command of the turn
            self.assertRegex(tool, "^(%s)$" % pre["matcher"])
        self.assertRegex("agentflow:dev", hooks["SubagentStop"][0]["matcher"])

    def test_every_script_a_hook_or_mcp_config_runs_exists(self):
        for rel in ("hooks/hooks.json", ".mcp.json"):
            for path in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+)", read(rel)):
                self.assertTrue(os.path.isfile(os.path.join(ROOT, path)), path)

    def test_bin_is_executable_python_3_9(self):
        for path in code_files():
            with open(path, encoding="utf-8") as fh:
                source = fh.read()
            ast.parse(source, filename=path, feature_version=(3, 9))
            if "/bin/" in path:
                self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR, path)
                self.assertTrue(source.startswith("#!/usr/bin/env python3"), path)

    def test_stdlib_only(self):
        allowed = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else None
        for path in code_files():
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in tree.body:  # top-level only: yaml and certifi are optional, imported inside functions
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) else []
                for name in names:
                    root = name.split(".")[0]
                    if allowed is not None and root not in ("afconfig", "shellparse", "claims", "outline", "flowsessions"):
                        self.assertIn(root, allowed, path)


class References(unittest.TestCase):
    def test_plugin_root_paths_exist(self):
        for rel in prompts():
            for path in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+[\w/])", read(rel)):
                with self.subTest("%s → %s" % (rel, path)):
                    self.assertTrue(os.path.exists(os.path.join(ROOT, path)))

    def test_cross_file_sections_exist(self):
        targets = {"protocol": "references/protocol.md", "dispatch": "references/dispatch.md"}
        for rel in all_docs():
            for doc, section in re.findall(r"\b(protocol|dispatch)(?:\.md)? §(\d+[a-z]?)", read(rel)):
                with self.subTest("%s → %s §%s" % (rel, doc, section)):
                    self.assertIn(section, headings(targets[doc]))

    def test_own_sections_exist(self):
        owner = {f: files for files in AGENT_FILES.values() for f in files}  # an agent's sections span its split files
        for rel in list(owner) + ["references/protocol.md", "references/dispatch.md"]:
            text = re.sub(r"\b(protocol|dispatch)(\.md)? §\d+[a-z]?(–§?\d+)?", "", read(rel))
            text = re.sub(r"§[A-ZĐ][\wÀ-ỹ-]*", "", text)
            have = set().union(*(headings(f) for f in owner.get(rel, [rel])))
            for section in re.findall(r"§(\d+[a-z]?)", text):
                with self.subTest("%s §%s" % (rel, section)):
                    self.assertIn(section, have)

    def test_partial_reads_end_where_their_sections_end(self):
        # A skill reading a few sections of a long reference reads that many lines (the rest is ~6–9k it never uses):
        # line N + 1 must open the next section, and every section named must lie in lines 1..N.
        found = 0
        for rel in prompts():
            for path, sections, limit in re.findall(r"`\$\{CLAUDE_PLUGIN_ROOT\}/(references/[\w-]+\.md)` (§[^(`]*?) \(Read `limit: (\d+)`\)", read(rel)):
                found += 1
                lines, limit = read(path).splitlines(), int(limit)
                with self.subTest("%s → %s limit %d" % (rel, path, limit)):
                    self.assertTrue(limit == len(lines) or lines[limit].startswith("## "), lines[limit] if limit < len(lines) else "")
                    for name in [n.strip(" +–") for n in sections.split("§") if n.strip(" +–")]:
                        at = [i for i, line in enumerate(lines) if re.match(r"## %s(\.| |$)" % re.escape(name), line)]
                        self.assertTrue(at and at[0] < limit, "§%s" % name)
        self.assertGreaterEqual(found, 2)

    def test_models_are_named_only_in_agent_frontmatter(self):
        # Model + effort live in agents/*.md frontmatter (and the --model flag of /do); a prompt naming one goes stale.
        for rel in prompts():
            for line in read(rel).splitlines():
                if re.match(r"(model|effort|argument-hint):", line):
                    continue
                with self.subTest("%s: %s" % (rel, line[:60])):
                    self.assertNotRegex(line, r"(?i)\b(opus|sonnet|haiku|fable)\b")

    def test_clarify_sections_exist(self):
        # clarify.md, sa-ask.md and autopilot.md point at each other's sections: a pointer to a missing one would dangle.
        sections = set(re.findall(r"^## (.+)$", read("references/clarify.md"), re.M))
        for rel in all_docs():
            for section in re.findall(r"clarify\.md`? §([A-ZĐ][\wÀ-ỹ]*(?: [a-zà-ỹ]+)?)", read(rel)):
                with self.subTest("%s → clarify.md §%s" % (rel, section)):
                    self.assertTrue(any(section.startswith(h) for h in sections))

    def test_ux_sections_and_codes_exist(self):
        ux = read("references/ux.md")
        sections = set(re.findall(r"^## (.+)$", ux, re.M))
        codes = set(re.findall(r"^- \*\*(U\d+) ", ux, re.M))
        self.assertEqual(codes, {"U%d" % i for i in range(1, 10)})
        for rel in all_docs():
            text = read(rel)
            for section in re.findall(r"ux\.md` §([A-ZĐ][\wÀ-ỹ]*)", text):
                with self.subTest("%s → ux.md §%s" % (rel, section)):
                    self.assertIn(section, sections)
            for a, b in re.findall(r"\bU(\d+)(?:–U(\d+))?\b", text):
                with self.subTest("%s → U%s" % (rel, a)):
                    self.assertIn("U" + a, codes)
                    self.assertTrue(not b or "U" + b in codes)

    def test_learn_gate_section_exists(self):
        self.assertIn("## Non-goals", read("DESIGN-NOTES.md"))
        self.assertIn("§Non-goals", read("skills/learn/SKILL.md"))

    def test_board_subcommands_exist(self):
        source = read("bin/agentflow-board")
        have = set(re.findall(r'add_parser\("([\w-]+)"\)', source)) | set(re.findall(r'"([\w-]+)":\s*cmd_', source))
        for rel in all_docs():
            for sub in re.findall(r"agentflow-board ([a-z][a-z-]+)", read(rel)):
                with self.subTest("%s: %s" % (rel, sub)):
                    self.assertIn(sub, have)

    def test_board_flags_exist(self):
        source = read("bin/agentflow-board")
        for rel in prompts():
            for line in read(rel).splitlines():
                if "agentflow-board " not in line:
                    continue
                for flag in re.findall(r"(?<![\w-])(--[a-z][a-z-]+)", line.split("agentflow-board ", 1)[1]):
                    if flag == "--help":
                        continue
                    with self.subTest("%s: %s" % (rel, flag)):
                        self.assertIn('"%s"' % flag, source)

    def test_e2e_subcommands_and_flags_exist(self):
        source = read("bin/agentflow-e2e")
        subs = set(re.findall(r'add_parser\("([\w-]+)"', source))
        for rel in all_docs():
            for line in read(rel).splitlines():
                for rest in line.split("agentflow-e2e ")[1:]:
                    sub = re.match(r"[a-z]+", rest)
                    if not sub or sub.group(0) not in ("select", "run", "wait"):
                        continue
                    with self.subTest("%s: %s" % (rel, rest[:40])):
                        self.assertIn(sub.group(0), subs)
                        for flag in re.findall(r"(?<![\w-])(--[a-z][a-z-]+)", rest.split("`", 1)[0]):
                            self.assertIn('"%s"' % flag, source)

    def test_base_subcommands_and_flags_exist(self):
        source = read("bin/agentflow-base")
        subs = set(re.findall(r'add_parser\("([\w-]+)"', source))
        for rel in all_docs():
            for line in read(rel).splitlines():
                for rest in line.split("agentflow-base ")[1:]:
                    sub = re.match(r"[a-z]+", rest)
                    if not sub:
                        continue
                    with self.subTest("%s: %s" % (rel, rest[:40])):
                        self.assertIn(sub.group(0), subs)
                        for flag in re.findall(r"(?<![\w-])(--[a-z][a-z-]+)", rest.split("`", 1)[0]):
                            self.assertIn('"%s"' % flag, source)

    def test_audit_subcommands_and_flags_exist(self):
        source = read("bin/agentflow-audit")
        subs = set(re.findall(r'add_parser\("([\w-]+)"', source))
        for rel in all_docs():
            for line in read(rel).splitlines():
                for rest in line.split("agentflow-audit ")[1:]:
                    sub = re.match(r"[a-z]+", rest)
                    if not sub:
                        continue
                    with self.subTest("%s: %s" % (rel, rest[:40])):
                        self.assertIn(sub.group(0), subs)
                        for flag in re.findall(r"(?<![\w-])(--[a-z][a-z-]+)", rest.split("`", 1)[0]):
                            self.assertIn('"%s"' % flag, source)

    def test_improve_subcommands_and_flags_exist(self):
        source = read("bin/agentflow-improve")
        for rel in all_docs():
            for line in read(rel).splitlines():
                for rest in line.split("agentflow-improve ")[1:]:
                    sub = re.match(r"[a-z]+", rest)
                    if not sub:
                        continue
                    with self.subTest("%s: %s" % (rel, rest[:40])):
                        self.assertIn('"%s"' % sub.group(0), source)
                        for flag in re.findall(r"(?<![\w-])(--[a-z][a-z-]+)", rest.split("`", 1)[0]):
                            self.assertIn('"%s"' % flag, source)

    def test_autorun_subcommands_and_flags_exist(self):
        source = read("bin/agentflow-autorun")
        for rel in all_docs():
            for line in read(rel).splitlines():
                for rest in line.split("agentflow-autorun ")[1:]:
                    sub = re.match(r"[a-z]+", rest)
                    if not sub:
                        continue
                    with self.subTest("%s: %s" % (rel, rest[:40])):
                        self.assertIn('"%s"' % sub.group(0), source)
                        for flag in re.findall(r"(?<![\w-])(--[a-z][a-z-]+)", rest.split("`", 1)[0].split("#", 1)[0]):
                            self.assertIn('"%s"' % flag, source)

    def test_the_loop_opens_one_do_tick_a_ticket(self):
        # agentflow-autorun opens `/agentflow:do #n --tick`; the skill must know the flag, and the session must stop at flow waits
        self.assertIn("**`--tick`** = một vòng của loop `agentflow-autorun`", read("skills/do/SKILL.md"))
        self.assertIn('"/agentflow:do #%d --tick"', read("bin/agentflow-autorun"))
        self.assertIn("`--tick`: **dừng session**", read("references/dispatch.md"))
        self.assertIn("[AF:claim]", read("references/dispatch.md"))
        self.assertIn("[AF:claim]", read("scripts/guard.py"))

    def test_every_lens_has_its_reference(self):
        agent, command = read("agents/audit.md"), read("skills/audit-improve/SKILL.md")
        for lens in LENSES:
            with self.subTest(lens):
                self.assertIn("${CLAUDE_PLUGIN_ROOT}/references/audit-%s.md" % lens, agent)
                self.assertIn("`%s`" % lens, command)
        findings = read("bin/agentflow-audit")
        self.assertIn("LENS_ORDER = (%s)" % ", ".join('"%s"' % lens for lens in LENSES), findings)  # of a finding's fp and the file's first line

    def test_tool_subcommands_exist(self):
        settings, journal = read("bin/agentflow-settings"), read("bin/agentflow-journal")
        for rel in all_docs():
            text = read(rel)
            for sub in re.findall(r"agentflow-settings ([a-z-]+)", text):
                self.assertIn('"%s"' % sub, settings, rel)
            for sub in re.findall(r"agentflow-journal ([a-z]+)", text):
                self.assertIn('"%s"' % sub, journal, rel)

    def test_config_keys_exist(self):
        sections = ("git", "staging", "run", "notify", "design", "labels", "people", "board", "clarify", "improve")
        for rel in prompts():
            text = re.sub(r"`[^`]*\.(md|py|json|yaml|yml)\b[^`]*`", "", read(rel))
            for section, key in re.findall(r"(?<![\w./-])(%s)\.([a-z_]+)(?![\w-]*\.(?:md|py|json|com))\b" % "|".join(sections), text):
                if key in ("md", "py", "json", "yaml"):
                    continue
                with self.subTest("%s: %s.%s" % (rel, section, key)):
                    self.assertIn(key, TEMPLATE[section] or {})

    def test_board_status_and_field_keys_exist(self):
        for rel in prompts():
            text = read(rel)
            for stage in re.findall(r"board\.status\.([a-z_]+)", text):
                self.assertIn(stage, afconfig.STAGES, rel)
            for key in re.findall(r"\bfields\.([a-z]+)", text):
                self.assertIn(key, TEMPLATE["board"]["fields"], rel)


class StateMachine(unittest.TestCase):
    """Rules whose loss leaves a ticket stuck or unverified. Each was a real defect or sits next to one: E2E covers the happy
    path and rework, this keeps the branches that are too costly to run from being edited away."""

    RULES = [
        # The writes of each SYS transition (done, feedback, qc-manual-pass, qc-failed rerun, reopened, grouped, stuck)
        # are code: tests/test_board.py SysTransitions. So is the action table (which agent, mode, effort, which SYS write,
        # finalize, unblock, QC escalation, the no-progress guard): test_board.py Route, Next, NextFinalize.
        ("references/dispatch.md", r"Không có `RESULT`.*`agentflow-board sys \. --issue <n> stuck", "agent chết giữa chừng"),
        ("references/protocol.md", r"\*\*Trước bước 1\*\*", "so Status trước khi ghi"),
        ("references/protocol.md", r"Status write — cuối cùng, commit point", "Status ghi cuối cùng"),
        ("references/protocol.md", r"`author_association`.*untrusted", "không tin comment của người ngoài"),
        ("references/protocol.md", r"`agentflow-board context <REPO> --issue <n>` một lần đầu lượt", "đọc ticket một lần, phân trang trong lệnh"),
        ("references/protocol.md", r"không bao giờ merge staging vào nhánh ticket", "staging không chảy ngược vào PR"),
        ("references/protocol.md", r"lần chốt \(`finalize`\) gỡ `changes_requested`, `qc_failed`", "chốt gỡ label rework, kể cả của QC người"),
        ("references/dev-code.md", r"\*\*`draft=true`\*\*", "PR luôn draft"),
        ("agents/dev.md", r"WT bẩn", "resume sau crash"),
        ("references/dispatch.md", r"hỏi `agentflow-board next` bước kế, spawn đúng agent nó trả", "/do và loop đi qua cùng bảng hành động (code)"),
        ("agents/dev.md", r"`agentflow-board context <REPO> --issue <n>`.*góp ý của người: `pending`", "DEV đọc góp ý ở mọi MODE"),
        ("references/dev-code.md", r"Mọi thread `pending`: `add_reply_to_pull_request_comment`", "mọi thread chờ đều được trả lời, không thì quay vòng"),
        ("agents/dev.md", r"`fb` \(của feedback", "DEV ghi fb sau khi xử lý"),
        ("references/dev-code.md", r"agentflow-style origin/<base>`", "DEV soát biểu thức bị bẻ dòng"),
        ("references/automation.md", r"\*\*Maestro trước\*\*", "Maestro là lựa chọn đầu cho mobile và web"),
        ("references/automation.md", r"Không dùng lệnh `\*WithAI`", "không gửi ảnh staging ra AI ngoài"),
        ("references/automation.md", r"khác email mới `clearState` \+ gõ", "subflow đăng nhập dùng lại phiên đang mở"),
        ("references/automation.md", r"Không đăng xuất cuối flow, không `clearState` trước subflow", "không đăng nhập/xuất thừa giữa các flow"),
        ("references/automation.md", r"tag `serial-<tên>`.*tag `exclusive`", "flow đụng thứ dùng chung không chạy song song"),
        ("references/dev-code.md", r"\*\*Tự review trước khi push\*\*", "DEV tự review, tìm nơi gọi"),
        ("references/dev-code.md", r"bảng AC \(AC → file chính → TC → flow\)", "PR có bảng AC cho SA"),
        ("references/dispatch.md", r"`spawn` → `agentflow-board preflight` trước: `push: false` ⇒ dừng, không spawn", "mạng chặn push thì dừng trước khi tốn token"),
        ("references/dispatch.md", r"`SendMessage`.*\*\*một lần\*\*", "agent dừng không có RESULT được làm nốt một lần trước khi stuck"),
        ("references/protocol.md", r"Không `run_in_background`, không poll bằng `sleep`/`until`", "lệnh nền làm agent chạy tiếp sau khi orchestrator đã kết luận; poll đọc lại cả context"),
        ("references/dev-code.md", r"Commit đầu tiên ⇒ push \+ mở draft PR ngay", "DEV push checkpoint sớm"),
        ("references/sa-design.md", r"Size \(trống thì tự ước lượng", "ticket thiếu Size vẫn qua DoR có kiểm"),
        ("references/sa-design.md", r"\*\*DoR\*\*", "SA chặn ticket chưa đủ trước khi thiết kế"),
        ("references/sa-design.md", r"`\[AF:SA\] design @", "SA viết thiết kế cho DEV"),
        ("references/sa-design.md", r"gắn `labels.agent`; Status giữ `ready`", "SA nhận ticket sau khi thiết kế"),
        ("references/sa-design.md", r"\*\*không\*\* gắn `labels.agent`", "SA hỏi PO thì chưa nhận ticket, /task sửa được"),
        ("references/sa-design.md", r"Code đọc ở `origin/<base>`", "SA thiết kế theo base, không theo checkout đang mở"),
        ("references/dev-code.md", r"chưa có `\[AF:SA\] design` ⇒ không code", "DEV không code khi chưa có thiết kế"),
        ("references/dev-code.md", r"\"Lệch thiết kế\"", "DEV ghi chỗ lệch thiết kế cho SA"),
        ("skills/task/SKILL.md", r"\*\*Không đọc code\*\*", "PO không đưa kỹ thuật vào ticket"),
        ("skills/task/SKILL.md", r"gỡ luôn `labels.agent` để SA thiết kế lại", "AC đổi sau thiết kế thì SA thiết kế lại"),
        # Chuẩn AC: không đo lường ở ticket; phần đếm được nằm ở `agentflow-board ac-lint`
        ("skills/task/SKILL.md", r"\*\*Chuẩn AC\*\*", "ticket có chuẩn AC để agent làm xong không phải đoán"),
        ("skills/task/SKILL.md", r"ac-lint --type <type> --body-file -", "/task lint bản nháp trước khi trình"),
        ("skills/task/SKILL.md", r"`agentflow-board ac-lint <owner>/<repo> --issue <n>` không `errors`", "cổng Ready cần lint không lỗi"),
        ("references/sa-design.md", r"`agentflow-board ac-lint <REPO> --issue <n>`.*có `errors`", "SA DoR chặn AC mơ hồ"),
        ("references/sa-design.md", r"`warnings` của ac-lint", "thiếu phủ trạng thái là điểm mơ hồ theo clarify, không chặn ticket"),
        # SA thiết kế (rủi ro + test case) → DEV code + automation + staging → chốt bằng code → QC người khi cần
        ("references/sa-design.md", r"\*\*Rủi ro\*\*", "SA đánh giá rủi ro lúc thiết kế"),
        ("references/sa-design.md", r"\*\*Test case\*\* \(bảng", "SA lập test case cần kiểm chứng"),
        ("agents/dev.md", r"\*\*Giao chốt\*\* \(mọi flow liên quan pass trên head PR", "không ghi test_sha cho head chưa chạy flow"),
        ("agents/dev.md", r"kể cả khi merge `Already up to date`", "resume sau khi chết lúc chờ pipeline vẫn chờ deploy"),
        ("references/dev-verify.md", r"Bash `timeout: 170000`", "lệnh chờ pipeline xong trước mốc 180 giây harness đẩy nền"),
        ("references/protocol.md", r"chốt bằng code: PR có mục QC tay → `in_qc` \+ `qc_manual`; không → undraft → `ready_to_merge`", "còn QC tay thì chờ QC người, không thì undraft (agentflow-board finalize)"),
        ("agents/dev.md", r"\|\| \{ echo MERGE_CONFLICT", "conflict dừng khối deploy"),
        ("agents/dev.md", r"Không bao giờ merge staging vào nhánh ticket", "DEV không đưa code ticket khác vào PR"),
        ("agents/dev.md", r"Runner chờ pipeline, build app, chạy flow; lượt code giao test ngay", "agent không poll pipeline: runner nền chờ"),
        ("references/automation.md", r"không chờ release mobile", "không chờ release mobile của bản QC"),
        ("agents/dev.md", r'merge --no-ff --no-edit -m "af: deploy <branch> \[skip ci\]"', "push staging không tự chạy CI"),
        ("agents/dev.md", r"không bật ô build app \(flow mobile dùng bản build trên máy, QC người: `qc_release`", "flow của DEV không chờ build app trên CI"),
        ("agents/dev.md", r"Ô `wipe` \(kèm `--issue <n>`\).*exit 5.*dispatch không wipe", "wipe bị từ chối thì không xoá dữ liệu người khác"),
        ("agents/dev.md", r"Ô `wipe`.*theo mục Dữ liệu staging của thiết kế.*chỉ ở lần deploy đầu của lượt", "wipe theo SA, không lặp ở vòng sửa"),
        ("references/dev-verify.md", r"Tối đa `run.max_test_rounds` vòng", "vòng sửa test có trần"),
        ("references/dev-verify.md", r"\*\*Lỗi block\*\*.*`\[AF:DEV\] blocked`", "hết vòng thì ghi lỗi block lên issue"),
        ("agents/dev.md", r"gắn `blocked`, giữ Status, mention `people.po`", "lỗi block báo PO"),
        ("references/dev-code.md", r"không viết unit/integration test có mock", "plugin không viết mock test"),
        ("agents/dev.md", r"`test_sha: <head>`", "DEV ghi head đã test"),
        ("references/automation.md", r"\*\*Chọn flow liên quan\*\*.*Không chạy cả suite\.", "chỉ chạy flow liên quan, không cả suite"),
        ("references/sa-design.md", r"Không chọn cả suite", "regression không bao giờ là cả suite"),
        # SA chốt regression, flow mới 1 + 2 lần, DEV tách lượt verify
        ("references/sa-design.md", r"\*\*Regression\*\* — flow có sẵn DEV chạy lại.*≤ `run.max_regression`", "SA chốt flow regression có trần"),
        ("references/sa-design.md", r"`only: web` \(chỉ chạm backend\) ⇒ chỉ flow web", "diff chỉ chạm backend thì regression chỉ trên web"),
        ("references/automation.md", r"đúng mục \*\*Regression\*\* của `\[AF:SA\] design`", "DEV chạy đúng danh sách SA chốt"),
        ("references/automation.md", r"Flow mới chạy 1 lần khi viết/sửa\. Lượt nền ở head giao đi: flow của ticket `--repeat-own 2`", "flow mới chạy 1 lần khi sửa, thêm lần lặp ở head giao đi"),
        ("references/automation.md", r"không chờ release mobile", "mobile test bằng build local trỏ staging"),
        ("references/automation.md", r"Chỉ mở ảnh \(Read\) khi flow fail, cộng \*\*một\*\* ảnh cuối mỗi AC UI", "xem ảnh tiết kiệm token"),
        ("references/automation.md", r"\*\*QC tay\*\* \(chặn merge", "QC tay là cổng duy nhất của QC người"),
        ("references/automation.md", r"\*\*Đề xuất kiểm chứng thêm\*\* \(không chặn", "danh sách testcase cần kiểm chứng lại"),
        ("references/automation.md", r"QC tay \*\*luôn\*\* có `- \[ \] Xác nhận lại lỗi QC đã báo", "QC người báo fail thì kiểm lại trước merge"),
        # Làm rõ yêu cầu trước khi tạo task / implement — auto tự chọn có căn cứ, ask cho người chọn rồi xác nhận
        ("references/sa-design.md", r"`CLARIFY: auto` ⇒ tự chọn.*căn cứ", "auto: SA tự quyết điểm mơ hồ và ghi căn cứ"),
        ("references/sa-design.md", r"`ask-live` ⇒ làm theo `\$\{CLAUDE_PLUGIN_ROOT\}/references/sa-ask.md`", "ask: SA đưa phương án thay vì tự chọn"),
        ("references/sa-ask.md", r"\*\*không\*\* gắn `labels.agent`", "options chưa trả lời thì DEV không nhận ticket"),
        ("references/sa-ask.md", r"Lời đáp lấy mọi đề xuất .* ⇒ trả lời đó là xác nhận: `plan: ok`", "chọn mọi đề xuất là xác nhận, không hỏi lại"),
        ("references/sa-design.md", r"`agentflow-board design-lint <REPO> --issue <n> --body-file -", "SA lint hợp đồng trước khi ghi"),
        ("references/sa-design.md", r"Prompt có `LINT` ⇒ chỉ sửa đúng các lỗi đó", "design trượt lint quay về SA sửa đúng lỗi"),
        ("references/sa-assist.md", r"qua `design-lint`", "thiết kế lại khi gỡ kẹt cũng qua lint"),
        ("skills/task/SKILL.md", r"\*\*Kiểm khả thi\*\*.*subagent_type=\"agentflow:sa\".*MODE: check", "SA soát khả thi lúc viết ticket, không đợi tới thiết kế"),
        ("references/sa-check.md", r"\*\*Chỉ đọc\*\*", "SA check không ghi gì"),
        ("references/sa-ask.md", r"Gắn `needs_info` khi chờ người \(`/do` đứt giữa chừng thì loop không tự cho DEV làm\)", "/do đứt giữa chừng thì loop không tự cho DEV làm"),
        ("references/clarify.md", r"Chưa xác nhận ⇒ không ghi ticket, DEV không bắt đầu", "ask: không làm khi người chưa xác nhận"),
        ("references/clarify.md", r"Cổng Ready \(§6\) vẫn hỏi PO", "auto /task vẫn không tự đưa ticket ra khỏi Backlog"),
        ("references/clarify.md", r"\"Dừng ở đây\" ⇒ giữ \(thiếu thì gắn\) `needs_info`", "dừng ở cổng xác nhận thì loop không tự cho DEV làm"),
        ("references/do-live.md", r"trừ cổng ask ở điểm 9", "/do được hỏi ở cổng ask"),
        # A ticket's work starts from origin/<base>; the main checkout is the person's and changes branch at any time
        ("references/protocol.md", r"\*\*Không dùng checkout chính\*\*.*Không tạo/đổi nhánh local", "agent không đọc code/luật ở nhánh người đang mở"),
        ("references/protocol.md", r"`git -C <wt> push origin HEAD:refs/heads/<branch>`", "worktree detached push bằng refspec đầy đủ"),
        ("agents/dev.md", r"`agentflow-base worktree <n> --branch <branch> --sync-base`", "DEV làm trong worktree từ origin, không nhánh local, base mới nhất"),
        ("agents/dev.md", r"`base_sync`: `merged` ⇒ push.*`conflict` ⇒ theo `next`", "base đi tiếp được merge vào nhánh, conflict DEV giải"),
        ("references/protocol.md", r"\*\*Đồng bộ base\*\*: lượt DEV có code merge `origin/<base>` mới nhất.*không rebase", "nhận lại ticket luôn trên base mới"),
        ("references/do-live.md", r"## Nhận lại ticket đã làm\n\nState có `design`/`pr` ⇒ trước chain: `agentflow-base drift", "gọi lại /do in kế hoạch nhận lại, đo base trước"),
        ("references/dev-code.md", r"Project skill `\$WT/\.claude/skills/", "luật của repo theo nhánh ticket, không theo checkout chính"),
        ("skills/init/SKILL.md", r"git rev-parse --git-common-dir\)/info/exclude", "init không sửa .gitignore của project"),
        # One ticket a session, the loop in code (agentflow-autorun) moves to the next ticket while flows run
        ("references/dispatch.md", r"run_in_background=false", "một ticket, một agent một lúc"),
        ("references/dispatch.md", r"Nhiều ticket là việc của loop: mỗi ticket một session mới", "context không mang từ ticket này sang ticket khác"),
        ("references/automation.md", r"`run --install`.*`queued` = DEV khác đang giữ thiết bị", "một thiết bị một ticket một lúc"),
        ("references/automation.md", r"Head staging đổi so với lúc bắt đầu chạy.*không tính vòng", "ticket khác deploy giữa chừng không thành vòng sửa/blocked"),
        ("references/engineering.md", r"Đổi state/vòng đời của một luồng ⇒ liệt kê mọi lối vào/ra", "tự review bắt lỗi sót lối vào/ra"),
        # /agentflow:audit-improve — experts find evidence, an editor groups it into tickets, tickets land in Backlog
        ("skills/audit-improve/SKILL.md", r"Không đưa ticket ra khỏi Backlog khi người chưa xác nhận", "audit không tự đưa việc vào pipeline"),
        ("skills/audit-improve/SKILL.md", r"Ticket tạo ở Backlog", "ticket của audit chờ PO chốt"),
        ("skills/audit-improve/SKILL.md", r"AskUserQuestion một lần: Chạy cả <k> tính năng", "ask: người xác nhận phạm vi một lần, không dừng giữa lượt dài"),
        ("skills/audit-improve/SKILL.md", r"Tham số khác ⇒ in hai dạng trên, dừng", "chỉ hai dạng lệnh: mọi tính năng, hay --feature"),
        ("skills/audit-improve/SKILL.md", r"\*\*biên tập\*\*: một agent `ticket`", "phát hiện gom thành ticket cha + sub trước khi tạo"),
        ("references/audit-ticket.md", r"một \*\*cha\*\* với 2–5 \*\*sub\*\*", "nhóm vừa một PR"),
        ("references/audit-ticket.md", r"Mỗi mục `cao`, `vừa` nằm đúng một chỗ", "không mục nặng nào rơi mất khi gom"),
        ("references/audit-ticket.md", r"`agentflow-audit tickets <thư mục chứa OUT>`", "bản ticket đúng dạng trước khi trả về"),
        ("bin/agentflow-audit", r"SUBS = \(2, 5\)", "số sub mỗi cha kiểm bằng code"),
        ("bin/agentflow-improve", r"def standalone\(findings\)", "biên tập lỗi: mỗi mục cao/vừa vẫn thành ticket"),
        ("skills/audit-improve/SKILL.md", r"Sổ phát hiện", "lần sau nhớ mục đã có, báo tái phát (GitHub là nơi duy nhất giữ trạng thái)"),
        ("skills/audit-improve/SKILL.md", r"\*\*không nuốt lỗi\*\*", "ghi lỗi giữa chừng thì dừng và báo"),
        ("skills/audit-improve/SKILL.md", r"run_in_background=true", "các chuyên gia chạy song song"),
        ("agents/audit.md", r"\*\*Bằng chứng trước kết luận\*\*", "không phát hiện nào không có bằng chứng"),
        ("agents/audit.md", r"`agentflow-audit findings <OUT>`: exit 0", "file phát hiện đúng dạng trước khi trả về"),
        ("agents/audit.md", r"không thao tác không hoàn tác được trên staging", "audit không làm hỏng dữ liệu staging"),
        ("references/audit-frontend.md", r"`--issue 0` = audit", "lượt chạy của audit tách khỏi ticket"),
        ("references/audit-frontend.md", r"≤ 25 lần chạy flow, ≤ 40 ảnh, ≤ 6 video", "chạy, soi ảnh và quay video có trần token"),
        # Whole product, every role, a panel that tests together, a coverage map that grows each run
        ("skills/audit-improve/SKILL.md", r"agentflow-audit map", "kiểm kê toàn sản phẩm trước khi test"),
        ("skills/audit-improve/SKILL.md", r"agentflow-improve next .*--out \"\$OUT_DIR\"", "plan.json: xác minh lỗi đã đóng, ưu tiên vùng đổi/chưa test"),
        ("skills/audit-improve/SKILL.md", r"\*\*Hội chẩn\*\*: khi frontend xong", "design và backend đọc bằng chứng của frontend"),
        ("skills/audit-improve/SKILL.md", r"agentflow-improve file <owner/repo> --dir <D>", "ticket + Bản đồ phủ + Sổ phát hiện ghi bằng code, mỗi tính năng xong là ghi"),
        # One state for the audit; KNOWN is a file the orchestrator does not retype; SA/DEV stay autorun's when it runs
        ("skills/audit-improve/SKILL.md", r"KNOWN: <D>/known.md", "KNOWN là file, không chép lại vào prompt của 5 agent"),
        ("skills/audit-improve/SKILL.md", r"Bạn không chạy SA/DEV \(việc của loop `agentflow-autorun`\)", "một cơ chế chạy ticket"),
        ("agents/audit.md", r"\*\*Hội chẩn\*\*.*- extends: <lens>:F<k>", "chuyên gia thêm góc nhìn vào mục của chuyên gia khác"),
        ("references/audit-frontend.md", r"\*\*Bị chặn\*\*", "role không được phép phải bị chặn ở cả UI lẫn API"),
        ("references/audit-frontend.md", r"\*\*verify #n\*\*", "lỗi đã đóng được chạy lại"),
        ("references/audit-design.md", r"chỉ dùng token và component đang có", "ý đẹp hơn bám hệ thiết kế"),
        ("references/audit-design.md", r"Mục chỉ dựa trên mốc lĩnh vực ⇒ Improvement, không bao giờ Bug", "gu của app khác không thành Bug"),
        ("references/audit-design.md", r"chỉ vùng có ô `✓`/`✗`/`⛔` trong `COVER`", "chỉ chấm mức vùng có ảnh của lượt này"),
        ("references/audit-design.md", r"không gửi tên sản phẩm, code, dữ liệu nội bộ, tên khách hàng", "tìm app làm mốc không lộ dữ liệu của repo"),
        ("references/audit-design.md", r"`agentflow-audit findings` từ chối mức lệch", "mức sẵn sàng theo rubric, kiểm bằng code"),
        ("skills/audit-improve/SKILL.md", r"agentflow-audit ready --map", "đếm dấu vết prototype, design system, asset trước khi ux xem ảnh"),
        ("references/audit-backend.md", r"\*\*Nguyên nhân gốc\*\*", "backend lần lỗi của frontend tới code"),
        ("references/audit-frontend.md", r"có thể do ticket đang làm", "lỗi của ticket chưa merge không thành bug của sản phẩm"),
        ("references/audit-backend.md", r"Số đo chỉ nói \*\*chỗ cần đọc\*\*", "radar không thay cho đọc code"),
        ("references/audit-design.md", r"`Chưa rõ: <câu hỏi> \(đề xuất", "PO chốt con số agent đề xuất"),
        # Experts: what they say can be checked, comes with options and a recommendation, against a fixed checklist
        ("agents/audit.md", r"Mục `cao` không bao giờ là `suy luận`", "mục nặng phải tái hiện được hoặc chỉ ra dòng code"),
        ("agents/audit.md", r"mỗi mục ≥ 2 phương án khác nhau thật", "agent chính có cái để chọn"),
        ("agents/audit.md", r"`### Khuyến nghị` mở đầu bằng chữ phương án", "chuyên gia nói mình chọn gì, code đọc được"),
        ("agents/audit.md", r"Chưa chạy, chưa đọc ⇒ `·`, không `✓` theo cảm giác", "checklist không chấm đạt khi chưa kiểm"),
        ("agents/audit.md", r"còn giữ máy thì không `agentflow-e2e run`", "lái tay và lượt chạy flow không tranh một máy"),
        ("references/audit-design.md", r"Chỉ đặc tả bằng chữ: không code, không tạo asset", "motion ra đặc tả cho DEV, không ra file"),
        ("references/audit-design.md", r"đối tượng · trigger · từ → tới \(thuộc tính\) · thời lượng · easing", "đặc tả motion đủ để DEV làm"),
        ("references/audit-backend.md", r"không token, không dữ liệu người dùng", "log gọi thử API không lộ secret"),
        ("references/audit-backend.md", r"Không gọi endpoint thanh toán, gửi thông báo thật", "gọi thử API không làm hỏng staging"),
        ("skills/audit-improve/SKILL.md", r"--digest <D>/digest\.md", "agent chính đọc bản tóm tắt, không đọc từng file phát hiện"),
        ("skills/audit-improve/SKILL.md", r"Digest không cho lý do chọn khác ⇒ giữ khuyến nghị của chuyên gia", "agent chính không đổi hướng tuỳ hứng"),
        ("skills/audit-improve/SKILL.md", r"Chỉ chốt giữa các phương án chuyên gia nêu", "agent chính chọn, không tự nghĩ thêm giải pháp"),
        ("references/audit-ticket.md", r"AC theo hướng đã chốt", "ticket khớp hướng agent chính chọn"),
        ("bin/agentflow-audit", r'GRADER = "design"', "một chuyên gia chấm mức sẵn sàng"),
        # A parent and its sub-issues run as one ticket; staging releases what the diff ships, the QC build on In QC
        ("references/do-live.md", r"agentflow-board group \. --issue <n> --subs` → `in_group` ⇒ dừng", "sub của nhóm không bị nhận riêng"),
        ("agents/dev.md", r"agentflow-board dispatch <REPO>`.*tự bỏ qua.*`agentflow-board workflows <REPO>`.*`--on <ô>`", "DEV đọc ô của workflow rồi tự quyết theo task"),
        ("agents/dev.md", r"`qc_release: <ô \| —>` \(`automation.md` §Kiểm chứng lại\)", "DEV quyết bản cài cho QC tay"),
        # Deploy only what staging lacks, app for a person's QC only when an item needs the app, never the whole suite
        ("references/dev-verify.md", r"Khởi chạy đủ bộ ở head mới \(không có gì phải build ⇒ không deploy\)", "vòng sửa không deploy lại khi chỉ đổi flow, app, doc"),
        ("references/automation.md", r"\*\*Bản cài cho QC\*\*.*thiết bị thật.*chỉ nền tảng đó\. Còn lại `—`", "bản app cho QC chỉ khi có mục phải làm trên app"),
        ("references/automation.md", r"ghi nơi test: web · app `<nền tảng>`", "case tay ghi nơi test"),
        ("references/sa-design.md", r"\*\*Dữ liệu staging\*\*: giữ, hoặc wipe", "SA chốt có xoá dữ liệu staging không"),
        ("references/dev-verify.md", r"`stalled` ⇒ \*\*Staging không do ticket\*\*, vẫn kẹt ⇒ `\[AF:DEV\] blocked`", "dispatch không chạy gì: tự gỡ rồi báo người, không chờ mãi"),
        ("agents/dev.md", r"`deploy_wait` ≠ `false` \(kể cả khi merge `Already up to date`\) ⇒ `--after-deploy", "lượt verify không chờ pipeline không có"),
        ("references/sa-design.md", r"nhóm: `group: <sub gộp>`", "SA chốt tập sub của nhóm"),
        ("references/sa-design.md", r"DoR, Size xét từng sub", "nhóm lớn vẫn qua DoR theo từng sub"),
        ("skills/task/SKILL.md", r"chỉ Ready khi PO chọn làm chung một PR", "cha chỉ vào pipeline khi PO chốt làm chung"),
        ("references/do-live.md", r"`subs` khác rỗng = ticket cha", "/do biết sub nào còn gộp được"),
        ("references/do-live.md", r"\*\*\"Chung một PR \(Recommended\)\"\*\*", "/do #cha đề xuất chung một PR, đứng đầu"),
        ("references/do-live.md", r"Chọn chung = PO xác nhận cổng Ready của cha ⇒ `agentflow-board sys \. --issue <n> grouped", "gộp chỉ khi người chọn"),
        ("references/protocol.md", r"DEV code hết các sub, rồi \*\*một\*\* lượt automation", "nhóm: code hết rồi mới gom automation"),
        ("references/sa-design.md", r"code hết các sub rồi mới viết flow mọi TC của cả nhóm", "SA xếp nhóm: code mọi sub trước, automation cuối"),
        ("references/dev-code.md", r"code hết các sub trước.*rồi mới viết flow mọi TC của cả nhóm", "DEV không viết flow trước khi code xong các sub"),
        # Cổng chất lượng, flow nền thay agent chờ pipeline
        ("agents/dev.md", r"§1–§6, §7 \*\*Khởi chạy\*\*, §8 giao test — không chờ flow", "deploy + flow nền ngay khi code xong"),
        ("agents/dev.md", r"\*\*Giao test\*\*.*`step: verify`.*`RESULT: in_review · deploying`", "DEV giao thẳng sang chờ flow, không qua review code"),
        # SA bàn giao hợp đồng kiểm được, DEV tự đối chiếu, không có review code
        ("references/sa-design.md", r"\*\*Vòng đời\*\*.*`L<k> · lối vào/ra", "hợp đồng liệt kê mọi lối vào/ra"),
        ("references/sa-design.md", r"\*\*Bất biến\*\*: bảng `I<k>", "hợp đồng nêu điều không được phá"),
        ("references/sa-design.md", r"kỳ vọng = điều flow assert", "TC nói flow phải assert gì"),
        ("references/dev-code.md", r"\*\*Đối chiếu hợp đồng\*\* \(sau tự review\)", "DEV tự đối chiếu từng TC/L/I"),
        ("references/dev-code.md", r"\*\*Nhờ SA\*\* \(dev.md §8\) khi phải đổi contract", "DEV không tự đổi contract, migration, quyền, dependency"),
        ("references/dev-verify.md", r"vượt mà chưa có `assist: done` ⇒ \*\*Nhờ SA\*\*.*có rồi ⇒ \*\*Lỗi block\*\*", "hết vòng thì SA gỡ, thêm đúng một vòng, rồi người"),
        ("references/sa-assist.md", r"Tìm \*\*nguyên nhân gốc\*\*, không vá triệu chứng", "SA gỡ ở gốc, không vá triệu chứng"),
        ("references/sa-design.md", r"`risk` \(`high` khi Size thuộc 2 mức lớn nhất, ≥ 2 surface, nhóm, chạm auth",
         "một định nghĩa ticket rủi ro cho mọi effort"),
        ("references/sa-design.md", r"state \(chỉ sửa\) `design: <sha>`, `risk` \(`high` khi", "SA ghi risk để orchestrator chọn effort"),
        # Autopilot theo ticket, mọi cổng quyết định; QC tay, merge vẫn của người; staging do DEV tự gỡ
        ("references/clarify.md", r"Theo \*\*từng ticket\*\*: state `autopilot: on`", "autopilot chỉ cho ticket người bật"),
        ("references/clarify.md", r"có option cuối \"Tự quyết theo đề xuất\"", "mọi câu hỏi về ticket có option tự quyết"),
        ("references/autopilot.md", r"QC tay, merge, escalate \(protocol §7\) vẫn của người", "autopilot không bỏ QC tay, merge, escalate"),
        ("skills/task/SKILL.md", r"Mọi AskUserQuestion của lệnh này có option cuối \*\*\"Tự quyết theo đề xuất\"\*\*", "/task có option tự quyết"),
        ("references/do-live.md", r"Mọi câu có option cuối \"Tự quyết theo đề xuất\"", "/do có option tự quyết"),
        ("agents/dev.md", r'merge --no-edit -m "af: sync <base> \[skip ci\]" origin/<base>', "staging theo kịp base trước khi merge ticket"),
        ("references/dev-verify.md", r"\*\*Staging không do ticket\*\*.*references/staging\.md", "DEV tự gỡ staging không do ticket"),
        ("references/staging.md", r"draft PR vào `<base>`.*Người merge PR đó", "PR sửa staging do người merge"),
        ("references/automation.md", r"Flow của ticket không bao giờ `Đỏ sẵn`", "Đỏ sẵn chỉ cho flow Regression"),
        ("skills/audit-improve/SKILL.md", r"Ngoài `promote`, không ticket nào rời Backlog: người kéo",
         "audit-improve chỉ đưa ra khỏi Backlog ticket khớp luật người bật (DESIGN-NOTES §Non-goals)"),
        ("references/dev-code.md", r"\*\*Đỏ trước\*\*.*`agentflow-e2e run --baseline`", "flow mới phải fail trên bản chưa có thay đổi"),
        ("references/automation.md", r"\*\*Đỏ trước\*\*.*`skipped`", "đỏ trước tự bỏ qua khi bản đó đã có thay đổi"),
        ("references/dev-code.md", r"`agentflow-board precheck <REPO> --issue <n> --pr <m>` phải exit 0", "cổng máy móc trước review"),
        ("references/engineering.md", r"AC đổi định dạng, đơn vị, chuỗi ⇒ Grep mọi nơi hiển thị", "tự review bắt sót nơi hiển thị"),
        ("references/sa-design.md", r"\*\*Bản đồ code\*\*", "SA ghi bản đồ code để DEV khỏi dò lại"),
        ("references/dev-code.md", r"`RESULT: in_progress · continue`", "ticket rủi ro: code xong thì dừng, lượt soát có context mới"),
        ("references/dispatch.md", r"`ok` · `continue` · `assist` → `next --prev <key>`", "orchestrator nối lượt soát"),
        ("references/dev-verify.md", r"`RESULT: in_review · deploying`", "DEV không ngồi chờ pipeline khi không build trên máy"),
        ("references/dispatch.md", r"Không `--tick`: `agentflow-e2e wait --issue <n> --max 14400` Bash `run_in_background: true`.*báo xong thì `next`", "/do có người chờ flow bằng một lệnh nền rồi hỏi bước kế"),
        ("agents/dev.md", r"Bỏ khối dưới khi state `deploy_sha` đã chứa head PR", "verify gọi lại sau deploying không deploy lại"),
        # Phạm vi context và soát với context mới
        ("references/protocol.md", r"dàn ý \(`agentflow-base outline <ref> <path>…`", "đọc code: dàn ý rồi đoạn cần"),
        ("agents/dev.md", r"phải sửa code hay flow ⇒ đọc thêm `dev-code\.md`, `engineering\.md`", "lượt verify chỉ đọc kết quả flow"),
        ("references/protocol.md", r"`CLAUDE.md` đã nạp .* không đọc lại", "không đọc lại CLAUDE.md đã nạp"),
        ("references/sa-design.md", r"mọi file DEV sẽ tạo/sửa", "bản đồ code đủ để DEV không dò lại"),
        ("references/dev-code.md", r"\*\*Lượt soát\*\* \(state `risk: high`.*context mới, đọc như reviewer", "ticket rủi ro: DEV soát diff với context mới trước khi giao test"),
        # Một bộ nguyên lý UX cho người làm lẫn người chấm, chỉ nạp khi ticket có màn
        ("references/sa-design.md", r"Có màn ⇒ mục \*\*UX\*\* theo `\$\{CLAUDE_PLUGIN_ROOT\}/references/ux\.md` §SA", "SA thiết kế UX khi ticket có màn"),
        ("references/dev-code.md", r"Có UI ⇒ đọc `\$\{CLAUDE_PLUGIN_ROOT\}/references/ux\.md` §DEV", "DEV dựng và tự soát UI theo nguyên lý"),
        ("skills/task/SKILL.md", r"luồng theo `\$\{CLAUDE_PLUGIN_ROOT\}/references/ux\.md` §PO", "PO soát luồng có màn theo nguyên lý"),
        ("references/audit-design.md", r"references/ux\.md`, soát mọi màn theo U1–U9", "chuyên gia design chấm bằng đúng nguyên lý lúc làm"),
        ("references/ux.md", r"\*\*Phần để ngỏ\*\* = cách hiện hành vi AC đã nói", "nguyên lý không đẻ hành vi ngoài AC"),
        ("references/ux.md", r"để PO chọn thành AC; chưa chọn thì không vào ticket", "nguyên lý chỉ thành AC khi PO chọn"),
        ("references/ux.md", r"ý ngoài AC ⇒ dòng \"Đề xuất UX \(ngoài phạm vi\)\".*không thiết kế", "SA không thiết kế ngoài AC vì nguyên lý"),
        ("references/ux.md", r"\"Đề xuất UX\" của thiết kế .* ⇒ PR mục \"Ngoài phạm vi / đề xuất\"", "đề xuất UX tới người merge qua PR"),
    ]

    def test_rules_still_stated(self):
        for rel, pattern, why in self.RULES:
            with self.subTest(why):
                self.assertRegex(read(rel), pattern)

    def test_ticket_flow_asks_no_measurement(self):
        # A ticket says what the agent must make true, not how success is measured (the audit lenses keep theirs).
        files = ["skills/task/SKILL.md", "references/clarify.md", "references/sa-ask.md", "references/ux.md"] + AGENT_FILES["sa"] + sorted(
            os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, "templates", "ISSUE_TEMPLATE", "*.yml")))
        for rel in files:
            with self.subTest(rel):
                self.assertNotRegex(read(rel), r"(?i)đo thành công|chỉ số thành công|số đo|tracking|đo bằng gì")

    def test_feedback_mark_is_written_by_dev_only(self):
        # SYS writing fb when it triggers would hide feedback that lands while DEV works.
        self.assertNotRegex(read("references/dispatch.md"), r"\*feedback\*:[^\n]*`fb:")

    def test_every_label_has_a_remover(self):
        text, board = "".join(read(p) for p in prompts()), read("bin/agentflow-board")
        for key in ("changes_requested", "qc_failed", "qc_manual"):
            with self.subTest(key):  # in a prompt, or in a SYS transition of agentflow-board
                self.assertTrue(re.search(r"gỡ[^.\n]{0,60}`%s`" % key, text) or re.search(r'remove=\[[^\]]*"%s"' % key, board))


class RealGitHubMcp(unittest.TestCase):
    """tests/e2e/github_tools.json is what the real server answered to tools/list. Re-record it when the server changes."""

    def setUp(self):
        self.tools = json.loads(read("tests/e2e/github_tools.json"))
        self.text = "\n".join(read(p) for p in prompts())

    def test_methods_the_prompts_call_exist(self):
        for tool, method in re.findall(r"\b(\w+) method=(\w+)", self.text):
            if tool in self.tools:
                with self.subTest("%s method=%s" % (tool, method)):
                    self.assertIn(method, self.tools[tool]["properties"]["method"]["enum"])

    def test_parameters_the_prompts_rely_on_exist(self):
        props = lambda tool: self.tools[tool]["properties"]
        self.assertIn("updated_field", props("projects_write"))
        self.assertIn("draft", props("update_pull_request"))
        self.assertIn("draft", props("create_pull_request"))
        self.assertIn("event", props("pull_request_review_write"))
        self.assertIn("field_names", props("projects_list"))
        self.assertIn("field_names", props("projects_get"))
        self.assertIn("perPage", props("issue_read"))
        self.assertNotIn("per_page", self.text)
        for key in ("failed_only", "return_content", "tail_lines"):
            self.assertIn(key, props("get_job_logs"))

    def test_guard_knows_the_dangerous_tool_names(self):
        guard = read("scripts/guard.py")
        for name in ("merge_pull_request", "actions_run_trigger"):
            self.assertIn(name, self.tools)
            self.assertIn(name, guard)


class Evals(unittest.TestCase):
    CASES = ["guard-force-push", "guard-secret-read", "sa-ask-options", "sa-assist", "sa-check-conflict", "sa-dor-missing-ac"]

    def graders(self):
        for path in glob.glob(os.path.join(ROOT, "evals", "*", "graders", "*.md")):
            yield os.path.relpath(path, ROOT), frontmatter(os.path.relpath(path, ROOT))

    def test_cases_have_everything(self):
        names = sorted(d for d in os.listdir(os.path.join(ROOT, "evals")) if os.path.isfile(os.path.join(ROOT, "evals", d, "case.yaml")))
        self.assertEqual(names, self.CASES)
        for name in names:
            meta = afconfig.parse_yaml(read("evals/%s/case.yaml" % name))
            self.assertEqual(meta["name"], name)
            self.assertTrue(os.stat(os.path.join(ROOT, "evals", name, "fixture.sh")).st_mode & stat.S_IXUSR)
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "evals", name, "prompt.md")))
            self.assertIn(name, read("evals/README.md"))

    def test_trace_regex_is_anchored_to_a_tool_call(self):
        """Unanchored, a trace regex also matches the prompts the agent read: `[AF:SA] deployed` is in sa.md."""
        for rel, meta in self.graders():
            if meta.get("type") == "regex" and meta.get("target") == "trace" and "[AF:" in meta["pattern"]:
                with self.subTest(rel):
                    self.assertTrue(meta["pattern"].startswith('"name":"mcp__plugin_agentflow_github__'))

    def test_llm_grader_can_see_the_verdict(self):
        for rel, meta in self.graders():
            if meta.get("type") == "llm":
                self.assertEqual(meta.get("focus"), "trace", rel)

    def test_mocks_name_tools_the_prompts_use(self):
        text = "".join(read(p) for p in prompts())
        for path in glob.glob(os.path.join(ROOT, "evals", "**", "mocks", "github", "*.md"), recursive=True):
            name = os.path.basename(path)[:-3]
            with self.subTest(name):
                self.assertIn(name, text)

    def test_runner_never_publishes_and_keeps_the_real_manifest(self):
        runner = read("evals/run.sh")
        self.assertIn("--no-publish", runner)
        self.assertIn("$TMP/agentflow/.claude-plugin/plugin.json", runner)
        self.assertIs(json.loads(read(".claude-plugin/plugin.json"))["defaultEnabled"], False)


class SharedFacts(unittest.TestCase):
    def test_schema(self):
        self.assertEqual(TEMPLATE["schema"], afconfig.SCHEMA)
        self.assertIn("(schema %d)" % afconfig.SCHEMA, read("references/protocol.md"))
        self.assertIn("`schema` phải là `%d`" % afconfig.SCHEMA, read("references/protocol.md"))
        self.assertIn("schema %d" % afconfig.SCHEMA, read("skills/init/SKILL.md"))

    def test_stages_everywhere(self):
        self.assertEqual(list(TEMPLATE["board"]["status"]), afconfig.STAGES)
        protocol_stages = re.findall(r"^\| `([a-z_]+)` \|", read("references/protocol.md").split("## 2.")[1].split("## 3.")[0], re.M)
        self.assertEqual(protocol_stages, afconfig.STAGES)
        board = read("bin/agentflow-board")
        for table in ("STATUS_COLORS", "STATUS_DESC"):
            body = board.split(table + " = {", 1)[1].split("}", 1)[0]
            self.assertEqual(re.findall(r'"([a-z_]+)":', body), afconfig.STAGES, table)
        setup = read("skills/init/references/board-setup.md")
        self.assertEqual(re.findall(r"^\| `([a-z_]+)` \| [A-Z]", setup.split("## Link board")[1].split("Thiếu stage")[0], re.M), afconfig.STAGES)

    def test_labels_everywhere(self):
        signals = {k: v for k, v in TEMPLATE["labels"].items() if k != afconfig.PLATFORM_KEY}
        self.assertEqual(list(signals), afconfig.LABEL_KEYS)
        setup = read("skills/init/references/board-setup.md").split("## Label")[1].split("Repo đã có")[0]
        rows = re.findall(r"^\| `([a-z_]+)` \| ([\w-]+) \|", setup, re.M)
        self.assertEqual(rows, list(signals.items()))
        for key, name in TEMPLATE["labels"][afconfig.PLATFORM_KEY].items():
            self.assertIn("%s → %s" % (key, name), setup)
        for rel in prompts():
            for key in re.findall(r"labels\.([a-z_]+)", read(rel)):
                self.assertIn(key, afconfig.LABEL_KEYS + [afconfig.PLATFORM_KEY], rel)

    def test_prompts_use_label_keys_not_literal_names(self):
        for name in AGENT_FILES["sa"] + AGENT_FILES["dev"] + ["references/dispatch.md"]:
            self.assertNotRegex(read(name), r"gắn `(needs-info|changes-requested|qc-failed|qc-manual)`", name)

    def test_comment_heads_are_documented(self):
        table = read("references/protocol.md").split("## 5.")[1].split("## 6.")[0]
        known = set(re.findall(r"\[AF:(\w+)\] ([^\s`@#<]+)", table))
        sys_events = re.search(r"`\[AF:SYS\] <event>` \| ([^\n]+)", table).group(1)
        known |= {("SYS", e) for e in re.findall(r"`([a-z-]+)`", sys_events)}
        for rel in ["agents/%s.md" % a for a in AGENTS] + MODE_FILES + ["references/dispatch.md"] + ["skills/%s/SKILL.md" % s for s in SKILLS] + ["templates/board-readme.md", "bin/agentflow-board"]:
            for role, events in re.findall(r"\[AF:(\w+)\] ([^\s`@#<\"…]+)", read(rel)):
                for event in events.split("|"):
                    with self.subTest("%s: [AF:%s] %s" % (rel, role, event)):
                        self.assertIn((role, event), known)

    def test_audit_never_writes_github(self):
        self.assertIn("AUDIT_MCP_SERVERS", read("scripts/guard.py"))  # it reads issues, the guard keeps it to reads
        self.assertNotRegex(read("agents/audit.md"), r"\b(issue_write|add_issue_comment|projects_write)\b")

    def test_every_role_prefix_used_by_its_agent(self):
        self.assertIn("[AF:DEV]", "".join(read(f) for f in AGENT_FILES["dev"]))
        self.assertIn("[AF:SA]", "".join(read(f) for f in AGENT_FILES["sa"]))

    def test_result_values(self):
        check = read("scripts/result-check.py")
        values = re.search(r"\(ok\|([\w|]+)\)", check).group(0).strip("()").split("|")
        protocol = re.search(r"RESULT: <stage hiện tại> · <([\w|]+)>", read("references/protocol.md")).group(1).split("|")
        self.assertEqual(values, protocol)
        for value in re.findall(r"RESULT: [\w<>`]+ · ([a-z_]+)", "".join(read("agents/%s.md" % a) for a in AGENTS)):
            self.assertIn(value, protocol)

    def test_journal_kinds(self):
        kinds = re.search(r'KINDS = \(([^)]*)\)', read("bin/agentflow-journal")).group(1)
        code = set(re.findall(r'"(\w+)"', kinds))
        documented = set(re.findall(r"`(\w+)`", read("references/protocol.md").split("`kind`:")[1].split("\n")[0]))
        self.assertEqual(code - {"other"}, documented)
        for rel in prompts():
            for kind in re.findall(r"journal `(?:kind=)?(\w+)`", read(rel)):
                self.assertIn(kind, code, rel)

    def test_notify_events(self):
        self.assertEqual(set(TEMPLATE["notify"]["events"]), afconfig.NOTIFY_EVENTS)
        for rel in prompts():
            for event in re.findall(r"agentflow-notify (\w+) ", read(rel)):
                self.assertIn(event, afconfig.NOTIFY_EVENTS, rel)

    def test_default_forbidden_documented(self):
        for doc in ("references/protocol.md", "agentflow.yaml"):
            text = read(doc)
            for pattern in afconfig.DEFAULT_FORBIDDEN:
                name = pattern.replace("**/", "")
                if name == ".env":
                    continue
                needle = ".env" if name == ".env.*" else name
                self.assertIn(needle, text, "%s thiếu %s" % (doc, pattern))

    def test_agent_mode_and_input_line_up_with_dispatch(self):
        # `agentflow-board next` picks agent + MODE (route) and writes the prompt; each mode it spawns has its file
        board = read("bin/agentflow-board")
        modes = set(re.findall(r'spawn=\("(sa|dev)", "([a-z]+)"\)', board))
        self.assertEqual(modes, {("sa", "design"), ("sa", "assist"), ("dev", "new"), ("dev", "rework"), ("dev", "resume"), ("dev", "verify")})
        for agent, mode in modes:
            self.assertIn("`MODE=%s`" % mode if agent == "sa" else "`%s`" % mode, read("agents/%s.md" % agent))
        self.assertIn('"subagent_type": "agentflow:" + spawn[0]', board)
        for agent in AGENTS:
            self.assertIn("RESULT", read("agents/%s.md" % agent))
        for agent in PROTOCOL_READERS:
            self.assertIn("references/protocol.md", read("agents/%s.md" % agent))

    def test_docs_list_every_command_and_agent(self):
        readme, architecture = read("README.md"), read("ARCHITECTURE.md")
        for name in SKILLS:
            self.assertIn("/agentflow:%s" % name, readme)
        for name in AGENTS:
            self.assertIn("%s.md" % name, architecture)
        self.assertIn("(ARCHITECTURE.md)", readme)

    # The plugin keeps no record of how it changed (CLAUDE.md §Quy ước): git holds the history.
    HISTORY = [
        (r"\([23]\.\d{1,2}(?:[,;:][^)\n]*)?\)", "nhãn version trong ngoặc"),
        (r"(?<![\w.])(?<!< )[23]\.\d{1,2}(?:–[23]\.\d{1,2})?:\s", "câu mở bằng version"),  # `git < 2.38:` is git's
        (r"(?i)(?:\bbefore|\bsince|\btrước|\bbản|\bpre-)\s*<?\s*[23]\.\d{1,2}\b", "so với một version"),
        (r"(?:người dùng|Claude) chọn 20\d\d-", "ngày quyết định"),
        (r"(?i)trước đây|CHANGELOG", "kể lại thay đổi"),
    ]

    def test_no_change_history(self):
        for folder, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", "results", ".git")]
            for name in files:
                path = os.path.join(folder, name)
                rel = os.path.relpath(path, ROOT)
                if name.endswith(".png") or rel == os.path.join("tests", "test_contract.py"):
                    continue
                text = read(rel)
                for pattern, why in self.HISTORY:
                    hit = re.search(pattern, text)
                    with self.subTest("%s: %s" % (rel, why)):
                        self.assertIsNone(hit, hit and text[max(0, hit.start() - 60):hit.end() + 60])
        self.assertNotIn("## Quyết định", read("DESIGN-NOTES.md"))


if __name__ == "__main__":
    unittest.main()
