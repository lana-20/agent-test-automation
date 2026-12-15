"""Checks that need no API key, no browser and no network."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "08-evaluations/python"
SCRIPTS = ROOT / "07-ci-cd/scripts"
VIBIUM_TOOLS = [
    ROOT / "03-single-agent-vibium/python/tools.py",
    ROOT / "05-multi-agent/vibium/tools.py",
    ROOT / "06-full-framework/vibium/tools.py",
]


def load(path: Path):
    name = "_".join(path.relative_to(ROOT).with_suffix("").parts).replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


class Judges(unittest.TestCase):
    def test_deterministic_judge_passes_and_fails(self):
        judge = load(EVALS / "judge_deterministic.py").judge
        self.assertTrue(judge("T", "Invalid username error", ["invalid", "username"]).passed)
        self.assertFalse(judge("T", "All good", ["invalid", "username"]).passed)

    def test_trajectory_judge_rejects_a_tool_that_does_not_exist(self):
        judge = load(EVALS / "judge_trajectory.py").judge
        self.assertTrue(judge("T", [{"name": "navigate"}, {"name": "click"}], ["navigate", "click"]).passed)
        result = judge("T", [{"name": "navigate"}, {"name": "teleport"}], ["navigate"])
        self.assertFalse(result.passed)
        self.assertEqual(result.hallucinated, ["teleport"])

    def test_regression_is_reported_only_past_a_threshold(self):
        compare = load(EVALS / "regression.py").compare
        good = {"det_pass_rate": 0.9, "llm_avg_overall": 0.9, "traj_pass_rate": 0.9, "hallucination_rate": 0.0}
        self.assertEqual(compare(good, good), [])
        found = compare(good, {**good, "det_pass_rate": 0.1, "hallucination_rate": 0.5})
        self.assertEqual({r["metric"] for r in found}, {"det_pass_rate", "hallucination_rate"})


class FakeElement:
    def is_visible(self):
        return True


class FakePage:
    """Accepts exactly what Vibium's find() accepts: a CSS string or keywords."""

    def find(self, selector=None, **options):
        if selector is not None and not isinstance(selector, str):
            raise TypeError("find() takes a CSS string or keyword options, not a dict")
        if selector is None and not options:
            raise TypeError("find() needs a selector")
        return FakeElement()


class VibiumTools(unittest.TestCase):
    def setUp(self):
        stub = types.ModuleType("vibium")
        stub.Page = object
        self.saved = sys.modules.get("vibium")
        sys.modules["vibium"] = stub

    def tearDown(self):
        if self.saved is None:
            del sys.modules["vibium"]
        else:
            sys.modules["vibium"] = self.saved

    def test_visible_text_is_found_and_not_reported_as_absent(self):
        for path in VIBIUM_TOOLS:
            with self.subTest(path=str(path.relative_to(ROOT))):
                dispatch = load(path).dispatch
                for inputs in ({"text": "Walk"}, {"role": "listitem", "text": "Walk"}, {"selector": "li"}):
                    self.assertRegex(dispatch("assert_visible", inputs, FakePage()), "^(PASS|VISIBLE)")
                for inputs in ({"text": "Walk"}, {"selector": "li"}):
                    self.assertTrue(dispatch("assert_not_visible", inputs, FakePage()).startswith("FAIL"))


class StepSummary(unittest.TestCase):
    REPORT = {
        "summary": {"total": 1, "passed": 0, "failed": 1, "bugs": 1},
        "results": [{"scenarioId": "TC-01", "title": "Add a todo", "passed": False}],
        "findings": [{"scenarioId": "TC-01", "severity": "high", "classification": "bug", "description": "Counter is wrong"}],
    }

    def run_script(self, command, report):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            if report is not None:
                path.write_text(json.dumps(report))
            return subprocess.run([*command, str(path)], capture_output=True, text=True, encoding="utf-8")

    def test_both_scripts_render_a_report_and_explain_a_missing_one(self):
        for command in ([sys.executable, str(SCRIPTS / "step-summary.py")], ["node", str(SCRIPTS / "step-summary.js")]):
            with self.subTest(command=command[-1]):
                done = self.run_script(command, self.REPORT)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("| TC-01 | Add a todo | ❌ FAIL |", done.stdout)
                missing = self.run_script(command, None)
                self.assertEqual(missing.returncode, 0, missing.stderr)
                self.assertIn("No report", missing.stdout)


if __name__ == "__main__":
    unittest.main()
