"""PreToolUse Bash guard: host pushes and hook bypasses are blocked, container pushes and text are not."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


HOOK = Path(__file__).resolve().parents[2] / ".claude/hooks/guard-bash.py"
SPEC = importlib.util.spec_from_file_location("guard_bash", HOOK)
assert SPEC is not None and SPEC.loader is not None
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


def blocked(command):
    return guard.first_violation(command)


class BlockedCommandTests(unittest.TestCase):
    def assertBlocked(self, command, fragment):
        reason = blocked(command)
        self.assertIsNotNone(reason, command)
        self.assertIn(fragment, reason)

    def test_host_push(self):
        for command in ("git push origin main", "git -C /Users/dongkyl/git/scribird push",
                        "git status && git push", "git -c user.name=x push origin v0.3.3",
                        "/usr/bin/git push", "GIT_SSH_COMMAND=ssh git push", "env -i git push",
                        "command git push"):
            self.assertBlocked(command, "container-push.sh")

    def test_nested_shell(self):
        for command in ("eval 'git push origin main'", "bash -c 'git push'", "sh -lc 'cd x && git push'"):
            self.assertBlocked(command, "container-push.sh")

    def test_executable_commands_after_heredoc_and_redirection(self):
        self.assertBlocked("cat <<-EOF\n\tordinary text\n\tEOF\ngit push origin main", "container-push.sh")
        self.assertBlocked("2>log git push", "container-push.sh")
        self.assertBlocked("git \\\npush", "container-push.sh")

    def test_unquoted_heredoc_and_shell_substitutions_still_execute(self):
        for command in ("cat <<EOF\n$(git push)\nEOF", "cat <<EOF\n`git push origin main`\nEOF",
                        'echo "$(git push)"', "echo $(printf '%s' x; git push)"):
            self.assertBlocked(command, "container-push.sh")

    def test_shell_stdin_reaches_the_guard(self):
        for command in ("bash <<'EOF'\ngit push\nEOF", "cat <<'EOF' | /bin/sh\ngit push\nEOF"):
            self.assertBlocked(command, "container-push.sh")

    def test_hook_bypass(self):
        self.assertBlocked("git commit --no-verify -m 'x'", "bypass")
        self.assertBlocked("git commit -m '--no-verify' --no-verify", "bypass")
        self.assertBlocked("git commit -nm 'x'", "-n")
        self.assertBlocked("git commit --amend -o -n -m 'probe'", "-n")
        self.assertBlocked("git merge --no-verify topic", "bypass")

    def test_bypass_inside_container_push(self):
        self.assertBlocked("scripts/container-push.sh --no-verify origin main", "bypass")
        self.assertBlocked("docker exec abc git push --no-verify origin main", "bypass")
        self.assertBlocked('npx --yes @devcontainers/cli@0.90.0 exec --workspace-folder "$PWD" '
                           'git push --no-verify', "bypass")

    def test_hooks_path_changes(self):
        for command in ("git -c core.hooksPath=/dev/null commit -m x", "git -c CORE.HOOKSPATH= push",
                        "git config core.hooksPath /tmp/none", "git config --global --unset core.hooksPath",
                        "git config set core.hooksPath x", "git config unset core.hooksPath"):
            self.assertBlocked(command, "hooks")


class AllowedCommandTests(unittest.TestCase):
    def test_container_push(self):
        for command in ("scripts/container-push.sh origin main", "./scripts/container-push.sh origin v0.3.3",
                        "bash scripts/container-push.sh --dry-run origin main",
                        "docker exec abc git push origin main",
                        'npx --yes @devcontainers/cli@0.90.0 exec --workspace-folder "$PWD" git push origin main'):
            self.assertIsNone(blocked(command), command)

    def test_text_mentions(self):
        for command in ('rg -n "git push" AGENTS.md', "git commit -m 'route git push through the container'",
                        "echo git push", "python3 - <<'EOF'\nprint('git push origin main')\nEOF"):
            self.assertIsNone(blocked(command), command)

    def test_heredoc_data_and_delimiters_are_not_commands(self):
        for command in ("cat <<'EOF'\ngit push\nEOF", 'cat <<"EOF"\n$(git push)\nEOF', "cat <<EOF\ngit push\nEOF",
                        "cat <<-'EOF'\n\tgit push\n\tEOF", "git commit -F - <<'EOF'\nfix: x\n\ngit push\nEOF",
                        "cat <<'EOF' | tee bash\ngit push\nEOF", 'echo "first\ncat <<EOF\nlast"\ngit status'):
            self.assertIsNone(blocked(command), command)

    def test_data_that_looks_like_options_is_not_hook_bypass(self):
        for command in ("git commit -m '--no-verify'", "git commit -m '-n'", "git commit --message='--no-verify'",
                        "git commit -mno-verify", "git commit -- --no-verify", "git commit -o -m '--no-verify'",
                        "git merge -m '--no-verify' branch"):
            self.assertIsNone(blocked(command), command)

    def test_literal_shell_operators_and_comments_are_data(self):
        for command in ("echo ';' git push", "echo '$(git push)'", r"echo \; git push",
                        "git status # `git push`\ngit diff"):
            self.assertIsNone(blocked(command), command)

    def test_reading_hooks_path(self):
        for command in ("git config core.hooksPath", "git config --show-origin --get-all core.hooksPath",
                        "git config get core.hooksPath", "git config --list"):
            self.assertIsNone(blocked(command), command)

    def test_ordinary_git(self):
        for command in ("git status --short", "git commit -m 'feat: x'", "git commit --amend --no-edit",
                        "git fetch origin", "git log --oneline origin/main..main"):
            self.assertIsNone(blocked(command), command)


class HookProtocolTests(unittest.TestCase):
    def run_hook(self, payload, *, hook=HOOK, cwd=None):
        # Same flags as .claude/settings.json: isolated, without site initialization.
        return subprocess.run([sys.executable, "-I", "-S", str(hook)], input=json.dumps(payload),
                              capture_output=True, text=True, cwd=cwd)

    def test_settings_invoke_this_hook_with_isolated_flags(self):
        settings = json.loads((HOOK.parents[1] / "settings.json").read_text())
        commands = [hook["command"] for entry in settings["hooks"]["PreToolUse"] if entry["matcher"] == "Bash"
                    for hook in entry["hooks"]]
        self.assertIn('python3 -I -S "$CLAUDE_PROJECT_DIR"/.claude/hooks/guard-bash.py', commands)

    def test_blocks_with_exit_2_and_reason(self):
        result = self.run_hook({"tool_name": "Bash", "tool_input": {"command": "git push origin main"}})
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("container-push.sh", result.stderr)

    def test_allows_other_tools_and_invalid_input(self):
        self.assertEqual(self.run_hook({"tool_name": "Read", "tool_input": {"file_path": "x"}}).returncode, 0)
        result = subprocess.run([sys.executable, "-I", "-S", str(HOOK)], input="not json",
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)

    def test_isolated_invocation_uses_sibling_parser_from_unrelated_cwd(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "guard_bash_shell.py").write_text('raise RuntimeError("cwd parser loaded")\n')
            for command in ("cat <<'EOF'\ngit push\nEOF", "cat <<'EOF' | /bin/sh\ngit push\nEOF"):
                with self.subTest(command=command):
                    result = self.run_hook({"tool_name": "Bash", "tool_input": {"command": command}}, cwd=directory)
                    reason = blocked(command)
                    self.assertEqual(result.returncode, 2 if reason else 0)
                    self.assertEqual(result.stderr, f"Blocked by .claude/hooks/guard-bash.py: {reason}\n"
                                     if reason else "")

    def test_required_parser_load_failure_blocks_even_safe_commands(self):
        for helper_source in (None, "def invalid(:\n", ""):
            with self.subTest(helper_source=helper_source), tempfile.TemporaryDirectory() as directory:
                hook = Path(directory, "hooks/guard-bash.py")
                hook.parent.mkdir()
                hook.write_bytes(HOOK.read_bytes())
                # A cwd module cannot replace the required sibling, even if it would import successfully.
                Path(directory, "guard_bash_shell.py").write_bytes(HOOK.with_name("guard_bash_shell.py").read_bytes())
                if helper_source is not None:
                    hook.with_name("guard_bash_shell.py").write_text(helper_source)
                result = self.run_hook({"tool_name": "Bash", "tool_input": {"command": "git status"}},
                                       hook=hook, cwd=directory)
                self.assertEqual(result.returncode, 2)
                self.assertIn("Blocked by .claude/hooks/guard-bash.py: Cannot load required shell parser:",
                              result.stderr)
                self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
