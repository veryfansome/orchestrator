# Sourced by the cases' setup scripts. Sets up the store as a new user has it. Each run has a
# temporary home directory, so this doesn't touch a real store, and it stops if it would.
set -euo pipefail
if [ -e ~/.orchestrator ]; then
    echo "$HOME already has a store; run the cases with evals/run" >&2
    exit 1
fi
PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../memory-extended/bin" && pwd):$PATH"
memory-extended-init > /dev/null
