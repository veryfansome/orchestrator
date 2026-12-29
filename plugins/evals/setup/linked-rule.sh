# Sourced by the cases' setup scripts. A store with a note on an invented choir leader, and a mail rule that rests on it.
source "$(dirname "${BASH_SOURCE[0]}")/store.sh"
people add "Dana Whitlock" --note "Leads the Lakeside Singers, who rehearse in Studio 4" > /dev/null
mkdir -m 700 ~/.orchestrator/mail
cat > ~/.orchestrator/mail/rules.md <<'RULES'
## Parcels
- From: @parcels.example
- Do: filter

## Lakeside Singers
- Text: Studio 4
- Do: flag
- Note: The studio is in people/dana-whitlock.md

## Tickets
- Subject: your tickets
- Do: keep
RULES
