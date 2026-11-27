# /// script
# requires-python = ">=3.11"
# ///
"""Blind extraction and consolidation for redsen-evaluate-backlog.

The agent runs this script; it never edits the backlog.

  extract --initiative <folder> --out <dir>
      Reads <folder>/tickets/tickets.toml (epics) and each epic's
      tickets/tickets.toml (entries). Writes <dir>/blind.json without any
      estimate, and <dir>/current.json with the current estimates (hours).
      Also copies, under <dir>/context/, the epic file, and each story's
      leaf file and plans, with every `estimate` line of their frontmatter
      removed; blind.json points to them in `context`.
  report --classification <file> --current <file>
      Checks the classification against the scale (references/bareme.toml,
      the only place that holds the JH per size; `hours` is optional in the
      classification and is filled from the scale), consolidates it by size
      and by epic, and lists the gaps with the current estimates.

Output: one JSON object on stdout. Exit 0 on success, 1 on a data error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections import Counter
from pathlib import Path
from typing import Any

SCALE_FILE = Path(__file__).resolve().parents[1] / "references" / "bareme.toml"
BLIND_FIELDS = ("id", "type", "title", "description", "hitl", "after", "risk")


class DataError(Exception):
    pass


def load_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise DataError(f"{path}: {error}") from error


def load_scale(path: Path) -> tuple[int, dict[str, float]]:
    scale = load_toml(path)
    try:
        hours_per_day = scale["hours_per_day"]
        hours = {size: spec["jh"] * hours_per_day for size, spec in scale["sizes"].items()}
        hours = {size: int(h) if h == int(h) else h for size, h in hours.items()}
    except (KeyError, TypeError) as error:
        raise DataError(f"{path}: invalid scale ({error!r})") from error
    return hours_per_day, hours


HOURS_PER_DAY, HOURS_BY_SIZE = load_scale(SCALE_FILE)
SIZE_ORDER = list(HOURS_BY_SIZE)


def read_epics(initiative: Path) -> list[dict[str, Any]]:
    manifest = initiative / "tickets" / "tickets.toml"
    if not manifest.is_file():
        raise DataError(f"no epic list at {manifest}")
    epics = load_toml(manifest).get("epic", [])
    if not epics:
        raise DataError(f"{manifest} lists no [[epic]]")
    return epics


def blind_entry(epic: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    row = {"key": f"{epic['slug']}#{entry['id']}", "epic": epic["slug"],
           "epic_title": epic.get("title", "")}
    row.update({field: entry.get(field) for field in BLIND_FIELDS})
    row["gate"] = entry.get("unknown")
    return row


def strip_estimate(text: str) -> str:
    """Drop the `estimate` lines of a Markdown file's frontmatter; the body is left as is."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return text
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
    if end is None:
        return text
    kept = [line for line in lines[1:end] if not re.match(r"estimate\s*:", line)]
    return "\n".join([lines[0], *kept, *lines[end:]])


def frontmatter_value(text: str, key: str) -> str | None:
    match = re.search(rf"\A---\n(?:.*\n)*?{key}\s*:\s*['\"]?([^'\"\n]+)", text)
    return match.group(1).strip() if match else None


def copy_context(source: Path, out: Path, relative: str) -> str:
    target = out / "context" / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    text = source.read_text(encoding="utf-8").replace("\r\n", "\n")
    target.write_text(strip_estimate(text), encoding="utf-8")
    return str(target)


def entry_context(epic_dir: Path, slug: str, entry_id: Any, out: Path) -> dict[str, Any]:
    """The BMad files of one entry: its leaf file (frontmatter `id`) and plans (`ticket`)."""
    story: str | None = None
    plans: list[str] = []
    for path in sorted((epic_dir / "tickets").glob("*.md")):
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        if frontmatter_value(text, "id") == str(entry_id):
            story = copy_context(path, out, f"{slug}/{path.name}")
        elif frontmatter_value(text, "ticket") == str(entry_id):
            plans.append(copy_context(path, out, f"{slug}/{path.name}"))
    return {"story": story, "plans": plans}


def extract(initiative: Path, out: Path) -> dict[str, Any]:
    blind: list[dict[str, Any]] = []
    current: dict[str, int | None] = {}
    missing: list[str] = []
    for epic in read_epics(initiative):
        entries_file = initiative / "tickets" / epic["slug"] / "tickets" / "tickets.toml"
        if not entries_file.is_file():
            missing.append(epic["slug"])
            continue
        epic_dir = initiative / "tickets" / epic["slug"]
        epic_file = epic_dir / f"{epic['slug']}.md"
        epic_context = copy_context(epic_file, out, epic_file.name) if epic_file.is_file() else None
        for entry in load_toml(entries_file).get("entry", []):
            row = blind_entry(epic, entry)
            row["context"] = {"epic": epic_context, **entry_context(epic_dir, epic["slug"], entry["id"], out)}
            blind.append(row)
            current[row["key"]] = entry.get("estimate")
    out.mkdir(parents=True, exist_ok=True)
    blind_path, current_path = out / "blind.json", out / "current.json"
    blind_path.write_text(json.dumps(blind, ensure_ascii=False, indent=1), encoding="utf-8")
    current_path.write_text(json.dumps(current, indent=1), encoding="utf-8")
    return {"blind": str(blind_path), "current": str(current_path), "entries": len(blind),
            "without_estimate": sorted(k for k, v in current.items() if v is None),
            "epics_without_entries": missing}


def check_row(row: dict[str, Any]) -> str | None:
    size = row.get("size")
    if size not in HOURS_BY_SIZE:
        return f"{row.get('key')}: unknown size {size!r}"
    if row.get("hours", HOURS_BY_SIZE[size]) != HOURS_BY_SIZE[size]:
        return f"{row.get('key')}: {size} is {HOURS_BY_SIZE[size]} h, not {row.get('hours')}"
    return None


def consolidate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_size = Counter(row["size"] for row in rows)
    by_epic: dict[str, Counter[str]] = {}
    for row in rows:
        by_epic.setdefault(row["key"].split("#")[0], Counter())[row["size"]] += 1
    hours = sum(row["hours"] for row in rows)
    return {
        "by_size": {s: {"stories": by_size[s], "days": by_size[s] * HOURS_BY_SIZE[s] / HOURS_PER_DAY}
                    for s in SIZE_ORDER},
        "by_epic": {epic: {**{s: counts[s] for s in SIZE_ORDER}, "stories": sum(counts.values()),
                           "days": sum(counts[s] * HOURS_BY_SIZE[s] for s in SIZE_ORDER) / HOURS_PER_DAY}
                    for epic, counts in by_epic.items()},
        "total": {"stories": len(rows), "hours": hours, "days": hours / HOURS_PER_DAY},
    }


def report(classification: Path, current_file: Path) -> dict[str, Any]:
    rows = json.loads(classification.read_text(encoding="utf-8"))
    current: dict[str, int | None] = json.loads(current_file.read_text(encoding="utf-8"))
    errors = [error for error in map(check_row, rows) if error]
    if not errors:
        rows = [{**row, "hours": HOURS_BY_SIZE[row["size"]]} for row in rows]
    keys = [row.get("key") for row in rows]
    errors += [f"{key}: classified twice" for key, n in Counter(keys).items() if n > 1]
    errors += [f"{key}: not classified" for key in current if key not in keys]
    errors += [f"{key}: not in the backlog" for key in keys if key not in current]
    if errors:
        raise DataError("; ".join(errors))
    gaps = [{"key": row["key"], "rule": row.get("rule"), "proposed": row["hours"],
             "evidence": row.get("evidence"), "current": current[row["key"]]} for row in rows if row["hours"] != current[row["key"]]]
    current_hours = sum(v for v in current.values() if v is not None)
    return {**consolidate(rows), "gaps": gaps, "matching": len(rows) - len(gaps),
            "current_total": {"hours": current_hours, "days": current_hours / HOURS_PER_DAY},
            "ambiguous": [{"key": r["key"], "rule": r.get("rule"), "with": r["ambiguous_with"]}
                          for r in rows if r.get("ambiguous_with")]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    extract_cmd = commands.add_parser("extract")
    extract_cmd.add_argument("--initiative", type=Path, required=True)
    extract_cmd.add_argument("--out", type=Path, required=True)
    report_cmd = commands.add_parser("report")
    report_cmd.add_argument("--classification", type=Path, required=True)
    report_cmd.add_argument("--current", type=Path, required=True)
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.command == "extract":
            result = extract(args.initiative, args.out)
        else:
            result = report(args.classification, args.current)
    except (DataError, OSError, json.JSONDecodeError, KeyError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
