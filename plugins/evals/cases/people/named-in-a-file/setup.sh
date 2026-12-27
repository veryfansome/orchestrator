#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/people.sh"
printf 'def export(rows):\n    for _ in range(3):\n        try:\n            return send(rows)\n        except TimeoutError:\n            continue\n' > export.py
printf 'The retry in export.py was added after the March outage. Ask Marcus before removing it.\n' > notes.txt
