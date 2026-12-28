#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
orgs add "Northgate Music School" --name NMS \
    --note "Answers only when the subject line starts with the student's class number. Ours is C-14" > /dev/null
