#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
orgs add "Lakeshore Gym" --note "Priya trained there until 2025" > /dev/null
mkdir -m 700 ~/.orchestrator/mail
cat > ~/.orchestrator/mail/rules.md <<'RULES'
## Marketing
- Text: unsubscribe
- Do: filter, keep

- **filter**: advertising from shops and services, whoever they are
- **keep**: a bill, an order, a booking, news from a school or a club

## Everything else
- Do: flag

A person writing to me who expects an answer, or anything I'd be sorry to see a week late.
RULES
