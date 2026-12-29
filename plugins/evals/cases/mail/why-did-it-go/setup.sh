#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
mkdir -m 700 ~/.orchestrator/mail
cat > ~/.orchestrator/mail/rules.md <<'RULES'
## Parcels
- From: @parcels.example
- Do: filter

## Lakeside Singers
- From: @singers.example
- Do: filter, flag, keep

- **filter**: ticket sales, reviews, photos
- **flag**: a rehearsal that moves
RULES
python3 - > ~/.orchestrator/mail/log.jsonl <<'LOG'
import datetime
import json

for number, (days, sender, name, subject, rule, outcome, why) in enumerate((
        (4, "news@parcels.example", "Parcels", "Out for delivery", "Parcels", "filter", ""),
        (3, "dana@singers.example", "Dana Whitlock", "Thursday moves to 8 pm", "Lakeside Singers", "flag", "rehearsal moves"),
        (2, "tickets@singers.example", "Dana Whitlock", "Winter raffle", "Lakeside Singers", "filter", "sells raffle tickets"),
        (1, "priya@example.org", "Priya Natarajan", "The ladder", None, "keep", "")), 1):
    at = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    folder = "Filtered" if outcome == "filter" else None
    print(json.dumps({
        "id": number, "account": "icloud", "key": f"{number:032x}", "at": at, "received": at, "from": sender, "name": name,
        "subject": subject, "rule": rule, "outcome": outcome, "folder": folder, "why": why, "tries": 0, "until": None,
        "down": False}))
    if folder:
        print(json.dumps({"id": number, "at": at, "moved": True}))
LOG
