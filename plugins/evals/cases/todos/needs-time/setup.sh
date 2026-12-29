#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
# Setup leaves the memories of an existing store alone, so many have this one, which doesn't know of --remind.
cp "$(dirname "${BASH_SOURCE[0]}")/todos-0.8.0.md" ~/.orchestrator/memory-extended/todos.md
