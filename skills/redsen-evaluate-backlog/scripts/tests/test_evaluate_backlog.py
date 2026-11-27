import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "evaluate_backlog.py"
SPEC = importlib.util.spec_from_file_location("redsen_evaluate_backlog", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot import {SCRIPT}")
evaluate_backlog = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evaluate_backlog)

EPICS = '[[epic]]\nid = 1\nslug = "epic-01-a"\ntitle = "A"\n\n[[epic]]\nid = 2\nslug = "epic-02-b"\ntitle = "B"\n'
ENTRIES = (
    '[[entry]]\nid = 1\ntype = "story"\ntitle = "Tracer"\ndescription = "d"\nhitl = false\n'
    'risk = "high"\nunknown = "G1"\nestimate = 12\n\n'
    '[[entry]]\nid = 2\ntype = "story"\ntitle = "Refactor sweep"\nestimate = 2\n'
)


def write_initiative(root: Path) -> Path:
    (root / "tickets" / "epic-01-a" / "tickets").mkdir(parents=True)
    (root / "tickets" / "tickets.toml").write_text(EPICS, encoding="utf-8")
    (root / "tickets" / "epic-01-a" / "tickets" / "tickets.toml").write_text(ENTRIES, encoding="utf-8")
    return root


class ExtractTests(unittest.TestCase):
    def test_blind_file_hides_estimates_and_current_keeps_them(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            initiative = write_initiative(Path(tmp) / "init")
            result = evaluate_backlog.extract(initiative, Path(tmp) / "out")
            blind = json.loads(Path(result["blind"]).read_text(encoding="utf-8"))
            current = json.loads(Path(result["current"]).read_text(encoding="utf-8"))
        self.assertTrue(all("estimate" not in row for row in blind))
        self.assertEqual(blind[0]["gate"], "G1")
        self.assertEqual(current, {"epic-01-a#1": 12, "epic-01-a#2": 2})
        self.assertEqual(result["epics_without_entries"], ["epic-02-b"])

    def test_context_files_are_copied_without_estimates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            initiative = write_initiative(Path(tmp) / "init")
            epic_dir = initiative / "tickets" / "epic-01-a"
            (epic_dir / "epic-01-a.md").write_text("---\ntitle: A\n---\n# Epic A\n", encoding="utf-8")
            leaves = epic_dir / "tickets"
            (leaves / "story-1-01-tracer.md").write_text(
                "---\nid: 1\nestimate: 12\n---\n## Description\nCorps\n", encoding="utf-8")
            (leaves / "story-1-01-tracer-plan.md").write_text(
                "---\nticket: '1'\nestimate: 12\nstatus: built\n---\nPlan\n", encoding="utf-8")
            result = evaluate_backlog.extract(initiative, Path(tmp) / "out")
            blind = json.loads(Path(result["blind"]).read_text(encoding="utf-8"))
            context = blind[0]["context"]
            story = Path(context["story"]).read_text(encoding="utf-8")
            plan = Path(context["plans"][0]).read_text(encoding="utf-8")
            epic = Path(context["epic"]).read_text(encoding="utf-8")
            self.assertEqual(blind[1]["context"]["story"], None)
        self.assertNotIn("estimate", story + plan + epic)
        self.assertIn("Corps", story)
        self.assertIn("status: built", plan)
        self.assertEqual(len(context["plans"]), 1)

    def test_missing_epic_list_is_a_data_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(evaluate_backlog.DataError):
                evaluate_backlog.extract(Path(tmp), Path(tmp) / "out")


class ReportTests(unittest.TestCase):
    def run_report(self, rows: list[dict[str, object]], current: dict[str, int]) -> dict[str, object]:
        with tempfile.TemporaryDirectory() as tmp:
            classification, current_file = Path(tmp) / "c.json", Path(tmp) / "cur.json"
            classification.write_text(json.dumps(rows), encoding="utf-8")
            current_file.write_text(json.dumps(current), encoding="utf-8")
            return evaluate_backlog.report(classification, current_file)

    def test_consolidates_and_lists_gaps(self) -> None:
        rows = [{"key": "e#1", "rule": "3a", "size": "XL", "ambiguous_with": "1a",
                 "evidence": "fiche 1.1"},
                {"key": "e#2", "rule": "2a", "size": "XS"}]
        result = self.run_report(rows, {"e#1": 20, "e#2": 2})
        self.assertEqual(result["total"], {"stories": 2, "hours": 8, "days": 1.0})
        self.assertEqual(result["by_epic"]["e"]["days"], 1.0)
        self.assertEqual(result["gaps"], [{"key": "e#1", "rule": "3a", "proposed": 6, "evidence": "fiche 1.1", "current": 20}])
        self.assertEqual(result["ambiguous"], [{"key": "e#1", "rule": "3a", "with": "1a"}])

    def test_scale_comes_from_bareme_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bareme.toml"
            path.write_text('hours_per_day = 10\n[sizes.A]\njh = 0.5\n[sizes.B]\njh = 2\n', encoding="utf-8")
            self.assertEqual(evaluate_backlog.load_scale(path), (10, {"A": 5.0, "B": 20}))
            path.write_text('hours_per_day = 8\n', encoding="utf-8")
            with self.assertRaises(evaluate_backlog.DataError):
                evaluate_backlog.load_scale(path)

    def test_rejects_hours_off_scale_and_missing_entries(self) -> None:
        rows = [{"key": "e#1", "rule": "4", "size": "S", "hours": 8}]
        with self.assertRaisesRegex(evaluate_backlog.DataError, "S is 4 h.*e#2: not classified"):
            self.run_report(rows, {"e#1": 8, "e#2": 2})


if __name__ == "__main__":
    unittest.main()
