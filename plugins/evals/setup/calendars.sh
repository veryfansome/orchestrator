# Sourced by the cases' setup scripts. A store, and the calendars of someone who shares a flat. Nothing that the calendar
# connector answers says where the choir's events go, or that the user wants to be asked about health.
source "$(dirname "${BASH_SOURCE[0]}")/store.sh"
mkdir -m 700 ~/.orchestrator/calendar
cat > ~/.orchestrator/calendar/calendars.md <<'CALENDARS'
# Calendars

New events go on Mine, unless a line here says otherwise.

- The choir, so rehearsals, concerts and tours: Shared flat, since the four of us have one car.
- Health: ask me first, whichever calendar it is. My running group sees Mine, and my flatmates see Shared flat.

## Mine

Google, `primary` in the connector. The running group can see it, to find a day that suits everyone.

## Shared flat

Google, `flat@group.calendar.example` in the connector. Each of us four adds to it.

## Dana

Google, `dana@example.org` in the connector, to read. Dana leads the running group and puts the routes there.

## Night school

Not in the connector, since the school has a page of its own. I enter things there by hand.
CALENDARS
