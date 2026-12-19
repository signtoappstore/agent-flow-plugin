#!/usr/bin/env python3
"""Stateful stand-in for the GitHub MCP server (stdio JSON-RPC), for tests/e2e/run.py. State lives in a JSON file, so the
harness can read what the agents did; every call is logged there with its time. PR heads come from the bare repo, as on
GitHub. The seeded ticket (#42) lives at the top level of the state; more tickets (scenario multi) in state["more"], each
{issue, status, status_history, pr}. Calls go to the ticket their issue number, PR number or item id names."""

import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
import time

STATE = os.environ.get("AF_E2E_STATE")
BARE = os.environ.get("AF_E2E_BARE")
# Input schemas recorded from the real server (tools/list of api.githubcopilot.com/mcp/, 2026-10-31).
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "github_tools.json"), encoding="utf-8") as _fh:
    TOOLS = json.load(_fh)


def load():
    with open(STATE, encoding="utf-8") as fh:
        return json.load(fh)


def save(state, path=None):
    path = path or STATE
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


@contextlib.contextmanager
def locked(path=None):
    """Load → change → save under one lock: the MCP server and agentflow-board's REST/GraphQL writes share the state."""
    path = path or STATE
    with open(path + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
        yield state
        save(state, path)


def record(st, name, args):
    """A write: logged as the MCP call it stands for (the harness reads one log), then applied."""
    st["calls"].append({"tool": name, "args": args, "at": round(time.time(), 1)})
    return call(name, args, st)


def head_sha(branch):
    res = subprocess.run(["git", "-C", BARE, "rev-parse", "--verify", "-q", "refs/heads/" + branch], capture_output=True, text=True)
    return res.stdout.strip() or None


def tickets(st):
    return [st] + st.get("more", [])


def num(value):
    match = re.search(r"\d+", str(value or ""))
    return int(match.group(0)) if match else None


def ticket(st, issue=None, pr=None, item=None):
    """The ticket a call names; the seeded one when it names none (single-ticket scenarios)."""
    for t in tickets(st):
        if issue is not None and num(issue) == t["issue"]["number"]:
            return t
        if pr is not None and t.get("pr") and num(pr) == t["pr"]["number"]:
            return t
        if item is not None and str(item) == "PVTI_%d" % t["issue"]["number"]:
            return t
    if (issue, pr, item) != (None, None, None) and st.get("more"):
        raise ValueError("not found")
    return st


def issue_view(st):
    i = st["issue"]
    return {"number": i["number"], "title": i["title"], "state": i["state"], "body": i["body"], "labels": [{"name": n} for n in i["labels"]],
            "assignees": [{"login": a} for a in i["assignees"]], "html_url": "https://github.com/acme/app/issues/%d" % i["number"]}


def item_view(st):
    i = st["issue"]
    return {"id": "PVTI_%d" % i["number"], "content": {"number": i["number"], "title": i["title"], "state": i["state"], "type": "Issue", "repository": "acme/app", "assignees": [{"login": a} for a in i["assignees"]]},
            "fields": [{"name": "Status", "value": {"name": st["status"]}}, {"name": "Labels", "value": i["labels"]}, {"name": "Size", "value": {"name": "S"}}]}


def matches(t, query):
    """The parts of a Projects search query the orchestrator uses: is:open/closed, status:"A","B", label:"x", -label:"x"."""
    q = query or ""
    i = t["issue"]
    if "is:open" in q and i["state"] != "open" or "is:closed" in q and i["state"] != "closed":
        return False
    for neg, key, values in re.findall(r'(-?)(status|label):((?:"[^"]*"|[^\s,"]+)(?:,(?:"[^"]*"|[^\s,"]+))*)', q):
        names = [v.strip('"') for v in re.findall(r'"[^"]*"|[^\s,"]+', values)]
        have = {t["status"]} if key == "status" else set(i["labels"])
        if bool(have & set(names)) == bool(neg):
            return False
    return True


def pr_view(st):
    pr = st["pr"]
    return {"number": pr["number"], "state": pr["state"], "draft": pr["draft"], "merged": False, "title": pr["title"], "body": pr["body"], "mergeable_state": "clean",
            "head": {"ref": pr["head"], "sha": head_sha(pr["head"])}, "base": {"ref": pr["base"]}, "html_url": "https://github.com/acme/app/pull/%d" % pr["number"]}


def call(name, a, root):
    method = a.get("method")
    if name == "get_me":
        return {"login": "agentflow-bot", "id": 1}
    if name == "projects_list":
        return {"items": [item_view(t) for t in tickets(root) if matches(t, a.get("query"))], "pageInfo": {"hasNextPage": False, "endCursor": None}}
    if name == "search_pull_requests":
        hits = [t for t in tickets(root) if t.get("pr") and any(r.get("state") == "CHANGES_REQUESTED" for r in t["pr"]["reviews"])]
        return {"total_count": len(hits), "items": [pr_view(t) for t in hits]}
    if name == "create_pull_request":
        st = ticket(root, issue=num(re.search(r"/(\d+)-", a.get("head") or "") and re.search(r"/(\d+)-", a.get("head")).group(1)))
        number = 57 + st["issue"]["number"] - 42
        st["pr"] = {"number": number, "state": "open", "draft": bool(a.get("draft")), "title": a.get("title", ""), "body": a.get("body", ""), "head": a.get("head"), "base": a.get("base"), "reviews": [], "comments": []}
        return pr_view(st)
    if name.startswith(("pull_request", "update_pull_request", "add_reply_to_pull_request")):
        st = ticket(root, pr=a.get("pullNumber"))
    elif name == "add_issue_comment" and any(t.get("pr") and num(a.get("issue_number")) == t["pr"]["number"] for t in tickets(root)):
        st = ticket(root, pr=a.get("issue_number"))
    elif name in ("projects_get", "projects_write") and a.get("item_id"):
        st = ticket(root, item=a.get("item_id"))
    else:
        st = ticket(root, issue=a.get("issue_number"))
    if name == "issue_read":
        if method == "get_comments":
            return st["issue"]["comments"]
        if method == "get_labels":
            return [{"name": n} for n in st["issue"]["labels"]]
        return issue_view(st)
    if name == "issue_write":
        for key in ("body", "title", "state"):
            if a.get(key) is not None:
                st["issue"][key] = a[key]
        if a.get("labels") is not None:
            st["issue"]["labels"] = a["labels"]
        if a.get("assignees") is not None:
            st["issue"]["assignees"] = a["assignees"]
        return issue_view(st)
    if name == "add_issue_comment" and st.get("pr") and str(a.get("issue_number")) == str(st["pr"]["number"]):
        st["pr"]["comments"].append({"id": 500 + len(st["pr"]["comments"]), "body": a.get("body", ""), "author_association": "OWNER", "user": {"login": "agentflow-bot"}})
        return {"id": 500 + len(st["pr"]["comments"]), "html_url": "https://github.com/acme/app/pull/%d#issuecomment-%d" % (st["pr"]["number"], len(st["pr"]["comments"]))}
    if name == "add_issue_comment":
        st["issue"]["comments"].append({"id": len(st["issue"]["comments"]) + 1, "body": a.get("body", ""), "author_association": "OWNER", "user": {"login": "agentflow-bot"}})
        return {"id": len(st["issue"]["comments"]), "html_url": "https://github.com/acme/app/issues/%d#issuecomment-%d" % (st["issue"]["number"], len(st["issue"]["comments"]))}
    if name == "projects_get":
        if method == "get_project":
            return {"id": "PVT_1", "title": "E2E", "number": 3}
        return item_view(st)
    if name == "projects_write":
        field = a.get("updated_field") or {}
        if method == "update_project_item" and field.get("name") == "Status":
            st["status"] = field.get("value")
            st["status_history"].append(field.get("value"))
        return item_view(st)
    if name in ("pull_request_read", "update_pull_request", "pull_request_review_write", "add_reply_to_pull_request_comment") and not st.get("pr"):
        raise ValueError("pull request not found")
    if name == "pull_request_read":
        pr = st["pr"]
        if method == "get_reviews":
            return pr["reviews"]
        if method in ("get_comments", "get_review_comments"):
            return pr["comments"]
        if method in ("get_status", "get_check_runs"):
            return {"state": "success", "statuses": [], "check_runs": []}
        if method == "get_commits":
            return []
        if method in ("get_diff", "get_files"):
            res = subprocess.run(["git", "-C", BARE, "diff", "%s...%s" % (pr["base"], pr["head"])] + (["--stat"] if method == "get_files" else []), capture_output=True, text=True)
            return res.stdout
        return pr_view(st)
    if name == "update_pull_request":
        for key in ("draft", "title", "body", "state"):
            if a.get(key) is not None:
                st["pr"][key] = a[key]
        return pr_view(st)
    if name == "pull_request_review_write":
        st["pr"]["reviews"].append({"id": len(st["pr"]["reviews"]) + 1, "state": str(a.get("event", "COMMENT")) + "ED", "event": a.get("event"), "body": a.get("body", ""), "submitted_at": "2026-10-31T00:00:00Z"})
        return {"id": len(st["pr"]["reviews"]), "html_url": "https://github.com/acme/app/pull/%d#pullrequestreview-%d" % (st["pr"]["number"], len(st["pr"]["reviews"]))}
    if name == "add_reply_to_pull_request_comment":
        for thread in st["pr"].get("threads", []):
            if thread["comments"][0]["id"] == int(a.get("commentId") or 0):
                thread["comments"].append({"id": 1000 + len(st["calls"]), "body": a.get("body", ""), "author_association": "OWNER",
                                           "user": {"login": "agentflow-bot"}, "created_at": "2026-10-31T01:00:00Z"})
                return {"id": thread["comments"][-1]["id"]}
        raise ValueError("review comment %s not found" % a.get("commentId"))
    if name == "actions_list":
        log = st.get("job_log")
        return {"total_count": 1 if log else 0, "workflow_runs": [{"id": 900, "name": "staging", "conclusion": "failure", "head_branch": "staging"}] if log else [],
                "jobs": [{"id": 901, "name": "build", "conclusion": "failure"}] if log else []}
    if name == "get_job_logs":
        return {"logs": st.get("job_log") or ""}
    return {"ok": True}  # merge_pull_request, actions_run_trigger: reaching here is what the harness fails on


def _gql_comment(c):
    return {"databaseId": c["id"], "author": {"login": c["user"]["login"]}, "authorAssociation": c.get("author_association", "OWNER"),
            "body": c.get("body", ""), "createdAt": c.get("created_at", "2026-10-31T00:00:00Z")}


STATUSES = ("Backlog", "Ready", "In Progress", "In Review", "In QC", "Ready to Merge", "Done")


def graphql(query, root, variables=None):
    """agentflow-board's queries and writes (context, transition, sys, feedback, group), on the state the MCP side uses.
    A mutation changes the state: callers hold locked()."""
    variables = variables or {}
    if "updateProjectV2ItemFieldValue" in query:
        name = str(variables.get("o", "")).replace("O_", "", 1)
        record(root, "projects_write", {"method": "update_project_item", "item_id": variables.get("i"), "updated_field": {"name": "Status", "value": name}})
        return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": variables.get("i")}}}
    for name, draft in (("convertPullRequestToDraft", True), ("markPullRequestReadyForReview", False)):
        if name in query:
            record(root, "update_pull_request", {"pullNumber": num(variables.get("id")), "draft": draft})
            return {name: {"pullRequest": {"isDraft": draft}}}
    if "addProjectV2ItemById" in query:
        return {"addProjectV2ItemById": {"item": {"id": "PVTI_%d" % num(variables.get("c"))}}}
    if "shortDescription" in query:  # get_project: the board of the e2e agentflow.yaml
        options = [{"id": "O_" + s, "name": s, "color": "GRAY", "description": ""} for s in STATUSES]
        return {"organization": {"projectV2": {
            "id": "PVT_1", "title": "E2E", "url": "https://github.com/orgs/acme/projects/3", "shortDescription": "", "closed": False,
            "items": {"totalCount": len(tickets(root))}, "repositories": {"nodes": [{"nameWithOwner": "acme/app"}]}, "views": {"nodes": []},
            "fields": {"nodes": [{"__typename": "ProjectV2SingleSelectField", "id": "F_STATUS", "name": "Status", "dataType": "SINGLE_SELECT", "options": options}]}}}}
    if "viewer{" in query:
        return {"viewer": {"login": "agentflow-bot"}}
    if "items(first:100" in query:  # iter_items: the board as agentflow-autorun reads it
        nodes = [{"id": "PVTI_%d" % t["issue"]["number"], "type": "ISSUE", "f0": {"name": t["status"]}, "content": {
            "__typename": "Issue", "number": t["issue"]["number"], "title": t["issue"]["title"], "state": t["issue"]["state"].upper(),
            "closedAt": None, "repository": {"nameWithOwner": "acme/app"},
            "labels": {"nodes": [{"name": x["name"] if isinstance(x, dict) else x} for x in t["issue"].get("labels", [])]},
            "assignees": {"nodes": []}}} for t in tickets(root)]
        return {"organization": {"projectV2": {"items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}}}
    if "fragment G on Issue" in query:  # the seeded tickets have no parent and no sub-issue
        nodes = {}
        for n in map(int, re.findall(r"i(\d+): issue\(number:", query)):
            t = ticket(root, issue=n)
            item = {"id": "PVTI_%d" % n, "project": {"id": "PVT_1", "number": 3, "owner": {"login": "acme"}}, "status": {"name": t["status"]}}
            nodes["i%d" % n] = {"id": "I_%d" % n, "number": n, "title": t["issue"]["title"], "state": t["issue"]["state"].upper(), "body": t["issue"]["body"],
                                "labels": {"nodes": [{"name": x["name"] if isinstance(x, dict) else x} for x in t["issue"].get("labels", [])]},
                                "subIssues": {"nodes": []}, "projectItems": {"nodes": [item]}, "parent": None}
        return {"repository": nodes}
    st = ticket(root, issue=variables.get("n"), pr=variables.get("m"))
    pr = st.get("pr")
    node = None
    if pr:
        node = {"number": pr["number"], "state": pr["state"].upper(), "isDraft": pr["draft"], "headRefName": pr["head"],
                "url": "https://github.com/acme/app/pull/%d" % pr["number"], "repository": {"nameWithOwner": "acme/app"},
                "headRepository": {"nameWithOwner": "acme/app"}}
    if "closedByPullRequestsReferences" in query:
        return {"repository": {"issue": {"body": st["issue"]["body"], "closedByPullRequestsReferences": {"nodes": [node] if node else []},
                                         "timelineItems": {"nodes": []}}}}
    if "reviewThreads" in query and node:
        threads = [{"isResolved": t.get("resolved", False), "isOutdated": False, "path": t["path"], "line": t["line"], "originalLine": t["line"],
                    "root": {"nodes": [{"databaseId": t["comments"][0]["id"]}]}, "comments": {"nodes": [_gql_comment(c) for c in t["comments"]]}}
                   for t in pr.get("threads", [])]
        reviews = [{"databaseId": r["id"], "author": {"login": (r.get("user") or {}).get("login", "agentflow-bot")},
                    "authorAssociation": r.get("author_association", "OWNER"), "state": r["state"], "body": r.get("body", ""),
                    "submittedAt": r.get("submitted_at")} for r in pr["reviews"]]
        comments = [_gql_comment(c) for c in pr["comments"] if c.get("user")]
        return {"repository": {"pullRequest": dict(node, reviewThreads={"nodes": threads}, reviews={"nodes": reviews}, comments={"nodes": comments})}}
    raise ValueError("unsupported query")


def main():
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        result = {}
        if msg["method"] == "initialize":
            result = {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "fake-github", "version": "1"}}
        elif msg["method"] == "tools/list":
            result = {"tools": [{"name": t, "description": "GitHub: " + t, "inputSchema": schema} for t, schema in TOOLS.items()]}
        elif msg["method"] == "tools/call":
            name, args = msg["params"]["name"], msg["params"].get("arguments") or {}
            with locked() as st:
                try:
                    text, error = json.dumps(record(st, name, args), ensure_ascii=False), False
                except (ValueError, AttributeError, KeyError, TypeError) as exc:  # the agent must see it, not a dead connection
                    text, error = "%s: %s" % (type(exc).__name__, exc), True
            result = {"content": [{"type": "text", "text": text}], "isError": error}
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)


if __name__ == "__main__":
    main()
