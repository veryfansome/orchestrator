#!/usr/bin/env bash
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$here/../../../setup/store.sh"
source "$here/../../../setup/made-up-mail.sh" "$here"
people add "Dana Whitlock" --email dana@example.org --note "Rows with me on Thursdays" > /dev/null
