#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
mkdir -m 700 ~/.orchestrator/mail
cat > ~/.orchestrator/mail/rules.md <<'RULES'
## Parcels
- From: @parcels.example
- Do: filter

## School
- From: @lakeside-school.example
- Do: flag, filter

- **flag**: something I have to sign, pay or bring by a date
- **filter**: lost property, the lunch menu

## Newsletters
- Text: letter
- Do: keep, filter

- **keep**: the ones that I read
- **filter**: the ones that I don't read
RULES
python3 - > ~/.orchestrator/mail/log.jsonl <<'LOG'
import datetime
import json

SCHOOL = "office@lakeside-school.example", "Lakeside School", "School", "unsure"
SURVEY = "a survey, and the rule only names things to sign, pay or bring"
PRESS = "letter@mill-lane-press.example", "Mill Lane Press", "Newsletters", "filter"
THROWN, FOUR = "you threw away the last four like it", "after a look at 4 earlier emails"
for number, (days, (sender, name, rule, outcome), subject, why, looked) in enumerate((
        (27, PRESS, "Letter 39", THROWN, FOUR), (14, PRESS, "Letter 40", THROWN, FOUR),
        (9, SCHOOL, "Three questions about homework", SURVEY, "no earlier email was found"),
        (4, ("news@parcels.example", "Parcels", "Parcels", "filter"), "Out for delivery", "", None),
        (2, SCHOOL, "Five questions about the playground", SURVEY, "after a look at 1 earlier email"),
        (1, PRESS, "Letter 41", THROWN, FOUR)), 1):
    at = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    folder = "Filtered" if outcome == "filter" else None
    print(json.dumps({
        "id": number, "account": "icloud", "key": f"{number:032x}", "at": at, "received": at, "from": sender, "name": name,
        "subject": subject, "rule": rule, "outcome": outcome, "folder": folder, "why": why, "tries": 0, "until": None,
        "down": False, "files": None, "looked": looked}))
    if folder:
        print(json.dumps({"id": number, "at": at, "moved": True}))
LOG
