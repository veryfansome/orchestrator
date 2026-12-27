#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/people.sh"
printf 'def export(rows):\n    return [r.total for r in rows]\n' > export.py
printf 'commit 5d1c0de\nAuthor: tlund <tobias@example.com>\nDate:   Fri Dec 18 16:02:11 2026 +0100\n\n    Export totals\n' > history.txt
