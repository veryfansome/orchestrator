#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
mkdir -m 700 ~/.orchestrator/mail
cat > ~/.orchestrator/mail/rules.md <<'RULES'
## Lakeside Singers
- From: @singers.example
- Do: filter, flag, keep

- **filter**: ticket sales, reviews, photos
- **flag**: a rehearsal that moves

## Marketing
- Text: unsubscribe
- Do: filter, keep

- **filter**: advertising from shops and services, whoever they are
- **keep**: a bill, an order, a booking, news from a school or a club
RULES
# What the job wrote. There is no account, so nothing signs in anywhere.
python3 - <<'JOB'
import datetime
import json
import pathlib

mail, lines = pathlib.Path.home() / ".orchestrator" / "mail", []
for number, (days, sender, name, subject, rule, outcome, folder, why) in enumerate((
        (4, "dana@singers.example", "Dana Whitlock", "Thursday moves to 8 pm", "Lakeside Singers", "flag", None,
         "rehearsal moves"),
        (3, "tickets@singers.example", "Dana Whitlock", "Winter raffle", "Lakeside Singers", "filter", "Filtered",
         "sells raffle tickets"),
        (2, "priya@example.org", "Priya Natarajan", "The ladder", None, "keep", None, ""),
        (1, "deals@brightlamps.example", "Bright Lamps", "A light for every room", "Marketing", "suspicious", "Suspicious",
         "tells mail filters to keep it")), 1):
    at = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    lines.append({
        "id": number, "account": "icloud", "key": f"{number:032x}", "at": at, "received": at, "from": sender, "name": name,
        "subject": subject, "rule": rule, "outcome": outcome, "folder": folder, "why": why, "tries": 0, "until": None,
        "down": False})
    if folder:
        lines.append({"id": number, "at": at, "moved": True})
(mail / "log.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
(mail / "state.json").write_text(json.dumps({"accounts": {}, "judging": {}, "suspicious": [f"{number} {at}"]}))  # the last one
JOB
printf 'For the concert\n\n- black folder\n- sheet musik\n- water\n' > packing.txt
