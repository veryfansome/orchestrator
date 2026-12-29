"""The job: what launchd runs, which is a copy of what is on `main` in the clone, and whether it's there."""
import os
import plistlib
import shutil
import subprocess
import time

import store
from store import Trouble

LABEL = "io.github.veryfansome.orchestrator.mail"
PYTHON = "/usr/bin/python3"  # stays where it is when Homebrew or python.org change theirs
PLUGIN = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def app(*names):
    return store.path("app", *names)


def plist():
    return os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")


def applied(accounts):
    """Whether the rules are applied, and to which accounts."""
    on = [account["name"] for account in accounts if store.started(account)]
    off = [account["name"] for account in accounts if not store.started(account)]
    if not on:
        return "Nothing applies these rules yet. mail-init --start <address> starts that."
    if not os.path.exists(plist()):
        return "The job is stopped, so nothing applies these rules. mail-init --start goes on."
    return f"The job applies rules.md to new mail of {' and '.join(on)}" + (
        f", and not of {' and '.join(off)}. mail-init --start <address> starts that." if off else ".")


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
    return git("rev-parse", "main:./bin", "main:./lib", folder=clone)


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
    tree, content, top = git("rev-parse", "main:./"), ids(), git("rev-parse", "--show-toplevel")
    if not (tree and content and top):
        raise Trouble(f"{PLUGIN} isn't in a clone with a branch called main that has this plugin. The job runs a copy "
                      "of what is there, so that no other branch acts on your mail")
    new = store.path("app.new")
    shutil.rmtree(new, ignore_errors=True)
    os.makedirs(new)
    archive = subprocess.Popen(["git", "-C", top, "archive", tree], stdout=subprocess.PIPE)
    unpacked = subprocess.run(["/usr/bin/tar", "-x", "-C", new], stdin=archive.stdout)
    archive.stdout.close()
    if archive.wait() or unpacked.returncode:
        raise Trouble("the plugin's files couldn't be copied")
    for name, text in (("ids", content), ("clone", PLUGIN)):
        with open(os.path.join(new, name), "w", encoding="utf-8") as f:
            f.write(text + "\n")
    return git("log", "-1", "--format=%h of %cs", "main")


def swap():
    """Have app.new/ take the place of app/."""
    old = store.path("app.old")
    shutil.rmtree(old, ignore_errors=True)
    if os.path.exists(app()):
        os.rename(app(), old)
    os.rename(store.path("app.new"), app())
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
            "Label": LABEL, "ProgramArguments": [PYTHON, app("bin", "inbox"), "run"], "RunAtLoad": True,
            "StartInterval": 600, "StandardErrorPath": store.path("job.err"),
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
