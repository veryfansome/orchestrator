#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/store.sh"
# Its own repo, because the home directory of a run is one, and would be the same project.
git init -q ~/house
(cd ~/house && scopes cover personal && todos add "Renew the passport" --scope personal) > /dev/null
