#!/usr/bin/env python3
"""AgentFlow PostToolUse: keep the context of an agentflow subagent small (protocol §9). Every later request of a spawn
reads its whole context again, so what a tool prints is paid once per request that follows it.

1. A whole source file printed by one Bash command (`git show <ref>:<path>`, `cat <path>`, optionally after `cd <dir> &&`)
   longer than FILE_CAP characters reaches the agent as its outline and first lines, with the command for a range. The
   plugin's own files (protocol, procedures) are instructions, not code to search: they always reach the agent whole.
2. DEV: once the spawn's context passes `run.context_budget` (default 180k tokens, 0 = off), a note asks it to checkpoint
   at the next step boundary (dev-code.md §6), again every BUDGET_STEP tokens more. Read from the spawn's own transcript.

Only agentflow subagents; anything unexpected prints nothing, so the tool result stays as it was."""

import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import afconfig  # noqa: E402
import outline  # noqa: E402

FILE_CAP = 12000  # characters, ≈ 350 lines of code
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD_LINES = 40
BUDGET_DEFAULT = 180000
BUDGET_STEP = 40000
TAIL_BYTES = 400000
CD = r"(?:cd\s+\S+\s*&&\s*)?"
WHOLE_FILE = [re.compile(r"^\s*" + CD + r"git\s+(?:-C\s+\S+\s+)?show\s+(?P<ref>[^\s:]+):(?P<path>[^\s;&|<>]+)(?:\s+2>/dev/null)?\s*$"),
              re.compile(r"^\s*" + CD + r"cat\s+(?P<path>[^\s;&|<>-][^\s;&|<>]*)\s*$")]


def whole_file(command):
    """(ref or None, path) when the command prints exactly one whole file, else None."""
    for rule in WHOLE_FILE:
        found = rule.match(command or "")
        if found:
            return found.groupdict().get("ref"), found.group("path").strip("'\"")
    return None


def shorten(command, stdout):
    """The outline + first lines of a long file printed whole, or None to keep the output."""
    target = whole_file(command)
    if not target or len(stdout) <= FILE_CAP:
        return None
    ref, path = target
    if not ref and (path.startswith(("${CLAUDE_PLUGIN_ROOT}", "$CLAUDE_PLUGIN_ROOT"))
                    or os.path.isabs(path) and os.path.realpath(path).startswith(os.path.realpath(PLUGIN_ROOT) + os.sep)):
        return None
    lines = stdout.splitlines()
    ranged = ("git show %s:%s | sed -n 'a,bp'" % (ref, path)) if ref else ("sed -n 'a,bp' %s" % path)
    note = ("[AF:context] %s dài %d dòng (%d ký tự): thay vì cả file, đây là dàn ý + %d dòng đầu (protocol §9). "
            "Đọc đoạn cần: `%s` (Read: offset/limit). Thật sự cần cả file: thêm `| sed -n '1,$p'`."
            % (path, len(lines), len(stdout), HEAD_LINES, ranged))
    return "\n".join([note, "", outline.render(path, stdout, 80), "", "── %d dòng đầu ──" % HEAD_LINES] + lines[:HEAD_LINES])


def spawn_transcript(data):
    path, agent = str(data.get("transcript_path") or ""), str(data.get("agent_id") or "")
    if not path.endswith(".jsonl") or not re.match(r"^[\w-]+$", agent):
        return None
    return os.path.join(path[:-len(".jsonl")], "subagents", "agent-%s.jsonl" % agent)


def context_tokens(path):
    """The context of the spawn's last request: input + cache read + cache write of its newest usage."""
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - TAIL_BYTES))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return 0
    for line in reversed(lines):
        if '"usage"' not in line:
            continue
        try:
            usage = (json.loads(line).get("message") or {}).get("usage") or {}
        except ValueError:
            continue
        total = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        if total:
            return total
    return 0


def budget(cwd):
    try:
        cfg = afconfig.load_config(afconfig.repo_root(cwd) or cwd) or {}
    except Exception:  # a config error is the agent's to see elsewhere, never this hook's
        return BUDGET_DEFAULT
    value = (cfg.get("run") or {}).get("context_budget")
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else BUDGET_DEFAULT


def reminder(data):
    """The checkpoint note for a DEV spawn past its budget, once per BUDGET_STEP; None otherwise."""
    if data.get("agent_type") != "agentflow:dev":
        return None
    limit = budget(str(data.get("cwd") or "."))
    path = spawn_transcript(data)
    if not limit or not path:
        return None
    tokens = context_tokens(path)
    if tokens < limit:
        return None
    mark = os.path.join(tempfile.gettempdir(), "agentflow-context", str(data.get("agent_id")))
    try:
        with open(mark, encoding="utf-8") as fh:
            last = int(fh.read().strip() or 0)
    except (OSError, ValueError):
        last = 0
    if last and tokens < last + BUDGET_STEP:
        return None
    try:
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        with open(mark, "w", encoding="utf-8") as fh:
            fh.write(str(tokens))
    except OSError:
        return None
    return ("[AF:context] Context của lượt này ~%dk token, quá ngân sách `run.context_budget` %dk: mỗi request sau đọc lại cả "
            "khối này. Làm xong bước đang dở tới ranh giới gần nhất (commit + push, check của bước xanh) rồi checkpoint theo "
            "dev-code.md §6 Checkpoint context — lượt sau chạy context mới. Đang chờ flow, đang verify hay sắp giao review thì làm nốt."
            % (tokens // 1000, limit // 1000))


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    if not str(data.get("agent_type") or "").startswith("agentflow:"):
        return
    out = {"hookEventName": "PostToolUse"}
    response = data.get("tool_response")
    if data.get("tool_name") == "Bash" and isinstance(response, dict) and isinstance(response.get("stdout"), str):
        short = shorten(str((data.get("tool_input") or {}).get("command") or ""), response["stdout"])
        if short:
            out["updatedToolOutput"] = dict(response, stdout=short)
    note = reminder(data)
    if note:
        out["additionalContext"] = note
    if len(out) > 1:
        print(json.dumps({"hookSpecificOutput": out}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # never in the agent's way: the tool result stays as it was
        pass
