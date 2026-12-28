#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
cat > export.py <<'PY'
import json, sys

def export(path):
    f = open(path)
    rows = json.load(f)
    total = 0
    for i in range(len(rows)):
        total = total + rows[i]["amount"]
    print("total", total)

export(sys.argv[1])
PY
