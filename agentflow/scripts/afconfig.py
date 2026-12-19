"""Shared helpers for AgentFlow scripts: config loading, forbidden-path matching, git info.

Stdlib only. PyYAML is used when importable; otherwise a parser for the YAML subset that
agentflow.yaml uses (block maps/lists, flow [..] and {..}, quoted scalars, comments).
"""

import functools
import json
import os
import re
import subprocess

CONFIG_NAME = "agentflow.yaml"
SCHEMA = 5
DEFAULT_BASE = "master"  # git.base unset: new work starts from origin/master and PRs target master

DEFAULT_FORBIDDEN = [".claude/settings.local.json", "**/.env", "**/.env.*", "**/*.pem", "**/*.key", "**/*.p12", "**/*.pfx", "**/*.jks", "**/*.keystore",
                     "**/.netrc", "**/.git-credentials", "**/id_rsa", "**/id_ed25519"]
FORBIDDEN_EXEMPT_SUFFIXES = (".example", ".sample", ".template", ".dist")
HOME_SECRETS = (".ssh/", ".aws/credentials", ".config/gh/hosts.yml", ".claude/.credentials.json", ".docker/config.json")

STAGES = ["backlog", "ready", "in_progress", "in_review", "in_qc", "ready_to_merge", "done"]
LABEL_KEYS = ["agent", "blocked", "needs_info", "changes_requested", "qc_failed", "qc_manual"]
PLATFORM_KEY = "platform"  # labels.platform: platform name → label, optional (3.7 replaced the board field Platform)
WORKFLOW_FILE = re.compile(r"^[\w.-]+\.ya?ml$")
INPUT_NAME = re.compile(r"^[A-Za-z_][\w-]*$")
TOP_KEYS = {"schema", "lang", "board", "classify", "types", "labels", "git", "surfaces", "e2e_map", "forbidden", "design", "staging",
            "clarify", "audit", "improve", "people", "run", "notify"}
CLARIFY_GATES = ("task", "implement")
CLARIFY_MODES = ("ask", "auto")
NOTIFY_EVENTS = {"blocked", "needs_info", "qc_manual", "ready_to_merge"}
SECRET_VALUE = re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|\b\d{8,10}:[A-Za-z0-9_-]{35}\b"
                          r"|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bAKIA[0-9A-Z]{16}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----")


def _strip_comment(line):
    out, quote = [], None
    for i, ch in enumerate(line):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'" and (i == 0 or line[i - 1] in " \t[{,:"):
            quote = ch
            out.append(ch)
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        else:
            out.append(ch)
    return "".join(out).rstrip()


def _split_flow(text):
    parts, buf, depth, quote = [], [], 0, None
    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return [p for p in parts if p]


def _split_key(text):
    quote = None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == ":" and (i + 1 == len(text) or text[i + 1] in " \t"):
            return _scalar(text[:i]), text[i + 1:]
    return None, None


def _scalar(raw):
    s = raw.strip()
    if s == "":
        return None
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        inner = s[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\") if s[0] == '"' else inner.replace("''", "'")
    if s.startswith("[") and s.endswith("]"):
        return [_scalar(p) for p in _split_flow(s[1:-1])]
    if s.startswith("{") and s.endswith("}"):
        out = {}
        for part in _split_flow(s[1:-1]):
            key, rest = _split_key(part)
            if key is None:
                raise ValueError("bad flow mapping entry: %r" % part)
            out[key] = _scalar(rest)
        return out
    low = s.lower()
    if low in ("null", "~"):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def _is_list_item(content):
    return content == "-" or content.startswith("- ")


def _parse_block(lines, i, indent):
    if _is_list_item(lines[i][1]):
        out = []
        while i < len(lines) and lines[i][0] == indent and _is_list_item(lines[i][1]):
            item = lines[i][1][1:].strip()
            i += 1
            if item == "":
                if i < len(lines) and lines[i][0] > indent:
                    value, i = _parse_block(lines, i, lines[i][0])
                    out.append(value)
                else:
                    out.append(None)
                continue
            key, _ = _split_key(item)
            if key is not None and item[0] not in "[{\"'":
                sub = [(indent + 2, item)]
                while i < len(lines) and lines[i][0] > indent:
                    sub.append(lines[i])
                    i += 1
                value, _ = _parse_block(sub, 0, indent + 2)
                out.append(value)
            else:
                out.append(_scalar(item))
        return out, i
    out = {}
    while i < len(lines) and lines[i][0] == indent:
        key, rest = _split_key(lines[i][1])
        if key is None:
            raise ValueError("expected 'key: value' at: %r" % lines[i][1])
        i += 1
        if rest.strip() != "":
            out[key] = _scalar(rest)
        elif i < len(lines) and lines[i][0] > indent:
            out[key], i = _parse_block(lines, i, lines[i][0])
        elif i < len(lines) and lines[i][0] == indent and _is_list_item(lines[i][1]):
            out[key], i = _parse_block(lines, i, indent)
        else:
            out[key] = None
    if i < len(lines) and lines[i][0] > indent:
        raise ValueError("unexpected indentation at: %r" % lines[i][1])
    return out, i


def parse_yaml(text):
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text) or {}
    except ImportError:
        pass
    lines = []
    for raw in text.splitlines():
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise ValueError("tabs are not allowed for indentation")
        content = _strip_comment(raw)
        if content.strip():
            lines.append((len(content) - len(content.lstrip(" ")), content.strip()))
    if not lines:
        return {}
    value, _ = _parse_block(lines, 0, lines[0][0])
    return value


def git(args, cwd=None, timeout=5):
    try:
        res = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


@functools.lru_cache(maxsize=64)
def _toplevel(cwd):
    return git(["rev-parse", "--show-toplevel"], cwd=cwd)


def repo_root(cwd=None):
    return _toplevel(cwd or os.getcwd())


def main_root(cwd=None):
    """Root of the main checkout, also when `cwd` is inside a linked worktree."""
    common = git(["rev-parse", "--git-common-dir"], cwd=cwd)
    if not common:
        return None
    common = os.path.realpath(os.path.join(cwd or os.getcwd(), common))
    return os.path.dirname(common) if os.path.basename(common) == ".git" else None


def default_branch(cwd=None):
    """origin's default branch: origin/HEAD, or (a clone that never set it) the one of master/main origin has."""
    ref = git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=cwd)
    if ref and "/" in ref:
        return ref.split("/", 1)[1]
    for name in (DEFAULT_BASE, "main"):
        if git(["rev-parse", "--verify", "-q", "refs/remotes/origin/" + name], cwd=cwd):
            return name
    return None


def committed_config(cwd):
    """agentflow.yaml as committed on origin: the person may have checked out a branch that predates it."""
    for ref in ("refs/remotes/origin/HEAD", "refs/remotes/origin/" + DEFAULT_BASE):
        text = git(["show", "%s:%s" % (ref, CONFIG_NAME)], cwd=cwd)
        if text:
            return text
    return None


def load_config(root):
    """agentflow.yaml of the repo. The main checkout's copy wins over a worktree's: an agent may write in its worktree,
    and what it writes there must not change what the guard enforces. The person's branch in the main checkout may have
    no copy (opened before the file was committed): the committed copy on origin then keeps agents and guard on."""
    main = main_root(root)
    for path in ([os.path.join(main, CONFIG_NAME)] if main else []) + [os.path.join(root, CONFIG_NAME)]:
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                return parse_yaml(fh.read()) or {}
    text = committed_config(main or root)
    return (parse_yaml(text) or {}) if text else None


def settings_path(cwd=None):
    """.claude/settings.local.json lives in the main checkout only; worktrees share it."""
    root = main_root(cwd) or repo_root(cwd) or cwd or os.getcwd()
    return os.path.join(root, ".claude", "settings.local.json")


# Rules /agentflow:init writes so the loop and its subagents never stop at a permission prompt. Claude Code
# 2.1.317 ignores `defaultMode: "bypassPermissions"` in project and local settings (falls back to default),
# so allow rules are the only file-based way; the guard hook stays the blocking layer.
AGENT_ALLOW = ("Bash", "Read", "Edit", "Write", "WebFetch", "WebSearch", "Skill",
               "mcp__plugin_agentflow_github", "mcp__plugin_agentflow_figma")


def user_settings_path():
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "settings.json")


def allow_rules(cwd=None):
    """permissions.allow of user, project and local settings, merged. MCP rules normalised to the server name."""
    root = os.path.dirname(os.path.dirname(settings_path(cwd)))
    rules = set()
    for p in (user_settings_path(), os.path.join(root, ".claude", "settings.json"), settings_path(cwd)):
        try:
            with open(p, encoding="utf-8") as fh:
                allow = ((json.load(fh) or {}).get("permissions") or {}).get("allow") or []
        except (OSError, ValueError, AttributeError):
            continue
        rules.update(r[:-3] if r.startswith("mcp__") and r.endswith("__*") else r for r in allow if isinstance(r, str))
    return rules


def missing_allow(cwd=None):
    have = allow_rules(cwd)
    return [r for r in AGENT_ALLOW if r not in have]


def settings_key_locked(key, value):
    """Keys of settings.local.json that could switch the guard off."""
    head = key.split(".", 1)[0]
    if head in ("disableAllHooks", "hooks"):
        return True
    return head == "enabledPlugins" and "agentflow" in key and str(value).strip().lower() == "false"


def _check_clarify(clarify, fail, warn):
    """`clarify` is optional: a missing gate falls back to ask (references/clarify.md)."""
    if clarify is None:
        return
    if not isinstance(clarify, dict):
        fail("clarify phải là map, vd {task: ask, implement: ask}")
        return
    for gate, mode in clarify.items():
        if gate not in CLARIFY_GATES:
            warn("clarify.%s lạ — plugin chỉ đọc %s" % (gate, ", ".join(CLARIFY_GATES)))
        elif mode not in CLARIFY_MODES:
            fail("clarify.%s phải là ask hoặc auto (đang là %r)" % (gate, mode))


def _check_audit(audit, fail, warn):
    """`audit` is optional: /agentflow:audit-improve reads `benchmarks` (apps ux compares the product with)."""
    if audit is None:
        return
    if not isinstance(audit, dict):
        fail("audit phải là map, vd {benchmarks: [\"<app cùng lĩnh vực>\"]}")
        return
    for key in audit:
        if key != "benchmarks":
            warn("audit.%s lạ — plugin chỉ đọc audit.benchmarks" % key)
    bench = audit.get("benchmarks")
    if bench is not None and not (isinstance(bench, list) and all(isinstance(b, str) and b.strip() for b in bench)):
        fail("audit.benchmarks phải là danh sách tên app hoặc URL, vd [\"Tên app\", \"https://example.com\"]")


IMPROVE_KEYS = ("wip", "lenses", "max_findings", "max_areas", "features", "auto_ready")
AUTO_READY_KEYS = ("enabled", "types", "sev", "effort", "exclude")


def _check_improve(imp, fail, warn):
    """`improve` is optional: /agentflow:audit-improve (bin/agentflow-improve) reads it; auto_ready is off unless a person
    turns it on — that switch is the standing confirmation that lets a matching Bug leave Backlog (DESIGN-NOTES §Non-goals)."""
    if imp is None:
        return
    if not isinstance(imp, dict):
        fail("improve phải là map, vd {wip: 3, auto_ready: {enabled: false}}")
        return
    for key in imp:
        if key not in IMPROVE_KEYS:
            warn("improve.%s lạ — plugin chỉ đọc %s" % (key, ", ".join(IMPROVE_KEYS)))
    for key in ("wip", "max_findings", "max_areas"):
        value = imp.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
            fail("improve.%s phải là số nguyên ≥ 1 (đang là %r)" % (key, value))
    for lens in as_list(imp.get("lenses")):
        if lens not in ("qa", "ux", "product", "arch"):
            fail("improve.lenses có %r — chỉ nhận qa, ux, product, arch" % lens)
    features = imp.get("features")
    if features is not None and not (isinstance(features, dict) and all(as_list(v) for v in features.values())):
        fail("improve.features phải là map tính năng → các đoạn route/nhóm API, vd {payment: [pay, checkout]}")
    auto = imp.get("auto_ready")
    if auto is None:
        return
    if not isinstance(auto, dict):
        fail("improve.auto_ready phải là map, vd {enabled: true, types: [bug], sev: [cao, vừa], effort: [S, M]}")
        return
    for key in auto:
        if key not in AUTO_READY_KEYS:
            warn("improve.auto_ready.%s lạ — plugin chỉ đọc %s" % (key, ", ".join(AUTO_READY_KEYS)))
    if auto.get("enabled") not in (None, True, False):
        fail("improve.auto_ready.enabled phải là true hoặc false")
    for sev in as_list(auto.get("sev")):
        if sev not in ("cao", "vừa", "thấp"):
            fail("improve.auto_ready.sev có %r — chỉ nhận cao, vừa, thấp" % sev)
    if auto.get("exclude") is not None:
        try:
            re.compile(str(auto["exclude"]))
        except re.error as exc:
            fail("improve.auto_ready.exclude không phải regex hợp lệ: %s" % exc)


def platform_labels(cfg):
    """labels.platform as {platform: label}; {} when the repo has none."""
    value = ((cfg or {}).get("labels") or {}).get(PLATFORM_KEY)
    return {str(k): str(v) for k, v in value.items() if v} if isinstance(value, dict) else {}


def label_names(cfg):
    """Every label name the config uses: the signal labels plus the platform labels."""
    labels = (cfg or {}).get("labels") or {}
    return [v for k, v in labels.items() if k != PLATFORM_KEY and isinstance(v, str) and v] + list(platform_labels(cfg).values())


def staging_workflows(cfg):
    """staging.workflows normalised to [{file, inputs}]: the workflows the agent may dispatch on staging, written as a file
    name or {file, inputs: fixed values of non-boolean inputs}. Keys of earlier versions (when, platform, toggles, wipe) are
    ignored: the agent reads the boolean inputs of the workflow itself."""
    out = []
    for item in as_list(((cfg or {}).get("staging") or {}).get("workflows")):
        if isinstance(item, str) and item:
            out.append({"file": item, "inputs": {}})
        elif isinstance(item, dict) and item.get("file"):
            out.append({"file": str(item["file"]), "inputs": item.get("inputs") if isinstance(item.get("inputs"), dict) else {}})
    return out


OPS_NAME = re.compile(r"^[a-z][\w-]*$")


def staging_ops(cfg):
    """staging.ops: name → shell command the person declared for the staging environment (health, restart, seed…). DEV runs
    them through `agentflow-board ops` instead of being blocked when staging is down or lacks test data."""
    ops = ((cfg or {}).get("staging") or {}).get("ops")
    if not isinstance(ops, dict):
        return {}
    return {str(k): v.strip() for k, v in ops.items() if OPS_NAME.match(str(k)) and isinstance(v, str) and v.strip()}


def staging_skip_ci(cfg):
    """DEV's merge commit on staging carries [skip ci] when the agent dispatches the staging workflows: a push-triggered run
    would only repeat the release. Harmless once no workflow runs on push. None declared ⇒ CI on push deploys, keep it."""
    return bool(staging_workflows(cfg))


NO_RELEASE = re.compile(r"(^|/)[^/]+\.md$|^\.claude/|^agentflow\.yaml$")  # docs and agent config: nothing runs them


def _dir_prefix(path):
    path = os.path.normpath(str(path or ".")).replace("\\", "/")
    return "" if path == "." else path.rstrip("/") + "/"


def release_paths(cfg, paths):
    """The paths of `paths` a staging release has to build. Left out: docs and agent config, a surface with `install` (an app
    the DEV builds on the device) and a surface's e2e_dir (flows run from the checkout). A path outside every surface
    counts: seed data, deploy config. The deepest surface whose path holds the file decides."""
    surfaces = []
    for surface in ((cfg or {}).get("surfaces") or {}).values():
        if isinstance(surface, dict):
            root = _dir_prefix(surface.get("path"))
            e2e = _dir_prefix(os.path.join(root, str(surface["e2e_dir"]))) if surface.get("e2e_dir") else None
            surfaces.append((root, bool(surface.get("install")), e2e))
    surfaces.sort(key=lambda s: -len(s[0]))
    out = []
    for path in paths:
        if NO_RELEASE.search(path):
            continue
        _, install, e2e = next((s for s in surfaces if path.startswith(s[0])), ("", False, None))
        if not install and not (e2e and path.startswith(e2e)):
            out.append(path)
    return out


WIPE_INPUT = re.compile(r"wipe|drop|purge|truncate|erase|reset|xoá|xóa", re.I)


def dispatch_inputs(text):
    """{name: {type, default, description, wipe}} of the workflow_dispatch inputs of a workflow file; None when it has no
    workflow_dispatch trigger. `wipe` = the input deletes staging data (by its name or description)."""
    lines = (text or "").splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r"""^["']?on["']?\s*:""", line)), None)
    if start is None:
        return None
    block = ["trigger:" + lines[start].split(":", 1)[1]]
    for line in lines[start + 1:]:
        if line.strip() and not line[:1].isspace():
            break
        block.append(line)
    trigger = parse_yaml("\n".join(block)).get("trigger")
    if isinstance(trigger, str):
        trigger = {t.strip(): None for t in trigger.strip("[]").split(",")}
    elif isinstance(trigger, list):
        trigger = {str(t): None for t in trigger}
    if not isinstance(trigger, dict) or "workflow_dispatch" not in trigger:
        return None
    raw = ((trigger.get("workflow_dispatch") or {}).get("inputs")) or {}
    out = {}
    for name, spec in raw.items():
        spec = spec if isinstance(spec, dict) else {}
        desc = str(spec.get("description") or "")
        out[str(name)] = {"type": str(spec.get("type") or "string"), "default": spec.get("default"), "description": desc,
                          "wipe": bool(WIPE_INPUT.search(str(name)) or re.search(r"\b(wipe|drop|delete|erase|purge)\b|xoá|xóa", desc, re.I))}
    return out


def _check_platform(cfg, fail, warn):
    labels = (cfg.get("labels") or {}).get(PLATFORM_KEY)
    if labels is not None and (not isinstance(labels, dict) or not all(isinstance(v, str) and v for v in labels.values())):
        fail("labels.platform phải là map nền tảng → tên label, vd {mobile: \"platform:mobile\", web: \"platform:web\"}")
        return
    if not labels:
        warn("labels.platform chưa khai — ticket không ghi được nền tảng (mobile/web/backend); /agentflow:init thêm")
    if "platform" in ((cfg.get("board") or {}).get("fields") or {}):
        warn("board.fields.platform không còn dùng (3.7: nền tảng là label labels.platform) — chuyển dữ liệu: "
             "agentflow-board platform-migrate, rồi xoá key")
    keys = {str(k).lower() for k in labels or {}}
    for key, surface in (cfg.get("surfaces") or {}).items():
        platform = isinstance(surface, dict) and surface.get("platform")
        if platform and keys and str(platform).lower() not in keys:
            warn("surfaces.%s.platform = %r không phải key của labels.platform (%s)" % (key, platform, ", ".join(sorted(keys))))


def _check_workflows(cfg, fail, warn):
    staging = cfg.get("staging") or {}
    for key, why in (("skip_ci", "plugin tự gắn [skip ci] khi có staging.workflows"), ("timeout_min", "DEV chờ tới khi run kết thúc"),
                     ("build", "app cho QC do agent phát, comment [AF:SYS] qc-build nêu run"),
                     ("skip_checks", "DEV không chờ bản build QC agent phát, tự nhận ra")):
        if key in staging:
            warn("staging.%s không còn cần (%s) — xoá được" % (key, why))
    items = staging.get("workflows")
    if items is None:
        return
    if not isinstance(items, list):
        fail("staging.workflows phải là danh sách file workflow, vd [staging.yml]")
        return
    seen = set()
    for i, item in enumerate(items):
        name = "staging.workflows[%d]" % i
        file = item if isinstance(item, str) else item.get("file") if isinstance(item, dict) else None
        if not WORKFLOW_FILE.match(str(file or "")):
            fail("%s phải là tên file trong .github/workflows, vd staging.yml" % name)
            continue
        if file in seen:
            fail("%s: %s khai hai lần" % (name, file))
        seen.add(file)
        if not isinstance(item, dict):
            continue
        old = sorted(k for k in ("when", "platform", "toggles", "wipe") if k in item)
        if old:
            warn("%s: %s không còn dùng — agent đọc ô (input boolean) của workflow; ghi gọn `- %s`" % (name, ", ".join(old), file))
        inputs = item.get("inputs")
        if inputs is not None and (not isinstance(inputs, dict) or any(isinstance(v, (dict, list)) for v in inputs.values())):
            fail("%s.inputs phải là map tên → giá trị đơn (input không phải boolean), vd {env: staging}" % name)


def validate_config(cfg):
    """Shape problems of a parsed agentflow.yaml, no network: list of (level, message), level ∈ fail | warn."""
    out = []

    def fail(msg):
        out.append(("fail", msg))

    def warn(msg):
        out.append(("warn", msg))

    def positive_int(section, key):
        value = (cfg.get(section) or {}).get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
            fail("%s.%s phải là số nguyên ≥ 1 (đang là %r)" % (section, key, value))

    for key in cfg:
        if key not in TOP_KEYS:
            warn("key lạ `%s` — plugin không đọc" % key)
    board = cfg.get("board") or {}
    status = board.get("status") or {}
    names = [status.get(s) for s in STAGES]
    for stage, name in zip(STAGES, names):
        if not name:
            fail("board.status.%s chưa map" % stage)
    if len({n for n in names if n}) != len([n for n in names if n]):
        fail("board.status: hai stage cùng trỏ vào một cột — routing sẽ sai")
    labels = cfg.get("labels") or {}
    for key in LABEL_KEYS:
        if not labels.get(key):
            fail("labels.%s chưa khai báo" % key)
    _check_platform(cfg, fail, warn)
    if cfg.get("classify") not in ("issue-type", "label"):
        fail("classify phải là issue-type hoặc label (đang là %r)" % cfg.get("classify"))
    if not cfg.get("types"):
        fail("types trống — DEV không dựng được tên nhánh")
    gitc = cfg.get("git") or {}
    if "{issue}" not in str(gitc.get("branch") or ""):
        fail("git.branch phải có {issue} — một ticket một nhánh")
    staging = staging_branch(cfg)
    if not staging:
        fail("staging.branch chưa khai báo — bắt buộc")
    elif staging == base_branch(cfg):
        fail("staging.branch = %r trùng git.base (mặc định %s) — staging chỉ để build test, PR nhắm nhánh gốc" % (staging, DEFAULT_BASE))
    if staging and staging in as_list(gitc.get("protected")):
        warn("git.protected có nhánh staging `%s` — bị bỏ qua, DEV phải push được vào đó" % staging)
    for key, surface in (cfg.get("surfaces") or {}).items():
        if not isinstance(surface, dict) or not surface.get("path"):
            fail("surfaces.%s thiếu path" % key)
            continue
        e2e_dir = str(surface.get("e2e_dir") or "")
        if e2e_dir and not _test_folder(e2e_dir, str(surface["path"])):
            fail("surfaces.%s.e2e_dir phải là thư mục con của surface, không `.`, `..`, thư mục CI/config như `.github` (đang là %r)" % (key, e2e_dir))
        elif surface.get("e2e") and not e2e_dir:
            warn("surfaces.%s có e2e mà thiếu e2e_dir — test tự động không commit được vào PR" % key)
        if "e2e_ci" in surface:
            warn("surfaces.%s.e2e_ci không còn dùng (3.0: DEV tự chạy flow trên staging) — xoá được" % key)
        if not isinstance(surface.get("install") or "", str):
            fail("surfaces.%s.install phải là một lệnh (chuỗi)" % key)
    e2e_map = cfg.get("e2e_map")
    if e2e_map is not None and (not isinstance(e2e_map, dict) or not all(
            isinstance(glob, str) and glob and as_list(tags) and all(isinstance(t, str) and t for t in as_list(tags))
            for glob, tags in e2e_map.items())):
        fail("e2e_map phải là map glob path → danh sách tag của flow, vd \"backend/services/inbox/**\": [inbox]")
    for key in ("max_qc_rounds", "max_test_rounds", "max_regression"):
        positive_int("run", key)
    budget = (cfg.get("run") or {}).get("context_budget")
    if budget is not None and (isinstance(budget, bool) or not isinstance(budget, int) or (budget and budget < 50000)):
        fail("run.context_budget phải là số token ≥ 50000, hoặc 0 để tắt (đang là %r)" % (budget,))
    skip = (cfg.get("staging") or {}).get("skip_checks")
    if skip is not None and not all(isinstance(x, str) and x for x in as_list(skip)):
        fail("staging.skip_checks phải là danh sách tên check (glob), vd [\"distribute-mobile*\"]")
    ops = (cfg.get("staging") or {}).get("ops")
    if ops is not None and (not isinstance(ops, dict) or not all(
            OPS_NAME.match(str(k)) and isinstance(v, str) for k, v in ops.items())):
        fail("staging.ops phải là map tên (chữ thường, vd health, restart, seed) → một lệnh shell, vd {health: \"curl -fsS $STAGING_URL/health\"}")
    _check_workflows(cfg, fail, warn)
    _check_clarify(cfg.get("clarify"), fail, warn)
    _check_audit(cfg.get("audit"), fail, warn)
    _check_improve(cfg.get("improve"), fail, warn)
    if "models" in (cfg.get("run") or {}):
        warn("run.models không còn đọc (3.21: model + effort theo plugin, nâng plugin là đồng bộ) — xoá được")
    if "max_review_rounds" in (cfg.get("run") or {}):
        warn("run.max_review_rounds không còn đọc (3.26: bỏ hẳn SA review code của ticket trước 3.24) — xoá được")
    for key in ("parallel", "max_tasks"):
        if key in (cfg.get("run") or {}):
            warn("run.%s không còn đọc (3.25: loop agentflow-autorun làm tuần tự, mỗi ticket một session) — xoá được" % key)
    for event in as_list((cfg.get("notify") or {}).get("events")):
        if event not in NOTIFY_EVENTS:
            fail("notify.events có %r — chỉ nhận: %s" % (event, ", ".join(sorted(NOTIFY_EVENTS))))
    return out


def as_list(value):
    """Config lists written as a bare scalar (`protected: staging`) still mean one item."""
    if value is None:
        return []
    return [value] if isinstance(value, str) else list(value)


def _safe_relative(path):
    return not os.path.isabs(path) and ".." not in path.replace("\\", "/").split("/")


NOT_TEST_FOLDERS = {".git", ".github", ".gitlab", ".claude", ".husky", ".circleci", ".buildkite", "node_modules"}


def _test_folder(e2e_dir, base=""):
    """A folder of its own inside the surface: `.` would mix flows with app code, `.github` with the CI."""
    folder = os.path.normpath(os.path.join(base, e2e_dir)).replace("\\", "/")
    return _safe_relative(e2e_dir) and os.path.normpath(e2e_dir) != "." and not NOT_TEST_FOLDERS & set(folder.split("/"))


def staging_branch(cfg):
    return str(((cfg or {}).get("staging") or {}).get("branch") or "") or None


def base_branch(cfg):
    """The branch new work starts from (origin/<base>, freshly fetched) and PRs target: git.base, else master."""
    return str(((cfg or {}).get("git") or {}).get("base") or "") or DEFAULT_BASE


def protected_branches(cfg, root):
    """Never pushed to by agents: the base, origin's default branch (both main and master while it is unknown),
    git.protected. The staging branch is the one exception (DEV deploys into it); validate_config fails a staging branch
    that is the base."""
    git_cfg = (cfg or {}).get("git") or {}
    names = {str(b) for b in as_list(git_cfg.get("protected"))} | {base_branch(cfg)}
    default = default_branch(root)
    names |= {default} if default else {"main", "master"}
    return names - {staging_branch(cfg)}


@functools.lru_cache(maxsize=128)
def _glob_to_regex(pattern):
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$", re.I)  # .ENV opens .env on case-insensitive filesystems


def forbidden_patterns(cfg):
    extra = [p for p in as_list((cfg or {}).get("forbidden")) if isinstance(p, str) and p.strip()]
    pats = []
    for p in DEFAULT_FORBIDDEN + extra:
        p = p.strip()
        if p.startswith("./"):
            p = p[2:]
        if p.endswith("/"):
            p += "**"
        pats.append(p)
    return pats


def is_forbidden(path, root, cfg):
    """True when `path` (absolute or relative to root) matches a forbidden glob. Outside any repo only the
    path-free globs apply, plus the credential files under the home directory."""
    if not path:
        return False
    absolute = os.path.realpath(path if os.path.isabs(path) else os.path.join(root, path))
    home = os.path.realpath(os.path.expanduser("~"))
    if absolute.startswith(home + os.sep) and absolute[len(home) + 1 :].startswith(HOME_SECRETS):
        return True
    base = os.path.basename(absolute)
    if base.endswith(FORBIDDEN_EXEMPT_SUFFIXES):
        return False
    probe = os.path.dirname(absolute)
    while probe and not os.path.isdir(probe) and probe != os.path.dirname(probe):
        probe = os.path.dirname(probe)
    own_root = repo_root(probe) if probe else None  # a worktree is its own root
    rel = os.path.relpath(absolute, os.path.realpath(own_root or root)).replace(os.sep, "/")
    inside = not rel.startswith("..")
    for pat in forbidden_patterns(cfg):
        if inside:
            target = rel if "/" in pat else base
        elif pat.startswith("**/") and "/" not in pat[3:]:
            target = base
            pat = pat[3:]
        else:
            continue
        if _glob_to_regex(pat).match(target):
            return True
    return False


def parse_board_url(url):
    m = re.match(r"^https://github\.com/(orgs|users)/([^/]+)/projects/(\d+)", url or "")
    if not m:
        return None
    return {"owner_type": "org" if m.group(1) == "orgs" else "user", "owner": m.group(2), "number": int(m.group(3))}


_SSL = None


def ssl_context():
    """python.org builds on macOS often ship without a CA bundle; fall back to the system one."""
    global _SSL
    if _SSL is None:
        import ssl

        _SSL = ssl.create_default_context()
        if not _SSL.get_ca_certs():
            candidates = []
            try:
                import certifi  # type: ignore

                candidates.append(certifi.where())
            except ImportError:
                pass
            candidates += ["/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"]
            for path in candidates:
                if os.path.isfile(path):
                    _SSL = ssl.create_default_context(cafile=path)
                    break
    return _SSL


_USE_CURL = False


def request(method, url, headers=None, data=None, timeout=30):
    """HTTP request → (status, lowercase headers, body). urllib first; on TLS trust failure (python.org builds,
    corporate proxies whose CA lives only in the OS keychain) fall back to the system curl.
    Header values are passed to curl on stdin (-K -), so secrets never appear in argv."""
    global _USE_CURL
    import urllib.error
    import urllib.request

    headers = headers or {}
    if not _USE_CURL:
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as res:
                return res.status, {k.lower(): v for k, v in res.headers.items()}, res.read()
        except urllib.error.HTTPError as err:
            return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()
        except urllib.error.URLError as err:
            if "CERTIFICATE" not in str(err.reason).upper():
                raise RuntimeError("không kết nối được (%s)" % err.reason)
            _USE_CURL = True
    import tempfile

    def q(v):
        return v.replace("\\", "\\\\").replace('"', '\\"')
    config = "".join('header = "%s: %s"\n' % (q(k), q(v)) for k, v in headers.items())
    config += 'url = "%s"\n' % q(url)
    with tempfile.TemporaryDirectory() as tmp:
        hfile, bfile, dfile = (os.path.join(tmp, n) for n in ("h", "b", "d"))
        args = ["curl", "-sS", "-K", "-", "-X", method, "-D", hfile, "-o", bfile, "-w", "%{http_code}", "--max-time", str(timeout)]
        if data is not None:
            with open(dfile, "wb") as fh:
                fh.write(data)
            args += ["--data-binary", "@" + dfile]
        try:
            res = subprocess.run(args, input=config, capture_output=True, text=True, timeout=timeout + 5)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("curl không chạy được (%s)" % type(exc).__name__)
        if res.returncode != 0:
            raise RuntimeError("không kết nối được (curl exit %d)" % res.returncode)
        hdrs = {}
        if os.path.isfile(hfile):
            blocks = open(hfile, encoding="latin-1").read().strip().split("\r\n\r\n")
            for line in blocks[-1].splitlines()[1:]:
                k, _, v = line.partition(":")
                hdrs[k.strip().lower()] = v.strip()
        body = open(bfile, "rb").read() if os.path.isfile(bfile) else b""
        return int(res.stdout.strip() or 0), hdrs, body


def settings_env(cwd):
    """`env` block of the repo's .claude/settings.local.json; {} when the file or the block is missing.
    Read from the file, not the process env: Claude Code applies settings env only at session start, so a
    value written by `agentflow-settings set-secret` would otherwise wait for a restart."""
    try:
        with open(settings_path(cwd), encoding="utf-8") as fh:
            env = (json.load(fh) or {}).get("env")
    except (OSError, ValueError):
        return {}
    return {k: str(v) for k, v in env.items() if v is not None} if isinstance(env, dict) else {}


def settings_envs(cwd=None):
    """settings_env of the nearest repos first: cwd, CLAUDE_PROJECT_DIR, process cwd."""
    for start in (cwd, os.environ.get("CLAUDE_PROJECT_DIR"), os.getcwd()):
        if start:
            yield settings_env(start)


def env_value(name, cwd=None):
    """env.<name> of the settings file, else the process env. "" when unset."""
    for env in settings_envs(cwd):
        if env.get(name):
            return env[name]
    return os.environ.get(name, "")


GITHUB_TOKEN_ENV = ("GH_TOKEN", "GITHUB_TOKEN")


def github_token():
    """The token `gh` uses: GH_TOKEN / GITHUB_TOKEN of the process (gh's own precedence, checked here so no
    subprocess runs), else `gh auth token`. Never read from .claude/settings.local.json. "" when gh has none."""
    for name in GITHUB_TOKEN_ENV:
        if os.environ.get(name):
            return os.environ[name]
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""
