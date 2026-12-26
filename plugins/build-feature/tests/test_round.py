"""round.js runs against stubbed agents: how many agents each step starts, what reaches the refuters, and what comes back."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from collections import Counter
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
RUNNER, SCRIPT = PLUGIN / "tests" / "run_workflow.js", PLUGIN / "scripts" / "round.js"

COMMON = {"root": "/repo", "app": "app", "dir": "/work", "brief": "the brief", "framework": "/plugin/design-framework.md", "read_first": ["CLAUDE.md"]}
DESIGN = {**COMMON, "step": "design", "round": 1}
CHECK = {"name": "tests", "command": "python3 run_suite.py --cwd /repo --log /work/checks/tests.log -- true"}
BUILD = {**COMMON, "step": "build", "round": 1, "base": "abc123", "may_edit": ["app"], "checks": [CHECK]}
PROPOSE = {**COMMON, "step": "propose"}

WRITTEN = {"report": "written", "open_questions": ["which one?"], "not_done": []}
BUILT = {**WRITTEN, "files_changed": ["app/a.py"], "checks": [{"name": "tests", "result": "3 passed"}], "mutations": "m", "deviations": []}
STANDS, REFUTED = {"refuted": False, "reason": "holds", "severity": "MAJOR"}, {"refuted": True, "reason": "handled", "severity": "MINOR"}
WRITERS = [["^(brainstorm|propose|design):", WRITTEN], ["^build:", BUILT]]


def finding(claim: str, severity: str = "MAJOR") -> dict:
    return {"severity": severity, "target": f"{claim}.py:1", "claim": claim, "evidence": "e", "suggestion": "s"}


def found(*claims: str, severity: str = "MAJOR") -> dict:
    return {"findings": [finding(c, severity) for c in claims]}


def groups(*numbers: list[int]) -> dict:
    return {"groups": [{"problem": f"problem {i}", "findings": n} for i, n in enumerate(numbers, 1)]}


def run(args: dict, *replies: list) -> dict:
    """Replies are matched in order, so a test's own come before the writers' and the clean reviewers'."""
    with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
        json.dump({"args": args, "replies": [*replies, *WRITERS, ["^review:", {"findings": []}]]}, f)
        f.flush()
        done = subprocess.run(["node", str(RUNNER), str(SCRIPT), f.name], capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(done.stderr)
    out = json.loads(done.stdout)
    out["started"] = Counter(c["label"].split(":")[0] for c in out["calls"])
    return out


def prompts(out: dict, label: str) -> list[str]:
    return [c["prompt"] for c in out["calls"] if c["label"].startswith(label)]


class OneRound(unittest.TestCase):
    def test_a_clean_round_is_a_writer_and_its_reviewers(self) -> None:
        for args, reviewers in ((DESIGN, 3), ({**DESIGN, "new_area": True}, 4), (BUILD, 3)):
            out = run(args)
            self.assertEqual(out["started"], {args["step"]: 1, "review": reviewers})
            self.assertEqual((out["result"]["kept"], out["result"]["incomplete"]), ([], []))

    def test_an_open_major_ends_the_call_instead_of_starting_a_fix(self) -> None:
        for args in (DESIGN, BUILD):
            out = run(args, ["^review:", found("x")], ["^dedupe", groups([1], [2], [3])], ["^refute:", STANDS])
            self.assertEqual(out["started"], {args["step"]: 1, "review": 3, "dedupe": 1, "refute": 3})
            self.assertEqual(len(out["result"]["kept"]), 3)

    def test_no_step_exceeds_its_documented_most(self) -> None:
        noisy = [["^review:", found(*map(str, range(20)))], ["^dedupe", {"groups": []}], ["^refute:", STANDS]]
        for args, most in ((DESIGN, 21), (BUILD, 21), ({**DESIGN, "new_area": True}, 22), (PROPOSE, 25), ({**COMMON, "step": "brainstorm"}, 6)):
            self.assertEqual(sum(run(args, *noisy)["started"].values()), most, args["step"])

    def test_a_fourth_round_needs_the_owner(self) -> None:
        for args in (DESIGN, BUILD):
            out = run({**args, "round": 4})
            self.assertIn("ask the owner", out["error"])
            self.assertFalse(out["calls"])
            self.assertIn("result", run({**args, "round": 4, "owner_agreed": True}))

    def test_only_the_chosen_lenses_run(self) -> None:
        out = run({**BUILD, "lenses": ["tests"]})
        self.assertEqual([c["label"] for c in out["calls"]], ["build:write", "review:tests"])
        self.assertIn("unknown lens", run({**BUILD, "lenses": ["test"]})["error"])


class Dedupe(unittest.TestCase):
    def test_one_problem_reported_by_every_reviewer_gets_one_refuter_who_sees_every_wording(self) -> None:
        out = run(DESIGN, ["^review:feasibility", found("loses data")], ["^review:simplicity", found("drops rows", severity="MINOR")], ["^review:failure", found("write is not atomic")],
                  ["^dedupe", groups([1, 2, 3])], ["^refute:", STANDS])
        self.assertEqual((out["started"]["dedupe"], out["started"]["refute"]), (1, 1))
        for wording in ("loses data", "drops rows", "write is not atomic"):
            self.assertIn(wording, prompts(out, "refute:")[0])
        kept = out["result"]["kept"]
        self.assertEqual((len(kept), len(kept[0]["reports"]), out["result"]["raised"]), (1, 3, 3))

    def test_a_single_finding_needs_no_deduper(self) -> None:
        out = run(DESIGN, ["^review:failure", found("x")], ["^refute:", STANDS])
        self.assertEqual((out["started"]["dedupe"], out["started"]["refute"]), (0, 1))

    def test_a_finding_the_deduper_leaves_out_repeats_or_invents_is_checked_once(self) -> None:
        out = run(DESIGN, ["^review:failure", found("a", "b", "c")], ["^dedupe", groups([1], [1, 99], [2])], ["^refute:", STANDS])
        reports = [r["claim"] for k in out["result"]["kept"] for r in k["reports"]]
        self.assertEqual(sorted(reports), ["a", "b", "c"])
        self.assertEqual(out["started"]["refute"], 3)

    def test_a_group_with_one_major_is_a_major_and_majors_are_refuted_first(self) -> None:
        minors = [finding(str(i), "MINOR") for i in range(16)]
        out = run(DESIGN, ["^review:failure", {"findings": [*minors, finding("the major")]}], ["^dedupe", groups(*[[i] for i in range(1, 18)])], ["^refute:", STANDS])
        self.assertIn("the major", prompts(out, "refute:1")[0])
        self.assertEqual([u["severity"] for u in out["result"]["unchecked"]], ["MINOR"])


class NothingIsLost(unittest.TestCase):
    def test_problems_past_the_limit_come_back_unchecked_not_kept(self) -> None:
        r = run(DESIGN, ["^review:failure", found(*map(str, range(20)))], ["^dedupe", {"groups": []}], ["^refute:", REFUTED])["result"]
        self.assertEqual((len(r["refuted"]), len(r["unchecked"]), r["kept"]), (16, 4, []))
        self.assertIn("past the limit", r["unchecked"][0]["why"])

    def test_a_lost_refuter_leaves_its_problem_unchecked(self) -> None:
        r = run(DESIGN, ["^review:failure", found("x")], ["^refute:", None])["result"]
        self.assertEqual((r["kept"], [u["problem"] for u in r["unchecked"]]), ([], ["x"]))

    def test_a_lost_reviewer_or_deduper_stops_the_round_before_more_agents_run(self) -> None:
        lost_reviewer = run(DESIGN, ["^review:failure", None], ["^review:", found("x")])
        lost_deduper = run(DESIGN, ["^review:", found("x")], ["^dedupe", None])
        for out, raised in ((lost_reviewer, 2), (lost_deduper, 3)):
            self.assertTrue(out["result"]["incomplete"])
            self.assertEqual((len(out["result"]["unchecked"]), out["started"]["refute"]), (raised, 0))
        self.assertEqual(lost_reviewer["started"]["dedupe"], 0)

    def test_a_lost_writer_is_not_reviewed(self) -> None:
        for args in (DESIGN, BUILD):
            out = run(args, ["^(design|build):", None])
            self.assertTrue(out["result"]["incomplete"])
            self.assertEqual(sum(out["started"].values()), 1)

    def test_a_check_nobody_reported_is_missing(self) -> None:
        self.assertEqual(run(BUILD, ["^build:", {**BUILT, "checks": []}])["result"]["missing_checks"], ["tests"])
        self.assertEqual(run(BUILD)["result"]["missing_checks"], [])


class Steps(unittest.TestCase):
    def test_a_brainstorm_runs_the_chosen_angles_and_reviews_nothing(self) -> None:
        out = run({**COMMON, "step": "brainstorm", "angles": ["risk", {"key": "offline", "prompt": "No network."}]})
        self.assertEqual([c["label"] for c in out["calls"]], ["brainstorm:risk", "brainstorm:offline"])
        self.assertEqual([r["key"] for r in out["result"]["report"]], ["risk", "offline"])

    def test_a_lost_proposal_is_not_reviewed(self) -> None:
        out = run(PROPOSE, ["^propose:full", None])
        self.assertIn("full", out["result"]["incomplete"][0])
        self.assertEqual(out["started"]["review"], 0)

    def test_a_later_round_carries_out_what_the_session_decided(self) -> None:
        for args in (DESIGN, BUILD):
            later = prompts(run({**args, "round": 2, "apply": "Round 1 heading"}), args["step"])[0]
            self.assertIn('"Round 1 heading" in /work/reviews.md', later)
            self.assertNotIn("Carry out the decisions", prompts(run(args), args["step"])[0])

    def test_review_only_starts_no_writer(self) -> None:
        for args in (DESIGN, BUILD):
            self.assertEqual(run({**args, "review_only": True})["started"], {"review": 3})
        self.assertIn("error", run({**DESIGN, "review_only": True, "apply": "x"}))

    def test_an_approved_design_is_planned_and_its_other_sections_are_left_alone(self) -> None:
        for args in (DESIGN, BUILD):
            prompt = prompts(run({**args, "approved": True}), args["step"])[0]
            self.assertIn("is approved by the owner: change only its", prompt)
            self.assertNotIn("is approved by the owner", prompts(run(args), args["step"])[0])

    def test_design_steps_may_not_touch_the_repo(self) -> None:
        for call in run(DESIGN)["calls"]:
            self.assertIn("edit nothing under /repo", call["prompt"])
        self.assertIn("edits are allowed only under /repo/app", prompts(run(BUILD), "build")[0])

    def test_a_build_needs_a_base_and_logged_checks(self) -> None:
        self.assertIn("base is required", run({**BUILD, "base": None})["error"])
        self.assertIn("--log", run({**BUILD, "checks": [{"name": "lint", "command": "make lint"}]})["error"])

    def test_every_step_returns_the_same_fields(self) -> None:
        fields = [set(run(a)["result"]) - {"files_changed", "checks", "mutations", "deviations", "missing_checks"} for a in (DESIGN, BUILD, PROPOSE, {**COMMON, "step": "brainstorm"})]
        self.assertEqual(len({frozenset(f) for f in fields}), 1)


if __name__ == "__main__":
    unittest.main()
