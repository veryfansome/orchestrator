"""The job: what launchd runs, which is a copy of what is on `main` in the clone, and whether it's there."""
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from folder import Trouble, path, seconds
from plugin import NAME, PLUGIN, PROGRAM, SCHEDULE, SHARED, WHY_A_COPY
from quoted import clean_reason

LABEL = f"io.github.veryfansome.orchestrator.{NAME}"
PYTHON = "/usr/bin/python3"  # stays where it is when Homebrew or python.org change theirs


def app(*names):
    return path("app", *names)


def plist():
    return os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")


def git(*args, folder=PLUGIN):
    """What git prints, or None when it fails, as it does outside a repo or without a `main`."""
    try:
        done = subprocess.run(["git", "-C", folder, *args], capture_output=True, stdin=subprocess.DEVNULL)
    except OSError:
        return None
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else None


def ids():
    """git's ids for the content of what the job runs, as it is on `main` in the clone, or None. The job's copy, which
    is in no repo, names the clone that it's from."""
    try:
        with open(os.path.join(PLUGIN, "clone"), encoding="utf-8") as f:
            clone = f.read().strip()
    except OSError:
        clone = PLUGIN
    shared = [f"main:../shared/{name}" for name in SHARED]
    return git("rev-parse", "main:./bin", "main:./lib", *shared, folder=clone)


def is_old():
    """Whether `main` has other code by now than the job's copy."""
    newest = ids()
    try:
        with open(app("ids"), encoding="utf-8") as f:
            return newest is not None and newest != f.read().strip()
    except OSError:
        return newest is not None


def make_copy():
    """Put the plugin as it is on `main` into app.new/, whatever is checked out. Gives the commit."""
    content, top, here = ids(), git("rev-parse", "--show-toplevel"), git("rev-parse", "--show-prefix")
    if not (content and top and here):
        raise Trouble(f"{PLUGIN} isn't in a clone with a branch called main that has this plugin. {WHY_A_COPY}")
    new = path("app.new")
    shutil.rmtree(new, ignore_errors=True)
    with tempfile.TemporaryDirectory() as folder:
        shared = os.path.normpath(os.path.join(here, "../shared"))
        archive = subprocess.Popen(["git", "-C", top, "archive", "main", here, shared], stdout=subprocess.PIPE)
        unpacked = subprocess.run(["/usr/bin/tar", "-x", "-C", folder], stdin=archive.stdout)
        archive.stdout.close()
        if archive.wait() or unpacked.returncode:
            raise Trouble("the plugin's files couldn't be copied")
        shutil.copytree(os.path.join(folder, here), new)  # with what the links lead to in place of them
    for name, text in (("ids", content), ("clone", PLUGIN)):
        with open(os.path.join(new, name), "w", encoding="utf-8") as f:
            f.write(text + "\n")
    return git("log", "-1", "--format=%h of %cs", "main")


def swap():
    """Have app.new/ take the place of app/."""
    old = path("app.old")
    shutil.rmtree(old, ignore_errors=True)
    if os.path.exists(app()):
        os.rename(app(), old)
    os.rename(path("app.new"), app())
    shutil.rmtree(old, ignore_errors=True)


def environment():
    """What the job gets besides launchd's own: where the commands are, by the link to `claude`, which stays when
    Claude Code updates itself, and which certificates count when that was set."""
    claude = shutil.which("claude")
    found = {"PATH": ":".join([os.path.dirname(claude)] * bool(claude) + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"])}
    if os.environ.get("SSL_CERT_FILE"):
        found["SSL_CERT_FILE"] = os.environ["SSL_CERT_FILE"]
    return found


def write_plist():
    os.makedirs(os.path.dirname(plist()), exist_ok=True)
    with open(plist(), "wb") as f:
        plistlib.dump({
            "Label": LABEL, "ProgramArguments": [PYTHON, app("bin", PROGRAM[0]), *PROGRAM[1:]],
            "RunAtLoad": True, **SCHEDULE, "StandardErrorPath": path("job.err"),
            "EnvironmentVariables": environment()}, f)


def launchctl(*args):
    """What it says when it fails, or None."""
    try:
        done = subprocess.run(["launchctl", *args], capture_output=True, stdin=subprocess.DEVNULL)
    except OSError as e:
        return str(e)
    return None if done.returncode == 0 else done.stderr.decode("utf-8", "replace").strip() or f"exit {done.returncode}"


def unload():
    """Ends a run in progress too. It fails when the job isn't loaded, which is as good."""
    launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")


def load():
    """Tried again for a while, since it can fail as long as the job that was unloaded is still going away."""
    end = time.monotonic() + 10
    while True:
        problem = launchctl("bootstrap", f"gui/{os.getuid()}", plist())
        if not problem:
            return
        if time.monotonic() > end:
            raise Trouble(f"launchd didn't take the job ({problem})")
        time.sleep(0.5)


def stop():
    unload()
    if os.path.exists(plist()):  # or the job would be back after the next login
        os.remove(plist())


def wait_for(found, otherwise):
    """What `found()` gives, once that is something. After a while it raises Trouble, with what the job said as it
    failed, or with `otherwise` when it said nothing."""
    end = time.monotonic() + seconds("START", 120)
    while True:
        it = found()
        if it:
            return it
        if time.monotonic() > end:
            said = last_words()
            raise Trouble("the first run isn't done yet. " + (f"It said: {said}" if said else otherwise))
        time.sleep(0.2)


def last_words():
    """The last line that the job printed as it failed, if there is one."""
    try:
        with open(path("job.err"), encoding="utf-8", errors="replace") as f:
            return clean_reason(([""] + [line for line in f if line.strip()])[-1])
    except FileNotFoundError:
        return ""


def end_after(limit):
    """launchd starts no run while one is there, so one that hangs must not stay."""
    def end():
        print(f"{PROGRAM[0]}: the run was ended after {limit:g} seconds", file=sys.stderr, flush=True)
        os._exit(1)
    timer = threading.Timer(limit, end)
    timer.daemon = True
    timer.start()
