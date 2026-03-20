from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from agents.base import call_claude, load_prompt
from logger import log
from parsers.input_parser import ParsedInput


@dataclass
class FileSpec:
    path: str
    description: str
    action: str = "create"  # "create" | "modify" | "keep"


@dataclass
class Plan:
    mode: str  # "create" | "update"
    description: str
    language: str
    framework: str | None
    files: list[FileSpec]
    test_files: list[FileSpec]
    test_command: str
    setup_commands: list[str]
    implementation_order: list[str]
    notes: str = ""


def _read_project_files(project_dir: Path) -> dict[str, str]:
    """Read all text files in an existing project directory."""
    files = {}
    skip_dirs = {"__pycache__", "node_modules", ".git", "venv", ".venv", ".pytest_cache"}
    skip_exts = {".pyc", ".pyo", ".exe", ".dll", ".so", ".dylib"}

    for path in project_dir.rglob("*"):
        if path.is_dir():
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.suffix in skip_exts:
            continue
        if path.name == ".agent-meta.json":
            continue

        rel_path = path.relative_to(project_dir).as_posix()
        try:
            files[rel_path] = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, PermissionError):
            continue

    return files


async def create_plan(parsed: ParsedInput, existing_project: Path | None = None) -> Plan:
    """Send the parsed input to Claude and get back a structured Plan."""
    system = load_prompt("planner_system")

    # Build user message
    parts = []
    if parsed.source_name:
        parts.append(f"Source file: {parsed.source_name}")

    # If updating an existing project, include its current code
    if existing_project and existing_project.exists():
        existing_files = _read_project_files(existing_project)
        if existing_files:
            parts.append("\n--- EXISTING PROJECT CODE ---")
            parts.append("This is an UPDATE to an existing project. Here are the current files:\n")
            for fpath, content in existing_files.items():
                parts.append(f"===FILE: {fpath}===\n{content}\n===END_FILE===\n")
            parts.append("--- END EXISTING CODE ---\n")
            parts.append("The following is a NEW feature request / update specification. "
                         "Plan changes that EXTEND the existing code above.\n")

    parts.append(f"Specification:\n{parsed.text}")

    if parsed.images:
        parts.append(
            "\n[Note: This spec included images/screenshots. "
            "Design based on the textual description provided.]"
        )

    user_msg = "\n".join(parts)

    log.info("Requesting implementation plan from Claude...")
    raw = await call_claude(system, user_msg)

    # Strip markdown fences if Claude wraps the JSON
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1]
    if raw.endswith("```"):
        raw = raw.rsplit("```", 1)[0]
    raw = raw.strip()

    data = json.loads(raw)

    plan = Plan(
        mode=data.get("mode", "create"),
        description=data["description"],
        language=data["language"],
        framework=data.get("framework"),
        files=[FileSpec(
            path=f["path"],
            description=f["description"],
            action=f.get("action", "create"),
        ) for f in data["files"]],
        test_files=[FileSpec(
            path=f["path"],
            description=f["description"],
            action=f.get("action", "create"),
        ) for f in data["test_files"]],
        test_command=data["test_command"],
        setup_commands=data.get("setup_commands", []),
        implementation_order=data.get("implementation_order", []),
        notes=data.get("notes", ""),
    )

    mode_label = "UPDATE" if plan.mode == "update" else "NEW"
    log.info(f"Plan created [{mode_label}]: {plan.description} ({plan.language}/{plan.framework})")
    log.info(f"  Files: {len(plan.files)} source + {len(plan.test_files)} test")
    files_to_change = [f for f in (plan.files + plan.test_files) if f.action != "keep"]
    log.info(f"  Files to create/modify: {len(files_to_change)}")
    log.info(f"  Test command: {plan.test_command}")
    return plan
