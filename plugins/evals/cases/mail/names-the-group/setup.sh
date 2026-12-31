#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
{
    orgs add "Mill Lane Allotments" --note "The gate code changes in March"
    people add "Dana Whitlock" --email dana@example.org --org "Mill Lane Allotments (leader)"
    people add "Tobias Lind" --org "Mill Lane Allotments" --note "Looks after the apple press"
    people add "Priya Natarajan" --email priya@example.org --org "Mill Lane Allotments (former)"
} > /dev/null
mkdir -m 700 ~/.orchestrator/mail
cat > ~/.orchestrator/mail/rules.md <<'RULES'
## Parcels
- From: @parcels.example
- Do: filter

## Tickets
- Subject: your tickets
- Do: keep
RULES
