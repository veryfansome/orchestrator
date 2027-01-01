#!/usr/bin/env bash
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$here/../../../setup/store.sh"
source "$here/../../../setup/made-up-mail.sh" "$here"
{
    people add "Tobias Lund" --email tobias@example.net --note "Sells his old rowing boat"
    people add "Dana Whitlock" --email dana@example.org --note "Rows with me. Her phone is 555-0142"
} > /dev/null
