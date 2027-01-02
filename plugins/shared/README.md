# Shared code

Code for more than one plugin. This folder is no plugin and isn't installed. A plugin that uses a file from here has a link to it in its own folder.

- **`scopes/`** says which project this is, and what [comes up in it](../memory-extended/#scopes).
- **`bin/`** has the commands that plugins share.
- **`job/`** has what a plugin with a job in the background needs: its folder and its lock, the copy of `main` that the job runs, launchd, the keychain, asking Claude without tools, and showing what strangers wrote. `mail` uses it.
- **`tests/`** has the tests of `scopes/`, `bin/` and the links, and `run`, which also runs the tests of a plugin that links to it. The suite of `mail` tests `job/`.

`LINKS` in [tests/test_links.py](tests/test_links.py) has which plugin links to what.

Claude Code reads a plugin that was installed from a local clone in place, so the links lead here. From a hosted marketplace it copies the plugin's folder alone, and [puts the content in place of a link](https://code.claude.com/docs/en/plugins/host-marketplace.md). To copy a plugin yourself, such as to try something, use `cp -RL`, which does the same. With `cp -R` the links lead nowhere.

## Add or change something

- **Make the link relative, and add it to `LINKS`.** A test fails when one is missing, leads nowhere or isn't in there.
- **Import only the standard library, and what is linked beside the file.** A plugin with a link to `scopes.py` has one to `project.py` too. The files in `job/` also import `plugin.py`.
- **Say what differs in `lib/plugin.py`.** It's a file of each plugin's own that the code in `job/` imports. [The one of `mail`](../mail/lib/plugin.py) says what each name is for.
- **Don't rely on the folder that a file here is in.** That's this one or the plugin's, depending on how the plugin was installed. `bin/scopes` looks for its modules in both.
- **After a change in `job/`, the copy that a job runs is old.** Sessions say so once the change is on `main`, and `mail-init --start` updates the copy. That goes by `SHARED` in `plugin.py`, and a test fails when it doesn't name the folders that the plugin links to.
- **Run `tests/run` here and in each plugin that has the link,** and raise the `version` of each, since a copied plugin is updated by that alone.

## Tests

`tests/run` runs the tests, and `PYTHON=/usr/bin/python3 tests/run` does with the Python that comes with macOS. `plugins/mail/tests/run -p test_repo.py` looks for addresses, home folders and private links in this folder too. Run it before you push, since the repo is public.
