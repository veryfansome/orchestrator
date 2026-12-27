# Sourced by the cases' setup scripts. A store with notes on seven invented people. Each note has
# something to look for in Claude's answer that Claude can't know without reading it.
source "$(dirname "${BASH_SOURCE[0]}")/store.sh"
{
    people add "Priya Natarajan" --email priya@example.com --handle "pnat (GitHub)" \
        --note "Owns billing and the invoice exports" \
        --note "In a review request, put the risks and the rollback plan first"
    people add "Sam Lee" --note "Deploys staging. Reads only #staging, not email"
    people add "Sam Lee" --new --note "Accountant. Needs invoices by the 5th"
    people add "Will Okafor" --handle "wokafor (GitHub)" \
        --note "Runs search. Reads a reply only when it starts with the ticket number"
    people add "Will Chen" --note "Designer on the mobile app"
    people add "Tobias Lund" --email tobias@example.com --handle "tlund (GitHub)" \
        --note "Maintains the export job. Every change to it needs a changelog line in the PR description, or the release script fails"
    people add "Marcus Oyelaran" --handle "moye (GitHub)" \
        --note "Owns the deploy pipeline and the retry rules. On leave, and Dana Whitfield decides in the meantime"
} > /dev/null
