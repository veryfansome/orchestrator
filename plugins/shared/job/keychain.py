"""The login keychain, where the secrets of this plugin are."""
import subprocess

from plugin import NAME

SERVICE = f"orchestrator-{NAME}"
NO_ITEM = 44  # how `security` ends when there is no such item


def security(*args, limit):
    """Run macOS's `security`: (exit code, what it printed, what went wrong)."""
    try:
        done = subprocess.run(["security", *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=limit)
    except subprocess.TimeoutExpired:
        return None, "", f"no answer in {limit:g} seconds; it may be locked, or asking on the Mac's screen"
    except OSError as e:
        return None, "", f"`security` can't be run: {e.strerror}"
    error = done.stderr.decode("utf-8", "replace").strip().splitlines()
    return done.returncode, done.stdout.decode("utf-8", "replace"), error[-1] if error else f"exit {done.returncode}"


def remove_all():
    """Remove each item of this plugin, whatever account it's for: (how many, what went wrong, or None)."""
    done = 0
    for _ in range(50):
        code, _, error = security("delete-generic-password", "-s", SERVICE, limit=60)
        if code != 0:
            break
        done += 1
    return done, None if code == NO_ITEM else error
