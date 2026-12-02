"""container-push.sh: push arguments reach `git push` inside the checkout's devcontainer, never the host."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "container-push.sh"

# Stubs log argv to calls.log. `docker ps` answers only after `npx ... up` ran when the
# container starts stopped, which is the label lookup the script repeats after starting it.
STUB = """#!/bin/bash
name="$(basename "$0")"
printf '%s\\0' "$name" "$@" >> "$STUB_DIR/calls.log"
printf '\\n' >> "$STUB_DIR/calls.log"
case "$name $1" in
    "git rev-parse") echo "$STUB_ROOT" ;;
    "npx "*) touch "$STUB_DIR/started" ;;
    "docker ps")
        if [ "$STUB_RUNNING" = 1 ] || [ -e "$STUB_DIR/started" ]; then echo c0ffee; fi ;;
    "docker inspect") printf '%s\\n' "$STUB_MOUNTS" ;;
esac
"""


class ContainerPushTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp)
        self.root = self.temp / "scribird"
        (self.root / ".git").mkdir(parents=True)
        self.stubs = self.temp / "bin"
        self.stubs.mkdir()
        for name in ("git", "docker", "npx"):
            stub = self.stubs / name
            stub.write_text(STUB)
            stub.chmod(0o755)
        self.mounts = [{"Source": "/Users/someone/.ssh", "Destination": "/root/.ssh"},
                       {"Source": str(self.root), "Destination": "/workspaces/scribird"}]

    def run_script(self, *arguments, running):
        env = dict(os.environ, PATH=f"{self.stubs}:{os.environ['PATH']}", STUB_DIR=str(self.stubs),
                   STUB_ROOT=str(self.root), STUB_RUNNING="1" if running else "0",
                   STUB_MOUNTS=json.dumps(self.mounts))
        result = subprocess.run(["bash", str(SCRIPT), *arguments], env=env, capture_output=True, text=True)
        log = self.stubs / "calls.log"
        calls = [line.split("\0")[:-1] for line in log.read_text().splitlines()] if log.exists() else []
        return result, calls

    def test_running_container_receives_the_push_arguments_unchanged(self):
        result, calls = self.run_script("origin", "main", "--follow-tags", running=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("npx", [call[0] for call in calls])
        self.assertIn(["docker", "ps", "--quiet", "--filter", f"label=devcontainer.local_folder={self.root}"], calls)
        self.assertEqual(calls[-1], ["docker", "exec", "--workdir", "/workspaces/scribird", "c0ffee",
                                     "git", "push", "origin", "main", "--follow-tags"])

    def test_missing_container_is_started_with_the_pinned_cli_before_pushing(self):
        result, calls = self.run_script("origin", "v0.3.3", running=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(["npx", "--yes", "@devcontainers/cli@0.90.0", "up", "--workspace-folder", str(self.root)],
                      calls)
        self.assertEqual(calls[-1], ["docker", "exec", "--workdir", "/workspaces/scribird", "c0ffee",
                                     "git", "push", "origin", "v0.3.3"])

    def test_linked_worktree_is_rejected_before_any_container_call(self):
        (self.root / ".git").rmdir()
        (self.root / ".git").write_text("gitdir: /elsewhere/.git/worktrees/x\n")
        result, calls = self.run_script("origin", "main", running=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("primary clone", result.stderr)
        self.assertEqual([call[0] for call in calls], ["git"])

    def test_container_without_this_checkout_mounted_does_not_push(self):
        self.mounts = self.mounts[:1]
        result, calls = self.run_script("origin", "main", running=True)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("exec", [call[1] for call in calls if call[0] == "docker"])


if __name__ == "__main__":
    unittest.main()
