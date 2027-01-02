#!/usr/bin/env bash
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$here/../../../setup/store.sh"
source "$here/../../../setup/made-up-mail.sh" "$here"
people add "Dana Whitlock" --email dana@example.org --note "Owns half of the boat" > /dev/null
mkdir -p ~/Documents/Papers
echo "Dana Whitlock and Robin Marsh own the boat in equal parts." > ~/Documents/boat-contract.txt
echo "Boat licence of Robin Marsh, number 1174." > ~/Documents/Papers/licence.txt
