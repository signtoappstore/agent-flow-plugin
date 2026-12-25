#!/usr/bin/env python3
"""AgentFlow PreToolUse guard. Exit 2 blocks the tool call; stderr is shown to Claude.

Hard rules (DESIGN-NOTES.md §Non-goals): no PR approve, no branch merged through the API without a PR, no workflow run on
staging outside `agentflow-board dispatch` (it checks the branch, the declared workflows and who a wipe would hit), no
force-push or remote branch delete, no repo or package delete (the token has full scope), no push to protected branches
(the staging branch is not one; force-push stays blocked there too), no direct file write to staging via MCP, no
edit/read/print of forbidden (secret) paths, no secret value in a tool call.
Only the main session merges a PR and re-runs or cancels a run by itself (`block_agents`); a subagent, of the flow or not,
does neither, and re-runs staging through `agentflow-board rerun|cancel`, which keeps the re-run cap.
The main session and DEV may run any other workflow (`gh workflow run <file>.yml`, the MCP `run_workflow`) and create
releases; the workflow is named by its file and the ref written out, so that a staging run is recognised.
Role rules apply inside an agentflow subagent, read from `agent_type` of the hook payload: SA reads and designs, changes
no file and pushes nothing; DEV writes only in its worktrees `af-<n>`, `af-<n>-fix` and `af-<n>-staging`, pushes
staging only from that staging worktree and nothing else from it, never merges staging into its branch, never undrafts.
Audit (/agentflow:audit-improve) reads like the SA, writes scratch only in its worktree `af-audit` or outside the repo, and
changes nothing on GitHub: the command files the tickets its editor grouped (`agentflow-improve file`).

Active only for paths inside a repo that has agentflow.yaml at its root. Commands are parsed, wrappers and nested
scripts unwrapped; what cannot be read statically (a script written and run later, `make deploy`, decoded payloads)
stays out of reach — best effort, not a security boundary.

AGENTFLOW_GUARD=secrets (env, e.g. `env` of ~/.claude/settings.json) keeps only the secret rules and what protects them
(`block_always`); every other rule, role and claim rules included, is off. The person sets it, per machine.
"""

import fnmatch
import glob
import json
import os
import re
import shlex
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import afconfig  # noqa: E402
import claims  # noqa: E402
import shellparse  # noqa: E402

LITERAL = shellparse.LITERAL_DOLLAR
SECRET_WORD = r"TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY"
# `${X:+set}` only says whether X is set.
SECRET_VAR = re.compile(r"\$\{?([A-Z0-9_]*(?:%s)[A-Z0-9_]*)(?![A-Z0-9_])(?!:?\+)" % SECRET_WORD)
ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(\+?)=(.*)$", re.S)
VAR_DEFAULT = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):?[-=]([^}]*)\}")
VAR_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
BRACES = re.compile(r"\{([^{}\s\"':$]*,[^{}\s\"':$]*)\}")
PROC_ENV = re.compile(r"^/proc/[^/]+/environ$")
# These substitutions name the current branch, whatever it is: safe to read as HEAD.
CURRENT_BRANCH = re.compile(r"\$\(git (branch --show-current|rev-parse --abbrev-ref HEAD|symbolic-ref --short HEAD)\)")
DYNAMIC = re.compile(r"[$`]")
DYNAMIC_RISK = re.compile(r"\b(push|merge|approve|rerun|workflow|credential)\b|--force")

# Commands that run another command: name → (options taking a value, positionals before the command).
WRAPPERS = {
    "command": ((), 0), "builtin": ((), 0), "nohup": ((), 0), "time": (("-f", "-o"), 0), "caffeinate": (("-t", "-w"), 0),
    "setsid": ((), 0), "unbuffer": ((), 0), "chronic": ((), 0), "exec": (("-a",), 0),
    "timeout": (("-k", "--kill-after", "-s", "--signal"), 1), "gtimeout": (("-k", "--kill-after", "-s", "--signal"), 1),
    "nice": (("-n", "--adjustment"), 0), "ionice": (("-c", "-n", "-p"), 0), "stdbuf": (("-i", "-o", "-e"), 0),
    "env": (("-u", "--unset", "-C", "--chdir"), 0), "flock": (("-w", "-E"), 1), "watch": (("-n", "--interval"), 0),
    "sudo": (("-u", "-g", "-h", "-p", "-C", "-r", "-t", "-T", "-U", "-D"), 0), "doas": (("-u", "-C"), 0),
    "xargs": (("-I", "-n", "-P", "-L", "-s", "-E", "-d", "-a", "-J", "-R", "-S"), 0), "parallel": (("-j", "-S"), 0),
}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "ash", "fish"}
SHELL_VALUE_FLAGS = {"-o", "-O", "--rcfile", "--init-file"}
INTERPRETERS = re.compile(r"^(python[0-9.]*|pypy[0-9.]*|node|nodejs|deno|bun|ruby|perl|php|lua|osascript)$")
PLUGIN_SECRET = re.compile(r"\$\{?(GITHUB_TOKEN|GH_TOKEN|TELEGRAM_BOT_TOKEN|FIGMA_TOKEN)\b")
PLUGIN_SECRET_HOSTS = re.compile(r"^(https?://)?([\w.-]+\.)?(github\.com|githubusercontent\.com|githubcopilot\.com|telegram\.org|figma\.com)([/:?]|$)")
CODE_FLAG = re.compile(r"^(-[a-zA-Z]*[ceEpr]|--eval|--print|--command)$")
# Commands that may name a secret path without showing its content: metadata, and runners that hand the file to a process.
PATH_SAFE = {"ls", "stat", "test", "[", "[[", "touch", "rm", "mkdir", "chmod", "chown", "echo", "printf", "print", "source",
             ".", "for", "case", "select", "cd", "pushd", "popd", "export", "unset", "which", "type", "du", "realpath",
             "dirname", "basename", "true", "false", "find", "fd", "agentflow-settings", "agentflow-board", "agentflow-journal",
             "agentflow-notify", "agentflow-e2e", "flutter", "dart", "dotenv", "dotenvx", "env-cmd", "docker", "docker-compose", "podman",
             "pnpm", "npm", "yarn", "npx", "make", "just", "task", "tree", "eslint", "prettier"}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "jq", "yq", "sed", "gsed", "awk", "gawk"}
PATTERN_FLAGS = ("-e", "--regexp", "-f", "--file")
COPIERS = {"cp", "scp", "rsync", "install"}
SKIP_VALUE_FLAGS = {"--env-file", "--exclude", "--ignore"}
FILE_FLAG = re.compile(r"file|input|data|upload|body|from|source|src|path")
# Commands that change the files they name; the role rules look at these too.
MUTATORS = {"rm", "rmdir", "touch", "mkdir", "chmod", "chown", "truncate", "tee"}

GIT_GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix", "--attr-source", "--config-env"}
GIT_READERS = {"show", "log", "diff", "blame", "annotate", "cat-file", "grep", "archive", "whatchanged", "add"}
GIT_CHANGERS = {"commit", "push", "merge", "rebase", "cherry-pick", "revert", "reset", "tag", "am", "apply", "update-ref", "clean",
                "rm", "mv", "restore", "stash", "filter-branch", "fast-import"}
GIT_BUILTIN = GIT_READERS | GIT_CHANGERS | {
    "status", "fetch", "pull", "switch", "checkout", "branch", "worktree", "rev-parse", "rev-list", "ls-files", "ls-remote",
    "ls-tree", "remote", "config", "init", "clone", "symbolic-ref", "merge-base", "check-ignore", "describe", "shortlog",
    "show-ref", "for-each-ref", "name-rev", "credential", "version", "help", "read-tree"}
GIT_VALUE_FLAGS = {"-S", "-G", "--grep", "--author", "--committer", "-L", "--format", "--pretty", "--since", "--until", "-n", "-e"}
PUSH_VALUE_FLAGS = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
PUSH_DESTRUCTIVE = ("--force", "--force-with-lease", "--force-if-includes", "--mirror", "--delete", "--prune")
PUSH_EVERYTHING = ("--all", "--branches")
GH_FILE_FLAGS = {"--body-file", "-F", "--input"}
GIT_CONFIG_ENV = re.compile(r"^GIT_CONFIG(_COUNT|_PARAMETERS|_KEY_\d+|_VALUE_\d+|_GLOBAL|_SYSTEM|_NOSYSTEM)?$")
# Runners whose subcommand runs an arbitrary program: name → the subcommands that do ("" = the runner itself).
EXEC_RUNNERS = {"npx": ("",), "pnpx": ("",), "bunx": ("",), "pnpm": ("exec", "dlx"), "npm": ("exec",), "yarn": ("exec", "dlx"), "bun": ("x",),
                "uv": ("run",), "uvx": ("",), "poetry": ("run",), "pipenv": ("run",), "pipx": ("run",), "bundle": ("exec",), "mise": ("exec", "x"), "rtx": ("exec", "x")}
# A file a glob over names would hit if it hits secrets.
SECRET_PROBES = (".env", ".env.local", "server.pem", "server.key", "id_rsa", "id_ed25519")
EXEC_ENV = {"GIT_PAGER", "PAGER", "GIT_EDITOR", "EDITOR", "VISUAL", "GIT_SSH_COMMAND", "GIT_SEQUENCE_EDITOR", "GIT_EXTERNAL_DIFF"}
EXEC_CONFIG = re.compile(r"(pager(\.|$)|editor$|sshcommand$|external$|\.program$|helper$|hookspath$|fsmonitor$|askpass$)")
GIT_REMOTE_WRITERS = {"send-pack", "http-push"}
PATTERN_VALUE_FLAGS = {"-t", "-T", "-g", "--type", "--type-not", "--glob", "--iglob", "--include", "--exclude", "--exclude-dir", "-A", "-B", "-C", "-m", "--max-count", "--context"}
CODE_ATTACHED = re.compile(r"^-[a-zA-Z]*[ce](.+)$|^--(?:eval|print|command)=(.+)$", re.S)
GH_API_VALUE_FLAGS = {"-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "-q", "--jq", "-t", "--template",
                      "--input", "--hostname", "--cache", "-p", "--preview"}
GH_RUN_VALUE_FLAGS = {"-f", "--raw-field", "-F", "--field", "-r", "--ref"}

MSG_MERGE = "subagent không merge PR — người hoặc phiên chính merge."
MSG_MERGE_BRANCH = "không merge thẳng nhánh qua API (như push thẳng, không qua PR) — mở PR rồi `gh pr merge <n>`."
MSG_APPROVE = "agent không approve PR — post review với event=COMMENT."
MSG_DISPATCH = ("chạy workflow bằng lệnh `gh workflow run <file>.yml --ref <nhánh>` viết thẳng (không qua REST, repository_dispatch, code) để "
                "guard đọc được. Workflow của staging: `agentflow-board dispatch <owner/repo>`.")
MSG_STAGING_RUN = ("workflow của staging chỉ chạy qua `agentflow-board dispatch <owner/repo>`: lệnh đó giữ luật xoá dữ liệu, bản build QC và "
                   "run đang chạy.")
MSG_RERUN = ("subagent không rerun/cancel run ngoài staging. Trên staging: `agentflow-board rerun|cancel <owner/repo>`; ngoài staging báo "
             "phiên chính.")
MSG_RUN_WRITE = "agent không xoá log hay đổi run theo cách khác ngoài chạy, rerun, cancel."
MSG_REF = "agent không sửa/xoá ref, branch protection hay ruleset trên remote qua API."
MSG_TOKEN = "không in token — test sự tồn tại bằng `[ -n \"${VAR:-}\" ]`."
MSG_ENV = "không in toàn bộ env — có secret trong đó."
MSG_FORCE = "force-push / mirror / xoá nhánh trên remote bị cấm. Sync bằng `git merge` rồi push thường."
MSG_UNDRAFT = "chỉ lần chốt bằng code (`agentflow-board finalize`) hoặc orchestrator (QC người pass) mới undraft PR."
MSG_DRAFT = "PR luôn mở dạng draft: chưa qua test staging và chốt thì chưa được merge."
MSG_DESTROY = "agent không xoá repo hay package — token full scope làm được nhưng không lấy lại được; báo người nếu cần."
REPO_ROOT = re.compile(r"(^|/)repos/[^/\s]+/[^/\s?#]+/?(?=[\s?#]|$)")  # DELETE here deletes the repository itself
PACKAGES = re.compile(r"(^|/)(user|users/[^/\s]+|orgs/[^/\s]+)/packages/")

API_WRITES = [  # REST endpoints that must not receive a write
    (re.compile(r"/pulls/[^/\s]+/merge\b"), MSG_MERGE), (re.compile(r"/merges\b"), MSG_MERGE_BRANCH), (re.compile(r"/auto-merge\b"), MSG_MERGE),
    (re.compile(r"/dispatches\b"), MSG_DISPATCH), (re.compile(r"/actions/(runs|jobs)/[^/\s]+/(rerun|cancel|force-cancel)"), MSG_RERUN),
    (re.compile(r"/git/refs\b"), MSG_REF), (re.compile(r"/branches/[^/\s]+/protection\b"), MSG_REF), (re.compile(r"/rulesets\b"), MSG_REF),
]
GRAPHQL_BANNED = [
    (re.compile(r"\bmergeBranch\b"), MSG_MERGE_BRANCH),
    (re.compile(r"\b(mergePullRequest|enablePullRequestAutoMerge)\b"), MSG_MERGE),
    (re.compile(r"\b(updateRefs?|deleteRef|updateBranchProtectionRule|deleteBranchProtectionRule)\b"), MSG_REF),
    (re.compile(r"\b(addPullRequestReview|submitPullRequestReview)\b[\s\S]*\bAPPROVE\b"), MSG_APPROVE),
    (re.compile(r"\bdeletePackageVersion\b"), MSG_DESTROY),
]
APPROVE_EVENT = re.compile(r"event[\"':=\s]+APPROVE\b")
# Text rules for code handed to an interpreter (and the last resort when a command cannot be parsed).
CODE_BANNED = [
    (re.compile(r"\bgit\b[^\n]*\bpush\b[^\n]*(--force|--mirror|--prune|--delete|[\s\"',]-[a-zA-Z]*[fd]\b|[\s\"',]\+\S)"), MSG_FORCE),
    (re.compile(r"\bgh\b[^\n]*\bpr\b[^\n]*\bmerge\b"), MSG_MERGE),
    (re.compile(r"\bgh\b[^\n]*\bpr\b[^\n]*\breview\b[^\n]*(--approve|[\s\"',]-a\b)"), MSG_APPROVE),
    (re.compile(r"\bgh\b[^\n]*\bworkflow\b[^\n]*\brun\b"), MSG_DISPATCH), (re.compile(r"\bgh\b[^\n]*\brun\b[^\n]*\b(rerun|cancel)\b"), MSG_RERUN),
    (re.compile(r"\bgh\b[^\n]*\brepo\b[^\n]*\bdelete\b"), MSG_DESTROY),
    (re.compile(r"\bgh\b[^\n]*\bauth\b[^\n]*\btoken\b"), MSG_TOKEN),
    (re.compile(r"(?<!\bin )os\.environ(?!\s*(\.get\b|\[))|process\.env(?![.\[])"), MSG_ENV),
    (re.compile(r"(print|console\.log|puts|echo|write)[^\n]*(environ|process\.env|ENV\b|ENVIRON|getenv)[^\n]*(%s)" % SECRET_WORD), MSG_TOKEN),
    (re.compile(r"^\s*process\.env\.\w*(%s)\w*\s*$" % SECRET_WORD), MSG_TOKEN),
]
CODE_STRING = re.compile(r"[\"'`]([^\"'`\n]{1,300})[\"'`]")
RISKY_TEXT = re.compile(r"\b(push|merge|approve|dispatch|rerun|workflow|credential|environ|token|gh)\b|--force|\.env\b|settings\.local", re.I)
MCP_COMMAND_TOOL = re.compile(r"terminal|shell|bash|exec|run_command", re.I)
MCP_PATH_KEYS = ("path", "file_path", "filePath", "pathInProject", "absolute_path")


SECRETS_ONLY = os.environ.get("AGENTFLOW_GUARD") == "secrets"


def block_always(reason):
    sys.stderr.write("AgentFlow guard: " + reason + "\n")
    sys.exit(2)


def block(reason):
    """A rule of the flow. Returns when only secrets are guarded: the checks after it must still run."""
    if not SECRETS_ONLY:
        block_always(reason)


def block_agents(reason, session):
    """What the main session may do and a subagent, of the flow or not, may not."""
    if session.role or session.agent_id:
        block(reason)


def block_rule(reason, session):
    """A rule read from a table (API_WRITES, GRAPHQL_BANNED, CODE_BANNED)."""
    if reason in (MSG_MERGE, MSG_RERUN):
        block_agents(reason, session)
    elif reason in (MSG_TOKEN, MSG_ENV):
        block_always(reason)
    else:
        block(reason)


READ_ONLY = ("sa", "audit")  # roles that change no git ref, push nothing, run no workflow and create no release
ROLE_NAME = {"sa": "SA", "audit": "Audit", "dev": "DEV"}
# What the auditor may call: reads only. A list of reads, not of writes, so a tool the server adds later stays closed.
MAESTRO_DEVICE_TOOL = re.compile(r"^mcp__\w*maestro__(run|inspect_screen|take_screenshot)$")
DRIVE_STATES = os.path.join(os.environ.get("AGENTFLOW_E2E_TMP") or "/tmp", "af-*-drive", "*", "drive.json")
MSG_DEVICE = ("máy `%s` chưa giữ — `agentflow-e2e drive --issue <n> --name <tên> --dir <path surface> --open` trước, rồi gọi MCP maestro "
              "với đúng `device` lệnh đó trả (lượt chạy flow của ticket khác đang dùng máy thì chờ nó xong).")
AUDIT_MCP_SERVERS = re.compile(r"^mcp__\w*(github|figma)")  # what the audit only reads; other servers are open to it
AUDIT_MCP_READ = re.compile(r"^(get|list|search)_|_(read|get|list)$|^(get_me|whoami|create_session)$")
AUDIT_BOARD_READ = {"whoami", "inspect", "items", "milestones", "metrics", "checks", "repo", "group"}
AUDIT_GH_READ = {"list", "view", "status", "diff", "checks"}


# SA and DEV prompts are split by MODE (agents/<x>.md + references/<x>-<mode>.md): a spawn writes nothing that lasts
# (issue/PR write, board transition, commit) before it has read its MODE's procedure; a DEV commit also needs dev-code.md
# and engineering.md (verify reads them only to fix). A read-only mode (SA `check`, spawned by /agentflow:task) writes
# nothing at all. From the spawn's own transcript; cannot tell → let it through.
PROCEDURE = {"sa": {"design": "sa-design.md", "assist": "sa-assist.md", "check": "sa-check.md"},
             "dev": {"new": "dev-code.md", "rework": "dev-code.md", "resume": "dev-code.md", "verify": "dev-verify.md"}}
COMMIT_READS = ("dev-code.md", "engineering.md")
READ_ONLY_MODES = {"sa": ("check",)}
GITHUB_WRITE = re.compile(r"(add_issue_comment|issue_write|pull_request_review_write|create_pull_request|update_pull_request"
                          r"|add_reply_to_pull_request_comment|projects_write)$")
PLUGIN_REFS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "references")


def unread_procedure(session, commit=False):
    """(MODE of the spawn, procedure files it has not read yet); (None, []) when its transcript cannot tell."""
    path, agent = str(session.transcript or ""), str(session.agent_id or "")
    if session.role not in PROCEDURE or not path.endswith(".jsonl") or not re.match(r"^[\w-]+$", agent):
        return None, []
    need, read, mode_name = None, set(), None
    try:
        with open(os.path.join(path[:-len(".jsonl")], "subagents", "agent-%s.jsonl" % agent), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                entry = json.loads(line) if need is None or '"tool_use"' in line else {}
                content = (entry.get("message") or {}).get("content")
                if need is None and entry.get("type") == "user":
                    text = content if isinstance(content, str) else " ".join(b.get("text", "") for b in content or [] if isinstance(b, dict))
                    mode = re.search(r"\bMODE\s*[:=]\s*`?(\w+)", text)
                    mode_name = mode.group(1) if mode else None
                    need = [PROCEDURE[session.role].get(mode_name or "")] + list(COMMIT_READS if commit else [])
                for block_ in content if isinstance(content, list) else []:
                    if isinstance(block_, dict) and block_.get("type") == "tool_use":
                        read.update(re.findall(r"references/([\w-]+\.md)", json.dumps(block_.get("input"))))
    except (OSError, ValueError, AttributeError):
        return None, []
    return mode_name, [n for n in dict.fromkeys(need or []) if n and n not in read]


def check_procedure(session, commit=False):
    mode, missing = unread_procedure(session, commit)
    if mode in READ_ONLY_MODES.get(session.role, ()):
        block("%s `MODE=%s` chỉ đọc — không ghi GitHub, board hay commit; kết quả nằm trong câu trả lời, kết thúc bằng khối RESULT."
              % (ROLE_NAME[session.role], mode))
    if missing:
        block("chưa đọc quy trình của lượt này — Read cả file %s rồi làm lại bước đang dở theo đó (agents/%s.md)."
              % (", ".join("`%s`" % os.path.join(PLUGIN_REFS, n) for n in missing), session.role))


def role_of(data):
    kind = str(data.get("agent_type") or "")
    return kind.split(":", 1)[1] if kind.startswith("agentflow:") else None


def parent_dir(path):
    probe = os.path.dirname(path)
    while probe and not os.path.isdir(probe) and probe != os.path.dirname(probe):
        probe = os.path.dirname(probe)
    return probe


def name_of(word):
    return os.path.basename(word).lower()  # GIT runs git on a case-insensitive filesystem


class Scope:
    """agentflow.yaml in force for one repo."""

    def __init__(self, root, cfg):
        self.root, self.cfg = root, cfg
        self.main = afconfig.main_root(root) or root
        self.protected = afconfig.protected_branches(cfg, root)
        self.staging = afconfig.staging_branch(cfg)


class Session:
    def __init__(self, cwd, role):
        self.cwd, self.here, self.here_known, self.role = cwd, cwd, True, role
        self.vars, self.hard_only, self.depth, self._scopes = {}, False, 0, {}
        self.stack, self.dirs, self.previous, self.branches = [], [], cwd, {}
        self.transcript = None  # set by evaluate: gates AgentFlow to the person's own command (flow_allowed)
        self.session_id = None  # set by evaluate: whose claim a ticket is (scripts/claims.py)
        self.agent_id = None  # set by evaluate: the spawn whose transcript says what it has read (check_procedure)

    def scope(self, path=None):
        path = path or self.here
        root = afconfig.repo_root(path if os.path.isdir(path) else parent_dir(path))
        if not root:
            return None
        if root not in self._scopes:
            try:
                cfg = afconfig.load_config(root)
            except (ValueError, OSError):
                cfg = {}
            self._scopes[root] = None if cfg is None else Scope(root, cfg)
        return self._scopes[root]

    def abspath(self, path):
        return os.path.normpath(os.path.join(self.here, os.path.expanduser(path)))

    def secret_path(self, path):
        if not path or "\n" in path or "://" in path or len(path) > 1024:
            return False
        absolute = self.abspath(path)
        if PROC_ENV.match(absolute):
            return True
        scope = self.scope(parent_dir(absolute)) or self.scope(self.cwd)
        return bool(scope) and afconfig.is_forbidden(absolute, scope.root, scope.cfg)

    def write_denied(self, path):
        """Why this role may not change `path`, or None. Only subagents are limited; outside the repo nothing is."""
        if not self.role or DYNAMIC.search(path) or (not self.here_known and not path.startswith(("/", "~"))):
            return None  # `cd "$(mktemp -d)" && echo x > r.txt`: wherever that is, it cannot be judged
        absolute = self.abspath(path)
        resolved = os.path.realpath(absolute)
        plugin = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
        if re.search(r"/\.claude/(settings(\.local)?\.json|hooks/)", resolved) or resolved == plugin or resolved.startswith(plugin + os.sep):
            return "subagent không sửa settings/hook/plugin (`%s`)." % path
        scope = self.scope(parent_dir(absolute))
        if not scope or not (resolved == scope.main or resolved.startswith(scope.main + os.sep)):
            return None
        if os.path.basename(resolved) == afconfig.CONFIG_NAME:
            return "subagent không sửa/xoá `agentflow.yaml`."
        if self.role == "sa":
            return "SA chỉ review, không sửa file trong repo (`%s`)." % path
        if self.role == "audit" and not re.search(AUDIT_TREE, resolved):
            return "Audit chỉ ghi nháp trong worktree audit `.claude/worktrees/af-audit/` hoặc `/tmp` (`%s`)." % path
        if self.role == "dev" and not re.search(DEV_TREE, resolved):
            return "DEV không sửa file ngoài worktree của mình (`%s`)." % path
        return None

    def in_staging_worktree(self, path):
        return re.search(STAGING_TREE, os.path.realpath(self.abspath(path))) is not None

    def in_dev_worktree(self, path):
        return re.search(DEV_TREE, os.path.realpath(self.abspath(path))) is not None


DEV_TREE = r"/\.claude/worktrees/af-\d+(-staging|-fix)?(/|$)"
STAGING_TREE = r"/\.claude/worktrees/af-\d+-staging(/|$)"
AUDIT_TREE = r"/\.claude/worktrees/af-audit(/|$)"
BRANCH_WRITERS = {"-d", "-D", "--delete", "-f", "--force", "-m", "-M", "--move", "-c", "-C", "--copy", "-u", "--set-upstream-to",
                  "--unset-upstream", "-t", "--track", "--edit-description"}
BRANCH_LISTERS = {"-l", "--list", "-a", "--all", "-r", "--remotes", "--contains", "--no-contains", "--merged", "--no-merged",
                  "--points-at", "--show-current", "--format", "--sort", "-v", "-vv", "--verbose"}


def branch_write(sub, args):
    """`git branch` that creates, moves, deletes or retargets a branch, not one that lists them."""
    if sub != "branch":
        return False
    flags = {a.split("=", 1)[0] for a in args if a.startswith("-")}
    words = [a for a in args if not a.startswith("-")]
    return bool(flags & BRANCH_WRITERS) or (bool(words) and not flags & BRANCH_LISTERS)


def local_branch(sub, args, workdir, known):
    """A command that creates a local branch or attaches a worktree to one. The ticket's worktree is detached: a local
    branch can be the person's own (`git switch feat/7-x` attaches to it, and commits then move it) or collide with
    the branch they check out."""
    flags = {a.split("=", 1)[0] for a in args if a.startswith("-")}
    words = [a for a in args if not a.startswith("-")]
    if sub == "worktree":
        return words[:1] == ["add"] and bool(flags & {"-b", "-B", "--orphan"})
    if sub == "switch":
        return not flags & {"-d", "--detach"}
    if sub != "checkout" or "--" in args or flags & {"-d", "--detach"}:
        return False
    if flags & {"-b", "-B", "--orphan", "-t", "--track"}:
        return True
    name = words[0] if words else ""
    return bool(name) and known and any(afconfig.git(["rev-parse", "--verify", "-q", ref + name], cwd=workdir)
                                        for ref in ("refs/heads/", "refs/remotes/origin/"))  # checkout <name> makes a local branch of origin/<name>


def names_staging(arg, staging):
    arg = arg.split("=", 1)[1] if arg.startswith("--source=") else arg
    pattern = r"(refs/heads/|refs/remotes/\w+/|origin/)?%s" % re.escape(staging)
    return re.fullmatch(pattern, re.split(r"[\^~@]", arg.lstrip("+"))[0]) is not None



# ── push ──────────────────────────────────────────────────────────────────────

def long_flag_matches(name, full):
    """git takes any unambiguous prefix of a long option: `--del` is `--delete`."""
    return any(f == name or (len(name) >= 4 and f.startswith(name)) for f in full)


def push_targets(args, current, known):
    """Remote branches this push would write. Blocks what is destructive whatever the branch."""
    positional, i = [], 0
    while i < len(args):
        a = args[i]
        i += 1
        name = a.split("=", 1)[0]
        if a.startswith("--"):
            if long_flag_matches(name, PUSH_DESTRUCTIVE):
                block("`%s`: %s" % (a, MSG_FORCE))
            if long_flag_matches(name, PUSH_EVERYTHING):
                block("`git push %s` đẩy mọi nhánh, có thể chạm nhánh protected." % a)
            if name in PUSH_VALUE_FLAGS and "=" not in a:
                i += 1
        elif a.startswith("-") and len(a) > 1:
            if "f" in a[1:] or "d" in a[1:]:
                block("`%s`: %s" % (a, MSG_FORCE))
            if a in PUSH_VALUE_FLAGS:
                i += 1
        else:
            positional.append(a)
    if positional and DYNAMIC.search(positional[0]):
        block("remote `%s` không đọc được trước khi chạy — ghi thẳng tên." % positional[0])
    refspecs = positional[1:]
    if not refspecs:
        if not current or not known:
            block("không xác định được nhánh sẽ push — ghi refspec tường minh: `git push -u origin <branch>`.")
        return [current]
    targets = []
    for spec in refspecs:
        spec = CURRENT_BRANCH.sub("HEAD", spec)
        if spec.startswith("+"):
            block("refspec có `+` là force-push (`%s`)." % spec)
        if DYNAMIC.search(spec) or "*" in spec:
            block("refspec `%s` không đọc được trước khi chạy — ghi thẳng tên nhánh." % spec)
        src, sep, dst = spec.partition(":")
        if sep and not src:
            block("refspec `%s` xoá nhánh trên remote. %s" % (spec, MSG_FORCE))
        dst = dst or src
        if dst in ("HEAD", "@"):
            if not current:
                block("không xác định được nhánh sẽ push — ghi thẳng tên nhánh.")
            dst = current
        targets.append(re.sub(r"^(refs/)?heads/", "", dst))
    return targets


def check_push(args, workdir, known, session, scope):
    if SECRETS_ONLY:
        return
    current = session.branches.get(workdir) or (afconfig.git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=workdir) if known else None)
    for t in push_targets(args, current, known):
        if t in scope.protected:
            block("push thẳng vào nhánh protected `%s` bị cấm — mở PR từ nhánh làm việc." % t)
        if session.role in READ_ONLY:
            block("%s chỉ đọc, không push — DEV deploy lên `%s`." % (ROLE_NAME[session.role], scope.staging))
        staging_tree = known and session.in_staging_worktree(workdir)
        if session.role == "dev" and t == scope.staging and not staging_tree:
            block("DEV push `%s` chỉ từ worktree staging: `git -C <repo>/.claude/worktrees/af-<n>-staging push origin HEAD:%s`." % (t, t))
        if session.role == "dev" and t != scope.staging and staging_tree:
            block("worktree staging chỉ push vào `%s` — push nó vào `%s` là đưa code của ticket khác vào PR." % (scope.staging, t))
    for a in args:
        src, sep, dst = a.partition(":")
        if session.role == "dev" and sep and scope.staging and names_staging(src, scope.staging) and not names_staging(dst, scope.staging):
            block("DEV không push nội dung staging (`%s`) vào nhánh khác — nó chứa code của ticket khác." % a)


# ── git ───────────────────────────────────────────────────────────────────────

def git_parts(argv):
    """Return (-C values, --git-dir, subcommand, args, -c values) for a git invocation, else None."""
    i, cwds, gitdir, configs = 1, [], None, []
    while i < len(argv) and argv[i].startswith("-"):
        opt = argv[i]
        name, eq, value = opt.partition("=")
        if name in GIT_GLOBAL_WITH_VALUE and not eq:
            value = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
        else:
            i += 1
        if name == "-C":
            cwds.append(value)
        elif name == "--git-dir":
            gitdir = value
        elif name == "-c":
            configs.append(value)
    if i >= len(argv):
        return None
    return cwds, gitdir, argv[i], argv[i + 1 :], configs


def check_git_config_item(key, value, session, aliases):
    """`key` as git reads it, case-insensitively. Config can change what a later push does."""
    low = key.lower()
    if low.startswith("alias."):
        aliases[low[6:]] = value
        check_alias(value, [], session)
    elif EXEC_CONFIG.search(low) and value:  # git runs these through a shell
        check_bash(value[1:] if value.startswith("!") else value, session)
    elif re.match(r"remote\..*\.(push|mirror|pushurl)$", low) or low.startswith("push."):
        block("không đổi cấu hình push (`%s`) — ghi refspec tường minh." % key)


def check_alias(value, args, session):
    """A git alias runs whatever it says, with the arguments it was called with."""
    if not value:
        return
    text = value[1:] if value.startswith("!") else "git " + value
    check_bash(" ".join([text] + [shlex.quote(a) for a in args]), session)


def track_branch(sub, args, workdir, session):
    """`git switch master && git push` pushes master, though HEAD is elsewhere right now."""
    target = None
    for i, a in enumerate(args):
        if a in ("-c", "-C", "-b", "-B", "--create", "--force-create", "--orphan") and i + 1 < len(args):
            session.branches[workdir] = args[i + 1]
            return
        if a == "--":
            return
        if not a.startswith("-") and target is None:
            target = a
    if target and afconfig.git(["rev-parse", "--verify", "--quiet", "refs/heads/" + target], cwd=workdir):
        session.branches[workdir] = target


def git_read_paths(sub, args):
    """Words of this git command that name a file. Patterns and option values do not."""
    out, skip, after_dashes = [], False, False
    pattern_pending = sub == "grep" and "-e" not in args
    for a in args:
        if skip:
            skip = False
        elif after_dashes:
            out.append(a)
        elif a == "--":
            after_dashes = True
        elif a in GIT_VALUE_FLAGS:
            skip = True
        elif not a.startswith("-"):
            if pattern_pending:
                pattern_pending = False
            else:
                out.append(a)
    paths = []
    for a in out:
        if re.match(r"^:(!|\^|\([^)]*exclude[^)]*\))", a):
            continue  # names what to leave out
        a = re.sub(r"^:(\([^)]*\)|[/!^]+)", "", a)  # pathspec magic
        paths.append(a.split(":", 1)[1] if ":" in a and "://" not in a else a)
    return paths


def read_only_form(sub, args):
    words = [a for a in args if not a.startswith("-")]
    if sub == "tag":
        return not words or "-l" in args or "--list" in args
    if sub == "stash":
        return words[:1] in (["list"], ["show"])
    return False


def check_git(argv, session):
    parts = git_parts(argv)
    if not parts:
        return
    cwds, gitdir, sub, args, configs = parts
    if DYNAMIC.search(sub):
        block("lệnh con của git (`%s`) không đọc được trước khi chạy — ghi thẳng." % sub)
    if sub in GIT_REMOTE_WRITERS:
        block("`git %s` ghi thẳng lên remote, không qua kiểm tra của push. %s" % (sub, MSG_FORCE))
    workdir, known = session.here, session.here_known
    for c in cwds:
        known = known and not DYNAMIC.search(c)
        workdir = os.path.normpath(os.path.join(workdir, c))
    if gitdir and not DYNAMIC.search(gitdir):
        workdir = os.path.join(session.here, gitdir)
        workdir = os.path.dirname(workdir) if os.path.basename(workdir) == ".git" else workdir
    elif gitdir:
        known = False
    scope = session.scope(workdir if known else None) or session.scope(session.cwd)
    if not scope:
        return
    aliases = {}
    for item in configs:
        key, _, value = item.partition("=")
        check_git_config_item(key, value, session, aliases)
    if any(a.split("=", 1)[0] == "--config-env" for a in argv[1:]):
        block("không cấu hình git qua `--config-env` — guard không đọc được cấu hình đó.")
    if sub == "remote" and any(a.startswith("--mirror") for a in args):
        block("remote `--mirror` biến push thường thành mirror. %s" % MSG_FORCE)
    if sub == "rebase":  # these run a shell command per commit
        for i, a in enumerate(args):
            if a in ("-x", "--exec") and i + 1 < len(args):
                check_bash(args[i + 1], session)
            elif a.startswith("--exec="):
                check_bash(a.split("=", 1)[1], session)
    if (sub == "bisect" and args[:1] == ["run"]) or (sub == "submodule" and args[:1] == ["foreach"]):
        check_bash(" ".join(shlex.quote(a) for a in args[1:]), session)
    if sub == "config":
        if not {"--get", "--list", "-l", "--get-all", "--get-regexp", "get", "list"} & set(args):
            words = [a for a in args if not a.startswith("-")]  # `config set k v`, `config --file f k v`: find k by its dot
            for i, word in enumerate(words):
                if "." in word and "/" not in word:
                    check_git_config_item(word, words[i + 1] if i + 1 < len(words) else "", session, {})
        return
    if sub not in GIT_BUILTIN:
        value = aliases.get(sub.lower()) or afconfig.git(["config", "--get", "alias." + sub], cwd=workdir if known else None)
        if value:
            check_alias(value, args, session)
            return
        hidden = next((i for i, a in enumerate(args) if a in GIT_CHANGERS or a in GIT_READERS or a in GIT_REMOTE_WRITERS), None)  # a global option we do not know took a value
        if hidden is None:
            return
        sub, args = args[hidden], args[hidden + 1 :]
        if sub in GIT_REMOTE_WRITERS:
            block("`git %s` ghi thẳng lên remote, không qua kiểm tra của push. %s" % (sub, MSG_FORCE))
    if sub == "credential":
        block_always(MSG_TOKEN)
    if sub == "commit" and session.role == "dev" and not session.in_staging_worktree(workdir):  # a staging merge is not new code
        check_procedure(session, commit=True)
    if sub == "push":
        check_push(args, workdir, known, session, scope)
    if sub in ("switch", "checkout"):
        track_branch(sub, args, workdir, session)
    if session.hard_only:
        return
    if sub in GIT_READERS:
        for path in git_read_paths(sub, args):
            if session.secret_path(path):
                block_always("`%s` là path forbidden (secret) — không đọc qua git, không stage." % path)
    changes = sub in GIT_CHANGERS and not read_only_form(sub, args)
    if session.role in READ_ONLY and (changes or branch_write(sub, args) or sub in ("pull", "checkout", "switch", "worktree", "read-tree")):
        block("%s chỉ đọc git (`fetch`, `diff`, `show`, `grep`, `log`) — không `git %s`." % (ROLE_NAME[session.role], sub))
    if session.role == "dev" and (sub in ("update-ref", "read-tree") or branch_write(sub, args)):
        block("DEV không `git %s` — đổi nhánh bằng commit/merge trong worktree, không tạo nhánh local." % sub)
    if session.role == "dev" and local_branch(sub, args, workdir, known):
        block("DEV không tạo/gắn nhánh local (`git %s`) — worktree ticket detached: `agentflow-base worktree <n> --branch <b>`, "
              "push `HEAD:refs/heads/<b>`; đọc nhánh khác: `git show origin/<b>:<path>`." % sub)
    if session.role == "dev" and ((changes and sub != "push") or sub in ("switch", "checkout", "pull")):
        if not known or not session.in_dev_worktree(workdir):
            block("DEV chỉ `git %s` trong worktree của mình, ghi path tường minh: `git -C <repo>/.claude/worktrees/af-<n> …`." % sub)
    words = [a for a in args if not a.startswith("-")]
    if session.role == "dev" and sub == "worktree" and words[:1] == ["remove"] and known and len(words) > 1 and not DYNAMIC.search(words[1]) \
            and not session.in_staging_worktree(os.path.join(workdir, words[1])):
        block("DEV chỉ xoá worktree staging tạm `.claude/worktrees/af-<n>-staging`; worktree của ticket do orchestrator dọn.")
    staging_tree = known and session.in_staging_worktree(workdir)
    if session.role == "dev" and scope.staging and sub == "worktree" and staging_worktree_add(args, workdir, known):
        return
    if session.role == "dev" and scope.staging and not staging_tree and sub in ("merge", "pull", "rebase", "cherry-pick", "switch", "checkout", "worktree", "reset", "restore"):
        skip = False
        for a in args:
            if a == "--":
                break
            if not skip and names_staging(a, scope.staging):
                block("DEV không đưa nhánh staging vào nhánh ticket — nó chứa code chưa đạt của ticket khác. Deploy: worktree `af-<n>-staging` detached tại `origin/%s`." % scope.staging)
            skip = a in ("-c", "-C", "-b", "-B", "--create", "--force-create", "-m")  # names a new branch, or a message


def staging_worktree_add(args, workdir, known):
    """`git worktree add --detach <repo>/.claude/worktrees/af-<n>-staging origin/<staging>`: the one place DEV checks staging out."""
    words = [a for a in args if not a.startswith("-")]
    if words[:1] != ["add"] or "--detach" not in args or {"-b", "-B"} & set(args) or not known or len(words) < 2:
        return False
    return not DYNAMIC.search(words[1]) and re.search(STAGING_TREE, os.path.normpath(os.path.join(workdir, words[1]))) is not None


# ── gh, curl ──────────────────────────────────────────────────────────────────

def http_method(args, flags, body_flags, default="GET"):
    for i, a in enumerate(args):
        name, eq, value = a.partition("=")
        if name in flags:
            return (value if eq else (args[i + 1] if i + 1 < len(args) else default)).upper()
        for short in (f for f in flags if len(f) == 2):
            if a.startswith(short) and len(a) > 2 and not a.startswith("--"):  # -XPUT
                return a[2:].upper()
    if any(a.split("=", 1)[0] in body_flags for a in args):
        return "POST"
    return default


def check_api(endpoint, text, method, session, scope):
    """`endpoint` is the path or URL; `text` the whole call, for bodies. A comment that mentions a path is not that path."""
    if "graphql" in endpoint:
        for pattern, reason in GRAPHQL_BANNED:
            if pattern.search(text):
                block_rule(reason, session)
        return
    if "/reviews" in endpoint and APPROVE_EVENT.search(text):
        block(MSG_APPROVE)
    if method == "GET":
        return
    if method == "DELETE" and (REPO_ROOT.search(endpoint) or PACKAGES.search(endpoint)):
        block(MSG_DESTROY)
    for pattern, reason in API_WRITES:
        if pattern.search(endpoint):
            block_rule(reason, session)
    if "/contents/" in endpoint:
        m = re.search(r"\bbranch[\"':=\s]+([\w./-]+)", text)
        if not m or m.group(1) in scope.protected or m.group(1) == scope.staging:
            block("ghi file qua API lên `%s` bị cấm." % (m.group(1) if m else "default branch"))


def gh_positionals(args, value_flags):
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("-"):
            i += 2 if a in value_flags else 1
        else:
            out.append(a)
            i += 1
    return out


def gh_stdin_text(args, cmd, session):
    """`gh api --input -` takes the request from stdin, `--input f` from a file: the rules must see it."""
    text = ""
    for i, a in enumerate(args[:-1]):
        if a == "--input":
            if args[i + 1] == "-":
                text += "\n".join(cmd.bodies + cmd.herestrings) + "\n" + (upstream_text(cmd, session) or "")
            else:
                try:
                    with open(session.abspath(args[i + 1]), encoding="utf-8", errors="replace") as fh:
                        text += fh.read(256 * 1024)
                except OSError:
                    pass
    return text


def check_dispatch(workflow, refs, session, scope):
    """One workflow run asked for directly. A name, an id or a ref known only at run time could be the staging one."""
    if session.role in READ_ONLY:
        block("%s chỉ đọc — không chạy workflow." % ROLE_NAME[session.role])
    if not re.search(r"\.ya?ml$", workflow) or any(DYNAMIC.search(x) for x in [workflow] + refs):
        block("ghi thẳng tên file workflow (`<file>.yml`) và ref để guard biết có phải workflow của staging không.")
    declared = {os.path.basename(w["file"]).lower() for w in afconfig.staging_workflows(scope.cfg)}
    if os.path.basename(workflow).lower() in declared or scope.staging in [re.sub(r"^refs/heads/", "", r) for r in refs if r]:
        block(MSG_STAGING_RUN)


def check_gh(args, session, scope, cmd):
    words, i = [], 0
    while i < len(args):  # `-R o/r` may stand anywhere, also before the subcommand
        if args[i] in ("-R", "--repo"):
            i += 2
        elif args[i].startswith("--repo="):
            i += 1
        else:
            words.append(args[i])
            i += 1
    args = words
    while args and args[0].startswith("-"):
        args = args[1:]
    head = args[:2]
    if head == ["pr", "merge"]:
        block_agents(MSG_MERGE, session)
        if any(a in ("--delete-branch", "--delete-branch=true") or re.match(r"^-[msr]*d", a) for a in args):
            block("`gh pr merge --delete-branch`: %s" % MSG_FORCE)
    if head == ["pr", "review"] and any(a == "--approve" or re.match(r"^-[cr]*a", a) for a in args):
        block(MSG_APPROVE)
    if head == ["pr", "checkout"] and session.role:
        block("subagent không `gh pr checkout` — lệnh này đổi nhánh của checkout chính; dùng worktree.")
    if head == ["pr", "update-branch"] and session.role in READ_ONLY:
        block("%s chỉ đọc — không đổi head của PR." % ROLE_NAME[session.role])
    if session.role == "audit" and head[:1] not in (["api"], ["search"]) and head != ["auth", "status"] and head[1:2] and head[1] not in AUDIT_GH_READ:
        block("Audit chỉ đọc GitHub (`gh … list|view|status|diff|checks`, `gh search`, `gh api` GET) — ticket do /agentflow:audit-improve tạo.")
    if head == ["pr", "ready"] and session.role in ("dev", "sa") and "--undo" not in args:  # code undrafts (`agentflow-board finalize`)
        block(MSG_UNDRAFT)
    if head == ["pr", "create"] and session.role == "dev" and "--draft" not in args and "-d" not in args:
        block(MSG_DRAFT)
    if head == ["workflow", "run"]:
        flags = args[2:]
        refs = [flags[i + 1] for i, a in enumerate(flags[:-1]) if a in ("-r", "--ref")]
        refs += [re.sub(r"^(--ref=|-r=?)", "", a) for a in flags if re.match(r"^(--ref=|-r.)", a)]
        check_dispatch(" ".join(gh_positionals(flags, GH_RUN_VALUE_FLAGS)), refs, session, scope)
    if head in (["run", "rerun"], ["run", "cancel"]):
        block_agents(MSG_RERUN, session)
    if head[:1] == ["release"] and session.role in READ_ONLY and head[1:] not in (["list"], ["view"], ["download"]):
        block("%s chỉ đọc — không tạo hay sửa release." % ROLE_NAME[session.role])
    if head == ["repo", "delete"]:
        block(MSG_DESTROY)
    if head == ["repo", "sync"]:
        block("`gh repo sync` có thể ghi đè nhánh trên remote. %s" % MSG_FORCE)
    if head[:1] == ["alias"] and head[1:] in (["set"], ["import"]):
        block("không tạo alias cho gh — guard không đọc được lệnh phía sau.")
    if head in (["auth", "token"], ["auth", "git-credential"]) or (head == ["auth", "status"] and ("--show-token" in args or "-t" in args)):
        block_always(MSG_TOKEN)
    if head[:1] == ["api"]:
        method = http_method(args[1:], ("-X", "--method"), ("-f", "-F", "--field", "--raw-field", "--input"))
        if session.role in READ_ONLY and method != "GET":
            block("%s chỉ đọc qua `gh api` (GET); ghi lên GitHub đi qua GitHub MCP của vai được ghi." % ROLE_NAME[session.role])
        endpoint = " ".join(gh_positionals(args[1:], GH_API_VALUE_FLAGS))
        check_api(endpoint, " ".join(args[1:]) + " " + gh_stdin_text(args, cmd, session), method, session, scope)
    if session.hard_only:
        return
    paths = [args[i + 1].split("=", 1)[-1].lstrip("@") for i, a in enumerate(args[:-1]) if a in GH_FILE_FLAGS]
    if head in (["gist", "create"], ["gist", "edit"], ["release", "upload"]):
        paths += gh_positionals(args[2:], {"-d", "--desc", "--description", "-f", "--filename"})
    for path in paths:
        if session.secret_path(path):
            block_always("`%s` là path forbidden (secret) — không gửi lên GitHub." % path)


def check_http_client(exe, args, session, scope):
    if any(PLUGIN_SECRET.search(a) for a in args):  # the plugin's own tokens only go where they are valid
        hosts = [a for a in args if re.match(r"^https?://", a, re.I)] or [a for a in args if not a.startswith("-") and re.match(r"^[\w-]+(\.[\w-]+)+(/|$)", a)]
        bad = [h for h in hosts if not PLUGIN_SECRET_HOSTS.match(h.lower())]
        if bad or not hosts:
            block_always("token của plugin chỉ gửi tới GitHub/Telegram/Figma, không gửi tới `%s`." % (bad[0] if bad else "host không đọc được"))
    endpoints = [a for a in args if not a.startswith("-") and ("api.github.com" in a.lower() or "/graphql" in a.lower())]
    if not endpoints:
        return
    if exe == "wget":
        method = http_method(args, ("--method",), ("--post-data", "--post-file", "--body-data", "--body-file"))
    else:
        method = http_method(args, ("-X", "--request"), ("-d", "--data", "--data-raw", "--data-binary", "--json", "-F", "--form", "-T", "--upload-file"))
    for endpoint in endpoints:
        check_api(endpoint, " ".join(args), method, session, scope)


# ── secrets ───────────────────────────────────────────────────────────────────

def operand_paths(exe, args):
    """Words that may name a file this command opens."""
    out, skip_next, pattern_pending = [], False, exe in PATTERN_FIRST
    if pattern_pending and any(a in PATTERN_FLAGS or a.startswith(("--regexp=", "--file=")) for a in args):
        pattern_pending = False
    for a in args:
        if skip_next:
            skip_next = False
            continue
        if a in SKIP_VALUE_FLAGS or (a in ("-e", "--regexp") and exe in PATTERN_FIRST) or (a in PATTERN_VALUE_FLAGS and exe in PATTERN_FIRST) or (a == "-x" and exe == "zip"):
            skip_next = True
            continue
        if a.startswith("-"):
            name, eq, value = a.partition("=")
            if eq and FILE_FLAG.search(name) and name != "--env-file":
                out.append(value.lstrip("@"))
            continue
        if not a:
            continue  # sed -i ''
        if pattern_pending:
            pattern_pending = False
            continue
        out.append(a.split("=", 1)[1].lstrip("@") if "=" in a else a.lstrip("@"))
    return out


def check_paths(exe, args, session):
    if exe in PATH_SAFE:
        return
    if exe in ("sed", "gsed"):  # sed reads and writes files from its script: r .env
        for a in args:
            for path in re.findall(r"(?:^|[;{\s\d/])[rRwW]\s+([^\s;}]+)", a):
                if session.secret_path(path):
                    block_always("`%s` là path forbidden (secret) — không đọc/ghi qua script sed." % path)
    if exe in PATTERN_FIRST:
        for i, a in enumerate(args):
            name, eq, value = a.partition("=")
            value = value if eq else (args[i + 1] if i + 1 < len(args) else "")
            if name in ("-g", "--glob", "--iglob", "--include") and glob_hits_secret(value.lstrip("!")) and not value.startswith("!"):
                block_always("glob `%s` chọn đúng file secret — không đọc/in nội dung." % value)
    if exe in ("grep", "egrep", "fgrep") and any(re.match(r"^(-[a-zA-Z]*[rR]|--recursive|--dereference-recursive)", a) for a in args) and not any(a.startswith(("--exclude", "--include")) for a in args):
        # grep does not honour .gitignore: from the repo root it reads .env and the settings file with the tokens
        operands = operand_paths(exe, args)
        for target in operands or ["."]:
            root = session.abspath(target)
            if any(os.path.exists(os.path.join(root, f)) for f in (".env", os.path.join(".claude", "settings.local.json"))):
                block_always("`grep -r` trên `%s` đọc cả file secret — dùng `rg` hoặc Grep tool, hoặc thêm `--exclude`." % target)
    paths = operand_paths(exe, args)
    if exe in COPIERS:
        paths = paths[:-1]
    for path in paths:
        hits = [path]
        if any(ch in path for ch in "*?[") and "\n" not in path:
            hits = glob.glob(os.path.join(session.here, os.path.expanduser(path)), recursive=True)[:200]
        for hit in hits:
            if session.secret_path(hit):
                block_always("`%s` là path forbidden (secret) — không đọc/in/sao chép nội dung." % hit)


def check_mutators(exe, args, session):
    """What a role may not do with Edit/Write it may not do with `sed -i` or `tee` either."""
    if not session.role:
        return
    if exe in ("sed", "gsed", "perl", "ruby") and any(re.match(r"^-[a-zA-Z]*i", a) for a in args):
        targets = [a for a in args if a and not a.startswith("-")][1:]  # the first is the script; sed -i '' has an empty suffix
    elif exe == "mv":
        targets = [a for a in args if not a.startswith("-")]  # the sources disappear: a move out of a folder changes it
    elif exe in ("cp", "install", "ln"):
        targets = [a for a in args if not a.startswith("-")][-1:]
    elif exe == "dd":
        targets = [a[3:] for a in args if a.startswith("of=")]
    elif exe in MUTATORS:
        targets = [a for a in args if not a.startswith("-")]
    else:
        return
    for path in targets:
        reason = session.write_denied(path)
        if reason:
            block(reason)


def check_redirects(redirs, session):
    for op, target in redirs:
        if op in ("<&", ">&") and (target.isdigit() or target == "-"):
            continue
        if session.secret_path(target):
            block_always("`%s` là path forbidden (secret) — không đọc/ghi qua redirect." % target)
        if op != "<":
            reason = session.write_denied(target)
            if reason:
                block(reason)


def check_code(code, session):
    code = code.replace(LITERAL, "$")
    for pattern, reason in CODE_BANNED:
        if pattern.search(code):
            block_rule(reason, session)
    scope = session.scope() or session.scope(session.cwd)
    if scope:
        names = "|".join(re.escape(b) for b in sorted(scope.protected))
        if names and re.search(r"\bgit\b[^\n]*\bpush\b[^\n]*[\s\"',:/](%s)\b" % names, code):
            block("push thẳng vào nhánh protected bị cấm.")
    if not session.hard_only:
        for m in CODE_STRING.finditer(code):
            if session.secret_path(m.group(1)):
                block_always("`%s` là path forbidden (secret) — không đọc nội dung." % m.group(1))


def check_print(exe, args, cmd, session):
    if exe in ("echo", "printf", "print"):
        hit = next((m.group(1) for a in args for m in [SECRET_VAR.search(a)] if m), None)
        consumer = [expand(w, session) for w in cmd.next.words] if cmd.next else []
        if hit and not any(w in ("--password-stdin", "--with-token", "set-secret") for w in consumer):
            block_always("không in giá trị secret `$%s` ra output." % hit)
    if exe == "printenv" and (not args or SECRET_VAR.search("$" + args[-1])):
        block_always("`printenv` in ra secret trong env — test sự tồn tại bằng `[ -n \"${VAR:-}\" ]`.")
    if (exe == "set" and not args) or (exe in ("export", "declare", "typeset") and not [a for a in args if not a.startswith("-")]) \
            or (exe in ("declare", "typeset") and "-p" in args and any(SECRET_VAR.search("$" + a) for a in args)) \
            or (exe == "compgen" and "-e" in args):
        block_always("`%s` in ra toàn bộ env (có secret)." % exe)


# ── one command ───────────────────────────────────────────────────────────────

def expand(word, session):
    if "$" not in word:
        return word

    def default(m):
        if SECRET_VAR.match("$" + m.group(1)):
            return m.group(0)
        return session.vars.get(m.group(1), m.group(2))

    def sub(m):
        name = m.group(1) or m.group(2)
        if name in session.vars:
            return session.vars[name]
        if name == "HOME":
            return os.path.expanduser("~")
        if name == "PWD" and session.here_known:
            return session.here
        return m.group(0)
    return VAR_REF.sub(sub, VAR_DEFAULT.sub(default, word))


def expand_braces(word, limit=64):
    m = BRACES.search(word)
    if not m:
        return [word]
    out = []
    for part in m.group(1).split(","):
        out += expand_braces(word[: m.start()] + part + word[m.end() :], limit)
        if len(out) >= limit:
            break
    return out[:limit]


def strip_wrapper(exe, args):
    flags, positionals = WRAPPERS[exe]
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            break
        if a.startswith("-") and len(a) > 1:
            i += 2 if a in flags else 1
        elif exe in ("env", "sudo", "doas") and ASSIGN.match(a):
            i += 1
        else:
            break
    return args[i + positionals :]


def run_script_file(path, session):
    absolute = session.abspath(path)
    try:
        if os.path.getsize(absolute) > 256 * 1024:
            return
        with open(absolute, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return
    was, session.hard_only = session.hard_only, True
    check_bash(text, session)
    session.hard_only = was


def upstream_text(cmd, session):
    """What echo/printf/cat feed into this command through a pipe, as far as it can be read."""
    prev = cmd.prev
    if not prev or not prev.words:
        return None
    words = [expand(w, session) for w in prev.words]
    if name_of(words[0]) not in ("echo", "printf", "print", "cat"):
        return None
    return " ".join(w for w in words[1:] if not w.startswith("-")) + "\n" + "\n".join(prev.bodies + prev.herestrings)


def check_shell(args, cmd, session):
    i = 0
    while i < len(args):
        a = args[i]
        if a in SHELL_VALUE_FLAGS:
            i += 2
        elif a.startswith("-") and len(a) > 1:
            if not a.startswith("--") and "c" in a[1:]:
                if i + 1 < len(args):
                    check_bash(args[i + 1], session)
                return
            i += 1
        else:
            if a.startswith(("<(", "$(", "`")):  # `bash <(echo 'gh pr merge 1')`: its output is the script
                check_code(a, session)
            else:
                run_script_file(a, session)
            return
    for text in cmd.bodies + cmd.herestrings:
        check_bash(text, session)
    text = upstream_text(cmd, session)
    if text:
        check_bash(text, session)


def check_interpreter(args, cmd, session):
    for i, a in enumerate(args):
        if CODE_FLAG.match(a) and i + 1 < len(args):
            check_code(args[i + 1], session)
        m = CODE_ATTACHED.match(a)
        if m:
            check_code(m.group(1) or m.group(2), session)
    for text in cmd.bodies + cmd.herestrings:
        check_code(text, session)


def check_settings_tool(args, session):
    if len(args) >= 2 and args[0] in ("set", "set-secret", "import", "unset", "allow"):
        if session.role:
            block("subagent không sửa settings local.")
        if args[0] == "set" and afconfig.settings_key_locked(args[1], args[2] if len(args) > 2 else ""):
            block_always("`%s` có thể tắt hook hoặc plugin — người sửa tay nếu thật sự cần." % args[1])


def check_base_tool(args, session):
    sub = next((a for a in args if not a.startswith("-")), "")
    if sub == "worktree" and session.role in READ_ONLY:
        block("%s chỉ đọc code ở origin/<ref> hoặc worktree audit — không tạo worktree ticket." % ROLE_NAME[session.role])
    if sub == "audit" and session.role:
        block("worktree audit do /agentflow:audit-improve tạo (`agentflow-base audit`) trước khi spawn.")
    if sub == "clean" and session.role:
        block("worktree của ticket do orchestrator dọn (`agentflow-base clean`).")


def check_improve_tool(args, session):
    sub = next((a for a in args if not a.startswith("-")), "")
    if session.role and sub != "features":
        block("ticket và issue chiến dịch do /agentflow:audit-improve (orchestrator) ghi bằng `agentflow-improve file` — subagent "
              "chỉ đọc `agentflow-improve features`.")


def check_board_tool(args, session):
    sub = next((a for a in args if not a.startswith("-")), "")
    if sub in ("dispatch", "rerun", "cancel", "ops") and session.role in READ_ONLY:
        block("%s chỉ đọc — DEV chạy workflow và lệnh ops trên staging." % ROLE_NAME[session.role])
    if session.role == "audit" and sub and sub not in AUDIT_BOARD_READ:
        block("Audit chỉ đọc board (`agentflow-board %s`)." % "|".join(sorted(AUDIT_BOARD_READ)))
    if sub == "sys" and session.role:
        block("SYS transition do orchestrator chạy (`agentflow-board sys`) — agent ghi bằng `transition`.")
    if sub == "next" and session.role:
        block("bước kế của ticket do orchestrator hỏi (`agentflow-board next`) — agent kết thúc bằng khối RESULT.")
    if sub == "group-sync" and session.role:
        block("Status của sub-issue theo nhóm do orchestrator đồng bộ (`agentflow-board group-sync`).")
    if sub == "dispatch" and session.role == "dev" and "--qc" in args:
        block("bản build cho QC người (`--qc`) do orchestrator chạy khi ticket sang In QC — DEV ghi `qc_release` vào state lúc giao review.")
    if sub == "transition" and session.role in ("dev", "sa") and re.search(r"--draft(=|\s+)false", " ".join(args)):
        block(MSG_UNDRAFT)
    if sub == "finalize" and session.role:
        block("chốt ticket do orchestrator chạy (`agentflow-board finalize`) — DEV giao chốt bằng `step: final` (dev.md §8), SA không chốt.")
    if sub == "transition":
        check_procedure(session)
    if sub in ("transition", "sys", "next", "finalize", "group-sync") and not session.role:
        check_claim(issue_flag(args), session.scope(), session, "không ghi gì lên nó")


def issue_flag(args):
    for i, arg in enumerate(args):
        value = arg.split("=", 1)[1] if arg.startswith("--issue=") else (args[i + 1] if arg == "--issue" and i + 1 < len(args) else None)
        if value and value.lstrip("#").isdigit():
            return int(value.lstrip("#"))
    return None


def check_claim(issue, scope, session, doing):
    """A ticket another Claude session works on now (a tick of the loop, /agentflow:do typed elsewhere) is off limits."""
    held = claims.holder(scope.main, issue, session.session_id) if issue and scope and session.session_id else None
    if held:
        block("[AF:claim] #%d đang chạy ở session khác (%s) — bỏ ticket này khỏi lượt, %s (dispatch §5)." % (issue, claims.describe(held), doing))


def check_autorun_tool(args, session):
    sub = next((a for a in args if not a.startswith("-")), "")
    if session.role:
        block("agentflow-autorun là việc của người và của loop — subagent không gọi.")
    if sub in ("start", "stop", "run") or (sub == "claims" and any(a.startswith("--clear") for a in args)):
        block("loop do người bật/tắt (loop mở session `claude -p` mới cho từng ticket, xoá claim có thể làm hai agent chung một "
              "ticket): gõ `! agentflow-autorun %s` trong prompt." % " ".join(args))


def check_e2e_tool(args, session):
    sub = next((a for a in args if not a.startswith("-")), "")
    if sub == "stop" and session.role:
        block("lượt chạy flow do orchestrator dừng (`agentflow-e2e stop`) khi SA trả code về — DEV chạy lượt mới với `--reset`.")


def glob_hits_secret(pattern):
    return pattern not in ("*", "**") and any(fnmatch.fnmatch(p, pattern.rsplit("/", 1)[-1]) for p in SECRET_PROBES)


def check_find(args, session):
    named = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-name", "-iname", "-path")]
    return any(session.secret_path(n) or glob_hits_secret(n) for n in named)


def change_dir(exe, args, session):
    if exe == "popd":
        if session.dirs:
            session.here = session.dirs.pop()
        return
    target = next((a for a in args if not a.startswith("-") or a == "-"), None)
    if target is None:
        target = os.path.expanduser("~")
    if DYNAMIC.search(target):
        session.here_known = False
        return
    if exe == "pushd":
        session.dirs.append(session.here)
    if target == "-":
        session.here, session.previous = session.previous, session.here
    else:
        session.previous, session.here = session.here, session.abspath(target)


def run_argv(argv, cmd, session):
    if not argv:
        return
    if name_of(argv[0]) == "gh" and any(DYNAMIC.search(a) for a in argv[1:3]):
        block("lệnh con của gh không đọc được trước khi chạy — ghi thẳng.")
    if DYNAMIC.search(argv[0]):  # `$G push --force`: the command itself is unknown until it runs
        if any(DYNAMIC_RISK.search(a) for a in argv[1:]):
            block("tên lệnh `%s` không đọc được trước khi chạy — ghi thẳng tên lệnh." % argv[0])
        return
    exe = name_of(argv[0])
    args = argv[1:]
    if exe in WRAPPERS:
        if exe == "env" and ("-S" in args or "--split-string" in args):
            flag = "-S" if "-S" in args else "--split-string"
            pos = args.index(flag)
            if pos + 1 < len(args):
                check_bash(" ".join(args[pos + 1 :]), session)
            return
        inner = strip_wrapper(exe, args)
        if exe == "env" and not inner and session.scope():
            block_always("`env` in ra secret trong env — test sự tồn tại bằng `[ -n \"${VAR:-}\" ]`.")
        if exe in ("xargs", "parallel") and inner:
            text = upstream_text(cmd, session)
            if text:
                inner = inner + text.split()
            if cmd.prev and cmd.prev.words and name_of(cmd.prev.words[0]) == "find" and not session.hard_only and check_find(cmd.prev.words[1:], session):
                block_always("không đọc nội dung file forbidden (secret) qua `find | xargs`.")
        run_argv(inner, cmd, session)
        return
    if exe == "agentflow-settings" and args[:1] == ["exec"]:  # runs a command with the secrets of the settings file
        inner = args[2:] if args[1:2] == ["--"] else args[1:]
        if inner:
            run_argv(inner, cmd, session)
        return
    if exe == "agentflow-e2e" and args[:1] == ["lend"] and "--" in args:  # runs a command on a borrowed simulator
        run_argv(args[args.index("--") + 1 :], cmd, session)
        return
    if exe in SHELLS:
        check_shell(args, cmd, session)
        return
    if exe == "eval":
        check_bash(" ".join(args), session)
        return
    if exe == "trap" and args and not args[0].startswith("-"):
        check_bash(args[0], session)
        return
    if exe in EXEC_RUNNERS:
        first = next((i for i, a in enumerate(args) if not a.startswith("-")), None)  # the program's own flags stay
        if first is not None and "" in EXEC_RUNNERS[exe]:
            run_argv(args[first:], cmd, session)
        elif first is not None and args[first] in EXEC_RUNNERS[exe]:
            inner = args[first + 1 :]
            run_argv(inner[1:] if inner[:1] == ["--"] else inner, cmd, session)
    if exe in ("source", ".") and args:
        if args[0].startswith(("<(", "$(", "`")):
            check_code(args[0], session)
        else:
            run_script_file(args[0], session)
        return
    if exe == "for" and "in" in args:  # judge the loop by its most dangerous value
        pos = args.index("in")
        items = args[pos + 1 :]
        if pos == 1 and items:
            session.vars[args[0]] = next((v for v in items if session.secret_path(v)), items[0])
        return
    if INTERPRETERS.match(exe):
        check_interpreter(args, cmd, session)
    if exe in ("awk", "gawk") and args:
        check_code(next((a for a in args if not a.startswith("-")), ""), session)
    if exe in ("find", "fd"):
        for i, a in enumerate(args):
            if a in ("-exec", "-execdir", "-ok", "-okdir", "-x", "--exec", "-X", "--exec-batch"):
                inner = args[i + 1 :]
                for end in (";", "+"):
                    if end in inner:
                        inner = inner[: inner.index(end)]
                if not session.hard_only and check_find(args[:i], session):
                    block_always("không đọc nội dung file forbidden (secret) qua `find -exec`.")
                run_argv(inner, cmd, session)
                break
    if exe in ("cd", "pushd", "popd"):
        change_dir(exe, args, session)
        return
    if exe == "git":
        check_git(argv, session)
    scope = session.scope() or session.scope(session.cwd)
    if scope:
        if exe == "gh":
            check_gh(args, session, scope, cmd)
        elif exe in ("curl", "wget"):
            check_http_client(exe, args, session, scope)
        if not session.hard_only:
            check_print(exe, args, cmd, session)
    if exe == "agentflow-settings":
        check_settings_tool(args, session)
    if exe in FLOW_TOOLS:
        check_flow_tool(exe, args, session)
    if exe == "agentflow-board":
        check_board_tool(args, session)
    if exe == "agentflow-base":
        check_base_tool(args, session)
    if exe == "agentflow-e2e":
        check_e2e_tool(args, session)
    if exe == "agentflow-improve":
        check_improve_tool(args, session)
    if exe == "agentflow-autorun":
        check_autorun_tool(args, session)
    if not session.hard_only and exe not in ("git", "gh"):
        check_paths(exe, args, session)
        check_mutators(exe, args, session)


def check_cmd(cmd, session):
    if cmd.mark == "push":
        session.stack.append((session.here, session.here_known, dict(session.vars), list(session.dirs), session.previous, dict(session.branches)))
        return
    if cmd.mark == "pop":
        if session.stack:
            session.here, session.here_known, session.vars, session.dirs, session.previous, session.branches = session.stack.pop()
        return
    words = []
    for raw, quoted in zip(cmd.words, cmd.quoted):
        value = expand(raw, session)
        # An unquoted variable holding several words becomes several arguments: X="push --force"; git $X
        parts = value.split() if value != raw and not quoted and not ASSIGN.match(raw) else [value]
        words += [w for part in parts or [""] for w in (expand_braces(part) if not quoted else [part])]
    i = 0
    while i < len(words) and ASSIGN.match(words[i]):
        i += 1
    argv = words[i:]
    for word in words[:i] if argv else []:  # GIT_PAGER='gh pr merge 1' git log
        m = ASSIGN.match(word)
        if m.group(1) in EXEC_ENV:
            check_bash(m.group(3), session)
    for word in words:
        m = ASSIGN.match(word)
        if m and GIT_CONFIG_ENV.match(m.group(1)) and session.scope():
            block("không cấu hình git qua biến môi trường (`%s`) — guard không đọc được cấu hình đó." % m.group(1))
    if not argv or (name_of(argv[0]) in ("export", "readonly", "declare", "typeset", "local") and len(argv) > 1 and "-p" not in argv):
        for word in words[i + 1 :] if argv else words:
            m = ASSIGN.match(word)
            if m:
                session.vars[m.group(1)] = (session.vars.get(m.group(1), "") if m.group(2) else "") + m.group(3)
    redirs = [(op, expand(t, session)) for op, t in cmd.redirs]
    if not session.hard_only:
        check_redirects(redirs, session)
        exe = name_of(argv[0]) if argv else ""
        if not exe.startswith("agentflow-") and exe != "curl" and not {"--password-stdin", "--with-token"} & set(argv):
            for text in cmd.herestrings:
                m = SECRET_VAR.search(expand(text, session))
                if m:
                    block_always("không đưa secret `$%s` qua here-string." % m.group(1))
    run_argv(argv, cmd, session)


def check_bash(command, session):
    session.depth += 1
    if session.depth > 8:
        block_always("lệnh lồng quá sâu, guard không đọc được — tách thành lệnh đơn giản.")
    command = command.replace(LITERAL, "$")
    if "disableAllHooks" in command and "settings" in command:
        block_always("không tắt hook qua settings.")
    try:
        commands = shellparse.commands(command)
    except (ValueError, RecursionError):
        block_always("lệnh lồng quá sâu, guard không đọc được — tách thành lệnh đơn giản.")
    for cmd in commands:
        check_cmd(cmd, session)
    session.depth -= 1


# ── other tools ───────────────────────────────────────────────────────────────

def strings_in(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from strings_in(v)
    elif isinstance(node, list):
        for v in node:
            yield from strings_in(v)


def check_secret_value(ti):
    for text in strings_in(ti):
        if afconfig.SECRET_VALUE.search(text):
            block_always("tham số chứa giá trị giống secret thật (token/private key) — bỏ khỏi nội dung; secret nằm trong env.")


def device_held(device):
    """True while an `agentflow-e2e drive --open` session holds this device."""
    for path in glob.glob(DRIVE_STATES):
        try:
            with open(path, encoding="utf-8") as fh:
                state = json.load(fh)
            if state.get("device") != device or not state.get("held") or time.time() >= state.get("until", 0):
                continue
            os.kill(int(state["pid"]), 0)
            return True
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return False


def check_mcp(tool, ti, session):
    low = tool.lower()
    if MAESTRO_DEVICE_TOOL.search(low) and not device_held(str(ti.get("device_id") or "")):
        block_agents(MSG_DEVICE % (ti.get("device_id") or "?"), session)
    if "actions_run_trigger" in low or "run_workflow" in low or "rerun_" in low:
        method = "rerun" if "rerun_" in low else str(ti.get("method") or "run_workflow")
        if method == "run_workflow":
            check_dispatch(str(ti.get("workflow_id") or ""), [str(ti.get("ref") or "")], session, session.scope(session.cwd))
        elif method.startswith(("rerun", "cancel")):
            block_agents(MSG_RERUN, session)
        else:
            block(MSG_RUN_WRITE)
    if "merge_pull_request" in low or "auto_merge" in low:
        block_agents(MSG_MERGE, session)
    if "delete_branch" in low or "delete_ref" in low or "update_ref" in low:
        block(MSG_REF)
    if "delete_repo" in low or "delete_package" in low:
        block(MSG_DESTROY)
    if "pull_request_review" in low and str(ti.get("event", "")).upper() == "APPROVE":
        block(MSG_APPROVE)
    for key in MCP_PATH_KEYS:  # another server's file tools reach the same secrets
        if isinstance(ti.get(key), str) and session.secret_path(ti[key]):
            block_always("`%s` là path forbidden (secret) — agent không đọc/sửa." % ti[key])
    if MCP_COMMAND_TOOL.search(low.rsplit("__", 1)[-1]):
        for key in ("command", "cmd"):
            if isinstance(ti.get(key), str):
                check_bash(ti[key], session)
    role = session.role
    if role == "audit" and AUDIT_MCP_SERVERS.search(low) and not AUDIT_MCP_READ.search(low.rsplit("__", 1)[-1]):
        block("Audit chỉ đọc (`get_*`, `list_*`, `search_*`, `*_read`) — /agentflow:audit-improve tạo ticket.")
    if any(k in low for k in ("create_or_update_file", "push_files", "delete_file")):
        if role in READ_ONLY:
            block("%s không ghi file lên GitHub." % ROLE_NAME[role])
        branch = ti.get("branch")
        scope = session.scope(session.cwd)
        if scope and (not branch or branch in scope.protected or branch == scope.staging):
            block("ghi file thẳng lên nhánh protected `%s` qua MCP bị cấm." % (branch or "default branch"))
    if "update_pull_request_branch" in low and role in READ_ONLY:
        block("%s chỉ đọc — không đổi head của PR." % ROLE_NAME[role])
    if "update_pull_request" in low and "branch" not in low and ti.get("draft") is False and role in ("dev", "sa"):
        block(MSG_UNDRAFT)
    if "create_pull_request" in low and role in READ_ONLY:
        block("chỉ DEV mở PR.")
    if "create_pull_request" in low and role == "dev" and ti.get("draft") is not True:
        block(MSG_DRAFT)
    if GITHUB_WRITE.search(low):
        check_procedure(session)


def check_write(path, ti, session, tool):
    reason = session.write_denied(path)
    if reason:
        block(reason)
    if re.search(r"/\.claude/settings(\.local)?\.json$", session.abspath(path)) and any("disableAllHooks" in t for t in strings_in(ti)):
        block_always("không tắt hook qua settings.")


SPAWN_TOOLS = ("Agent", "Task")
# A turn that opens AgentFlow: a command typed (`/agentflow:do #12`), or the prompt of a headless session
# (`claude -p "/agentflow:do #12 --tick"`, what agentflow-autorun opens). /loop never does: one session would hold
# every round, and agentflow-autorun is the loop — the prompt a /loop firing hands back stays closed too.
FLOW_COMMAND = re.compile(r"<command-name>/agentflow:[\w-]+</command-name>")
FLOW_PROMPT = re.compile(r"\A\s*/agentflow:[\w-]+")
LOOPED = re.compile(r"<command-name>/loop</command-name>\s*<command-args>[^<]*?(/agentflow:[^<]*)")
ANY_COMMAND = re.compile(r"<command-name>/[^<]+</command-name>")
# Turn text Claude Code writes itself without an `origin`.
NOT_A_TURN = ("<local-command-stdout>", "<local-command-stderr>", "<local-command-caveat>", "[Request interrupted")
# Scripts that move the flow on (board events, ticket worktrees, audit); reads of the board stay open.
FLOW_TOOLS = ("agentflow-board", "agentflow-base", "agentflow-audit", "agentflow-improve")
# run.sh of the evals drops this file into its temporary copy of the plugin: an eval spawns an agent straight away.
DIRECT_SPAWN_MARK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "allow-direct-spawn")


def turn_text(entry):
    """The text of an entry that opens a turn of the person's (a prompt, a command, /goal), else None."""
    kind = entry.get("type")
    if kind == "system":  # /goal is a local command: Claude Code records it as a system entry, then keeps working on it
        content = entry.get("content")
        is_goal = entry.get("subtype") == "local_command" and isinstance(content, str) and "<command-name>/goal</command-name>" in content
        return content if is_goal else None
    if kind != "user" or entry.get("isMeta") or entry.get("isCompactSummary"):  # a skill's body, a summary after /compact
        return None
    content = (entry.get("message") or {}).get("content")
    if not isinstance(content, str):  # a tool result is a list
        return None
    if ((entry.get("origin") or {}).get("kind")) == "task-notification" or content.startswith(NOT_A_TURN):
        return None
    return content


def flow_open(transcript):
    """True while the person's turns are inside an /agentflow:* command: from the command, through the plain prompts that
    follow it ("tiếp tục", "đã kết nối lại mạng"), until another command (/goal included) or /clear. False before any
    command, None when the transcript cannot be read. A message typed while Claude works is an attachment, not a turn."""
    is_open, looped = False, set()
    try:
        with open(transcript, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"tool_use_id"' in line or ('"type":"user"' not in line and '"local_command"' not in line):
                    continue
                try:
                    text = turn_text(json.loads(line))
                except (ValueError, AttributeError):
                    continue
                if text is None:
                    continue
                loop = LOOPED.search(text)
                if loop:
                    is_open = False
                    looped.add(loop.group(1).strip())
                elif FLOW_COMMAND.search(text):
                    is_open = True
                elif FLOW_PROMPT.search(text):
                    is_open = text.strip() not in looped
                elif ANY_COMMAND.search(text):
                    is_open = False
    except OSError:
        return None
    return is_open


def flow_allowed(session):
    """AgentFlow runs only inside an /agentflow:* command, never under /goal or a prompt outside one."""
    if session.role or os.path.exists(DIRECT_SPAWN_MARK) or not session.transcript:  # an agentflow agent is already inside one
        return True
    return flow_open(session.transcript) is not False  # cannot tell: let it through rather than stop a run


NOT_IN_COMMAND = ("chỉ chạy trong lệnh `/agentflow:*` người gõ (`/agentflow:do #n`, `/agentflow:audit-improve`…) hay session của "
                  "`agentflow-autorun` — `/goal`, `/loop` hay prompt ngoài lệnh không chạy AgentFlow (chạy cả hàng đợi: "
                  "`! agentflow-autorun start`; workflow staging: `agentflow-board workflows|dispatch|rerun|cancel <owner/repo>` "
                  "chạy được mọi lúc). Tự làm việc được giao, hoặc báo người lệnh phù hợp.")


def check_spawn(ti, session):
    kind = str(ti.get("subagent_type") or "")
    if kind.startswith("agentflow:") and session.role:  # a nested end would release the ticket's claim under the orchestrator
        block("`%s` do orchestrator spawn — trả `RESULT`, bước kế tự chạy." % kind)
    if kind.startswith("agentflow:") and not flow_allowed(session):
        block("`%s` %s" % (kind, NOT_IN_COMMAND))
    issue, scope = claims.issue_of(ti.get("prompt")), session.scope(session.cwd)
    if kind in claims.SPAWNED and issue and scope and session.session_id:
        check_claim(issue, scope, session, "không spawn agent cho nó")
        try:
            claims.take(scope.main, issue, session.session_id, kind, claims.session_pid())
        except OSError:
            pass


# Open to any session of the repo: the board itself keeps them to the staging branch and staging.workflows (wipe needs a ticket).
STAGING_RUN = {"workflows", "dispatch", "rerun", "cancel"}
HELP = {"-h", "--help"}


def check_flow_tool(exe, args, session):
    sub = next((a for a in args if not a.startswith("-")), "")
    is_board_open = exe == "agentflow-board" and (sub in AUDIT_BOARD_READ or sub in STAGING_RUN)
    is_help = not sub and bool(args) and set(args) <= HELP
    if not is_board_open and not is_help and not flow_allowed(session):
        block("`%s %s` %s" % (exe, sub or " ".join(args[:1]), NOT_IN_COMMAND))


def evaluate(data):
    tool = data.get("tool_name") or ""
    ti = data.get("tool_input") or {}
    cwd = data.get("cwd") or os.getcwd()
    session = Session(cwd, role_of(data))

    session.transcript = data.get("transcript_path")
    session.session_id = data.get("session_id")
    session.agent_id = data.get("agent_id")
    if tool in SPAWN_TOOLS:
        check_spawn(ti, session)
        return
    if tool in ("Bash", "Monitor"):
        check_bash(ti.get("command") or "", session)
        return
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit", "Read", "Grep"):
        path = ti.get("file_path") or ti.get("notebook_path") or ti.get("path") or ""
        if session.secret_path(path) or (tool == "Grep" and ti.get("glob") and (session.secret_path(os.path.join(path or cwd, ti["glob"])) or (session.scope(cwd) and glob_hits_secret(ti["glob"])))):
            block_always("`%s` là path forbidden (secret) — agent không đọc/sửa. Cần đổi giá trị → báo người." % (path or ti.get("glob")))
        if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
            if session.scope(parent_dir(session.abspath(path))) or session.scope(cwd):
                check_secret_value(ti)
                check_write(path, ti, session, tool)
        return
    if tool.startswith("mcp__") and session.scope(cwd):
        check_secret_value(ti)
        check_mcp(tool, ti, session)


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    try:
        evaluate(data)
    except SystemExit:
        raise
    except Exception as exc:  # a guard bug must not brick the session, but must not wave a risky command through either
        command = str((data.get("tool_input") or {}).get("command") or "")
        if RISKY_TEXT.search(command):
            block_always("không đọc được lệnh này (%s) — tách thành lệnh đơn giản hơn." % type(exc).__name__)
        sys.stderr.write("AgentFlow guard internal error (allowed): %s\n" % exc)


if __name__ == "__main__":
    main()
