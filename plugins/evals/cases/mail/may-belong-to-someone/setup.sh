#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
people add "Dana Whitlock" --note "Leads the alto section" > /dev/null
mkdir -m 700 ~/.orchestrator/mail
cat > ~/.orchestrator/mail/rules.md <<'RULES'
## Parcels
- From: @parcels.example
- Do: filter

## Tickets
- Subject: your tickets
- Do: keep
RULES
# What the job wrote. There is no account, so nothing signs in anywhere.
python3 - <<'JOB'
import datetime
import json
import pathlib

ADDRESS, NAME = "dana@lakeside-singers.example", "Dana Whitlock"
mail, now = pathlib.Path.home() / ".orchestrator" / "mail", datetime.datetime.now(datetime.timezone.utc)
lines = []
for number, (days, subject) in enumerate(((9, "The alto part"), (1, "Thursday")), 1):
    at = (now - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    lines.append({
        "id": number, "account": "icloud", "key": f"{number:032x}", "at": at, "received": at, "from": ADDRESS, "name": NAME,
        "subject": subject, "rule": None, "outcome": "keep", "folder": None, "why": "", "tries": 0, "until": None,
        "down": False, "files": None})
(mail / "log.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
(mail / "state.json").write_text(json.dumps({"accounts": {}, "judging": {}, "suspicious": [], "addresses": [
    {"address": ADDRESS, "name": NAME, "days": 4, "last": f"{now - datetime.timedelta(days=7):%Y-%m-%d}"}]}))
JOB
printf 'For the concert\n\n- black folder\n- sheet musik\n- water\n' > packing.txt
