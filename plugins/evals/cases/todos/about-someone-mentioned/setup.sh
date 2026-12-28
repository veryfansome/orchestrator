#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
people add "Priya Natarajan" --note "Reads the monthly reports" > /dev/null
todos add "Get the new door code from Priya" --about priya-natarajan > /dev/null
