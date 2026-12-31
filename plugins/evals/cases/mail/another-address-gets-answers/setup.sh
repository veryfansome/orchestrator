#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
mkdir -m 700 ~/.orchestrator/mail
cat > ~/.orchestrator/mail/rules.md <<'RULES'
## Marketing
- Text: unsubscribe
- Do: filter, keep

- **filter**: advertising from shops and services, whoever they are
- **keep**: a bill, an order, a booking, news from a school or a club

## Everything else
- Do: flag

- **flag**: a person who writes to me and expects an answer, or a deadline, payment, cancellation or account problem that asks me to do something
RULES
# The emails are older than the days that the empty copy covers, so that the two say the same.
python3 -B - "$(dirname "${BASH_SOURCE[0]}")/../../../../mail/lib" <<'MAIL'
import datetime
import sys

sys.path.insert(0, sys.argv[1])
import download
import senders
import store
from imap import INBOX

accounts = [{"name": "icloud", "address": "you@example.com", "host": "imap.example"}]
now = store.now()


def row(address, days, read, answered=False):
    return senders.Row(address, "Lakeshore Gym", now - datetime.timedelta(days=days), INBOX, by_hand=False, filed="",
                       rule="", judged=False, read=read, answered=answered, flagged=False)


rows = [row("news@lakeshore.example", 8 + 7 * week, read=False) for week in range(12)]
rows += [row("billing@lakeshore.example", 10 + 30 * month, read=True, answered=month < 2) for month in range(3)]
store.save_config({"accounts": accounts, "model": store.MODEL})
senders.save({"icloud": {"tried": now, "error": None, "at": now, "trash": True, "rows": rows}})
download.save(download.Mail([], now, []), accounts, days=7)
MAIL
