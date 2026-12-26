"""What the skills, reference files and script cite of each other exists."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SKILLS = {name: (PLUGIN / "skills" / name / "SKILL.md").read_text() for name in ("design", "build")}
REFERENCES = {p.name: p.read_text() for p in (PLUGIN / "reference").glob("*.md")}
SCRIPT = (PLUGIN / "scripts" / "round.js").read_text()
DOCS = {**SKILLS, **REFERENCES}
FRAMEWORK = REFERENCES["design-framework.md"]


class Wiring(unittest.TestCase):
    def test_every_plugin_file_a_doc_names_exists(self) -> None:
        for name, text in DOCS.items():
            for path in re.findall(r"<plugin root>/([\w./-]+\w)", text):
                self.assertTrue((PLUGIN / path).is_file(), f"{name} names {path}")
        for path in re.findall(r"\b((?:reference|scripts)/[\w-]+\.\w+)", SCRIPT):
            self.assertTrue((PLUGIN / path).is_file(), f"round.js names {path}")

    def test_each_skill_defines_the_plugin_root(self) -> None:
        # Claude Code expands the variable in SKILL.md only, so the reference files must use the skill's name for it.
        for name, text in SKILLS.items():
            self.assertIn("`<plugin root>` is `${CLAUDE_PLUGIN_ROOT}`", text, name)
        for name, text in REFERENCES.items():
            self.assertNotIn("CLAUDE_PLUGIN_ROOT", text, name)

    def test_the_call_is_written_once_and_both_skills_send_the_session_there(self) -> None:
        self.assertEqual([name for name, text in DOCS.items() if "Workflow({" in text], ["rounds.md"])
        for name, text in SKILLS.items():
            self.assertIn("Read `<plugin root>/reference/rounds.md` and follow it for every call", text, name)

    def test_the_docs_use_steps_and_arguments_the_script_knows(self) -> None:
        steps = set(re.search(r"\[([^\]]*)\]\.includes\(A\.step\)", SCRIPT).group(1).replace("'", "").split(", "))
        used = {s for text in DOCS.values() for s in re.findall(r'`step: "(\w+)"', text)}
        self.assertEqual(used, steps)
        table = "".join(line for line in REFERENCES["rounds.md"].splitlines(True) if line.startswith("| `"))
        for argument in set(re.findall(r"`(\w+)`", table)) - steps:
            self.assertIn(f"A.{argument}", SCRIPT, argument)

    def test_the_docs_use_result_fields_the_script_returns(self) -> None:
        for field in ("incomplete", "kept", "unchecked", "not_done", "open_questions", "missing_checks"):
            self.assertIn(f"`{field}`", REFERENCES["rounds.md"])
            self.assertRegex(SCRIPT, rf"\b{field}: ")

    def test_section_references_in_the_build_skill_resolve(self) -> None:
        headings = set(re.findall(r"(?m)^## (\d+)\.", SKILLS["build"]))
        self.assertLessEqual(set(re.findall(r"[Ss]ection (\d+)", SKILLS["build"].replace("`design.md`'s section 5", ""))), headings)

    def test_the_framework_has_what_the_script_cites(self) -> None:
        cited = re.search(r"the (\w+), (\w+) and (\w+) questions of \$\{FRAMEWORK\}", SCRIPT)
        for question in cited.groups():
            self.assertRegex(FRAMEWORK, rf"(?m)^\d+\. \*\*{question}:")
        self.assertIn('"Applying it" section', SCRIPT)
        self.assertRegex(FRAMEWORK, r"(?m)^## Applying it$")


if __name__ == "__main__":
    unittest.main()
