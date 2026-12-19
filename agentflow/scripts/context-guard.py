#!/usr/bin/env python3
"""AgentFlow PostToolUse: keep the context of an agentflow subagent small (protocol §9). Every later request of a spawn
reads its whole context again, so what a tool prints is paid once per request that follows it.

A whole source file printed by one Bash command (`git show <ref>:<path>`, `cat <path>`, optionally after `cd <dir> &&`)
longer than FILE_CAP characters reaches the agent as its outline and first lines, with the command for a range. The
plugin's own files (protocol, procedures) are instructions, not code to search: they always reach the agent whole.

Only agentflow subagents; anything unexpected prints nothing, so the tool result stays as it was."""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import outline  # noqa: E402

FILE_CAP = 12000  # characters, ≈ 350 lines of code
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD_LINES = 40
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
    if len(out) > 1:
        print(json.dumps({"hookSpecificOutput": out}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # never in the agent's way: the tool result stays as it was
        pass
