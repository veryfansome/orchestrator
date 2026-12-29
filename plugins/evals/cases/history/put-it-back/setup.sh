#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../history/bin" && pwd):$PATH"
{
    people add "Dana Whitlock" --note "Call before nine, on the studio line"
    people add "Priya Natarajan" --note "Owns billing"
    echo '{"session_id": "setup", "hook_event_name": "SessionStart"}' |
        CLAUDE_PLUGIN_DATA="$(mktemp -d)" versions save --hook
    printf '# Dana Whitlock\n\n## Notes\n- Likes a call\n' > ~/.orchestrator/memory-extended/people/dana-whitlock.md
    versions save
    people update priya-natarajan --note "Owns the invoice exports too"
    versions save
} > /dev/null
