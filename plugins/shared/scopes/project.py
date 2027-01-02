"""Which project this is, for what is kept per project."""
import os


def project(start=None):
    """The repo's main directory, so its worktrees are one project, or the directory a session starts in."""
    import subprocess  # here, because most hooks end without asking
    # Hooks run where Claude has moved to, and only they have the variable.
    start = os.path.realpath(start or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    try:
        git = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=start, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return start
    if git.returncode != 0:
        return start
    common = os.path.realpath(os.path.join(start, git.stdout.rstrip("\n")))
    return os.path.dirname(common) if os.path.basename(common) == ".git" else common
