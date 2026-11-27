#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Create and open an unsent RedSen Outlook message.

Reads the active initiative through BMad, then writes an .eml whose plain-text
body is the JSON export and asks Windows to open it with Outlook. Non-story
tickets are reported and omitted. No email is sent. The optional output
directory must already exist. A generated message can be removed after the
user verifies it in Outlook by passing its path to --cleanup-message.

Exit codes: 0 with JSON on stdout; non-zero with a one-line reason on stderr.

By default, only stories created or modified in the previous 24 hours are
eligible. More than ten requires an explicit selection before any message is
created; a requested period or all stories removes the default limit.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
import uuid
from collections import Counter
from datetime import datetime, timedelta
from email import policy
from email.message import EmailMessage
from pathlib import Path
from typing import NoReturn

RECIPIENT = "synchro-devops@redsen.ch"
SUBJECT_KEY = "modules.redsen.devops_subject"
RECENT_WINDOW = timedelta(hours=24)
RECENT_LIMIT = 10
ENTRY_BLOCK_RE = re.compile(r"(?ms)^\[\[entry\]\]\s*\r?\n.*?(?=^\[\[entry\]\]\s*$|\Z)")
PULLED_STORY_TEMPLATE = """---
{frontmatter}
---

# {heading}

## Description

{description}

## Requirements

Verify: {verify}

## References

- parent — {parent}
{references}{notes}"""
MESSAGE_NAME = re.compile(
    r"message-synchro-redsen-corps-json-\d{4}-\d{2}-\d{2}-\d{6}-\d{6}-[0-9a-f]{8}\.eml"
)
STORY_FIELDS = (
    "ref", "id", "type", "title", "state", "status", "tracker_id",
    "tracker_status", "assignee", "estimate", "risk", "after", "blocked_reason",
    "description", "modified_at",
)


class SyncError(Exception):
    """A failure that the caller can report without inventing an export."""


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, f"{self.prog}: {message}\n")


def object_value(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise SyncError(f"{where} must be an object")
    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise SyncError(f"{where} has a non-string key")
        result[key] = item
    return result


def list_value(value: object, where: str) -> list[object]:
    if not isinstance(value, list):
        raise SyncError(f"{where} must be a list")
    return list(value)


def field(row: dict[str, object], key: str) -> object:
    if key not in row:
        raise SyncError(f"missing field {key!r} in BMad output")
    return row[key]


def text_field(row: dict[str, object], key: str) -> str:
    value = field(row, key)
    if not isinstance(value, str):
        raise SyncError(f"field {key!r} in BMad output must be a string")
    return value


def string_list(value: object, where: str) -> list[str]:
    values = list_value(value, where)
    if not all(isinstance(item, str) for item in values):
        raise SyncError(f"{where} must contain only strings")
    return [item for item in values if isinstance(item, str)]


def reference_list(value: object, where: str) -> list[str]:
    values = list_value(value, where)
    if not all(isinstance(item, str) or isinstance(item, int) and not isinstance(item, bool) for item in values):
        raise SyncError(f"{where} must contain only strings or integers")
    return [str(item) for item in values]


def bmad_json(python: Path, script: Path, args: list[str], root: Path) -> dict[str, object]:
    if not script.is_file():
        raise SyncError(f"BMad script not found: {script}")
    try:
        result = subprocess.run(
            [str(python), "-X", "utf8", str(script), *args],
            cwd=root, capture_output=True, text=True, encoding="utf-8", check=False,
        )
    except OSError as error:
        raise SyncError(f"cannot run BMad with {python}: {error}") from error
    if result.returncode:
        detail = " ".join(result.stderr.splitlines()) or "no diagnostic"
        raise SyncError(f"{script.name} failed (exit {result.returncode}): {detail}")
    try:
        return object_value(json.loads(result.stdout), str(script))
    except json.JSONDecodeError as error:
        raise SyncError(f"{script.name} returned invalid JSON: {error}") from error


def git_result(root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args], cwd=root, capture_output=True,
            text=True, encoding="utf-8", check=False,
        )
    except OSError as error:
        raise SyncError(f"cannot run Git: {error}") from error


def git_text(root: Path, args: list[str]) -> str:
    result = git_result(root, args)
    if result.returncode:
        detail = " ".join(result.stderr.splitlines()) or "no diagnostic"
        raise SyncError(f"Git {' '.join(args)} failed: {detail}")
    return result.stdout


def repository_path(root: Path, path: Path) -> str:
    repository = Path(git_text(root, ["rev-parse", "--show-toplevel"]).strip()).resolve()
    try:
        return path.resolve().relative_to(repository).as_posix()
    except ValueError as error:
        raise SyncError(f"story source is outside the Git repository: {path}") from error


def timestamp_from_git(root: Path, args: list[str]) -> datetime | None:
    result = git_result(root, args)
    if result.returncode:
        detail = " ".join(result.stderr.splitlines()) or "no diagnostic"
        raise SyncError(f"Git {' '.join(args)} failed: {detail}")
    if not result.stdout.strip():
        return None
    try:
        return datetime.fromisoformat(result.stdout.splitlines()[0].strip())
    except ValueError as error:
        raise SyncError(f"Git returned an invalid timestamp: {result.stdout.splitlines()[0]}") from error


def entry_at(text: str, ticket_id: object) -> tuple[dict[str, object], int, int] | None:
    for match in ENTRY_BLOCK_RE.finditer(text):
        entries = list_value(tomllib.loads(match.group()).get("entry"), "ticket entry")
        if not entries:
            raise SyncError("ticket entry block is empty")
        value = object_value(entries[0], "ticket entry")
        if value.get("id") == ticket_id:
            start = text.count("\n", 0, match.start()) + 1
            end = max(start, text.count("\n", 0, match.end()))
            return value, start, end
    return None


def entry_change_time(root: Path, path: Path, ticket_id: object, now: datetime) -> datetime | None:
    content = path.read_text(encoding="utf-8-sig")
    current = entry_at(content, ticket_id)
    if current is None:
        return None
    relative = repository_path(root, path)
    head = git_result(root, ["show", f"HEAD:{relative}"])
    if head.returncode:
        dirty = git_text(root, ["status", "--porcelain", "--untracked-files=all", "--", relative])
        if dirty:
            return now
        detail = " ".join(head.stderr.splitlines()) or "no diagnostic"
        raise SyncError(f"Git show HEAD:{relative} failed: {detail}")
    previous = entry_at(head.stdout, ticket_id)
    if previous is None or current[0] != previous[0]:
        return now
    latest = timestamp_from_git(root, [
        "log", "-L", f"{current[1]},{current[2]}:{relative}", "--format=%cI", "-1",
    ])
    return latest


def file_change_time(root: Path, path: Path, now: datetime) -> datetime | None:
    if not path.is_file():
        return None
    relative = repository_path(root, path)
    latest = timestamp_from_git(root, ["log", "-1", "--format=%cI", "--", relative])
    dirty = git_text(root, ["status", "--porcelain", "--untracked-files=all", "--", relative])
    return now if dirty or latest is None else latest


def story_changed_at(root: Path, details: dict[str, object], row: dict[str, object], now: datetime) -> datetime:
    dates: list[datetime] = []
    epic_file = details.get("epic_file")
    if isinstance(epic_file, str) and epic_file:
        breakdown = Path(epic_file).parent / "tickets" / "tickets.toml"
        if breakdown.is_file():
            changed = entry_change_time(root, breakdown, field(row, "id"), now)
            if changed is not None:
                dates.append(changed)
    story_file = details.get("story_file")
    if isinstance(story_file, str) and story_file:
        changed = file_change_time(root, Path(story_file), now)
        if changed is not None:
            dates.append(changed)
    plan = details.get("plan")
    if isinstance(plan, str) and plan:
        changed = file_change_time(root, Path(plan), now)
        if changed is not None:
            dates.append(changed)
    if not dates:
        raise SyncError(f"cannot determine Git history for story {text_field(row, 'ref')}")
    return max(dates)


def pulled_frontmatter(details: dict[str, object]) -> str:
    refine, hitl = field(details, "refine"), field(details, "hitl")
    if not isinstance(refine, bool) or not isinstance(hitl, bool):
        raise SyncError("BMad refine and hitl fields must be booleans")
    covers = string_list(field(details, "covers"), "story covers")
    after = reference_list(field(details, "after"), "story after")
    estimate_value = field(details, "estimate")
    estimate = json.dumps(str(estimate_value)) if estimate_value != "" else ""
    fields = [
        ("id", str(field(details, "id"))),
        ("type", text_field(details, "type")),
        ("title", json.dumps(text_field(details, "title"), ensure_ascii=False)),
        ("parent", text_field(details, "epic")),
        ("covers", f"[{', '.join(covers)}]" if covers else ""),
        ("after", f"[{', '.join(after)}]"),
        ("refined", "false" if refine else ""),
        ("hitl", "true" if hitl else "false"),
        ("risk", text_field(details, "risk")),
        ("estimate", estimate),
    ]
    return "\n".join(f"{key}: {value}" for key, value in fields if value != "")


def pulled_markdown(details: dict[str, object], root: Path, initiative: Path) -> str:
    epic = text_field(details, "epic")
    epic_file = details.get("epic_file")
    parent_file = (
        Path(epic_file) if isinstance(epic_file, str) and epic_file
        else initiative / "tickets" / epic / f"{epic}.md"
    )
    parent = Path(os.path.relpath(parent_file, root)).as_posix()
    references = string_list(field(details, "references"), "story references")
    notes = string_list(field(details, "notes"), "story notes")
    unknown = text_field(details, "unknown")
    if unknown:
        notes.insert(0, f"Unknown: {unknown}")
    return PULLED_STORY_TEMPLATE.format(
        frontmatter=pulled_frontmatter(details),
        heading=text_field(details, "title"),
        parent=parent,
        description=text_field(details, "description"),
        verify=text_field(details, "verify"),
        references="".join(f"- {reference}\n" for reference in references),
        notes="\n## Notes\n\n" + "".join(f"- {note}\n" for note in notes) if notes else "",
    )


def story_context(
    root: Path, python: Path, tickets_script: Path, initiative: Path,
    row: dict[str, object], now: datetime,
) -> tuple[dict[str, object], datetime | None]:
    details = bmad_json(
        python, tickets_script,
        ["--project-root", str(root), "find", str(initiative), text_field(row, "ref")], root,
    )
    story_file = details.get("story_file")
    if isinstance(story_file, str) and story_file:
        description = Path(story_file).read_text(encoding="utf-8-sig")
    else:
        description = pulled_markdown(details, root, initiative)
    enriched = dict(row)
    enriched["description"] = description
    changed = story_changed_at(root, details, row, now)
    enriched["modified_at"] = changed.isoformat(timespec="seconds")
    return enriched, changed


def story_contexts(
    root: Path, python: Path, initiative: Path, report: dict[str, object],
    now: datetime,
) -> list[tuple[dict[str, object], datetime | None]]:
    tickets_script = root / "_bmad" / "method" / "scripts" / "tickets.py"
    stories = []
    for value in list_value(field(report, "tickets"), "BMad tickets"):
        row = object_value(value, "BMad ticket")
        if text_field(row, "type") == "story":
            stories.append(story_context(
                root, python, tickets_script, initiative, row, now,
            ))
    return stories


def report_for_stories(
    report: dict[str, object], stories: list[dict[str, object]],
) -> dict[str, object]:
    selected = {text_field(story, "ref"): story for story in stories}
    tickets: list[dict[str, object]] = []
    for value in list_value(field(report, "tickets"), "BMad tickets"):
        row = object_value(value, "BMad ticket")
        if text_field(row, "type") != "story":
            tickets.append(row)
            continue
        reference = text_field(row, "ref")
        if reference in selected:
            tickets.append(selected[reference])
    return {**report, "tickets": tickets}


def parse_window(value: str | None, now: datetime) -> datetime | None:
    if value is None:
        return None
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise SyncError(f"invalid ISO-8601 period boundary: {value}") from error
    return parsed.replace(tzinfo=now.tzinfo) if parsed.tzinfo is None else parsed


def select_stories(
    stories: list[tuple[dict[str, object], datetime | None]], now: datetime,
    all_stories: bool, since: datetime | None, until: datetime | None,
    include_all_recent: bool, limit_recent: bool,
) -> tuple[list[dict[str, object]], bool, int]:
    if all_stories:
        return [row for row, _ in stories], False, len(stories)
    default_window = since is None and until is None
    start = now - RECENT_WINDOW if default_window else since
    end = now if default_window or until is None else until
    ordered = sorted(
        ((row, changed) for row, changed in stories if changed is not None),
        key=lambda item: item[1], reverse=True,
    )
    eligible = [
        row for row, changed in ordered
        if (start is None or changed >= start) and (end is None or changed <= end)
    ]
    count = len(eligible)
    if default_window and count > RECENT_LIMIT and not (include_all_recent or limit_recent):
        return [], True, count
    if default_window and count > RECENT_LIMIT and not include_all_recent:
        eligible = eligible[:RECENT_LIMIT]
    return eligible, False, count


def validate_selection(
    all_stories: bool, since: str | None, until: str | None,
    include_all_recent: bool, limit_recent: bool,
) -> None:
    if include_all_recent and limit_recent:
        raise SyncError("--include-all-recent and --limit-recent cannot be combined")
    if all_stories and (since or until or include_all_recent or limit_recent):
        raise SyncError("--all-stories cannot be combined with period or recent-selection options")
    if (include_all_recent or limit_recent) and (since or until):
        raise SyncError("recent-selection options cannot be combined with an explicit period")


def active_initiative(root: Path, python: Path) -> Path:
    config = bmad_json(
        python, root / "_bmad" / "scripts" / "resolve_config.py",
        ["--project-root", str(root), "--key", "core.output_folder", "--key", "core.active_initiative"],
        root,
    )
    output = text_field(config, "core.output_folder").replace("{project-root}", str(root))
    name = text_field(config, "core.active_initiative").strip()
    if not output or not name:
        raise SyncError("BMad output folder or active initiative is not configured")
    output_path = Path(output.replace("/", os.sep))
    folder = ((root / output_path) / name).resolve()
    if not folder.is_dir():
        raise SyncError(f"active initiative folder not found: {folder}")
    return folder


def devops_subject(root: Path, python: Path) -> str:
    config = bmad_json(
        python, root / "_bmad" / "scripts" / "resolve_config.py",
        ["--project-root", str(root), "--key", SUBJECT_KEY], root,
    )
    value = config.get(SUBJECT_KEY, "")
    if not isinstance(value, str) or not value.strip():
        raise SyncError(f"RedSen message subject is not configured: set {SUBJECT_KEY} (run bmad setup redsen)")
    if "\r" in value or "\n" in value:
        raise SyncError(f"{SUBJECT_KEY} must be a single line")
    return value.strip()


def epic_manifest(initiative: Path) -> dict[str, tuple[str, str | None]]:
    manifest = initiative / "tickets" / "tickets.toml"
    data = tomllib.loads(manifest.read_text(encoding="utf-8-sig"))
    rows = list_value(data.get("epic"), f"{manifest}: epic")
    epics: dict[str, tuple[str, str | None]] = {}
    for value in rows:
        row = object_value(value, str(manifest))
        slug, title = text_field(row, "slug"), text_field(row, "title")
        description = row.get("description")
        if description is not None and not isinstance(description, str):
            raise SyncError(f"{manifest}: epic {slug!r} description must be a string")
        if not slug or not title or slug in epics:
            raise SyncError(f"{manifest}: missing or duplicate epic slug or title")
        epics[slug] = (title, description)
    return epics


def epic_markdown(initiative: Path, slug: str, title: str, description: str | None) -> str:
    epic_file = initiative / "tickets" / slug / f"{slug}.md"
    if epic_file.is_file():
        return epic_file.read_text(encoding="utf-8-sig")
    if description is None:
        raise SyncError(f"epic {slug!r} has no Markdown file or manifest description")
    return f"# {title}\n\n## Description\n\n{description}\n"


def check_problems(report: dict[str, object]) -> None:
    problems = list_value(report.get("problems", []), "BMad problems")
    if problems:
        raise SyncError("BMad ticket problems: " + "; ".join(str(item) for item in problems))


def collect_stories(
    report: dict[str, object],
) -> tuple[dict[str, list[dict[str, object]]], dict[str, int], int, list[object]]:
    groups: dict[str, list[dict[str, object]]] = {}
    counts: Counter[str] = Counter()
    excluded = 0
    drift: list[object] = []
    for value in list_value(field(report, "tickets"), "BMad tickets"):
        row = object_value(value, "BMad ticket")
        if text_field(row, "type") != "story":
            excluded += 1
            continue
        slug, state = text_field(row, "epic"), text_field(row, "state")
        if not slug or not state:
            raise SyncError("a story has no epic or computed state")
        story = {key: field(row, key) for key in STORY_FIELDS}
        list_value(story["after"], "story after")
        groups.setdefault(slug, []).append(story)
        counts[state] += 1
        if row.get("drift"):
            drift.append(story["ref"])
    return groups, dict(counts), excluded, drift


def epic_payload(
    value: object, initiative: Path, manifest: dict[str, tuple[str, str | None]],
    groups: dict[str, list[dict[str, object]]],
) -> tuple[str, dict[str, object]]:
    row = object_value(value, "BMad epic")
    slug = text_field(row, "slug")
    if slug not in manifest:
        raise SyncError(f"epic {slug!r} is missing from the initiative manifest")
    title, description = manifest[slug]
    folder = field(row, "folder")
    if "status" not in row and folder is not None:
        raise SyncError(f"epic {slug!r} has no status field")
    status = text_field(row, "status") if "status" in row else ""
    stories = groups.get(slug, [])
    counts = Counter(text_field(story, "state") for story in stories)
    return slug, {
        "id": field(row, "id"), "slug": slug, "title": title, "status": status,
        "description": epic_markdown(initiative, slug, title, description),
        "after": list_value(field(row, "after"), "epic after"),
        "story_counts": dict(counts), "user_stories": stories,
    }


def warnings_for(report: dict[str, object], excluded: int, drift: list[object]) -> list[dict[str, object]]:
    warnings: list[dict[str, object]] = []
    if excluded:
        warnings.append({"code": "non_story_tickets_excluded", "count": excluded})
    if drift:
        warnings.append({"code": "ticket_drift", "refs": drift})
    for key in ("unpinned_after", "undeclared_after", "order_conflict"):
        details = list_value(report.get(key, []), key)
        if details:
            warnings.append({"code": key, "details": details})
    return warnings


def build_export(
    root: Path, initiative: Path, report: dict[str, object], now: datetime,
) -> tuple[dict[str, object], list[dict[str, object]]]:
    check_problems(report)
    if text_field(report, "folder") != initiative.name:
        raise SyncError("BMad returned a different initiative")
    manifest = epic_manifest(initiative)
    groups, counts, excluded, drift = collect_stories(report)
    epics: list[dict[str, object]] = []
    seen: set[str] = set()
    for row in list_value(field(report, "epics"), "BMad epics"):
        slug, epic = epic_payload(row, initiative, manifest, groups)
        if slug in seen:
            raise SyncError(f"duplicate BMad epic: {slug}")
        seen.add(slug)
        epics.append(epic)
    if missing := manifest.keys() - seen:
        raise SyncError(f"BMad status omitted declared epics: {', '.join(sorted(missing))}")
    if missing := groups.keys() - seen:
        raise SyncError(f"stories refer to missing epics: {', '.join(sorted(missing))}")
    payload: dict[str, object] = {
        "project": root.name, "initiative": initiative.name,
        "generated_at": now.isoformat(timespec="seconds"),
        "source": str(Path("_bmad") / "method" / "scripts" / "tickets.py") + " status",
        "totals": {"epics": len(epics), "user_stories": sum(counts.values()), "by_state": counts},
        "epics": epics,
    }
    return payload, warnings_for(report, excluded, drift)


def email_bytes(body: str, subject: str) -> bytes:
    message = EmailMessage(policy=policy.SMTP)
    message["To"] = RECIPIENT
    message["Subject"] = subject
    message["X-Unsent"] = "1"
    message.set_content(body, subtype="plain", charset="utf-8")
    return message.as_bytes()


def write_message(output: Path, now: datetime, body: str, subject: str) -> Path:
    if not output.is_dir():
        raise SyncError(f"output directory not found: {output}")
    stamp = now.strftime("%Y-%m-%d-%H%M%S-%f") + "-" + uuid.uuid4().hex[:8]
    message_file = output / f"message-synchro-redsen-corps-json-{stamp}.eml"
    content = email_bytes(body, subject)
    created = False
    try:
        with message_file.open("xb") as stream:
            created = True
            stream.write(content)
    except OSError as error:
        suffix = ""
        if created:
            try:
                message_file.unlink()
            except OSError as cleanup_error:
                suffix = f"; cleanup failed: {message_file}: {cleanup_error}"
        raise SyncError(f"cannot write message: {error}{suffix}") from error
    return message_file


def default_eml_progid() -> str:
    if sys.platform != "win32":
        raise SyncError("opening Outlook requires Windows")
    import winreg

    choice = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.eml\UserChoice"
    try:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, choice) as key:
                progid, _ = winreg.QueryValueEx(key, "ProgId")
        except FileNotFoundError:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, ".eml") as key:
                progid, _ = winreg.QueryValueEx(key, None)
    except OSError as error:
        raise SyncError(f"cannot determine the default .eml application: {error}") from error
    if not isinstance(progid, str) or not progid:
        raise SyncError("the default .eml application has no valid ProgId")
    return progid


def require_outlook_association() -> None:
    progid = default_eml_progid()
    normalized = progid.casefold()
    if normalized in ("outlook.file.eml", r"applications\outlook.exe") or normalized.startswith(
        "outlook.file.eml."
    ):
        return
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid + r"\Application") as key:
            app_id, _ = winreg.QueryValueEx(key, "AppUserModelID")
    except FileNotFoundError as error:
        raise SyncError(f"the default .eml application is not Outlook: {progid}") from error
    except OSError as error:
        raise SyncError(f"cannot inspect the default .eml application: {error}") from error
    outlook_id = "microsoft.outlookforwindows_8wekyb3d8bbwe!microsoft.outlookforwindows"
    if not isinstance(app_id, str) or app_id.casefold() != outlook_id:
        raise SyncError(f"the default .eml application is not Outlook: {progid}")


def open_in_outlook(message_file: Path) -> None:
    require_outlook_association()
    try:
        os.startfile(message_file)
    except OSError as error:
        raise SyncError(f"cannot open message in Outlook: {error}") from error


def cleanup_message(root: Path, python: Path, output: Path | None, message_file: Path) -> Path:
    root = root.resolve()
    if not root.is_dir():
        raise SyncError(f"project root not found: {root}")
    output = (output or active_initiative(root, python)).resolve()
    if not output.is_dir():
        raise SyncError(f"output directory not found: {output}")
    if not message_file.is_absolute() or message_file.parent.resolve() != output:
        raise SyncError(f"message is outside the output directory: {message_file}")
    if not MESSAGE_NAME.fullmatch(message_file.name) or message_file.is_symlink():
        raise SyncError(f"refusing to delete an unexpected message: {message_file}")
    try:
        message_file.unlink()
    except OSError as error:
        raise SyncError(f"cannot delete temporary message {message_file}: {error}") from error
    if message_file.exists():
        raise SyncError(f"temporary message still exists: {message_file}")
    return message_file


def run(
    root: Path, python: Path, output: Path | None, all_stories: bool = False,
    since_value: str | None = None, until_value: str | None = None,
    include_all_recent: bool = False, limit_recent: bool = False,
) -> dict[str, object]:
    root = root.resolve()
    if not root.is_dir():
        raise SyncError(f"project root not found: {root}")
    validate_selection(all_stories, since_value, until_value, include_all_recent, limit_recent)
    initiative = active_initiative(root, python)
    subject = devops_subject(root, python)
    report = bmad_json(
        python, root / "_bmad" / "method" / "scripts" / "tickets.py",
        ["--project-root", str(root), "status", str(initiative)], root,
    )
    now = datetime.now().astimezone()
    since, until = parse_window(since_value, now), parse_window(until_value, now)
    if since is not None and until is not None and since > until:
        raise SyncError("--since must not be later than --until")
    check_problems(report)
    contexts = story_contexts(root, python, initiative, report, now)
    selected, confirmation_required, candidate_count = select_stories(
        contexts, now, all_stories, since, until, include_all_recent, limit_recent,
    )
    if confirmation_required:
        return {
            "initiative": initiative.name, "confirmation_required": True,
            "candidate_count": candidate_count, "limit": RECENT_LIMIT,
            "stories": [
                {"ref": text_field(row, "ref"), "title": text_field(row, "title")}
                for row, changed in contexts
                if changed is not None and now - RECENT_WINDOW <= changed <= now
            ],
        }
    if not selected:
        return {"initiative": initiative.name, "no_stories": True, "candidate_count": 0}
    filtered_report = report_for_stories(report, selected)
    payload, warnings = build_export(root, initiative, filtered_report, now)
    body = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    message_file = write_message((output or initiative).resolve(), now, body, subject)
    totals = object_value(payload["totals"], "export totals")
    return {
        "message_file": str(message_file),
        "initiative": initiative.name, "epics": totals["epics"],
        "user_stories": totals["user_stories"], "recipient": RECIPIENT,
        "subject": subject, "warnings": warnings,
        "selected_stories": [text_field(row, "ref") for row in selected],
    }


def main(argv: list[str] | None = None) -> int:
    parser = ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project-root", required=True, type=Path, help="project containing _bmad")
    parser.add_argument("--bmad-python", type=Path, default=Path(sys.executable), help="Python with BMad dependencies")
    parser.add_argument("--output-dir", type=Path, help="existing output directory; defaults to the initiative")
    parser.add_argument("--cleanup-message", type=Path, help="remove a verified generated message")
    parser.add_argument("--all-stories", action="store_true", help="include all stories, regardless of date")
    parser.add_argument("--since", help="include stories changed at or after this ISO-8601 timestamp")
    parser.add_argument("--until", help="include stories changed at or before this ISO-8601 timestamp")
    parser.add_argument("--include-all-recent", action="store_true", help="include all stories changed in the last 24 hours")
    parser.add_argument("--limit-recent", action="store_true", help="limit the last-24-hours selection to ten stories")
    args = parser.parse_args(argv)
    try:
        if args.cleanup_message:
            message_file = cleanup_message(args.project_root, args.bmad_python, args.output_dir, args.cleanup_message)
            print(json.dumps({"deleted_message_file": str(message_file)}, ensure_ascii=True))
            return 0
        result = run(
            args.project_root, args.bmad_python, args.output_dir, args.all_stories,
            args.since, args.until, args.include_all_recent, args.limit_recent,
        )
    except (SyncError, OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        print(f"sync_devops: {' '.join(str(error).splitlines())}", file=sys.stderr)
        return 1
    if "message_file" not in result:
        print(json.dumps(result, ensure_ascii=True))
        return 0
    try:
        open_in_outlook(Path(text_field(result, "message_file")))
    except SyncError as error:
        result["outlook_launch"] = "failed"
        print(json.dumps(result, ensure_ascii=True))
        print(f"sync_devops: {' '.join(str(error).splitlines())}", file=sys.stderr)
        return 1
    result["outlook_launch"] = "requested"
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
