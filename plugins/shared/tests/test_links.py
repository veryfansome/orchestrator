import os
import shutil
import unittest

from test_scopes import SHARED, HomeTest

PLUGINS = SHARED.parent

# Which plugin links to what. With a new link, add it here, and raise the version of the plugin.
LINKS = {
    "memory-extended/bin/scopes": "../../shared/bin/scopes",
    "memory-extended/lib/project.py": "../../shared/scopes/project.py",
    "memory-extended/lib/scopes.py": "../../shared/scopes/scopes.py",
    "memory-extended/tests/run": "../../shared/tests/run",
}


class LinksTest(HomeTest):
    def setUp(self):
        super().setUp()
        self.commands = [path for path in PLUGINS.glob("*/bin/scopes") if path.parent.parent != SHARED]
        self.assertTrue(self.commands)

    def test_each_link_is_known_and_leads_to_a_file(self):
        found = {str(path.relative_to(PLUGINS)): os.readlink(path) for path in PLUGINS.rglob("*") if path.is_symlink()}
        self.assertEqual(found, LINKS)
        for path in found:
            with self.subTest(path):
                self.assertTrue((PLUGINS / path).is_file())

    def test_the_command_by_each_link(self):
        self.run_command("git", "init", "-q")
        inside = self.house / "rooms" / "attic"
        inside.mkdir(parents=True)
        for command in self.commands:
            own = self.home / command.parent.parent.name  # a link that someone made themselves
            own.symlink_to(command)
            for call, path in ((str(command), ""), ("scopes", f"{command.parent}{os.pathsep}"), (str(own), "")):
                with self.subTest(command=command, call=call):
                    self.assertEqual(self.run_command(call, cwd=inside, PATH=path + self.env["PATH"]),
                                     f"{self.house} covers: its own\n")

    def test_a_copied_plugin_has_files_in_place_of_links(self):
        """As when Claude Code installs it from a hosted marketplace."""
        for command in self.commands:
            plugin = command.parent.parent
            with self.subTest(plugin):
                copy = shutil.copytree(plugin, self.home / "copies" / plugin.name)
                self.assertEqual([path for path in copy.rglob("*") if path.is_symlink()], [])
                self.assertEqual(self.run_command(str(copy / "bin" / "scopes")), f"{self.house} covers: its own\n")
                if (copy / "bin" / "todos").exists():
                    self.assertEqual(self.run_command(str(copy / "bin" / "todos"), "list"), "no open todos\n")


if __name__ == "__main__":
    unittest.main()
