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

- **flag**: a person who writes to me and expects an answer, or a deadline, payment, cancellation or account problem that asks me to do something
RULES
