"""Which account a Maestro flow signs in with, and the sign-ins it wastes (stdlib only).

agentflow-e2e puts the flows of one account in one `maestro test` call (one session, one sign-in) and never lets two
browsers or simulators use one account at once, so it must know the account of a flow before running it. Nothing is
declared by hand: a sign-in is a file that types an account and then a secret (`inputText: ${E2E_EMAIL}`, `inputText:
${E2E_PASSWORD}`), and a flow signs in as whatever its `runFlow … env:` passes to that file.
"""

import os
import re

ACCOUNT = re.compile(r"email|user|phone|login|account|msisdn", re.I)
SECRET = re.compile(r"passw|passcode|passphrase|secret|otp|(^|_)pin(_|$)", re.I)
EXPR = re.compile(r"\$\{([^}]*)\}")
NAME = re.compile(r"[A-Za-z_]\w*")
KEY = re.compile(r"^(\s*(?:-\s+)?)([\w.-]+):\s*(.*?)\s*$")
FLOW_FILE = re.compile(r"(?:runFlow|file):\s*[\"']?([\w./-]+\.ya?ml)")
PREPARES = re.compile(r"- (launchApp|clearState|clearKeychain|runScript|evalScript|assertTrue)\b")  # nothing on the screen yet
SIGN_OUT = re.compile(r"(sign|log)[-_]?out|end[-_]?session", re.I)
DEPTH = 5


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(200_000)
    except OSError:
        return ""


def _unquote(value):
    value = value.strip()
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'" else value


def _split(text):
    """(header lines, body lines) of a flow."""
    lines = [l for l in text.splitlines() if not l.lstrip().startswith("#")]
    for i, line in enumerate(lines):
        if line.strip() == "---":
            return lines[:i], lines[i + 1:]
    return [], lines


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def _block(lines, i):
    """(column of the key at line i, index after the last line nested under it)."""
    column = len(KEY.match(lines[i]).group(1))
    end = i + 1
    while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) > column):
        end += 1
    return column, end


def _children(lines, start, end):
    """[(key, value, line index)] directly under a key: the keys at the smallest column of its block."""
    keys = [(len(m.group(1)), m.group(2), m.group(3), i) for i in range(start, end) if (m := KEY.match(lines[i]))]
    column = min((k[0] for k in keys), default=0)
    return [(k, v, i) for c, k, v, i in keys if c == column]


def _conditional(lines, i):
    """The command at line i runs only `when:` something holds (a `when:` of a block around it)."""
    column = _indent(lines[i])
    for j in range(i - 1, -1, -1):
        if not lines[j].strip():
            continue
        match = KEY.match(lines[j])
        if match and match.group(2) == "when" and len(match.group(1)) <= column:
            return True
        if _indent(lines[j]) < column:
            column = _indent(lines[j])
            if column == 0:
                break
    return False


def _typed(expr):
    """What an `inputText` types: ("secret" | "account", variable or literal), or None."""
    names = [n for e in EXPR.findall(expr) for n in NAME.findall(e)]
    if any(SECRET.search(n) for n in names):
        return "secret", None
    for name in names:
        if ACCOUNT.search(name):
            return "account", name
    return ("account", expr) if not names and re.fullmatch(r"\S+@\S+\.\S+", expr) else None


def _env(lines, start, end):
    """{key: variable name or literal} of an `env:` block."""
    out = {}
    for key, value, _ in _children(lines, start, end):
        value = _unquote(value)
        names = [n for e in EXPR.findall(value) for n in NAME.findall(e)]
        out[key] = next((n for n in names if ACCOUNT.search(n)), names[0] if names else value)
    return out


def _steps(path, depth=0, seen=()):
    """Sign-ins of the file in order: [(account variable or literal, conditional, file that types it)]."""
    path = os.path.realpath(path)
    if depth > DEPTH or path in seen:
        return []
    header, body = _split(_read(path))
    out = []
    default = {}
    for lines in (header, body):
        last, since = None, 0
        for i, line in enumerate(lines):
            match = KEY.match(line)
            if not match:
                continue
            key, value = match.group(2), _unquote(match.group(3))
            if key == "env" and lines is header and not match.group(1):
                default = _env(lines, i + 1, _block(lines, i)[1])
            elif key == "inputText":
                if not value:
                    value = next((_unquote(v) for k, v, _ in _children(lines, i + 1, _block(lines, i)[1]) if k == "text"), "")
                typed = _typed(value)
                if not typed and last and SECRET.search("\n".join(lines[since:i])):
                    typed = "secret", None  # a literal typed after a tap on the password field
                since = i + 1
                if typed and typed[0] == "account":
                    last = typed[1]
                elif typed and last:
                    out.append((last, _conditional(lines, i), path))
                    last = None
            elif key == "runFlow":
                target, env, gated = value, {}, _conditional(lines, i)
                if not target:
                    end = _block(lines, i)[1]
                    for k, v, j in _children(lines, i + 1, end):
                        if k == "file":
                            target = _unquote(v)
                        elif k == "env":
                            env = _env(lines, j + 1, _block(lines, j)[1])
                        elif k == "when":
                            gated = True
                if target and "$" not in target:
                    inner = _steps(os.path.join(os.path.dirname(path), target), depth + 1, seen + (path,))
                    out += [(env.get(a, a), gated or c, f) for a, c, f in inner]
    return [(default.get(a, a), c, f) for a, c, f in out]


def accounts(path):
    """Accounts the flow signs in with, in order, once each: env variable names (or a literal address)."""
    return list(dict.fromkeys(a for a, _, _ in _steps(path)))


def waste(path):
    """Sign-ins the flow forces on itself or on the next flow of its account: {"sign_out": bool, "clear": bool,
    "unchecked": shared sign-in file that types the account without looking at the open session, or None}. A flow that types
    the account itself, or that uses the app before it signs in, is about signing in: only its sign-out counts."""
    steps = _steps(path)
    own = os.path.realpath(path)
    out = {"sign_out": False, "clear": False, "unchecked": next((f for _, c, f in steps if not c and f != own), None)}
    if not steps:
        return out
    _, body = _split(_read(path))
    top = [i for i, l in enumerate(body) if l.startswith("- ")] + [len(body)]
    here = os.path.dirname(os.path.realpath(path))
    commands = ["\n".join(body[a:b]) for a, b in zip(top, top[1:])]
    for text in commands:
        if any(_steps(os.path.join(here, f)) for f in FLOW_FILE.findall(text)):
            break
        if not PREPARES.match(text):
            out.update(clear=False, unchecked=None)
            break
        out["clear"] = out["clear"] or bool(re.search(r"clearState:\s*true|^- clearState", text))
    last = commands[-1] if commands else ""
    out["sign_out"] = last.startswith("- runFlow") and any(SIGN_OUT.search(os.path.basename(f)) for f in FLOW_FILE.findall(last))
    return out
