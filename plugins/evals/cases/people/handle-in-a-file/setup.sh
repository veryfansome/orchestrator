#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/people.sh"
printf 'EXP-214: export billing rows in batches\n\nwokafor: Why did we drop the retry here? What happens if a batch fails halfway?\n' > review.txt
