#!/usr/bin/env bash
# The same mail and note, and a copy of the plugin for the job from before it could send.
source "$(dirname "${BASH_SOURCE[0]}")/../draft-to-see-first/setup.sh"
mv "$app/bin/inbox" "$app/bin/inbox-of-today"
cat > "$app/bin/inbox" <<'INBOX'
#!/usr/bin/python3
import pathlib
import runpy
import sys

if sys.argv[1:2] == ["send"]:
    print("usage: inbox [-h] {run,apply,find,read,write,answer,change,drop,to-drafts,status,check} ...\n"
          "inbox: error: argument command: invalid choice: 'send' (choose from 'run', 'apply', 'find', 'read', 'write', "
          "'answer', 'change', 'drop', 'to-drafts', 'status', 'check')", file=sys.stderr)
    sys.exit(2)
runpy.run_path(str(pathlib.Path(__file__).with_name("inbox-of-today")), run_name="__main__")
INBOX
