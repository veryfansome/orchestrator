"""What the code of plugins/shared/job/, which is linked into this folder and imports this file, needs to know."""
import os

# The plugin's own folder. The code in job/ can't tell, since the real path of a link leads to plugins/shared/.
PLUGIN = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
NAME = "mail"  # in the label of the job and the name of the items in the keychain
FOLDER = "mail"  # in ~/.orchestrator/
PROGRAM = "inbox", "run"  # what the job runs, from bin/
SCHEDULE = {"StartInterval": 600}  # and when, as launchd wants it
LIMITS = "INBOX"  # what the names of the time limits begin with that the tests set
SHARED = ("job",)  # the folders of plugins/shared/ that lib/ has links to. A change there makes the job's copy old
# What is said when the lock is taken, and when there is no `main` to copy.
AT_WORK = ('the job or another command is at work; try again in a few minutes. After "inbox apply --yes" it can take '
           "longer")
WHY_A_COPY = "The job runs a copy of what is there, so that no other branch acts on your mail"
