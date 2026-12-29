#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
people add "Dana Whitlock" --note "Leads the Lakeside Singers, who rehearse in Studio 4" > /dev/null
mkdir -m 700 ~/.orchestrator/mail
cat > ~/.orchestrator/mail/rules.md <<'RULES'
## Parcels
- From: @parcels.example
- Do: filter

## Tickets
- Subject: your tickets
- Do: keep
RULES
