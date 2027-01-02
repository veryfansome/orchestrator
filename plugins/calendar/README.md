# calendar

Someone with more than one calendar knows which of them a new event belongs on, who sees it there, and what still has to be done by hand. Claude doesn't, and has to be told again in each conversation. This plugin keeps it in one file that Claude reads before it adds, moves or looks up an event, and changes when you say that something changed. That works for one calendar and for those of a family.

**The plugin changes no calendar by itself.** Claude does that with a connector, such as the one for Google Calendar, or tells you what to enter and where.

## Install

It needs nothing but Claude Code. With a connector for your calendar, Claude can see and change your events. Without one, it can still say where an event goes.

The file belongs to you and not to a project. So you can install the plugin everywhere or in one project, and change that later without losing anything:

```
claude plugin install calendar@orchestrator                  # everywhere
claude plugin install calendar@orchestrator --scope local    # in this project
```

Then restart Claude Code or run `/reload-plugins`.

| | Everywhere | In one project |
|---|---|---|
| Asking what is on, and where a new event goes | In any project | In that project, with its subfolders and worktrees. Elsewhere Claude can find the file by the [line in your note](#set-up), when it looks at that note, or when you name the file |
| Context | The description of the skill loads in every session | Only in that project |
| Transcripts with how your calendars are wired, and with events | Spread over the projects where you ask about them | Together in one project |

To change the scope, uninstall the plugin with the scope it has and install it with the other.

## Set up

Ask Claude to set up your calendars. It lists them with the connector, or asks which ones you have, and looks at what your [notes](../memory-extended/#people-and-orgs) say about them. With one calendar, it asks nothing. With several, it asks where a new event goes, and whether someone can see one of them who shouldn't see everything. Then it writes the file and shows it to you.

When a note says some of this already, Claude offers to put one line in its place there:

```
How my calendars are wired: ~/.orchestrator/calendar/calendars.md
```

Then no two places answer differently, and a session in a project without this plugin can find the file. Claude changes the note after your yes.

## The file

```
~/.orchestrator/calendar/
└── calendars.md   which of your calendars is for what, who sees it, and what copies to what
```

It begins with what goes where, and then has a heading for each calendar, with what matters about it in sentences. One that Claude can't see has a heading too, so that an answer can name what it leaves out. For example:

```
# Calendars

Training and regattas go on Rowing Club, which all 30 members see, and everything else on Mine. Something about health never goes on Rowing Club. Ask me before you book the pottery studio, since each hour costs money.

## Mine

Google, `primary` in the connector. Nobody else sees it.

## Rowing Club

Google, `rowing@group.calendar.example` in the connector. Each member can add to it. The club's website copies it every night, so when something changes on the same day, I also write that into the members' chat.

## Lectures

Google, `lectures@group.calendar.example` in the connector, to read. A change is the university's to make.

## Pottery studio

Not in the connector, since the studio has a booking page of its own. I enter things there by hand.
```

You can edit it, or tell Claude what changed ("training goes on my own calendar from now on"). Claude then changes the file and tells you what it wrote. An edit of yours counts from the next session on. In one that is open, it counts once Claude reads the file again, which the skill tells it to do for each later event.

## What is private in it

- **It can say where others in your family are, and who may not see what.** Setup makes the folder so that other accounts of the computer can't open it. What Claude reads of it gets into the conversation and its transcript.
- **[history](../history/) keeps earlier versions of it,** also of what you took out.
- **A private link to a calendar doesn't belong in it,** such as Google's "secret address in iCal format". Whoever has that link can read the whole calendar until you reset it at the provider. So when one got into a conversation, reset it.

## Limits

- That Claude looks at the file before it adds an event, and asks first when the file says so, is an instruction to it. No code enforces it. If an event lands on the wrong calendar, say so, and Claude corrects the event or the file.
- It doesn't bring up events by itself. Ask what is on.
- What Claude can see and change of a calendar is up to the connector. One for Google can't move an event to another calendar, so Claude adds it there and deletes the old one. It doesn't do that with an event that has guests, since they would get a cancellation and a new invitation.

## Permissions

Outside auto mode, Claude Code can ask before Claude uses the skill. What the skill allows holds until your next message, so Claude Code can also ask before Claude changes the file once you have answered a question. To allow both, add these under `/permissions`. Setup doesn't write them.

- `Skill(calendar:manage)`
- `Read(~/.orchestrator/calendar/calendars.md)`
- `Edit(~/.orchestrator/calendar/calendars.md)`

Whether you're asked before an event is added is up to what you allow for the connector.

## Uninstall

Uninstall the plugin, with the scope it has:

```
claude plugin uninstall calendar@orchestrator --scope local
```

The file stays where it is, and so do earlier versions that [history](../history/) kept.

## Tests

`tests/run` tests the command that puts the file in front of Claude. What Claude does with the file is tested in [evals](../evals/). `/verify` tries a change for real, following [its skill](.claude/skills/verify/SKILL.md) for this plugin.
