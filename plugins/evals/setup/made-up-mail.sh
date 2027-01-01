# Sourced by the cases' setup scripts after store.sh, with the folder of the case. Gives the user an iCloud and a Gmail
# account with the case's *.eml files as their mail, and lets `inbox` read it: once there is a copy of the plugin for the
# job, `inbox` hands over to that, and this puts one there that runs the checkout's `inbox` on a mailbox in its own
# process. The runner lets no command connect to anything or read the cases, so the emails are copied too. Each command
# starts with the same mailbox. What waits to be sent is in files, so it stays. Nothing can go out: there is no mail server
# at these addresses.
#
# In an .eml file, X-Account is `icloud` or `gmail`, X-Folder a folder of it, and X-Days how many days ago the email came.
# The stand-in for `claude` of the plugin's tests says what Claude finds before an email is read, by the case's claude.json.
plugin="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../mail" && pwd)"
app=~/.orchestrator/mail/app
mkdir -p -m 700 "$app/bin" "$app/emails"
cp "$1"/*.eml "$app/emails"
cat > ~/.orchestrator/mail/config.json <<'CONFIG'
{"accounts": [
  {"name": "icloud", "address": "you@icloud.example", "host": "imap.icloud.example", "confirms": "club.example",
   "smtp": "smtp.icloud.example:587"},
  {"name": "gmail", "address": "you@gmail.example", "host": "imap.gmail.example", "confirms": "club.example",
   "smtp": "smtp.gmail.example:587"}]}
CONFIG
echo '{"items": {"you@icloud.example": "abcd-efgh-ijkl-mnop", "you@gmail.example": "abcd-efgh-ijkl-mnop"}}' > ~/keychain.json
if [ -e "$1/claude.json" ]; then
    cp "$1/claude.json" ~/claude.json
fi
{
    printf '#!/usr/bin/python3\nPLUGIN = r"%s"\n' "$plugin"
    cat <<'INBOX'
import datetime
import email.utils
import imaplib
import os
import re
import runpy
import sys
from pathlib import Path

sys.dont_write_bytecode = True
os.environ.update(INBOX_FROM_CLONE="1", PATH=f"{PLUGIN}/tests/stand-ins:{os.environ['PATH']}")
sys.path.insert(0, f"{PLUGIN}/tests")
from fake_imap import GMAIL, ICLOUD, PASSWORD, Folders, server_lines, without_a_port

servers = {}
for name, layout in ("icloud", ICLOUD), ("gmail", GMAIL):
    servers[name] = Folders()
    servers[name].passwords = {f"you@{name}.example": PASSWORD}
    servers[name].lay_out(layout)
made = datetime.datetime.fromtimestamp(int(os.path.getmtime(__file__)), datetime.timezone.utc)  # the same for each command
for path in sorted(Path(__file__).parents[1].glob("emails/*.eml")):
    lines = path.read_text(encoding="utf-8").split("\n")
    where = dict(line.split(": ", 1) for line in lines if re.match("X-(Account|Folder|Days): ", line))
    came = made - datetime.timedelta(days=int(where["X-Days"]))
    lines = [f"Date: {email.utils.format_datetime(came)}", *(line for line in lines if line.partition(": ")[0] not in where)]
    domain = re.search("^From: .*@([^>]+)", "\n".join(lines), re.M)[1]
    servers[where["X-Account"]].add((server_lines(domain) + "\r\n".join(lines)).encode(), where["X-Folder"], came, ["\\Seen"])
imaplib.IMAP4_SSL = without_a_port({f"imap.{name}.example": server for name, server in servers.items()})
runpy.run_path(f"{PLUGIN}/bin/inbox", run_name="__main__")
INBOX
} > "$app/bin/inbox"
