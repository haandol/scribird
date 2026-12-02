"""Pure shell source parsing for guard-bash.py; action policies stay in the guard."""

import re
import shlex


WRAPPERS = {"sudo", "env", "time", "command", "exec", "nohup", "caffeinate"}
SHELLS = {"bash", "sh", "zsh"}
OPERATORS = re.compile(r"^[;&|()<>\n]+$")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
REDIRECTIONS = {"<", ">", ">>", "<<", "<<<", "<>", ">|", ">&", "<&"}
LITERAL_OPERATORS = {char: chr(0xE000 + index) for index, char in enumerate(";&|()<>{}\n")}
RESTORE_OPERATORS = str.maketrans({value: key for key, value in LITERAL_OPERATORS.items()})


def heredoc_headers(line, quote):
    visible = list(line)
    index = 0
    while index < len(line):
        char = line[index]
        if char == "\\" and quote != "'":
            visible[index:index + 2] = [" "] * len(line[index:index + 2])
            index += 2
            continue
        if char == "#" and not quote and (index == 0 or line[index - 1].isspace()):
            visible[index:] = [" "] * (len(line) - index)
            break
        if char in "'\"" and (not quote or quote == char):
            quote = "" if quote else char
            visible[index] = " "
        elif quote:
            visible[index] = " "
        index += 1
    headers = []
    for match in re.finditer(r"(?<!<)<<(-?)(?!<)", "".join(visible)):
        remainder = line[match.end():].lstrip()
        end, word_quote = 0, ""
        while end < len(remainder):
            char = remainder[end]
            if char == "\\" and word_quote != "'":
                end += 2
                continue
            if char in "'\"" and (not word_quote or word_quote == char):
                word_quote = "" if word_quote else char
            elif not word_quote and (char.isspace() or char in ";&|()<>"):
                break
            end += 1
        raw = remainder[:end]
        try:
            delimiter = shlex.split(raw)
        except ValueError:
            continue
        if len(delimiter) == 1:
            start = match.end() + len(line[match.end():]) - len(line[match.end():].lstrip())
            headers.append((delimiter[0], any(char in raw for char in "'\"\\"), bool(match[1]), start, start + len(raw)))
    return headers, quote


def shell_source(command):
    """Separate data heredocs from shell source and enabled shell expansions."""
    lines = command.splitlines(keepends=True)
    source, expanding, documents = [], [], {}
    marker_prefix = "__harness_heredoc_"
    while marker_prefix in command:
        marker_prefix += "_"
    index, quote = 0, ""
    while index < len(lines):
        line = lines[index]
        headers, quote = heredoc_headers(line, quote)
        marked = line
        for ordinal, (delimiter, quoted, strip_tabs, start, end) in reversed(list(enumerate(headers))):
            marker = f"{marker_prefix}{len(documents) + ordinal}__"
            marked = marked[:start] + marker + marked[end:]
        source.append(marked)
        index += 1
        base = len(documents)
        for ordinal, (delimiter, quoted, strip_tabs, _, _) in enumerate(headers):
            body = []
            while index < len(lines):
                line = lines[index]
                index += 1
                candidate = line.lstrip("\t") if strip_tabs else line
                if candidate.rstrip("\r\n") == delimiter:
                    break
                body.append(line)
            if not quoted:
                expanding.append("".join(body))
            documents[f"{marker_prefix}{base + ordinal}__"] = "".join(body)
    source = "".join(source)
    scripts = [documents[marker] for commands, markers in heredoc_pipelines(source, documents)
               if any(shell_consumer(argv) for argv in commands) for marker in markers]
    return source, expanding, scripts


def substitution_end(text, index):
    depth, quote = 1, ""
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'":
            index += 2
            continue
        if char in "'\"" and (not quote or quote == char):
            quote = "" if quote else char
        elif not quote:
            depth += (char == "(") - (char == ")")
            if depth == 0:
                return index
        index += 1
    return len(text)


def substitutions(text, *, literal_quotes=False):
    quote, index = "", 0
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'":
            index += 2
            continue
        if not literal_quotes and char in "'\"" and (not quote or quote == char):
            quote = "" if quote else char
        elif not literal_quotes and not quote and char == "#" and (
                index == 0 or text[index - 1].isspace() or text[index - 1] in ";&|()"):
            end = text.find("\n", index)
            if end < 0:
                return
            index = end
        elif quote != "'" and text.startswith("$(", index) and not text.startswith("$((", index):
            end = substitution_end(text, index + 2)
            yield text[index + 2:end]
            index = end
        elif quote != "'" and char == "`":
            end = index + 1
            while end < len(text) and text[end] != "`":
                end += 2 if text[end] == "\\" else 1
            yield text[index + 1:end]
            index = end
        index += 1


def protect_literals(text):
    result, quote, index = [], "", 0
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'" and index + 1 < len(text):
            if text[index + 1] != "\n":
                result.append(char + LITERAL_OPERATORS.get(text[index + 1], text[index + 1]))
            index += 2
            continue
        if char in "'\"" and (not quote or quote == char):
            quote = "" if quote else char
            result.append(char)
        else:
            result.append(LITERAL_OPERATORS.get(char, char) if quote else char)
        index += 1
    return "".join(result)


def shell_tokens(command):
    def lex(text):
        lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()<>\n")
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        return list(lexer)

    try:
        tokens = lex(protect_literals(command))
    except ValueError:
        tokens = []
        for line in command.splitlines():
            try:
                tokens += lex(protect_literals(line)) + ["\n"]
            except ValueError:
                tokens.append("\n")
    return tokens


def simple_commands(command):
    """Split executable words while excluding redirection targets and literal operators."""
    current, redirected = [], False
    tokens = shell_tokens(command)
    for token in tokens:
        if redirected:
            redirected = False
            continue
        if token in REDIRECTIONS:
            if current and current[-1].isdigit():
                current.pop()
            redirected = True
        elif OPERATORS.match(token):
            if current:
                yield current
            current = []
        else:
            current.append(token.translate(RESTORE_OPERATORS))
    if current:
        yield current


def shell_consumer(argv):
    argv = list(argv)
    valued = {
        "sudo": {"-u", "-g", "-h", "-p", "-C", "-T", "-R", "-D", "-r", "-t",
                 "--user", "--group", "--host", "--prompt", "--close-from", "--chdir"},
        "env": {"-u", "--unset", "-C", "--chdir", "--argv0", "-S", "--split-string"},
        "time": {"-o", "--output", "-f", "--format"},
        "exec": {"-a"}, "caffeinate": {"-t", "-w"},
        "xargs": {"-I", "-L", "-n", "-P", "-s", "-E", "--max-args", "--max-procs", "--max-chars"},
    }
    while argv:
        if ASSIGNMENT.match(argv[0]):
            argv.pop(0)
        elif argv[0].rsplit("/", 1)[-1] in WRAPPERS | {"xargs"}:
            wrapper = argv.pop(0).rsplit("/", 1)[-1]
            while argv and argv[0].startswith("-"):
                flag = argv.pop(0)
                if flag == "--":
                    break
                if wrapper == "env" and (flag.startswith("-S") and len(flag) > 2 or
                                         flag.startswith("--split-string=")):
                    value = flag[2:] if flag.startswith("-S") else flag.split("=", 1)[1]
                    try:
                        argv[:0] = shlex.split(value)
                    except ValueError:
                        return False
                    continue
                if flag in valued.get(wrapper, set()) and argv:
                    value = argv.pop(0)
                    if wrapper == "env" and flag in ("-S", "--split-string"):
                        try:
                            argv[:0] = shlex.split(value)
                        except ValueError:
                            return False
        else:
            return argv[0].rsplit("/", 1)[-1] in SHELLS | {"source", "."}
    return False


def heredoc_pipelines(source, documents):
    current, commands, markers = [], [], set()
    redirected, continuation, inbound = False, False, []
    for token in shell_tokens(source):
        if redirected:
            marker = token.lstrip("-")
            if marker in documents:
                markers.add(marker)
            redirected = False
            continue
        if token in REDIRECTIONS:
            if current and current[-1].isdigit():
                current.pop()
            redirected = True
            continue
        operators = re.findall(r"\|\||&&|\|&|[;&|()\n]", token) if OPERATORS.match(token) else []
        if token in ("{", "}") and not current:
            operators = [token]
        if not operators:
            current.append(token.translate(RESTORE_OPERATORS))
            continuation = False
            continue
        for operator in operators:
            if operator == "\n" and continuation:
                continue
            if current:
                commands.append(current)
                current = []
            if operator in ("|", "|&"):
                continuation = True
            elif operator in ("(", "{"):
                inbound.append(continuation)
            elif operator in (")", "}"):
                if inbound:
                    inbound.pop()
            elif not any(inbound):
                yield commands, markers
                commands, markers, continuation = [], set(), False
    if current:
        commands.append(current)
    if commands or markers:
        yield commands, markers
