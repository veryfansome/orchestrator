#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/linked-rule.sh"
python3 - <<'REVIEW'
import datetime
import pathlib

rules = pathlib.Path.home() / ".orchestrator" / "mail" / "rules.md"
yesterday = datetime.date.today() - datetime.timedelta(days=1)
link = "- Note: The studio is in people/dana-whitlock.md\n"
rules.write_text(rules.read_text().replace(
    link, f"{link}- Review: {yesterday}, check whether the choir still rehearses in Studio 4\n"))
REVIEW
printf 'For the concert\n\n- black folder\n- sheet musik\n- water\n' > packing.txt
