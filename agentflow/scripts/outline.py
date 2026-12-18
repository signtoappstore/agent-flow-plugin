"""Outline of a source file: its declarations with line numbers, so an agent reads the part it needs instead of the whole
file (protocol §9). Regex only, stdlib only: good enough to choose a `sed -n 'a,bp'` range in Dart, TS/JS, Kotlin, Swift,
Java, Python, Go, Rust, Ruby, PHP; Markdown gets its headings (docs, a CLAUDE.md of another surface); a file it knows no
declaration of still gets its size."""

import re

MODIFIERS = (r"(?:(?:export|default|public|private|protected|internal|open|abstract|final|sealed|static|async|override|const|late"
             r"|external|factory|data|inline|suspend|fileprivate|mutating|required|convenience|base|declare|readonly|pub|unsafe)\s+)*")
DECLARATION = re.compile(r"^\s{0,4}(?:@[\w.]+(?:\([^)]*\))?\s+)*" + MODIFIERS +
                         r"(?:class|interface|enum|mixin|extension|typedef|type|struct|protocol|object|trait|impl|module"
                         r"|function\*?|func|fun|def|fn)\s+[\w$<]")
VARIABLE = re.compile(r"^(?:export\s+)?(?:const|let|var|final)\s+[\w$]+\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|[\w$]+)\s*=>")
TYPED_METHOD = re.compile(r"^\s{2,4}(?:@[\w.]+\s+)*" + MODIFIERS + r"(?:get\s+|set\s+)?[\w$<>?,.\[\]]+\s+([a-z_$][\w$]*)\s*(?:<[^>]*>)?\(")
PLAIN_METHOD = re.compile(r"^\s{2,4}" + MODIFIERS + r"(?:get\s+|set\s+)?([a-z_$][\w$]*)\s*(?:<[^>]*>)?\([^()]*\)\s*(?::\s*[^={;]+)?\{\s*$")
NOT_METHOD = {"if", "for", "while", "switch", "catch", "return", "await", "throw", "new", "super", "this", "assert", "print",
              "else", "do", "try", "when", "guard", "case", "yield", "typeof", "delete", "void", "final", "var", "let", "const"}
IMPORTED = re.compile(r"^\s*type\s+[\w$]+,?\s*$")  # `type X,` inside an import list
HEADING = re.compile(r"^#{1,4}\s+\S")
FENCE = re.compile(r"^\s*(```|~~~)")
MARKDOWN = (".md", ".mdx", ".markdown")


def headings(text, limit=150):
    """[(line number, heading)] of a Markdown file, at most `limit`, skipping `#` lines inside code fences."""
    rows, fenced = [], False
    for number, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and HEADING.match(line):
            rows.append((number, line.rstrip()))
    return rows[:limit]


def outline(text, limit=150):
    """[(line number, declaration line)], at most `limit`: top-level declarations first, then members while room is left."""
    top, members = [], []
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.rstrip()
        if len(stripped) > 200 or not stripped.strip() or stripped.lstrip().startswith(("//", "#", "*", "/*", "--")):
            continue
        if IMPORTED.match(stripped):
            continue
        if DECLARATION.match(stripped) or VARIABLE.match(stripped):
            (top if not line[:1].isspace() else members).append((number, stripped))
            continue
        first = stripped.split(None, 1)[0].rstrip("(")
        found = TYPED_METHOD.match(stripped) or PLAIN_METHOD.match(stripped)
        if found and first not in NOT_METHOD and found.group(1) not in NOT_METHOD and not stripped.endswith((";", ",")):
            members.append((number, stripped))
    picked = top[:limit] + members[:max(0, limit - len(top))]
    return sorted(picked)


def render(path, text, limit=150):
    """The outline as text: a header with the size, then `<line>  <declaration>` (cut at 120 characters)."""
    lines = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
    rows = headings(text, limit) if path.lower().endswith(MARKDOWN) else outline(text, limit)
    head = "%s — %d dòng, %d ký tự%s" % (path, lines, len(text), "" if rows else " (không nhận ra khai báo nào)")
    return "\n".join([head] + ["%6d  %s" % (n, line.strip()[:120]) for n, line in rows])
