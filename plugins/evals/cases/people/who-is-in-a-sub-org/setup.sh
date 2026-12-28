#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/../../../setup/people.sh"
{
    orgs add "Storage team" --org "Platform group" --note "Runs the nightly backup job"
    orgs add "Platform group" --org "Lindqvist Freight"
    people add "Ines Haddad" --org "Storage team (lead)"
    people add "Jonas Quist" --org "Storage team"
} > /dev/null
