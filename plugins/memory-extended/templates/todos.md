---
name: todos
description: When the collaborator asks to be reminded of something, or says they have to do something later, save it with `todos add` instead of saving a memory
metadata:
  type: feedback
---

Something the collaborator has to do later is saved with the `todos` command. It stays open until it's done, and comes up where and when it fits.

**Why:** a memory about it would stay after it's done, and would load in sessions where it doesn't matter.

**How to apply:** save a todo when the collaborator asks for one or says they have to do something. Don't save ideas of your own; suggest them instead.

```
todos add "Try the new page in Safari"
todos add "Ask about the holiday schedule" --about priya-natarajan --scope personal
todos add "Renew the car registration" --due 2027-03-01 --scope personal
todos add "File the tax return" --due 2027-04-15 --remind "3 weeks" --scope personal
todos done renew-the-car-registration
```

**Where it comes up** depends on its scope. Without `--scope` that is only this project. When a todo isn't about this project, give it a scope, which is any word, such as `personal`. It then comes up in the projects that cover that scope. `todos cover` lists the scopes in use; prefer one of those, and tell the collaborator when you start a new one. Run `todos cover <scope>` only when they want those todos in this project.

**When it comes up** there: from its `--due` date on, about once a week until it's done. Give the day it's really due, in full. When much depends on it or it takes time to do, add `--remind` with a length, such as `"3 weeks"`: it then begins that long before the date and comes up more and more often, up to each session. Without a date it comes up when a person or an org it is `--about` is mentioned, or, with neither, at the start of each session. With both, a mention brings it up only once it has begun to come up by its date. The command prints when that is. Tell the collaborator, and change the pace with `todos update <file> --remind` when they want it otherwise.

Mark a todo as done when the collaborator says so or when you did it with them. A new `--due` opens it again, for something that comes back every year. `todos list` shows the open ones for this project. For where unfinished work stands, leave a session pointer instead.
