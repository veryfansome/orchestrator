"""Run one check, write its output to a log whose last line is its exit status, and keep heavy runs from overlapping.

usage:
  python3 run_suite.py [--no-lock] [--log <path>] --cwd <dir> -- <command...>

One form for every check, so each is a single plain command. `--` is required before the command. Without --no-lock the
command runs behind the machine-wide build-feature lock, which is what a full test suite and other heavy runs need; quick
checks such as lint and a reviewer's single-file test run pass --no-lock.

--log <path> replaces that file with a new one first (before any wait for the lock), writes the wait messages and the
command's stdout and stderr into it, appends `exit <status>` after the command exits, then prints the log's last lines
to stdout. The command writes to the file itself (not through a pipe), so a wrapper killed at any point (a tool
timeout, while waiting or mid-run) leaves a log without an exit line, which the orchestrator reads as "did not finish
under that call", never the previous run's log; and because the file is a new inode, an orphaned command of a killed
wrapper keeps writing to the old one and cannot interleave with a rerun. Without --log the command inherits stdout and
stderr.

The lock is an fcntl.flock on one file for the whole machine (LOCK, under the user's ~/.claude/build-feature, opened with
O_NOFOLLOW and checked to be a regular file of this user), not one per project or per worktree, and not under the temp
dir, which sessions may not share. The kernel grants the lock atomically and releases it when every holder of the open
file has exited, however it exits, so nothing here reaps a stale lock by hand and no two holders can ever overlap. The child inherits the descriptor
(pass_fds), so a wrapper killed mid-run keeps the lock held until its child exits too. The file names the command's
pid and label (and the wrapper's pid) so a waiter can say what it waits for, even after the wrapper is gone. Never
remove the file while a runner may exist: the holder keeps the old inode locked and the next runner would lock a new
one and run alongside it (a runner re-checks its inode after locking, which closes only the open-then-replaced window).
"""

from __future__ import annotations

import argparse
import collections
import fcntl
import os
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import IO

# User-owned, not under world-writable /tmp: a predictable /tmp path invites a symlink to a file the runner would then truncate.
LOCK_DIR = Path.home() / ".claude" / "build-feature"
LOCK = LOCK_DIR / "heavy-run.flock"
TAIL_LINES = 40


def note(message: str, log: IO[bytes] | None) -> None:
    print(message, file=sys.stderr, flush=True)
    if log is not None:
        log.write(f"{message}\n".encode())


def acquire(label: str, log: IO[bytes] | None) -> int:
    """Block until this process holds the lock; return the descriptor that holds it.

    The lock is the inode behind LOCK. If that file is removed while a run holds it, the holder keeps the old inode and
    the next runner would lock a new one and run alongside it; the runner therefore re-checks after locking that its
    inode is still the one at the path (closing the open-then-replaced window), and the docs say never to remove the file.
    """
    LOCK_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    while True:
        fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            os.close(fd)
            raise SystemExit(f"{LOCK} is not a regular file owned by this user; refusing to use it as the lock")
        waited = 0
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if waited % 60 == 0:
                    holder = os.pread(fd, 4096, 0).decode(errors="replace").strip() or "an unknown holder"
                    note(f"waiting for {LOCK}, held by {holder}", log)
                time.sleep(10)
                waited += 10
        try:
            current = os.stat(LOCK)
        except FileNotFoundError:
            current = None
        if current is not None and current.st_ino == os.fstat(fd).st_ino:
            break
        note(f"{LOCK} was replaced while this runner waited on it; locking the current file instead", log)
        os.close(fd)
    os.ftruncate(fd, 0)
    os.pwrite(fd, f"pid {os.getpid()} ({label})\n".encode(), 0)
    return fd


def release(fd: int) -> None:
    """Close the wrapper's descriptor only: the command's inherited descriptor keeps the flock until the command exits, so a
    wrapper interrupted mid-run (SIGINT, a tool cancelling it) never frees the lock under a command still running."""
    os.close(fd)  # not LOCK_UN: that would release the shared flock for the command too


def spawn(command: list[str], cwd: Path, fd: int | None, label: str, **io) -> int:
    """Start the command and wait for it; the lock file names the command's pid, which holds the lock after a killed wrapper."""
    proc = subprocess.Popen(command, cwd=cwd, pass_fds=(fd,) if fd is not None else (), **io)
    if fd is not None:
        os.ftruncate(fd, 0)
        os.pwrite(fd, f"pid {proc.pid} ({label}; wrapper {os.getpid()})\n".encode(), 0)
    status = proc.wait()
    if fd is not None:
        os.ftruncate(fd, 0)  # the command is gone, so the holder line is cleared for the next waiter
    return status


def run(command: list[str], cwd: Path, fd: int | None, label: str, log: IO[bytes] | None, log_path: Path | None) -> int:
    if log is None or log_path is None:
        try:
            return spawn(command, cwd, fd, label)
        except OSError as e:  # the command is not on PATH, or --cwd does not exist
            print(e, file=sys.stderr)
            return 127
    # The log is the child's stdout, so the child's writes and the exit line below share one file offset.
    try:
        status = spawn(command, cwd, fd, label, stdout=log, stderr=subprocess.STDOUT)
    except OSError as e:
        log.write(f"{e}\n".encode())
        status = 127
    # The exit line must be a line of its own even when the command's last write had no trailing newline.
    size = os.fstat(log.fileno()).st_size
    if size and os.pread(log.fileno(), 1, size - 1) != b"\n":
        log.write(b"\n")
    log.write(f"exit {status}\n".encode())
    # Stream the log for its tail, keeping only the last lines and a count, so a long log never sits in memory.
    tail: collections.deque[str] = collections.deque(maxlen=TAIL_LINES)
    total = 0
    with open(log_path, "rb") as f:
        for raw in f:
            total += 1
            tail.append(raw.decode(errors="replace").rstrip("\n"))
    if total > TAIL_LINES:
        print(f"... {total - TAIL_LINES} earlier lines in {log_path}")
    print("\n".join(tail))
    return status


def main() -> int:
    parser = argparse.ArgumentParser(usage=__doc__.split("usage:")[1].split("\n\n")[0])
    parser.add_argument("--cwd", required=True, help="absolute directory the command runs in")
    parser.add_argument("--log", metavar="PATH", help="write the command's output here, with `exit <status>` as the last line")
    parser.add_argument("--no-lock", action="store_true", help="run without the heavy-run lock (quick checks such as lint, single-file test runs)")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command, after --")
    options = parser.parse_args()
    if options.command[:1] != ["--"] or len(options.command) < 2:
        parser.error("the command must follow a -- separator")
    command = options.command[1:]
    cwd = Path(options.cwd)
    if not cwd.is_absolute():
        parser.error("--cwd must be absolute")
    log_path = Path(options.log) if options.log else None
    if log_path is not None and not log_path.is_absolute():
        parser.error("--log must be absolute")
    log = None
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        # A new inode before any wait: an orphan of an earlier killed wrapper that still writes to the old file cannot interleave with this run.
        try:
            log_path.unlink()
        except FileNotFoundError:
            pass
        log = open(log_path, "w+b", buffering=0)  # unbuffered, so every line lands as written; readable, so the last byte can be checked
    label = f"{cwd}: {' '.join(command)}"[:300]
    try:
        fd = None if options.no_lock else acquire(label, log)
        try:
            return run(command, cwd, fd, label, log, log_path)
        finally:
            if fd is not None:
                release(fd)
    finally:
        if log is not None:
            log.close()


if __name__ == "__main__":
    sys.exit(main())
