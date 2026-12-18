#!/usr/bin/env python3
"""AgentFlow SubagentStop check: an agent ends with the RESULT block (protocol §13), since that block is all the
orchestrator reads. Missing or malformed → the agent gets one more turn to write it. Never blocks twice. The auditor of
/agentflow:audit-improve's auditor works on no ticket: its stage is `audit`.

The block counts wherever the caller receives it: the last message, or the report the agent handed back with the
SubagentHandback tool (then the last message is empty or a line after it). Read from the spawn's own transcript.
An agent let stop frees its ticket for other sessions (scripts/claims.py)."""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import afconfig  # noqa: E402
import claims  # noqa: E402

RESULT = re.compile(r"^RESULT:\s*(\S+)\s*·\s*(ok|verify|continue|deploying|decide|waiting_human|needs_info|blocked|escalated|abort)\s*$", re.M)
HINT = "Kết thúc bằng đúng khối protocol §13: `RESULT: <stage hiện tại> · <ok|verify|continue|deploying|decide|waiting_human|needs_info|blocked|escalated|abort>`, `PR: #<m> @<sha>` (nếu có), `NOTE: …`."


TAIL_BYTES = 400000


def spawn_path(data):
    path = str(data.get("agent_transcript_path") or "")
    if not path:
        main, agent = str(data.get("transcript_path") or ""), str(data.get("agent_id") or "")
        if not main.endswith(".jsonl") or not re.match(r"^[\w-]+$", agent):
            return ""
        path = os.path.join(main[:-len(".jsonl")], "subagents", "agent-%s.jsonl" % agent)
    return path


def spawn_issue(data):
    """`ISSUE: #n` of the prompt the spawn started with (its first user entry), or None."""
    try:
        with open(spawn_path(data), encoding="utf-8", errors="replace") as fh:
            for _, line in zip(range(20), fh):
                entry = json.loads(line)
                if entry.get("type") == "user":
                    content = (entry.get("message") or {}).get("content")
                    if isinstance(content, list):
                        content = " ".join(str(b.get("text") or "") for b in content if isinstance(b, dict))
                    return claims.issue_of(content)
    except (OSError, ValueError, AttributeError):
        return None
    return None


def release(data):
    if data.get("agent_type") not in claims.SPAWNED or not data.get("session_id"):
        return
    issue, root = spawn_issue(data), afconfig.main_root(str(data.get("cwd") or ".")) or afconfig.repo_root(str(data.get("cwd") or "."))
    if issue and root:
        claims.release(root, issue, data["session_id"])


def handed_back(data):
    """The newest report the spawn handed back to its caller (SubagentHandback), '' when none."""
    path = spawn_path(data)
    if not path:
        return ""
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - TAIL_BYTES))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        if "SubagentHandback" not in line:
            continue
        try:
            content = (json.loads(line).get("message") or {}).get("content") or []
        except ValueError:
            continue
        for block in reversed(content if isinstance(content, list) else []):
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "SubagentHandback":
                return str((block.get("input") or {}).get("message") or "")
    return ""


def verdict(data):
    """Return the reason to keep the agent running, or None."""
    if data.get("stop_hook_active") or not str(data.get("agent_type") or "").startswith("agentflow:"):
        return None
    match = RESULT.search(str(data.get("last_assistant_message") or "")) or RESULT.search(handed_back(data))
    if not match:
        return "Thiếu khối RESULT. " + HINT
    stages = ["audit"] if data.get("agent_type") == "agentflow:audit" else afconfig.STAGES  # the auditor has no ticket
    if match.group(1) not in stages:
        return "`%s` không phải stage hợp lệ (%s). %s" % (match.group(1), ", ".join(stages), HINT)
    return None


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    reason = verdict(data)
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
        return
    try:
        release(data)
    except Exception:  # freeing a claim must never keep an agent running; the claim ends with its session or TTL
        pass


if __name__ == "__main__":
    main()
