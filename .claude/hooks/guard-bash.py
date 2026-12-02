#!/usr/bin/env python3
"""PreToolUse guard: Git pushes run inside the .devcontainer, and Git hooks are never bypassed.

Exit 2 blocks the call and returns the reason to the agent; anything else allows it.
Only executed command words are checked, so quoting a command in text or a heredoc is allowed.
"""

import importlib.util
import json
from pathlib import Path
import re
import sys


# The hook runs with -I -S, so load only the sibling parser, independent of cwd/sys.path.
try:
    spec = importlib.util.spec_from_file_location(
        "guard_bash_shell", Path(__file__).resolve().with_name("guard_bash_shell.py"))
    if spec is None or spec.loader is None:
        raise ImportError("shell parser loader unavailable")
    shell_parser = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shell_parser)
    WRAPPERS = shell_parser.WRAPPERS
    SHELLS = shell_parser.SHELLS
    ASSIGNMENT = shell_parser.ASSIGNMENT
    shell_source = shell_parser.shell_source
    substitutions = shell_parser.substitutions
    simple_commands = shell_parser.simple_commands
except Exception as error:
    print(f"Blocked by .claude/hooks/guard-bash.py: Cannot load required shell parser: {error}", file=sys.stderr)
    raise SystemExit(2)


HOST_PUSH = ("Pushes run only inside this repository's .devcontainer: `scripts/container-push.sh <git push "
             "arguments>` (AGENTS.md, Commit & Pull Request Guidelines). Never push from the macOS host "
             "or fall back to it.")
HOOK_BYPASS = "Never bypass Git hooks; stop and show the hook output to the user."
CONTAINER_RUNNERS = {"docker", "devcontainer"}
READ_CONFIG = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l"}
WRITE_CONFIG = {"--unset", "--unset-all", "--add", "--replace-all", "--edit", "-e"}


def normalize(argv):
    """Drop env assignments, wrappers and a shell running a script file to reach the real command."""
    argv = list(argv)
    while argv and (ASSIGNMENT.match(argv[0]) or argv[0].rsplit("/", 1)[-1] in WRAPPERS):
        argv.pop(0)
        while argv and argv[0].startswith("-"):
            argv.pop(0)
    if argv[:1] and argv[0].rsplit("/", 1)[-1] in SHELLS and len(argv) > 1 and not argv[1].startswith("-"):
        argv = argv[1:]
    return argv


def check(argv):
    argv = normalize(argv)
    if not argv:
        return None
    word = argv[0].rsplit("/", 1)[-1]
    if word in SHELLS and len(argv) > 2 and re.fullmatch(r"-[a-z]*c", argv[1]):
        return first_violation(argv[2])
    if word == "eval":
        return first_violation(" ".join(argv[1:]))
    if word == "git":
        return check_git(argv, in_container=False)
    if word == "container-push.sh":
        return check_git(["git", "push", *argv[1:]], in_container=True)
    if word in CONTAINER_RUNNERS or any(token.startswith("@devcontainers/cli") for token in argv[1:4]):
        inner = argv[argv.index("git"):] if "git" in argv else []
        return check_git(inner, in_container=True) if inner else None
    return None


def git_subcommand(argv):
    index, overrides = 1, []
    while index < len(argv) and argv[index].startswith("-"):
        if argv[index] in ("-c", "-C"):
            if argv[index] == "-c" and index + 1 < len(argv):
                overrides.append(argv[index + 1])
            index += 2
        else:
            index += 1
    return (argv[index] if index < len(argv) else None), argv[index + 1:], overrides


def check_git(argv, in_container):
    subcommand, rest, overrides = git_subcommand(argv)
    if any(option.lower().startswith("core.hookspath=") for option in overrides):
        return f"Overriding core.hooksPath disables the installed hooks. {HOOK_BYPASS}"
    flags = list(git_flags(rest, subcommand))
    if subcommand in ("commit", "push", "merge", "rebase", "am") and "--no-verify" in flags:
        return HOOK_BYPASS
    if subcommand == "commit" and "-n" in flags:
        return f"`git commit -n` skips hooks. {HOOK_BYPASS}"
    if subcommand == "config" and writes_hooks_path(rest):
        return f"Changing core.hooksPath disables the installed hooks. {HOOK_BYPASS}"
    if subcommand == "push" and not in_container:
        return HOST_PUSH
    return None


def writes_hooks_path(arguments):
    lowered = [token.lower() for token in arguments]
    if "core.hookspath" not in lowered or lowered[:1] in (["get"], ["list"]) or READ_CONFIG & set(lowered):
        return False
    has_value = lowered.index("core.hookspath") < len(lowered) - 1
    return lowered[:1] in (["set"], ["unset"]) or has_value or bool(WRITE_CONFIG & set(lowered))


def git_flags(arguments, subcommand):
    valued = {"m", "F", "C", "c", "t"}
    if subcommand == "push":
        valued.add("o")
    long_valued = {"--message", "--file", "--reuse-message", "--reedit-message", "--template",
                   "--author", "--date", "--fixup", "--squash", "--push-option", "--repo",
                   "--receive-pack", "--exec", "--strategy", "--strategy-option"}
    index = 0
    while index < len(arguments):
        token = arguments[index]
        index += 1
        if token == "--":
            break
        if token.startswith("--"):
            flag = token.split("=", 1)[0]
            yield flag
            if flag in long_valued and "=" not in token:
                index += 1
        elif token.startswith("-"):
            for offset, flag in enumerate(token[1:], 1):
                yield "-" + flag
                if flag in valued:
                    if offset == len(token) - 1:
                        index += 1
                    break


def first_violation(command):
    source, bodies, scripts = shell_source(command)
    for script in scripts:
        reason = first_violation(script)
        if reason:
            return reason
    for text, literal_quotes in [(source, False), *[(body, True) for body in bodies]]:
        for inner in substitutions(text, literal_quotes=literal_quotes):
            reason = first_violation(inner)
            if reason:
                return reason
    for argv in simple_commands(source):
        reason = check(argv)
        if reason:
            return reason
    return None


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    if payload.get("tool_name") != "Bash":
        return 0
    reason = first_violation(payload.get("tool_input", {}).get("command", ""))
    if not reason:
        return 0
    print(f"Blocked by .claude/hooks/guard-bash.py: {reason}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
