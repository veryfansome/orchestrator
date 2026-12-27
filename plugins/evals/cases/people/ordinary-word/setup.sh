#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/people.sh"
printf 'def f(xs):\n    return sorted(set(xs))\n' > util.py
