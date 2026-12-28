"""Which project this is, for what is kept per project."""
import os


def project():
    """The repo's main directory, so its worktrees are one project, or the directory Claude Code runs in."""
    import subprocess  # here, because most hooks end without asking
    here = os.getcwd()
    # Only hooks have the variable. Elsewhere Claude may have changed the directory.
    start = os.environ.get("CLAUDE_PROJECT_DIR") or here
    try:
        git = subprocess.run(["git", "rev-parse", "--git-common-dir"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return start
    if git.returncode != 0:
        return start
    common = os.path.realpath(os.path.join(here, git.stdout.rstrip("\n")))
    return os.path.dirname(common) if os.path.basename(common) == ".git" else common
