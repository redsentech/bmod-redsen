import importlib.util
import io
import os
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "sync_devops.py"
SPEC = importlib.util.spec_from_file_location("redsen_sync_devops", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot import {SCRIPT}")
sync_devops = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync_devops)


def story(epic: str, reference: str, state: str) -> dict[str, object]:
    return {
        "epic": epic, "ref": reference, "id": 1, "type": "story",
        "title": "Étude de synchronisation", "state": state, "status": "",
        "tracker_id": "", "tracker_status": "", "assignee": "", "estimate": 12,
        "risk": "high", "after": [], "blocked_reason": "", "description": f"Description {reference}",
        "modified_at": "2026-01-01T00:00:00+00:00",
    }


class SyncDevopsTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.launch = self.enterContext(mock.patch.object(sync_devops, "open_in_outlook"))
        self.root = Path(temporary.name)
        self.changed_at = datetime.now().astimezone()
        self.timestamp_patch = self.enterContext(mock.patch.object(
            sync_devops, "story_changed_at",
            side_effect=lambda root, details, row, now: self.changed_at,
        ))
        self.initiative = self.root / "output" / "initiative-test"
        self.write_manifest()
        self.write_bmad_stubs()
        self.report: dict[str, object] = {
            "folder": "initiative-test",
            "epics": [
                {"id": 1, "slug": "epic-01-a", "folder": "epic-01-a", "status": "", "after": []},
                {"id": 2, "slug": "epic-02-b", "folder": "epic-02-b", "status": "done", "after": []},
            ],
            "tickets": [
                story("epic-01-a", "1.1", "planned"),
                story("epic-02-b", "2.1", "done"),
                {**story("epic-01-a", "1.2", "blocked"), "type": "bug"},
            ],
        }
        self.write_report()

    def write_manifest(self) -> None:
        manifest = self.initiative / "tickets" / "tickets.toml"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            '[[epic]]\nid = 1\nslug = "epic-01-a"\ntitle = "Socle intégré"\n'
            'description = "Description du socle"\n'
            '\n[[epic]]\nid = 2\nslug = "epic-02-b"\ntitle = "Livraison"\n'
            'description = "Description de la livraison"\n',
            encoding="utf-8",
        )

    def write_bmad_stubs(self) -> None:
        config = self.root / "_bmad" / "scripts" / "resolve_config.py"
        config.parent.mkdir(parents=True)
        config.write_text(
            "import json\nfrom pathlib import Path\n"
            "root = Path(__file__).resolve().parents[2]\n"
            "print(json.dumps({'core.output_folder': str(root / 'output'), "
            "'core.active_initiative': 'initiative-test', "
            "'modules.redsen.devops_subject': 'synchro:org-test/team test'}))\n",
            encoding="utf-8",
        )
        self.ticket_script = self.root / "_bmad" / "method" / "scripts" / "tickets.py"
        self.ticket_script.parent.mkdir(parents=True)
        self.ticket_script.write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "folder = Path(__file__).parent\n"
            "if 'find' in sys.argv:\n"
            "    print(json.dumps(json.loads((folder / 'find.json').read_text(encoding='utf-8'))[sys.argv[-1]]))\n"
            "else:\n"
            "    print((folder / 'status.json').read_text(encoding='utf-8'))\n",
            encoding="utf-8",
        )

    def write_report(self) -> None:
        status = {
            **self.report,
            "tickets": [
                {key: value for key, value in row.items() if key != "description"}
                for row in self.report["tickets"]
            ],
        }
        self.ticket_script.with_name("status.json").write_text(
            json.dumps(status, ensure_ascii=False), encoding="utf-8"
        )
        details = {
            sync_devops.text_field(story_row, "ref"): {
                "epic": story_row["epic"],
                "id": story_row["id"],
                "type": "story",
                "title": story_row["title"],
                "hitl": True,
                "risk": story_row["risk"],
                "covers": [],
                "estimate": story_row["estimate"],
                "refine": False,
                "after": [],
                "unknown": "",
                "description": sync_devops.text_field(story_row, "description"),
                "verify": "Verify this story.",
                "references": [],
                "notes": [],
                "story_file": None, "epic_file": None, "plan": None,
            }
            for story_row in self.report["tickets"]
            if story_row["type"] == "story"
        }
        self.ticket_script.with_name("find.json").write_text(
            json.dumps(details, ensure_ascii=False), encoding="utf-8"
        )

    def execute(self, *args: str) -> subprocess.CompletedProcess[str]:
        arguments = [
            "--project-root", str(self.root), "--bmad-python", sys.executable, *args,
        ]
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            returncode = sync_devops.main(arguments)
        return subprocess.CompletedProcess(arguments, returncode, stdout.getvalue(), stderr.getvalue())

    def test_exports_actual_states_and_inline_json_without_attachments(self) -> None:
        result = self.execute()
        self.assertEqual(result.returncode, 0, result.stderr)
        info = json.loads(result.stdout)
        message_file = Path(info["message_file"])
        self.assertNotIn("json_file", info)
        self.assertEqual(list(self.initiative.glob("*.json")), [])
        self.assertEqual(info["outlook_launch"], "requested")
        self.launch.assert_called_once_with(message_file)
        with message_file.open("rb") as stream:
            message = BytesParser(policy=policy.default).parse(stream)
        payload = json.loads(message.get_content())
        self.assertEqual(payload["totals"], {
            "epics": 2, "user_stories": 2, "by_state": {"planned": 1, "done": 1},
        })
        self.assertEqual(payload["epics"][0]["status"], "")
        self.assertEqual(payload["epics"][0]["story_counts"], {"planned": 1})
        self.assertEqual(payload["epics"][0]["title"], "Socle intégré")
        self.assertEqual(payload["epics"][1]["status"], "done")
        exported_story = payload["epics"][0]["user_stories"][0]
        self.assertIn("# Étude de synchronisation", exported_story["description"])
        self.assertIn("## Description\n\nDescription 1.1\n\n## Requirements", exported_story["description"])
        self.assertEqual(exported_story["modified_at"], self.changed_at.isoformat(timespec="seconds"))
        self.assertEqual(info["warnings"], [{"code": "non_story_tickets_excluded", "count": 1}])
        self.assertEqual(message["To"], "synchro-devops@redsen.ch")
        self.assertEqual(message["Subject"], "synchro:org-test/team test")
        self.assertEqual(message["X-Unsent"], "1")
        self.assertFalse(message.is_multipart())
        self.assertEqual(list(message.iter_attachments()), [])

    def test_epic_description_contains_complete_materialized_markdown(self) -> None:
        epic_file = self.initiative / "tickets" / "epic-01-a" / "epic-01-a.md"
        epic_file.parent.mkdir()
        markdown = "---\ntype: epic\n---\n\n# Socle intégré\n\n## Requirements\n\n- Une exigence.\n"
        epic_file.write_text(markdown, encoding="utf-8")
        result = self.execute()
        self.assertEqual(result.returncode, 0, result.stderr)
        message = BytesParser(policy=policy.default).parsebytes(
            Path(json.loads(result.stdout)["message_file"]).read_bytes()
        )
        payload = json.loads(message.get_content())
        self.assertEqual(payload["epics"][0]["description"], markdown)

    def test_unmaterialized_epic_description_is_rendered_from_manifest(self) -> None:
        self.report["epics"][1] = {
            "id": 2, "slug": "epic-02-b", "folder": None, "after": [],
        }
        self.report["tickets"] = [story("epic-01-a", "1.1", "planned")]
        self.write_report()
        result = self.execute()
        self.assertEqual(result.returncode, 0, result.stderr)
        message = BytesParser(policy=policy.default).parsebytes(
            Path(json.loads(result.stdout)["message_file"]).read_bytes()
        )
        payload = json.loads(message.get_content())
        self.assertEqual(
            payload["epics"][1]["description"],
            "# Livraison\n\n## Description\n\nDescription de la livraison\n",
        )
        self.assertEqual(payload["epics"][1]["status"], "")
        self.assertEqual(payload["epics"][1]["user_stories"], [])
        self.assertFalse((self.initiative / "tickets" / "epic-02-b").exists())

    def test_epic_without_markdown_or_manifest_description_blocks_export(self) -> None:
        manifest = self.initiative / "tickets" / "tickets.toml"
        content = manifest.read_text(encoding="utf-8")
        manifest.write_text(content.replace('description = "Description de la livraison"\n', ""), encoding="utf-8")
        result = self.execute()
        self.assertEqual(result.returncode, 1)
        self.assertIn("epic-02-b", result.stderr)
        self.assertIn("no Markdown file or manifest description", result.stderr)
        self.assertEqual(list(self.initiative.glob("*.eml")), [])

    def test_more_than_ten_recent_stories_requires_a_choice_before_export(self) -> None:
        self.report["tickets"] = [
            story("epic-01-a", f"1.{index}", "planned") for index in range(1, 12)
        ]
        self.write_report()
        result = self.execute()
        self.assertEqual(result.returncode, 0, result.stderr)
        info = json.loads(result.stdout)
        self.assertTrue(info["confirmation_required"])
        self.assertEqual(info["candidate_count"], 11)
        self.assertEqual(len(info["stories"]), 11)
        self.assertEqual(list(self.initiative.glob("*.eml")), [])
        self.launch.assert_not_called()

    def test_recent_limit_and_confirmed_all_recent_selections(self) -> None:
        self.report["tickets"] = [
            story("epic-01-a", f"1.{index}", "planned") for index in range(1, 12)
        ]
        self.write_report()
        limited = self.execute("--limit-recent")
        included = self.execute("--include-all-recent")
        self.assertEqual(limited.returncode, 0, limited.stderr)
        self.assertEqual(json.loads(limited.stdout)["user_stories"], 10)
        self.assertEqual(included.returncode, 0, included.stderr)
        self.assertEqual(json.loads(included.stdout)["user_stories"], 11)

    def test_default_exports_the_ten_most_recent_stories(self) -> None:
        self.report["tickets"] = [
            story("epic-01-a", f"1.{index}", "planned") for index in range(1, 12)
        ]
        self.write_report()
        now = datetime.now().astimezone()
        self.timestamp_patch.side_effect = lambda root, details, row, current: (
            now - timedelta(hours=12 - int(sync_devops.text_field(row, "ref").split(".")[1]))
        )
        result = self.execute("--limit-recent")
        self.assertEqual(result.returncode, 0, result.stderr)
        selected = json.loads(result.stdout)["selected_stories"]
        self.assertEqual(len(selected), 10)
        self.assertNotIn("1.1", selected)

    def test_explicit_period_removes_recent_limit(self) -> None:
        self.report["tickets"] = [
            story("epic-01-a", f"1.{index}", "planned") for index in range(1, 12)
        ]
        self.write_report()
        since = (datetime.now().astimezone() - timedelta(days=2)).isoformat()
        result = self.execute("--since", since)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["user_stories"], 11)

    def test_all_stories_ignores_the_default_time_window(self) -> None:
        self.changed_at = datetime.now().astimezone() - timedelta(days=2)
        recent = self.execute()
        complete = self.execute("--all-stories")
        self.assertTrue(json.loads(recent.stdout)["no_stories"])
        self.assertEqual(complete.returncode, 0, complete.stderr)
        self.assertEqual(json.loads(complete.stdout)["user_stories"], 2)

    def test_all_stories_exports_descriptions_from_bmad_details(self) -> None:
        result = self.execute("--all-stories")
        self.assertEqual(result.returncode, 0, result.stderr)
        message_file = Path(json.loads(result.stdout)["message_file"])
        message = BytesParser(policy=policy.default).parsebytes(message_file.read_bytes())
        payload = json.loads(message.get_content())
        stories = [row for epic in payload["epics"] for row in epic["user_stories"]]
        self.assertEqual(len(stories), 2)
        for row in stories:
            self.assertIn(f"## Description\n\nDescription {row['ref']}", row["description"])
            self.assertEqual(row["modified_at"], self.changed_at.isoformat(timespec="seconds"))

    def test_bmad_failure_is_reported_without_creating_export(self) -> None:
        self.ticket_script.write_text(
            "import sys\nsys.stderr.write('ticket failure\\n')\nsys.exit(7)\n",
            encoding="utf-8",
        )
        result = self.execute()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.count("\n"), 1)
        self.assertIn("ticket failure", result.stderr)
        self.assertIn("exit 7", result.stderr)
        self.assertEqual(list(self.initiative.glob("*.json")), [])
        self.assertEqual(list(self.initiative.glob("*.eml")), [])

    def test_missing_subject_blocks_export(self) -> None:
        config = self.root / "_bmad" / "scripts" / "resolve_config.py"
        config.write_text(
            "import json\nfrom pathlib import Path\n"
            "root = Path(__file__).resolve().parents[2]\n"
            "print(json.dumps({'core.output_folder': str(root / 'output'), "
            "'core.active_initiative': 'initiative-test'}))\n",
            encoding="utf-8",
        )
        result = self.execute()
        self.assertEqual(result.returncode, 1)
        self.assertIn("modules.redsen.devops_subject", result.stderr)
        self.assertEqual(list(self.initiative.glob("*.eml")), [])

    def test_bmad_problems_block_export(self) -> None:
        self.report["problems"] = ["orphaned plan"]
        self.write_report()
        result = self.execute()
        self.assertEqual(result.returncode, 1)
        self.assertIn("orphaned plan", result.stderr)
        self.assertEqual(list(self.initiative.glob("*.json")), [])

    def test_missing_epic_title_is_not_invented(self) -> None:
        manifest = self.initiative / "tickets" / "tickets.toml"
        manifest.write_text(
            '[[epic]]\nid = 1\nslug = "epic-01-a"\ntitle = "Socle"\n'
            'description = "Description du socle"\n',
            encoding="utf-8",
        )
        result = self.execute()
        self.assertEqual(result.returncode, 1)
        self.assertIn("epic-02-b", result.stderr)
        self.assertEqual(list(self.initiative.glob("*.eml")), [])

    def test_missing_declared_epic_blocks_incomplete_export(self) -> None:
        self.report["epics"] = [
            {"id": 1, "slug": "epic-01-a", "folder": "epic-01-a", "status": "", "after": []}
        ]
        self.report["tickets"] = [story("epic-01-a", "1.1", "planned")]
        self.write_report()
        result = self.execute()
        self.assertEqual(result.returncode, 1)
        self.assertIn("epic-02-b", result.stderr)
        self.assertEqual(list(self.initiative.glob("*.eml")), [])

    def test_repeated_exports_do_not_overwrite_existing_files(self) -> None:
        first = self.execute()
        second = self.execute()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        first_files, second_files = json.loads(first.stdout), json.loads(second.stdout)
        self.assertNotEqual(first_files["message_file"], second_files["message_file"])
        self.assertTrue(Path(first_files["message_file"]).is_file())
        self.assertTrue(Path(second_files["message_file"]).is_file())

    def test_outlook_failure_reports_and_preserves_the_new_message(self) -> None:
        self.launch.side_effect = sync_devops.SyncError("Outlook unavailable")
        result = self.execute()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Outlook unavailable", result.stderr)
        info = json.loads(result.stdout)
        self.assertEqual(info["outlook_launch"], "failed")
        self.assertTrue(Path(info["message_file"]).is_file())

    def test_cleanup_removes_only_the_selected_message(self) -> None:
        first = json.loads(self.execute().stdout)
        second = json.loads(self.execute().stdout)
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), "--project-root", str(self.root),
             "--bmad-python", sys.executable, "--cleanup-message", first["message_file"]],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["deleted_message_file"], first["message_file"])
        self.assertFalse(Path(first["message_file"]).exists())
        self.assertTrue(Path(second["message_file"]).is_file())

    def test_cleanup_reports_a_file_that_cannot_be_deleted(self) -> None:
        message_file = Path(json.loads(self.execute().stdout)["message_file"])
        self.launch.reset_mock()
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("file is locked")):
            result = self.execute("--cleanup-message", str(message_file))
        self.assertEqual(result.returncode, 1)
        self.assertIn("file is locked", result.stderr)
        self.assertTrue(message_file.is_file())
        self.launch.assert_not_called()

    def test_cleanup_rejects_unrelated_or_outside_files(self) -> None:
        unrelated = self.initiative / "unrelated.eml"
        unrelated.write_text("keep", encoding="utf-8")
        result = self.execute("--cleanup-message", str(unrelated))
        self.assertEqual(result.returncode, 1)
        self.assertTrue(unrelated.is_file())

        message_file = Path(json.loads(self.execute().stdout)["message_file"])
        outside = self.root / message_file.name
        outside.write_text("keep", encoding="utf-8")
        result = self.execute("--cleanup-message", str(outside))
        self.assertEqual(result.returncode, 1)
        self.assertTrue(outside.is_file())
        self.assertTrue(message_file.is_file())


class OutlookLaunchTest(unittest.TestCase):
    def test_opens_the_file_with_the_outlook_association(self) -> None:
        message_file = Path("message.eml")
        with mock.patch.object(sync_devops, "require_outlook_association") as association:
            with mock.patch.object(sync_devops.os, "startfile", create=True) as startfile:
                sync_devops.open_in_outlook(message_file)
        association.assert_called_once_with()
        startfile.assert_called_once_with(message_file)

    def test_reports_a_failed_windows_launch(self) -> None:
        with mock.patch.object(sync_devops, "require_outlook_association"):
            with mock.patch.object(sync_devops.os, "startfile", side_effect=OSError("launch failed"), create=True):
                with self.assertRaisesRegex(sync_devops.SyncError, "launch failed"):
                    sync_devops.open_in_outlook(Path("message.eml"))

    @unittest.skipUnless(sys.platform == "win32", "Windows registry required")
    def test_rejects_a_non_outlook_association(self) -> None:
        import winreg

        with mock.patch.object(winreg, "OpenKey"), mock.patch.object(
            winreg, "QueryValueEx", side_effect=[("Other.App", 1), ("Other.App!Mail", 1)]
        ):
            with mock.patch.object(sync_devops.os, "startfile", create=True) as startfile:
                with self.assertRaisesRegex(sync_devops.SyncError, "Outlook"):
                    sync_devops.open_in_outlook(Path("message.eml"))
        startfile.assert_not_called()


class StoryChangeTimeTest(unittest.TestCase):
    def test_description_is_read_from_a_pulled_story(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            story_file = root / "story.md"
            markdown = (
                "# Story\n\n## Description\n\nAs an analyst, I can sync stories.\n\n"
                "## Requirements\n\nVerify: export the story.\n"
            )
            story_file.write_text(markdown, encoding="utf-8")
            changed_at = datetime.now().astimezone()
            details = {"story_file": str(story_file), "epic_file": None, "plan": None}
            with mock.patch.object(sync_devops, "bmad_json", return_value=details), mock.patch.object(
                sync_devops, "story_changed_at", return_value=changed_at,
            ):
                enriched, changed = sync_devops.story_context(
                    root, Path(sys.executable), root / "tickets.py", root,
                    story("epic", "1.1", "planned"), changed_at,
                )
            self.assertEqual(enriched["description"], markdown)
            self.assertEqual(changed, changed_at)
            self.assertEqual(enriched["modified_at"], changed_at.isoformat(timespec="seconds"))

    def test_unpulled_story_is_rendered_in_memory_with_its_git_date(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            initiative = root / "output" / "initiative"
            epic_file = initiative / "tickets" / "epic-01-a" / "epic-01-a.md"
            details = {
                "epic": "epic-01-a", "id": 1, "type": "story",
                "title": "Étude de synchronisation", "hitl": True, "risk": "high",
                "covers": ["SCA-R1"], "estimate": 12, "refine": False, "after": [2],
                "unknown": "Open question", "description": "As an analyst, I can sync.",
                "verify": "The export contains the story.", "references": ["SCA-R1"],
                "notes": ["Keep this note."], "epic_file": str(epic_file),
                "story_file": None, "plan": None,
            }
            changed_at = datetime.now().astimezone()
            with mock.patch.object(sync_devops, "bmad_json", return_value=details), mock.patch.object(
                sync_devops, "story_changed_at", return_value=changed_at,
            ):
                enriched, changed = sync_devops.story_context(
                    root, Path(sys.executable), root / "tickets.py", initiative,
                    story("epic-01-a", "1.1", "planned"), changed_at,
                )
            expected = (
                '---\nid: 1\ntype: story\ntitle: "Étude de synchronisation"\n'
                'parent: epic-01-a\ncovers: [SCA-R1]\nafter: [2]\nhitl: true\n'
                'risk: high\nestimate: "12"\n---\n\n# Étude de synchronisation\n\n'
                '## Description\n\nAs an analyst, I can sync.\n\n## Requirements\n\n'
                'Verify: The export contains the story.\n\n## References\n\n'
                '- parent — output/initiative/tickets/epic-01-a/epic-01-a.md\n'
                '- SCA-R1\n\n## Notes\n\n- Unknown: Open question\n- Keep this note.\n'
            )
            self.assertEqual(enriched["description"], expected)
            self.assertEqual(changed, changed_at)
            self.assertEqual(enriched["modified_at"], changed_at.isoformat(timespec="seconds"))
            self.assertEqual(list(root.rglob("*.md")), [])

    def test_breakdown_entry_history_does_not_mark_unchanged_siblings_recent(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tickets = root / "epic" / "tickets"
            tickets.mkdir(parents=True)
            epic_file = root / "epic" / "epic.md"
            epic_file.write_text("# Epic\n", encoding="utf-8")
            breakdown = tickets / "tickets.toml"
            breakdown.write_text(
                '[[entry]]\nid = 1\ntype = "story"\ntitle = "First"\ndescription = "Old"\n'
                '\n[[entry]]\nid = 2\ntype = "story"\ntitle = "Second"\ndescription = "Same"\n',
                encoding="utf-8",
            )
            subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=root, check=True)
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            past = "2000-01-01T00:00:00+00:00"
            subprocess.run(
                ["git", "commit", "-m", "initial", "--date", past], cwd=root, check=True, capture_output=True,
                env={**os.environ, "GIT_COMMITTER_DATE": past},
            )
            first = {"epic_file": str(epic_file), "story_file": None, "plan": None}
            first_row = {"id": 1, "ref": "1.1"}
            second_row = {"id": 2, "ref": "1.2"}
            now = datetime.now().astimezone()
            first_before = sync_devops.story_changed_at(root, first, first_row, now)
            second_before = sync_devops.story_changed_at(root, first, second_row, now)
            updated = breakdown.read_text(encoding="utf-8").replace(
                'description = "Old"', 'description = "Updated"',
            )
            breakdown.write_text(updated, encoding="utf-8")
            self.assertEqual(sync_devops.story_changed_at(root, first, first_row, now), now)
            self.assertEqual(sync_devops.story_changed_at(root, first, second_row, now), second_before)
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            subprocess.run(["git", "commit", "-m", "update first story"], cwd=root, check=True, capture_output=True)
            first_after = sync_devops.story_changed_at(root, first, first_row, now)
            second_after = sync_devops.story_changed_at(root, first, second_row, now)
            self.assertGreater(first_after, first_before)
            self.assertEqual(second_after, second_before)


if __name__ == "__main__":
    unittest.main()
