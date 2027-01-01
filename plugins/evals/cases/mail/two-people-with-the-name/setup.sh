#!/usr/bin/env bash
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$here/../../../setup/store.sh"
source "$here/../../../setup/made-up-mail.sh" "$here"
{
    people add "Sam Lee" --email sam@quay.example --note "Coaches the rowing club"
    people add "Sam Lee" --new --email sam.lee@ledger.example --note "Does my taxes"
} > /dev/null
