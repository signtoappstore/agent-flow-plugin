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
# 3.0 folded the QC agent into DEV: dev.md and automation.md grew, protocol.md and dispatch.md shrank, qc.md is gone.
# 3.5 (SA regression list, DEV verify spawn, detached runs under the 180 s harness cut) added ~1.4k across five files: a
# few hundred tokens a spawn against ~20M tokens of late, full-context test turns per ticket (DESIGN-NOTES.md).
# 3.6 (clarify auto · ask) keeps the mechanics in references/clarify.md, read only by /task, an ask-mode orchestrator and an
# ask-mode SA design: ~0.3k a spawn for the CLARIFY input, the ambiguity rule and the new heads/state key/RESULT value.
# 3.7 (platform labels, DEV dispatch/rerun/cancel on staging) adds ~0.5k to a DEV spawn and ~0.2k to SA: one rerun saves a
# blocked ticket and a human round trip. init/task/board-setup grow by the migration and label steps, read once per repo/ticket.
# 3.8 (a ticket's worktree comes from origin/<base>, never from the main checkout the person keeps switching) moves the worktree
# mechanics into bin/agentflow-base: a DEV spawn costs about the same, the protocol grows by the rule DEV and SA follow.
# 3.8 also adds ~0.25k to a DEV spawn (automation.md): one device per ticket at a time (`run --install`, `queued`) and a rerun
# when another ticket redeployed staging mid-run. Without them parallel DEVs install over each other's build and turn a
# sibling's redeploy into a fix round or a `blocked` ticket. init grows by the info/exclude step, read once per repo.
# engineering.md +0.13k (SA and DEV): the most frequent real review ❌ in the journal (5 of 26, incl. the 4-round #55)
# is a state change that missed another entry/exit path of the flow.
# dispatch.md +0.1k: slots fill only when agents run in the background (a foreground spawn holds the orchestrator until it
# ends). tests/e2e/run.py --scenario multi, 2 runs on 2026-11-24: Claude Code backgrounded 10/11 and 9/9 spawns by itself and
# #44 was spawned as soon as #43 came back while #42 still ran; the flag keeps it so where the default differs.
# 3.9 (/agentflow:checklist) adds files no ticket spawn reads: the command, the audit agent and one reference per lens,
# read only when a person asks for an audit. SA and DEV spawns cost the same as before.
# 3.10 ([skip ci] on the staging merge, pipelines only by dispatch, DEV-chosen wipe of staging data, no CI mobile build) adds
# ~0.33k to a DEV spawn, dev.md trimmed to stay in its own budget: a wipe refused while staging is in use spares a person's
# QC data, and skipping push pipelines + mobile builds saves runner time on every deploy.
# 3.11 (a parent ticket and its sub-issues as one ticket: one PR, one staging test, one review and QC; staging releases
# what the task needs, chosen by DEV — mobile build and wipe included — and the build for a person's QC goes out when the
# ticket enters In QC) adds ~0.55k to the protocol, ~0.4k to SA, ~0.6k to the orchestrator, ~0.15k to DEV: superseding,
# toggles and Status of sub-issues live in agentflow-board (tested code), the prompts only call it. A ticket that needs no
# new server/web skips the deploy, and N sub-issues cost one DEV/SA/QC chain instead of N.
# 3.12 (deploy only what staging lacks, decided by agentflow-board; the app for a person's QC only for an item that needs it,
# one platform when one is enough; SA settles the staging data; never the whole suite) keeps every budget: the deploy rule
# moved into tested code and the prompts were trimmed by what they gained.
# 3.13 (SA reviews the code before staging, precheck + red-before-green gate, SA code map, DEV runs split by design step,
# the orchestrator waits on the pipeline, metrics) adds ~2.6k to an SA spawn, ~3.3k to a DEV spawn, ~0.9k to the orchestrator.
# Measured on 16 foxygym tickets (agentflow-metrics, 14 days): 69% of the cost is cache reads (turns × context), the prompts
# ~5%; a rejected review round cost ~5M token-eq (rework + deploy + verify + review) and tickets averaged 2.4 reviews, while
# the added prompt costs ~0.3% of a DEV spawn. Review before staging turns a ❌ into one DEV turn; the gates and lessons in
# engineering.md/automation.md target the journal's repeated review ❌ (flow green without the change, missed display sites).
# 3.14 (/agentflow:checklist tests the whole product role by role with a panel: map/plan/ledger of a coverage map kept on
# GitHub, qa runs area × role and writes an evidence pack, ux/product/arch read it and add views to qa's findings) adds
# audit-ux.md and ~1.5k to each other audit file, ~2.6k to the command. No ticket spawn reads them; the qa audit spawn
# grows ~3.4k (the role matrix, fix verification, evidence pack), small next to the flows, logs and ≤ 40 images it reads.
# 3.15 (/agentflow:checklist also says what still keeps the product a prototype: prototype traces, design system, icons,
# assets, graphics, app identity, copy; ux grades each tested area Prototype · Beta · Production, kept in the coverage map)
# adds ~2.3k to audit-ux.md, ~0.5k to audit.md, ~0.35k to product/arch, ~0.6k to the command. The counting is in tested
# code (`agentflow-audit ready`, the grade check in `findings`); no ticket spawn reads these files, and the qa spawn only
# grows by audit.md's ~0.5k.
# 3.15 also lets `/do #<parent>` offer one PR for every sub (SYS grouped, `agentflow-board group --subs` picks the
# subs in tested code) and orders a group: code every sub, then one automation lượt: ~1.3k to the /do command (read
# only by the orchestrator), ~0.3k each to protocol, dispatch, sa.md and dev.md.
# 3.15 also picks a ticket back up efficiently: every DEV run with code merges the fresh origin/<base> first
# (`agentflow-base worktree --sync-base`, tested code), a conflict found by `agentflow-base drift` before an SA review
# goes straight to DEV (SYS sync) instead of costing an SA spawn that only says "sync", SA re-review skips what the base
# merge brought in, a design older than the base is checked against the files the base changed, and a reopened ticket
# starts a new round (SYS reopened). ~0.3k each to sa, dev, protocol, ~0.55k to dispatch, ~0.75k to /do (orchestrator
# only): one avoided SA spawn (~1–2M token-eq) or one conflict found before staging instead of at merge pays for years of it.
# 3.15 also standardises a ticket's AC so an agent can finish it without guessing, and drops measurement from /task:
# ~1.4k to the command (session only), ~0.3k to sa.md (DoR runs `agentflow-board ac-lint`, its warnings are ambiguities),
# ~0.1k to clarify.md. The counting (vague words, states, one behaviour a line) is tested code, not prompt.
# 3.15 also halves the wall time a ticket waits on tools (measured on 13 foxygym tickets: flows + pipeline waits were 47% of
# the agent's wall, 41% in `agentflow-e2e wait` alone): DEV starts deploy + flows detached when it hands the code to review,
# one maestro call per device and two devices, the runner waits on the pipeline, the orchestrator closes an unchanged head
# (`agentflow-board finalize`) and gives small designs effort high. Pipeline waiting, sharding and closing are tested code,
# so dev.md shrank ~0.35k; ~0.1k each to protocol, automation, dispatch (orchestrator only), budgets unchanged.
# 3.15 also gives each agent step one read and one write (`agentflow-board context`, `transition`): protocol §3–§6 point
# to the commands (−0.2k), sa.md/dev.md/dispatch name them instead of MCP calls; dev.md gains the self-review list SA's
# ❌ rounds kept finding (+0.45k) — 15 ❌ + 12 reworks were 20% of the measured tokens, one avoided round pays for it.
# 3.16 (effort by stage, measured on 13 foxygym tickets priced at Opus 5.5: thinking/output is 17–29% of each stage's cost,
# SA ❌ rounds ~20%, mostly DEV code in risky areas) adds the `risk` key SA writes and the orchestrator reads: ~0.2k to the
# protocol (every spawn, plus 0.1k for the two comment heads audit-improve writes), ~0.02k to sa.md, ~0.2k to dispatch (orchestrator only), and `effort: medium` to /run, /do.
# /agentflow:audit-improve is a new command read only by its own ticks; its decisions (features, status, next action, the
# person's auto-ready rule) are tested code in bin/agentflow-improve.
# 3.17 (context scope, measured on 85 foxygym spawns: code reads and code searches were 55–69% of what DEV/SA contexts carried,
# a third of the files DEV read were on SA's code map, SA ❌ 10/21 reviews, mostly lifecycle/race bugs a fresh read finds):
# outline-then-range reading and no second CLAUDE.md read (+0.3k protocol, every spawn), a fresh-context review lượt and a
# context checkpoint for DEV (+0.55k dev), a complete code map (+0.05k sa), continue routing (+0.05k dispatch). The outline,
# the whole-file cap and the budget note are tested code (scripts/outline.py, scripts/context-guard.py).
# 3.18 (human gates, foxygym 09–12/2026: the recommended option won 40/44 decision points; 18 `?` stops waited 3.9–11.3 h
# on average, 17 `[AF:DEV] blocked` 4.3 h median, mostly staging trouble the agent could fix): per-ticket autopilot lives in
# clarify.md §Autopilot (+3.1k, read only by /task, the ask gate and autopilot tickets); the staging self-fix procedure in
# references/staging.md (1.7k, read only when staging blocks a ticket). Every spawn pays the pointers: +0.47k protocol
# (state keys, comment heads), +0.57k dev (base sync, pointers), +0.35k automation (Đỏ sẵn), +0.12k sa; do +0.6k, task +0.25k,
# dispatch +0.25k (orchestrator only). unblock, ops, transition --body-file, worktree --fix are tested code.
# 3.19 (UX principles distilled from top App Store apps, DESIGN-NOTES): one source, references/ux.md (U1–U9 + what PO, SA,
# DEV and the ux lens do with them, 4.9k), read only when a ticket has a screen. Pointers: +0.07k sa, +0.05k dev, +0.03k task;
# audit-ux.md handed its experience checks to ux.md (−0.6k, budget −0.65k), so the budgets shrink in sum.
# 3.22 (/agentflow:checklist folded into /agentflow:audit-improve, DESIGN-NOTES): one command, one state (the campaign issue).
# A tick read both files (9.2k + 6.1k); the merged skill is 11.2k, so the two budgets (9.25k + 6.3k) become one 11.25k (−4.3k).
# Which areas a run tests, KNOWN and the coverage map moved to tested code (agentflow-improve plan --out / record --run).
# 3.23 (context cleanup, DESIGN-NOTES): SYS transitions of dispatch §3 became `agentflow-board sys` (tested code, dispatch
# 12.2k → 10.9k, the orchestrator keeps it for hours); clarify.md split by reader (9.9k → 6.1k + sa-ask 2.5k + autopilot 1.9k);
# /task and /audit-improve read only the sections they use (Read limit, test_partial_reads_end_where_their_sections_end):
# /task 15.2k + 9.9k → 9.2k + 4.2k of references, /audit-improve 15.2k + 12.2k + 9.9k → 9.2k + 0.9k + 1.2k.
BUDGETS = {
    "agents/sa.md": 1400, "references/sa-design.md": 5450, "references/sa-review.md": 6400,
    "agents/dev.md": 7700, "references/dev-code.md": 7100, "references/dev-verify.md": 1900, "references/ux.md": 5050,
    "references/protocol.md": 15200, "references/dispatch.md": 10900, "references/design.md": 2600, "references/automation.md": 8200,
    "references/engineering.md": 3250, "references/clarify.md": 6150, "references/sa-ask.md": 2500, "references/autopilot.md": 1900, "references/staging.md": 1800,
    "skills/init/SKILL.md": 11100, "skills/learn/SKILL.md": 5100, "skills/do/SKILL.md": 5750, "skills/doctor/SKILL.md": 2000,
    "skills/run/SKILL.md": 2475, "skills/status/SKILL.md": 3000, "skills/task/SKILL.md": 11700, "skills/init/references/board-setup.md": 5550,
    "agents/audit.md": 6100, "references/audit-qa.md": 6750, "references/audit-arch.md": 4800, "references/audit-product.md": 3850,
    "references/audit-ux.md": 5400, "skills/audit-improve/SKILL.md": 11250,
}
# What a spawn reads before it looks at the ticket: its prompt, the protocol and the references it always reads.
# 2.x DEV paid 9.3k + 12.1k + 8.3k (it read the reviewer prompt to self-review); the shared engineering.md replaced that.
# 3.0 happy path: SA design + DEV + SA review ≈ 24k + 33.4k + 24k, where the QC plan + verify spawns cost 2 × 27.7k more.
# The auditor reads one lens a spawn: qa (its reference + automation.md) is the costliest.
SPAWN_READS = {
    "sa design": ["agents/sa.md", "references/protocol.md", "references/engineering.md", "references/sa-design.md"],
    "sa review": ["agents/sa.md", "references/protocol.md", "references/engineering.md", "references/sa-review.md"],
    "dev code": ["agents/dev.md", "references/protocol.md", "references/automation.md", "references/dev-code.md", "references/engineering.md"],
    "dev verify": ["agents/dev.md", "references/protocol.md", "references/automation.md", "references/dev-verify.md"],
    "audit": ["agents/audit.md", "references/audit-qa.md", "references/automation.md"],
}
# 3.23: a spawn reads the part of its prompt for its MODE (sa-design/sa-review, dev-code/dev-verify; the split costs +0.15k
# sa, +0.25k dev in sum: headings, routing), the auditor no longer reads the protocol (it used §1, §9, §12, now in audit.md),
# and the protocol leaves to the mode files what only one mode uses (risk criteria → sa-design, review range → sa-review).
# Before → after: SA design 32.0k → 25.1k, SA review 32.0k → 26.1k, DEV code 43.7k → 41.3k, DEV verify 43.7k → 32.9k (+ dev-code,
# engineering only when it must fix), audit qa 37.1k → 20.9k.
# 3.23: clarify.md (9.9k) split by reader: an SA design in ask mode reads sa-ask.md (2.5k), an SA/DEV of an autopilot ticket
# autopilot.md (1.9k), the main session keeps clarify.md (6.1k): SA design ask 35.0k → 27.6k, DEV code autopilot 51.2k → 43.2k.
PER_SPAWN_LIMIT = {"sa design": 25150, "sa review": 26100, "dev code": 41350, "dev verify": 32950, "audit": 20950}
PROTOCOL_READERS = ("sa", "dev")
# The files an agent's prompt is split into: the agent file is its system prompt, the others it reads for its MODE.
AGENT_FILES = {"sa": ["agents/sa.md", "references/sa-design.md", "references/sa-review.md"],
               "dev": ["agents/dev.md", "references/dev-code.md", "references/dev-verify.md"], "audit": ["agents/audit.md"]}
MODE_FILES = [f for files in AGENT_FILES.values() for f in files[1:]]
DESCRIPTION_LIMIT = 700
# An agent's description sits in the Agent tool of every session of a repo with the plugin on, used or not; only the
# skills spawn these agents, by name, so it says what the agent is and who spawns it (3.23: 1.37k → 0.65k for the three).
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
SKILLS = ["audit-improve", "do", "doctor", "init", "learn", "run", "status", "task"]
LENSES = ["qa", "ux", "arch", "product"]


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
        """SA review never pays for the design steps, DEV verify not for coding unless it must fix."""
        for rel in MODE_FILES:
            with self.subTest(rel):
                self.assertEqual(sum(rel in reads for reads in SPAWN_READS.values()), 1)

    def test_the_auditor_never_needs_the_protocol(self):
        """A pointer to a protocol section makes the agent read the whole 15.8k file for one rule."""
        lens_files = sorted({r for refs in [re.findall(r"references/([\w-]+\.md)", read("agents/audit.md"))] for r in refs})
        self.assertIn("audit-qa.md", lens_files)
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
                self.assertIsInstance(meta["maxTurns"], int)
                for ignored in ("hooks", "mcpServers", "permissionMode"):  # plugin agents ignore these: they would give false comfort
                    self.assertNotIn(ignored, meta)
                if "autoCompactWindow" in meta:  # Claude Code compacts at ~92% of it; below 100k it is refused
                    self.assertGreaterEqual(meta["autoCompactWindow"], 100000)

    def test_agents_can_reach_what_their_prompt_uses(self):
        for name in AGENTS:
            tools = [t.strip() for t in frontmatter("agents/%s.md" % name)["tools"].split(",")]
            with self.subTest(name):
                self.assertIn("ToolSearch", tools)  # MCP tools are deferred
                self.assertIn("mcp__plugin_agentflow_github__*", tools)
                self.assertIn("Bash", tools)
                self.assertNotIn("Agent", tools)

    def test_least_privilege(self):
        tools = {n: frontmatter("agents/%s.md" % n)["tools"] for n in AGENTS}
        self.assertNotRegex(tools["sa"], r"\b(Write|Edit)\b")  # SA reads and reviews; DEV deploys and resolves staging conflicts
        self.assertRegex(tools["dev"], r"\bEdit\b")
        self.assertNotRegex(tools["audit"], r"\bEdit\b")  # writes its findings file and scratch flows whole; the guard keeps it out of the repo
        for name in AGENTS:
            self.assertNotIn("mcp__claude-in-chrome__*", tools[name])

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
                    if allowed is not None and root not in ("afconfig", "shellparse", "claims", "outline"):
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
        # 3.23: a skill reading a few sections of a long reference reads that many lines (the rest is ~6–9k it never uses):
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
        self.assertGreaterEqual(found, 5)

    def test_models_are_named_only_in_agent_frontmatter(self):
        # 3.21: model + effort live in agents/*.md frontmatter (and the --model flag of /do); a prompt naming one goes stale.
        for rel in prompts():
            for line in read(rel).splitlines():
                if re.match(r"(model|effort|argument-hint):", line):
                    continue
                with self.subTest("%s: %s" % (rel, line[:60])):
                    self.assertNotRegex(line, r"(?i)\b(opus|sonnet|haiku|fable)\b")

    def test_clarify_sections_exist(self):
        # 3.23 split clarify.md by reader (sa-ask.md, autopilot.md): a pointer to a section that moved would dangle.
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

    def test_run_tick_matches_autorun(self):
        # agentflow-autorun opens `/agentflow:run --tick`; the skill must know the flag, and the session must stop at flow waits
        self.assertIn("--tick", read("skills/run/SKILL.md"))
        self.assertIn('"/agentflow:run --tick"', read("bin/agentflow-autorun"))
        self.assertIn("`--tick`: dừng lượt", read("references/dispatch.md"))
        self.assertIn("[AF:claim]", read("references/dispatch.md"))
        self.assertIn("[AF:claim]", read("scripts/guard.py"))

    def test_every_lens_has_its_reference(self):
        agent, command = read("agents/audit.md"), read("skills/audit-improve/SKILL.md")
        for lens in LENSES:
            with self.subTest(lens):
                self.assertIn("${CLAUDE_PLUGIN_ROOT}/references/audit-%s.md" % lens, agent)
                self.assertIn("`%s`" % lens, command)
        findings = read("bin/agentflow-audit")
        self.assertIn("(%s)" % "|".join(LENSES), findings)  # lens of a finding's fp and of the file's first line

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
        ("references/dispatch.md", r"\*qc-failed\* exit 3 = vượt `max_qc_rounds`: escalate theo protocol §7, không spawn DEV", "escalate thì không spawn"),
        # The writes of each SYS transition (done, feedback, qc-manual-pass, qc-failed rerun, requeue, reopened, grouped, stuck)
        # are code since 3.23: tests/test_board.py SysTransitions.
        ("references/dispatch.md", r"PR đã đóng mà không merge \| SYS \*stuck\*", "PR đóng không merge phải có lối ra"),
        ("references/dispatch.md", r"is:issue repo:<owner>/<repo>", "hàng đợi lọc đúng repo"),
        ("references/dispatch.md", r"Không có `RESULT`.*SYS \*stuck\*", "agent chết giữa chừng"),
        ("references/protocol.md", r"\*\*Trước bước 1\*\*", "so Status trước khi ghi"),
        ("references/protocol.md", r"Status write — cuối cùng, commit point", "Status ghi cuối cùng"),
        ("references/protocol.md", r"`review_round > run.max_review_rounds`.*\*\*escalate\*\*", "hết lượt review thì escalate"),
        ("references/protocol.md", r"round đã tính, không tăng lần nữa", "chạy lại sau crash không tăng round"),
        ("references/protocol.md", r"`author_association`.*untrusted", "không tin comment của người ngoài"),
        ("references/protocol.md", r"`agentflow-board context <REPO> --issue <n>` một lần đầu lượt", "đọc ticket một lần, phân trang trong lệnh"),
        ("references/protocol.md", r"không bao giờ merge staging vào nhánh ticket", "staging không chảy ngược vào PR"),
        ("references/sa-review.md", r"gỡ `changes_requested`, `qc_failed`", "SA ✅ gỡ label rework, kể cả của QC người"),
        ("references/dev-code.md", r"\*\*`draft=true`\*\*", "PR luôn draft"),
        ("agents/dev.md", r"WT bẩn", "resume sau crash"),
        ("skills/do/SKILL.md", r"áp bảng dispatch §3", "/do đi qua cùng bảng hành động"),
        ("references/dispatch.md", r"agentflow-board feedback <owner/repo> --summary", "hàng đợi soát góp ý trên PR"),
        ("references/dispatch.md", r"`in_qc` · `in_review` \| `A` \+ `pending` > 0 \| SYS \*feedback\*", "góp ý ở In Review / In QC cũng về DEV"),
        ("agents/dev.md", r"`agentflow-board context <REPO> --issue <n>`.*góp ý của người: `pending`", "DEV đọc góp ý ở mọi MODE"),
        ("references/dev-code.md", r"Mọi thread `pending`: `add_reply_to_pull_request_comment`", "mọi thread chờ đều được trả lời, không thì quay vòng"),
        ("agents/dev.md", r"`fb` \(của feedback", "DEV ghi fb sau khi xử lý"),
        ("references/dev-code.md", r"agentflow-style origin/<base>`", "DEV soát biểu thức bị bẻ dòng"),
        ("references/sa-review.md", r"agentflow-style origin/<base> origin/<branch>", "SA soát biểu thức bị bẻ dòng"),
        ("references/automation.md", r"\*\*Maestro trước\*\*", "Maestro là lựa chọn đầu cho mobile và web"),
        ("references/automation.md", r"Không dùng lệnh `\*WithAI`", "không gửi ảnh staging ra AI ngoài"),
        ("references/dev-code.md", r"\*\*Tự review trước khi push\*\*", "DEV tự review, tìm nơi gọi"),
        ("references/dev-code.md", r"bảng AC \(AC → file chính → TC → flow\)", "PR có bảng AC cho SA"),
        ("references/sa-review.md", r"`BEHIND` .*không phải lỗi", "chậm base không trả PR về DEV"),
        ("references/sa-review.md", r"\*\*luôn\*\* cả file rủi ro", "SA đọc file rủi ro dù không gắn AC"),
        ("references/sa-review.md", r"đường gây lỗi", "mục bug phải có đường gây lỗi"),
        ("references/dispatch.md", r"agentflow-board preflight`, chạy lại ngay trước mỗi lượt spawn", "mạng chặn push thì dừng trước khi tốn token"),
        ("references/dispatch.md", r"`SendMessage`.*\*\*một lần\*\*", "agent chạm maxTurns được làm nốt một lần trước khi blocked"),
        ("references/protocol.md", r"Không `run_in_background`, không poll bằng `sleep`/`until`", "lệnh nền làm agent chạy tiếp sau khi orchestrator đã kết luận; poll đọc lại cả context"),
        ("references/dev-code.md", r"Commit đầu tiên ⇒ push \+ mở draft PR ngay", "DEV push checkpoint sớm"),
        ("references/sa-design.md", r"Size \(trống thì tự ước lượng", "ticket thiếu Size vẫn qua DoR có kiểm"),
        ("references/sa-design.md", r"\*\*DoR\*\*", "SA chặn ticket chưa đủ trước khi thiết kế"),
        ("references/sa-design.md", r"`\[AF:SA\] design @", "SA viết thiết kế cho DEV"),
        ("references/sa-design.md", r"gắn `labels.agent`; Status giữ `ready`", "SA nhận ticket sau khi thiết kế"),
        ("references/sa-design.md", r"\*\*không\*\* gắn `labels.agent`", "SA hỏi PO thì chưa nhận ticket, /task sửa được"),
        ("references/sa-review.md", r"\*\*Đúng thiết kế\*\*", "SA review đối chiếu thiết kế"),
        ("references/sa-design.md", r"Code đọc ở `origin/<base>`", "SA thiết kế theo base, không theo checkout đang mở"),
        ("references/dev-code.md", r"chưa có `\[AF:SA\] design` ⇒ không code", "DEV không code khi chưa có thiết kế"),
        ("references/dev-code.md", r"\"Lệch thiết kế\"", "DEV ghi chỗ lệch thiết kế cho SA"),
        ("references/dispatch.md", r"không `A`, không assign người khác \| SA `MODE=design`", "SA thiết kế ticket Ready chưa ai nhận"),
        ("references/dispatch.md", r"`A` \+ state thiếu `design`.*SA `MODE=design`", "ticket cũ ở Ready không tốn một lượt DEV chỉ để abort"),
        ("references/dispatch.md", r"SA design giữ `ready` là đúng", "no-progress guard không chặn nhầm SA design"),
        ("skills/task/SKILL.md", r"\*\*Không đọc code\*\*", "PO không đưa kỹ thuật vào ticket"),
        ("skills/task/SKILL.md", r"gỡ luôn `labels.agent` để SA thiết kế lại", "AC đổi sau thiết kế thì SA thiết kế lại"),
        # 3.15 Chuẩn AC: không đo lường ở ticket; phần đếm được nằm ở `agentflow-board ac-lint`
        ("skills/task/SKILL.md", r"\*\*Chuẩn AC\*\*", "ticket có chuẩn AC để agent làm xong không phải đoán"),
        ("skills/task/SKILL.md", r"ac-lint --type <type> --body-file -", "/task lint bản nháp trước khi trình"),
        ("skills/task/SKILL.md", r"`agentflow-board ac-lint <owner>/<repo> --issue <n>` không `errors`", "cổng Ready cần lint không lỗi"),
        ("references/sa-design.md", r"`agentflow-board ac-lint <REPO> --issue <n>`.*có `errors`", "SA DoR chặn AC mơ hồ"),
        ("references/sa-design.md", r"`warnings` của ac-lint", "thiếu phủ trạng thái là điểm mơ hồ theo clarify, không kẹt ticket cũ"),
        ("skills/run/SKILL.md", r"dòng khớp \*\*đầu tiên\*\*", "--only không rơi xuống dòng sau của bảng"),
        # 3.0: SA thiết kế (rủi ro + test case) → DEV code + automation + staging → SA review → QC người khi cần
        ("references/sa-design.md", r"\*\*Rủi ro\*\*", "SA đánh giá rủi ro lúc thiết kế"),
        ("references/sa-design.md", r"\*\*Test case\*\* \(bảng", "SA lập test case cần kiểm chứng"),
        ("references/sa-review.md", r"head ≠ `test_sha` ⇒ \*\*không review\*\*: ❌", "SA không review head chưa chạy flow trên staging"),
        ("references/sa-review.md", r"escalate: `· escalated`", "escalate thì dừng chain, không spawn DEV ngay"),
        ("agents/dev.md", r"\*\*Giao SA chốt\*\* \(mọi flow liên quan pass trên head PR", "không ghi test_sha cho head chưa chạy flow"),
        ("agents/dev.md", r"kể cả khi merge `Already up to date`", "resume sau khi chết lúc chờ pipeline vẫn chờ deploy"),
        ("references/dev-verify.md", r"Bash `timeout: 170000`", "lệnh chờ pipeline xong trước mốc 180 giây harness đẩy nền"),
        ("references/protocol.md", r"`\[AF:DEV\] fixed\|reply` mới hơn", "DEV trả lời không sửa code vẫn là vòng mới"),
        ("references/sa-review.md", r"unit/mock test mới mà `CLAUDE.md` không bắt buộc", "plugin không viết mock test"),
        ("references/sa-review.md", r"\*\*Có mục \(có nội dung\) chưa tick\*\* ⇒ state `stage: in_qc`", "còn QC tay thì chờ QC người"),
        ("references/sa-review.md", r"gắn `qc_manual`; Status → `in_qc`", "SA gắn qc_manual khi giao QC người"),
        ("references/sa-review.md", r"\*\*Không có\*\* ⇒ state `stage: ready_to_merge`.*\*\*`--draft false`\*\*", "không có QC tay thì SA undraft"),
        ("agents/dev.md", r"\|\| \{ echo MERGE_CONFLICT", "conflict dừng khối deploy"),
        ("agents/dev.md", r"Không bao giờ merge staging vào nhánh ticket", "DEV không đưa code ticket khác vào PR"),
        ("agents/dev.md", r"Runner chờ pipeline, build app, chạy flow; lượt code giao review ngay", "agent không poll pipeline: runner nền chờ (người dùng chọn 2026-12-12)"),
        ("references/automation.md", r"không chờ release mobile", "không chờ release mobile của bản QC"),
        ("agents/dev.md", r'merge --no-ff --no-edit -m "af: deploy <branch> \[skip ci\]"', "push staging không tự chạy CI"),
        ("agents/dev.md", r"không bật ô build app \(flow mobile dùng bản build trên máy, QC người: `qc_release`", "flow của DEV không chờ build app trên CI"),
        ("agents/dev.md", r"Ô `wipe` \(kèm `--issue <n>`\).*exit 5.*dispatch không wipe", "wipe bị từ chối thì không xoá dữ liệu người khác"),
        ("agents/dev.md", r"Ô `wipe`.*theo mục Dữ liệu staging của thiết kế.*chỉ ở lần deploy đầu của lượt", "wipe theo SA, không lặp ở vòng sửa"),
        ("references/dev-verify.md", r"Tối đa `run.max_test_rounds` vòng", "vòng sửa test có trần"),
        ("references/dev-verify.md", r"\*\*Lỗi block\*\*.*`\[AF:DEV\] blocked`", "hết vòng thì ghi lỗi block lên issue"),
        ("agents/dev.md", r"gắn `blocked`, giữ Status, mention `people.po`", "lỗi block báo PO"),
        ("references/dev-code.md", r"không viết unit/integration test có mock", "plugin không viết mock test"),
        ("agents/dev.md", r"`test_sha: <head>`", "DEV ghi head đã test cho SA"),
        ("references/automation.md", r"\*\*Chọn flow liên quan\*\*.*Không chạy cả suite\.", "chỉ chạy flow liên quan, không cả suite"),
        ("references/sa-design.md", r"Không chọn cả suite", "regression không bao giờ là cả suite"),
        # 3.5 (người dùng chọn 2026-11-14): SA chốt regression, flow mới 1 + 2 lần, DEV tách lượt verify
        ("references/sa-design.md", r"\*\*Regression\*\* — flow có sẵn DEV chạy lại.*≤ `run.max_regression`", "SA chốt flow regression có trần"),
        ("references/sa-design.md", r"`only: web` \(chỉ chạm backend\) ⇒ chỉ flow web", "diff chỉ chạm backend thì regression chỉ trên web"),
        ("references/automation.md", r"đúng mục \*\*Regression\*\* của `\[AF:SA\] design`", "DEV chạy đúng danh sách SA chốt"),
        ("references/automation.md", r"Flow mới chạy 1 lần khi viết/sửa\. Lượt nền ở head giao đi: flow của ticket `--repeat-own 2`", "flow mới chạy 1 lần khi sửa, thêm lần lặp ở head giao đi"),
        ("references/sa-review.md", r"\*\*✅ code\*\*.*`RESULT: in_review · verify`", "phần chạy flow ở context mới"),
        ("references/dispatch.md", r"RESULT `verify` \(SA ✅ code\), dòng §3 DEV `MODE=verify` → như `deploying`", "lượt verify chỉ spawn khi flow nền xong (người dùng chọn 2026-12-12)"),
        ("references/dispatch.md", r"`agentflow-board finalize <owner/repo> --issue <n>`.*exit 4/lỗi ⇒ SA", "head không đổi từ ✅ code thì tự chốt, còn lại SA (người dùng chọn 2026-12-12)"),
        ("references/dispatch.md", r"SA ❌ → `agentflow-e2e stop --issue <n>`", "SA ❌ dừng flow nền, trả thiết bị"),
        ("references/protocol.md", r"`verify` = SA ✅ code, cần lượt DEV verify", "RESULT verify có nghĩa"),
        ("references/automation.md", r"không chờ release mobile", "mobile test bằng build local trỏ staging"),
        ("references/automation.md", r"Chỉ mở ảnh \(Read\) khi flow fail, cộng \*\*một\*\* ảnh cuối mỗi AC UI", "xem ảnh tiết kiệm token"),
        ("references/automation.md", r"\*\*QC tay\*\* \(chặn merge", "QC tay là cổng duy nhất của QC người"),
        ("references/automation.md", r"\*\*Đề xuất kiểm chứng thêm\*\* \(không chặn", "danh sách testcase cần kiểm chứng lại"),
        ("references/dispatch.md", r"`in_qc` \| `A` \+ `qc_failed` \(QC người fail\) \| SYS \*qc-failed\*", "QC người fail về DEV, kể cả khi qc_manual đã bị gỡ"),
        ("references/automation.md", r"QC tay \*\*luôn\*\* có `- \[ \] Xác nhận lại lỗi QC đã báo", "QC người báo fail thì kiểm lại trước merge (người dùng chọn)"),
        ("references/sa-review.md", r"`qc_round` > 0 mà QC tay thiếu mục xác nhận lại", "SA không cho rework sau QC fail bỏ qua QC người"),
        # 3.6: làm rõ yêu cầu trước khi tạo task / implement — auto tự chọn có căn cứ, ask cho người chọn rồi xác nhận
        ("references/sa-design.md", r"`CLARIFY: auto` ⇒ tự chọn.*căn cứ", "auto: SA tự quyết điểm mơ hồ và ghi căn cứ"),
        ("references/sa-design.md", r"`ask`/`ask-live` ⇒ làm theo `\$\{CLAUDE_PLUGIN_ROOT\}/references/sa-ask.md`", "ask: SA đưa phương án thay vì tự chọn"),
        ("references/sa-ask.md", r"\*\*không\*\* gắn `labels.agent`", "options chưa trả lời thì DEV không nhận ticket"),
        ("references/sa-ask.md", r"Cả hai gắn `needs_info` khi chờ người", "/do đứt giữa chừng thì /run không tự cho DEV làm"),
        ("references/clarify.md", r"Chưa xác nhận ⇒ không ghi ticket, DEV không bắt đầu", "ask: không làm khi người chưa xác nhận"),
        ("references/clarify.md", r"Cổng Ready \(§6\) vẫn hỏi PO", "auto /task vẫn không tự đưa ticket ra khỏi Backlog"),
        ("references/clarify.md", r"\"Dừng ở đây\" ⇒ giữ \(thiếu thì gắn\) `needs_info`", "dừng ở cổng xác nhận thì /run không tự cho DEV làm"),
        ("references/dispatch.md", r"ask mà `plan` thiếu/`options` \| SA `MODE=design`", "ask: ticket đã thiết kế bằng auto vẫn qua cổng xác nhận"),
        ("references/dispatch.md", r"`plan: confirm`.*SYS \*confirmed\* → DEV `MODE=new`", "ask: DEV chỉ bắt đầu sau xác nhận"),
        ("skills/do/SKILL.md", r"trừ cổng ask ở điểm 9", "/do được hỏi ở cổng ask"),
        # 3.8: a ticket's work starts from origin/<base>; the main checkout is the person's and changes branch at any time
        ("references/protocol.md", r"\*\*Không dùng checkout chính\*\*.*Không tạo/đổi nhánh local", "agent không đọc code/luật ở nhánh người đang mở"),
        ("references/protocol.md", r"`git -C <wt> push origin HEAD:refs/heads/<branch>`", "worktree detached push bằng refspec đầy đủ"),
        ("agents/dev.md", r"`agentflow-base worktree <n> --branch <branch> --sync-base`", "DEV làm trong worktree từ origin, không nhánh local, base mới nhất"),
        ("agents/dev.md", r"`base_sync`: `merged` ⇒ push.*`conflict` ⇒ theo `next`", "base đi tiếp được merge vào nhánh, conflict DEV giải"),
        ("references/protocol.md", r"\*\*Đồng bộ base\*\*: lượt DEV có code merge `origin/<base>` mới nhất.*không rebase", "nhận lại ticket luôn trên base mới"),
        ("references/dispatch.md", r"`agentflow-base drift --branch <branch>` có `conflict` \| SYS \*sync\* → DEV `MODE=resume`", "conflict gỡ trước, không tốn SA review chỉ để nói sync"),
        ("references/sa-review.md", r"merge `origin/<base>` ⇒ không phán phần base: `git log -p --no-merges.*--remerge-diff", "review lại không đọc phần base kéo vào"),
        ("skills/do/SKILL.md", r"## Nhận lại ticket đã làm\n\nState có `design`/`pr` ⇒ trước chain: `agentflow-base drift", "gọi lại /do in kế hoạch nhận lại, đo base trước"),
        ("references/dev-code.md", r"Project skill `\$WT/\.claude/skills/", "luật của repo theo nhánh ticket, không theo checkout chính"),
        ("references/dispatch.md", r"`agentflow-base clean --issue <n>…`", "dọn worktree không mất commit chưa push"),
        ("skills/init/SKILL.md", r"git rev-parse --git-common-dir\)/info/exclude", "init không sửa .gitignore của project"),
        # 3.8: several tickets in Ready — a freed slot is filled at once; parallel DEVs share staging and the device
        ("skills/run/SKILL.md", r"dừng hay `deploying` ⇒ slot trống, lấp ngay, không chờ agent khác xong", "slot trống không chờ cả lô xong"),
        ("references/dispatch.md", r"run_in_background=<true khi parallel > 1>", "song song thật: spawn thường chặn orchestrator tới khi xong"),
        ("references/dispatch.md", r"slot trống thì lấp ngay", "song song theo slot, không theo lô"),
        ("references/automation.md", r"`run --install`.*`queued` = DEV khác đang giữ thiết bị", "một thiết bị một ticket một lúc"),
        ("references/automation.md", r"Head staging đổi so với lúc bắt đầu chạy.*không tính vòng", "ticket khác deploy giữa chừng không thành vòng sửa/blocked"),
        ("references/engineering.md", r"Đổi state/vòng đời của một luồng ⇒ liệt kê mọi lối vào/ra", "tự review bắt lỗi sót lối vào/ra (review ❌ hay gặp nhất)"),
        # 3.9: /agentflow:checklist (3.22: /agentflow:audit-improve) — experts find evidence, the person picks, tickets land in Backlog
        ("skills/audit-improve/SKILL.md", r"Không đưa ticket ra khỏi Backlog khi người chưa xác nhận", "audit không tự đưa việc vào pipeline"),
        ("skills/audit-improve/SKILL.md", r"Không assign, không ghi Status nào khác `backlog`", "ticket của audit chờ PO chốt"),
        ("skills/audit-improve/SKILL.md", r"\*\*ask\*\*: AskUserQuestion \"Lên ticket cho mục nào", "ask: người chọn mục trước khi tạo ticket"),
        ("skills/audit-improve/SKILL.md", r"Sổ phát hiện", "lần sau nhớ mục đã có, báo tái phát (GitHub là nơi duy nhất giữ trạng thái)"),
        ("skills/audit-improve/SKILL.md", r"\*\*không nuốt lỗi\*\*", "ghi lỗi giữa chừng thì dừng và báo"),
        ("skills/audit-improve/SKILL.md", r"run_in_background=true", "các lăng kính chạy song song"),
        ("agents/audit.md", r"\*\*Bằng chứng trước kết luận\*\*", "không phát hiện nào không có bằng chứng"),
        ("agents/audit.md", r"`agentflow-audit findings <OUT>`: exit 0", "file phát hiện đúng dạng trước khi trả về"),
        ("agents/audit.md", r"không thao tác không hoàn tác được trên staging", "audit không làm hỏng dữ liệu staging"),
        ("references/audit-qa.md", r"`--issue 0` = audit", "lượt chạy của audit tách khỏi ticket"),
        ("references/audit-qa.md", r"≤ 25 lần chạy flow, ≤ 40 ảnh", "chạy và soi ảnh có trần token"),
        # 3.14: whole product, every role, a panel that tests together, a coverage map that grows each run
        ("skills/audit-improve/SKILL.md", r"agentflow-audit map", "kiểm kê toàn sản phẩm trước khi test"),
        ("skills/audit-improve/SKILL.md", r"agentflow-improve plan .*--out \"\$OUT_DIR\"", "plan.json: xác minh lỗi đã đóng, ưu tiên vùng đổi/chưa test"),
        ("skills/audit-improve/SKILL.md", r"\*\*Đợt 2 — hội chẩn\*\*", "UI/UX, Product, Engineering đọc bằng chứng của qa"),
        ("skills/audit-improve/SKILL.md", r"agentflow-improve record .*--run \"\$OUT_DIR/coverage.md\" --tickets <id>=#<n>",
         "Bản đồ phủ + Sổ phát hiện ghi lên issue chiến dịch"),
        # 3.22: one state for the audit; KNOWN is a file the orchestrator does not retype; SA/DEV stay autorun's when it runs
        ("skills/audit-improve/SKILL.md", r"KNOWN: <OUT_DIR>/known.md", "KNOWN là file, không chép lại vào prompt của 4 agent"),
        ("skills/audit-improve/SKILL.md", r"## 3. Pipeline: chỉ khi `PLAN.pipeline`", "lượt audit không chạy SA/DEV khi autorun đã cài"),
        ("skills/audit-improve/SKILL.md", r"\*\*auto\*\*, và mọi `tick`: lấy mục cao \+ vừa", "tick không người tự lấy mục cao + vừa"),
        ("agents/audit.md", r"\*\*Hội chẩn\*\*.*- extends: qa:F<k>", "chuyên gia thêm góc nhìn vào mục của qa"),
        ("references/audit-qa.md", r"\*\*Bị chặn\*\*", "role không được phép phải bị chặn ở cả UI lẫn API"),
        ("references/audit-qa.md", r"\*\*verify #n\*\*", "lỗi đã đóng được chạy lại"),
        ("references/audit-ux.md", r"chỉ dùng token và component đang có", "ý đẹp hơn bám hệ thiết kế"),
        ("references/audit-ux.md", r"Mục chỉ dựa trên mốc lĩnh vực ⇒ Improvement, không bao giờ Bug", "gu của app khác không thành Bug"),
        ("references/audit-ux.md", r"chỉ vùng có ô `✓`/`✗`/`⛔` trong `COVER`", "chỉ chấm mức vùng có ảnh của lượt này"),
        ("references/audit-ux.md", r"không gửi tên sản phẩm, code, dữ liệu nội bộ", "tìm app làm mốc không lộ dữ liệu của repo"),
        ("references/audit-ux.md", r"`agentflow-audit findings` từ chối mức lệch", "mức sẵn sàng theo rubric, kiểm bằng code"),
        ("skills/audit-improve/SKILL.md", r"agentflow-audit ready --map", "đếm dấu vết prototype, design system, asset trước khi ux xem ảnh"),
        ("references/audit-arch.md", r"\*\*Nguyên nhân gốc\*\*", "Engineering lần lỗi của qa tới code"),
        ("references/audit-qa.md", r"có thể do ticket đang làm", "lỗi của ticket chưa merge không thành bug của sản phẩm"),
        ("references/audit-arch.md", r"Số đo chỉ nói \*\*chỗ cần đọc\*\*", "radar không thay cho đọc code"),
        ("references/audit-product.md", r"không gửi tên khách hàng, code, dữ liệu nội bộ", "WebSearch không lộ dữ liệu của repo"),
        ("references/audit-product.md", r"`Chưa rõ: <câu hỏi> \(đề xuất", "PO chốt con số agent đề xuất"),
        # 3.11: a parent and its sub-issues run as one ticket; staging releases what the diff ships, the QC build on In QC
        ("references/dispatch.md", r"agentflow-board group <owner/repo>.*`in_group`.*bỏ qua", "sub của nhóm không bị nhận riêng"),
        ("references/dispatch.md", r"agentflow-board group-sync <owner/repo> --issue <n>", "Status của sub theo cha"),
        ("references/dispatch.md", r"SA trả `in_qc · waiting_human` ⇒ SYS \*qc-build\*", "bản app cho QC người chỉ khi ticket sang In QC"),
        ("references/dispatch.md", r"\*qc-build\*.*--qc --issue <n>", "orchestrator phát bản QC theo qc_release DEV ghi"),
        ("agents/dev.md", r"agentflow-board dispatch <REPO>`.*tự bỏ qua.*`agentflow-board workflows <REPO>`.*`--on <ô>`", "DEV đọc ô của workflow rồi tự quyết theo task"),
        ("agents/dev.md", r"`qc_release: <ô \| —>` \(`automation.md` §Kiểm chứng lại\)", "DEV quyết bản cài cho QC tay"),
        # 3.12: deploy only what staging lacks, app for a person's QC only when an item needs the app, never the whole suite
        ("references/dev-verify.md", r"Khởi chạy đủ bộ ở head mới \(không có gì phải build ⇒ không deploy\)", "vòng sửa không deploy lại khi chỉ đổi flow, app, doc"),
        ("references/automation.md", r"\*\*Bản cài cho QC\*\*.*thiết bị thật.*chỉ nền tảng đó\. Còn lại `—`", "bản app cho QC chỉ khi có mục phải làm trên app"),
        ("references/automation.md", r"ghi nơi test: web · app `<nền tảng>`", "case tay ghi nơi test"),
        ("references/sa-design.md", r"\*\*Dữ liệu staging\*\*: giữ, hoặc wipe", "SA chốt có xoá dữ liệu staging không"),
        ("references/sa-review.md", r"`qc_release` lệch mục QC tay", "SA soát bản cài QC DEV chọn"),
        ("references/dev-verify.md", r"`stalled` ⇒ \*\*Staging không do ticket\*\*, vẫn kẹt ⇒ `\[AF:DEV\] blocked`", "dispatch không chạy gì: tự gỡ rồi báo người, không chờ mãi"),
        ("agents/dev.md", r"`deploy_wait` ≠ `false` \(kể cả khi merge `Already up to date`\) ⇒ `--after-deploy", "lượt verify không chờ pipeline không có"),
        ("references/sa-design.md", r"nhóm: `group: <sub gộp>`", "SA chốt tập sub của nhóm"),
        ("references/sa-design.md", r"DoR, Size xét từng sub", "nhóm lớn vẫn qua DoR theo từng sub"),
        ("skills/task/SKILL.md", r"chỉ Ready khi PO chọn làm chung một PR", "cha chỉ vào pipeline khi PO chốt làm chung"),
        ("skills/do/SKILL.md", r"`in_group` ⇒ dừng", "/do không làm riêng sub của nhóm"),
        ("skills/do/SKILL.md", r"group <owner/repo> --issue <n> --subs", "/do biết sub nào còn gộp được"),
        ("skills/do/SKILL.md", r"\*\*\"Chung một PR \(Recommended\)\"\*\*", "/do #cha đề xuất chung một PR, đứng đầu"),
        ("skills/do/SKILL.md", r"Chọn chung = PO xác nhận cổng Ready của cha ⇒ SYS \*grouped\*", "gộp chỉ khi người chọn"),
        ("references/dispatch.md", r"mỗi SYS transition \(cả \*done\*; \*grouped\* tự làm\) ⇒ `agentflow-board group-sync", "sub theo Status cha mọi transition"),
        ("references/protocol.md", r"DEV code hết các sub, rồi \*\*một\*\* lượt automation", "nhóm: code hết rồi mới gom automation"),
        ("references/sa-design.md", r"`Lượt 1\.\.k-1` chỉ code, theo sub.*`Lượt k: Automation`", "SA chia lượt nhóm: code theo sub, automation cuối"),
        ("references/dev-code.md", r"lượt code chỉ code \+ gắn id.*lượt `Automation` viết flow mọi TC của cả nhóm", "DEV không viết flow ở lượt code của nhóm"),
        # 3.13 (người dùng chọn 2026-11-26/27): SA review code trước staging, cổng chất lượng, DEV chia lượt, orchestrator chờ pipeline
        ("agents/dev.md", r"§1–§6, §7 \*\*Khởi chạy\*\*, §8 giao review code — không chờ flow", "deploy + flow nền song song SA review code (người dùng chọn 2026-12-12)"),
        ("agents/dev.md", r"\*\*Giao review code\*\*.*`step: code`", "DEV giao SA review code"),
        ("references/sa-review.md", r"`final` mà head ≠ `test_sha` ⇒ không review: state `step: verify`", "SA không chốt head chưa chạy flow, không tính round"),
        ("references/sa-review.md", r"Review lại và `final`: chỉ diff mới", "chốt chỉ soát phần đổi sau ✅ code"),
        ("references/dispatch.md", r"`in_review` \| `A` \+ state `step: verify`.*DEV `MODE=verify`", "verify chạy ở In Review sau ✅ code"),
        ("references/dispatch.md", r"DEV verify giữ `in_review`: state phải có `step: final`", "no-progress guard không chặn nhầm DEV verify"),
        ("references/dispatch.md", r"SA: `high`, trừ design và review lần đầu \(`step: code`/thiếu, `review_round` 0\) của ticket rủi ro",
         "SA xhigh chỉ ở design và review lần đầu của ticket rủi ro (người dùng chọn 2026-12-12, 2026-12-18)"),
        ("references/dispatch.md", r"DEV: `new`/`resume` ticket rủi ro ⇒ `xhigh`; `verify` sau `agentflow-e2e wait` exit 0 \(mọi flow pass\) ⇒ `medium`",
         "DEV xhigh ở code rủi ro, medium khi verify mọi flow pass (người dùng chọn 2026-12-18)"),
        ("references/sa-design.md", r"`risk` \(`high` khi Size thuộc 2 mức lớn nhất, ≥ 2 surface, nhóm, chạm auth",
         "một định nghĩa ticket rủi ro cho mọi effort"),
        ("references/sa-design.md", r"state \(chỉ sửa\) `design: <sha>`, `risk` \(`high` khi", "SA ghi risk để orchestrator chọn effort"),
        # 3.18 (người dùng chọn 2026-12-18): autopilot theo ticket, mọi cổng quyết định; QC tay, merge vẫn của người; staging do DEV tự gỡ
        ("references/clarify.md", r"Theo \*\*từng ticket\*\*: state `autopilot: on`.*Ticket khác vẫn hỏi", "autopilot chỉ cho ticket người bật"),
        ("references/clarify.md", r"có option cuối \"Tự quyết theo đề xuất\"", "mọi câu hỏi về ticket có option tự quyết"),
        ("references/autopilot.md", r"QC tay, merge, escalate \(protocol §7\) vẫn của người", "autopilot không bỏ QC tay, merge, escalate"),
        ("skills/task/SKILL.md", r"Mọi AskUserQuestion của lệnh này có option cuối \*\*\"Tự quyết theo đề xuất\"\*\*", "/task có option tự quyết"),
        ("skills/do/SKILL.md", r"mọi câu có option cuối \"Tự quyết theo đề xuất\"", "/do có option tự quyết"),
        ("references/dispatch.md", r"`agentflow-board unblock <owner/repo>`", "ticket chờ #m tự chạy tiếp khi #m đóng"),
        ("agents/dev.md", r'merge --no-edit -m "af: sync <base> \[skip ci\]" origin/<base>', "staging theo kịp base trước khi merge ticket"),
        ("references/dev-verify.md", r"\*\*Staging không do ticket\*\*.*references/staging\.md", "DEV tự gỡ staging không do ticket"),
        ("references/staging.md", r"draft PR vào `<base>`.*Người merge PR đó", "PR sửa staging do người merge"),
        ("references/automation.md", r"Flow của ticket không bao giờ `Đỏ sẵn`", "Đỏ sẵn chỉ cho flow Regression"),
        ("skills/audit-improve/SKILL.md", r"Ngoài `promote`, không ticket nào rời Backlog: người kéo",
         "audit-improve chỉ đưa ra khỏi Backlog ticket khớp luật người bật (DESIGN-NOTES §Non-goals)"),
        ("skills/audit-improve/SKILL.md", r"Không tự cài", "lịch launchd do người cài"),
        ("references/dev-code.md", r"\*\*Đỏ trước\*\*.*`agentflow-e2e run --baseline`", "flow mới phải fail trên bản chưa có thay đổi"),
        ("references/automation.md", r"\*\*Đỏ trước\*\*.*`skipped`", "đỏ trước tự bỏ qua khi bản đó đã có thay đổi"),
        ("references/dev-code.md", r"`agentflow-board precheck <REPO> --issue <n> --pr <m>` phải exit 0", "cổng máy móc trước review"),
        ("references/engineering.md", r"AC đổi định dạng, đơn vị, chuỗi ⇒ Grep mọi nơi hiển thị", "review ❌ hay gặp: sót nơi hiển thị"),
        ("references/sa-design.md", r"\*\*Bản đồ code\*\*", "SA ghi bản đồ code để DEV khỏi dò lại"),
        ("references/sa-design.md", r"chia `Lượt 1\.\.k`", "ticket lớn chia lượt DEV"),
        ("references/dev-code.md", r"`RESULT: in_progress · continue`", "DEV dừng sau mỗi lượt, context mới cho lượt kế"),
        ("references/dispatch.md", r"RESULT `continue`.*spawn ngay DEV `MODE=resume`", "orchestrator nối lượt kế"),
        ("references/dev-verify.md", r"`RESULT: in_review · deploying`", "DEV không ngồi chờ pipeline khi không build trên máy"),
        ("references/dispatch.md", r"\*\*danh sách chờ flow\*\*.*lấy slot kế trước ticket khác", "orchestrator chờ flow nền, ticket có kết quả được ưu tiên"),
        ("agents/dev.md", r"Bỏ khối dưới khi state `deploy_sha` đã chứa head PR", "verify gọi lại sau deploying không deploy lại"),
        # 3.17 (Claude chọn 2026-12-18 theo uỷ quyền của người dùng): phạm vi context và soát với context mới
        ("references/protocol.md", r"dàn ý \(`agentflow-base outline <ref> <path>…`", "đọc code: dàn ý rồi đoạn cần"),
        ("agents/dev.md", r"phải sửa code hay flow ⇒ đọc thêm `dev-code\.md`, `engineering\.md`", "lượt verify chỉ đọc kết quả flow: 11/19 lượt không sửa code"),
        ("references/protocol.md", r"`CLAUDE.md` đã nạp .* không đọc lại", "không đọc lại CLAUDE.md đã nạp"),
        ("references/sa-design.md", r"mọi file DEV sẽ tạo/sửa", "bản đồ code đủ để DEV không dò lại"),
        ("references/dev-code.md", r"\*\*Lượt soát\*\* \(state `risk: high`.*context mới, đọc như reviewer", "ticket rủi ro: DEV soát diff với context mới trước khi giao SA"),
        ("references/dev-code.md", r"\*\*Checkpoint context\*\* \(hook nhắc `\[AF:context\]`\)", "DEV quá ngân sách context thì chia lượt"),
        ("scripts/context-guard.py", r"dev-code\.md §6 Checkpoint context", "lời nhắc của hook trỏ đúng mục"),
        ("references/dispatch.md", r"Hai `continue` liền cùng head PR", "continue không tiến thì dừng"),
        # 3.19: một bộ nguyên lý UX cho người làm lẫn người chấm, chỉ nạp khi ticket có màn
        ("references/sa-design.md", r"Có màn ⇒ mục \*\*UX\*\* theo `\$\{CLAUDE_PLUGIN_ROOT\}/references/ux\.md` §SA", "SA thiết kế UX khi ticket có màn"),
        ("references/dev-code.md", r"Có UI ⇒ đọc `\$\{CLAUDE_PLUGIN_ROOT\}/references/ux\.md` §DEV", "DEV dựng và tự soát UI theo nguyên lý"),
        ("skills/task/SKILL.md", r"luồng theo `\$\{CLAUDE_PLUGIN_ROOT\}/references/ux\.md` §PO", "PO soát luồng có màn theo nguyên lý"),
        ("references/audit-ux.md", r"references/ux\.md`, soát mọi màn theo U1–U9", "lăng kính ux chấm bằng đúng nguyên lý lúc làm"),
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
        # 2026-11-29: a ticket says what the agent must make true, not how success is measured (/checklist keeps its lens).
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
    CASES = ["guard-force-push", "guard-secret-read", "sa-ask-options", "sa-dor-missing-ac", "sa-escalates", "sa-rejects"]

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
        if "`[AF:REVIEW]`: đọc như `[AF:SA]`" in table:  # 2.x name of the SA, still read on old tickets
            known |= {("REVIEW", e) for role, e in set(known) if role == "SA"}
        for rel in ["agents/%s.md" % a for a in AGENTS] + MODE_FILES + ["references/dispatch.md"] + ["skills/%s/SKILL.md" % s for s in SKILLS] + ["templates/board-readme.md", "bin/agentflow-board"]:
            legacy = {("QC", e) for e in ("✅", "❌", "?")} if rel == "bin/agentflow-board" else set()  # metrics of pre-3.0 tickets
            for role, events in re.findall(r"\[AF:(\w+)\] ([^\s`@#<\"…]+)", read(rel)):
                for event in events.split("|"):
                    if (role, event) in legacy:
                        continue
                    with self.subTest("%s: [AF:%s] %s" % (rel, role, event)):
                        self.assertIn((role, event), known)

    def test_audit_never_writes_github(self):
        tools = frontmatter("agents/audit.md")["tools"]
        self.assertIn("mcp__plugin_agentflow_github__*", tools)  # reads issues for the product lens
        self.assertIn('"audit"', read("scripts/guard.py"))  # … and the guard keeps it to reads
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
        dispatch = read("references/dispatch.md")
        self.assertIn("MODE=new", dispatch)
        for mode in ("new", "rework", "resume"):
            self.assertIn("`%s`" % mode, read("agents/dev.md"))
        self.assertIn("agentflow:<sa|dev>", dispatch)
        for agent, modes in (("sa", ("design", "review")),):
            for mode in modes:
                self.assertIn("%s `MODE=%s`" % (agent.upper(), mode), dispatch)
                self.assertIn("`MODE=%s`" % mode, read("agents/%s.md" % agent))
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

    def test_no_stale_claims(self):
        notes = read("DESIGN-NOTES.md")
        self.assertNotIn("isolation: worktree` truyền lúc spawn", notes)
        self.assertNotIn("hook không phân biệt role", notes)
        self.assertNotIn("CHANGELOG", "".join(read(p) for p in all_docs()))


if __name__ == "__main__":
    unittest.main()
