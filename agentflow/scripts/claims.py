#!/usr/bin/env python3
"""AgentFlow ticket claims: a ticket is worked by one Claude session at a time, across every session on this machine — a
scheduled tick of `agentflow-autorun`, `/agentflow:do #n` a person typed, `/agentflow:audit-improve` promoting a ticket.
Without it, two sessions reading the same board spawn two agents on one ticket (one branch, one worktree, one staging run).

The PreToolUse guard claims the ticket when an orchestrator spawns `agentflow:sa|dev` for it (`ISSUE: #n` of the prompt), and
refuses a spawn or a board write (`agentflow-board transition|finalize|group-sync --issue n`) of another session while the
claim lives. SubagentStop (result-check) releases it once the agent ends with its RESULT. A claim also dies with the Claude
process that took it, or after TTL. One JSON file per ticket under ~/.claude/agentflow/claims/<repo>/; nothing on GitHub."""

import json
import os
import re
import subprocess
import time

TTL = 6 * 3600  # longer than any spawn (DEV with flows) — a claim whose process is unknown ends here
ISSUE = re.compile(r"^ISSUE:\s*#(\d+)\s*$", re.M)
CLAUDE = re.compile(r"(^|/)claude(\s|$)|claude-code|/claude/versions/")
SPAWNED = ("agentflow:sa", "agentflow:dev")  # the auditor works on no ticket


def home():
    return os.environ.get("AGENTFLOW_CLAIMS_DIR") or os.path.expanduser("~/.claude/agentflow/claims")


def folder(root):
    return os.path.join(home(), re.sub(r"[^A-Za-z0-9]+", "-", os.path.realpath(root)).strip("-")[-120:])


def path(root, issue):
    return os.path.join(folder(root), "%d.json" % int(issue))


def issue_of(prompt):
    found = ISSUE.search(str(prompt or ""))
    return int(found.group(1)) if found else None


def session_pid():
    """The Claude Code process this hook runs under (nearest ancestor whose command names claude), or None."""
    pid = os.getppid()
    for _ in range(6):
        try:
            out = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)], capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        parts = out.strip().split(None, 1)
        if len(parts) < 2:
            return None
        if CLAUDE.search(parts[1].split(" -", 1)[0]):
            return pid
        if int(parts[0]) <= 1:
            return None
        pid = int(parts[0])
    return None


def read(root, issue):
    try:
        with open(path(root, issue), encoding="utf-8") as fh:
            claim = json.load(fh)
    except (OSError, ValueError):
        return None
    return claim if isinstance(claim, dict) else None


def live(claim, now=None):
    if not claim:
        return False
    if (now or time.time()) - float(claim.get("at") or 0) > TTL:
        return False
    pid = claim.get("pid")
    if not pid:
        return True
    try:
        os.kill(int(pid), 0)
    except PermissionError:  # alive, owned by someone else
        return True
    except (OSError, ValueError, TypeError):
        return False
    return True


def holder(root, issue, session):
    """The live claim another session holds on this ticket, or None."""
    claim = read(root, issue)
    return claim if claim and claim.get("session") != session and live(claim) else None


def take(root, issue, session, agent, pid=None):
    os.makedirs(folder(root), exist_ok=True)
    target = path(root, issue)
    tmp = "%s.%d.tmp" % (target, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"issue": int(issue), "session": session, "agent": agent, "at": time.time(), "pid": pid}, fh)
    os.replace(tmp, target)


def release(root, issue, session):
    claim = read(root, issue)
    if claim and claim.get("session") == session:
        try:
            os.remove(path(root, issue))
        except OSError:
            pass


def clear(root, issue):
    try:
        os.remove(path(root, issue))
        return True
    except OSError:
        return False


def listing(root):
    out = []
    try:
        names = sorted(os.listdir(folder(root)))
    except OSError:
        return out
    for name in names:
        if name.endswith(".json") and name[:-5].isdigit():
            claim = read(root, int(name[:-5]))
            if claim:
                out.append(dict(claim, live=live(claim)))
    return out


def describe(claim):
    since = time.strftime("%H:%M", time.localtime(float(claim.get("at") or 0)))
    return "%s từ %s" % (str(claim.get("agent") or "agent").replace("agentflow:", "").upper(), since)
