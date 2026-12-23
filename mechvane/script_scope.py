"""Which file, window and app a script means: SolidCraft's commands, or a variable or parameter of its own (#426, #430).

No TypeScript parser: it finds the bindings scripts use (const, let, var, the parameters of functions, also taken apart or with
a default) and how far each reaches. Only the early, clear answer: the dry run refuses file commands however they are written."""

import re

_TEXT = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\$])*`""", re.DOTALL)
_USE = re.compile(r"\b(file|window|app)\s*(?:\.|\[)")
_IDENT = re.compile(r"[\w$]+")
_CLOSE = {"(": ")", "[": "]", "{": "}"}
_NO_FUNCTION = ("if", "while", "for", "switch", "with", "await", "case", "return", "typeof", "in", "of", "new", "throw")


def reaches_files(source: str) -> bool:
    """Whether a script names file.*, window.* or app.* where no binding of its own covers it; comments and strings do not count."""
    code = _TEXT.sub(lambda m: " " if m[0][0] == "/" else '""', source)
    uses = [(m[1], m.start()) for m in _USE.finditer(code)]
    if not uses:
        return False
    own = _bindings(code)
    return any(not any(n == name and a <= at < b for n, a, b in own) for name, at in uses)


def _pairs(code: str) -> dict[int, int]:
    """{opening bracket: its closing one}; a bracket without its partner (in a template text) is left out."""
    out, stack = {}, []
    for i, c in enumerate(code):
        if c in _CLOSE:
            stack.append(i)
        elif c in ")]}":
            k = next((k for k in range(len(stack) - 1, -1, -1) if _CLOSE[code[stack[k]]] == c), None)
            if k is not None:
                out[stack[k]] = i
                del stack[k:]
    return out


def _space(code, i):
    while i < len(code) and code[i].isspace():
        i += 1
    return i


def _bindings(code: str) -> list[tuple[str, int, int]]:
    """(name, start, end) of every binding with the part of the code it covers."""
    pairs, out = _pairs(code), []

    def to_comma(i, end, types=False):
        """The next comma at this level, or `end`; `types`: commas in Map<K, V> do not count."""
        angle = 0
        while i < end:
            if code[i] in _CLOSE:
                i = pairs.get(i, i)
            elif types and code[i] == "<":
                angle += 1
            elif types and code[i] == ">" and code[i - 1] != "=":
                angle -= 1
            elif types and code[i] == "=" and code[i + 1:i + 2] != ">":
                types, angle = False, 0  # the default value after the type
            elif code[i] == "," and angle <= 0:
                return i
            i += 1
        return end

    def pattern(i, end):
        """Names bound by the pattern at `i`: an identifier, {a, b: c, d = 1} or [a, ...b]; and where it ends."""
        i = _space(code, i)
        if code.startswith("...", i):
            i = _space(code, i + 3)
        if i < end and code[i] in "{[" and i in pairs:
            names, at, stop = [], i + 1, pairs[i]
            while at < stop:
                at = _space(code, at)
                if code[i] == "{":  # a key with a colon names the property, the variable stands behind it
                    key = pairs.get(at, at) + 1 if code[at] == "[" else at + 2 if code[at] == '"' else getattr(_IDENT.match(code, at), "end", lambda: at)()
                    if code[_space(code, key)] == ":":
                        at = _space(code, key) + 1
                names += pattern(at, stop)[0]
                at = to_comma(at, stop) + 1
            return names, stop + 1
        m = _IDENT.match(code, i, end)
        return ([m[0]], m.end()) if m else ([], i)

    def parameters(start, end):
        names, at = [], start
        while at < end:
            found, after = pattern(at, end)
            after = _space(code, after)
            if after >= end or code[after] in ",=:?":
                names += found
            at = to_comma(after, end, types=True) + 1
        return names

    def expression_end(i):
        """Where the body of an arrow function without braces ends."""
        while i < len(code):
            if code[i] in _CLOSE and i in pairs:
                i = pairs[i]
            elif code[i] in ",;)]}":
                return i
            elif code[i] == "\n":  # a new statement, unless one of the lines says that it goes on
                before, after = code[:i].rstrip()[-1:], code[_space(code, i):][:1]
                if (before in '_$)]}"' or before.isalnum()) and after not in tuple(".?+-*/%&|<>=:,([") + ("",):
                    return i
            i += 1
        return i

    def body(i):
        i = _space(code, i)
        end = pairs.get(i, len(code)) if code[i:i + 1] == "{" else expression_end(i)
        functions.append((i, end))
        return end

    def statement_end(i):
        """Where the statement at `i` ends: the body of a loop."""
        i = _space(code, i)
        if code[i:i + 1] == "{":
            return pairs.get(i, i)
        m = re.compile(r"(?:(if|while|switch|for(?:\s+await)?)\s*(?=\()|(?:do|try)\s*(?=\{))").match(code, i)
        if not m:
            return expression_end(i)
        if not m[1]:  # do and try: only their first block
            return pairs.get(m.end(), i)
        end = statement_end(pairs[m.end()] + 1) if m.end() in pairs else i
        other = re.compile(r"[;}]?\s*else\b").match(code, end) if m[1] == "if" else None
        return statement_end(other.end()) if other else end

    functions = []
    for m in re.finditer(r"(?<![\w$.])([\w$]+)\s*=>", code):
        out.append((m[1], m.start(), body(m.end())))
    for a, b in pairs.items():
        if code[a] != "(":
            continue
        i = _space(code, b + 1)
        if code[i:i + 1] == ":":  # the type of what it returns
            i = _space(code, i + 1)
            i = pairs[i] + 1 if code[i:i + 1] == "{" and i in pairs else i
            i = getattr(re.compile(r"[^()=;{]*").match(code, i), "end")()
        if code.startswith("=>", i):
            i += 2
        else:
            named = re.search(r"([\w$]+)\s*(?:<[^()]*>\s*)?$", code[max(0, a - 200):a])
            function = re.search(r"(?<![\w$.])function\b[\s*]*[\w$]*\s*(?:<[^()]*>\s*)?$", code[max(0, a - 200):a])
            if code[i:i + 1] != "{" or not named or named[1] in _NO_FUNCTION or "\n" in code[b:i] and not function:
                continue  # a call or a condition, no function; `f(file)` and a block in the next line are two statements
        end = body(i)
        out += [(n, a, end) for n in parameters(a + 1, b)]

    blocks = [(a, b) for a, b in pairs.items() if code[a] == "{"]
    for m in re.finditer(r"(?<![\w$.])(const|let|var)(?=[\s{\[])", code):
        names, i = pattern(m.end(), len(code))
        while code[(i := expression_end(i)):i + 1] == ",":  # `const a = 1, file = 2`: a further name has a value
            more, i = pattern(i + 1, len(code))
            names += more if re.match(r"\s*=(?![=>])", code[i:i + 20]) else []
        head = next((a for a in pairs if code[a] == "(" and _space(code, a + 1) == m.start() and re.search(r"\bfor(\s+await)?\s*$", code[:a])), None)
        if m[1] != "var" and head is not None:  # a loop's own: to the end of its body
            a, b = head, statement_end(pairs[head] + 1)
        else:
            a, b = max([(a, b) for a, b in (functions if m[1] == "var" else blocks) if a < m.start() < b], default=(0, len(code)))
        out += [(n, a, b) for n in names]
    return out
