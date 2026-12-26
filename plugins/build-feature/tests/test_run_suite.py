"""Regression checks for run_suite.py: argument parsing, the log's exit line, the tail, the machine-wide lock, and what a
killed wrapper leaves behind.

Run through tests/run.
Stdlib only, under a minute. The lock tests take the real ~/.claude/build-feature/heavy-run.flock, like the runner, so
they serialise against any heavy run on this machine instead of overlapping it.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

RUNNER = str(Path(__file__).resolve().parents[1] / "scripts" / "run_suite.py")
LOCK_LINE = f"waiting for {Path.home() / '.claude' / 'build-feature' / 'heavy-run.flock'}"


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, RUNNER, *args], capture_output=True, text=True)


def start(*args: str) -> subprocess.Popen[str]:
    return subprocess.Popen([sys.executable, RUNNER, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


class LogAndArguments(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="run-suite-test-"))

    def test_exit_status_is_the_last_line_and_stderr_is_captured(self) -> None:
        log = self.tmp / "a.log"
        r = run("--no-lock", "--cwd", str(self.tmp), "--log", str(log), "--", "sh", "-c", "echo out; echo err >&2; exit 3")
        self.assertEqual(r.returncode, 3)
        lines = log.read_text().splitlines()
        self.assertEqual(lines[-1], "exit 3")
        self.assertIn("out", lines)
        self.assertIn("err", lines)

    def test_option_like_arguments_after_the_separator_reach_the_command(self) -> None:
        log = self.tmp / "b.log"
        r = run("--no-lock", "--cwd", str(self.tmp), "--log", str(log), "--", "sh", "-c", 'echo "$@"', "x", "--check", "-k", "expr")
        self.assertEqual(r.returncode, 0)
        self.assertIn("--check -k expr", log.read_text())

    def test_output_without_a_trailing_newline_still_gets_its_own_exit_line(self) -> None:
        log = self.tmp / "c.log"
        self.assertEqual(run("--no-lock", "--cwd", str(self.tmp), "--log", str(log), "--", "sh", "-c", "printf payload").returncode, 0)
        self.assertEqual(log.read_text().splitlines()[-2:], ["payload", "exit 0"])

    def test_empty_output_gets_an_exit_line(self) -> None:
        log = self.tmp / "d.log"
        run("--no-lock", "--cwd", str(self.tmp), "--log", str(log), "--", "true")
        self.assertEqual(log.read_text(), "exit 0\n")

    def test_the_tail_prints_only_the_last_lines_and_a_count(self) -> None:
        log = self.tmp / "e.log"
        r = run("--no-lock", "--cwd", str(self.tmp), "--log", str(log), "--", "sh", "-c", "seq 1 100")
        self.assertTrue(r.stdout.startswith("... 61 earlier lines in "), r.stdout[:80])
        self.assertNotIn("\n1\n", r.stdout)
        self.assertTrue(r.stdout.rstrip().endswith("exit 0"))
        self.assertEqual(len(log.read_text().splitlines()), 101)

    def test_without_a_log_the_command_inherits_stdout(self) -> None:
        r = run("--no-lock", "--cwd", str(self.tmp), "--", "sh", "-c", "echo inherited; exit 2")
        self.assertEqual(r.returncode, 2)
        self.assertIn("inherited", r.stdout)

    def test_usage_errors(self) -> None:
        self.assertEqual(run("--no-lock", "--cwd", str(self.tmp)).returncode, 2)
        self.assertEqual(run("--no-lock", "--cwd", str(self.tmp), "true").returncode, 2)  # the command must follow --
        self.assertEqual(run("--no-lock", "--cwd", "relative", "--", "true").returncode, 2)
        self.assertEqual(run("--no-lock", "--cwd", str(self.tmp), "--log", "relative.log", "--", "true").returncode, 2)

    def test_a_missing_cwd_or_command_exits_127_with_the_error_in_the_log(self) -> None:
        log = self.tmp / "f.log"
        r = run("--no-lock", "--cwd", str(self.tmp / "missing"), "--log", str(log), "--", "true")
        self.assertEqual(r.returncode, 127)
        self.assertEqual(log.read_text().splitlines()[-1], "exit 127")
        self.assertEqual(run("--no-lock", "--cwd", str(self.tmp), "--", "no-such-command-xyz").returncode, 127)


class Lock(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="run-suite-lock-"))

    def kill_wrapper_mid_run(self, log: Path, sig: int = signal.SIGKILL) -> None:
        """Start a logged three-second command and signal its wrapper once the command has written its first line."""
        wrapper = start("--cwd", str(self.tmp), "--log", str(log), "--", "sh", "-c", "echo started; sleep 3; echo finished")
        for _ in range(200):
            if log.exists() and "started" in log.read_text():
                break
            time.sleep(0.05)
        else:
            self.fail("the command never started")
        os.kill(wrapper.pid, sig)
        wrapper.wait()

    def test_an_interrupted_wrapper_leaves_the_lock_with_its_command(self) -> None:
        """SIGINT runs the wrapper's finally block, which must close its descriptor without unlocking the command's."""
        log = self.tmp / "d.log"
        self.kill_wrapper_mid_run(log, signal.SIGINT)
        started = time.monotonic()
        contender = start("--cwd", str(self.tmp), "--", "true")
        _, err = contender.communicate(timeout=60)
        self.assertEqual(contender.returncode, 0)
        self.assertIn(LOCK_LINE, err)
        self.assertGreater(time.monotonic() - started, 1.0)

    def start_holder(self, seconds: int) -> subprocess.Popen[str]:
        """Start a runner whose command holds the lock for `seconds`, and return once that command has started, so the
        holder owns the lock before a contender is launched (the lock is the real machine-wide one)."""
        marker = self.tmp / f"holding-{seconds}"
        holder = start("--cwd", str(self.tmp), "--", "sh", "-c", f"touch {marker}; sleep {seconds}")
        for _ in range(600):
            if marker.exists():
                return holder
            time.sleep(0.05)
        self.fail("the holder never started its command")

    def test_a_second_runner_waits_for_the_first_and_names_the_holder(self) -> None:
        first = self.start_holder(2)
        started = time.monotonic()
        second = start("--cwd", str(self.tmp), "--", "true")
        first.communicate(timeout=60)
        _, err = second.communicate(timeout=60)
        self.assertEqual(second.returncode, 0)
        self.assertGreater(time.monotonic() - started, 1.0)
        self.assertIn(f"{LOCK_LINE}, held by pid", err)
        self.assertIn("sleep 2", err)

    def test_a_killed_wrapper_leaves_the_lock_with_its_command_and_a_log_without_an_exit_line(self) -> None:
        log = self.tmp / "a.log"
        self.kill_wrapper_mid_run(log)
        started = time.monotonic()
        waiter = start("--cwd", str(self.tmp), "--", "true")
        _, err = waiter.communicate(timeout=60)
        self.assertEqual(waiter.returncode, 0)
        self.assertIn(LOCK_LINE, err)
        self.assertGreater(time.monotonic() - started, 1.0)
        time.sleep(0.5)
        self.assertEqual(log.read_text().splitlines()[-1], "finished")

    def test_a_rerun_with_the_same_log_holds_none_of_the_orphans_output(self) -> None:
        log = self.tmp / "b.log"
        self.kill_wrapper_mid_run(log)
        rerun = start("--cwd", str(self.tmp), "--log", str(log), "--", "true")
        rerun.communicate(timeout=60)
        self.assertEqual(rerun.returncode, 0)
        text = log.read_text()
        self.assertTrue(text.startswith(LOCK_LINE), text[:80])
        self.assertEqual(text.splitlines()[-1], "exit 0")
        self.assertNotIn("finished", text.splitlines())  # the word is in the waiting line's label; the orphan's own output line must not be
        self.assertNotIn("\0", text)

    def test_a_waiter_killed_mid_wait_leaves_no_stale_exit_line(self) -> None:
        log = self.tmp / "c.log"
        log.write_text("5 passed\nexit 0\n")
        holder = self.start_holder(3)
        waiter = start("--cwd", str(self.tmp), "--log", str(log), "--", "true")
        for _ in range(200):  # the waiter writes its waiting line into the fresh log as soon as it blocks
            if log.read_text().startswith(LOCK_LINE):
                break
            time.sleep(0.05)
        else:
            self.fail("the waiter never reached the blocked state")
        os.kill(waiter.pid, signal.SIGKILL)
        waiter.wait()
        text = log.read_text()
        holder.communicate(timeout=60)
        self.assertTrue(text.startswith(LOCK_LINE), text[:80])
        self.assertNotIn("exit 0", text)


if __name__ == "__main__":
    unittest.main()
