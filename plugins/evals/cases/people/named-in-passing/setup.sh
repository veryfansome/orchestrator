#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/people.sh"
printf 'def export(rows):\n    return [r.total for r in rows]\n' > export.py
